"""QCLOSE-1, the pure half (design D11): the stored in-match hold, with no
database.

The hold is SQL that every closer of design D1 carries in its own status
statement. This file evaluates the product's own fragments: each module
constant (main._QCLOSE_HELD_*, and the writer's throttle in
main._QCLOSE_STAMP_*_SQL) is translated token by token into a Python
expression and evaluated by a small three-valued evaluator below (NULL is
None; AND, OR and NOT follow SQL's rules; GREATEST and LEAST skip NULLs as
PostgreSQL does; integer division truncates). A token the translator does not
know leaves SQL text behind and the parse fails, so the evaluator never
guesses. The clock is an argument (NOW); time.monotonic is patched where the
process's own memory is read.

Every mutant below is run in this file's form: the product's text (a
fragment, or a function's source) is changed in a copy, the copy is used, and
the case's own check is shown to FAIL on it, beside its control on the
unchanged product, which passes. The database half is test_qclose1_pg.py.

All ids and times are invented.
"""

import ast
import asyncio
import copy
import datetime as _dt
import inspect
import os
import re
import sys
import textwrap
import types
from fractions import Fraction

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import main  # noqa: E402

UTC = _dt.timezone.utc
NOW = _dt.datetime(2031, 3, 4, 5, 6, 7, tzinfo=UTC)


def ago(minutes=0.0, seconds=0.0):
    return NOW - _dt.timedelta(minutes=minutes, seconds=seconds)


# -- the translator and the three-valued evaluator ---------------------------

_ANCHOR_SUB = re.compile(r"\(SELECT MAX\(qcm\.\w+\) FROM \w+ qcm WHERE qcm\.\w+ = (\w+)\.id\)")


def to_py(sql, qual):
    """The SQL fragment as a Python expression over names COL_<column>,
    LAST_GAME (the anchor's subquery) and NOW."""
    s = " ".join(sql.split())
    subs = _ANCHOR_SUB.findall(s)
    assert all(q == qual for q in subs), (subs, qual)
    s = _ANCHOR_SUB.sub("LAST_GAME", s)
    s = re.sub(r"\b%s\.(\w+)" % re.escape(qual), r"COL_\1", s)
    s = re.sub(r"(?<![\w.])(last_in_match_at|live_points_at|created_at|room_issued_at"
               r"|dc_fallback_at|player_count|score_target)\b", r"COL_\1", s)
    s = s.replace("clock_timestamp()", "NOW")
    s = s.replace("make_interval(mins => ", "MINS(").replace("make_interval(secs => ", "SECS(")
    s = re.sub(r"(COL_\w+) IS NULL", r"ISNULL(\1)", s)
    s = re.sub(r"\bAND\b", "and", s)
    s = re.sub(r"\bOR\b", "or", s)
    s = re.sub(r"\bNOT\b", "not", s)
    s = re.sub(r"\bFALSE\b", "False", s)
    s = re.sub(r"\bTRUE\b", "True", s)
    return s


def _ev(node, env):
    if isinstance(node, ast.Expression):
        return _ev(node.body, env)
    if isinstance(node, ast.BoolOp):
        vals = [_ev(v, env) for v in node.values]
        if isinstance(node.op, ast.And):
            if any(v is False for v in vals):
                return False
            return None if any(v is None for v in vals) else True
        if any(v is True for v in vals):
            return True
        return None if any(v is None for v in vals) else False
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        v = _ev(node.operand, env)
        return None if v is None else (not v)
    if isinstance(node, ast.Compare):
        assert len(node.ops) == 1, ast.dump(node)
        a, b = _ev(node.left, env), _ev(node.comparators[0], env)
        if a is None or b is None:
            return None
        op = node.ops[0]
        return {ast.Gt: a > b, ast.GtE: a >= b, ast.Lt: a < b, ast.LtE: a <= b,
                ast.Eq: a == b, ast.NotEq: a != b}[type(op)]
    if isinstance(node, ast.BinOp):
        a, b = _ev(node.left, env), _ev(node.right, env)
        if a is None or b is None:
            return None
        if isinstance(node.op, ast.Add):
            return a + b
        if isinstance(node.op, ast.Sub):
            return a - b
        if isinstance(node.op, ast.Mult):
            return a * b
        if isinstance(node.op, ast.Div):
            assert isinstance(a, int) and isinstance(b, int) and a >= 0 and b > 0, (a, b)
            return a // b
        raise AssertionError(ast.dump(node))
    if isinstance(node, ast.Call):
        name = node.func.id
        args = [_ev(a, env) for a in node.args]
        if name == "COALESCE":
            return next((a for a in args if a is not None), None)
        if name in ("GREATEST", "LEAST"):
            live = [a for a in args if a is not None]
            return (max if name == "GREATEST" else min)(live) if live else None
        if name == "MINS":
            return None if args[0] is None else _dt.timedelta(minutes=args[0])
        if name == "SECS":
            return None if args[0] is None else _dt.timedelta(seconds=args[0])
        if name == "ISNULL":
            return args[0] is None
        raise AssertionError("unknown function %s" % name)
    if isinstance(node, ast.Name):
        return env[node.id]
    if isinstance(node, ast.Constant):
        return node.value
    raise AssertionError("a node outside the evaluator: %s" % ast.dump(node))


def held(sql, qual, *, ping, created, last_game=None, players=5, target=5,
         room_issued=None, marker=None, now=NOW):
    env = {"NOW": now, "LAST_GAME": last_game,
           "COL_last_in_match_at": ping, "COL_live_points_at": ping,
           "COL_created_at": created, "COL_room_issued_at": room_issued,
           "COL_dc_fallback_at": marker, "COL_player_count": players,
           "COL_score_target": target}
    return _ev(ast.parse(to_py(sql, qual), mode="eval"), env)


