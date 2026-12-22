"""How far apart two seats can see one moment for their frames alone is a time:
one frame of each seat, never the number of frames a window lasted."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402


def _row(us_victim, us_shooter, frames=17):
    victim, shooter = fx.empty_record(), fx.empty_record()
    victim["frame_p50_us"], shooter["frame_p50_us"] = us_victim, us_shooter
    victim["b5_s"] = [fx.named_row("b5_s", tb=7000, kind=1, ord=0, press=7195, open=7200, len=300,
                                   len_g=300, cd=1000, gap_prev=-1, fr=frames)]
    shooter["b5_o"] = [fx.named_row("b5_o", tb=7000, kind=1, ord=0, ta=60, open_c=7260, started=1,
                                    len_c=300, len_cg=300, o_pred=7190, cd_c=1000, gap_prev_s=-1,
                                    fr=frames)]
    (row,) = cm.blocks(victim, shooter)
    return row["frame_bound"], row["d_pred_lo"], row["d_pred"], row["d_pred_hi"]


def test_the_bound_is_one_frame_of_each_seat():
    assert _row(16000, 4000) == (20, -10, 10, 30)
    assert _row(16667, 6944) == (24, -14, 10, 34)                # part of a millisecond counts whole


def test_a_longer_window_does_not_widen_the_bound():
    assert _row(16000, 4000, frames=17) == _row(16000, 4000, frames=170)


def test_without_a_frame_time_there_is_no_bound():
    assert _row(16000, 0) == (None, None, 10, None)
