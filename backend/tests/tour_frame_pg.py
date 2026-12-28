"""The PostgreSQL frame for a tournament match at its deadline: a small bracket
in a case schema of inv_pg, and the three things the deadline looks at - who is
there, the score of the played games, the check-in answers - each set by one
call. Used by test_tournament_settle_pg.py and by the no-show ask's tests. The
data is invented. A test reads and writes rows; the only product code run is the
tick's own steps, in the tick's order.
"""
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import main  # noqa: E402
import tournament_noshow  # noqa: E402
import tournaments  # noqa: E402
from test_ban_record_tournament_rows_pg import _call, _signup, _tournament  # noqa: E402

H = timedelta(hours=1)
MIN = timedelta(minutes=1)
DAY = timedelta(days=1)


def _now():
    return datetime.now(timezone.utc)


async def _complete(db, tid):
    await tournaments._maybe_complete_tournament(db, await tournaments._get_tournament(db, tid))


async def _asks(db, tid):
    await tournament_noshow.advance_asks(db, tid)


# The tick's steps that write the bracket, by name, in the tick's order.
STEPS = ("_apply_no_show_forfeits", _asks, "_activate_ready_matches", _complete)


async def tick(w, steps=None):
    """One tick for w's tournament, each step in a session of its own, committed.
    Returns what the steps printed."""
    out = []
    for step in steps or STEPS:
        fn = getattr(tournaments, step) if isinstance(step, str) else step
        got, printed = await _call(w.env, lambda db, fn=fn: fn(db, w.tid))
        assert got[0] == "ok", got
        out.append(printed)
    return "".join(out)


async def series(env, tid, a, b, wins=(0, 0), status="active", winner=None, created=None):
    # The model alone makes this table in a case, and its defaults are Python's:
    # a statement names every column that may not be empty.
    sid = uuid.uuid4()
    await env.conn.execute(
        "INSERT INTO ranked_series (id, player1_id, player2_id, status, is_tournament, tournament_id,"
        " p1_series_wins, p2_series_wins, winner_id, created_at, live_p1_points, live_p2_points, is_private)"
        " VALUES ($1, $2, $3, $4, TRUE, $5, $6, $7, $8, $9, 0, 0, FALSE)",
        sid, a.id, b.id, status, tid, wins[0], wins[1], winner, created or _now() - 7 * DAY)
    return sid


async def match(env, tid, side, round_, slot, a, b, status, *, kind="async", winner=None, sid=None, due=None,
                prereqs=(), roles=None):
    mid = uuid.uuid4()
    length = 7 * DAY if kind == "async" else 10 * MIN
    await env.conn.execute(
        "INSERT INTO tournament_matches (id, tournament_id, round, bracket_side, slot_idx, p1_signup_id,"
        " p2_signup_id, status, winner_signup_id, series_id, started_at, deadline_at, ready_deadline_at,"
        " photon_room_name, photon_region, prereq_match_ids, prereq_roles, early_ok_signup_ids, is_bye)"
        " VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, '{}', FALSE)",
        mid, tid, round_, side, slot, a, b, status, winner, sid, due - length if due else None,
        due if kind == "async" else None, due, "sct-" + mid.hex[:12] if a else None,
        "eu" if a and kind == "sync" else None, list(prereqs), list(roles or ["W"] * len(prereqs)))
    return mid


async def _seats(env, tid, n):
    ps = await env.players(n)
    sigs = []
    for i, x in enumerate(ps):
        sig = await _signup(env, tid, x)
        await env.conn.execute("UPDATE tournament_signups SET signed_up_at = $2 WHERE id = $1",
                               sig, _now() - timedelta(days=20 - i))
        sigs.append(sig)
    return ps, sigs


