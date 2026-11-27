"""A held-seat refusal names its wait (bug reports 468 and 469; lane OVT-LEAVE-S1).

A 409 raised because the caller's OWN live lease holds a seat now states, for
a game lease, how many whole minutes that lease still has and that it ends
by itself (main._held_seat_refusal). Nothing else moves: the status, the
detail's type (a plain string), every lock, every write, the lease times.

  B1  each changed site, on PostgreSQL: a caller holding a live game lease
      gets 409 with a string detail naming the minutes (rounded up; edges:
      under one minute, whole minutes, the full window, the window cap).
  B2  each changed site: the queue, lobby and lease rows are equal before and
      after the refusal, and its statements are the base's (main's own code
      with the helper answering the base text without a read) plus the one
      read _HELD_SEAT_LEASE_SQL in its savepoint, which takes no lock and
      writes nothing; and a failure of that read still answers 409 with the
      base's text (one case per family).
  B3  a lapsed lease still lets the request through (the husk is cleared),
      with the base's statements: the helper is never reached.
  B4  the kept sites answer the base's text byte for byte (source pins, and a
      database case for each kind of lease the helper declines).
  B5  the census: every 409 of main.py raised because the caller's own lease
      or locked row holds a seat (by the helper call, by the cross-mode
      guard, and by its words) is in CENSUS, with its class, what ends it,
      changed or kept, and how a client at tag v1.41.0 shows it.
  The kind test (which lease gets minutes) is pinned by leases the code's own
  acquire and renew functions build with the code's own constants.
  MUTANTS (test_mutants_*): each is red in a named case whose control is green.

CF_TEST_PG_DSN names the lane database (inv_pg / cf_pg); the source-only
cases run without it. Steam ids are inv_pg's fixture values.
"""

import ast
import builtins
import collections
import contextlib
import inspect
import os
import re
import sys
import textwrap
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from sqlalchemy import event, text  # noqa: E402

import inv_pg  # noqa: E402
import main  # noqa: E402
from inv_pg import Req  # noqa: E402

MAIN_PY = os.path.join(HERE, "..", "api", "main.py")
SENTENCE = ". If you already left it, this clears by itself in about %d min."
CROSS = "You're in a live match in another mode"
CROSS_TAIL = " - finish it first"
OLD_CROSS = CROSS + CROSS_TAIL
LOCKED_2V2 = "You're locked into a 2v2 match"
LOCKED_2V2_OLD = LOCKED_2V2 + " - finish or leave it first"
ELSEWHERE = "You're already in another match"
ELSEWHERE_OLD = ELSEWHERE + " — finish or leave it first"
LOCKED_FFA = "You're locked into another FFA game"
LOCKED_FFA_OLD = LOCKED_FFA + " — finish or leave it first"


def locked(label):
    return "You're locked into another %s game" % label


def locked_old(label):
    return locked(label) + " — finish or leave it first"


def waits(first, n):
    return first + SENTENCE % n


# ── the arithmetic (no database) ─────────────────────────────────────────

def test_minutes_round_up_never_zero_never_above_the_window():
    m = main._held_seat_minutes
    assert m(20, 900) == 1                 # under one minute
    assert m(0.001, 900) == 1              # never 0
    assert m(540, 900) == 9                # exactly whole minutes
    assert m(539.9, 900) == 9
    assert m(485, 900) == 9                # 8 min 5 s rounds UP
    assert m(899.99, 900.000004) == 15     # the full window
    assert m(900.0, 900.000004) == 15      # the window's microseconds do not add a minute
    assert m(900, 840) == 14               # never above the lease's own window
    assert m(301, 300) == 5
    assert main.LEASE_TTL_POLLING < min(main.LEASE_TTL_ASSEMBLY, main.LEASE_TTL_INGAME)


