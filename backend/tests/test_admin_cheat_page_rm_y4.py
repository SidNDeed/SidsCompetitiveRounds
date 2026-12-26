"""Round rm, lane Y4 (codex-rm/RM-JUDGED.md): the cheat page's plugin names,
sitting keys, request deadline, audit row and the counting tool's stop.

Each test named test_rm_<n>_... is the proof of the finding on line <n> of
codex-rm/rm.out. No database here; the PostgreSQL cases are in
test_admin_cheat_page_rm_y4_db.py. Rules, names and ids are MADE UP apart
from Sid's own test accounts (imported from the round-2 test modules).
"""
import asyncio
import os
import signal
import sys

import pytest
from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import cp_active  # noqa: E402
import review_calibrate as rc  # noqa: E402
import test_admin_cheat_page_r2_DX as dx  # noqa: E402
import test_admin_cheat_page_r2_S as rs  # noqa: E402
import test_admin_cheat_page_r2_D as rd  # noqa: E402

PLUG = "ic.seat.plug_names"
X, Y = "com.example.madeup.x", "com.example.madeup.y"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    cp_active.use(monkeypatch, lambda: ("absent", None, None))


# -- R14: two tests of one measure allow a name only when both list it --------------------------------------

def _two_tests():
    return rs._plug_rule(rid="r0d1d1d1d", when=("any", [rs._outside(PLUG, [X]), rs._outside(PLUG, [Y])]))


def test_rm_14_a_name_one_alternative_test_allows_is_still_found_when_the_other_fires_on_it():
    rule = _two_tests()
    assert cp.rule_allowed_by_measure(rule) == {PLUG: set()}
    assert cp.item_names(rule, [{"plugins": [X]}]) == [X]
    assert cp.item_names(rule, [{"plugins": [Y]}]) == [Y]
    block = cp.plugin_block(rule, [{"seat": 0, "plugins": [X]}], holders=["pid-a"])
    assert block["names"] == [X] and block["by_player"] == {"pid-a": [X]}


def test_rm_14_one_test_still_hides_the_name_it_allows_control():
    rule = rs._plug_rule(rid="r0d2d2d2d", when=rs._outside(PLUG, [X]))
    assert cp.rule_allowed_by_measure(rule) == {PLUG: {X}}
    assert cp.item_names(rule, [{"plugins": [X, Y]}]) == [Y]
    both = rs._plug_rule(rid="r0d3d3d3d", when=("all", [rs._outside(PLUG, [X, Y]), rs._outside(PLUG, [X])]))
    assert cp.rule_allowed_by_measure(both) == {PLUG: {X}}          # listed by both tests: allowed
    assert cp.item_names(both, [{"plugins": [X, Y]}]) == [Y]


# -- R35: a player's names are gathered with a set, not a scan of the list ---------------------------------

class _Counted(str):
    eq = [0]

    def __eq__(self, other):
        _Counted.eq[0] += 1
        return str.__eq__(self, other)

    __hash__ = str.__hash__


def test_rm_35_one_recorders_names_cost_comparisons_in_proportion_to_their_number():
    n = 300
    names = [_Counted("com.example.madeup.n%04d" % i) for i in range(n)]
    rule = rs._plug_rule(rid="r0d4d4d4d")
    _Counted.eq[0] = 0
    block = cp.plugin_block(rule, [{"seat": 0, "plugins": names}], holders=["pid-a"])
    assert block["by_player"]["pid-a"] == names and len(block["names"]) == n
    assert _Counted.eq[0] <= 10 * n, _Counted.eq[0]              # the scan of the list made n(n-1)/2 = 44850


def test_rm_35_repeated_names_are_still_listed_once_control():
    rule = rs._plug_rule(rid="r0d5d5d5d")
    block = cp.plugin_block(rule, [{"seat": 0, "plugins": [X, Y, X]}, {"seat": 0, "plugins": [Y]}],
                            holders=["pid-a", "pid-a"])
    assert block["by_player"] == {"pid-a": [X, Y]}


