"""How late frames alone can make a block's moments is a time: the longest frame
of the moment's own seat in the point the moment lies in, never the number of
frames a window lasted, never a frame of another point, and no answer where a
seat's record does not say it. A block's start against the expected one lies
between two moments of the blocking player's seat, the press and the sending; the
two games' starts have the arrival on the other seat beside them."""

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
    """The bound and the difference of one block sent at `tb` that opened `late` ms after the expected moment, so it
    was pressed at tb - 200 + late; the other seat read it at tb + 60."""
    victim, shooter = fx.empty_record(), fx.empty_record()
    victim["frame_p50_us"], shooter["frame_p50_us"] = medians
    victim["caps"] = fx.CAPS_ALL                                 # the deaths were collected, and there were none
    victim["tb"], shooter["tb"] = _points(victim_us, shift), _points(shooter_us, shift)
    stamp = cm.wrap(tb + shift)
    victim["b5_s"] = [fx.named_row("b5_s", tb=stamp, kind=1, ord=0, press=-200 + late, open=-200 + late, len=300,
                                   len_g=300, cd=1000, gap_prev=-1, fr=frames)]
    shooter["b5_o"] = [fx.named_row("b5_o", tb=stamp, kind=1, ord=0, ta=60, open_c=60, started=1,
                                    len_c=300, len_cg=300, o_pred=-200, cd_c=1000, gap_prev_s=-1,
                                    fr=frames)]
    (row,) = cm.blocks(victim, shooter)
    return row["frame_bound"], row["d_pred_lo"], row["d_pred"], row["d_pred_hi"]


def test_the_bound_is_the_longest_frame_at_each_moment():
    fast = (1000, 1000)
    assert _row((1000, 16000, 1000), (1000, 4000, 1000), medians=fast) == (36, -22, 10, 42)
    assert _row((1000, 16667, 1000), (1000, 6944, 1000), medians=fast) == (41, -24, 10, 44)  # a part counts whole


def test_the_bound_is_never_less_than_the_medians():
    assert _row((16667, 9000, 16667), (16667, 9000, 16667)) == _row(EVEN, EVEN) == (51, -24, 10, 44)


def test_a_longer_window_does_not_widen_the_bound():
    assert _row(EVEN, EVEN, frames=17) == _row(EVEN, EVEN, frames=170)


def test_one_long_frame_in_that_point_gives_no_value_on_the_wrong_side():
    assert _row(EVEN, EVEN, late=-90) == (51, -124, -90, -56)    # control: no such frame in any point
    assert _row((16667, 100000, 16667), EVEN, late=-90) == (217, -290, -90, 110)


def test_a_long_frame_of_the_shooter_moves_the_sum_alone():
    assert _row(EVEN, (16667, 100000, 16667), late=-90) == (134, -124, -90, -56)


@pytest.mark.parametrize("seat", [0, 1])
@pytest.mark.parametrize("longest", [(100000, 16667, 16667), (16667, 16667, 100000)])
def test_the_same_frame_in_another_point_changes_nothing(seat, longest):
    said = [EVEN, EVEN]
    said[seat] = longest
    assert _row(*said, late=-90) == (51, -124, -90, -56)


def test_a_press_and_a_sending_in_two_points_are_not_compared():
    """Pressed at 5950, in the first point; sent at 6600, in the second. The control has the same 650 ms from press to
    sending with both in the second point: pressed at 6550, sent at 7200."""
    assert _row(EVEN, EVEN, tb=6600, late=-450) == (None, None, None, None)
    assert _row(EVEN, EVEN, tb=7200, late=-450) == (51, -484, -450, -416)


def test_a_difference_beyond_the_bound_still_shows():
    assert _row((16667, 100000, 16667), EVEN, late=-250) == (217, -450, -250, -50)
    assert _row((16667, 50000, 16667), EVEN, late=150) == (117, 50, 150, 250)     # its message came in the wait


@pytest.mark.parametrize("us", [None, 0])
def test_a_point_not_listed_or_without_a_counted_frame_gives_no_bound(us):
    assert _row((16667, us, 16667), EVEN) == (None, None, None, None)


@pytest.mark.parametrize("us", [None, 0])
def test_a_point_the_shooter_does_not_know_leaves_the_blocking_players_own(us):
    assert _row(EVEN, (16667, us, 16667)) == (None, -24, 10, 44)


# pressed 190 before the sending and read 60 after it; the second point is 6500 to 11500, and a block's own
# sending comes within the wait and two frames, 234 ms, after its press
@pytest.mark.parametrize("tb,own,both", [
    (6499, False, False), (6689, False, False), (6690, True, True), (11439, True, True), (11440, True, False),
    (11455, True, False), (11456, False, False), (11500, False, False), (11700, False, False), (12100, False, False)])
def test_a_moment_between_two_points_gives_no_bound(tb, own, both):
    bound, *ends = _row(EVEN, EVEN, tb=tb)
    assert ends == ([-24, 10, 44] if own else [None] * 3)
    assert bound == (51 if both else None)


def test_a_block_that_did_not_open_on_a_seat_has_no_bound_for_it():
    victim, shooter = fx.empty_record(), fx.empty_record()
    victim["tb"], shooter["tb"] = [fx.point(srv=3000000, real=3000000)], [fx.point(srv=3000000, real=3000000)]
    victim["caps"] = fx.CAPS_ALL

    def ends(opened, copied):
        victim["b5_s"] = [fx.named_row("b5_s", tb=7000, kind=1, ord=0, press=-190, open=opened, len=300,
                                       len_g=300, cd=1000, gap_prev=-1, fr=17)]
        shooter["b5_o"] = [fx.named_row("b5_o", tb=7000, kind=1, ord=0, ta=60, open_c=copied, started=1,
                                        len_c=300, len_cg=300, o_pred=-200, cd_c=1000, gap_prev_s=-1, fr=17)]
        (row,) = cm.blocks(victim, shooter)
        return row["frame_bound"], row["d_open"], row["d_pred_lo"], row["d_pred_hi"]

    assert None not in ends(-190, 60)                                              # control
    assert ends(cm.OPEN_NEVER, 60) == (None, None, None, None)
    assert ends(-190, cm.OPEN_NEVER)[:2] == (None, None) and None not in ends(-190, cm.OPEN_NEVER)[2:]


def test_a_point_over_the_wrap_of_the_server_clock_is_found():
    long = (16667, 100000, 16667)
    assert _row(long, EVEN, shift=2 ** 31 - 6800) == _row(long, EVEN)