# ── the census (source only) ─────────────────────────────────────────────
#
# Classes: "own row" (the caller's own locked queue row, or its own lease of
# another group of the same mode), "cross-mode" (the caller's live lease of
# another mode, _locked_in_other_queue), "after the rollback" (the same words
# raised after db.rollback(), when _lease_admission_gate refused the seat's
# own acquisition: a lease, a locked row or a match seat hold, and the
# refusing transaction is gone), "seat" (the caller's own open-lobby seat),
# "hold" (a match seat hold), "roster" (another player's lease).
# Shown by the released client (v1.41.0): "detail" = the server's text
# itself (DetailOr, tag ApiClient.cs 21788 and 20235); "toast" = a fixed
# toast (tag ApiClient.cs 14257 ranked, 15926 2v2); "log" = the log alone
# (tag ApiClient.cs 18876 1v2, 20029 FFA, and the continuation and start
# callers' logs).
LAPSE = "the caller's own lease lapses (or is released)"
CENSUS = {
    # (function, first-or-text, form): (count, class, what ends it, disposition, client)
    ("queue_join", CROSS, "helper"): (1, "cross-mode", LAPSE, "changed, for the next client", "toast"),
    ("team_queue_join", CROSS, "helper"): (1, "cross-mode", LAPSE, "changed, for the next client", "toast"),
    ("team_queue_join", LOCKED_2V2, "helper"): (1, "own row", LAPSE, "changed, for the next client", "toast"),
    ("ovt_queue_join", CROSS, "helper"): (1, "cross-mode", LAPSE, "changed, for the next client", "log"),
    ("ffa_queue_join", CROSS, "helper"): (1, "cross-mode", LAPSE, "changed, for the next client", "log"),
    ("_lobby_enroll_caller", "You're locked into another {cfg['label']} game", "helper"):
        (1, "own row", LAPSE, "changed", "detail"),
    ("_lobby_enroll_caller", ELSEWHERE, "helper"): (1, "own row", LAPSE, "changed", "detail"),
    ("_lobby_create_core", CROSS, "helper"): (1, "cross-mode", LAPSE, "changed", "detail"),
    ("_lobby_join_core", CROSS, "helper"): (1, "cross-mode", LAPSE, "changed", "detail"),
    ("_ffa_lobby_enroll_caller", LOCKED_FFA, "helper"): (1, "own row", LAPSE, "changed", "detail"),
    ("_ffa_lobby_enroll_caller", ELSEWHERE, "helper"): (1, "own row", LAPSE, "changed", "detail"),
    ("_ffa_lobby_create_core", CROSS, "helper"): (1, "cross-mode", LAPSE, "changed", "detail"),
    ("_ffa_lobby_join_core", CROSS, "helper"): (1, "cross-mode", LAPSE, "changed", "detail"),
    # KEPT, each with its reason.
    ("ffa_queue_join", LOCKED_FFA_OLD, "text"): (
        2, "own row", "61778: the row's lobby moved between the unlocked and the locked read, the next "
           "request ends it; 61790: a rated active lobby and a version below the floor, ended by the "
           "lobby leaving active or an update; no lease is read at either", "kept", "log"),
    ("_lobby_enroll_caller", OLD_CROSS, "text"): (
        1, "after the rollback", "the gate's cause (lease, locked row or seat hold) is not named and "
           "the refusing transaction is gone", "kept", "detail"),
    ("_ffa_lobby_enroll_caller", OLD_CROSS, "text"): (
        1, "after the rollback", "as above", "kept", "detail"),
    ("_lobby_enroll_caller", "Leave your current lobby first", "text"): (
        1, "seat", "the player's own leave (the seat is renewed by its own poll)", "kept", "detail"),
    ("_ffa_lobby_enroll_caller", "Leave your current lobby first", "text"): (
        1, "seat", "the player's own leave", "kept", "detail"),
    ("team_queue_join", "Leave your 2v2 lobby first", "text"): (
        1, "seat", "the player's own leave", "kept", "toast"),
    ("ovt_queue_join", "Leave your 1v2 lobby first", "text"): (
        1, "seat", "the player's own leave", "kept", "log"),
    ("_lobby_create_core", "Your match is still running - rejoin it or wait for the hold to end", "text"): (
        1, "hold", "the hold's end or the rejoin (a hold, not a lease)", "kept", "detail"),
    ("_lobby_join_core", "Your match is still running - rejoin it or wait for the hold to end", "text"): (
        1, "hold", "as above", "kept", "detail"),
    ("team_series_continuation", "Continuation refused: a player is already in another match", "text"): (
        1, "roster", "any member's lease, asked by the reporter", "kept", "log"),
    ("ovt_series_continuation", "Continuation refused: a player is already in another match", "text"): (
        1, "roster", "as above", "kept", "log"),
    ("_lobby_start_common", "A player is already in another game", "text"): (
        1, "roster", "another member's lease, asked by the host", "kept", "detail"),
    ("ffa_lobby_start", "A player is already in another game", "text"): (
        1, "roster", "another member's lease, asked by the host", "kept", "detail"),
    ("team_lobby_start", "A lobby member entered another live match", "text"): (
        1, "roster", "another member's lease, asked by the host", "kept", "detail"),
    ("ovt_lobby_start", "A lobby member entered another live match", "text"): (
        1, "roster", "another member's lease, asked by the host", "kept", "detail"),
}
CLASS_WORDS = re.compile(r"finish|locked into|in another|another live|Leave your|hold to end")


def _status_and_detail(call):
    status = call.args[0] if call.args else None
    detail = call.args[1] if len(call.args) > 1 else None
    for kw in call.keywords:
        if kw.arg == "status_code":
            status = kw.value
        elif kw.arg == "detail":
            detail = kw.value
    return status, detail


def _text_of(node):
    """A literal's text; an f-string's with each field as {expression}, so
    the key does not hang on how ast.unparse quotes."""
    if isinstance(node, ast.Constant):
        return node.value
    out = []
    for part in node.values:
        if isinstance(part, ast.Constant):
            out.append(part.value)
        else:
            out.append("{%s}" % ast.unparse(part.value))
    return "".join(out)


def census_of(src):
    """Counter of (function, first-or-text, form) over every HTTPException
    built in `src` whose status is 409 and whose detail is the helper or a
    literal carrying CLASS_WORDS; plus the functions that call the
    cross-mode guard (each must build its refusal with the helper)."""
    tree = ast.parse(src)
    got = collections.Counter()
    guard_callers = set()
    for top in tree.body:
        if not isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for node in ast.walk(top):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "_locked_in_other_queue"):
                guard_callers.add(top.name)
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "HTTPException"):
                continue
            status, detail = _status_and_detail(node)
            if not (isinstance(status, ast.Constant) and status.value == 409):
                continue
            if (isinstance(detail, ast.Await) and isinstance(detail.value, ast.Call)
                    and isinstance(detail.value.func, ast.Name)
                    and detail.value.func.id == "_held_seat_refusal"):
                got[(top.name, _text_of(detail.value.args[2]), "helper")] += 1
            elif isinstance(detail, (ast.Constant, ast.JoinedStr)):
                words = _text_of(detail)
                if isinstance(words, str) and CLASS_WORDS.search(words):
                    got[(top.name, words, "text")] += 1
    return got, guard_callers


