"""Round rx, lane CAL2 (codex-rx/rx.out lines 19 and 35): the counting tool
reads a game only where the live pass reads it. No database. Each test named
test_rx_<item>_... is the proof of that item. Rules, names and keys are MADE
UP (the public test kit's synthetic revision)."""
import asyncio
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import review_calibrate as rc  # noqa: E402
import review_testkit as kit  # noqa: E402
import test_review_calibrate as base  # noqa: E402
import test_review_calibrate_pages as pages  # noqa: E402
import test_review_calibrate_seat as rcs  # noqa: E402
from test_admin_cheat_page_rv_sv import _cli, _walk  # noqa: E402
from test_review_calibrate_rw_cal import BIG, _HugeSession, _ShortOut  # noqa: E402
from test_review_calibrate_seat import rs  # noqa: E402,F401  (the synthetic revision fixture)


# -- W7: a seat record outside its stored shape (a decided-hit count of 10**400) is skipped as the pass skips it ---

def test_rx_w7_the_live_shape_check_refuses_the_huge_record():
    # the reference: the pass's own check (seat_evidence.record_fault) refuses the record the walk is handed
    rec = dict(rcs.records_of(rcs.KEY_GAP)[0]["rec"])
    assert rc.se.record_fault(rec) is None
    rec["dec"] = [BIG] + list(rec["dec"][1:])
    assert rc.se.record_fault(rec) == "dec"


def test_rx_w7_a_seat_game_with_a_huge_decided_hit_count_is_unreadable_and_enters_nothing(rs, monkeypatch):
    tally = _walk(rs, [rcs.KEY_GAP, rcs.KEY_QUIET], monkeypatch, _HugeSession)
    assert tally.domains.get("seat") == {"walked": 1, "skipped": {"unreadable": 1}}, tally.domains
    sp = tally.spread["seat.decided_hits"]
    # the quiet game alone: its two seats, 7 and 21; the huge game's numbers are in no measure and no maximum
    assert (sp["present"], sp["n"], sp["max"]) == (2, 2, 21), sp
    assert sorted(sp["values"]) == [7, 21]
    got = base.counts(tally)
    # the gap game is evaluated by no rule: each rule counts the quiet game only
    assert got.get(kit.ID_GAP, (0,))[0] == 1 and got.get(kit.ID_NOT_GAP, (0,))[0] == 1, got


def test_rx_w7_the_same_walk_without_the_huge_count_reads_both_games_control(rs, monkeypatch):
    tally = _walk(rs, [rcs.KEY_GAP, rcs.KEY_QUIET], monkeypatch, rcs.SeatSession)
    assert tally.domains.get("seat", {}).get("skipped") == {}, tally.domains
    assert tally.spread["seat.decided_hits"]["n"] == 4


# -- W7 siblings: the card, identity and combat readers ask their own lane's live shape check -----------------------

class _OutOfShape(pages.PageSession):
    """The planted three-domain world, every record of `table` carrying one key outside its lane's layout."""
    table = None

    def _answer(self, sql, b):
        got = super()._answer(sql, b)
        if self.table and ("FROM %s WHERE" % self.table) in sql:
            got = [dict(r, payload=dict(r["payload"], zz_outside=1)) for r in got]
        return got


def _domains(rs, table):
    world = pages.three_domains()
    session = type("S", (_OutOfShape,), {"table": table})
    return asyncio.run(rc.walk_db(rs, lambda: session(world), 41)).domains


@pytest.mark.parametrize("table, domain, word", [
    ("card_evidence", "card", "fault"),
    ("identity_clock_evidence", "identity", "unreadable"),
    ("combat_evidence", "combat", "rebuild_fault"),
])
def test_rx_w7_a_record_outside_its_lanes_shape_is_skipped_by_the_pass_word(rs, table, domain, word):
    got = _domains(rs, table)
    assert got.get(domain, {}).get("skipped") == {word: 1}, got
    others = [d for d in ("card", "identity", "combat") if d != domain]
    assert all(got.get(d, {}).get("skipped") == {} for d in others), got


def test_rx_w7_the_planted_records_are_read_by_every_lane_control(rs):
    got = _domains(rs, None)
    assert all(got.get(d, {}).get("skipped") == {} for d in ("card", "identity", "combat")), got


# -- W36: a descriptorless stream whose write says None is never counted as having taken the report --------------

def test_rx_w36_a_stream_saying_none_after_taking_nothing_ends_non_zero(monkeypatch):
    class _NoneTakesNothing(_ShortOut):
        def write(self, s):
            self.calls.append(s)
            self.taken.append("")
            return None
    out = _NoneTakesNothing(0)
    code, _lines, outside = _cli(monkeypatch, out)
    assert outside == [] and code == rc.EXIT_REFUSED and len(out.calls) == 1, (code, len(out.calls))


def test_rx_w36_a_stream_counting_the_whole_report_is_one_write_control(monkeypatch):
    out = _ShortOut(10 ** 9)
    code, _lines, outside = _cli(monkeypatch, out)
    assert outside == [] and code == 0 and len(out.calls) == 1, (code, len(out.calls))
