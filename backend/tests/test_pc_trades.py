"""Card trading (migration 353, V8 sections 2-3, 8.3 and 10), the server half,
EXECUTED against a real PostgreSQL.

Every guard of the design's mutation table (E 10, M1-M55; M28 is the replica
write gate, confirmed structurally, and M56/M57 are census controls over the
design document itself, read and not run) is a named test below, written as
the row's CONTROL: the behaviour the guard produces. The mutation runs remove
each guard in turn, on a frozen tree, and record the test's RED output in the
build notes; the tests themselves never know which mutant is applied.

THE DATABASE. One schema, pc_trades_t, in the database PC_TRADES_TEST_PG_DSN
names. Every migration numbered up to 352 is replayed into it statement by
statement (each file's own transaction honoured, a statement that fails on an
empty database recorded, not fatal), the ORM creates the tables no migration
creates, the replay runs again, the ORM's missing columns are added -- all
but the ones 353 itself adds to older tables, which the ORM maps since F63
and which 353 alone may create -- then every migration numbered above 353
except the HELD_OUT names is replayed the same way (the routes this module
drives read their objects: 358's players.active_dance_id and pc_motions), and
a statement of theirs that fails fails the build, and 353 is applied whole:
the pre-353 schema (every object but 353's) is fingerprinted, then the full
one. None of the later
files touches an object 353 creates, so replaying them before it leaves the
schema 353 finds and the one it leaves as they are in numbered order; one
that did would fail its replay here.
HELD_OUT (by name, beside _numbered) is the one class kept out of every
replay: data seeds and census corrections whose refusal guard refuses, by
design and changing nothing, on a database the guard does not describe,
this fresh schema included. A seed that writes a table this module or a
route it drives reads is seeded in the fixture instead, never held out.
pg_build fails, naming it, when a HELD_OUT name is not a numbered migration
in backend/sql.
The build is reused while the migrations, models.py and this harness are
unchanged and the schema still fingerprints as built; anything else rebuilds
it. Before any DROP or CREATE the harness CENSUSES every schema the role's
search path reaches and refuses when an object outside pc_trades_t depends
on one inside it (what DROP SCHEMA ... CASCADE would also remove); after the
build it re-censuses and requires those schemas unchanged. Every connection
the harness and the routes use has pc_trades_t as its ONLY search path entry.

States. "full" is the built schema. "walk4" drops only
pc_trades_one_open_per_pair (E 3.9, walk 4: the probe reads `partial`).
"walk5" drops the six removable objects and keeps pc_prints.acquired_by_trade
(walk 5). "missing" is the pre-353 database: the six, the column, the new
functions, and pc_prints_immutable re-created at 308's body -- asserted to
fingerprint exactly as the replay left the schema before 353 ran. Each test
that leaves "full" restores it by re-running 353 (additive and re-runnable)
and asserts the full fingerprint again.

Routes are called as the functions FastAPI would call, one database session
per request, each client on its own connection (application_name pct_<name>)
so a test can see who waits on a lock in pg_stat_activity; interleavings are
driven by pause points wrapped around the module-level helpers each step
calls, keyed on the asyncio task's name, so only the named client pauses.
Fixture timestamps a trigger forbids a route to move are backdated on a
separate connection under session_replication_role = replica.

RUNNING IT
----------
    PC_TRADES_TEST_PG_DSN="postgresql://postgres@127.0.0.1:55432/pc_trades_lane" \\
        python -m pytest backend/tests/test_pc_trades.py -q

Without the DSN every database test FAILS by name rather than skipping (a
skip is a run that proved nothing while reporting exit 0). Set
PC_TRADES_TEST_PG_OPTOUT=1 to waive the coverage deliberately and the
failures become named skips. The pure tests run either way.

There is no pytest-asyncio in this suite: each test is a sync function that
runs one coroutine.
"""
import asyncio
import hashlib
import hmac
import json
import os
import re
import sys
import time
import uuid
import warnings
from pathlib import Path
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND / "api"))
sys.path.insert(0, str(HERE))

import database  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402
import player_cards as _pc  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import event, text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

try:
    import asyncpg
except ImportError:                                    # pragma: no cover
    asyncpg = None

DSN_VAR = "PC_TRADES_TEST_PG_DSN"
OPTOUT_VAR = "PC_TRADES_TEST_PG_OPTOUT"
_RAW_DSN = os.environ.get(DSN_VAR) or ""
DSN_PLAIN = re.sub(r"^postgres(?:ql)?(?:\+asyncpg)?://", "postgresql://", _RAW_DSN) if _RAW_DSN else ""
DSN_ASYNC = DSN_PLAIN.replace("postgresql://", "postgresql+asyncpg://", 1) if DSN_PLAIN else ""
OPTOUT = os.environ.get(OPTOUT_VAR) == "1"

SCHEMA = "pc_trades_t"
HARNESS_TABLE = "pc_trades_harness"
# "6" holds both steps to "5": the lane's (434 after 353 in every build), main's (_orm_columns writes comments)
HARNESS_VERSION = "6"
SQL_DIR = BACKEND / "sql"
MIGRATION = SQL_DIR / "353_pc_trades.sql"
MIGRATION_NUMBER = 353
# 434 (gold in a trade) alters pc_trades and replaces 353's guard body, so
# it cannot replay before 353: it is applied right after 353, and "full"
# is 353 then 434. Re-running 353 puts its own guard body back, so every
# restore re-runs 434 after it.
GOLD_MIGRATION = SQL_DIR / "434_pc_trade_gold.sql"
# 494 (the marks a trade put on first) alters pc_trades and replaces 353's
# print trigger body: the same, applied after 434.
MARK_MIGRATION = SQL_DIR / "494_pc_trade_marks.sql"
GOLD_TABLES = ("pc_trade_gold_pauses", "pc_trade_review_marks", "pc_trade_review_params")

SECRET = "pc-trades-test-mod-secret"
ADMIN_SECRET = "pc-trades-test-admin-secret"
# Synthetic ids inside the individual SteamID64 range
# (76561197960265728 .. 76561202255233023) and far from any live account.
STEAM_BASE = "765612022552"
ADMIN_N = 109
REQ = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"),
                      query_params={}, url=SimpleNamespace(path="/"))

# The trading objects no statement of a route may name before its schema
# gate has passed (M34-M40: "nothing read").
TRADING_NAMES = ("pc_trades", "pc_trade_holds", "pc_trade_spent_nonces", "pc_trades_open",
                 "pc_trade_gold_pauses", "pc_trade_review_marks", "pc_trade_review_params",
                 "pc_trades_generation", "acquired_by_trade")


def _require_pg():
    """Fail, not skip, when the DSN is unset (see the module docstring)."""
    if DSN_PLAIN and asyncpg is not None:
        return
    if OPTOUT:
        pytest.skip("%s is unset and %s=1: the live-PostgreSQL trading coverage is "
                    "deliberately waived for this run." % (DSN_VAR, OPTOUT_VAR))
    if asyncpg is None:
        pytest.fail("asyncpg is not installed, so no trade route ran against migration "
                    "353. Install it, or set %s=1 to waive the coverage." % OPTOUT_VAR)
    pytest.fail(
        "%s is unset, so no trade route, no migration-353 trigger and no interleaving of "
        "the lock lattice ran against a server -- the subject of this file. Point it at "
        "a throwaway database (see the module docstring), or set %s=1 to waive the "
        "coverage deliberately." % (DSN_VAR, OPTOUT_VAR))


def _run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------- pure helpers

def split_sql(sql):
    """Statements of a script, split on ';' outside comments, quotes and
    dollar quotes -- psql's own rule. A statement that is only comments is
    dropped."""
    out, buf, i, n = [], [], 0, len(sql)
    bare = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)
    while i < n:
        c = sql[i]
        if c == "-" and sql.startswith("--", i):
            j = sql.find("\n", i)
            j = n if j < 0 else j
            buf.append(sql[i:j])
            i = j
        elif c == "/" and sql.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if sql.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif sql.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            buf.append(sql[i:j])
            i = j
        elif c == "'":
            escaped = i > 0 and sql[i - 1] in "eE" and (i < 2 or not (sql[i - 2].isalnum() or sql[i - 2] == "_"))
            j = i + 1
            while j < n:
                if escaped and sql[j] == chr(92):
                    j += 2
                    continue
                if sql[j] == "'":
                    if j + 1 < n and sql[j + 1] == "'":
                        j += 2
                        continue
                    break
                j += 1
            buf.append(sql[i:j + 1])
            i = j + 1
        elif c == '"':
            j = sql.find('"', i + 1)
            j = n - 1 if j < 0 else j
            buf.append(sql[i:j + 1])
            i = j + 1
        elif c == "$":
            m = re.match(r"\$([A-Za-z_][A-Za-z0-9_]*)?\$", sql[i:])
            if m and not (i > 0 and (sql[i - 1].isalnum() or sql[i - 1] == "_")):
                tag = m.group(0)
                j = sql.find(tag, i + len(tag))
                j = n if j < 0 else j + len(tag)
                buf.append(sql[i:j])
                i = j
            else:
                buf.append(c)
                i += 1
        elif c == ";":
            stmt = "".join(buf).strip()
            if bare.sub("", stmt).strip():
                out.append(stmt)
            buf = []
            i += 1
        else:
            buf.append(c)
            i += 1
    stmt = "".join(buf).strip()
    if bare.sub("", stmt).strip():
        out.append(stmt)
    return out


def _bare(stmt):
    return " ".join(re.sub(r"--[^\n]*|/\*.*?\*/", "", stmt, flags=re.S).split())


# Held out of every replay here, by name (the class: the module docstring).
# Each refuses by design, changing nothing, on a database its guard does not
# describe (this harness's fresh schema, or the later-files leg's re-applied
# one), and that refusal is a production guard, so the file stays as it is.
# - 366 is the refund of a production census (one paying title_regicide
#   holder) and refuses on any database that census does not describe. It
#   touches no object this module reads (shop_items, players, player_items
#   and gold_transactions rows of two retired titles only).
# - 376 seeds the item 337 translation proposals and refuses on any database
#   whose i18n_keys lacks their key, i.e. one the key sync
#   (tools/i18n_sync_keys.py) has not populated. It writes i18n_proposals
#   only, which neither this module nor a route it drives reads (the
#   translation portal's routes do).
# - 387 and 388 restore one seat's FFA rating after the early-leave ruling
#   (lesson 933: 387 refused in production and 388 replaced it). Each pins
#   that seat's players row by id, takes its identity lock first and refuses
#   on any database without the row, changing nothing; on this fresh schema
#   the row never exists. Each writes glicko_ratings_ffa and
#   ffa_match_players rows of that one seat only, and nothing this module
#   drives reads those values: the card face takes its numbers from the
#   pool snapshot, the census here only counts the tables and the health
#   word only probes ffa_match_players.
# - 384 takes over five client keys 379 inserted (their context) and keeps
#   a durable ownership record; its guard refuses, by design and changing
#   nothing, when a key it owns was edited since. The later-files leg
#   (test_m53) re-applies every file above 353 in order a second time, so
#   379 rewrites the five keys first and 384 then refuses. 385 seeds the
#   machine translations of 384's keys and refuses without them. Both
#   write i18n_keys and i18n_proposals only, which neither this module nor
#   a route it drives reads.
# - 398 publishes the five community faces the v1.41.0 client bundles. It
#   is a ship-time data migration (applied after that release exists). Its
#   guard raises when a cosmetic_submissions row it names (ids 69 to 73) is
#   absent or no longer approved, and the raise aborts the one transaction
#   the file runs in (BEGIN, a single DO block, COMMIT), so it changes
#   nothing; on this fresh schema those rows never exist.
# - 399 replaces the approval placeholder description on 19 published
#   community faces, each pinned by shop id and sku. It is a ship-time data
#   migration (applied after the client carrying its translations ships),
#   and its guard raises, changing nothing, when a pinned id is absent or
#   holds another sku or kind; on this fresh schema those ids hold other
#   items (id 250 is mapcolor_forest_fire). It writes shop_items.description
#   of those 19 rows only, which nothing this module seeds or drives reads.
HELD_OUT = frozenset({"366_title_refunds_voidshot_kingslayer.sql",
                      "376_i18n_337_demonic_proposals.sql",
                      "384_i18n_keys_stage2_hold.sql",
                      "385_seed_machine_translations_stage2_hold.sql",
                      "387_ffa_rating_restore_2f60481d.sql",
                      "388_ffa_rating_restore_2f60481d.sql",
                      "398_release_five_faces_v1410.sql",
                      "399_shop_face_descriptions.sql"})


def _numbered(upto=None, above=None):
    files = sorted(p for p in SQL_DIR.glob("*.sql")
                   if re.match(r"^\d{3}_", p.name) and p.name not in HELD_OUT)
    if upto is not None:
        files = [p for p in files if int(p.name[:3]) <= upto]
    if above is not None:
        files = [p for p in files if int(p.name[:3]) > above]
    return files


def _faq_chain(files):
    """[(file name, channel id, the text it requires, the text it writes)] for
    the files that revise FAQ message 1 (a $faq1was$ and a $faq1$ constant
    each: 427 and 431), in order. Each must require the text its predecessor
    writes, on the same channel: the chain production runs."""
    chain = []
    for path in files:
        t = path.read_text(encoding="utf-8")
        was = re.findall(r"\$faq1was\$(.*?)\$faq1was\$", t, re.S)
        if not was:
            continue
        want = re.findall(r"\$faq1\$(.*?)\$faq1\$", t, re.S)
        channel = set(re.findall(r"p\.channel_id = '(\d+)'", t))
        assert len(was) == 1 and len(want) == 1 and len(channel) == 1, path.name
        chain.append((path.name, channel.pop(), was[0], want[0]))
    for first, second in zip(chain, chain[1:]):
        assert second[1] == first[1] and second[2] == first[3], (
            "a FAQ writer does not require its predecessor's text", first[0], second[0])
    return chain


# The checks 430 widens, as the end state holds them and as 297 declared them
# (inline, so under the server's names): (table, name, definition, the statement
# that puts 297's back).
_CHECK_CHAIN = (
    ("mail_messages", "ck_mail_messages_kind",
     "CHECK ((kind = ANY (ARRAY['direct'::text, 'system_broadcast'::text, 'invite'::text, 'ban_appeal'::text])))",
     "ALTER TABLE mail_messages DROP CONSTRAINT ck_mail_messages_kind,"
     " ADD CONSTRAINT mail_messages_kind_check CHECK (kind IN ('direct', 'system_broadcast'))"),
    ("mail_recipients", "ck_mail_recipients_delivery",
     "CHECK ((delivery = ANY (ARRAY['delivered'::text, 'suppressed'::text, 'ban_page'::text])))",
     "ALTER TABLE mail_recipients DROP CONSTRAINT ck_mail_recipients_delivery,"
     " ADD CONSTRAINT mail_recipients_delivery_check CHECK (delivery IN ('delivered', 'suppressed'))"),
)


def _stale_held_out():
    """The HELD_OUT names that are not a numbered migration in backend/sql. A
    renamed or removed file leaves a name that excludes nothing, and the list
    then no longer says what the replay leaves out."""
    numbered = {p.name for p in SQL_DIR.glob("*.sql") if re.match(r"^\d{3}_", p.name)}
    return sorted(HELD_OUT - numbered)


# -- the tables the ORM build leaves to their file -----------------------------
#
# A CREATE TABLE without IF NOT EXISTS creates its table or fails, and 416
# creates its two tables or refuses a pair it did not create and mark (its
# CREATE OR REFUSE). _build runs create_all before it replays the files above
# 353, so a table such a file creates must not come from the ORM: the replay
# would fail on it (416's "neither both absent nor both marked"). _build
# leaves those tables out of create_all and out of the column top-up, and
# checks after the replay that the files made each of them.
#
# The set is read from the files above 353: comments and the contents of
# quoted strings are left out, and each dollar-quoted body (a DO block's or a
# function's) is read as SQL of its own, or left out when it does not lex as
# SQL (a data literal). A misreading fails a run either way: a table it misses
# fails the replay's own check in _build (with its file's error), and a table
# it adds fails here (models.py does not declare it) or fails _build's check
# that the files made it.

_SQL_SPECIAL = re.compile(r"--|/\*|['\"$]")
_EOL = re.compile(r"[\r\n]")
_DOLLAR_QUOTE = re.compile(r"\$(?:[^\W\d]\w*)?\$")
_BARE_CREATE_TABLE = re.compile(
    r"\bCREATE\s+(?:UNLOGGED\s+)?TABLE\s+(?!IF\s+NOT\s+EXISTS\b)"
    r"(\"(?:[^\"]|\"\")+\"|[^\W\d][\w$]*)(\s*\.)?", re.I)


def _ident_char(ch):
    return ch.isalnum() or ch in "_$"


def _string_end(src, i, esc):
    """The index after the string literal whose opening quote is at i (an
    escape string's backslash takes the next character)."""
    j, n = i + 1, len(src)
    while j < n:
        k = src.find("'", j)
        if esc:
            b = src.find("\\", j)
            if b >= 0 and (k < 0 or b < k):
                j = b + 2
                continue
        if k < 0:
            break
        if src.startswith("''", k):
            j = k + 2
            continue
        return k + 1
    raise ValueError("an unterminated string at offset %d" % i)


def _sql_code(src):
    """src's SQL as a list of texts: src with its comments and the contents
    of its quoted strings blanked and its dollar-quoted bodies taken out,
    then each body read the same way, in order. A body that does not lex (an
    unterminated string, comment or quote: a data literal, not SQL) adds
    nothing; src itself not lexing raises ValueError."""
    out, bodies, i, n = [], [], 0, len(src)
    while i < n:
        m = _SQL_SPECIAL.search(src, i)
        if m is None:
            out.append(src[i:])
            break
        out.append(src[i:m.start()])
        i = m.start()
        c = src[i]
        if src.startswith("--", i):
            e = _EOL.search(src, i)
            i = n if e is None else e.start()
            out.append(" ")
        elif src.startswith("/*", i):
            depth, j = 1, i + 2
            while depth:
                a, b = src.find("/*", j), src.find("*/", j)
                if b < 0:
                    raise ValueError("an unterminated block comment at offset %d" % i)
                if 0 <= a < b:
                    depth, j = depth + 1, a + 2
                else:
                    depth, j = depth - 1, b + 2
            i = j
            out.append(" ")
        elif c == "'":
            esc = i > 0 and src[i - 1] in "eE" and (i < 2 or not _ident_char(src[i - 2]))
            i = _string_end(src, i, esc)
            out.append(" ")
        elif c == '"':
            j = i + 1
            while True:
                j = src.find('"', j)
                if j < 0:
                    raise ValueError("an unterminated quoted identifier at offset %d" % i)
                if not src.startswith('""', j):
                    break
                j += 2
            out.append(src[i:j + 1])
            i = j + 1
        else:
            q = _DOLLAR_QUOTE.match(src, i)
            if q is None or (i > 0 and _ident_char(src[i - 1])):
                out.append(c)
                i += 1
                continue
            tag = q.group(0)
            j = src.find(tag, i + len(tag))
            if j < 0:
                raise ValueError("an unterminated dollar quote %s at offset %d" % (tag, i))
            bodies.append(src[i + len(tag):j])
            out.append(" ")
            i = j + len(tag)
    texts = ["".join(out)]
    for body in bodies:
        try:
            texts.extend(_sql_code(body))
        except ValueError:
            pass
    return texts


def _create_or_refuse_tables(sources=None):
    """{table: the file that creates it} for every table a numbered file
    above 353 creates with a CREATE TABLE that has no IF NOT EXISTS (see
    above). `sources` is (name, text) pairs, the files above 353 by default.
    Fails when it derives nothing (a reading that can come back empty would
    leave nothing out for ever), when a file names a schema for the table,
    when models.py does not declare a table it derives, and when a table the
    ORM build keeps has a foreign key to one it leaves out.

    What it does NOT see: a CREATE TABLE inside a string, and so inside an
    EXECUTE format('CREATE TABLE %I....') of a DO body. 434 creates its three
    tables (pc_trade_gold_pauses, pc_trade_review_marks,
    pc_trade_review_params) that way; no model declares them, so the ORM
    build never makes them and there is nothing to leave out. Their pins are
    test_trade_gold_migration.py's test_no_model_declares_an_object_434_makes
    (red the day a model declares one) and 434's own refusal of a table of
    those names standing without its mark."""
    if sources is None:
        sources = [(p.name, p.read_text(encoding="utf-8")) for p in _numbered(above=MIGRATION_NUMBER)]
    found = {}
    for fname, src in sources:
        try:
            texts = _sql_code(src)
        except ValueError as e:
            raise AssertionError("%s does not lex: %s" % (fname, e))
        for code in texts:
            for m in _BARE_CREATE_TABLE.finditer(code):
                assert not m.group(2), ("%s: a CREATE TABLE names a schema; the harness builds into "
                                        "its own" % fname, m.group(0))
                t = m.group(1)
                t = t[1:-1].replace('""', '"') if t.startswith('"') else t.lower()
                found.setdefault(t, fname)
    assert found, ("the files above 353 create no table without IF NOT EXISTS: the reading derived "
                   "nothing to leave out of the ORM build", [fname for fname, _src in sources][:5])
    declared = models.Base.metadata.tables
    undeclared = {t: f for t, f in found.items() if t not in declared}
    assert not undeclared, ("a table a file above 353 creates is not declared in models.py", undeclared)
    kept = sorted("%s -> %s" % (t.name, fk.target_fullname)
                  for t in models.Base.metadata.sorted_tables if t.name not in found
                  for fk in t.foreign_keys if fk.target_fullname.split(".")[0] in found)
    assert not kept, ("a table the ORM build keeps has a foreign key to one it leaves out", kept)
    return found


def _sign(canon):
    return hmac.new(SECRET.encode(), canon.encode(), hashlib.sha256).hexdigest()


def _admin_sign(admin_steam, action, target):
    return hmac.new(ADMIN_SECRET.encode(), main._admin_canonical(admin_steam, action, target).encode(),
                    hashlib.sha256).hexdigest()


def _digest(steam, give, to, get):
    return _pc.trade_digest(_pc.trade_items(steam, give, to, get))


def _nonce():
    return "n" + uuid.uuid4().hex[:20]


def _steam(n):
    return STEAM_BASE + "%05d" % n


# ------------------------------------------------------------------ the schema

_BEGIN_RE = re.compile(r"(?is)^(begin|start\s+transaction)(\s+(transaction|work))?(\s+isolation\s+level\s+[a-z ]+)?$")
_END_RE = re.compile(r"(?is)^(commit|end)(\s+(transaction|work))?$")
_ROLLBACK_RE = re.compile(r"(?is)^rollback(\s+(transaction|work))?$")

_FINGERPRINT_SQL = """
SELECT md5(string_agg(x, '|' ORDER BY x)) FROM (
  SELECT 'col:' || c.relname || '.' || a.attname || ':' || format_type(a.atttypid, a.atttypmod)
         || ':' || a.attnotnull || ':' || coalesce(pg_get_expr(d.adbin, d.adrelid), '') AS x
    FROM pg_attribute a
    JOIN pg_class c ON c.oid = a.attrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
   WHERE n.nspname = $1 AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped
     AND c.relname <> $2
  UNION ALL
  SELECT 'idx:' || pg_get_indexdef(i.indexrelid)
    FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = $1 AND c.relname <> $2
  UNION ALL
  SELECT 'con:' || c.relname || '.' || k.conname || ':' || pg_get_constraintdef(k.oid)
    FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = $1 AND c.relname <> $2
  UNION ALL
  SELECT 'trg:' || c.relname || '.' || t.tgname || ':' || t.tgenabled::text || ':' || pg_get_triggerdef(t.oid)
    FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = $1 AND NOT t.tgisinternal
  UNION ALL
  SELECT 'fn:' || p.proname || '(' || pg_get_function_identity_arguments(p.oid) || '):' || md5(p.prosrc)
    FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
   WHERE n.nspname = $1
) s
"""

# What DROP SCHEMA ... CASCADE would remove OUTSIDE the schema: every object
# that depends on an object inside it and does not itself live inside it. A
# dependent's schema is read through the relation that owns it (a view's
# rule, a column default, a trigger, a policy) or through its own namespace (a
# constraint, function, type, or extended statistics object such as 377's
# stx_matches_pair); a dependent of any other kind counts as outside, so an
# unrecognised one refuses rather than passes.
_FOREIGN_DEPENDENTS_SQL = """
WITH dep AS (
    SELECT d.classid, d.objid, d.objsubid
      FROM pg_depend d
     WHERE d.deptype IN ('n', 'a')
       AND (pg_identify_object(d.refclassid, d.refobjid, d.refobjsubid)).schema = $1
), placed AS (
    SELECT dep.*, CASE dep.classid
        WHEN 'pg_class'::regclass THEN (SELECT c.relnamespace FROM pg_class c WHERE c.oid = dep.objid)
        WHEN 'pg_rewrite'::regclass THEN (SELECT c.relnamespace FROM pg_rewrite r
                                            JOIN pg_class c ON c.oid = r.ev_class WHERE r.oid = dep.objid)
        WHEN 'pg_attrdef'::regclass THEN (SELECT c.relnamespace FROM pg_attrdef a
                                            JOIN pg_class c ON c.oid = a.adrelid WHERE a.oid = dep.objid)
        WHEN 'pg_constraint'::regclass THEN (SELECT k.connamespace FROM pg_constraint k WHERE k.oid = dep.objid)
        WHEN 'pg_trigger'::regclass THEN (SELECT c.relnamespace FROM pg_trigger t
                                            JOIN pg_class c ON c.oid = t.tgrelid WHERE t.oid = dep.objid)
        WHEN 'pg_proc'::regclass THEN (SELECT p.pronamespace FROM pg_proc p WHERE p.oid = dep.objid)
        WHEN 'pg_type'::regclass THEN (SELECT y.typnamespace FROM pg_type y WHERE y.oid = dep.objid)
        WHEN 'pg_policy'::regclass THEN (SELECT c.relnamespace FROM pg_policy o
                                           JOIN pg_class c ON c.oid = o.polrelid WHERE o.oid = dep.objid)
        WHEN 'pg_statistic_ext'::regclass THEN (SELECT s.stxnamespace FROM pg_statistic_ext s
                                                  WHERE s.oid = dep.objid)
        END AS nsp
      FROM dep
)
SELECT DISTINCT (pg_identify_object(classid, objid, objsubid)).identity AS dependent
  FROM placed
 WHERE nsp IS DISTINCT FROM (SELECT n.oid FROM pg_namespace n WHERE n.nspname = $1)
"""

_RELATIONS_SQL = """
SELECT n.nspname || '.' || c.relname || ':' || c.relkind::text
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = ANY($1::text[])
 ORDER BY 1
"""


async def _connect(app="harness", replica=False):
    conn = await asyncpg.connect(DSN_PLAIN, server_settings={
        "search_path": '"%s"' % SCHEMA, "application_name": "pct_" + app})
    if replica:
        await conn.execute("SET session_replication_role = replica")
    return conn


async def _census():
    """On a connection with the ROLE'S OWN search path (no override): the
    relations of every schema that path reaches ("$user" resolved, pg_catalog
    and this harness's schema aside), and every object outside pc_trades_t
    that depends on one inside it. Refuses on the latter."""
    conn = await asyncpg.connect(DSN_PLAIN, server_settings={"application_name": "pct_census"})
    try:
        path = await conn.fetchval("SELECT current_setting('search_path')")
        user = await conn.fetchval("SELECT current_user")
        names = {user if s.strip().strip('"') == "$user" else s.strip().strip('"') for s in path.split(",")}
        names |= set(await conn.fetchval("SELECT current_schemas(true)"))
        others = sorted(names - {"pg_catalog", SCHEMA, ""})
        relations = [r[0] for r in await conn.fetch(_RELATIONS_SQL, others)]
        foreign = [r[0] for r in await conn.fetch(_FOREIGN_DEPENDENTS_SQL, SCHEMA)]
    finally:
        await conn.close()
    if foreign:
        pytest.fail("REFUSED: objects outside %s depend on objects inside it, so dropping it "
                    "would remove them too: %s" % (SCHEMA, foreign[:10]))
    return {"schemas": others, "relations": relations}


async def _fingerprint(conn):
    return await conn.fetchval(_FINGERPRINT_SQL, SCHEMA, HARNESS_TABLE)


async def _replay(conn, files):
    failures, count = [], 0
    for f in files:
        in_tx = False
        for stmt in split_sql(f.read_text(encoding="utf-8")):
            b = _bare(stmt)
            if _BEGIN_RE.match(b):
                await conn.execute("BEGIN")
                in_tx = True
                continue
            if _END_RE.match(b) or _ROLLBACK_RE.match(b):
                if in_tx:
                    await conn.execute("COMMIT")
                in_tx = False
                continue
            count += 1
            if in_tx:
                await conn.execute("SAVEPOINT harness_stmt")
            try:
                await conn.execute(stmt)
                if in_tx:
                    await conn.execute("RELEASE SAVEPOINT harness_stmt")
            except Exception as e:                      # recorded, not fatal
                if in_tx:
                    await conn.execute("ROLLBACK TO SAVEPOINT harness_stmt")
                failures.append("%s: %s" % (f.name, (str(e).splitlines() or [""])[0][:120]))
        if in_tx:
            await conn.execute("COMMIT")
    return count, failures


def _harness_key():
    h = hashlib.sha256()
    for p in _numbered():
        h.update(p.name.encode())
        h.update(p.read_bytes())
    h.update((BACKEND / "api" / "models.py").read_bytes())
    h.update(HARNESS_VERSION.encode())
    h.update(split_sql.__code__.co_code)
    return h.hexdigest()


async def _orm(fn):
    engine = create_async_engine(DSN_ASYNC, poolclass=NullPool, connect_args={"server_settings": {
        "search_path": '"%s"' % SCHEMA, "application_name": "pct_orm"}})
    try:
        async with engine.begin() as c:
            return await fn(c)
    finally:
        await engine.dispose()


async def _create_all(c, left):
    """create_all over every mapped table except `left`, the tables a file
    above 353 creates (_create_or_refuse_tables)."""
    tables = [t for t in models.Base.metadata.sorted_tables if t.name not in left]
    await c.run_sync(lambda sc: models.Base.metadata.create_all(sc, tables=tables))


def _353_added_columns():
    """(table, column) for every column 353 adds to an older table. The ORM
    maps players' two since F63; were the harness to add them before 353
    ran, the pre-353 fingerprint would carry them and "missing" would not be
    the database 353 has not reached."""
    found = set(re.findall(r"(?im)^\s*ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+IF\s+NOT\s+EXISTS\s+(\w+)",
                           MIGRATION.read_text(encoding="utf-8")))
    assert {("players", "pc_trades_open"), ("players", "pc_trades_generation"),
            ("pc_prints", "acquired_by_trade")} <= found, found
    return found


async def _orm_columns(c, left):
    """The mapped columns the tables lack, added, except 353's own and the
    columns of `left` (tables the replay above 353 has not made yet). A
    mapped column's comment is written with it, as create_all writes it: a
    column made from the models carries the models' comment, and 430 judges
    mail_messages.appeal_of by that comment, its mark (430's CREATE OR
    REFUSE): without it the replay above 353 hands 430 an unmarked column,
    which 430 refuses."""
    from sqlalchemy.schema import CreateColumn, SetColumnComment
    added, skip = [], _353_added_columns()
    for table in models.Base.metadata.sorted_tables:
        if table.name in left:
            continue
        have = {r[0] for r in (await c.exec_driver_sql(
            "SELECT attname FROM pg_attribute WHERE attrelid = to_regclass('\"%s\".\"%s\"') "
            "AND attnum > 0 AND NOT attisdropped" % (SCHEMA, table.name))).all()}
        for col in table.columns:
            if col.name not in have and (table.name, col.name) not in skip:
                ddl = str(CreateColumn(col).compile(dialect=c.dialect))
                await c.exec_driver_sql('ALTER TABLE "%s"."%s" ADD COLUMN %s' % (SCHEMA, table.name, ddl))
                if col.comment is not None:
                    # the table is reached through the connection's path, which _orm binds to SCHEMA
                    await c.exec_driver_sql(str(SetColumnComment(col).compile(dialect=c.dialect)))
                added.append("%s.%s" % (table.name, col.name))
    return added


