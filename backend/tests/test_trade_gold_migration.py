"""Migration 434 (TRADE-GOLD-1): its form, and its statements RUN.

PURE (no database): both files are BEGIN, the four SET LOCAL lines of
learning #1072, ONE DO block, COMMIT; the hold before COMMIT is at most
30 s and the COMMIT waits for no standby; the header names its deploy order
before the first statement; the rollback's copy of 353's guard body is
353's text exactly, and 434's body differs from it only by the lines the
gold design adds.

DATABASE (SCR_MIGRATION_TEST_PG_DSN, the migration suite's variable; each
test in its own throwaway schema, dropped after): the prerequisite is
353's own pc_trades statement and guard function, sliced from the file, over
a players table of ids. 434 applies, a second run replaces no constraint,
index or function body and writes no row of pg_class, pg_attribute,
pg_attrdef, pg_constraint, pg_index, pg_depend, pg_description, pg_trigger
or pg_proc belonging to the schema's objects (xmin and ctid; the mutant that
replaces the guard with its own identical body on every run is seen); with
none of its columns and tables standing it makes and marks each (the mutant
that leaves one mark unwritten is seen); every state in which a column or a
table of its names stands without its mark, or some stand and some do not,
is refused with the catalog rows and the row counts as before the run, each
case beside the mutant (the mark's test removed, or the refusals removed)
under which it is not refused, and a control with nothing planted that
applies under the file and every mutant; a function of the guard's name with
a third definition is refused; the rollback refuses an unmarked column and
an unmarked table; the CHECKs admit the three shapes
(cards for cards, gold for cards, cards and gold for cards) at 1 and 2000
and refuse 2001, a negative, gold on both sides, gold for nothing and an
empty side without gold; the guard refuses a change of either gold column;
the rollback refuses while a row holds gold, changing nothing, and otherwise
restores 353's CHECK and 353's guard body byte for byte, and its second run
changes nothing.

Without the DSN every database test FAILS by name; set
SCR_MIGRATION_TEST_PG_OPTOUT=1 to waive the coverage deliberately.
"""
import asyncio
import hashlib
import os
import re
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_migration_reruns import (  # noqa: E402
    _391_commit_waits_locally, _391_hold_bound, _top_level_statements)

try:
    import asyncpg
except ImportError:                                    # pragma: no cover
    asyncpg = None

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
MIGRATION = "434_pc_trade_gold.sql"
ROLLBACK = "rollback_434_pc_trade_gold.sql"
DSN_VAR = "SCR_MIGRATION_TEST_PG_DSN"
OPTOUT_VAR = "SCR_MIGRATION_TEST_PG_OPTOUT"
DSN = (os.environ.get(DSN_VAR) or "").replace("postgresql+asyncpg://", "postgresql://")
OPTOUT = os.environ.get(OPTOUT_VAR) == "1"

TIMEOUTS = (
    "SET LOCAL lock_timeout = '5s'",
    "SET LOCAL idle_in_transaction_session_timeout = '5s'",
    "SET LOCAL statement_timeout = '25s'",
    "SET LOCAL synchronous_commit = local",
)
GOLD_CHECKS = ("pc_trades_gold_range", "pc_trades_gold_one_side", "pc_trades_gold_for_cards",
               "pc_trades_two_sides_gold", "pc_trades_gold_marks")
GOLD_COLUMNS = ("a_gold", "b_gold", "gold_moved_at", "gold_returned_at")
NEW_TABLES = ("pc_trade_gold_pauses", "pc_trade_review_marks", "pc_trade_review_params")


def _text(name):
    return (SQL_DIR / name).read_text(encoding="utf-8")


def _body(sql, tag):
    """The text between the two `tag` dollar quotes (the prosrc the server keeps)."""
    first = sql.index(tag) + len(tag)
    return sql[first:sql.index(tag, first)]


def _body_353():
    sql = _text("353_pc_trades.sql")
    head = "CREATE OR REPLACE FUNCTION pc_trades_guard() RETURNS trigger AS $$"
    start = sql.index(head) + len(head)
    return sql[start:sql.index("$$ LANGUAGE plpgsql;", start)]


# ── pure ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", [MIGRATION, ROLLBACK])
def test_434_is_begin_four_timeouts_one_do_block_commit(name):
    stmts = [" ".join(s.split()) for s in _top_level_statements(_text(name))]
    assert stmts[0] == "BEGIN" and stmts[-1] == "COMMIT", stmts
    assert tuple(stmts[1:1 + len(TIMEOUTS)]) == TIMEOUTS, stmts[1:1 + len(TIMEOUTS)]
    assert len(stmts) == len(TIMEOUTS) + 3, "exactly one statement before COMMIT: %r" % stmts[1 + len(TIMEOUTS):-1]
    assert stmts[1 + len(TIMEOUTS)].startswith("DO $"), stmts[1 + len(TIMEOUTS)][:40]
    assert _391_commit_waits_locally(stmts), name
    assert _391_hold_bound(stmts) <= 30.0, name


@pytest.mark.parametrize("name", [MIGRATION, ROLLBACK])
def test_434_states_its_order_before_its_first_statement(name):
    sql = _text(name)
    first = sql.find("\nBEGIN;")
    assert first > 0
    if name == MIGRATION:
        line = re.search(r"^--\s*DEPLOY ORDER:\s*(.+)$", sql, re.MULTILINE)
        assert line and "THIS FILE FIRST" in line.group(1).upper(), line
        assert line.start() < first
    else:
        assert re.search(r"^-- ORDER: the api of the gold lane goes first", sql, re.MULTILINE).start() < first


def test_the_rollback_restores_353s_guard_body_exactly():
    assert _body(_text(ROLLBACK), "$g353$") == _body_353()


