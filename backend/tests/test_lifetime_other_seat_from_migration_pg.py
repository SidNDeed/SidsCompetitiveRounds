"""Migration 479 (R-226): the moment before which no api had counted the other
seat of a 1v1 game, and its rollback, which keeps it.

The first group reads text alone; the second needs a database (the harness's
DSN and its rule: missing means a failure, never a silent skip).
"""
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "api"))

import test_migration_reruns as reruns  # noqa: E402

FILES = {"migration": "479_lifetime_other_seat_from.sql",
         "rollback": "rollback_479_lifetime_other_seat_from.sql"}
KEY = "lifetime_other_seat_from"


def _sql(which):
    return (reruns.SQL_DIR / FILES[which]).read_text(encoding="utf-8")


@pytest.mark.parametrize("which", sorted(FILES))
def test_the_transaction_is_explicit_and_bounded(which):
    stmts = [" ".join(s.split()) for s in reruns._top_level_statements(_sql(which))]
    n = len(reruns._391_TIMEOUTS)
    assert stmts[0] == "BEGIN" and stmts[-1] == "COMMIT"
    assert tuple(stmts[1:1 + n]) == reruns._391_TIMEOUTS
    assert reruns._391_hold_bound(stmts) <= reruns._391_HOLD_BOUND_S
    assert reruns._391_commit_waits_locally(stmts)


def _order_line(text):
    """The header states, above the first statement, that the file goes first."""
    at = text.find("\n-- DEPLOY ORDER: THIS FILE FIRST")
    return 0 < at < text.index("\nBEGIN;")


def test_the_header_names_the_deploy_order():
    assert _order_line(_sql("migration"))


def test_control_a_header_without_the_order_is_seen():
    text = _sql("migration")
    assert text.count("DEPLOY ORDER: THIS FILE FIRST") == 1
    assert not _order_line(text.replace("DEPLOY ORDER: THIS FILE FIRST", "THIS FILE"))


@pytest.fixture
def pg():
    if reruns.DSN and reruns.asyncpg is not None:
        return
    if reruns.OPTOUT:
        pytest.skip("migration coverage deliberately waived for this run")
    pytest.fail("%s is unset or asyncpg is missing: 479 was not applied" % reruns.DSN_VAR)


async def _over(steps):
    schema = "m479_%s" % uuid.uuid4().hex[:10]
    conn = await reruns.asyncpg.connect(reruns.DSN)
    try:
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        await conn.execute('SET search_path TO "%s"' % schema)
        return await steps(conn)
    finally:
        try:
            await conn.execute("ROLLBACK")
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await conn.close()


async def _moment(conn):
    return await conn.fetchval("SELECT applied_at FROM stats_epoch_resets WHERE epoch_key = $1", KEY)


def _first_and_later(migration, between=None):
    """The moment after the first run, set an hour back, and after a later run."""
    async def go(conn):
        await conn.execute(_sql("migration"))
        await conn.execute("UPDATE stats_epoch_resets SET applied_at = applied_at - interval '1 hour'")
        first = await _moment(conn)
        if between:
            await conn.execute(between)
        await conn.execute(migration)
        return first, await _moment(conn), await conn.fetchval("SELECT count(*) FROM stats_epoch_resets")
    return reruns._run(_over(go))


def test_a_later_run_keeps_the_first_moment(pg):
    first, later, rows = _first_and_later(_sql("migration"))
    assert first is not None and later == first and rows == 1


def test_control_a_moment_written_anew_is_seen(pg):
    keep = "ON CONFLICT (epoch_key) DO NOTHING"
    text = _sql("migration")
    assert text.count(keep) == 1
    first, later, _rows = _first_and_later(
        text.replace(keep, "ON CONFLICT (epoch_key) DO UPDATE SET applied_at = now()"))
    assert later > first


def test_the_rollback_keeps_the_moment_and_a_second_landing_does_too(pg):
    first, later, rows = _first_and_later(_sql("migration"), between=_sql("rollback"))
    assert later == first and rows == 1


def test_control_a_rollback_that_removes_the_row_is_seen(pg):
    """The next run of 479 then writes a later moment, past games already counted."""
    first, later, _rows = _first_and_later(
        _sql("migration"), between="DELETE FROM stats_epoch_resets WHERE epoch_key = '%s'" % KEY)
    assert later > first


def test_479_runs_beside_259_in_either_order(pg):
    """259 makes the same table and looks at its own key."""
    sql_259 = (reruns.SQL_DIR / "259_reset_bullet_lifetime_epoch2.sql").read_text(encoding="utf-8")

    async def one(conn, order):
        await conn.execute("CREATE TABLE players (id int, bullets_fired bigint, bullets_hit bigint);"
                           "INSERT INTO players VALUES (1, 7, 3)")
        for sql in order:
            await conn.execute(sql)
        return ([r[0] for r in await conn.fetch("SELECT epoch_key FROM stats_epoch_resets ORDER BY 1")],
                await conn.fetchval("SELECT bullets_fired FROM players"))
    want = (["bullets_epoch2", KEY], 0)
    for order in ((sql_259, _sql("migration")), (_sql("migration"), sql_259)):
        assert reruns._run(_over(lambda c, o=order: one(c, o))) == want
