"""How both players played in ONE game: the key `play` of the Cheats tab's game
read. A picture of play beside the findings, not a verdict; no finding and no
check is read here.

admin_cheat_tab.py's game route calls cgp_with_play on the body that
admin_cheat_page.build_game made, inside the same read: every statement goes
through that read's own runner (admin_cheat_page._cp_rows), so its one deadline
holds for all of them, and has a limit of its own inside it
(admin_cheat_play._pl_one_run). They run in a savepoint: a part that fails or
runs out of time is `state` "missing", `reason` "not_read", and the rest of the
answer stands. Each statement reads this one game. The rules for the
states ("ok", "none", "missing" with `reason` and, where stored data proves
one, `why`) and the arithmetic are the play read's own (admin_cheat_play.py);
a value that is not recorded is null, never 0.

Only a ranked 1v1 has these records: any other game answers `state` "missing",
`reason` "not_ranked" and nothing else.

Where the values come from: bullets, right-click blocks, seconds in the fight
and ping from the match row; the shots that reached a player and the times of
that player's blocks from the player's own seat record; refused presses and
aim from the player's own combat record; the luck of the hands from card_contrib,
the sums the card lane stores per game; the kind of build from the picks of the
match report; the rounds from the match row's line of points. `usual` is the
range over single games of all players (admin_cheat_play.pl_games_usual), the
LAST read of the page.
"""

from __future__ import annotations

import admin_cheat_page as _cgp_cp
import admin_cheat_play as _cgp_pl
import aim_normal as _cgp_an
import play_why as _cgp_pw
from schemas import sample_stream_out as _sample_out, sample_values  # the one rule of a stored line: all of it or none

CGP_BLOCK_KINDS = ("own", "effects", "echo", "other")
CGP_KIND_OF = {0: 0, 1: 1, 3: 2}        # the record's kind of a block -> its place in CGP_BLOCK_KINDS
CGP_ECHO = 3
CGP_ROUND = 2                           # a round won counts this much in the line of points
CGP_PICKS_MAX = 200                     # the card names of both players together

CGP_MATCH_SQL = """
SELECT m.id, m.is_ranked, m.player1_id, m.player2_id, m.p1_rounds_won, m.p2_rounds_won, m.reporter_mod_version ver,
       m.p1_bullets_fired, m.p1_bullets_hit, m.p1_active_seconds, m.p1_blocks_activated,
       m.p1_ping_avg, m.p1_ping_max, m.p1_ping_timeline,
       m.p2_bullets_fired, m.p2_bullets_hit, m.p2_active_seconds, m.p2_blocks_activated,
       m.p2_ping_avg, m.p2_ping_max, m.p2_ping_timeline, m.point_timeline, m.point_times
  FROM matches m WHERE m.id = CAST(:id AS uuid)"""

# Both players' newest seat records of the game, attached as admin_cheat_play.PL_SHOTS_SQL attaches
# them, with the list of the player's own blocks. `own` true for :pid's.
CGP_SEAT_SQL = """
SELECT DISTINCT ON (g.match_id, e.seat_player_id) g.match_id, (e.seat_player_id = CAST(:pid AS uuid)) own,
       (e.lists_purged_at IS NOT NULL) purged, CAST(e.payload->'imp' AS text) imp, e.payload->>'other_build' told,
       CAST(e.payload->'blk_sent' AS text) blocks, e.payload->'omit'->>'blk_sent' cut
  FROM matches m
  JOIN seat_evidence e ON e.attach_key = m.photon_room_id
   AND e.seat_player_id IN (m.player1_id, m.player2_id) AND e.other_player_id IN (m.player1_id, m.player2_id)
  JOIN seat_evidence_games g ON g.match_id = m.id AND g.stable_game_key = e.stable_game_key
   AND g.pair_lo = LEAST(e.seat_player_id, e.other_player_id)
   AND g.pair_hi = GREATEST(e.seat_player_id, e.other_player_id)
 WHERE m.id = CAST(:id AS uuid)
 ORDER BY g.match_id, e.seat_player_id, e.received_at DESC, e.id DESC LIMIT 2"""