def test_434s_guard_body_differs_from_353s_only_by_the_gold_lines():
    """The lines 434 removes from 353's body are the three statements an
    empty side cannot pass; the lines it adds are the empty-side form of
    them and the two gold terms of the immutability list. Anything else is a
    change this file does not declare."""
    from collections import Counter
    old = Counter(l.strip() for l in _body_353().splitlines())
    new = Counter(l.strip() for l in _body(_text(MIGRATION), "$g434$").splitlines())
    assert dict(old - new) == {
        "IF array_ndims(NEW.a_prints) IS DISTINCT FROM 1 OR array_ndims(NEW.b_prints) IS DISTINCT FROM 1 THEN": 1,
    }, dict(old - new)
    assert dict(new - old) == {
        "IF (cardinality(NEW.a_prints) > 0 AND array_ndims(NEW.a_prints) IS DISTINCT FROM 1)": 1,
        "OR (cardinality(NEW.b_prints) > 0 AND array_ndims(NEW.b_prints) IS DISTINCT FROM 1) THEN": 1,
        "IF cardinality(NEW.a_prints) > 0 THEN": 1,
        "IF cardinality(NEW.b_prints) > 0 THEN": 1,
        "OR NEW.a_gold IS DISTINCT FROM OLD.a_gold": 1,
        "OR NEW.b_gold IS DISTINCT FROM OLD.b_gold": 1,
        # ADD1 A1: the two money marks
        "IF NEW.gold_moved_at IS NOT NULL OR NEW.gold_returned_at IS NOT NULL THEN": 1,
        "RAISE EXCEPTION 'pc_trades: a new trade carries no gold mark';": 1,
        "IF (OLD.gold_moved_at IS NOT NULL AND NEW.gold_moved_at IS DISTINCT FROM OLD.gold_moved_at)": 1,
        "OR (OLD.gold_returned_at IS NOT NULL AND NEW.gold_returned_at IS DISTINCT FROM OLD.gold_returned_at) THEN": 1,
        "RAISE EXCEPTION 'pc_trades: a gold mark never changes once written';": 1,
        "IF OLD.gold_moved_at IS NULL AND NEW.gold_moved_at IS NOT NULL AND OLD.status IS DISTINCT FROM 'executing' THEN": 1,
        "RAISE EXCEPTION 'pc_trades: gold_moved_at is written only while the trade is executing';": 1,
        "IF OLD.gold_returned_at IS NULL AND NEW.gold_returned_at IS NOT NULL AND OLD.status IS DISTINCT FROM 'executed' THEN": 1,
        "RAISE EXCEPTION 'pc_trades: gold_returned_at is written only while the trade is executed';": 1,
        "IF (NEW.a_gold > 0 OR NEW.b_gold > 0) AND NEW.status = 'executed' AND OLD.status IS DISTINCT FROM 'executed'": 1,
        "IF (NEW.a_gold > 0 OR NEW.b_gold > 0) AND NEW.status = 'reversed' AND OLD.status IS DISTINCT FROM 'reversed'": 1,
        "AND NEW.gold_moved_at IS NULL THEN": 1,
        "AND NEW.gold_returned_at IS NULL THEN": 1,
        "RAISE EXCEPTION 'pc_trades: trade % holds gold and cannot execute before its gold moved', NEW.id;": 1,
        "RAISE EXCEPTION 'pc_trades: trade % holds gold and cannot be reversed before its gold returned', NEW.id;": 1,
        # the mark is written by an UPDATE that keeps the status: allowed
        # only for a mark alone, after the mark checks
        "IF OLD.status = NEW.status": 1,
        "AND (NEW.gold_moved_at IS DISTINCT FROM OLD.gold_moved_at OR NEW.gold_returned_at IS DISTINCT FROM OLD.gold_returned_at)": 1,
        "AND ROW(NEW.closed_at, NEW.closed_by, NEW.close_nonce, NEW.void_reason, NEW.executed_at, NEW.reversed_at, NEW.reversed_by)": 1,
        "IS NOT DISTINCT FROM ROW(OLD.closed_at, OLD.closed_by, OLD.close_nonce, OLD.void_reason, OLD.executed_at, OLD.reversed_at, OLD.reversed_by) THEN": 1,
        "RETURN NEW;                              -- a gold mark alone, written in its own status (checked above)": 1,
        "END IF;": 2 + 7,
    }, dict(new - old)


def test_the_rollback_drops_every_object_434_creates():
    mig, rb = _text(MIGRATION), _text(ROLLBACK)
    for name in GOLD_CHECKS + NEW_TABLES + GOLD_COLUMNS:
        assert name in mig and name in rb, name
    for name in GOLD_CHECKS:
        assert "DROP CONSTRAINT IF EXISTS %s," % name in rb, name
    for name in GOLD_COLUMNS:
        assert re.search(r"DROP COLUMN IF EXISTS %s[,']" % name, rb), name
    assert "ADD CONSTRAINT pc_trades_two_sides'" in rb
    assert "DROP CONSTRAINT pc_trades_two_sides'" in mig


# ── database ────────────────────────────────────────────────────────────────

@pytest.fixture
def pg():
    if DSN and asyncpg is not None:
        return DSN
    if OPTOUT:
        pytest.skip("%s unset and %s=1: 434's database coverage waived for this run" % (DSN_VAR, OPTOUT_VAR))
    pytest.fail("%s is unset (or asyncpg missing): 434 was not applied even once. Set %s=1 to waive."
                % (DSN_VAR, OPTOUT_VAR))


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _prereq_353():
    """players (ids), then 353's own pc_trades statement (with its indexes)
    and its pc_trades_guard function and trigger, sliced from the file."""
    sql = _text("353_pc_trades.sql")
    a = sql.index("CREATE TABLE IF NOT EXISTS pc_trades (")
    b = sql.index("CREATE TABLE IF NOT EXISTS pc_trade_spent_nonces")
    c = sql.index("CREATE OR REPLACE FUNCTION pc_trades_guard()")
    d = sql.index("-- 2. pc_trades_release_holds.")
    return "CREATE TABLE players (id UUID PRIMARY KEY);\n" + sql[a:b] + "\n" + sql[c:d]


async def _schema(dsn):
    conn = await asyncpg.connect(dsn)
    schema = "m434_%s" % uuid.uuid4().hex[:10]
    await conn.execute('CREATE SCHEMA "%s"' % schema)
    await conn.execute('SET search_path TO "%s"' % schema)
    await conn.execute(_prereq_353())
    return conn, schema


async def _drop(conn, schema):
    try:
        await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
    finally:
        await conn.close()


