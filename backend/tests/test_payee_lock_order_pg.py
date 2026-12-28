"""One payout or refund takes the players rows it writes once, by id, before
its first wager is claimed (_lock_payees).

A pass that takes them in the order of its wagers, or the fighter before a
bettor with a lower id, can hold one row and wait for a purchase or a match
that holds the next and waits for the first. Every other writer of several
players goes by id.

Each scene runs one of the nine passes on a cf_pg schema while another
transaction holds the players row with the LOWEST id. The pass comes to wait
for it; at that moment the rows it must not hold yet are tried with NOWAIT.
Then the row is given back and the amounts are read: they do not change with
the order. Every scene runs again with the order it had before, and that run
must hold a row. Needs CF_TEST_PG_DSN (but for the first test).
"""

import asyncio
import os
import sys
import time
import uuid
from types import SimpleNamespace

import asyncpg
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import cf_asm  # noqa: E402
import cf_pg  # noqa: E402
import group_ends_pg as ge  # noqa: E402
import main  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

WON = (250, "won", 5150, 150)
BACK = (100, "refunded", 5000, 0)
LOST = (0, "lost", 4900, -100)
SIDS = iter(range(76561190049100000, 76561190049200000))


def test_each_row_once_by_id_and_no_row_for_nobody():
    seen = []

    class Db:
        async def execute(self, stmt, params=None):
            assert "FROM players WHERE id = :pid FOR NO KEY UPDATE" in str(stmt)
            seen.append(params["pid"])
    a, b, c = (uuid.UUID(int=n) for n in (1, 2, 3))
    asyncio.run(main._lock_payees(Db(), [c, a, None, b, a]))
    assert seen == [a, b, c]
    asyncio.run(main._lock_payees(Db(), []))
    assert len(seen) == 3


# -- the order it had before -------------------------------------------------------------

async def as_given(db, player_ids, *, no_wait=False):
    """The rows in the caller's own order: the fighter, then the wagers'."""
    for pid in player_ids:
        await db.execute(main.text(
            "SELECT 1 FROM players WHERE id = :pid FOR NO KEY UPDATE"), {"pid": pid})


async def not_at_all(db, player_ids, *, no_wait=False):
    """Each row at its own credit, after its wager was claimed."""


# -- fixtures ------------------------------------------------------------------------------

async def bettor(env, *, low):
    """A player with 5000 gold whose id is below (or above) every other's."""
    n = uuid.uuid4().int >> 32
    pid = uuid.UUID(int=n if low else n | (0xffffffff << 96))
    sid = str(next(SIDS))
    await env.conn.execute(
        "INSERT INTO players (id, steam_id, display_name, mod_version, gold_earned)"
        " VALUES ($1, $2, $3, '1.41.0', 5000)", pid, sid, "ge " + sid[-5:])
    return SimpleNamespace(id=pid, sid=sid)


async def high_then_low(env):
    """The bettor with the high id wagers first."""
    return [await bettor(env, low=False), await bettor(env, low=True)]


def scene(ps, bids, table, act, *, players=(), wagers=(), want=WON):
    return SimpleNamespace(low=ps[-1].id, bids=bids, table=table, act=act, want=want,
                           rows=[("players", p) for p in players] + [(table, b) for b in wagers])


def in_session(env, fn):
    async def go():
        async with env.sm() as db:
            await fn(db)
            await db.commit()
    return go


# -- 1v1 -----------------------------------------------------------------------------------

async def solo(env, ps):
    gid = await q.ranked_with_bet(env, age_s=1800)
    p1, p2 = await env.conn.fetchrow(
        "SELECT player1_id, player2_id FROM ranked_series WHERE id = $1", gid)
    bids = [await ge.solo_bet(env, gid, p.id, p1) for p in ps]
    await ge.complete_solo(env, gid, p1)
    return gid, p1, p2, bids


async def solo_settle(env):
    ps = await high_then_low(env)
    gid, p1, _p2, bids = await solo(env, ps)
    return scene(ps, bids, "bets", lambda: ge.settle_solo(env, gid), players=[p1, ps[0].id])


async def solo_janitor(env):
    ps = [await bettor(env, low=True)]
    _gid, p1, p2, bids = await solo(env, ps)
    return scene(ps, bids, "bets", lambda: q.tick(env, main.queue_cleanup_loop), players=[p1, p2])