CGP_LUCK_SQL = """
SELECT c.subject_player_id AS pid, c.source, 1 games, sum(c.hands) hands, sum(c.slots) slots,
       sum(c.notrun_hands) notrun,
       sum(c.obs_common) obs_common, sum(c.obs_uncommon) obs_uncommon, sum(c.obs_rare) obs_rare,
       sum(c.exp_common) exp_common, sum(c.exp_uncommon) exp_uncommon, sum(c.exp_rare) exp_rare,
       sum(c.var_common) var_common, sum(c.var_uncommon) var_uncommon, sum(c.var_rare) var_rare
  FROM card_contrib c
 WHERE c.match_id = CAST(:id AS uuid) AND c.rules_rev = CAST(:rev AS varchar)
 GROUP BY c.subject_player_id, c.source ORDER BY c.subject_player_id, c.source LIMIT 4"""

CGP_PICKS_SQL = """
SELECT mc.player_id AS pid, mc.card_name, count(*) n
  FROM match_cards mc WHERE mc.match_id = CAST(:id AS uuid)
 GROUP BY mc.player_id, mc.card_name ORDER BY mc.player_id, mc.card_name LIMIT CAST(:lim AS int)"""


def _cgp_part(value, happened, word):
    """The state words of a value of one game; `word`: the proved cause."""
    state = _cgp_pl.pl_state(0 if value is None else 1, happened)
    out = {"state": state, "reason": None if value is not None else "not_recorded"}
    return dict(out, why=word) if value is None and word else out


def cgp_hits(fired, hit, word, clean=True):
    """`clean` False: the stored bullets were counted the older way (admin_cheat_play.pl_bullets_clean)."""
    fired = _cgp_pl._pl_count(fired)
    if fired is not None and not clean:
        return {"state": _cgp_pl.PL_MISSING, "reason": _cgp_pl.PL_OLD_BULLETS, "fired": None, "hit": None, "share": None}
    return dict(_cgp_part(fired, fired, word), fired=fired, hit=_cgp_pl._pl_count(hit) if fired is not None else None,
                share=_cgp_pl.pl_share(_cgp_pl._pl_count(hit), fired))


def cgp_rate(fired, seconds, word, clean=True):
    """Bullets a second of the fight; missing when either is not recorded, or the bullets are none to count by."""
    fired = _cgp_pl._pl_count(fired)
    if fired is not None and not clean:
        return {"state": _cgp_pl.PL_MISSING, "reason": _cgp_pl.PL_OLD_BULLETS, "active_s": None, "per_second": None}
    known = fired if seconds is not None else None
    return dict(_cgp_part(known, known, word), active_s=round(seconds, 1) if known is not None else None,
                per_second=round(fired / seconds, 2) if known is not None and seconds > 0 else None)


def cgp_ping(avg, top, samples, word):
    """A stored 0 is no measured ping. Only the player who sent the report has
    a counter of the highest; for the other it is the highest sample kept."""
    avg = _cgp_pl._pl_count(avg) or None
    out = dict(_cgp_part(avg, avg, word if word == "nomod" else None), avg_ms=avg, max_ms=None, max_from=None)
    if avg is None:
        return out
    if _cgp_pl._pl_count(top):
        return dict(out, max_ms=top, max_from="counter")
    kept = [ms for (ms,) in sample_values(samples, 1) or () if ms > 0]
    return dict(out, max_ms=max(kept), max_from="samples") if kept else out