def _main_src():
    with open(MAIN_PY, encoding="utf-8") as fh:
        return fh.read()


def _census_problems(src):
    got, guard_callers = census_of(src)
    want = collections.Counter({k: v[0] for k, v in CENSUS.items()})
    problems = []
    if got != want:
        problems.append(("census", sorted((got - want).items()), sorted((want - got).items())))
    helper_fns = {k[0] for k, v in CENSUS.items() if k[2] == "helper"}
    cross_fns = {k[0] for k, v in CENSUS.items() if k[2] == "helper" and v[1] == "cross-mode"}
    if guard_callers - {"_locked_in_other_queue"} != cross_fns:
        problems.append(("guard callers", sorted(guard_callers), sorted(cross_fns)))
    assert cross_fns <= helper_fns
    return problems


def test_b5_census_every_held_seat_refusal_is_listed():
    assert _census_problems(_main_src()) == []
    for key, row in CENSUS.items():
        assert len(row) == 5 and row[3].startswith(("changed", "kept")), key
        assert row[4] in ("detail", "toast", "log"), key


def test_b5_census_turns_red_on_a_new_site_and_on_a_site_left_old():
    src = _main_src()
    # A new refusal outside the list.
    planted = src.replace(
        "async def _held_seat_refusal(",
        "async def _planted_site(db):\n"
        "    raise HTTPException(409, \"You're locked into another game - finish or leave it first\")\n\n\n"
        "async def _held_seat_refusal(", 1)
    assert planted != src and _census_problems(planted)
    # A changed site left with its old text (MUTANT 4, source half).
    old_site = ('        raise HTTPException(409, await _held_seat_refusal(\n'
                '            db, player.id, f"You\'re locked into another {cfg[\'label\']} game",'
                ' " — finish or leave it first"))\n')
    assert src.count(old_site) == 1
    left = src.replace(old_site, '        raise HTTPException(\n'
                       '            409, f"You\'re locked into another {cfg[\'label\']} game'
                       ' — finish or leave it first")\n')
    assert _census_problems(left)
    # A new cross-mode guard caller whose refusal keeps the old words.
    guarded = src.replace(
        "async def _held_seat_refusal(",
        "async def _planted_guard(db, player):\n"
        "    if await _locked_in_other_queue(db, player.id, 'ffa_queue'):\n"
        "        raise HTTPException(409, \"x\")\n\n\n"
        "async def _held_seat_refusal(", 1)
    assert _census_problems(guarded)


def test_b4_changed_sites_rebuild_the_base_text_byte_for_byte():
    """Every helper call's first + tail is the site's old text, so a declined
    lease answers exactly what the base answered."""
    tree = ast.parse(_main_src())
    seen = collections.Counter()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "_held_seat_refusal"):
            first, tail = node.args[2], node.args[3]
            assert isinstance(tail, ast.Constant)
            seen[_text_of(first) + tail.value] += 1
    assert seen == collections.Counter({
        OLD_CROSS: 8,
        LOCKED_2V2_OLD: 1,
        "You're locked into another {cfg['label']} game — finish or leave it first": 1,
        ELSEWHERE_OLD: 2,
        LOCKED_FFA_OLD: 1,
    }), seen


def test_b4_helper_read_takes_no_lock_and_writes_nothing():
    sql = " ".join(main._HELD_SEAT_LEASE_SQL.split()).upper()
    assert sql.startswith("SELECT ")
    for word in ("FOR UPDATE", "FOR NO KEY", "FOR SHARE", "INSERT", "UPDATE ", "DELETE", "LOCK "):
        assert word not in sql, word
    assert "EXPIRES_AT > CLOCK_TIMESTAMP()" in sql
    assert "PLAYER_ID = :PID" in sql


# ── PostgreSQL cases ─────────────────────────────────────────────────────

class Stmts:
    """Every statement the case's engine sends while it is open, as sent
    (after any inv_pg rewrite), savepoint names normalised."""

    def __init__(self, engine):
        self.engine = engine
        self.rows = []
        event.listen(engine.sync_engine, "before_cursor_execute", self._before, retval=True)

    def _before(self, conn, cursor, statement, parameters, context, executemany):
        self.rows.append(_norm(statement))
        return statement, parameters

    def close(self):
        event.remove(self.engine.sync_engine, "before_cursor_execute", self._before)


HELD_LINE = "[HELD-SEAT] wait mode=%s minutes=%d"


@contextlib.contextmanager
def main_lines():
    """Every line main.py prints while open (its module-level `print` is
    replaced, so functions main defines, mutants included, are recorded);
    each line is still printed."""
    rows = []

    def _print(*a, sep=" ", **kw):
        rows.append(sep.join(str(x) for x in a))
        builtins.print(*a, sep=sep, **kw)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(main, "print", _print, raising=False)
        yield rows