async def _tables(conn):
    return [r[0] for r in await conn.fetch(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = $1 AND c.relkind = 'r' AND c.relname <> $2 ORDER BY 1", SCHEMA, HARNESS_TABLE)]


async def _build():
    conn = await _connect()
    try:
        before = await _census()
        key = _harness_key()
        exists = await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", '"%s"."%s"' % (SCHEMA, HARNESS_TABLE))
        if exists:
            row = await conn.fetchrow('SELECT key, fp_pre, fp_full, empty_tables FROM "%s"."%s"'
                                      % (SCHEMA, HARNESS_TABLE))
            if row is not None and row["key"] == key:
                if await _fingerprint(conn) != row["fp_full"]:
                    await conn.execute(MIGRATION.read_text(encoding="utf-8"))
                    await conn.execute(GOLD_MIGRATION.read_text(encoding="utf-8"))
                    await conn.execute(MARK_MIGRATION.read_text(encoding="utf-8"))
                if await _fingerprint(conn) == row["fp_full"]:
                    return {"fp_pre": row["fp_pre"], "fp_full": row["fp_full"],
                            "empty": list(row["empty_tables"]), "reused": True}
        await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % SCHEMA)
        await conn.execute('CREATE SCHEMA "%s"' % SCHEMA)
        files = _numbered(upto=MIGRATION_NUMBER - 1)
        left = _create_or_refuse_tables()
        await _replay(conn, files)
        await _orm(lambda c: _create_all(c, left))
        await _replay(conn, files)
        await _orm(lambda c: _orm_columns(c, left))
        count, failures = await _replay(conn, [p for p in _numbered(above=MIGRATION_NUMBER)
                                               if p not in (GOLD_MIGRATION, MARK_MIGRATION)])
        assert not failures, ("a migration above 353 failed its replay before 353", failures)
        unmade = [t for t in sorted(left) if not await conn.fetchval(
            "SELECT to_regclass($1) IS NOT NULL", '"%s"."%s"' % (SCHEMA, t))]
        assert not unmade, ("a table the ORM build left to a file above 353 was not made by it",
                            {t: left[t] for t in unmade})
        fp_pre = await _fingerprint(conn)
        await conn.execute(MIGRATION.read_text(encoding="utf-8"))
        await conn.execute(GOLD_MIGRATION.read_text(encoding="utf-8"))
        await conn.execute(MARK_MIGRATION.read_text(encoding="utf-8"))
        fp_full = await _fingerprint(conn)
        empty = []
        for t in await _tables(conn):
            if not await conn.fetchval('SELECT EXISTS (SELECT 1 FROM "%s"."%s")' % (SCHEMA, t)):
                empty.append(t)
        await conn.execute('CREATE TABLE "%s"."%s" (key text, fp_pre text, fp_full text, empty_tables text[])'
                           % (SCHEMA, HARNESS_TABLE))
        await conn.execute('INSERT INTO "%s"."%s" VALUES ($1, $2, $3, $4)' % (SCHEMA, HARNESS_TABLE),
                           key, fp_pre, fp_full, empty)
        after = await _census()
        assert after == before, ("the build changed a schema outside %s" % SCHEMA, before, after)
        return {"fp_pre": fp_pre, "fp_full": fp_full, "empty": empty, "reused": False}
    finally:
        await conn.close()


def _308_print_trigger():
    """308's pc_prints_immutable function and trigger, as 308 writes them:
    the latest definition before 353 (321 only disables and re-enables it)."""
    stmts = [s for s in split_sql((SQL_DIR / "308_player_cards.sql").read_text(encoding="utf-8"))
             if "pc_prints_immutable" in s]
    assert len(stmts) == 3, stmts
    return stmts


async def _set_state(conn, state, build):
    """Move the schema from "full" to `state` (see the module docstring)."""
    q = '"%s".' % SCHEMA
    if state == "full":
        return
    if state == "walk4":
        await conn.execute("DROP INDEX %spc_trades_one_open_per_pair" % q)
        return
    await conn.execute("DROP TABLE %spc_trade_holds, %spc_trades, %spc_trade_spent_nonces" % (q, q, q))
    await conn.execute("DROP TABLE " + ", ".join(q + t for t in GOLD_TABLES))
    await conn.execute("ALTER TABLE %splayers DROP COLUMN pc_trades_open, DROP COLUMN pc_trades_generation" % q)
    if state == "walk5":
        return
    assert state == "missing", state
    for stmt in _308_print_trigger():
        await conn.execute(stmt)
    await conn.execute("DROP TRIGGER pc_cards_immutable ON %spc_cards" % q)
    for fn in ("pc_cards_immutable", "pc_trades_guard", "pc_trades_release_holds",
               "pc_trades_no_executing_commit", "pc_trade_holds_guard"):
        await conn.execute("DROP FUNCTION %s%s()" % (q, fn))
    await conn.execute("ALTER TABLE %spc_prints DROP COLUMN acquired_by_trade" % q)
    assert await _fingerprint(conn) == build["fp_pre"], (
        "the 'missing' state is not the schema the replay left before 353 ran")


async def _restore(conn, build):
    if await _fingerprint(conn) == build["fp_full"]:
        return
    await conn.execute(MIGRATION.read_text(encoding="utf-8"))
    await conn.execute(GOLD_MIGRATION.read_text(encoding="utf-8"))
    await conn.execute(MARK_MIGRATION.read_text(encoding="utf-8"))
    assert await _fingerprint(conn) == build["fp_full"], "re-running 353, 434 and 494 did not restore the full schema"


# The sequences owned by the named tables' columns (serial or identity) that
# have been drawn from: what TRUNCATE ... RESTART IDENTITY would restart.
_DRAWN_SEQUENCES_SQL = """
    SELECT format('%I.%I', n.nspname, s.relname)
      FROM pg_class s
      JOIN pg_namespace n ON n.oid = s.relnamespace
      JOIN pg_depend d ON d.classid = 'pg_class'::regclass AND d.objid = s.oid
                      AND d.refclassid = 'pg_class'::regclass AND d.deptype IN ('a', 'i')
      JOIN pg_class t ON t.oid = d.refobjid
      JOIN pg_sequences q ON q.schemaname = n.nspname AND q.sequencename = s.relname
     WHERE s.relkind = 'S' AND n.nspname = $1 AND t.relname = ANY($2::text[])
       AND q.last_value IS NOT NULL
"""


async def _reset(build):
    """Every table that was empty at build empty again, every sequence they
    own restarted, the schema full. The tables that hold rows are found by
    one EXISTS probe and emptied by DELETE with triggers and foreign keys
    off (session_replication_role = replica; every table the probe names is
    emptied whole, and no table outside the empty-at-build set references
    one inside it -- the TRUNCATE this replaces required that), so a test
    pays for the few tables it wrote rather than re-creating the files of
    every empty table."""
    conn = await _connect("reset")
    try:
        await _restore(conn, build)
        probe = " UNION ALL ".join("SELECT '%s' WHERE EXISTS (SELECT 1 FROM \"%s\".\"%s\")" % (t, SCHEMA, t)
                                   for t in build["empty"])
        full = [r[0] for r in await conn.fetch(probe)]
        await conn.execute("SET session_replication_role = replica")
        for t in full:
            await conn.execute('DELETE FROM "%s"."%s"' % (SCHEMA, t))
        for seq in [r[0] for r in await conn.fetch(_DRAWN_SEQUENCES_SQL, SCHEMA, build["empty"])]:
            await conn.execute("ALTER SEQUENCE %s RESTART" % seq)
    finally:
        await conn.close()


@pytest.fixture(scope="session")
def pg_build():
    stale = _stale_held_out()
    assert not stale, ("HELD_OUT names a file that is not a numbered migration in backend/sql", stale)
    _require_pg()
    return _run(_build())


@pytest.fixture
def env(pg_build, monkeypatch):
    """A database test's environment: the full schema, empty of data, the
    process's found-schema cache cleared, the secrets and the session proof
    stubbed, and the janitor's session factory pointed at the schema."""
    _run(_reset(pg_build))
    monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_FOUND", False)
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", SECRET)
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", ADMIN_SECRET)
    monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)

    async def _session_ok(*_a, **_k):
        return True
    monkeypatch.setattr(main, "_strict_steam_session_ok", _session_ok)
    return SimpleNamespace(build=pg_build, monkeypatch=monkeypatch)


# ------------------------------------------------------------- the clients

class Gate:
    def __init__(self):
        self.reached = asyncio.Event()
        self.go = asyncio.Event()


class Ctx:
    """One test's clients: an engine per client name (its own connection,
    application_name pct_<name>), one ordered log of every statement any
    client sent, pause points, and a monitor connection."""

    def __init__(self, env):
        self.env = env
        self.engines = {}
        self.log = []
        self.gates = {}
        self.wrapped = set()
        self.monitor = None
        self.fixture_names = {}

    async def session(self, name):
        eng = self.engines.get(name)
        if eng is None:
            eng = create_async_engine(DSN_ASYNC, poolclass=NullPool, connect_args={"server_settings": {
                "search_path": '"%s"' % SCHEMA, "application_name": "pct_" + name}})
            async with eng.connect() as c:
                await c.exec_driver_sql("SELECT 1")

            def _rec(conn, cursor, statement, parameters, context, executemany, _name=name):
                self.log.append((len(self.log), _name, statement))
            event.listen(eng.sync_engine, "before_cursor_execute", _rec)
            self.engines[name] = eng
        return async_sessionmaker(eng, expire_on_commit=False)

    def statements(self, name):
        return [s for _i, n, s in self.log if n == name]

    def first_index(self, name, pattern):
        for i, n, s in self.log:
            if n == name and re.search(pattern, s):
                return i
        return None

    async def close(self):
        for eng in self.engines.values():
            await eng.dispose()
        if self.monitor is not None:
            await self.monitor.close()

    # -- pause points ---------------------------------------------------------
    def gate(self, task, fn_name, phase="post"):
        """Pause the task named `task` the first time it calls main.<fn_name>,
        before ("pre") or after ("post") the call. Returns the Gate: wait on
        .reached, release with .go.set()."""
        g = Gate()
        self.gates[(task, fn_name, phase)] = g
        if fn_name not in self.wrapped:
            self.wrapped.add(fn_name)
            orig = getattr(main, fn_name)
            gates = self.gates

            async def wrapper(*a, **k):
                me = asyncio.current_task().get_name()
                pre = gates.pop((me, fn_name, "pre"), None)
                if pre is not None:
                    pre.reached.set()
                    await pre.go.wait()
                result = await orig(*a, **k)
                post = gates.pop((me, fn_name, "post"), None)
                if post is not None:
                    post.reached.set()
                    await post.go.wait()
                return result
            self.env.monkeypatch.setattr(main, fn_name, wrapper)
        return g

    # -- who waits ------------------------------------------------------------
    async def waiting(self, name):
        if self.monitor is None:
            self.monitor = await _connect("monitor")
        rows = await self.monitor.fetch(
            "SELECT wait_event_type FROM pg_stat_activity WHERE application_name = $1", "pct_" + name)
        return any(r["wait_event_type"] == "Lock" for r in rows)

    async def lock_or_done(self, name, task, timeout=8.0):
        """'lock' once the client waits on a lock, 'done' once its task has
        finished; fails the test if neither happens in `timeout` seconds."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if task.done():
                return "done"
            if await self.waiting(name):
                return "lock"
            await asyncio.sleep(0.02)
        pytest.fail("client %s neither waited on a lock nor finished in %.0fs" % (name, timeout))

    async def reached(self, g, what, timeout=8.0):
        try:
            await asyncio.wait_for(g.reached.wait(), timeout)
        except asyncio.TimeoutError:
            pytest.fail("pause point never reached: %s" % what)


def _task(coro, name):
    return asyncio.create_task(coro, name=name)


async def _call(ctx, name, fn, **kw):
    """One request: its own session, the route function as FastAPI calls it.
    (status, body); an HTTPException is its status and detail, anything else
    a 500 with the exception's first line."""
    maker = await ctx.session(name)
    async with maker() as db:
        try:
            return 200, await fn(db=db, **kw)
        except HTTPException as e:
            return e.status_code, e.detail
        except Exception as e:                           # the route's own 500
            return 500, "%s: %s" % (type(e).__name__, (str(e).splitlines() or [""])[0][:200])


def _err(answer):
    status, body = answer
    return status, (body.get("error") if isinstance(body, dict) else body)


# ------------------------------------------------------------ fixture data

# One fixture connection per scenario and replication role, closed when the
# scenario ends (each scenario runs in its own event loop). Only the
# scenario's own task calls _q, one statement at a time.
_FIXTURE_CONNS = {}


async def _q(sql, *args, replica=False):
    key = (id(asyncio.get_running_loop()), replica)
    conn = _FIXTURE_CONNS.get(key)
    if conn is None or conn.is_closed():
        conn = _FIXTURE_CONNS[key] = await _connect("fixture_q", replica=replica)
    return await conn.fetch(sql, *args)


async def _close_fixture_conns():
    loop = id(asyncio.get_running_loop())
    for key in [k for k in _FIXTURE_CONNS if k[0] == loop]:
        await _FIXTURE_CONNS.pop(key).close()


async def _val(sql, *args):
    rows = await _q(sql, *args)
    return rows[0][0] if rows else None


async def _player(ctx, n, *, series=3, mod_days=30, public=True, name=None):
    """A player: a pool member (mod seen `mod_days` ago; None = never), with
    `series` completed ranked series against the shared opponent."""
    maker = await ctx.session("fixture")
    steam = _steam(n)
    async with maker() as db:
        p = models.Player(steam_id=steam, display_name=name or ("Trader %d" % n))
        db.add(p)
        await db.flush()
        await db.execute(text("""
            UPDATE players SET mod_seen_at = CASE WHEN CAST(:days AS integer) IS NULL THEN NULL
                                                  ELSE now() - make_interval(days => CAST(:days AS integer)) END,
                               pc_collection_public = CAST(:pub AS boolean)
             WHERE id = CAST(:pid AS uuid)"""), {"days": mod_days, "pub": public, "pid": str(p.id)})
        if series:
            opp = ctx.fixture_names.get("opponent")
            if opp is None:
                o = models.Player(steam_id=_steam(199), display_name="Opponent")
                db.add(o)
                await db.flush()
                opp = ctx.fixture_names["opponent"] = o.id
            for _ in range(series):
                db.add(models.RankedSeries(player1_id=p.id, player2_id=opp, status="completed",
                                           completed_at=None))
        await db.commit()
        return SimpleNamespace(n=n, steam=steam, pid=str(p.id))


async def _print(ctx, owner, subject, rarity="legendary"):
    """One print of `subject`'s card, owned by `owner`."""
    return str(await _val("""
        WITH card AS (
            INSERT INTO pc_cards (subject_player_id, edition_id)
            VALUES ($2::uuid, (SELECT id FROM pc_editions WHERE ended_at IS NULL ORDER BY id LIMIT 1))
            ON CONFLICT (subject_player_id, edition_id, variant) DO UPDATE SET variant = EXCLUDED.variant
            RETURNING id)
        INSERT INTO pc_prints (card_id, owner_player_id, snapshot_id, rarity, pool_rank, source)
        SELECT id, $1::uuid, 1, $3, 1, 'pack' FROM card RETURNING id""", owner.pid, subject.pid, rarity))


async def _admin(ctx):
    maker = await ctx.session("fixture")
    async with maker() as db:
        if await db.get(models.AdminUser, _steam(ADMIN_N)) is None:
            db.add(models.AdminUser(steam_id=_steam(ADMIN_N)))
            await db.commit()
    return _steam(ADMIN_N)


async def _ban(ctx, player):
    admin = await _admin(ctx)
    maker = await ctx.session("fixture")
    async with maker() as db:
        # an end (migration 418's CHECK: every ban ends within the maximum)
        from datetime import datetime, timedelta, timezone
        db.add(models.PlayerBan(steam_id=player.steam, reason="test", banned_by_steam_id=admin,
                                expires_at=datetime.now(timezone.utc) + timedelta(days=30)))
        await db.commit()


async def _owner(print_id):
    """The print's owner id as text; None when the print row is gone."""
    v = await _val("SELECT owner_player_id FROM pc_prints WHERE id = $1::uuid", print_id)
    return None if v is None else str(v)


async def _status(trade_id):
    return await _val("SELECT status FROM pc_trades WHERE id = $1::uuid", trade_id)


async def _shards(player):
    return await _val("SELECT pc_shards FROM players WHERE id = $1::uuid", player.pid)


# -------------------------------------------------------------- the routes

async def propose(ctx, name, actor, to, give, get, *, nonce=None, sig=None, digest=None):
    nonce = nonce or _nonce()
    digest = digest or _digest(actor.steam, give, to.steam, get)
    sig = sig or _sign(_pc.canon_trade(actor.steam, nonce, "propose", to.steam, digest))
    return await _call(ctx, name, main.pc_trade_propose, request=REQ, steam_id=actor.steam, sig=sig,
                       nonce=nonce, to=to.steam, give=",".join(give), get=",".join(get), digest=digest)


async def _act(ctx, name, fn, action, actor, trade_id, digest, nonce, sig):
    nonce = nonce or _nonce()
    sig = sig or _sign(_pc.canon_trade(actor.steam, nonce, action, trade_id, digest))
    return await _call(ctx, name, fn, request=REQ, steam_id=actor.steam, sig=sig, nonce=nonce,
                       trade_id=trade_id, digest=digest)


async def accept(ctx, name, actor, trade, *, nonce=None, sig=None):
    return await _act(ctx, name, main.pc_trade_accept, "accept", actor, trade["trade_id"], trade["digest"],
                      nonce, sig)


async def decline(ctx, name, actor, trade, *, nonce=None):
    return await _act(ctx, name, main.pc_trade_decline, "decline", actor, trade["trade_id"], trade["digest"],
                      nonce, None)


async def cancel(ctx, name, actor, trade, *, nonce=None):
    return await _act(ctx, name, main.pc_trade_cancel, "cancel", actor, trade["trade_id"], trade["digest"],
                      nonce, None)


async def read_trades(ctx, name, actor, view="summary"):
    return await _call(ctx, name, main.pc_trades, request=REQ, steam_id=actor.steam,
                       sig=_sign(_pc.canon_read(actor.steam, "trades", view)), view=view)


async def reverse(ctx, name, trade_id, reason="test"):
    admin = await _admin(ctx)
    return await _call(ctx, name, main.admin_pc_trade_reverse, admin_steam_id=admin,
                       sig=_admin_sign(admin, "pc_trade_reverse", trade_id), trade_id=trade_id, reason=reason)


async def admin_list(ctx, name, player):
    admin = await _admin(ctx)
    return await _call(ctx, name, main.admin_pc_trades, steam_id=player.steam, admin_steam_id=admin,
                       sig=_admin_sign(admin, "pc_trade_list", player.steam))


async def setting(ctx, name, actor, key, value):
    rev = await _val("SELECT pc_settings_revision FROM players WHERE id = $1::uuid", actor.pid)
    nonce = _nonce()
    return await _call(ctx, name, main.pc_set_setting, request=REQ, steam_id=actor.steam,
                       sig=_sign(_pc.canon_settings(actor.steam, nonce, int(rev), key, int(value))),
                       nonce=nonce, revision=int(rev), key=key, value=int(value))


async def discard(ctx, name, actor, print_id):
    return await _call(ctx, name, main.pc_discard_print, request=REQ, steam_id=actor.steam,
                       sig=_sign(_pc.canon_discard(actor.steam, print_id)), print_id=print_id)


async def delete_data(ctx, name, actor):
    sig = hmac.new(SECRET.encode(), ("delete:%s" % actor.steam).encode(), hashlib.sha256).hexdigest()
    return await _call(ctx, name, main.delete_player_data, steam_id=actor.steam, request=REQ, sig=sig,
                       _slot=None)


async def me(ctx, name, actor):
    return await _call(ctx, name, main.pc_me, request=REQ, steam_id=actor.steam,
                       sig=_sign(_pc.canon_read(actor.steam, "me", "-")))


async def collection(ctx, name, actor):
    return await _call(ctx, name, main.pc_collection, request=REQ, steam_id=actor.steam,
                       sig=_sign(_pc.canon_read(actor.steam, "collection", "-")), subject=None)


async def health(ctx, name):
    maker = await ctx.session(name)
    async with maker() as db:
        return await main.health_check(db=db)


async def janitor(ctx):
    maker = await ctx.session("janitor")
    ctx.env.monkeypatch.setattr(database, "async_session", maker)
    await main._pc_trade_janitor_step()


def scenario(env, body):
    """Run `body(ctx)` in a fresh event loop with a fresh Ctx."""
    async def _go():
        ctx = Ctx(env)
        try:
            return await body(ctx)
        finally:
            await ctx.close()
            await _close_fixture_conns()
    return _run(_go())


async def _world(ctx, n=2, **kw):
    """`n` traders (players 101..), a card subject (150), and the admin."""
    traders = [await _player(ctx, 101 + i, **kw) for i in range(n)]
    subject = await _player(ctx, 150, series=0)
    await _admin(ctx)
    return traders, subject


async def _trade(ctx, a, b, give, get, name="setup"):
    status, body = await propose(ctx, name, a, b, give, get)
    assert status == 200, body
    return body


async def _executed(ctx, a, b, give, get):
    t = await _trade(ctx, a, b, give, get)
    status, body = await accept(ctx, "setup_accept", b, t)
    assert status == 200, body
    return t


async def _set_state_now(env, state):
    conn = await _connect()
    try:
        await _set_state(conn, state, env.build)
    finally:
        await conn.close()


async def _restore_now(env):
    conn = await _connect()
    try:
        await _restore(conn, env.build)
    finally:
        await conn.close()


def _writes(statements):
    return [s for s in statements if re.match(r"\s*(INSERT|UPDATE|DELETE)\b", s, re.I)]


def _row_locks(statements):
    return [s for s in statements if re.search(r"\bFOR\s+(NO\s+KEY\s+)?UPDATE\b", s, re.I)]


# ======================================================================
# Walk 1 and M25: the traded discard value
# ======================================================================

