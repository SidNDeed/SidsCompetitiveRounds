"""A held-seat refusal names its wait (bug reports 468 and 469; lane OVT-LEAVE-S1).

A 409 raised because the caller's OWN live lease holds a seat now names, for
a game lease, a number of minutes N and that the hold clears by itself
(main._held_seat_refusal, main._held_seat_text). What N is, and nothing
stronger:
  (1) N is the remaining time of the caller's lease as the refusing
      transaction read it, rounded up to whole minutes, never 0 and never
      above the lease's own window;
  (2) one event can lengthen the lease after that read with no new act of
      the player: an in-match ping his client sent from inside the room
      before he left, which commits after the read; the lease then lasts the
      in-game window from that ping;
  (3) the sentence names that case in the player's words when N is M - 2 or
      less (M: LEASE_TTL_INGAME in whole minutes).
When such a ping commits is not the server's to bound, and the sentence says
"about". Nothing else moves: the status, the detail's type (a plain string),
every lock, every write, the lease times.

  B1  each changed site, on PostgreSQL: a caller holding a live game lease
      gets 409 with a string detail naming the minutes (rounded up; edges:
      under one minute, whole minutes, the full window); and the case of (2),
      pinned as a known order of events (test_b1_a_ping_committed_after_the_read).
  B2  each changed site: the queue, lobby and lease rows are equal before and
      after the refusal, and its statements are the BASE's (a record made on
      a07b60b5's main.py by the same recorder, B2_BASE_*) plus the one read
      HELPER_SQL in its savepoint, which takes no lock and writes nothing;
      and a failure of that read still answers 409 with the base's text (one
      case per family).
  B3  a lapsed lease still lets the request through (the husk is cleared),
      with the base's statements: the helper is never reached.
  B4  the kept sites answer the base's text byte for byte (source pins, and a
      database case for each kind of lease the helper declines).
  B5  the censuses: every 409 of main.py raised because the caller's own lease
      or locked row holds a seat (by the helper call, by the cross-mode
      guard, and by its words) is in CENSUS, with its class, what ends it,
      changed or kept, and how a client at tag v1.41.0 shows it; every
      function of backend/api that can answer 409 is in STATUS_409 with its
      count; every writer of queue_leases and every caller of the lease
      functions is in LEASE_WRITERS, and every function that reaches one is
      in LEASE_REACH.
  The kind test (which lease gets minutes) is pinned by leases the code's own
  acquire and renew functions build with the code's own constants.
  MUTANTS (test_mutants_* and the source tests' planted forms): each is red in
  a named case whose control is green.

CF_TEST_PG_DSN names the lane database (inv_pg / cf_pg); the source-only
cases run without it. Steam ids are inv_pg's fixture values.
"""

import ast
import builtins
import collections
import contextlib
import inspect
import json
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

