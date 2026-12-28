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
"about". It says "within", for the away rule can free a 1v2 or 2v2 seat
sooner, and it names the button that ends the wait at once (Leave All Queues
in Settings). While the caller's 1v2 or 2v2 seat is HELD for him, the answer
is another sentence (test_the_kept_seat_*): the seat is kept, and K is the
time to the end of the hold, rounded up. Nothing else moves: the status, the
detail's type (a plain string), every lock, every write, the lease times.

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
  B5  the censuses, each in two layers. THE READER: every 409 of main.py
      raised because the caller's own lease or locked row holds a seat (by
      the helper call, by the cross-mode guard, and by its words) is in
      CENSUS, with its class, what ends it, changed or kept, and how a client
      at tag v1.41.0 shows it; every function of backend/api that answers
      409 by a call or by setting status_code is in STATUS_409 with its count
      (a call that leaves a helper's status parameter at its default of 409
      is counted at the caller); every function whose own parameter gives a
      409's words is in WORDS_409 with its call sites; every writer of
      queue_leases and every reference to a lease function is in
      LEASE_WRITERS, and every function (module and qualified name) that
      reaches one is in LEASE_REACH. The reader (ApiTree) resolves names:
      imports under any name, constants bound to 409, the status parameter's
      position read from the pinned framework's signatures
      (FRAMEWORK_STATUS_POS) and the api's own status parameters; a name it
      cannot resolve stands for every function of that simple name.
      THE TRIPWIRE (TRIPWIRE_LEASE, TRIPWIRE_409) resolves nothing: the
      tokens a lease writer or a 409 leaves, counted by file by tokenize,
      comments left out; it refuses what the reader does not see. Both
      layers are measured again by ai-collab/ovt-leave-1127/s1/
      measure_censuses.py. WHAT NEITHER LAYER SEES is listed in the
      tripwire's comment (values computed at run time, a status through
      **kwargs or out of a mapping, a new call of a helper whose status
      reaches its place through another name); test_b5_what_neither_layer_sees
      plants each and asserts that it is not seen.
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
import functools
import importlib
import inspect
import io
import json
import os
import re
import sys
import textwrap
import tokenize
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
    words = first + (". If you already left it, press Leave All Queues in Settings,"
                     " or this clears by itself within about %d min" % n)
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
        "You're in a live match in another mode. If you already left it, press Leave All"
        " Queues in Settings, or this clears by itself within about 13 min (about 15 if a"
        " round had just started when you left).")
    assert t(CROSS, 14) == (
        "You're in a live match in another mode. If you already left it, press Leave All"
        " Queues in Settings, or this clears by itself within about 14 min.")
    assert t(LOCKED_FFA, 15) == (
        "You're locked into another FFA game. If you already left it, press Leave All"
        " Queues in Settings, or this clears by itself within about 15 min.")
    assert t(locked("1v2"), 1) == (
        "You're locked into another 1v2 game. If you already left it, press Leave All"
        " Queues in Settings, or this clears by itself within about 1 min (about 15 if a"
        " round had just started when you left).")
    for n in range(1, 16):
        assert t(CROSS, n) == waits(CROSS, n), n
    monkeypatch.setattr(main, "LEASE_TTL_INGAME", 20 * 60)
    assert t("X", 18) == ("X. If you already left it, press Leave All Queues in Settings, or this"
                          " clears by itself within about 18 min (about 20 if a round had just"
                          " started when you left).")
    assert t("X", 19) == ("X. If you already left it, press Leave All Queues in Settings, or this"
                          " clears by itself within about 19 min.")
    monkeypatch.setattr(main, "LEASE_TTL_INGAME", 10 * 60)
    assert t("X", 8).endswith(" (about 10 if a round had just started when you left).")
    assert t("X", 9).endswith(" or this clears by itself within about 9 min.")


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
    # NO SEAT: the pattern reads "finished" (small batch 3, a ranked 1v1 report whose winner has too few rounds).
    ("submit_match", "Not recorded: a finished ranked game has a winner with at least four rounds. The report is kept for "
                     "the staff.", "text"): (1, "no seat", "nothing: the game's own score", "kept", "log"),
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
        OLD_CROSS: 7,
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
    "       EXTRACT(EPOCH FROM (expires_at - renewed_at)) AS window_s,"
    "       (SELECT EXTRACT(EPOCH FROM (MAX(LEAST(h.held_until,"
    "                   h.bound_at + make_interval(secs => CAST(:entry_s AS integer))))"
    "                                   - clock_timestamp()))"
    "          FROM match_seat_holds h"
    "         WHERE h.player_id = l.player_id AND h.closed_at IS NULL"
    "           AND h.entered_at IS NULL) AS held_s"
    "  FROM queue_leases l"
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


# ── the censuses' reader: every module of backend/api, names resolved ────
#
# The two censuses below (every 409 the api can answer; who takes or renews
# a lease) each have TWO layers, and each claim names both.
# THE READER (ApiTree) parses every module of backend/api and resolves what
# a name means: a function or class by (module file, qualified name), a name
# bound by any form of import (`import m`, `import m as x`, `from m import n`,
# `from m import n as x`, at module level or inside a function) to what it
# imports, a name bound to 409 (in the module or the function, or imported,
# or the pinned framework's own constant) to its value, and the position of
# a callee's status parameter, read for the framework from the signatures of
# the version the api pins (FRAMEWORK_STATUS_POS) and for the api's own
# functions and classes from their definitions (a parameter named
# status_code, and every parameter that reaches a status place of a call
# inside its function, found to a fixpoint: ApiTree.callee_specs, with its
# position, its keyword and its default). A name it cannot resolve
# stands for EVERY function and class of that simple name: it may count too
# much, never too little.
# THE TRIPWIRE (tripwire_maps, further below) resolves nothing; it refuses
# what the reader does not see.

FRAMEWORK = ("fastapi", "starlette")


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


def module_of(rel):
    """The import name of a file of backend/api ("a/b.py" is "a.b")."""
    mod = rel[:-3].replace("/", ".")
    return mod[:-len(".__init__")] if mod.endswith(".__init__") else mod


_DISK = {}
_PARSED = {}


def _parsed(rel, src):
    """(own nodes, defs by qualified name) of one module; the parse of a file
    as it stands on disk is kept for the session, a planted one is not."""
    if not _DISK:
        _DISK.update(api_sources())
    hit = _PARSED.get(rel)
    if hit is not None and hit[0] == src:
        return hit[1]
    tree = ast.parse(src)
    defs = {}

    def walk(node, qual):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defs[qual + (ch.name,)] = ch
                walk(ch, qual + (ch.name,))
            else:
                walk(ch, qual)
    walk(tree, ())
    out = (own_nodes(tree), defs)
    if src == _DISK.get(rel):
        _PARSED[rel] = (src, out)
    return out


def _fw_object(path, name):
    """The object `path.name` of the installed framework, or None (any
    other package is never imported)."""
    if path.split(".")[0] not in FRAMEWORK:
        return None
    parts = path.split(".") + [name]
    for k in range(len(parts), 0, -1):
        try:
            obj = importlib.import_module(".".join(parts[:k]))
        except ImportError:
            continue
        for p in parts[k:]:
            if not hasattr(obj, p):
                return None
            obj = getattr(obj, p)
        return obj
    return None


def _fw_value(path, name):
    obj = _fw_object(path, name)
    return obj if type(obj) is int else None


@functools.lru_cache(maxsize=None)
def _fw_status_pos_of(path, name):
    """The position of the parameter named status_code among the positional
    parameters of the framework's `path.name`, read from its signature."""
    obj = _fw_object(path, name)
    if obj is None or not callable(obj) or inspect.ismodule(obj):
        return None
    try:
        params = list(inspect.signature(obj).parameters.values())
    except (TypeError, ValueError):
        return None
    for i, p in enumerate(params):
        if p.kind not in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD):
            return None
        if p.name == "status_code":
            return i
    return None


def _def_status_pos(node, method):
    """The same, read from an api function's definition (a method's first
    parameter is its instance)."""
    names = [a.arg for a in node.args.posonlyargs + node.args.args]
    if method:
        names = names[1:]
    return names.index("status_code") if "status_code" in names else None