def test_m25_walk1_a_traded_legendary_discards_for_traded_discard_shards(env):
    """M25 (E 10): a print received by trade discards for
    PC_TRADE["traded_discard_shards"] (0) whatever its rarity; an untraded
    Legendary still pays shards_for("legendary") (the negative control).
    Walk 1: A11 sets the owner and the flag in one statement."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p = await _print(ctx, a, s, "legendary")
        q = await _print(ctx, b, s, "common")
        own = await _print(ctx, b, s, "legendary")
        t = await _executed(ctx, a, b, [p], [q])
        assert await _owner(p) == b.pid and await _owner(q) == a.pid
        assert await _val("SELECT acquired_by_trade FROM pc_prints WHERE id = $1::uuid", p) is True
        assert await _status(t["trade_id"]) == "executed"
        before = await _shards(b)
        traded = await discard(ctx, "discard", b, p)
        untraded = await discard(ctx, "discard2", b, own)
        return traded, untraded, before, await _shards(b)
    traded, untraded, before, after = scenario(env, body)
    assert traded[0] == 200 and traded[1]["shards_gained"] == int(_pc.PC_TRADE["traded_discard_shards"]) == 0, traded
    assert untraded[0] == 200 and untraded[1]["shards_gained"] == _pc.shards_for("legendary"), untraded
    assert after - before == _pc.shards_for("legendary"), (before, after)


# ======================================================================
# Pure checks: no database
# ======================================================================

def test_m14_the_signed_term_is_injective():
    """M14 (E 10), a contract statement with no mutant: every field of the
    signed term but the nonce has a fixed format with no ':', so the fixed
    fields parse from both ends and recover the nonce, and no two valid
    tuples share one canonical string. The nonce's own grammar excludes ':'
    too (defence in depth)."""
    steam, to = _steam(101), _steam(102)
    tid = str(uuid.uuid4())
    digest = hashlib.sha256(b"x").hexdigest()
    for rx, good, colon in ((main._PC_TRADE_NONCE_RE, "abcdefghi", "abcd:efgh"),
                            (main._PC_TRADE_STEAM_RE, steam, steam[:12] + ":" + steam[13:]),
                            (main._PC_TRADE_DIGEST_RE, digest, digest[:63] + ":")):
        assert len(colon) == len(good) and rx.match(good) and not rx.match(colon), (good, colon)
    assert main._pc_trade_uuid(tid) == tid and ":" not in tid
    assert main._pc_trade_uuid(tid.upper()) is None
    seen = {}
    for nonce in ("abcdefgh", "abc-defgh_1", "Z" * 64):
        for action, target in (("propose", to), ("accept", tid), ("decline", tid), ("cancel", tid)):
            canon = _pc.canon_trade(steam, nonce, action, target, digest)
            parts = canon.split(":")
            assert parts[0] == "pctrade" and parts[1] == steam
            assert parts[-3:] == [action, target, digest]
            assert ":".join(parts[2:-3]) == nonce
            assert canon not in seen, (canon, seen.get(canon))
            seen[canon] = (nonce, action, target)


def test_m26_the_marker_is_derived_from_the_literals_the_routes_run():
    """M26 (E 10): the /health word is DERIVED from the accept's claim and
    move literals the routes run (8.3). The derivation refuses a move that
    lost its owner predicate and a claim that lost its status or expiry
    term; the build's flag is the derivation of the literals as they stand,
    and the word reads `broken` exactly when they do not derive. (Its two
    control legs: the check restored with the literal still stripped reads
    `broken`; both restored reads `ready`.)"""
    move, claim = main._PC_TRADE_MOVE_SQL, main._PC_TRADE_CLAIM_SQL
    owner = "owner_player_id = CAST(:from AS uuid) AND "
    assert main._pc_trade_derive(claim, move.replace(owner, "")) is False
    assert main._pc_trade_derive(claim.replace("AND expires_at > clock_timestamp() ", ""), move) is False
    assert main._pc_trade_derive(claim.replace("AND status = 'proposed'", ""), move) is False
    whole = owner in move and "AND status = 'proposed'" in claim and "AND expires_at > clock_timestamp() " in claim
    assert main._PC_TRADE_DERIVED is main._pc_trade_derive(claim, move) is whole
    word = ("ready" if _pc.PC_TRADE["enabled"] else "off") if whole else "broken"
    assert main._pc_trade_word_of("found") == word


def test_every_trade_refusal_has_one_shape():
    """3.13: every trade conflict answers error, permanent, state and
    retry_after; the pure helpers that choose a code return (code,
    permanent)."""
    e = main._pc_trade_refusal("pair_busy")
    assert e.status_code == 409 and set(e.detail) == {"error", "permanent", "state", "retry_after"}
    e = main._pc_trade_refusal("expired", permanent=True, state="expired", retry_after=5)
    assert e.detail == {"error": "expired", "permanent": True, "state": "expired", "retry_after": 5}
    assert main._pc_trade_refusal("trading_off", 503, retry_after=300).status_code == 503


def test_the_void_reason_is_the_dead_word_term_by_term():
    """The janitor's void_reason (_PC_TRADE_VOID_REASON_SQL) is the CASE built
    from the dead word's own terms (_PC_TRADE_DEAD_SQL) and the codes in
    order: the two literals are written out whole for the janitor
    self-test, and this pins them together."""
    dead, void, codes = main._PC_TRADE_DEAD_SQL, main._PC_TRADE_VOID_REASON_SQL, main._PC_TRADE_DEAD_CODES
    head, tail = "(t.status = 'proposed' AND (", "))"
    assert dead.startswith(head) and dead.endswith(tail)
    terms = dead[len(head):-len(tail)].split("\n      OR ")
    assert len(terms) == len(codes) == 7, (len(terms), codes)
    built = "(CASE " + "\n      ".join("WHEN %s THEN '%s'" % (t, c) for t, c in zip(terms, codes)) + " END)"
    assert built == void
    assert set(main._PC_TRADE_REASON_FOR_RECEIVER) <= set(codes)


def test_retention_outlives_every_window_that_reads_a_trade_row():
    """A cooldown or window that reads pc_trades must not outlive the row it
    reads: the decline cooldown reads declined rows (retention_closed_days),
    the reversal window, the re-trade freeze and the reversal cooldown read
    executed and reversed rows (retention_executed_days), and an open
    proposal expires long before either retention could touch it."""
    t = _pc.PC_TRADE
    assert t["retention_closed_days"] * 24 > t["decline_cooldown_hours"]
    assert t["retention_executed_days"] * 24 * 60 > t["reversal_window_minutes"]
    assert t["retention_executed_days"] * 24 > t["reversal_cooldown_hours"]
    assert t["retention_closed_days"] * 24 > t["ttl_hours"]
    assert t["executed_per_pair_day"] <= t["executed_per_day"]
    assert t["traded_discard_shards"] == 0


def test_353_states_its_deploy_order_and_its_permanent_column():
    """8.1: the migration's header names the deploy order (this file first)
    and the permanence of pc_prints.acquired_by_trade; it is one explicit
    transaction (#340) with a bounded lock wait."""
    src = MIGRATION.read_text(encoding="utf-8")
    assert "DEPLOY ORDER: THIS FILE FIRST" in src
    assert "PERMANENT: no later migration may drop or" in src
    stmts = [_bare(s) for s in split_sql(src)]
    assert (stmts[0], stmts[1], stmts[-1]) == ("BEGIN", "SET LOCAL lock_timeout = '5s'", "COMMIT"), stmts[:2]


def _permanence_violations(paths):
    """Every statement in `paths` that would remove the flag column: a drop
    or rename of pc_prints.acquired_by_trade, or a drop of pc_prints; and,
    in a file after 353, a re-creation of pc_prints_immutable without the
    flag's rule."""
    out = []
    for path in paths:
        later = not re.match(r"^\d{3}_", path.name) or int(path.name[:3]) > MIGRATION_NUMBER
        for stmt in split_sql(path.read_text(encoding="utf-8")):
            s = _bare(stmt).lower()
            if (re.search(r"\bdrop\s+column\s+(if\s+exists\s+)?\"?acquired_by_trade\b", s)
                    or re.search(r"\brename\s+column\s+\"?acquired_by_trade\b", s)
                    or re.search(r"\bdrop\s+table\s+(if\s+exists\s+)?[^;]*\bpc_prints\b(?!_)", s)):
                out.append("%s: %s" % (path.name, s[:120]))
            elif (later and path.name != MIGRATION.name
                  and re.search(r"\bfunction\s+(\"?\w+\"?\.)?\"?pc_prints_immutable\"?\s*\(", s)
                  and "acquired_by_trade" not in s):
                out.append("%s: %s" % (path.name, s[:120]))
    return out


def test_m53_no_migration_removes_the_flag_column():
    """M53 (E 10), the column's permanence (F36, 8.1): no file in
    backend/sql -- numbered migrations, rollback and resume scripts alike --
    drops or renames pc_prints.acquired_by_trade, and no file after 353
    re-creates pc_prints_immutable without the flag's rule. The api reads
    the column's absence as 'never installed' and pays the pre-trading
    value on that reading alone, so a drop would re-price every traded
    print. A violation names the file."""
    files = sorted(SQL_DIR.glob("*.sql"))
    assert any(p.name.startswith("rollback_") for p in files)
    assert _permanence_violations(files) == []
    # the scan reads what it claims to: a drop, a rename and a bare trigger
    # re-creation in a later file are each named
    probe = SQL_DIR / "354_probe.sql"
    for body in ("ALTER TABLE pc_prints DROP COLUMN IF EXISTS acquired_by_trade;",
                 "ALTER TABLE pc_prints RENAME COLUMN acquired_by_trade TO x;",
                 _308_print_trigger()[0] + ";"):
        fake = SimpleNamespace(name=probe.name, read_text=lambda encoding=None, b=body: b)
        want = "354_probe.sql: " + _bare(split_sql(body)[0]).lower()[:120]
        assert _permanence_violations([fake]) == [want], body


# ======================================================================
# The accept (3.5): A1-A15 and the lock lattice
# ======================================================================

_LEAKED_SQL = ("SELECT count(*) FROM pc_prints pr JOIN players p ON p.id = pr.owner_player_id "
               "WHERE p.deleted_at IS NOT NULL AND pr.discarded_at IS NULL")


async def _backdate(trade_id, **cols):
    """Move a trade's timestamps into the past, as fixture data: col=interval
    text, each column set to itself minus the interval. The status guard
    forbids any UPDATE that is not a transition, so this runs with
    session_replication_role = replica."""
    sets = ", ".join("%s = %s - interval '%s'" % (c, c, v) for c, v in cols.items())
    await _q("UPDATE pc_trades SET %s WHERE id = $1::uuid" % sets, trade_id, replica=True)


def test_m1_accept_rereads_ownership_under_the_print_locks(env):
    """M1 and M1+M2 (E 10): print p, offered by A in trade X which B accepted
    more than an hour ago (the re-trade freeze lapsed, X's holds gone), is
    also requested from A in C's proposal Y, still open (no janitor pass).
    A accepts Y: A10's ownership re-read answers not_owned and nothing
    moves. Removing A10's ownership terms turns it into A11's
    transfer_conflict; removing A11's owner predicate as well moves p from
    B, who signed nothing, to C."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p, q, r = await _print(ctx, a, s), await _print(ctx, b, s), await _print(ctx, c, s)
        y = await _trade(ctx, c, a, [r], [p], name="c_proposes_y")
        x = await _executed(ctx, a, b, [p], [q])
        await _backdate(x["trade_id"], executed_at="61 minutes", closed_at="61 minutes")
        held = await _val("SELECT count(*) FROM pc_trade_holds WHERE trade_id = $1::uuid", x["trade_id"])
        ans = await accept(ctx, "a_accepts_y", a, y)
        return dict(ans=ans, held=held, p=await _owner(p), r=await _owner(r), y=await _status(y["trade_id"]),
                    b=b.pid, c=c.pid)
    out = scenario(env, body)
    assert out["held"] == 0
    assert (out["p"], out["r"], out["y"]) == (out["b"], out["c"], "proposed"), out
    assert _err(out["ans"]) == (409, "not_owned"), out["ans"]


def test_m3_a_discard_landing_at_a6_leaves_both_sides_whole(env):
    """M3+liveness (E 10), M11's interleaving: the owner discards one print
    of a side while the accept waits at A6 on a second session's hold of the
    trade row. A10's liveness term answers print_gone and nothing commits;
    without it, A11's count check answers transfer_conflict; without both,
    the trade commits with one side short."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p1, p2, q = await _print(ctx, a, s), await _print(ctx, a, s), await _print(ctx, b, s)
        t = await _trade(ctx, a, b, [p1, p2], [q])
        holder = await _connect("holder")
        await holder.execute("BEGIN")
        await holder.execute("SELECT 1 FROM pc_trades WHERE id = $1::uuid FOR NO KEY UPDATE", t["trade_id"])
        acc = _task(accept(ctx, "acc", b, t), "acc")
        how = await ctx.lock_or_done("acc", acc)
        gone = await discard(ctx, "discard", a, p1)
        await holder.execute("COMMIT")
        await holder.close()
        ans = await acc
        return dict(how=how, gone=gone, ans=ans, p2=await _owner(p2), q=await _owner(q),
                    t=await _status(t["trade_id"]), a=a.pid, b=b.pid)
    out = scenario(env, body)
    assert out["how"] == "lock" and out["gone"][0] == 200, out
    assert (out["p2"], out["q"], out["t"]) == (out["a"], out["b"], "proposed"), out
    assert _err(out["ans"]) == (409, "print_gone"), out["ans"]


async def _executed_fixture(owner_pid, other_pid, n):
    """An executed trade of today between two players, as fixture data (the
    status guard admits no row born executed, so replica mode)."""
    await _q("""
        INSERT INTO pc_trades (pair_lo, pair_hi, proposer, a_prints, b_prints, digest, propose_nonce,
                               proposer_generation, counterparty_generation, status, created_at, expires_at,
                               closed_at, executed_at)
        VALUES (LEAST($1::uuid, $2::uuid), GREATEST($1::uuid, $2::uuid), $1::uuid,
                ARRAY[gen_random_uuid()], ARRAY[gen_random_uuid()], repeat('0', 64), $3, 0, 0, 'executed',
                now(), now() + interval '48 hours', now(), now())""", owner_pid, other_pid,
             "fixture%04d" % n, replica=True)


def test_m4_the_players_locks_serialize_the_daily_cap(env):
    """M4 (E 10): a player at executed_today = 4 accepts two proposals at
    once. A8 (L3) makes the second accept wait for the first's commit and
    read 5: cap_executed_day. Without A8 both commit: 6 in a day."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        for i in range(4):
            filler = await _player(ctx, 111 + i, series=0)
            await _executed_fixture(a.pid, filler.pid, i)
        x1, y1 = await _print(ctx, b, s), await _print(ctx, a, s)
        x2, y2 = await _print(ctx, c, s), await _print(ctx, a, s)
        t1 = await _trade(ctx, b, a, [x1], [y1], name="b_proposes")
        t2 = await _trade(ctx, c, a, [x2], [y2], name="c_proposes")
        g1 = ctx.gate("acc1", "_pc_trade_accept_recheck", "post")
        acc1 = _task(accept(ctx, "acc1", a, t1), "acc1")
        await ctx.reached(g1, "the first accept past A10")
        acc2 = _task(accept(ctx, "acc2", a, t2), "acc2")
        how = await ctx.lock_or_done("acc2", acc2)
        g1.go.set()
        r1, r2 = await acc1, await acc2
        today = await _val("""SELECT count(*) FROM pc_trades WHERE status IN ('executed', 'reversed')
                               AND (pair_lo = $1::uuid OR pair_hi = $1::uuid)
                               AND (executed_at AT TIME ZONE 'UTC')::date = (now() AT TIME ZONE 'UTC')::date""",
                           a.pid)
        return dict(how=how, r1=r1, r2=r2, today=today)
    out = scenario(env, body)
    assert out["r1"][0] == 200, out
    assert _err(out["r2"]) == (409, "cap_executed_day"), out
    assert (out["how"], out["today"]) == ("lock", 5), out


def test_m5_a_forged_accept_writes_nothing(env):
    """M5 (E 10): an accept with a signature the mod secret did not make
    answers 403 Invalid signature before any write or row lock (the
    request's recorded statements carry neither), and the trade is
    untouched."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        ans = await accept(ctx, "forged", b, t, sig="0" * 64)
        stmts = ctx.statements("forged")
        return ans, _writes(stmts), _row_locks(stmts), await _status(t["trade_id"])
    ans, writes, locks, status = scenario(env, body)
    assert ans == (403, "Invalid signature"), ans
    assert (writes, locks, status) == ([], [], "proposed")


def test_m6_a_replayed_accept_takes_no_row_lock(env):
    """M6 (E 10): the acceptor's replay of an executed accept -- under its
    own nonce or any other -- answers 200 replayed from A4's plain read with
    no row lock and no write."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        nonce = _nonce()
        first = await accept(ctx, "acc", b, t, nonce=nonce)
        again = await accept(ctx, "replay", b, t, nonce=nonce)
        other = await accept(ctx, "replay_other", b, t)
        stmts = ctx.statements("replay") + ctx.statements("replay_other")
        return first, again, other, _row_locks(stmts), _writes(stmts)
    first, again, other, locks, writes = scenario(env, body)
    assert first[0] == 200 and first[1]["replayed"] is False, first
    for ans in (again, other):
        assert ans[0] == 200 and ans[1]["replayed"] is True and ans[1]["state"] == "executed", ans
    assert (locks, writes) == ([], []), (locks, writes)


def test_m7_the_accept_rereads_the_proposers_switch(env):
    """M7 (E 10): the proposer turns trading off after proposing; the accept
    answers counterparty_closed (the switch and the consent generation,
    either alone suffices) and nothing moves."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        t = await _trade(ctx, a, b, [p], [q])
        off = await setting(ctx, "off", a, "trades_open", 0)
        ans = await accept(ctx, "acc", b, t)
        return off, ans, await _owner(p) == a.pid, await _owner(q) == b.pid
    off, ans, p_home, q_home = scenario(env, body)
    assert off[0] == 200 and off[1]["trades_open"] is False, off
    assert _err(ans) == (409, "counterparty_closed"), ans
    assert p_home and q_home


def test_m8_the_accept_rereads_the_proposers_ban(env):
    """M8 (E 10): the proposer is banned after proposing; the accept answers
    counterparty_unavailable and nothing moves."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        t = await _trade(ctx, a, b, [p], [q])
        await _ban(ctx, a)
        ans = await accept(ctx, "acc", b, t)
        return ans, await _owner(p) == a.pid, await _owner(q) == b.pid
    ans, p_home, q_home = scenario(env, body)
    assert _err(ans) == (409, "counterparty_unavailable"), ans
    assert p_home and q_home


def test_m9_a_deletion_during_an_accept_leaves_no_print_in_a_deleted_binder(env):
    """M9 (E 10, the M9 walk): X proposed giving q for Y's p (p's card does
    not show X). Y's accept pauses after A9, holding both prints; X's data
    deletion starts and waits; the accept resumes and commits. The deletion
    then removes p with X's other prints: no live print is owned by a
    deleted player. Two guards, either sufficient: A5's try-lock of X's
    identity key (the deletion waits at its exclusive key), and the
    deletion's trade statements before its print purge (the trade delete
    waits on the accept's L2)."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        t = await _trade(ctx, x, y, [q], [p])
        g = ctx.gate("acc", "_pc_trade_lock_prints", "post")
        acc = _task(accept(ctx, "acc", y, t), "acc")
        await ctx.reached(g, "the accept after A9")
        dele = _task(delete_data(ctx, "del", x), "del")
        how = await ctx.lock_or_done("del", dele)
        g.go.set()
        acc_ans, del_ans = await acc, await dele
        return dict(how=how, acc=acc_ans, dele=del_ans, leaked=await _val(_LEAKED_SQL),
                    p=await _val("SELECT count(*) FROM pc_prints WHERE id = $1::uuid", p),
                    trades=await _val("SELECT count(*) FROM pc_trades WHERE pair_lo = $1::uuid OR pair_hi = $1::uuid",
                                      x.pid))
    out = scenario(env, body)
    assert out["how"] == "lock", out
    assert out["acc"][0] == 200 and out["dele"][0] == 200, out
    assert (out["leaked"], out["p"], out["trades"]) == (0, 0, 0), out


def test_m9_a_deletion_holding_the_key_first_makes_the_accept_busy(env):
    """M9's other order (E 10): a deletion that holds X's identity key first
    makes Y's accept answer 409 busy at A5 with nothing written; the
    deletion then completes and removes the trade."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        t = await _trade(ctx, x, y, [q], [p])
        g = ctx.gate("del", "_pc_lease_drain", "post")
        dele = _task(delete_data(ctx, "del", x), "del")
        await ctx.reached(g, "the deletion holding X's key")
        acc_ans = await accept(ctx, "acc", y, t)
        g.go.set()
        del_ans = await dele
        return dict(acc=acc_ans, dele=del_ans, leaked=await _val(_LEAKED_SQL), p=await _owner(p),
                    y=y.pid, writes=_writes(ctx.statements("acc")))
    out = scenario(env, body)
    assert _err(out["acc"]) == (409, "busy") and out["writes"] == [], out
    assert out["dele"][0] == 200 and out["leaked"] == 0 and out["p"] == out["y"], out


def test_m10_a_cancel_committing_while_the_accept_waits_at_l2(env):
    """M10 (E 10): the accept passes A4 and waits at A6 on the trade row,
    which the proposer's cancel holds; the cancel commits; the claim's
    status = 'proposed' finds no row and the fresh read answers 409
    cancelled. Nothing moves."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        t = await _trade(ctx, a, b, [p], [q])
        ga = ctx.gate("acc", "_pc_trade_try_identities", "post")
        acc = _task(accept(ctx, "acc", b, t), "acc")
        await ctx.reached(ga, "the accept past A5")
        gc = ctx.gate("can", "_pc_trade_lock_players", "post")
        can = _task(cancel(ctx, "can", a, t), "can")
        await ctx.reached(gc, "the cancel holding L2 and L3")
        ga.go.set()
        how = await ctx.lock_or_done("acc", acc)
        gc.go.set()
        can_ans, acc_ans = await can, await acc
        return dict(how=how, can=can_ans, acc=acc_ans, t=await _status(t["trade_id"]),
                    home=(await _owner(p) == a.pid and await _owner(q) == b.pid))
    out = scenario(env, body)
    assert (out["t"], out["home"]) == ("cancelled", True), out
    assert out["how"] == "lock" and out["can"][0] == 200, out
    assert _err(out["acc"]) == (409, "cancelled"), out["acc"]


def test_m11_the_claim_rereads_the_expiry(env):
    """M11 (E 10): the accept passes A4 a moment before expires_at and waits
    at A6 while a second session holds the trade row past it; the claim's
    expires_at > clock_timestamp() finds no row and the fresh read answers
    409 expired, before any janitor pass."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        t = await _trade(ctx, a, b, [p], [q])
        await _q("""UPDATE pc_trades SET created_at = clock_timestamp() - interval '1 hour',
                                         expires_at = clock_timestamp() + interval '1500 milliseconds'
                     WHERE id = $1::uuid""", t["trade_id"], replica=True)
        holder = await _connect("holder")
        await holder.execute("BEGIN")
        await holder.execute("SELECT 1 FROM pc_trades WHERE id = $1::uuid FOR NO KEY UPDATE", t["trade_id"])
        acc = _task(accept(ctx, "acc", b, t), "acc")
        how = await ctx.lock_or_done("acc", acc)
        while not await _val("SELECT clock_timestamp() > expires_at + interval '300 milliseconds' "
                             "FROM pc_trades WHERE id = $1::uuid", t["trade_id"]):
            await asyncio.sleep(0.05)
        await holder.execute("COMMIT")
        await holder.close()
        ans = await acc
        return dict(how=how, ans=ans, t=await _status(t["trade_id"]),
                    home=(await _owner(p) == a.pid and await _owner(q) == b.pid))
    out = scenario(env, body)
    assert out["how"] == "lock", ("the accept must pass A4 before the expiry and wait at A6", out)
    assert _err(out["ans"]) == (409, "expired"), out["ans"]
    assert (out["t"], out["home"]) == ("proposed", True), out


def test_m30_the_consent_generation_ends_every_earlier_proposal(env):
    """M30 (E 10, F4): the proposer turns trading off and on again before
    any janitor pass; the old proposal's accept answers counterparty_closed
    (the generation moved), and the janitor voids it -- trading_closed as
    stored (the proposer's side), counterparty_closed as the receiver reads
    it."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        t = await _trade(ctx, a, b, [p], [q])
        off = await setting(ctx, "off", a, "trades_open", 0)
        on = await setting(ctx, "on", a, "trades_open", 1)
        ans = await accept(ctx, "acc", b, t)
        await janitor(ctx)
        row = (await _q("SELECT status, void_reason FROM pc_trades WHERE id = $1::uuid", t["trade_id"]))[0]
        seen = await read_trades(ctx, "b_reads", b, "full")
        gen = await _val("SELECT pc_trades_generation FROM players WHERE id = $1::uuid", a.pid)
        return dict(off=off, on=on, ans=ans, row=dict(row), seen=seen, gen=gen,
                    home=(await _owner(p) == a.pid and await _owner(q) == b.pid))
    out = scenario(env, body)
    assert out["off"][0] == out["on"][0] == 200 and out["on"][1]["trades_open"] is True and out["gen"] == 1, out
    assert _err(out["ans"]) == (409, "counterparty_closed"), out["ans"]
    assert out["row"] == {"status": "void", "void_reason": "trading_closed"} and out["home"], out
    recent = out["seen"][1]["recent"]
    assert [(r["state"], r["reason"], r["role"]) for r in recent] == [("void", "counterparty_closed", "received")]


# ======================================================================
# Propose (3.4), decline and cancel (3.6), the janitor (3.8)
# ======================================================================

def test_m12_one_open_proposal_per_pair(env):
    """M12 (E 10): a second proposal for a pair with one open, in either
    direction, answers 409 pair_busy (P11's term; the pair index behind
    it), and one proposed row exists."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        again = await propose(ctx, "again", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        back = await propose(ctx, "back", b, a, [await _print(ctx, b, s)], [await _print(ctx, a, s)])
        rows = await _val("SELECT count(*) FROM pc_trades WHERE status = 'proposed'")
        return again, back, rows
    again, back, rows = scenario(env, body)
    assert _err(again) == (409, "pair_busy") and _err(back) == (409, "pair_busy"), (again, back)
    assert rows == 1


def test_m13_a_print_is_offered_in_one_open_trade(env):
    """M13 (E 10): a print already offered in an open trade cannot be
    offered in a second one (P11's term; the hold's primary key behind it):
    409 print_offered_elsewhere, and the print has one hold."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p = await _print(ctx, a, s)
        await _trade(ctx, a, b, [p], [await _print(ctx, b, s)])
        second = await propose(ctx, "second", a, c, [p], [await _print(ctx, c, s)])
        holds = await _val("SELECT count(*) FROM pc_trade_holds WHERE print_id = $1::uuid", p)
        return second, holds
    second, holds = scenario(env, body)
    assert _err(second) == (409, "print_offered_elsewhere"), second
    assert holds == 1


def test_m15_the_retrade_freeze_keeps_a_reversal_possible(env):
    """M15 (E 10): B cannot re-trade a print received within the reversal
    window (409 recently_traded), so the reversal of A to B still finds
    every print where the trade put it and succeeds."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p, q, r = await _print(ctx, a, s), await _print(ctx, b, s), await _print(ctx, c, s)
        x = await _executed(ctx, a, b, [p], [q])
        again = await propose(ctx, "retrade", b, c, [p], [r])
        taken = None
        if again[0] == 200:
            taken = await accept(ctx, "retrade_accept", c, again[1])
        rev = await reverse(ctx, "reverse", x["trade_id"])
        return dict(again=again, taken=taken, rev=rev, p=await _owner(p), a=a.pid)
    out = scenario(env, body)
    assert _err(out["again"]) == (409, "recently_traded") and out["again"][1]["retry_after"] > 0, out
    assert out["taken"] is None and out["rev"][0] == 200 and out["p"] == out["a"], out


def test_m16_the_reversal_window_closes_after_an_hour(env):
    """M16 (E 10): a reversal 61 minutes after the trade executed answers
    409 window_closed and nothing moves."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        x = await _executed(ctx, a, b, [p], [q])
        await _backdate(x["trade_id"], executed_at="61 minutes", closed_at="61 minutes")
        rev = await reverse(ctx, "reverse", x["trade_id"])
        return rev, await _status(x["trade_id"]), await _owner(p) == b.pid
    rev, status, moved = scenario(env, body)
    assert _err(rev) == (409, "window_closed"), rev
    assert (status, moved) == ("executed", True)


def test_m17_a_reversal_writes_exactly_one_audit_row(env):
    """M17 (E 10): a reversal commits with exactly one pc_trade_reverse
    AdminAction row; a refused second reversal writes none. The admin list
    shows the trade reversed."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        x = await _executed(ctx, a, b, [p], [q])
        rev = await reverse(ctx, "reverse", x["trade_id"])
        again = await reverse(ctx, "reverse_again", x["trade_id"])
        audit = await _q("SELECT action, target_steam_id, details FROM admin_actions "
                         "WHERE action = 'pc_trade_reverse'")
        listed = await admin_list(ctx, "list", a)
        return dict(rev=rev, again=again, audit=[dict(r) for r in audit], listed=listed, tid=x["trade_id"],
                    home=(await _owner(p) == a.pid and await _owner(q) == b.pid))
    out = scenario(env, body)
    assert out["rev"][0] == 200 and out["rev"][1]["status"] == "reversed", out
    assert _err(out["again"]) == (409, "reversed"), out["again"]
    assert [(r["action"], r["target_steam_id"]) for r in out["audit"]] == [("pc_trade_reverse", out["tid"])]
    assert out["home"]
    assert [(t["trade_id"], t["state"]) for t in out["listed"][1]["trades"]] == [(out["tid"], "reversed")]


async def _mark(print_id):
    return await _val("SELECT acquired_by_trade FROM pc_prints WHERE id = $1::uuid", print_id)


def test_a_reversed_trades_print_is_not_traded(env):
    """REVERSALS 10: the reversal takes back the marks its own trade put on,
    so a print that came back pays its shard value again."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s, "legendary"), await _print(ctx, b, s, "rare")
        x = await _executed(ctx, a, b, [p], [q])
        during = await _mark(p), await _mark(q)
        rev = await reverse(ctx, "reverse", x["trade_id"])
        after = await _mark(p), await _mark(q)
        return during, rev, after, await discard(ctx, "disc", a, p), sorted((p, q))
    during, rev, after, paid, both = scenario(env, body)
    assert during == (True, True) and rev[0] == 200, rev
    assert after == (False, False) and rev[1]["unmarked"] == both, (after, rev)
    assert paid[0] == 200 and paid[1]["shards_gained"] == 600, paid


def test_the_mark_of_an_earlier_standing_trade_stays(env):
    """REVERSALS 10: a gives p to b (that trade stands), b gives p to c for r
    and that second trade is reversed. p goes back to b still traded and pays
    nothing; r, marked by the second trade first, is clean again."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p, q, r = await _print(ctx, a, s), await _print(ctx, b, s), await _print(ctx, c, s, "rare")
        first = await _executed(ctx, a, b, [p], [q])
        await _backdate(first["trade_id"], executed_at="61 minutes", closed_at="61 minutes")
        second = await _executed(ctx, b, c, [p], [r])
        rev = await reverse(ctx, "reverse", second["trade_id"])
        return dict(rev=rev, marks=(await _mark(p), await _mark(r)), r=r, home=(await _owner(p) == b.pid,
                    await _owner(r) == c.pid), paid=await discard(ctx, "disc", b, p))
    out = scenario(env, body)
    assert out["rev"][0] == 200 and out["home"] == (True, True), out
    assert out["marks"] == (True, False) and out["rev"][1]["unmarked"] == [out["r"]], out
    assert out["paid"][0] == 200 and out["paid"][1]["shards_gained"] == 0, out


def test_a_trade_from_before_the_list_clears_nothing_and_says_so(env, capsys):
    """REVERSALS 10: executed before 494, so which marks were its own is not
    known: the prints go back, the marks stay, one line says so."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        x = await _executed(ctx, a, b, [p], [q])
        await _q("UPDATE pc_trades SET marked_prints = NULL WHERE id = $1::uuid", x["trade_id"], replica=True)
        rev = await reverse(ctx, "reverse", x["trade_id"])
        return rev, (await _mark(p), await _mark(q)), await _owner(p) == a.pid, x["trade_id"]
    rev, marks, home, tid = scenario(env, body)
    assert rev[0] == 200 and home and marks == (True, True) and rev[1]["unmarked"] == [], (rev, marks)
    said = [ln for ln in capsys.readouterr().out.splitlines() if tid in ln and "no traded mark is cleared" in ln]
    assert len(said) == 1, said


def test_the_trigger_clears_a_mark_in_the_reversal_only(env):
    """REVERSALS 10, 494's rule itself: by hand no mark is cleared, not beside
    an owner change, not while the trade stands and not after its reversal."""
    clear = ("UPDATE pc_prints SET owner_player_id = $2::uuid, acquired_by_trade = false"
             " WHERE id = $1::uuid")

    async def refused(*args):
        try:
            await _q(*args)
        except asyncpg.PostgresError as e:
            return str(e)
        return None

    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        first = await _executed(ctx, a, b, [p], [q])
        standing = await refused(clear, p, a.pid)
        alone = await refused("UPDATE pc_prints SET acquired_by_trade = false WHERE id = $1::uuid", p)
        rev = await reverse(ctx, "reverse", first["trade_id"])
        assert rev[0] == 200, rev
        await _q("UPDATE pc_trades SET reversed_at = reversed_at - interval '1 minute' WHERE id = $1::uuid",
                 first["trade_id"], replica=True)
        await _q("UPDATE pc_prints SET owner_player_id = $2::uuid, acquired_by_trade = true WHERE id = $1::uuid",
                 p, b.pid)
        later = await refused(clear, p, a.pid)
        return standing, alone, later, await _mark(p)
    standing, alone, later, mark = scenario(env, body)
    for said in (standing, alone, later):
        assert said is not None and "acquired_by_trade follows a trade's move" in said, (standing, alone, later)
    assert mark is True


def test_m18_a_reversal_after_a_discard_moves_nothing(env):
    """M18 (E 10): the recipient discarded one received print; the reversal
    answers 409 moved_on and the transaction rolls back whole -- no
    partial reversal."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p1, p2, q = await _print(ctx, a, s), await _print(ctx, a, s), await _print(ctx, b, s)
        x = await _executed(ctx, a, b, [p1, p2], [q])
        gone = await discard(ctx, "discard", b, p1)
        rev = await reverse(ctx, "reverse", x["trade_id"])
        return dict(gone=gone, rev=rev, p2=await _owner(p2), q=await _owner(q), x=await _status(x["trade_id"]),
                    a=a.pid, b=b.pid)
    out = scenario(env, body)
    assert out["gone"][0] == 200, out
    assert _err(out["rev"]) == (409, "moved_on"), out["rev"]
    assert (out["p2"], out["q"], out["x"]) == (out["b"], out["a"], "executed"), out


def test_m19a_a_private_binder_is_no_oracle(env):
    """M19 (a) (E 10, F43): with the counterparty's binder private, a
    proposal naming a print they hold and one naming a print they do not
    hold both answer 403 private (P6; P11's binder term behind it), and no
    trade row exists."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        await _q("UPDATE players SET pc_collection_public = false WHERE id = $1::uuid", b.pid)
        mine = await _print(ctx, a, s)
        held = await propose(ctx, "held", a, b, [mine], [await _print(ctx, b, s)])
        other = await propose(ctx, "other", a, b, [mine], [await _print(ctx, c, s)])
        return held, other, await _val("SELECT count(*) FROM pc_trades")
    held, other, rows = scenario(env, body)
    assert _err(held) == (403, "private") and _err(other) == (403, "private"), (held, other)
    assert rows == 0


def test_m19b_no_print_read_precedes_the_private_refusal(env):
    """M19 (b) (E 10, F43): P6 runs before P7, so the 403 private for a
    private binder follows no statement that reads a print (the schema
    probe names pc_prints only as text)."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        await _q("UPDATE players SET pc_collection_public = false WHERE id = $1::uuid", b.pid)
        ans = await propose(ctx, "held", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        reads = [st for st in ctx.statements("held") if re.search(r"\b(FROM|JOIN)\s+pc_prints\b", st)]
        return ans, reads
    ans, reads = scenario(env, body)
    assert _err(ans) == (403, "private"), ans
    assert reads == [], reads


def test_m20_the_trading_switch_moves_only_trades_open(env):
    """M20 (E 10), the server's reading: the settings key trades_open is its
    own third value -- toggling it leaves announce and collection_public
    as they were; every write of off bumps the consent generation, a write
    of on does not."""
    async def body(ctx):
        (a,), _s = await _world(ctx, 1)
        before = await me(ctx, "before", a)
        off = await setting(ctx, "off", a, "trades_open", 0)
        gen_off = await _val("SELECT pc_trades_generation FROM players WHERE id = $1::uuid", a.pid)
        on = await setting(ctx, "on", a, "trades_open", 1)
        gen_on = await _val("SELECT pc_trades_generation FROM players WHERE id = $1::uuid", a.pid)
        after = await me(ctx, "after", a)
        return before, off, on, gen_off, gen_on, after
    before, off, on, gen_off, gen_on, after = scenario(env, body)
    assert before[0] == 200 and before[1]["settings"]["trades_open"] is True, before
    keep = {k: before[1]["settings"][k] for k in ("collection_public", "announce")}
    assert off[0] == 200 and off[1]["trades_open"] is False and {k: off[1][k] for k in keep} == keep, off
    assert on[0] == 200 and on[1]["trades_open"] is True and {k: on[1][k] for k in keep} == keep, on
    assert (gen_off, gen_on) == (1, 1)
    assert after[0] == 200 and after[1]["settings"]["trades_open"] is True, after
    assert {k: after[1]["settings"][k] for k in keep} == keep, after


def test_m21_every_exit_from_proposed_releases_the_holds(env):
    """M21 (E 10): a decline releases the offered print at once (the next
    proposal offering it succeeds), and an executed trade leaves no hold."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p = await _print(ctx, a, s)
        t = await _trade(ctx, a, b, [p], [await _print(ctx, b, s)])
        dec = await decline(ctx, "decline", b, t)
        again = await propose(ctx, "again", a, c, [p], [await _print(ctx, c, s)])
        acc = await accept(ctx, "accept", c, again[1]) if again[0] == 200 else None
        return dec, again, acc, await _val("SELECT count(*) FROM pc_trade_holds")
    dec, again, acc, holds = scenario(env, body)
    assert dec[0] == 200 and dec[1]["state"] == "declined", dec
    assert again[0] == 200, again
    assert acc[0] == 200 and holds == 0, (acc, holds)


def test_m22_an_executing_trade_cannot_commit(env):
    """M22 (E 10): a transaction that claims a trade (A7) and commits without
    A12 raises at commit (the deferred constraint trigger), and the trade
    stays proposed."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        maker = await ctx.session("raw")
        async with maker() as db:
            claimed = (await db.execute(text(main._PC_TRADE_CLAIM_SQL), {
                "actor": b.pid, "nonce": "rawclaim01", "t": t["trade_id"], "digest": t["digest"]})).all()
            try:
                await db.commit()
                outcome = "committed"
            except Exception as e:
                outcome = "%s: %s" % (type(e).__name__, str(e))
        return len(claimed), outcome, await _status(t["trade_id"])
    claimed, outcome, status = scenario(env, body)
    assert claimed == 1
    assert "still executing at commit" in outcome, outcome
    assert status == "proposed"


def test_m23_a_data_deletion_removes_every_trade_naming_the_player(env):
    """M23 (E 10), 3.9: a data deletion removes every pc_trades row naming
    the player (their holds cascade) and every spent-nonce tombstone of
    theirs; a trade between two other players survives."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        await _executed(ctx, a, c, [await _print(ctx, a, s)], [await _print(ctx, c, s)])
        await _trade(ctx, b, c, [await _print(ctx, b, s)], [await _print(ctx, c, s)])
        gone = await delete_data(ctx, "del", a)
        left = await _val("SELECT count(*) FROM pc_trades WHERE pair_lo = $1::uuid OR pair_hi = $1::uuid", a.pid)
        nonces = await _val("SELECT count(*) FROM pc_trade_spent_nonces WHERE proposer = $1::uuid", a.pid)
        others = await _val("SELECT count(*) FROM pc_trades")
        holds = await _val("SELECT count(*) FROM pc_trade_holds h JOIN pc_trades t ON t.id = h.trade_id")
        return gone, left, nonces, others, holds, await _val("SELECT count(*) FROM pc_trade_holds")
    gone, left, nonces, others, holds, all_holds = scenario(env, body)
    assert gone[0] == 200, gone
    assert (left, nonces, others) == (0, 0, 1)
    assert holds == all_holds == 1


def test_m24_the_janitor_expires_a_lapsed_proposal(env):
    """M24 (E 10), 3.8 step 1: a proposal past expires_at reads expired
    after a janitor pass, and its holds are gone."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        await _backdate(t["trade_id"], created_at="3 days", expires_at="3 days")
        await janitor(ctx)
        row = (await _q("SELECT status, closed_at IS NOT NULL AS closed FROM pc_trades WHERE id = $1::uuid",
                        t["trade_id"]))[0]
        return dict(row), await _val("SELECT count(*) FROM pc_trade_holds")
    row, holds = scenario(env, body)
    assert row == {"status": "expired", "closed": True} and holds == 0, (row, holds)


def test_the_janitor_voids_a_dead_proposal_with_its_reason(env):
    """3.8 step 2: a proposal whose offered print was discarded is dead; the
    janitor voids it with void_reason print_gone, and a read shows it."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p = await _print(ctx, a, s)
        t = await _trade(ctx, a, b, [p], [await _print(ctx, b, s)])
        gone = await discard(ctx, "discard", a, p)
        await janitor(ctx)
        row = (await _q("SELECT status, void_reason FROM pc_trades WHERE id = $1::uuid", t["trade_id"]))[0]
        return gone, dict(row)
    gone, row = scenario(env, body)
    assert gone[0] == 200 and row == {"status": "void", "void_reason": "print_gone"}, (gone, row)


def test_m27_decline_and_cancel_work_while_trading_is_switched_off(env):
    """M27 (E 10), 3.13: the kill switch stops propose and accept (503
    trading_off) and nothing else: a decline and a cancel succeed while it
    is off, and the read reports enabled false."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        t1 = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        t2 = await _trade(ctx, a, c, [await _print(ctx, a, s)], [await _print(ctx, c, s)])
        ctx.env.monkeypatch.setitem(_pc.PC_TRADE, "enabled", False)
        dec = await decline(ctx, "decline", b, t1)
        can = await cancel(ctx, "cancel", a, t2)
        prop = await propose(ctx, "propose", b, c, [await _print(ctx, b, s)], [await _print(ctx, c, s)])
        seen = await read_trades(ctx, "read", a, "summary")
        return dec, can, prop, seen
    dec, can, prop, seen = scenario(env, body)
    assert dec[0] == 200 and dec[1]["state"] == "declined", dec
    assert can[0] == 200 and can[1]["state"] == "cancelled", can
    assert _err(prop) == (503, "trading_off"), prop
    assert seen[0] == 200 and seen[1]["enabled"] is False, seen


def test_m29_the_spent_nonce_outlives_retention(env):
    """M29 (E 10, F2): a declined proposal's row is purged by retention;
    the identical signed propose, resubmitted, answers 409
    already_processed and creates nothing. The same holds for an executed
    trade whose prints came back through a reversal and whose row retention
    then purged."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        terms = dict(nonce=_nonce())
        terms["digest"] = _digest(a.steam, [p], b.steam, [q])
        terms["sig"] = _sign(_pc.canon_trade(a.steam, terms["nonce"], "propose", b.steam, terms["digest"]))
        first = await propose(ctx, "first", a, b, [p], [q], **terms)
        await decline(ctx, "decline", b, first[1])
        await _backdate(first[1]["trade_id"], closed_at="31 days")
        await janitor(ctx)
        purged = await _val("SELECT count(*) FROM pc_trades")
        again = await propose(ctx, "again", a, b, [p], [q], **terms)
        after_one = (await _val("SELECT count(*) FROM pc_trades"), await _val("SELECT count(*) FROM pc_trade_holds"))
        leg_one = dict(first=first, purged=purged, again=again, after_one=after_one)
        if _err(again) != (409, "already_processed"):
            # the resubmission was let through: judged here, before the
            # executed leg, whose own propose its open row would refuse
            return leg_one
        # the executed leg: execute, reverse, age past retention, resubmit
        terms2 = dict(nonce=_nonce())
        terms2["digest"] = terms["digest"]
        terms2["sig"] = _sign(_pc.canon_trade(a.steam, terms2["nonce"], "propose", b.steam, terms2["digest"]))
        second = await propose(ctx, "second", a, b, [p], [q], **terms2)
        await accept(ctx, "accept", b, second[1])
        rev = await reverse(ctx, "reverse", second[1]["trade_id"])
        await _backdate(second[1]["trade_id"], executed_at="181 days", closed_at="181 days",
                        reversed_at="181 days")
        await janitor(ctx)
        purged2 = await _val("SELECT count(*) FROM pc_trades")
        again2 = await propose(ctx, "again2", a, b, [p], [q], **terms2)
        after_two = (await _val("SELECT count(*) FROM pc_trades"), await _val("SELECT count(*) FROM pc_trade_holds"))
        return dict(leg_one, rev=rev, purged2=purged2, again2=again2, after_two=after_two)
    out = scenario(env, body)
    assert out["first"][0] == 200 and out["purged"] == 0, out
    assert _err(out["again"]) == (409, "already_processed") and out["after_one"] == (0, 0), out
    assert out["rev"][0] == 200 and out["purged2"] == 0, out
    assert _err(out["again2"]) == (409, "already_processed") and out["after_two"] == (0, 0), out


def test_m31_the_reversal_window_reads_the_wall_clock(env):
    """M31 (E 10, F5): a trade executed 59 min 58 s ago; a second session
    holds its row; the reversal passes step 2 inside the hour and waits at
    L2; the holder lets go once the hour has passed (well inside the
    reversal's 3 s lock_timeout), and the claim -- clock_timestamp(), not
    the transaction's start -- answers 409 window_closed."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        x = await _executed(ctx, a, b, [p], [q])
        await _admin(ctx)
        await _q("""UPDATE pc_trades SET executed_at = clock_timestamp() - interval '59 minutes 58 seconds',
                                         closed_at = clock_timestamp() - interval '59 minutes 58 seconds'
                     WHERE id = $1::uuid""", x["trade_id"], replica=True)
        holder = await _connect("holder")
        await holder.execute("BEGIN")
        await holder.execute("SELECT 1 FROM pc_trades WHERE id = $1::uuid FOR NO KEY UPDATE", x["trade_id"])
        rev = _task(reverse(ctx, "rev", x["trade_id"]), "rev")
        how = await ctx.lock_or_done("rev", rev)
        while not await _val("SELECT clock_timestamp() > executed_at + interval '60 minutes 300 milliseconds' "
                             "FROM pc_trades WHERE id = $1::uuid", x["trade_id"]):
            await asyncio.sleep(0.05)
        await holder.execute("COMMIT")
        await holder.close()
        ans = await rev
        claimed = any("SET status = 'reversed'" in st for st in ctx.statements("rev"))
        return dict(how=how, ans=ans, claimed=claimed, x=await _status(x["trade_id"]),
                    moved=(await _owner(p) == b.pid))
    out = scenario(env, body)
    assert out["how"] == "lock" and out["claimed"], ("the reversal must pass step 2 and wait at L2", out)
    assert _err(out["ans"]) == (409, "window_closed"), out["ans"]
    assert (out["x"], out["moved"]) == ("executed", True), out


def test_m32_the_timeouts_come_before_the_first_lock(env):
    """M32 (E 10, F6): a second session holds the proposer's identity key
    exclusively (as a deletion or a ban would) for up to ten seconds; the
    propose's lock_timeout, set before its first lock, stops it at three
    seconds with 409 busy and nothing written."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        holder = await _connect("holder")
        await holder.execute("BEGIN")
        await holder.execute("SELECT pg_advisory_xact_lock(hashtext($1::text))", a.steam)
        t0 = time.monotonic()
        prop = _task(propose(ctx, "prop", a, b, [p], [q]), "prop")
        await asyncio.wait({prop}, timeout=10.0)
        waited = time.monotonic() - t0
        await holder.execute("COMMIT")
        await holder.close()
        ans = await prop
        return ans, waited, await _val("SELECT count(*) FROM pc_trades")
    ans, waited, rows = scenario(env, body)
    assert _err(ans) == (409, "busy") and waited < 5.0, (ans, waited)
    assert rows == 0


def _cooldown(answer):
    status, code = _err(answer)
    return status == 409 and str(code).startswith("cooldown_")


def test_m54_propose_first_the_decline_waits_at_l3(env):
    """M54 (E 10, F41), propose first: A's second proposal to B pauses
    between P11's decline-cooldown term and its pair term; B's decline of
    the first waits at D3's L3 until the proposal answers 409 pair_busy.
    A fresh decline and a new proposal inside the cooldown never coexist."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t1 = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        g = ctx.gate("prop2", "_pc_trade_pair_open", "pre")
        prop = _task(propose(ctx, "prop2", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)]), "prop2")
        await ctx.reached(g, "the second proposal before its pair term")
        dec = _task(decline(ctx, "dec", b, t1), "dec")
        how = await ctx.lock_or_done("dec", dec)
        g.go.set()
        p_ans, d_ans = await prop, await dec
        return how, p_ans, d_ans, await _val("SELECT count(*) FROM pc_trades WHERE status = 'proposed'")
    how, p_ans, d_ans, open_rows = scenario(env, body)
    assert how == "lock", how
    assert _err(p_ans) == (409, "pair_busy"), p_ans
    assert d_ans[0] == 200 and open_rows == 0, (d_ans, open_rows)


def test_m54_decline_first_the_proposal_waits_at_p8(env):
    """M54, decline first: B's decline holds L3; A's second proposal waits
    at P8 and, once the decline commits, answers the cooldown refusal."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t1 = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        g = ctx.gate("dec", "_pc_trade_lock_players", "post")
        dec = _task(decline(ctx, "dec", b, t1), "dec")
        await ctx.reached(g, "the decline holding L3")
        prop = _task(propose(ctx, "prop2", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)]), "prop2")
        how = await ctx.lock_or_done("prop2", prop)
        g.go.set()
        d_ans, p_ans = await dec, await prop
        return how, d_ans, p_ans
    how, d_ans, p_ans = scenario(env, body)
    assert how == "lock" and d_ans[0] == 200, (how, d_ans)
    assert _cooldown(p_ans) and _err(p_ans)[1] == "cooldown_declined", p_ans


def test_m54_a_decline_older_than_the_cooldown_lets_the_proposal_commit(env):
    """M54's negative control: the first proposal was declined more than 24
    hours ago; the new proposal commits."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t1 = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        await decline(ctx, "dec", b, t1)
        await _backdate(t1["trade_id"], closed_at="25 hours")
        return await propose(ctx, "prop2", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
    ans = scenario(env, body)
    assert ans[0] == 200 and ans[1]["state"] == "proposed", ans


def test_m55_reversal_first_the_proposal_waits_and_meets_the_cooldown(env):
    """M55 (E 10, F49), reversal first: the pair's trade T executed ten
    minutes ago; the reversal pauses after its claim, which it makes under
    L3 and L4 (step 3); a same-pair proposal naming prints T did not move
    waits at P8 and, once the reversal commits, answers the cooldown
    refusal with nothing written."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        x = await _executed(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        await _backdate(x["trade_id"], executed_at="10 minutes", closed_at="10 minutes")
        g = ctx.gate("rev", "_pc_trade_reverse_claim", "post")
        rev = _task(reverse(ctx, "rev", x["trade_id"]), "rev")
        await ctx.reached(g, "the reversal after its claim")
        prop = _task(propose(ctx, "prop", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)]), "prop")
        how = await ctx.lock_or_done("prop", prop)
        g.go.set()
        r_ans, p_ans = await rev, await prop
        return how, r_ans, p_ans, await _val("SELECT count(*) FROM pc_trades")
    how, r_ans, p_ans, rows = scenario(env, body)
    assert how == "lock" and r_ans[0] == 200, (how, r_ans)
    assert _cooldown(p_ans) and _err(p_ans)[1] == "cooldown_reversal", p_ans
    assert rows == 1