async def _state(conn):
    """Constraint and index OIDs with their definitions, the guard's body,
    and every pc_trades row with its xmin."""
    cons = await conn.fetch("""
        SELECT c.conname, c.oid::int8 AS oid, pg_get_constraintdef(c.oid) AS def
          FROM pg_constraint c JOIN pg_class r ON r.oid = c.conrelid
          JOIN pg_namespace n ON n.oid = r.relnamespace
         WHERE n.nspname = current_schema() ORDER BY 1""")
    idx = await conn.fetch("""
        SELECT i.relname, i.oid::int8 AS oid FROM pg_class i JOIN pg_namespace n ON n.oid = i.relnamespace
         WHERE n.nspname = current_schema() AND i.relkind IN ('i', 'r') ORDER BY 1""")
    src = await conn.fetchval("""
        SELECT p.prosrc FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = current_schema() AND p.proname = 'pc_trades_guard'""")
    rows = await conn.fetch("SELECT t::text || '|' || t.xmin::text AS r FROM pc_trades t ORDER BY 1")
    return ([tuple(r) for r in cons], [tuple(r) for r in idx], src, [r["r"] for r in rows])


async def _players(conn, n=2):
    ids = sorted(uuid.uuid4() for _ in range(n))
    for pid in ids:
        await conn.execute("INSERT INTO players (id) VALUES ($1)", pid)
    return ids


async def _insert(conn, lo, hi, a_prints, b_prints, a_gold=None, b_gold=None):
    cols = "pair_lo, pair_hi, proposer, a_prints, b_prints, digest, propose_nonce, " \
           "proposer_generation, counterparty_generation, expires_at"
    vals = "$1, $2, $1, $3::uuid[], $4::uuid[], 'd', $5, 0, 0, now() + interval '1 hour'"
    args = [lo, hi, a_prints, b_prints, "n" + uuid.uuid4().hex[:12]]
    if a_gold is not None:
        cols += ", a_gold, b_gold"
        vals += ", $6, $7"
        args += [a_gold, b_gold]
    return await conn.fetchval("INSERT INTO pc_trades (%s) VALUES (%s) RETURNING id" % (cols, vals), *args)


def _p(k=1):
    return sorted(uuid.uuid4() for _ in range(k))


_MARK_RE = re.compile(r"mark CONSTANT pg_catalog\.text := '(trade gold 434, DDL sha256 [0-9a-f]{64})';")


def _ddl_digest(sql):
    """The SHA-256 of the lines strictly between 434's DDL START and DDL END
    lines, comment and blank lines dropped and each line trimmed."""
    lines = sql.replace("\r\n", "\n").split("\n")
    starts = [i for i, s in enumerate(lines) if s.strip() == "-- DDL START"]
    ends = [i for i, s in enumerate(lines) if s.strip() == "-- DDL END"]
    assert len(starts) == 1 and len(ends) == 1 and starts[0] < ends[0], (starts, ends)
    keep = [s.strip() for s in lines[starts[0] + 1:ends[0]]]
    return hashlib.sha256("\n".join(s for s in keep if s and not s.startswith("--")).encode("utf-8")).hexdigest()


def _mark(name=MIGRATION):
    found = _MARK_RE.findall(_text(name))
    assert len(found) == 1, found
    return found[0]


def test_434s_mark_is_the_digest_of_its_ddl_and_the_rollbacks_mark_is_434s():
    assert _mark() == "trade gold 434, DDL sha256 " + _ddl_digest(_text(MIGRATION))
    assert _mark(ROLLBACK) == _mark()


def test_no_model_declares_an_object_434_makes():
    """No table of models.py is pc_trades or one of the three tables, so a
    database built from the models makes none of 434's columns or tables
    (the test builds of test_pc_trades.py make pc_trades from 353)."""
    sys.path.insert(0, str(SQL_DIR.parent / "api"))
    import models
    declared = set(models.Base.metadata.tables)
    assert not declared & ({"pc_trades"} | set(NEW_TABLES)), declared & ({"pc_trades"} | set(NEW_TABLES))


def test_434_holds_353s_guard_body_exactly():
    """434 replaces pc_trades_guard only while its definition is 353's; its
    copy of 353's body is 353's text exactly."""
    assert _body(_text(MIGRATION), "$g353$") == _body_353()


# The catalogs a run of 434 could write, and the rows of each that belong to
# this schema's objects: xmin and ctid of each row. Equal before and after
# means no row of them was written (an UPDATE gives a row a new xmin and
# ctid even when every value it writes is the one already there; an INSERT
# or a DELETE adds or removes a row).
_VERSIONS_SQL = """
WITH ns AS (SELECT oid FROM pg_namespace WHERE nspname = current_schema()),
rel AS (SELECT oid FROM pg_class WHERE relnamespace = (SELECT oid FROM ns)),
con AS (SELECT oid FROM pg_constraint WHERE connamespace = (SELECT oid FROM ns)),
fn AS (SELECT oid FROM pg_proc WHERE pronamespace = (SELECT oid FROM ns)),
ty AS (SELECT oid FROM pg_type WHERE typnamespace = (SELECT oid FROM ns)),
def AS (SELECT oid FROM pg_attrdef WHERE adrelid IN (SELECT oid FROM rel)),
trg AS (SELECT oid FROM pg_trigger WHERE tgrelid IN (SELECT oid FROM rel)),
obj AS (SELECT oid FROM rel UNION SELECT oid FROM con UNION SELECT oid FROM fn UNION SELECT oid FROM ty
        UNION SELECT oid FROM def UNION SELECT oid FROM trg)
SELECT 'pg_class ' || relname || ' ' || xmin::text || ' ' || ctid::text AS v FROM pg_class
 WHERE oid IN (SELECT oid FROM rel)
UNION ALL SELECT 'pg_attribute ' || attrelid::regclass::text || '.' || attname || ' ' || xmin::text || ' ' || ctid::text
  FROM pg_attribute WHERE attrelid IN (SELECT oid FROM rel)
UNION ALL SELECT 'pg_attrdef ' || adrelid::regclass::text || '.' || adnum || ' ' || xmin::text || ' ' || ctid::text
  FROM pg_attrdef WHERE oid IN (SELECT oid FROM def)
UNION ALL SELECT 'pg_constraint ' || conname || ' ' || xmin::text || ' ' || ctid::text
  FROM pg_constraint WHERE oid IN (SELECT oid FROM con)
UNION ALL SELECT 'pg_index ' || indexrelid::regclass::text || ' ' || xmin::text || ' ' || ctid::text
  FROM pg_index WHERE indrelid IN (SELECT oid FROM rel)
UNION ALL SELECT 'pg_depend ' || classid || '/' || objid || '/' || objsubid || '>' || refclassid || '/' || refobjid
                 || '/' || refobjsubid || ' ' || xmin::text || ' ' || ctid::text
  FROM pg_depend WHERE objid IN (SELECT oid FROM obj) OR refobjid IN (SELECT oid FROM obj)
UNION ALL SELECT 'pg_description ' || classoid || '/' || objoid || '/' || objsubid || ' ' || xmin::text || ' '
                 || ctid::text
  FROM pg_description WHERE objoid IN (SELECT oid FROM obj)
UNION ALL SELECT 'pg_trigger ' || tgname || ' ' || xmin::text || ' ' || ctid::text
  FROM pg_trigger WHERE oid IN (SELECT oid FROM trg)
UNION ALL SELECT 'pg_proc ' || proname || ' ' || xmin::text || ' ' || ctid::text
  FROM pg_proc WHERE oid IN (SELECT oid FROM fn)
ORDER BY 1"""


