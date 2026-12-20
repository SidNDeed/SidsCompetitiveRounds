"""Round rv, lane SV4 (codex-rv/RV-JUDGED.md): the cheat page's server reads,
no database. Each test named test_rv_<n>_... is the proof of finding V<n> (line
n + 1 of codex-rv/rv.out). The PostgreSQL cases are in
test_admin_cheat_page_rv_sv_db.py. Rules, names, keys and ids are MADE UP."""
import asyncio
import os
import signal
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import review_calibrate as rc  # noqa: E402
import review_testkit as kit  # noqa: E402
import seat_evidence as se  # noqa: E402
import test_admin_cheat_page_r2_DX as dx  # noqa: E402
import test_review_calibrate_pages as pages  # noqa: E402
import test_review_calibrate_seat as rcs  # noqa: E402
from test_review_calibrate_seat import rs  # noqa: E402,F401  (the synthetic revision fixture)


# -- V5: a query parameter the read does not use keeps its own key in "asked" ------------------------------------

def _asked(query):
    got = cp.cp_target(dx.fb._req(dx.ROOT + "game", query=("match_id=" + dx.MATCH + query).encode()), "game")
    return cp.cp_audit_details({"asked": got[2]})["asked"]


def test_rv_5_an_other_parameter_is_at_its_own_contracted_key():
    asked = _asked("&x=1")
    assert asked.get("x") == "1" and "others" not in asked, asked


def test_rv_5_a_parameter_named_others_never_takes_the_lists_key():
    # the neighbouring input: a name equal to the list's own key goes into the list, beside the others
    asked = _asked("&others=v1&x=1&x=2")
    assert asked["x"] == "1" and asked["others"] == [["others", "v1"], ["x", "2"]], asked


def test_rv_5_a_name_equal_to_a_used_argument_once_cut_is_a_pair_control():
    # "full" is the game read's own argument; a longer name cut to it would be the same key of the row
    asked = _asked("&full=1&" + "f" * 70 + "=a&" + "f" * 64 + "b=b")
    long_key = "f" * 64
    assert asked["full"] == 1 and asked[long_key] == "a" and asked["others"] == [[long_key, "b"]], asked


# -- V16: a stored integer too large for a float costs only its own value ----------------------------------------

class _BigSession(rcs.SeatSession):
    def _answer(self, sql, b):
        got = super()._answer(sql, b)
        if sql == rcs.flat("_SEAT_ROWS") and b["k"] == rcs.KEY_GAP:
            got = [dict(r, payload=dict(r["payload"], dec=[10 ** 400] + list(r["payload"]["dec"][1:])))
                   if i == 0 else r for i, r in enumerate(got)]
        return got


def _walk(rs, keys, monkeypatch, session):
    world = pages.World(seat=[pages.game(k) for k in keys])
    for name in ("evaluate_one", "upsert_finding", "post_finding", "games_pass", "sitting_pass", "_mark_dirty"):
        monkeypatch.setattr(rc.se, name, lambda *_a, **_k: (_ for _ in ()).throw(AssertionError(name)))
    return asyncio.run(rc.walk_db(rs, lambda: session(world), 41))


def test_rv_16_a_four_hundred_digit_integer_never_ends_the_count(rs, monkeypatch):
    tally = _walk(rs, [rcs.KEY_GAP, rcs.KEY_QUIET], monkeypatch, _BigSession)
    assert tally.domains.get("seat") == {"walked": 2, "skipped": {}}, tally.domains
    # the quiet game after it was counted as well: the walk went on past the huge value
    assert rcs.base.counts(tally).get(kit.ID_NOT_GAP)[0] == 2


def test_rv_16_calib_value_takes_every_finite_number_and_no_other():
    # rw V16 (test_review_calibrate_rw_cal.py): an integer beyond float range is kept exact, never left out
    assert rc._calib_value(3) == 3 and rc._calib_value(2.5) == 2.5
    big = rc._calib_value(10 ** 400)
    assert type(big) is int and big == 10 ** 400 and rc._calib_value(-10 ** 400) == -10 ** 400
    assert rc._calib_value(float("inf")) is None and rc._calib_value(float("nan")) is None
    assert rc._calib_value(True) is None and rc._calib_value("7") is None
    # the neighbouring input: the largest integer a float still holds is a sample as well
    assert rc._calib_value(2 ** 1023) == 2 ** 1023


# -- V29: another room's unreadable payload under the same key and pair never skips the game ----------------------

class _StraySession(rcs.SeatSession):
    """Each game's rows, plus one row of ANOTHER room under the same key and pair, its payload
    `stray`; with `own_bad`, the first attached record's payload is `own_bad` instead."""
    stray, own_bad = 7, None

    def _answer(self, sql, b):
        got = super()._answer(sql, b)
        if sql == rcs.flat("_SEAT_ROWS"):
            got = list(got)
            if self.own_bad is not None:
                got[0] = dict(got[0], payload=self.own_bad)
            got.append(dict(got[0], id=99, attach_key="calibroomZQ9137elsewhere", payload=self.stray))
        return got