def test_m55_proposal_first_the_reversal_stamps_after_it(env):
    """M55, proposal first (the pass-through twin): the reversal starts, the
    proposal takes L3 first and commits while the reversal waits at step 3;
    the reversal then claims. The proposal's P11 read precedes the claim in
    the recorded order, and reversed_at (clock_timestamp() at the claim,
    under L3) is later than the proposal's created_at."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        x = await _executed(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        await _backdate(x["trade_id"], executed_at="10 minutes", closed_at="10 minutes")
        gr = ctx.gate("rev", "_pc_trade_reverse_lock", "pre")
        rev = _task(reverse(ctx, "rev", x["trade_id"]), "rev")
        await ctx.reached(gr, "the reversal before step 3")
        gp = ctx.gate("prop", "_pc_trade_lock_players", "post")
        prop = _task(propose(ctx, "prop", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)]), "prop")
        await ctx.reached(gp, "the proposal holding L3")
        gr.go.set()
        how = await ctx.lock_or_done("rev", rev)
        gp.go.set()
        p_ans, r_ans = await prop, await rev
        stamps = (await _q("""SELECT (SELECT reversed_at FROM pc_trades WHERE id = $1::uuid) AS reversed_at,
                                     (SELECT created_at FROM pc_trades WHERE id = $2::uuid) AS created_at""",
                           x["trade_id"], p_ans[1]["trade_id"] if p_ans[0] == 200 else x["trade_id"]))[0]
        p11 = ctx.first_index("prop", r"status = 'reversed'")
        claim = ctx.first_index("rev", r"SET status = 'reversed'")
        return dict(how=how, p=p_ans, r=r_ans, stamps=dict(stamps), p11=p11, claim=claim)
    out = scenario(env, body)
    assert out["how"] == "lock" and out["p"][0] == 200 and out["r"][0] == 200, out
    assert out["p11"] is not None and out["claim"] is not None and out["p11"] < out["claim"], out
    assert out["stamps"]["reversed_at"] > out["stamps"]["created_at"], out["stamps"]


def test_m55_a_reversal_older_than_the_cooldown_lets_the_proposal_commit(env):
    """M55's negative control: the pair's reversal is more than 72 hours
    old; a new proposal commits."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        x = await _executed(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        await reverse(ctx, "rev", x["trade_id"])
        await _backdate(x["trade_id"], executed_at="73 hours", closed_at="73 hours", reversed_at="73 hours")
        return await propose(ctx, "prop", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
    ans = scenario(env, body)
    assert ans[0] == 200 and ans[1]["state"] == "proposed", ans


# ======================================================================
# Reads (3.7), the own binder (6.1), the trader word (2.7)
# ======================================================================

def test_the_reads_never_write_and_show_each_side(env):
    """3.7: summary and full answer each side's open proposals, the full view
    each trade from its viewer's side with its faces and bounds; a proposal
    past its expiry reads `expired` in recent before any janitor pass, and
    the row itself is still proposed -- reads never write, lock, expire or
    void anything."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        t = await _trade(ctx, a, b, [p], [q])
        lapsed = await _trade(ctx, a, c, [await _print(ctx, a, s)], [await _print(ctx, c, s)])
        await _backdate(lapsed["trade_id"], created_at="3 days", expires_at="3 days")
        sa, fa = await read_trades(ctx, "a_sum", a, "summary"), await read_trades(ctx, "a_full", a, "full")
        fb = await read_trades(ctx, "b_full", b, "full")
        stmts = [st for n in ("a_sum", "a_full", "b_full") for st in ctx.statements(n)]
        return dict(sa=sa, fa=fa, fb=fb, writes=_writes(stmts), locks=_row_locks(stmts), t=t["trade_id"],
                    lapsed=lapsed["trade_id"], still=await _status(lapsed["trade_id"]), p=p, q=q)
    out = scenario(env, body)
    sa, fa, fb = out["sa"][1], out["fa"][1], out["fb"][1]
    assert out["sa"][0] == out["fa"][0] == out["fb"][0] == 200
    assert (sa["sent_open"], sa["received_open"]) == ([out["t"]], []), sa
    assert [o["trade_id"] for o in fa["offers"]] == [out["t"]]
    mine = fa["offers"][0]
    assert (mine["role"], mine["possible"], [g["print_id"] for g in mine["give"]]) == ("sent", True, [out["p"]])
    theirs = fb["offers"][0]
    assert (theirs["role"], [g["print_id"] for g in theirs["give"]]) == ("received", [out["q"]])
    assert [(r["trade_id"], r["state"]) for r in fa["recent"]] == [(out["lapsed"], "expired")]
    assert fa["bounds"]["traded_discard_shards"] == 0 and fa["bounds"]["proposals_today"] == 1
    assert (out["writes"], out["locks"], out["still"]) == ([], [], "proposed")


def test_the_own_binder_marks_prints_received_by_trade(env):
    """6.1 (B4c): the own binder carries `traded` on every print, true for a
    print ever received by trade; another player's binder never carries
    it."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p, q = await _print(ctx, a, s), await _print(ctx, b, s)
        kept = await _print(ctx, b, s)
        await _executed(ctx, a, b, [p], [q])
        own = await collection(ctx, "own", b)
        other = await _call(ctx, "other", main.pc_collection, request=REQ, steam_id=a.steam,
                            sig=_sign(_pc.canon_read(a.steam, "collection", b.steam)), subject=b.steam)
        return own, other, p, kept
    own, other, p, kept = scenario(env, body)
    assert own[0] == 200 and {x["print_id"]: x["traded"] for x in own[1]["prints"]} == {p: True, kept: False}
    assert other[0] == 200 and all("traded" not in x for x in other[1]["prints"]), other


def test_the_trader_word_and_its_terms_agree(env):
    """2.7: the party read's trader word (_PC_TRADER_OK_SQL, the gate) is the
    conjunction of the terms the refusal reads one by one (live, not banned,
    switch on, an individual SteamID64, the mod seen, old enough, the
    history floor), on a fixture set that fails each term alone."""
    async def body(ctx):
        (ok,), s = await _world(ctx, 1)
        cases = {"ok": ok}
        cases["no_mod"] = await _player(ctx, 121, mod_days=None)
        cases["new_mod"] = await _player(ctx, 122, mod_days=1)
        cases["no_history"] = await _player(ctx, 123, series=2)
        cases["banned"] = await _player(ctx, 124)
        await _ban(ctx, cases["banned"])
        cases["switch_off"] = await _player(ctx, 125)
        await _q("UPDATE players SET pc_trades_open = false WHERE id = $1::uuid", cases["switch_off"].pid)
        cases["deleted"] = await _player(ctx, 126)
        await _q("UPDATE players SET deleted_at = now() WHERE id = $1::uuid", cases["deleted"].pid)
        odd = await _player(ctx, 127)
        await _q("UPDATE players SET steam_id = '90071992547409927' WHERE id = $1::uuid", odd.pid)
        cases["not_individual"] = odd
        maker = await ctx.session("party")
        async with maker() as db:
            rows = await main._pc_trade_parties(db, [p.pid for p in cases.values()])
        out = {}
        for name, p in cases.items():
            r = rows[p.pid]
            terms = (r["live"], r["not_banned"], r["switch_on"], main._sid64.is_individual_id(r["steam_id"]),
                     r["has_mod"], r["old_enough"], r["has_history"])
            out[name] = (bool(r["trader_ok"]), all(terms),
                         main._pc_trade_party_refusal(r, own=True))
        return out
    out = scenario(env, body)
    for name, (word, terms, refusal) in out.items():
        assert word == terms, (name, word, terms)
        assert (refusal is None) == (name == "ok"), (name, refusal)
    assert out["switch_off"][2] == ("trading_closed", True)
    assert out["banned"][2] == ("not_eligible", True) and out["deleted"][2] == ("not_eligible", True)
    assert out["no_mod"][2] == ("not_eligible", False) and out["not_individual"][2] == ("not_eligible", True)


# ======================================================================
# The schema census (3.9, 8.1): every route on a database 353 has not
# reached, and the words partial and unknown
# ======================================================================

# A probe that raises inside its savepoint: the word `unknown` (F29).
_FAILING_PROBE = "SELECT CAST('probe' AS integer) AS trades"


def _names_trading(statement):
    """A statement other than the schema probe naming a trading object."""
    return statement != main._PC_TRADE_SCHEMA_PROBE_SQL and any(
        re.search(r"\b%s\b" % n, statement) for n in TRADING_NAMES)


async def _missing(ctx, env):
    """The database 353 has not reached, and an api that has cached nothing."""
    await _set_state_now(env, "missing")
    env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_FOUND", False)


def _random_trade():
    return {"trade_id": str(uuid.uuid4()), "digest": "0" * 64}


_CENSUS = {
    "M34_propose": lambda ctx, a, b: propose(ctx, "census", a, b, [str(uuid.uuid4())], [str(uuid.uuid4())]),
    "M35_accept": lambda ctx, a, b: accept(ctx, "census", b, _random_trade()),
    "M36_decline": lambda ctx, a, b: decline(ctx, "census", b, _random_trade()),
    "M37_cancel": lambda ctx, a, b: cancel(ctx, "census", a, _random_trade()),
    "M38_reads_summary": lambda ctx, a, b: read_trades(ctx, "census", a, "summary"),
    "M38_reads_full": lambda ctx, a, b: read_trades(ctx, "census", a, "full"),
    "M39_admin_reverse": lambda ctx, a, b: reverse(ctx, "census", str(uuid.uuid4())),
    "M40_admin_list": lambda ctx, a, b: admin_list(ctx, "census", a),
}


@pytest.mark.parametrize("route", sorted(_CENSUS))
def test_m34_to_m40_every_trade_route_refuses_before_naming_the_schema(env, route):
    """M34-M40 (E 10), census 1-7: on a database 353 has not reached, every
    trade route -- propose, accept, decline, cancel, both read views, the
    admin reversal and the admin list -- answers 503 trading_unavailable,
    and no statement it sent but the schema probe names a trading object."""
    async def body(ctx):
        await _missing(ctx, env)
        try:
            (a, b), _s = await _world(ctx)
            ans = await _CENSUS[route](ctx, a, b)
            stmts = ctx.statements("census")
            return ans, [st for st in stmts if _names_trading(st)], stmts.count(main._PC_TRADE_SCHEMA_PROBE_SQL)
        finally:
            await _restore_now(env)
    ans, named, probes = scenario(env, body)
    assert _err(ans) == (503, "trading_unavailable"), ans
    assert named == [] and probes >= 1, named


def test_m41a_a_settings_write_without_the_trading_schema(env):
    """M41 (a) (E 10), census 8: on a database 353 has not reached, a
    collection_public write commits and answers 200 without trades_open."""
    async def body(ctx):
        await _missing(ctx, env)
        try:
            (a,), _s = await _world(ctx, 1)
            ans = await setting(ctx, "pub", a, "collection_public", 0)
            return ans, await _val("SELECT pc_collection_public FROM players WHERE id = $1::uuid", a.pid)
        finally:
            await _restore_now(env)
    ans, written = scenario(env, body)
    assert ans[0] == 200 and "trades_open" not in ans[1] and ans[1]["collection_public"] is False, ans
    assert written is False


def test_m41b_a_trading_switch_write_without_the_schema_writes_nothing(env):
    """M41 (b) (E 10), census 8: on a database 353 has not reached, a
    trades_open write answers 503 trading_unavailable before any write."""
    async def body(ctx):
        await _missing(ctx, env)
        try:
            (a,), _s = await _world(ctx, 1)
            before = await _val("SELECT pc_settings_revision FROM players WHERE id = $1::uuid", a.pid)
            ans = await setting(ctx, "tro", a, "trades_open", 0)
            after = await _val("SELECT pc_settings_revision FROM players WHERE id = $1::uuid", a.pid)
            return ans, before, after, _writes(ctx.statements("tro"))
        finally:
            await _restore_now(env)
    ans, before, after, writes = scenario(env, body)
    assert _err(ans) == (503, "trading_unavailable"), ans
    assert (after, writes) == (before, []), writes


def test_m42_pc_me_without_the_trading_schema(env):
    """M42 (E 10), census 9: on a database 353 has not reached, /pc/me
    answers 200 without trades_open."""
    async def body(ctx):
        await _missing(ctx, env)
        try:
            (a,), _s = await _world(ctx, 1)
            return await me(ctx, "me", a)
        finally:
            await _restore_now(env)
    ans = scenario(env, body)
    assert ans[0] == 200 and "trades_open" not in ans[1]["settings"], ans
    assert set(ans[1]["settings"]) == {"collection_public", "announce", "revision"}, ans[1]["settings"]


def test_m43_the_own_binder_without_the_trading_schema(env):
    """M43 (E 10), census 10: on a database 353 has not reached, the own
    binder answers 200 without `traded`."""
    async def body(ctx):
        await _missing(ctx, env)
        try:
            (a,), s = await _world(ctx, 1)
            p = await _print(ctx, a, s)
            return await collection(ctx, "own", a), p
        finally:
            await _restore_now(env)
    ans, p = scenario(env, body)
    assert ans[0] == 200 and [x["print_id"] for x in ans[1]["prints"]] == [p], ans
    assert all("traded" not in x for x in ans[1]["prints"])


def test_m44_a_discard_without_the_trading_schema_pays_todays_value(env):
    """M44 (E 10), census 11, and M48's last clause: on a database 353 has
    not reached -- a completed probe that finds the schema missing -- an
    unflagged Legendary discards for shards_for("legendary"), the legacy
    value's one case."""
    async def body(ctx):
        await _missing(ctx, env)
        try:
            (a,), s = await _world(ctx, 1)
            p = await _print(ctx, a, s)
            return await discard(ctx, "disc", a, p)
        finally:
            await _restore_now(env)
    ans = scenario(env, body)
    assert ans[0] == 200 and ans[1]["shards_gained"] == _pc.shards_for("legendary"), ans


def test_m45_a_deletion_without_the_trading_schema_completes(env):
    """M45 (E 10), census 12: on a database 353 has not reached, a data
    deletion completes as it did before trading."""
    async def body(ctx):
        await _missing(ctx, env)
        try:
            (a,), s = await _world(ctx, 1)
            await _print(ctx, a, s)
            ans = await delete_data(ctx, "del", a)
            return ans, await _val("SELECT deleted_at IS NOT NULL FROM players WHERE id = $1::uuid", a.pid), \
                await _val("SELECT count(*) FROM pc_prints WHERE owner_player_id = $1::uuid", a.pid)
        finally:
            await _restore_now(env)
    ans, deleted, prints = scenario(env, body)
    assert ans[0] == 200 and (deleted, prints) == (True, 0), (ans, deleted, prints)


def test_m46_health_without_the_trading_schema(env):
    """M46 (E 10), census 13: on a database 353 has not reached, /health's
    connected arm answers every marker and pc_trading: schema_missing.

    The sweep word is read twice -- once inside /health, once below -- and it
    is a function of the clock: a heartbeat stamp reads `running` and then
    `stale` once _PC_STEAM_STALE_S has passed. Its inputs are pinned to the
    never-run state (no stamp, no fault, a breaker never paused), whose word
    no clock reading can change, so both reads answer the same word however
    long the process has been running."""
    mp = env.monkeypatch
    mp.setattr(main, "IS_REPLICA", False)
    mp.delenv("PC_STEAM_SWEEP", raising=False)
    for key, value in (("clean_at", None), ("started_at", None), ("error", None)):
        mp.setitem(main._PC_STEAM_SWEEP_STATE, key, value)
    if main._pcs is not None:
        mp.setattr(main, "_pc_steam_breaker", main._pcs.Breaker())
    sweep = "paused:renderer" if main._pcs is None else "starting"

    async def body(ctx):
        await _missing(ctx, env)
        try:
            return await health(ctx, "health")
        finally:
            await _restore_now(env)
    h = scenario(env, body)
    assert (h.status, h.database, h.pc_trading) == ("ok", "connected", "schema_missing"), h
    assert (h.pc_renderer_fp, h.pc_raqm, h.pc_steam_sweep, h.pc_steam_render) == (
        main._pc_renderer_fp(), main._pc_raqm(), main._pc_steam_sweep_word(), main._pc_steam_render_word())
    assert h.pc_steam_sweep == sweep, h


class _Down:
    """A session whose database is unreachable: every statement raises, and
    each attempt is counted."""

    def __init__(self):
        self.calls = 0

    async def execute(self, *_a, **_k):
        self.calls += 1
        raise ConnectionError("database unreachable")


def test_b14_the_marker_in_both_health_arms(env):
    """B14 (8.3): pc_trading in both arms. The degraded arm reads the cache
    alone -- `unknown` before any probe, never probing (its one statement is
    the failed SELECT 1) -- and the found word once the connected arm has
    probed; the connected arm probes: `ready`; `off` with the switch off,
    in both arms; `broken` when the literals do not derive, in both arms;
    `unknown` when the probe raises; `partial` on walk 4's database, which
    it never caches."""
    async def body(ctx):
        out = {}
        down = _Down()
        out["degraded_cold"] = ((await main.health_check(db=down)).pc_trading, down.calls)
        h = await health(ctx, "h1")
        out["connected"] = (h.database, h.pc_trading, main._PC_TRADE_SCHEMA_FOUND)
        out["degraded_warm"] = (await main.health_check(db=_Down())).pc_trading
        env.monkeypatch.setitem(_pc.PC_TRADE, "enabled", False)
        out["off"] = ((await health(ctx, "h2")).pc_trading, (await main.health_check(db=_Down())).pc_trading)
        env.monkeypatch.setitem(_pc.PC_TRADE, "enabled", True)
        env.monkeypatch.setattr(main, "_PC_TRADE_DERIVED", False)
        out["broken"] = ((await health(ctx, "h3")).pc_trading, (await main.health_check(db=_Down())).pc_trading)
        env.monkeypatch.setattr(main, "_PC_TRADE_DERIVED", True)
        probe = main._PC_TRADE_SCHEMA_PROBE_SQL
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_FOUND", False)
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_PROBE_SQL", _FAILING_PROBE)
        out["probe_error"] = ((await health(ctx, "h4")).pc_trading, main._PC_TRADE_SCHEMA_FOUND)
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_PROBE_SQL", probe)
        await _set_state_now(env, "walk4")
        try:
            h = await health(ctx, "h5")
            out["partial"] = (h.pc_trading, main._PC_TRADE_SCHEMA_FOUND,
                              (await main.health_check(db=_Down())).pc_trading)
        finally:
            await _restore_now(env)
        return out
    out = scenario(env, body)
    assert out["degraded_cold"] == ("unknown", 1), out
    assert out["connected"] == ("connected", "ready", True), out
    assert out["degraded_warm"] == "ready", out
    assert out["off"] == ("off", "off") and out["broken"] == ("broken", "broken"), out
    assert out["probe_error"] == ("unknown", False), out
    assert out["partial"] == ("partial", False, "unknown"), out
    assert main.HealthResponse.model_fields["pc_trading"].default is None


def test_m47_the_flag_outlives_retention(env):
    """M47 (E 10, F1): B received two Legendaries by trade. Discarded on day
    5 one pays 0; on day 200 -- after retention deleted the executed row --
    the other pays 0 too: the value reads the print's flag, never the
    trade row."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p1, p2 = await _print(ctx, a, s), await _print(ctx, a, s)
        x = await _executed(ctx, a, b, [p1, p2], [await _print(ctx, b, s, "common")])
        await _backdate(x["trade_id"], executed_at="5 days", closed_at="5 days")
        day5 = await discard(ctx, "day5", b, p1)
        await _backdate(x["trade_id"], executed_at="195 days", closed_at="195 days")
        await janitor(ctx)
        row = await _val("SELECT count(*) FROM pc_trades WHERE id = $1::uuid", x["trade_id"])
        day200 = await discard(ctx, "day200", b, p2)
        return day5, row, day200
    day5, row, day200 = scenario(env, body)
    assert day5[0] == 200 and day5[1]["shards_gained"] == 0, day5
    assert row == 0
    assert day200[0] == 200 and day200[1]["shards_gained"] == 0, day200


def test_m48_a_probe_error_pays_nothing_until_a_probe_completes(env):
    """M48 (E 10, F29), and M48+M52's control: a flagged Legendary; the api
    restarted (nothing cached) and its schema probe forced to raise. The
    discard answers 503 trading_unavailable and credits nothing; once a
    probe completes, the same discard pays 0 (`ready`, the flag true)."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p = await _print(ctx, a, s)
        await _executed(ctx, a, b, [p], [await _print(ctx, b, s, "common")])
        probe = main._PC_TRADE_SCHEMA_PROBE_SQL
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_FOUND", False)
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_PROBE_SQL", _FAILING_PROBE)
        before = await _shards(b)
        refused = await discard(ctx, "refused", b, p)
        mid = (await _shards(b), await _val("SELECT discarded_at IS NULL FROM pc_prints WHERE id = $1::uuid", p))
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_PROBE_SQL", probe)
        paid = await discard(ctx, "paid", b, p)
        return before, refused, mid, paid, await _shards(b)
    before, refused, mid, paid, after = scenario(env, body)
    assert _err(refused) == (503, "trading_unavailable"), refused
    assert mid == (before, True), (before, mid)
    assert paid[0] == 200 and paid[1]["shards_gained"] == 0 and after == before, (paid, before, after)


def test_m49_a_probe_error_refuses_the_deletion(env):
    """M49 (E 10, F29): the schema present, a proposal A made, the probe
    forced to raise: A's data deletion answers 503 and deletes nothing (A
    live, the trade and its tombstone in place); the retry after a probe
    completes leaves no row naming A."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        probe = main._PC_TRADE_SCHEMA_PROBE_SQL
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_FOUND", False)
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_PROBE_SQL", _FAILING_PROBE)
        refused = await delete_data(ctx, "refused", a)
        kept = (await _val("SELECT deleted_at IS NULL FROM players WHERE id = $1::uuid", a.pid),
                await _status(t["trade_id"]),
                await _val("SELECT count(*) FROM pc_trade_spent_nonces WHERE proposer = $1::uuid", a.pid))
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_PROBE_SQL", probe)
        done = await delete_data(ctx, "done", a)
        left = (await _val("SELECT count(*) FROM pc_trades WHERE pair_lo = $1::uuid OR pair_hi = $1::uuid", a.pid),
                await _val("SELECT count(*) FROM pc_trade_spent_nonces WHERE proposer = $1::uuid", a.pid))
        return refused, kept, done, left
    refused, kept, done, left = scenario(env, body)
    assert _err(refused) == (503, "trading_unavailable") and kept == (True, "proposed", 1), (refused, kept)
    assert done[0] == 200 and left == (0, 0), (done, left)


def test_m50_the_probe_error_stays_inside_its_savepoint(env):
    """M50 (E 10, F29, F3): a collection_public write with the probe forced
    to raise answers 200 without trades_open and the value is written: the
    probe's error never reaches the write's transaction (#235)."""
    async def body(ctx):
        (a,), _s = await _world(ctx, 1)
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_FOUND", False)
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_PROBE_SQL", _FAILING_PROBE)
        ans = await setting(ctx, "pub", a, "collection_public", 0)
        return ans, await _val("SELECT pc_collection_public FROM players WHERE id = $1::uuid", a.pid)
    ans, written = scenario(env, body)
    assert ans[0] == 200 and "trades_open" not in ans[1] and ans[1]["collection_public"] is False, ans
    assert written is False


def test_m51_a_partial_schema_refuses_the_discard_and_the_deletion(env):
    """M51 (E 10, F36), and M51+M52's control: walk 4's database (the pair
    index gone), the api restarted. A flagged Legendary's discard and the
    data deletion of a player with an open proposal both answer 503 and
    write nothing; with the schema restored the discard pays 0 and the
    deletion leaves no row naming the player."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p = await _print(ctx, a, s)
        await _executed(ctx, a, b, [p], [await _print(ctx, b, s, "common")])
        t = await _trade(ctx, c, b, [await _print(ctx, c, s)], [await _print(ctx, b, s)])
        before = await _shards(b)
        await _set_state_now(env, "walk4")
        try:
            env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_FOUND", False)
            disc = await discard(ctx, "disc", b, p)
            dele = await delete_data(ctx, "dele", c)
            mid = (await _shards(b), await _val("SELECT discarded_at IS NULL FROM pc_prints WHERE id = $1::uuid", p),
                   await _val("SELECT deleted_at IS NULL FROM players WHERE id = $1::uuid", c.pid),
                   await _status(t["trade_id"]),
                   await _val("SELECT count(*) FROM pc_trade_spent_nonces WHERE proposer = $1::uuid", c.pid))
        finally:
            await _restore_now(env)
        paid = await discard(ctx, "paid", b, p)
        done = await delete_data(ctx, "done", c)
        left = await _val("SELECT count(*) FROM pc_trades WHERE pair_lo = $1::uuid OR pair_hi = $1::uuid", c.pid)
        return before, disc, dele, mid, paid, done, left
    before, disc, dele, mid, paid, done, left = scenario(env, body)
    assert _err(disc) == (503, "trading_unavailable") and _err(dele) == (503, "trading_unavailable"), (disc, dele)
    assert mid == (before, True, True, "proposed", 1), mid
    assert paid[0] == 200 and paid[1]["shards_gained"] == 0, paid
    assert done[0] == 200 and left == 0, (done, left)


def test_f36_walk5_the_flag_column_alone_refuses_the_discard(env):
    """F36, walk 5 (3.9; M53's control): the six removable objects gone and
    the flag column kept, the api restarted: the probe reads `partial` and a
    flagged Legendary's discard answers 503, nothing credited; with the
    schema restored it pays 0."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        p = await _print(ctx, a, s)
        await _executed(ctx, a, b, [p], [await _print(ctx, b, s, "common")])
        before = await _shards(b)
        await _set_state_now(env, "walk5")
        try:
            env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_FOUND", False)
            maker = await ctx.session("probe")
            async with maker() as db:
                word = await main._pc_trade_schema(db)
            disc = await discard(ctx, "disc", b, p)
            mid = await _shards(b)
        finally:
            await _restore_now(env)
        paid = await discard(ctx, "paid", b, p)
        return word, disc, before, mid, paid
    word, disc, before, mid, paid = scenario(env, body)
    assert word == "partial" and _err(disc) == (503, "trading_unavailable") and mid == before, (word, disc)
    assert paid[0] == 200 and paid[1]["shards_gained"] == 0, paid


def test_m53_later_migrations_keep_the_traded_value(env):
    """M53's database leg (E 10, F36, F46): after walk 1's trade every
    numbered migration above 353 in backend/sql except the HELD_OUT names is
    applied in order, and the flagged Legendary's discard then pays 0 or
    answers 503 -- never
    shards_for("legendary"), which a file removing the flag column with the
    six would make it pay, and never a failure, which a file dropping the
    column alone would cause. With no such file this applies nothing.

    The next test's reset only re-runs 353, which restores 353's own
    objects and nothing else, so any other change those files make that
    the schema fingerprint sees fails that reset. Whenever a file was
    applied, the schema is therefore rebuilt afterwards by the session
    build's own path, whether or not the leg passed, and the rebuild must
    reproduce that build's two fingerprints and its empty-table list.

    The build has already applied these files once (before 353, since
    e0066bd7), so the leg is their second run. Production runs each once, in
    order, and every file's second run on its own end state changes nothing
    (test_migration_reruns); FAQ message 1 is the exception, a chain: each
    later file that revises it requires the text its predecessor wrote (427
    338's, 431 427's), and an earlier file run after a later one refuses by
    design (431's header). So before the files run, the leg puts FAQ message
    1 back where production holds it before the first of them -- the first
    writer's earlier text, the revision less one per writer (_faq_chain) --
    and the chain runs as production runs it. 525 makes the row that switches
    new kept places off and refuses one that is there: the leg takes it out
    first, for production has none before it. The two checks 430 widens are
    a second chain (416 widens the kind check, 430 the kind and the delivery
    check, and 416 run after 430 stops at its ADD CONSTRAINT by design, 430's
    header): the leg puts both back as 297 declared them (_CHECK_CHAIN), so
    416 and 430 each run as production runs them."""
    later = _numbered(above=MIGRATION_NUMBER)
    chain = _faq_chain(later)
    checks = "430_ban_sessions.sql" in {path.name for path in later}

    async def body(ctx):
        (a, b), s = await _world(ctx)
        p = await _print(ctx, a, s)
        await _executed(ctx, a, b, [p], [await _print(ctx, b, s, "common")])
        conn = await _connect("later")
        try:
            if chain:
                back = await conn.execute(
                    "UPDATE pending_channel_posts SET content = $1, revision = revision - $2"
                    " WHERE channel_id = $3 AND sort_order = 1 AND content = $4 AND revision > $2",
                    chain[0][2], len(chain), chain[0][1], chain[-1][3])
                assert back == "UPDATE 1", ("FAQ message 1 is not the last writer's text", back)
            if checks:
                for table, name, now, was in _CHECK_CHAIN:
                    held = await conn.fetchval(
                        "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c JOIN pg_class r ON r.oid = c.conrelid"
                        " WHERE r.relname = $1 AND c.conname = $2 AND r.relnamespace = to_regnamespace(current_schema())",
                        table, name)
                    assert held == now, ("430's check is not the last writer's", table, held)
                    await conn.execute(was)
            if "525_hold_new_rooms_off.sql" in {path.name for path in later}:
                out = await conn.execute("DELETE FROM runtime_settings WHERE key = 'hold_new_rooms'")
                assert out == "DELETE 1", ("the build's 525 left no row, or more than one", out)
            for path in later:
                sql = path.read_text(encoding="utf-8")
                # An index built CONCURRENTLY (489) refuses a transaction, and one execute() of a whole file
                # is one: such a file goes statement by statement, as psql runs it.
                alone = re.search(r"^(CREATE|DROP) INDEX CONCURRENTLY\b", sql, re.M)
                for stmt in split_sql(sql) if alone else [sql]:
                    await conn.execute(stmt)
        finally:
            await conn.close()
        env.monkeypatch.setattr(main, "_PC_TRADE_SCHEMA_FOUND", False)
        return [path.name for path in later], await discard(ctx, "disc", b, p)
    try:
        names, ans = scenario(env, body)
    finally:
        if later:
            again = _run(_build())
            assert [again[k] for k in ("fp_pre", "fp_full", "empty")] == [
                env.build[k] for k in ("fp_pre", "fp_full", "empty")], (
                "the rebuild after the later files is not the session's build", again)
    assert ans[0] in (200, 503), (names, ans)
    if ans[0] == 200:
        assert ans[1]["shards_gained"] == 0, (names, ans)
    else:
        assert _err(ans) == (503, "trading_unavailable"), (names, ans)


# ------------------------------------------------------------------ the LAND

async def _sql_trade(proposer, other, give, get, digest):
    """A proposed trade written straight into the table with the stored
    digest given -- a row the propose route never writes when `digest` is
    not its own sides' (P3 refuses those terms), so at accept only F62's
    recompute can tell it apart. The spent nonce and the proposer's holds
    are written beside it, as P12 and P13 write them."""
    lo, hi = sorted((proposer, other), key=lambda p: uuid.UUID(p.pid))
    a_side, b_side = (give, get) if proposer is lo else (get, give)
    nonce = _nonce()
    tid = str(await _val("""
        INSERT INTO pc_trades (pair_lo, pair_hi, proposer, a_prints, b_prints, digest, propose_nonce,
                               proposer_generation, counterparty_generation, expires_at)
        VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid[], $5::uuid[], $6, $7, 0, 0,
                now() + make_interval(hours => 48))
        RETURNING id""", lo.pid, hi.pid, proposer.pid, sorted(a_side, key=uuid.UUID),
        sorted(b_side, key=uuid.UUID), digest, nonce))
    await _q("INSERT INTO pc_trade_spent_nonces (proposer, propose_nonce, trade_id) "
             "VALUES ($1::uuid, $2, $3::uuid)", proposer.pid, nonce, tid)
    await _q("INSERT INTO pc_trade_holds (print_id, trade_id) SELECT unnest($1::uuid[]), $2::uuid",
             list(give), tid)
    return {"trade_id": tid, "digest": digest}


async def _f62_case(ctx, side, consistent):
    """F62's fixture: the pair ordered by id, the proposer at the `side` end
    (so both arms of the recompute's party order run), the proposer owning
    p1 and p2 and the other party q. The row's sides say p1 for q; its
    stored digest is that of p1 for q (`consistent`) or of p2 for q. The
    other party accepts, signing the STORED digest, so A3 and A7 pass."""
    traders, s = await _world(ctx)
    lo, hi = sorted(traders, key=lambda p: uuid.UUID(p.pid))
    a, b = (lo, hi) if side == "lo" else (hi, lo)
    p1, p2, q = await _print(ctx, a, s), await _print(ctx, a, s), await _print(ctx, b, s)
    t = await _sql_trade(a, b, [p1], [q], _digest(a.steam, [p1] if consistent else [p2], b.steam, [q]))
    ans = await accept(ctx, "acc", b, t)
    held = await _val("SELECT count(*) FROM pc_trade_holds WHERE trade_id = $1::uuid", t["trade_id"])
    return dict(ans=ans, status=await _status(t["trade_id"]), held=held,
                owners=[await _owner(x) for x in (p1, p2, q)], a=a.pid, b=b.pid)


@pytest.mark.parametrize("side", ["lo", "hi"])
def test_f62_accept_recomputes_the_locked_terms_digest(env, side):
    """F62 (LAND): a proposed row whose stored digest is not the digest of
    its own sides is refused at accept although the signed digest equals
    the stored one. A10 recomputes the digest by P3's recipe from the two
    locked party rows' steam ids and the row's sides: signed = stored =
    recomputed, or 409 bad_terms (permanent). The claim rolls back with the
    refusal: the row stays proposed, its hold stays, nothing moves. Without
    the recompute this accept executes and moves p1 and q (the mutation leg
    in trading-server-land-f62.log)."""
    out = scenario(env, lambda ctx: _f62_case(ctx, side, consistent=False))
    assert _err(out["ans"]) == (409, "bad_terms") and out["ans"][1]["permanent"] is True, out
    assert (out["status"], out["held"]) == ("proposed", 1), out
    assert out["owners"] == [out["a"], out["a"], out["b"]], out


@pytest.mark.parametrize("side", ["lo", "hi"])
def test_f62_control_a_consistent_sql_row_executes(env, side):
    """F62's control: the same SQL-written row carrying its own sides'
    digest executes through the same accept, so the recompute agrees with
    every consistent row and the refusal above is the terms, not the
    fixture."""
    out = scenario(env, lambda ctx: _f62_case(ctx, side, consistent=True))
    assert out["ans"][0] == 200, out
    assert (out["status"], out["held"]) == ("executed", 0), out
    assert out["owners"] == [out["b"], out["a"], out["a"]], out


_F63_NAMES = ("pc_trades_open", "pc_trades_generation")


def test_f63_the_player_mapper_carries_both_trade_columns():
    """F63 (LAND; build brief B3): the Player mapper carries both columns 353
    adds to players -- Boolean and Integer, NOT NULL, their defaults 353's
    own (true, 0) held server-side with no Python-side default -- deferred,
    so select(Player) names neither, and Player's eager_defaults is off, so
    an ORM insert never RETURNs them (the note above the class in
    models.py). The database leg below runs both schema states."""
    from sqlalchemy import Boolean, Integer, inspect as sa_inspect, select
    from sqlalchemy.dialects import postgresql
    mapper = sa_inspect(models.Player)
    for name, kind, default in (("pc_trades_open", Boolean, "true"), ("pc_trades_generation", Integer, "0")):
        col = models.Player.__table__.columns[name]
        assert type(col.type) is kind and col.nullable is False, (name, col.type, col.nullable)
        assert col.default is None and str(col.server_default.arg) == default, (name, col.default,
                                                                              col.server_default)
        assert mapper.column_attrs[name].deferred is True, name
    assert mapper.eager_defaults is False
    compiled = str(select(models.Player).compile(dialect=postgresql.dialect()))
    assert "players.steam_id" in compiled and not any(n in compiled for n in _F63_NAMES), compiled


def _f63_orm_uses(sources):
    """Every ORM-shaped use of the two names in (label, source) pairs: an
    attribute (player.pc_trades_open, Player.pc_trades_generation), a
    keyword argument (Player(pc_trades_open=...), .values(...)), or a
    getattr/setattr/hasattr literal. A raw-SQL string naming them is none."""
    import ast
    found = []
    for label, src in sources:
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Attribute) and node.attr in _F63_NAMES:
                found.append("%s:%d attribute %s" % (label, node.lineno, node.attr))
            elif isinstance(node, ast.keyword) and node.arg in _F63_NAMES:
                found.append("%s:%d keyword %s" % (label, node.value.lineno, node.arg))
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                  and node.func.id in ("getattr", "setattr", "hasattr") and len(node.args) >= 2
                  and isinstance(node.args[1], ast.Constant) and node.args[1].value in _F63_NAMES):
                found.append("%s:%d %s %s" % (label, node.lineno, node.func.id, node.args[1].value))
    return found


def test_f63_no_code_reads_or_writes_them_through_the_orm():
    """F63's control: raw SQL stays the only reader and writer of both
    columns (learning #346; the models.py note). No backend module but
    models.py uses either name as an attribute, a keyword argument or a
    getattr/setattr/hasattr literal -- such a use would load a deferred
    column (failing on a database 353 has not reached) or write through
    the ORM. The detector sees each form (the planted source), and one
    such access planted in the api source turns this red (the mutation leg in
    trading-server-land-f63.log)."""
    planted = ("p.pc_trades_open\nPlayer(steam_id='x', pc_trades_generation=1)\n"
               "getattr(p, 'pc_trades_open')\nq = 'SELECT pc_trades_open, pc_trades_generation FROM players'\n")
    assert len(_f63_orm_uses([("planted", planted)])) == 3
    paths = sorted(p for p in BACKEND.rglob("*.py")
                   if "tests" not in p.relative_to(BACKEND).parts and p.name != "models.py")
    assert any(p.name == "main.py" for p in paths) and any(p.name == "player_cards.py" for p in paths), paths
    uses = _f63_orm_uses([(str(p.relative_to(BACKEND)), p.read_text(encoding="utf-8")) for p in paths])
    assert uses == [], uses


def test_f63_an_orm_player_round_trips_on_both_schemas(env):
    """F63's database leg (learning #674: run the ORM's own INSERT on both
    schema states). On the database 353 has not reached, an ORM insert of a
    player, select(Player), Session.get and Session.refresh all succeed and
    not one of their statements names either column; on the full schema the
    same round trip names neither, the ORM-made player reads 353's own
    defaults (true, 0), and an explicit ORM read of the two mapped columns
    answers them."""
    from sqlalchemy import select
    pattern = re.compile(r"\bpc_trades_(?:open|generation)\b")

    async def orm_round(ctx, name, n):
        maker = await ctx.session(name)
        async with maker() as db:
            db.add(models.Player(steam_id=_steam(n), display_name="Mapper %d" % n))
            await db.commit()
        async with maker() as db:
            got = (await db.execute(select(models.Player).where(models.Player.steam_id == _steam(n)))).scalar_one()
            again = await db.get(models.Player, got.id)
            await db.refresh(again)
            return str(got.id), [s for s in ctx.statements(name) if pattern.search(s)]

    async def body(ctx):
        await _missing(ctx, env)
        try:
            _pid, named_missing = await orm_round(ctx, "orm_missing", 120)
        finally:
            await _restore_now(env)
        pid, named_full = await orm_round(ctx, "orm_full", 121)
        row = (await _q("SELECT pc_trades_open, pc_trades_generation FROM players WHERE id = $1::uuid", pid))[0]
        maker = await ctx.session("orm_read")
        async with maker() as db:
            mapped = (await db.execute(select(models.Player.pc_trades_open, models.Player.pc_trades_generation)
                                       .where(models.Player.id == uuid.UUID(pid)))).one()
        return dict(named_missing=named_missing, named_full=named_full, row=tuple(row), mapped=tuple(mapped))
    out = scenario(env, body)
    assert out["named_missing"] == [] and out["named_full"] == [], out
    assert out["row"] == (True, 0) and out["mapped"] == (True, 0), out


async def _f67_derived(ctx, name, a, b, c, frozen_print):
    """What R15's fourth clause names, read through the lane's own helpers:
    the re-trade freeze on a print, B's open received count (a capacity
    count), B's executed trades of today (the per-day cap's count) and A's
    decline cooldown toward C."""
    maker = await ctx.session(name)
    async with maker() as db:
        return dict(
            freeze=await main._pc_trade_freeze_left(db, [frozen_print]),
            b_received=int((await main._pc_trade_open_counts(db, c.pid, b.pid))["open_received"]),
            b_today=int((await main._pc_trade_executed_counts(db, b.pid, c.pid))["lo_today"]),
            a_cooldown=await main._pc_trade_decline_cooldown_left(db, a.pid, c.pid))


def test_f67_a_deletion_meets_the_r15_ruling_clause_by_clause(env):
    """F67 (LAND; R15 decided by default 2026-09-26): A's data deletion
    against the ruling, clause by clause. A (deleted), B (A's counterparty),
    C (a third trader), S an ordinary card's subject; B also holds a print of
    A's OWN card. T0: A proposed pa4 to C, C declined (A's decline cooldown
    toward C). T3: executed, A's pa3 for B's pb2 (pa3 frozen, one executed
    trade today for each). T1: open, A offers pa1 for B's pb1 (pa1 held, one
    open received for B). T2: open, C offers pc1 for A's pa2 (pc1 held).
    T4: open, B offers pb3 for C's pc2 -- no party is A.
    (a) A's open trades go and their holds with them: no trade row names A,
    pc1 is C's and free; T4 and its hold are untouched. (b) A's own prints
    and shards go. (c) Prints of S held by B and C -- pa3 included, which B
    received from A -- keep their owners; the print of A's OWN card that B
    held goes, the pre-existing withdrawal of a deleted player's card from
    every binder (the migration-320 line of the deletion), not this lane's.
    (d) Capacity, cooldown and freeze derived from A's trade rows are gone:
    the freeze on pa3, B's open received count, B's executed-today count and
    A's cooldown toward C; a recreated account on A's steam id starts with
    the switch on, generation 0, and proposes to C at once. The lane's own
    two deletes are keyed to A alone: B's and C's spent-nonce rows stay, A's
    go. (e) The wager refund is not reached from here (no lobby); the
    deletion outside the trading block is main's, compared in
    trading-server-land-f67.log, whose mutation legs also remove or widen
    each of the deletion's statements this test names."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        pa1, pa2, pa3, pa4 = [await _print(ctx, a, s) for _ in range(4)]
        pb1, pb2, pb3 = [await _print(ctx, b, s) for _ in range(3)]
        pc1, pc2, pc3 = [await _print(ctx, c, s) for _ in range(3)]
        pba = await _print(ctx, b, a)
        t0 = await _trade(ctx, a, c, [pa4], [pc3], name="t0")
        assert (await decline(ctx, "t0_decline", c, t0))[0] == 200
        await _executed(ctx, a, b, [pa3], [pb2])
        t1 = await _trade(ctx, a, b, [pa1], [pb1], name="t1")
        t2 = await _trade(ctx, c, a, [pc1], [pa2], name="t2")
        t4 = await _trade(ctx, b, c, [pb3], [pc2], name="t4")
        await _q("UPDATE players SET pc_shards = pc_shards + 7 WHERE id = $1::uuid", a.pid)
        before = dict(derived=await _f67_derived(ctx, "derived0", a, b, c, pa3), shards=await _shards(a),
                      cooldown=_err(await propose(ctx, "cool", a, c, [pa4], [pc3])),
                      holds=sorted(str(r[0]) for r in await _q("SELECT print_id FROM pc_trade_holds")))
        ans = await delete_data(ctx, "del", a)
        after = dict(
            dele=ans[0],
            naming_a=await _val("SELECT count(*) FROM pc_trades WHERE $1::uuid IN (pair_lo, pair_hi, proposer)",
                                a.pid),
            t1_t2=[await _status(t["trade_id"]) for t in (t1, t2)], t4=await _status(t4["trade_id"]),
            holds=sorted(str(r[0]) for r in await _q("SELECT print_id FROM pc_trade_holds")),
            a_prints=await _val("SELECT count(*) FROM pc_prints WHERE owner_player_id = $1::uuid", a.pid),
            shards=await _shards(a),
            others={name: await _owner(p) for name, p in (("pb1", pb1), ("pb3", pb3), ("pc1", pc1),
                                                          ("pc2", pc2), ("pc3", pc3), ("pa3", pa3))},
            own_card=await _owner(pba),
            nonces={k: await _val("SELECT count(*) FROM pc_trade_spent_nonces WHERE proposer = $1::uuid", p.pid)
                    for k, p in (("a", a), ("b", b), ("c", c))},
            derived=await _f67_derived(ctx, "derived1", a, b, c, pa3))
        a2 = await _player(ctx, a.n)
        fresh = (await _q("SELECT pc_trades_open, pc_trades_generation FROM players WHERE id = $1::uuid",
                          a2.pid))[0]
        again = await propose(ctx, "again", a2, c, [await _print(ctx, a2, s)], [pc3])
        return dict(before=before, after=after, fresh=tuple(fresh), again=again, pids=(a.pid, a2.pid),
                    owners={"b": b.pid, "c": c.pid}, held=sorted([pa1, pc1, pb3]), kept=[pb3])
    out = scenario(env, body)
    before, after, own = out["before"], out["after"], out["owners"]
    bd, ad = before["derived"], after["derived"]
    assert bd["freeze"] and bd["b_received"] == 1 and bd["b_today"] == 1 and bd["a_cooldown"], ("before", bd)
    assert before["cooldown"] == (409, "cooldown_declined") and before["shards"] == 7, ("before", before)
    assert before["holds"] == out["held"], ("before: the three open trades' holds", before["holds"])
    assert after["dele"] == 200, ("the deletion's answer", after["dele"])
    assert after["naming_a"] == 0 and after["t1_t2"] == [None, None], (
        "(a) A's trades", after["naming_a"], after["t1_t2"])
    assert after["t4"] == "proposed" and after["holds"] == out["kept"], (
        "(a) T4, naming no deleted party, and its hold", after["t4"], after["holds"])
    assert (after["a_prints"], after["shards"]) == (0, 0), (
        "(b) A's own prints and shards", after["a_prints"], after["shards"])
    assert after["others"] == {"pb1": own["b"], "pb3": own["b"], "pc1": own["c"], "pc2": own["c"],
                               "pc3": own["c"], "pa3": own["b"]}, ("(c) prints held by others", after["others"])
    assert after["own_card"] is None, ("the migration-320 withdrawal of A's own card", after["own_card"])
    assert after["nonces"] == {"a": 0, "b": 1, "c": 1}, ("the spent-nonce rows by proposer", after["nonces"])
    assert ad == dict(freeze=None, b_received=0, b_today=0, a_cooldown=None), ("(d) derived state", ad)
    assert out["pids"][0] != out["pids"][1] and out["fresh"] == (True, 0), ("(d) recreated", out["fresh"])
    assert out["again"][0] == 200, ("(d) the recreated account proposes", out["again"])


# ------------------------------------ the ORM build and the files above 353

def test_the_orm_build_leaves_out_the_tables_a_file_above_353_creates():
    """The reading behind _build's left-out set (_create_or_refuse_tables), on
    the real files and on planted ones. The real files above 353 give 416's
    two tables, 427's three, 430's one and 431's three and nothing else (the words CREATE TABLE in
    comments of 361, 384 and 397 give
    nothing; 434's three tables, created inside EXECUTE format strings, are
    not seen, and are pinned by test_no_model_declares_an_object_434_makes
    of test_trade_gold_migration.py). Planted: a CREATE TABLE in a line comment, a
    nested block comment, a string, an escape string, a data literal or an
    EXECUTE format string of a DO body gives
    nothing, and so does IF NOT EXISTS; one in a DO body gives its table; a
    bare name is folded and a quoted one taken exactly. A reading that finds
    no table, a table models.py does not declare, a schema-qualified name, a
    kept table with a foreign key to a left-out one, and a file that does not
    lex each fail."""
    assert _create_or_refuse_tables() == {"lobby_invites": "416_lobby_invites.sql",
                                          "invite_receipts": "416_lobby_invites.sql",
                                          "steam_signin_facts": "427_alt_signals.sql",
                                          "steam_family_shares": "427_alt_signals.sql",
                                          "conn_markers": "427_alt_signals.sql",
                                          "ban_sessions": "430_ban_sessions.sql",
                                          "ban_regions": "431_ban_links.sql",
                                          "ban_link_notices": "431_ban_links.sql",
                                          "ban_notice_days": "431_ban_links.sql"}, (
        "the tables the reading sees; it does not see a CREATE TABLE inside an EXECUTE format string, "
        "so 434's three tables are absent here and pinned by test_no_model_declares_an_object_434_makes")
    # the form 434 uses: a CREATE TABLE inside an EXECUTE format string of a
    # DO body gives nothing (so a lone such file derives nothing)
    executed = ("DO $e$ BEGIN EXECUTE format('CREATE TABLE %I.pc_trade_gold_pauses (x int)', current_schema());"
                " END $e$;\n")
    with pytest.raises(AssertionError, match="derived nothing"):
        _create_or_refuse_tables([("900_planted.sql", executed)])
    planted = (
        "-- CREATE TABLE players (x int);\n"
        "/* CREATE TABLE players ( /* nested */ x int); */\n"
        "SELECT 'CREATE TABLE players (x int)', E'\\' CREATE TABLE players', $t$it's CREATE TABLE$t$;\n"
        "CREATE TABLE IF NOT EXISTS players (x int);\n"
        "DO $d$ BEGIN RAISE NOTICE 'CREATE TABLE players'; -- CREATE TABLE players\n"
        "  CREATE TABLE LOBBY_INVITES (x int); END $d$;\n"
        "CREATE TABLE \"invite_receipts\" (x int);\n")
    assert _create_or_refuse_tables([("900_planted.sql", planted)]) == {
        "lobby_invites": "900_planted.sql", "invite_receipts": "900_planted.sql"}
    pair = "CREATE TABLE lobby_invites (x int); CREATE TABLE invite_receipts (x int);\n"
    for src, words in (
            ("CREATE TABLE IF NOT EXISTS players (x int);", "derived nothing"),
            (pair + "CREATE TABLE pct_no_such_table (x int);", "not declared in models.py"),
            (pair + "CREATE TABLE public.mail_send_receipts (x int);", "names a schema"),
            ("CREATE TABLE lobby_invites (x int);", "foreign key to one it leaves out"),
            (pair + "SELECT 'unterminated;", "does not lex")):
        with pytest.raises(AssertionError, match=words):
            _create_or_refuse_tables([("900_planted.sql", src)])


def test_the_orm_columns_step_writes_a_mapped_columns_comment(monkeypatch):
    """_orm_columns, on a connection whose mail_messages lacks appeal_of and
    whose every other table has every mapped column, adds that one column and
    writes its comment, the models' literal, which is 430's mark: the replay
    above 353 then hands 430 a marked column (430's CREATE OR REFUSE).
    Negative control: with the models' comment taken off the column, the
    same step writes no comment, so the assertion reads the comment."""
    from sqlalchemy.dialects import postgresql

    class _Rows:
        def __init__(self, rows):
            self.rows = rows

        def all(self):
            return self.rows

    class _Conn:
        dialect = postgresql.dialect()

        def __init__(self):
            self.sent = []

        async def exec_driver_sql(self, sql):
            self.sent.append(sql)
            m = re.search(r"to_regclass\('\"[^\"]+\"\.\"([^\"]+)\"'\)", sql)
            if not m:
                return _Rows([])
            table = models.Base.metadata.tables[m.group(1)]
            return _Rows([(c.name,) for c in table.columns if (table.name, c.name) != ("mail_messages", "appeal_of")])

    def run():
        c = _Conn()
        loop = asyncio.new_event_loop()
        try:
            added = loop.run_until_complete(_orm_columns(c, {}))
        finally:
            loop.close()
        return added, [s for s in c.sent if not s.startswith("SELECT attname")]

    mark = models.MailMessage.__table__.c.appeal_of.comment
    assert mark == "ban mail appeal mark, migration 430"
    added, ddl = run()
    assert added == ["mail_messages.appeal_of"], added
    assert ddl == ['ALTER TABLE "%s"."mail_messages" ADD COLUMN appeal_of UUID' % SCHEMA,
                   "COMMENT ON COLUMN mail_messages.appeal_of IS '%s'" % mark], ddl
    monkeypatch.setattr(models.MailMessage.__table__.c.appeal_of, "comment", None)
    added, ddl = run()
    assert added == ["mail_messages.appeal_of"] and not [s for s in ddl if s.startswith("COMMENT")], ddl


def _m416_tables_block():
    """416's CREATE OR REFUSE block: the statement that creates its pair."""
    stmts = [s for s in split_sql((SQL_DIR / "416_lobby_invites.sql").read_text(encoding="utf-8"))
             if "$m416tables$" in s]
    assert len(stmts) == 1, stmts
    return stmts[0]


def _orm_ddl(names):
    """What create_all runs for the mapped tables `names`: each table's
    CREATE TABLE, then its indexes', in dependency order."""
    from sqlalchemy.dialects import postgresql
    from sqlalchemy.schema import CreateIndex, CreateTable
    dialect = postgresql.dialect()
    out = []
    for t in models.Base.metadata.sorted_tables:
        if t.name in names:
            out.append(str(CreateTable(t).compile(dialect=dialect)))
            out.extend(str(CreateIndex(ix).compile(dialect=dialect))
                       for ix in sorted(t.indexes, key=lambda ix: ix.name))
    assert {t.name for t in models.Base.metadata.sorted_tables if t.name in names} == set(names), names
    return out


async def _rolled_back(app, fn):
    """fn(conn) on a connection of its own, in one transaction that is then
    rolled back, whatever fn did or raised."""
    conn = await _connect(app)
    tr = conn.transaction()
    await tr.start()
    try:
        return await fn(conn)
    finally:
        await tr.rollback()
        await conn.close()


def test_416_refuses_the_pair_an_orm_build_makes_and_finds_its_own_in_the_build(env):
    """The left-out set's control, the failure it removes: in the built
    schema 416's CREATE OR REFUSE block finds its pair marked and passes;
    with the pair made as create_all made it before the set existed (the two
    tables dropped, then the ORM's DDL for them), the same block refuses with
    416's own text. One transaction, rolled back."""
    block = _m416_tables_block()

    async def go(conn):
        await conn.execute(block)
        await conn.execute("DROP TABLE invite_receipts, lobby_invites")
        for stmt in _orm_ddl({"lobby_invites", "invite_receipts"}):
            await conn.execute(stmt)
        try:
            await conn.execute(block)
        except asyncpg.PostgresError as e:
            return (str(e).splitlines() or [""])[0]
        return None
    assert _run(_rolled_back("m416", go)) == (
        "416: lobby_invites and invite_receipts are neither both absent nor both marked by this "
        "file (found: invite_receipts unmarked, lobby_invites unmarked)")


_DESCRIBE_SQL = (
    ("columns",
     "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,"
     "       pg_get_expr(d.adbin, d.adrelid)"
     "  FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum"
     " WHERE a.attrelid = to_regclass($1) AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum"),
    ("constraints",
     "SELECT conname, contype::text, pg_get_constraintdef(oid) FROM pg_constraint"
     " WHERE conrelid = to_regclass($1) ORDER BY conname"),
    ("indexes",
     "SELECT c.relname, pg_get_indexdef(i.indexrelid) FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid"
     " WHERE i.indrelid = to_regclass($1) ORDER BY c.relname"),
)


async def _described(conn, schema, table):
    """The table as the catalog has it: its columns (name, type, not null,
    default, in column order), its constraints (name, kind, definition) and
    its indexes (name, definition), with `schema.` taken out of each text."""
    rel = '"%s"."%s"' % (schema, table)
    assert await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", rel), rel
    strip = re.compile(r'(?:"%s"|\b%s)\.' % (re.escape(schema), re.escape(schema)))
    return {key: [tuple(strip.sub("", v) if isinstance(v, str) else v for v in r)
                  for r in await conn.fetch(sql, rel)]
            for key, sql in _DESCRIBE_SQL}


def _described_diff(a, b):
    return {k: ({r for r in a[k] if r not in b[k]}, {r for r in b[k] if r not in a[k]})
            for k in a if a[k] != b[k]}


def test_the_orm_and_the_migrations_build_the_invite_pair_and_mail_send_receipts_alike(env):
    """models.py and the migrations each describe 416's pair (lobby_invites,
    invite_receipts) and 415's mail_send_receipts. Each table is built both
    ways, each way in a scratch schema of its own whose search_path then
    names the build's schema (the players and mail_messages the foreign keys
    name): by the migrations' own blocks (416's CREATE OR REFUSE block, 415's
    table and index blocks), and by what create_all runs for the mapped
    tables. Read from the catalog, the columns (name, type, nullability,
    default, order), the constraints (name, kind, definition) and the indexes
    (name, definition) are the same. Mutant: five changes to the ORM-built
    lobby_invites, one default, one nullability, one type, one constraint
    and one index, and the comparison names exactly those five. One
    transaction, rolled back."""
    m415 = [s for s in split_sql((SQL_DIR / "415_mail_send_receipts.sql").read_text(encoding="utf-8"))
            if "$m415tbl$" in s or "$m415idx$" in s]
    assert len(m415) == 2, m415
    names = ("lobby_invites", "invite_receipts", "mail_send_receipts")

    async def go(conn):
        await conn.execute("CREATE SCHEMA pct_pair_mig; CREATE SCHEMA pct_pair_orm")
        await conn.execute('SET LOCAL search_path = pct_pair_mig, "%s"' % SCHEMA)
        for stmt in [_m416_tables_block()] + m415:
            await conn.execute(stmt)
        await conn.execute('SET LOCAL search_path = pct_pair_orm, "%s"' % SCHEMA)
        for stmt in _orm_ddl(set(names)):
            await conn.execute(stmt)
        await conn.execute('SET LOCAL search_path = "%s"' % SCHEMA)
        got = {t: (await _described(conn, "pct_pair_mig", t), await _described(conn, "pct_pair_orm", t))
               for t in names}
        for stmt in ("ALTER TABLE pct_pair_orm.lobby_invites ALTER COLUMN state DROP DEFAULT",
                     "ALTER TABLE pct_pair_orm.lobby_invites ALTER COLUMN mail_message_id SET NOT NULL",
                     "ALTER TABLE pct_pair_orm.lobby_invites ALTER COLUMN ended_at TYPE timestamp",
                     "ALTER TABLE pct_pair_orm.lobby_invites DROP CONSTRAINT ck_lobby_invites_expiry",
                     "DROP INDEX pct_pair_orm.ix_lobby_invites_expires"):
            await conn.execute(stmt)
        return got, await _described(conn, "pct_pair_orm", "lobby_invites")

    got, mutated = _run(_rolled_back("pair", go))
    for t, (mig, orm) in got.items():
        assert mig["columns"] and mig["constraints"] and mig["indexes"], (t, mig)
        assert mig == orm, (t, _described_diff(mig, orm))
    diff = _described_diff(got["lobby_invites"][0], mutated)
    assert {k: [sorted(r[0] for r in side) for side in v] for k, v in diff.items()} == {
        "columns": [["ended_at", "mail_message_id", "state"], ["ended_at", "mail_message_id", "state"]],
        "constraints": [["ck_lobby_invites_expiry"], []],
        "indexes": [["ix_lobby_invites_expires"], []]}, diff


# ======================================================================
# TRADE-GOLD-1 (migration 434): gold in a card trade
# Every number below is invented for the test; the pattern check's
# parameters are a document the test writes into the one parameters row.
# ======================================================================

GOLD_CLIENT = "9.0.0"
# Never fires: the receiver term asks for more accounts than any test makes.
_QUIET_DOC = {"version": 1, "window_hours": 24,
              "account_terms": [{"measure": "trades", "op": ">=", "value": 1}],
              "receiver_terms": [{"measure": "accounts", "op": ">=", "value": 1000}]}
# Fires on the first account that sent the receiver more than it took back.
_LOUD_DOC = {"version": 1, "window_hours": 24,
             "account_terms": [{"measure": "net_in", "op": ">", "value": 0}],
             "receiver_terms": [{"measure": "accounts", "op": ">=", "value": 1}]}


async def _gold_on(ctx, doc=_QUIET_DOC, *players):
    """Gold on: a first client version, the parameters row, and each named
    player's recorded client version at it."""
    ctx.env.monkeypatch.setattr(_pc, "PC_TRADE_GEN2_MIN_CLIENT", GOLD_CLIENT)
    if doc is not None:
        await _q("""INSERT INTO pc_trade_review_params (id, doc, digest, set_by)
                    VALUES (1, $1::jsonb, $2, 'test')
                    ON CONFLICT (id) DO UPDATE SET doc = EXCLUDED.doc, digest = EXCLUDED.digest""",
                 json.dumps(doc), _pc.review_params_digest(doc))
    for p in players:
        await _q("UPDATE players SET mod_version = $2 WHERE id = $1::uuid", p.pid, GOLD_CLIENT)


async def _fund(player, earned, spent=0):
    await _q("UPDATE players SET gold_earned = $2, gold_spent = $3 WHERE id = $1::uuid", player.pid, earned, spent)


async def _balance(player):
    return int(await _val("SELECT gold_earned - gold_spent FROM players WHERE id = $1::uuid", player.pid))


async def _balances(*players):
    return [await _balance(p) for p in players]


async def _ledger(trade_id):
    return [(str(r[0]), int(r[1]), r[2]) for r in await _q(
        "SELECT player_id, amount, reason FROM gold_transactions WHERE reference_id = $1 ORDER BY id", trade_id)]


async def propose_gold(ctx, name, actor, to, give, get, *, give_gold=None, get_gold=None, nonce=None):
    nonce = nonce or _nonce()
    gold = None
    if give_gold not in (None, "0") and str(give_gold).isdigit():
        gold = (actor.steam, int(give_gold))
    elif get_gold not in (None, "0") and str(get_gold).isdigit():
        gold = (to.steam, int(get_gold))
    try:
        digest = _pc.trade_digest(_pc.trade_items(actor.steam, give, to.steam, get, gold=gold))
    except ValueError:
        digest = _digest(actor.steam, give, to.steam, get)
    sig = _sign(_pc.canon_trade(actor.steam, nonce, "propose", to.steam, digest))
    return await _call(ctx, name, main.pc_trade_propose, request=REQ, steam_id=actor.steam, sig=sig,
                       nonce=nonce, to=to.steam, give=",".join(give), get=",".join(get), digest=digest,
                       give_gold=give_gold, get_gold=get_gold)


async def accept_gold(ctx, name, actor, trade, *, action=_pc.TRADE_GEN2_ACCEPT, nonce=None):
    nonce = nonce or _nonce()
    sig = _sign(_pc.canon_trade(actor.steam, nonce, action, trade["trade_id"], trade["digest"]))
    return await _call(ctx, name, main.pc_trade_accept, request=REQ, steam_id=actor.steam, sig=sig, nonce=nonce,
                       trade_id=trade["trade_id"], digest=trade["digest"], action=action)


async def read_caps(ctx, name, actor, view="full", caps=_pc.TRADE_GEN2_CAPS):
    return await _call(ctx, name, main.pc_trades, request=REQ, steam_id=actor.steam,
                       sig=_sign(_pc.canon_read(actor.steam, "trades", view)), view=view, caps=caps)


async def _gold_world(ctx, doc=_QUIET_DOC, n=2, fund=3000):
    traders, subject = await _world(ctx, n=n)
    await _gold_on(ctx, doc, *traders)
    for t in traders:
        await _fund(t, fund)
    return traders, subject


async def _tg_invariant_accept(ctx):
    """The accept half of the money invariant (G5): the balances move by the
    amount, their sum stands, the trade's two ledger rows sum to zero, the
    card moved and the mark is written. Answers the parties, the trade, the
    card and the balances before."""
    (a, b), subject = await _gold_world(ctx)
    card = await _print(ctx, b, subject)
    before = await _balances(a, b)
    status, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="1500")
    assert status == 200, t
    assert (t["give_gold"], t["get_gold"]) == (1500, 0)
    status, done = await accept_gold(ctx, "acc", b, t)
    assert status == 200, done
    after = await _balances(a, b)
    assert after == [before[0] - 1500, before[1] + 1500], "money invariant: balances %r -> %r" % (before, after)
    assert sum(after) == sum(before)
    led = await _ledger(t["trade_id"])
    assert sorted(x[1] for x in led) == [-1500, 1500] and sum(x[1] for x in led) == 0, \
        "money invariant: ledger %r" % (led,)
    assert await _owner(card) == a.pid
    assert await _val("SELECT gold_moved_at IS NOT NULL FROM pc_trades WHERE id = $1::uuid", t["trade_id"])
    return a, b, t, card, before