async def _versions(conn):
    """The catalog rows' versions (above) and the row count of every table of
    the schema 434 touches or makes."""
    rows = [r["v"] for r in await conn.fetch(_VERSIONS_SQL)]
    counts = []
    for t in ("pc_trades",) + NEW_TABLES:
        if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", t):
            counts.append("%s %s" % (t, await conn.fetchval('SELECT count(*) FROM "%s"' % t)))
    return rows, counts


async def _marks(conn):
    """434's mark as the catalog reads it on each column and each table."""
    cols = await conn.fetch("""
        SELECT a.attname, col_description(a.attrelid, a.attnum) AS d FROM pg_attribute a
         WHERE a.attrelid = 'pc_trades'::regclass AND a.attname = ANY($1::text[]) AND NOT a.attisdropped
         ORDER BY 1""", list(GOLD_COLUMNS))
    tabs = await conn.fetch("""
        SELECT c.relname, obj_description(c.oid, 'pg_class') AS d FROM pg_class c
         WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
           AND c.relname = ANY($1::text[]) ORDER BY 1""", list(NEW_TABLES))
    return {r[0]: r[1] for r in list(cols) + list(tabs)}


def _mutant(sql, old, new, count=1):
    assert sql.count(old) == count, (old, sql.count(old))
    return sql.replace(old, new)


# Mutants of 434, each the text edit named.
_MUTANTS = {
    # the mark's test removed: an unmarked column or table reads as marked
    "mark test removed": [("THEN 'marked' ELSE 'unmarked' END", "THEN 'marked' ELSE 'marked' END", 2),
                          ("    RAISE EXCEPTION '434: post-check: marked columns,",
                           "    RAISE NOTICE '434: post-check: marked columns,", 1)],
    # the refusals removed: a state neither all absent nor all marked runs on
    "refusals removed": [
        ("    RAISE EXCEPTION '434: the gold columns of pc_trades and the three tables are neither",
         "    RAISE NOTICE '434: the gold columns of pc_trades and the three tables are neither", 1),
        ("    RAISE EXCEPTION '434: post-check: marked columns,",
         "    RAISE NOTICE '434: post-check: marked columns,", 1)],
    # one mark not written
    "a column mark dropped": [("    EXECUTE pg_catalog.format('COMMENT ON COLUMN %I.pc_trades.gold_returned_at IS %L', sch, mark);\n",
                               "", 1),
                              ("    RAISE EXCEPTION '434: post-check: marked columns,",
                               "    RAISE NOTICE '434: post-check: marked columns,", 1)],
    # the function step made unconditional, with the same body
    "identical body replaced": [("  -- 3. the post-check:",
                                 "  EXECUTE pg_catalog.format('CREATE OR REPLACE FUNCTION %I.pc_trades_guard() RETURNS trigger"
                                 " LANGUAGE plpgsql AS %L', sch, guard_body);\n  -- 3. the post-check:", 1)],
}


def _sql(mutant=None):
    sql = _text(MIGRATION)
    for old, new, count in _MUTANTS.get(mutant, ()):
        sql = _mutant(sql, old, new, count)
    return sql


async def _apply(conn, sql):
    """Run a 434 text; None, or the refusal's text after rolling back the
    file's own open transaction."""
    try:
        await conn.execute(sql)
        return None
    except asyncpg.PostgresError as e:
        await conn.execute("ROLLBACK")
        return str(e)


def test_434_mutants_are_edits_of_the_file():
    for name in _MUTANTS:
        assert _sql(name) != _text(MIGRATION), name


@pytest.mark.parametrize("mutant", [None, "a column mark dropped"])
def test_434_makes_and_marks_every_column_and_table_when_none_stands(pg, mutant):
    """None of 434's columns and tables stands: all are made and each carries
    the mark. The mutant leaves one mark unwritten (and its post-check
    quiet); the control is the file."""
    async def go():
        conn, schema = await _schema(pg)
        try:
            refused = await _apply(conn, _sql(mutant))
            return refused, await _marks(conn)
        finally:
            await _drop(conn, schema)
    refused, marks = _run(go())
    ok = refused is None and marks == {n: _mark() for n in GOLD_COLUMNS + NEW_TABLES}
    assert ok is (mutant is None), (mutant, refused, marks)


