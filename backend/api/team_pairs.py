"""Team evidence, judged one pair of players at a time (ranked 2v2 and FFA).

Pure code: no database, no route, no worker call. It takes the card and
combat team records of ONE game, rebuilds for each pair of players the 1v1
record that the sealed measures read, runs the listed rules of a loaded rule
set over it, and merges the pairs into one answer per (kind, rule, player).

Entry point: judge_game(). In:

  mode      "2v2" or "ffa"; any other mode is refused with a fault word.
  players   the ids of the game's 2 to 10 players.
  records   one mapping per record: `kind`, `seat` (the player who sent it),
            `others` (the player id of each slot, slot 1 first; None for a
            slot that is not a player of this game), `rec` (the team record
            as team_evidence accepted it; key order does not matter) and
            optionally `conflict`. Kinds other than card and combat are
            passed over.
  rs        the loaded rule set (review_rules.Ruleset).
  rules     the ONLY rules that may run, one mapping per rule: `rule_id`,
            `kind`, `mode`, `about` ("owner": the player the row names;
            "partner": the other player of that pair) and `need` (how many
            witnesses a finding needs; 0 admits a player's own record alone).
  most      the share, 0 to 1, of the players a seat could answer about at
            which a seat that fires alone counts as turned round.
  teams     2v2 only: player id -> team.
  registry  card only: pool digest -> card_measures.Census.
  uncounted card lists (`hd`, `ph`, `ap`) whose third-player rows are removed
            WITHOUT being counted as omitted; empty unless the caller says so.
  one_sided whether a pair with one readable record is judged from it. When
            False such a pair is left out.
  absent    player id -> kind -> why the caller's stored data says that record
            is not here: a key of ABSENT other than `not_known`.
  stop      a function without arguments, asked before each pair. When it says
            True the judging ends with Stopped and gives no answer at all.

Out: a dict of plain values.

  findings  what a caller may store: kind, rule, player, asked, witnesses,
            own, own_asked, items (each `show` once, with the partners of the
            pairs it came from and how often), and where an item shows a
            number that is only a lower bound `at_least`: per item the labels
            of such numbers.
  answers   one entry per listed rule and player, findings included, with
            `result`: finding, below_need, turned, none, or not_run (no
            record could answer). `none` and `not_run` are different answers.
  records   per player and kind: given, missing, twice (two records, neither
            read) or malformed (given, and at least one pair unreadable).
  missing   one entry per record that is not here: kind, player, the `cause`
            that `absent` states, else `not_known`, and `possible`, every
            cause that stays open. It is a count about records, never a
            statement about the player, and no finding rests on it.
  faults    what was left out and why.
  counts    below_need, turned, unnamed (rows that fired and name nobody),
            rule_errors and missing (kind -> cause -> how many).

A pair's 1v1 form. A list row that names a third player is removed and
counted in the record's `omit`, so the sealed measures that need the whole
list answer None. Rows that name no player stay: `push_s`, `ch_s` and an
unamended death row do not say whose shot it was. Loss counters are kept as
sent, summed over all slots.

Who said it. A finding about X from the pair (X, Y) can rest on X's record,
on Y's, or on both. The pair is therefore evaluated whole and from each side
alone: `own` when X's side fires alone, a witness Y when Y's side fires
alone or the two together fire on more rows than X's side does.
"""

from __future__ import annotations

import itertools
import json
import math

import card_measures as cm
import combat_measures as cbm
import review_measures as rm
import review_rules as rr
import team_evidence as te

MODES = ("2v2", "ffa")
KINDS = ("card", "combat")
PLAYERS_MAX = te.OTHERS_MAX + 1
ABOUT = ("owner", "partner")
SIDES = ("self", "meas")
# A seat that fires at one player only is one witness, never a turned seat.
TURNED_LEAST = 2