API_DIR = os.path.join(HERE, "..", "api")
MAIN_PY = os.path.join(API_DIR, "main.py")
CROSS = "You're in a live match in another mode"
CROSS_TAIL = " - finish it first"
OLD_CROSS = CROSS + CROSS_TAIL
LOCKED_2V2 = "You're locked into a 2v2 match"
LOCKED_2V2_OLD = LOCKED_2V2 + " - finish or leave it first"
ELSEWHERE = "You're already in another match"
ELSEWHERE_OLD = ELSEWHERE + " — finish or leave it first"
LOCKED_FFA = "You're locked into another FFA game"
LOCKED_FFA_OLD = LOCKED_FFA + " — finish or leave it first"
# M: the in-game window in whole minutes, from the code's constant.
M_INGAME = -(-main.LEASE_TTL_INGAME // 60)


def locked(label):
    return "You're locked into another %s game" % label


def locked_old(label):
    return locked(label) + " — finish or leave it first"


def waits(first, n):
    """The expected detail for N minutes (the literals it must equal are
    pinned in test_the_sentence_names_the_in_game_window_from_its_constant)."""
    words = first + ". If you already left it, this clears by itself in about %d min" % n
    if n <= M_INGAME - 2:
        words += " (about %d if a round had just started when you left)" % M_INGAME
    return words + "."


# ── the arithmetic and the words (no database) ───────────────────────────

def test_minutes_round_up_never_zero_never_above_the_window():
    """The arithmetic of N as read. The window cap is judged here alone: no
    writer produces a lease with more time left than its window (renewed_at
    is never after the read), so no database state reaches it beyond the
    microseconds case below."""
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


def test_the_sentence_names_the_in_game_window_from_its_constant(monkeypatch):
    """The exact words, and M read from LEASE_TTL_INGAME at the call: with
    the constant moved, the number moves with it (a typed M stays put)."""
    t = main._held_seat_text
    assert main.LEASE_TTL_INGAME == 15 * 60 and M_INGAME == 15
    assert t(CROSS, 13) == (
        "You're in a live match in another mode. If you already left it, this clears by"
        " itself in about 13 min (about 15 if a round had just started when you left).")
    assert t(CROSS, 14) == (
        "You're in a live match in another mode. If you already left it, this clears by"
        " itself in about 14 min.")
    assert t(LOCKED_FFA, 15) == (
        "You're locked into another FFA game. If you already left it, this clears by"
        " itself in about 15 min.")
    assert t(locked("1v2"), 1) == (
        "You're locked into another 1v2 game. If you already left it, this clears by"
        " itself in about 1 min (about 15 if a round had just started when you left).")
    for n in range(1, 16):
        assert t(CROSS, n) == waits(CROSS, n), n
    monkeypatch.setattr(main, "LEASE_TTL_INGAME", 20 * 60)
    assert t("X", 18) == ("X. If you already left it, this clears by itself in about 18 min"
                          " (about 20 if a round had just started when you left).")
    assert t("X", 19) == "X. If you already left it, this clears by itself in about 19 min."
    monkeypatch.setattr(main, "LEASE_TTL_INGAME", 10 * 60)
    assert t("X", 8).endswith(" (about 10 if a round had just started when you left).")
    assert t("X", 9) == "X. If you already left it, this clears by itself in about 9 min."


# ── the census of held-seat refusals (source only) ───────────────────────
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
# Two callers of the same lobby join routes show a fixed toast, not the
# detail: a RECOVERY enrolment (the client re-sending the join of the lobby it
# believes it holds, tag ApiClient.cs 21637 and 20276) refused by a held seat
# shows "Your {0} lobby closed." (team and 1v2, tag 21768-21773) or "Your FFA
# lobby closed." (tag 20209-20216). The old and the new text are handled alike
# there, so that player does not read the new sentence.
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
    cross-mode guard (each must build its refusal with the helper). A 409
    whose words this pattern cannot know is caught by STATUS_409 below."""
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


# ── the helper's read: a literal, no lock, no write (source only) ────────

# The helper's statement as reviewed. It is compared with main's constant,
# never taken from it, so a changed statement cannot become its own
# expectation.
HELPER_SQL = (
    "SELECT mode,"
    "       EXTRACT(EPOCH FROM (expires_at - clock_timestamp())) AS left_s,"
    "       EXTRACT(EPOCH FROM (expires_at - renewed_at)) AS window_s"
    "  FROM queue_leases"
    " WHERE player_id = :pid AND expires_at > clock_timestamp()")
NO_LOCK_NO_WRITE = (
    ("row lock FOR UPDATE", r"\bFOR\s+UPDATE\b"),
    ("row lock FOR NO KEY UPDATE", r"\bFOR\s+NO\s+KEY\s+UPDATE\b"),
    ("row lock FOR SHARE", r"\bFOR\s+SHARE\b"),
    ("row lock FOR KEY SHARE", r"\bFOR\s+KEY\s+SHARE\b"),
    ("NOWAIT", r"\bNOWAIT\b"),
    ("SKIP LOCKED", r"\bSKIP\s+LOCKED\b"),
    ("LOCK TABLE", r"\bLOCK\b"),
    ("advisory lock", r"\bpg_\w*advisory"),
    ("a write", r"\b(?:INSERT|UPDATE|DELETE|MERGE|TRUNCATE|COPY|INTO)\b"),
)


def lock_or_write(sql):
    """The names of the lock and write forms `sql` holds (none for a plain read)."""
    return [name for name, rx in NO_LOCK_NO_WRITE if re.search(rx, sql, re.I)]


def test_b4_helper_read_takes_no_lock_and_writes_nothing():
    assert main._HELD_SEAT_LEASE_SQL == HELPER_SQL
    assert lock_or_write(HELPER_SQL) == []
    sql = " ".join(HELPER_SQL.split()).upper()
    assert sql.startswith("SELECT ")
    assert "EXPIRES_AT > CLOCK_TIMESTAMP()" in sql
    assert "PLAYER_ID = :PID" in sql


def test_b4_the_no_lock_check_refuses_every_lock_form():
    """Planted forms, each red by its own name; the reviewed statement is the
    control (green above)."""
    for strength in ("UPDATE", "NO KEY UPDATE", "SHARE", "KEY SHARE"):
        for tail in ("", " OF queue_leases", " NOWAIT", " SKIP LOCKED",
                     " OF queue_leases NOWAIT", " OF queue_leases SKIP LOCKED"):
            planted = HELPER_SQL + " FOR " + strength + tail
            got = lock_or_write(planted)
            assert "row lock FOR " + strength in got, (planted, got)
            assert planted != HELPER_SQL
    assert "LOCK TABLE" in lock_or_write("LOCK TABLE queue_leases IN SHARE MODE; " + HELPER_SQL)
    assert "LOCK TABLE" in lock_or_write("LOCK queue_leases; " + HELPER_SQL)
    for fn in ("pg_advisory_xact_lock(1)", "pg_try_advisory_xact_lock(1)",
               "pg_advisory_lock_shared(1)", "pg_advisory_lock(1)"):
        planted = HELPER_SQL.replace("SELECT mode,", "SELECT %s, mode," % fn)
        assert "advisory lock" in lock_or_write(planted), planted
    assert "a write" in lock_or_write(
        "WITH _w AS (UPDATE queue_leases SET renewed_at = renewed_at RETURNING 1) " + HELPER_SQL)


# ── every 409 the api can answer, counted (source only) ──────────────────
#
# A pattern cannot know a future refusal's words, so this census counts. For
# every function of every module of backend/api: the calls whose status (the
# first argument, or status_code=) is 409, spelled as the literal, a module
# constant bound to 409, or a status.HTTP_409_* name. That covers a raised
# HTTPException, a JSONResponse, and the api's own 409 refusals
# (EvidenceRefused, _QapplyRefused, _aer_fail). A status computed at run time
# is not seen.

def api_sources():
    out = {}
    for root, dirs, files in os.walk(API_DIR):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for f in sorted(files):
            if f.endswith(".py"):
                path = os.path.join(root, f)
                with open(path, encoding="utf-8") as fh:
                    out[os.path.relpath(path, API_DIR).replace(os.sep, "/")] = fh.read()
    return out


def own_nodes(tree):
    """(qualified name, node) for every node, each attributed to the
    innermost function or class that holds it ("" at module level)."""
    out = []

    def walk(node, qual):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                walk(ch, qual + (ch.name,))
                continue
            out.append((qual, ch))
            walk(ch, qual)
    walk(tree, ())
    return out


def answers_409(sources):
    got = collections.Counter()
    for rel, src in sources.items():
        tree = ast.parse(src)
        consts = set()
        for n in tree.body:
            targets = n.targets if isinstance(n, ast.Assign) else (
                [n.target] if isinstance(n, ast.AnnAssign) and n.value is not None else [])
            value = getattr(n, "value", None)
            if isinstance(value, ast.Constant) and type(value.value) is int and value.value == 409:
                consts |= {t.id for t in targets if isinstance(t, ast.Name)}

        def is409(v):
            return ((isinstance(v, ast.Constant) and type(v.value) is int and v.value == 409)
                    or (isinstance(v, ast.Name) and v.id in consts)
                    or (isinstance(v, ast.Attribute) and v.attr.startswith("HTTP_409")))
        for qual, n in own_nodes(tree):
            if not isinstance(n, ast.Call):
                continue
            status = n.args[0] if n.args else None
            for kw in n.keywords:
                if kw.arg == "status_code":
                    status = kw.value
            if status is not None and is409(status):
                got["%s:%s" % (rel, ".".join(qual) or "<module>")] += 1
    return got


STATUS_409_HELP = (
    "A function's 409 answers moved. Decide each refusal's class: one raised because the "
    "caller's own lease or locked row holds a seat goes into CENSUS (changed, through "
    "_held_seat_refusal, or kept with its reason); any other refusal moves this map's number.")


def _409_problems(got):
    want = collections.Counter(STATUS_409)
    return sorted((k, want.get(k, 0), got.get(k, 0)) for k in set(want) | set(got)
                  if want.get(k, 0) != got.get(k, 0))


def test_b5_every_409_of_the_api_is_counted():
    problems = _409_problems(answers_409(api_sources()))
    assert not problems, (STATUS_409_HELP, problems)


def test_b5_the_409_count_turns_red_on_a_new_refusal():
    """The round's planted refusal in a new function, and each spelling."""
    base = api_sources()
    assert _409_problems(answers_409(base)) == []
    plants = (
        "async def _planted_refusal(db):\n    raise HTTPException(409, \"Leave this game first\")\n",
        "async def _planted_refusal(db):\n    raise HTTPException(status_code=409, detail=\"x\")\n",
        "_PLANTED_CONFLICT = 409\n\n\nasync def _planted_refusal(db):\n"
        "    raise HTTPException(_PLANTED_CONFLICT, \"x\")\n",
        "async def _planted_refusal(db):\n    raise HTTPException(status.HTTP_409_CONFLICT, \"x\")\n",
        "async def _planted_refusal(db):\n    return JSONResponse(status_code=409, content={})\n",
    )
    for plant in plants:
        planted = dict(base)
        planted["main.py"] = base["main.py"] + "\n\n" + plant
        got = _409_problems(answers_409(planted))
        assert got == [("main.py:_planted_refusal", 0, 1)], (plant, got)
    # A second refusal in an existing function moves its count.
    planted = dict(base)
    planted["main.py"] = base["main.py"].replace(
        "async def _held_seat_refusal(db: AsyncSession, player_id, first: str, tail: str) -> str:\n",
        "async def _held_seat_refusal(db: AsyncSession, player_id, first: str, tail: str) -> str:\n"
        "    if first is None:\n        raise HTTPException(409, \"x\")\n", 1)
    assert planted["main.py"] != base["main.py"]
    assert _409_problems(answers_409(planted)) == [("main.py:_held_seat_refusal", 0, 1)]


# The map as the tree counts it (generated by the census functions above at the
# lane's tip; a change of it is a decision, see STATUS_409_HELP).
STATUS_409 = {
    'admin_evidence.py:_aer_serve': 1,
    'auto_logs.py:run_auto_log_prune': 1,
    'card_evidence.py:store_record': 1,
    'combat_evidence.py:store_record': 1,
    'identity_clock_evidence.py:ice_store_record': 1,
    'main.py:_InviteJoinHook.recheck': 1,
    'main.py:_acquire_tournament_report_action_gate': 1,
    'main.py:_admin_cosmetic_review_impl': 2,
    'main.py:_apply_mute_for_row': 4,
    'main.py:_asm_release_work': 1,
    'main.py:_assert_tournament_report_match_open': 1,
    'main.py:_ban_gate_any_or_raise': 2,
    'main.py:_ban_gate_or_raise': 1,
    'main.py:_ban_set_length_core': 1,
    'main.py:_check_ban_or_raise': 1,
    'main.py:_check_steam_session': 1,
    'main.py:_ffa_lobby_create_core': 1,
    'main.py:_ffa_lobby_enroll_caller': 6,
    'main.py:_ffa_lobby_join_core': 2,
    'main.py:_invite_accept_repeat': 1,
    'main.py:_invite_invitee_or_raise': 1,
    'main.py:_invite_lobby_gates': 5,
    'main.py:_invite_prior': 1,
    'main.py:_invite_refuse_ended': 2,
    'main.py:_lobby_create_core': 2,
    'main.py:_lobby_enroll_caller': 6,
    'main.py:_lobby_join_core': 4,
    'main.py:_lobby_kick_impl': 3,
    'main.py:_lobby_leave_impl': 1,
    'main.py:_lobby_prefs_impl': 2,
    'main.py:_lobby_settings_impl': 6,
    'main.py:_lobby_start_common': 6,
    'main.py:_lock_room_bracket_match': 1,
    'main.py:_mail_prior_send': 2,
    'main.py:_pc_claim_daily': 1,
    'main.py:_pc_clear_portrait_unit': 1,
    'main.py:_pc_open_for': 3,
    'main.py:_pc_open_for._reject': 1,
    'main.py:_qapply_claim': 1,
    'main.py:_qapply_credit': 15,
    'main.py:_qapply_finish': 1,
    'main.py:_qapply_gate': 1,
    'main.py:_qapply_held': 3,
    'main.py:_refuse_record_ended_by_ban': 1,
    'main.py:_rules_admit': 1,
    'main.py:_sev_refusal': 1,
    'main.py:acknowledge_recent_flag': 1,
    'main.py:admin_accept_quarantine': 1,
    'main.py:admin_discard_quarantine': 1,
    'main.py:admin_operator_key_issue': 2,
    'main.py:admin_pc_portrait_clear': 1,
    'main.py:admin_pc_snapshot': 1,
    'main.py:admin_read_gate_mode': 1,
    'main.py:admin_resolve_flag_restoration': 1,
    'main.py:admin_review_flag': 2,
    'main.py:admin_set_item_artist': 1,
    'main.py:artist_catalog_cosmetic_placement': 1,
    'main.py:artist_cosmetic_placement': 2,
    'main.py:artist_gift': 3,
    'main.py:artist_set_stock': 2,
    'main.py:artist_submit_cosmetic_finalize': 2,
    'main.py:artist_submit_cosmetic_frame': 1,
    'main.py:ffa_lobby_kick': 3,
    'main.py:ffa_lobby_settings': 2,
    'main.py:ffa_lobby_start': 5,
    'main.py:ffa_queue_join': 3,
    'main.py:i18n_review': 4,
    'main.py:internal_modlog': 1,
    'main.py:internal_pc_lease': 2,
    'main.py:music_rate': 4,
    'main.py:ovt_lobby_start': 2,
    'main.py:ovt_queue_join': 2,
    'main.py:ovt_series_continuation': 6,
    'main.py:pc_discard_batch': 2,
    'main.py:pc_motion_upload': 3,
    'main.py:pc_portrait_upload': 2,
    'main.py:pc_set_setting': 1,
    'main.py:place_bet': 11,
    'main.py:place_ffa_bet': 10,
    'main.py:place_lobby_bet': 5,
    'main.py:place_team_bet': 9,
    'main.py:purchase_item': 7,
    'main.py:queue_decline': 2,
    'main.py:queue_join': 2,
    'main.py:queue_ready': 1,
    'main.py:spectate_grant': 4,
    'main.py:spectate_participant_attest': 6,
    'main.py:submit_card_evidence': 1,
    'main.py:submit_combat_evidence': 1,
    'main.py:submit_compat_outcome': 1,
    'main.py:submit_ffa_match': 5,
    'main.py:submit_identity_clock_evidence': 1,
    'main.py:submit_macro_evidence': 2,
    'main.py:submit_match': 2,
    'main.py:submit_seat_evidence': 1,
    'main.py:team_lobby_start': 2,
    'main.py:team_queue_join': 3,
    'main.py:team_series_continuation': 7,
    'main.py:update_ffa_live_points': 2,
    'main.py:update_live_points': 2,
    'main.py:update_team_live_points': 1,
    'seat_evidence.py:store_record': 1,
    'tournaments.py:force_vote': 1,
    'tournaments.py:forfeit_match': 4,
    'tournaments.py:signup': 1,
    'tournaments.py:unsignup': 2,
}


# ── who takes or renews a lease: the census (source only) ────────────────
#
# Every statement of backend/api that writes queue_leases (the two that set
# expires_at: _lease_acquire's upsert and _lease_renew's update), every
# reference to the lease functions, and every function that reaches a writer
# through any chain of references (LEASE_REACH). Row: (count, the route or
# job that reaches it, WHO causes it, FROM WHERE a client up to v1.41.0
# sends it, its window, its class). The helper's comment in main.py is
# written from these classes.
LEASE_NAMES = ("_lease_acquire", "_lease_renew", "_lease_acquire_many", "_ranked_ingame_lease_renew")
LEASE_WRITE_RX = re.compile(r"\b(?:UPDATE|INSERT\s+INTO|MERGE\s+INTO|COPY)\s+queue_leases\b", re.I)
WRITES = "a statement that writes queue_leases"
C_WRITER = "the writer"
C_PING = "renewed from inside a room by the in-match ping"
C_OWN = "taken again at the menu by the holder's own act to return"
C_OTHER = "taken again by another member's request"
C_LOCK = "taken at a lock that starts a game, through the admission gate"
C_SEAT = "a seat lease (LEASE_TTL_POLLING), never a game lease"
C_RANKED = "a ranked lease"
MENU_SEATED = "the menu, seated in an open lobby"
LEASE_WRITERS = {
    ("main.py", "_lease_acquire", WRITES): (
        1, "every caller of _lease_acquire below", "its caller", "its caller's", "its caller's ttl",
        C_WRITER),
    ("main.py", "_lease_renew", WRITES): (
        1, "every caller of _lease_renew below", "its caller", "its caller's", "its caller's ttl",
        C_WRITER),
    ("main.py", "_lease_acquire_many", "_lease_acquire"): (
        1, "its callers below", "its caller", "its caller's", "its caller's ttl", C_WRITER),
    ("main.py", "_ranked_ingame_lease_renew", "_lease_renew"): (
        1, "submit_match, update_live_points", "either player's signed report",
        "inside a ranked room", "LEASE_TTL_INGAME", C_RANKED),
    ("main.py", "presence_ping", "_lease_renew"): (
        1, "GET /api/v1/presence/ping carrying in_match",
        "the holder's own request, for the seat its signed session names",
        "inside a competitive room during a battle", "LEASE_TTL_INGAME", C_PING),
    ("main.py", "team_queue_poll", "_lease_renew"): (
        1, "GET /api/v1/team/queue/poll", "the holder's own poll", MENU_SEATED,
        "LEASE_TTL_POLLING", C_SEAT),
    ("main.py", "ovt_queue_poll", "_lease_renew"): (
        1, "GET /api/v1/ovt/queue/poll", "the holder's own poll", MENU_SEATED,
        "LEASE_TTL_POLLING", C_SEAT),
    ("main.py", "_lobby_state_impl", "_lease_renew"): (
        1, "GET /api/v1/team/lobby/state, GET /api/v1/ovt/lobby/state", "the holder's own poll",
        MENU_SEATED, "LEASE_TTL_POLLING", C_SEAT),
    ("main.py", "_ffa_queue_poll_inner", "_lease_renew"): (
        1, "GET /api/v1/ffa/queue/poll", "the holder's own poll", MENU_SEATED,
        "LEASE_TTL_POLLING", C_SEAT),
    ("main.py", "_lobby_enroll_caller", "_lease_acquire"): (
        1, "team and 1v2 lobby create and join, invite send and accept", "the holder's own request",
        "the menu", "LEASE_TTL_POLLING", C_SEAT),
    ("main.py", "_ffa_lobby_enroll_caller", "_lease_acquire"): (
        1, "FFA lobby create and join, invite send and accept", "the holder's own request",
        "the menu", "LEASE_TTL_POLLING", C_SEAT),
    ("main.py", "_rdm_claim", "_lease_acquire"): (
        1, "POST /api/v1/ffa/lobby/{lobby_id}/readmit, step claim",
        "the holder's own Yes: again at each Yes, also after a claim whose answer was lost",
        "the menu (the readmission offer)", "LEASE_TTL_ASSEMBLY", C_OWN),
    ("match_hold.py", "match_hold_claim", "_lease_acquire"): (
        1, "POST /hold/{hold_id}/claim (the match hold router)", "the holder's own Rejoin",
        "the menu", "LEASE_TTL_ASSEMBLY", C_OWN),
    ("main.py", "_team_relock_existing_series", "_lease_acquire_many"): (
        1, "GET /api/v1/team/queue/poll through _team_resolve_live_family",
        "the holder's own act (the same four queue again for 2v2), carried out by any of the "
        "four's poll", "the menu, in the 2v2 queue", "LEASE_TTL_ASSEMBLY", C_OWN),
    ("main.py", "team_queue_poll", "_lease_acquire_many"): (
        2, "GET /api/v1/team/queue/poll",
        "any of the four's poll: the room issue after all four have readied; the lock of a new four",
        "the menu, in the 2v2 queue", "LEASE_TTL_INGAME (room issue), LEASE_TTL_ASSEMBLY (lock)",
        C_OTHER + "; " + C_LOCK),
    ("main.py", "team_series_continuation", "_lease_acquire_many"): (
        1, "POST /api/v1/team/series/continuation", "another member's request (the reporter's)",
        "inside the room: every fighter is in it (tag GameStateWatcher.cs 6961-6963)",
        "LEASE_TTL_INGAME", C_OTHER),
    ("main.py", "ovt_series_continuation", "_lease_acquire_many"): (
        1, "POST /api/v1/ovt/series/continuation", "another member's request (the reporter's)",
        "inside the room: every fighter is in it (tag GameStateWatcher.cs 6961-6963)",
        "LEASE_TTL_INGAME", C_OTHER),
    ("main.py", "_ffa_lock_roster", "_lease_acquire_many"): (
        1, "POST /api/v1/ffa/lobby/start; an FFA reform (_asm_reform, from the assembly's verdict)",
        "the host's start; for a reform, another member's assembly request, carrying only the seats "
        "the assembly counts READY or SPAWNING", "the menu (start); inside the assembly (reform)",
        "LEASE_TTL_ASSEMBLY", C_LOCK + "; " + C_OTHER),
    ("main.py", "ovt_queue_poll", "_lease_acquire_many"): (
        1, "GET /api/v1/ovt/queue/poll", "any queued member's poll", "the menu, in the 1v2 queue",
        "LEASE_TTL_ASSEMBLY", C_LOCK),
    ("main.py", "_ffa_queue_poll_inner", "_lease_acquire_many"): (
        1, "GET /api/v1/ffa/queue/poll", "any queued member's poll", "the menu, in the FFA queue",
        "LEASE_TTL_ASSEMBLY", C_LOCK),
    ("main.py", "team_lobby_start", "_lease_acquire_many"): (
        1, "POST /api/v1/team/lobby/start", "the host's request", "the menu, a hosted lobby",
        "LEASE_TTL_ASSEMBLY", C_LOCK),
    ("main.py", "ovt_lobby_start", "_lease_acquire_many"): (
        1, "POST /api/v1/ovt/lobby/start", "the host's request", "the menu, a hosted lobby",
        "LEASE_TTL_ASSEMBLY", C_LOCK),
    ("main.py", "queue_poll", "_lease_acquire_many"): (
        2, "GET /api/v1/queue/poll", "either ranked player's poll", "the menu, in the ranked queue",
        "LEASE_TTL_POLLING, LEASE_TTL_INGAME", C_RANKED),
    ("main.py", "queue_ready", "_lease_acquire_many"): (
        2, "POST /api/v1/queue/ready", "either ranked player's ready", "the menu, in the ranked queue",
        "LEASE_TTL_POLLING, LEASE_TTL_INGAME", C_RANKED),
    ("main.py", "submit_match", "_ranked_ingame_lease_renew"): (
        1, "POST /api/v1/matches", "either player's signed report", "inside a ranked room",
        "LEASE_TTL_INGAME", C_RANKED),
    ("main.py", "update_live_points", "_ranked_ingame_lease_renew"): (
        1, "POST /api/v1/series/{series_id}/live-points", "either player's signed report",
        "inside a ranked room", "LEASE_TTL_INGAME", C_RANKED),
}
LEASE_REACH = frozenset({
    '_asm_apply_decision', '_asm_assembly_work', '_asm_connect_work', '_asm_leave_after',
    '_asm_leave_plan', '_asm_poll_step', '_asm_readmit_work', '_asm_reform',
    '_asm_reform_formation', '_ffa_assembly_verdict', '_ffa_lobby_create_core',
    '_ffa_lobby_enroll_caller', '_ffa_lobby_join_core', '_ffa_lock_roster', '_ffa_queue_poll_inner',
    '_invite_challenge_core', '_invite_join_core', '_lease_acquire', '_lease_acquire_many',
    '_lease_renew', '_lobby_create_core', '_lobby_create_impl', '_lobby_enroll_caller',
    '_lobby_join_core', '_lobby_join_impl', '_lobby_state_impl', '_ranked_ingame_lease_renew',
    '_rdm_claim', '_team_relock_existing_series', '_team_resolve_live_family', 'ffa_lobby_assembly',
    'ffa_lobby_connect', 'ffa_lobby_create', 'ffa_lobby_join', 'ffa_lobby_readmit',
    'ffa_lobby_start', 'ffa_queue_leave', 'ffa_queue_poll', 'invite_accept', 'invite_send',
    'match_hold_claim', 'ovt_lobby_create', 'ovt_lobby_join', 'ovt_lobby_start', 'ovt_lobby_state',
    'ovt_queue_poll', 'ovt_series_continuation', 'presence_ping', 'queue_poll', 'queue_ready',
    'submit_match', 'team_lobby_create', 'team_lobby_join', 'team_lobby_start', 'team_lobby_state',
    'team_queue_poll', 'team_series_continuation', 'update_live_points',
})


def lease_census(sources):
    """(rows, reach): rows counts (module, function, what) over the writers
    and the references to LEASE_NAMES; reach is every function name from
    which a writer is reached through references (a call, or a function
    handed on as a value)."""
    rows = collections.Counter()
    refs = collections.defaultdict(set)
    writers = set()
    for rel, src in sources.items():
        for qual, n in own_nodes(ast.parse(src)):
            fn = qual[-1] if qual else ""
            name = (n.id if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) else
                    n.attr if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) else None)
            if name is not None:
                refs[fn].add(name)
                if name in LEASE_NAMES:
                    rows[(rel, ".".join(qual) or "<module>", name)] += 1
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and LEASE_WRITE_RX.search(n.value):
                rows[(rel, ".".join(qual) or "<module>", WRITES)] += 1
                writers.add(fn)
    reach = set(writers) - {""}
    while True:
        more = {f for f, r in refs.items() if f and f not in reach and r & reach}
        if not more:
            return rows, reach
        reach |= more


