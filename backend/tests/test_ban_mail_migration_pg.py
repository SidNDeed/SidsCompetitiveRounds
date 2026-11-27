"""Migration 430 (ban sessions; the kind ban_appeal; the delivery word
ban_page) and its rollback (BAN-MAIL-1, bar row M5).

The pure cases read the files and models.py: the new checks' texts are the
models', the old checks' texts are 416's and 297's (read from those files),
the table is the model's column for column, and both files hold the house
holding bound.

The live cases apply the files to a throwaway schema on a PostgreSQL cluster
through the harness of 427's own test (SCR_MIGRATION_TEST_PG_DSN; the live
cases FAIL without it, SCR_MIGRATION_TEST_PG_OPTOUT=1 waives them): fresh,
twice (the second run changes no catalog row), stopped between its two
transactions, over another shape (refused, nothing changed), under an open
read (the first transaction waits out its lock_timeout and changes nothing;
the second validates while the read stays open), and the rollback with a
'ban_page' copy, an appeal and a ban session standing. Each case that can
only pass for one reason carries a mutant of the file text as its negative
control.
"""
import asyncio
import os
import re
import sys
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


def _text(path):
    return m427._text(path)


def _first_txn(text):
    assert text.count(SPLIT) == 1
    return text.split(SPLIT, 1)[0]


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


def test_430_and_its_rollback_hold_the_house_bound_in_both_transactions():
    for path in (F430, R430):
        text = _text(path)
        for half in text.split(SPLIT):
            for line in ("SET LOCAL lock_timeout = '5s';", "SET LOCAL idle_in_transaction_session_timeout = '5s';",
                         "SET LOCAL statement_timeout = '25s';", "SET LOCAL synchronous_commit = local;"):
                assert half.count(line) == 1, (path.name, line)
        assert text.count("BEGIN;") == 2 and text.count("COMMIT;") == 2, path.name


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
_XMINS = ("SELECT string_agg(format('%s %s', x.n, x.x), '; ' ORDER BY x.n) FROM ("
          " SELECT c.conname::text AS n, c.xmin::text AS x FROM pg_constraint c JOIN pg_namespace s"
          "   ON s.oid = c.connamespace WHERE s.nspname = $1"
          " UNION ALL SELECT r.relname::text, r.xmin::text FROM pg_class r JOIN pg_namespace s"
          "   ON s.oid = r.relnamespace WHERE s.nspname = $1) x")
OLD = ("mail_messages ck_mail_messages_kind true CHECK ((kind = ANY (ARRAY['direct'::text, 'system_broadcast'::text, "
       "'invite'::text]))); mail_recipients mail_recipients_delivery_check true CHECK ((delivery = ANY "
       "(ARRAY['delivered'::text, 'suppressed'::text])))")
NEW = ("mail_messages ck_mail_messages_kind true CHECK ((kind = ANY (ARRAY['direct'::text, 'system_broadcast'::text, "
       "'invite'::text, 'ban_appeal'::text]))); mail_recipients ck_mail_recipients_delivery true CHECK ((delivery = ANY "
       "(ARRAY['delivered'::text, 'suppressed'::text, 'ban_page'::text])))")
HALF = NEW.replace(" true CHECK", " false CHECK").replace("text])))", "text]))) NOT VALID")


class _Case(m427._Case):
    def __init__(self, setup=""):
        super().__init__([], setup=_setup() + setup)
        self.schema = "m430_%s" % uuid.uuid4().hex[:10]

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

    async def xmins(self):
        return await self.conn.fetchval(_XMINS, self.schema)


def test_430_fresh_then_twice_the_second_run_changes_no_catalog_row(live):
    async def go():
        async with _Case() as c:
            assert await c.checks() == OLD
            assert await c.apply(_text(F430)) is None
            assert await c.checks() == NEW and await c.has_table() and await c.has_mark() == "uuid"
            before = await c.xmins()
            assert await c.apply(_text(F430)) is None
            assert await c.xmins() == before and await c.checks() == NEW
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
    _run(go())