# The field of each combat row that names the player it is about. On a
# `combat.top` row that is the player whose projectile it was, never the seat
# that measured it (`measuring_seat`).
NAMED_BY = {
    "combat.direction": "owner", "combat.cycle": "owner", "combat.shot": "owner",
    "combat.refill": "owner", "combat.regen": "owner", "combat.stat": "owner",
    "combat.vchange": "owner", "combat.bounce": "owner",
    "combat.point": "seat", "combat.death": "seat", "combat.refused": "seat",
    "combat.record": "seat",
    "combat.block": "victim", "combat.contact": "victim", "combat.push": "victim",
    "combat.chain": "victim",
    "combat.aim": "subject", "combat.b3": "subject", "combat.tbounce": "subject",
    "combat.homing": "subject", "combat.react": "subject", "combat.interval": "subject",
    "combat.top": "subject",
}
# Why a record is not here -> the causes that stay open. A record that was
# never sent and one that was lost on the way leave the same stored data, so
# neither is a word a caller may state; both stay open under `not_known`.
ABSENT = {
    "not_attached": ("not_attached",),      # stored, not tied to its game yet
    "not_recording": ("not_recording",),    # played without the mod or with an older version
    "left_early": ("left_early",),          # the player left the game before its end
    "intake_off": ("intake_off",),          # the server took no team records then
    "not_known": ("never_sent", "lost", "not_attached", "not_recording"),
}
# Subjects whose rows exist only when both records do: a side alone is then
# read from the whole row with the other side's values taken out (_one_side).
TWO_RECORD_ROWS = ("combat.block", "combat.refill")

# Where a card row holds its slots (card_measures unpacks these rows by place).
CARD_SLOTS = {"ph": (1,), "hd": (2, 3), "ap": (0,)}


class Stopped(Exception):
    """The caller's `stop` ended the judging before its last pair."""


# -- the 1v1 record of one pair ----------------------------------------------

def _slot(v, k: int, slot):
    """The 1v1 role of slot `v` in the pair (0, slot): 0, 1, -1 for unknown,
    or None for a third player. A value outside the record's slots raises."""
    if isinstance(v, bool) or not isinstance(v, int) or not -1 <= v <= k:
        raise ValueError("slot")
    if v < 1:
        return v
    return 1 if v == slot else None


def rebuild_combat(rec: dict, slot: int) -> dict:
    """The 1v1 combat record of this seat and its slot `slot` (1 to k), checked
    against the 1v1 layout. Raises on a record that does not hold it."""
    s, k = rec["s"], len(rec["o"])
    if not 1 <= slot <= k:
        raise ValueError("slot")
    o = rec["o"][slot - 1]
    amend = cbm.amended(s)
    out = {}
    for key in cbm.KEYS:
        if key in te.COMBAT_SPLIT:
            row = [None] * len(cbm.SPEC[key][1])
            for part, (name, places) in zip((s, o), te.COMBAT_SPLIT[key]):
                if len(part[name]) != len(places):
                    raise ValueError(name)
                for place, v in zip(places, part[name]):
                    row[place] = v
            out[key] = row
        elif key == "omit":
            out[key] = {name: s[key][name] + o[key][name] for name in cbm.OMIT_KEYS}
        else:
            out[key] = (s if key in te.COMBAT_SELF else o)[key]
    for key in cbm.added_keys(s):
        out[key] = te.combat_row(key, s, o)
    out["bsel"] = _bounce_rows(out, k, slot)
    for key in (cbm.DEATH_LISTS if amend else ()):
        out[key] = _death_rows(out, key, k, slot)
    cbm.check_record(out)
    return out


def _bounce_rows(out: dict, k: int, slot: int) -> list:
    """`bsel` for the pair: its target is a slot plus one (0: none). With
    several others, a row whose target is not the pair's other player holds
    the distance and sight of some other it does not name, so both read -1."""
    ix, rows = cbm.IX["bsel"], []
    for row in out["bsel"]:
        target = _slot(row[ix["target"]] - 1, k, slot)
        if target is None:
            out["omit"]["bsel"] += 1
            continue
        row = list(row)
        row[ix["target"]] = target + 1
        if k > 1 and target != 1:
            row[ix["d_other"]] = row[ix["los_other"]] = -1
        rows.append(row)
    return rows


def _death_rows(out: dict, key: str, k: int, slot: int) -> list:
    """An amended death list for the pair: its force senders are slots."""
    ix, rows = cbm.IX_A1[key], []
    places = [ix["f%d_snd" % (n + 1)] for n in range(cbm.FORCE_SLOTS)]
    for row in out[key]:
        row = list(row)
        for place in places:
            row[place] = _slot(row[place], k, slot)
        if any(row[place] is None for place in places):
            out["omit"][key] += 1
            continue
        rows.append(row)
    return rows


