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
index or function body, writes no row and rewrites no catalog row (the row
versions of every relation, column, constraint, trigger and function stand;
the mutant that replaces the guard with its own identical body on every run
is seen); a standing object of each kind in another shape (a relation of a
new table's name, a nullable gold column, a gold column without a default, a
same-named CHECK, a same-named function body, a same-named index, a disabled
guard trigger) refuses the whole file, and the schema afterwards reads as it
did before the run; the CHECKs admit the three shapes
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


async def _versions(conn):
    """The row version (xmin) of every catalog row of this schema's objects:
    each relation, column, constraint, trigger and function. A statement
    that rewrites a catalog row gives it a new version even when every value
    it writes is the one already there (CREATE OR REPLACE FUNCTION with an
    identical body, an ALTER that changes nothing visible), so equal versions
    mean that no DDL touched the object."""
    rows = await conn.fetch("""
        SELECT 'relation ' || c.relname || ' ' || c.xmin::text AS v FROM pg_class c
         WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
        UNION ALL
        SELECT 'column ' || c.relname || '.' || a.attname || ' ' || a.xmin::text FROM pg_attribute a
          JOIN pg_class c ON c.oid = a.attrelid
         WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema()) AND a.attnum > 0
        UNION ALL
        SELECT 'constraint ' || x.conname || ' ' || x.xmin::text FROM pg_constraint x
         WHERE x.connamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
        UNION ALL
        SELECT 'trigger ' || g.tgname || ' ' || g.xmin::text FROM pg_trigger g JOIN pg_class c ON c.oid = g.tgrelid
         WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
        UNION ALL
        SELECT 'function ' || p.proname || ' ' || p.xmin::text FROM pg_proc p
         WHERE p.pronamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
         ORDER BY 1""")
    return [r["v"] for r in rows]


# The mutant of F10's form: the function step replaced unconditionally, with
# the identical body, on every run.
_ALWAYS_REPLACE = ("  -- 3b. the body as it stands after the step\n",
                   "  EXECUTE pg_catalog.format('CREATE OR REPLACE FUNCTION %I.pc_trades_guard() RETURNS trigger"
                   " LANGUAGE plpgsql AS %L', sch, guard_body);\n")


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
    first, second, v1, v2, gold, tables = _twice(pg, _text(MIGRATION))
    assert first == second, "the second run moved an object, a body or a row"
    assert v1 == v2, "the second run rewrote a catalog row: %r" % sorted(set(v2) - set(v1))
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
    sql = _text(MIGRATION)
    assert sql.count(_ALWAYS_REPLACE[0]) == 1
    first, second, v1, v2, _gold, _tables = _twice(pg, sql.replace(_ALWAYS_REPLACE[0], _ALWAYS_REPLACE[1], 1))
    assert first == second                           # the definitions and the body read the same
    changed = sorted(set(v2) - set(v1))
    assert changed and all(v.startswith("function pc_trades_guard ") for v in changed), changed


async def _catalog(conn):
    """Everything of this schema a 434 run could change: each relation with
    its columns, every constraint and index definition, every trigger, every
    function body, and 434's three tables by name."""
    cols = await conn.fetch("""
        SELECT c.relname, c.relkind::text, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
               pg_get_expr(d.adbin, d.adrelid)
          FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
          LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
         WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
         ORDER BY 1, 3""")
    cons = await conn.fetch("""
        SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint
         WHERE connamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema()) ORDER BY 1""")
    idx = await conn.fetch("""
        SELECT ic.relname, pg_get_indexdef(i.indexrelid) FROM pg_index i JOIN pg_class ic ON ic.oid = i.indexrelid
         WHERE ic.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema()) ORDER BY 1""")
    trg = await conn.fetch("""
        SELECT g.tgname, pg_get_triggerdef(g.oid), g.tgenabled::text FROM pg_trigger g JOIN pg_class c ON c.oid = g.tgrelid
         WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema()) AND NOT g.tgisinternal
         ORDER BY 1""")
    fns = await conn.fetch("""
        SELECT proname, prosrc FROM pg_proc
         WHERE pronamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema()) ORDER BY 1""")
    return [[tuple(r) for r in part] for part in (cols, cons, idx, trg, fns)]


# Each case plants, after 353, one object that 434 would otherwise leave
# alone, in a shape other than the one 434 creates (H3); the control plants
# nothing. (name, planted SQL, a word of the refusal)
_PLANTS = [
    ("a relation of a new table's name", "CREATE TABLE pc_trade_gold_pauses (dummy integer)",
     "pc_trade_gold_pauses has another shape"),
    ("a nullable gold column", "ALTER TABLE pc_trades ADD COLUMN a_gold integer DEFAULT 0",
     "the gold columns of pc_trades have another shape"),
    ("a gold column without a default", "ALTER TABLE pc_trades ADD COLUMN b_gold integer NOT NULL",
     "the gold columns of pc_trades have another shape"),
    ("a CHECK of the same name with another definition",
     "ALTER TABLE pc_trades ADD COLUMN a_gold INTEGER NOT NULL DEFAULT 0, ADD COLUMN b_gold INTEGER NOT NULL DEFAULT 0,"
     " ADD CONSTRAINT pc_trades_gold_range CHECK (a_gold BETWEEN 0 AND 5000 AND b_gold BETWEEN 0 AND 5000)",
     "the gold CHECKs of pc_trades have another definition"),
    ("a function of the same name with another body",
     "CREATE OR REPLACE FUNCTION pc_trades_guard() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$",
     "neither 353's nor this file's"),
    ("an index of the same name with another definition",
     "CREATE TABLE pc_trade_review_marks (id BIGSERIAL PRIMARY KEY, player_id UUID NOT NULL, trade_id UUID NULL,"
     " params_digest TEXT NOT NULL, measures JSONB NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
     " cleared_at TIMESTAMPTZ NULL, cleared_by TEXT NULL, CONSTRAINT pc_trade_review_marks_cleared"
     " CHECK ((cleared_at IS NULL) = (cleared_by IS NULL)));"
     " CREATE INDEX pc_trade_review_marks_one_open ON pc_trade_review_marks (player_id)",
     "pc_trade_review_marks has another shape"),
    ("the guard's trigger disabled", "ALTER TABLE pc_trades DISABLE TRIGGER pc_trades_guard",
     "the triggers calling pc_trades_guard differ"),
    ("nothing planted (the control)", "", None),
]


@pytest.mark.parametrize("case", _PLANTS, ids=[c[0] for c in _PLANTS])
def test_434_refuses_a_standing_object_of_another_shape_and_nothing_of_it_stands(pg, case):
    name, plant, word = case

    async def go():
        conn, schema = await _schema(pg)
        try:
            if plant:
                await conn.execute(plant)
            before = await _catalog(conn)
            try:
                await conn.execute(_text(MIGRATION))
                refused = None
            except asyncpg.PostgresError as e:
                refused = str(e)
                await conn.execute("ROLLBACK")      # the file's own BEGIN is left open, aborted
            return before, await _catalog(conn), refused
        finally:
            await _drop(conn, schema)
    before, after, refused = _run(go())
    if word is None:
        assert refused is None and after != before, refused
        return
    assert refused and word in refused, (name, refused)
    assert after == before, "a refused 434 left something of itself standing (%s)" % name


def test_434_holds_353s_guard_body_exactly():
    """434 replaces pc_trades_guard only while it holds 353's body; its copy
    of that body is 353's text exactly."""
    assert _body(_text(MIGRATION), "$g353$") == _body_353()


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