async def world(env, *, kind="async", status="ready", past=H, with_series=True):
    """A running tournament: one match of p (seat 1) and q (seat 2) whose deadline
    was `past` ago (a negative value: still to come), and a next match fed by its
    winner and by r. Nobody is there, nobody answered, nothing was played."""
    tid = await _tournament(env, "running", kind)
    await env.conn.execute("UPDATE tournaments SET started_at = NOW() - INTERVAL '9 days' WHERE id = $1", tid)
    (p, q, r, s), (sp, sq, sr, ss) = await _seats(env, tid, 4)
    sid = await series(env, tid, p, q) if with_series else None
    due = _now() - past
    mid = await match(env, tid, "W", 1, 0, sp, sq, status, kind=kind, sid=sid, due=due)
    other = await match(env, tid, "W", 1, 1, sr, ss, "completed", kind=kind, winner=sr, due=due)
    nxt = await match(env, tid, "W", 2, 0, None, None, "pending", kind=kind, prereqs=[mid, other])
    return SimpleNamespace(env=env, tid=tid, mid=mid, nxt=nxt, sid=sid, p=p, q=q, r=r, s=s,
                           sp=sp, sq=sq, sr=sr, ss=ss, deadline=due)


async def finals(env, *, lb="completed", gf="ready", past=H):
    """An async double elimination at its grand final: p from the winners' bracket
    (seat 1), q from the losers' bracket (seat 2), r the loser of the losers' final.
    lb: how that final ended; a played one gave r his third place already."""
    tid = await _tournament(env, "running", "async")
    await env.conn.execute("UPDATE tournaments SET format = 'double_elim_bo3', prize_player_count = 8,"
                           " started_at = NOW() - INTERVAL '29 days' WHERE id = $1", tid)
    (p, q, r), (sp, sq, sr) = await _seats(env, tid, 3)
    due = _now() - past
    wb = await match(env, tid, "W", 3, 0, sp, sq, "completed", winner=sp, due=due - 9 * DAY,
                     sid=await series(env, tid, p, q, (2, 0), "completed", p.id))
    lb_sid = (await series(env, tid, q, r, (2, 1), "completed", q.id) if lb == "completed"
              else await series(env, tid, q, r))
    lbf = await match(env, tid, "L", 4, 0, sq, sr, lb, winner=sq, due=due - 8 * DAY, sid=lb_sid, prereqs=[wb],
                      roles=["L"])
    if lb == "completed":
        await env.conn.execute("UPDATE tournaments SET third_place_signup_id = $2 WHERE id = $1", tid, sr)
        await env.conn.execute("UPDATE tournament_signups SET placed_rank = 3 WHERE id = $1", sr)
    sid = await series(env, tid, p, q)
    mid = await match(env, tid, "GF", 5, 0, sp, sq, gf, sid=sid, due=due, prereqs=[wb, lbf],
                      winner=sp if gf != "ready" else None)
    return SimpleNamespace(env=env, tid=tid, mid=mid, wb=wb, lbf=lbf, sid=sid, lb_sid=lb_sid, p=p, q=q, r=r,
                           sp=sp, sq=sq, sr=sr, deadline=due)


# -- what the deadline looks at ------------------------------------------------

async def present(w, *who, ago=timedelta(0)):
    """These seats have the game open: a ready beat, `ago` old."""
    for x in who:
        await w.env.conn.execute("UPDATE tournament_signups SET ready_at = $2 WHERE id = $1",
                                 getattr(w, "s" + x), _now() - ago)


async def game(w, *, sid=None, ago=2 * H):
    """One played game of the pair, reported to the match's series."""
    await w.env.conn.execute(
        "INSERT INTO matches (id, player1_id, player2_id, p1_rounds_won, p2_rounds_won, p1_points_total,"
        " p2_points_total, winner_id, is_ranked, series_id, ended_at)"
        " VALUES ($1, $2, $3, 5, 1, 0, 0, $2, TRUE, $4, $5)",
        uuid.uuid4(), w.p.id, w.q.id, sid or w.sid, _now() - ago)