class ApiTree:
    """The reader's view of backend/api (see the section's comment)."""

    def __init__(self, sources):
        self.rel_of = {module_of(r): r for r in sources}
        self.mods = {r: _parsed(r, s) for r, s in sources.items()}
        self.by_name = collections.defaultdict(set)
        self.binds = collections.defaultdict(lambda: collections.defaultdict(list))
        self.fw_by_name = collections.defaultdict(set)
        for rel, (owned, defs) in self.mods.items():
            for q in defs:
                self.by_name[q[-1]].add((rel, q))
            for q, n in owned:
                if isinstance(n, ast.Import):
                    for a in n.names:
                        if a.asname:
                            self.binds[(rel, q)][a.asname].append(("mod", a.name))
                        else:
                            top = a.name.split(".")[0]
                            self.binds[(rel, q)][top].append(("mod", top))
                elif isinstance(n, ast.ImportFrom):
                    mod = self._absolute(rel, n.module, n.level)
                    for a in n.names:
                        if a.name == "*":
                            continue
                        self.binds[(rel, q)][a.asname or a.name].append(("from", mod, a.name))
                        if mod.split(".")[0] in FRAMEWORK:
                            self.fw_by_name[a.asname or a.name].add((mod, a.name))
                            self.fw_by_name[a.name].add((mod, a.name))
        self._memo = {}
        self._params = {}
        self._call_rows = None
        self._specs = {}
        self.sparams = None
        self.c409 = collections.defaultdict(set)
        self._constants_409()

    @staticmethod
    def _absolute(rel, module, level):
        if not level:
            return module or ""
        base = module_of(rel).split(".")
        if not rel.endswith("__init__.py"):
            base = base[:-1]
        if level > 1:
            base = base[:len(base) - (level - 1)]
        return ".".join(base + ([module] if module else []))

    def scopes(self, rel, qual):
        """The scopes a name inside `qual` sees, innermost first (a class
        body is seen from itself only, as Python reads it)."""
        defs = self.mods[rel][1]
        out = [qual]
        for k in range(len(qual) - 1, -1, -1):
            if k == 0 or not isinstance(defs[qual[:k]], ast.ClassDef):
                out.append(qual[:k])
        return out

    def every(self, name):
        """A name the reader cannot resolve: every function and class of
        that simple name, in every module."""
        return {("def", r, q) for r, q in self.by_name.get(name, ())}

    def resolve_name(self, rel, qual, name, depth=0):
        """What a name read inside `qual` of `rel` stands for: a set of
        ("def", file, qualified name), ("mod", module) and ("ext", module, name)."""
        key = (rel, qual, name)
        hit = self._memo.get(key)
        if hit is not None:
            return hit
        found = set()
        defs = self.mods[rel][1]
        for s in self.scopes(rel, qual):
            for b in self.binds.get((rel, s), {}).get(name, ()):
                found |= self._binding(b, depth)
            if s + (name,) in defs:
                found.add(("def", rel, s + (name,)))
            if found:
                break
        if not found:
            found = self.every(name)
        found = frozenset(found)
        self._memo[key] = found
        return found

    def _binding(self, b, depth):
        if b[0] == "mod":
            return {("mod", b[1])}
        _, mod, name = b
        r2 = self.rel_of.get(mod)
        if r2 is None:
            if mod + "." + name in self.rel_of:
                return {("mod", mod + "." + name)}
            return {("ext", mod, name)}
        return self.member(r2, name, depth)

    def member(self, r2, name, depth):
        """What `module.name` stands for, for a module of the api."""
        if (name,) in self.mods[r2][1]:
            return {("def", r2, (name,))}
        if depth < 8 and name in self.binds.get((r2, ()), {}):
            return set(self.resolve_name(r2, (), name, depth + 1))
        if module_of(r2) + "." + name in self.rel_of:
            return {("mod", module_of(r2) + "." + name)}
        return self.every(name)

    def resolve_ref(self, rel, qual, node):
        """What a Name or an Attribute stands for."""
        if isinstance(node, ast.Name):
            return self.resolve_name(rel, qual, node.id)
        attr = node.attr
        if not isinstance(node.value, ast.Name):
            return frozenset(self.every(attr))
        out = set()
        for t in self.resolve_name(rel, qual, node.value.id):
            if t[0] == "mod":
                r2 = self.rel_of.get(t[1])
                out |= self.member(r2, attr, 0) if r2 else {("ext", t[1], attr)}
            elif t[0] == "ext":
                out.add(("ext", t[1] + "." + t[2], attr))
            elif isinstance(self.mods[t[1]][1][t[2]], ast.ClassDef) and t[2] + (attr,) in self.mods[t[1]][1]:
                out.add(("def", t[1], t[2] + (attr,)))
            else:
                out |= self.every(attr)
        return frozenset(out or self.every(attr))

    # 409: names bound to it, and where a call's status stands

    def _constants_409(self):
        """Per scope, the names bound to 409; to a fixpoint, since a name
        bound to such a name is one too."""
        cands = []
        for rel, (owned, defs) in self.mods.items():
            for q, n in owned:
                if isinstance(n, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and n.value is not None:
                    targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                    names = {t.id for t in targets if isinstance(t, ast.Name)}
                    if names:
                        cands.append((rel, q, names, n.value))
        changed = True
        while changed:
            changed = False
            for rel, q, names, v in cands:
                if not names <= self.c409[(rel, q)] and self.is409(rel, q, v):
                    self.c409[(rel, q)] |= names
                    changed = True

    def name_is_409(self, rel, qual, name, depth=0):
        if name.startswith("HTTP_409"):
            return True
        if depth > 8:
            return False
        for s in self.scopes(rel, qual):
            if name in self.c409.get((rel, s), ()):
                return True
            for b in self.binds.get((rel, s), {}).get(name, ()):
                if b[0] != "from":
                    continue
                r2 = self.rel_of.get(b[1])
                if r2 is not None and self.name_is_409(r2, (), b[2], depth + 1):
                    return True
                if r2 is None and _fw_value(b[1], b[2]) == 409:
                    return True
        return False

    def is409(self, rel, qual, v, depth=0):
        if isinstance(v, ast.Constant):
            return type(v.value) is int and v.value == 409
        if isinstance(v, ast.Name):
            return self.name_is_409(rel, qual, v.id, depth)
        if isinstance(v, ast.Attribute):
            if v.attr.startswith("HTTP_409"):
                return True
            if isinstance(v.value, ast.Name):
                for t in self.resolve_name(rel, qual, v.value.id):
                    if t[0] == "mod":
                        r2 = self.rel_of.get(t[1])
                        if r2 is not None and self.name_is_409(r2, (), v.attr, depth + 1):
                            return True
                        if r2 is None and _fw_value(t[1], v.attr) == 409:
                            return True
                    elif t[0] == "ext" and _fw_value(t[1] + "." + t[2], v.attr) == 409:
                        return True
        return False

    def _target_positions(self, t, depth):
        if t[0] == "ext":
            return {_fw_status_pos_of(t[1], t[2])}
        if t[0] != "def" or depth > 8:
            return set()
        rel, q = t[1], t[2]
        defs = self.mods[rel][1]
        d = defs[q]
        if isinstance(d, ast.ClassDef):
            if q + ("__init__",) in defs:
                return {_def_status_pos(defs[q + ("__init__",)], True)}
            out = set()
            for base in d.bases:
                if isinstance(base, (ast.Name, ast.Attribute)):
                    for bt in self.resolve_ref(rel, q[:-1], base):
                        out |= self._target_positions(bt, depth + 1)
            return out
        return {_def_status_pos(d, len(q) > 1 and isinstance(defs.get(q[:-1]), ast.ClassDef))}

    # status parameters (ADD 1 A): a parameter of a function that reaches a
    # status position of a call inside it, to a fixpoint, whatever its name

    def params(self, rel, q):
        """(name, position or None, default or None) of each parameter of a
        function; a method's first parameter (its instance) is left out."""
        hit = self._params.get((rel, q))
        if hit is not None:
            return hit
        defs = self.mods[rel][1]
        a = defs[q].args
        pos = a.posonlyargs + a.args
        method = len(q) > 1 and isinstance(defs.get(q[:-1]), ast.ClassDef)
        dflt = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
        out = [(p.arg, i - method, dv) for i, (p, dv) in enumerate(zip(pos, dflt)) if not (method and i == 0)]
        out += [(p.arg, None, dv) for p, dv in zip(a.kwonlyargs, a.kw_defaults)]
        self._params[(rel, q)] = out
        return out

    def param_owner(self, rel, q, name):
        """The function (file, qualified name) whose parameter a name read
        inside `q` is, or None."""
        defs = self.mods[rel][1]
        for s in self.scopes(rel, q):
            if s and not isinstance(defs[s], ast.ClassDef) and any(p[0] == name for p in self.params(rel, s)):
                return (rel, s)
        return None

    def calls(self):
        """Every call of the api, once: (file, scope, call, the positions its
        status may stand at by the callee's kind (first always), the same
        for finding status parameters (first only for a class of the api),
        the functions and classes it resolves to)."""
        if self._call_rows is None:
            rows = []
            for rel, (owned, defs) in self.mods.items():
                for q, n in owned:
                    if not isinstance(n, ast.Call):
                        continue
                    f = n.func
                    if isinstance(f, ast.Name):
                        simple, targets = f.id, self.resolve_name(rel, q, f.id)
                    elif isinstance(f, ast.Attribute):
                        simple, targets = f.attr, self.resolve_ref(rel, q, f)
                    else:
                        simple, targets = None, frozenset()
                    kind = set()
                    for m, nm in (self.fw_by_name.get(simple, ()) if simple else ()):
                        kind.add(_fw_status_pos_of(m, nm))
                    for t in targets:
                        kind |= self._target_positions(t, 0)
                    kind.discard(None)
                    dts = frozenset(t for t in targets if t[0] == "def")
                    first = {0} if any(isinstance(self.mods[t[1]][1][t[2]], ast.ClassDef) for t in dts) else set()
                    rows.append((rel, q, n, frozenset(kind | {0}), frozenset(kind | first), dts))
            self._call_rows = rows
        return self._call_rows

    def callee_specs(self, t, depth=0):
        """(name, position or None, default, default's file, default's scope)
        of each status parameter of the function or class `t` names."""
        hit = self._specs.get(t)
        if hit is not None:
            return hit
        rel, q = t[1], t[2]
        defs = self.mods[rel][1]
        out = []
        if isinstance(defs[q], ast.ClassDef):
            if q + ("__init__",) in defs:
                out = self.callee_specs(("def", rel, q + ("__init__",)), depth)
            elif depth < 8:
                for base in defs[q].bases:
                    if isinstance(base, (ast.Name, ast.Attribute)):
                        for bt in self.resolve_ref(rel, q[:-1], base):
                            if bt[0] == "def" and bt != t:
                                out = out + self.callee_specs(bt, depth + 1)
        else:
            names = self.sparams.get((rel, q), ())
            out = [(nm, pos, dv, rel, q[:-1]) for nm, pos, dv in self.params(rel, q) if nm in names]
        self._specs[t] = out
        return out

    def status_values(self, rel, q, call, positions, dts, defaults=True):
        """(value, its file, its scope) of each place the call's status may
        stand: the positions given, status_code=, and each status parameter
        of the callee by position, by keyword, or left at its default."""
        args = call.args
        kws = {kw.arg: kw.value for kw in call.keywords if kw.arg}
        out = [(args[i], rel, q) for i in positions if i < len(args)]
        if "status_code" in kws:
            out.append((kws["status_code"], rel, q))
        for t in dts:
            for nm, pos, dv, drel, dscope in self.callee_specs(t):
                if pos is not None and pos < len(args):
                    out.append((args[pos], rel, q))
                elif nm in kws:
                    out.append((kws[nm], rel, q))
                elif defaults and dv is not None:
                    out.append((dv, drel, dscope))
        return out

    def _find_status_params(self):
        sp = collections.defaultdict(set)
        for rel, (owned, defs) in self.mods.items():
            for q, d in defs.items():
                if not isinstance(d, ast.ClassDef):
                    sp[(rel, q)] |= {nm for nm, _, _ in self.params(rel, q) if nm == "status_code"}
        self.sparams = sp
        changed = True
        while changed:
            changed = False
            self._specs = {}
            for rel, q, call, kind, det, dts in self.calls():
                if not q:
                    continue
                for v, _, _ in self.status_values(rel, q, call, det, dts, defaults=False):
                    if isinstance(v, ast.Name):
                        owner = self.param_owner(rel, q, v.id)
                        if owner is not None and v.id not in sp[owner]:
                            sp[owner].add(v.id)
                            changed = True
        self._specs = {}

    def answers(self):
        """(answers, words). answers: Counter of "file:scope" over the calls
        whose status is 409 by any place status_values gives (so a call that
        leaves a helper's status at its default of 409 is the CALLER's
        answer), and over the assignments `x.status_code = <409>`. words: the
        functions (file, qualified name) whose own parameter is read in an
        argument of one of those calls inside them."""
        if self.sparams is None:
            self._find_status_params()
        got = collections.Counter()
        words = set()
        for rel, q, call, kind, det, dts in self.calls():
            vals = self.status_values(rel, q, call, kind, dts)
            if not any(not isinstance(v, ast.Starred) and self.is409(vr, vs, v) for v, vr, vs in vals):
                continue
            got["%s:%s" % (rel, ".".join(q) or "<module>")] += 1
            if q:
                for a in list(call.args) + [kw.value for kw in call.keywords]:
                    for x in ast.walk(a):
                        if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load):
                            owner = self.param_owner(rel, q, x.id)
                            if owner is not None:
                                words.add(owner)
        for rel, (owned, defs) in self.mods.items():
            for q, n in owned:
                if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
                    targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                    if any(isinstance(t, ast.Attribute) and t.attr == "status_code" for t in targets) \
                            and self.is409(rel, q, n.value):
                        got["%s:%s" % (rel, ".".join(q) or "<module>")] += 1
        return got, words