def _twice(pg, sql):
    async def go():
        conn, schema = await _schema(pg)
        try:
            lo, hi = await _players(conn)
            old = await _insert(conn, lo, hi, _p(1), _p(1))
            await conn.execute(sql)
            first, v1 = await _state(conn), await _versions(conn)
            await conn.execute(sql)
            second, v2 = await _state(conn), await _versions(conn)
            gold = await conn.fetchrow("SELECT a_gold, b_gold FROM pc_trades WHERE id = $1", old)
            tables = [await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", t) for t in NEW_TABLES]
            return first, second, v1, v2, gold, tables
        finally:
            await _drop(conn, schema)
    return _run(go())


def test_434_applies_and_a_second_run_changes_nothing(pg):
    """The second run writes no row of pg_class, pg_attribute, pg_attrdef,
    pg_constraint, pg_index, pg_depend, pg_description, pg_trigger or
    pg_proc that belongs to the schema's objects (xmin and ctid equal) and
    no row of pc_trades or the three tables."""
    first, second, v1, v2, gold, tables = _twice(pg, _sql())
    assert first == second, "the second run moved an object, a body or a row"
    assert v1 == v2, "the second run wrote a catalog row: %r" % sorted(set(v2[0]) ^ set(v1[0]))
    names = [c[0] for c in first[0]]
    for name in GOLD_CHECKS:
        assert name in names, name
    assert "pc_trades_two_sides" not in names
    assert first[2] == _body(_text(MIGRATION), "$g434$")
    assert tuple(gold) == (0, 0)
    assert tables == [True, True, True]


def test_434_mutant_an_identical_body_replaced_on_every_run_is_seen(pg):
    """The negative control of the second-run test: the function step made
    unconditional (the same body written again) leaves every definition and
    every row as it was and still rewrites pg_proc's row, which the
    versions measure."""
    first, second, v1, v2, _gold, _tables = _twice(pg, _sql("identical body replaced"))
    assert first == second                           # the definitions and the body read the same
    changed = sorted(set(v2[0]) - set(v1[0]))
    assert changed and any(v.startswith("pg_proc pc_trades_guard ") for v in changed), changed


async def _plant_full_unmarked(conn):
    """434's own statements without its marks: every object of exactly the
    file's shape, none marked."""
    sql = _text(MIGRATION)
    for line in [l for l in sql.split("\n") if l.strip().startswith("EXECUTE pg_catalog.format('COMMENT ON ")]:
        sql = _mutant(sql, line + "\n", "")
    sql = _mutant(sql, "    RAISE EXCEPTION '434: post-check: marked columns,",
                  "    RAISE NOTICE '434: post-check: marked columns,")
    await conn.execute(sql)


async def _plant_then_unmark(conn, what):
    await conn.execute(_text(MIGRATION))
    if what in GOLD_COLUMNS:
        await conn.execute("COMMENT ON COLUMN pc_trades.%s IS NULL" % what)
    else:
        await conn.execute("COMMENT ON TABLE %s IS NULL" % what)


async def _plant_one_marked_table(conn):
    await conn.execute("CREATE TABLE pc_trade_gold_pauses (player_id UUID PRIMARY KEY,"
                       " paused_at TIMESTAMPTZ NOT NULL DEFAULT now(), paused_by TEXT NOT NULL, mark_id BIGINT NULL)")
    await conn.execute("COMMENT ON TABLE pc_trade_gold_pauses IS '%s'" % _mark())


async def _plant_collation(conn):
    other = await conn.fetchval("SELECT current_schema()") + "_c"
    await conn.execute('CREATE SCHEMA "%s"' % other)
    await conn.execute('CREATE COLLATION "%s"."C" (locale = \'C\')' % other)
    await conn.execute('CREATE TABLE pc_trade_gold_pauses (player_id UUID PRIMARY KEY,'
                       ' paused_at TIMESTAMPTZ NOT NULL DEFAULT now(), paused_by TEXT COLLATE "%s"."C" NOT NULL,'
                       ' mark_id BIGINT NULL)' % other)
    return other


def _sql_plant(stmt):
    async def plant(conn):
        await conn.execute(stmt)
    return plant


# Each case: (name, the planting, a word of the refusal, the mutant that
# turns the refusal test red). Every planted object is unmarked by this
# file, or the state is mixed.
_NEITHER = "neither all absent nor all marked"
_PLANTS = [
    ("434's whole shape, unmarked", _plant_full_unmarked, _NEITHER, "mark test removed"),
    ("an identical table without the mark beside marked objects",
     lambda conn: _plant_then_unmark(conn, "pc_trade_review_params"), _NEITHER, "mark test removed"),
    ("an identical column without the mark beside marked objects",
     lambda conn: _plant_then_unmark(conn, "a_gold"), _NEITHER, "mark test removed"),
    ("one table of the three standing, marked", _plant_one_marked_table, _NEITHER, "refusals removed"),
    ("a relation of a new table's name", _sql_plant("CREATE TABLE pc_trade_gold_pauses (dummy integer)"),
     _NEITHER, "refusals removed"),
    ("a nullable gold column", _sql_plant("ALTER TABLE pc_trades ADD COLUMN a_gold integer DEFAULT 0"),
     _NEITHER, "refusals removed"),
    ("a gold column with a CHECK of its own",
     _sql_plant("ALTER TABLE pc_trades ADD COLUMN a_gold INTEGER NOT NULL DEFAULT 0 CHECK (a_gold < 7)"),
     _NEITHER, "refusals removed"),
    ("a gold column with a unique index of its own",
     _sql_plant("ALTER TABLE pc_trades ADD COLUMN b_gold INTEGER NULL; CREATE UNIQUE INDEX pct_b ON pc_trades (b_gold)"),
     _NEITHER, "refusals removed"),
    ("a gold column with a foreign key of its own",
     _sql_plant("ALTER TABLE pc_trades ADD COLUMN gold_moved_at UUID NULL REFERENCES players (id)"),
     _NEITHER, "refusals removed"),
    ("a table whose column uses a collation of the same name from another schema", _plant_collation,
     _NEITHER, "refusals removed"),
    ("a function of the same name with another body",
     _sql_plant("CREATE OR REPLACE FUNCTION pc_trades_guard() RETURNS trigger LANGUAGE plpgsql"
                " AS $$ BEGIN RETURN NEW; END $$"),
     "neither 353's nor this file's", None),
]


@pytest.mark.parametrize("mutant", [None, "mutant"])
@pytest.mark.parametrize("case", _PLANTS, ids=[c[0] for c in _PLANTS])
def test_434_refuses_a_standing_object_it_did_not_mark_and_changes_nothing(pg, case, mutant):
    """Each planted state is refused, and the catalog rows (xmin and ctid,
    the catalogs of _VERSIONS_SQL) and the row counts read afterwards as
    before the run. Under the case's mutant the same state is not refused:
    the test's refusal assertion turns red there (asserted inverted)."""
    name, plant, word, mutant_name = case
    if mutant and mutant_name is None:
        pytest.skip("no mutant: the function step's refusal is the definition compare itself")

    async def go():
        conn, schema = await _schema(pg)
        other = None
        try:
            other = await plant(conn)
            before = await _versions(conn)
            refused = await _apply(conn, _sql(mutant_name if mutant else None))
            return before, await _versions(conn), refused
        finally:
            if isinstance(other, str):
                await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % other)
            await _drop(conn, schema)
    before, after, refused = _run(go())
    held = bool(refused) and word in refused and after == before
    assert held is (not mutant), (name, mutant, refused)


