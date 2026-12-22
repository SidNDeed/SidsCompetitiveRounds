"""The Cheats tab's play read of one player: how they block, aim, are dealt
cards and build, beside how many games that is known for. It is a picture of
play, not a verdict; only `findings_daily` speaks of checks.

admin_cheat_tab.py's route calls build_play after the same steps as the tab's
player read (the signature, the audit row, the read's snapshot and limits);
every statement here goes through that read's own runner
(admin_cheat_page._cp_rows), so the read's one deadline holds for all of them.

States. Every measure carries a state word:
  "ok"       measured, and it happened;
  "none"     measured, and it never happened (its numbers are true zeros);
  "missing"  not recorded: its numbers are null, never 0. `reason` always names
             the condition; `why` (`used_why` beside `used_state`, and so on)
             names the cause when stored data proves one for every game read,
             and is absent otherwise. Its words are the session report's:
    "nomod"  the player has never been seen with the mod (players.mod_seen_at
             and players.mod_version are NULL) and no build is on the game;
    "old"    the build on the game is from before the counter existed;
    "gone"   the record came, and its lists were removed after the keeping time
             (lists_purged_at);
    "lost"   the build on the game records it, and no record came.
             The build on a game is a record's header_mod_version, else
             matches.reporter_mod_version for the player who reported it. A
             fifth word of the session report, "mode", cannot occur: every game
             read here is a ranked 1v1.
Every measure names its own count of games beside `games_played`, because the
sources differ: right-click blocks come with the match report, the shots that
reached the player from the seat record, refused presses and aim from the
combat record, cards from the card record.

The games are the tab's own: the player's ranked 1v1 games that ended in the
window and stand (admin_cheat_page._PLAYER_WINDOW), the newest PL_GAMES_MAX of
them (`games_capped` says when there were more). A record is a game's by the
lane's own attachment, as _records_sql of that module states it. Two blocks
have another window and say so: `build.all_time`, and `findings_daily` (the
cheats read's fixed days). `luck` reads the per-day sums of the same UTC days;
those sums are kept per day, not per game, so a game invalidated later is
still in them.
"""

from __future__ import annotations

import json as _pl_json
import re as _pl_re

import admin_cheat_page as _pl_cp
import aim_normal as _pl_an
import card_measures as _pl_card
import combat_measures as _pl_combat

PL_GAMES_MAX = 1000           # the newest window games read
PL_CARD_NAMES_MAX = 500       # distinct card names of one player's picks
PL_INT_MAX = 2 ** 53          # a larger stored count is not a count

PL_OK, PL_NONE, PL_MISSING = "ok", "none", "missing"
PL_SEATS = ("self", "other")  # whose record it is: the player's own, the opponent's
# The first release whose client sends each: the report's own counters, the three records.
PL_FIRST = {"used": (1, 30, 0), "seat": (1, 41, 0), "combat": (1, 41, 0), "card": (1, 41, 0)}
PL_RARITIES = tuple(_pl_card.RARITIES)
PL_TIERS = PL_RARITIES + ("unknown",)


PL_GAMES_SQL = ("WITH " + _pl_cp._PLAYER_WINDOW + """
SELECT m.id, (m.ended_at AT TIME ZONE 'UTC')::date AS day,
       CASE WHEN m.player1_id = CAST(:pid AS uuid) THEN m.p1_blocks_activated
            ELSE m.p2_blocks_activated END used,
       count(*) OVER () total
  FROM matches m WHERE m.id IN (SELECT id FROM pm)
 ORDER BY m.ended_at DESC, m.id LIMIT CAST(:lim AS int)""")

