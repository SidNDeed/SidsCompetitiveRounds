"""Migration 502 on PostgreSQL: what it drops, what it refuses, its rollback,
and what a stamp on a series costs afterwards.

Each case builds a schema of its own (cf_pg.case with with_355=False never
comes from the pool). The build replays 502 as well, so a case makes the three
indexes again with the rollback file first. Both files run as psql runs them,
one statement at a time, each drop and each build outside of a transaction.
CF_TEST_PG_DSN names the database; unset, the cases fail
(cf_pg.require_live_pg)."""

import asyncio
import os
import sys

import asyncpg
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cf_pg  # noqa: E402
import ladder_pg_harness as harness  # noqa: E402
import models  # noqa: E402
from test_migration_headers import _top_level_statements  # noqa: E402

SQL = os.path.join(HERE, "..", "sql")
FILE = "502_indexes_once.sql"
BACK = "rollback_502_indexes_once.sql"
# As the primary and the standby wrote them on 22 December 2026.
LIVE = {
    "idx_card_offers_card": "CREATE INDEX idx_card_offers_card ON public.card_offers USING btree (card_name)",
    "ix_ffa_card_offers_card":
        "CREATE INDEX ix_ffa_card_offers_card ON public.ffa_card_offers USING btree (card_name)",
    "idx_ranked_series_last_activity":
        "CREATE INDEX idx_ranked_series_last_activity ON public.ranked_series USING btree (last_activity_at DESC)"
        " WHERE ((status)::text = 'active'::text)",
}


def _statements(name):
    with open(os.path.join(SQL, name), encoding="utf-8") as fh:
        return _top_level_statements(fh.read())


async def _apply(conn, name):
    """The file, stopping at the first refused statement as the migrate
    wrapper's psql does; the open transaction then ends with the connection's
    ROLLBACK."""
    try:
        for s in _statements(name):
            await conn.execute(s)
    except asyncpg.PostgresError:
        if conn.is_in_transaction():
            await conn.execute("ROLLBACK")
        raise


async def _indexes(c):
    """Every index of the case's schema: name to (oid, valid, definition with
    the schema written as public)."""
    return {r["name"]: (r["oid"], r["valid"], r["def"].replace(" ON %s." % c.schema, " ON public."))
            for r in await c.conn.fetch(
                "SELECT c.relname AS name, c.oid, i.indisvalid AS valid, pg_get_indexdef(c.oid) AS def"
                "  FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid"
                " WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())")}


def _case(body):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("m502", with_355=False) as (c, sm):
            await _apply(c.conn, BACK)
            await c.seal()
            await body(c, sm)
    asyncio.run(go())


async def _refused(conn, name, end):
    with pytest.raises(asyncpg.RaiseError) as ex:
        await _apply(conn, name)
    assert ex.value.args[0].endswith(end), str(ex.value)     # args[0]: without the HINT


async def _stopped_build(c, name, table):
    """`name` is dropped and built again, and the build is stopped while it
    waits for a writer: the index is left not valid."""
    build = (await _indexes(c))[name][2].replace(" ON public.", " ON ").replace("INDEX ", "INDEX CONCURRENTLY ", 1)
    await c.conn.execute("DROP INDEX %s" % name)
    side = await harness.connect_bound(c.dsn, c.schema)
    try:
        await side.execute("BEGIN")
        await side.execute("LOCK TABLE %s IN ROW EXCLUSIVE MODE" % table)
        await c.conn.execute("SET statement_timeout = '1500ms'")
        with pytest.raises(asyncpg.QueryCanceledError):
            await c.conn.execute(build)
        await c.conn.execute("RESET statement_timeout")
        await side.execute("ROLLBACK")
    finally:
        await side.close()
    assert (await _indexes(c))[name][1] is False


def test_the_file_drops_the_three_and_no_other_and_the_rollback_builds_them_as_they_were():
    """Every index of the schema is compared; both files run twice."""
    async def body(c, _sm):
        before = await _indexes(c)
        assert {n: before[n][2] for n in LIVE} == LIVE
        assert all(before[n][1] for n in LIVE)
        rest = {n: x for n, x in before.items() if n not in LIVE}
        for _ in range(2):
            await _apply(c.conn, FILE)
            assert await _indexes(c) == rest
        await _apply(c.conn, BACK)
        after = await _indexes(c)
        assert {n: x[1:] for n, x in after.items()} == {n: x[1:] for n, x in before.items()}
        await _apply(c.conn, BACK)
        assert await _indexes(c) == after, "a second run made an index again"
    _case(body)


