"""The aim summaries one by one, and how long after a shot a block was pressed.
Every value here is made up."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_measures as rm  # noqa: E402


def read(name, owner, meas=None):
    entry = rm.REGISTRY[name]
    view = cm.pair_view(fx.records(owner, meas))
    return [entry.impl[0](c, None) for c in cm.combat_subjects(view)[entry.subject]]


def _aimed():
    rec = fx.empty_record()
    fields = [f[0] for f in cm.SPEC["a1sum"][2]]
    rec["a1sum"][0] = [dict(n=5, mean=-3, sd=4, no_sight=2)[f] for f in fields]
    return rec


def test_each_figure_of_an_aim_set_is_a_measure_of_its_own():
    rec = _aimed()
    got = {p: read("rec.a1sum.a1s." + p, rec) for p in ("n", "mean", "sd", "size", "no_sight")}
    assert got == {"n": [5], "mean": [-3], "sd": [4], "size": [5], "no_sight": [2]}


def test_a_set_without_a_sample_has_a_count_and_nothing_else():
    rec = _aimed()
    rec["l_hat"] = 20                                            # known: the positions kept reached far enough
    got = {p: read("rec.a1sum.a1m." + p, rec) for p in ("n", "mean", "sd", "size")}
    assert got == {"n": [0], "mean": [None], "sd": [None], "size": [None]}


def test_a_record_of_another_version_gives_no_aim_figure():
    rec = _aimed()
    rec["consts"] = 2
    assert read("rec.a1sum.a1s.n", rec) == [None]


def _pressed(press=1200):
    """Seat A blocks against the gun of seat B (the shared four-shot gun of the
    fixtures); the block was sent at stamp nought plus one."""
    gun_own, gun_seen = fx.a24_pair()
    victim, shooter = gun_seen, gun_own
    victim["b5_s"] = [fx.named_row("b5_s", tb=1, kind=1, ord=0, press=press - 1, open=press, len=300,
                                   len_g=300, cd=1000, gap_prev=-1, fr=17)]
    return victim, shooter


def _stamps(victim, shooter):
    view = cm.pair_view(fx.records(victim, shooter))
    (d,) = [d for d in view["directions"] if d["owner"] == fx.SEAT_B]
    return sorted(s["stamp"] for c in d["cycles"] for s in c["shots"])


NAME = "b5.ctl.press_after_shot"


def test_the_time_runs_from_the_latest_shot_before_the_press():
    stamps = _stamps(*_pressed())
    assert len(stamps) == 4 and stamps[0] < stamps[1] < stamps[2]
    assert read(NAME, *_pressed(stamps[1] + 30)) == [30]
    assert read(NAME, *_pressed(stamps[1])) == [0]
    assert read(NAME, *_pressed(stamps[0] - 5)) == [None]        # no shot came before it


@pytest.mark.parametrize("field", ["noammo", "separate", "cycles"])
def test_shots_that_are_not_all_listed_give_no_time(field):
    first = _stamps(*_pressed())[0]
    victim, shooter = _pressed(first + 30)
    assert read(NAME, victim, shooter) == [30]                   # control
    victim["tot_o"][cm.TOT[field]] += 1
    assert read(NAME, victim, shooter) == [None]