def test_430_stopped_between_its_two_transactions_is_taken_up_by_a_second_run(live):
    """The first transaction alone leaves both new checks NOT VALID; the whole
    file then validates them. Mutant: the first transaction without NOT VALID
    validates at once, and the half state is not reached."""
    async def go():
        async with _Case() as c:
            assert await c.apply(_first_txn(_text(F430))) is None
            assert await c.checks() == HALF and await c.has_table()
            assert await c.apply(_text(F430)) is None
            assert await c.checks() == NEW
        async with _Case() as c:
            mutant = _first_txn(_text(F430)).replace(" NOT VALID',", "',")
            assert mutant != _first_txn(_text(F430))
            assert await c.apply(mutant) is None
            assert await c.checks() != HALF
    _run(go())


def test_430_over_another_shape_refuses_and_changes_nothing(live):
    """A ban_sessions of another shape refuses the file: the checks stay 416's
    and 297's. Negative control: the file's own shape passes the same check."""
    async def go():
        for other in ("CREATE TABLE ban_sessions (steam_id text PRIMARY KEY);",
                      "CREATE TABLE ban_sessions (steam_id VARCHAR(20) NOT NULL, token_hash VARCHAR(64) NOT NULL,"
                      " ban_id UUID NOT NULL, issued_at TIMESTAMPTZ NOT NULL, expires_at TIMESTAMPTZ NOT NULL,"
                      " CONSTRAINT pk_ban_sessions PRIMARY KEY (steam_id));",
                      "CREATE VIEW ban_sessions AS SELECT 1 AS x;"):
            async with _Case(other) as c:
                got = await c.apply(_text(F430))
                assert got is not None and ("another shape" in got or "already exists" in got), (other, got)
                assert await c.checks() == OLD, other
        own = re.findall(r"(CREATE TABLE ban_sessions \(.*?\n    \);)\n    (CREATE INDEX [^;]*;)", _text(F430), re.S)
        assert len(own) == 1
        async with _Case(own[0][0] + own[0][1]) as c:
            assert await c.apply(_text(F430)) is None
            assert await c.checks() == NEW
    _run(go())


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


def test_the_rollback_with_a_ban_page_copy_an_appeal_and_a_session_standing(live):
    """The rollback turns the 'ban_page' copy into 'suppressed' and the appeal
    into 'direct', drops ban_sessions, and puts 416's and 297's checks back; a
    second run changes nothing, and 430 applies again after it. Mutant: the
    rollback without its UPDATE of the copies is refused at its VALIDATE (the
    old delivery check refuses the copy), with the copy still 'ban_page'."""
    async def setup(c):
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

    async def go():
        async with _Case() as c:
            mid, ord_mid, player, admin = await setup(c)
            assert await c.apply(_text(R430)) is None
            assert await c.checks() == OLD and not await c.has_table() and await c.has_mark() is None
            kinds = {r["id"]: r["kind"] for r in await c.conn.fetch("SELECT id, kind FROM mail_messages")}
            assert kinds == {mid: "direct", ord_mid: "direct"}
            rows = sorted((str(r["message_id"]), str(r["recipient_id"]), r["delivery"]) for r in await c.conn.fetch(
                "SELECT message_id, recipient_id, delivery FROM mail_recipients"))
            assert rows == sorted([(str(mid), str(admin), "delivered"), (str(ord_mid), str(player), "suppressed"),
                                   (str(ord_mid), str(admin), "suppressed")])
            before = await c.xmins()
            assert await c.apply(_text(R430)) is None
            assert await c.xmins() == before
            assert await c.apply(_text(F430)) is None
            assert await c.checks() == NEW
        async with _Case() as c:
            await setup(c)
            line = "    UPDATE mail_recipients SET delivery = 'suppressed' WHERE delivery = 'ban_page';\n"
            assert _text(R430).count(line) == 1
            got = await c.apply(_text(R430).replace(line, ""))
            assert got is not None and "violated" in got, ("the rollback without its UPDATE did not refuse", got)
            assert await c.conn.fetchval("SELECT count(*) FROM mail_recipients WHERE delivery = 'ban_page'") == 1
    _run(go())