def test_434_the_control_with_nothing_planted_applies_under_the_file_and_every_mutant(pg):
    """The control of the refusal tests: with nothing planted the file and
    each mutant apply, so a red mutant case above is the planted state's."""
    async def go():
        out = {}
        for mutant in [None] + sorted(_MUTANTS):
            conn, schema = await _schema(pg)
            try:
                out[mutant] = await _apply(conn, _sql(mutant))
            finally:
                await _drop(conn, schema)
        return out
    out = _run(go())
    assert all(v is None for v in out.values()), out


_SHAPES = [
    # (name, a_prints count, b_prints count, a_gold, b_gold, stored?)
    ("cards for cards", 1, 1, 0, 0, True),
    ("gold 1 from lo for cards", 0, 1, 1, 0, True),
    ("gold 2000 from hi for cards", 2, 0, 0, 2000, True),
    ("cards and gold for cards", 1, 3, 1500, 0, True),
    ("gold 2001", 0, 1, 2001, 0, False),
    ("a negative", 1, 1, -1, 0, False),
    ("gold on both sides", 1, 1, 5, 5, False),
    ("gold for gold, no card", 0, 0, 5, 5, False),
    ("gold for nothing", 0, 0, 10, 0, False),
    ("the receiver gives no card", 1, 0, 10, 0, False),
    ("an empty side without gold", 0, 1, 0, 0, False),
]


@pytest.mark.parametrize("case", _SHAPES, ids=[c[0] for c in _SHAPES])
def test_434_stores_the_three_shapes_and_refuses_the_rest(pg, case):
    name, na, nb, ag, bg, stored = case

    async def go():
        conn, schema = await _schema(pg)
        try:
            await conn.execute(_text(MIGRATION))
            lo, hi = await _players(conn)
            try:
                await _insert(conn, lo, hi, _p(na) if na else [], _p(nb) if nb else [], ag, bg)
                return "stored"
            except asyncpg.PostgresError as e:
                return type(e).__name__ + ": " + str(e)
        finally:
            await _drop(conn, schema)
    got = _run(go())
    assert (got == "stored") == stored, (name, got)


def test_the_guard_refuses_a_change_of_either_gold_column(pg):
    async def go():
        conn, schema = await _schema(pg)
        try:
            await conn.execute(_text(MIGRATION))
            lo, hi = await _players(conn)
            tid = await _insert(conn, lo, hi, [], _p(1), 100, 0)
            out = []
            for stmt in ("UPDATE pc_trades SET a_gold = 200 WHERE id = $1",
                         "UPDATE pc_trades SET a_gold = 0, b_gold = 100 WHERE id = $1",
                         "UPDATE pc_trades SET status = 'declined', closed_at = now() WHERE id = $1"):
                try:
                    await conn.execute(stmt, tid)
                    out.append("done")
                except asyncpg.PostgresError as e:
                    out.append(str(e))
            return out
        finally:
            await _drop(conn, schema)
    a, b, c = _run(go())
    assert "never change" in a and "never change" in b, (a, b)
    assert c == "done", c          # the control: a status move still passes the guard


def test_the_rollback_refuses_a_gold_row_and_otherwise_restores_353(pg):
    async def go():
        conn, schema = await _schema(pg)
        try:
            before = await _state(conn)
            await conn.execute(_text(MIGRATION))
            lo, hi = await _players(conn)
            tid = await _insert(conn, lo, hi, [], _p(1), 50, 0)
            mid = await _state(conn)
            try:
                await conn.execute(_text(ROLLBACK))
                refused = None
            except asyncpg.PostgresError as e:
                refused = str(e)
                await conn.execute("ROLLBACK")      # the file's own BEGIN; is left open, aborted
            after_refusal = await _state(conn)
            await conn.execute("DELETE FROM pc_trades WHERE id = $1", tid)
            await conn.execute(_text(ROLLBACK))
            rolled = await _state(conn)
            await conn.execute(_text(ROLLBACK))
            again = await _state(conn)
            cols = await conn.fetchval("""SELECT count(*) FROM pg_attribute WHERE attrelid = 'pc_trades'::regclass
                                           AND attname = ANY($1::text[]) AND NOT attisdropped""", list(GOLD_COLUMNS))
            tables = [await conn.fetchval("SELECT to_regclass($1) IS NULL", t) for t in NEW_TABLES]
            return before, mid, refused, after_refusal, rolled, again, cols, tables
        finally:
            await _drop(conn, schema)
    before, mid, refused, after_refusal, rolled, again, cols, tables = _run(go())
    assert refused and "hold gold or have an empty side" in refused, refused
    assert after_refusal == mid, "the refused rollback changed something"
    assert rolled[2] == _body_353() == before[2], "353's guard body was not restored byte for byte"
    assert sorted(c[0] for c in rolled[0]) == sorted(c[0] for c in before[0])
    assert [c[2] for c in sorted(rolled[0])] == [c[2] for c in sorted(before[0])]
    assert rolled == again, "the rollback's second run changed something"
    assert cols == 0 and tables == [True, True, True]


def test_the_table_refuses_an_execution_or_reversal_of_gold_without_its_mark(pg):
    """ADD1 A1: a row holding gold reaches executed only with gold_moved_at,
    and reversed only with gold_returned_at; each mark is written once, in
    its own status; a row without gold carries neither (CHECK) and executes
    without one (the control)."""
    async def go():
        conn, schema = await _schema(pg)
        out = {}
        try:
            await conn.execute(_text(MIGRATION))
            lo, hi = await _players(conn)

            async def attempt(key, stmt, *args):
                try:
                    await conn.execute(stmt, *args)
                    out[key] = "done"
                except asyncpg.PostgresError as e:
                    out[key] = str(e)
            claim = "UPDATE pc_trades SET status = 'executing', closed_by = pair_hi WHERE id = $1"
            done = "UPDATE pc_trades SET status = 'executed', executed_at = now(), closed_at = now() WHERE id = $1"
            rev = "UPDATE pc_trades SET status = 'reversed', reversed_at = now() WHERE id = $1"
            gold = await _insert(conn, lo, hi, [], _p(1), 100, 0)
            await attempt("mark_while_proposed", "UPDATE pc_trades SET gold_moved_at = now() WHERE id = $1", gold)
            await conn.execute(claim, gold)
            await attempt("execute_without_mark", done, gold)
            await conn.execute("UPDATE pc_trades SET gold_moved_at = now() WHERE id = $1", gold)
            await attempt("execute_with_mark", done, gold)
            await attempt("mark_changed", "UPDATE pc_trades SET gold_moved_at = now() + interval '1 s' WHERE id = $1", gold)
            await attempt("reverse_without_mark", rev, gold)
            await conn.execute("UPDATE pc_trades SET gold_returned_at = now() WHERE id = $1", gold)
            await attempt("reverse_with_mark", rev, gold)
            plain = await _insert(conn, lo, hi, _p(1), _p(1))
            await conn.execute(claim, plain)
            await attempt("plain_mark", "UPDATE pc_trades SET gold_moved_at = now() WHERE id = $1", plain)
            await attempt("plain_execute", done, plain)
            return out
        finally:
            await _drop(conn, schema)
    out = _run(go())
    assert "only while the trade is executing" in out["mark_while_proposed"], out
    assert "cannot execute before its gold moved" in out["execute_without_mark"], out
    assert out["execute_with_mark"] == "done", out
    assert "never changes once written" in out["mark_changed"], out
    assert "cannot be reversed before its gold returned" in out["reverse_without_mark"], out
    assert out["reverse_with_mark"] == "done", out
    assert "pc_trades_gold_marks" in out["plain_mark"], out
    assert out["plain_execute"] == "done", out


