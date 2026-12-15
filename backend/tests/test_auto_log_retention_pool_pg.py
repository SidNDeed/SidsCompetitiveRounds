"""Retention behind a stalled volume, on a REAL pool (round 9, R8-M1 / B15).

Round 8's report: "thirty overlapping authorised maintenance passes can
retain the 20+10 connections behind four volume workers; unrelated queue or
match requests can exceed the 30-second pool checkout timeout". Its WITNESS:
thirty concurrent authorised prune calls under a stalled volume must leave the
real main pool available to an unrelated checkout, and the request-facing
timeout must return 503.

`test_auto_logs.py` drives that shape on a MODEL of the pool. This file drives
it on a real SQLAlchemy pool over asyncpg against PostgreSQL, sized from
`database.engine`'s own pool (20 + 10, 30 s checkout timeout), each call on a
session of its own as `get_db` gives each request one, with the volume held
in its worker thread. The CONTROL is the fix reverted at its three sites --
the gate, T1's end before the hop, and the advisory lock's answer -- and it
must make the unrelated checkout wait; the TWIN spells the same three sites
otherwise and must change nothing.

Beside it: the lock case (another session holds the pass's lock); the
spring cases (a row 335.5 hours old across a spring-forward night is neither
selected nor deleted, each statement with a mutant of its own); and the
blobs case (after a pass commits, exactly the rows inside the period are
left, each with its blob).

Live PostgreSQL is REQUIRED, and a missing DSN FAILS (#438):

    AUTO_LOG_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<database>

EVERY CASE RUNS IN A SCHEMA OF ITS OWN, whatever the database is called
(`_own_schema`): a fresh name no other run can hold, created by the case;
every pooled connection bound to it (search path "<that schema>",
pg_catalog) and used only once its current_schema() is that schema
(`_bound_engine`); and at the end that schema dropped by its own quoted name
with CASCADE. No table outside it is created or dropped.
`AUTO_LOG_TEST_PG_OPTOUT=1` says out loud that a run skips it.
"""

import asyncio
import contextlib
import datetime
import gzip
import inspect
import os
import pathlib
import re
import sys
import textwrap
import threading
import time
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))

import auto_logs  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402

DSN = os.environ.get("AUTO_LOG_TEST_PG_DSN")


def _optout(raw) -> bool:
    """Only an affirmative word opts out; "0", "false" or an unknown value do
    not, so the live check then FAILS and names the DSN (#438)."""
    return str(raw or "").strip().lower() in {"1", "true", "yes", "on"}


OPTOUT = _optout(os.environ.get("AUTO_LOG_TEST_PG_OPTOUT"))


def require_pg():
    """The DSN, or the reason this run has none. The database it names is
    NOT what keeps a case off other data: every case works in a schema of
    its own run, behind `_admit_only_the_run_schema`."""
    if DSN:
        return DSN
    if OPTOUT:
        pytest.skip("AUTO_LOG_TEST_PG_OPTOUT is set -- the live-PostgreSQL "
                    "retention pool check deliberately not run in this "
                    "invocation")
    pytest.fail(
        "AUTO_LOG_TEST_PG_DSN is not set, so retention was never driven on a "
        "real pool. Set AUTO_LOG_TEST_PG_DSN=postgresql+asyncpg://.../"
        "<database> to run it, or "
        "AUTO_LOG_TEST_PG_OPTOUT=1 to say out loud that this run skips it.")


# ── the run's own schema, and the guard that admits only it ─────────────────
#
# A database picked by a word in its name is not a guard: such a database can
# hold a `bug_reports` of rows that are not this run's. So each case CREATEs a
# schema whose name no other run can hold, binds every pooled connection to
# it, admits a connection only when its current_schema() is that schema, and
# drops that schema alone, by its own quoted name. No statement here names a
# table outside it.

_RUN_SCHEMA = re.compile("autolog_run_[0-9a-f]{32}")


class SchemaGuardRefused(RuntimeError):
    """A connection, or a statement, outside the run's own schema."""


def _new_run_schema():
    """A name no other run can hold: 128 random bits. `_own_schema` CREATEs
    it without IF NOT EXISTS, so a name already taken is refused, never
    adopted -- and so never dropped by this run."""
    return "autolog_run_" + uuid4().hex


def _quoted(schema):
    """`schema` as a quoted identifier, and only a name `_new_run_schema`
    could have made: anything else is refused before it reaches a
    statement."""
    if not isinstance(schema, str) or not _RUN_SCHEMA.fullmatch(schema):
        raise SchemaGuardRefused("%r is not a schema of this run" % (schema,))
    return '"%s"' % schema


def _search_path(schema):
    """The run's schema first and the catalog after it: an unqualified table
    or function resolves there, and never in `public`."""
    return "%s, pg_catalog" % _quoted(schema)


def _drop_statement(schema):
    """The ONE drop this file issues: the run's schema, by its own quoted
    name."""
    return "DROP SCHEMA %s CASCADE" % _quoted(schema)


def _admit_only_the_run_schema(own, seen):
    """THE GUARD. A connection is used only when its current_schema() is the
    run's own. `public`, another run's schema, or `pg_catalog` -- what
    current_schema() answers when the run's schema does not exist -- is
    refused before any statement runs on it."""
    _quoted(own)
    if seen != own:
        raise SchemaGuardRefused(
            "a connection's current schema is %r, not this run's %r"
            % (seen, own))