def _lease_problems(sources):
    rows, reach = lease_census(sources)
    want = collections.Counter({k: v[0] for k, v in LEASE_WRITERS.items()})
    problems = []
    if rows != want:
        problems.append(("rows", sorted((rows - want).items()), sorted((want - rows).items())))
    if reach != LEASE_REACH:
        problems.append(("reach", sorted(reach - LEASE_REACH), sorted(LEASE_REACH - reach)))
    return problems


LEASE_HELP = (
    "A lease is taken or renewed at a place the census does not hold. Add its row to "
    "LEASE_WRITERS (who causes it, from where, its window, its class) and its functions to "
    "LEASE_REACH, and write the helper's comment in main.py again from the classes.")


def test_b5_every_lease_writer_and_caller_is_in_the_census():
    assert _lease_problems(api_sources()) == [], LEASE_HELP
    classes = {C_WRITER, C_PING, C_OWN, C_OTHER, C_LOCK, C_SEAT, C_RANKED}
    for key, row in LEASE_WRITERS.items():
        assert len(row) == 6 and set(row[5].split("; ")) <= classes, key


def test_b5_the_lease_census_turns_red_on_a_new_taker():
    base = api_sources()
    plants = (
        # A new call of _lease_acquire in a new function (the order's mutant).
        "async def _planted_take(db, pid):\n"
        "    await _lease_acquire(db, pid, 'ovt', None, LEASE_TTL_INGAME)\n",
        # A new writer statement.
        "async def _planted_take(db, pid):\n"
        "    await db.execute(text(\"UPDATE queue_leases SET expires_at = NOW() WHERE player_id = :p\"),"
        " {'p': pid})\n",
        # A function handed on as a value.
        "async def _planted_take(db, pid):\n    return _lease_renew\n",
    )
    for plant in plants:
        planted = dict(base)
        planted["main.py"] = base["main.py"] + "\n\n" + plant
        got = _lease_problems(planted)
        assert got and any("_planted_take" in repr(p) for p in got), (plant, got)
    # A new caller of a function that reaches a writer.
    planted = dict(base)
    planted["match_hold.py"] = base["match_hold.py"] + (
        "\n\nasync def _planted_take(db, pid):\n    return await _lobby_enroll_caller(db, 'ovt', pid, None, None)\n")
    assert _lease_problems(planted) == [("reach", ["_planted_take"], [])]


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
    return _norm(HELPER_SQL)