def rebuild_card(rec: dict, slot, uncounted=()) -> dict:
    """The 1v1 card record of this seat and its slot `slot` (1 to k), or with
    `slot` None of this seat alone; checked against the 1v1 layout. A schema 2
    row's added last value is dropped: the 1v1 layout has no place for it.
    Raises on a record that does not hold it."""
    k, schema = len(rec["held0"]) - 1, rec["schema"]
    if schema not in te.CARD_SCHEMAS or not (slot is None or 1 <= slot <= k):
        raise ValueError("schema or slot")
    out = {key: rec[key] for key in cm.W["keys"] if key not in cm.W["optional"] or key in rec}
    out["schema"] = cm.W["schema"]
    omit = out["omit"] = {name: rec["omit"][name] for name in cm.W["omit_keys"]}
    if len(rec["tot"]) != k + 1 or len(omit["held0"]) != k + 1:
        raise ValueError("slots")
    for key, empty in (("held0", None), ("tot", [0] * cm.WIDTH["tot"])):
        out[key] = [rec[key][0], empty if slot is None else rec[key][slot]]
    omit["held0"] = [omit["held0"][0], 0 if slot is None else omit["held0"][slot]]
    # The order of the first phase means nothing once a player is taken out.
    order = [_slot(v, k, slot) for v in rec["po"]]
    out["po"] = [] if None in order else order
    for key, places in CARD_SLOTS.items():
        rows = []
        for row in rec[key]:
            width = cm.WIDTH[key]
            if len(row) != width + (schema - 1 if key in ("ph", "hd") else 0):
                raise ValueError(key)
            row = list(row[:width])
            for place in places:
                row[place] = _slot(row[place], k, slot)
            if any(row[place] is None for place in places):
                omit[key] += 0 if key in uncounted else 1
                continue
            rows.append(row)
        out[key] = rows
    cm.check_record(out)
    return out


# -- one view of a pair, rule by rule -----------------------------------------

def _subjects(kind: str, records: list, rs, registry: dict) -> list:
    """Every row the rules of `kind` range over, as (subject, row context,
    the player the row names or None)."""
    if kind == "combat":
        subjects = cbm.combat_subjects(cbm.pair_view(records))

        def named(ctx):
            field = NAMED_BY.get(ctx.i[0])
            return None if field is None else ctx.row[field]
    else:
        view = cm.card_view(records, registry, None, rs.params.get(cm.WEIGHTS), None)
        subjects = cm.card_subjects(view)

        def named(ctx):
            subject, j = ctx.i
            if subject == "card.hand":
                return view["hands"][j][1]["dealer"]
            if subject == "card.pair":
                return view["pairs"][j][1]["dealer"]
            if subject == "card.record":
                return view["records"][j][1]["recorder"]
            if subject == "card.phase":
                row, meta = view["phases"][j]
                return view["facts"][row["b4.ph.recorder"]].player(meta["w"])
            return None
    return [(subject, ctx, named(ctx)) for subject, rows in subjects.items() for ctx in rows]


def _one_side(rows: list, side: str) -> list:
    """The two-record rows of a pair with only `side`'s values left in: the
    comparisons and the other side's values read None."""
    out = []
    for subject, ctx, who in rows:
        if subject not in TWO_RECORD_ROWS:
            continue
        row = {key: (None if key in SIDES and key != side or key.startswith("d_")
                     or key in ("clock", "frame_bound", "owner_only", "meas_only") else v)
               for key, v in ctx.row.items()}
        if "end" in row:
            at = SIDES.index(side)
            row["end"] = {name: tuple(v if i == at else None for i, v in enumerate(both))
                          for name, both in row["end"].items()}
        out.append((subject, cbm.CombatCtx(ctx.i, row, ctx.view), who))
    return out