def _bound_engine(schema, zone="UTC", **pool):
    """A pool whose EVERY connection is bound to the run's schema. The search
    path and the session time zone are startup settings, so the server
    applies them before the first statement and no rollback undoes them;
    the guard then reads current_schema() on each new connection, ahead of
    every other connect step, before anything runs on it."""
    from sqlalchemy import event
    from sqlalchemy.ext.asyncio import create_async_engine
    engine = create_async_engine(DSN, connect_args={"server_settings": {
        "search_path": _search_path(schema), "TimeZone": zone}}, **pool)

    def guard(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SELECT current_schema()")
            seen = cursor.fetchone()[0]
        finally:
            cursor.close()
        dbapi_connection.rollback()
        _admit_only_the_run_schema(schema, seen)

    event.listen(engine.sync_engine, "connect", guard, insert=True)
    return engine


@contextlib.asynccontextmanager
async def _own_schema():
    """A schema of this run's own for the length of one case: created fresh,
    yielded, then dropped by its own quoted name with CASCADE -- after the
    case has disposed every engine it bound to it. The admin connection that
    runs those two statements resolves no table at all: its search path is
    the catalog alone."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    schema = _new_run_schema()
    admin = create_async_engine(DSN, poolclass=NullPool, connect_args={
        "server_settings": {"search_path": "pg_catalog"}})
    try:
        async with admin.begin() as conn:
            await conn.execute(text("CREATE SCHEMA %s" % _quoted(schema)))
        try:
            yield schema
        finally:
            async with admin.begin() as conn:
                await conn.execute(text(_drop_statement(schema)))
    finally:
        await admin.dispose()


async def _in_own_schema(fn, *args):
    """`fn(schema, *args)` inside `_own_schema`."""
    async with _own_schema() as schema:
        return await fn(schema, *args)


# ── the server's own version, printed before any case ──────────────────────
#
# The seat's wrapper reports a RESULT line that does not carry the server's
# version, so the run's output leads with it.

async def _server_version():
    """The server's `SHOW server_version`, on a connection that resolves no
    table: its search path is the catalog alone, as `_own_schema`'s admin
    connection's is."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    admin = create_async_engine(DSN, poolclass=NullPool, connect_args={
        "server_settings": {"search_path": "pg_catalog"}})
    try:
        async with admin.connect() as conn:
            return (await conn.execute(text("SHOW server_version"))).scalar_one()
    finally:
        await admin.dispose()


def test_the_server_prints_its_own_version_first(capsys):
    """FIRST IN THE FILE, so the server's own version line leads the run's
    output. Printed past pytest's capture, so it shows whatever the run's
    flags are."""
    require_pg()
    version = asyncio.run(_server_version())
    with capsys.disabled():
        print("[PG-SERVER] SHOW server_version: %s" % version)
    assert version


@pytest.mark.parametrize("raw,opts_out", [
    ("1", True), ("true", True), (" yes ", True), ("on", True),
    ("0", False), ("false", False), ("", False), (None, False), ("maybe", False),
])
def test_only_an_affirmative_opt_out_turns_the_live_check_into_a_skip(raw,
                                                                    opts_out):
    assert _optout(raw) is opts_out


def test_the_live_check_cannot_be_skipped_by_a_missing_dsn_alone():
    assert "pytest.fail(" in inspect.getsource(require_pg)
    mod = sys.modules[__name__]
    saved_dsn, saved_opt = mod.DSN, mod.OPTOUT
    mod.DSN, mod.OPTOUT = None, False
    try:
        with pytest.raises(BaseException) as ex:
            require_pg()
        assert "Failed" in type(ex.value).__name__
        assert "AUTO_LOG_TEST_PG_DSN" in str(ex.value)
        mod.OPTOUT = True
        with pytest.raises(BaseException) as sk:
            require_pg()
        assert "Skipped" in type(sk.value).__name__
        # A DSN runs whatever its database is called: the name decides
        # nothing now; the run's own schema does (the case below).
        mod.DSN, mod.OPTOUT = "postgresql+asyncpg://u@h:1/scr_other", False
        assert require_pg() == "postgresql+asyncpg://u@h:1/scr_other"
    finally:
        mod.DSN, mod.OPTOUT = saved_dsn, saved_opt


def test_only_the_run_schema_is_admitted_and_only_it_is_dropped():
    """THE GUARD, without a database. Two runs never share a name; a
    connection is admitted only when its current schema is exactly the run's
    own; and the one drop names that schema, quoted, and refuses any other
    name."""
    own, other = _new_run_schema(), _new_run_schema()
    assert own != other and _RUN_SCHEMA.fullmatch(own), (own, other)
    _admit_only_the_run_schema(own, own)
    for seen in ("public", "pg_catalog", other, own.upper(), "", None):
        with pytest.raises(SchemaGuardRefused):
            _admit_only_the_run_schema(own, seen)
    assert _search_path(own) == '"%s", pg_catalog' % own
    assert _drop_statement(own) == 'DROP SCHEMA "%s" CASCADE' % own
    for name in ("public", "bug_reports", own + "_x", "x" + own, None):
        with pytest.raises(SchemaGuardRefused):
            _drop_statement(name)
        with pytest.raises(SchemaGuardRefused):
            _admit_only_the_run_schema(name, name)


