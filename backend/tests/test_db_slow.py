"""The api names its slow database statements in its log (db_slow.py).

The first part needs no database: stand-ins for the connection, its record and
the clock. The cases under "live" run on engines built the way database.py
builds its own, against the throwaway database CF_TEST_PG_DSN names; unset and
not waived, they fail (cf_pg.require_live_pg). They create nothing there."""

import ast
import asyncio
import os
import sys
import time
import types

import pytest
from sqlalchemy import event, text

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
sys.path.insert(0, API)
sys.path.insert(0, HERE)

import cf_pg  # noqa: E402
import db_slow  # noqa: E402

SECRET = "zz-bound-value-zz"


class Clock:
    def __init__(self, at=1000.0):
        self.at = at

    def __call__(self):
        return self.at


class Record:
    def __init__(self):
        self.info = {}


class Conn:
    """What the listeners read off a Connection."""
    closed = False
    invalidated = False

    def __init__(self, record):
        self.info = record.info


class Failed(Exception):
    def __init__(self, message, sqlstate=None):
        super().__init__(message)
        self.sqlstate = sqlstate


class Rig:
    def __init__(self):
        self.clock, self.lines = Clock(), []
        # The log knows a connection by id(record), and the pool holds the record
        # as long as the connection is out. So does the rig: a record that nobody
        # holds gives its id to the next one, and two connections become one.
        self.records = []
        self.log = db_slow.SlowLog(clock=self.clock, out=self.lines.append)

    def take(self):
        record = Record()
        self.records.append(record)
        self.log.taken_out(None, record, None)
        return record, Conn(record)

    def start(self, conn, statement):
        self.log.before(conn, None, statement, {"p": SECRET}, None, False)

    def end(self, conn, statement):
        self.log.after(conn, None, statement, {"p": SECRET}, None, False)

    def run(self, conn, statement, seconds):
        self.start(conn, statement)
        self.clock.at += seconds
        self.end(conn, statement)

    def broke(self, conn, error):
        return self.log.error(types.SimpleNamespace(connection=conn, original_exception=error))

    def look(self, later=0.0):
        """The lines one look adds, `later` seconds from now."""
        self.clock.at += later
        n = len(self.lines)
        self.log.look()
        return self.lines[n:]


@pytest.fixture
def rig():
    return Rig()


# == without a database =======================================================

def test_only_a_statement_above_two_seconds_gets_a_line(rig):
    _, conn = rig.take()
    rig.run(conn, "SELECT 1", 0.01)
    rig.run(conn, "SELECT 2", 2.0)
    assert rig.lines == []
    rig.run(conn, "update t SET a = $1", 2.5)
    key = db_slow.statement_hash("update t SET a = $1")
    assert rig.lines == ["[DB-SLOW] 2500 ms UPDATE %s ok" % key,
                         "[DB-SLOW] text %s update t SET a = $?" % key]


@pytest.mark.parametrize("error,word", [
    (Failed("Key (id)=(%s) exists" % SECRET, "57014"), "57014"),
    (Failed("no state: %s" % SECRET), "Failed"),
    (Failed("odd: %s" % SECRET, SECRET), "Failed"),
    (asyncio.CancelledError(), "CancelledError"),
])
def test_a_failed_statement_shows_its_state_and_never_its_message(rig, error, word):
    _, conn = rig.take()
    rig.start(conn, "SELECT a FROM t")
    rig.clock.at += 3
    assert rig.broke(conn, error) is None, "any other answer would replace the error"
    assert rig.lines[0] == "[DB-SLOW] 3000 ms SELECT %s %s" % (db_slow.statement_hash("SELECT a FROM t"), word)
    assert SECRET not in "\n".join(rig.lines)
    assert rig.look(5) == []


def test_an_error_with_no_statement_under_way_prints_nothing(rig):
    """A failed COMMIT, and the pool's own ping (no connection at all)."""
    _, conn = rig.take()
    rig.run(conn, "SELECT 1", 0.1)
    rig.clock.at += 9
    rig.broke(conn, Failed("commit"))
    rig.broke(None, Failed("ping"))
    assert rig.lines == [] and rig.log.failed == 0


