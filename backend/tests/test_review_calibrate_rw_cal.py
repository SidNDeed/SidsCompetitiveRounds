"""Round rw, lane CAL (codex-rw/RW-JUDGED.md): the counting tool's own
findings V16, V17 and W36 (review_calibrate.py). No database. Each test named
test_rw_<item>_... is the proof of that item. Rules, names and keys are MADE
UP (the public test kit's synthetic revision)."""
import os
import signal
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import review_calibrate as rc  # noqa: E402
import review_testkit as kit  # noqa: E402
import test_review_calibrate as base  # noqa: E402
import test_review_calibrate_seat as rcs  # noqa: E402
from test_admin_cheat_page_rv_sv import _cli, _Out, _walk  # noqa: E402
from test_review_calibrate_seat import rs  # noqa: E402,F401  (the synthetic revision fixture)


# -- V16: a decided-hit count beyond float range is counted, compared and shown exactly ---------------------------

BIG = 10 ** 400


class _HugeSession(rcs.SeatSession):
    """The gap game's first record decided BIG hits, the quiet game's first record 7."""

    def _answer(self, sql, b):
        got = super()._answer(sql, b)
        if sql == rcs.flat("_SEAT_ROWS"):
            first = BIG if b["k"] == rcs.KEY_GAP else 7
            got = [dict(r, payload=dict(r["payload"], dec=[first] + list(r["payload"]["dec"][1:])))
                   if i == 0 else r for i, r in enumerate(got)]
        return got


def test_rw_v16_a_count_beyond_float_range_never_ends_the_count(rs, monkeypatch):
    # rx W7: the record holding BIG is outside its stored shape, so its game is unreadable (the live pass's
    # shape check, test_review_calibrate_rx_cal.py); the walk goes on and counts the quiet game exactly
    tally = _walk(rs, [rcs.KEY_GAP, rcs.KEY_QUIET], monkeypatch, _HugeSession)
    sp = tally.spread["seat.decided_hits"]
    assert (sp["present"], sp["n"], sp["max"]) == (2, 2, 21), sp
    lines = rc.calibrate_render(tally)
    assert "measure seat.decided_hits present=2 p50=7 p90=21 p95=21 p99=21 max=21" in lines, \
        [ln for ln in lines if "decided" in ln]


def test_rw_v16_ordinary_counts_are_shown_as_before_control(rs, monkeypatch):
    # the neighbouring input: no huge value; the same walk with the kit's own records
    tally = _walk(rs, [rcs.KEY_GAP, rcs.KEY_QUIET], monkeypatch, rcs.SeatSession)
    sp = tally.spread["seat.decided_hits"]
    assert (sp["present"], sp["n"], sp["max"]) == (4, 4, 40), sp
    assert "measure seat.decided_hits present=4 p50=21 p90=40 p95=40 p99=40 max=40" in rc.calibrate_render(tally)


def test_rw_v16_an_integer_beyond_float_range_is_written_from_its_exact_value():
    assert rc._calib_num(BIG) == "1e+400" and rc._calib_num(-BIG) == "-1e+400"
    assert rc._calib_num(1234567 * 10 ** 394) == "1.23457e+400"
    # rounded half to even on the exact integer
    assert rc._calib_num(1234565 * 10 ** 394) == "1.23456e+400"
    assert rc._calib_num(1234575 * 10 ** 394) == "1.23458e+400"
    assert rc._calib_num(1234565 * 10 ** 394 + 1) == "1.23457e+400"
    assert rc._calib_num(9999995 * 10 ** 394) == "1e+401"
    assert rc._calib_num(15 * 10 ** 307 * 10 ** 2) == "1.5e+310"


def test_rw_v16_numbers_a_float_holds_keep_the_six_digit_form_control():
    assert [rc._calib_num(v) for v in (7, 2.5, 1234567, 2 ** 1023, 1.5e308)] == \
        ["7", "2.5", "1.23457e+06", "8.98847e+307", "1.5e+308"]


# -- V17: a stop that comes while select waits, with standard output writable by its return ----------------------

class _FdOut(_Out):
    def fileno(self):
        return 97


def _fd_say(monkeypatch, plan):
    """_say over a POSIX descriptor. Each entry of `plan` is one select: "stop" (a SIGTERM comes while select
    waits and select then returns the descriptor writable), "idle" (select returns nothing writable), or a
    number of bytes the next write takes (select returns writable). With the plan spent, select returns
    writable and a write takes everything."""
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
            return [], w, []
        if step == "idle":
            plan.pop(0)
            return [], [], []
        return [], w, []

    def put(fd, data):
        n = plan.pop(0) if plan else len(data)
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