# Both players of each game: ever seen with the mod, and the build the report itself names.
PL_BUILDS_SQL = """
SELECT m.id AS match_id, (p.id = CAST(:pid AS uuid)) own,
       (p.mod_seen_at IS NOT NULL OR p.mod_version IS NOT NULL OR p.deleted_at IS NOT NULL) seen,
       CASE WHEN m.reported_by = p.id THEN m.reporter_mod_version END ver
  FROM matches m JOIN players p ON p.id IN (m.player1_id, m.player2_id)
 WHERE m.id = ANY(CAST(:ids AS uuid[]))
 ORDER BY m.id, p.id LIMIT CAST(:lim AS int)"""

# One record per game (the newest received, should a game hold more than one).
PL_SHOTS_SQL = """
SELECT DISTINCT ON (g.match_id) g.match_id, CAST(e.payload->'imp' AS text) imp, e.header_mod_version ver
  FROM seat_evidence e
  JOIN seat_evidence_games g ON g.stable_game_key = e.stable_game_key
   AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id)
   AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id)
  JOIN matches m ON m.id = g.match_id AND m.photon_room_id = e.attach_key
   AND e.seat_player_id IN (m.player1_id, m.player2_id) AND e.other_player_id IN (m.player1_id, m.player2_id)
 WHERE e.seat_player_id = CAST(:pid AS uuid) AND g.match_id = ANY(CAST(:ids AS uuid[]))
 ORDER BY g.match_id, e.received_at DESC, e.id DESC LIMIT CAST(:lim AS int)"""

PL_COMBAT_SQL = """
SELECT DISTINCT ON (g.match_id) g.match_id, e.consts_version cv, e.header_mod_version ver,
       (e.lists_purged_at IS NOT NULL) purged,
       CAST(e.payload->'caps' AS text) caps, CAST(e.payload->'drop' AS text) lost,
       CAST(e.payload->'a1s' AS text) hist, CAST(e.payload->'a1sum'->0 AS text) summed,
       CAST(e.payload->'gun_s' AS text) guns, CAST(e.payload->'b5_tot' AS text) blocks
  FROM combat_evidence e
  JOIN combat_games g ON g.stable_game_key = e.stable_game_key
   AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id)
   AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id)
  JOIN matches m ON m.id = g.match_id AND m.photon_room_id = e.attach_key
   AND e.seat_player_id IN (m.player1_id, m.player2_id) AND e.other_player_id IN (m.player1_id, m.player2_id)
 WHERE e.seat_player_id = CAST(:pid AS uuid) AND g.match_id = ANY(CAST(:ids AS uuid[]))
 ORDER BY g.match_id, e.received_at DESC, e.id DESC LIMIT CAST(:lim AS int)"""

# Both seats' records of a game: `own` true for the player's own.
PL_HANDS_SQL = """
SELECT DISTINCT ON (g.match_id, e.seat_player_id) g.match_id,
       (e.seat_player_id = CAST(:pid AS uuid)) own, e.header_mod_version ver,
       (e.lists_purged_at IS NOT NULL) purged, CAST(e.payload->'hd' AS text) hands, CAST(e.payload->'cards' AS text) cards,
       CAST(e.payload->'omit' AS text) omitted, CAST(e.payload->'inc' AS text) inc
  FROM card_games g
  JOIN card_evidence e ON e.stable_game_key = g.stable_game_key
   AND LEAST(e.seat_player_id, e.other_player_id) = g.pair_lo
   AND GREATEST(e.seat_player_id, e.other_player_id) = g.pair_hi
  JOIN matches m ON m.id = g.match_id AND m.photon_room_id = e.attach_key
   AND e.seat_player_id IN (m.player1_id, m.player2_id) AND e.other_player_id IN (m.player1_id, m.player2_id)
 WHERE CAST(:pid AS uuid) IN (e.seat_player_id, e.other_player_id)
   AND g.match_id = ANY(CAST(:ids AS uuid[]))
 ORDER BY g.match_id, e.seat_player_id, e.received_at DESC, e.id DESC LIMIT CAST(:lim AS int)"""