def _tally(rows: list, listed: list, rs, swap: dict) -> dict:
    """Per listed rule: player -> [rows answered, rows fired, what they
    show], or None when the rule raised. The player None holds the rows that
    name nobody. `swap` maps each player of the pair to the other."""
    memo, out = {}, {}
    for rule, about, _need in listed:
        cells = out[rule.id] = {}
        try:
            for subject, ctx, who in rows:
                if subject != rule.subject:
                    continue
                verdict = rr.eval_pred(rule.when, ctx, memo, rs, None)
                if verdict is None:
                    continue
                who = who if who in swap else None
                if about == "partner":
                    who = swap.get(who)
                cell = cells.setdefault(who, [0, 0, []])
                cell[0] += 1
                if verdict is True:
                    cell[1] += 1
                    cell[-1].append({label: _plain(rr._measure_value(m, ctx, memo, rs))
                                     for label, m in rule.show})
        except Exception:                 # noqa: BLE001 -- one rule cannot stop another
            out[rule.id] = None
    return out


def _judge_pair(kind: str, pair: tuple, records: list, listed: list, rs, registry: dict,
                seen: dict, out: dict) -> None:
    """Add what one pair (or one record alone: `pair` ends in None) says to
    `seen`: (rule id, player) -> its cell."""
    a, b = pair
    swap = {a: b} if b is None else {a: b, b: a}
    rows = _subjects(kind, records, rs, registry)
    whole = _tally(rows, listed, rs, swap)
    alone = {r["seat"]: _tally(_subjects(kind, [r], rs, registry), listed, rs, swap)
             if len(records) > 1 else whole for r in records}
    sides = {side: _tally(_one_side(rows, side), listed, rs, swap) for side in SIDES}
    nothing = [0, 0, []]
    for rule, about, _need in listed:
        if any(t[rule.id] is None for t in [whole, *alone.values(), *sides.values()]):
            out["counts"]["rule_errors"] += 1
            out["faults"].append({"word": "rule.failed", "kind": kind, "rule": rule.id,
                                  "players": [p for p in pair if p is not None]})
            continue
        out["counts"]["unnamed"] += whole[rule.id].get(None, nothing)[1]
        for x, y in swap.items():
            answered, fired, shows = whole[rule.id].get(x, nothing)
            if not answered:
                continue
            if rule.subject in TWO_RECORD_ROWS:
                mine, theirs = SIDES if about == "owner" else reversed(SIDES)
                own, other = (sides[side][rule.id].get(x, nothing) for side in (mine, theirs))
            else:
                own, other = (alone.get(p, {}).get(rule.id, {}).get(x, nothing) for p in (x, y))
            cell = seen.setdefault((rule.id, x), {"asked": set(), "witnesses": set(), "own": False,
                                                  "own_asked": False, "items": []})
            cell["own_asked"] |= own[0] > 0
            if y is not None and (other[0] or answered > own[0]):
                cell["asked"].add(y)
            if not fired:
                continue
            cell["own"] |= own[1] > 0
            if y is not None and (other[1] or fired > own[1]):
                cell["witnesses"].add(y)
                cell["asked"].add(y)
            cell["items"] += [(y, show) for show in shows]


# -- the merge ------------------------------------------------------------------

def _turned(cells: dict, players: list, most) -> dict:
    """The seats whose record is the odd one for one rule: seat -> the
    players it alone fires at, when they are at least TURNED_LEAST and at
    least `most` of the players it could answer about."""
    out = {}
    for y in players:
        alone = [x for x, c in cells.items() if c["witnesses"] == {y} and not c["own"]]
        asked = [x for x, c in cells.items() if y in c["asked"]]
        if len(alone) >= TURNED_LEAST and len(alone) >= most * len(asked):
            out[y] = sorted(alone)
    return out


def _merge(kind: str, players: list, listed: list, seen: dict, most, out: dict) -> None:
    for rule, _about, need in listed:
        cells = {x: seen[rule.id, x] for x in players if (rule.id, x) in seen}
        turned = _turned(cells, players, most)
        for y, at in turned.items():
            out["faults"].append({"word": "seat.turned", "kind": kind, "rule": rule.id, "seat": y,
                                  "players": at})
        for x in players:
            c = cells.get(x)
            answer = {"kind": kind, "rule": rule.id, "player": x, "asked": [], "witnesses": [],
                      "own": False, "own_asked": False, "result": "not_run"}
            out["answers"].append(answer)
            if c is None:
                continue
            fired = bool(c["witnesses"]) or c["own"]
            answer.update(asked=sorted(c["asked"] - set(turned)), own=c["own"],
                          witnesses=sorted(c["witnesses"] - set(turned)), own_asked=c["own_asked"])
            if answer["witnesses"] or c["own"]:
                result = "finding" if len(answer["witnesses"]) >= need else "below_need"
            elif fired:
                result = "turned"
            else:
                result = "none" if answer["asked"] or c["own_asked"] else "not_run"
            answer["result"] = result
            if result in out["counts"]:
                out["counts"][result] += 1
            if result == "finding":
                kept = [it for it in c["items"] if it[0] not in turned] or c["items"]
                finding = {key: v for key, v in answer.items() if key != "result"}
                items = _items(kept)
                finding.update(rr._with_bounds({"items": [it["show"] for it in items]}), items=items)
                out["findings"].append(finding)