def _marked_name():
    """A display name no other line can hold by chance."""
    return "hsw" + uuid.uuid4().hex[:12]


HELPER_LINE = re.compile(r"\[HELD-SEAT\] |\[LEASE\] held-seat wait read failed ")


def no_identity(name, lines, p):
    """No line the helper prints names the player: not the account id, the
    Steam id or the display name. The lines main.py printed at the base
    are not judged here: the FFA enrol's own refusal line names the Steam
    id, as it did before this change. At least one helper line must have
    been printed, or the check would judge nothing."""
    helper = [l for l in lines if HELPER_LINE.match(l)]
    assert helper, (name, "no helper line was printed", lines)
    for line in helper:
        for v in (str(p.id), p.sid, p.name):
            assert v not in line, (name, "a line names the player", line)


def held_lines(lines):
    return [l for l in lines if l.startswith("[HELD-SEAT]")]


def _norm(sql):
    """A statement with its bind placeholders and savepoint names made
    dialect-neutral, so the helper's text compares with what was sent."""
    sql = re.sub(r"sa_savepoint_\d+", "sa_savepoint_N", sql)
    return re.sub(r"\$\d+|%\(\w+\)s|%s|(?<![:\w]):\w+", "?", sql)


def _helper_compiled():
    return _norm(main._HELD_SEAT_LEASE_SQL)


async def _base_twin(db, player_id, first, tail):
    """The base: the site's old text and no read (also MUTANT 3)."""
    return first + tail


async def recorded(env, call):
    # Two runs compared statement for statement must start from the same
    # process state: the service-account id cache refreshes on a clock
    # (_assert_no_service_subject's guard), so it is emptied before each run
    # and both runs make the same refresh read.
    main._service_player_uuid_cache = None
    rec = Stmts(env.engine)
    try:
        ans = await env.call(call)
    finally:
        rec.close()
    return ans, rec.rows


async def refusal(env, name, call, base_text, expect):
    """B1 + B2 for one site: the base twin answers `base_text`, the code
    answers `expect`; rows equal before and after both; the code's
    statements are the twin's plus exactly the one helper read, in its own
    savepoint (SAVEPOINT, the read, RELEASE SAVEPOINT)."""
    before = await env.snapshot()
    with pytest.MonkeyPatch.context() as m:
        m.setattr(main, "_held_seat_refusal", _base_twin)
        base_ans, base_rows = await recorded(env, call)
    assert base_ans.status == 409 and base_ans.body == base_text, (name, "base", base_ans)
    assert await env.snapshot() == before, (name, "base moved rows")
    ans, rows = await recorded(env, call)
    assert ans.status == 409, (name, ans)
    assert isinstance(ans.body, str), (name, ans)
    assert ans.body == expect, (name, ans.body, expect)
    assert await env.snapshot() == before, (name, "refusal moved rows")
    reads = [s for s in rows if "AS window_s" in s]
    assert reads == [_helper_compiled()], (name, reads)
    i = rows.index(_helper_compiled())
    assert 0 < i < len(rows) - 1, (name, i)
    assert rows[i - 1] == "SAVEPOINT sa_savepoint_N", (name, rows[i - 1])
    assert rows[i + 1] == "RELEASE SAVEPOINT sa_savepoint_N", (name, rows[i + 1])
    rest = rows[:i - 1] + rows[i + 2:]
    assert rest == base_rows, (name, [s for s in rest if s not in base_rows][:3],
                               [s for s in base_rows if s not in rest][:3])


async def read_fails(env, name, call, base_text, p):
    """The helper's read made to raise (its table renamed in the statement):
    the answer is still 409 with the base's text byte for byte, the rows
    are unchanged, the failed read's one line is printed, no [HELD-SEAT]
    line is, and no line names the player. The engine hides bind
    parameters in error text here as every engine database.py builds does
    (test_every_api_engine_hides_bind_parameters)."""
    before = await env.snapshot()
    sync = env.engine.sync_engine
    hidden = sync.hide_parameters
    sync.hide_parameters = True
    try:
        with main_lines() as lines, env.rewriting(
                "FROM queue_leases", "FROM queue_leases_absent_ovts1",
                where="AS window_s") as hits:
            try:
                ans = await env.call(call)
            except Exception as exc:                  # the fallback is gone
                raise AssertionError((name, "raised", type(exc).__name__, str(exc)[:200]))
    finally:
        sync.hide_parameters = hidden
    assert hits, (name, "the read was never reached")
    assert ans.status == 409 and ans.body == base_text, (name, ans)
    assert await env.snapshot() == before, (name, "moved rows")
    failed = [l for l in lines
              if l.startswith("[LEASE] held-seat wait read failed (answering the base text): ")]
    assert len(failed) == 1, (name, lines)                     # the existence count
    assert held_lines(lines) == [], (name, lines)
    no_identity(name, lines, p)


async def sc_read_fails_own_row(env):
    p = await env.player(_marked_name())
    _, gid = await locked_row(env, "ovt", p, uuid.uuid4())
    await game_lease(env, p, "ovt", gid)
    await read_fails(env, "62214 read fails", _lobby_create("ovt", p), locked_old("1v2"), p)


