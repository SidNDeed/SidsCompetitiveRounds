"""Migration 430 (ban sessions; the kind ban_appeal; the delivery word
ban_page; the appeal mark mail_messages.appeal_of) and its rollback
(BAN-MAIL-1, bar row M5; fix 2: the file's own objects carry its mark, or
the file refuses -- RULING-MIGRATION-OWN-OBJECTS).

The pure cases read the files and models.py: the new checks' texts are the
models', the old checks' texts are 416's and 297's (read from those files),
the table is the model's column for column, the table's mark is the SHA-256
of 430's DDL block, the column's mark is the models' comment, and both files
hold the house holding bound.

The live cases apply the files to a throwaway schema on a PostgreSQL cluster
through the harness of 427's own test (SCR_MIGRATION_TEST_PG_DSN; the live
cases FAIL without it, SCR_MIGRATION_TEST_PG_OPTOUT=1 waives them): fresh
(every object made and marked), twice (the second run writes no row of the
named catalogs), stopped between its two transactions, over each standing
object without the mark and in each mixed state (refused, nothing changed),
on a schema built from the models (runs to its end, and the api's own
writes then succeed), under an open read (the first transaction waits out
its lock_timeout and changes nothing; the second validates while the read
stays open), and the rollback with a 'ban_page' copy, an appeal and a ban
session standing, and over an unmarked table or column (refused, nothing
changed). Each case that can only pass for one reason carries a mutant of
the file text, or of the model, as its negative control.

WHAT "NOTHING CHANGED" AND "WRITES NO ROW" MEASURE, and no wider claim: the
xmin and ctid of every row of pg_class, pg_attribute, pg_attrdef,
pg_constraint, pg_index, pg_depend, pg_description, pg_trigger and pg_proc
that belongs to a relation of the case's schema, to a constraint, default,
trigger or function of it, or (pg_depend, pg_description) names one of
those; after a refusal also the row counts of the four tables the file
touches. A row rewritten in place (an ANALYZE's statistics) keeps both, and
no other catalog is read.
"""
import ast
import hashlib
import inspect
import os
import re
import sys
import textwrap
import uuid
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402

import test_alt_signals_migration_pg as m427  # noqa: E402

asyncpg = m427.asyncpg
SQL_DIR = Path(HERE).parent / "sql"
F430 = SQL_DIR / "430_ban_sessions.sql"
R430 = SQL_DIR / "rollback_430_ban_sessions.sql"
F416 = SQL_DIR / "416_lobby_invites.sql"
F297 = SQL_DIR / "297_mail.sql"
SPLIT = "-- TRANSACTION 2"
_TABLE_MARK = re.compile(r"'(ban sessions, DDL sha256 [0-9a-f]{64})'")


def _text(path):
    return m427._text(path)


def _first_txn(text):
    assert text.count(SPLIT) == 1
    return text.split(SPLIT, 1)[0]


def _block(text, tag):
    got = re.findall(r"DO \$%s\$.*?END \$%s\$;\n" % (tag, tag), text, re.S)
    assert len(got) == 1, tag
    return got[0]


def _without(text, tag):
    """The file without its DO block `tag` (a mutant)."""
    return text.replace(_block(text, tag), "")


def _table_mark():
    """The mark 430's table block writes: read from the file, never typed here."""
    got = re.findall(r"mark CONSTANT text := '([^']*)';", _block(_text(F430), "m430table"))
    assert len(got) == 1, got
    return got[0]


def _column_mark():
    """The mark 430's column block writes: read from the file, never typed here."""
    got = re.findall(r"mark CONSTANT text := '([^']*)';", _block(_text(F430), "m430column"))
    assert len(got) == 1, got
    return got[0]


def _old_kind_check():
    """416's ADD CONSTRAINT text for ck_mail_messages_kind, read from 416."""
    got = re.findall(r"ADD CONSTRAINT ck_mail_messages_kind\s+CHECK \((kind IN \([^)]*\))\);", _text(F416))
    assert len(got) == 1, got
    return got[0]


def _old_delivery_column():
    """297's mail_recipients.delivery column with its inline check, read from 297."""
    got = re.findall(r"^\s*(delivery\s+TEXT\s+NOT NULL CHECK \(delivery IN \([^)]*\)\)),$", _text(F297), re.M)
    assert len(got) == 1, got
    return got[0]


# -- pure ------------------------------------------------------------------------------------------

def test_the_models_carry_430s_two_checks_and_its_table():
    import models
    sql = _text(F430)
    kind = [c for c in models.MailMessage.__table__.constraints if getattr(c, "name", None) == "ck_mail_messages_kind"]
    dlv = [c for c in models.MailRecipient.__table__.constraints
           if getattr(c, "name", None) == "ck_mail_recipients_delivery"]
    assert len(kind) == 1 and len(dlv) == 1
    assert str(kind[0].sqltext) == "kind IN ('direct', 'system_broadcast', 'invite', 'ban_appeal')"
    assert str(dlv[0].sqltext) == "delivery IN ('delivered', 'suppressed', 'ban_page')"
    assert "CHECK (kind IN (''direct'', ''system_broadcast'', ''invite'', ''ban_appeal'')) NOT VALID" in sql
    assert "CHECK (delivery IN (''delivered'', ''suppressed'', ''ban_page'')) NOT VALID" in sql
    t = models.BanSession.__table__
    assert [(c.name, str(c.type), c.nullable, c.primary_key) for c in t.columns] == [
        ("steam_id", "VARCHAR(20)", False, True), ("token_hash", "VARCHAR(64)", False, False),
        ("ban_id", "UUID", False, False), ("issued_at", "DATETIME", False, False),
        ("expires_at", "DATETIME", False, False)]
    for line in ("steam_id    VARCHAR(20) NOT NULL", "token_hash  VARCHAR(64) NOT NULL",
                 "ban_id      UUID        NOT NULL", "issued_at   TIMESTAMPTZ NOT NULL",
                 "expires_at  TIMESTAMPTZ NOT NULL",
                 "CONSTRAINT fk_ban_sessions_ban FOREIGN KEY (ban_id) REFERENCES player_bans (id) ON DELETE CASCADE",
                 "CONSTRAINT uq_ban_sessions_token_hash UNIQUE (token_hash)",
                 "CREATE INDEX ix_ban_sessions_ban ON ban_sessions (ban_id);"):
        assert sql.count(line) == 1, line
    fk = list(t.c.ban_id.foreign_keys)
    assert len(fk) == 1 and fk[0].target_fullname == "player_bans.id" and fk[0].ondelete == "CASCADE"
    # the appeal's mark (FIX1 F1): uuid, NULL, no default, no foreign key, as 430 adds it
    mark = models.MailMessage.__table__.c.appeal_of
    assert (str(mark.type), mark.nullable, mark.default, mark.server_default, list(mark.foreign_keys)) == (
        "UUID", True, None, None, [])
    assert sql.count("    ALTER TABLE mail_messages ADD COLUMN appeal_of UUID;\n") == 1


def test_the_models_column_comment_is_430s_column_mark():
    """RULING point 2: models.py declares 430's column mark as appeal_of's comment, so a column made from the
    models carries it. The two literals are equal; the rollback carries the same one. Mutant: one letter of
    the model's comment changed is told apart."""
    import models
    model = models.MailMessage.__table__.c.appeal_of.comment
    assert model == _column_mark()
    for path, n in ((F430, 2), (R430, 1)):        # 430: the column block and the post-check; the rollback once
        assert _text(path).count("'%s'" % _column_mark()) == n, path.name
    assert model.replace("mark", "marc") != _column_mark()