def test_rw_v17_a_stop_during_select_that_returns_writable_writes_the_cut_report(monkeypatch):
    used, wrote, taken = _fd_say(monkeypatch, ["stop"])
    # not one byte of the report went out; the cut report did, and the run ends non-zero (used 1)
    assert (used, wrote, taken) == (1, [], ["cut line (stopped)\n"]), (used, wrote, taken)


def test_rw_v17_a_stop_during_select_after_a_prefix_writes_nothing_more(monkeypatch):
    used, wrote, taken = _fd_say(monkeypatch, [5, "stop"])
    assert (used, wrote, taken) == (1, [b"line "], []), (used, wrote, taken)


def test_rw_v17_writable_after_an_idle_wait_without_a_stop_is_the_whole_report_control(monkeypatch):
    used, wrote, taken = _fd_say(monkeypatch, ["idle", 4])
    assert (used, b"".join(wrote), taken) == (0, b"line one\nreport end\n", []), (used, wrote, taken)
    assert len(wrote) == 2


# -- W36: a descriptorless stream whose write takes fewer characters than it was handed -------------------------

class _ShortOut:
    """A stream without a descriptor. Each write takes at most `cap` characters and says how many
    (cap "none": takes all and says None; cap 0: takes nothing and says 0); with `stop_at`, the n-th
    write raises a real SIGTERM while it waits, before taking anything."""

    def __init__(self, cap, stop_at=None):
        self.cap, self.stop_at, self.taken, self.calls = cap, stop_at, [], []

    def write(self, s):
        self.calls.append(s)
        if len(self.calls) == self.stop_at:
            signal.raise_signal(signal.SIGTERM)
        if self.cap == "none":
            self.taken.append(s)
            return None
        part = s[:self.cap]
        self.taken.append(part)
        return len(part)

    def flush(self):
        pass


def _whole(monkeypatch):
    code, lines, _outside = _cli(monkeypatch, _Out())
    assert code == 0 and len(lines) > 1
    return "".join(ln + "\n" for ln in lines)


def test_rw_w36_a_stream_taking_five_characters_a_call_is_written_to_the_end(monkeypatch):
    whole = _whole(monkeypatch)
    out = _ShortOut(5)
    code, lines, outside = _cli(monkeypatch, out)
    assert outside == [] and code == 0 and "".join(out.taken) == whole, (code, len("".join(out.taken)), len(whole))
    # the first call is handed the whole report (the one write where a stream takes it all); each next call the rest
    assert out.calls[0] == whole and out.calls[1] == whole[5:]
    assert len(out.calls) == -(-len(whole) // 5)


def test_rw_w36_a_stream_that_takes_nothing_ends_non_zero_and_writes_nothing_more(monkeypatch):
    out = _ShortOut(0)
    code, lines, outside = _cli(monkeypatch, out)
    assert outside == [] and code == rc.EXIT_REFUSED and len(out.calls) == 1 and out.taken == [""], \
        (code, len(out.calls))


def test_rw_w36_a_stop_during_the_second_call_keeps_the_prefix_and_ends_non_zero(monkeypatch):
    whole = _whole(monkeypatch)
    out = _ShortOut(5, stop_at=2)
    code, lines, outside = _cli(monkeypatch, out)
    # the second call is interrupted: nothing after the five characters taken, no cut report behind them
    assert outside == [] and code == rc.EXIT_REFUSED and len(out.calls) == 2, (code, len(out.calls))
    assert out.taken == [whole[:5]], out.taken


def test_rw_w36_a_stream_that_takes_all_is_one_write_control(monkeypatch):
    whole = _whole(monkeypatch)
    out = _ShortOut(10 ** 9)
    code, lines, outside = _cli(monkeypatch, out)
    assert (code, out.calls, "".join(out.taken)) == (0, [whole], whole), (code, len(out.calls))


def test_rw_w36_a_stream_that_says_none_is_one_write_and_ends_non_zero(monkeypatch):
    # rx W36: None says nothing of how much was taken; the report is handed over once and never called delivered
    whole = _whole(monkeypatch)
    out = _ShortOut("none")
    code, lines, outside = _cli(monkeypatch, out)
    assert (code, out.calls) == (rc.EXIT_REFUSED, [whole]), (code, len(out.calls))