# -- 2v2 -----------------------------------------------------------------------------------

async def team(env, **kw):
    g = await LF.team_series(env, **kw)
    ps = await high_then_low(env)
    return g, ps, [await ge.team_bet(env, g.sid, p, 1) for p in ps]


async def team_reconcile(env):
    g, ps, bids = await team(env, queue=False)
    await env.conn.execute(
        "UPDATE team_series SET status = 'completed', winner_team = 1, t1_series_wins = 2,"
        " completed_at = NOW() WHERE id = $1", g.sid)
    return scene(ps, bids, "team_bets", in_session(
        env, lambda db: main._reconcile_team_series_bets(db, g.sid, "ge")),
        players=[g.ps[0].id, g.ps[1].id, ps[0].id])


async def team_forfeit(env):
    g, ps, bids = await team(env, queue=False)
    return scene(ps, bids, "team_bets", in_session(
        env, lambda db: main._complete_team_series_with_ratings(db, g.sid, 1, "ge")), wagers=bids)


async def team_report(env):
    g, ps, bids = await team(env)
    ans = await env.call(ge.send2v2(ge.report2v2(g, 5, 1, game=1)))
    assert ans.status == 200, ans

    async def last_game():
        got = await env.call(ge.send2v2(ge.report2v2(g, 5, 2, game=2)))
        assert got.status == 200 and got.body.series_status == "completed", got
    return scene(ps, bids, "team_bets", last_game, wagers=bids)


# -- FFA, and a lobby that never started ------------------------------------------------------

async def ffa(env, *, recorded):
    lob = await env.lobby(4, gated=False, t=900.0, games_played=1)
    if recorded:
        await env.conn.execute(
            "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, game_number,"
            " winner_id, ended_at) VALUES ($1, $2, $3, 4, 1, $4, clock_timestamp())",
            cf_asm.fixture_uuid("ge-order-match", env.serial), lob.lid,
            "ffa_geo_%d_r1" % env.serial, lob.pids[0])
    ps = await high_then_low(env)
    return lob, ps, [await env.wager(lob, p.id, lob.pids[0]) for p in ps]


async def ffa_settle(env):
    lob, ps, bids = await ffa(env, recorded=True)
    return scene(ps, bids, "ffa_bets", in_session(
        env, lambda db: main._reconcile_ffa_lobby_bets(db, lob.lid, "ge")),
        players=[lob.pids[0], ps[0].id])


async def ffa_refund(env):
    lob, ps, bids = await ffa(env, recorded=False)
    return scene(ps, bids, "ffa_bets", in_session(
        env, lambda db: main._reconcile_ffa_lobby_bets(db, lob.lid, "ge")), wagers=bids, want=BACK)


async def ffa_strict_refund(env):
    lob, ps, bids = await ffa(env, recorded=False)
    return scene(ps, bids, "ffa_bets", in_session(
        env, lambda db: main._refund_ffa_game_bets_strict(db, lob.lid, 1, "ge")),
        wagers=bids, want=BACK)


async def lobby_refund(env):
    lid, (host,) = await env.lobby("team", 1)
    ps, bids = await high_then_low(env), []
    for age, p in zip((20, 10), ps):
        await env.conn.execute("UPDATE players SET gold_spent = 100 WHERE id = $1", p.id)
        bids.append(await env.conn.fetchval(
            "INSERT INTO lobby_bets (mode, lobby_id, player_id, amount, target_steams, created_at)"
            " VALUES ('team', $1, $2, 100, $3, NOW() - make_interval(mins => $4)) RETURNING id",
            lid, p.id, host.sid, age))
    return scene(ps, bids, "lobby_bets", in_session(
        env, lambda db: main._refund_lobby_bets(db, "team", lid, "lobby_disbanded")),
        players=[ps[0].id], want=None)


# -- the rule ----------------------------------------------------------------------------------

async def waits(env, blocker, bound=20.0):
    """Whether a session comes to wait for `blocker` within the bound. By the
    clock: a janitor pass (q.tick) cuts every sleep of the process short."""
    end = time.monotonic() + bound
    while time.monotonic() < end:
        if await env.conn.fetchval(
                "SELECT COUNT(*) FROM pg_stat_activity WHERE $1 = ANY(pg_blocking_pids(pid))",
                blocker):
            return True
        await asyncio.sleep(0.02)
    return False