@pytest.mark.parametrize("stray", [7, "[1, 2]", '"words"', "{" + "9" * 5000 + "}"],
                         ids=["number", "list-text", "string-text", "undecodable-text"])
def test_rv_29_another_rooms_unreadable_payload_does_not_skip_the_game(rs, monkeypatch, stray):
    monkeypatch.setattr(_StraySession, "stray", stray)
    monkeypatch.setattr(_StraySession, "own_bad", None)
    tally = _walk(rs, [rcs.KEY_QUIET], monkeypatch, _StraySession)
    assert tally.domains.get("seat") == {"walked": 1, "skipped": {}}, tally.domains


def test_rv_29_the_attached_records_own_unreadable_payload_skips_it_control(rs, monkeypatch):
    monkeypatch.setattr(_StraySession, "stray", {"drift": [1, 0, 0]})
    monkeypatch.setattr(_StraySession, "own_bad", 7)
    tally = _walk(rs, [rcs.KEY_QUIET], monkeypatch, _StraySession)
    assert tally.domains.get("seat") == {"walked": 0, "skipped": {"unreadable": 1}}, tally.domains


# -- V17: a SIGTERM while standard output has not taken the report ends with the cut report, non-zero ------------

class _Out:
    """A standard output that takes what it is given; with `stop_at`, the n-th write raises a real SIGTERM
    while it waits, before taking anything."""

    def __init__(self, stop_at=None):
        self.taken, self.calls, self.stop_at = [], 0, stop_at

    def write(self, s):
        self.calls += 1
        if self.calls == self.stop_at:
            signal.raise_signal(signal.SIGTERM)
        self.taken.append(s)
        return len(s)

    def flush(self):
        pass


def _cli(monkeypatch, out):
    import test_admin_cheat_page_r2_D as rd
    members = rd._members41()

    async def fake(days, deadline_at=None, at=None, rev=None):
        return (rd.AT41, members, {d: 0 for d in rc.COHORT_DOMAINS})
    monkeypatch.setattr(rc, "_run_cohort", fake)
    monkeypatch.setattr(rc, "_calib_timer", lambda: 0.0)
    monkeypatch.setattr(sys, "stdout", out)
    outside = []
    old = signal.signal(signal.SIGTERM, lambda *_a: outside.append(1))
    try:
        code = rc.calibrate_cli(["--cohort", "--days", "5", "--deadline-s", "100"])
    finally:
        signal.signal(signal.SIGTERM, old)
        rc._STOP["word"] = None
    return code, "".join(out.taken).splitlines(), outside


def test_rv_17_a_stop_before_the_first_line_is_taken_writes_the_cut_report(monkeypatch):
    code, lines, outside = _cli(monkeypatch, _Out(stop_at=1))
    assert outside == [] and (code, lines) == (rc.EXIT_REFUSED, [rc.cohort_cut_line("stopped")]), (code, lines[:3])


class _FlushStopOut(_Out):
    """Takes the one write; its first flush raises a real SIGTERM while it waits."""

    def __init__(self):
        super().__init__()
        self.flushes = 0

    def flush(self):
        self.flushes += 1
        if self.flushes == 1:
            signal.raise_signal(signal.SIGTERM)


def test_rv_17_a_stop_while_the_taken_report_is_flushed_ends_non_zero_and_writes_nothing_more(monkeypatch):
    # MR2: the stream gets the report in ONE write call ([14]); the neighbouring input to a stop before it is
    # taken is a stop after the call returned, while the stream flushes: the stream holds the report, so no cut
    # report follows it, and the run still ends non-zero
    out = _FlushStopOut()
    code, lines, outside = _cli(monkeypatch, out)
    assert outside == [] and code == rc.EXIT_REFUSED and out.calls == 1, (code, out.calls, lines[:3])
    assert len(lines) > 1 and rc.cohort_cut_line("stopped") not in lines, lines[-3:]


def test_rv_17_a_stop_before_the_report_is_taken_makes_one_report_write_then_the_cut_report(monkeypatch):
    # MR2: the interrupted call is the report's only write; the next call is the cut report's
    out = _Out(stop_at=1)
    code, lines, _outside = _cli(monkeypatch, out)
    assert out.calls == 2 and code == rc.EXIT_REFUSED and lines == [rc.cohort_cut_line("stopped")], (out.calls, lines[:3])


def test_rv_17_no_stop_writes_the_whole_report_control(monkeypatch):
    code, lines, outside = _cli(monkeypatch, _Out())
    assert code == 0 and outside == [] and len(lines) > 1


class _FdOut(_Out):
    def fileno(self):
        return 97


