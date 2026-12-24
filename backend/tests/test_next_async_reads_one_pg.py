"""QUIETER-LOOPS 5: the next async tournament is decided from the newest past one,
and that one row is all the tick reads.

CF_TEST_PG_DSN names the database; unset, the case fails."""

import datetime as dt
import os
import sys
import uuid

from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import inv_pg  # noqa: E402
import models  # noqa: E402
import tournaments  # noqa: E402

NEWEST = "ORDER BY tournaments.created_at DESC"


def _u(n):
    return uuid.UUID("0c1d2e3f-0000-4000-8000-%012d" % n)


async def _tick(env):
    """_ensure_next_tournament, committed: the statements that read past tournaments by age."""
    sent = []

    def rec(conn, cursor, statement, parameters, context, executemany):
        if NEWEST in statement:
            sent.append((statement, tuple(parameters)))
    event.listen(env.engine.sync_engine, "before_cursor_execute", rec)
    try:
        async with env.sm() as db:
            await tournaments._ensure_next_tournament(db)
            await db.commit()
    finally:
        event.remove(env.engine.sync_engine, "before_cursor_execute", rec)
    return sent


async def _open_async(env):
    return await env.conn.fetchval("SELECT count(*) FROM tournaments WHERE kind = 'async' AND status = 'voting'")


def test_the_newest_past_async_tournament_decides_and_only_it_is_read(monkeypatch):
    async def body(env):
        now = dt.datetime.now(dt.timezone.utc)

        def ago(days):
            return now - dt.timedelta(days=days)
        async with env.sm() as db:
            # An open sync tournament, so that the first half of the function has nothing to make.
            db.add(models.Tournament(id=_u(1), kind="sync", status="voting", default_start_ts=now, lock_at=now))
            # The newest is the one in the middle of the inserts, and it ended one day ago.
            for n, made, ended in ((2, 60, 45), (3, 12, 1), (4, 40, 25)):
                db.add(models.Tournament(id=_u(n), kind="async", status="completed", default_start_ts=ago(made - 7),
                                         lock_at=ago(made - 7), created_at=ago(made), ended_at=ago(ended)))
            await db.commit()

        sent = await _tick(env)
        assert await _open_async(env) == 0               # two days after the newest one's end, not before
        assert len(sent) == 1, sent
        read = await env.conn.fetch(sent[0][0], *sent[0][1])
        assert len(read) == 1, "every past async tournament was read to look at the newest"
        assert _u(3) in read[0].values()

        await env.conn.execute("UPDATE tournaments SET ended_at = $2 WHERE id = $1", _u(3), ago(3))
        await _tick(env)
        assert await _open_async(env) == 1
        await _tick(env)
        assert await _open_async(env) == 1               # an open one stops the function before that read
    inv_pg.case(monkeypatch, body, prefix="qla")