async def sc_read_fails_elsewhere(env):
    p = await env.player(_marked_name())
    await game_lease(env, p, "ffa", uuid.uuid4())
    await read_fails(env, "64108 read fails", _lobby_create("ffa", p), ELSEWHERE_OLD, p)


async def sc_read_fails_cross(env):
    p = await env.player(_marked_name())
    await game_lease(env, p, "ovt", uuid.uuid4())
    await read_fails(env, "21233 read fails", _queue_join("ranked", p), OLD_CROSS, p)


def test_every_api_engine_hides_bind_parameters():
    """The failed read's line holds the driver's error text; with bind
    parameters hidden it cannot hold the player's id. Every engine the api
    uses comes from database.create_async_engine."""
    import database
    assert database.engine.sync_engine.hide_parameters is True
    assert database.release_engine.sync_engine.hide_parameters is True


def test_a_failed_read_keeps_the_409_and_the_base_text(monkeypatch):
    async def body(env):
        await sc_read_fails_own_row(env)
        await sc_read_fails_elsewhere(env)
        await sc_read_fails_cross(env)
    inv_pg.case(monkeypatch, body, prefix="hsw_fail")


async def game_lease(env, p, mode, gid, ttl=None, *, shift=0, renew=False):
    """The caller's lease, built by the code's own acquire (and renew) with
    the code's own constants; `shift` seconds then move all three stamps
    back together, so the window stays the one the code set."""
    ttl = main.LEASE_TTL_ASSEMBLY if ttl is None else ttl
    async with env.sm() as db:
        await db.execute(text("DELETE FROM queue_leases WHERE player_id = :pid"), {"pid": p.id})
        assert await main._lease_acquire(db, p.id, mode, gid, ttl)
        if renew:
            assert await main._lease_renew(db, p.id, mode, gid, main.LEASE_TTL_INGAME,
                                           max_total_seconds=main.LEASE_MAX_INGAME_TOTAL)
        await db.commit()
    if shift:
        await env.conn.execute(
            "UPDATE queue_leases SET acquired_at = acquired_at - make_interval(secs => CAST($2 AS double precision)),"
            "       renewed_at = renewed_at - make_interval(secs => CAST($2 AS double precision)),"
            "       expires_at = expires_at - make_interval(secs => CAST($2 AS double precision))"
            " WHERE player_id = $1", p.id, float(shift))


async def locked_row(env, mode, p, gid=None):
    """`p` opens a lobby of `mode` (its row and seat lease by the code),
    then the row is turned into a locked one of group `gid` (the lobby's
    own id when None, as FFA locks it)."""
    lid = await env.create(mode, p)
    gid = lid if gid is None else gid
    await env.conn.execute(
        "UPDATE %s SET status = 'ready_join', series_id = $2 WHERE player_id = $1"
        % inv_pg.QUEUE_TABLE[mode], p.id, gid)
    return lid, gid


def _lobby_create(mode, p):
    if mode == "ffa":
        req = main._FfaLobbyCreateReq(steam_id=p.sid, display_name=p.name)
        return lambda db: main.ffa_lobby_create(req, Req(p.sid), db)
    req = main._LobbyCreateReq(steam_id=p.sid, display_name=p.name)
    return lambda db: main._lobby_create_impl(mode, req, Req(p.sid), db)


def _lobby_join(mode, p, lid):
    if mode == "ffa":
        req = main._FfaLobbyJoinReq(steam_id=p.sid, display_name=p.name, lobby_id=str(lid))
        return lambda db: main.ffa_lobby_join(req, Req(p.sid), db)
    req = main._LobbyJoinReq(steam_id=p.sid, display_name=p.name, lobby_id=str(lid))
    return lambda db: main._lobby_join_impl(mode, req, Req(p.sid), db)


def _queue_join(kind, p):
    if kind == "ranked":
        req = main.QueueJoinRequest(steam_id=p.sid, display_name=p.name)
        return lambda db: main.queue_join(req, Req(p.sid), db)
    if kind == "team":
        req = main.TeamQueueJoinRequest(steam_id=p.sid, display_name=p.name)
        return lambda db: main.team_queue_join(req, Req(p.sid), db)
    if kind == "ovt":
        req = main._OvtQueueJoinReq(steam_id=p.sid, display_name=p.name)
        return lambda db: main.ovt_queue_join(req, Req(p.sid), db)
    req = main._FfaQueueJoinReq(steam_id=p.sid, display_name=p.name)
    return lambda db: main.ffa_queue_join(req, Req(p.sid), db)


LABEL = {"team": "2v2", "ovt": "1v2"}


# The own-row and same-mode sites. Each scenario returns nothing and fails
# by assertion; the mutant cases run them under a mutant.

async def sc_ovt_create_locked(env, shift=300, want=10):
    p = await env.player()
    _, gid = await locked_row(env, "ovt", p, uuid.uuid4())
    await game_lease(env, p, "ovt", gid, shift=shift)
    await refusal(env, "62214 ovt create", _lobby_create("ovt", p),
                  locked_old("1v2"), waits(locked("1v2"), want))


