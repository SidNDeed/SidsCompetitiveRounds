"""A closer that read "nothing recorded" asks again in its own UPDATE, against
PostgreSQL.

queue_cleanup_loop reads its candidates first and closes each one a moment
later. A game's report that commits in between raises a counter of the same
row (ovt_series.solo_series_wins or duo_series_wins, ffa_lobbies.games_played)
in the report's transaction, so the closer's UPDATE asks for that counter as
it was read: the series or lobby then stays, with its rows. It has to be a
column of the row itself: an UPDATE that waited for the row sees the row's new
version, and every other table as it was when the statement began.

Two moments, both between the read and the UPDATE: the report commits before
the UPDATE begins, or the UPDATE waits for a report that is still open. In
the same pass a group without a report closes as before.

A mutant is the product's loop without one of the terms. Needs CF_TEST_PG_DSN,
as test_qclose1_pg does. All ids are invented.
"""

import asyncio
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import cf_asm  # noqa: E402
import cf_pg  # noqa: E402
import main  # noqa: E402
import test_ffa_poll_cleanup_pg as fpc  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

AGE = {"dead": 1900.0, "dispersed": 3700.0, "quiet": 600.0}
CLOSED = {"solo": "canceled", "duo": "canceled", "dead": "canceled",
          "dispersed": "completed", "quiet": "completed"}
KINDS = sorted(CLOSED)      # solo and duo: the 1v2 closer, a game won by either side


class Group:
    """One candidate of the pass: a 1v2 series or an FFA lobby."""

    def __init__(self, kind, gid, pids):
        self.kind, self.gid, self.pids = kind, gid, pids
        self.table, self.queue = (("ovt_series", "ovt_queue") if kind in ("solo", "duo")
                                  else ("ffa_lobbies", "ffa_queue"))


async def candidate(env, kind):
    if kind in ("solo", "duo"):
        gid, ps = await q.ovt_group(env, age_s=2400, polled_s=1200)
        return Group(kind, gid, [pid for pid, _sid in ps])
    lob = await env.lobby(4, t=AGE[kind], gated=False)
    if kind == "dead":
        await q.age_queue(env, lob, polled_s=1200)
    return Group(kind, lob.lid, lob.pids)


async def report(conn, g):
    """What a report's transaction writes, for the closer's question: the
    game's row and the counter on the locked series or lobby."""
    await conn.execute("SELECT 1 FROM %s WHERE id = $1 FOR NO KEY UPDATE" % g.table, g.gid)
    if g.kind in ("solo", "duo"):
        won = g.kind == "solo"
        await conn.execute(
            "INSERT INTO ovt_matches (id, series_id, solo_id, duo_a_id, duo_b_id, solo_rounds_won,"
            "  duo_rounds_won, winner_side) VALUES ($1, $2, $3, $4, $5, $6, $7, $8)",
            cf_asm.fixture_uuid("caa-ovt-match", g.gid), g.gid, *g.pids,
            5 if won else 3, 3 if won else 5, 1 if won else 2)
        await conn.execute(
            "UPDATE ovt_series SET %s_series_wins = 1 WHERE id = $1" % g.kind, g.gid)
        return
    await conn.execute(
        "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, ended_at)"
        " VALUES ($1, $2, $3, $4, clock_timestamp())",
        cf_asm.fixture_uuid("caa-ffa-match", g.gid), g.gid, "ffa_caa_%s_r1" % g.kind, len(g.pids))
    await conn.execute(main._FFA_LOBBY_ADVANCE_SQL.replace(":lid", "$1"), g.gid)


def after_the_read(env, g, then):
    """`then` runs once, when the pass asks the service check about `g`: after
    the candidates were read and before that group's UPDATE."""
    real, ids, seen = main._assert_no_service_subject, {str(p) for p in g.pids}, []

    async def check(db, affected_player_ids=(), affected_steam_ids=()):
        if not seen and ids & {str(p) for p in affected_player_ids or ()}:
            seen.append(True)
            await then()
        return await real(db, affected_player_ids=affected_player_ids,
                          affected_steam_ids=affected_steam_ids)
    env.mp.setattr(main, "_assert_no_service_subject", check)
    return seen


