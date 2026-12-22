"""Migration 495 on PostgreSQL: its eight indexes, its last step, its rollback.

Each case builds a schema of its own (cf_pg.case with with_355=False never
comes from the pool) and runs the file as psql does, one statement at a time,
each index build outside of a transaction. CF_TEST_PG_DSN names the database;
unset, the cases fail (cf_pg.require_live_pg)."""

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
from test_migration_headers import _top_level_statements  # noqa: E402

SQL = os.path.join(HERE, "..", "sql")
FILE = "495_player_and_feed_indexes.sql"
BACK = "rollback_495_player_and_feed_indexes.sql"
WANT = {   # written here, not read from the file
    "idx_ranked_series_player1_status": "ranked_series",
    "idx_ranked_series_player2_status": "ranked_series",
    "idx_ranked_series_completed": "ranked_series",
    "idx_team_series_completed": "team_series",
    "idx_ovt_series_completed": "ovt_series",
    "idx_ffa_matches_ended": "ffa_matches",
    "idx_gold_tx_reference": "gold_transactions",
    "idx_spectate_leases_game_all": "spectate_leases",
}
STATE = ("SELECT c.relname AS name, t.relname AS tab, c.oid, i.indisvalid AS valid"
         "  FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_class t ON t.oid = i.indrelid"
         " WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())"
         "   AND c.relname = ANY($1::text[])")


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


async def _state(conn):
    return {r["name"]: (r["tab"], r["oid"], r["valid"]) for r in await conn.fetch(STATE, list(WANT))}


async def _all_indexes(conn):
    """Every index of the case's schema: name to oid."""
    return {r["name"]: r["oid"] for r in await conn.fetch(
        "SELECT c.relname AS name, c.oid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid"
        " WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())")}


def _case(body):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("m495", with_355=False) as (c, _sm):
            await c.seal()
            await body(c)
    asyncio.run(go())


def test_the_file_makes_the_eight_and_a_second_run_changes_nothing():
    async def body(c):
        await _apply(c.conn, BACK)
        assert await _state(c.conn) == {}, "the build's own indexes were not dropped"
        await _apply(c.conn, FILE)
        first = await _state(c.conn)
        assert {n: s[0] for n, s in first.items()} == WANT, first
        assert all(s[2] for s in first.values()), first
        await _apply(c.conn, FILE)
        assert await _state(c.conn) == first, "a second run made an index again"
    _case(body)


def test_the_rollback_drops_the_eight_and_no_other_and_runs_twice():
    """Every index of the schema is compared, one on a table that 495 does not
    touch among them."""
    async def body(c):
        await _apply(c.conn, FILE)
        await c.conn.execute("CREATE INDEX unrelated_to_495 ON players (display_name)")
        try:
            before = await _all_indexes(c.conn)
            assert set(WANT) < set(before) and "unrelated_to_495" in before
            for _ in range(2):
                await _apply(c.conn, BACK)
                assert await _all_indexes(c.conn) == {n: o for n, o in before.items() if n not in WANT}
        finally:
            await c.conn.execute("DROP INDEX unrelated_to_495")     # the case's drop admits no object made after the seal
        await _apply(c.conn, FILE)
    _case(body)


@pytest.mark.parametrize("name,ddl", [
    ("idx_ranked_series_player1_status",
     "CREATE INDEX idx_ranked_series_player1_status ON ranked_series (player1_id)"),
    ("idx_ovt_series_completed",
     "CREATE INDEX idx_ovt_series_completed ON ovt_series (completed_at)"),
    ("idx_ffa_matches_ended",
     "CREATE INDEX idx_ffa_matches_ended ON ffa_matches (ended_at) WHERE invalidated_at IS NOT NULL"),
    ("idx_team_series_completed",
     "CREATE INDEX idx_team_series_completed ON ranked_series (completed_at) WHERE status = 'completed'"),
    ("idx_spectate_leases_game_all",
     "CREATE UNIQUE INDEX idx_spectate_leases_game_all ON spectate_leases (game_id)"),
], ids=["columns", "no condition", "other condition", "other table", "unique"])
def test_both_files_refuse_an_index_of_the_name_that_is_defined_otherwise(name, ddl):
    """495's last step names it, and so does the rollback, before its first
    DROP: that index and the other seven still stand."""
    async def body(c):
        await _apply(c.conn, FILE)
        await c.conn.execute("DROP INDEX %s" % name)
        await c.conn.execute(ddl)
        before = await _all_indexes(c.conn)
        with pytest.raises(asyncpg.RaiseError) as ex:
            await _apply(c.conn, FILE)
        assert ex.value.args[0].endswith("defined otherwise: %s" % name), str(ex.value)   # args[0]: without the HINT
        with pytest.raises(asyncpg.RaiseError) as ex:
            await _apply(c.conn, BACK)
        assert ex.value.args[0].endswith("not the index of migration 495: %s" % name), str(ex.value)
        assert await _all_indexes(c.conn) == before
        await c.conn.execute("DROP INDEX %s" % name)       # by hand, as both hints say
        await _apply(c.conn, FILE)
        assert {n: s[0] for n, s in (await _state(c.conn)).items()} == WANT
    _case(body)