async def _tg_invariant_reversal(ctx, a, b, t, card, before):
    """The reversal half (G7): the balances are back, the four ledger rows
    sum to zero, the card is back and the return mark is written."""
    status, rev = await reverse(ctx, "rev", t["trade_id"])
    assert status == 200, rev
    assert rev["gold"] == {"payer_steam_id": a.steam, "amount": 1500}
    back = await _balances(a, b)
    assert back == before, "money invariant: balances after the reversal %r, before %r" % (back, before)
    led = await _ledger(t["trade_id"])
    assert len(led) == 4 and sum(x[1] for x in led) == 0, "money invariant: ledger %r" % (led,)
    assert await _owner(card) == b.pid
    assert await _val("SELECT gold_returned_at IS NOT NULL FROM pc_trades WHERE id = $1::uuid", t["trade_id"])


def test_tg_money_invariant_accept(env):
    """G5: the accept half of the money invariant."""
    async def body(ctx):
        await _tg_invariant_accept(ctx)
    scenario(env, body)


# M8: the mutant that removes the money statements and keeps the mark. The
# table checks the mark only, so it admits both writes; the invariant tests
# above and below are the ones that turn red (asserted here by running their
# bodies under the mutant).
async def _mark_only_move(db, t, actor, reason):
    if main._pc_trade_gold_terms(t) is None:
        return
    await db.execute(main.text("UPDATE pc_trades SET gold_moved_at = clock_timestamp()"
                               " WHERE id = CAST(:t AS uuid) AND status = 'executing'"), {"t": str(t["id"])})


async def _mark_only_return(db, t):
    terms = main._pc_trade_gold_terms(t)
    if terms is None:
        return None
    await db.execute(main.text("UPDATE pc_trades SET gold_returned_at = clock_timestamp()"
                               " WHERE id = CAST(:t AS uuid) AND status = 'executed'"), {"t": str(t["id"])})
    payer = terms[0]
    return {"payer_steam_id": t["lo_steam_id"] if payer == str(t["pair_lo"]) else t["hi_steam_id"],
            "amount": terms[2]}


@pytest.mark.parametrize("half", ["accept", "reversal"])
def test_tg_mutant_money_removed_mark_kept_turns_the_invariant_red(env, half):
    """Under the mutant the accept (or the reversal) answers 200 and its
    mark is written, and the invariant's balance assertion fails: the table
    does not see it, the invariant tests do."""
    async def body(ctx):
        if half == "accept":
            env.monkeypatch.setattr(main, "_pc_trade_gold_move", _mark_only_move)
            await _tg_invariant_accept(ctx)
        else:
            env.monkeypatch.setattr(main, "_pc_trade_gold_return", _mark_only_return)
            await _tg_invariant_reversal(ctx, *await _tg_invariant_accept(ctx))
    with pytest.raises(AssertionError, match="money invariant: balances"):
        scenario(env, body)