def test_a_connection_already_gone_is_not_asked_for_its_info(rig):
    class Gone:
        invalidated, closed = True, False

        @property
        def info(self):
            raise AssertionError("asking opens a new connection")
    rig.broke(Gone(), Failed("lost"))
    assert rig.log.failed == 0


@pytest.mark.parametrize("statement,shown", [
    ("SELECT  'it''s a secret' ,\n 42, 1.5 FROM t", "SELECT ? , ?, ? FROM t"),
    ("SELECT E'a\\'secret' , x", "SELECT ? , x"),
    ("SELECT $$secret$$, $q$secret$ $q$, $1", "SELECT ?, ?, $?"),
    ("-- don't\nSELECT 'secret'", "SELECT ?"),
    ("/* it's */ SELECT 'secret'", "SELECT ?"),
    ("/* a /* it's */ b */ SELECT 'secret'", ""),
    ("SELECT 'secret", "SELECT ?"),
    ('SELECT "o\'k7" , \'secret\'', 'SELECT "o\'k?" , ?'),
    ("SELECT 0xBEEF, 1e5", "SELECT ?, ?e?"),
    ("SELECT p1_steam FROM t WHERE id = 76561190000000001", "SELECT p?_steam FROM t WHERE id = ?"),
])
def test_no_literal_and_no_number_is_shown(statement, shown):
    assert db_slow.masked_statement(statement) == shown


def test_the_text_is_short_and_a_literal_cut_by_the_reading_stays_hidden():
    assert len(db_slow.masked_statement("SELECT " + "a, " * 5000)) <= 160
    long = "-- " + "x" * (db_slow.READ_CHARS - 20) + "\nSELECT '" + "secret" * 50 + "'"
    assert db_slow.masked_statement(long) == "SELECT ?"


def test_the_hash_is_cut_where_the_server_cuts_and_no_character_in_two():
    import hashlib
    head = "x" * 1022
    want = hashlib.md5(head.encode()).hexdigest()[:8]
    assert db_slow.statement_hash(head + "\u00e9 tail") == want       # two bytes, one fits: it goes whole
    assert db_slow.statement_hash("SELECT 1") == hashlib.md5(b"SELECT 1").hexdigest()[:8]


def test_one_line_a_hash_a_minute_and_the_next_tells_what_was_left_out(rig):
    _, conn = rig.take()
    key = db_slow.statement_hash("SELECT a")
    rig.run(conn, "SELECT a", 3)
    rig.run(conn, "SELECT a", 9)
    rig.run(conn, "SELECT a", 4)
    assert len(rig.lines) == 2                       # the line and its text
    rig.clock.at += 60
    rig.run(conn, "SELECT a", 3)
    assert rig.lines[2:] == [
        "[DB-SLOW] 3000 ms SELECT %s ok (left out before it: 2, longest 9000 ms)" % key]


def test_what_was_left_out_is_told_when_no_other_line_follows(rig):
    record, conn = rig.take()
    rig.run(conn, "SELECT a", 3)
    rig.run(conn, "SELECT a", 5)
    rig.log.dropped(None, record)
    assert rig.look(30) == []
    assert rig.look(31) == ["[DB-SLOW] left out 1, longest 5000 ms SELECT %s" % db_slow.statement_hash("SELECT a")]
    assert rig.look(120) == []


def test_thirty_lines_in_any_minute_and_nothing_is_lost(rig):
    _, conn = rig.take()
    at = []
    rig.log.out = lambda line: (rig.lines.append(line), at.append(rig.clock.at))
    names = ["SELECT %s FROM t" % ("a" * n) for n in range(1, 101)]
    for name in names:
        rig.run(conn, name, 2.1)
    for _ in range(60):
        rig.look(10)
    assert max(sum(1 for t in at if first <= t < first + 60) for first in at) <= 30
    for name in names:
        assert any("text %s " % db_slow.statement_hash(name) in line for line in rig.lines), name


def test_the_tables_do_not_grow(rig, monkeypatch):
    monkeypatch.setattr(db_slow, "HASHES_MAX", 20)
    monkeypatch.setattr(db_slow, "HELD_MAX", 10)
    for n in range(1, 200):
        _, conn = rig.take()                          # never given back
        rig.run(conn, "SELECT %s" % ("a" * n), 2.1)
    assert len(rig.log.hashes) == 20 and len(rig.log.held) == 10
    assert len(rig.log.printed) <= 30
    rig.look(100)
    assert any("lost from the full table" in line for line in rig.look(100) + rig.lines)


