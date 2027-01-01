"""The api names its slow database statements in its own log.

Measure only: no limit, no query of its own, no changed answer. database.py
arms it on the MAIN engine alone; main.py starts slow_log_loop on both roles.
Every line starts with [DB-SLOW]:

  armed: above 2000 ms, main engine          once, when the loop starts
  2345 ms SELECT 1a2b3c4d ok                 a statement that ended after 2 s:
                                             its first word, its hash, then ok,
                                             the SQLSTATE, or the error's class
  text 1a2b3c4d SELECT ...                   beside a hash's first line: 160
                                             characters, every quoted literal
                                             and every number a ?
  left out 7, longest 5000 ms SELECT 1a2b3c4d   what the limits below held back
  still running 12345 ms UPDATE 1a2b3c4d     under way for more than 10 s; again
                                             at 60 s, then every 5 minutes
  idle connection 12345 ms, held 15000 ms, last UPDATE 1a2b3c4d
                                             checked out, nothing under way for
                                             more than 10 s; same steps

The hash is the start of the md5 of the statement as sent, cut where the
server cuts it, so left(md5(query), 8) in pg_stat_activity gives the same one.

Limits: one ended-statement line per hash a minute, one line per hash and kind
of the last two every STILL_GAP_S, LINES_A_MINUTE lines in any 60 s, and tables
of fixed size. What is held back is counted and printed later.

A time runs from just before the statement is handed to the driver until this
process has its answer, so it includes any time the event loop was busy with
other work. A normal statement costs two clock reads and a few attribute writes
on an object the connection already holds. Every listener's body is guarded: a
failure here is counted and printed, and never reaches the request.
"""

# Every module-level name here is one no other module of the api uses: the route
# manifest's fingerprints follow a bare name into every module that binds it.
import asyncio as _slow_asyncio
import hashlib as _slow_hashlib
import re as _slow_re
import time as _slow_time
from collections import deque as _slow_deque

from sqlalchemy import event as _slow_event

SLOW_S = 2.0            # a statement that took longer gets a line
EVERY_S = 10            # the loop's pause between two looks
FIRST_S = 10            # under way (or idle) longer than this: the first line
SECOND_S = 60           # the second line; after it one every AGAIN_S
AGAIN_S = 300
STILL_GAP_S = 45        # between two `still running` (or `idle`) lines of one hash
MINUTE_S = 60
LINES_A_MINUTE = 30
HASHES_MAX = 500        # hashes remembered; the one longest unused goes first
HELD_MAX = 200          # connections remembered; the main pool has 30
TEXT_CHARS = 160
READ_CHARS = 4000       # how much of a statement the masking reads
SENT_BYTES = 1023       # what the server keeps of a statement (track_activity_query_size 1024)
NOTE_KEY = "scr_db_slow"     # the note's place on the connection's own record

# Left to right, so that a quote inside a comment opens no literal. An unclosed
# literal or comment, and a comment inside a comment, run to the end.
_SQL_TOKEN = _slow_re.compile(r"""
    (?P<comment> --[^\n]* | /\*(?:(?!/\*).)*?\*/ | /\*.*\Z )
  | (?<![\w$])[eE]'(?:[^'\\]|\\.|'')*(?:'|\Z)
  | '(?:[^']|'')*(?:'|\Z)
  | \$(?P<tag>(?:[^\W\d]\w*)?)\$.*?(?:\$(?P=tag)\$|\Z)
  | (?P<name> "(?:[^"]|"")*(?:"|\Z) )
  | 0[xX][0-9a-fA-F]+
  | \d+(?:\.\d+)*
""", _slow_re.VERBOSE | _slow_re.DOTALL)


def _mask_token(found):
    if found.group("comment") is not None:
        return " "
    if found.group("name") is not None:
        return _slow_re.sub(r"\d+", "?", found.group("name"))
    return "?"


def masked_statement(statement):
    """The statement's first characters with every quoted literal and every
    number replaced by ?, comments dropped, blanks squeezed."""
    return " ".join(_SQL_TOKEN.sub(_mask_token, statement[:READ_CHARS]).split())[:TEXT_CHARS]


def statement_hash(statement):
    """The first 8 hex digits of the md5 of the statement as pg_stat_activity
    shows it: its first SENT_BYTES bytes, no character cut in two."""
    kept = statement.encode("utf-8", "replace")[:SENT_BYTES].decode("utf-8", "ignore")
    return _slow_hashlib.md5(kept.encode("utf-8"), usedforsecurity=False).hexdigest()[:8]