def test_tg_two_concurrent_accepts_against_one_payer(env):
    """Two trades in which A pays 1000 each, A holding 1500: whichever order
    the two accepts take, exactly one executes and the other answers
    counterparty_insufficient_gold; the balance never goes below zero."""
    async def body(ctx):
        (a, b, c), subject = await _gold_world(ctx, n=3, fund=1500)
        cb, cc = await _print(ctx, b, subject), await _print(ctx, c, subject)
        _s, t1 = await propose_gold(ctx, "p1", a, b, [], [cb], give_gold="1000")
        _s, t2 = await propose_gold(ctx, "p2", a, c, [], [cc], give_gold="1000")
        r1, r2 = await asyncio.gather(_task(accept_gold(ctx, "acc1", b, t1), "acc1"),
                                      _task(accept_gold(ctx, "acc2", c, t2), "acc2"))
        codes = sorted([_err(r1)[0], _err(r2)[0]])
        assert codes == [200, 409], (r1, r2)
        loser = r1 if r1[0] == 409 else r2
        assert _err(loser)[1] == "counterparty_insufficient_gold", loser
        assert await _balance(a) == 500
    scenario(env, body)


def test_tg_two_concurrent_accepts_at_the_receive_cap(env):
    """Receiver R may take 1500 a day (an invented cap); two payers offer
    1000 each and R accepts both at once: one executes, the other answers
    gold_receive_cap with a wait."""
    async def body(ctx):
        env.monkeypatch.setitem(_pc.PC_TRADE, "gold_received_day_max", 1500)
        (r, a, b), subject = await _gold_world(ctx, n=3)
        c1, c2 = await _print(ctx, r, subject), await _print(ctx, r, subject)
        _s, t1 = await propose_gold(ctx, "p1", a, r, [], [c1], give_gold="1000")
        _s, t2 = await propose_gold(ctx, "p2", b, r, [], [c2], give_gold="1000")
        r1, r2 = await asyncio.gather(_task(accept_gold(ctx, "acc1", r, t1), "acc1"),
                                      _task(accept_gold(ctx, "acc2", r, t2), "acc2"))
        assert sorted([r1[0], r2[0]]) == [200, 409], (r1, r2)
        loser = r1 if r1[0] == 409 else r2
        assert _err(loser)[1] == "gold_receive_cap", loser
        assert 0 < loser[1]["retry_after"] <= 86400
    scenario(env, body)


def test_tg_a_receipt_stored_after_the_readers_start_waits_at_most_the_day(env):
    """TRADE-WAIT-BOUND-1 without a race: R's first receipt (1000 of an
    invented 1500 a day) is moved one hour later, as fixture data, so the
    second accept's transaction starts before the receipt's stored time. That
    accept answers gold_receive_cap, and its wait is the day window: 86400."""
    async def body(ctx):
        env.monkeypatch.setitem(_pc.PC_TRADE, "gold_received_day_max", 1500)
        (r, a, b), subject = await _gold_world(ctx, n=3)
        c1, c2 = await _print(ctx, r, subject), await _print(ctx, r, subject)
        _s, t1 = await propose_gold(ctx, "p1", a, r, [], [c1], give_gold="1000")
        _s, t2 = await propose_gold(ctx, "p2", b, r, [], [c2], give_gold="1000")
        status, done = await accept_gold(ctx, "acc1", r, t1)
        assert status == 200, done
        await _q("UPDATE gold_transactions SET created_at = created_at + interval '1 hour'"
                 " WHERE player_id = $1::uuid AND reason = 'trade_gold_received'", r.pid, replica=True)
        loser = await accept_gold(ctx, "acc2", r, t2)
        assert _err(loser) == (409, "gold_receive_cap"), loser
        assert loser[1]["retry_after"] == 86400, loser
    scenario(env, body)


def test_tg_a_freeze_stored_after_the_readers_start_waits_the_reversal_window(env):
    """Pins the bound's window to the second: A's trade with B executes, its
    executed_at is moved one hour later than the reader's start as fixture
    data, and B's re-trade of the print answers recently_traded with a wait
    equal to 60 times reversal_window_minutes. It does not show that the
    statement's windows agree with the bound: a larger statement window
    passes it."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p, q, r = await _print(ctx, a, s), await _print(ctx, b, s), await _print(ctx, c, s)
        x = await _executed(ctx, a, b, [p], [q])
        await _q("UPDATE pc_trades SET executed_at = executed_at + interval '1 hour' WHERE id = $1::uuid",
                 x["trade_id"], replica=True)
        again = await propose(ctx, "retrade", b, c, [p], [r])
        assert _err(again) == (409, "recently_traded"), again
        assert again[1]["retry_after"] == 60 * int(_pc.PC_TRADE["reversal_window_minutes"]), again
    scenario(env, body)


def test_tg_a_decline_stored_after_the_readers_start_waits_the_decline_cooldown(env):
    """Pins the bound's window to the second: B declines A's proposal, its
    closed_at is moved one hour later than the reader's start as fixture
    data, and A's next proposal to B answers cooldown_declined with a wait
    equal to 3600 times decline_cooldown_hours. It does not show that the
    statement's windows agree with the bound: a larger statement window
    passes it."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t1 = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        status, done = await decline(ctx, "dec", b, t1)
        assert status == 200, done
        await _q("UPDATE pc_trades SET closed_at = closed_at + interval '1 hour' WHERE id = $1::uuid",
                 t1["trade_id"], replica=True)
        ans = await propose(ctx, "prop2", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        assert _err(ans) == (409, "cooldown_declined"), ans
        assert ans[1]["retry_after"] == 3600 * int(_pc.PC_TRADE["decline_cooldown_hours"]), ans
    scenario(env, body)


def test_tg_a_reversal_stored_after_the_readers_start_waits_the_reversal_cooldown(env):
    """Pins the bound's window to the second: an admin reverses A's trade
    with B, its reversed_at is moved one hour later than the reader's start
    as fixture data, and A's next proposal to B answers cooldown_reversal with
    a wait equal to 3600 times reversal_cooldown_hours. It does not show that
    the statement's windows agree with the bound: a larger statement window
    passes it."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        x = await _executed(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        status, rev = await reverse(ctx, "rev", x["trade_id"])
        assert status == 200, rev
        await _q("UPDATE pc_trades SET reversed_at = reversed_at + interval '1 hour' WHERE id = $1::uuid",
                 x["trade_id"], replica=True)
        ans = await propose(ctx, "prop", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        assert _err(ans) == (409, "cooldown_reversal"), ans
        assert ans[1]["retry_after"] == 3600 * int(_pc.PC_TRADE["reversal_cooldown_hours"]), ans
    scenario(env, body)


def test_tg_a_freeze_two_minutes_from_its_end_waits_at_most_two_minutes(env):
    """With executed_at moved back by the window less 120 seconds, pins the
    wait expression's window from above (a larger one answers more than 120
    once the difference passes the seconds the case itself takes) and from
    below within 60 seconds (one shorter by 60 seconds or more answers 60 or
    less), and the cutoff from below within 120 seconds (a cutoff shorter by
    120 seconds or more answers no refusal)."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p, q, r = await _print(ctx, a, s), await _print(ctx, b, s), await _print(ctx, c, s)
        x = await _executed(ctx, a, b, [p], [q])
        back = 60 * int(_pc.PC_TRADE["reversal_window_minutes"]) - 120
        await _backdate(x["trade_id"], executed_at="%d seconds" % back)
        again = await propose(ctx, "retrade", b, c, [p], [r])
        assert _err(again) == (409, "recently_traded"), again
        assert 61 <= again[1]["retry_after"] <= 120, again
    scenario(env, body)


def test_tg_a_decline_two_minutes_from_its_end_waits_at_most_two_minutes(env):
    """With closed_at moved back by the window less 120 seconds, pins the
    wait expression's window from above (a larger one answers more than 120
    once the difference passes the seconds the case itself takes) and from
    below within 60 seconds (one shorter by 60 seconds or more answers 60 or
    less), and the cutoff from below within 120 seconds (a cutoff shorter by
    120 seconds or more answers no refusal)."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t1 = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        status, done = await decline(ctx, "dec", b, t1)
        assert status == 200, done
        back = 3600 * int(_pc.PC_TRADE["decline_cooldown_hours"]) - 120
        await _backdate(t1["trade_id"], closed_at="%d seconds" % back)
        ans = await propose(ctx, "prop2", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        assert _err(ans) == (409, "cooldown_declined"), ans
        assert 61 <= ans[1]["retry_after"] <= 120, ans
    scenario(env, body)


def test_tg_a_reversal_two_minutes_from_its_end_waits_at_most_two_minutes(env):
    """With reversed_at moved back by the window less 120 seconds, pins the
    wait expression's window from above (a larger one answers more than 120
    once the difference passes the seconds the case itself takes) and from
    below within 60 seconds (one shorter by 60 seconds or more answers 60 or
    less), and the cutoff from below within 120 seconds (a cutoff shorter by
    120 seconds or more answers no refusal)."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        x = await _executed(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        status, rev = await reverse(ctx, "rev", x["trade_id"])
        assert status == 200, rev
        back = 3600 * int(_pc.PC_TRADE["reversal_cooldown_hours"]) - 120
        await _backdate(x["trade_id"], reversed_at="%d seconds" % back)
        ans = await propose(ctx, "prop", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        assert _err(ans) == (409, "cooldown_reversal"), ans
        assert 61 <= ans[1]["retry_after"] <= 120, ans
    scenario(env, body)


def test_tg_a_freeze_five_seconds_past_its_end_refuses_nothing(env):
    """Pins the freeze's cutoff from above within 5 seconds plus the seconds
    the case itself takes: with executed_at moved back by the window plus 5
    seconds, B's re-trade of the print commits."""
    async def body(ctx):
        (a, b, c), s = await _world(ctx, 3)
        p, q, r = await _print(ctx, a, s), await _print(ctx, b, s), await _print(ctx, c, s)
        x = await _executed(ctx, a, b, [p], [q])
        back = 60 * int(_pc.PC_TRADE["reversal_window_minutes"]) + 5
        await _backdate(x["trade_id"], executed_at="%d seconds" % back)
        again = await propose(ctx, "retrade", b, c, [p], [r])
        assert again[0] == 200 and again[1]["state"] == "proposed", again
    scenario(env, body)


def test_tg_a_decline_five_seconds_past_its_end_refuses_nothing(env):
    """Pins the decline cooldown's cutoff from above within 5 seconds plus
    the seconds the case itself takes: with closed_at moved back by the
    window plus 5 seconds, A's next proposal to B commits."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        t1 = await _trade(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        status, done = await decline(ctx, "dec", b, t1)
        assert status == 200, done
        back = 3600 * int(_pc.PC_TRADE["decline_cooldown_hours"]) + 5
        await _backdate(t1["trade_id"], closed_at="%d seconds" % back)
        ans = await propose(ctx, "prop2", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        assert ans[0] == 200 and ans[1]["state"] == "proposed", ans
    scenario(env, body)


def test_tg_a_reversal_five_seconds_past_its_end_refuses_nothing(env):
    """Pins the reversal cooldown's cutoff from above within 5 seconds plus
    the seconds the case itself takes: with reversed_at moved back by the
    window plus 5 seconds, A's next proposal to B commits."""
    async def body(ctx):
        (a, b), s = await _world(ctx)
        x = await _executed(ctx, a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        status, rev = await reverse(ctx, "rev", x["trade_id"])
        assert status == 200, rev
        back = 3600 * int(_pc.PC_TRADE["reversal_cooldown_hours"]) + 5
        await _backdate(x["trade_id"], reversed_at="%d seconds" % back)
        ans = await propose(ctx, "prop", a, b, [await _print(ctx, a, s)], [await _print(ctx, b, s)])
        assert ans[0] == 200 and ans[1]["state"] == "proposed", ans
    scenario(env, body)


async def _tg_gold_aged(ctx, key, back):
    """R receives 1000 against a cap of 1500 on `key` (the other cap out of
    reach); the receipt is moved `back` seconds earlier as fixture data; R
    then accepts a second offer of 1000. That accept's answer."""
    other = "gold_received_week_max" if key == "gold_received_day_max" else "gold_received_day_max"
    ctx.env.monkeypatch.setitem(_pc.PC_TRADE, key, 1500)
    ctx.env.monkeypatch.setitem(_pc.PC_TRADE, other, 100000)
    (r, a, b), subject = await _gold_world(ctx, n=3)
    c1, c2 = await _print(ctx, r, subject), await _print(ctx, r, subject)
    _s, t1 = await propose_gold(ctx, "p1", a, r, [], [c1], give_gold="1000")
    _s, t2 = await propose_gold(ctx, "p2", b, r, [], [c2], give_gold="1000")
    status, done = await accept_gold(ctx, "acc1", r, t1)
    assert status == 200, done
    await _q("UPDATE gold_transactions SET created_at = created_at - interval '%d seconds'"
             " WHERE player_id = $1::uuid AND reason = 'trade_gold_received'" % back, r.pid, replica=True)
    return await accept_gold(ctx, "acc2", r, t2)


_TG_GOLD_WINDOWS = [("gold_received_day_max", 86400), ("gold_received_week_max", 7 * 86400)]


@pytest.mark.parametrize("key,window", _TG_GOLD_WINDOWS)
def test_tg_a_gold_receipt_two_minutes_from_its_window_end_waits_at_most_two_minutes(env, key, window):
    """With the receipt moved back by the window less 120 seconds, pins the
    caller's window from above (a longer one answers more than 120 once the
    difference passes the seconds the case itself takes) and from below
    within 60 seconds (one shorter by 60 seconds or more answers 60 or less,
    or stops counting the receipt); for the week, also the statement's 7-day cutoff from
    below within 120 seconds (a cutoff shorter by 120 seconds or more drops
    the receipt and the accept commits)."""
    answer = scenario(env, lambda ctx: _tg_gold_aged(ctx, key, window - 120))
    assert _err(answer) == (409, "gold_receive_cap"), answer
    assert 61 <= answer[1]["retry_after"] <= 120, answer


@pytest.mark.parametrize("key,window", _TG_GOLD_WINDOWS)
def test_tg_a_gold_receipt_five_seconds_past_its_window_end_counts_nothing(env, key, window):
    """With the receipt moved back by the window plus 5 seconds, the second
    accept commits. For the day this pins the caller's window from above
    within 5 seconds plus the seconds the case itself takes. For the week the
    receipt is also past the statement's 7-day cutoff, so the case turns red
    only when both that cutoff and the caller's window reach 5 seconds past
    the week."""
    answer = scenario(env, lambda ctx: _tg_gold_aged(ctx, key, window + 5))
    assert answer[0] == 200, answer


@pytest.mark.parametrize("amount,want", [
    ("0", 200), ("1", 200), ("2000", 200), ("2001", (422, "gold_over_cap")),
    ("-1", (422, "bad_request")), ("ten", (422, "bad_request")),
])
def test_tg_number_bounds(env, amount, want):
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        mine, theirs = await _print(ctx, a, subject), await _print(ctx, b, subject)
        give = [mine] if amount == "0" else []
        answer = await propose_gold(ctx, "p", a, b, give, [theirs], give_gold=amount)
        if want == 200:
            assert answer[0] == 200, answer
        else:
            assert _err(answer) == want, answer
            assert await _val("SELECT count(*) FROM pc_trades") == 0
    scenario(env, body)


def test_tg_g3a_a_reader_without_caps_sees_no_gold_trade(env):
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        card = await _print(ctx, b, subject)
        _s, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="10")
        for view in ("summary", "full"):
            status, plain = await read_trades(ctx, "r", b, view)
            assert status == 200 and plain["received_open"] == [], plain
            if view == "full":
                assert plain["offers"] == [] and "gold_on" not in plain["bounds"]
        status, full = await read_caps(ctx, "rc", b)
        assert full["received_open"] == [t["trade_id"]]
        row = full["offers"][0]
        assert (row["give_gold"], row["get_gold"], row["gold_block"]) == (0, 10, None)
        assert full["bounds"]["gold_on"] is True and full["bounds"]["gold_max"] == 2000
    scenario(env, body)


def test_tg_g3b_a_plain_accept_of_a_gold_trade_is_outdated_and_moves_nothing(env):
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        card = await _print(ctx, b, subject)
        _s, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="10")
        answer = await accept_gold(ctx, "acc", b, t, action="accept")
        assert _err(answer) == (409, "outdated"), answer
        assert await _status(t["trade_id"]) == "proposed"
        assert await _owner(card) == b.pid and await _balances(a, b) == [3000, 3000]
    scenario(env, body)


def test_tg_g3c_an_outdated_counterparty_is_refused(env):
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        await _q("UPDATE players SET mod_version = '8.9.9' WHERE id = $1::uuid", b.pid)
        card = await _print(ctx, b, subject)
        answer = await propose_gold(ctx, "p", a, b, [], [card], give_gold="10")
        assert _err(answer) == (409, "counterparty_outdated"), answer
    scenario(env, body)


def test_tg_g3c_a_cards_only_second_generation_proposal_is_refused_too(env):
    """G3c tests the generation, not the gold: four prints for one, no gold,
    to a player below PC_TRADE_GEN2_MIN_CLIENT answers counterparty_outdated
    and stores nothing; three for one (first generation) is proposed."""
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        await _q("UPDATE players SET mod_version = '8.9.9' WHERE id = $1::uuid", b.pid)
        mine = [await _print(ctx, a, subject) for _ in range(4)]
        card = await _print(ctx, b, subject)
        answer = await propose_gold(ctx, "p4", a, b, mine, [card])
        assert _err(answer) == (409, "counterparty_outdated"), answer
        assert await _val("SELECT count(*) FROM pc_trades") == 0
        status, t = await propose_gold(ctx, "p3", a, b, mine[:3], [card])
        assert status == 200, t
    scenario(env, body)


def test_tg_mutant_accept_without_the_money_or_its_mark_is_refused_by_the_table(env):
    """A1: with the whole money helper taken out of the accept, the mark
    included, the table refuses the status write and nothing moves. The
    table enforces the mark only; the money itself is held by the invariant
    tests (test_tg_mutant_money_removed_mark_kept_turns_the_invariant_red)."""
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        card = await _print(ctx, b, subject)
        _s, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="100")

        async def _no_money(*_a, **_k):
            return None
        env.monkeypatch.setattr(main, "_pc_trade_gold_move", _no_money)
        answer = await accept_gold(ctx, "acc", b, t)
        assert answer[0] != 200, answer
        assert await _status(t["trade_id"]) == "proposed"
        assert await _owner(card) == b.pid and await _balances(a, b) == [3000, 3000]
    scenario(env, body)


def test_tg_money_invariant_accept_and_reversal(env):
    """G5/G7: the sum of the two balances is the same before, after the
    accept and after the reversal; the trade's ledger rows sum to zero at
    each point; each money mark is written."""
    async def body(ctx):
        await _tg_invariant_reversal(ctx, *await _tg_invariant_accept(ctx))
    scenario(env, body)


def test_tg_reversal_may_take_the_receiver_below_zero(env):
    """A7: the receiver spent the gold; the reversal still takes it back."""
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx, fund=2000)
        card = await _print(ctx, b, subject)
        await _fund(b, 0)
        _s, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="2000")
        assert (await accept_gold(ctx, "acc", b, t))[0] == 200
        await _q("UPDATE players SET gold_spent = gold_spent + 2000 WHERE id = $1::uuid", b.pid)
        status, rev = await reverse(ctx, "rev", t["trade_id"])
        assert status == 200, rev
        assert await _balances(a, b) == [2000, -2000]
    scenario(env, body)


def test_tg_mutant_reversal_without_the_money_or_its_mark_is_refused_by_the_table(env):
    """A1: the reversal's whole money helper taken out, the mark included:
    the table refuses the claim to reversed. It enforces the mark only."""
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        card = await _print(ctx, b, subject)
        _s, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="100")
        assert (await accept_gold(ctx, "acc", b, t))[0] == 200

        async def _no_money(*_a, **_k):
            return None
        env.monkeypatch.setattr(main, "_pc_trade_gold_return", _no_money)
        answer = await reverse(ctx, "rev", t["trade_id"])
        assert answer[0] != 200, answer
        assert await _status(t["trade_id"]) == "executed"
        assert await _owner(card) == a.pid and await _balances(a, b) == [2900, 3100]
    scenario(env, body)


def test_tg_g9_fires_marks_and_pauses(env):
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx, doc=_LOUD_DOC)
        card = await _print(ctx, b, subject)
        status, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="100")
        assert status == 200, t
        assert (await accept_gold(ctx, "acc", b, t))[0] == 200
        # A received a card for gold: net_in > 0 for A from B fires for A.
        assert await _val("SELECT count(*) FROM pc_trade_review_marks WHERE player_id = $1::uuid", a.pid) == 1
        assert await _val("SELECT count(*) FROM pc_trade_gold_pauses WHERE player_id = $1::uuid", a.pid) == 1
        assert await _val("SELECT count(*) FROM admin_actions WHERE action = 'pc_trade_review_mark'") >= 1
        assert await _status(t["trade_id"]) == "executed"
    scenario(env, body)


def test_tg_g9_does_not_fire(env):
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        card = await _print(ctx, b, subject)
        _s, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="100")
        assert (await accept_gold(ctx, "acc", b, t))[0] == 200
        assert await _val("SELECT count(*) FROM pc_trade_review_marks") == 0
        assert await _val("SELECT count(*) FROM pc_trade_gold_pauses") == 0
    scenario(env, body)


def test_tg_g9_absent_parameters_turn_gold_off_and_cards_go_on(env):
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx, doc=None)
        card, mine = await _print(ctx, b, subject), await _print(ctx, a, subject)
        assert _err(await propose_gold(ctx, "p", a, b, [], [card], give_gold="5")) == (409, "gold_off")
        t = await _executed(ctx, a, b, [mine], [card])
        assert await _status(t["trade_id"]) == "executed"
    scenario(env, body)


def test_tg_c6_fifteen_for_fifteen_without_gold(env):
    """ADD2 C6: a second-generation trade by its cards alone executes; its
    digest is pctl2 with the gold term of no gold; a reader without the
    capability does not see it."""
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        give = [await _print(ctx, a, subject) for _ in range(15)]
        get = [await _print(ctx, b, subject) for _ in range(15)]
        status, t = await propose_gold(ctx, "p", a, b, give, get)
        assert status == 200, t
        assert t["digest"] == _pc.trade_digest(_pc.trade_items(a.steam, give, b.steam, get))
        assert _pc.trade_items(a.steam, give, b.steam, get).endswith("|gold:-:0")
        status, plain = await read_trades(ctx, "r", b, "full")
        assert plain["received_open"] == [] and plain["bounds"]["prints_per_side_max"] == 3
        assert _err(await accept_gold(ctx, "acc0", b, t, action="accept")) == (409, "outdated")
        status, done = await accept_gold(ctx, "acc", b, t)
        assert status == 200, done
        assert all([await _owner(p) == b.pid for p in give]) and all([await _owner(p) == a.pid for p in get])
    scenario(env, body)


def test_tg_c6_fifteen_for_one_with_gold(env):
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        get = [await _print(ctx, b, subject) for _ in range(15)]
        status, t = await propose_gold(ctx, "p", a, b, [], get, give_gold="2000")
        assert status == 200, t
        status, done = await accept_gold(ctx, "acc", b, t)
        assert status == 200, done
        assert await _balances(a, b) == [1000, 5000]
        assert all([await _owner(p) == a.pid for p in get])
    scenario(env, body)


def test_tg_c4_a_fourth_print_while_the_generation_is_off(env):
    async def body(ctx):
        (a, b), subject = await _world(ctx)
        give = [await _print(ctx, a, subject) for _ in range(4)]
        theirs = await _print(ctx, b, subject)
        return await propose(ctx, "p", a, b, give, [theirs])
    assert _err(scenario(env, body)) == (422, "bad_request")


def test_tg_r1_a_second_generation_proposal_counts_toward_open_sent(env):
    """ADD3 R1: the limits count both generations. With open_sent_max at 1, a
    standing second-generation proposal refuses the proposer's next
    first-generation one with today's cap_open_sent; the released client's
    read does not show the standing one."""
    async def body(ctx):
        ctx.env.monkeypatch.setitem(_pc.PC_TRADE, "open_sent_max", 1)
        (a, b, c), subject = await _gold_world(ctx, n=3)
        give = [await _print(ctx, a, subject) for _ in range(4)]
        theirs = await _print(ctx, b, subject)
        status, t = await propose_gold(ctx, "p2", a, b, give, [theirs])
        assert status == 200, t
        mine, other = await _print(ctx, a, subject), await _print(ctx, c, subject)
        assert _err(await propose(ctx, "p1", a, c, [mine], [other])) == (409, "cap_open_sent")
        status, plain = await read_trades(ctx, "r", a, "full")
        assert status == 200 and plain["sent_open"] == []
    scenario(env, body)


# H1: what a player received inside a receive cap's window counts after the
# other party of that trade deleted its account. The caps and the review's
# gold legs read the receiver's own ledger rows, which the deletion leaves in
# place; the trade rows naming the deleted party are gone.

async def _old_gold_received(db, pid):
    """The mutant: the cap's evidence read from the executed trade rows
    (the form before H1)."""
    return [(int(r[0]), float(r[1])) for r in (await db.execute(main.text("""
        SELECT CASE WHEN pair_hi = CAST(:pid AS uuid) THEN a_gold ELSE b_gold END AS amount,
               EXTRACT(EPOCH FROM (now() - executed_at)) AS age
          FROM pc_trades
         WHERE status = 'executed'
           AND ((pair_hi = CAST(:pid AS uuid) AND a_gold > 0) OR (pair_lo = CAST(:pid AS uuid) AND b_gold > 0))
           AND executed_at > now() - make_interval(days => 7)
         ORDER BY executed_at, id
    """), {"pid": pid})).all()]


async def _h1_cap_case(ctx, key, mutant):
    """R receives 2000 from A; A deletes its account (its trade row goes,
    R's ledger rows stay); B offers R 1500 under a cap of 3000 on `key` (the
    other cap set out of reach). (read bounds before B's accept, B's accept)."""
    other = "gold_received_week_max" if key == "gold_received_day_max" else "gold_received_day_max"
    ctx.env.monkeypatch.setitem(_pc.PC_TRADE, key, 3000)
    ctx.env.monkeypatch.setitem(_pc.PC_TRADE, other, 100000)
    if mutant:
        ctx.env.monkeypatch.setattr(main, "_pc_trade_gold_received", _old_gold_received)
    (r, a, b), subject = await _gold_world(ctx, n=3)
    c1, c2 = await _print(ctx, r, subject), await _print(ctx, r, subject)
    status, t1 = await propose_gold(ctx, "p1", a, r, [], [c1], give_gold="2000")
    assert status == 200, t1
    assert (await accept_gold(ctx, "acc1", r, t1))[0] == 200
    assert (await delete_data(ctx, "del", a))[0] == 200
    assert await _val("SELECT count(*) FROM pc_trades WHERE id = $1::uuid", t1["trade_id"]) == 0
    assert await _val("SELECT count(*) FROM gold_transactions WHERE player_id = $1::uuid"
                      " AND reason = 'trade_gold_received'", r.pid) == 1
    status, t2 = await propose_gold(ctx, "p2", b, r, [], [c2], give_gold="1500")
    assert status == 200, t2
    status, seen = await read_caps(ctx, "rr", r)
    assert status == 200, seen
    return seen["bounds"], await accept_gold(ctx, "acc2", r, t2)


@pytest.mark.parametrize("key", ["gold_received_day_max", "gold_received_week_max"])
def test_tg_h1_a_receipt_counts_after_the_other_party_deleted_its_account(env, key):
    bounds, answer = scenario(env, lambda ctx: _h1_cap_case(ctx, key, mutant=False))
    assert (bounds["gold_received_day"], bounds["gold_received_week"]) == (2000, 2000), bounds
    assert _err(answer) == (409, "gold_receive_cap"), answer
    assert 0 < answer[1]["retry_after"] <= 7 * 86400


@pytest.mark.parametrize("key", ["gold_received_day_max", "gold_received_week_max"])
def test_tg_h1_mutant_the_trade_row_evidence_lets_the_second_receipt_through(env, key):
    """The negative control: with the cap's evidence read from the trade rows
    (the form before H1), the deleted party's receipt is gone and B's accept
    passes, so the test above turns red."""
    bounds, answer = scenario(env, lambda ctx: _h1_cap_case(ctx, key, mutant=True))
    assert bounds["gold_received_day"] == 0 and answer[0] == 200, (bounds, answer)


async def _old_review_legs(db, receiver, window_hours):
    """The mutant: the review's legs read from the standing trade rows alone."""
    rows = (await db.execute(main.text("""
        SELECT CASE WHEN t.pair_lo = CAST(:r AS uuid) THEN t.pair_hi ELSE t.pair_lo END AS other,
               CAST('{}' AS text[]) AS rarities_in, CAST('{}' AS text[]) AS rarities_out,
               CASE WHEN t.pair_lo = CAST(:r AS uuid) THEN t.b_gold ELSE t.a_gold END AS gold_in,
               CASE WHEN t.pair_lo = CAST(:r AS uuid) THEN t.a_gold ELSE t.b_gold END AS gold_out
          FROM pc_trades t
         WHERE (t.pair_lo = CAST(:r AS uuid) OR t.pair_hi = CAST(:r AS uuid))
           AND t.status = 'executed'
           AND t.executed_at > now() - make_interval(hours => CAST(:h AS integer))
    """), {"r": receiver, "h": int(window_hours)})).mappings().all()
    return [(str(x["other"]), int(x["gold_in"]), int(x["gold_out"]), int(x["gold_in"]), int(x["gold_out"]))
            for x in rows]


# Fires when the accounts that sent gold sent the receiver 2500 or more in all.
_GOLD_SUM_DOC = {"version": 1, "window_hours": 24,
                 "account_terms": [{"measure": "gold_in", "op": ">=", "value": 1}],
                 "receiver_terms": [{"measure": "gold_in_sum", "op": ">=", "value": 2500}]}


async def _h1_review_case(ctx, mutant):
    """R receives 2000 from A (below the document's sum); A deletes its
    account; R receives 1000 from B. R's marks after B's accept."""
    if mutant:
        ctx.env.monkeypatch.setattr(main, "_pc_trade_review_legs", _old_review_legs)
    (r, a, b), subject = await _gold_world(ctx, doc=_GOLD_SUM_DOC, n=3)
    c1, c2 = await _print(ctx, r, subject), await _print(ctx, r, subject)
    _s, t1 = await propose_gold(ctx, "p1", a, r, [], [c1], give_gold="2000")
    assert (await accept_gold(ctx, "acc1", r, t1))[0] == 200
    assert await _val("SELECT count(*) FROM pc_trade_review_marks") == 0
    assert (await delete_data(ctx, "del", a))[0] == 200
    _s, t2 = await propose_gold(ctx, "p2", b, r, [], [c2], give_gold="1000")
    assert (await accept_gold(ctx, "acc2", r, t2))[0] == 200
    return await _val("SELECT count(*) FROM pc_trade_review_marks WHERE player_id = $1::uuid", r.pid)


def test_tg_h1_the_review_counts_the_gold_of_a_deleted_party(env):
    assert scenario(env, lambda ctx: _h1_review_case(ctx, mutant=False)) == 1


def test_tg_h1_mutant_the_review_without_the_ledger_legs_does_not_fire(env):
    """The negative control of the test above: legs from the standing trade
    rows alone lose A's 2000, and the check does not fire."""
    assert scenario(env, lambda ctx: _h1_review_case(ctx, mutant=True)) == 0


class _EditedDb:
    """A session whose statements run as main sends them, but for `edits`
    ((old, new) pairs applied to a statement's text where `old` occurs, once
    each) and `params` (bound values replaced by name). `after(n)` runs
    after the n-th statement returns. `edited` counts the statements an edit
    changed, so a mutant proves it reached the statement it names."""
    def __init__(self, db, edits=(), params=None, after=None):
        self.db, self.edits, self.params, self.after = db, list(edits), dict(params or {}), after
        self.n, self.edited = 0, 0

    async def execute(self, clause, params=None, **kw):
        sql = clause.text
        for old, new in self.edits:
            if old in sql:
                assert sql.count(old) == 1, old
                sql, self.edited = sql.replace(old, new), self.edited + 1
        if params is not None:
            params = {k: self.params.get(k, v) for k, v in params.items()}
        result = await self.db.execute(main.text(sql), params, **kw)
        self.n += 1
        if self.after is not None:
            await self.after(self.n)
        return result


# FIX 2, N1: a reversal is matched to its receipt by player, reason and trade
# id alone. Both ledger rows carry their own transaction's start (NOW()), so a
# reversal begun before the accept it reverses carries the earlier stamp. The
# case writes a reversal through the route and then moves its two rows to one
# second before the receipt, which is the stamp that interleaving writes.
_N1_MATCH = "AND x.reference_id = g.reference_id)"
_N1_TIMED = "AND x.reference_id = g.reference_id AND x.created_at >= g.created_at)"


async def _n1_case(ctx, mutant):
    """R receives 2000 from A (reversed, the reversal's rows moved earlier
    than the receipt) and 1000 from B (not reversed). (R's receipts by
    amount, the edited-statement count, then, after A and B delete their
    accounts, R's review legs keyed by trade, the count again)."""
    (r, a, b), subject = await _gold_world(ctx, n=3)
    c1, c2 = await _print(ctx, r, subject), await _print(ctx, r, subject)
    # both accepts before the reversal: a reversal starts the parties' cooldown
    _s, t1 = await propose_gold(ctx, "p1", a, r, [], [c1], give_gold="2000")
    assert (await accept_gold(ctx, "acc1", r, t1))[0] == 200
    _s, t2 = await propose_gold(ctx, "p2", b, r, [], [c2], give_gold="1000")
    assert (await accept_gold(ctx, "acc2", r, t2))[0] == 200
    assert (await reverse(ctx, "rev1", t1["trade_id"]))[0] == 200
    await _q("""UPDATE gold_transactions SET created_at = (SELECT g.created_at FROM gold_transactions g
                 WHERE g.reason = 'trade_gold_received' AND g.reference_id = $1) - interval '1 second'
                WHERE reason = 'trade_gold_reversal' AND reference_id = $1""", t1["trade_id"])
    assert await _val("""SELECT count(*) FROM gold_transactions x WHERE x.reason = 'trade_gold_reversal'
                          AND x.reference_id = $1 AND x.created_at < (SELECT g.created_at FROM gold_transactions g
                          WHERE g.reason = 'trade_gold_received' AND g.reference_id = $1)""", t1["trade_id"]) == 2
    edits = [(_N1_MATCH, _N1_TIMED)] if mutant else []
    maker = await ctx.session("n1")
    async with maker() as db:
        proxy = _EditedDb(db, edits)
        receipts = [amount for amount, _age in await main._pc_trade_gold_received(proxy, r.pid)]
        receipts_edited = proxy.edited
    assert (await delete_data(ctx, "del-a", a))[0] == 200
    assert (await delete_data(ctx, "del-b", b))[0] == 200
    assert await _val("SELECT count(*) FROM pc_trades WHERE id = ANY($1::uuid[])",
                      [t1["trade_id"], t2["trade_id"]]) == 0
    async with maker() as db:
        proxy = _EditedDb(db, edits)
        legs = {leg[0]: leg[3] for leg in await main._pc_trade_review_legs(proxy, r.pid, 24)}
        legs_edited = proxy.edited
    return t1["trade_id"], t2["trade_id"], receipts, receipts_edited, legs, legs_edited