async def _base_twin(db, player_id, first, tail):
    """The base's text and no read (also MUTANT 3)."""
    return first + tail


async def recorded(env, call):
    # Runs compared statement for statement must start from the same process
    # state: the service-account id cache refreshes on a clock
    # (_assert_no_service_subject's guard), so it is emptied before each run
    # and every run makes the same refresh read.
    main._service_player_uuid_cache = None
    rec = Stmts(env.engine)
    try:
        ans = await env.call(call)
    finally:
        rec.close()
    return ans, rec.rows


async def refusal(env, name, call, base_text, expect):
    """B1 + B2 for one site. A first run under the base twin answers
    `base_text` (and warms the process as the base's record run was warmed);
    the code then answers `expect`; rows equal before and after both; the
    code's statements are the BASE's record for this site (B2_BASE_*, made
    from a07b60b5) plus exactly the one helper read, in its own savepoint
    (SAVEPOINT, the read, RELEASE SAVEPOINT)."""
    before = await env.snapshot()
    if _B2_RECORD is not None:
        return await _record_base(env, name, call, base_text, before)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(main, "_held_seat_refusal", _base_twin)
        base_ans, _ = await recorded(env, call)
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
    base = b2_base_rows(name)
    if rest != base:
        k = next((j for j, (a, b) in enumerate(zip(rest, base)) if a != b), min(len(rest), len(base)))
        raise AssertionError((B2_MISMATCH, name, "first difference at", k,
                              "code:", rest[k:k + 2], "base record:", base[k:k + 2],
                              "lengths", len(rest), len(base)))