def cgp_block_at(row, word):
    """The player's own blocks as [ms from the first, place in
    CGP_BLOCK_KINDS], in order of time. A block's stamp is the game server's
    clock, a signed 32-bit count of ms that wraps; an Echo carries the stamp of
    the block it repeats, and beside it how much later it came."""
    blocks = _cgp_pl._pl_load(row["blocks"]) if row and not row["purged"] else None
    if not isinstance(blocks, list) or not all(
            isinstance(e, list) and len(e) == 4 and all(isinstance(x, int) for x in e) for e in blocks):
        if row and row["purged"]:
            word = _cgp_pw.pw_record(came=True, purged=True)
        return dict(_cgp_part(None, None, word), at=None, cut=None)
    at = []
    for stamp, kind, _nth, later in blocks:
        ms = (stamp - blocks[0][0] + 2 ** 31) % 2 ** 32 - 2 ** 31
        at.append([ms + (later if kind == CGP_ECHO else 0), CGP_KIND_OF.get(kind, len(CGP_BLOCK_KINDS) - 1)])
    at.sort()
    cut = row["cut"]
    cut = int(cut) if isinstance(cut, str) and cut.isascii() and cut.isdigit() else None
    if not at and cut != 0:             # an empty list is no block only when none was left out of it
        return dict(_cgp_part(None, None, word), at=None, cut=cut)
    return dict(_cgp_part(at, len(at), None), at=[[ms - at[0][0], kind] for ms, kind in at], cut=cut)