async def sc_team_join_locked(env):
    p, host = await env.player(), await env.player()
    _, gid = await locked_row(env, "team", p, uuid.uuid4())
    await game_lease(env, p, "team", gid, shift=125)          # 775 s left -> 13
    lid = await env.create("team", host)
    await refusal(env, "62214 team join", _lobby_join("team", p, lid),
                  locked_old("2v2"), waits(locked("2v2"), 13))


async def sc_ffa_create_locked(env):
    p = await env.player()
    _, gid = await locked_row(env, "ffa", p)
    await game_lease(env, p, "ffa", gid, shift=610)           # 290 s left -> 5
    await refusal(env, "64082 ffa create", _lobby_create("ffa", p),
                  LOCKED_FFA_OLD, waits(LOCKED_FFA, 5))


async def sc_team_queue_join_locked(env):
    p = await env.player()
    _, gid = await locked_row(env, "team", p, uuid.uuid4())
    await game_lease(env, p, "team", gid, shift=840)          # 60 s left -> 1
    await refusal(env, "53486 team queue join", _queue_join("team", p),
                  LOCKED_2V2_OLD, waits(LOCKED_2V2, 1))


async def sc_ovt_create_elsewhere(env):
    p = await env.player()
    await game_lease(env, p, "ovt", uuid.uuid4(), shift=430)  # 470 s left -> 8
    await refusal(env, "62240 ovt create", _lobby_create("ovt", p),
                  ELSEWHERE_OLD, waits(ELSEWHERE, 8))


async def sc_ffa_join_elsewhere(env):
    p, host = await env.player(), await env.player()
    lid = await env.create("ffa", host)
    await game_lease(env, p, "ffa", uuid.uuid4(), shift=700)  # 200 s left -> 4
    await refusal(env, "64108 ffa join", _lobby_join("ffa", p, lid),
                  ELSEWHERE_OLD, waits(ELSEWHERE, 4))


def test_b1_b2_own_row_and_same_mode_sites(monkeypatch):
    async def body(env):
        await sc_ovt_create_locked(env)
        await sc_team_join_locked(env)
        await sc_ffa_create_locked(env)
        await sc_team_queue_join_locked(env)
        await sc_ovt_create_elsewhere(env)
        await sc_ffa_join_elsewhere(env)
    inv_pg.case(monkeypatch, body, prefix="hsw_own")


def test_b1_edges_at_the_1v2_lobby(monkeypatch):
    async def body(env):
        await sc_ovt_create_locked(env, shift=880, want=1)      # 20 s left: under one minute
        await sc_ovt_create_locked(env, shift=360, want=9)      # 540 s: exactly nine minutes
        await sc_ovt_create_locked(env, shift=415, want=9)      # 485 s: 8 min 5 s rounds up
        await sc_ovt_create_locked(env, shift=0, want=15)       # the full window
        # The window cap: renewed_at moved forward a minute, expires_at kept.
        p = await env.player()
        _, gid = await locked_row(env, "ovt", p, uuid.uuid4())
        await game_lease(env, p, "ovt", gid)
        await env.conn.execute("UPDATE queue_leases SET renewed_at = renewed_at"
                               " + make_interval(secs => 60) WHERE player_id = $1", p.id)
        await refusal(env, "62214 window cap", _lobby_create("ovt", p),
                      locked_old("1v2"), waits(locked("1v2"), 14))
    inv_pg.case(monkeypatch, body, prefix="hsw_edge")


CROSS_SITES = (
    # (census line, call builder, the caller's lease mode, shift, minutes)
    ("21233 queue join", lambda env, p: _queue_join("ranked", p), "ovt", 0, 15),
    ("53465 team queue join", lambda env, p: _queue_join("team", p), "ovt", 61, 14),
    ("57909 ovt queue join", lambda env, p: _queue_join("ovt", p), "team", 179, 13),
    ("61796 ffa queue join", lambda env, p: _queue_join("ffa", p), "ovt", 241, 11),
    ("62393 team create", lambda env, p: _lobby_create("team", p), "ffa", 301, 10),
    ("62447 ovt join", lambda env, p: _lobby_join("ovt", p, uuid.uuid4()), "team", 361, 9),
    ("64197 ffa create", lambda env, p: _lobby_create("ffa", p), "team", 421, 8),
    ("64246 ffa join", lambda env, p: _lobby_join("ffa", p, uuid.uuid4()), "ovt", 481, 7),
)


async def sc_cross(env, site):
    name, build, mode, shift, want = site
    p = await env.player()
    await game_lease(env, p, mode, uuid.uuid4(), shift=shift)
    await refusal(env, name, build(env, p), OLD_CROSS, waits(CROSS, want))


def test_b1_b2_cross_mode_sites(monkeypatch):
    async def body(env):
        for site in CROSS_SITES:
            await sc_cross(env, site)
    inv_pg.case(monkeypatch, body, prefix="hsw_cross")


# The kind test, pinned by the code's own writers and constants.

async def sc_seat_lease_answers_base(env, seat_mode="ovt", at=("team", "create")):
    p = await env.player(_marked_name())
    lid = await env.create(seat_mode, p)       # the enrol's own LEASE_TTL_POLLING acquire
    async with env.sm() as db:                 # and the seat renewers' own call
        assert await main._lease_renew(db, p.id, seat_mode, lid, main.LEASE_TTL_POLLING,
                                       max_total_seconds=main.LEASE_MAX_LOBBY_SEAT)
        await db.commit()
    call = _lobby_create(at[0], p)
    name = "seat lease %s" % seat_mode
    with main_lines() as lines:
        await refusal(env, name, call, OLD_CROSS, OLD_CROSS)
    # The helper prints nothing here, so no helper line can name the player.
    assert [l for l in lines if HELPER_LINE.match(l)] == [], (name, lines)