@pytest.mark.parametrize("name,ddl", [
    ("idx_card_offers_card", "CREATE INDEX idx_card_offers_card ON card_offers (card_name, id)"),
    ("idx_ranked_series_last_activity", "CREATE INDEX idx_ranked_series_last_activity"
                                        " ON ranked_series (last_activity_at DESC) WHERE status = 'completed'"),
    ("idx_card_offers_card", "CREATE INDEX idx_card_offers_card ON ffa_card_offers (card_name)"),
    ("ix_ffa_card_offers_card", "CREATE UNIQUE INDEX ix_ffa_card_offers_card ON ffa_card_offers (card_name)"),
], ids=["columns", "other condition", "other table", "unique"])
def test_both_files_refuse_an_index_of_the_name_that_is_defined_otherwise(name, ddl):
    """Neither changes anything."""
    async def body(c, _sm):
        await c.conn.execute("DROP INDEX %s" % name)
        await c.conn.execute(ddl)
        before = await _indexes(c)
        await _refused(c.conn, FILE, "not the index this file drops: %s" % name)
        await _refused(c.conn, BACK, "defined otherwise: %s" % name)
        assert await _indexes(c) == before
        await c.conn.execute("DROP INDEX %s" % name)       # by hand, as both hints say
        await _apply(c.conn, BACK)
    _case(body)


def test_the_file_refuses_an_index_that_a_constraint_holds():
    """An exclusion constraint of the name, on the same table and column, in
    the place the file drops last. PostgreSQL drops no such index by itself, so
    without the look the file would stop there with the other two gone."""
    name = "ix_ffa_card_offers_card"

    async def body(c, _sm):
        assert _statements(FILE)[-2].split()[-1].rstrip(";") == name
        await c.conn.execute("DROP INDEX %s" % name)
        await c.conn.execute("ALTER TABLE ffa_card_offers ADD CONSTRAINT %s"
                             " EXCLUDE USING btree (card_name WITH =)" % name)
        before = await _indexes(c)
        # red before this change: DependentObjectsStillExistError at the last DROP
        await _refused(c.conn, FILE, "not the index this file drops: %s" % name)
        await _refused(c.conn, BACK, "defined otherwise: %s" % name)
        assert await _indexes(c) == before
        await c.conn.execute("ALTER TABLE ffa_card_offers DROP CONSTRAINT %s" % name)
        await _apply(c.conn, BACK)
        assert set(LIVE) <= set(await _indexes(c))
    _case(body)


@pytest.mark.parametrize("ddl", [
    "DROP TABLE ffa_card_offers CASCADE;"
    " CREATE TABLE ffa_card_offers (id bigint, card_name varchar(64) NOT NULL) PARTITION BY LIST (card_name);"
    " CREATE INDEX ix_ffa_card_offers_card ON ffa_card_offers (card_name)",
    "CREATE TABLE offers_parent (LIKE ffa_card_offers) PARTITION BY LIST (card_name);"
    " ALTER TABLE offers_parent ATTACH PARTITION ffa_card_offers DEFAULT;"
    " CREATE INDEX offers_parent_card ON offers_parent (card_name)",
], ids=["partitioned", "attached"])
def test_both_files_refuse_the_index_of_a_partitioned_table_and_one_attached_to_it(ddl):
    """PostgreSQL drops neither CONCURRENTLY by itself, so without the look the
    file would stop there with the other two gone. The way back stops too: at
    its build on the partitioned table, at its last step for the attached one."""
    name = "ix_ffa_card_offers_card"

    async def body(c, _sm):
        await c.conn.execute(ddl)
        await c.seal()      # declares what the setup made; a new object that a file leaves still refuses the case's drop
        before = await _indexes(c)
        assert set(LIVE) <= set(before)
        await _refused(c.conn, FILE, "not the index this file drops: %s" % name)
        assert await _indexes(c) == before
        with pytest.raises(asyncpg.PostgresError):
            await _apply(c.conn, BACK)
        assert await _indexes(c) == before
    _case(body)