async def leads(w, who):
    """`who` (p or q) leads the series 1-0 from a played game."""
    await game(w)
    a, b = (1, 0) if who == "p" else (0, 1)
    await w.env.conn.execute("UPDATE ranked_series SET p1_series_wins = $2, p2_series_wins = $3 WHERE id = $1",
                             w.sid, a, b)


async def answered(w, who, answer="yes_playing"):
    await w.env.conn.execute(
        "INSERT INTO tournament_match_checkins (id, match_id, player_id, answer, answered_at)"
        " VALUES ($1, $2, $3, $4, $5)", uuid.uuid4(), w.mid, getattr(w, who).id, answer, _now())


async def conceded(w, who):
    """`who` pressed Forfeit: the route's own lock and its own evidence writer,
    which pulls the deadline to now."""
    async def go(db):
        m = await tournaments._lock_tournament_match_for_action(db, w.mid, w.tid)
        sig = await tournaments._get_signup_for(db, w.tid, getattr(w, who).id)
        assert await tournaments._record_self_forfeit(db, m, sig) == "forfeit_recorded"
    got, _ = await _call(w.env, go)
    assert got[0] == "ok", got


async def overdue(w, mid, ago=MIN):
    """The time of an open match (async) is over since `ago`."""
    await w.env.conn.execute("UPDATE tournament_matches SET ready_deadline_at = $2, deadline_at = $2 WHERE id = $1",
                             mid, _now() - ago)


async def ban(w, who, *, frm=-2.0, hours=48.0, void=True):
    """The account of `who` banned, from `frm` to `hours`, both in hours from now.
    void: with the product's own statements that end the account's open series."""
    x = getattr(w, who)
    await w.env.conn.execute(
        "INSERT INTO player_bans (steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
        " VALUES ($1, 'frame', '1', $2, $3)", x.sid, _now() + frm * H, _now() + hours * H)
    if void:
        async def go(db):
            await main._ban_void_apply(db, x.id, await main._ban_void_lock(db, x.id))
        got, _ = await _call(w.env, go)
        assert got[0] == "ok", got


async def unban(w, who, ago=timedelta(0)):
    await w.env.conn.execute("UPDATE player_bans SET unbanned_at = $2, unbanned_by_steam_id = '1'"
                             " WHERE steam_id = $1 AND unbanned_at IS NULL", getattr(w, who).sid, _now() - ago)


# -- what came of it -------------------------------------------------------------

async def row(w, mid=None):
    return await w.env.conn.fetchrow("SELECT * FROM tournament_matches WHERE id = $1", mid or w.mid)


async def flags(w, who="pq"):
    return tuple([await w.env.conn.fetchval("SELECT forfeited FROM tournament_signups WHERE id = $1",
                                            getattr(w, "s" + x)) for x in who])


async def podium(w):
    """(status, first, second, third) with each place as p, q, r or None."""
    t = await w.env.conn.fetchrow("SELECT status, winner_signup_id a, runner_up_signup_id b,"
                                  " third_place_signup_id c FROM tournaments WHERE id = $1", w.tid)
    names = {w.sp: "p", w.sq: "q", w.sr: "r", None: None}
    return (t["status"], names[t["a"]], names[t["b"]], names[t["c"]])


async def paid(w):
    """Each prize row of the tournament as (who, reason, amount), and the XP by player."""
    rows = await w.env.conn.fetch("SELECT player_id, reason, amount FROM gold_transactions"
                                  " WHERE reference_id = $1 AND reason LIKE 'tournament_rank_%' ORDER BY reason",
                                  str(w.tid))
    who = {getattr(w, x).id: x for x in "pqr"}
    xp = {x: await w.env.conn.fetchval("SELECT COALESCE(total_xp, 0) FROM players WHERE id = $1",
                                       getattr(w, x).id) for x in "pqr"}
    return [(who[r["player_id"]], r["reason"], r["amount"]) for r in rows], xp
