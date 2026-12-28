"""Migration 497 given to psql in the one form in which every landing tool applies a numbered file: the wrapper's migrate verb.

Its line (cc-deploy-wrapper.sh; version 2026-12-07.1, and 2026-09-13.1 has the same):
    docker exec -i comp-rounds-db psql -U comp_rounds -d competitive_rounds -v ON_ERROR_STOP=1 < "$SQL_PATH"
No flag of it wraps the file into one transaction and nothing is sent before the file. FORM is what the line gives psql besides
the user and the database. Those two, the server and the schema are this test's, by the environment; so is PSQLRC, which names
no file here.

What is held: the concurrent build is accepted in that form; a second run changes nothing (the same columns, the same indexes in
the same files); an index that a stopped build left not valid is taken away by the next run and built anew. That step touches
nothing else: not a build that still runs (the file ends at once, with its own sentence), not a valid index of that name, not one
of that name on another table, and it waits for the table for 1 s and no longer; each with the file changed in that one place
(PLANTS), which must fail. The build is stopped by a cancel while it waits for an open purchase (no right of a superuser is
needed), and by its own bound, the file's statement_timeout, in both kinds of wait that it has: for an open write, and for a
transaction that only read and has never touched the table. Controls: the same statement inside a transaction is refused, and the
exit is 3 because of ON_ERROR_STOP; with the file's own three minutes the same build waits on and ends well when the transaction
does. The rollback file takes an index that is not valid away too.

CF_TEST_PG_DSN names the database, CF_PSQL the client (or psql on the PATH)."""
import asyncio
import contextlib
import io
import os
import shutil
import subprocess
import sys
import time
from urllib.parse import unquote, urlparse

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", "api"), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import cf_pg  # noqa: E402
from test_mail_log_held_marks_migration_pg import ALONE, INDEXES, NEW, TABLES, _read  # noqa: E402

FORM = ("-v", "ON_ERROR_STOP=1")
INDEX = "idx_player_items_item"