# The rollback drops a column or a table only while it carries 434's mark.
_RB_MUTANT = ("  IF unmarked IS NOT NULL THEN\n", "  IF false THEN\n")


@pytest.mark.parametrize("mutant", [False, True])
@pytest.mark.parametrize("what", ["pc_trade_review_marks", "gold_moved_at", None])
def test_the_rollback_refuses_an_unmarked_table_or_column(pg, what, mutant):
    """434 applied, then one of its tables or columns has its mark removed:
    the rollback refuses with the catalog rows and row counts unchanged. The
    mutant (the rollback's mark test removed) drops it; the control (what
    None: every object marked) rolls back."""
    rb = _text(ROLLBACK)
    if mutant:
        rb = _mutant(rb, *_RB_MUTANT)

    async def go():
        conn, schema = await _schema(pg)
        try:
            await conn.execute(_text(MIGRATION))
            if what in GOLD_COLUMNS:
                await conn.execute("COMMENT ON COLUMN pc_trades.%s IS NULL" % what)
            elif what is not None:
                await conn.execute("COMMENT ON TABLE %s IS NULL" % what)
            before = await _versions(conn)
            refused = await _apply(conn, rb)
            return before, await _versions(conn), refused
        finally:
            await _drop(conn, schema)
    before, after, refused = _run(go())
    if what is None:
        assert refused is None, refused
        return
    held = bool(refused) and "without 434's mark" in refused and after == before
    assert held is (not mutant), (what, mutant, refused)


# The read-only state read of 434 that the landing runs on the primary through the sql-readonly verb, before the file
# (every item absent, 353's CHECK standing and one guard: the file applies; every item marked, 353's CHECK absent and
# one guard: the file was applied already and issues nothing; anything else: a stop with the rows shown) and once
# more after it. One line; it holds none of the words the verb refuses (test below). It reads names and comments
# alone, under the session's schema, and compares no definition. Rows in a fixed order: each of the four columns of
# pc_trades and each of the three tables absent, marked (an ordinary table, or a column, carrying exactly this file's
# mark) or unmarked; the other names the file's statements create (the five CHECKs on pc_trades and the review
# marks' CHECK, the keys, the index, the sequence, the tables' row types), sorted, or absent; 353's CHECK
# pc_trades_two_sides; the number of functions named pc_trades_guard in the schema.
_TRAIN_MARK = "trade gold 434, DDL sha256 d104806c981c64390decb81b1000c7a4858e4cc513264d6bec1e622f18053f9a"
_TRAIN_TBL = "to_regclass(quote_ident(current_schema()) || '.pc_trades')"
_TRAIN_NSP = "to_regnamespace(current_schema())"
TRAIN_SELECT = (
    "SELECT o.item, o.state FROM ("
    + " UNION ALL".join(
        " SELECT %d AS k, 'pc_trades.%s' AS item, CASE WHEN a.attnum IS NULL THEN 'absent'"
        " WHEN col_description(a.attrelid, a.attnum) = '%s' THEN 'marked' ELSE 'unmarked' END AS state"
        " FROM (SELECT 1) AS one LEFT JOIN pg_attribute a"
        " ON a.attrelid = %s AND a.attname = '%s'"
        % (k, col, _TRAIN_MARK, _TRAIN_TBL, col)
        for k, col in enumerate(GOLD_COLUMNS, 1))
    + "".join(
        " UNION ALL SELECT %d, '%s', CASE WHEN c.oid IS NULL THEN 'absent'"
        " WHEN c.relkind = 'r' AND obj_description(c.oid, 'pg_class') = '%s' THEN 'marked' ELSE 'unmarked' END"
        " FROM (SELECT 1) AS one LEFT JOIN pg_class c ON c.relname = '%s' AND c.relnamespace = %s"
        % (k, tab, _TRAIN_MARK, tab, _TRAIN_NSP)
        for k, tab in enumerate(NEW_TABLES, len(GOLD_COLUMNS) + 1))
    + " UNION ALL SELECT 8, 'other names 434 makes', COALESCE((SELECT string_agg(x.name, ', ' ORDER BY x.name"
    " COLLATE \"C\") FROM ("
    " SELECT c.relname::text AS name FROM pg_class c WHERE c.relnamespace = " + _TRAIN_NSP
    + " AND c.relname IN ('pc_trade_gold_pauses_pkey', 'pc_trade_review_marks_pkey', 'pc_trade_review_marks_id_seq',"
    " 'pc_trade_review_marks_one_open', 'pc_trade_review_params_pkey')"
    " UNION SELECT t.typname::text FROM pg_type t WHERE t.typnamespace = " + _TRAIN_NSP
    + " AND t.typname IN ('pc_trade_gold_pauses', 'pc_trade_review_marks', 'pc_trade_review_params',"
    " 'pc_trade_review_marks_id_seq')"
    " UNION SELECT x.conname::text FROM pg_constraint x WHERE x.connamespace = " + _TRAIN_NSP
    + " AND x.conname IN ('pc_trades_gold_marks', 'pc_trades_gold_range', 'pc_trades_gold_one_side',"
    " 'pc_trades_gold_for_cards', 'pc_trades_two_sides_gold', 'pc_trade_review_marks_cleared')) x), 'absent')"
    " UNION ALL SELECT 9, '353 CHECK pc_trades_two_sides', CASE WHEN EXISTS (SELECT 1 FROM pg_constraint x"
    " WHERE x.conrelid = " + _TRAIN_TBL + " AND x.conname = 'pc_trades_two_sides') THEN 'stands' ELSE 'absent' END"
    " UNION ALL SELECT 10, 'pc_trades_guard functions', (SELECT count(*)::text FROM pg_proc p"
    " WHERE p.pronamespace = " + _TRAIN_NSP + " AND p.proname = 'pc_trades_guard')"
    ") o ORDER BY o.k")