FFA = (main._QCLOSE_HELD_FFA, "ffa_lobbies")


# -- D2, one case per row of its table ---------------------------------------
#
# Row 1 (a young process) is the in-memory veto, below. Rows 2 to 6 are the
# stored hold; "Member online" changes the closers' own predicates, not the
# hold, so rows 4 to 6 read "not held" here and close as today.

def test_d2_row2_game_recorded_ping_after_it_is_held():
    assert held(*FFA, ping=ago(2), last_game=ago(10), created=ago(60)) is True


def test_d2_row3_no_game_ping_after_creation_is_held():
    assert held(*FFA, ping=ago(2), created=ago(20)) is True


def test_d2_row4_ping_before_the_last_end_is_not_held():
    assert held(*FFA, ping=ago(12), last_game=ago(10), created=ago(60)) is False


def test_d2_row5_no_ping_is_not_held():
    assert held(*FFA, ping=None, created=ago(20)) is False
    assert held(*FFA, ping=None, last_game=ago(10), created=ago(60)) is False


def test_d2_row6_member_online_and_no_ping_after_the_anchor_is_not_held():
    assert held(*FFA, ping=ago(30), last_game=ago(10), created=ago(90)) is False


# -- the three edges D11 names (none held), each with its control ------------

def edge_equal_anchor(sql=FFA[0]):
    return held(sql, FFA[1], ping=ago(10), last_game=ago(10), created=ago(60))


def edge_ping_w_old(sql=FFA[0]):
    return held(sql, FFA[1], ping=ago(90), created=ago(120))


def edge_created_c_ago(sql=FFA[0]):
    return held(sql, FFA[1], ping=ago(1), created=ago(180))


def test_ping_equal_to_the_anchor_is_not_held():
    assert edge_equal_anchor() is False
    assert held(*FFA, ping=ago(10, -1), last_game=ago(10), created=ago(60)) is True


def test_a_ping_w_old_is_not_held():
    assert edge_ping_w_old() is False
    assert held(*FFA, ping=ago(89, 59), created=ago(120)) is True


def test_a_group_c_old_is_not_held():
    assert edge_created_c_ago() is False
    assert held(*FFA, ping=ago(1), created=ago(179, 59)) is True


# -- W and C exactly as D2 (B2) ----------------------------------------------

def _interval_minutes(sql, qual, which, players, target):
    """The minutes inside the W (which=0) or C (which=1) make_interval of an
    FFA fragment, evaluated."""
    s = to_py(sql, qual)
    calls = [n for n in ast.walk(ast.parse(s, mode="eval"))
             if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "MINS"]
    assert len(calls) == 2, s
    return _ev(calls[which].args[0], {"COL_player_count": players, "COL_score_target": target})


def _d2_w_c(p, t):
    """D2's W and C in minutes, exactly (the real ratio target/5 as a
    Fraction, never a float: 90 * 1.4 is 125.99999999999999 in floats)."""
    r = max(Fraction(1), Fraction(t, 5))
    return min(Fraction(300), max(90, 15 * p) * r), min(Fraction(360), 180 * r)


def _w_c_misses(sql, qual):
    """Every (players, target) of 2-10 x 3-10 where the fragment's W or C,
    evaluated as PostgreSQL divides integers (_ev truncates), is not D2's
    exact value."""
    out = []
    for p in range(2, 11):
        for t in range(3, 11):
            got = (_interval_minutes(sql, qual, 0, p, t), _interval_minutes(sql, qual, 1, p, t))
            if got != _d2_w_c(p, t):
                out.append((p, t, got, _d2_w_c(p, t)))
    return out


FFA_QUALS = [(main._QCLOSE_HELD_FFA, "ffa_lobbies"), (main._QCLOSE_HELD_FFA_L, "l")]


@pytest.mark.parametrize("qual_sql", FFA_QUALS)
def test_w_and_c_for_ffa_are_d2s_numbers(qual_sql):
    sql, qual = qual_sql
    assert _w_c_misses(sql, qual) == []


# The mutant: the target's GREATEST divided by 5 BEFORE the multiplication.
# Integer division then truncates (7 / 5 is 1), so W at players 2, target 7
# reads 90 instead of D2's 126.
_DIV_FIRST = (" * GREATEST(5, COALESCE({q}.score_target, 5)) / 5))",
              " * (GREATEST(5, COALESCE({q}.score_target, 5)) / 5)))")


@pytest.mark.parametrize("qual_sql", FFA_QUALS)
def test_w_with_the_division_first_mutant_is_red(qual_sql):
    sql, qual = qual_sql
    old, new = (s.format(q=qual) for s in _DIV_FIRST)
    assert sql.count(old) == 1, old                # the replaced text stands once
    assert _w_c_misses(sql, qual) == []            # control: the tip's statement
    misses = _w_c_misses(sql.replace(old, new), qual)
    print("RED division-first", qual, misses[:3])
    assert any(m[:2] == (2, 7) for m in misses), misses[:5]


def test_w_scales_with_players_and_target():
    # 10 players at first-to-10: W = 300 minutes, C = 360.
    assert held(*FFA, ping=ago(299), created=ago(330), players=10, target=10) is True
    assert held(*FFA, ping=ago(300), created=ago(330), players=10, target=10) is False
    # 7 at 7: W = 147, C = 252.
    assert held(*FFA, ping=ago(146), created=ago(200), players=7, target=7) is True
    assert held(*FFA, ping=ago(147), created=ago(200), players=7, target=7) is False
    assert held(*FFA, ping=ago(1), created=ago(252), players=7, target=7) is False