def test_430s_table_mark_is_the_digest_of_its_ddl_and_each_mark_is_written_once_where_it_is_made():
    """The table's mark is the SHA-256 of 430's DDL block (427's method), in 430's table block and post-check
    and in the rollback, so the statements cannot change without the mark. Each mark is written by exactly one
    statement, inside the block that makes its object (COMMENT ON TABLE in $m430table$, COMMENT ON COLUMN in
    $m430column$) and nowhere else in either file. Negative control: one changed DDL token fails; a comment line
    inside the block does not."""
    real = _text(F430)
    want = "ban sessions, DDL sha256 %s" % m427._ddl_digest(real)
    assert _table_mark() == want
    assert _TABLE_MARK.findall(real) == [want, want]
    assert _TABLE_MARK.findall(_text(R430)) == [want]
    for old, new in (("token_hash  VARCHAR(64) NOT NULL", "token_hash  VARCHAR(65) NOT NULL"),
                     ("ON DELETE CASCADE", "ON DELETE RESTRICT"),
                     ("ON ban_sessions (ban_id);", "ON ban_sessions (ban_id, steam_id);")):
        assert real.count(old) == 1, old
        assert "ban sessions, DDL sha256 %s" % m427._ddl_digest(real.replace(old, new)) != want, old
    inert = real.replace("    -- DDL END", "    -- a comment line inside the block\n    -- DDL END")
    assert inert != real and "ban sessions, DDL sha256 %s" % m427._ddl_digest(inert) == want
    for stmt, tag in (("COMMENT ON TABLE ban_sessions IS %L", "m430table"),
                      ("COMMENT ON COLUMN mail_messages.appeal_of IS %L", "m430column")):
        assert real.count(stmt) == 1 and stmt in _block(real, tag), stmt
    assert real.count("EXECUTE format('COMMENT ON") == 2 and not re.findall(r"^\s*COMMENT ON", real, re.M)
    assert "EXECUTE format('COMMENT" not in _text(R430) and not re.findall(r"^\s*COMMENT ON", _text(R430), re.M)


def test_430_and_its_rollback_hold_the_house_bound_in_both_transactions():
    for path in (F430, R430):
        text = _text(path)
        for half in text.split(SPLIT):
            for line in ("SET LOCAL lock_timeout = '5s';", "SET LOCAL idle_in_transaction_session_timeout = '5s';",
                         "SET LOCAL statement_timeout = '25s';", "SET LOCAL synchronous_commit = local;"):
                assert half.count(line) == 1, (path.name, line)
        assert text.count("BEGIN;") == 2 and text.count("COMMIT;") == 2, path.name
    # the header's counts are the file's: four DO blocks in 430's first transaction, three in its second and in
    # each of the rollback's
    for path, counts in ((F430, (4, 3)), (R430, (3, 3))):
        halves = _text(path).split(SPLIT)
        assert tuple(len(re.findall(r"^DO \$\w+\$$", h, re.M)) for h in halves) == counts, path.name
    assert "four\n-- DO blocks and five pauses from its last SET line to COMMIT (4 x 25 s +\n-- 5 x 5 s = 125 s)" \
        in _text(F430)


# -- live ------------------------------------------------------------------------------------------

live = m427.live
_run = m427._run


def _setup():
    return ("CREATE TABLE player_bans (id uuid PRIMARY KEY, steam_id text NOT NULL);"
            "CREATE TABLE mail_messages (id uuid PRIMARY KEY, kind text NOT NULL,"
            " CONSTRAINT ck_mail_messages_kind CHECK (%s));"
            "CREATE TABLE mail_recipients (message_id uuid NOT NULL REFERENCES mail_messages (id) ON DELETE CASCADE,"
            " recipient_id uuid NOT NULL, %s, PRIMARY KEY (message_id, recipient_id));"
            % (_old_kind_check(), _old_delivery_column()))


_CHECKS = ("SELECT string_agg(format('%s %s %s %s', r.relname, c.conname,"
           " CASE WHEN c.convalidated THEN 'true' ELSE 'false' END, pg_get_constraintdef(c.oid)),"
           " '; ' ORDER BY r.relname, c.conname)"
           " FROM pg_constraint c JOIN pg_class r ON r.oid = c.conrelid JOIN pg_namespace n ON n.oid = r.relnamespace"
           " WHERE n.nspname = $1 AND c.contype = 'c' AND r.relname IN ('mail_messages', 'mail_recipients')")
# The rows of the nine catalogs the claim names (module docstring), each as "catalog key xmin ctid".
_CATALOG = """
WITH ns AS (SELECT oid FROM pg_namespace WHERE nspname = $1),
rel AS (SELECT c.oid FROM pg_class c WHERE c.relnamespace IN (SELECT oid FROM ns)),
obj AS (
  SELECT 'pg_class'::regclass::oid AS cls, oid FROM rel
  UNION ALL SELECT 'pg_constraint'::regclass::oid, x.oid FROM pg_constraint x
             WHERE x.conrelid IN (SELECT oid FROM rel) OR x.connamespace IN (SELECT oid FROM ns)
  UNION ALL SELECT 'pg_attrdef'::regclass::oid, d.oid FROM pg_attrdef d WHERE d.adrelid IN (SELECT oid FROM rel)
  UNION ALL SELECT 'pg_trigger'::regclass::oid, g.oid FROM pg_trigger g WHERE g.tgrelid IN (SELECT oid FROM rel)
  UNION ALL SELECT 'pg_proc'::regclass::oid, p.oid FROM pg_proc p WHERE p.pronamespace IN (SELECT oid FROM ns))
SELECT r FROM (
  SELECT 'pg_class ' || c.oid::text || ' ' || c.xmin::text || ' ' || c.ctid::text AS r
    FROM pg_class c WHERE c.oid IN (SELECT oid FROM rel)
  UNION ALL SELECT 'pg_attribute ' || a.attrelid::text || '.' || a.attnum::text || ' ' || a.xmin::text || ' '
                   || a.ctid::text FROM pg_attribute a WHERE a.attrelid IN (SELECT oid FROM rel)
  UNION ALL SELECT 'pg_attrdef ' || d.oid::text || ' ' || d.xmin::text || ' ' || d.ctid::text
    FROM pg_attrdef d WHERE d.adrelid IN (SELECT oid FROM rel)
  UNION ALL SELECT 'pg_constraint ' || x.oid::text || ' ' || x.xmin::text || ' ' || x.ctid::text
    FROM pg_constraint x WHERE x.oid IN (SELECT oid FROM obj WHERE cls = 'pg_constraint'::regclass::oid)
  UNION ALL SELECT 'pg_index ' || i.indexrelid::text || ' ' || i.xmin::text || ' ' || i.ctid::text
    FROM pg_index i WHERE i.indrelid IN (SELECT oid FROM rel)
  UNION ALL SELECT 'pg_depend ' || dp.classid::text || '/' || dp.objid::text || '/' || dp.objsubid::text || '>'
                   || dp.refclassid::text || '/' || dp.refobjid::text || '/' || dp.refobjsubid::text || ' '
                   || dp.deptype::text || ' ' || dp.xmin::text || ' ' || dp.ctid::text
    FROM pg_depend dp WHERE (dp.classid, dp.objid) IN (SELECT cls, oid FROM obj)
                         OR (dp.refclassid, dp.refobjid) IN (SELECT cls, oid FROM obj)
  UNION ALL SELECT 'pg_description ' || ds.classoid::text || '/' || ds.objoid::text || '/' || ds.objsubid::text
                   || ' ' || ds.xmin::text || ' ' || ds.ctid::text
    FROM pg_description ds WHERE (ds.classoid, ds.objoid) IN (SELECT cls, oid FROM obj)
  UNION ALL SELECT 'pg_trigger ' || g.oid::text || ' ' || g.xmin::text || ' ' || g.ctid::text
    FROM pg_trigger g WHERE g.tgrelid IN (SELECT oid FROM rel)
  UNION ALL SELECT 'pg_proc ' || p.oid::text || ' ' || p.xmin::text || ' ' || p.ctid::text
    FROM pg_proc p WHERE p.pronamespace IN (SELECT oid FROM ns)) t
ORDER BY r
"""
_MARKS = """
SELECT format('ban_sessions %s, appeal_of %s',
  COALESCE((SELECT CASE WHEN c.relkind <> 'r' THEN 'not a table'
                        WHEN obj_description(c.oid, 'pg_class') = $2 THEN 'marked' ELSE 'unmarked' END
              FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = $1 AND c.relname = 'ban_sessions'), 'absent'),
  COALESCE((SELECT CASE WHEN col_description(a.attrelid, a.attnum) = $3 THEN 'marked' ELSE 'unmarked' END
              FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
             WHERE n.nspname = $1 AND c.relname = 'mail_messages' AND a.attname = 'appeal_of' AND a.attnum > 0
               AND NOT a.attisdropped), 'absent'))
"""
OLD = ("mail_messages ck_mail_messages_kind true CHECK ((kind = ANY (ARRAY['direct'::text, 'system_broadcast'::text, "
       "'invite'::text]))); mail_recipients mail_recipients_delivery_check true CHECK ((delivery = ANY "
       "(ARRAY['delivered'::text, 'suppressed'::text])))")