async def held_while_waiting(env, s, meanwhile=None):
    """The rows of `s` that the pass holds while it waits for the lowest id.
    `meanwhile(conn)`: what the holder of that row writes and commits then."""
    conn = await cf_pg.harness.connect_bound(env.c.dsn, env.c.schema)
    tr, task, held = conn.transaction(), None, []
    await tr.start()
    try:
        await conn.execute("SELECT 1 FROM players WHERE id = $1 FOR NO KEY UPDATE", s.low)
        me = await conn.fetchval("SELECT pg_backend_pid()")
        task = asyncio.ensure_future(s.act())
        assert await waits(env, me), "setup: the pass never came to the held row"
        assert not task.done()
        for table, rid in s.rows:
            try:
                async with conn.transaction():
                    await conn.execute(
                        "SELECT 1 FROM %s WHERE id = $1 FOR NO KEY UPDATE NOWAIT" % table, rid)
            except asyncpg.LockNotAvailableError:
                held.append((table, rid))
        if meanwhile is not None:
            await meanwhile(conn)
            await tr.commit()
            tr = None
    finally:
        if tr is not None:
            await tr.rollback()
        try:
            if task is not None:
                await asyncio.wait_for(task, timeout=60)
        finally:
            await conn.close()
    return held


async def settled(env, s):
    if s.table == "lobby_bets":
        rows = await env.conn.fetch(
            "SELECT b.status, p.gold_earned - p.gold_spent AS gold FROM lobby_bets b"
            "  JOIN players p ON p.id = b.player_id WHERE b.id = ANY($1::uuid[])", s.bids)
        return len(rows) == 2 and all(tuple(r) == ("refunded", 5000) for r in rows)
    return [await ge.outcome(env, s.table, b) for b in s.bids] == [s.want] * len(s.bids)


SCENES = [
    (q.run, solo_settle, as_given), (q.run, solo_janitor, as_given),
    (LF.lf_case, team_reconcile, as_given), (LF.lf_case, team_forfeit, not_at_all),
    (LF.lf_case, team_report, not_at_all), (q.run, ffa_settle, as_given),
    (q.run, ffa_refund, not_at_all), (q.run, ffa_strict_refund, not_at_all),
    (LF.lf_case, lobby_refund, as_given),
]


@pytest.mark.parametrize("case,make,before", SCENES, ids=[s[1].__name__ for s in SCENES])
def test_pg_a_pass_that_waits_for_the_lowest_id_holds_nothing_after_it(monkeypatch, case, make, before):
    async def body(env):
        s = await make(env)
        assert await held_while_waiting(env, s) == [], "a row was taken out of order"
        assert await settled(env, s), "the amounts"
        env.mp.setattr(main, "_lock_payees", before)
        s = await make(env)
        assert await held_while_waiting(env, s) != [], "RED: the order before holds a row"
        assert await settled(env, s), "the amounts do not depend on the order"
    case(monkeypatch, body, prefix="ge_order")


@pytest.mark.parametrize("case,make", [s[:2] for s in SCENES if s[1] is not lobby_refund],
                         ids=[s[1].__name__ for s in SCENES if s[1] is not lobby_refund])
def test_pg_a_wager_settled_while_the_pass_waited_is_not_paid_again(monkeypatch, case, make):
    """The pass has read the open wagers and waits for a bettor's row; the
    holder of that row settles the wager and commits. The claim finds it taken.
    MUTATION: the claim's `settled_at IS NULL` taken out."""
    async def body(env):
        s = await make(env)

        async def settle(conn):
            await conn.execute("UPDATE %s SET payout = 0, settled_at = NOW(), settlement_kind = 'lost'"
                               " WHERE id = $1 AND settled_at IS NULL" % s.table, s.bids[-1])
        await held_while_waiting(env, s, settle)
        got = [await ge.outcome(env, s.table, b) for b in s.bids]
        assert got == [s.want] * (len(s.bids) - 1) + [LOST], got
    case(monkeypatch, body, prefix="ge_twice")
