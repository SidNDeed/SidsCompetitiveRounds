"""One player's block timing events and aim numbers for one game, from the
stored combat records (REPORT-LEAD-1, R17; SIGNATURE-ASK-1 / -ANSWER-1).

ONE reader with two callers: the admin evidence report and the players'
Session report. It holds nothing only an admin may see: no verdict, no rule
word, no family table, no rule set. It imports combat_measures (the field
order and the cycle rebuild) and the database layer only; never
review_rules, never the verdict adapter.

The matching of a press to a contact (DESIGN-DELTA 9.4), one rule for both
callers: within ONE record, a contact at `tc` is matched to the press of the
same record whose start (its stamp `tb` plus its `press` offset) is NEAREST
in time, among the presses whose own recorded window length `len` is at
least the distance; a tie goes to the earlier press. offset = start - tc
(negative: pressed before the shot arrived). The block was active at the
contact when tb + open <= tc < tb + open + len. Every stamp is the server
clock's wrapping thirty-two-bit ms (combat_measures.wrap).
"""

from __future__ import annotations

import combat_measures as cm

LOADER_MATCHES_MAX = 24          # the session report's games
LOADER_ROWS_MAX = LOADER_MATCHES_MAX * cm.SEATS
PRESSES_MAX = 64                 # one per press that met a shot (b5_c's limit)
REACTION_MAX = 48
CYCLES_MAX = 160
HIST_BINS = 16
SOURCES = ("self", "meas", "both")

# The four aim sets of a record (combat_measures.A1_SETS order) and what each
# holds, relative to the record's own player (DESIGN-DELTA 9.5).
AIM_SETS = cm.A1_SETS
OWN_VOLLEY_SET = "a1s"           # the player's own volleys against the other player
OTHER_VOLLEY_SET = "a1m"         # the other player's volleys against this player

COMBAT_RECORDS_FOR_MATCHES_SQL = (
    "SELECT g.match_id, e.seat_player_id, e.other_player_id, e.payload, e.lists_purged_at "
    "FROM combat_games g "
    "JOIN matches m ON m.id = g.match_id "
    "JOIN combat_evidence e ON e.stable_game_key = g.stable_game_key "
    " AND LEAST(e.seat_player_id, e.other_player_id) = g.pair_lo "
    " AND GREATEST(e.seat_player_id, e.other_player_id) = g.pair_hi "
    " AND e.attach_key = m.photon_room_id "
    "WHERE g.match_id = ANY(CAST(:ids AS uuid[])) "
    "ORDER BY g.match_id, e.seat_player_id, e.received_at DESC, e.id DESC LIMIT CAST(:n AS integer)")


def _payload(v):
    import json
    return json.loads(v) if isinstance(v, (str, bytes)) else v


async def combat_records_for_matches(db, match_ids) -> dict:
    """{match id: [{"seat", "other", "rec", "purged"}]} for the compared records
    of each match's attached combat game (the records whose attach key is the
    match's room). A match with no attached game is absent. Read-only; at
    most LOADER_MATCHES_MAX matches; seats are players.id strings."""
    from sqlalchemy import text
    ids = [str(m) for m in list(match_ids)[:LOADER_MATCHES_MAX]]
    if not ids:
        return {}
    rows = (await db.execute(text(COMBAT_RECORDS_FOR_MATCHES_SQL),
                             {"ids": ids, "n": LOADER_ROWS_MAX})).mappings().all()
    out = {}
    for r in rows:
        out.setdefault(str(r["match_id"]), []).append(
            {"seat": str(r["seat_player_id"]), "other": str(r["other_player_id"]),
             "rec": _payload(r["payload"]), "purged": r["lists_purged_at"] is not None})
    return out


# -- the matching rule ---------------------------------------------------------------------

def _row(rec, key, e):
    ix = cm.IX[key]
    return {f: e[ix[f]] for f in ix}


def match_presses(presses, contacts):
    """The one matching rule. `presses`: [(start, open_at, length)], `contacts`:
    [tc]. Returns, per contact, the index of its matched press or None."""
    out = []
    for tc in contacts:
        best = None
        for j, (start, _open_at, length) in enumerate(presses):
            if length is None or length < 0:
                continue
            d = cm.wrap(start - tc)
            if abs(d) > length:
                continue
            if best is None or abs(d) < best[0] or (abs(d) == best[0] and d < best[1]):
                best = (abs(d), d, j)
        out.append(None if best is None else best[2])
    return out


def active_at(open_at, length, tc) -> bool:
    if length is None or length < 0:
        return False
    return 0 <= cm.wrap(tc - open_at) < length


# -- the builder ---------------------------------------------------------------------------

def _record_of(records, seat):
    for r in records:
        if str(r["seat"]) == str(seat):
            return r
    return None


def _state(r):
    if r is None:
        return "absent"
    rec = r.get("rec")
    if r.get("purged") or not isinstance(rec, dict) or "b5_s" not in rec:
        return "purged"
    return "present"