# ── the three sites of the fix, and their reverted and inert spellings ──────

_GATE = "@_one_retention_pass_at_a_time\n"
_T1_END = ("    )).mappings().all()\n"
           "    await _end_transaction(db)\n"
           "    if not due:\n")
_LOCK_ANSWER = "    return got is True\n"

REVERTED = {
    "prune_auto_logs": [(_GATE, ""),
                        (_T1_END, "    )).mappings().all()\n    if not due:\n")],
    "_take_prune_lock": [(_LOCK_ANSWER, "    return True\n")],
}
TWIN = {
    "prune_auto_logs": [(_GATE, "@(_one_retention_pass_at_a_time)\n"),
                        (_T1_END, "    )).mappings().all()\n"
                                  "    await (_end_transaction)(db)\n"
                                  "    if not due:\n")],
    "_take_prune_lock": [(_LOCK_ANSWER, "    return bool(got is True)\n")],
}


# The live functions, saved at import -- before any case installs a mutant --
# so every mutant is built from the real source: getsource on a compiled
# mutant raises OSError.
_LIVE = {name: getattr(auto_logs, name)
         for name in ("prune_auto_logs", "_take_prune_lock")}


def _mutants(table):
    """Every `auto_logs.<name>` of `table` with its (anchor, replacement)
    pairs applied, each anchor asserted to be exactly one site of the
    function (#432/#279), all compiled into ONE copy of the module's globals
    so a mutated function calls the other mutated functions of the table
    (the reverted pass must read the reverted lock answer, not the real one).
    Built from `_LIVE`, never from what is installed on the module."""
    namespace = dict(vars(auto_logs))
    for name, pairs in table.items():
        src = textwrap.dedent(inspect.getsource(_LIVE[name]))
        for anchor, replacement in pairs:
            assert src.count(anchor) == 1, (name, anchor)
            src = src.replace(anchor, replacement)
        exec(compile(src, "<mutant:%s>" % name, "exec"), namespace)
    return {name: namespace[name] for name in table}


# ── the age test of each statement, and its one-statement mutants ───────────
#
# The pruner's two statements -- the selection in T1 and the delete in T2 --
# each carry the age test in 24-hour days. Each mutant below changes it in ONE
# statement and leaves the other as it is.

_AGE_24H = ("AND created_at < NOW() - CAST(:days AS integer) "
            "* INTERVAL '24 hours'")
_AGE_CALENDAR = ("AND created_at < NOW() - "
                 "make_interval(days => CAST(:days AS integer))")
_SELECTION = "SELECT id::text AS id, log_filename"
_DELETION = "DELETE FROM bug_reports"

#: The old calendar days, in the selection only.
SELECTION_CALENDAR = (_SELECTION, _AGE_CALENDAR)
#: The old calendar days, in the delete only.
DELETION_CALENDAR = (_DELETION, _AGE_CALENDAR)
#: The selection's age test removed (`:days` still bound); the delete as is.
SELECTION_WIDE = (_SELECTION, "AND CAST(:days AS integer) > 0")
#: The selection an hour a day too wide (23-hour days); the delete as is.
SELECTION_23_HOUR_DAYS = (_SELECTION,
                          _AGE_24H.replace("'24 hours'", "'23 hours'"))


def _statement_mutant(statement, replacement):
    """`prune_auto_logs` with the age test of ONE statement -- the
    triple-quoted SQL that starts with `statement` -- replaced, the other
    statement untouched. Both statements of the live source must carry the
    24-hour form exactly once, so a moved or respelled site fails here rather
    than leaving a mutant that changes nothing. Built from `_LIVE` into a copy
    of the module's globals; nothing is installed on the module."""
    src = textwrap.dedent(inspect.getsource(_LIVE["prune_auto_logs"]))
    parts = src.split('"""')
    at = {}
    for start in (_SELECTION, _DELETION):
        hits = [i for i in range(1, len(parts), 2)
                if parts[i].lstrip().startswith(start)]
        assert len(hits) == 1 and parts[hits[0]].count(_AGE_24H) == 1, (
            "the live pruner's %r statement does not carry %r exactly once"
            % (start, _AGE_24H))
        at[start] = hits[0]
    parts[at[statement]] = parts[at[statement]].replace(_AGE_24H, replacement)
    namespace = dict(vars(auto_logs))
    exec(compile('"""'.join(parts),
                 "<mutant:prune_auto_logs:%s>" % statement.split()[0],
                 "exec"), namespace)
    return namespace["prune_auto_logs"]


class _Stall:
    """`_unlink_due_blobs`, held IN ITS WORKER THREAD until `release()`: a
    volume that does not answer. Bounded, so a failing case cannot park a
    thread for ever."""

    def __init__(self, fn):
        self.fn = fn
        self.gate = threading.Event()
        self.lock = threading.Lock()
        self.entered = 0
        self.finished = 0

    def __call__(self, *a, **kw):
        with self.lock:
            self.entered += 1
        try:
            self.gate.wait(60.0)
            return self.fn(*a, **kw)
        finally:
            with self.lock:
                self.finished += 1

    def release(self):
        self.gate.set()