def test_a_stopped_build_of_the_rollback_is_named_and_502_clears_it():
    name = "idx_card_offers_card"

    async def body(c, _sm):
        await _stopped_build(c, name, "card_offers")
        await _refused(c.conn, BACK, "defined otherwise: %s" % name)
        await _apply(c.conn, FILE)
        assert not set(LIVE) & set(await _indexes(c))
        await _apply(c.conn, BACK)
        assert (await _indexes(c))[name][1] is True
    _case(body)


def test_a_drop_stops_when_a_transaction_holds_its_table_too_long_and_a_second_run_ends_it():
    """A read of card_offers stays open. The file's own limit is asked as
    text; the wait here runs with a shorter one."""
    async def body(c, _sm):
        st = [s.strip() for s in _statements(FILE)]
        assert [s.split()[0] for s in st[-5:]] == ["SET", "DROP", "DROP", "DROP", "SET"]
        assert st[-5] == "SET lock_timeout = '10s'" and st[-1] == "SET lock_timeout = DEFAULT"
        back = [s.strip() for s in _statements(BACK)]        # the way back holds the same limit over its three builds
        assert [s.split()[0] for s in back[:5]] == ["SET", "CREATE", "CREATE", "CREATE", "SET"]
        assert (back[0], back[4]) == (st[-5], st[-1])
        before = await _indexes(c)
        limit = await c.conn.fetchval("SHOW lock_timeout")
        side = await harness.connect_bound(c.dsn, c.schema)
        try:
            await side.execute("BEGIN")
            await side.execute("SELECT 1 FROM card_offers LIMIT 1")
            with pytest.raises(asyncpg.LockNotAvailableError):
                for s in st[:-5] + ["SET lock_timeout = '300ms'"] + st[-4:]:
                    await c.conn.execute(s)
            await c.conn.execute("RESET lock_timeout")
            left = await _indexes(c)
            assert "idx_ranked_series_last_activity" not in left
            assert left["idx_card_offers_card"][1] is False
            assert left["ix_ffa_card_offers_card"] == before["ix_ffa_card_offers_card"]
            await side.execute("ROLLBACK")
        finally:
            await side.close()
        # The rollback names the index left behind; the way back is 502 once more, then the rollback.
        await _refused(c.conn, BACK, "defined otherwise: idx_card_offers_card")
        await _apply(c.conn, FILE)
        assert await _indexes(c) == {n: x for n, x in before.items() if n not in LIVE}
        assert await c.conn.fetchval("SHOW lock_timeout") == limit
        await _apply(c.conn, BACK)
        after = await _indexes(c)
        assert {n: x[1:] for n, x in after.items()} == {n: x[1:] for n, x in before.items()}
    _case(body)


async def _cheap(conn, table, statement, *args):
    """(updates, cheap updates) of the statement: the counters of its own
    transaction, read before and after it."""
    count = "SELECT n_tup_upd, n_tup_hot_upd FROM pg_stat_xact_user_tables WHERE relid = $1::text::regclass"
    async with conn.transaction():
        first = await conn.fetchrow(count, table)
        await conn.execute(statement, *args)
        return tuple(b - a for a, b in zip(first, await conn.fetchrow(count, table)))


def test_a_stamp_on_a_series_becomes_a_cheap_update_and_a_presence_does_not():
    """players keeps an index on last_seen, which every presence changes."""
    stamp = "UPDATE ranked_series SET last_activity_at = clock_timestamp() WHERE id = $1"
    seen = "UPDATE players SET last_seen = clock_timestamp() WHERE id = $1"

    async def body(c, sm):
        async with sm() as db:
            a, b = (models.Player(steam_id="90000000%d" % n, display_name="p%d" % n) for n in (1, 2))
            db.add_all([a, b])
            await db.flush()
            s = models.RankedSeries(player1_id=a.id, player2_id=b.id, status="active")
            db.add(s)
            await db.commit()
            sid, pid = s.id, a.id
        assert await _cheap(c.conn, "ranked_series", stamp, sid) == (1, 0)
        assert await _cheap(c.conn, "players", seen, pid) == (1, 0)
        await _apply(c.conn, FILE)
        assert await _cheap(c.conn, "ranked_series", stamp, sid) == (1, 1)
        assert await _cheap(c.conn, "players", seen, pid) == (1, 0)
    _case(body)