NEW = ("mail_messages ck_mail_messages_kind true CHECK ((kind = ANY (ARRAY['direct'::text, 'system_broadcast'::text, "
       "'invite'::text, 'ban_appeal'::text]))); mail_recipients ck_mail_recipients_delivery true CHECK ((delivery = ANY "
       "(ARRAY['delivered'::text, 'suppressed'::text, 'ban_page'::text])))")
HALF = NEW.replace(" true CHECK", " false CHECK").replace("text])))", "text]))) NOT VALID")
BOTH_MARKED = "ban_sessions marked, appeal_of marked"


class _Case(m427._Case):
    def __init__(self, setup=""):
        super().__init__([], setup=_setup() + setup)
        self.schema = "m430_%s" % uuid.uuid4().hex[:10]
        self.setup = self.setup.replace("@SCHEMA@", self.schema)

    async def checks(self):
        return await self.conn.fetchval(_CHECKS, self.schema)

    async def has_table(self):
        # by the case's schema, not by the path: a temporary table of the same name is not this one
        return await self.conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = $1 AND c.relname = 'ban_sessions')", self.schema)

    async def has_mark(self):
        return await self.conn.fetchval(
            "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid"
            " JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = $1 AND c.relname = 'mail_messages'"
            " AND a.attname = 'appeal_of' AND NOT a.attisdropped", self.schema)

    async def marks(self):
        return await self.conn.fetchval(_MARKS, self.schema, _table_mark(), _column_mark())

    async def catalog(self):
        return [r[0] for r in await self.conn.fetch(_CATALOG, self.schema)]

    async def counts(self):
        out = {}
        for t in ("player_bans", "mail_messages", "mail_recipients", "ban_sessions"):
            if await self.conn.fetchval("SELECT to_regclass($1) IS NOT NULL", '"%s".%s' % (self.schema, t)):
                out[t] = await self.conn.fetchval('SELECT count(*) FROM "%s".%s' % (self.schema, t))
        return out


def _moved(before, after):
    """The rows of the catalog snapshot that differ, for a failure message."""
    return sorted(set(before) ^ set(after))[:12]


def _before_last_commit(text, sql):
    head, sep, tail = text.rpartition("COMMIT;")
    assert sep
    return head + sql + "\n" + sep + tail


def _mutant_fresh(name):
    text = _text(F430)
    if name is None:
        return text
    if name == "the column's mark written again before the last COMMIT":
        return _before_last_commit(text, "COMMENT ON COLUMN mail_messages.appeal_of IS '%s';" % _column_mark())
    line = {"the table's mark not written": "    EXECUTE format('COMMENT ON TABLE ban_sessions IS %L', mark);\n",
            "the column's mark not written":
                "    EXECUTE format('COMMENT ON COLUMN mail_messages.appeal_of IS %L', mark);\n"}[name]
    assert text.count(line) == 1, name
    return text.replace(line, "")


@pytest.mark.parametrize("mutant", [None, "the table's mark not written", "the column's mark not written",
                                    "the column's mark written again before the last COMMIT"])
def test_430_fresh_makes_and_marks_every_object_and_its_second_run_writes_no_catalog_row(live, mutant):
    """None stands: the file makes ban_sessions and appeal_of and marks each, widens both checks, and a second
    run writes no row of the nine catalogs (module docstring). MUTANTS: either mark not written (the post-check
    refuses the file); the column's mark written again in the second transaction (a pg_description row
    rewritten: the second run moves it). Control: the file."""
    sql = _mutant_fresh(mutant)

    async def go():
        async with _Case() as c:
            assert await c.checks() == OLD
            first = await c.apply(sql)
            made = first is None and await c.checks() == NEW and await c.marks() == BOTH_MARKED
            before = await c.catalog()
            second = await c.apply(sql)
            after = await c.catalog()
            quiet = second is None and after == before and await c.checks() == NEW
            if mutant is None:
                assert made and quiet, (first, second, _moved(before, after))
                # the new words are admitted, any other is refused
                mid, bid = uuid.uuid4(), uuid.uuid4()
                await c.conn.execute("INSERT INTO mail_messages (id, kind) VALUES ($1, 'ban_appeal')", mid)
                await c.conn.execute("INSERT INTO mail_recipients (message_id, recipient_id, delivery)"
                                     " VALUES ($1, $2, 'ban_page')", mid, uuid.uuid4())
                await c.conn.execute("INSERT INTO player_bans (id, steam_id) VALUES ($1, '1')", bid)
                await c.conn.execute("INSERT INTO ban_sessions VALUES ('1', repeat('a', 64), $1, now(), now())", bid)
                for bad in ("INSERT INTO mail_messages (id, kind) VALUES (gen_random_uuid(), 'other')",
                            "INSERT INTO mail_recipients (message_id, recipient_id, delivery)"
                            " VALUES ('%s', gen_random_uuid(), 'other')" % mid):
                    with pytest.raises(asyncpg.CheckViolationError):
                        await c.conn.execute(bad)
            else:
                assert not (made and quiet), (mutant, "the mutant left the case green")
                if mutant.endswith("COMMIT"):
                    assert made and second is None and [r for r in _moved(before, after)
                                                         if r.startswith("pg_description")], _moved(before, after)
    _run(go())