async def _until(predicate, cap_s=10.0, step=0.02):
    for _ in range(max(1, int(cap_s / step))):
        if predicate():
            return True
        await asyncio.sleep(step)
    return bool(predicate())


#: The table retention reads, bare, created in the run's own schema.
_TABLE = ("CREATE TABLE bug_reports (id uuid PRIMARY KEY, "
          "kind varchar(16) NOT NULL DEFAULT 'report', "
          "created_at timestamptz NOT NULL DEFAULT now(), "
          "log_filename text)")


def _blob(logdir, name):
    """A gzip blob on the volume, as an upload leaves one. Answers its name."""
    (pathlib.Path(logdir) / name).write_bytes(gzip.compress(b"x\n"))
    return name


async def _seed(engine, logdir, n_due):
    """A bare `bug_reports` of the columns retention reads, in the run's own
    schema: `n_due` automatic rows past the retention period with blobs on
    the volume, two bug reports as old, two automatic rows ten days old and
    one an hour short of the period, each of those three WITH its blob --
    inside the period, so the rows and blobs a prune below the period or a
    widened selection would wrongly take (the callers here still ask for
    days=7, and the pruner's floor must raise it). Answers what a pass at the
    period must leave: the ids and the blob names (MEDIUM 6)."""
    period = auto_logs.AUTO_LOG_RETENTION_DAYS
    from sqlalchemy import text
    kept, kept_blobs = [], []
    async with engine.begin() as conn:
        await conn.execute(text(_TABLE))
        for i in range(n_due):
            name = _blob(logdir, "due-%02d.log.gz" % i)
            await conn.execute(text(
                "INSERT INTO bug_reports (id, kind, created_at, log_filename) "
                "VALUES (CAST(:id AS uuid), 'auto', now() - make_interval("
                "days => CAST(:d AS integer)), :n)"),
                {"id": str(UUID(int=0x9000 + i)), "d": period + 6 + i,
                 "n": name})
        for i in range(2):
            kept.append(str(UUID(int=0xA000 + i)))
            await conn.execute(text(
                "INSERT INTO bug_reports (id, kind, created_at) VALUES "
                "(CAST(:id AS uuid), 'report', now() - make_interval("
                "days => CAST(:d AS integer)))"),
                {"id": kept[-1], "d": period + 10})
            kept.append(str(UUID(int=0xB000 + i)))
            kept_blobs.append(_blob(logdir, "young-%d.log.gz" % i))
            await conn.execute(text(
                "INSERT INTO bug_reports (id, kind, created_at, log_filename) "
                "VALUES (CAST(:id AS uuid), 'auto', now() - make_interval("
                "days => 10), :n)"),
                {"id": kept[-1], "n": kept_blobs[-1]})
        # NEARLY 14 DAYS OLD: an hour short of the period, so a selection
        # widened by less than a day still reaches it -- and unlinks its blob
        # while the delete, which re-checks age, keeps its row.
        kept.append(str(UUID(int=0xB100)))
        kept_blobs.append(_blob(logdir, "edge.log.gz"))
        await conn.execute(text(
            "INSERT INTO bug_reports (id, kind, created_at, log_filename) "
            "VALUES (CAST(:id AS uuid), 'auto', now() - make_interval("
            "hours => CAST(:h AS integer)), :n)"),
            {"id": kept[-1], "h": 24 * period - 1, "n": kept_blobs[-1]})
    return {"kept": sorted(kept), "kept_blobs": sorted(kept_blobs)}


async def _counts(engine):
    from sqlalchemy import text
    async with engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT kind, created_at < now() - make_interval("
            "days => CAST(:p AS integer)) AS old, "
            "count(*) AS n FROM bug_reports GROUP BY 1, 2"),
            {"p": auto_logs.AUTO_LOG_RETENTION_DAYS})).all()
    return {(r[0], bool(r[1])): int(r[2]) for r in rows}


async def _left(engine, logdir):
    """The ids still in `bug_reports` and the blob names still on the
    volume, both sorted."""
    from sqlalchemy import text
    async with engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT id::text FROM bug_reports"))).all()
    return (sorted(r[0] for r in rows),
            sorted(p.name for p in pathlib.Path(logdir).iterdir()))


def _kept_findings(seen):
    """What a pass at the period got wrong about `_seed`'s rows, read after
    its commit (MEDIUM 6): the ids left must be exactly the bug reports, the
    young rows and the row an hour short of the period, and the blobs left
    exactly those automatic rows' own."""
    want = seen["seeded"]
    bad = []
    if seen["ids"] != want["kept"]:
        bad.append("ids left %r, not %r" % (seen["ids"], want["kept"]))
    if seen["blobs"] != want["kept_blobs"]:
        bad.append("blobs left %r, not %r"
                   % (seen["blobs"], want["kept_blobs"]))
    return bad