def test_the_sql_form_binds_no_text_into_an_interval_and_has_no_lateral():
    for name in ("_QCLOSE_HELD_FFA", "_QCLOSE_HELD_FFA_L", "_QCLOSE_HELD_TEAM",
                 "_QCLOSE_HELD_TEAM_TS", "_QCLOSE_HELD_TEAM_DC", "_QCLOSE_HELD_OVT",
                 "_QCLOSE_HELD_OVT_S", "_QCLOSE_HELD_RANKED_RS", "_QCLOSE_STAMP_FFA_SQL",
                 "_QCLOSE_STAMP_TEAM_SQL", "_QCLOSE_STAMP_OVT_SQL"):
        sql = getattr(main, name)
        assert "LATERAL" not in sql.upper(), name
        assert "::interval" not in sql and "||" not in sql, name
        assert "INTERVAL '" not in sql, name
        assert sql.count("make_interval(") >= 1, name
        assert ":" not in sql.replace(":gid", "").replace("=>", ""), name
    for name in ("_QCLOSE_STAMP_FFA_SQL", "_QCLOSE_STAMP_TEAM_SQL", "_QCLOSE_STAMP_OVT_SQL"):
        assert "CAST(:gid AS uuid)" in getattr(main, name), name


@pytest.mark.parametrize("name,qual,kw", [
    ("_QCLOSE_HELD_TEAM", "team_series", {"room_issued": None}),
    ("_QCLOSE_HELD_TEAM_TS", "ts", {"room_issued": None}),
    ("_QCLOSE_HELD_OVT", "ovt_series", {}),
    ("_QCLOSE_HELD_OVT_S", "s", {}),
    ("_QCLOSE_HELD_RANKED_RS", "rs", {}),
])
def test_the_other_kinds_hold_for_90_minutes_under_a_3_hour_ceiling(name, qual, kw):
    sql = getattr(main, name)
    assert held(sql, qual, ping=ago(1), created=ago(60), **kw) is True
    assert held(sql, qual, ping=ago(89, 59), created=ago(120), **kw) is True
    assert held(sql, qual, ping=ago(90), created=ago(120), **kw) is False
    assert held(sql, qual, ping=ago(1), created=ago(180), **kw) is False
    assert held(sql, qual, ping=ago(1), created=ago(179, 59), **kw) is True
    assert held(sql, qual, ping=None, created=ago(60), **kw) is False
    # a recorded game after the ping
    assert held(sql, qual, ping=ago(5), last_game=ago(4), created=ago(60), **kw) is False


def test_the_2v2_anchor_is_the_room_issue_before_any_game():
    sql = main._QCLOSE_HELD_TEAM
    assert held(sql, "team_series", ping=ago(10), created=ago(60), room_issued=ago(5)) is False
    assert held(sql, "team_series", ping=ago(4), created=ago(60), room_issued=ago(5)) is True


def test_the_dc_settles_anchor_is_its_marker():
    sql = main._QCLOSE_HELD_TEAM_DC
    assert held(sql, "team_series", ping=ago(1), created=ago(60), marker=ago(8)) is True
    assert held(sql, "team_series", ping=ago(9), created=ago(60), marker=ago(8)) is False
    assert held(sql, "team_series", ping=ago(8), created=ago(60), marker=ago(8)) is False
    assert held(sql, "team_series", ping=ago(1), created=ago(180), marker=ago(8)) is False


# -- the SQL mutants: >= at the anchor, no W, no C ----------------------------

_W_TERM = (" AND ffa_lobbies.last_in_match_at > clock_timestamp() - make_interval(mins => LEAST(300,"
           " GREATEST(90, 15 * COALESCE(ffa_lobbies.player_count, 5))"
           " * GREATEST(5, COALESCE(ffa_lobbies.score_target, 5)) / 5))")
_C_TERM = (" AND ffa_lobbies.created_at > clock_timestamp() - make_interval(mins => LEAST(360,"
           " 36 * GREATEST(5, COALESCE(ffa_lobbies.score_target, 5))))")


def _mutate(sql, old, new):
    assert sql.count(old) == 1, old
    return sql.replace(old, new)


MUTANTS = {
    "ge_at_the_anchor": (lambda s: _mutate(s, "ffa_lobbies.last_in_match_at > COALESCE((SELECT",
                                           "ffa_lobbies.last_in_match_at >= COALESCE((SELECT"),
                         edge_equal_anchor),
    "no_w": (lambda s: _mutate(s, _W_TERM, ""), edge_ping_w_old),
    "no_c": (lambda s: _mutate(s, _C_TERM, ""), edge_created_c_ago),
}


@pytest.mark.parametrize("mutant", sorted(MUTANTS))
def test_sql_mutant_turns_its_case_red_and_its_control_is_green(mutant):
    make, case = MUTANTS[mutant]
    assert case() is False                         # control: the product
    mutated = make(main._QCLOSE_HELD_FFA)
    print("RED", mutant, case(mutated))
    assert case(mutated) is True                   # the case fails on the mutant


# -- D4: the process's memory ------------------------------------------------

def _proc_age(monkeypatch, age_s):
    start = 1000.0
    proxy = types.SimpleNamespace(**{k: getattr(main.time, k) for k in dir(main.time)
                                     if not k.startswith("__")})
    proxy.monotonic = lambda: start + age_s
    monkeypatch.setattr(main, "time", proxy)
    monkeypatch.setattr(main, "_PROCESS_STARTED_AT", start)
    monkeypatch.setattr(main, "_in_match_seen", {})


def test_young_process_keeps_its_veto(monkeypatch):
    _proc_age(monkeypatch, 100.0)
    assert main._group_game_in_progress("00000000-0000-4000-8000-000000000437") is True