def cgp_rounds(points, times, won):
    """The rounds of the line of points ("1:0,2:0,...", a round won counts
    CGP_ROUND) and the second of each of its entries. `won`: the rounds of the
    result, both players'. Only the ends are stored, so the seconds of a round
    hold the card picks before it."""
    out = {"rounds_state": "missing", "rounds_reason": "not_recorded", "rounds": None, "rounds_partial": False}
    line, ends = sample_values(points, 2), sample_values(times, 1)
    if line is None or ends is None or len(line) != len(ends):
        return out
    rounds, had, since, whole = [], (0, 0), 0, True
    for (a, b), (end,) in zip(line, ends):
        now = (a // CGP_ROUND, b // CGP_ROUND)
        step = (now[0] - had[0], now[1] - had[1])
        if step == (0, 0):
            continue
        if step in ((1, 0), (0, 1)):
            rounds.append({"number": sum(now), "winner": "p1" if step[0] else "p2", "end_s": end,
                           "seconds": max(0, end - since)})
        else:
            whole = False
        had, since = now, end
    whole = whole and had == tuple(won)
    if not rounds and not whole:
        return out
    return {"rounds_state": "ok" if rounds else "none", "rounds_reason": None, "rounds": rounds,
            "rounds_partial": not whole}


def _cgp_seen_by(rows, first):
    """The rows of two seats as the player sees them: `own` true for the
    player's own (the rows say it of the first player)."""
    return [dict(r) if first else dict(r, own=not r["own"]) for r in rows]


def cgp_player(g, side, seats, combat, hands, builds, luck_off, luck, picks, picks_cut=False):
    """One player's part. `seats`, `hands`, `builds`: the game's rows, `own`
    true for this player's; `combat`: this player's own record's row;
    `picks_cut`: the game holds more card names than `picks` was read from."""
    mid, col = g["id"], lambda name: g[side + "_" + name]
    causes = _cgp_pl.pl_causes([{"id": mid}], builds, seats, combat, hands)
    said = {k: v.get(mid) for k, v in causes.items()}
    mine = next((r for r in seats if r["own"]), None)
    imp = _cgp_pl._pl_counts(mine["imp"], 3) if mine else None
    b5 = _cgp_pl._pl_counts(combat[0]["blocks"], _cgp_pl.PL_B5_WIDTH) if combat else None
    sums = _cgp_pl._pl_block_sums([{"id": mid, "used": col("blocks_activated")}], {mid: imp} if imp else {},
                                  {mid: b5[_cgp_pl._PL_REFUSED]} if b5 else {}, causes)
    aim = _cgp_pl.pl_aim(1, combat, causes)
    build = _cgp_pl.pl_build([{"card_name": p["card_name"], "n_window": p["n"], "n_all": 0} for p in picks])
    clean = _cgp_pl.pl_bullets_clean(g["ver"])
    return {
        "side": side,
        "hits": cgp_hits(col("bullets_fired"), col("bullets_hit"), said["used"], clean),
        "rate": cgp_rate(col("bullets_fired"), col("active_seconds"), said["used"], clean),
        "blocks": dict({k: v for k, v in sums.items() if not k.endswith("games") and k != "games_played"},
                       share=_cgp_pl.pl_share(imp[1], imp[0]) if imp else None),
        "block_at": cgp_block_at(mine, said["shots"]),
        "aim": {k: v for k, v in aim.items() if k != "edges_mrad" and not k.startswith("games_")},
        "luck": _cgp_pl.pl_luck_of(luck_off, luck, causes, hands),
        "build": dict(build["window"], partial=picks_cut),
        "ping": cgp_ping(col("ping_avg"), col("ping_max"), _sample_out(g[f"{side}_ping_timeline"], 1), said["used"])}


def cgp_no_play(reason):
    return {"state": _cgp_pl.PL_MISSING, "reason": reason, "players": [], "rounds": None, "usual": None}


async def build_game_play(db, match_id, now=None):
    """`match_id`: the id of the game that build_game answered about. The
    caller's savepoint holds it, and puts the time limit back (cgp_with_play)."""
    run, one = _cgp_pl._pl_one_run, {"id": match_id}
    g = (await run(db, CGP_MATCH_SQL, one) or [None])[0]
    if g is None or g["is_ranked"] is not True:
        return cgp_no_play("not_ranked")
    word, rs, _why = _cgp_cp.loaded_rules()
    rules_state, rev = _cgp_cp.rules_words(word, rs)
    luck_off = _cgp_pl.pl_luck_off(rules_state, rs)
    pids = [str(g["player1_id"]), str(g["player2_id"])]
    first = {"pid": pids[0], "ids": [match_id], "lim": 2}
    builds = await run(db, _cgp_pl.PL_BUILDS_SQL, first)
    seats = await run(db, CGP_SEAT_SQL, dict(one, pid=pids[0]))
    combat = [await run(db, _cgp_pl.PL_COMBAT_SQL, {"pid": p, "ids": [match_id], "lim": 1}) for p in pids]
    hands = await run(db, _cgp_pl.PL_HANDS_SQL, first)
    luck = [] if luck_off is not None else await run(db, CGP_LUCK_SQL, dict(one, rev=rev))
    picks = await run(db, CGP_PICKS_SQL, dict(one, lim=CGP_PICKS_MAX + 1))
    picks_cut, picks = len(picks) > CGP_PICKS_MAX, picks[:CGP_PICKS_MAX]
    players = [cgp_player(g, "p%d" % (i + 1), _cgp_seen_by(seats, i == 0), combat[i], _cgp_seen_by(hands, i == 0),
                          _cgp_seen_by(builds, i == 0), luck_off, [r for r in luck if str(r["pid"]) == p],
                          [r for r in picks if str(r["pid"]) == p], picks_cut) for i, p in enumerate(pids)]
    return dict({"state": "ok", "reason": None, "edges_mrad": list(_cgp_an.AN_EDGES),
                 "build_buckets": _cgp_pl.pl_build([])["buckets"], "block_kinds": list(CGP_BLOCK_KINDS),
                 "players": players},
                **cgp_rounds(_sample_out(g["point_timeline"], 2), _sample_out(g["point_times"], 1),
                             (g["p1_rounds_won"], g["p2_rounds_won"])),
                usual=await _cgp_pl.pl_games_usual(db, now or _cgp_cp._cp_now()))


async def cgp_with_play(db, body):
    """The game read's body with `play`, held to the read's deadline once more.
    A play that could not be read costs only itself. A statement's limit stays on
    the transaction when its savepoint ends well, so the read's own is put back."""
    try:
        async with db.begin_nested():
            play = await build_game_play(db, body["game"]["match_id"])
            await _cgp_cp._cp_rows(db, _cgp_pl.PL_LIMIT_SQL, {"ms": str(_cgp_cp.CP_STATEMENT_TIMEOUT_MS)})
    except Exception as ex:
        _cgp_cp._cp_log.warning("how a game was played was not read: %s", type(ex).__name__)
        play = cgp_no_play("not_read")
    body["play"] = play
    return _cgp_cp.cp_whole(db, body)