# ── every 409 the api can answer, counted (source only) ──────────────────
#
# A pattern cannot know a future refusal's words, so this census counts.
# THE READER (ApiTree.answers), for every function of every module of
# backend/api:
#   - the calls whose status is 409: the argument at a position the callee's
#     kind gives (the first for every call; a framework class's status
#     parameter, read from its signature; a parameter named status_code),
#     status_code=, or a STATUS PARAMETER of the api function the call
#     resolves to (a parameter that reaches a status place of a call inside
#     that function, to a fixpoint, whatever its name) given by position or
#     by keyword or LEFT AT ITS DEFAULT: a call that leaves a helper's status
#     at a default of 409 is a 409 answer of the CALLER, counted there;
#   - the assignments of 409 to an attribute named status_code;
#   spelled as the literal or as any name the reader resolves to 409.
#   That covers a raised HTTPException, every response class the api
#   constructs, the api's own 409 refusals (EvidenceRefused, _QapplyRefused,
#   _aer_fail) and its status helpers (_pc_trade_refusal, _pc_trade_raise,
#   _ffa_record_and_refuse). Not seen by the reader: a status reaching its
#   place through another name inside the helper (`s = status`), through
#   **kwargs, out of a mapping or a subscript, or computed.
# WORDS_409: the functions whose own parameter is read in the arguments of
#   one of their 409 answers (their words come from their callers), each
#   with the number of call sites the reader resolves to it; a new such
#   function or a new call site of one is red, and its words are classed at
#   the call site. It counts too many functions, by design.
# THE TRIPWIRE: TRIPWIRE_409, below.

def census_409(sources):
    """(STATUS_409's map, WORDS_409's map) of the sources, from one reading."""
    tree = ApiTree(sources)
    got, words = tree.answers()
    sites = collections.Counter()
    for rel, q, call, kind, det, dts in tree.calls():
        for t in dts:
            if (t[1], t[2]) in words:
                sites[(t[1], t[2])] += 1
    return got, {"%s:%s" % (r, ".".join(q)): sites.get((r, q), 0) for r, q in words}


def answers_409(sources):
    return census_409(sources)[0]


def framework_status_positions(sources):
    """{"module.Name": position} for every framework name the api imports
    whose installed signature takes a positional status_code."""
    tree = ApiTree(sources)
    out = {}
    for items in tree.fw_by_name.values():
        for m, n in items:
            p = _fw_status_pos_of(m, n)
            if p is not None:
                out["%s.%s" % (m, n)] = p
    return out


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


def test_b5_status_positions_come_from_the_pinned_framework():
    """The position of each framework class's status parameter is read from
    the installed signatures, and the installed framework is the version
    requirements.txt pins; the pin below turns red when either moves."""
    import fastapi
    with open(os.path.join(API_DIR, "requirements.txt"), encoding="utf-8") as fh:
        pins = dict(line.strip().split("==", 1) for line in fh if "==" in line)
    assert fastapi.__version__ == pins["fastapi"], (fastapi.__version__, pins["fastapi"])
    assert framework_status_positions(api_sources()) == FRAMEWORK_STATUS_POS


def test_b5_the_409_count_turns_red_on_a_new_refusal():
    """The planted refusals of round ovt-s1-r1, each spelling in its own
    function of a new module; and a second refusal in an existing function."""
    base = api_sources()
    planted = dict(base, **{"zz_planted.py": (
        "from fastapi import HTTPException, status\n"
        "from fastapi.responses import JSONResponse\n"
        "_PLANTED_CONFLICT = 409\n\n\n"
        "async def _planted_positional(db):\n    raise HTTPException(409, \"Leave this game first\")\n\n\n"
        "async def _planted_keyword(db):\n    raise HTTPException(status_code=409, detail=\"x\")\n\n\n"
        "async def _planted_constant(db):\n    raise HTTPException(_PLANTED_CONFLICT, \"x\")\n\n\n"
        "async def _planted_attribute(db):\n    raise HTTPException(status.HTTP_409_CONFLICT, \"x\")\n\n\n"
        "async def _planted_json(db):\n    return JSONResponse(status_code=409, content={})\n")})
    assert _409_problems(answers_409(planted)) == [
        ("zz_planted.py:_planted_%s" % f, 0, 1)
        for f in ("attribute", "constant", "json", "keyword", "positional")]
    planted = dict(base)
    planted["main.py"] = base["main.py"].replace(
        "async def _held_seat_refusal(db: AsyncSession, player_id, first: str, tail: str) -> str:\n",
        "async def _held_seat_refusal(db: AsyncSession, player_id, first: str, tail: str) -> str:\n"
        "    if first is None:\n        raise HTTPException(409, \"x\")\n", 1)
    assert planted["main.py"] != base["main.py"]
    assert _409_problems(answers_409(planted)) == [("main.py:_held_seat_refusal", 0, 1)]


def test_b5_409_reader_m3_an_imported_name_of_the_constant():
    """Round ovt-s1-r2, M3: a refusal whose status is the directly imported
    HTTP_409_CONFLICT; and its kin, each red by the reader: the name imported
    under another name (its value read from the framework), the framework's
    module under another name, a constant of another api module under a new
    name, and a name bound to 409 inside the function."""
    planted = dict(api_sources(), **{
        "zz_codes.py": "LEAVE_CODE = 409\n",
        "zz_planted.py": (
            "from fastapi import HTTPException\n"
            "from starlette.status import HTTP_409_CONFLICT\n"
            "from fastapi.status import HTTP_409_CONFLICT as HELD\n"
            "from fastapi import status as st\n"
            "from zz_codes import LEAVE_CODE as GONE\n\n\n"
            "async def _planted_import(db):\n"
            "    raise HTTPException(HTTP_409_CONFLICT, \"Leave this game first\")\n\n\n"
            "async def _planted_as(db):\n    raise HTTPException(HELD, \"x\")\n\n\n"
            "async def _planted_module(db):\n    raise HTTPException(st.HTTP_409_CONFLICT, \"x\")\n\n\n"
            "async def _planted_other_module(db):\n    raise HTTPException(GONE, \"x\")\n\n\n"
            "async def _planted_local(db):\n    code = 409\n    raise HTTPException(code, \"x\")\n\n\n"
            "async def _planted_not_409(db):\n    code = 400\n    raise HTTPException(code, \"x\")\n")})
    assert _409_problems(answers_409(planted)) == [
        ("zz_planted.py:_planted_%s" % f, 0, 1)
        for f in ("as", "import", "local", "module", "other_module")]


def test_b5_409_reader_m3b_a_status_given_by_position():
    """Round ovt-s1-r2, M3b: JSONResponse({"detail": ...}, 409), the status
    second; and each response class the api constructs, by its own name,
    through the framework's module, and through a subclass the api defines.
    Controls: a 200 in the same place, and 409 second to a callee with no
    status parameter, are not counted."""
    planted = dict(api_sources(), **{"zz_planted.py": (
        "from fastapi.responses import JSONResponse, PlainTextResponse, Response\n"
        "import fastapi.responses as fr\n\n\n"
        "async def _planted_json(db):\n"
        "    return JSONResponse({\"detail\": \"Leave this game first\"}, 409)\n\n\n"
        "async def _planted_text(db):\n    return PlainTextResponse(\"x\", 409)\n\n\n"
        "async def _planted_response(db):\n    return Response(b\"\", 409)\n\n\n"
        "async def _planted_dotted(db):\n    return fr.HTMLResponse(\"x\", 409)\n\n\n"
        "class _PlantedResponse(JSONResponse):\n    pass\n\n\n"
        "async def _planted_subclass(db):\n    return _PlantedResponse({}, 409)\n\n\n"
        "async def _planted_ok(db):\n    return JSONResponse({\"detail\": \"x\"}, 200)\n\n\n"
        "async def _planted_no_status(db):\n    return max(1, 409)\n")})
    assert _409_problems(answers_409(planted)) == [
        ("zz_planted.py:_planted_%s" % f, 0, 1)
        for f in ("dotted", "json", "response", "subclass", "text")]


WORDS_409_HELP = (
    "A function whose own parameter gives the words of a 409 it answers moved, or the number "
    "of its call sites did: (function, pinned call sites, now). Its words are classed at the "
    "call site: read each new call's words; a refusal raised because the caller's own lease "
    "or locked row holds a seat goes into CENSUS. Then measure again with measure_censuses.py.")


def _words_problems(words):
    return sorted((k, WORDS_409.get(k), words.get(k)) for k in set(WORDS_409) | set(words)
                  if WORDS_409.get(k) != words.get(k))


def test_b5_every_409_whose_words_come_from_the_caller_is_pinned():
    assert _words_problems(census_409(api_sources())[1]) == [], WORDS_409_HELP


def test_b5_409_reader_add1_a_the_status_from_the_callee():
    """ADD 1 A: a call that leaves a helper's status at its default of 409,
    or gives 409 for it by position or by keyword, is a 409 of the CALLER:
    the trade helper's default left out, 409 by position, by keyword; the FFA
    report helper's keyword-only status left out; a helper of the plant's
    own with a default of 409; a helper that hands its status on to another.
    Controls: 422 by position, status=400, a default of 400 left out."""
    planted = dict(api_sources(), **{"zz_planted.py": (
        "from fastapi import HTTPException\n\n\n"
        "def _planted_refuse(code, status: int = 409):\n"
        "    raise HTTPException(status_code=status, detail=code)\n\n\n"
        "def _planted_hand_on(code, status: int = 409):\n    _planted_refuse(code, status)\n\n\n"
        "def _planted_refuse_400(code, status: int = 400):\n"
        "    raise HTTPException(status_code=status, detail=code)\n\n\n"
        "async def _planted_default(db):\n    raise _pc_trade_refusal(\"planted_code\")\n\n\n"
        "async def _planted_position(db):\n    raise _pc_trade_refusal(\"planted_code\", 409)\n\n\n"
        "async def _planted_keyword(db):\n    raise _pc_trade_refusal(\"planted_code\", status=409)\n\n\n"
        "async def _planted_kwonly(db):\n"
        "    await _ffa_record_and_refuse(None, report=None, lobby_uuid=None, id_by_steam={},\n"
        "                                 reason=\"r\", why=\"w\", detail=\"Leave this game first\",\n"
        "                                 progress={})\n\n\n"
        "async def _planted_own(db):\n    _planted_refuse(\"x\")\n\n\n"
        "async def _planted_handed(db):\n    _planted_hand_on(\"x\")\n\n\n"
        "async def _planted_422(db):\n    raise _pc_trade_refusal(\"planted_code\", 422)\n\n\n"
        "async def _planted_400(db):\n    raise _pc_trade_refusal(\"planted_code\", status=400)\n\n\n"
        "async def _planted_default_400(db):\n    _planted_refuse_400(\"x\")\n")})
    got, words = census_409(planted)
    assert _409_problems(got) == [
        ("zz_planted.py:_planted_%s" % f, 0, 1)
        for f in ("default", "handed", "keyword", "kwonly", "own", "position")]
    assert _words_problems(words) == []