def test_the_rollback_refuses_an_index_that_a_constraint_holds():
    """An exclusion constraint of the name, on the same table and columns, in
    the place the file drops last. PostgreSQL drops no such index by itself, so
    without the look the file would stop there with the other seven gone."""
    name = "idx_ranked_series_player1_status"

    async def body(c):
        assert _statements(BACK)[-1].split()[-1].rstrip(";") == name
        await _apply(c.conn, FILE)
        await c.conn.execute("DROP INDEX %s" % name)
        await c.conn.execute("ALTER TABLE ranked_series ADD CONSTRAINT %s EXCLUDE USING btree"
                             " (player1_id WITH =, status WITH =)" % name)
        before = await _all_indexes(c.conn)
        assert set(WANT) < set(before)
        # red before this change: DependentObjectsStillExistError at the last DROP
        with pytest.raises(asyncpg.RaiseError) as ex:
            await _apply(c.conn, BACK)
        assert ex.value.args[0].endswith("not the index of migration 495: %s" % name), str(ex.value)
        assert await _all_indexes(c.conn) == before
        await c.conn.execute("ALTER TABLE ranked_series DROP CONSTRAINT %s" % name)
        await _apply(c.conn, FILE)
        assert {n: s[0] for n, s in (await _state(c.conn)).items()} == WANT
    _case(body)


def test_the_rollback_refuses_a_name_that_leads_to_another_schema():
    """A temporary table's index hides the one of 495: DROP INDEX by name
    would take the temporary one."""
    async def body(c):
        await _apply(c.conn, FILE)
        before = await _all_indexes(c.conn)
        await c.conn.execute("CREATE TEMP TABLE gold_transactions (reference_id text)")
        try:
            await c.conn.execute("CREATE INDEX idx_gold_tx_reference ON pg_temp.gold_transactions (reference_id)"
                                 " WHERE reference_id IS NOT NULL")
            with pytest.raises(asyncpg.RaiseError) as ex:
                await _apply(c.conn, BACK)
            assert ex.value.args[0].endswith("not the index of migration 495: idx_gold_tx_reference"), str(ex.value)
            assert await c.conn.fetchval("SELECT to_regclass('pg_temp.idx_gold_tx_reference') IS NOT NULL")
            assert await _all_indexes(c.conn) == before
        finally:
            await c.conn.execute("DROP TABLE pg_temp.gold_transactions")
        await _apply(c.conn, BACK)
        assert await _state(c.conn) == {}
    _case(body)


def test_the_last_step_refuses_a_build_that_was_stopped():
    """The index left by the stopped build has the right table, column and
    condition: only that it is not valid tells it apart."""
    async def body(c):
        await _apply(c.conn, FILE)
        await c.conn.execute("DROP INDEX idx_gold_tx_reference")
        build = [s for s in _statements(FILE) if "idx_gold_tx_reference" in s and s.startswith("CREATE")]
        assert len(build) == 1, build
        side = await harness.connect_bound(c.dsn, c.schema)
        try:
            await side.execute("BEGIN")
            await side.execute("LOCK TABLE gold_transactions IN ROW EXCLUSIVE MODE")   # a writer's lock
            await c.conn.execute("SET statement_timeout = '1500ms'")
            with pytest.raises(asyncpg.QueryCanceledError):
                await c.conn.execute(build[0])
            await c.conn.execute("RESET statement_timeout")
            await side.execute("ROLLBACK")
        finally:
            await side.close()
        left = await _state(c.conn)
        assert left["idx_gold_tx_reference"][2] is False, left
        with pytest.raises(asyncpg.RaiseError) as ex:
            await _apply(c.conn, FILE)
        assert ex.value.args[0].endswith("defined otherwise: idx_gold_tx_reference"), str(ex.value)
        await _apply(c.conn, BACK)
        await _apply(c.conn, FILE)
        assert all(s[2] for s in (await _state(c.conn)).values())
    _case(body)