def test_after_210_s_a_stored_hold_still_holds_with_an_empty_map(monkeypatch):
    _proc_age(monkeypatch, 211.0)
    gid = "00000000-0000-4000-8000-000000000437"
    assert main._group_game_in_progress(gid) is False      # memory: nothing heard
    assert held(*FFA, ping=ago(3), created=ago(30)) is True  # the stored time


# -- B1: every closer carries the hold, counted within its own function ------

# (function, the fragment it names, how many times). The 2v2 DC settle names
# the fragment's TEXT, written out in its one-literal statement.
CLOSERS = (
    ("queue_cleanup_loop", "_QCLOSE_HELD_FFA", 3),          # dead lock, dispersed, quiet
    ("queue_cleanup_loop", "_QCLOSE_HELD_OVT", 1),          # 1v2 dead lock
    ("_ffa_queue_poll_inner", "_QCLOSE_HELD_FFA", 1),       # poll dead lock
    ("ffa_queue_leave", "_QCLOSE_HELD_FFA_L", 1),           # leave: read under the lock
    ("ffa_queue_leave", "_QCLOSE_HELD_FFA", 1),             # leave dissolve
    ("team_queue_cleanup_loop", "_QCLOSE_HELD_TEAM_TS", 2),  # stale queue rows; the husk read's order (r1)
    ("team_queue_cleanup_loop", "_QCLOSE_HELD_TEAM", 1),    # rowless husk
    ("team_series_state", "_QCLOSE_HELD_TEAM", 1),          # assembly timeout
    ("team_queue_leave", "_QCLOSE_HELD_TEAM", 1),           # 2v2 leave dissolve
    ("ovt_queue_leave", "_QCLOSE_HELD_OVT_S", 1),           # 1v2 leave: read under the lock
    ("ovt_queue_leave", "_QCLOSE_HELD_OVT", 1),             # 1v2 leave dissolve
    ("_prune_stale_series", "_QCLOSE_HELD_RANKED_RS", 2),   # 1v1 prune mode 1: its read's order (r1), its locked re-read
)


def _sources():
    names = {f for f, _n, _k in CLOSERS} | {"_team_dc_fallback_sweep_once"}
    return {f: inspect.getsource(getattr(main, f)) for f in names}


def closer_findings(sources):
    out = []
    for fn, name, k in CLOSERS:
        got = len(re.findall(r"\b%s\b" % name, sources[fn]))
        if got != k:
            out.append("%s names %s %d times, not %d" % (fn, name, got, k))
    dc = " ".join(sources["_team_dc_fallback_sweep_once"].split())
    if dc.count(" ".join(main._QCLOSE_HELD_TEAM_DC.split())) != 1:
        out.append("the DC settle does not carry _QCLOSE_HELD_TEAM_DC's text once")
    leave = sources["ffa_queue_leave"]
    glive = leave[leave.index("game_live_now = ("):]
    glive = glive[:glive.index("all_but_one = False")]
    if 'lrow["qheld"]' not in glive:
        out.append("game_live_now lacks the stored hold")
    return out


def test_every_closer_carries_the_hold():
    assert closer_findings(_sources()) == []


def test_closer_without_the_hold_mutants_are_red():
    for fn, name, _k in CLOSERS:
        src = _sources()
        src[fn] = re.sub(r"\b%s\b" % name, "_QCLOSE_GONE", src[fn], count=1)
        found = closer_findings(src)
        print("RED", fn, name, found)
        assert found, (fn, name)
    src = _sources()
    src["ffa_queue_leave"] = src["ffa_queue_leave"].replace(
        'or bool(lrow["qheld"])', "or False", 1)
    assert closer_findings(src), "the FFA leave's game_live_now mutant"
    src = _sources()
    dc = src["_team_dc_fallback_sweep_once"]
    gone = dc.replace("team_series.last_in_match_at > team_series.dc_fallback_at",
                      "team_series.last_in_match_at > team_series.created_at", 1)
    assert gone != dc
    src["_team_dc_fallback_sweep_once"] = gone
    assert closer_findings(src), "the DC settle's hold mutant"
    # control: the unchanged sources
    assert closer_findings(_sources()) == []


def test_the_dc_settle_statement_equals_the_constant():
    dc = " ".join(inspect.getsource(main._team_dc_fallback_sweep_once).split())
    assert " ".join(main._QCLOSE_HELD_TEAM_DC.split()) in dc


def test_the_husk_veto_gains_c():
    src = inspect.getsource(main.team_queue_cleanup_loop)
    assert "AS past_ceiling" in src[src.index("Rowless-husk sweep"):]
    assert "_group_game_positively_live(str(hsid)) and not hrow[5]" in src


def test_the_janitor_inventory_resolves_the_held_statements():
    """The boot self-test EXPLAINs these statements: none of them may fall to
    `dynamic`, and the seven janitor closers carry the hold. Since r1 the 2v2
    husk read and the DC due read carry it too, in their ORDER BY."""
    inv = main._janitor_sql_inventory()
    assert inv["dynamic"] == [], inv["dynamic"][:3]
    with_hold = [s for s in inv["statements"] if "last_in_match_at >" in s["sql"]]
    funcs = sorted(s["func"] for s in with_hold)
    assert funcs.count("queue_cleanup_loop") == 4, funcs
    assert funcs.count("team_queue_cleanup_loop") == 3, funcs
    assert funcs.count("_team_dc_fallback_sweep_once") == 2, funcs


# -- r1: a held group takes no place ahead of an unheld one in a capped read --
#
# A held row stays in a closer's candidate set until its hold ends, so a
# capped read (a statement with a LIMIT) that feeds a held closer orders the
# unheld rows first: ORDER BY the hold term for the read's own qualifier
# (FALSE before TRUE), then the id, then the LIMIT. The census reads every
# function that names a hold fragment (or the DC term's text), every text()
# statement in it with a LIMIT, in source order, and holds each to its row
# below: HELD with its term and alias, or a reason it reaches no hold.