B2_MISMATCH = "B2: the refusal's statements are not the base's record plus the one read"
_B2_RECORD = None      # a dict only while test_b2_record_the_base runs on the base's main.py


async def _record_base(env, name, call, base_text, before):
    """The record of one site on the base's main.py: two runs of the base's
    code (the first warms the process as the twin run warms it at the tip),
    the second's statements kept."""
    a1, r1 = await recorded(env, call)
    a2, r2 = await recorded(env, call)
    assert a1.status == a2.status == 409 and a1.body == a2.body == base_text, (name, a1, a2)
    assert await env.snapshot() == before, (name, "the base moved rows")
    _B2_RECORD.setdefault(name, []).append((r1, r2))


B2_BASE_COMMIT = "a07b60b595b4c3b1fabe66a90731fd2139ebaa86"
# The record run: commit B (never on a branch) = this lane's tree with backend/api/main.py from
# B2_BASE_COMMIT, so backend/api is the base's; test_b2_record_the_base ran there on a seat and
# printed these (normalised by _norm, as recorded() records).
B2_BASE_STMTS = (
    "SELECT pg_advisory_xact_lock(hashtext(?))",
    "SELECT reason FROM player_bans WHERE steam_id = ? AND (player_bans.unbanned_at IS NULL AND (player_bans.expires_at IS NULL OR player_bans.expires_at > NOW())) ORDER BY banned_at DESC LIMIT 1",
    "SELECT players.id, players.steam_id, players.display_name, players.ranked_enabled, players.total_xp, players.ranked_dc_count, players.discord_id, players.discord_username, players.discord_display_name, players.show_discord, players.pref_same_cards, players.allow_spectators, players.deleted_at, players.gold_earned, players.team_gold_earned, players.team_xp_earned, players.gold_spent, players.hide_gold, players.pc_opted_out_at, players.pc_collection_public, players.pc_announce, players.pc_settings_revision, players.pc_shards, players.appear_offline, players.mail_from, players.mail_discord_relay, players.bullets_fired, players.bullets_hit, players.blocks_activated, players.blocks_successful, players.keys_pressed_total, players.active_seconds_total, players.consecutive_sweeps, players.casual_win_streak, players.record_max_single_hit, players.record_max_health, players.record_bounce_kill, players.casual_dc_count, players.active_title_id, players.active_trail_id, players.active_color_id, players.active_player_color_id, players.active_cursor_color_id, players.active_player_effect_id, players.active_color_ids, players.nametag_style_ids, players.first_seen, players.last_seen, players.mod_seen_at, players.mod_version, players.steam_auth_seen_at \nFROM players \nWHERE players.steam_id = ?::VARCHAR",
    "UPDATE players SET last_seen=?::TIMESTAMP WITH TIME ZONE WHERE players.id = ?::UUID",
    "SAVEPOINT sa_savepoint_N",
    "SELECT id FROM shop_items WHERE sku = ? LIMIT 1",
    "RELEASE SAVEPOINT sa_savepoint_N",
    "\n        SELECT m.id\n        FROM tournament_matches m\n        JOIN tournaments t ON t.id = m.tournament_id\n        JOIN tournament_signups s\n          ON (s.id = m.p1_signup_id OR s.id = m.p2_signup_id)\n        WHERE t.status = 'running' AND t.kind = 'sync'\n          AND m.status IN ('scheduled', 'ready')\n          AND s.player_id = ?\n        LIMIT 1",
    "UPDATE players SET ranked_enabled=?::BOOLEAN WHERE players.id = ?::UUID",
    "SELECT mode FROM queue_leases WHERE player_id = ? AND expires_at > clock_timestamp()",
    "SELECT status, series_id FROM team_queue WHERE player_id = ? FOR UPDATE",
    "SELECT status, series_id FROM ffa_queue WHERE player_id = ?",
    "SELECT EXISTS (SELECT 1 FROM match_seat_holds _h WHERE _h.player_id = CAST(? AS uuid) AND _h.closed_at IS NULL   AND _h.held_until > clock_timestamp())",
    "\n        INSERT INTO ovt_lobbies (id, status, player_count, member_ids,\n                                      host_player_id, created_at, password_hash)\n        VALUES (?, 'open', 0, '{}', ?, NOW(), ?)\n    ",
    "SELECT status, series_id FROM ovt_queue WHERE player_id = ? FOR UPDATE",
    "SELECT id, status, password_hash, kicked_steam_ids, friendly_fire, same_cards  FROM team_lobbies WHERE id = ? FOR UPDATE",
    "\n        DELETE FROM team_queue\n         WHERE series_id = ? AND status = 'lobby'\n           AND NOT (last_polled > clock_timestamp() - INTERVAL '75 seconds')\n        RETURNING player_id\n    ",
    "\n        SELECT player_id, steam_id, display_name, rating, rating_deviation,\n               completed_series, fallback_rating, region, joined_at,\n               mod_version, seen_settings_version,\n               preferred_team\n          FROM team_queue\n         WHERE series_id = ? AND status = 'lobby'\n           AND last_polled > clock_timestamp() - INTERVAL '75 seconds'\n         ORDER BY joined_at, player_id::text\n    ",
    "\n                    SELECT id::text FROM players\n                     WHERE steam_id = ANY(CAST(? AS text[]))\n                ",
    "SELECT mode, group_id FROM queue_leases WHERE player_id = ? AND expires_at > clock_timestamp()",
    "\n        INSERT INTO ffa_lobbies (id, status, player_count, member_ids, host_player_id,\n                                 created_at, password_hash)\n        VALUES (?, 'open', 0, '{}', ?, NOW(), ?)\n    ",
    "SELECT status, series_id FROM ffa_queue WHERE player_id = ? FOR UPDATE",
    "SELECT id, status, password_hash, kicked_steam_ids FROM ffa_lobbies WHERE id = ? FOR UPDATE",
    "\n        DELETE FROM ffa_queue\n         WHERE series_id = ? AND status = 'lobby'\n           AND NOT (last_polled > clock_timestamp() - INTERVAL '75 seconds')\n        RETURNING player_id\n    ",
    "\n        SELECT player_id, steam_id, display_name, rating, games_played,\n               fallback_rating, region, joined_at\n          FROM ffa_queue\n         WHERE series_id = ? AND status = 'lobby'\n           AND last_polled > clock_timestamp() - INTERVAL '75 seconds'\n         ORDER BY joined_at, player_id::text\n    ",
)
B2_BASE_SITES = {
    "21233 queue join": (0, 1, 2, 3, 4, 5, 6, 7, 8, 4, 9, 6),
    "53465 team queue join": (0, 1, 2, 3, 4, 5, 6, 8, 4, 9, 6),
    "53486 team queue join": (0, 1, 2, 3, 4, 5, 6, 8, 4, 9, 6, 10, 4, 9, 6),
    "57909 ovt queue join": (0, 1, 2, 4, 9, 6),
    "61796 ffa queue join": (0, 1, 2, 11, 4, 9, 6),
    "62214 ovt create": (0, 1, 2, 12, 4, 9, 6, 13, 14, 4, 9, 6),
    "62214 team join": (0, 1, 2, 12, 4, 9, 6, 15, 16, 17, 4, 18, 6, 10, 4, 9, 6),
    "62240 ovt create": (0, 1, 2, 12, 4, 9, 6, 13, 14, 19),
    "62393 team create": (0, 1, 2, 12, 4, 9, 6),
    "62447 ovt join": (0, 1, 2, 12, 4, 9, 6),
    "64082 ffa create": (0, 1, 2, 4, 9, 6, 20, 21, 4, 9, 6),
    "64108 ffa join": (0, 1, 2, 4, 9, 6, 22, 23, 24, 4, 18, 6, 21, 19),
    "64197 ffa create": (0, 1, 2, 4, 9, 6),
    "64246 ffa join": (0, 1, 2, 4, 9, 6),
    "game lease ffa": (0, 1, 2, 12, 4, 9, 6),
    "game lease ovt": (0, 1, 2, 12, 4, 9, 6),
    "game lease team": (0, 1, 2, 12, 4, 9, 6),
    "ranked lease": (0, 1, 2, 12, 4, 9, 6),
    "seat lease ffa": (0, 1, 2, 12, 4, 9, 6),
    "seat lease ovt": (0, 1, 2, 12, 4, 9, 6),
    "seat lease team": (0, 1, 2, 4, 9, 6),
}