def test_tg_n1_a_reversal_stamped_before_its_receipt_still_cancels_it(env):
    """The receipt of the reversed trade counts 0 in the caps and gives no
    review leg; the controls: B's receipt, with no reversal, counts whole,
    and the reversal of A's trade changes nothing of B's."""
    t1, t2, receipts, _re, legs, _le = scenario(env, lambda ctx: _n1_case(ctx, mutant=False))
    assert receipts == [1000], receipts
    assert legs == {"trade:" + t2: 1000}, (t1, legs)


def test_tg_n1_mutant_the_time_condition_back_counts_the_reversed_gold(env):
    """The negative control: fix 1's condition (the reversal's stamp not
    earlier than the receipt's) put back into both statements of main; the
    reversed 2000 counts in the caps and gives a review leg."""
    t1, t2, receipts, receipts_edited, legs, legs_edited = scenario(env, lambda ctx: _n1_case(ctx, mutant=True))
    assert (receipts_edited, legs_edited) == (1, 1)
    assert receipts == [2000, 1000], receipts
    assert legs == {"trade:" + t1: 2000, "trade:" + t2: 1000}, legs


# FIX 2, N2: the review gives each trade at most one leg whatever commits
# between its two reads. The case removes the trade row on another connection
# after the first read returns and before the second runs, as a third
# account's deletion can.

async def _n2_case(ctx, mutant, gone_first):
    (r, a), subject = await _gold_world(ctx, n=2)
    card = await _print(ctx, r, subject)
    _s, t = await propose_gold(ctx, "p", a, r, [], [card], give_gold="2000")
    assert (await accept_gold(ctx, "acc", r, t))[0] == 200
    tid = t["trade_id"]

    async def remove():
        await _q("DELETE FROM pc_trades WHERE id = $1::uuid", tid)
        assert await _val("SELECT count(*) FROM pc_trades WHERE id = $1::uuid", tid) == 0

    async def after(n):
        if n == 1 and not gone_first:
            await remove()
    if gone_first:
        await remove()
    maker = await ctx.session("n2")
    async with maker() as db:
        proxy = _EditedDb(db, params={"seen": []} if mutant else None, after=after)
        legs = [(leg[0], leg[3]) for leg in await main._pc_trade_review_legs(proxy, r.pid, 24)]
    return tid, a.pid, legs


def test_tg_n2_a_trade_whose_row_goes_between_the_two_reads_gives_one_leg(env):
    tid, other, legs = scenario(env, lambda ctx: _n2_case(ctx, mutant=False, gone_first=False))
    assert legs == [(other, 2000)], (tid, legs)


def test_tg_n2_mutant_without_the_exclusion_the_trade_gives_two_legs(env):
    """The negative control: the second read's list of trades the first
    returned emptied; the trade gives its row's leg and its ledger leg."""
    tid, other, legs = scenario(env, lambda ctx: _n2_case(ctx, mutant=True, gone_first=False))
    assert sorted(legs) == sorted([(other, 2000), ("trade:" + tid, 2000)]), legs


def test_tg_n2_control_a_trade_whose_row_went_before_the_first_read_gives_its_ledger_leg_once(env):
    tid, _other, legs = scenario(env, lambda ctx: _n2_case(ctx, mutant=False, gone_first=True))
    assert legs == [("trade:" + tid, 2000)], legs


# FIX 2, N3: any failure of the parse of the stored parameters document reads
# params_invalid. The case needs a document that the test database STORES and
# the running Python's parser REFUSES (RecursionError). Both limits belong to
# the platform, so both are measured here and never assumed: per shape (nested
# arrays, nested objects) the parser's first refused depth, by a ladder and a
# bisection, then whether the database stores a document of _N3_MARGIN times
# that depth (the case's own UPDATE, in a savepoint). The first refused depth
# moves by a few levels with the caller's own stack: on this VM (Windows,
# Python 3.12.10) nested arrays were refused from 2998 at a script's top level
# and from 2973 inside this file's event loop, where a document of depth 2973
# then parsed in the case; the margin keeps the stored document refused at
# every caller. Stored: the cases run on it. Not stored in either shape: the
# premise node asserts that, and the three dependent nodes are NOT RUN on that
# platform (skipped, the numbers in the reason). On the Linux seat (Python
# 3.12.15) depth 5000 parses.
_N3_LADDER = (1500, 3000, 6000, 12000, 24000, 48000)
_N3_SHAPES = ("array", "object")
_N3_STORE_SQL = "UPDATE pc_trade_review_params SET doc = CAST($1 AS jsonb) WHERE id = 1"
_N3_PARSER = {}
_N3_MARGIN = 2


def _n3_nested(depth, shape):
    if shape == "array":
        return "[" * depth + "]" * depth
    return '{"a": ' * depth + "0" + "}" * depth


def _n3_refused(text_):
    """True when json.loads raises RecursionError on `text_`; a parse is
    False; any other exception passes on."""
    try:
        json.loads(text_)
    except RecursionError:
        return True
    return False


def _n3_parser_depth(shape):
    """The first depth of `shape` that json.loads refuses on the running
    Python, or None when no rung of _N3_LADDER is refused. Once per process."""
    if shape not in _N3_PARSER:
        lo, hi = 0, None
        for rung in _N3_LADDER:
            if _n3_refused(_n3_nested(rung, shape)):
                hi = rung
                break
            lo = rung
        if hi is not None:
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if _n3_refused(_n3_nested(mid, shape)):
                    hi = mid
                else:
                    lo = mid
        _N3_PARSER[shape] = hi
    return _N3_PARSER[shape]


async def _n3_store():
    """Store on the parameters row, shape by shape, a document of _N3_MARGIN
    times the parser's first refused depth for that shape, each try in a
    savepoint. (shape stored or None, {shape: the depth tried}, {shape: the
    database error's first line}, max_stack_depth). Needs the row
    (_gold_world writes it)."""
    depths = {shape: None if _n3_parser_depth(shape) is None else _N3_MARGIN * _n3_parser_depth(shape)
              for shape in _N3_SHAPES}
    errors = {}
    conn = await _connect("n3_store")
    try:
        stack = await conn.fetchval("SHOW max_stack_depth")
        async with conn.transaction():
            for shape in _N3_SHAPES:
                if depths[shape] is None:
                    continue
                try:
                    async with conn.transaction():                     # a savepoint
                        await conn.execute(_N3_STORE_SQL, _n3_nested(depths[shape], shape))
                except Exception as e:
                    errors[shape] = "%s: %s" % (type(e).__name__, (str(e).splitlines() or [""])[0][:200])
                    continue
                return shape, depths, errors, stack
    finally:
        await conn.close()
    return None, depths, errors, stack


class _SqlTap:
    """A session whose statements run unchanged; `sql` keeps their text."""
    def __init__(self, db):
        self.db, self.sql = db, []

    async def execute(self, clause, params=None, **kw):
        self.sql.append(clause.text)
        return await self.db.execute(clause, params, **kw)


async def _old_review_params(db):
    """The mutant: the parse's catch narrowed back to ValueError (the read as
    main's, the document as text)."""
    row = (await db.execute(main.text(
        "SELECT CAST(doc AS text) AS doc, digest FROM pc_trade_review_params WHERE id = 1"))).mappings().first()
    if row is None:
        return None, None
    doc = row["doc"]
    if isinstance(doc, (str, bytes)):
        try:
            doc = json.loads(doc)
        except ValueError as e:
            raise main._PcTradeParamsUnparsed() from e
    return doc, row["digest"]


async def _decoded_review_params(db):
    """The second mutant: main's catch, but the document read as jsonb, so the
    driver's codec (SQLAlchemy's asyncpg dialect, json.loads) parses it inside
    the statement, outside the catch."""
    row = (await db.execute(main.text(
        "SELECT doc, digest FROM pc_trade_review_params WHERE id = 1"))).mappings().first()
    if row is None:
        return None, None
    doc = row["doc"]
    if isinstance(doc, (str, bytes)):
        try:
            doc = json.loads(doc)
        except Exception as e:
            raise main._PcTradeParamsUnparsed() from e
    return doc, row["digest"]


def _n3_no_rung():
    return "no rung of %s is refused by json.loads on Python %s (%s): the top rung %d parses" % (
        list(_N3_LADDER), sys.version.split()[0], sys.platform, _N3_LADDER[-1])


def _n3_not_stored(depths, errors, stack):
    return ("the test database stores no document the parser refuses on Python %s (%s): the parser's first "
            "refused depths %s, the depths tried %s, database errors %s, max_stack_depth %s" % (
                sys.version.split()[0], sys.platform, dict(_N3_PARSER), depths, errors, stack))


async def _n3_case(ctx, mutant):
    """("fail" | "skip", reason) when the premise does not hold here, else
    ("run", the measures and the answers)."""
    if all(_n3_parser_depth(shape) is None for shape in _N3_SHAPES):
        return "fail", _n3_no_rung()
    (a, b, c), subject = await _gold_world(ctx, n=3)
    card, card2 = await _print(ctx, b, subject), await _print(ctx, b, subject)
    mine, theirs = await _print(ctx, c, subject), await _print(ctx, a, subject)
    _s, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="10")
    assert _s == 200, t
    shape, depths, errors, stack = await _n3_store()
    if shape is None:
        return "skip", _n3_not_stored(depths, errors, stack)
    maker = await ctx.session("n3")
    async with maker() as db:
        # the cause, beside the answer: main's own read of the row raises the
        # unparsed signal from a RecursionError, and the text that main's own
        # statement returns is refused by the parser here
        tap = _SqlTap(db)
        try:
            await main._pc_trade_review_params(tap)
            cause = None
        except main._PcTradeParamsUnparsed as e:
            cause = type(e.__cause__).__name__
        stored = (await db.execute(main.text(tap.sql[0]))).mappings().first()["doc"]
        refused = _n3_refused(stored) if isinstance(stored, str) else "not text: %s" % type(stored).__name__
    if mutant:
        ctx.env.monkeypatch.setattr(main, "_pc_trade_review_params",
                                    _decoded_review_params if mutant == "decoded" else _old_review_params)
    async with maker() as db:
        try:
            state = (await main._pc_trade_gold_state(db))[0]
        except Exception as e:
            state = type(e).__name__
    read = await read_caps(ctx, "read", b)
    acc = await accept_gold(ctx, "acc", b, t)
    # the new proposals go from C: one open trade per pair, and t stands open
    prop = await propose_gold(ctx, "p2", c, b, [], [card2], give_gold="10")
    _s, plain = await propose(ctx, "pc", c, a, [mine], [theirs])
    assert _s == 200, plain
    cards = await accept(ctx, "ac", a, plain)
    return "run", SimpleNamespace(shape=shape, depth=depths[shape], cause=cause, refused=refused, state=state,
                                  read=read, acc=acc, prop=prop, cards=cards, balances=await _balances(a, b),
                                  status=await _status(t["trade_id"]))


def _n3_run(env, mutant):
    kind, got = scenario(env, lambda ctx: _n3_case(ctx, mutant))
    if kind == "fail":
        pytest.fail(got)
    if kind == "skip":
        pytest.skip(got)
    return got


async def _n3_premise(ctx):
    if all(_n3_parser_depth(shape) is None for shape in _N3_SHAPES):
        return "fail", _n3_no_rung()
    await _gold_world(ctx)
    return "measured", await _n3_store()


def test_tg_n3_the_premise_the_parser_refuses_a_depth_the_database_stores_or_the_database_refuses_it(env):
    """The premise, measured on the running platform: per shape, the first
    depth json.loads refuses (a rung of the ladder refused, then the exact
    depth by bisection; no rung refused FAILS), and the parser refuses
    _N3_MARGIN times it. Then either the database stores a document of that
    depth in one shape (the three cases below run on it), or it refuses every
    shape with its own error: this node asserts that and warns the numbers,
    the errors and max_stack_depth, and the three cases are NOT RUN here
    (skipped)."""
    kind, got = scenario(env, _n3_premise)
    if kind == "fail":
        pytest.fail(got)
    shape, depths, errors, stack = got
    for s in _N3_SHAPES:
        if depths[s] is not None:
            assert _n3_refused(_n3_nested(depths[s], s)), (s, depths, dict(_N3_PARSER))
    if shape is None:
        assert set(errors) == {s for s in _N3_SHAPES if depths[s] is not None} and errors, (depths, errors)
        warnings.warn(_n3_not_stored(depths, errors, stack))
    else:
        assert shape in _N3_SHAPES and depths[shape] is not None, (shape, depths)


def test_tg_n3_a_document_the_parser_cannot_take_reads_params_invalid(env):
    """Gold off by params_invalid, and for the cause: main's own read raises
    the unparsed signal from a RecursionError, and the text its statement
    returns is refused by the parser. The capable read answers 200 with
    gold_on false and the offer's gold_block gold_off, the gold accept and a
    new gold proposal answer 409 gold_off, nothing moves, and a trade of cards
    executes."""
    got = _n3_run(env, mutant=False)
    assert (got.cause, got.refused) == ("RecursionError", True), (got.shape, got.depth, got.cause, got.refused)
    assert got.state == "params_invalid", got.state
    read = got.read
    assert read[0] == 200 and read[1]["bounds"]["gold_on"] is False, read
    assert [o.get("gold_block") for o in read[1]["offers"]] == ["gold_off"], read[1]["offers"]
    assert _err(got.acc) == (409, "gold_off") and _err(got.prop) == (409, "gold_off"), (got.acc, got.prop)
    assert got.cards[0] == 200, got.cards
    assert got.balances == [3000, 3000] and got.status == "proposed"


def test_tg_n3_mutant_the_catch_narrowed_to_valueerror_answers_500(env):
    """The negative control: the catch of fix 1 (ValueError only) lets the
    parser's RecursionError reach the capable read, the accept and the
    proposal as 500s."""
    got = _n3_run(env, mutant=True)
    assert got.state == "RecursionError", got.state
    for answer in (got.read, got.acc, got.prop):
        assert answer[0] == 500 and str(answer[1]).startswith("RecursionError"), answer


def test_tg_n3_mutant_the_document_read_as_jsonb_answers_500(env):
    """The second negative control: every parse failure caught, but the read
    selecting doc as jsonb, so the driver parses it inside the statement; its
    RecursionError reaches the same three answers as 500s. The text read is
    what puts the parse inside the catch."""
    got = _n3_run(env, mutant="decoded")
    assert got.state == "RecursionError", got.state
    for answer in (got.read, got.acc, got.prop):
        assert answer[0] == 500 and str(answer[1]).startswith("RecursionError"), answer


# H2: (a) a spent propose nonce answers its stored trade only to a request of
# the same terms and generation; (b) decline and cancel hand a
# second-generation trade only to a caller that states the capability.

async def _old_replay(db, request, actor_pid, nonce, digest, gen2):
    """The replay before H2 (the negative control): the stored trade for any
    request under the spent nonce, whatever its terms."""
    spent = (await db.execute(main.text("""
        SELECT trade_id FROM pc_trade_spent_nonces
         WHERE proposer = CAST(:actor AS uuid) AND propose_nonce = CAST(:nonce AS text)
    """), {"actor": actor_pid, "nonce": nonce})).scalar_one_or_none()
    if spent is None:
        return None
    view = await main._pc_trade_projection(db, request, str(spent), actor_pid)
    if view is None:
        raise main._pc_trade_refusal("already_processed", permanent=True)
    return {**view, "replayed": True}


async def _h2_replay_case(ctx, mutant):
    if mutant:
        ctx.env.monkeypatch.setattr(main, "_pc_trade_replay", _old_replay)
    (a, b), subject = await _gold_world(ctx)
    mine, theirs, other = await _print(ctx, a, subject), await _print(ctx, b, subject), await _print(ctx, b, subject)
    nonce = _nonce()
    status, first = await propose(ctx, "p", a, b, [mine], [theirs], nonce=nonce)
    assert status == 200 and first["replayed"] is False, first
    same = await propose(ctx, "same", a, b, [mine], [theirs], nonce=nonce)
    terms = await propose(ctx, "terms", a, b, [mine], [other], nonce=nonce)
    gen = await propose_gold(ctx, "gen", a, b, [mine], [theirs], give_gold="10", nonce=nonce)
    rows = await _val("SELECT count(*) FROM pc_trades")
    return first, same, terms, gen, rows


def test_tg_h2_a_spent_propose_nonce_answers_only_the_same_terms(env):
    first, same, terms, gen, rows = scenario(env, lambda ctx: _h2_replay_case(ctx, mutant=False))
    assert same[0] == 200 and same[1]["replayed"] is True and same[1]["trade_id"] == first["trade_id"], same
    assert _err(terms) == (409, "already_processed"), terms
    assert _err(gen) == (409, "already_processed"), gen
    assert rows == 1


def test_tg_h2_mutant_the_replay_without_the_terms_answers_the_stored_trade(env):
    """The negative control: the replay before H2 answers the first trade to
    the request of other terms and to the second-generation request."""
    first, same, terms, gen, rows = scenario(env, lambda ctx: _h2_replay_case(ctx, mutant=True))
    assert terms[0] == 200 and terms[1]["trade_id"] == first["trade_id"], terms
    assert gen[0] == 200 and gen[1]["trade_id"] == first["trade_id"], gen


async def _close_caps(ctx, name, fn, action, actor, trade, caps):
    nonce = _nonce()
    sig = _sign(_pc.canon_trade(actor.steam, nonce, action, trade["trade_id"], trade["digest"]))
    kw = {} if caps is None else {"caps": caps}
    return await _call(ctx, name, fn, request=REQ, steam_id=actor.steam, sig=sig, nonce=nonce,
                       trade_id=trade["trade_id"], digest=trade["digest"], **kw)


async def _h2_close_case(ctx, action, mutant):
    if mutant:
        ctx.env.monkeypatch.setattr(main, "_pc_trade_caps", lambda caps: True)
    fn = main.pc_trade_decline if action == "decline" else main.pc_trade_cancel
    (a, b, c), subject = await _gold_world(ctx, n=3)
    card = await _print(ctx, b, subject)
    _s, gold = await propose_gold(ctx, "p2", a, b, [], [card], give_gold="10")
    mine, theirs = await _print(ctx, a, subject), await _print(ctx, c, subject)
    _s, first = await propose(ctx, "p1", a, c, [mine], [theirs])       # another pair: no cooldown between
    plain = await _close_caps(ctx, "plain", fn, action, b if action == "decline" else a, gold, None)
    row = await _q("SELECT status, closed_at, closed_by, close_nonce FROM pc_trades WHERE id = $1::uuid",
                   gold["trade_id"])
    capable = await _close_caps(ctx, "capable", fn, action, b if action == "decline" else a, gold,
                                _pc.TRADE_GEN2_CAPS)
    gen1 = await _close_caps(ctx, "gen1", fn, action, c if action == "decline" else a, first, None)
    return plain, tuple(row[0]), capable, gen1


@pytest.mark.parametrize("action", ["decline", "cancel"])
def test_tg_h2_a_close_hands_a_second_generation_trade_only_to_a_capable_caller(env, action):
    plain, row, capable, gen1 = scenario(env, lambda ctx: _h2_close_case(ctx, action, mutant=False))
    assert _err(plain) == (409, "outdated"), plain
    assert row == ("proposed", None, None, None), row                 # nothing written
    state = "declined" if action == "decline" else "cancelled"
    assert capable[0] == 200 and capable[1]["state"] == state and capable[1]["give_gold"] in (0, 10), capable
    assert gen1[0] == 200 and gen1[1]["state"] == state and "give_gold" not in gen1[1], gen1


@pytest.mark.parametrize("action", ["decline", "cancel"])
def test_tg_h2_mutant_a_close_without_the_capability_gate_hands_the_body(env, action):
    """The negative control: with the capability check passing for every
    caller, the caller without the word receives the trade with its gold."""
    plain, _row, _capable, _gen1 = scenario(env, lambda ctx: _h2_close_case(ctx, action, mutant=True))
    assert plain[0] == 200 and "give_gold" in plain[1], plain


# M4: propose through the request path (the framework's validation and the
# middlewares), so the request bound of give and get is what it measures.

async def _http_propose(ctx, name, actor, to, give, get):
    import httpx
    maker = await ctx.session(name)

    async def override():
        async with maker() as db:
            yield db
    nonce = _nonce()
    try:
        digest = _pc.trade_digest(_pc.trade_items(actor.steam, give, to.steam, get))
    except ValueError:
        digest = _digest(actor.steam, give, to.steam, get)
    params = {"steam_id": actor.steam, "nonce": nonce, "to": to.steam, "give": ",".join(give),
              "get": ",".join(get), "digest": digest,
              "sig": _sign(_pc.canon_trade(actor.steam, nonce, "propose", to.steam, digest))}
    main.app.dependency_overrides[main.get_db] = override
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app, raise_app_exceptions=False),
                                     base_url="http://trade-gold",
                                     headers={"X-Mod-Version": main.INVITE_FLOOR_VERSION}) as c:
            r = await c.post("/api/v1/pc/trades/propose", params=params)
    finally:
        main.app.dependency_overrides.pop(main.get_db, None)
    return r.status_code, r.json()


def test_tg_m4_the_side_field_bound_is_derived_from_the_setting():
    assert main._PC_TRADE_SIDE_FIELD_MAX == _pc.PC_TRADE["prints_per_side_max_gen2"] * 37 - 1 == 554


@pytest.mark.parametrize("n", [15, 16])
def test_tg_m4_fifteen_prints_a_side_through_the_request_path(env, n):
    """At the bound (15 a side) the proposal is admitted and stored; above it
    (16) the framework refuses the field before the route runs, nothing
    stored."""
    async def body(ctx):
        (a, b), subject = await _gold_world(ctx)
        give = [await _print(ctx, a, subject) for _ in range(n)]
        get = [await _print(ctx, b, subject) for _ in range(n)]
        answer = await _http_propose(ctx, "p", a, b, give, get)
        return answer, await _val("SELECT count(*) FROM pc_trades")
    (status, out), rows = scenario(env, body)
    if n == 15:
        assert status == 200 and len(out["give"]) == 15 and len(out["get"]) == 15, (status, out)
        assert rows == 1
    else:
        assert status == 422 and out["detail"][0]["type"] == "string_too_long", (status, out)
        assert out["detail"][0]["ctx"]["max_length"] == 554 and rows == 0


@pytest.mark.parametrize("n", [3, 4, 6])
def test_tg_m4_a_released_clients_request_receives_mains_answer(env, n):
    """The generation off (as it lands): 3 a side is admitted with main's key
    set; 4 (a list within main's field bound) answers main's 422 bad_request;
    6 (beyond main's field bound of 200, which answered the framework's 422)
    now answers the route's 422 bad_request. A released client sends at most
    3 a side."""
    async def body(ctx):
        (a, b), subject = await _world(ctx)
        give = [await _print(ctx, a, subject) for _ in range(n)]
        get = [await _print(ctx, b, subject) for _ in range(min(n, 3))]
        return await _http_propose(ctx, "p", a, b, give, get)
    status, out = scenario(env, body)
    if n == 3:
        assert status == 200 and "give_gold" not in out and out["replayed"] is False, (status, out)
    else:
        assert status == 422 and out["detail"]["error"] == "bad_request", (status, out)


# M5: the real sign-in check. The env fixture replaces main's strict session
# check for every call; a call below that carries a session token runs main's
# own function instead (captured here, at import, before any fixture runs),
# against a steam_sessions row the test writes. Calls without a token (the
# setup's proposals) keep the fixture's replacement.
_REAL_STRICT_SESSION = main._strict_steam_session_ok


async def _strict_by_token(request, steam_id, db):
    if request is not None and request.headers.get("X-Session-Token"):
        return await _REAL_STRICT_SESSION(request, steam_id, db)
    return True


async def _signed_in(ctx, player, verified=True):
    """A request carrying a session token of `player`, its row written."""
    ctx.env.monkeypatch.setattr(main, "_strict_steam_session_ok", _strict_by_token)
    token = "tg-session-%s-%s" % (player.pid, _nonce())
    await _q("""INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at)
                VALUES ($1, $2, $3, now(), now() + interval '1 hour')""",
             player.steam, hashlib.sha256(token.encode()).hexdigest(), verified)
    return SimpleNamespace(headers={"X-Session-Token": token}, client=SimpleNamespace(host="127.0.0.1"),
                           query_params={}, url=SimpleNamespace(path="/"))


async def _accept_as(ctx, name, actor, trade, action, request):
    nonce = _nonce()
    sig = _sign(_pc.canon_trade(actor.steam, nonce, action, trade["trade_id"], trade["digest"]))
    return await _call(ctx, name, main.pc_trade_accept, request=request, steam_id=actor.steam, sig=sig,
                       nonce=nonce, trade_id=trade["trade_id"], digest=trade["digest"], action=action)


_LOCKS_AFTER_L0 = (r"SELECT pg_try_advisory_xact_lock", r".*FOR NO KEY UPDATE", r"UPDATE ", r"INSERT ", r"DELETE ")


async def _m5_case(ctx, mutant):
    if mutant:
        ctx.env.monkeypatch.setattr(main, "_pc_trade_gen2", lambda t: False)
    (a, b), subject = await _gold_world(ctx)
    card = await _print(ctx, b, subject)
    _s, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="10")
    unverified = await _accept_as(ctx, "unverified", b, t, "accept", await _signed_in(ctx, b, verified=False))
    plain = await _accept_as(ctx, "plain", b, t, "accept", await _signed_in(ctx, b))
    flat = [" ".join(s.split()) for s in ctx.statements("plain")]
    return unverified, plain, flat, await _status(t["trade_id"])


def test_tg_m5_a_plain_accept_of_a_gold_trade_is_outdated_after_the_sign_in_and_before_l1(env):
    """The sign-in runs main's own check: an unverified session is refused
    with 401; a verified one reaches the generation check, which answers 409
    outdated after L0, the session read and the trade row's plain read, and
    before L1: no try-lock, no row lock, no write."""
    unverified, plain, flat, status = scenario(env, lambda ctx: _m5_case(ctx, mutant=False))
    assert unverified[0] == 401 and unverified[1] == "session_required", unverified
    assert _err(plain) == (409, "outdated"), plain
    assert any(s.startswith("SELECT pg_advisory_xact_lock_shared(") for s in flat), flat
    assert any(s.startswith("SELECT steam_id, verified, expires_at FROM steam_sessions ") for s in flat), flat
    assert [s for s in flat if any(re.match(p, s) for p in _LOCKS_AFTER_L0)] == [], flat
    assert status == "proposed"


def test_tg_m5_mutant_without_the_generation_check_the_plain_accept_locks(env):
    """The negative control: with the generation check reading every trade
    as first-generation, the plain accept takes L1 and the row locks."""
    _unverified, plain, flat, _status_ = scenario(env, lambda ctx: _m5_case(ctx, mutant=True))
    assert [s for s in flat if any(re.match(p, s) for p in _LOCKS_AFTER_L0)] != [], (plain, flat)


# M6: the gold-state helper fails toward off. `_old_gold_state` is the helper
# before M6 (the negative control).

async def _old_gold_state(db):
    doc = digest = None
    if not _pc.PC_TRADE["enabled"]:
        reason = "switch"
    elif _pc.PC_TRADE_GEN2_MIN_CLIENT is None:
        reason = "version"
    else:
        row = (await db.execute(main.text(
            "SELECT doc, digest FROM pc_trade_review_params WHERE id = 1"))).mappings().first()
        if row is not None:
            doc, digest = row["doc"], row["digest"]
            if isinstance(doc, (str, bytes)):
                doc = json.loads(doc)
        if doc is None:
            reason = "params_missing"
        elif _pc.review_params_problem(doc) is not None:
            reason, doc = "params_invalid", None
        else:
            reason = "on"
    return reason, doc, digest


async def _m6_unreadable_case(ctx, mutant):
    if mutant:
        ctx.env.monkeypatch.setattr(main, "_pc_trade_gold_state", _old_gold_state)
    (a, b), subject = await _gold_world(ctx)
    card, other = await _print(ctx, b, subject), await _print(ctx, b, subject)
    _s, t = await propose_gold(ctx, "p", a, b, [], [card], give_gold="10")
    await read_caps(ctx, "warm", b)
    holder = await _connect("m6_holder")
    try:
        tx = holder.transaction()
        await tx.start()
        await holder.execute("LOCK TABLE pc_trade_review_params IN ACCESS EXCLUSIVE MODE")
        read = await read_caps(ctx, "read", b)
        acc = await accept_gold(ctx, "acc", b, t)
        prop = await propose_gold(ctx, "p2", a, b, [], [other], give_gold="10")
        await tx.rollback()
    finally:
        await holder.close()
    return read, acc, prop, await _balances(a, b), await _status(t["trade_id"])


def test_tg_m6_an_unreadable_parameters_read_turns_gold_off(env):
    """The parameters row held by another transaction past lock_timeout: the
    capable read answers 200 with gold_on false and the open gold offer's
    gold_block gold_off; the accept and a new gold proposal answer 409
    gold_off; nothing moves."""
    read, acc, prop, balances, status = scenario(env, lambda ctx: _m6_unreadable_case(ctx, mutant=False))
    assert read[0] == 200 and read[1]["bounds"]["gold_on"] is False, read
    assert [o.get("gold_block") for o in read[1]["offers"]] == ["gold_off"], read[1]["offers"]
    assert _err(acc) == (409, "gold_off") and _err(prop) == (409, "gold_off"), (acc, prop)
    assert balances == [3000, 3000] and status == "proposed"


def test_tg_m6_mutant_the_unguarded_read_answers_busy(env):
    read, acc, prop, _balances_, _status_ = scenario(env, lambda ctx: _m6_unreadable_case(ctx, mutant=True))
    assert _err(read) == (409, "busy") and _err(acc) == (409, "busy") and _err(prop) == (409, "busy"), (read, acc, prop)


class _DecodedDb:
    """A session whose parameters read answers a document a decoding driver
    hands back for a stored JSON string ('{bad', not JSON text)."""
    def __init__(self, doc):
        self.doc = doc

    def begin_nested(self):
        class _Nested:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False
        return _Nested()

    async def execute(self, *a, **k):
        doc = self.doc

        class _R:
            def mappings(self):
                return self

            def first(self):
                return {"doc": doc, "digest": "d" * 64}
        return _R()


@pytest.mark.parametrize("doc", ["{bad", '"{bad"', "[1, 2]", "7"])
def test_tg_m6_a_document_that_does_not_parse_reads_params_invalid(monkeypatch, doc):
    monkeypatch.setattr(_pc, "PC_TRADE_GEN2_MIN_CLIENT", GOLD_CLIENT)
    monkeypatch.setitem(_pc.PC_TRADE, "enabled", True)
    reason, got, _digest = asyncio.run(main._pc_trade_gold_state(_DecodedDb(doc)))
    assert (reason, got) == ("params_invalid", None)


def test_tg_m6_mutant_the_helper_before_m6_raises_on_a_document_that_does_not_parse(monkeypatch):
    monkeypatch.setattr(_pc, "PC_TRADE_GEN2_MIN_CLIENT", GOLD_CLIENT)
    monkeypatch.setitem(_pc.PC_TRADE, "enabled", True)
    with pytest.raises(ValueError):
        asyncio.run(_old_gold_state(_DecodedDb("{bad")))


# C6, measured (ruling point 8): the statements one accept sends, counted on
# the accepting client's own connection (Ctx's before_cursor_execute log; the
# driver's BEGIN and COMMIT are not statements of that log). Every statement
# is named by the first pattern below it matches, and an unnamed one fails.
# The parts, in the order the accept sends them:
#   AT 2 (the two SET LOCAL timeouts), L0 1 (the actor's own identity key,
#   shared and blocking), the strict session check 3 (savepoint, the
#   steam_sessions row, release: the accept runs main's own check against a
#   session row the test writes), the actor's players row 1, A2 the trade row 1, A5
#   the subjects 1, L1 one try-lock PER IDENTITY (the proposer and each
#   distinct subject, the actor left out: 1 to 31 at 30 prints), A6 (L2) 1, A7
#   the claim 1, L3 the two players rows 2, L4 ONE PER PRINT, A10 the recheck
#   5 (the parties, the freeze, the holds, the executed counts, the reversal
#   cool-down), A11 the two moves 2, A12 the status 1, A12b the pattern check
#   7 (savepoint, the parameters row, per party one read of the standing
#   trade rows and one of its own ledger's gold of trades whose row is gone,
#   release), A14 the answer's two reads 2.
# Fixed part: 30 without gold; with gold A10b adds 9 (the parameters row in
# its own savepoint (3), the pauses, the amount and cap read from the
# receiver's ledger, the debit, the credit, the ledger rows in one INSERT, the
# mark): 39. Total = 30 (+9 with gold) + L1 + the prints.
_C6_PARTS = (
    ("AT", r"SET LOCAL (lock|statement)_timeout "),
    ("L0", r"SELECT pg_advisory_xact_lock_shared\("),
    ("session", r"SELECT steam_id, verified, expires_at FROM steam_sessions "),
    ("actor", r"SELECT players\.id, players\.steam_id, "),
    ("A6", r"SELECT t\.id, t\.pair_lo, .* FOR NO KEY UPDATE OF t$"),
    ("A2+A14 trade row", r"SELECT t\.id, t\.pair_lo, "),
    ("A5", r"SELECT DISTINCT s\.steam_id FROM pc_prints "),
    ("L1", r"SELECT pg_try_advisory_xact_lock_shared\("),
    ("A7", r"UPDATE pc_trades SET status = 'executing'"),
    ("L3", r"SELECT id FROM players WHERE id = CAST\(\$1 AS uuid\) FOR NO KEY UPDATE$"),
    ("L4", r"SELECT pr\.id, pr\.owner_player_id, .*FOR NO KEY UPDATE OF pr$"),
    ("A10 parties", r"SELECT p\.id, p\.steam_id, \(p\.deleted_at IS NULL\) AS live"),
    ("A10 freeze", r"SELECT CEIL\(EXTRACT\(EPOCH FROM \(max\(x\.executed_at\)"),
    ("A10 holds", r"SELECT 1 FROM pc_trade_holds "),
    ("A10 counts", r"SELECT \(SELECT count\(\*\) FROM pc_trades WHERE status IN "),
    ("A10 cool-down", r"SELECT CEIL\(EXTRACT\(EPOCH FROM \(max\(reversed_at\)"),
    ("A10b+A12b parameters", r"SELECT CAST\(doc AS text\) AS doc, digest FROM pc_trade_review_params "),
    ("A10b pauses", r"SELECT player_id FROM pc_trade_gold_pauses "),
    ("A10b amount", r"SELECT g\.amount \+ COALESCE\(\(SELECT sum\(x\.amount\) "),
    ("A10b debit", r"UPDATE players SET gold_spent = "),
    ("A10b credit", r"UPDATE players SET gold_earned = "),
    ("A10b ledger", r"INSERT INTO gold_transactions "),
    ("A10b mark", r"UPDATE pc_trades SET gold_moved_at = "),
    ("A11", r"UPDATE pc_prints SET owner_player_id = "),
    ("A12", r"UPDATE pc_trades SET status = 'executed'"),
    ("savepoints", r"(RELEASE )?SAVEPOINT \w+$"),          # the session check's, A10b's and A12b's
    ("A12b legs", r"SELECT CAST\(t\.id AS text\) AS trade, CASE WHEN t\.pair_lo = "),
    ("A12b ledger legs", r"SELECT g\.reference_id AS trade, "),
    ("A14 prints", r"SELECT pr\.id AS print_id, "),
)
_C6_FIXED = {"AT": 2, "L0": 1, "session": 1, "actor": 1, "A2+A14 trade row": 2, "A5": 1, "A6": 1, "A7": 1, "L3": 2,
             "A10 parties": 1, "A10 freeze": 1, "A10 holds": 1, "A10 counts": 1, "A10 cool-down": 1,
             "A10b+A12b parameters": 1, "A11": 2, "A12": 1, "savepoints": 4, "A12b legs": 2, "A12b ledger legs": 2,
             "A14 prints": 1}