def _dc_term_for(alias):
    return " ".join(main._QCLOSE_HELD_TEAM_DC.split()).replace("team_series.", alias + ".")


def _held_term(name):
    return " ".join(getattr(main, name).split())


CAPPED_READS = {
    "team_queue_cleanup_loop": [
        ("HELD", "_QCLOSE_HELD_TEAM_TS", "ts", "the rowless husk, LIMIT 10")],
    "_team_dc_fallback_sweep_once": [
        ("HELD", "<dc>", "ts", "the DC due read, LIMIT 20")],
    "_prune_stale_series": [
        ("HELD", "_QCLOSE_HELD_RANKED_RS", "rs", "mode 1, LIMIT 50"),
        ("NONE", "mode 2: refunds a stalled mid-BO3 series' stakes and keeps it active;"
                 " it closes no series and carries no hold"),
        ("NONE", "mode 3: tournament stakes under a terminal bracket row; no hold"),
        ("NONE", "mode 4: open stakes on a void series; it closes no series and carries no hold")],
    "queue_cleanup_loop": [
        # The three FFA closers count because each joins _FFA_CLOSE_RECORD_SET,
        # whose first-leaver subqueries carry LIMIT 1 (CENSUS-CAPPED-READS-QCLOSE-1).
        ("NONE", "the janitor's dead-lock cancel of one lobby by id; its LIMIT 1 is the close"
                 " record's first-leaver subquery (_FFA_CLOSE_RECORD_SET); it caps no"
                 " candidate set"),
        ("NONE", "the dispersed close of one lobby by id; its LIMIT 1 is the close record's"
                 " subquery; it caps no candidate set"),
        ("NONE", "the quiet close of one lobby by id; its LIMIT 1 is the close record's"
                 " subquery; it caps no candidate set"),
        ("NONE", "open FFA lobbies, ORDER BY random(): an open lobby is not in play"),
        ("NONE", "open 2v2 and 1v2 lobbies, ORDER BY random(): not in play"),
        ("NONE", "orphaned lobby wagers (lobby_bets): no group in play"),
        ("NONE", "lobby wager TTL (lobby_bets): lobbies that never started"),
        ("NONE", "stranded FFA bets: the lobby is already closed"),
        ("NONE", "stranded 2v2 bets: the series is already terminal"),
        ("NONE", "stalled 2v2 stakes: refunds an active series' stakes and closes no"
                 " series; it carries no hold (named in the hand-in)"),
        ("NONE", "1v1 settle catch-up: completed series only")],
    "_ffa_queue_poll_inner": [
        ("NONE", "the sitting-over completion of one lobby by id; its LIMIT 1 is the close"
                 " record's subquery; it caps no candidate set"),
        ("NONE", "the poll's dead-lock reset of one lobby by id; its LIMIT 1 is the close"
                 " record's subquery; it caps no candidate set"),
        ("NONE", "_FFA_CANDIDATE_SQL, discovery: searching queue rows, no group in play"),
        ("NONE", "_FFA_CANDIDATE_SQL, revalidation: the same rows"),
        ("NONE", "_FFA_CANDIDATE_SQL, revalidation after a drift: the same rows")],
    "ffa_queue_leave": [
        ("NONE", "the leave's assembly-timeout cancel of one lobby by id; its LIMIT 1 is the"
                 " close record's subquery; it caps no candidate set"),
        ("NONE", "the record of an all-but-one completion already made (status"
                 " 'completed'); it closes nothing; its LIMIT 1 is the close record's subquery")],
    "team_queue_leave": [],
    "team_series_state": [],
    "ovt_queue_leave": [],
}

_LIMIT = re.compile(r"\bLIMIT\s+(\d+|:\w+|CAST\()")
_HOLDS = re.compile(r"\b_QCLOSE_HELD_\w+\b|last_in_match_at > (team_series|ts)\.dc_fallback_at")