def test_b5_409_reader_add1_b_the_words_from_the_caller():
    """ADD 1 B: a new helper `(detail)` that raises 409 with it, and one
    caller; a new call site of a function WORDS_409 holds. Control: a new
    caller of a function that answers 409 with fixed words
    (auto_logs.run_auto_log_prune)."""
    sites = WORDS_409["main.py:_invite_refuse_ended"]
    planted = dict(api_sources(), **{"zz_planted.py": (
        "from fastapi import HTTPException\n\n\n"
        "def _planted_helper(detail):\n    raise HTTPException(409, detail)\n\n\n"
        "async def _planted_caller(db):\n    _planted_helper(\"Leave this game first\")\n\n\n"
        "async def _planted_site(db):\n    _invite_refuse_ended(None, void_as_answered=False)\n\n\n"
        "async def _planted_fixed(db):\n    return await run_auto_log_prune(None)\n")})
    got, words = census_409(planted)
    assert _409_problems(got) == [("zz_planted.py:_planted_helper", 0, 1)]
    assert _words_problems(words) == [
        ("main.py:_invite_refuse_ended", sites, sites + 1), ("zz_planted.py:_planted_helper", None, 1)]


def test_b5_409_reader_add1_c_the_status_set_on_a_response():
    """ADD 1 C: `x.status_code = <409>` is an answer of its function: the
    literal, the framework's constant imported under another name, a
    constant of another api module. Control: 200."""
    planted = dict(api_sources(), **{
        "zz_codes.py": "LEAVE_CODE = 409\n",
        "zz_planted.py": (
            "from starlette.status import HTTP_409_CONFLICT as HELD\n"
            "from zz_codes import LEAVE_CODE\n\n\n"
            "async def _planted_literal(r):\n    r.status_code = 409\n    return r\n\n\n"
            "async def _planted_imported(r):\n    r.status_code = HELD\n    return r\n\n\n"
            "async def _planted_other(r):\n    r.status_code = LEAVE_CODE\n    return r\n\n\n"
            "async def _planted_200(r):\n    r.status_code = 200\n    return r\n")})
    assert _409_problems(answers_409(planted)) == [
        ("zz_planted.py:_planted_%s" % f, 0, 1) for f in ("imported", "literal", "other")]


# The map as the tree counts it (generated by the census functions above at the
# lane's tip; a change of it is a decision, see STATUS_409_HELP). STACK-2 measured
# it again on the stack's tree (TRIPWIRE_AT): BAN-MAIL-1 adds _ban_mint and
# ban_appeal_send, each two not_banned answers, neither a held seat. Gold in a
# card trade (migration 434) adds twelve answers in eight trade functions, each a
# trade refusal (outdated, counterparty_outdated, a gold term, transfer_conflict),
# none a held seat. The deleted-account gate of Accept and Credit (QSCRUB) adds
# one answer, _qscrub_action_gate, not a held seat.
# The Cheats tab's own-build action adds two (not_a_build_check, no_admin_build),
# neither a held seat.
STATUS_409 = {
    'admin_cheat_tab.py:_ct_own_change': 2,
    'admin_evidence.py:_aer_serve': 1,
    'auto_logs.py:run_auto_log_prune': 1,
    'card_evidence.py:store_record': 1,
    'combat_evidence.py:store_record': 1,
    'identity_clock_evidence.py:ice_store_record': 1,
    'main.py:_InviteJoinHook.recheck': 1,
    'main.py:_acquire_tournament_report_action_gate': 1,
    'main.py:_admin_cosmetic_review_impl': 2,
    'main.py:_admin_pc_trade_reverse_tx': 3,
    'main.py:_apply_ban_core': 1,   # change_only finds no active ban: holds no seat
    'main.py:_apply_mute_for_row': 4,
    'main.py:_asm_release_work': 1,
    'main.py:_asm_report_rules': 3,
    'main.py:_assert_tournament_report_match_open': 1,
    'main.py:_ban_gate_any_or_raise': 2,
    'main.py:_ban_gate_or_raise': 1,
    'main.py:_ban_mint': 2,
    'main.py:_ban_owner_refused_or_409': 1,
    'main.py:_ban_set_length_core': 1,
    'main.py:_ban_void_apply': 1,   # a stake on a tournament's series is not covered: holds no seat
    'main.py:_check_ban_or_raise': 1,
    'main.py:_check_steam_session': 1,
    'main.py:_ffa_lobby_create_core': 1,
    'main.py:_ffa_lobby_enroll_caller': 6,
    'main.py:_ffa_lobby_join_core': 2,
    'main.py:_ffa_replay_echo': 3,
    'main.py:_invite_accept_repeat': 1,
    'main.py:_invite_invitee_or_raise': 1,
    'main.py:_invite_lobby_gates': 5,
    'main.py:_invite_look': 1,   # the invite's lobby is closed: holds no seat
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
    'main.py:_pc_trade_accept_recheck': 9,
    'main.py:_pc_trade_accept_tx': 7,
    'main.py:_pc_trade_close_replay': 1,
    'main.py:_pc_trade_close_tx': 4,
    'main.py:_pc_trade_closed_answer': 2,
    'main.py:_pc_trade_gold_move': 2,
    'main.py:_pc_trade_gold_raise': 1,
    'main.py:_pc_trade_gold_return': 1,
    'main.py:_pc_trade_guarded': 1,
    'main.py:_pc_trade_propose_gen2_gate': 1,
    'main.py:_pc_trade_propose_gold_gate': 4,
    'main.py:_pc_trade_propose_tx': 16,
    'main.py:_pc_trade_replay': 1,
    'main.py:_pc_trade_reverse_lock': 1,
    'main.py:_pc_trade_reverse_refusal': 2,
    'main.py:_pc_trade_review_check': 1,
    'main.py:_qapply_claim': 1,
    'main.py:_qapply_credit': 15,
    'main.py:_qapply_finish': 1,
    'main.py:_qapply_gate': 1,
    'main.py:_qapply_held': 3,
    # L1's account refusal of Accept and Credit (a held report that names a
    # deleted account): not raised because the caller's own lease or locked row
    # holds a seat, so it is any other refusal (STATUS_409_HELP), not CENSUS.
    'main.py:_qscrub_action_gate': 1,
    'main.py:_refuse_lower_odds': 1,
    'main.py:_refuse_record_ended_by_ban': 1,
    'main.py:_reversal_refused': 1,   # a stake that the balance does not cover ends a reversal: holds no seat
    'main.py:_roster_row_kept_or_409': 1,
    'main.py:_rules_admit': 1,
    'main.py:_sev_refusal': 1,
    'main.py:_team_evidence_intake': 1,
    # A 2v2 game that nobody finished: the status its held row keeps, and the answer. No seat is held.
    'main.py:_team_unfinished': 2,
    'main.py:acknowledge_recent_flag': 1,
    'main.py:admin_accept_quarantine': 1,
    'main.py:admin_discard_quarantine': 1,
    'main.py:admin_operator_key_issue': 2,
    'main.py:admin_pc_portrait_clear': 1,
    'main.py:admin_pc_snapshot': 1,
    'main.py:admin_read_gate_mode': 1,
    'main.py:admin_resolve_flag_restoration': 1,
    'main.py:admin_review_flag': 2,
    'main.py:admin_roster_add': 1,
    'main.py:admin_set_item_artist': 1,
    'main.py:artist_catalog_cosmetic_placement': 1,
    'main.py:artist_cosmetic_placement': 2,
    'main.py:artist_gift': 4,   # one of them small batch 3's: holds no seat
    'main.py:artist_set_stock': 2,
    'main.py:artist_submit_cosmetic_finalize': 2,
    'main.py:artist_submit_cosmetic_frame': 2,   # one of them small batch 3's: holds no seat
    'main.py:ban_appeal_send': 2,
    'main.py:ffa_lobby_kick': 3,
    'main.py:ffa_lobby_settings': 2,
    'main.py:ffa_lobby_start': 5,
    'main.py:i18n_review': 4,
    'main.py:internal_modlog': 1,
    'main.py:internal_pc_lease': 2,
    'main.py:music_rate': 4,
    'main.py:ovt_lobby_start': 2,
    'main.py:ovt_queue_join': 2,
    'main.py:ovt_series_continuation': 8,
    'main.py:pc_discard_batch': 2,
    'main.py:pc_motion_upload': 3,
    'main.py:pc_portrait_upload': 2,
    'main.py:pc_set_setting': 1,
    'main.py:place_bet': 11,
    'main.py:place_ffa_bet': 11,   # one of them small batch 3's: holds no seat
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
    'main.py:submit_ffa_match': 12,
    'main.py:submit_identity_clock_evidence': 1,
    'main.py:submit_macro_evidence': 2,
    # 2 before REPORT-ROOM-KIND: + a room issued to other players, + the ban
    # void's question asked again for a game the server made ranked, + the room
    # of a 2v2 or 1v2 sitting of both players. None is raised because the
    # caller's lease or row holds a seat. + 2, a ranked game that nobody finished:
    # the status its held row keeps, and the answer.
    'main.py:submit_match': 7,
    'main.py:submit_movement_evidence': 1,
    'main.py:submit_seat_evidence': 1,
    'main.py:team_lobby_start': 2,
    'main.py:team_queue_join': 3,
    'main.py:team_series_continuation': 9,
    'main.py:update_ffa_live_points': 2,
    'main.py:update_live_points': 2,
    'main.py:update_team_live_points': 1,
    # The client fold's player reports (ask 14; judged at the client fold 7
    # backend pins, measured on b804456f): already_reported and already_closed
    # (player_report_rules.py) and report_changed (player_reports.py's
    # admin_close_player_report) refuse a report or its close. None is a lease
    # refusal and none owes the wait text (STATUS_409_HELP).
    'player_report_rules.py:<module>': 2,
    'player_reports.py:admin_close_player_report': 1,
    'movement_evidence.py:mve_store_record': 1,
    'seat_evidence.py:store_record': 1,
    'team_evidence.py:store_team_record': 1,
    'tournament_noshow.py:noshow_organizer_decision': 1,   # one code, two open asks: holds no seat
    'tournament_noshow.py:record_answer': 1,   # a banned player's answer: holds no seat
    'tournament_stuck.py:advance_stuck_match': 1,   # one code, two matches: holds no seat
    'tournaments.py:force_vote': 1,
    'tournaments.py:forfeit_match': 4,
    'tournaments.py:signup': 1,
    'tournaments.py:unsignup': 2,
}

# The team routes' 409 answers, each with its refusal field: the store's conflict and the intake's seat that
# names no player. STATUS_409 and TRIPWIRE_409 count; this map names what each 409 says, so the store's 409
# moved onto another refusal (its 409 and 429 swapped) keeps both counts and is red here.
TEAM_409_FIELDS = {
    'team_evidence.py:store_team_record': [(409, 'team.conflict')],
    'main.py:_team_evidence_intake': [(409, 'not_ready')],
}