def b2_base_rows(name):
    assert name in B2_BASE_SITES, (B2_MISMATCH, name, "no base record for this site")
    return [B2_BASE_STMTS[k] for k in B2_BASE_SITES[name]]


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


OWN_SITES = (sc_ovt_create_locked, sc_team_join_locked, sc_ffa_create_locked,
             sc_team_queue_join_locked, sc_ovt_create_elsewhere, sc_ffa_join_elsewhere)


def test_b1_b2_own_row_and_same_mode_sites(monkeypatch):
    async def body(env):
        for sc in OWN_SITES:
            await sc(env)
    inv_pg.case(monkeypatch, body, prefix="hsw_own")


def test_b1_edges_at_the_1v2_lobby(monkeypatch):
    """Edges of N as read, each from a lease the code's own acquire wrote
    (moved back in time with its window kept). The window cap is judged by
    the arithmetic alone (test_minutes_round_up_never_zero_never_above_the_window):
    no writer produces a lease with more time left than its window."""
    async def body(env):
        await sc_ovt_create_locked(env, shift=880, want=1)      # 20 s left: under one minute
        await sc_ovt_create_locked(env, shift=360, want=9)      # 540 s: exactly nine minutes
        await sc_ovt_create_locked(env, shift=415, want=9)      # 485 s: 8 min 5 s rounds up
        await sc_ovt_create_locked(env, shift=0, want=15)       # the full window, no parenthesis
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