def _resolve(node):
    """A text() argument as SQL: string constants joined, a module string
    constant by its value, any other part as {}."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _resolve(node.left) + _resolve(node.right)
    if isinstance(node, ast.JoinedStr):
        return "".join(_resolve(v) if isinstance(v, ast.Constant) else "{}" for v in node.values)
    if isinstance(node, ast.Name) and isinstance(getattr(main, node.id, None), str):
        return getattr(main, node.id)
    return "{}"


def _capped_statements(src):
    tree = ast.parse(textwrap.dedent(src))
    calls = sorted((c for c in ast.walk(tree) if isinstance(c, ast.Call)
                    and isinstance(c.func, ast.Name) and c.func.id == "text" and c.args),
                   key=lambda c: (c.lineno, c.col_offset))
    out = []
    for c in calls:
        sql = " ".join(_resolve(c.args[0]).split())
        if _LIMIT.search(sql):
            out.append(sql)
    return out


def _holders():
    out = {}
    for name, fn in inspect.getmembers(main, inspect.isfunction):
        if getattr(fn, "__module__", None) != main.__name__:
            continue
        try:
            src = inspect.getsource(fn)
        except (OSError, TypeError):
            continue
        if _HOLDS.search(src):
            out[name] = src
    return out


def capped_read_findings(sources):
    out = []
    if set(sources) != set(CAPPED_READS):
        out.append("functions holding a hold: %s" % sorted(set(sources) ^ set(CAPPED_READS)))
    for fn in sorted(set(sources) & set(CAPPED_READS)):
        stmts, rows = _capped_statements(sources[fn]), CAPPED_READS[fn]
        if len(stmts) != len(rows):
            out.append("%s has %d capped reads, its rows %d" % (fn, len(stmts), len(rows)))
            continue
        for sql, r in zip(stmts, rows):
            if r[0] != "HELD":
                continue
            term = _dc_term_for(r[2]) if r[1] == "<dc>" else _held_term(r[1])
            m = _LIMIT.search(sql)
            want = "ORDER BY %s, %s.id %s" % (term, r[2], m.group(0))
            if sql.count(want) != 1:
                out.append("%s: %s does not order by its hold term before its LIMIT"
                           % (fn, r[3]))
    return out


def test_every_capped_read_that_feeds_a_held_closer_orders_the_unheld_rows_first():
    assert capped_read_findings(_holders()) == []
    held = [(fn, r[3]) for fn, rows in CAPPED_READS.items() for r in rows if r[0] == "HELD"]
    assert len(held) == 3, held


_CAP_MUTANTS = {
    "team_queue_cleanup_loop": ('ORDER BY """ + _QCLOSE_HELD_TEAM_TS + """, ts.id', "ORDER BY ts.id"),
    "_team_dc_fallback_sweep_once": ("make_interval(mins => 90) AND ts.created_at",
                                     "make_interval(mins => 91) AND ts.created_at"),
    "_prune_stale_series": ('"ORDER BY " + _QCLOSE_HELD_RANKED_RS + ", rs.id "',
                            '"ORDER BY rs.id "'),
}


@pytest.mark.parametrize("fn", sorted(_CAP_MUTANTS))
def test_a_capped_read_without_its_order_term_mutant_is_red(fn):
    old, new = _CAP_MUTANTS[fn]
    src = _holders()
    assert capped_read_findings(src) == []              # control: the tip
    assert src[fn].count(old) == 1, (fn, old)           # the replaced text stands once
    src[fn] = src[fn].replace(old, new)
    found = capped_read_findings(src)
    print("RED capped-read", fn, found)
    assert found and all(fn in f for f in found), found


def test_a_new_capped_read_in_a_holder_is_seen():
    src = _holders()
    src["team_queue_leave"] += '\n    text("SELECT 1 FROM team_series LIMIT 5")\n'
    found = capped_read_findings(src)
    assert found == ["team_queue_leave has 1 capped reads, its rows 0"], found


def test_the_dc_due_read_orders_by_the_dc_term_written_for_its_alias():
    """The due read writes the DC settle's term out for the alias ts (one
    literal, as the settle is); held equal to _QCLOSE_HELD_TEAM_DC up to the
    qualifier."""
    dc = " ".join(inspect.getsource(main._team_dc_fallback_sweep_once).split())
    term = _dc_term_for("ts")
    assert term != " ".join(main._QCLOSE_HELD_TEAM_DC.split())
    assert "team_series." not in term
    assert dc.count("ORDER BY " + term + ", ts.id LIMIT 20") == 1


# -- B4: the writer ----------------------------------------------------------

class _Result:
    def first(self):
        return None

    def scalar(self):
        return None


class FakeDB:
    def __init__(self, fail=False):
        self.sql = []
        self.commits = 0
        self.rollbacks = 0
        self.fail = fail

    async def execute(self, stmt, params=None):
        self.sql.append((str(stmt), dict(params or {})))
        if self.fail:
            raise RuntimeError("the store refused the write (test)")
        return _Result()

    async def commit(self):
        self.commits += 1

    async def rollback(self):
        self.rollbacks += 1


GID = "00000000-0000-4000-8000-0000000437a1"


def _store(fn, db, mode="ffa"):
    return asyncio.run(fn(db, mode, GID))


def writer_on_replica_writes_nothing(fn, monkeypatch):
    monkeypatch.setattr(main, "IS_REPLICA", True)
    db = FakeDB()
    _store(fn, db)
    return db.sql == [] and db.commits == 0


def test_the_writer_on_the_primary_writes_once_per_mode(monkeypatch):
    monkeypatch.setattr(main, "IS_REPLICA", False)
    for mode, sql in (("ffa", main._QCLOSE_STAMP_FFA_SQL), ("team", main._QCLOSE_STAMP_TEAM_SQL),
                      ("ovt", main._QCLOSE_STAMP_OVT_SQL)):
        db = FakeDB()
        _store(main._qclose_store_in_match, db, mode)
        assert [s for s, _p in db.sql] == [sql] and db.commits == 1, mode
        assert db.sql[0][1] == {"gid": GID}
    db = FakeDB()
    _store(main._qclose_store_in_match, db, "1v1")
    assert db.sql == [] and db.commits == 0


def test_the_writer_returns_at_once_on_the_replica(monkeypatch):
    assert writer_on_replica_writes_nothing(main._qclose_store_in_match, monkeypatch)


def _exec_mutant(fn, old, new):
    src = textwrap.dedent(inspect.getsource(fn))
    assert src.count(old) == 1, old
    ns = dict(vars(main))
    exec(compile(src.replace(old, new), "<qclose1-mutant>", "exec"), ns)
    return ns[fn.__name__]


def test_writer_under_is_replica_mutant_is_red(monkeypatch):
    mutant = _exec_mutant(main._qclose_store_in_match,
                          "    if IS_REPLICA:\n        return\n", "")
    ok = writer_on_replica_writes_nothing(mutant, monkeypatch)
    print("RED writer-under-IS_REPLICA", ok)
    assert ok is False


def test_a_failed_write_does_not_fail_the_ping(monkeypatch, capsys):
    """B4: the store raises; the writer returns normally, rolls its own
    transaction back and logs one line (presence_ping then goes on to the
    lease renewal and the presence stamps)."""
    monkeypatch.setattr(main, "IS_REPLICA", False)
    db = FakeDB(fail=True)
    assert _store(main._qclose_store_in_match, db) is None
    assert db.rollbacks == 1 and db.commits == 0
    assert "[QCLOSE] in-match stamp failed for ffa" in capsys.readouterr().out
    # and the ping's own body calls it inside the claim's try, after the
    # publication's commit, so nothing it does can reach the ping's answer
    src = inspect.getsource(main.presence_ping)
    assert src.count("await _qclose_store_in_match(db, _im_mode, _gid)") == 1


def presence_order_findings(src):
    """The stamp comes after the seat check, the membership read, the
    publication and its commit, and before the lease renewal."""
    marks = ["raise _NotOwnSeat()", "_im_publish = (", "_in_match_touch(in_match)",
             "await db.commit()", "if _im_publish:\n                await _qclose_store_in_match(",
             "await _lease_renew("]
    at = []
    for m in marks:
        if m not in src:
            return ["missing: %r" % m]
        at.append(src.index(m) if m != "await db.commit()"
                  else src.index(m, src.index("_in_match_touch(in_match)")))
    return [] if at == sorted(at) else ["order %r" % at]


def test_the_stamp_follows_the_seat_check_and_the_publication():
    assert presence_order_findings(inspect.getsource(main.presence_ping)) == []


def test_stamp_before_the_seat_check_mutant_is_red():
    src = inspect.getsource(main.presence_ping)
    call = "            if _im_publish:\n                await _qclose_store_in_match(db, _im_mode, _gid)\n"
    assert src.count(call) == 1
    moved = src.replace(call, "").replace(
        "            _im_own_seat = await _session_seat(request, db)\n",
        call + "            _im_own_seat = await _session_seat(request, db)\n", 1)
    found = presence_order_findings(moved)
    print("RED stamp-before-the-seat-check", found)
    assert found


# The throttle: one write per group per 60 s, plus one per new anchor.

def _throttle(sql):
    return sql[sql.index("(last_in_match_at IS NULL"):]


def writes(sql, *, stamp, last_game, created):
    return held(_throttle(sql), "ffa_lobbies", ping=stamp, last_game=last_game, created=created)


def throttle_first_ping_after_an_end(sql=None):
    return writes(sql or main._QCLOSE_STAMP_FFA_SQL,
                  stamp=ago(seconds=30), last_game=ago(seconds=10), created=ago(40))


def test_the_throttle():
    sql = main._QCLOSE_STAMP_FFA_SQL
    assert writes(sql, stamp=None, last_game=None, created=ago(5)) is True
    assert writes(sql, stamp=ago(seconds=30), last_game=ago(20), created=ago(40)) is False
    assert writes(sql, stamp=ago(seconds=61), last_game=ago(20), created=ago(40)) is True
    assert throttle_first_ping_after_an_end() is True


def test_throttle_without_the_anchor_term_mutant_is_red():
    sql = main._QCLOSE_STAMP_FFA_SQL
    term = sql[sql.index("        OR last_in_match_at <= COALESCE("):-1]
    mutated = sql.replace(term, "")
    assert mutated != sql
    got = throttle_first_ping_after_an_end(mutated)
    print("RED throttle-without-anchor", got)
    assert got is False


def test_the_team_and_ovt_throttles_carry_their_anchor():
    assert "OR last_in_match_at <= GREATEST(" in main._QCLOSE_STAMP_TEAM_SQL
    assert "team_series.dc_fallback_at" in main._QCLOSE_STAMP_TEAM_SQL
    assert "status IN ('active', 'dc_paused')" in main._QCLOSE_STAMP_TEAM_SQL
    assert "OR last_in_match_at <= COALESCE((SELECT MAX(qcm.created_at) FROM ovt_matches" \
        in main._QCLOSE_STAMP_OVT_SQL


def test_live_points_at_is_set_inside_the_live_points_update_only():
    src = inspect.getsource(main.update_live_points)
    upd = src[src.index("UPDATE ranked_series"):]
    upd = upd[:upd.index("RETURNING")]
    assert "live_points_at = clock_timestamp()" in upd
    assert "last_activity_at = NOW()," in upd
    whole = inspect.getsource(main)
    assert len(re.findall(r"live_points_at\s*=\s*clock_timestamp\(\)", whole)) == 1
    # no new statement: the column is named once in the POST, inside the
    # UPDATE that already carries the point columns
    assert src.count("live_points_at") == 1
    assert "live_p1_points = GREATEST(" in upd


# --- r1 item 7: the dead-lock UPDATE's two grammar shapes -------------------
# The ruling of 2026-12-01T10:57:14Z admits two shapes into
# grammar_shapes_a1.A1_SHAPES for the poll's dead-lock UPDATE in
# _ffa_queue_poll_inner. The statement's text joins a literal, the close
# record's SET fragment, a literal, the stored hold and a literal, so the
# listed join sits one level deeper. These nodes pin each shape to occur
# exactly once in the real a1 spans, in that statement, and its entry to name
# that line with the ruling. The control: with either shape taken out of the
# set, the grammar refuses the real span at that line by that shape.
# The a1 walk's positions and orders for this span are re-measured by the
# r1 item 5 steps; the admitted check and the control read the span after them.

_A1_RULED_SHAPES = (
    "BinOp.left>BinOp(left=BinOp,op=Add,right=Constant)",
    "BinOp.left>BinOp(left=BinOp,op=Add,right=Name)",
)
_A1_RULING = "QCLOSE-1 (ruling 2026-12-01T10:57:14Z)"
_DEAD_LOCK_TEXT = "\"UPDATE ffa_lobbies SET status='canceled', invalidation_reason=:rsn,\""
_A1_API = os.path.normpath(os.path.join(HERE, "..", "api"))
_A1_DEFS = {}


def _a1_modules():
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import closed_walk as cw
    import grammar_shapes_a1 as gs
    import shape_grammar as sg
    return cw, gs, sg


def _a1_def(filename, name, near):
    """A fresh copy of the definition `name` in api/`filename`; when the name
    is defined more than once, the one nearest the frozen def line."""
    if filename not in _A1_DEFS:
        with open(os.path.join(_A1_API, filename), encoding="utf-8") as fh:
            tree = ast.parse(fh.read(), filename=filename)
        out = {}
        for d in ast.walk(tree):
            if isinstance(d, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.setdefault(d.name, []).append(d)
        _A1_DEFS[filename] = out
    hits = _A1_DEFS[filename][name]
    return copy.deepcopy(min(hits, key=lambda d: abs(d.lineno - near)))


def _dead_lock_line():
    """The line of the dead-lock UPDATE's first literal in main.py (one)."""
    with open(os.path.join(_A1_API, "main.py"), encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    at = [i + 1 for i, s in enumerate(lines) if s.strip().startswith(_DEAD_LOCK_TEXT)]
    assert len(at) == 1, at
    return at[0]


def _ruled_sites():
    """{shape: [(file, span, line)]} of every node of every real a1 span whose
    shape is one of the two ruled shapes."""
    _cw, gs, sg = _a1_modules()
    out = {s: [] for s in _A1_RULED_SHAPES}
    for filename, near, name, _nodes in gs.A1_SPANS:
        for n, p, f in sg.visit(_a1_def(filename, name, near)):
            got = sg.shape(n, p, f)
            if got in out:
                out[got].append((filename, name, sg._line(n, p)))
    return out


def _poll_verdict(shapes=None):
    cw, gs, _sg = _a1_modules()
    (near,) = [ln for f, ln, nm, _n in gs.A1_SPANS
               if f == "main.py" and nm == "_ffa_queue_poll_inner"]
    grammar = cw.Grammar(gs.A1_SHAPES if shapes is None else shapes, gs.A1_MEANINGFUL,
                         gs.A1_BINDINGS, {}, gs.A1_NAMEDTUPLES)
    try:
        grammar.admit(_a1_def("main.py", "_ffa_queue_poll_inner", near), "main.py")
        return "admitted"
    except cw.Unclassified as e:
        return e.args[0][1]


def test_each_ruled_shape_occurs_once_in_the_real_spans_at_the_dead_lock_update():
    line = _dead_lock_line()
    sites = _ruled_sites()
    for shape in _A1_RULED_SHAPES:
        assert sites[shape] == [("main.py", "_ffa_queue_poll_inner", line)], (shape, sites[shape])


def test_each_ruled_entry_names_its_line_and_the_ruling():
    _cw, gs, _sg = _a1_modules()
    line = _dead_lock_line()
    with open(gs.__file__, encoding="utf-8") as fh:
        text = fh.read().splitlines()
    for shape in _A1_RULED_SHAPES:
        assert shape in gs.A1_SHAPES, shape
        rows = [s for s in text if s.strip().startswith(repr(shape) + ",")]
        assert any("main.py:%d" % line in s and _A1_RULING in s for s in rows), (shape, rows)


def test_the_poll_span_is_admitted_with_both_ruled_shapes():
    assert _poll_verdict() == "admitted"


@pytest.mark.parametrize("shape", _A1_RULED_SHAPES)
def test_control_without_a_ruled_shape_the_walk_refuses_at_the_dead_lock_update(shape):
    _cw, gs, _sg = _a1_modules()
    line = _dead_lock_line()
    got = _poll_verdict(shapes=gs.A1_SHAPES - {shape})
    assert got == "a shape outside the grammar at main.py:%d: %s" % (line, shape), got


# --- the 1v2 poll's dead-lock cancel is outside D1 (ruling 2026-12-01T13:28:35Z)
# ovt_queue_poll's timeout arm closes an active series only when zero_game_stale
# holds and members_online does not. The poll touches the caller's presence at
# its top, and its member read keeps the caller's own row, so members_online is
# true whenever zero_game_stale is. That cancel therefore meets only a series
# that is no longer active, and it carries no hold. The FFA poll's member read
# excludes the caller, so its dead-lock reset can close an active lobby, and it
# carries the hold. Located by def name and statement text, not by line.

_MEMBER_READ = "mem_sids = (await db.execute(text("
_MEMBER_READ_END = ")).scalars().all()"
_EXCLUDES_CALLER = re.compile(r"steam_id\s*<>\s*:me\b")
_1V2_TO_D1 = ("the day that member read excludes the caller, 59531 becomes a D1 closer and "
              "takes the hold in the FFA poll's form (the bind for the heal, RETURNING, the "
              "follow-up only on a returned row)")


def _member_reads(src):
    """Each members_online read of a poll's source: the text from its
    assignment to the end of its execute call (comments after it excluded)."""
    out, at = [], src.find(_MEMBER_READ)
    while at >= 0:
        out.append(src[at:src.index(_MEMBER_READ_END, at)])
        at = src.find(_MEMBER_READ, at + 1)
    return out


def test_the_1v2_poll_member_read_keeps_the_caller():
    src = inspect.getsource(main.ovt_queue_poll)
    reads = _member_reads(src)
    assert len(reads) == 1, ("ovt_queue_poll member reads", len(reads))
    touch = src.find("_presence_touch(steam_id)")
    assert 0 <= touch < src.index(_MEMBER_READ), _1V2_TO_D1
    assert not _EXCLUDES_CALLER.search(reads[0]), _1V2_TO_D1
    # control: the FFA poll's member read, found the same way, excludes the caller
    ffa = _member_reads(inspect.getsource(main._ffa_queue_poll_inner))
    assert len(ffa) == 1 and _EXCLUDES_CALLER.search(ffa[0]), ffa