def team_409_fields(sources):
    """{"file:function": [(409, field), ...]} for the functions of TEAM_409_FIELDS, read in the syntax tree:
    a `TeamRefused(409, "<field>", ...)` and a `JSONResponse(status_code=409, content={"status": "<field>"})`."""
    out = {}
    for key in TEAM_409_FIELDS:
        rel, fn = key.split(":")
        tops = [n for n in ast.parse(sources[rel]).body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn]
        assert len(tops) == 1, (key, len(tops))
        got = []
        for n in ast.walk(tops[0]):
            if not isinstance(n, ast.Call):
                continue
            name = getattr(n.func, "id", None) or getattr(n.func, "attr", None)
            if name == "TeamRefused" and len(n.args) >= 2 and all(isinstance(a, ast.Constant) for a in n.args[:2]):
                got.append((n.args[0].value, n.args[1].value))
            elif name == "JSONResponse":
                kw = {k.arg: k.value for k in n.keywords}
                code, body = kw.get("status_code"), kw.get("content")
                if isinstance(code, ast.Constant) and isinstance(body, ast.Dict):
                    for k, v in zip(body.keys, body.values):
                        if isinstance(k, ast.Constant) and k.value in ("status", "detail") and isinstance(v, ast.Constant):
                            got.append((code.value, v.value))
        out[key] = sorted(p for p in got if p[0] == 409)
    return out


def test_b5_each_team_409_is_pinned_with_its_refusal_field():
    assert team_409_fields(api_sources()) == TEAM_409_FIELDS


def test_b5_the_team_409_pin_turns_red_on_a_swapped_status():
    """Control: the store's 409 and 429 swapped keeps STATUS_409 and TRIPWIRE_409 and is red here."""
    base = api_sources()
    src = base["team_evidence.py"]
    a, b = 'raise TeamRefused(409, "team.conflict", conflict)', 'raise TeamRefused(429, "team.rate")'
    assert src.count(a) == 1 and src.count(b) == 1
    swapped = dict(base, **{"team_evidence.py": src.replace(a, a.replace("409", "429")).replace(
        b, b.replace("429", "409"))})
    assert team_409_fields(swapped)["team_evidence.py:store_team_record"] == [(409, "team.rate")]
    assert _moved(tripwire_maps(swapped)[1], TRIPWIRE_409) == []

# The positions of the status parameter as the pinned framework's signatures
# give them (generated; test_b5_status_positions_come_from_the_pinned_framework).
FRAMEWORK_STATUS_POS = {
    'fastapi.HTTPException': 0,
    'fastapi.Response': 1,
    'fastapi.responses.HTMLResponse': 1,
    'fastapi.responses.JSONResponse': 1,
    'fastapi.responses.PlainTextResponse': 1,
    'fastapi.responses.Response': 1,
}

# The functions whose own parameter gives the words of a 409 they answer, each
# with its call sites (generated; see WORDS_409_HELP).
WORDS_409 = {
    'main.py:_asm_report_rules': 2,
    'main.py:_ffa_lobby_create_core': 2,
    'main.py:_ffa_lobby_enroll_caller': 3,
    'main.py:_ffa_lobby_join_core': 2,
    'main.py:_ffa_replay_echo': 2,
    'main.py:_invite_refuse_ended': 4,
    'main.py:_lobby_create_core': 2,
    'main.py:_lobby_enroll_caller': 3,
    'main.py:_lobby_join_core': 2,
    'main.py:_lobby_leave_impl': 2,
    'main.py:_pc_open_for._reject': 7,
    'main.py:_pc_trade_accept_recheck': 1,
    'main.py:_pc_trade_close_replay': 2,
    'main.py:_pc_trade_closed_answer': 2,
    'main.py:_pc_trade_gold_move': 1,
    'main.py:_pc_trade_propose_gold_gate': 1,
    'main.py:_qapply_gate': 3,
    # Two of the ten are submit_movement_evidence's: the refusal of the shared record check, which is never a
    # 409, and the route's own refusals, whose one 409 is the store's `conflict` (another record is stored for
    # this seat and game). Neither is a lease refusal, so neither goes into CENSUS.
    'main.py:_sev_refusal': 10,
    'main.py:_team_unfinished': 2,
    'main.py:ovt_queue_join': 0,
    'main.py:place_ffa_bet': 1,
    'main.py:queue_join': 0,
    'main.py:submit_ffa_match': 2,
    'main.py:submit_match': 0,
    'main.py:team_queue_join': 0,
}


# ── who takes or renews a lease: the census (source only) ────────────────
#
# THE READER: every statement of backend/api that writes queue_leases (the
# two that set expires_at: _lease_acquire's upsert and _lease_renew's update;
# and _lf_away_ping's two updates, which set away_pings and no window; the
# table's name with or without a schema before it, quoted or not), every
# reference that ApiTree resolves to one of the lease functions (under any
# name it is imported by), and every function, as (module file, qualified
# name), that reaches a writer through any chain of references (LEASE_REACH;
# a name the reader cannot resolve joins every function of that simple name,
# and a class reaches what its methods reach). Row: (count, the route or job
# that reaches it, WHO causes it, FROM WHERE a client up to v1.41.0 sends it,
# its window, its class). The helper's comment in main.py is written from
# these classes. THE TRIPWIRE: TRIPWIRE_LEASE, below.
LEASE_NAMES = ("_lease_acquire", "_lease_renew", "_lease_acquire_many", "_ranked_ingame_lease_renew")
LEASE_DEFS = frozenset(("def", "main.py", (n,)) for n in LEASE_NAMES)
LEASE_WRITE_RX = re.compile(
    r'\b(?:UPDATE(?:\s+ONLY)?|INSERT\s+INTO|MERGE\s+INTO|COPY)\s+'
    r'(?:(?:"[^"]+"|\w+)\s*\.\s*)?(?:"queue_leases"|queue_leases\b)', re.I)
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
    ("main.py", "_lf_away_ping", WRITES): (
        2, "GET /api/v1/presence/ping, every ping, through _lf_away_ping",
        "the holder's own request, for the seat its signed session names",
        "wherever a ping names no group, or another group than the lease's (adds one); "
        "inside the lease's own room during a battle, by its in_match ping (back to 0)",
        "none: it sets away_pings, never expires_at", C_WRITER),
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
    'main.py:_asm_apply_decision', 'main.py:_asm_assembly_work', 'main.py:_asm_connect_work',
    'main.py:_asm_leave_after', 'main.py:_asm_leave_plan', 'main.py:_asm_poll_step',
    'main.py:_asm_readmit_work', 'main.py:_asm_reform', 'main.py:_asm_reform_formation',
    'main.py:_ffa_assembly_verdict', 'main.py:_ffa_lobby_create_core',
    'main.py:_ffa_lobby_enroll_caller', 'main.py:_ffa_lobby_join_core', 'main.py:_ffa_lock_roster',
    'main.py:_ffa_queue_poll_inner', 'main.py:_invite_challenge_core', 'main.py:_invite_join_core',
    'main.py:_lease_acquire', 'main.py:_lease_acquire_many', 'main.py:_lease_renew',
    'main.py:_lf_away_ping',
    'main.py:_lobby_create_core', 'main.py:_lobby_create_impl', 'main.py:_lobby_enroll_caller',
    'main.py:_lobby_join_core', 'main.py:_lobby_join_impl', 'main.py:_lobby_state_impl',
    'main.py:_ranked_ingame_lease_renew', 'main.py:_rdm_claim',
    'main.py:_team_relock_existing_series', 'main.py:_team_resolve_live_family',
    'main.py:ffa_lobby_assembly', 'main.py:ffa_lobby_connect', 'main.py:ffa_lobby_create',
    'main.py:ffa_lobby_join', 'main.py:ffa_lobby_readmit', 'main.py:ffa_lobby_start',
    'main.py:ffa_queue_leave', 'main.py:ffa_queue_poll', 'main.py:invite_accept',
    'main.py:invite_send', 'main.py:ovt_lobby_create', 'main.py:ovt_lobby_join',
    'main.py:ovt_lobby_start', 'main.py:ovt_lobby_state', 'main.py:ovt_queue_poll',
    'main.py:ovt_series_continuation', 'main.py:presence_ping', 'main.py:queue_poll',
    'main.py:queue_ready', 'main.py:submit_match', 'main.py:team_lobby_create',
    'main.py:team_lobby_join', 'main.py:team_lobby_start', 'main.py:team_lobby_state',
    'main.py:team_queue_poll', 'main.py:team_series_continuation', 'main.py:update_live_points',
    'match_hold.py:match_hold_claim',
})


def lease_census(sources):
    """(rows, reach): rows counts (module, function, what) over the writers
    and the references the reader resolves to a lease function; reach is
    every "module:qualified name" from which a writer is reached through
    references (a call, or a function handed on as a value)."""
    tree = ApiTree(sources)
    rows = collections.Counter()
    edges = collections.defaultdict(set)
    writers = set()
    for rel, (owned, defs) in tree.mods.items():
        for q, d in defs.items():
            if len(q) > 1 and isinstance(defs[q[:-1]], ast.ClassDef):
                edges[(rel, q[:-1])].add((rel, q))
        for q, n in owned:
            where = ".".join(q) or "<module>"
            if isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, ast.Load):
                targets = tree.resolve_ref(rel, q, n)
                for t in targets & LEASE_DEFS:
                    rows[(rel, where, t[2][0])] += 1
                if q:
                    edges[(rel, q)] |= {(t[1], t[2]) for t in targets if t[0] == "def"}
            elif isinstance(n, ast.Constant) and isinstance(n.value, str) and LEASE_WRITE_RX.search(n.value):
                rows[(rel, where, WRITES)] += 1
                if q:
                    writers.add((rel, q))
    back = collections.defaultdict(set)
    for f, ts in edges.items():
        for t in ts:
            back[t].add(f)
    reach, todo = set(writers), list(writers)
    while todo:
        for f in back.get(todo.pop(), ()):
            if f not in reach:
                reach.add(f)
                todo.append(f)
    return rows, frozenset("%s:%s" % (r, ".".join(q)) for r, q in reach)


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


def _writes(*fns):
    return [(("zz_planted.py", "_planted_" + f, WRITES), 1) for f in fns]


def _reach(*fns):
    return ["zz_planted.py:_planted_" + f for f in fns]


def test_b5_every_lease_writer_and_caller_is_in_the_census():
    assert _lease_problems(api_sources()) == [], LEASE_HELP
    classes = {C_WRITER, C_PING, C_OWN, C_OTHER, C_LOCK, C_SEAT, C_RANKED}
    for key, row in LEASE_WRITERS.items():
        assert len(row) == 6 and set(row[5].split("; ")) <= classes, key