async def _drive(schema, logdir, stall, n=30):
    """`n` authorised prune calls at once on one real pool sized like
    production and bound to the run's own `schema`, each on a session of its
    own, while the volume does not answer. Answers what the pool and an
    unrelated checkout read while they wait, every call's status, and the
    table before and after."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    prod = database.engine.pool
    engine = _bound_engine(
        schema, pool_size=prod.size(), max_overflow=prod._max_overflow,
        pool_timeout=prod._timeout, pool_pre_ping=True)
    Session = async_sessionmaker(engine, class_=AsyncSession,
                                 expire_on_commit=False)
    try:
        await _seed(engine, logdir, n_due=n + 10)
        before = await _counts(engine)
        await engine.dispose()

        t = time.monotonic()
        async with Session() as s:
            await s.execute(text("SELECT 1"))
        baseline_s = time.monotonic() - t

        async def one_call():
            async with Session() as s:          # what get_db gives a request
                try:
                    await auto_logs.run_auto_log_prune(
                        x_internal_key="shh", days=7, db=s)
                    return 200
                except HTTPException as e:
                    return e.status_code
                finally:
                    await s.close()

        calls = [asyncio.ensure_future(one_call()) for _ in range(n)]
        reached = await _until(lambda: stall.entered >= 1, 10.0)
        await asyncio.sleep(1.0)        # every other call reaches its state
        out_while_stalled = engine.pool.checkedout()
        refused_early = sum(1 for c in calls if c.done())
        t = time.monotonic()
        try:
            async def unrelated():
                async with Session() as s:      # a queue join, a match report
                    await s.execute(text("SELECT 1"))
            await asyncio.wait_for(unrelated(), 5.0)
            unrelated_outcome = "served"
        except (asyncio.TimeoutError, TimeoutError):
            unrelated_outcome = "still waiting at 5s"
        except Exception as ex:                 # the pool's own timeout
            unrelated_outcome = "failed: %s" % type(ex).__name__
        unrelated_s = time.monotonic() - t
        statuses = list(await asyncio.gather(*calls))
        stall.release()
        await _until(lambda: stall.finished >= stall.entered
                     and auto_logs._VOLUME_POOL._work_queue.qsize() == 0, 30.0)
        await asyncio.sleep(0.2)
        after = await _counts(engine)
        return {"reached": reached, "baseline_s": baseline_s,
                "out": out_while_stalled, "refused_early": refused_early,
                "unrelated": unrelated_outcome, "unrelated_s": unrelated_s,
                "statuses": statuses, "before": before, "after": after,
                "pool_after": engine.pool.checkedout(),
                "pool": (prod.size(), prod._max_overflow, prod._timeout)}
    finally:
        # The table goes with the run's schema (`_own_schema`), after this.
        await engine.dispose()


def _findings(seen):
    bad = []
    if not seen["reached"]:
        return ["no pass reached the volume: %r" % (seen,)]
    if seen["out"]:
        bad.append("%d connection(s) of the real pool checked out while the "
                   "passes waited on the volume" % seen["out"])
    if seen["unrelated"] != "served" or seen["unrelated_s"] > 2.0:
        bad.append("an unrelated checkout was %s after %.2fs (baseline %.3fs)"
                   % (seen["unrelated"], seen["unrelated_s"],
                      seen["baseline_s"]))
    if 200 in seen["statuses"]:
        bad.append("a pass past its ceiling answered 200")
    return bad


def _run_case(logdir, monkeypatch, patches=None):
    monkeypatch.setattr(auto_logs, "_PRUNE_PASS", [None])
    monkeypatch.setattr(auto_logs, "_PRUNE_HELD", {})
    stall = _Stall(auto_logs._unlink_due_blobs)
    monkeypatch.setattr(auto_logs, "_unlink_due_blobs", stall)
    real = {name: getattr(auto_logs, name) for name in (patches or {})}
    for name, fn in (_mutants(patches) if patches else {}).items():
        monkeypatch.setattr(auto_logs, name, fn)
    try:
        seen = asyncio.run(_in_own_schema(_drive, logdir, stall))
    finally:
        stall.release()
        for name, fn in real.items():
            monkeypatch.setattr(auto_logs, name, fn)
    print("[POOL-WITNESS] %s: pool %r, connections checked out while stalled "
          "%d, refused before any statement %d, unrelated checkout %s in "
          "%.3fs (baseline %.3fs), statuses %r, rows before %r after %r"
          % ("fix" if not patches else
             ("REVERTED" if patches is REVERTED else "TWIN"),
             seen["pool"], seen["out"], seen["refused_early"],
             seen["unrelated"], seen["unrelated_s"], seen["baseline_s"],
             sorted(seen["statuses"]), sorted(seen["before"].items()),
             sorted(seen["after"].items())))
    return seen


def test_thirty_prune_calls_on_the_real_pool_leave_it_available(tmp_path,
                                                                monkeypatch):
    """THE WITNESS. Thirty authorised prune calls, the volume stalled, the
    real pool at production's size: no connection checked out while they
    wait, the unrelated checkout served in its normal time, twenty-nine
    refused 409 before any statement, the admitted pass 503 at its ceiling,
    and no row deleted by it. CONTROL (the fix reverted): the unrelated
    checkout waits. TWIN: nothing changes."""
    require_pg()
    prod = database.engine.pool
    assert (prod.size(), prod._max_overflow, prod._timeout) == (20, 10, 30), (
        "database.engine's pool is not 20 + 10 with a 30 s timeout any more; "
        "this witness sizes itself from it, so re-read round 8's finding "
        "against the new size")
    monkeypatch.setattr(main, "BUG_REPORT_LOG_DIR", str(tmp_path))
    monkeypatch.setenv("API_SECRET_KEY", "shh")
    # The ceiling outlasts the unrelated checkout's own 5 s bound, so with the
    # fix reverted that checkout is still waiting when its bound ends.
    monkeypatch.setattr(auto_logs, "AUTO_LOG_SWEEP_HOP_WAIT_S", 8.0)
    monkeypatch.setattr(auto_logs, "_PRUNE_BATCH", 1)

    seen = _run_case(tmp_path, monkeypatch)
    assert _findings(seen) == [], (_findings(seen), seen)
    assert sorted(seen["statuses"]) == [409] * 29 + [503], seen["statuses"]
    assert seen["refused_early"] == 29, seen
    assert seen["after"] == seen["before"], (
        "the pass past its ceiling deleted a row: %r -> %r"
        % (seen["before"], seen["after"]))
    assert seen["pool_after"] == 0, seen

    reverted = _run_case(tmp_path, monkeypatch, REVERTED)
    assert _findings(reverted), (
        "with the fix reverted the unrelated checkout was still served at "
        "once, so this witness cannot see the pool retained: %r" % (reverted,))
    assert reverted["out"] == 30 and reverted["unrelated"] != "served", reverted

    twin = _run_case(tmp_path, monkeypatch, TWIN)
    assert _findings(twin) == [], (
        "the inert twin reds, so the control above is reacting to the sites "
        "being edited rather than to the fix: %r" % (twin,))


def test_a_pass_whose_lock_another_session_holds_is_refused_holding_nothing(
        tmp_path, monkeypatch):
    """The advisory lock is what refuses a second PROCESS. Another session
    holds the retention pass's lock in an open transaction: the route answers
    409, deletes nothing, and returns its connection. Once the lock is gone,
    a pass takes the three due rows and leaves the rest, each with its
    blob."""
    require_pg()
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    monkeypatch.setattr(main, "BUG_REPORT_LOG_DIR", str(tmp_path))
    monkeypatch.setenv("API_SECRET_KEY", "shh")
    monkeypatch.setattr(auto_logs, "_PRUNE_PASS", [None])

    async def drive(schema):
        engine = _bound_engine(schema, pool_size=2, max_overflow=0)
        other = _bound_engine(schema, pool_size=1, max_overflow=0)
        Session = async_sessionmaker(engine, class_=AsyncSession)
        try:
            seeded = await _seed(engine, tmp_path, n_due=3)
            before = await _counts(engine)
            async with other.connect() as holder:
                tx = await holder.begin()
                await holder.execute(
                    text("SELECT pg_advisory_xact_lock(CAST(:c AS integer), "
                         "CAST(:k AS integer))"),
                    {"c": auto_logs.AUTO_LOG_PRUNE_LOCK_CLASS,
                     "k": auto_logs.AUTO_LOG_PRUNE_LOCK_KEY})
                async with Session() as s:
                    try:
                        await auto_logs.run_auto_log_prune(
                            x_internal_key="shh", days=7, db=s)
                        status = 200
                    except HTTPException as e:
                        status = e.status_code
                    out_after_refusal = engine.pool.checkedout()
                await tx.rollback()
            after = await _counts(engine)
            async with Session() as s:
                out = await auto_logs.run_auto_log_prune(
                    x_internal_key="shh", days=7, db=s)
            ids, blobs = await _left(engine, tmp_path)
            left = {"seeded": seeded, "ids": ids, "blobs": blobs}
            return status, out_after_refusal, before, after, out, left
        finally:
            await engine.dispose()
            await other.dispose()

    status, out_after_refusal, before, after, out, left = asyncio.run(
        _in_own_schema(drive))
    print("[LOCK-WITNESS] refused %d with the lock held elsewhere; connections "
          "checked out after the refusal %d; rows before %r after %r; the pass "
          "after the lock was released deleted %d"
          % (status, out_after_refusal, sorted(before.items()),
             sorted(after.items()), out["rows"]))
    assert status == 409, status
    assert out_after_refusal == 0, out_after_refusal
    assert after == before, (before, after)
    # THREE, NOT FIVE (AUTOLOG-BIN-1 round 1). The call asked for days=7;
    # the pruner raises it to the retention period, so the three rows past
    # the period go and the two ten-day automatic rows stay. A pruner
    # without its floor would take those two as well.
    assert out["rows"] == 3, out
    # AND AFTER THE COMMIT, exactly the rows inside the period are left, each
    # with its blob (MEDIUM 6): the count alone cannot see a selection that
    # unlinked young blobs while the delete kept their rows.
    assert _kept_findings(left) == [], left


# ── one pass, live or with one statement mutated, on the run's own schema ───

def _one_pass_case(tmp_path, monkeypatch, label, mutant, seed, zone="UTC",
                   days=None, moves=None):
    """ONE retention pass by the live pruner, or by `mutant` (a statement and
    its replacement, see `_statement_mutant`), on a pool bound to a fresh
    schema of this run's own, the volume at `tmp_path/label`.
    `seed(engine, logdir, schema)` builds the rows. `moves` maps a row id to
    the age in minutes it is given BETWEEN the pass's two transactions: after
    the selection has read it and T1 has ended, before the delete re-reads
    it. Answers the pass's counts, the ids and blobs left after its commit,
    and what `seed` answered."""
    monkeypatch.setattr(auto_logs, "_PRUNE_PASS", [None])
    monkeypatch.setattr(auto_logs, "_PRUNE_HELD", {})
    logdir = tmp_path / label
    logdir.mkdir()
    monkeypatch.setattr(main, "BUG_REPORT_LOG_DIR", str(logdir))
    # Built after the patches above, so a mutant's copy of the module's
    # globals holds the same `_PRUNE_HELD` the real helpers write.
    prune = (_statement_mutant(*mutant) if mutant
             else _LIVE["prune_auto_logs"])
    seen = asyncio.run(_in_own_schema(
        _one_pass, logdir, monkeypatch, prune, seed, zone,
        days or auto_logs.AUTO_LOG_RETENTION_DAYS, moves or {}))
    print("[PASS-WITNESS] %s: counts %r, ids left %r, blobs left %r"
          % (label, seen["out"], seen["ids"], seen["blobs"]))
    return seen


async def _one_pass(schema, logdir, monkeypatch, prune, seed, zone, days,
                    moves):
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
    engine = _bound_engine(schema, zone=zone, pool_size=3, max_overflow=0)
    loop = asyncio.get_running_loop()
    real_unlink = auto_logs._unlink_due_blobs

    async def move_rows():
        async with engine.begin() as conn:
            for rid, mins in moves.items():
                moved = (await conn.execute(text(
                    "UPDATE bug_reports SET created_at = now() - "
                    "make_interval(mins => CAST(:m AS integer)) "
                    "WHERE id = CAST(:id AS uuid)"),
                    {"id": rid, "m": mins})).rowcount
                assert moved == 1, (rid, moved)

    def unlink_after_the_moves(base, plan):
        # On the volume thread: T1 has read the rows and ended, T2 has not
        # begun. The rows move, committed on the loop, before any unlink.
        asyncio.run_coroutine_threadsafe(move_rows(), loop).result(10.0)
        return real_unlink(base, plan)

    try:
        seeded = await seed(engine, logdir, schema)
        if moves:
            monkeypatch.setattr(auto_logs, "_unlink_due_blobs",
                                unlink_after_the_moves)
        try:
            async with async_sessionmaker(engine, class_=AsyncSession)() as s:
                out = await prune(s, days=days)
        finally:
            monkeypatch.setattr(auto_logs, "_unlink_due_blobs", real_unlink)
        ids, blobs = await _left(engine, logdir)
        return {"out": out, "ids": ids, "blobs": blobs, "seeded": seeded}
    finally:
        await engine.dispose()


# ── the spring change (HIGH 1) ───────────────────────────────────────────────
#
# PostgreSQL subtracts CALENDAR days from a timestamptz in the session's zone,
# so across a spring-forward night 14 days back is 335 hours; the pruner
# measures in 24-hour days. NOW() cannot be set, but with the search path
# "<run schema>", pg_catalog an unqualified NOW() reaches a now() the case
# creates in its own schema, which answers a FIXED instant.

_SPRING_ZONE = "America/New_York"   # springs forward 2026-03-08 07:00 UTC
_SPRING_NOW = "make_timestamptz(2026, 3, 8, 19, 0, 0, 'UTC')"   # 12 h after
_STAYS = str(UUID(int=0xC000))
_DUE = str(UUID(int=0xC001))


def _spring(rows):
    """A seed: now() FIXED 12 hours after the change, and `rows` -- id: (age
    in minutes, blob name) -- automatic rows, each with its blob. It checks
    what it built before any pass reads it: an unqualified NOW() reaches the
    fixed clock, the session zone is the spring one, and the period's
    calendar days back from now() end exactly one hour later than the
    period's 24-hour days."""
    async def seed(engine, logdir, schema):
        from sqlalchemy import text
        async with engine.begin() as conn:
            await conn.execute(text(_TABLE))
            await conn.execute(text(
                "CREATE FUNCTION %s.now() RETURNS timestamptz LANGUAGE sql "
                "STABLE AS $$SELECT %s$$" % (_quoted(schema), _SPRING_NOW)))
            for rid, (mins, name) in rows.items():
                await conn.execute(text(
                    "INSERT INTO bug_reports (id, kind, created_at, "
                    "log_filename) VALUES (CAST(:id AS uuid), 'auto', "
                    "now() - make_interval(mins => CAST(:m AS integer)), :n)"),
                    {"id": rid, "m": mins, "n": _blob(logdir, name)})
            clock = tuple((await conn.execute(text(
                "SELECT now() = %s, current_setting('TimeZone'), "
                "(now() - make_interval(days => CAST(:p AS integer))) "
                "- (now() - CAST(:p AS integer) * INTERVAL '24 hours')"
                % _SPRING_NOW),
                {"p": auto_logs.AUTO_LOG_RETENTION_DAYS})).one())
        assert clock == (True, _SPRING_ZONE, datetime.timedelta(hours=1)), (
            "the spring setting did not take -- fixed clock reached, session "
            "zone, calendar-minus-24-hour gap: %r" % (clock,))
        return {"clock": clock}
    return seed