async def sc_game_lease_names_minutes(env, mode, at):
    """The minutes, and the one counted line: exactly once (the base twin's
    run prints none), holding the mode and the minutes and nothing else."""
    p = await env.player(_marked_name())
    await game_lease(env, p, mode, uuid.uuid4(), renew=True)    # acquire, then the in_match renewal
    name = "game lease %s" % mode
    with main_lines() as lines:
        await refusal(env, name, _lobby_create(at, p), OLD_CROSS, waits(CROSS, 15))
    assert len(held_lines(lines)) == 1, (name, lines)          # the existence count
    no_identity(name, lines, p)
    assert held_lines(lines) == [HELD_LINE % (mode, 15)], (name, lines)


async def sc_ranked_lease_answers_base(env, gid):
    p = await env.player(_marked_name())
    await game_lease(env, p, "ranked", gid,
                     main.LEASE_TTL_POLLING if gid is None else main.LEASE_TTL_INGAME)
    with main_lines() as lines:
        await refusal(env, "ranked lease", _lobby_create("ovt", p), OLD_CROSS, OLD_CROSS)
    # The helper prints nothing here, so no helper line can name the player.
    assert [l for l in lines if HELPER_LINE.match(l)] == [], ("ranked lease", lines)


def test_kind_test_by_the_code_s_own_writers(monkeypatch):
    async def body(env):
        await sc_seat_lease_answers_base(env, "ovt", ("team", "create"))
        await sc_seat_lease_answers_base(env, "team", ("ffa", "create"))
        await sc_seat_lease_answers_base(env, "ffa", ("ovt", "create"))
        await sc_game_lease_names_minutes(env, "team", "ovt")
        await sc_game_lease_names_minutes(env, "ovt", "team")
        await sc_game_lease_names_minutes(env, "ffa", "team")
        await sc_ranked_lease_answers_base(env, None)
        await sc_ranked_lease_answers_base(env, uuid.uuid4())
    inv_pg.case(monkeypatch, body, prefix="hsw_kind")


# B3: a lapsed lease lets the request through, with the base's statements.

async def lapsed(env, name, seed, call_of):
    """Two players seeded alike: one call under the base twin, one under
    the code; both 200, the same statements, and no helper read."""
    answers, rows = [], []
    for twin in (True, False):
        p = await env.player()
        await seed(p)
        with pytest.MonkeyPatch.context() as m:
            if twin:
                m.setattr(main, "_held_seat_refusal", _base_twin)
            ans, got = await recorded(env, call_of(p))
        answers.append(ans)
        rows.append(got)
    assert [a.status for a in answers] == [200, 200], (name, answers)
    assert not any("AS window_s" in s for s in rows[1]), name
    assert rows[0] == rows[1], (name, [s for s in rows[1] if s not in rows[0]][:3])


def test_b3_a_lapsed_lease_still_clears_the_husk(monkeypatch):
    async def body(env):
        async def ovt_husk(p):
            _, gid = await locked_row(env, "ovt", p, uuid.uuid4())
            await game_lease(env, p, "ovt", gid, shift=main.LEASE_TTL_ASSEMBLY + 60)
        await lapsed(env, "ovt create over a husk", ovt_husk, lambda p: _lobby_create("ovt", p))

        async def ffa_husk(p):
            _, gid = await locked_row(env, "ffa", p)
            await game_lease(env, p, "ffa", gid, shift=main.LEASE_TTL_ASSEMBLY + 60)
        await lapsed(env, "ffa create over a husk", ffa_husk, lambda p: _lobby_create("ffa", p))

        async def team_lease_gone(p):
            await game_lease(env, p, "team", uuid.uuid4(), shift=main.LEASE_TTL_ASSEMBLY + 60)
        await lapsed(env, "ovt create past a lapsed team lease", team_lease_gone,
                     lambda p: _lobby_create("ovt", p))
    inv_pg.case(monkeypatch, body, prefix="hsw_lapse")


def test_b4_kept_seat_refusal_answers_the_base_text(monkeypatch):
    async def body(env):
        p, host = await env.player(), await env.player()
        await env.create("ovt", p)
        lid = await env.create("ovt", host)
        ans = await env.join("ovt", p, lid)
        assert ans.status == 409 and ans.body == "Leave your current lobby first", ans
    inv_pg.case(monkeypatch, body, prefix="hsw_kept")


# ── MUTANTS: each red in its named case, its control green ───────────────

def _mutant_fn(name, old, new):
    src = textwrap.dedent(inspect.getsource(getattr(main, name)))
    assert src.count(old) == 1, (name, old)
    ns = {}
    exec(compile(src.replace(old, new), main.__file__, "exec"), main.__dict__, ns)
    return ns[name]


async def red(scenario, *a):
    try:
        await scenario(*a)
    except AssertionError:
        return True
    return False


async def red_because(needle, scenario, *a):
    """Red, and by the named check: its message holds `needle`."""
    try:
        await scenario(*a)
    except AssertionError as exc:
        return needle in str(exc)
    return False