_VERB_REFUSES = ("DROP", "TRUNCATE", "DELETE", "UPDATE", "INSERT", "ALTER", "GRANT", "REVOKE", "CREATE", "COPY")
_TRAIN_ITEMS = tuple("pc_trades." + c for c in GOLD_COLUMNS) + NEW_TABLES + (
    "other names 434 makes", "353 CHECK pc_trades_two_sides", "pc_trades_guard functions")


def test_the_train_select_holds_434s_mark_and_no_word_the_verb_refuses():
    """The statement's mark is the file's own (read by _MARK_RE), once in each of its seven object arms; no refused
    word in the upper-cased text, so no object name holds one either; one line."""
    assert _TRAIN_MARK == _mark(), (_TRAIN_MARK, _mark())
    assert TRAIN_SELECT.count("'" + _mark() + "'") == len(GOLD_COLUMNS) + len(NEW_TABLES)
    assert [w for w in _VERB_REFUSES if w in TRAIN_SELECT.upper()] == [] and "\n" not in TRAIN_SELECT
    assert all(("'%s'" % item) in TRAIN_SELECT for item in _TRAIN_ITEMS)


_TRAIN_MUTANT = "the last character of the mark changed"


@pytest.mark.parametrize("mutant", [None, _TRAIN_MUTANT])
def test_the_train_select_answers_absent_marked_or_unmarked(pg, mutant):
    """The whole answer at four states: fresh (353 alone), after the file, one table of the file's shape standing
    without the mark, one column carrying another mark. The mutant reads with the statement's mark literal changed
    in its last character: the after-the-file state then reads unmarked, so the case is red; the control is the
    statement itself."""
    select = TRAIN_SELECT
    if mutant:
        select = _mutant(TRAIN_SELECT, "'" + _TRAIN_MARK + "'", "'" + _TRAIN_MARK[:-1] + "0'",
                         len(GOLD_COLUMNS) + len(NEW_TABLES))

    async def read(setup):
        conn, schema = await _schema(pg)
        try:
            await setup(conn)
            return [tuple(r) for r in await conn.fetch(select)]
        finally:
            await _drop(conn, schema)

    async def nothing(conn):
        return None

    async def applied(conn):
        assert await _apply(conn, _text(MIGRATION)) is None

    async def bare_table(conn):
        await conn.execute("CREATE TABLE pc_trade_gold_pauses (player_id UUID PRIMARY KEY,"
                           " paused_at TIMESTAMPTZ NOT NULL DEFAULT now(), paused_by TEXT NOT NULL,"
                           " mark_id BIGINT NULL)")

    async def other_column_mark(conn):
        await conn.execute("ALTER TABLE pc_trades ADD COLUMN a_gold INTEGER NOT NULL DEFAULT 0")
        await conn.execute("COMMENT ON COLUMN pc_trades.a_gold IS 'other'")

    async def go():
        return [await read(s) for s in (nothing, applied, bare_table, other_column_mark)]
    fresh, done, table, column = _run(go())
    want_fresh = [
        ("pc_trades.a_gold", "absent"), ("pc_trades.b_gold", "absent"), ("pc_trades.gold_moved_at", "absent"),
        ("pc_trades.gold_returned_at", "absent"), ("pc_trade_gold_pauses", "absent"),
        ("pc_trade_review_marks", "absent"), ("pc_trade_review_params", "absent"),
        ("other names 434 makes", "absent"), ("353 CHECK pc_trades_two_sides", "stands"),
        ("pc_trades_guard functions", "1")]
    want_done = [
        ("pc_trades.a_gold", "marked"), ("pc_trades.b_gold", "marked"), ("pc_trades.gold_moved_at", "marked"),
        ("pc_trades.gold_returned_at", "marked"), ("pc_trade_gold_pauses", "marked"),
        ("pc_trade_review_marks", "marked"), ("pc_trade_review_params", "marked"),
        ("other names 434 makes", "pc_trade_gold_pauses, pc_trade_gold_pauses_pkey, pc_trade_review_marks, "
         "pc_trade_review_marks_cleared, pc_trade_review_marks_id_seq, pc_trade_review_marks_one_open, "
         "pc_trade_review_marks_pkey, pc_trade_review_params, pc_trade_review_params_pkey, "
         "pc_trades_gold_for_cards, pc_trades_gold_marks, pc_trades_gold_one_side, pc_trades_gold_range, "
         "pc_trades_two_sides_gold"),
        ("353 CHECK pc_trades_two_sides", "absent"), ("pc_trades_guard functions", "1")]
    want_table = [
        ("pc_trades.a_gold", "absent"), ("pc_trades.b_gold", "absent"), ("pc_trades.gold_moved_at", "absent"),
        ("pc_trades.gold_returned_at", "absent"), ("pc_trade_gold_pauses", "unmarked"),
        ("pc_trade_review_marks", "absent"), ("pc_trade_review_params", "absent"),
        ("other names 434 makes", "pc_trade_gold_pauses, pc_trade_gold_pauses_pkey"),
        ("353 CHECK pc_trades_two_sides", "stands"), ("pc_trades_guard functions", "1")]
    want_column = [
        ("pc_trades.a_gold", "unmarked"), ("pc_trades.b_gold", "absent"), ("pc_trades.gold_moved_at", "absent"),
        ("pc_trades.gold_returned_at", "absent"), ("pc_trade_gold_pauses", "absent"),
        ("pc_trade_review_marks", "absent"), ("pc_trade_review_params", "absent"),
        ("other names 434 makes", "absent"), ("353 CHECK pc_trades_two_sides", "stands"),
        ("pc_trades_guard functions", "1")]
    if mutant is None:
        assert (fresh, done, table, column) == (want_fresh, want_done, want_table, want_column), (
            fresh, done, table, column)
    else:
        assert done != want_done and (fresh, table, column) == (want_fresh, want_table, want_column), (
            mutant, fresh, done, table, column)