def _items(pairs: list) -> list:
    """Each distinct `show` once, in order of first appearance. A number that
    is only a lower bound is not the same as that number counted whole."""
    out = {}
    for partner, show in pairs:
        low = [label for label, v in show.items() if isinstance(v, rm.AtLeast)]
        it = out.setdefault(json.dumps([show, low], sort_keys=True), {"show": show, "with": [], "n": 0})
        it["n"] += 1
        if partner is not None and partner not in it["with"]:
            it["with"].append(partner)
    return list(out.values())


def _plain(v):
    """`v` as JSON data; a number that is not finite is None."""
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, dict):
        return {str(key): _plain(x) for key, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    if isinstance(v, (set, frozenset)):
        return sorted((_plain(x) for x in v), key=str)
    return str(v)


# -- the game -------------------------------------------------------------------

def _listed(rules, mode: str, rs, out: dict) -> dict:
    """kind -> [(rule, about, need)] for the entries of this mode. An entry
    that is not well formed, or names no flag rule of its kind in `rs`, runs
    nothing and leaves a fault word."""
    by_kind, taken = {kind: [] for kind in KINDS}, set()
    for entry in rules:
        if entry.get("mode") != mode:
            continue
        rule_id, kind = entry.get("rule_id"), entry.get("kind")
        about, need = entry.get("about"), entry.get("need")
        rule = rs.rule(rule_id) if rs is not None else None
        word = None
        if (kind not in KINDS or about not in ABOUT or isinstance(need, bool)
                or not isinstance(need, int) or need < 0 or rule_id in taken):
            word = "rule.entry"
        elif rule is None or rule.scope != kind or rule.effect != "flag":
            word = "rule.not_in_set"
        if word is not None:
            out["faults"].append({"word": word, "rule": _plain(rule_id)})
            continue
        taken.add(rule_id)
        by_kind[kind].append((rule, about, need))
    return {kind: sorted(rows, key=lambda row: row[0].id) for kind, rows in by_kind.items()}


def _take_records(records, out: dict) -> dict:
    """(kind, seat) -> record, and each player's record states in `out`."""
    state, taken = out["records"], {}
    for r in records:
        try:
            kind, seat = r["kind"], str(r["seat"])
            others = [None if x is None else str(x) for x in r["others"]]
            named = [x for x in others if x is not None]
            if kind not in KINDS:
                continue
            ok = len(set(named)) == len(named) and seat not in named
            entry = {"rec": r["rec"], "others": others, "ok": ok, "conflict": bool(r.get("conflict"))}
        except Exception:                 # noqa: BLE001 -- one record cannot stop the game
            out["faults"].append({"word": "record.unreadable"})
            continue
        if seat not in state:
            out["faults"].append({"word": "record.player", "kind": kind, "seat": seat})
        elif state[seat][kind] == "missing":
            state[seat][kind] = "given"
            taken[kind, seat] = entry
        else:
            state[seat][kind] = "twice"
            taken.pop((kind, seat), None)
    return taken


def _missing(players: list, absent, out: dict) -> None:
    """One entry per record that is not here, and their count by cause. A cause
    that is not a word of ABSENT reads `not_known` and leaves a fault word."""
    absent = absent if isinstance(absent, dict) else {}
    absent = {str(p): why for p, why in absent.items() if isinstance(why, dict)}
    for kind in KINDS:
        tally = out["counts"]["missing"][kind] = {}
        for p in players:
            if out["records"][p][kind] != "missing":
                continue
            cause = absent.get(p, {}).get(kind, "not_known")
            if not isinstance(cause, str) or cause not in ABSENT:
                out["faults"].append({"word": "absent.entry", "kind": kind, "player": p})
                cause = "not_known"
            out["missing"].append({"kind": kind, "player": p, "cause": cause,
                                   "possible": list(ABSENT[cause])})
            tally[cause] = tally.get(cause, 0) + 1


def _pair_record(taken: dict, kind: str, seat: str, other, uncounted, state: dict):
    """(`seat`'s record of the pair in the 1v1 form or None, why not or None).
    `other` None asks for the seat's card record alone."""
    entry = taken.get((kind, seat))
    if entry is None:
        return None, state[seat][kind]
    others = entry["others"]
    try:
        if not entry["ok"]:
            raise ValueError("others")
        rec = entry["rec"]
        if len(others) != (len(rec["o"]) if kind == "combat" else len(rec["held0"]) - 1):
            raise ValueError("others")
        if other is None:
            slot = 1 if len(others) == 1 else None
            other = others[0] if slot else None
        elif other in others:
            slot = others.index(other) + 1
        else:
            return None, "no_slot"
        built = (rebuild_combat(rec, slot) if kind == "combat"
                 else rebuild_card(rec, slot, uncounted))
    except Exception:                     # noqa: BLE001 -- one record cannot stop the game
        state[seat][kind] = "malformed"
        return None, "malformed"
    return {"seat": seat, "other": other, "rec": built, "conflict": entry["conflict"]}, None


def judge_game(mode, players, records, rs, rules, *, most, teams=None, registry=None,
               uncounted=(), one_sided=False, absent=None, stop=None) -> dict:
    """See the module text for the inputs and the output."""
    players = sorted({str(p) for p in players})
    out = {"mode": _plain(mode), "findings": [], "answers": [],
           "records": {p: {kind: "missing" for kind in KINDS} for p in players},
           "missing": [], "faults": [],
           "counts": {"below_need": 0, "turned": 0, "unnamed": 0, "rule_errors": 0, "missing": {}}}
    taken = _take_records(records, out)
    if mode not in MODES:
        out["faults"].append({"word": "mode"})
    elif not 1 < len(players) <= PLAYERS_MAX:
        out["faults"].append({"word": "players"})
    else:
        _missing(players, absent, out)
        teams = {str(p): team for p, team in (teams or {}).items()}
        for kind, listed in _listed(rules, mode, rs, out).items():
            if listed:
                seen = {}
                for pair in _pairs(kind, mode, players, teams, out):
                    if stop is not None and stop():
                        raise Stopped()
                    _one_pair(kind, pair, taken, listed, rs, registry or {}, uncounted, one_sided,
                              seen, out)
                _merge(kind, players, listed, seen, most, out)
    out["faults"].sort(key=lambda f: json.dumps(f, sort_keys=True))
    return out


def _pairs(kind: str, mode: str, players: list, teams: dict, out: dict) -> list:
    """The pairs of a kind. FFA card records hold only the sender's own hands,
    so each is judged alone. 2v2 combat pairs are opponents only."""
    if kind == "card" and mode == "ffa":
        return [(p, None) for p in players]
    pairs = list(itertools.combinations(players, 2))
    if kind == "combat" and mode == "2v2":
        unknown = [p for p in players if teams.get(p) is None]
        if unknown:
            out["faults"].append({"word": "team.unknown", "kind": kind, "players": unknown})
        pairs = [(a, b) for a, b in pairs
                 if a not in unknown and b not in unknown and teams[a] != teams[b]]
    return pairs


def _one_pair(kind, pair, taken, listed, rs, registry, uncounted, one_sided, seen, out) -> None:
    built, why = [], {}
    for seat, other in ((pair,) if pair[1] is None else (pair, pair[::-1])):
        rec, word = _pair_record(taken, kind, seat, other, uncounted, out["records"])
        if rec is None:
            why[seat] = word
        else:
            built.append(rec)
    names = [p for p in pair if p is not None]
    if why:
        judged = bool(built) and one_sided
        out["faults"].append({"word": "pair.one_sided" if judged else "pair.left_out", "kind": kind,
                              "players": names, "why": why})
        if not judged:
            return
    try:
        _judge_pair(kind, pair, built, listed, rs, registry, seen, out)
    except Exception:                     # noqa: BLE001 -- one pair cannot stop the game
        out["faults"].append({"word": "pair.failed", "kind": kind, "players": names})