PL_TAKEN_SQL = """
SELECT mc.match_id, mc.card_rarity rarity, count(*) n
  FROM match_cards mc
 WHERE mc.player_id = CAST(:pid AS uuid) AND mc.match_id = ANY(CAST(:ids AS uuid[]))
 GROUP BY mc.match_id, mc.card_rarity
 ORDER BY mc.match_id, mc.card_rarity LIMIT CAST(:lim AS int)"""

PL_LUCK_SQL = """
SELECT d.source, sum(d.games) games, sum(d.hands) hands, sum(d.slots) slots, sum(d.notrun_hands) notrun,
       sum(d.obs_common) obs_common, sum(d.obs_uncommon) obs_uncommon, sum(d.obs_rare) obs_rare,
       sum(d.exp_common) exp_common, sum(d.exp_uncommon) exp_uncommon, sum(d.exp_rare) exp_rare,
       sum(d.var_common) var_common, sum(d.var_uncommon) var_uncommon, sum(d.var_rare) var_rare
  FROM card_player_daily d
 WHERE d.subject_player_id = CAST(:pid AS uuid) AND d.rules_rev = CAST(:rev AS varchar)
   AND d.day >= CAST(:d0 AS date) AND d.day <= CAST(:d1 AS date)
 GROUP BY d.source ORDER BY d.source LIMIT CAST(:lim AS int)"""

# The picks of every game that counts for the public build picture (ranked, not
# invalidated), and of them those of the window.
PL_BUILD_SQL = """
SELECT mc.card_name, count(*) n_all, count(*) FILTER (WHERE """ + _pl_cp.WINDOW_GAME + """) n_window
  FROM match_cards mc JOIN matches m ON m.id = mc.match_id
 WHERE mc.player_id = CAST(:pid AS uuid) AND m.is_ranked IS TRUE AND m.invalidated_at IS NULL
 GROUP BY mc.card_name ORDER BY count(*) DESC, mc.card_name LIMIT CAST(:lim AS int)"""


# -- stored values ------------------------------------------------------------------

def _pl_load(raw):
    """A json column read as text; None for one that is absent."""
    return _pl_json.loads(raw) if isinstance(raw, str) else None


def _pl_count(v):
    """`v` when it is a stored count, else None."""
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= PL_INT_MAX else None


def _pl_counts(raw, width):
    """A json row of `width` counts, or None when it is absent or not that."""
    v = _pl_load(raw)
    if not isinstance(v, list) or len(v) != width or any(_pl_count(x) is None for x in v):
        return None
    return v


def pl_state(games, happened):
    """The state of a measure known for `games` games."""
    if not games:
        return PL_MISSING
    return PL_OK if happened else PL_NONE


def _pl_reason(state, games_played, word="not_recorded"):
    if state != PL_MISSING:
        return None
    return word if games_played else "no_games"


# -- why a measure is missing ---------------------------------------------------------

def _pl_version(v):
    """A stored build as a tuple; None for one that is absent or not three or four dotted numbers."""
    return tuple(int(x) for x in v.split(".")) if v and _pl_re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6}){2,3}", v) else None


def pl_cause(first, seen, version, came, purged=False):
    """The proved cause for ONE game and one seat, or None. `version`: the build
    on the game; `came`: a record of the measure's own lane is there. The words
    are tried in this order."""
    if version is None and not came and not seen:
        return "nomod"
    if version is not None and version < first:
        return "old"
    if came:
        return "gone" if purged else None
    return "lost" if version is not None else None


def pl_one_word(words):
    """The cause of a whole part: the word when every game gives the same one."""
    ws = set(words)
    return ws.pop() if len(ws) == 1 else None


