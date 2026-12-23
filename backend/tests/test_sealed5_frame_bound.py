"""How far apart two seats can see one moment for their frames alone is a time:
the longest frame of each seat in the point the moment lies in, never the number
of frames a window lasted, never a frame of another point, and no answer where a
seat's record does not say it. A block's start against the expected one is read
on the blocking player's seat alone, so only that seat's longest frame counts."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402


POINTS = ((0, 6000), (6500, 5000), (12000, 4000))                # start and length; a block at 7000 lies in the second
EVEN = (16667, 16667, 16667)                                     # the longest frame of each point, as short as the median


def _points(longest, shift):
    """One seat's list of points; a point whose longest frame is None is not listed."""
    return [fx.point(i, ps=cm.wrap(POINTS[i][0] + shift), srv=POINTS[i][1], dt_max_us=us)
            for i, us in enumerate(longest) if us is not None]


def _row(victim_us, shooter_us, late=10, medians=(16667, 16667), frames=17, tb=7000, shift=0):
    """The bound and the difference of one block that opened `late` ms after the expected moment."""
    victim, shooter = fx.empty_record(), fx.empty_record()
    victim["frame_p50_us"], shooter["frame_p50_us"] = medians
    victim["tb"], shooter["tb"] = _points(victim_us, shift), _points(shooter_us, shift)
    stamp = cm.wrap(tb + shift)
    victim["b5_s"] = [fx.named_row("b5_s", tb=stamp, kind=1, ord=0, press=-200 + late, open=-200 + late, len=300,
                                   len_g=300, cd=1000, gap_prev=-1, fr=frames)]
    shooter["b5_o"] = [fx.named_row("b5_o", tb=stamp, kind=1, ord=0, ta=60, open_c=-140, started=1,
                                    len_c=300, len_cg=300, o_pred=-200, cd_c=1000, gap_prev_s=-1,
                                    fr=frames)]
    (row,) = cm.blocks(victim, shooter)
    return row["frame_bound"], row["d_pred_lo"], row["d_pred"], row["d_pred_hi"]


def test_the_bound_is_the_longest_frame_of_each_seat():
    fast = (1000, 1000)
    assert _row((1000, 16000, 1000), (1000, 4000, 1000), medians=fast) == (20, -6, 10, 26)
    assert _row((1000, 16667, 1000), (1000, 6944, 1000), medians=fast) == (24, -7, 10, 27)   # a part counts whole


def test_the_bound_is_never_less_than_the_medians():
    assert _row((16667, 9000, 16667), (16667, 9000, 16667)) == _row(EVEN, EVEN) == (34, -7, 10, 27)


def test_a_longer_window_does_not_widen_the_bound():
    assert _row(EVEN, EVEN, frames=17) == _row(EVEN, EVEN, frames=170)


def test_one_long_frame_in_that_point_gives_no_value_on_the_wrong_side():
    assert _row(EVEN, EVEN, late=-90) == (34, -107, -90, -73)    # control: no such frame in any point
    assert _row((16667, 100000, 16667), EVEN, late=-90) == (117, -190, -90, 10)


def test_a_long_frame_of_the_shooter_moves_the_sum_alone():
    assert _row(EVEN, (16667, 100000, 16667), late=-90) == (117, -107, -90, -73)


@pytest.mark.parametrize("seat", [0, 1])
@pytest.mark.parametrize("longest", [(100000, 16667, 16667), (16667, 16667, 100000)])
def test_the_same_frame_in_another_point_changes_nothing(seat, longest):
    said = [EVEN, EVEN]
    said[seat] = longest
    assert _row(*said, late=-90) == (34, -107, -90, -73)


def test_a_difference_beyond_the_bound_still_shows():
    long = (16667, 100000, 16667)
    assert _row(long, EVEN, late=-250) == (117, -350, -250, -150)
    assert _row(long, EVEN, late=250) == (117, 150, 250, 350)


@pytest.mark.parametrize("us", [None, 0])
def test_a_point_not_listed_or_without_a_counted_frame_gives_no_bound(us):
    assert _row((16667, us, 16667), EVEN) == (None, None, 10, None)


@pytest.mark.parametrize("us", [None, 0])
def test_a_point_the_shooter_does_not_know_leaves_the_blocking_players_own(us):
    assert _row(EVEN, (16667, us, 16667)) == (None, -7, 10, 27)


@pytest.mark.parametrize("tb,known", [(6499, False), (6500, True), (11499, True), (11500, False), (11700, False)])
def test_a_moment_between_two_points_gives_no_bound(tb, known):
    assert (_row(EVEN, EVEN, tb=tb)[0] == 34) is known
    assert (_row(EVEN, EVEN, tb=tb)[0] is None) is not known


def test_a_point_over_the_wrap_of_the_server_clock_is_found():
    long = (16667, 100000, 16667)
    assert _row(long, EVEN, shift=2 ** 31 - 6800) == _row(long, EVEN)