def _lane(rec, own, only_met):
    """Presses and contacts of one lane. own: the player's own record (b5_s
    against b5_c); else the other player's record about this player (its copy
    b5_o, start tb, open tb + open_c, window len_c, against its hits b5_h)."""
    if own:
        ps = [_row(rec, "b5_s", e) for e in rec["b5_s"]]
        presses = [(cm.wrap(p["tb"] + p["press"]), cm.wrap(p["tb"] + p["open"]), p["len"]) for p in ps]
        tcs = [_row(rec, "b5_c", e)["tc"] for e in rec["b5_c"]]
        cut = rec["omit"]["b5_s"] > 0 or rec["omit"]["b5_c"] > 0
    else:
        ps = [_row(rec, "b5_o", e) for e in rec["b5_o"]]
        presses = [(p["tb"], cm.wrap(p["tb"] + p["open_c"]), p["len_c"]) for p in ps]
        tcs = [_row(rec, "b5_h", e)["stamp"] for e in rec["b5_h"]]
        cut = rec["omit"]["b5_o"] > 0 or rec["omit"]["b5_h"] > 0
    matched = match_presses(presses, tcs)
    met = {}
    active = 0
    for tc, j in zip(tcs, matched):
        if j is None:
            continue
        start, open_at, length = presses[j]
        a = active_at(open_at, length, tc)
        active += 1 if a else 0
        entry = met.setdefault(j, {"tc": tc, "offset_ms": cm.wrap(start - tc), "active": a,
                                   "contacts": 0})
        entry["contacts"] += 1
    lines = sorted(met.values(), key=lambda m: m["tc"])[:PRESSES_MAX]
    out = {"cut": cut or len(met) > PRESSES_MAX,
           "contacts": {"listed": len(tcs), "active": active,
                        "no_press": sum(1 for j in matched if j is None)},
           "presses": [{"offset_ms": m["offset_ms"], "active": m["active"],
                        "contacts": m["contacts"]} for m in lines]}
    if not only_met:
        out["no_shot"] = [{"start": presses[j][0]} for j in range(len(presses)) if j not in met]
    return out


def _aim(rec, own):
    sets = dict(zip(AIM_SETS, rec["a1sum"]))
    key = OWN_VOLLEY_SET if own else OTHER_VOLLEY_SET
    s = sets.get(key)
    volley = None
    # As the day's figures (rec.a1sum): a set the collector marked incomplete is no chart.
    if s is not None and not {"a1sum", key} & set(cm.a1_marks(rec)):
        named = {f: s[cm.IX["a1sum"][f]] for f in cm.IX["a1sum"]}
        volley = {"n": named["n"], "mean": named["mean"], "sd": named["sd"],
                  "no_sight": named["no_sight"], "hist": list(rec[key])[:HIST_BINS]}
    lst = "rx_s" if own else "rx_o"
    # The reactions likewise: a list marked incomplete is not collected, and a mark on its first shots alone leaves those out.
    marks = cm.a1_marks(rec)
    collected = cm.has_rx(rec) and lst not in marks
    rows = []
    if collected:
        for e in rec[lst][:REACTION_MAX]:
            x = _row(rec, lst, e)
            rows.append({"aim_on": None if x["aim_on"] < 0 else x["aim_on"],
                         "first": None if x["first"] < 0 or lst + ".first" in marks else x["first"], "err": x["err"]})
    return {"volley": volley,
            "reaction": {"collected": collected, "omitted": rec["omit"][lst], "rows": rows}}


def _cycles(rec):
    out = []
    for group in rec["sh_s"][:CYCLES_MAX]:
        c = cm.rebuild_cycle(group, "s", rec["gun_s"], rec["omit"]["gun_s"])
        out.append({"units": c["units"], "vol": c["vol"], "mag": c["mag"], "regen": c["regen"],
                    "reload_ms": c["rl_g"] if c["rl_g"] is not None and c["rl_g"] >= 0 else None,
                    "complete": bool(c["complete"])})
    return out


def _one(records, subject, only_met, own):
    """One lane's answer. own: the subject's own record; else the other
    player's record (the copies its game made of the subject)."""
    if own:
        r = _record_of(records, subject)
    else:
        r = next((x for x in records if str(x.get("other")) == str(subject)
                  and str(x["seat"]) != str(subject)), None)
    state = _state(r)
    if state != "present":
        return {"record": state, "cut": False,
                "contacts": {"total": None, "listed": 0, "active": 0, "no_press": 0},
                "presses": [], "aim": {"volley": None,
                                       "reaction": {"collected": False, "omitted": 0, "rows": []}},
                "cycles": []}
    rec = r["rec"]
    lane = _lane(rec, own, only_met)
    tot = {f: rec["b5_tot"][cm.IX["b5_tot"][f]] for f in cm.IX["b5_tot"]}
    out = {"record": "present", "cut": lane["cut"],
           "contacts": dict(lane["contacts"], total=tot["contacts"] if own else None),
           "presses": lane["presses"], "aim": _aim(rec, own),
           "cycles": _cycles(rec) if own else []}
    if not only_met:
        out["no_shot"] = lane["no_shot"]
    return out


def player_block_aim(records, subject, *, only_met=False, source="self") -> dict:
    """One player's block timing events and aim numbers in one game.
    source "self": the subject's own record only; "meas": the other player's
    record about the subject; "both": {"self": ..., "meas": ...}. only_met:
    presses that met no shot are dropped from every number and not counted."""
    if source not in SOURCES:
        raise ValueError("source")
    if source == "both":
        return {"self": _one(records, subject, only_met, True),
                "meas": _one(records, subject, only_met, False)}
    return _one(records, subject, only_met, source == "self")