def test_430_stopped_between_its_two_transactions_is_taken_up_by_a_second_run(live):
    """The first transaction alone leaves both new checks NOT VALID and both objects marked; the whole file
    then validates the checks. Mutant: the first transaction without NOT VALID validates at once, and the half
    state is not reached."""
    async def go():
        async with _Case() as c:
            assert await c.apply(_first_txn(_text(F430))) is None
            assert await c.checks() == HALF and await c.has_table() and await c.marks() == BOTH_MARKED
            assert await c.apply(_text(F430)) is None
            assert await c.checks() == NEW
        async with _Case() as c:
            mutant = _first_txn(_text(F430)).replace(" NOT VALID',", "',")
            assert mutant != _first_txn(_text(F430))
            assert await c.apply(mutant) is None
            assert await c.checks() != HALF
    _run(go())


# -- standing objects without the mark, and the mixed states: refused, nothing changed ----------------------

def _own_shape():
    own = re.findall(r"(CREATE TABLE ban_sessions \(.*?\n    \);)\n    (CREATE INDEX [^;]*;)", _text(F430), re.S)
    assert len(own) == 1
    return own[0]


def _unmarked_tables():
    """A ban_sessions standing without the mark: fix 1's sixteen planted shapes (each the file's own but for one
    attribute), the file's own shape exactly, three of turn 1 (a text key, the key alone, a view), and the round's
    collation named "default" of another schema (the case's own) on token_hash. Under the mark each is one case:
    an unmarked standing table, refused whatever its shape."""
    table, index = _own_shape()

    def col(old, new):
        assert table.count(old) == 1, old
        return table.replace(old, new) + index
    return {
        "type modifier": col("token_hash  VARCHAR(64) NOT NULL", "token_hash  VARCHAR(65) NOT NULL"),
        "not null": col("token_hash  VARCHAR(64) NOT NULL", "token_hash  VARCHAR(64)"),
        "default": col("issued_at   TIMESTAMPTZ NOT NULL", "issued_at   TIMESTAMPTZ NOT NULL DEFAULT now()"),
        "generated": col("token_hash  VARCHAR(64) NOT NULL",
                         "token_hash  VARCHAR(64) GENERATED ALWAYS AS (repeat('a', 64)) STORED NOT NULL"),
        "collation": col("steam_id    VARCHAR(20) NOT NULL", 'steam_id    VARCHAR(20) COLLATE "C" NOT NULL'),
        "constraint": col("ON DELETE CASCADE", "ON DELETE RESTRICT"),
        "unique index": table + index.replace("CREATE INDEX", "CREATE UNIQUE INDEX"),
        "index predicate": table + index.replace("(ban_id);", "(ban_id) WHERE ban_id IS NOT NULL;"),
        "index columns": table + index.replace("(ban_id);", "(ban_id, steam_id);"),
        "index order": table + index.replace("(ban_id);", "(ban_id DESC);"),
        "unlogged": table.replace("CREATE TABLE ban_sessions", "CREATE UNLOGGED TABLE ban_sessions") + index,
        "row security": table + index + "ALTER TABLE ban_sessions ENABLE ROW LEVEL SECURITY;",
        "trigger": (table + index + "CREATE FUNCTION bs_t430() RETURNS trigger LANGUAGE plpgsql"
                    " AS $f$BEGIN RETURN NEW; END$f$;"
                    "CREATE TRIGGER bs_t430 BEFORE INSERT ON ban_sessions FOR EACH ROW EXECUTE FUNCTION bs_t430();"),
        "rule": table + index + "CREATE RULE bs_r430 AS ON UPDATE TO ban_sessions DO ALSO NOTIFY bs430;",
        "inheritance": "CREATE TABLE bs_parent430 ();" + table + index + "ALTER TABLE ban_sessions INHERIT bs_parent430;",
        "referenced": table + index + "CREATE TABLE bs_ref430 (s VARCHAR(20) REFERENCES ban_sessions (steam_id));",
        "own shape, identical": table + index,
        "a text key": "CREATE TABLE ban_sessions (steam_id text PRIMARY KEY);",
        "the key alone": ("CREATE TABLE ban_sessions (steam_id VARCHAR(20) NOT NULL, token_hash VARCHAR(64) NOT NULL,"
                          " ban_id UUID NOT NULL, issued_at TIMESTAMPTZ NOT NULL, expires_at TIMESTAMPTZ NOT NULL,"
                          " CONSTRAINT pk_ban_sessions PRIMARY KEY (steam_id));"),
        "a view": "CREATE VIEW ban_sessions AS SELECT 1 AS x;",
        "a collation named default of another schema":
            ('CREATE COLLATION "@SCHEMA@"."default" (provider = libc, locale = \'C\');'
             + col("token_hash  VARCHAR(64) NOT NULL", 'token_hash  VARCHAR(64) COLLATE "@SCHEMA@"."default" NOT NULL')),
    }


def _unmarked_columns():
    """A mail_messages.appeal_of standing without the mark: fix 1's four planted shapes, the round's three (a
    check, a unique index, a foreign key of its own), and the file's own shape exactly. The case's seed row
    stands before each, so a NOT NULL one is filled before it is set."""
    return {
        "type": "ALTER TABLE mail_messages ADD COLUMN appeal_of text;",
        "not null": ("ALTER TABLE mail_messages ADD COLUMN appeal_of uuid; UPDATE mail_messages SET appeal_of ="
                     " gen_random_uuid(); ALTER TABLE mail_messages ALTER COLUMN appeal_of SET NOT NULL;"),
        "default": "ALTER TABLE mail_messages ADD COLUMN appeal_of uuid DEFAULT gen_random_uuid();",
        "generated": "ALTER TABLE mail_messages ADD COLUMN appeal_of uuid GENERATED ALWAYS AS (id) STORED;",
        "a check of its own": "ALTER TABLE mail_messages ADD COLUMN appeal_of uuid CHECK (appeal_of IS NULL);",
        "a unique index of its own": ("ALTER TABLE mail_messages ADD COLUMN appeal_of uuid;"
                                      " CREATE UNIQUE INDEX ux_m430_appeal_of ON mail_messages (appeal_of);"),
        "a foreign key of its own": "ALTER TABLE mail_messages ADD COLUMN appeal_of uuid REFERENCES player_bans (id);",
        "own shape, identical": "ALTER TABLE mail_messages ADD COLUMN appeal_of uuid;",
    }


_SEED = ("INSERT INTO player_bans (id, steam_id) VALUES (gen_random_uuid(), '1');"
         "INSERT INTO mail_messages (id, kind) VALUES ('00000000-0000-4000-8000-000000000430', 'direct');"
         "INSERT INTO mail_recipients (message_id, recipient_id, delivery)"
         " VALUES ('00000000-0000-4000-8000-000000000430', gen_random_uuid(), 'delivered');")
_TABLE_JUDGED = ("    IF found IS DISTINCT FROM 'marked' THEN\n"
                 "      RAISE EXCEPTION '430: ban_sessions stands and is not marked by this file (found: %)', found;\n"
                 "    END IF;\n")
_COLUMN_JUDGED = ("    IF found IS DISTINCT FROM 'marked' THEN\n"
                  "      RAISE EXCEPTION '430: mail_messages.appeal_of stands and is not marked by this file"
                  " (found: %)', found;\n"
                  "    END IF;\n")
_NAMES_JUDGED = ("    IF taken IS NOT NULL THEN\n"
                 "      RAISE EXCEPTION '430: a name this file creates already stands in schema % (found: %)',\n"
                 "        current_schema(), taken;\n"
                 "    END IF;\n")