# The case of statement (2): an in-match ping that commits after the read.

class _AfterRelease:
    """A savepoint of the refusing session that runs `after()` once its
    block has been released, before control returns to the code."""

    def __init__(self, inner, after):
        self.inner, self.after = inner, after

    def __await__(self):
        return self.inner.__await__()

    async def __aenter__(self):
        return await self.inner.__aenter__()

    async def __aexit__(self, *exc):
        out = await self.inner.__aexit__(*exc)
        await self.after()
        return out


async def sc_ping_commits_after_the_read(env):
    """Pins a known order of events, not a guarantee: the caller's 1v2 game
    lease has 300 s left; the helper reads it; then the renewal the in-match
    ping makes (_lease_renew with LEASE_TTL_INGAME and
    LEASE_MAX_INGAME_TOTAL, as presence_ping calls it) commits on a second
    session; then the answer. Placement: the refusing session's begin_nested
    is wrapped so that, once the savepoint holding the helper's read is
    released (the read seen by a cursor listener), the renewal commits before
    the helper builds its text. The answer names N = 5 as read, carries the
    parenthesis with M, and the lease then has more than N minutes left."""
    p = await env.player()
    _, gid = await locked_row(env, "ovt", p, uuid.uuid4())
    await game_lease(env, p, "ovt", gid, shift=600)            # 300 s left as read -> N = 5
    n = 5
    state = {"read": False, "renewed": None}

    def seen(conn, cursor, statement, parameters, context, executemany):
        if "AS window_s" in statement:
            state["read"] = True
        return statement, parameters

    async def ping_commits():
        if state["read"] and state["renewed"] is None:
            async with env.sm() as db2:
                await db2.execute(text("SET LOCAL lock_timeout = '5s'"))
                state["renewed"] = await main._lease_renew(
                    db2, p.id, "ovt", gid, main.LEASE_TTL_INGAME,
                    max_total_seconds=main.LEASE_MAX_INGAME_TOTAL)
                await db2.commit()

    route = _lobby_create("ovt", p)

    def call(db):
        nested = db.begin_nested
        db.begin_nested = lambda *a, **k: _AfterRelease(nested(*a, **k), ping_commits)
        return route(db)
    event.listen(env.engine.sync_engine, "before_cursor_execute", seen, retval=True)
    try:
        ans = await env.call(call)
    finally:
        event.remove(env.engine.sync_engine, "before_cursor_execute", seen)
    assert state == {"read": True, "renewed": True}, state
    assert ans.status == 409 and ans.body == waits(locked("1v2"), n), ans
    assert ans.body.endswith(" (about %d if a round had just started when you left)." % M_INGAME), ans
    left = await env.conn.fetchval(
        "SELECT EXTRACT(EPOCH FROM (expires_at - clock_timestamp())) FROM queue_leases"
        " WHERE player_id = $1", p.id)
    assert float(left) > n * 60, left