def _first_word(text):
    found = _slow_re.match(r"\W*([A-Za-z]{1,12})", text)
    return found.group(1).upper() if found else "?"


def _error_code(error):
    """The SQLSTATE the driver's error carries, else the error's class name.
    Never its message: the server may put a value into that."""
    state = getattr(error, "sqlstate", None)
    if isinstance(state, str) and _slow_re.fullmatch(r"[0-9A-Z]{5}", state):
        return state
    return type(error).__name__[:40]


def _whole_ms(seconds):
    return int(seconds * 1000)


def _next_due_age(age):
    """The age at which the next line is due, after one printed at `age`."""
    if age < SECOND_S:
        return SECOND_S
    return SECOND_S + AGAIN_S * (int((age - SECOND_S) // AGAIN_S) + 1)


class _HeldConnection:
    """One connection that is checked out."""
    __slots__ = ("taken", "since", "statement", "under_way", "due")

    def __init__(self, now):
        self.taken = now            # when it was checked out
        self.since = now            # when its statement started, or when it last had none
        self.statement = None       # the one under way, or the last one
        self.under_way = False
        self.due = FIRST_S


class _HashRow:
    """What is remembered of one hash."""
    __slots__ = ("word", "text", "at", "left_out", "longest")

    def __init__(self, statement):
        self.text = masked_statement(statement)       # None once printed
        self.word = _first_word(self.text)
        self.at = None                      # its last ended-statement line
        self.left_out = 0
        self.longest = 0.0


class SlowLog:
    def __init__(self, clock=_slow_time.monotonic, out=None, slow_s=SLOW_S):
        self.clock = clock
        self.out = out or (lambda line: print(line, flush=True))
        self.slow_s = slow_s
        self.armed = False
        self.started = False
        self.held = {}              # id(connection record) -> _HeldConnection
        self.hashes = {}            # hash -> _HashRow, the latest used last
        self.still = {}             # (under way, hash) -> when its last line went out
        self.printed = _slow_deque()      # the times of the last minute's lines
        self.failed = 0
        self.failure = ""
        self.pushed_out = 0
        self.told = 0
        self.told_at = None

    def arm(self, sync_engine):
        """Listen on this engine. The listeners that end a note come first and
        the one that makes the note's object last, so a call that fails half
        way leaves nothing that could grow old."""
        try:
            _slow_event.listen(sync_engine, "checkin", self.dropped)
            _slow_event.listen(sync_engine, "invalidate", self.dropped)
            _slow_event.listen(sync_engine, "detach", self.dropped)
            _slow_event.listen(sync_engine, "handle_error", self.error)
            _slow_event.listen(sync_engine, "after_cursor_execute", self.after)
            _slow_event.listen(sync_engine, "before_cursor_execute", self.before)
            _slow_event.listen(sync_engine, "checkout", self.taken_out)
            self.armed = True
        except Exception as exc:
            self.fail(exc)

    def fail(self, exc):
        self.failed += 1
        self.failure = type(exc).__name__

    # -- the listeners ---------------------------------------------------------

    def taken_out(self, dbapi_connection, record, proxy):
        try:
            if len(self.held) >= HELD_MAX:
                self.held.pop(next(iter(self.held)))
            held = _HeldConnection(self.clock())
            record.info[NOTE_KEY] = held
            self.held[id(record)] = held
        except Exception as exc:
            self.fail(exc)

    def dropped(self, dbapi_connection, record, *error):
        """Checked in, invalidated or detached: no note outlives it."""
        try:
            self.held.pop(id(record), None)
            record.info.pop(NOTE_KEY, None)
        except Exception as exc:
            self.fail(exc)

    def before(self, conn, cursor, statement, parameters, context, executemany):
        try:
            held = conn.info.get(NOTE_KEY)
            if held is not None:
                held.statement = statement
                held.under_way = True
                held.due = FIRST_S
                held.since = self.clock()
        except Exception as exc:
            self.fail(exc)

    def after(self, conn, cursor, statement, parameters, context, executemany):
        try:
            self.ended(conn.info.get(NOTE_KEY), None)
        except Exception as exc:
            self.fail(exc)

    def error(self, context):
        """Returns None always: any other value would replace the error."""
        try:
            conn = context.connection
            # None for the pool's own ping; a connection already closed or
            # invalidated has lost its note, and asking for its info would
            # raise or open a new one.
            if conn is not None and not conn.closed and not conn.invalidated:
                self.ended(conn.info.get(NOTE_KEY), context.original_exception)
        except Exception as exc:
            self.fail(exc)

    def ended(self, held, error):
        if held is None or not held.under_way:
            return
        now = self.clock()
        took = now - held.since
        held.under_way = False
        held.since = now
        held.due = FIRST_S
        if took > self.slow_s:
            self.slow(held.statement, took, "ok" if error is None else _error_code(error), now)

    # -- the lines -------------------------------------------------------------

    def room(self, now, lines):
        while self.printed and now - self.printed[0] >= MINUTE_S:
            self.printed.popleft()
        return len(self.printed) + lines <= LINES_A_MINUTE

    def line(self, now, text):
        self.printed.append(now)
        self.out("[DB-SLOW] " + text)

    def hash_row(self, key, statement):
        row = self.hashes.pop(key, None)
        if row is None:
            if len(self.hashes) >= HASHES_MAX:
                self.pushed_out += self.hashes.pop(next(iter(self.hashes))).left_out
            row = _HashRow(statement)
        self.hashes[key] = row
        return row

    def named(self, now, key, row, text):
        """One line, and beside a hash's first one its text. False, and
        nothing printed, where the minute has no room for both."""
        if not self.room(now, 1 if row.text is None else 2):
            return False
        self.line(now, text)
        if row.text is not None:
            self.line(now, "text %s %s" % (key, row.text))
            row.text = None
        return True

    def slow(self, statement, took, code, now):
        key = statement_hash(statement)
        row = self.hash_row(key, statement)
        rest = " (left out before it: %d, longest %d ms)" % (
            row.left_out, _whole_ms(row.longest)) if row.left_out else ""
        if (row.at is None or now - row.at >= MINUTE_S) and self.named(
                now, key, row, "%d ms %s %s %s%s" % (_whole_ms(took), row.word, key, code, rest)):
            row.at, row.left_out, row.longest = now, 0, 0.0
        else:
            row.left_out += 1
            row.longest = max(row.longest, took)

    def look(self):
        """The loop's one pass: what is under way or idle too long, then what
        the limits held back. Its own failures come first, so that a full minute
        cannot hide them. It reads this process's memory only."""
        now = self.clock()
        trouble = self.failed + self.pushed_out
        if trouble != self.told and (self.told_at is None or now - self.told_at >= MINUTE_S) \
                and self.room(now, 1):
            self.told, self.told_at = trouble, now
            self.line(now, "own failures so far %d (last: %s), lost from the full table %d" % (
                self.failed, self.failure or "none", self.pushed_out))
        self.still = {k: at for k, at in self.still.items() if now - at < STILL_GAP_S}
        groups = {}
        for held in list(self.held.values()):
            if now - held.since > held.due:
                key = statement_hash(held.statement) if held.statement else "-"
                groups.setdefault((held.under_way, key), []).append(held)
        for (running, key), found in groups.items():
            if (running, key) in self.still:
                continue                    # due stays: a later look prints it
            age = now - min(h.since for h in found)
            many = " (%d connections)" % len(found) if len(found) > 1 else ""
            row = self.hash_row(key, found[0].statement or "none")
            if key == "-":
                row.text = None             # taken out and nothing sent yet: no text to name
            if running:
                text = "still running %d ms %s %s%s" % (_whole_ms(age), row.word, key, many)
            else:
                text = "idle connection %d ms, held %d ms, last %s %s%s" % (
                    _whole_ms(age), _whole_ms(now - min(h.taken for h in found)), row.word, key, many)
            if not self.named(now, key, row, text):
                break
            self.still[(running, key)] = now
            for held in found:
                held.due = _next_due_age(now - held.since)
        for key, row in list(self.hashes.items()):
            if row.left_out and (row.at is None or now - row.at >= MINUTE_S):
                if not self.named(now, key, row, "left out %d, longest %d ms %s %s" % (
                        row.left_out, _whole_ms(row.longest), row.word, key)):
                    break
                row.at, row.left_out, row.longest = now, 0, 0.0

    async def watch(self, sleep=_slow_asyncio.sleep):
        try:
            if not self.started:
                self.started = True
                self.line(self.clock(), "armed: above %d ms, main engine" % _whole_ms(self.slow_s)
                          if self.armed else "NOT armed: %s" % (self.failure or "arm was not called"))
        except Exception as exc:
            self.fail(exc)
        while True:
            await sleep(EVERY_S)
            try:
                self.look()
            except Exception as exc:
                self.fail(exc)


SLOW_LOG = SlowLog()


def arm_slow_log(sync_engine):
    SLOW_LOG.arm(sync_engine)


async def slow_log_loop():
    """main.py's lifespan starts this on the primary and on the standby."""
    await SLOW_LOG.watch()