def test_b5_the_lease_census_turns_red_on_a_new_taker():
    """Round ovt-s1-r1's plants, each in its own function of a new module: a
    new call of _lease_acquire, a new writer statement, a function handed on
    as a value; and a new caller of a function that reaches a writer."""
    base = api_sources()
    planted = dict(base, **{"zz_planted.py": (
        "async def _planted_call(db, pid):\n"
        "    await _lease_acquire(db, pid, 'ovt', None, LEASE_TTL_INGAME)\n\n\n"
        "async def _planted_write(db, pid):\n"
        "    await db.execute(text(\"UPDATE queue_leases SET expires_at = NOW() WHERE player_id = :p\"),"
        " {'p': pid})\n\n\n"
        "async def _planted_value(db, pid):\n    return _lease_renew\n")})
    assert _lease_problems(planted) == [
        ("rows", [(("zz_planted.py", "_planted_call", "_lease_acquire"), 1),
                  (("zz_planted.py", "_planted_value", "_lease_renew"), 1)] + _writes("write"), []),
        ("reach", _reach("call", "value", "write"), [])]
    planted = dict(base)
    planted["match_hold.py"] = base["match_hold.py"] + (
        "\n\nasync def _planted_take(db, pid):\n    return await _lobby_enroll_caller(db, 'ovt', pid, None, None)\n")
    assert _lease_problems(planted) == [("reach", ["match_hold.py:_planted_take"], [])]


def test_b5_lease_reader_m1_a_schema_before_the_table():
    """Round ovt-s1-r2, M1: `UPDATE public.queue_leases SET expires_at=...`
    in a new function; and its kin, each red by the reader: the names quoted,
    an INSERT with a schema, UPDATE ONLY, and the order's form of the name
    split over two adjacent literals (the parser joins them into one string,
    so the reader sees it and the tripwire, by design, does not)."""
    planted = dict(api_sources(), **{"zz_planted.py": (
        "async def _planted_schema(db):\n"
        "    await db.execute(text(\"UPDATE public.queue_leases SET expires_at=NOW() WHERE player_id = :p\"))\n\n\n"
        "async def _planted_quoted(db):\n"
        "    await db.execute(text('UPDATE \"public\".\"queue_leases\" SET expires_at = NOW()'))\n\n\n"
        "async def _planted_insert(db):\n"
        "    await db.execute(text(\"INSERT INTO public.queue_leases (player_id) VALUES (:p)\"))\n\n\n"
        "async def _planted_only(db):\n"
        "    await db.execute(text(\"UPDATE ONLY queue_leases SET expires_at = NOW()\"))\n\n\n"
        "async def _planted_adjacent(db):\n"
        "    await db.execute(text(\"UPDATE queue_\" \"leases SET expires_at = NOW()\"))\n")})
    assert _lease_problems(planted) == [
        ("rows", _writes("adjacent", "insert", "only", "quoted", "schema"), []),
        ("reach", _reach("adjacent", "insert", "only", "quoted", "schema"), [])]
    assert tripwire_maps(planted)[0]["zz_planted.py"] == 4


def test_b5_lease_reader_m1b_a_lease_function_imported_under_another_name():
    """Round ovt-s1-r2, M1b: `from main import _lease_acquire as take` in
    another module and a call take(...); and its kin, each red by the reader:
    the module imported under another name, and a function-level import
    under another name."""
    planted = dict(api_sources(), **{"zz_planted.py": (
        "import main as _m\n"
        "from main import _lease_acquire as take\n\n\n"
        "async def _planted_alias(db, pid):\n    await take(db, pid, 'ovt', None, 900)\n\n\n"
        "async def _planted_module(db, pid):\n    await _m._lease_renew(db, pid, 900)\n\n\n"
        "async def _planted_local(db, pid):\n"
        "    from main import _lease_acquire_many as grab\n"
        "    await grab(db, [pid], 'ovt', None, 900)\n")})
    assert _lease_problems(planted) == [
        ("rows", [(("zz_planted.py", "_planted_alias", "_lease_acquire"), 1),
                  (("zz_planted.py", "_planted_local", "_lease_acquire_many"), 1),
                  (("zz_planted.py", "_planted_module", "_lease_renew"), 1)], []),
        ("reach", _reach("alias", "local", "module"), [])]


def test_b5_lease_reader_m2_a_new_function_of_an_existing_simple_name():
    """Round ovt-s1-r2, M2: a new presence_ping in match_hold.py that calls
    _lobby_enroll_caller; main.py's presence_ping already reaches a writer,
    and the reach set's nodes are (module, qualified name), so the new one
    is a node of its own; and its kin, a method of that simple name."""
    base = api_sources()
    planted = dict(base)
    planted["match_hold.py"] = base["match_hold.py"] + (
        "\n\nasync def presence_ping(db, pid):\n"
        "    return await _lobby_enroll_caller(db, 'ovt', pid, None, None)\n\n\n"
        "class _PlantedSeat:\n"
        "    async def presence_ping(self, db, pid):\n"
        "        return await _lobby_enroll_caller(db, 'ovt', pid, None, None)\n")
    assert _lease_problems(planted) == [
        ("reach", ["match_hold.py:_PlantedSeat", "match_hold.py:_PlantedSeat.presence_ping",
                   "match_hold.py:presence_ping"], [])]


# ── the tripwire under both censuses: tokens, counted by file ────────────
#
# It resolves nothing. Python's tokenize over every file of backend/api
# (a comment is its own token and is left out; a docstring is a string and
# counts). TRIPWIRE_LEASE: in STRING tokens (and an f-string's literal
# parts), occurrences as a word of queue_leases and of each lease function's
# name; and NAME tokens equal to a lease function. TRIPWIRE_409: NUMBER
# tokens equal to 409, and NAME tokens that hold 409 or CONFLICT. A new
# writer, call or 409 that leaves such a token in its own lines moves a
# count, whether the reader sees it or not.
#
# WHAT NEITHER LAYER SEES (each planted in test_b5_what_neither_layer_sees
# and asserted NOT seen, so these sentences stay as wide as the code):
#   - a status, a table name or a lease function's name computed at run time
#     so that it leaves none of those tokens: int("409"),
#     "queue_" + "leases", getattr(main, "_lease_" + "acquire");
#   - such a status handed in through **kwargs or out of a mapping;
#   - a new call of a helper whose default of 409 reaches its status place
#     only through another name inside it (`s = status`): the helper's own
#     409 token is already counted, the new call leaves none.
# A statement built from a NAME that holds the lease table's name leaves the
# table's token once, where the name is bound (no name holds it today): see
# TRIPWIRE_HELP.
#
# Measured again, with every literal of both censuses, by the tool
# ai-collab/ovt-leave-1127/s1/measure_censuses.py (read-only on the tree; its
# command line is in that folder's hand-backs).
LEASE_WORD = re.compile(r"\bqueue_leases\b")
LEASE_NAME_WORD = re.compile(r"\b(?:%s)\b" % "|".join(LEASE_NAMES))
_STRING_TOKENS = {tokenize.STRING} | (
    {tokenize.FSTRING_MIDDLE} if hasattr(tokenize, "FSTRING_MIDDLE") else set())


def _number(s):
    try:
        v = ast.literal_eval(s)
    except (ValueError, SyntaxError):
        return None
    return v if type(v) in (int, float) else None


def tripwire_maps(sources):
    """(lease, status): {file: count} each, files with none left out."""
    lease, status = collections.Counter(), collections.Counter()
    for rel, src in sources.items():
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type in _STRING_TOKENS:
                lease[rel] += len(LEASE_WORD.findall(tok.string)) + len(LEASE_NAME_WORD.findall(tok.string))
            elif tok.type == tokenize.NAME:
                lease[rel] += tok.string in LEASE_NAMES
                status[rel] += "409" in tok.string or "CONFLICT" in tok.string
            elif tok.type == tokenize.NUMBER:
                status[rel] += _number(tok.string) == 409
    return dict(+lease), dict(+status)


TRIPWIRE_HELP = (
    "A token a lease writer or a 409 leaves moved in a file: (file, pinned, now) below. "
    "Read the new occurrence and place it in the reader's census (LEASE_WRITERS and "
    "LEASE_REACH, or STATUS_409 and WORDS_409; widen the reader if it does not see the form). "
    "When the new occurrence is a NAME bound to the lease table's name, every statement built "
    "from that name is a writer the reader will not see: count each by hand in LEASE_WRITERS. "
    "Then measure both maps again with ai-collab/ovt-leave-1127/s1/measure_censuses.py and pin "
    "them with the commit they were measured at.")


def _moved(got, want):
    return sorted((f, want.get(f, 0), got.get(f, 0)) for f in set(got) | set(want)
                  if got.get(f, 0) != want.get(f, 0))


TRIPWIRE_AT = 'b804456f4576c0eef660238e4aae88c55a4e5351 with its backend pins commit (backend/api tree 3c84fce35a68587275830c82a78c4d726a39983d)'
TRIPWIRE_LEASE = {
    # 98 = the 94 of that commit, the two statements of _left_room_free (a read
    # and a DELETE of the caller's own row) and two words in queues_escape: the
    # grant function named in its docstring, and the SELECT behind its log line.
    # No lease is taken or renewed by any of the four.
    # 101 = 98, the minute sweep's DELETE, which names the table twice now, and the two statements
    # of a free-for-all member's deletion: a read that locks the leases that go, and the DELETE of
    # them. No lease is taken or renewed by the three.
    # 100 = 101 less the two statements of _left_room_free, which small batch 2 takes out (it was switched off), and one
    # read in _ovt_join_roster: does the seat of this series still stand. No lease is taken or renewed by it.
    # 100 again with small batch 3: the lock of a free-for-all lobby in _ffa_queue_poll_inner is gone, with its call of
    # _lease_acquire_many and the read of the players it could take; the DELETE of _lease_release_pruned names the
    # table twice. No lease is taken or renewed by that one.
    'main.py': 100,
    'match_hold.py': 2,
}
TRIPWIRE_409 = {
    'admin_cheat_tab.py': 2,
    'admin_evidence.py': 1,
    'auto_logs.py': 1,
    'card_evidence.py': 1,
    'combat_evidence.py': 1,
    'identity_clock_evidence.py': 1,
    # 279 = 276 and three refusals of submit_match that hold no seat, each in
    # its row of STATUS_409: two for a room of others, one for a banned sitting.
    # 280 = 279 and the odds a player saw and that fell before the bet (_refuse_lower_odds): no held seat.
    # 282 = 280 and two of set 5, neither a held seat: _team_evidence_intake (a seat that names no
    # player) and submit_movement_evidence (another record is stored for this seat and game).
    # 283 = 282 and a reversal that an uncovered stake ends (_reversal_refused): no held seat.
    # 284 = 283 and the ban that a stake on a tournament's series refuses (_ban_void_apply): no held seat.
    # 286 = 284 and two of small batch 2: a ban to change that is not there (_apply_ban_core), an invite to a
    # closed lobby (_invite_look). No held seat.
    # 290 = 286 and small batch 3: - 3 of ffa_queue_join, which is closed; + 2 each of _team_unfinished and of submit_match for a game
    # that nobody finished; + 1 each of place_ffa_bet, artist_gift and artist_submit_cosmetic_frame. No held seat.
    'main.py': 290,
    'movement_evidence.py': 1,
    'player_report_rules.py': 2,
    'player_reports.py': 1,
    'seat_evidence.py': 1,
    'team_evidence.py': 2,
    'tournament_noshow.py': 3,   # two refusals, and _actor asks one that it hands on
    'tournament_stuck.py': 1,
    'tournaments.py': 8,
}