# -- R24: a sitting key is read only when both ids are player ids as the pass writes them -----------------

def test_rm_24_a_key_whose_ids_are_not_uuids_supplies_no_day():
    assert cp.sitting_key("a|b|2026-12-18") is None
    rule = rs._sitting()
    it = rs._item(rule, {"items": [dict(rs.SIT_ITEM)]}, scope="sitting", dk="a|b|2026-12-18")
    assert "2026-12-18" not in it["sentence"] and it["about_state"] == "unknown", it["sentence"]


def test_rm_24_a_key_the_pass_writes_is_read_control():
    assert cp.sitting_key(rs.SIT_DK) == (rs.PA, rs.PB, "2026-12-18")
    it = rs._item(rs._sitting(), {"items": [dict(rs.SIT_ITEM)]}, scope="sitting", dk=rs.SIT_DK)
    assert it["about_state"] == "named"


# -- R15: a statement that ends past the request deadline is not used --------------------------------------

class _Res:
    def mappings(self):
        return self

    def all(self):
        return [{"n": 1}]


class _ClockDB:
    def __init__(self, clock, cost):
        self.info, self.clock, self.cost, self.sent = {}, clock, cost, 0

    async def execute(self, *_a, **_k):
        self.sent += 1
        self.clock[0] += self.cost
        return _Res()


def _deadline_db(monkeypatch, cost):
    clock = [100.0]
    monkeypatch.setattr(cp, "_cp_clock", lambda: clock[0])
    db = _ClockDB(clock, cost)
    clock[0] = 100.0
    cp.cp_deadline_start(db)
    clock[0] = 100.0 + cp.CP_REQUEST_MS / 1000.0 - 0.1          # 14.9 s into the read
    return db


def test_rm_15_the_last_statement_ending_past_the_deadline_is_503():
    mp = pytest.MonkeyPatch()
    try:
        db = _deadline_db(mp, 2.0)                            # ends at 16.9 s
        with pytest.raises(HTTPException) as e:
            asyncio.run(cp._cp_rows(db, "SELECT 1"))
        assert (e.value.status_code, e.value.detail, db.sent) == (503, cp.CP_SLOW, 1)
        db = _deadline_db(mp, 2.0)                            # the lane views' route too
        with pytest.raises(HTTPException) as e:
            asyncio.run(cp._CpDeadlineDb(db).execute("SELECT 1"))
        assert (e.value.status_code, e.value.detail, db.sent) == (503, cp.CP_SLOW, 1)
    finally:
        mp.undo()


def test_rm_15_a_statement_that_ends_in_time_is_used_control():
    mp = pytest.MonkeyPatch()
    try:
        db = _deadline_db(mp, 0.05)
        assert asyncio.run(cp._cp_rows(db, "SELECT 1")) == [{"n": 1}] and db.sent == 1
        db = _deadline_db(mp, 0.05)
        assert asyncio.run(cp._CpDeadlineDb(db).execute("SELECT 1")).all() == [{"n": 1}]
    finally:
        mp.undo()


# -- R18: a stored integer too long to convert is shown as a number that cannot be shown -------------------

def test_rm_18_a_details_text_with_an_overlong_integer_decodes_to_unknown():
    big = "9" * 5000
    row = {"details": None, "details_text": '{"items":[{"ms":%s,"k":7}]}' % big}
    got = cp._cp_finite(cp.read_details(cp.row_details(row)))
    assert got["items"] == [{"ms": None, "k": 7}]
    # a stored jsonb string stays a string after its one decoding: unreadable, as the driver hands it
    assert cp.read_details(cp.row_details({"details": None, "details_text": '"{\\"items\\":[]}"'})) is None