def _cut(lines):
    """430's text with each judgment of `lines` (one, or a tuple) taken out; each stands once."""
    text = _text(F430)
    for line in (lines if isinstance(lines, tuple) else (lines,)):
        assert text.count(line) == 1, line
        text = text.replace(line, "")
    return text


def _marked_table():
    return "".join(_own_shape()) + "COMMENT ON TABLE ban_sessions IS '%s';" % _table_mark()


def _marked_column():
    return ("ALTER TABLE mail_messages ADD COLUMN appeal_of uuid;"
            " COMMENT ON COLUMN mail_messages.appeal_of IS '%s';" % _column_mark())


def _refused_states():
    """{name: (setup, the refusal's words, the judgment the mutant takes out)}. Every state is refused by the
    first transaction; the mutant takes that judgment out of the first transaction, so the post-check refuses in
    the second, after the first committed: a refusal that changed things, which the case tells apart."""
    out = {}
    for name, shape in _unmarked_tables().items():
        out["table: " + name] = (shape, "ban_sessions stands and is not marked by this file", _TABLE_JUDGED)
    for name, shape in _unmarked_columns().items():
        out["column: " + name] = (shape, "appeal_of stands and is not marked by this file", _COLUMN_JUDGED)
    out["mixed: a marked table beside an unmarked column"] = (
        _marked_table() + "ALTER TABLE mail_messages ADD COLUMN appeal_of uuid;",
        "appeal_of stands and is not marked by this file", _COLUMN_JUDGED)
    out["mixed: an unmarked table beside a marked column"] = (
        "".join(_own_shape()) + _marked_column(), "ban_sessions stands and is not marked by this file", _TABLE_JUDGED)
    out["mixed: a table of another mark"] = (
        "".join(_own_shape()) + "COMMENT ON TABLE ban_sessions IS 'ban sessions, DDL sha256 %s';" % ("0" * 64),
        "ban_sessions stands and is not marked by this file", _TABLE_JUDGED)
    out["mixed: a column of another mark"] = (
        "ALTER TABLE mail_messages ADD COLUMN appeal_of uuid; COMMENT ON COLUMN mail_messages.appeal_of IS 'other';",
        "appeal_of stands and is not marked by this file", _COLUMN_JUDGED)
    # both standing without the mark: the table's judgment refuses first; the mutant cuts both judgments (the
    # column's alone would still refuse in the first transaction)
    out["mixed: both standing without the mark"] = (
        "".join(_own_shape()) + "ALTER TABLE mail_messages ADD COLUMN appeal_of uuid;",
        "ban_sessions stands and is not marked by this file", (_TABLE_JUDGED, _COLUMN_JUDGED))
    out["mixed: no table, a name it creates standing"] = (
        "CREATE TABLE bs_other430 (x uuid); CREATE INDEX ix_ban_sessions_ban ON bs_other430 (x);",
        "a name this file creates already stands", _NAMES_JUDGED)
    return out


@pytest.mark.parametrize("state", sorted(_refused_states()))
def test_430_refuses_each_standing_object_without_its_mark_and_changes_nothing(live, state):
    """RULING points 1, 2 and 7: each state refuses the file in its first transaction, with nothing changed (the
    catalog rows of the module docstring, the four tables' row counts, the checks as they stood before the
    file: 416's and 297's, and in the state "column: a check of its own" that column's check too).
    MUTANT, per state: the first transaction without the judgment that refuses it; the post-check refuses
    instead, after the first transaction committed, and the case tells that apart. Control: the file."""
    setup, words, judged = _refused_states()[state]

    async def outcome(sql):
        async with _Case(_SEED + setup) as c:
            before, counts, checks = await c.catalog(), await c.counts(), await c.checks()
            got = await c.apply(sql)
            after = await c.catalog()
            ok = (got is not None and words in got and after == before and await c.counts() == counts
                  and await c.checks() == checks)
            return ok, got, _moved(before, after)

    async def go():
        real = await outcome(_text(F430))
        mutant = await outcome(_cut(judged))
        return real, mutant
    real, mutant = _run(go())
    assert real[0], (state, real)
    assert not mutant[0], (state, "the mutant left the case green", mutant)


def test_430_runs_to_its_end_over_its_own_marked_objects(live):
    """The control of the states above: a ban_sessions and an appeal_of each carrying this file's mark, as the
    first transaction leaves them, with the old checks: the file issues nothing for either, widens the checks and
    ends. Mutant: the table's mark of another digest is refused (the mark is read, not its presence)."""
    async def go():
        async with _Case(_marked_table() + _marked_column()) as c:
            before = [r for r in await c.catalog() if r.startswith("pg_description")]
            assert await c.apply(_text(F430)) is None
            assert await c.checks() == NEW and await c.marks() == BOTH_MARKED
            assert [r for r in await c.catalog() if r.startswith("pg_description")] == before
        async with _Case(_marked_table().replace(_table_mark(), _table_mark()[:-1] + "0") + _marked_column()) as c:
            got = await c.apply(_text(F430))
            assert got is not None and "ban_sessions stands and is not marked" in got, got
    _run(go())


# The read-only SELECT of TRAIN-FACTS point 8 (the integrator's sql-readonly verb, run on the primary before the
# file): for ban_sessions, mail_messages.appeal_of and the other names 430 makes, absent, marked or unmarked. One
# line; it holds none of the words the verb refuses (test below). The facts paper copies this text.
TRAIN_SELECT = (
    "SELECT o.item, o.state FROM ("
    " SELECT 1 AS k, 'ban_sessions' AS item, CASE WHEN c.oid IS NULL THEN 'absent'"
    " WHEN c.relkind = 'r' AND obj_description(c.oid, 'pg_class') = "
    "'ban sessions, DDL sha256 3a18517e9eec153562ed7fdadcc26affc4f067478dbd75572da0f0471dcf2f35'"
    " THEN 'marked' ELSE 'unmarked' END AS state"
    " FROM (SELECT 1) AS one LEFT JOIN pg_class c"
    " ON c.relname = 'ban_sessions' AND c.relnamespace = to_regnamespace(current_schema())"
    " UNION ALL"
    " SELECT 2, 'mail_messages.appeal_of', CASE WHEN a.attnum IS NULL THEN 'absent'"
    " WHEN col_description(a.attrelid, a.attnum) = 'ban mail appeal mark, migration 430' THEN 'marked'"
    " ELSE 'unmarked' END"
    " FROM (SELECT 1) AS one LEFT JOIN pg_attribute a"
    " ON a.attrelid = to_regclass(quote_ident(current_schema()) || '.mail_messages') AND a.attname = 'appeal_of'"
    " UNION ALL"
    " SELECT 3, 'other names 430 makes', COALESCE((SELECT string_agg(x.name, ', ' ORDER BY x.name) FROM ("
    " SELECT c.relname::text AS name FROM pg_class c WHERE c.relnamespace = to_regnamespace(current_schema())"
    " AND c.relname IN ('pk_ban_sessions', 'uq_ban_sessions_token_hash', 'ix_ban_sessions_ban')"
    " UNION ALL SELECT t.typname::text FROM pg_type t WHERE t.typnamespace = to_regnamespace(current_schema())"
    " AND t.typname = 'ban_sessions') x), 'absent')"
    ") o ORDER BY o.k")
_VERB_REFUSES = ("DROP", "TRUNCATE", "DELETE", "UPDATE", "INSERT", "ALTER", "GRANT", "REVOKE", "CREATE", "COPY")