async def outcome(env, g):
    return (await env.conn.fetchval("SELECT status FROM %s WHERE id = $1" % g.table, g.gid),
            await env.conn.fetchval("SELECT count(*) FROM %s WHERE series_id = $1" % g.queue, g.gid))


async def commits_before_the_update(env, kind, loop):
    """(the outcome of the group whose game was recorded, of the plain one). `loop` gives the
    loop, and is asked behind the hook: a mutant holds main's names as they stand when it is made."""
    g, plain = await candidate(env, kind), await candidate(env, kind)

    async def then():
        async with env.conn.transaction():
            await report(env.conn, g)
    seen = after_the_read(env, g, then)
    await q.tick(env, loop())
    assert seen, "the pass did not look at the group"
    return await outcome(env, g), await outcome(env, plain)


@pytest.mark.parametrize("kind", KINDS)
def test_a_report_committed_before_the_update_keeps_the_group(monkeypatch, kind):
    async def body(env):
        got, plain = await commits_before_the_update(env, kind, lambda: main.queue_cleanup_loop)
        assert got == ("active", 3 if kind in ("solo", "duo") else 4), got
        assert plain == (CLOSED[kind], 0), plain
    q.run(monkeypatch, body)


@pytest.mark.parametrize("kind", KINDS)
def test_an_update_that_waits_for_the_report_keeps_the_group(monkeypatch, kind):
    async def body(env):
        g = await candidate(env, kind)
        conn = await cf_pg.harness.connect_bound(env.c.dsn, env.c.schema)
        pid, tr, waited = await conn.fetchval("SELECT pg_backend_pid()"), conn.transaction(), 0
        await tr.start()
        seen = after_the_read(env, g, lambda: report(conn, g))
        task = asyncio.ensure_future(q.tick(env, main.queue_cleanup_loop))
        try:
            for _ in range(400):
                waited = seen and await env.conn.fetchval(
                    "SELECT count(*) FROM pg_stat_activity WHERE $1 = ANY(pg_blocking_pids(pid))", pid)
                if waited:
                    break
                await asyncio.sleep(0.02)
            assert waited and not task.done(), ("the close waits for the report", waited)
        finally:
            await tr.commit()
            await conn.close()
        await task
        got = await outcome(env, g)
        assert got == ("active", 3 if kind in ("solo", "duo") else 4), got
    q.run(monkeypatch, body)


# (the closer's term, what stands there instead); each text stands once in the loop
TERMS = {
    "solo": ("status = 'active' AND solo_series_wins = 0", "status = 'active'"),
    "duo": ("AND duo_series_wins = 0 AND NOT", "AND NOT"),
    "dead": ("WHERE id = :lid AND status = 'active' AND games_played = 0",
             "WHERE id = :lid AND status = 'active'"),
    "dispersed": ("WHERE id = :lid AND status = 'active' AND games_played = :gp",
                  "WHERE id = :lid AND status = 'active' AND CAST(:gp AS integer) = 0"),
    "quiet": ("WHERE id=:lid AND status='active' AND games_played = :gp",
              "WHERE id=:lid AND status='active' AND CAST(:gp AS integer) = 0"),
}


@pytest.mark.parametrize("kind", KINDS)
def test_mutant_a_closer_that_does_not_ask_again_is_red(monkeypatch, kind):
    async def body(env):
        got, _plain = await commits_before_the_update(
            env, kind, lambda: q.mutant(main.queue_cleanup_loop, *TERMS[kind]))
        print("RED closer-does-not-ask-again", kind, got)
        assert got == (CLOSED[kind], 0), got
    q.run(monkeypatch, body)