def test_b5_the_tripwire_maps_read_as_pinned():
    lease, status = tripwire_maps(api_sources())
    assert _moved(lease, TRIPWIRE_LEASE) == [], (TRIPWIRE_HELP, "lease", _moved(lease, TRIPWIRE_LEASE))
    assert _moved(status, TRIPWIRE_409) == [], (TRIPWIRE_HELP, "409", _moved(status, TRIPWIRE_409))


def test_b5_a_comment_moves_neither_tripwire_map():
    """Control: a comment naming the table, the number and the names, in an
    existing module and in a new one, moves neither map."""
    base = api_sources()
    planted = dict(base, **{"zz_planted.py": "# UPDATE queue_leases SET 409 _lease_renew CONFLICT\n"})
    planted["match_hold.py"] = base["match_hold.py"] + (
        "\n# queue_leases 409 _lease_acquire HTTP_409_CONFLICT status_code=409\n")
    assert tripwire_maps(planted) == (TRIPWIRE_LEASE, TRIPWIRE_409)


def test_b5_lease_tripwire_alone_sees_a_writer_the_reader_does_not():
    """The statement's verb and table in two literals joined by `+`: the
    reader does not fold it, by design; the string that holds the table's
    name moves TRIPWIRE_LEASE. (The order's form, two ADJACENT literals, is
    joined by the parser and seen by the reader: see the M1 test.)"""
    planted = dict(api_sources(), **{"zz_planted.py": (
        "async def _planted_split(db, pid):\n"
        "    await db.execute(text(\"UPDATE \" + \"queue_leases SET expires_at = NOW() WHERE player_id = :p\"),"
        " {'p': pid})\n")})
    assert _lease_problems(planted) == []
    lease, status = tripwire_maps(planted)
    assert _moved(lease, TRIPWIRE_LEASE) == [("zz_planted.py", 0, 1)]
    assert status == TRIPWIRE_409


def test_b5_409_tripwire_alone_sees_a_status_the_reader_does_not():
    """A status read out of a mapping: the reader resolves names, not
    subscripts, by design; the NUMBER token moves TRIPWIRE_409. (The order's
    form, a constant of another module under a new name, is resolved by the
    reader: see the M3 test.)"""
    planted = dict(api_sources(), **{"zz_planted.py": (
        "from fastapi import HTTPException\n"
        "_PLANT_CODES = {\"held\": 409}\n\n\n"
        "async def _planted_mapped(db):\n    raise HTTPException(_PLANT_CODES[\"held\"], \"x\")\n")})
    assert _409_problems(answers_409(planted)) == []
    lease, status = tripwire_maps(planted)
    assert _moved(status, TRIPWIRE_409) == [("zz_planted.py", 0, 1)]
    assert lease == TRIPWIRE_LEASE


def test_b5_lease_tripwire_sees_a_lease_function_named_in_a_string():
    """ADD 1 D: a lookup by the whole name in a string: the reader does not
    resolve it, by design; the string moves TRIPWIRE_LEASE by one."""
    planted = dict(api_sources(), **{"zz_planted.py": (
        "import main\n\n\n"
        "async def _planted_lookup(db, pid):\n"
        "    await getattr(main, \"_lease_acquire\")(db, pid, 'ovt', None, 900)\n")})
    assert _lease_problems(planted) == []
    lease, status = tripwire_maps(planted)
    assert _moved(lease, TRIPWIRE_LEASE) == [("zz_planted.py", 0, 1)]
    assert status == TRIPWIRE_409


def test_b5_what_neither_layer_sees():
    """The declared blind forms (see the tripwire's comment), each asserted
    NOT seen by either layer: a status, a table name and a lease function's
    name computed at run time; such a status through **kwargs and out of a
    mapping; a new call of a helper whose default of 409 reaches its status
    only through another name (the helper planted first as the base, so its
    own 409 token is already counted)."""
    base = api_sources()
    planted = dict(base, **{"zz_planted.py": (
        "import main\n"
        "from fastapi import HTTPException\n\n\n"
        "async def _planted_status(db):\n    raise HTTPException(int(\"409\"), \"x\")\n\n\n"
        "async def _planted_kwargs(db):\n    raise HTTPException(**{\"status_code\": int(\"409\")})\n\n\n"
        "async def _planted_mapping(db, codes):\n"
        "    raise HTTPException(codes[\"held\"], \"x\")\n\n\n"
        "async def _planted_write(db):\n"
        "    await db.execute(text(\"UPDATE \" + \"queue_\" + \"leases SET expires_at = NOW()\"))\n\n\n"
        "async def _planted_call(db, pid):\n"
        "    await getattr(main, \"_lease_\" + \"acquire\")(db, pid, 'ovt', None, 900)\n")})
    assert census_409(planted) == census_409(base)
    assert _lease_problems(planted) == []
    assert tripwire_maps(planted) == (TRIPWIRE_LEASE, TRIPWIRE_409)
    helper = dict(base, **{"zz_helper.py": (
        "from fastapi import HTTPException\n\n\n"
        "def _planted_indirect(code, status: int = 409):\n"
        "    s = status\n    raise HTTPException(s, code)\n")})
    caller = dict(helper, **{"zz_planted.py": (
        "from zz_helper import _planted_indirect\n\n\n"
        "async def _planted_new_call(db):\n    _planted_indirect(\"Leave this game first\")\n")})
    assert census_409(caller) == census_409(helper)
    assert tripwire_maps(caller) == tripwire_maps(helper)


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
    "\n        SELECT m.id\n        FROM tournament_matches m\n        JOIN tournaments t ON t.id = m.tournament_id\n        JOIN tournament_signups s\n          ON (s.id = m.p1_signup_id OR s.id = m.p2_signup_id)\n        WHERE t.status = 'running' AND t.kind = 'sync'\n          AND (m.status IN ('scheduled', 'ready') OR (m.status = 'noshow_ask' AND EXISTS (SELECT 1 FROM tournament_noshow_asks na WHERE na.match_id = m.id AND na.state = 'asking')))\n          AND s.player_id = ?\n        LIMIT 1",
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
# The two 2v2 queue joins are the record without the store of ranked_enabled (statement 8), which
# that join no longer makes; every other statement of theirs is as recorded.
B2_BASE_SITES = {
    "21233 queue join": (0, 1, 2, 3, 4, 5, 6, 7, 8, 4, 9, 6),
    "53465 team queue join": (0, 1, 2, 3, 4, 5, 6, 4, 9, 6),
    "53486 team queue join": (0, 1, 2, 3, 4, 5, 6, 4, 9, 6, 10, 4, 9, 6),
    "57909 ovt queue join": (0, 1, 2, 4, 9, 6),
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


# The seconds a planted lease must keep its minute after the plant. The code
# reads the clock itself: the wait text's query (main._HELD_SEAT_LEASE_SQL,
# `expires_at - clock_timestamp()`), run inside main._held_seat_refusal, reads
# what is left at ITS OWN moment, which comes after refusal() has taken a
# snapshot and run the base twin's whole call; main._held_seat_minutes then
# rounds UP what that read returned. A lease planted with L whole seconds left answers
# ceil(L / 60) for only _minute_kept(L) seconds after the plant, and one
# minute less after that. Twenty and not more: the edge case that answers 9
# from 8 min 20 s must stay below half a minute over its whole minutes, so
# that only rounding UP answers 9.
PLANT_MARGIN_S = 20


def _minute_kept(left):
    """The seconds a lease with `left` (whole, above 0) seconds left keeps
    its rounded-up minute: ((L - 1) mod 60) + 1."""
    return (left - 1) % 60 + 1


class ThinPlantRefused(Exception):
    """game_lease's refusal of a thin plant. Not an AssertionError, so no
    `except AssertionError` of this file (red, red_because, pytest.raises)
    can take a plant's refusal for a mutant's red: it stops the test."""


def _refuse_thin_plant(window, shift):
    """Raise ThinPlantRefused when a lease planted with `window - shift`
    seconds left would keep its minute under PLANT_MARGIN_S seconds."""
    left = window - shift
    if left > 0 and _minute_kept(left) < PLANT_MARGIN_S:
        raise ThinPlantRefused(
            "thin plant: L %s s left keeps its minute for m %s s, under PLANT_MARGIN_S %d"
            % (left, _minute_kept(left), PLANT_MARGIN_S))


async def game_lease(env, p, mode, gid, ttl=None, *, shift=0, renew=False):
    """The caller's lease, built by the code's own acquire (and renew) with
    the code's own constants; `shift` seconds then move all three stamps
    back together, so the window stays the one the code set. A plant whose
    minute would not last PLANT_MARGIN_S seconds is refused before anything
    is written; a lapsed plant (no time left) has no minute to keep."""
    ttl = main.LEASE_TTL_ASSEMBLY if ttl is None else ttl
    _refuse_thin_plant(main.LEASE_TTL_INGAME if renew else ttl, shift)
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
    req = main._OvtQueueJoinReq(steam_id=p.sid, display_name=p.name)
    return lambda db: main.ovt_queue_join(req, Req(p.sid), db)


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
        await sc_ovt_create_locked(env, shift=400, want=9)      # 500 s: 8 min 20 s rounds up
        await sc_ovt_create_locked(env, shift=0, want=15)       # the full window, no parenthesis
    inv_pg.case(monkeypatch, body, prefix="hsw_edge")


CROSS_SITES = (
    # (census line, call builder, the caller's lease mode, shift, minutes)
    ("21233 queue join", lambda env, p: _queue_join("ranked", p), "ovt", 0, 15),
    ("53465 team queue join", lambda env, p: _queue_join("team", p), "ovt", 61, 14),
    ("57909 ovt queue join", lambda env, p: _queue_join("ovt", p), "team", 121, 13),  # 779 s left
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


def _planters(tree):
    """{name: (positional index of `shift` or None, its default node)}:
    game_lease, and every function of this file that takes a `shift`
    parameter and passes it on to a planter (to a fixed point)."""
    defs = {d.name: d for d in ast.walk(tree)
            if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef))}
    names = {"game_lease"}
    while True:
        more = set()
        for name, d in defs.items():
            if name in names:
                continue
            a = d.args
            if "shift" not in [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]:
                continue
            for c in ast.walk(d):
                if (isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id in names
                        and any(isinstance(v, ast.Name) and v.id == "shift"
                                for v in list(c.args) + [k.value for k in c.keywords])):
                    more.add(name)
        if not more:
            break
        names |= more
    out = {}
    for name in names:
        a = defs[name].args
        pos = [x.arg for x in a.posonlyargs + a.args]
        if "shift" in pos:
            i = pos.index("shift")
            k = i - (len(pos) - len(a.defaults))
            out[name] = (i, a.defaults[k] if k >= 0 else None)
        else:
            j = [x.arg for x in a.kwonlyargs].index("shift")
            out[name] = (None, a.kw_defaults[j])
    return out


