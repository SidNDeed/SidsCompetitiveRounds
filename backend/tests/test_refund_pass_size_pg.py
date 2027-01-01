"""One pass resolves more than 200 wagers of one game or series, against
PostgreSQL.

Each of the four reads that a terminal wager pass starts from takes up to
2000 rows. With 200, wager 201 of a closing lobby or series stayed charged
until the sweep of the wagers left on closed groups, up to ten minutes and
one pass later. Each case is 201 wagers of 201 bettors and one call of the
helper; on a read of 200 it leaves one open. Needs CF_TEST_PG_DSN, as
test_qclose1_pg does. All ids are invented.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import main  # noqa: E402
import test_ffa_poll_cleanup_pg as fpc  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

N = 201


async def closed_lobby(env):
    lob = await env.lobby(4, t=600.0, gated=False)
    for _ in range(N):
        pid, _sid = await env.bettor()
        await env.wager(lob, pid, lob.pids[0])
    await env.set_lobby(lob, status="completed")
    return lob


async def left_open(env, table, key, gid):
    n, left = await env.conn.fetchrow(
        "SELECT count(*), count(*) FILTER (WHERE settled_at IS NULL) FROM %s WHERE %s = $1"
        % (table, key), gid)
    assert n == N
    return left


def test_one_ffa_refund_pass_takes_201_wagers(monkeypatch):
    async def body(env):
        lob = await closed_lobby(env)
        async with env.sm() as db:
            await main._reconcile_ffa_lobby_bets(db, lob.lid, "pass size")
            await db.commit()
        assert await left_open(env, "ffa_bets", "lobby_id", lob.lid) == 0
        assert await env.refunds(lob) == N
    q.run(monkeypatch, body)


def test_one_ffa_refund_pass_over_a_whole_lobby_takes_201_wagers(monkeypatch):
    """The second read of the same helper: no game named."""
    async def body(env):
        lob = await closed_lobby(env)
        async with env.sm() as db:
            await main._refund_ffa_lobby_bets(db, lob.lid, "pass size")
            await db.commit()
        assert await left_open(env, "ffa_bets", "lobby_id", lob.lid) == 0
        assert await env.refunds(lob) == N
    q.run(monkeypatch, body)


def test_one_ffa_settle_takes_201_wagers(monkeypatch):
    async def body(env):
        lob = await closed_lobby(env)
        async with env.sm() as db:
            await main._settle_ffa_bets_for_game(db, lob.lid, 1, lob.pids[1])
            await db.commit()
        assert await left_open(env, "ffa_bets", "lobby_id", lob.lid) == 0
        assert await env.refunds(lob) == 0          # lost, not returned
    q.run(monkeypatch, body)


def test_one_2v2_reconcile_takes_201_wagers(monkeypatch):
    async def body(env):
        gid, _ps = await q.team_group(env, age_s=600, room_s=500)
        for _ in range(N):
            await fpc.team_wager(env, gid)
        await env.conn.execute("UPDATE team_series SET status = 'cancelled' WHERE id = $1", gid)
        async with env.sm() as db:
            await main._reconcile_team_series_bets(db, gid, "pass size")
            await db.commit()
        assert await left_open(env, "team_bets", "team_series_id", gid) == 0
    q.run(monkeypatch, body)