def test_the_train_select_names_430s_marks_and_holds_no_word_the_verb_refuses():
    assert _table_mark() in TRAIN_SELECT and _column_mark() in TRAIN_SELECT
    assert [w for w in _VERB_REFUSES if w in TRAIN_SELECT.upper()] == [] and "\n" not in TRAIN_SELECT


def test_the_train_select_answers_absent_marked_or_unmarked(live):
    """Run at four states: fresh (all absent), after the file (both marked, the four names standing), a table
    standing without the mark, a column carrying another mark."""
    async def read(setup, apply=False):
        async with _Case(setup) as c:
            if apply:
                assert await c.apply(_text(F430)) is None
            async with c.conn.transaction():
                await c.conn.execute("SELECT set_config('search_path', $1, true)", c.schema)
                return [tuple(r) for r in await c.conn.fetch(TRAIN_SELECT)]

    async def go():
        return [await read(""), await read("", apply=True), await read("".join(_own_shape())),
                await read("ALTER TABLE mail_messages ADD COLUMN appeal_of uuid;"
                           " COMMENT ON COLUMN mail_messages.appeal_of IS 'other';")]
    fresh, done, table, column = _run(go())
    names = "ban_sessions, ix_ban_sessions_ban, pk_ban_sessions, uq_ban_sessions_token_hash"
    assert fresh == [("ban_sessions", "absent"), ("mail_messages.appeal_of", "absent"),
                     ("other names 430 makes", "absent")], fresh
    assert done == [("ban_sessions", "marked"), ("mail_messages.appeal_of", "marked"),
                    ("other names 430 makes", names)], done
    assert table == [("ban_sessions", "unmarked"), ("mail_messages.appeal_of", "absent"),
                     ("other names 430 makes", names)], table
    assert column == [("ban_sessions", "absent"), ("mail_messages.appeal_of", "unmarked"),
                      ("other names 430 makes", "absent")], column


@pytest.mark.parametrize("state", ["the table absent, the column marked", "the table marked, the column absent"])
def test_430_completes_a_state_with_one_object_marked_and_the_other_absent(live, state):
    """RULING FIX2 Qe-Qj (e), the two cells something rests on. The table absent beside a marked column is the
    state a database built from the models reaches the file in (create_all writes the models' comment on
    appeal_of and leaves ban_sessions to the file): the file makes and marks the table and writes nothing to the
    column. The table marked beside an absent column is left by no run of this file (its first transaction makes
    both or neither) but a schema put together by hand could hold it: the file writes nothing to the table and
    adds and marks the column. Each: the file ends, the checks widened, both marks read back through
    obj_description and col_description, and every pg_description row that stood before stands unchanged (same
    xmin and ctid) beside exactly one new row, the mark of the object the file made."""
    setup = _marked_column() if state.startswith("the table absent") else _marked_table()

    async def go():
        async with _Case(setup) as c:
            before = {r for r in await c.catalog() if r.startswith("pg_description")}
            got = await c.apply(_text(F430))
            after = {r for r in await c.catalog() if r.startswith("pg_description")}
            return got, await c.checks(), await c.marks(), before, after
    got, checks, marks, before, after = _run(go())
    assert got is None and checks == NEW and marks == BOTH_MARKED, (state, got, marks)
    assert before <= after and len(after - before) == 1, (state, sorted(before - after), sorted(after - before))


# -- a database built from the models (RULING points 1, 2 and 7) ---------------------------------------------

def _297_defaults():
    """{column: default} of every NOT NULL ... DEFAULT column of 297's CREATE TABLE mail_messages, read from
    the file. The models map created_at with a Python-side default only, so a create_all schema has none; the
    api's two INSERTs into mail_messages name no created_at and leave it to 297's DEFAULT NOW(), which every
    schema built by the files carries. The models-built case gives its schema the defaults the file owns."""
    text = (SQL_DIR / "297_mail.sql").read_text(encoding="utf-8")
    blocks = re.findall(r"CREATE TABLE (?:IF NOT EXISTS )?mail_messages \((.*?)\r?\n\);", text, re.S)
    assert len(blocks) == 1, len(blocks)
    got = dict(re.findall(r"^\s*(\w+)\s+[^\n]*?\bNOT NULL\s+DEFAULT\s+([^,\r\n]+?)\s*,?\s*$", blocks[0], re.M))
    assert "created_at" in got, got
    return got


def _files_tables_read_by(sql, have):
    """The CREATE TABLE statements, read from the numbered files, of every relation `sql` reads (FROM or JOIN)
    that the schema lacks (`have`: the names it holds), each after the tables it references that it also lacks.
    Each relation must be made by exactly one statement across the files. The models map neither
    ffa_match_players (154) nor ovt_matches (120), and the mail fan-out reads both to judge a shared match, so a
    create_all schema lacks them; the models-built case makes them as the files do."""
    files = sorted(SQL_DIR.glob("[0-9]*.sql"))
    texts = [f.read_text(encoding="utf-8") for f in files]
    out, done = [], set(have)

    def make(name):
        if name in done:
            return
        pat = r"(CREATE TABLE (?:IF NOT EXISTS )?%s\s*\(.*?\r?\n\);)" % re.escape(name)
        blocks = [b for x in texts for b in re.findall(pat, x, re.S)]
        assert len(blocks) == 1, (name, len(blocks))
        done.add(name)
        for ref in re.findall(r"REFERENCES\s+(\w+)", blocks[0]):
            make(ref)
        out.append(blocks[0])

    for rel in sorted(set(re.findall(r"\b(?:FROM|JOIN)\s+(\w+)\b(?!\s*\()", sql))):
        make(rel)
    return out


def _files_column(table, column):
    """The one ALTER TABLE statement of the numbered files that adds `column` to `table`."""
    texts = [f.read_text(encoding="utf-8") for f in sorted(SQL_DIR.glob("[0-9]*.sql"))]
    got = [b for x in texts for b in re.findall(r"^ALTER TABLE %s\b[^;]*;" % re.escape(table), x, re.M)
           if re.search(r"\bADD COLUMN (?:IF NOT EXISTS )?%s\b" % re.escape(column), b)]
    assert len(got) == 1, (table, column, len(got))
    return got[0]


def _left_out():
    """The tables a numbered file above 353 creates, which a build from the models leaves to the files: the
    reading test_pc_trades' build uses (_create_or_refuse_tables), not a list typed here."""
    import test_pc_trades
    left = test_pc_trades._create_or_refuse_tables()
    assert left.get("ban_sessions") == "430_ban_sessions.sql", left
    return left