def test_a_row_335_and_a_half_hours_old_across_the_spring_change_stays(
        tmp_path, monkeypatch):
    """HIGH 1, THE SELECTION. now() is fixed 12 hours after a spring-forward
    night. One row is 336.5 hours old, due by any measure; one is 335.5
    hours old, due by calendar days (335 hours across that night) and NOT by
    24-hour days. The pass takes the first, row and blob, and leaves the
    second, row AND blob. MUTANT, the selection on calendar days and the
    delete as it is: it selects the 335.5-hour row and unlinks its blob (the
    delete then keeps the row), and this case must see it."""
    require_pg()
    period_min = auto_logs.AUTO_LOG_RETENTION_DAYS * 24 * 60
    seed = _spring({_STAYS: (period_min - 30, "stays.log.gz"),
                    _DUE: (period_min + 30, "due.log.gz")})
    live = _one_pass_case(tmp_path, monkeypatch, "live", None, seed,
                          zone=_SPRING_ZONE)
    o = live["out"]
    assert (o["due"], o["blobs"], o["rows"], live["ids"], live["blobs"]) == (
        1, 1, 1, [_STAYS], ["stays.log.gz"]), live

    mutant = _one_pass_case(tmp_path, monkeypatch, "selection-calendar",
                            SELECTION_CALENDAR, seed, zone=_SPRING_ZONE)
    assert (mutant["out"]["due"] == 2
            and "stays.log.gz" not in mutant["blobs"]), (
        "the selection on calendar days left the 335.5-hour row's blob, so "
        "this case cannot see the selection's age test: %r" % (mutant,))