def test_no_identity_judges_something_and_turns_red_on_a_name():
    """The check itself, on planted lines: a helper line holding the display
    name, the Steam id or the account id is red; no helper line at all is
    red; a clean helper line is green (the control). A base line naming the
    Steam id is not judged."""
    p = inv_pg.P(uuid.uuid4(), str(inv_pg.STEAM_BASE + 4242), _marked_name())
    clean = HELD_LINE % ("ovt", 9)
    base = "[LEASE] FFA lobby enroll refused for %s: lease_held_elsewhere" % p.sid
    no_identity("control", [base, clean], p)
    for v in (p.name, p.sid, str(p.id)):
        with pytest.raises(AssertionError, match="a line names the player"):
            no_identity("planted", [clean + " " + v], p)
        with pytest.raises(AssertionError, match="a line names the player"):
            no_identity("planted", ["[LEASE] held-seat wait read failed (answering the base text): " + v], p)
    with pytest.raises(AssertionError, match="no helper line was printed"):
        no_identity("empty", [base], p)


def test_mutants_each_red_with_control_green(monkeypatch):
    async def body(env):
        # M1: the minutes read from another player's lease. Another player
        # holds a game lease with a different time.
        other = await env.player()
        await game_lease(env, other, "team", uuid.uuid4(), shift=600)
        with env.rewriting(inv_pg.placeholder_rx("player_id"), r"player_id <> \1",
                           where="AS window_s") as hits:
            assert await red(sc_ovt_create_locked, env), "M1 not red"
        assert hits, "M1 never reached the helper read"
        await sc_ovt_create_locked(env)                          # control

        # M2: rounded down (485 s left must say 9).
        floor = _mutant_fn("_held_seat_minutes", "n = max(1, math.ceil(", "n = max(1, math.floor(")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_held_seat_minutes", floor)
            assert await red(sc_ovt_create_locked, env, 415, 9), "M2 not red"
        await sc_ovt_create_locked(env, 415, 9)                  # control

        # M3: the helper returning the old text.
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_held_seat_refusal", _base_twin)
            assert await red(sc_ovt_create_locked, env), "M3 not red"
        await sc_ovt_create_locked(env)                          # control

        # M4: one changed site left with its old text (the 1v2 lobby's own row).
        left = _mutant_fn(
            "_lobby_enroll_caller",
            'raise HTTPException(409, await _held_seat_refusal(\n'
            '            db, player.id, f"You\'re locked into another {cfg[\'label\']} game",'
            ' " — finish or leave it first"))',
            'raise HTTPException(\n'
            '            409, f"You\'re locked into another {cfg[\'label\']} game'
            ' — finish or leave it first")')
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_lobby_enroll_caller", left)
            assert await red(sc_ovt_create_locked, env), "M4 not red"
        await sc_ovt_create_locked(env)                          # control

        # M5: a write added to the refusal's path (rolled back with it, so
        # only the statement list sees it).
        with env.rewriting("SELECT mode,",
                           "WITH _w AS (UPDATE queue_leases SET renewed_at = renewed_at"
                           " WHERE false RETURNING 1) SELECT mode,",
                           where="AS window_s") as hits:
            assert await red(sc_ovt_create_locked, env), "M5 not red"
        assert hits, "M5 never reached the helper read"
        await sc_ovt_create_locked(env)                          # control

        # M6: the kind test removed (a seat lease would name minutes).
        nokind = _mutant_fn(
            "_held_seat_refusal",
            'game = (row is not None and row["mode"] in ("team", "ovt", "ffa")\n'
            '                and round(float(row["window_s"])) > LEASE_TTL_POLLING)',
            'game = row is not None')
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_held_seat_refusal", nokind)
            assert await red(sc_seat_lease_answers_base, env), "M6 not red"
        await sc_seat_lease_answers_base(env)                    # control

        # M7: the fallback removed (a failed read would end the request
        # without its 409).
        nofall = _mutant_fn("_held_seat_refusal", "except Exception as ex:",
                            "except ZeroDivisionError as ex:")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_held_seat_refusal", nofall)
            assert await red(sc_read_fails_own_row, env), "M7 not red"
        await sc_read_fails_own_row(env)                         # control

        # M8: the counted line removed (the minutes still named, no line).
        noline = _mutant_fn("_held_seat_refusal",
                            "print(f\"[HELD-SEAT] wait mode={row['mode']} minutes={n}\")",
                            "pass")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_held_seat_refusal", noline)
            assert await red(sc_game_lease_names_minutes, env, "ovt", "team"), "M8 not red"
        await sc_game_lease_names_minutes(env, "ovt", "team")    # control

        # M9: the counted line names the player (its account id); red by
        # the no-identity check itself, not by the exact-line one after it.
        named = _mutant_fn("_held_seat_refusal",
                           "minutes={n}\")",
                           "minutes={n} {player_id}\")")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_held_seat_refusal", named)
            assert await red_because("a line names the player", sc_game_lease_names_minutes,
                                     env, "ffa", "ovt"), "M9 not red by the check"
        await sc_game_lease_names_minutes(env, "ffa", "ovt")     # control
    inv_pg.case(monkeypatch, body, prefix="hsw_mut")
