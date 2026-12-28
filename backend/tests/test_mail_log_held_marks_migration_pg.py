"""Migration 497 (the mail's relay mark, the censored send's key, the held walk's place and hash, the log name's index, the
index of an item's copies) and its rollback, on PostgreSQL, in a schema of the case's own, statement by statement as psql runs them.

Applied twice it changes nothing; the rollback takes away exactly its own objects and can run twice; applied again it stands. A
schema with it holds an api that does not know the columns: every INSERT into the four tables names its columns, none of the
new ones is NOT NULL or has a default, so a row written without them is taken. While the index of the copies is built, the lock
that every purchase takes on player_items is still given; built the plain way it is not.

The file through psql, as the landing tools apply it, and an index that a stopped build left not valid:
test_mail_log_migration_through_psql_pg.py."""
import asyncio
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cf_pg  # noqa: E402

SQL = os.path.join(HERE, "..", "sql")
NEW = {("mail_messages", "relay_owed_at"), ("mail_censor_hits", "idempotency_key"),
       ("deleted_steam_ids", "held_walked_to"), ("match_report_quarantine", "scrub_seen")}
INDEXES = {"ix_mail_messages_relay_owed", "ix_bug_reports_log_filename", "idx_player_items_item"}
TABLES = sorted({t for t, _c in NEW} | {"bug_reports", "player_items"})
ALONE = {"": "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_player_items_item\n    ON player_items (item_id);\n",
         "rollback_": "DROP INDEX CONCURRENTLY IF EXISTS idx_player_items_item;\n"}
BOUND = ("SET statement_timeout = '3min';\n", "RESET statement_timeout;\n")       # in front of ALONE's statement and behind it


def _read(prefix):
    path = os.path.join(SQL, prefix + "497_mail_log_and_held_marks.sql")
    return io.open(path, encoding="utf-8").read()


async def _run(conn, text):
    """As psql runs the file: one text of several statements would be one transaction, which CONCURRENTLY refuses."""
    for statement in cf_pg.lh._split_sql(text):
        await conn.execute(statement)


async def _shape(conn):
    cols = {(r["table_name"], r["column_name"]): (r["is_nullable"], r["column_default"]) for r in await conn.fetch(
        "SELECT table_name, column_name, is_nullable, column_default FROM information_schema.columns"
        " WHERE table_schema = current_schema() AND table_name = ANY($1::text[])", TABLES)}
    idx = {r["indexname"] for r in await conn.fetch(
        "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema() AND tablename = ANY($1::text[])", TABLES)}
    return cols, idx


def test_the_file_and_its_rollback():
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("mwmig", dsn=cf_pg.DSN) as (c, _sm):
            cols, idx = await _shape(c.conn)
            assert NEW <= set(cols) and INDEXES <= idx, (NEW - set(cols), INDEXES - idx)
            assert {cols[n][0] for n in NEW} == {"YES"}, {n: cols[n] for n in NEW}
            assert {re.sub(r"::.*", "", cols[n][1] or "NULL") for n in NEW} == {"NULL"}, {n: cols[n] for n in NEW}
            up, down = _read(""), _read("rollback_")
            await _run(c.conn, up)
            assert await _shape(c.conn) == (cols, idx), "a second run changed something"
            for _ in range(2):
                await _run(c.conn, down)
                without = await _shape(c.conn)
                assert set(cols) - set(without[0]) == NEW and idx - without[1] == INDEXES, "the rollback took something else"
            await _run(c.conn, up)
            assert await _shape(c.conn) == (cols, idx)
    asyncio.run(go())