def pl_causes(games, builds, shots, combat, hands):
    """{measure: {game id: word or None}}; the card measures per seat."""
    ver, seen = {}, {}
    for r in builds:
        seen[r["match_id"], r["own"]] = r["seen"]
        ver[r["match_id"], r["own"]] = _pl_version(r["ver"])
    cards = {(r["match_id"], r["own"]): r for r in hands}
    shot_of, combat_of = {r["match_id"]: r for r in shots}, {r["match_id"]: r for r in combat}
    for key, r in [((m, True), r) for d in (shot_of, combat_of) for m, r in d.items()] + list(cards.items()):
        ver[key] = _pl_version(r["ver"]) or ver.get(key)
    out = {k: {} for k in ("used", "shots", "refused", "aim", "gun") + PL_SEATS}
    for g in games:
        m = g["id"]
        s, v = seen.get((m, True), True), ver.get((m, True))
        out["used"][m] = pl_cause(PL_FIRST["used"], s, v, False)
        out["shots"][m] = pl_cause(PL_FIRST["seat"], s, v, m in shot_of)
        c = combat_of.get(m)
        out["refused"][m] = out["aim"][m] = pl_cause(PL_FIRST["combat"], s, v, c is not None)
        out["gun"][m] = pl_cause(PL_FIRST["combat"], s, v, c is not None, bool(c and c["purged"]))
        for seat in PL_SEATS:
            k = (m, seat == "self")
            out[seat][m] = pl_cause(PL_FIRST["card"], seen.get(k, True), ver.get(k), k in cards,
                                    bool(k in cards and cards[k]["purged"]))
    return out


def _pl_why(part, state_key, words):
    """Set the `why` key beside `state_key` when that state is missing and the cause is proved."""
    word = pl_one_word(words) if part[state_key] == PL_MISSING else None
    if word is not None:
        part[state_key[:-len("state")] + "why"] = word


# -- blocking -----------------------------------------------------------------------

def _pl_block_sums(games, shots, refused, causes):
    """The block measures over `games`: `used` right-click blocks; `faced` and
    `absorbed`, the shots that reached the player and those a block of any kind
    took; `refused`, block presses while the block was not ready."""
    used = [g["used"] for g in games if _pl_count(g["used"]) is not None]
    hit = [shots[g["id"]] for g in games if g["id"] in shots]
    ref = [refused[g["id"]] for g in games if g["id"] in refused]
    out = {"games_played": len(games)}
    out.update(used_state=pl_state(len(used), sum(used)), used=sum(used) if used else None,
               used_games=len(used))
    faced = sum(h[0] for h in hit)
    out.update(shots_state=pl_state(len(hit), faced), faced=faced if hit else None,
               absorbed=sum(h[1] for h in hit) if hit else None, shots_games=len(hit))
    out.update(refused_state=pl_state(len(ref), sum(ref)), refused=sum(ref) if ref else None,
               refused_games=len(ref))
    for k in ("used", "shots", "refused"):
        out[k + "_reason"] = _pl_reason(out[k + "_state"], len(games))
        _pl_why(out, k + "_state", [causes.get(k, {}).get(g["id"]) for g in games])
    return out


def pl_blocking(games, day_list, shots, refused, causes=None):
    """The window's sums and one row per UTC day of `day_list`, oldest first."""
    by_day = {}
    for g in games:
        by_day.setdefault(g["day"], []).append(g)
    causes = causes or {}
    return {"total": _pl_block_sums(games, shots, refused, causes),
            "daily": [dict({"day": d.isoformat()}, **_pl_block_sums(by_day.get(d, []), shots, refused, causes))
                      for d in day_list]}


# -- aim ----------------------------------------------------------------------------

_PL_AIM_WIDTH = len(_pl_combat.SPEC["a1sum"][2])
_PL_AIM_N, _PL_AIM_NO_SIGHT = _pl_combat.IX["a1sum"]["n"], _pl_combat.IX["a1sum"]["no_sight"]
_PL_REFUSED = _pl_combat.IX["b5_tot"]["own_refused"]
_PL_GUN_SPREAD, _PL_GUN_WIDTH = _pl_combat.GUN["spr"], len(_pl_combat.GUN)


