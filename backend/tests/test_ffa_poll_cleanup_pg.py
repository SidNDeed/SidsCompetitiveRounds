"""The FFA poll and the janitor's closers, against PostgreSQL.

Four rules, each driven through the real poll route or one real pass of the
janitor loop, on a case schema of its own (cf_pg):

  1. a poll never deletes the queue rows of somebody else's running sitting,
     however long ago that lobby was locked;
  2. the janitor closes one lobby (or series) at a time: a refusal, an error
     or a stop costs that one and no other, and a stake is returned once;
  3. a poll sends the statements counted here and sweeps nobody else's row;
  4. a locked row whose lobby (1v2: series) has no row is swept once it is old.

A mutant is the product's own function with one text changed, compiled in a
copy of main's namespace (test_qclose1_pg.mutant); its test shows the case's
own check failing on it. Needs CF_TEST_PG_DSN, as test_qclose1_pg does. All
ids are invented.
"""

import os
import sys

import pytest
from fastapi import HTTPException
from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import cf_asm  # noqa: E402
import main  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

HOUR = 3600.0


class Raw:
    """The statements the application's engine sends, in order, whitespace
    folded, with "COMMIT" between transactions. The harness's own lock probe
    is left out."""

    def __init__(self, env):
        self.engine = env.engine.sync_engine
        self.out = []

    def _stmt(self, conn, cursor, statement, parameters, context, executemany):
        if not conn.info.get(cf_asm._PROBE_MARK):
            self.out.append(" ".join(statement.split()))

    def _commit(self, conn):
        self.out.append("COMMIT")

    def __enter__(self):
        event.listen(self.engine, "before_cursor_execute", self._stmt)
        event.listen(self.engine, "commit", self._commit)
        return self

    def __exit__(self, *exc):
        event.remove(self.engine, "before_cursor_execute", self._stmt)
        event.remove(self.engine, "commit", self._commit)

    @property
    def statements(self):
        return [s for s in self.out if s != "COMMIT"]

    @property
    def transactions(self):
        out = [[]]
        for s in self.out:
            if s == "COMMIT":
                out.append([])
            else:
                out[-1].append(s)
        return out


async def searcher(env, *, polled_s=1.0):
    """A player in the FFA search whose client last polled `polled_s` ago."""
    ((pid, sid),) = await q.people(env, 1, "search")
    await env.conn.execute(
        "INSERT INTO ffa_queue (player_id, steam_id, display_name, status, joined_at,"
        "  last_polled, mod_version)"
        " VALUES ($1, $2, 'search', 'searching', clock_timestamp() - make_interval(secs => 100),"
        "         clock_timestamp() - make_interval(secs => $3), '1.41.0')",
        pid, sid, float(polled_s))
    return pid, sid


async def poll_as(env, sid):
    a = await env.poll(None, 0, steam_id=sid)
    assert a.status == 200, a
    return a


async def seat_rows(env, lob):
    return await env.conn.fetchval(
        "SELECT count(*) FROM ffa_queue WHERE series_id = $1 AND player_id = ANY($2::uuid[])",
        lob.lid, lob.pids)


async def recorded_game(env, lob, key, ended_s):
    await env.conn.execute(
        "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, ended_at)"
        " VALUES ($1, $2, $3, $4, clock_timestamp() - make_interval(secs => $5))",
        cf_asm.fixture_uuid("fpc-match", key), lob.lid, "ffa_fpc_%s_r1" % key, len(lob.pids),
        float(ended_s))


async def long_sitting(env, key, ended_s):
    """Three seats locked 3 h 10 min ago, silent on the queue since (a client
    in a game does not poll it), the last game recorded `ended_s` ago."""
    lob = await env.lobby(3, t=3 * HOUR + 600, gated=False, games_played=1)
    await q.age_queue(env, lob, matched_s=3 * HOUR + 600, polled_s=600)
    await recorded_game(env, lob, key, ended_s)
    return lob


# -- 1: a sitting of more than three hours keeps its rows ---------------------

def test_somebody_elses_poll_keeps_the_seats_of_a_long_sitting(monkeypatch):
    async def body(env):
        lob = await long_sitting(env, "keeps", 60)
        _pid, sid = await searcher(env)
        assert await seat_rows(env, lob) == 3
        a = await poll_as(env, sid)
        assert a["status"] == "searching", a
        assert await seat_rows(env, lob) == 3, "a poll deleted the seats of a running sitting"
    q.run(monkeypatch, body)


def test_the_janitor_keeps_a_running_long_sitting_and_frees_a_finished_one(monkeypatch):
    """What removes the rows instead. A sitting whose last game is a minute
    old keeps its seats through a pass; one whose last game is two hours old
    is closed by the pass, and its rows go with it; rows left under a lobby
    that somebody else already closed go in the next pass."""
    async def body(env):
        running = await long_sitting(env, "running", 60)
        finished = await long_sitting(env, "finished", 2 * HOUR)
        closed = await long_sitting(env, "closed", 2 * HOUR)
        await env.set_lobby(closed, status="completed")
        _pid, sid = await searcher(env)
        await poll_as(env, sid)
        await q.tick(env, main.queue_cleanup_loop)
        assert (await env.lobby_row(running))["status"] == "active"
        assert await seat_rows(env, running) == 3
        assert (await env.lobby_row(finished))["status"] == "completed"
        assert await seat_rows(env, finished) == 0
        assert await seat_rows(env, closed) == 0
    q.run(monkeypatch, body)