_C6_GOLD = {"savepoints": 2, "A10b+A12b parameters": 1, "A10b pauses": 1, "A10b amount": 1, "A10b debit": 1,
            "A10b credit": 1, "A10b ledger": 1, "A10b mark": 1}
assert sum(_C6_FIXED.values()) == 30 and sum(_C6_GOLD.values()) == 9


def _c6_parts(statements):
    got, unnamed = {}, []
    for s in statements:
        flat = " ".join(s.split())
        name = next((n for n, p in _C6_PARTS if re.match(p, flat)), None)
        if name is None:
            unnamed.append(flat[:160])
        else:
            got[name] = got.get(name, 0) + 1
    return got, unnamed


def _c6_want(prints, identities, gold):
    want = dict(_C6_FIXED, L1=identities, L4=prints)
    for k, v in (_C6_GOLD.items() if gold else ()):
        want[k] = want.get(k, 0) + v
    return want


# The accept reads process state of main that is kept by time and refreshed
# by a statement of its own, on the caller's connection, inside a savepoint:
# the service set (main._service_player_uuids; an empty set, as in this
# database, is asked again after about a minute) and the rank colours
# (main._rank_colors, five minutes). A refresh that falls due inside the
# counted accept would add its statements to the count. _c6_stale makes both
# due just before each counted accept; the hold (the warm-up trade below)
# then refreshes them, and every other state the accept's path keeps by time,
# outside the count. _C6_REFRESH are their statements, by text, in the order
# the accept reaches them (the recheck's service guard, then the answer's
# face context): the control test meets exactly these without the hold.
_C6_REFRESH = (
    "SELECT id::text FROM players WHERE steam_id = ANY(CAST($1 AS text[]))",
    "SELECT rank_role_colors.name, rank_role_colors.color_hex, rank_role_colors.updated_at FROM rank_role_colors",
)


def _c6_stale(ctx):
    """Both time-kept states due now (the test's monkeypatch restores them)."""
    ctx.env.monkeypatch.setattr(main, "_service_player_uuid_cache", None)
    ctx.env.monkeypatch.setitem(main._rank_colors_cache, "ok", False)
    ctx.env.monkeypatch.setitem(main._rank_colors_cache, "failed_at", None)


async def _c6_accept(ctx, a, b, subjects, n, gold, name, warm):
    """One counted accept of a's n-for-n trade to b. Everything it needs is
    made first; then the time-kept states are made due; then, when `warm` is
    a pair of OTHER players (c, d), the hold: c's trade of the same shape to
    d, accepted by d through the same session path on its own connection (not
    counted), so that the counted accept a moment later finds every
    time-kept state of its path fresh. `warm` None is the control: no hold."""
    give = [await _print(ctx, a, subjects[i % len(subjects)]) for i in range(n)]
    get = [await _print(ctx, b, subjects[(n + i) % len(subjects)]) for i in range(n)]
    status, t = await propose_gold(ctx, "p_" + name, a, b, give, get, give_gold="100" if gold else None)
    assert status == 200, t
    # the real session path (M7): a token of b's verified session, main's own
    # check reading it
    request = await _signed_in(ctx, b)
    if warm is not None:
        c, d = warm
        wgive = [await _print(ctx, c, subjects[i % len(subjects)]) for i in range(n)]
        wget = [await _print(ctx, d, subjects[(n + i) % len(subjects)]) for i in range(n)]
        status, wt = await propose_gold(ctx, "wp_" + name, c, d, wgive, wget, give_gold="100" if gold else None)
        assert status == 200, wt
        wrequest = await _signed_in(ctx, d)
    _c6_stale(ctx)
    if warm is not None:
        status, wdone = await _accept_as(ctx, "w_" + name, d, wt, _pc.TRADE_GEN2_ACCEPT, wrequest)
        assert status == 200, wdone
    status, done = await _accept_as(ctx, name, b, t, _pc.TRADE_GEN2_ACCEPT, request)
    assert status == 200, done
    return ctx.statements(name)


_C6_CASES = ((15, 1, False, 62), (15, 1, True, 71), (15, 30, True, 100), (1, 1, False, 34))


def _c6_scenario(env, hold):
    """The four counted accepts, each with the hold or (control) without."""
    async def body(ctx):
        k_all = len(_C6_CASES)
        traders, subject = await _gold_world(ctx, n=(4 if hold else 2) * k_all)
        many = [subject] + [await _player(ctx, 160 + i, series=0) for i in range(29)]
        out = []
        for k, (n, distinct, gold, _total) in enumerate(_C6_CASES):
            subs = [subject] if distinct == 1 else many
            warm = (traders[2 * (k_all + k)], traders[2 * (k_all + k) + 1]) if hold else None
            out.append(await _c6_accept(ctx, traders[2 * k], traders[2 * k + 1], subs, n, gold,
                                        "acc%d_%d_%d" % (k, n, distinct), warm))
        return out
    return scenario(env, body)


def test_tg_c6_the_statements_of_one_accept_at_thirty_prints(env):
    """C6: one accept at 30 prints (15 for 15), through the real session
    check, sends 62 statements by its cards alone with one subject (30 fixed,
    L1 2, L4 30), 71 with gold (39, 2, 30) and 100 with gold and 30 distinct
    subjects (39, 31, 30); at 2 prints (1 for 1) 34 (30, 2, 2): the fixed part
    does not move with the prints, L1 moves with the distinct identities.
    Each case's time-kept states are made due before it and the hold
    refreshes them (the control below proves both, in every run)."""
    got = _c6_scenario(env, hold=True)
    for (n, distinct, gold, total), statements in zip(_C6_CASES, got):
        parts, unnamed = _c6_parts(statements)
        assert unnamed == [], unnamed
        assert parts == _c6_want(2 * n, 1 + distinct, gold), (n, distinct, gold, parts)
        assert len(statements) == total == 30 + (9 if gold else 0) + (1 + distinct) + 2 * n


def test_tg_c6_control_without_the_hold_each_accept_meets_the_refreshes_it_made_due(env):
    """The control of C6's hold: the same four cases, the states made due
    the same way, no warm-up trade. Each counted accept then meets, beside its
    own statements, exactly the two refreshes (_C6_REFRESH, in that order),
    each inside its savepoint (2 more savepoint statements per refresh). Red
    when the states are no longer made due, when a refresh's statement
    changes, or when the accept stops reading one of them (then the hold is no
    longer what keeps C6 green and both tests are to be read again)."""
    got = _c6_scenario(env, hold=False)
    for (n, distinct, gold, total), statements in zip(_C6_CASES, got):
        parts, unnamed = _c6_parts(statements)
        assert unnamed == list(_C6_REFRESH), (n, distinct, gold, unnamed)
        want = _c6_want(2 * n, 1 + distinct, gold)
        want["savepoints"] += 2 * len(_C6_REFRESH)
        assert parts == want, (n, distinct, gold, parts)
        assert len(statements) == total + 3 * len(_C6_REFRESH)


# ======================================================================
# PC-TRADE-ANSWER-1: a card trade handler whose transaction committed answers
# from what it read and built before its commit; nothing after the commit
# reads the database for the answer or the log line.
#
# T1 pauses a handler AT ITS COMMIT, whatever its statement order:
# AsyncSession.commit is wrapped for the test, and the task the gate names
# stops right after its first commit has returned. While it stands there a
# data deletion of the other party runs to its end on its own connection and
# removes the trade's row; then the handler goes on. The answer must be the 200
# of the committed state: the probe, main's own projection of the trade read on
# another connection at the gate, before the deletion.

def _pa_commit_gate(ctx, task):
    from sqlalchemy.ext.asyncio import AsyncSession
    g = Gate()
    orig = AsyncSession.commit

    async def commit(self, *a, **k):
        result = await orig(self, *a, **k)
        me = asyncio.current_task()
        if me is not None and me.get_name() == task and not g.reached.is_set():
            g.reached.set()
            await g.go.wait()
        return result
    ctx.env.monkeypatch.setattr(AsyncSession, "commit", commit)
    return g


async def _pa_probe(ctx, trade_id, viewer, request=REQ):
    """main's projection of the trade from `viewer`'s side, on its own
    connection (None when the row is gone)."""
    maker = await ctx.session("probe")
    async with maker() as db:
        return await main._pc_trade_projection(db, request, trade_id, viewer.pid)


async def _pa_delete_to_end(ctx, g, name, who):
    """`who`'s data deletion, run to its end while the gate `g` holds its
    handler; fails (releasing the gate) when the deletion waits on a lock."""
    task = _task(delete_data(ctx, name, who), name)
    how = await ctx.lock_or_done(name, task)
    if how != "done":
        g.go.set()
        pytest.fail("the deletion waited on a lock while the handler stood at its gate")
    return await task


async def _pa_act(ctx, name, fn, action, actor, trade, request, nonce=None):
    """_act with a request of the caller's choice (its X-Locale)."""
    nonce = nonce or _nonce()
    sig = _sign(_pc.canon_trade(actor.steam, nonce, action, trade["trade_id"], trade["digest"]))
    return await _call(ctx, name, fn, request=request, steam_id=actor.steam, sig=sig, nonce=nonce,
                       trade_id=trade["trade_id"], digest=trade["digest"])


def _pa_refusal(code, permanent=True, state=None):
    return {"error": code, "permanent": permanent, "state": state, "retry_after": None}


_PA_TRADES_OF = "SELECT count(*) FROM pc_trades WHERE pair_lo = $1::uuid OR pair_hi = $1::uuid"
_PA_PRINT = "SELECT count(*) FROM pc_prints WHERE id = $1::uuid"


def test_pa_t1_a_proposal_answers_its_trade_when_a_deletion_lands_after_its_commit(env):
    """T1, propose: x proposes q for y's p; the gate holds the proposal right
    after its commit; y's data deletion removes the trade; the proposal still
    answers 200 with the trade as committed (replayed false)."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        g = _pa_commit_gate(ctx, "pro")
        pro = _task(propose(ctx, "pro", x, y, [q], [p]), "pro")
        await ctx.reached(g, "the proposal's commit")
        tid = await _val("SELECT CAST(id AS text) FROM pc_trades WHERE proposer = $1::uuid", x.pid)
        want = await _pa_probe(ctx, tid, x)
        dele = await _pa_delete_to_end(ctx, g, "del", y)
        g.go.set()
        return dict(tid=tid, want=want, dele=dele, ans=await pro, trades=await _val(_PA_TRADES_OF, x.pid),
                    holds=await _val("SELECT count(*) FROM pc_trade_holds WHERE print_id = $1::uuid", q),
                    q=await _owner(q), p=await _val(_PA_PRINT, p), x=x.pid)
    out = scenario(env, body)
    want = out["want"]
    assert out["tid"] is not None and want is not None and want["state"] == "proposed", out
    assert out["dele"][0] == 200, out
    assert out["ans"] == (200, {**want, "replayed": False}), out["ans"]
    assert (out["trades"], out["holds"], out["q"], out["p"]) == (0, 0, out["x"], 0), out


def test_pa_t1_an_accept_answers_its_executed_trade_when_a_deletion_lands_after_its_commit(env):
    """T1, accept: the gate holds y's accept right after its commit; x's data
    deletion removes the trade and the print y gave (now x's); the accept
    still answers 200 with the executed trade and `received`."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        t = await _trade(ctx, x, y, [q], [p])
        g = _pa_commit_gate(ctx, "acc")
        acc = _task(accept(ctx, "acc", y, t), "acc")
        await ctx.reached(g, "the accept's commit")
        at_gate = await _status(t["trade_id"])
        want = await _pa_probe(ctx, t["trade_id"], y)
        dele = await _pa_delete_to_end(ctx, g, "del", x)
        g.go.set()
        return dict(at_gate=at_gate, want=want, dele=dele, ans=await acc,
                    trades=await _val(_PA_TRADES_OF, x.pid), p=await _val(_PA_PRINT, p),
                    q=await _owner(q), y=y.pid, leaked=await _val(_LEAKED_SQL))
    out = scenario(env, body)
    want = out["want"]
    assert out["at_gate"] == "executed" and want is not None and want["state"] == "executed", out
    assert out["dele"][0] == 200, out
    assert out["ans"] == (200, {**want, "replayed": False, "received": want["get"]}), out["ans"]
    assert (out["trades"], out["p"], out["q"], out["leaked"]) == (0, 0, out["y"], 0), out


def test_pa_t1_a_decline_answers_its_closed_trade_when_a_deletion_lands_after_its_commit(env):
    """T1, close: the gate holds y's decline right after its commit; x's data
    deletion removes the trade; the decline still answers 200 with the
    declined trade (replayed false)."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        t = await _trade(ctx, x, y, [q], [p])
        g = _pa_commit_gate(ctx, "dec")
        dec = _task(decline(ctx, "dec", y, t), "dec")
        await ctx.reached(g, "the decline's commit")
        at_gate = await _status(t["trade_id"])
        want = await _pa_probe(ctx, t["trade_id"], y)
        dele = await _pa_delete_to_end(ctx, g, "del", x)
        g.go.set()
        return dict(at_gate=at_gate, want=want, dele=dele, ans=await dec,
                    trades=await _val(_PA_TRADES_OF, x.pid), q=await _val(_PA_PRINT, q),
                    p=await _owner(p), y=y.pid)
    out = scenario(env, body)
    want = out["want"]
    assert out["at_gate"] == "declined" and want is not None and want["state"] == "declined", out
    assert out["dele"][0] == 200, out
    assert out["ans"] == (200, {**want, "replayed": False}), out["ans"]
    assert (out["trades"], out["q"], out["p"]) == (0, 0, out["y"]), out


# T3: the paths that commit nothing (a replay, an answer after a rollback)
# and find the trade's row gone answer the route's named answer for a trade
# that is not there, never a 500.

def test_pa_t3_a_decline_replay_whose_trade_goes_after_its_read_answers_not_found(env):
    """D2: y's decline is replayed under its nonce; the row goes between D1's
    read and the answer's read; 404 not_found (D1's answer), nothing written."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        t = await _trade(ctx, x, y, [q], [p])
        nonce = _nonce()
        first = await decline(ctx, "dec", y, t, nonce=nonce)
        g = ctx.gate("rep", "_pc_trade_projection", "pre")
        rep = _task(decline(ctx, "rep", y, t, nonce=nonce), "rep")
        await ctx.reached(g, "the replay before its answer's read")
        dele = await _pa_delete_to_end(ctx, g, "del", x)
        g.go.set()
        return dict(first=first, dele=dele, rep=await rep, writes=_writes(ctx.statements("rep")))
    out = scenario(env, body)
    assert out["first"][0] == 200 and out["dele"][0] == 200, out
    assert out["rep"] == (404, _pa_refusal("not_found")) and out["writes"] == [], out


def test_pa_t3_a_decline_after_its_rollback_whose_trade_goes_answers_not_found(env):
    """D3's rollback: a second decline under the same nonce waits at L2 while
    the first commits; its claim finds no row, it rolls back, reads fresh and
    replays; the row goes before the answer's read: 404 not_found."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        t = await _trade(ctx, x, y, [q], [p])
        nonce = _nonce()
        g1 = ctx.gate("d1", "_pc_trade_lock_players", "post")
        d1 = _task(decline(ctx, "d1", y, t, nonce=nonce), "d1")
        await ctx.reached(g1, "the first decline holding L2 and L3")
        d2 = _task(decline(ctx, "d2", y, t, nonce=nonce), "d2")
        how = await ctx.lock_or_done("d2", d2)
        g2 = ctx.gate("d2", "_pc_trade_projection", "pre")
        g1.go.set()
        first = await d1
        await ctx.reached(g2, "the second decline's replay after its rollback")
        dele = await _pa_delete_to_end(ctx, g2, "del", x)
        g2.go.set()
        return dict(how=how, first=first, dele=dele, d2=await d2)
    out = scenario(env, body)
    assert out["how"] == "lock" and out["first"][0] == 200 and out["dele"][0] == 200, out
    assert out["d2"] == (404, _pa_refusal("not_found")), out


def test_pa_t3_an_accept_replay_whose_trade_goes_answers_executed(env):
    """A4 (main.py's _pc_trade_closed_answer, which tests None): y accepts
    again after the trade executed; the row goes before the answer's read;
    409 executed with state executed, nothing written."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        t = await _trade(ctx, x, y, [q], [p])
        first = await accept(ctx, "acc", y, t)
        g = ctx.gate("rep", "_pc_trade_projection", "pre")
        rep = _task(accept(ctx, "rep", y, t), "rep")
        await ctx.reached(g, "the replayed accept before its answer's read")
        dele = await _pa_delete_to_end(ctx, g, "del", x)
        g.go.set()
        return dict(first=first, dele=dele, rep=await rep, writes=_writes(ctx.statements("rep")))
    out = scenario(env, body)
    assert out["first"][0] == 200 and out["dele"][0] == 200, out
    assert out["rep"] == (409, _pa_refusal("executed", state="executed")) and out["writes"] == [], out


def _pa_accept_after_rollback(env, at):
    """Two accepts by y: the second waits at A6 (L2) while the first, paused
    after A8, holds the claim; the first commits; the second's claim finds no
    row and it rolls back. `at` names where the row then goes: before the
    fresh read ("_pc_trade_timeouts", the second call, after the rollback) or
    before the answer's read ("_pc_trade_projection")."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        t = await _trade(ctx, x, y, [q], [p])
        g1 = ctx.gate("a1", "_pc_trade_lock_players", "post")
        a1 = _task(accept(ctx, "a1", y, t), "a1")
        await ctx.reached(g1, "the first accept holding the claim")
        a2 = _task(accept(ctx, "a2", y, t), "a2")
        how = await ctx.lock_or_done("a2", a2)
        g2 = ctx.gate("a2", at, "pre")
        g1.go.set()
        first = await a1
        await ctx.reached(g2, "the second accept after its rollback")
        dele = await _pa_delete_to_end(ctx, g2, "del", x)
        g2.go.set()
        return dict(how=how, first=first, dele=dele, a2=await a2)
    return scenario(env, body)


def test_pa_t3_an_accept_after_its_rollback_whose_trade_goes_before_the_fresh_read_answers_not_found(env):
    out = _pa_accept_after_rollback(env, "_pc_trade_timeouts")
    assert out["how"] == "lock" and out["first"][0] == 200 and out["dele"][0] == 200, out
    assert out["a2"] == (404, _pa_refusal("not_found")), out


def test_pa_t3_an_accept_after_its_rollback_whose_trade_goes_before_the_answer_answers_executed(env):
    out = _pa_accept_after_rollback(env, "_pc_trade_projection")
    assert out["how"] == "lock" and out["first"][0] == 200 and out["dele"][0] == 200, out
    assert out["a2"] == (409, _pa_refusal("executed", state="executed")), out


def test_pa_t3_a_proposal_replay_whose_trade_is_gone_answers_already_processed(env):
    """P4 (_pc_trade_replay passes the row it read): x's proposal is sent
    again under its spent nonce after y's deletion removed the trade; 409
    already_processed, nothing written. P9 and the replay after P12's
    rollback call the same function."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        nonce = _nonce()
        first = await propose(ctx, "pro", x, y, [q], [p], nonce=nonce)
        dele = await delete_data(ctx, "del", y)
        rep = await propose(ctx, "rep", x, y, [q], [p], nonce=nonce)
        return dict(first=first, dele=dele, rep=rep, writes=_writes(ctx.statements("rep")))
    out = scenario(env, body)
    assert out["first"][0] == 200 and out["dele"][0] == 200, out
    assert out["rep"] == (409, _pa_refusal("already_processed")) and out["writes"] == [], out


_PA_SPENT_OF = "SELECT count(*) FROM pc_trade_spent_nonces WHERE proposer = $1::uuid"


def test_pa_p9_a_proposal_whose_nonce_another_call_spends_after_p4_and_whose_trade_goes_answers_already_processed(env):
    """P9: x's proposal to y passes P4 with its nonce unspent and stands at
    the gate before P8 (main._pc_trade_lock_players, pre). Meanwhile x's
    other proposal, to z, spends the same nonce and commits, and z's data
    deletion removes that trade (x's tombstone stays: the deletion removes
    z's own). Released, the proposal reads the spent nonce at P9, finds its
    trade gone and answers 409 already_processed with nothing written. The
    handler's later claim at P12 would refuse with the same 409, so the
    answer alone does not show P9: P9 alone gives no write and no print lock
    (P10 never runs)."""
    async def body(ctx):
        (x, y, z), s = await _world(ctx, 3)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        q2, p2 = await _print(ctx, x, s), await _print(ctx, z, s)
        nonce = _nonce()
        g = ctx.gate("rep", "_pc_trade_lock_players", "pre")
        rep = _task(propose(ctx, "rep", x, y, [q], [p], nonce=nonce), "rep")
        await ctx.reached(g, "the proposal after P4, before P8")
        spend = await propose(ctx, "spend", x, z, [q2], [p2], nonce=nonce)
        dele = await _pa_delete_to_end(ctx, g, "del", z)
        g.go.set()
        ans = await rep
        locks = _row_locks(ctx.statements("rep"))
        return dict(spend=spend, dele=dele, ans=ans, writes=_writes(ctx.statements("rep")),
                    print_locks=[st for st in locks if "OF pr" in st],
                    players_locks=len([st for st in locks if "FROM players" in st]),
                    trades=await _val(_PA_TRADES_OF, x.pid), spent=await _val(_PA_SPENT_OF, x.pid))
    out = scenario(env, body)
    assert out["spend"][0] == 200 and out["dele"][0] == 200, out
    assert out["ans"] == (409, _pa_refusal("already_processed")), out["ans"]
    assert (out["writes"], out["print_locks"]) == ([], []), out
    assert out["players_locks"] == 2 and (out["trades"], out["spent"]) == (0, 1), out


def test_pa_p12_a_proposal_whose_claim_finds_its_nonce_taken_and_its_trade_gone_answers_already_processed(env):
    """P12: x's proposal to y passes P9 with its nonce unspent and stands at
    the gate before its claim (main._pc_trade_pair_open, post: the last call
    before P12). The plant is a committed tombstone of x's nonce naming a
    trade that no longer exists, written by the test's own connection: under
    L3 (x's players row, held since P8) no second proposal by x can claim
    between P9 and P12, so a real call cannot be the plant; the tombstone's
    insert takes only a key-share lock on x's row and does not wait. The
    claim comes back empty, the handler rolls back, sets the two timeouts
    again, replays, finds the trade gone and answers 409 already_processed;
    its one write statement is the empty claim, and nothing of it stays."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        nonce, gone = _nonce(), str(uuid.uuid4())
        g = ctx.gate("rep", "_pc_trade_pair_open", "post")
        rep = _task(propose(ctx, "rep", x, y, [q], [p], nonce=nonce), "rep")
        await ctx.reached(g, "the proposal after P9, before its claim")
        try:
            await asyncio.wait_for(_val(
                "INSERT INTO pc_trade_spent_nonces (proposer, propose_nonce, trade_id)"
                " VALUES ($1::uuid, $2, $3::uuid) RETURNING 1", x.pid, nonce, gone), 8.0)
        except asyncio.TimeoutError:
            g.go.set()
            pytest.fail("the tombstone's insert waited while the proposal stood before its claim")
        g.go.set()
        ans = await rep
        return dict(ans=ans, stmts=ctx.statements("rep"), trades=await _val(_PA_TRADES_OF, x.pid),
                    spent=await _val(_PA_SPENT_OF, x.pid),
                    tomb=await _val("SELECT CAST(trade_id AS text) FROM pc_trade_spent_nonces"
                                    " WHERE proposer = $1::uuid AND propose_nonce = $2", x.pid, nonce),
                    holds=await _val("SELECT count(*) FROM pc_trade_holds WHERE print_id = $1::uuid", q),
                    gone=gone)
    out = scenario(env, body)
    assert out["ans"] == (409, _pa_refusal("already_processed")), out["ans"]
    stmts = out["stmts"]
    writes = _writes(stmts)
    assert len(writes) == 1 and "pc_trade_spent_nonces" in writes[0] and "ON CONFLICT DO NOTHING" in writes[0], writes
    i = stmts.index(writes[0])
    after = stmts[i + 1:i + 4]
    assert (after[0].startswith("SET LOCAL lock_timeout") and after[1].startswith("SET LOCAL statement_timeout")
            and "FROM pc_trade_spent_nonces" in after[2]), after
    assert (out["trades"], out["spent"], out["tomb"], out["holds"]) == (0, 1, out["gone"], 0), out


# T4: a cosmetic read of the answer fails for real in PostgreSQL inside the
# accept's transaction (another connection holds its table, so the read meets
# the accept's lock_timeout of 3 s); the trade still commits and answers 200.
# The holder is released afterwards; a handler that would wait longer (a read
# with no timeout) is bounded by the test, which then reports it.

async def _pa_hold_table(table):
    conn = await _connect("locker")
    tr = conn.transaction()
    await tr.start()
    await conn.execute("LOCK TABLE %s IN ACCESS EXCLUSIVE MODE" % table)
    return conn, tr


async def _pa_bounded(task, holder, bound=20.0):
    """(finished within the bound while the table was held, the answer)."""
    try:
        done, _ = await asyncio.wait({task}, timeout=bound)
    finally:
        if holder is not None:
            await holder[1].rollback()
            await holder[0].close()
    return bool(done), await task


def test_pa_t4_a_failed_rank_colour_read_inside_the_accept_leaves_the_trade_executed(env, capsys):
    """The rank colours (_rank_colors: its savepoint and failed_at) made due,
    their table held: the read fails inside the accept, the savepoint takes it
    back, the last good map (or {}) serves, and the accept answers 200 with the
    executed trade; the answer is the projection under that same map."""
    async def body(ctx):
        (x, y), s = await _world(ctx)
        q, p = await _print(ctx, x, s), await _print(ctx, y, s)
        t = await _trade(ctx, x, y, [q], [p])
        ctx.env.monkeypatch.setitem(main._rank_colors_cache, "ok", False)
        ctx.env.monkeypatch.setitem(main._rank_colors_cache, "failed_at", None)
        holder = await _pa_hold_table("rank_role_colors")
        in_time, ans = await _pa_bounded(_task(accept(ctx, "acc", y, t), "acc"), holder)
        failed = main._rank_colors_cache["failed_at"] is not None
        want = await _pa_probe(ctx, t["trade_id"], y)      # inside the suppression window: the same map, no read
        return dict(in_time=in_time, ans=ans, failed=failed, want=want, status=await _status(t["trade_id"]),
                    p=await _owner(p), q=await _owner(q), x=x.pid, y=y.pid)
    out = scenario(env, body)
    assert out["in_time"] and out["failed"], out
    want = out["want"]
    assert out["ans"] == (200, {**want, "replayed": False, "received": want["get"]}), out["ans"]
    assert (out["status"], out["p"], out["q"]) == ("executed", out["x"], out["y"]), out
    assert "[RANK] color cache refresh failed" in capsys.readouterr().out


REQ_ES = SimpleNamespace(headers={"X-Locale": "es"}, client=SimpleNamespace(host="127.0.0.1"),
                         query_params={}, url=SimpleNamespace(path="/"))
_PA_ES_UNNAMED = "Jugador sin nombre"
_PA_LABELS_SQL = r"SELECT k\.msgctxt, e\.target FROM i18n_entries e"


def _pa_labels_case(env, block):
    """y accepts with X-Locale es. The card's subject has no drawable name, so
    every print carries the locale's pc.unnamed; an es entry for it is in the
    catalogue. `block`: i18n_entries is held, so the labels read fails inside
    the accept. Font coverage is stubbed to "every cluster drawable" (this
    worktree has no renderer fonts, lesson 980): the test is about where the
    labels come from, not about glyphs."""
    assert main._pcf is not None and "pc.unnamed" in main._pcf.ENGLISH, \
        "premise: the renderer module's built-in labels (pc_face.ENGLISH)"
    env.monkeypatch.setattr(main._pcp, "cluster_drawable", lambda c: True)

    async def body(ctx):
        # i18n_keys holds rows at build, so the per-test reset (_reset) does
        # not empty it: the test removes its own key (and, by its foreign
        # key, the entry) when it ends.
        try:
            return await _pa_labels_body(ctx, block)
        finally:
            await _q("DELETE FROM i18n_keys WHERE key_id = 'pa0000000000unnm'")
    return scenario(env, body)


async def _pa_labels_body(ctx, block):
    (x, y), s = await _world(ctx)
    await _q("UPDATE players SET display_name = '' WHERE id = $1::uuid", s.pid)
    await _q("DELETE FROM i18n_keys WHERE key_id = 'pa0000000000unnm'")     # a run cut short left it
    await _q("INSERT INTO i18n_keys (key_id, namespace, msgctxt, source_hash, sensitive, updated_at)"
             " VALUES ('pa0000000000unnm', 'client', $1, 'deadbeef', FALSE, now())",
             main._pcf.ENGLISH["pc.unnamed"] + "\x04pc.unnamed")
    await _q("INSERT INTO i18n_entries (key_id, language_code, target, state, updated_at)"
             " VALUES ('pa0000000000unnm', 'es', $1, 'approved', now())", _PA_ES_UNNAMED)
    q, p = await _print(ctx, x, s), await _print(ctx, y, s)
    t = await _trade(ctx, x, y, [q], [p])
    holder = await _pa_hold_table("i18n_entries") if block else None
    in_time, ans = await _pa_bounded(
        _task(_pa_act(ctx, "acc", main.pc_trade_accept, "accept", y, t, REQ_ES), "acc"), holder)
    return dict(in_time=in_time, ans=ans, statements=ctx.statements("acc"),
                en=await _pa_probe(ctx, t["trade_id"], y, REQ),
                es=await _pa_probe(ctx, t["trade_id"], y, REQ_ES),
                status=await _status(t["trade_id"]), p=await _owner(p), q=await _owner(q), x=x.pid, y=y.pid)


def _pa_after_labels(statements):
    """The statement right after the accept's one labels read."""
    flat = [" ".join(s.split()) for s in statements]
    at = [i for i, s in enumerate(flat) if re.match(_PA_LABELS_SQL, s)]
    assert len(at) == 1, at
    assert re.match(r"SAVEPOINT \w+$", flat[at[0] - 1]), flat[at[0] - 1]
    return flat[at[0] + 1]


def test_pa_t4_a_failed_labels_read_inside_the_accept_takes_the_en_labels(env, capsys):
    """Ruling A1 (4): the labels read fails inside the accept (lock_timeout on
    the held i18n_entries); its savepoint is rolled back, the accept takes the
    en labels and commits: 200 with the en answer, one log line, the trade
    executed."""
    out = _pa_labels_case(env, block=True)
    assert out["in_time"], out
    en = out["en"]
    assert out["ans"] == (200, {**en, "replayed": False, "received": en["get"]}), out["ans"]
    assert re.match(r"ROLLBACK TO SAVEPOINT \w+$", _pa_after_labels(out["statements"]))
    assert (out["status"], out["p"], out["q"]) == ("executed", out["x"], out["y"]), out
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[PC-TRADE] labels read failed")]
    assert len(lines) == 1 and lines[0].startswith("[PC-TRADE] labels read failed locale=es error="), lines


def test_pa_t4_control_the_same_accept_unblocked_answers_the_locales_labels(env, capsys):
    """The control: the same body, the table not held: the accept answers the
    es labels (the es entry on every print's subject name), which differ
    from the en ones; no failure line."""
    out = _pa_labels_case(env, block=False)
    en, es = out["en"], out["es"]
    assert out["in_time"], out
    assert out["ans"] == (200, {**es, "replayed": False, "received": es["get"]}), out["ans"]
    assert [d["subject_name"] for d in es["give"] + es["get"]] == [_PA_ES_UNNAMED] * 2, es
    assert _PA_ES_UNNAMED not in [d["subject_name"] for d in en["give"] + en["get"]], en
    assert re.match(r"RELEASE SAVEPOINT \w+$", _pa_after_labels(out["statements"]))
    assert "[PC-TRADE] labels read failed" not in capsys.readouterr().out


def test_pa_r5_a_non_en_accept_sends_the_en_statements_and_the_labels_read_in_its_savepoint(env):
    """R5 as amended by ruling A1 (3): an accept with X-Locale es sends exactly
    the statements of the same accept in en, in the same order, plus three in
    one place: SAVEPOINT, the labels read, RELEASE. The time-kept states are
    made due and refreshed by an uncounted accept first (as C6 does)."""
    async def body(ctx):
        traders, s = await _world(ctx, n=6)
        trades = []
        for a, b in zip(traders[0::2], traders[1::2]):
            give, get = [await _print(ctx, a, s)], [await _print(ctx, b, s)]
            trades.append((b, await _trade(ctx, a, b, give, get)))
        _c6_stale(ctx)
        warm = await accept(ctx, "warm", *trades[0])
        en = await accept(ctx, "en", *trades[1])
        es = await _pa_act(ctx, "es", main.pc_trade_accept, "accept", trades[2][0], trades[2][1], REQ_ES)
        return warm, en, es, ctx.statements("en"), ctx.statements("es")
    warm, en, es, en_s, es_s = scenario(env, body)
    assert warm[0] == 200 and en[0] == 200 and es[0] == 200, (warm, en, es)

    def norm(s):
        return re.sub(r"sa_savepoint_\d+", "sa_savepoint_N", " ".join(s.split()))
    en_n, es_n = [norm(s) for s in en_s], [norm(s) for s in es_s]
    at = [i for i, s in enumerate(es_n) if re.match(_PA_LABELS_SQL, s)]
    assert len(at) == 1 and not [s for s in en_n if re.match(_PA_LABELS_SQL, s)], (at, en_n)
    i = at[0]
    assert es_n[i - 1] == "SAVEPOINT sa_savepoint_N" and es_n[i + 1] == "RELEASE SAVEPOINT sa_savepoint_N", es_n
    assert es_n[:i - 1] + es_n[i + 2:] == en_n
    assert len(es_s) == len(en_s) + 3