def _fd_say(monkeypatch, plan):
    """_say over a POSIX descriptor whose waits and writes follow `plan`: each entry is "stop" (a SIGTERM comes
    while standard output takes nothing), or a number of bytes the next write takes."""
    import select
    plan, wrote = list(plan), []
    monkeypatch.setattr(os, "name", "posix")
    monkeypatch.setattr(os, "get_blocking", lambda fd: True, raising=False)
    monkeypatch.setattr(os, "set_blocking", lambda fd, v: None, raising=False)

    def wait(_r, w, _x, _t):
        step = plan[0] if plan else None
        if step == "stop":
            plan.pop(0)
            rc._on_term(signal.SIGTERM, None)
            return [], [], []
        return [], w, []

    def put(fd, data):
        n = plan.pop(0)
        wrote.append(bytes(data[:n]))
        return n
    monkeypatch.setattr(select, "select", wait)
    monkeypatch.setattr(os, "write", put)
    out = _FdOut()
    monkeypatch.setattr(sys, "stdout", out)
    rc._STOP["word"] = None
    try:
        used = rc._say(["line one", "report end"], lambda: ["cut line (%s)" % rc._STOP["word"]])
    finally:
        rc._STOP["word"] = None
    return used, wrote, out.taken


def test_rv_17_on_a_descriptor_a_stop_before_any_byte_writes_the_cut_report(monkeypatch):
    used, wrote, taken = _fd_say(monkeypatch, ["stop"])
    assert (used, wrote, taken) == (1, [], ["cut line (stopped)\n"])


def test_rv_17_on_a_descriptor_a_stop_after_a_prefix_writes_nothing_more(monkeypatch):
    used, wrote, taken = _fd_say(monkeypatch, [5, "stop"])
    assert (used, wrote, taken) == (1, [b"line "], [])


def test_rv_17_on_a_descriptor_every_byte_taken_is_the_whole_report_control(monkeypatch):
    used, wrote, taken = _fd_say(monkeypatch, [4, 16])
    assert (used, b"".join(wrote), taken) == (0, b"line one\nreport end\n", [])


# -- item 2: every writer of a finding's details stores an object -------------------------------------------------

@pytest.mark.parametrize("value", [[{"ms": 4}], 7, "words", None], ids=["list", "number", "string", "null"])
def test_rv_item2_a_finding_detail_that_is_no_object_is_refused_at_the_writer(value):
    with pytest.raises(TypeError):
        se.bounded_details(value)


def test_rv_item2_an_object_detail_is_kept_as_before_control():
    assert se.bounded_details({"items": [{"ms": 4}]}) == {"items": [{"ms": 4}]}
    big = {"items": [{"ms": i} for i in range(5000)]}
    assert se.bounded_details(big)["truncated"] is True


# -- items 3: every position names the record it came from --------------------------------------------------------

def test_rv_item3_seat_positions_name_the_listed_record():
    entry = {"records": [{}, {}, {}], "comparison": {"aggregates": [{"n": 4}], "case_table": [{"victim_index": 0}]}}
    got = se.seat_record_positions(entry, [2])
    assert got["comparison"]["aggregates"] == [None, None, {"n": 4}]
    assert got["comparison"]["case_table"] == [{"victim_index": 2}]
    # the neighbouring input: more aggregates than compared records never fills a slot it cannot name
    two = {"records": [{}, {}], "comparison": {"aggregates": [{"n": 1}, {"n": 2}], "case_table": []}}
    assert se.seat_record_positions(two, [1])["comparison"]["aggregates"] == [None, {"n": 1}]


def test_rv_item3_identity_and_card_positions_name_the_listed_record():
    entry = {"records": [{}, {}], "fits": [{"seat_index": 0}], "points": [{"seat": 0}, {"seat": 5}]}
    got = se.identity_record_positions(entry, [1])
    assert got["fits"] == [{"seat_index": 1}] and got["points"] == [{"seat": 1}, {"seat": None}]
    card = {"records": [{}, {}], "measures": {"records": [{"b4.rec.index": 0}]}}
    assert se.card_record_positions(card, [1])["measures"]["records"] == [{"b4.rec.index": 1}]


def test_rv_item3_the_card_rows_follow_their_recorder_whatever_the_order():
    room = "rv_room"
    g = {"records": [{"attach_key": "aside"}, {"attach_key": room}, {"attach_key": "other room"}],
         "measures": {"records": [{"b4.rec.index": 0}],
                      "not_run_because": [{"recorder": "seat-b", "not_whole": []}]}}
    order = [(31, room, "seat-a"), (32, room, "seat-b"), (33, "other room", "seat-a"), (32, room, "seat-b")]
    got = cp._cp_card_positions(dict(g), room, order)
    assert got["measures"]["records"] == [{"b4.rec.index": 1}], got["measures"]


def test_rv_item3_a_seat_record_lacking_drift_is_a_record_fault():
    assert cp.cp_record_fault("seat", {"made_up": 1}) == "drift"
    assert cp.cp_record_fault("seat", {"drift": [3, 0, 0]}) is None
    assert not se.view_readable({"made_up": 1}) and se.view_readable({"drift": [1, 0, 0]})
    assert not se.view_readable("drift") and not se.view_readable(None)
