"""Game measures: a count that a cut list cannot give, and a figure the client
writes where it measured nothing, answer None. The cut lists that still give a
lower bound are in test_sealed5_at_least.py. Every level here is made up."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import review_measures as rm  # noqa: E402
import review_testkit as tk  # noqa: E402

PARAMS = tk.synthetic_doc()["measure_params"]
T = 5_000_000


def read(name, records, seat=0):
    entry = rm.REGISTRY[name]
    ctx = rm.Ctx(records, seat if entry.subject == "seat" else None, tk.MATCH, set(), PARAMS, {})
    return entry.impl[0](ctx, PARAMS[entry.family] if entry.family else None)


def _omit(**cut):
    return dict(tk.rec()["omit"], **cut)


def _blocks():
    """Seat A sent three blocks, seat B recorded the first; the third lies
    inside the made-up in-flight span before A's last stamp."""
    a = tk.rec(blk_sent=[[T, 0, 0, 10], [T + 4000, 0, 0, 10], [T + 9000, 0, 0, 10]])
    b = tk.rec(rounds=[3, 5], blk_recv=[[T, 0, 0, T + 40, 1]])
    return a, b


UNRECORDED = "seat.blocks_unrecorded_by_other"


def test_blocks_the_other_seat_never_recorded_are_counted_on_whole_lists():
    a, b = _blocks()
    assert read(UNRECORDED, tk.game(a, b)) == 1
    b["blk_recv"].append([T + 4000, 0, 0, T + 4040, 1])
    assert read(UNRECORDED, tk.game(a, b)) == 0                  # a true nought
    assert read(UNRECORDED, tk.game(tk.rec(), tk.rec(rounds=[3, 5]))) == 0      # no block at all


def test_a_cut_list_of_the_other_seat_gives_no_count():
    a, b = _blocks()
    b["omit"] = _omit(blk_recv=1)
    assert read(UNRECORDED, tk.game(a, b)) is None



@pytest.mark.parametrize("name", ["seat.blocks_case_a_late", "seat.blocks_case_b", "seat.blocks_case_c"])
def test_the_block_cases_need_every_received_hit(name):
    a, b = _blocks()
    assert read(name, tk.game(a, b)) == 0                        # control
    a["omit"] = _omit(hit_recv=1)
    assert read(name, tk.game(a, b)) is None


@pytest.mark.parametrize("points,said", [(0, None), (1, None), (2, 100), (30, 100)])
def test_a_drift_needs_two_points(points, said):
    a = tk.rec(drift=[100 if points > 1 else 0, points, 0])
    records = tk.game(a, tk.rec(rounds=[3, 5]))
    assert read("game.drift_first", records) == said
    assert read("game.drift_second", records) == 100             # the other record's own
    assert read("game.drift_sum", records) == (None if said is None else 200)


def test_a_drift_of_nought_over_many_points_is_a_reading():
    records = tk.game(tk.rec(drift=[0, 30, 0]), tk.rec(rounds=[3, 5]))
    assert read("game.drift_first", records) == 0 and read("game.drift_sum", records) == 100


def test_a_cadence_without_a_gap_is_not_known():
    name = "seat.cadence_interval_median"
    assert read(name, tk.game()) == 33
    assert read(name, tk.game(tk.rec(cad=[0, 0, 0, 0, 1]))) is None
    assert read(name, tk.game(tk.rec(cad=[0, 0, 0, 9, 40]))) == 0


def test_an_unmeasured_published_frame_rate_is_not_known():
    assert read("seat.published_fps", tk.game()) == 60
    assert read("seat.published_fps", tk.game(tk.rec(other_pub=[0, 45, 100, 20, 30, 25]))) is None


def _buckets(rtt):
    row = [[0, 100, 100, 10, 30, 40], [1, 100, 100, 10, 30, 40]]
    return tk.game(tk.rec(age_b=row), tk.rec(rounds=[3, 5], age_b=row, rtt=rtt))


def test_a_record_that_took_no_ping_gives_no_budget():
    assert read("game.age_sum_budget", _buckets([40, 90])) == 57            # half of both, and the made-up slack
    assert read("game.age_sum_excess", _buckets([40, 90])) == 80 - 57
    assert read("game.age_sum_budget", _buckets([0, 0])) is None
    assert read("game.age_sum_excess", _buckets([0, 0])) is None
    assert read("game.age_sum_median", _buckets([0, 0])) == 80              # needs no ping