def test_a_purchase_is_written_while_the_index_is_built():
    """A purchase that was open when the build began keeps the build waiting. The next purchase's lock on the table is given at
    once all the same, and the build ends when the first one does. Control: the same statement without CONCURRENTLY holds it."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("mwmig3", dsn=cf_pg.DSN) as (c, _sm):
            first, second = [await cf_pg._asyncpg.connect(cf_pg.DSN, server_settings={"search_path": c.schema}) for _ in range(2)]
            pid = await c.conn.fetchval("SELECT pg_backend_pid()")

            async def waits(build):
                for _ in range(100):
                    if build.done() or await first.fetchval("SELECT cardinality(pg_blocking_pids($1)) > 0", pid):
                        return not build.done()
                    await asyncio.sleep(0.05)
                return False

            async def given():
                try:
                    async with second.transaction():
                        await second.execute("SET LOCAL lock_timeout = '1s'")
                        await second.execute("LOCK TABLE player_items IN ROW EXCLUSIVE MODE")
                except cf_pg._asyncpg.LockNotAvailableError:
                    return False
                return True

            try:
                for sql, want in ((ALONE[""], True), (ALONE[""].replace(" CONCURRENTLY", ""), False)):
                    await _run(c.conn, ALONE["rollback_"])
                    build = None
                    try:
                        async with first.transaction():
                            await first.execute("LOCK TABLE player_items IN ROW EXCLUSIVE MODE")
                            build = asyncio.ensure_future(c.conn.execute(sql))
                            assert await waits(build), ("the build did not wait for the open purchase", sql)
                            assert await given() is want, sql
                    finally:                    # the purchase has ended here: the build ends before the case is cleaned up
                        if build is not None:
                            await asyncio.wait([build], timeout=30)
                    await asyncio.wait_for(build, 30)
                    assert "idx_player_items_item" in (await _shape(c.conn))[1], sql
            finally:
                await first.close()
                await second.close()
    asyncio.run(go())


def test_every_writer_names_its_columns():
    """What lets the api be rolled back alone: no INSERT into the four tables, in any module of the api, is positional."""
    api = os.path.join(HERE, "..", "api")
    seen = 0
    for name in sorted(os.listdir(api)):
        if name.endswith(".py"):
            src = io.open(os.path.join(api, name), encoding="utf-8").read()
            for m in re.finditer(r"INSERT INTO (%s)\b(.{0,40})" % "|".join(sorted({t for t, _c in NEW})), src, re.S):
                seen += 1
                assert re.match(r"[\s\"']*\(", m.group(2)), (name, m.group(0))
    assert seen >= 3, seen


SETS = ["SET LOCAL lock_timeout = '5s';", "SET LOCAL idle_in_transaction_session_timeout = '5s';",
        "SET LOCAL statement_timeout = '25s';", "SET LOCAL synchronous_commit = local;"]


def _transactions(text):
    """The file's transactions, each as its lines without comments and blanks; one statement stands outside of them, ALONE's,
    between the two lines of its bound."""
    alone = [BOUND[0] + a + BOUND[1] for a in ALONE.values()]
    assert sum(text.count("COMMIT;\n\n" + a) + text.count("\n\n" + a + "\nBEGIN;") for a in alone) >= 1, "ALONE moved, or its bound"
    for a in alone:
        text = text.replace(a, "")
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("--")]
    out = []
    for part in "\n".join(lines).split("BEGIN;\nSET LOCAL")[1:]:
        got = ("BEGIN;\nSET LOCAL" + part).splitlines()
        assert got[-1] == "COMMIT;", got[-1]
        out.append(got)
    assert sum(len(t) for t in out) == len(lines), "a statement outside of a transaction"
    return out


def test_one_table_to_a_transaction_and_its_four_lines():
    """The house's form (lesson 1072), for each transaction of both files. One of them gives way after 1 s: the step that takes away
    what a stopped build left, for nothing in the api waits for it."""
    for prefix, count in (("", 7), ("rollback_", 5)):
        parts = _transactions(_read(prefix))
        assert len(parts) == count, (prefix, len(parts))
        for t in parts:
            want = ["SET LOCAL lock_timeout = '1s';"] + SETS[1:] if t[5] == "DO $m497a$" else SETS
            assert t[1:5] == want and not any("SET LOCAL" in ln for ln in t[5:]), t[:6]
            body = "\n".join(t[5:-1])
            named = set(re.findall(r"ALTER TABLE (\w+)|\bON (\w+) \(|DROP INDEX IF EXISTS ix_(mail_messages|bug_reports)_", body))
            assert len({x for hit in named for x in hit if x}) == (0 if body.startswith("DO ") else 1), (prefix, named)


def test_a_file_that_stopped_half_way_is_run_again_and_a_wrong_object_is_refused():
    cf_pg.require_live_pg()

    async def refused(conn, up, want):
        try:
            await _run(conn, up)
        except Exception as ex:      # asyncpg's own class of a RAISE
            await conn.execute("ROLLBACK")
            assert "post-check FAILED" in str(ex) and want in str(ex) and "rollback_" in (getattr(ex, "hint", "") or ""), repr(ex)
        else:
            raise AssertionError("taken: " + want)

    async def go():
        async with cf_pg.case("mwmig2", dsn=cf_pg.DSN) as (c, _sm):
            whole, up, down = await _shape(c.conn), _read(""), _read("rollback_")
            await _run(c.conn, down)
            for n in (1, 3):
                await _run(c.conn, "\n".join("\n".join(t) for t in _transactions(up)[:n]))
                await _run(c.conn, up)
                assert await _shape(c.conn) == whole, n
                await _run(c.conn, down)
            await c.conn.execute("ALTER TABLE mail_censor_hits ADD COLUMN idempotency_key text")
            await refused(c.conn, up, "mail_censor_hits.idempotency_key is text, not uuid")
            await _run(c.conn, down)
            await _run(c.conn, up)
            assert await _shape(c.conn) == whole
    asyncio.run(go())