def _planted_shifts(tree, planters):
    """Every shift this file plants, as (line, planter, value node or None
    for the default): the planter's own calls, and calls that hand a planter
    on with its arguments (red(sc_ovt_create_locked, env, ...)), keyword or
    position."""
    out = []
    for c in ast.walk(tree):
        if not isinstance(c, ast.Call):
            continue
        handed = [j for j, x in enumerate(c.args) if isinstance(x, ast.Name) and x.id in planters]
        if isinstance(c.func, ast.Name) and c.func.id in planters:
            name, args = c.func.id, list(c.args)
        elif handed:
            # red(scenario, *a) and red_because(needle, scenario, *a) call
            # the planter with the arguments after it
            name, args = c.args[handed[0]].id, list(c.args[handed[0] + 1:])
        else:
            continue
        i, _default = planters[name]
        kw = [k.value for k in c.keywords if k.arg == "shift"]
        if kw:
            out.append((c.lineno, name, kw[0]))
        elif i is not None and any(isinstance(x, ast.Starred) for x in args[:i + 1]):
            out.append((c.lineno, name, args[[isinstance(x, ast.Starred) for x in args].index(True)]))
        elif i is not None and len(args) > i:
            out.append((c.lineno, name, args[i]))
        else:
            out.append((c.lineno, name, None))
    return out


# Shifts of this file that are not integer literals, by their source text:
# the two that pass a shift on and the three lapsed plants. A new one is
# judged here, by hand.
PLANTED_SHIFT_EXPRESSIONS = sorted(
    ["shift", "shift"] + ["main.LEASE_TTL_ASSEMBLY + 60"] * 3)
PLANTED_SHIFT_LITERALS = 15     # integer literals read: 13 in calls and the 2 defaults


def test_a_thin_plant_is_refused_by_its_own_class():
    """The plant's refusal is not an AssertionError, so red() and every
    `except AssertionError` of this file let it through; a thin value raises
    it and a kept one does not; game_lease refuses before it writes."""
    assert not issubclass(ThinPlantRefused, AssertionError)
    with pytest.raises(ThinPlantRefused, match=r"L 721 s left keeps its minute for m 1 s"):
        _refuse_thin_plant(900, 179)
    assert _refuse_thin_plant(900, 121) is None
    assert _refuse_thin_plant(900, 960) is None        # lapsed: no minute to keep
    src = inspect.getsource(game_lease)
    assert -1 < src.find("_refuse_thin_plant(") < src.find("env.sm()"), src


def test_every_planted_lease_keeps_its_minute_for_the_margin():
    """No database, so a static stream refuses a thin plant too: the margin
    function pinned; every cross site keeps its minute PLANT_MARGIN_S seconds
    and its want is the code's own minutes at the plant and PLANT_MARGIN_S - 1
    seconds after it; every shift this file plants, read by ast from each
    planter's calls and the calls that hand a planter on (keyword or
    position) and from each planter's default, keeps its minute
    against the assembly window when it is a literal, and the rest are
    pinned by their text."""
    pins = {721: 1, 485: 5, 779: 59, 500: 20, 900: 60, 60: 60}
    assert {left: _minute_kept(left) for left in pins} == pins
    window = main.LEASE_TTL_ASSEMBLY
    assert window == 900, window
    thin = []
    for name, _build, _mode, shift, want in CROSS_SITES:
        left = window - shift
        if _minute_kept(left) < PLANT_MARGIN_S:
            thin.append((name, "shift", shift, "L", left, "m", _minute_kept(left)))
            continue
        got = (main._held_seat_minutes(left, window),
               main._held_seat_minutes(left - PLANT_MARGIN_S + 1, window))
        assert got == (want, want), (name, left, want, got)
    with open(__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    planters = _planters(tree)
    assert {"game_lease", "sc_ovt_create_locked"} <= set(planters), planters
    readings = [(planters[n][1].lineno, n + " default", planters[n][1]) for n in sorted(planters)]
    readings += [r for r in _planted_shifts(tree, planters) if r[2] is not None]
    literals, others = [], []
    for line, name, node in readings:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            literals.append((line, name, node.value))
            left = window - node.value
            if left > 0 and _minute_kept(left) < PLANT_MARGIN_S:
                thin.append(("line", line, name, "shift", node.value, "L", left, "m", _minute_kept(left)))
        else:
            others.append(ast.unparse(node))
    assert not thin, thin
    assert len(literals) == PLANTED_SHIFT_LITERALS, literals
    assert sorted(others) == PLANTED_SHIFT_EXPRESSIONS, others


# Exact values of the code's rounding, no clock: what is left rounds UP even a
# microsecond over a whole minute, never to 0, and never above the window taken
# in whole seconds. The plants above sit 20 s or more over a minute, so these
# pins are what holds "up, not to the nearest and not only when well over".
HELD_SEAT_MINUTES_PINS = (
    # (left seconds, window seconds, minutes)
    (900, 900, 15), (840.000001, 900, 15), (840, 900, 14),
    (721, 900, 13), (720.000001, 900, 13), (720, 900, 12),
    (485, 900, 9), (480, 900, 8),
    (60.000001, 900, 2), (60, 900, 1), (0.2, 900, 1), (0, 900, 1),
    (960, 900, 15), (960, 900.000004, 15),
)


def test_held_seat_minutes_exact_pins():
    wrong = [(left, window, want, main._held_seat_minutes(left, window))
             for left, window, want in HELD_SEAT_MINUTES_PINS
             if main._held_seat_minutes(left, window) != want]
    assert not wrong, ("(left, window, want, got)", wrong)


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


# The kept seat: a hold of the caller's 1v2 or 2v2 seat that waits for him. The
# button does not end a hold, so the answer is another sentence, and K is the
# time to the hold's end: held_until or, once bound and not entered, the bind
# plus the entry bound, whichever is sooner. A hold that is closed, past that
# end, entered, or another player's gives the minutes' sentence.

KEPT = "%s. Your seat there is still kept for you: rejoin it, or try again in about %d min."
KEPT_LINE = "[HELD-SEAT] kept mode=%s minutes=%d"
KEPT_CASES = {
    # what: (seconds to held_until, seconds since the bind, entered, closed, his own, K or None)
    "waiting": (100, None, False, False, True, 2),
    "bound, not entered": (100, 10, False, False, True, 1),
    "bound longer than the entry bound": (100, 61, False, False, True, None),
    "past its end": (-5, None, False, False, True, None),
    "entered": (100, 10, True, False, True, None),
    "closed": (100, None, False, True, True, None),
    "another player's": (100, None, False, False, False, None),
}


async def seat_hold(env, p, mode, sid, until, bound, entered, closed):
    """A row of match_seat_holds for `p`'s seat of series `sid`, with its game."""
    opener = await env.player()
    room = "%s_%s" % (mode, uuid.uuid4().hex[:10])
    game = await env.conn.fetchval(
        "INSERT INTO match_games (mode, series_id, room_name, seq) VALUES ($1, $2, $3, 1) RETURNING id",
        mode, sid, room)
    await env.conn.execute(
        "INSERT INTO match_seat_holds (mode, room_name, series_id, game_id, player_id, n, slot, team,"
        "        opener_player_id, held_anchor_at, held_at, held_until, bound_at, entered_at,"
        "        closed_at, closed_reason)"
        " VALUES ($1, $2, $3, $4, $5, 1, 1, 1, $6,"
        "         clock_timestamp() - INTERVAL '10 minutes', clock_timestamp() - INTERVAL '10 minutes',"
        "         clock_timestamp() + make_interval(secs => $7),"
        "         clock_timestamp() - make_interval(secs => $8),"
        "         CASE WHEN $9 THEN clock_timestamp() END,"
        "         CASE WHEN $10 THEN clock_timestamp() END, CASE WHEN $10 THEN 'lapsed' END)",
        mode, room, sid, game, p.id, opener.id, float(until),
        None if bound is None else float(bound), entered, closed)


async def sc_kept_seat(env, what, mode="ovt"):
    until, bound, entered, closed, own, k = KEPT_CASES[what]
    p = await env.player(_marked_name())
    sid = uuid.uuid4()
    await game_lease(env, p, mode, sid)
    await seat_hold(env, p if own else await env.player(), mode, sid, until, bound, entered, closed)
    with main_lines() as lines:
        await refusal(env, "21233 queue join", _queue_join("ranked", p), OLD_CROSS,
                      waits(CROSS, M_INGAME) if k is None else KEPT % (CROSS, k))
    want = HELD_LINE % (mode, M_INGAME) if k is None else KEPT_LINE % (mode, k)
    assert held_lines(lines) == [want], (what, lines)
    no_identity(what, lines, p)


def test_the_kept_seat_is_named_with_the_rest_of_its_hold(monkeypatch):
    assert main._match_hold.ENTRY_BOUND_S == 60

    async def body(env):
        for what in KEPT_CASES:
            await sc_kept_seat(env, what)
        await sc_kept_seat(env, "waiting", "team")
    inv_pg.case(monkeypatch, body, prefix="hsw_kseat")


ENTRY_BOUND_RX = re.compile(r"h\.bound_at \+ make_interval\(secs => CAST\((\$\d+) AS integer\)\)")
KEPT_MUTANTS = (
    # (rule taken out, old, new, the case that turns red)
    ("the entry bound", ENTRY_BOUND_RX, r"h.held_until + make_interval(secs => CAST(\1 AS integer))",
     "bound longer than the entry bound"),
    ("a closed hold does not count", "AND h.closed_at IS NULL", "", "closed"),
    ("an entered hold does not count", "AND h.entered_at IS NULL", "", "entered"),
    ("his own hold", "h.player_id = l.player_id", "h.player_id IS NOT NULL", "another player's"),
)


def test_the_kept_seat_mutants_each_red_with_control_green(monkeypatch):
    async def body(env):
        for rule, old, new, what in KEPT_MUTANTS:
            with env.rewriting(old, new, where="AS window_s") as hits:
                assert await red_because("still kept for you", sc_kept_seat, env, what), ("not red", rule)
            assert hits, ("the mutant reached no statement", rule)
            await env.conn.execute("DELETE FROM match_seat_holds")
            await sc_kept_seat(env, what)                            # control
            await env.conn.execute("DELETE FROM match_seat_holds")
        for rule, old, new, what in (
                ("the kept seat's sentence", 'if row["held_s"] is not None and row["held_s"] > 0:',
                 "if False:", "waiting"),
                ("a hold past its end does not count", ' and row["held_s"] > 0:', ":", "past its end")):
            mutant = _mutant_fn("_held_seat_refusal", old, new)
            with pytest.MonkeyPatch.context() as m:
                m.setattr(main, "_held_seat_refusal", mutant)
                assert await red_because("still kept for you", sc_kept_seat, env, what), ("not red", rule)
            await sc_kept_seat(env, what)                            # control
    inv_pg.case(monkeypatch, body, prefix="hsw_kmut")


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

        # M2: rounded down (500 s left must say 9; rounded down it says 8).
        floor = _mutant_fn("_held_seat_minutes", "n = max(1, math.ceil(", "n = max(1, math.floor(")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_held_seat_minutes", floor)
            assert await red(sc_ovt_create_locked, env, 400, 9), "M2 not red"
        await sc_ovt_create_locked(env, 400, 9)                  # control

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