def _pl_aim_lost(row):
    """True when the record says it lost inputs of the player's own aim set
    (combat_measures' marks): its histogram is then a part, and is not added."""
    caps = _pl_load(row["caps"])
    if not _pl_combat.amended({"caps": caps}):
        return False
    lost = _pl_load(row["lost"])
    if not isinstance(lost, list) or len(lost) != len(_pl_combat.DROP_FIELDS):
        return True
    return any(n and "a1s" in _pl_combat.A1_MARKS[f] for f, n in zip(_pl_combat.DROP_FIELDS, lost))


def _pl_middle(values):
    """The lower middle: always an observed value; None when empty."""
    xs = sorted(values)
    return xs[(len(xs) - 1) // 2] if xs else None


def pl_aim(games_played, rows, causes=None):
    """The summed histogram of the player's own volleys. Only games of ONE
    measurement version are added, the newest among the records; the games of
    another version and those whose record is a part are counted beside it."""
    versions = {r["cv"] for r in rows}
    cv = max(versions) if versions else None
    hist, volleys, no_sight, spreads, n_games, partial = [0] * _pl_an.AN_BINS, 0, 0, [], 0, 0
    for r in rows:
        if r["cv"] != cv:
            continue
        h = _pl_counts(r["hist"], _pl_an.AN_BINS)
        s = _pl_load(r["summed"])
        whole = isinstance(s, list) and len(s) == _PL_AIM_WIDTH and _pl_count(s[_PL_AIM_N]) is not None \
            and _pl_count(s[_PL_AIM_NO_SIGHT]) is not None
        if h is None or not whole or _pl_aim_lost(r):
            partial += 1
            continue
        n_games += 1
        hist = [a + b for a, b in zip(hist, h)]
        volleys += s[_PL_AIM_N]
        no_sight += s[_PL_AIM_NO_SIGHT]
        for e in _pl_load(r["guns"]) or ():
            spr = e[_PL_GUN_SPREAD] if isinstance(e, list) and len(e) == _PL_GUN_WIDTH else None
            if _pl_count(spr) is not None:
                spreads.append(spr)
    state = pl_state(n_games, volleys)
    lacks = "record_partial" if partial else "not_recorded"
    known, ok = state != PL_MISSING, state == PL_OK
    # the gun's own spread is a list of the record, and leaves it before the histogram does
    g_state, causes = PL_OK if spreads else PL_MISSING, causes or {}
    out = {"state": state,
            "reason": _pl_reason(state, games_played, lacks),
            "consts_version": cv, "games_played": games_played, "games_recorded": n_games,
            "games_partial": partial, "games_other_version": sum(1 for r in rows if r["cv"] != cv),
            "volleys": volleys if known else None, "edges_mrad": list(_pl_an.AN_EDGES),
            "hist": hist if known else None,
            "no_sight": no_sight if known else None,
            "no_sight_share": round(no_sight / volleys, 4) if ok else None,
            "middle_mrad": _pl_an.an_hist_bound(hist, 0.5) if ok else None,
            "bound80_mrad": _pl_an.an_hist_bound(hist, 0.8) if ok else None,
            "gun_state": g_state, "gun_reason": _pl_reason(g_state, games_played, lacks if state == PL_MISSING else "not_recorded"),
            "gun_spread_mrad": _pl_middle(spreads), "gun_points": len(spreads)}
    _pl_why(out, "state", causes.get("aim", {}).values())
    _pl_why(out, "gun_state", causes.get("gun", {}).values())
    return out


# -- cards --------------------------------------------------------------------------

def pl_luck_seat(row, listed=False):
    """One seat's part: per rarity the cards seen, and the mean and variance
    the loaded weights give for the same hands. `listed`: a record of this
    seat is there with its lists; with no sum under the loaded rule set the
    reason is then "not_weighed" (not worked through yet, a list of it was
    cut, or no weights for its deal profile), never "not_recorded"."""
    row = row or {}
    hands, notrun = int(row.get("hands") or 0), int(row.get("notrun") or 0)
    if not hands:
        return {"state": PL_MISSING, "reason": "hands_not_run" if notrun else "not_weighed" if listed else "not_recorded",
                "games": None, "hands": None, "slots": None, "hands_not_run": notrun if notrun else None,
                "rarities": []}
    fix = _pl_card.W["fixed_point"]
    return {"state": PL_OK, "reason": None, "games": int(row["games"]), "hands": hands,
            "slots": int(row["slots"]), "hands_not_run": notrun,
            "rarities": [{"rarity": r, "observed": int(row["obs_" + r]), "expected": int(row["exp_" + r]) / fix,
                          "variance": int(row["var_" + r]) / fix} for r in PL_RARITIES]}


async def _pl_luck(db, pid, rules_state, rs, day_list, causes, hand_rows):
    """Self and other-seat records apart, never added: the same hand can stand
    in both."""
    reason = None
    if rs is None:
        reason = "rules_" + rules_state
    elif not rs.params.get(_pl_card.WEIGHTS):
        reason = "no_weights"
    if reason is not None:
        return {"state": PL_MISSING, "reason": reason,
                **{seat: dict(pl_luck_seat(None), reason=reason) for seat in PL_SEATS}}
    rows = {r["source"]: r for r in await _pl_cp._cp_rows(db, PL_LUCK_SQL, {
        "pid": pid, "rev": rs.rev, "d0": day_list[0], "d1": day_list[-1], "lim": len(PL_SEATS)})}
    listed = {r["own"] for r in hand_rows if not r["purged"]}
    out = {"self": pl_luck_seat(rows.get(_pl_card.WORD["self"]), True in listed),
           "other": pl_luck_seat(rows.get(_pl_card.WORD["meas"]), False in listed)}
    for seat in PL_SEATS:
        if out[seat]["reason"] == "not_recorded":
            _pl_why(out[seat], "state", causes[seat].values())
    first = next((out[s] for s in PL_SEATS if out[s]["state"] == PL_OK), out["self"])
    return dict({k: first[k] for k in ("state", "reason", "why") if k in first}, **out)


def _pl_hands_of(row):
    """(hands, cards shown per tier, partial) of the player's hands in one
    record, or None when the record holds none. A hand is the player's by its
    role: 0 in their own record, 1 in the opponent's."""
    hands, cards = _pl_load(row["hands"]), _pl_load(row["cards"])
    if not isinstance(hands, list) or not isinstance(cards, list):
        return None
    tier = {c[0]: PL_RARITIES[c[2]] for c in cards if _pl_count(c[2]) is not None and c[2] < len(PL_RARITIES)}
    role, n, shown = 0 if row["own"] else 1, 0, dict.fromkeys(PL_TIERS, 0)
    for e in hands:
        f = _pl_card._hand_fields(e)
        if f["w"] != role:
            continue
        n += 1
        for ix in f["sl"]:
            shown[tier.get(ix, "unknown")] += 1
    omitted, inc = _pl_load(row["omitted"]), _pl_load(row["inc"])
    # hands left out, cards of a hand left out, or a collector that missed something, the first pick included
    partial = any((omitted or {}).get(k) for k in ("hd", "sl")) or bool((inc or 0) & _pl_card.INC["all"])
    return (n, shown, partial) if n else None


def pl_offers(games_played, hand_rows, taken_rows, causes=None):
    """Per seat: the cards of the player's hands by rarity, and the cards the
    match report says they took in the SAME games."""
    taken = {}
    for r in taken_rows:
        t = taken.setdefault(r["match_id"], dict.fromkeys(PL_TIERS, 0))
        word = (r["rarity"] or "").lower()
        t[word if word in PL_RARITIES else "unknown"] += int(r["n"])
    out = {"games_played": games_played}
    for seat in PL_SEATS:
        got = {}
        for r in hand_rows:
            try:
                h = _pl_hands_of(r) if r["own"] == (seat == "self") else None
            except (TypeError, LookupError, ValueError, AttributeError):
                h = None                    # a record of another shape: its hands are not recorded
            if h is not None:
                got[r["match_id"]] = h
        both = [taken[m] for m in got if m in taken]
        shown = {t: sum(h[1][t] for h in got.values()) for t in PL_TIERS}
        took = {t: sum(x[t] for x in both) for t in PL_TIERS}
        s_state, t_state = pl_state(len(got), sum(shown.values())), pl_state(len(both), sum(took.values()))
        out[seat] = {
            "shown_state": s_state, "shown_reason": _pl_reason(s_state, games_played),
            "shown_games": len(got), "shown_games_partial": sum(1 for h in got.values() if h[2]),
            "hands": sum(h[0] for h in got.values()) if got else None,
            "cards_shown": sum(shown.values()) if got else None,
            "taken_state": t_state, "taken_reason": _pl_reason(t_state, games_played, "not_recorded" if got else "no_hands"),
            "taken_games": len(both), "cards_taken": sum(took.values()) if both else None,
            "rarities": [{"rarity": t, "shown": shown[t] if got else None, "taken": took[t] if both else None}
                         for t in PL_TIERS] if got else []}
        _pl_why(out[seat], "shown_state", (causes or {}).get(seat, {}).values())
    return out


def pl_build(rows):
    """The public build picture's own buckets (main._build_bucket_counts), over
    the window and over every ranked game."""
    from main import BUILD_TYPE_BUCKETS, _build_bucket_counts    # late import: main mounts this read
    out = {"buckets": list(BUILD_TYPE_BUCKETS)}
    for key, col in (("window", "n_window"), ("all_time", "n_all")):
        picks = {r["card_name"]: int(r[col]) for r in rows if r[col]}
        counts = _build_bucket_counts(picks)
        out[key] = {"state": PL_OK if picks else PL_MISSING, "reason": None if picks else "not_recorded",
                    "total_picks": sum(picks.values()) if picks else None,
                    "counts": [counts[b] for b in BUILD_TYPE_BUCKETS] if picks else None}
    return out


# -- findings per day ---------------------------------------------------------------

async def _pl_findings_daily(db, pid, steam, rules_state, rs, now):
    """The cheats read's daily series, for this player: per counted check, its
    findings per UTC day of the game over BOUNDS["DAILY_DAYS"] days, oldest
    first. A finding that names the other player is not this player's, as in
    the player read."""
    n_days = _pl_cp.BOUNDS["DAILY_DAYS"]
    days = [d.isoformat() for d in reversed(_pl_cp._day_list(n_days, now))]
    out = {"state": PL_MISSING, "reason": None, "days": days, "games_judged": None, "findings": None,
           "partial": False, "checks": []}
    if rs is None:
        return dict(out, reason="rules_" + rules_state)
    rules = {r.id: r for r in rs.rules}
    since = _pl_cp._since(n_days, now)
    sit = await _pl_cp.sitting_base(db, rules, since, now, pid)
    binds = dict(_pl_cp.base_binds(rules, sit=sit), pid=pid, since=since, now=now, rev=rs.rev)
    judged = {r["lane"]: int(r["n"] or 0) for r in await _pl_cp._cp_rows(db, _pl_cp.PLAYER_GAMES_SQL, binds)}
    if not judged.get("all"):
        return dict(out, reason="not_judged" if judged.get("games") else "no_games")
    scan = _pl_cp.BOUNDS["SITTING_SCAN"]
    rows = await _pl_cp._cp_rows(db, _pl_cp.PLAYER_FINDINGS_SQL, dict(binds, lim=scan + 1))
    checks, at = {}, {d: i for i, d in enumerate(days)}
    for it in await _pl_cp._finding_items(db, rows[:scan], rules, rs):
        rule = rules.get(it["check"]["rule_id"])
        if rule is None or rule.effect != "flag" or not it["game"] or _pl_cp._class_of(it, steam) is None:
            continue
        c = checks.setdefault(rule.id, {"rule_id": rule.id, "label": it["check"]["label"],
                                        "cheat": it["check"]["cheat"], "daily": [0] * n_days})
        c["daily"][at[it["game"]["ended_at"][:10]]] += 1
    total = sum(sum(c["daily"]) for c in checks.values())
    return dict(out, state=PL_OK if total else PL_NONE, games_judged=judged["all"], findings=total,
                partial=len(rows) > scan, checks=[checks[k] for k in sorted(checks)])


# -- /play --------------------------------------------------------------------------

async def build_play(db, args, now=None):
    """`args`: the handler's own cp_args values (the steam id and the window)."""
    now = now or _pl_cp._cp_now()
    steam, days = args["id"], args["days"]
    p = await _pl_cp._cp_player_id(db, steam)
    pid = str(p["id"])
    word, rs, _why = _pl_cp.loaded_rules()
    rules_state, rev = _pl_cp.rules_words(word, rs)
    day_list = list(reversed(_pl_cp._day_list(days, now)))
    window = {"pid": pid, "since": _pl_cp._since(days, now), "now": now}
    games = await _pl_cp._cp_rows(db, PL_GAMES_SQL, dict(window, lim=PL_GAMES_MAX))
    played = int(games[0]["total"]) if games else 0
    # `read`: the games every measure below is out of (games_played of each block)
    read, mine = len(games), {"pid": pid, "ids": [str(g["id"]) for g in games]}
    shot_rows, combat, hands, taken, builds = [], [], [], [], []
    if games:
        builds = await _pl_cp._cp_rows(db, PL_BUILDS_SQL, dict(mine, lim=read * len(PL_SEATS)))
        shot_rows = await _pl_cp._cp_rows(db, PL_SHOTS_SQL, dict(mine, lim=read))
        combat = await _pl_cp._cp_rows(db, PL_COMBAT_SQL, dict(mine, lim=read))
        hands = await _pl_cp._cp_rows(db, PL_HANDS_SQL, dict(mine, lim=read * len(PL_SEATS)))
        # a game's picks fall in at most one row per stored rarity word
        taken = await _pl_cp._cp_rows(db, PL_TAKEN_SQL, dict(mine, lim=read * 8))
    shots = {r["match_id"]: i for r in shot_rows for i in [_pl_counts(r["imp"], 3)] if i is not None}
    causes = pl_causes(games, builds, shot_rows, combat, hands)
    refused = {r["match_id"]: b[_PL_REFUSED] for r in combat
               for b in [_pl_counts(r["blocks"], len(_pl_combat.IX["b5_tot"]))] if b is not None}
    aim = pl_aim(read, combat, causes)
    # no record of the player's own aim, no version to compare it in
    aim["aim_normal"] = (await _pl_an.aim_normal(db, aim["consts_version"], day_list[-1], rows=_pl_cp._cp_rows)
                         if aim["consts_version"] is not None else _pl_an.an_missing(None, "not_recorded"))
    body = {"generated_at": _pl_cp._ae._iso(now), "rules_state": rules_state, "rules_rev": rev, "days": days,
            "mode": "ranked_1v1", "player": {"steam_id": steam, "name": _pl_cp._cp_name(p["display_name"])},
            "games_played": played, "games_read": read, "games_capped": played > read,
            "blocking": pl_blocking(games, day_list, shots, refused, causes),
            "aim": aim,
            "luck": await _pl_luck(db, pid, rules_state, rs, day_list, causes, hands),
            "offers_vs_taken": pl_offers(read, hands, taken, causes),
            "build": pl_build(await _pl_cp._cp_rows(db, PL_BUILD_SQL, dict(window, lim=PL_CARD_NAMES_MAX))),
            "findings_daily": await _pl_findings_daily(db, pid, steam, rules_state, rs, now)}
    return _pl_cp.cp_whole(db, body)