def test_b1_a_ping_committed_after_the_read(monkeypatch):
    inv_pg.case(monkeypatch, sc_ping_commits_after_the_read, prefix="hsw_ping")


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


async def game_lease_refusal(env, mode, at):
    """A game lease of `mode` (acquire, then the in_match renewal) refused at
    `at`'s lobby create: the refusal's lines and the player."""
    p = await env.player(_marked_name())
    await game_lease(env, p, mode, uuid.uuid4(), renew=True)
    with main_lines() as lines:
        await refusal(env, "game lease %s" % mode, _lobby_create(at, p), OLD_CROSS,
                      waits(CROSS, M_INGAME))
    return lines, p


async def sc_game_lease_names_minutes(env, mode, at):
    """The minutes, and the one counted line: exactly once (the base twin's
    run prints none), holding the mode and the minutes and nothing else."""
    lines, p = await game_lease_refusal(env, mode, at)
    name = "game lease %s" % mode
    assert len(held_lines(lines)) == 1, (name, lines)          # the existence count
    no_identity(name, lines, p)
    assert held_lines(lines) == [HELD_LINE % (mode, M_INGAME)], (name, lines)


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


# B2's record of the base: made once, on a tree whose backend/api is
# a07b60b5's, by this same recorder; its output is B2_BASE_* above.

def test_b2_record_the_base(monkeypatch, capsys):
    """Records each changed site's statements on the base's main.py (where
    _held_seat_refusal does not exist) and prints them as one line. Anywhere
    else it is skipped: the tip compares with the record in refusal()."""
    if hasattr(main, "_held_seat_refusal"):
        pytest.skip("records only where backend/api is the base's (%s)" % B2_BASE_COMMIT[:8])
    record = {}
    monkeypatch.setattr(sys.modules[__name__], "_B2_RECORD", record)

    async def body(env):
        for sc in OWN_SITES:
            await sc(env)
        for site in CROSS_SITES:
            await sc_cross(env, site)
        await sc_seat_lease_answers_base(env, "ovt", ("team", "create"))
        await sc_seat_lease_answers_base(env, "team", ("ffa", "create"))
        await sc_seat_lease_answers_base(env, "ffa", ("ovt", "create"))
        await game_lease_refusal(env, "team", "ovt")
        await game_lease_refusal(env, "ovt", "team")
        await game_lease_refusal(env, "ffa", "team")
        await sc_ranked_lease_answers_base(env, None)
        await sc_ranked_lease_answers_base(env, uuid.uuid4())
    inv_pg.case(monkeypatch, body, prefix="hsw_b2rec")
    stmts, sites, warm = [], {}, {}
    for name, runs in sorted(record.items()):
        seconds = [r2 for _, r2 in runs]
        assert all(s == seconds[0] for s in seconds), (name, "the record differs between its runs")
        warm[name] = all(r1 == r2 for r1, r2 in runs)
        idx = []
        for s in seconds[0]:
            if s not in stmts:
                stmts.append(s)
            idx.append(stmts.index(s))
        sites[name] = idx
    with capsys.disabled():
        print("\nB2-BASE-RECORD " + json.dumps({"stmts": stmts, "sites": sites, "warm_equal": warm},
                                               sort_keys=True))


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

        # M10: the parenthesis dropped when N is M - 2 or less.
        noparen = _mutant_fn("_held_seat_text", "if n <= m - 2:", "if False:")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_held_seat_text", noparen)
            assert await red(sc_ping_commits_after_the_read, env), "M10 not red"
        await sc_ping_commits_after_the_read(env)                # control

        # M11: M typed as a number other than the constant's.
        typed = _mutant_fn("_held_seat_text", "m = max(1, math.ceil(LEASE_TTL_INGAME / 60))",
                           "m = 16")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_held_seat_text", typed)
            assert await red(sc_ping_commits_after_the_read, env), "M11 not red"
        await sc_ping_commits_after_the_read(env)                # control

        # M12: the round's no-op lease UPDATE planted before a changed
        # refusal (the 1v2 lobby's own row). Both runs of refusal() take
        # it, so only the record of the base can see it.
        planted = _mutant_fn(
            "_lobby_enroll_caller",
            'raise HTTPException(409, await _held_seat_refusal(\n'
            '            db, player.id, f"You\'re locked into another {cfg[\'label\']} game"',
            'await db.execute(text("UPDATE queue_leases SET renewed_at = renewed_at"\n'
            '                         " WHERE player_id = :p"), {"p": player.id})\n'
            '        raise HTTPException(409, await _held_seat_refusal(\n'
            '            db, player.id, f"You\'re locked into another {cfg[\'label\']} game"')
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_lobby_enroll_caller", planted)
            assert await red_because(B2_MISMATCH, sc_ovt_create_locked, env), "M12 not red by B2"
        await sc_ovt_create_locked(env)                          # control
    inv_pg.case(monkeypatch, body, prefix="hsw_mut")