def test_the_delete_keeps_a_row_that_is_335_and_a_half_hours_old_when_it_runs(
        tmp_path, monkeypatch):
    """HIGH 1, THE DELETE, WHICH ALONE DECIDES HERE. The pruner has no step
    that runs the delete by itself, so the case uses the re-check the delete
    exists for (#208): both rows are 336.5 hours old when the selection reads
    them -- due by any measure -- and between the two transactions one is
    moved to 335.5 hours. Only the DELETE's own age test reads that row then:
    in 24-hour days it keeps it; in calendar days, 335 hours across the night,
    it deletes it. MUTANT, the delete on calendar days and the selection as
    it is: it deletes both rows, and this case must see it."""
    require_pg()
    period_min = auto_logs.AUTO_LOG_RETENTION_DAYS * 24 * 60
    seed = _spring({_STAYS: (period_min + 30, "stays.log.gz"),
                    _DUE: (period_min + 30, "due.log.gz")})
    moves = {_STAYS: period_min - 30}
    live = _one_pass_case(tmp_path, monkeypatch, "live", None, seed,
                          zone=_SPRING_ZONE, moves=moves)
    o = live["out"]
    # Both selected and both blobs unlinked: the delete had both ids in hand.
    assert (o["due"], o["blobs"], o["rows"], live["ids"]) == (
        2, 2, 1, [_STAYS]), live

    mutant = _one_pass_case(tmp_path, monkeypatch, "delete-calendar",
                            DELETION_CALENDAR, seed, zone=_SPRING_ZONE,
                            moves=moves)
    assert mutant["out"]["rows"] == 2 and mutant["ids"] == [], (
        "the delete on calendar days kept the row 335.5 hours old when it "
        "ran, so this case cannot see the delete's age test: %r" % (mutant,))