def test_an_unfinished_statement_is_told_at_ten_seconds_at_sixty_and_every_five_minutes(rig):
    _, conn = rig.take()
    rig.start(conn, "UPDATE t SET a = 5")
    key = db_slow.statement_hash("UPDATE t SET a = 5")
    ages = []
    for _ in range(70):                               # looks at 10, 20, ... 700 s
        for line in rig.look(10):
            if "still running" in line:
                assert line.endswith("ms UPDATE %s" % key), line
                ages.append(int(line.split()[3]) // 1000)
    assert ages == [20, 70, 370, 670]                 # each the first look ABOVE 10, 60, 360, 660 s
    assert sum("text %s UPDATE t SET a = ?" % key in line for line in rig.lines) == 1


def test_connections_waiting_with_one_hash_share_a_line(rig):
    for _ in range(12):
        rig.start(rig.take()[1], "SELECT a FOR UPDATE")
    first = rig.look(11)
    assert len(first) == 2 and first[0].endswith("(12 connections)")
    late = rig.take()[1]
    rig.start(late, "SELECT a FOR UPDATE")
    assert rig.look(11) == []                         # its own ten seconds, inside the gap
    assert rig.look(35) == ["[DB-SLOW] still running 46000 ms SELECT %s" % db_slow.statement_hash("SELECT a FOR UPDATE")]


def test_a_connection_with_nothing_under_way_is_told_the_same_way(rig):
    record, conn = rig.take()
    rig.run(conn, "SELECT a", 1)
    assert rig.look(9) == []
    key = db_slow.statement_hash("SELECT a")
    assert rig.look(2)[0] == "[DB-SLOW] idle connection 11000 ms, held 12000 ms, last SELECT %s" % key
    assert rig.look(10) == []
    assert len(rig.look(40)) == 1
    rig.log.dropped(None, record)
    assert rig.look(1000) == []


def test_a_connection_that_never_sent_anything_has_no_text_line(rig):
    rig.take()
    assert rig.look(11) == ["[DB-SLOW] idle connection 11000 ms, held 11000 ms, last NONE -"]


def test_a_busy_connection_is_not_idle(rig):
    _, conn = rig.take()
    for _ in range(100):
        rig.run(conn, "SELECT a", 1)
    assert rig.look() == []


@pytest.mark.parametrize("args", [(), (Failed("invalidated"),)])
def test_a_note_ends_with_its_checkout(rig, args):
    """A cancelled request: whatever the end was, nothing is printed for ever."""
    record, conn = rig.take()
    rig.start(conn, "SELECT a")
    rig.log.dropped(None, record, *args)
    assert record.info == {} and rig.log.held == {}
    assert rig.look(1000) == []


def test_a_new_statement_replaces_an_old_note(rig):
    _, conn = rig.take()
    rig.start(conn, "SELECT old")
    rig.clock.at += 100
    rig.start(conn, "SELECT new")
    rig.clock.at += 1
    rig.end(conn, "SELECT new")
    assert rig.lines == []


def test_a_listener_that_fails_touches_no_request_and_is_told(rig):
    class Broken:
        closed = invalidated = False

        @property
        def info(self):
            raise RuntimeError(SECRET)
    conn = Broken()
    rig.start(conn, "SELECT 1")
    rig.end(conn, "SELECT 1")
    assert rig.broke(conn, Failed("x")) is None
    rig.log.taken_out(None, object(), None)
    rig.log.dropped(None, object())
    assert rig.log.failed == 5
    told = rig.look()
    assert told == ["[DB-SLOW] own failures so far 5 (last: AttributeError), lost from the full table 0"]
    rig.start(conn, "SELECT 1")
    assert rig.look(10) == [] and len(rig.look(60)) == 1


def test_an_output_that_fails_touches_no_request(rig):
    def out(line):
        raise OSError("closed")
    rig.log.out = out
    _, conn = rig.take()
    rig.run(conn, "SELECT a", 3)
    assert rig.log.failed == 1


class Stop(BaseException):
    pass


def _watch(log, looks):
    """The loop, with a pause that ends at once, for `looks` looks."""
    pauses = []

    async def pause(seconds):
        pauses.append(seconds)
        if len(pauses) > looks:
            raise Stop()
    with pytest.raises(Stop):
        asyncio.run(log.watch(sleep=pause))
    return pauses


def test_the_loop_says_armed_once_and_survives_its_own_errors(rig):
    looks = []

    def look():
        looks.append(1)
        raise RuntimeError("look")
    rig.log.armed = True
    rig.log.look = look
    assert _watch(rig.log, 3) == [10, 10, 10, 10]
    assert len(looks) == 3 and rig.log.failed == 3
    _watch(rig.log, 1)                                # started again by _supervised
    assert rig.lines == ["[DB-SLOW] armed: above 2000 ms, main engine"]


def test_the_loop_says_so_when_nothing_listens(rig):
    rig.log.arm(object())                             # no engine: every listen fails
    _watch(rig.log, 1)
    assert rig.log.armed is False and rig.lines[0].startswith("[DB-SLOW] NOT armed: ")


def test_the_main_engine_alone_is_armed():
    import database
    names = {"before_cursor_execute": db_slow.SLOW_LOG.before, "after_cursor_execute": db_slow.SLOW_LOG.after,
             "handle_error": db_slow.SLOW_LOG.error, "checkout": db_slow.SLOW_LOG.taken_out,
             "checkin": db_slow.SLOW_LOG.dropped, "invalidate": db_slow.SLOW_LOG.dropped, "detach": db_slow.SLOW_LOG.dropped}
    assert db_slow.SLOW_LOG.armed is True
    for name, listener in names.items():
        assert event.contains(database.engine.sync_engine, name, listener), name
        for other in (database.release_engine, database.asm_engine):
            assert not event.contains(other.sync_engine, name, listener), name


def test_a_statement_the_seal_refuses_is_not_noted():
    """The seal's listener stands before this one in database.py."""
    import database
    record = Record()
    held = db_slow._HeldConnection(0.0)
    record.info[db_slow.NOTE_KEY] = held
    with database.post_commit_seal("test"), pytest.raises(database.PostCommitSealed):
        for listener in database.engine.sync_engine.dispatch.before_cursor_execute:
            listener(Conn(record), None, "SELECT 1", {}, None, False)
    assert held.under_way is False


def test_both_roles_start_the_loop_once():
    """In lifespan and outside its `if IS_REPLICA:` statement; the loop's own
    text names no session, no engine and no statement."""
    with open(os.path.join(API, "main.py"), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    (life,) = [n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "lifespan"]

    def starts(root):
        return sum(1 for n in ast.walk(root) if isinstance(n, ast.Call)
                   and ast.unparse(n) == "_supervised('db_slow_watch', _db_slow_loop)")
    assert starts(tree) == starts(life) == 1
    assert sum(starts(n) for n in ast.walk(life)
               if isinstance(n, ast.If) and ast.unparse(n.test) == "IS_REPLICA") == 0
    with open(os.path.join(API, "db_slow.py"), encoding="utf-8") as fh:
        module = ast.parse(fh.read())
    used = {n.attr for n in ast.walk(module) if isinstance(n, ast.Attribute)}
    assert not used & {"execute", "connect", "begin", "commit", "rollback", "scalar"}


# == live =====================================================================

class Live:
    """An engine built as database.py builds its own, with a log of its own:
    above 1 s, and a clock that can be moved on."""

    def __init__(self):
        self.lines, self.ahead = [], 0.0
        self.log = db_slow.SlowLog(clock=lambda: time.monotonic() + self.ahead,
                                   out=self.lines.append, slow_s=1.0)

    async def __aenter__(self):
        import database
        self.engine = database.create_async_engine(
            os.environ[cf_pg.DSN_VAR].replace("postgresql://", "postgresql+asyncpg://"),
            pool_size=2, max_overflow=0, pool_pre_ping=True)
        self.log.arm(self.engine.sync_engine)
        assert self.log.armed, self.log.failure
        return self

    async def __aexit__(self, *exc):
        await self.engine.dispose()

    async def seen(self, needle):
        """pg_stat_activity's row of the statement that runs `needle`."""
        for _ in range(100):
            async with self.engine.connect() as conn:
                row = (await conn.execute(text(
                    "SELECT pid, left(md5(query), 8) AS key, query FROM pg_stat_activity"
                    " WHERE state = 'active' AND pid <> pg_backend_pid() AND strpos(query, :needle) > 0"),
                    {"needle": needle})).mappings().first()
            if row is not None:
                return row
            await asyncio.sleep(0.05)
        pytest.fail("the statement never showed in pg_stat_activity")


def live(body):
    cf_pg.require_live_pg()

    async def go():
        async with Live() as rig:
            await body(rig)
            assert rig.log.failed == 0, rig.log.failure
            assert SECRET not in "\n".join(rig.lines)
    asyncio.run(go())


SLEEP = "SELECT CAST(:v AS text) AS v, pg_sleep(%s) /* %s */"


def test_live_a_slow_statement_and_a_quick_one():
    async def body(rig):
        async with rig.engine.connect() as conn:
            await conn.execute(text("SELECT CAST(:v AS text)"), {"v": SECRET})
            assert rig.lines == []
            await conn.execute(text(SLEEP % ("1.5", "slow")), {"v": SECRET})
        assert len(rig.lines) == 2
        ms, word, end = rig.lines[0].split()[1], rig.lines[0].split()[3], rig.lines[0].split()[-1]
        assert 1450 <= int(ms) < 20000 and (word, end) == ("SELECT", "ok")
        assert "pg_sleep(?)" in rig.lines[1]
    live(body)


def test_live_a_failed_statement_shows_its_sqlstate():
    async def body(rig):
        async with rig.engine.connect() as conn:
            await conn.execute(text("SET LOCAL statement_timeout = '1500ms'"))
            with pytest.raises(Exception) as caught:
                await conn.execute(text(SLEEP % ("20", "failed")), {"v": SECRET})
            assert "statement timeout" in str(caught.value)
        assert rig.lines[0].endswith(" 57014"), rig.lines
        assert rig.log.held == {}
    live(body)


@pytest.mark.parametrize("size", [0, 3000])
def test_live_an_unfinished_statement_has_the_servers_hash_and_a_cancelled_one_leaves_nothing(size):
    """`size`: a statement longer than the server keeps has the same hash too."""
    async def body(rig):
        mark = "unfinished" + "\u00e9" * size

        async def request():
            async with rig.engine.connect() as conn:
                await conn.execute(text(SLEEP % ("20", mark)), {"v": SECRET})
        task = asyncio.ensure_future(request())
        try:
            row = await rig.seen("unfinished")
            rig.ahead += 11
            rig.log.look()
            running = [line for line in rig.lines if "still running" in line]
            assert len(running) == 1 and running[0].split()[-1] == row["key"], (running, row["key"])
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert any(line.endswith("%s CancelledError" % row["key"]) for line in rig.lines), rig.lines
        assert rig.log.held == {}
        told = len(rig.lines)
        rig.ahead += 1000
        rig.log.look()
        assert not [line for line in rig.lines[told:] if "still running" in line or "idle" in line]
    live(body)


def test_live_a_connection_left_idle_is_told_until_it_is_given_back():
    async def body(rig):
        async with rig.engine.connect() as conn:
            await conn.execute(text("SELECT CAST(:v AS text) AS idle_one"), {"v": SECRET})
            rig.ahead += 11
            rig.log.look()
            assert len(rig.lines) == 2 and "idle connection 11" in rig.lines[0], rig.lines
        rig.ahead += 1000
        rig.log.look()
        assert len(rig.lines) == 2 and rig.log.held == {}
    live(body)


def test_live_a_listener_that_raises_inside_changes_no_answer():
    async def body(rig):
        def broken():
            raise RuntimeError("clock")
        clock, rig.log.clock = rig.log.clock, broken
        async with rig.engine.connect() as conn:
            assert (await conn.execute(text("SELECT 7"))).scalar() == 7
            with pytest.raises(Exception) as caught:
                await conn.execute(text("SELECT 1/0"))
            assert "division by zero" in str(caught.value)
        assert rig.log.failed >= 1 and rig.lines == []
        rig.log.clock, rig.log.failed = clock, 0
    live(body)