def _source_text(fn, head):
    """The one text(...) literal of `fn`'s source that holds `head`: the api's own statement."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    got = [n.args[0].value for n in ast.walk(tree)
           if isinstance(n, ast.Call) and getattr(n.func, "id", None) == "text" and n.args
           and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str) and head in n.args[0].value]
    assert len(got) == 1, (fn.__name__, head, len(got))
    return got[0]


@pytest.mark.parametrize("mutant", [None, "the models' comment taken off appeal_of"])
def test_a_database_built_from_the_models_reaches_430_and_the_apis_own_writes_succeed(live, monkeypatch, mutant):
    """Every mapped table but the ones the files above 353 create (ban_sessions among them) is built by
    create_all; the build writes appeal_of's comment (col_description is 430's column mark). 430 then runs to its
    end on it: ban_sessions made and marked, the column found marked. The api's own writes then succeed: the
    mint's INSERT into ban_sessions (its text, read from _ban_mint), the appeal's INSERT and its fan-out (read
    from ban_appeal_send; _BAN_APPEAL_FANOUT_SQL: the one admin's copy), and an admin's reply through _mail_write_message, whose
    fan-out writes the banned author's copy as 'ban_page'. MUTANT: the models' comment taken off the column:
    the build writes none and 430 refuses the column. Control: the models."""
    import models
    import main
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.pool import NullPool

    if mutant:
        monkeypatch.setattr(models.MailMessage.__table__.c.appeal_of, "comment", None)
    left = _left_out()
    tables = [t for t in models.Base.metadata.sorted_tables if t.name not in left]
    schema = "m430m_%s" % uuid.uuid4().hex[:10]
    url = m427.DSN.replace("postgresql://", "postgresql+asyncpg://", 1)

    async def go():
        conn = await asyncpg.connect(m427.DSN)
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        engine = create_async_engine(url, poolclass=NullPool, connect_args={"server_settings": {
            "search_path": '"%s"' % schema}})
        try:
            async with engine.begin() as c:
                await c.run_sync(lambda sc: models.Base.metadata.create_all(sc, tables=tables))
            await conn.execute('SET search_path TO "%s"' % schema)
            for col, expr in sorted(_297_defaults().items()):        # the defaults the files own (_297_defaults)
                if await conn.fetchval("SELECT a.attnum FROM pg_attribute a LEFT JOIN pg_attrdef d"
                                       " ON d.adrelid = a.attrelid AND d.adnum = a.attnum"
                                       " WHERE a.attrelid = 'mail_messages'::regclass AND a.attname = $1"
                                       " AND d.oid IS NULL", col):
                    await conn.execute("ALTER TABLE mail_messages ALTER COLUMN %s SET DEFAULT %s" % (col, expr))
            have = {r[0] for r in await conn.fetch("SELECT tablename FROM pg_tables WHERE schemaname = $1", schema)}
            made = _files_tables_read_by(" ".join((main._MAIL_FANOUT_SQL, main._BAN_APPEAL_FANOUT_SQL,
                                                   main._MAIL_REV_BUMP_SQL)), have)
            assert len(made) == 5, [m.splitlines()[0] for m in made]     # 154's three, 120's two
            made.append(_files_column("ffa_match_players", "absent"))     # 167's; the fan-out leaves out who was absent
            for stmt in made:
                await conn.execute(stmt)
            built = await conn.fetchval(
                "SELECT col_description('mail_messages'::regclass, a.attnum) FROM pg_attribute a"
                " WHERE a.attrelid = 'mail_messages'::regclass AND a.attname = 'appeal_of'")
            assert not await conn.fetchval("SELECT to_regclass('ban_sessions') IS NOT NULL")
            try:
                await conn.execute(_text(F430))
                err = None
            except asyncpg.PostgresError as e:
                await conn.execute("ROLLBACK")
                err = str(e)
            if mutant:
                return built, err, None
            marks = await conn.fetchval(_MARKS, schema, _table_mark(), _column_mark())
            async with AsyncSession(engine, expire_on_commit=False) as db:
                # mail_discord_relay is server_default=FetchedValue() in the models (the migrations own its
                # default), so a create_all schema has none: the case's own rows carry it
                banned = models.Player(steam_id="9430001", display_name="m430 banned", mail_discord_relay=False)
                admin = models.Player(steam_id="9430002", display_name="m430 admin", mail_discord_relay=False)
                db.add_all([banned, admin, models.AdminUser(steam_id="9430002")])
                await db.flush()
                ban = models.PlayerBan(steam_id=banned.steam_id, reason="m430", banned_by_steam_id=admin.steam_id)
                db.add(ban)
                await db.flush()
                await db.execute(text(_source_text(main._ban_mint, "INSERT INTO ban_sessions")), {
                    "sid": banned.steam_id, "th": hashlib.sha256(b"m430").hexdigest(), "bid": ban.id, "ttl": 60})
                mid = uuid.uuid4()
                await db.execute(text(_source_text(main.ban_appeal_send, "INSERT INTO mail_messages")), {
                    "id": mid, "sid": banned.id, "subj": "m430 appeal", "body": "m430 body", "key": uuid.uuid4()})
                fanned = len((await db.execute(text(main._BAN_APPEAL_FANOUT_SQL),
                                               {"mid": mid, "sid": banned.id})).fetchall())
                reply, _fanned = await main._mail_write_message(
                    db, admin.id, kind="direct", thread_id=mid, in_reply_to=mid, subject="m430 reply",
                    body="m430 reply body", idempotency_key=uuid.uuid4(), via="game",
                    addressees=[(banned.id, "to", False)], appeal_of=banned.id)
                await db.commit()
                rows = (await db.execute(text(
                    "SELECT m.kind, m.appeal_of = CAST(:pid AS uuid) AS marked, r.delivery FROM mail_messages m"
                    " LEFT JOIN mail_recipients r ON r.message_id = m.id AND r.recipient_id = CAST(:pid AS uuid)"
                    " WHERE m.id IN (CAST(:a AS uuid), CAST(:b AS uuid)) ORDER BY m.kind"),
                    {"pid": banned.id, "a": mid, "b": reply})).all()
                sessions = (await db.execute(text("SELECT count(*) FROM ban_sessions"))).scalar()
            return built, err, (marks, [tuple(r) for r in rows], sessions, fanned)
        finally:
            await engine.dispose()
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
            await conn.close()

    built, err, after = _run(go())
    if mutant:
        assert built is None and err is not None and "appeal_of stands and is not marked" in err, (built, err)
        return
    assert built == _column_mark() and err is None, (built, err)
    marks, rows, sessions, fanned = after
    assert marks == BOTH_MARKED and sessions == 1 and fanned == 1, (marks, sessions, fanned)
    assert rows == [("ban_appeal", True, None), ("direct", True, "ban_page")], rows


def test_430_under_an_open_read(live):
    """An open read of mail_messages holds ACCESS SHARE: the first transaction's
    ALTER waits out lock_timeout (5 s) and the file changes nothing. In the half
    state the same open read does not stop the second transaction: VALIDATE
    takes SHARE UPDATE EXCLUSIVE."""
    async def go():
        async with _Case() as c:
            reader = await asyncpg.connect(m427.DSN)
            try:
                await reader.execute('SET search_path TO "%s"' % c.schema)
                await reader.execute("BEGIN")
                await reader.fetchval("SELECT count(*) FROM mail_messages")
                got = await c.apply(_text(F430))
                assert got is not None and "lock timeout" in got, got
                assert await c.checks() == OLD and not await c.has_table()
                await reader.execute("COMMIT")
                assert await c.apply(_first_txn(_text(F430))) is None
                assert await c.checks() == HALF
                await reader.execute("BEGIN")
                await reader.fetchval("SELECT count(*) FROM mail_messages")
                await reader.fetchval("SELECT count(*) FROM mail_recipients")
                assert await c.apply(_text(F430)) is None
                assert await c.checks() == NEW
                await reader.execute("COMMIT")
            finally:
                await reader.close()
    _run(go())


# -- the rollback ----------------------------------------------------------------------------------------------

async def _rollback_world(c):
    assert await c.apply(_text(F430)) is None
    mid, ord_mid, bid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    player, admin = uuid.uuid4(), uuid.uuid4()
    await c.conn.execute("INSERT INTO mail_messages (id, kind) VALUES ($1, 'ban_appeal'), ($2, 'direct')",
                         mid, ord_mid)
    await c.conn.execute("INSERT INTO mail_recipients (message_id, recipient_id, delivery) VALUES"
                         " ($1, $2, 'delivered'), ($3, $4, 'ban_page'), ($3, $2, 'suppressed')",
                         mid, admin, ord_mid, player)
    await c.conn.execute("INSERT INTO player_bans (id, steam_id) VALUES ($1, '1')", bid)
    await c.conn.execute("INSERT INTO ban_sessions VALUES ('1', repeat('b', 64), $1, now(), now())", bid)
    return mid, ord_mid, player, admin


def test_the_rollback_with_a_ban_page_copy_an_appeal_and_a_session_standing(live):
    """The rollback turns the 'ban_page' copy into 'suppressed' and the appeal
    into 'direct', drops the marked ban_sessions and appeal_of, and puts 416's
    and 297's checks back; a second run writes no catalog row, and 430 applies
    again after it. Mutant: the rollback without its UPDATE of the copies is
    refused at its VALIDATE (the old delivery check refuses the copy), with the
    copy still 'ban_page'."""
    async def go():
        async with _Case() as c:
            mid, ord_mid, player, admin = await _rollback_world(c)
            assert await c.apply(_text(R430)) is None
            assert await c.checks() == OLD and not await c.has_table() and await c.has_mark() is None
            kinds = {r["id"]: r["kind"] for r in await c.conn.fetch("SELECT id, kind FROM mail_messages")}
            assert kinds == {mid: "direct", ord_mid: "direct"}
            rows = sorted((str(r["message_id"]), str(r["recipient_id"]), r["delivery"]) for r in await c.conn.fetch(
                "SELECT message_id, recipient_id, delivery FROM mail_recipients"))
            assert rows == sorted([(str(mid), str(admin), "delivered"), (str(ord_mid), str(player), "suppressed"),
                                   (str(ord_mid), str(admin), "suppressed")])
            before = await c.catalog()
            assert await c.apply(_text(R430)) is None
            after = await c.catalog()
            assert after == before, _moved(before, after)
            assert await c.apply(_text(F430)) is None
            assert await c.checks() == NEW and await c.marks() == BOTH_MARKED
        async with _Case() as c:
            await _rollback_world(c)
            line = "    UPDATE mail_recipients SET delivery = 'suppressed' WHERE delivery = 'ban_page';\n"
            assert _text(R430).count(line) == 1
            got = await c.apply(_text(R430).replace(line, ""))
            assert got is not None and "violated" in got, ("the rollback without its UPDATE did not refuse", got)
            assert await c.conn.fetchval("SELECT count(*) FROM mail_recipients WHERE delivery = 'ban_page'") == 1
    _run(go())


_ROLLBACK_JUDGED = (
    "  IF (tbl IS NOT NULL AND tbl <> 'marked') OR (col IS NOT NULL AND col <> 'marked') THEN\n"
    "    RAISE EXCEPTION 'rollback 430: ban_sessions or mail_messages.appeal_of stands without 430''s mark"
    " (found: ban_sessions %, appeal_of %)',\n"
    "      COALESCE(tbl, 'absent'), COALESCE(col, 'absent');\n"
    "  END IF;\n")


@pytest.mark.parametrize("unmarked", ["the table", "the column"])
def test_the_rollback_refuses_an_unmarked_table_or_column_and_changes_nothing(live, unmarked):
    """RULING point 4: after 430, with the table's (or the column's) mark taken off, the rollback refuses in its
    first block with nothing changed (the catalog rows, the four tables' row counts, the checks still this
    file's). MUTANT: the rollback without that judgment: it drops only what is marked, its post-check refuses
    after the first transaction committed, and the case tells that apart. Control: the rollback."""
    off = {"the table": "COMMENT ON TABLE ban_sessions IS NULL",
           "the column": "COMMENT ON COLUMN mail_messages.appeal_of IS NULL"}[unmarked]
    words = {"the table": "found: ban_sessions unmarked, appeal_of marked",
             "the column": "found: ban_sessions marked, appeal_of unmarked"}[unmarked]
    assert _text(R430).count(_ROLLBACK_JUDGED) == 1

    async def outcome(sql):
        async with _Case() as c:
            await _rollback_world(c)
            await c.conn.execute(off)
            before, counts = await c.catalog(), await c.counts()
            got = await c.apply(sql)
            after = await c.catalog()
            ok = (got is not None and words in got and after == before and await c.counts() == counts
                  and await c.checks() == NEW)
            return ok, got, _moved(before, after)

    async def go():
        return await outcome(_text(R430)), await outcome(_text(R430).replace(_ROLLBACK_JUDGED, ""))
    real, mutant = _run(go())
    assert real[0], (unmarked, real)
    assert not mutant[0], (unmarked, "the mutant left the case green", mutant)


# -- FIX1 F6: a temporary table of the same name, in both transactions of both files ---------------------

_SHADOWS = ("CREATE TEMP TABLE mail_messages (id uuid, kind text);"
            "CREATE TEMP TABLE mail_recipients (message_id uuid, delivery text);"
            "CREATE TEMP TABLE player_bans (id uuid PRIMARY KEY);"
            "CREATE TEMP TABLE ban_sessions (x int);")
_TEMP = ("SELECT string_agg(format('%s %s', c.relname, (SELECT string_agg(a.attname, ',' ORDER BY a.attnum)"
         " FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped)), '; '"
         " ORDER BY c.relname) || ' / ' || COALESCE((SELECT string_agg(x.conname, ',' ORDER BY x.conname)"
         " FROM pg_constraint x JOIN pg_class r ON r.oid = x.conrelid WHERE r.relnamespace = pg_my_temp_schema()),"
         " '-') FROM pg_class c WHERE c.relnamespace = pg_my_temp_schema() AND c.relkind = 'r'")


@pytest.mark.parametrize("mutant", [None, "430 m430path", "430 m430path2", "rollback r430path",
                                    "rollback r430path2"])
def test_a_temporary_table_of_the_same_name_is_never_the_one_named(live, mutant):
    """With temporary tables named mail_messages, mail_recipients, player_bans and ban_sessions in the session:
    430's first transaction alone, then the whole file, then the whole file again, then the rollback twice, each
    completes on the case's own tables, and the temporary tables are as they were. MUTANTS: each file without
    the path block of one of its transactions fails that transaction (a statement reaches a temporary table)."""
    f430, r430 = _text(F430), _text(R430)
    if mutant:
        which, tag = mutant.split()
        if which == "430":
            f430 = _without(f430, tag)
        else:
            r430 = _without(r430, tag)

    async def go():
        async with _Case() as c:
            await c.conn.execute(_SHADOWS)
            temp = await c.conn.fetchval(_TEMP)
            steps = [("430 first", _first_txn(f430), HALF), ("430", f430, NEW), ("430 again", f430, NEW),
                     ("rollback", r430, OLD), ("rollback again", r430, OLD)]
            got = []
            for label, sql, want in steps:
                err = await c.apply(sql)
                got.append((label, err is None, await c.checks() == want, await c.conn.fetchval(_TEMP) == temp))
            return got
    got = _run(go())
    failed = [label for label, ok, state, kept in got if not (ok and state and kept)]
    if mutant is None:
        assert failed == [], got
    else:
        assert failed != [], (mutant, got)