def test_rm_18_a_row_without_details_text_is_the_drivers_value_control():
    assert cp.row_details({"details": {"items": [{"ms": 3}]}, "details_text": None}) == {"items": [{"ms": 3}]}
    assert cp.row_details({"details": {"items": []}}) == {"items": []}
    assert "details_text" in cp.FINDINGS_SELECT and "details_text" in cp.PLAYERS_SQL


# -- R27: two names equal only after the NUL replacement keep both values ----------------------------------

def test_rm_27_two_names_that_meet_after_the_nul_replacement_keep_both_values():
    db = dx._WorldDB(jsonb=True)
    with pytest.raises(HTTPException) as e:
        dx._call("game", "match_id=" + dx.MATCH + "&x%00y=v1&x%EF%BF%BDy=v2", db)
    assert e.value.status_code == 404                     # the read ran: the game is unknown
    _r, d = dx._row(db)
    # rv V5: the first at its own key, the one that would share it a pair of "others"
    assert d["asked"]["x\ufffdy"] == "v1" and d["asked"]["others"] == [["x\ufffdy", "v2"]], d
    assert d["nul_replaced"] is True, d


def test_rm_27_distinct_names_stay_apart_control():
    db = dx._WorldDB(jsonb=True)
    with pytest.raises(HTTPException):
        dx._call("game", "match_id=" + dx.MATCH + "&x%00y=v1&xzy=v2", db)
    _r, d = dx._row(db)
    assert (d["asked"]["x\ufffdy"], d["asked"]["xzy"], "others" in d["asked"]) == ("v1", "v2", False), d


# -- R36: a SIGTERM during the digest or the classification makes the cut report ---------------------------

def _term_run(monkeypatch, mode, where):
    """dx._run's planted cohort, with a real SIGTERM raised inside `where`.
    A handler of the test's own stands outside the run: a SIGTERM that the
    run does not hold lands there (and the run goes on to a whole report)."""
    members = rd._members41()
    good = rc.cohort_digest(members)

    async def fake(days, deadline_at=None, at=None, rev=None):
        return (rd.AT41, members, {d: 0 for d in rc.COHORT_DOMAINS})
    monkeypatch.setattr(rc, "_run_cohort", fake)
    monkeypatch.setattr(rc, "_calib_timer", lambda: 0.0)
    real = getattr(rc, where)

    def termed(*a, **k):
        signal.raise_signal(signal.SIGTERM)
        return real(*a, **k)
    monkeypatch.setattr(rc, where, termed)
    outside = []
    old = signal.signal(signal.SIGTERM, lambda *_a: outside.append(1))
    try:
        argv = (["--cohort-check", "--rev", rd.REV41, "--at", rd.AT41, "--digest", good] if mode == "check"
                else ["--cohort"]) + ["--days", "5", "--deadline-s", "100"]
        code, lines = rc._calibrate_main(argv, 0.0)
    finally:
        signal.signal(signal.SIGTERM, old)
        rc._STOP["word"] = None
    return code, lines, outside


def test_rm_36_sigterm_during_the_classification_reports_the_check_cut(monkeypatch):
    code, lines, outside = _term_run(monkeypatch, "check", "check_tally")
    assert outside == [] and code == rc.EXIT_REFUSED and lines[0].endswith("; complete no"), (outside, lines)


def test_rm_36_sigterm_during_the_digest_reports_the_cohort_cut():
    mp = pytest.MonkeyPatch()
    try:
        code, lines, outside = _term_run(mp, "cohort", "cohort_digest")
    finally:
        mp.undo()
    assert outside == [] and (code, lines) == (rc.EXIT_REFUSED, [rc.cohort_cut_line("stopped")]), (outside, lines)


def test_rm_36_without_a_sigterm_the_check_is_whole_and_the_handler_is_given_back_control():
    mp = pytest.MonkeyPatch()
    try:
        code, lines, _n = dx._run(mp, "check", None)
    finally:
        mp.undo()
    assert code == 0 and lines[0].endswith("; complete yes")
    assert signal.getsignal(signal.SIGTERM) is not rc._on_term