def _psql(schema, text, form):
    """`text` on psql's stdin: (exit code, all it said)."""
    client = os.environ.get("CF_PSQL") or shutil.which("psql")
    assert client, "no psql client: name one in CF_PSQL or put psql on the PATH"
    u = urlparse(cf_pg.DSN)
    env = dict(os.environ, PGHOST=u.hostname or "localhost", PGPORT=str(u.port or 5432), PGAPPNAME=schema,
               PGOPTIONS="-c search_path=%s" % schema, PSQLRC=os.devnull)
    if u.password:
        env["PGPASSWORD"] = unquote(u.password)
    who = ["-U", unquote(u.username)] if u.username else []
    p = subprocess.run([client, *who, "-d", u.path.lstrip("/"), *form], input=text.encode("utf-8"), env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    return p.returncode, p.stdout.decode("utf-8", "replace")


async def _apply(c, text, form=FORM):
    return await asyncio.to_thread(_psql, c.schema, text, form)


async def _state(conn):
    """What a run could change: each column with its number and type, each index with its oid, its file and whether it is valid."""
    here = (" AND t.relname = ANY($1::text[])"
            " AND t.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())")
    cols = {(r["t"], r["c"]): (r["n"], r["d"]) for r in await conn.fetch(
        "SELECT t.relname::text AS t, a.attname::text AS c, a.attnum AS n, format_type(a.atttypid, a.atttypmod) AS d"
        "  FROM pg_attribute a JOIN pg_class t ON t.oid = a.attrelid WHERE a.attnum > 0 AND NOT a.attisdropped" + here, TABLES)}
    idx = {r["i"]: (r["oid"], r["f"], r["v"], r["d"]) for r in await conn.fetch(
        "SELECT x.relname::text AS i, x.oid::bigint AS oid, x.relfilenode::bigint AS f, i.indisvalid AS v,"
        "       pg_get_indexdef(x.oid) AS d FROM pg_index i JOIN pg_class x ON x.oid = i.indexrelid"
        "  JOIN pg_class t ON t.oid = i.indrelid WHERE true" + here, TABLES)}
    return cols, idx


def _case(body, prefix):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case(prefix, dsn=cf_pg.DSN) as (c, _sm):       # a schema of its own, not one of the pool
            code, said = await _apply(c, _read("rollback_"))
            assert code == 0, said
            cols, idx = await _state(c.conn)
            assert not NEW & set(cols) and not INDEXES & set(idx), "the rollback left something"
            await body(c)
    asyncio.run(go())


def test_the_form_takes_the_file_and_a_second_run_changes_nothing():
    async def body(c):
        code, said = await _apply(c, _read(""))
        assert code == 0 and "post-check OK" in said, (code, said)
        cols, idx = first = await _state(c.conn)
        assert NEW <= set(cols) and INDEXES <= set(idx) and all(idx[n][2] for n in INDEXES), first
        code, said = await _apply(c, _read(""))
        assert code == 0 and "post-check OK" in said, (code, said)
        assert await _state(c.conn) == first, "the second run changed something"
    _case(body, "mwsql1")


async def _stop_the_build(c):
    """Cancels psql's build as soon as it waits for somebody's open transaction; False when it never did (10 s)."""
    for _ in range(200):
        if await c.conn.fetchval("SELECT pg_cancel_backend(pid) FROM pg_stat_activity WHERE application_name = $1"
                                 "   AND query LIKE '%CREATE INDEX CONCURRENTLY%' AND wait_event_type = 'Lock'", c.schema):
            return True
        await asyncio.sleep(0.05)
    return False


STEP = ("-- What a stopped build left.", "SET statement_timeout = '3min';")          # the step's first line, and what follows it
TAKEN = "497: idx_player_items_item was not valid"
BUSY = "497: an index of player_items is being built at this moment"
WAITED = "canceling statement due to lock timeout"
# The step with one thing changed: (the file's own text, what stands in its place), each found as often as named.
PLANTS = {
    "asks for no build": ((" AND p.relid = table_) THEN", " AND p.relid = table_ AND false) THEN", 1),),
    "takes a valid one": ((" AND NOT i.indisvalid;", ";", 1), (" AND NOT indisvalid) THEN", ") THEN", 1)),
    "on any table": (("WHERE i.indrelid = table_ AND c.relname", "WHERE c.relname", 1),),
    "waits for 5 s": (("lock_timeout = '1s'", "lock_timeout = '5s'", 1),)}


def _planted(text, which):
    for old, new, times in PLANTS[which]:
        assert text.count(old) == times, (which, old, text.count(old))
        text = text.replace(old, new)
    return text


async def _index(c):
    return (await _state(c.conn))[1].get(INDEX)


async def _left_not_valid(c, up, table="player_items"):
    """`up` given to psql, its build stopped while an open write on `table` keeps it waiting: the index that it left."""
    writer = await cf_pg._asyncpg.connect(cf_pg.DSN, server_settings={"search_path": c.schema})
    try:
        async with writer.transaction():
            await writer.execute("LOCK TABLE %s IN ROW EXCLUSIVE MODE" % table)
            run = asyncio.ensure_future(_apply(c, up))
            stopped = await _stop_the_build(c)
        code, said = await run
    finally:
        await writer.close()
    assert stopped, ("the build waited for nobody", said)
    assert code == 3 and "post-check" not in said, (code, said)
    left = await _index(c)
    assert left and left[2] is False, ("the stopped build left no index, or a valid one", left)
    return left


def test_an_index_that_a_stopped_build_left_is_taken_away_and_built_anew():
    async def body(c):
        up = _read("")
        first, behind = (up.index(s) for s in STEP)
        without = up[:first] + up[behind:]
        left = await _left_not_valid(c, up)

        code, said = await _apply(c, without)
        assert code == 3 and "post-check FAILED" in said and INDEX in said, ("PLANTED: no such step", code, said)
        assert await _index(c) == left, "the refused run touched the index"
        code, said = await _apply(c, without[:without.rindex("BEGIN;")])
        assert code == 0, ("CONTROL: without its last step too the file would have been taken", code, said)
        code, said = await _apply(c, without, form=())
        assert code == 0 and "post-check FAILED" in said, ("CONTROL: the exit is ON_ERROR_STOP's", code, said)

        code, said = await _apply(c, up)
        assert code == 0 and TAKEN in said and "post-check OK" in said, (code, said)
        now = await _index(c)
        assert now[2] is True and now[0] != left[0] and now[3] == left[3], (left, now)

        code, said = await _apply(c, _read("rollback_"))
        assert code == 0 and await _index(c) is None, (code, said)
        await _left_not_valid(c, up)
        code, said = await _apply(c, _read("rollback_"))
        assert code == 0 and await _index(c) is None, ("the rollback leaves an index that is not valid", code, said)
    _case(body, "mwsql2")


def test_a_valid_index_of_that_name_is_never_taken_away():
    async def body(c):
        up = _read("")
        code, said = await _apply(c, up)
        assert code == 0, (code, said)
        first = await _index(c)
        code, said = await _apply(c, up)
        assert code == 0 and TAKEN not in said and await _index(c) == first, (code, said)
        code, said = await _apply(c, _planted(up, "takes a valid one"))
        assert TAKEN in said and (await _index(c))[0] != first[0], ("PLANTED: the valid index stays all the same", code, said)
    _case(body, "mwsql5")


def test_an_index_of_that_name_on_another_table_is_left_alone():
    """The file's last step refuses it, as before."""
    async def body(c):
        up, on = _read(""), "ON player_items (item_id);"
        assert up.count(on) == 1
        # From the build on: a step in front of it asks for bug_reports itself.
        alone = up[up.index(STEP[1]):].replace(on, "ON bug_reports (log_filename);")
        left = await _left_not_valid(c, alone, table="bug_reports")
        code, said = await _apply(c, up)
        assert code == 3 and "post-check FAILED" in said and TAKEN not in said and await _index(c) == left, (code, said)
        code, said = await _apply(c, _planted(up, "on any table"))
        assert TAKEN in said and await _index(c) != left, ("PLANTED: the other table's index stays all the same", code, said)
    _case(body, "mwsql6")


def test_a_table_that_is_not_given_in_a_second_ends_the_file_and_changes_nothing():
    async def body(c):
        up = _read("")
        left = await _left_not_valid(c, up)
        purchase = await cf_pg._asyncpg.connect(cf_pg.DSN, server_settings={"search_path": c.schema})
        took = {}
        try:
            async with purchase.transaction():
                await purchase.execute("LOCK TABLE player_items IN ROW EXCLUSIVE MODE")
                for which, text in (("the file", up), ("planted", _planted(up, "waits for 5 s"))):
                    began = time.monotonic()
                    code, said = await _apply(c, text)
                    took[which] = time.monotonic() - began
                    assert code == 3 and WAITED in said and BUSY not in said and TAKEN not in said, (which, code, said)
                    assert await _index(c) == left, which
        finally:
            await purchase.close()
        assert took["the file"] >= 1 and took["planted"] >= 5 and took["planted"] - took["the file"] > 2, took
        code, said = await _apply(c, up)
        assert code == 0 and TAKEN in said and (await _index(c))[2] is True, (code, said)
    _case(body, "mwsql7")


SHORT = 2                         # seconds, in the place of the file's three minutes
# Who holds the build: the isolation, the one statement, the phase in which the build then waits, and whether writers already
# keep the index that it leaves behind; and how the next run ends while that transaction is still open: the writer does not give
# the table, the reader does, and then holds the new build as it held the first. The reader has a snapshot from before the build
# and no lock on player_items.
HOLDERS = {
    "open_write": ("read_committed", "UPDATE player_items SET item_id = item_id", "waiting for writers before build", False,
                   WAITED),
    "old_snapshot": ("repeatable_read", "SELECT count(*) FROM players", "waiting for old snapshots", True,
                     "canceling statement due to statement timeout")}
ON_A_TRANSACTION = "Lock virtualxid"


def _shortened(text):
    assert text.count("'3min'") == 1, "one bound, in front of the statement outside of the transactions"
    return text.replace("'3min'", "'%ds'" % SHORT)


async def _waits(c, phase):
    """(the phase, what the server says it waits on) of psql's build, once it waits for a transaction in `phase`; else the last."""
    last = None
    for _ in range(200):
        row = await c.conn.fetchrow(
            "SELECT p.phase, a.wait_event_type || ' ' || a.wait_event FROM pg_stat_progress_create_index p"
            "  JOIN pg_stat_activity a ON a.pid = p.pid WHERE a.application_name = $1", c.schema)
        last = tuple(row) if row else last
        if last == (phase, ON_A_TRANSACTION):
            break
        await asyncio.sleep(0.02)
    return last


@contextlib.asynccontextmanager
async def _held(c, who):
    isolation, statement = HOLDERS[who][:2]
    conn = await cf_pg._asyncpg.connect(cf_pg.DSN, server_settings={"search_path": c.schema})
    try:
        async with conn.transaction(isolation=isolation):
            await conn.execute(statement)
            yield
    finally:
        await conn.close()


@pytest.mark.parametrize("who", sorted(HOLDERS))
def test_a_build_that_still_runs_is_left_alone(who):
    """The file given twice, the second time while the first one's build waits: it ends at once with its own sentence and asks for
    no lock on the table; the build goes on and ends well."""
    phase = HOLDERS[who][2]

    async def body(c):
        up = _read("")
        async with _held(c, who):
            run = asyncio.ensure_future(_apply(c, up))
            seen = await _waits(c, phase)
            left = await _index(c)
            code, said = await _apply(c, up)
            unasked = await _apply(c, _planted(up, "asks for no build"))
            behind, over = await _index(c), run.done()
        built = await run
        assert seen == (phase, ON_A_TRANSACTION) and left and left[2] is False and not over, (seen, left, built)
        assert code == 3 and BUSY in said and WAITED not in said and TAKEN not in said, (code, said)
        assert unasked[0] == 3 and WAITED in unasked[1] and BUSY not in unasked[1], ("PLANTED: it did not wait", unasked)
        assert behind == left, (left, behind)
        assert built[0] == 0 and "post-check OK" in built[1], built
        assert await _index(c) == left[:2] + (True,) + left[3:], "the build that ran made another index"
    _case(body, "mwsql8")


@pytest.mark.parametrize("who", sorted(HOLDERS))
def test_a_build_that_an_open_transaction_holds_ends_by_its_own_bound(who):
    """Nobody lets go and nobody cancels: the file ends with exit 3, its index is there and not valid. The next run ends too while
    that transaction is open, and leads out when it has ended; so does the rollback file, whose own wait, for an open write, ends
    the same way."""
    phase, kept, next_run = HOLDERS[who][2:]

    async def body(c):
        up, down = _read(""), _read("rollback_")

        def held():
            return _held(c, who)

        def index():
            return _index(c)

        async with held():
            run = asyncio.ensure_future(_apply(c, up))
            seen = await _waits(c, phase)
            ended, _ = await asyncio.wait({run}, timeout=4 * SHORT)
        code, said = await run
        assert seen == (phase, ON_A_TRANSACTION) and not ended, ("CONTROL: the file's own bound is not this short", seen, said)
        assert code == 0 and (await index())[2] is True, ("CONTROL: the build ends well when the transaction does", code, said)
        code, said = await _apply(c, down)
        assert code == 0 and await index() is None, (code, said)

        async with held():
            began = time.monotonic()
            run = asyncio.ensure_future(_apply(c, _shortened(up)))
            seen = await _waits(c, phase)
            ended, _ = await asyncio.wait({run}, timeout=10 * SHORT)
            took = time.monotonic() - began
            if ended:
                left = await index()
                ready = left and await c.conn.fetchval(
                    "SELECT indisready FROM pg_index WHERE indexrelid = to_regclass($1)", INDEX)
                again = await _apply(c, _shortened(up))
                back = await _apply(c, _shortened(down))
                behind = await index()
        code, said = await run
        assert ended, ("the build went on behind its bound, until the transaction ended", code, said)
        assert seen == (phase, ON_A_TRANSACTION), seen
        assert code == 3 and "due to statement timeout" in said and "post-check" not in said, (code, said)
        assert took >= SHORT, took
        assert left and left[2] is False and ready is kept, (left, ready)
        code, said = again
        assert code == 3 and next_run in said and "post-check" not in said, (code, said)
        code, said = back
        if kept:
            assert code == 0 and behind is None, ("the rollback has nobody to wait for", code, said, behind)
        else:
            assert code == 3 and "due to statement timeout" in said and behind[2] is False, (code, said, behind)

        code, said = await _apply(c, down)
        assert code == 0 and await index() is None, (code, said)
        code, said = await _apply(c, up)
        assert code == 0 and "post-check OK" in said and (await index())[2] is True, (code, said)
    _case(body, "mwsql4")


def test_a_form_that_wraps_the_file_would_be_refused():
    """Why the form matters. psql takes -1 only with -f, and the wrapper's line has neither."""
    async def body(c):
        for text, form in ((ALONE[""], FORM + ("-1", "-f", "-")), ("BEGIN;\n" + ALONE[""] + "COMMIT;\n", FORM)):
            code, said = await _apply(c, text, form)
            assert code == 3 and "cannot run inside a transaction block" in said, (form, code, said)
            assert INDEX not in (await _state(c.conn))[1], form
        code, said = await _apply(c, _read(""))
        assert code == 0, said
    _case(body, "mwsql3")


def test_the_file_is_what_the_verb_takes():
    """The verb's own pattern for a name is ^[a-zA-Z0-9_]+\\.sql$; the file is plain text with its line ends as psql wants them."""
    for prefix in ("", "rollback_"):
        name = prefix + "497_mail_log_and_held_marks"
        assert name.replace("_", "").isalnum() and name.isascii(), name
        with io.open(os.path.join(HERE, "..", "sql", name + ".sql"), "rb") as f:
            text = f.read().replace(b"\r\n", b"\n")   # a checkout on Windows writes CRLF; the box's file is git's own text
        assert b"\r" not in text and not text.startswith(b"\xef\xbb\xbf") and b"\n\\" not in text, name