def test_a_pass_leaves_every_row_inside_the_period_with_its_blob(
        tmp_path, monkeypatch):
    """MEDIUM 6. `_seed`'s rows, every automatic one with its blob; one pass
    asked for days=7 (floored to the period); then the exact ids and blobs
    left after its commit. MUTANTS, the selection widened alone and the
    delete as it is -- its age test removed, and 23-hour days: each unlinks
    blobs of rows the delete then keeps (the young rows and the row an hour
    short of the period, or that row alone) while the delete still reports
    the three due rows, so only the blobs can see it."""
    require_pg()

    async def seed(engine, logdir, schema):
        return await _seed(engine, logdir, n_due=3)

    live = _one_pass_case(tmp_path, monkeypatch, "live", None, seed, days=7)
    assert _kept_findings(live) == [] and live["out"]["rows"] == 3, live

    for label, mutant, lost in (
            ("selection-wide", SELECTION_WIDE,
             ["edge.log.gz", "young-0.log.gz", "young-1.log.gz"]),
            ("selection-23-hour-days", SELECTION_23_HOUR_DAYS,
             ["edge.log.gz"])):
        seen = _one_pass_case(tmp_path, monkeypatch, label, mutant, seed,
                              days=7)
        assert seen["out"]["rows"] == 3 and seen["ids"] == live["ids"], (
            "%s changed what the delete took, so it is not the selection "
            "widened alone: %r" % (label, seen))
        assert sorted(set(live["blobs"]) - set(seen["blobs"])) == lost, seen
        assert _kept_findings(seen), (
            "%s unlinked blobs of kept rows and the check did not see it: %r"
            % (label, seen))
