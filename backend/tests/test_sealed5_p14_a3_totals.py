"""The third wire amendment's totals (`a3_tot`, under caps bit 128), and what the bit says of three older figures: how
far back the own positions reached, the ordinary velocity runs apart from the others, and the sampler's one pace.

Every record here is SYNTHETIC. The expected numbers are written in this file and not read from the module.
"""

import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_measures as rm  # noqa: E402

VCHG = 2                          # the caps bit of the section that holds the velocity list
WALL, OWN_STEP = 2, 4             # causes of a velocity run: a surface, the game's own move step
A1_FIGURES = ("n", "no_sight", "mean", "sd", "size")
A2_FIGURES = ("n", "mean", "sd", "up_mean", "up_sd", "skip")


def _read(name, rec, seat=fx.SEAT_A):
    view = cm.pair_view(fx.records(rec, None))
    entry = rm.REGISTRY[name]
    return [entry.impl[0](c, None) for c in cm.combat_subjects(view)[entry.subject]]


def _one(name, rec):
    value, = _read(name, rec)
    return value


def _aimed(rec):
    """Samples in every aim set: five of each, so that nothing is None for want of one."""
    fields = [f[0] for f in cm.SPEC["a1sum"][2]]
    rec["a1sum"] = [[dict(n=5, mean=-3, sd=4, no_sight=2)[f] for f in fields] for _s in range(4)]
    for key in ("a1s", "a1p", "a1m", "a1n"):
        rec[key][0] = 5
    return rec


def _new(l_hat=20, p50=16667, **totals):
    rec = fx.third(fx.amend(_aimed(fx.empty_record())), **totals)
    rec["l_hat"], rec["frame_p50_us"] = l_hat, p50
    rec["a2h"] = [[5] + [0] * 15 for _s in range(4)]
    rec["a2sum"] = [[5, 1, 2, 3, 4, 0] for _s in range(4)]
    cm.check_record(rec)
    return rec


def _old(l_hat=20, p50=16667):
    rec = _aimed(fx.empty_record())
    rec["l_hat"], rec["frame_p50_us"] = l_hat, p50
    cm.check_record(rec)
    return rec


def _known(rec):
    """The older aim sets that answer their count."""
    return [s for s in ("a1s", "a1p", "a1m", "a1n") if _one("rec.a1sum.%s.n" % s, rec) == 5]


# -- the row ------------------------------------------------------------------------------

def test_a3_the_totals_are_one_row_of_four_named_values():
    rec = _new(a1m_short=1, a1n_short=2, plain=57, plain_turn=1204)
    assert rec["a3_tot"] == [1, 2, 57, 1204]
    assert cm.dumps(rec).endswith(',"a3_tot":[1,2,57,1204]}')
    row = cm.pair_view(fx.records(rec, None))["record"][0]
    assert row["a3_tot"] == {"a1m_short": 1, "a1n_short": 2, "plain": 57, "plain_turn": 1204}


def test_a3_the_row_is_never_trimmed_and_a_cut_list_still_adds_up():
    rec = _moved(_new(plain=9999999, plain_turn=3142), WALL, WALL, WALL)
    cut = json.loads(cm.budget_record(rec, len(cm.dumps(rec)) - 1))
    assert cut["a3_tot"] == [0, 0, 9999999, 3142]
    assert (len(cut["vchg"]), cut["omit"]["vchg"]) == (2, 1)
    assert _one("rec.faults", cut) == [] and _one("rec.vchg.caused", cut) == 3


# -- how far back the own positions reached -----------------------------------------------

@pytest.mark.parametrize("total, gone", [("a1m_short", "m"), ("a1n_short", "n")])
def test_a3_one_short_sample_leaves_its_set_and_the_set_beside_it_without_a_figure(total, gone):
    rec = _new(**{total: 1})
    kept = {"m": "n", "n": "m"}[gone]
    assert {_one("rec.a1sum.a1%s.%s" % (gone, f), rec) for f in A1_FIGURES} == {None}
    assert {_one("rec.a2sum.a2%s.%s" % (gone, f), rec) for f in A2_FIGURES} == {None}
    assert None not in {_one("rec.a1sum.a1%s.%s" % (kept, f), rec) for f in A1_FIGURES}
    assert None not in {_one("rec.a2sum.a2%s.%s" % (kept, f), rec) for f in A2_FIGURES}
    assert _known(rec) == ["a1s", "a1p", "a1" + kept]
    whole = _one("rec.a1sum", rec)
    assert [s for s in sorted(whole) if whole[s] is None] == ["a1" + gone]
    assert _one("rec.a3_tot." + total, rec) == 1


@pytest.mark.parametrize("l_hat, p50", [(600000, 16667), (-1, 16667), (20, 0)])
def test_a3_a_record_that_counted_no_short_sample_is_read_whatever_its_delay(l_hat, p50):
    assert _known(_new(l_hat, p50)) == ["a1s", "a1p", "a1m", "a1n"]


# An older record kept 64 positions, one a frame: 64 x 16.667 ms = 1066.688 ms.
@pytest.mark.parametrize("l_hat, p50, known", [
    (20, 16667, ["a1m", "a1n"]),
    (322, 16667, ["a1m", "a1n"]),       # 3 x 322 + 100 = 1066 ms
    (323, 16667, ["a1m"]),              # 3 x 323 + 100 = 1069 ms
    (533, 16667, ["a1m"]),              # 2 x 533 = 1066 ms
    (534, 16667, []),                   # 2 x 534 = 1068 ms
    (32, 1000, ["a1m"]),                # 64 ms kept, 2 x 32 = 64 ms wanted: just enough
    (33, 1000, []),
    (0, 1000, ["a1m"]),                 # no delay, and 100 ms wanted of the closest approach
    (0, 1563, ["a1m", "a1n"]),          # 100.032 ms kept
    (-1, 16667, []),                    # the delay is not known
    (20, 0, []),                        # no frame was counted
])
def test_a3_an_older_record_is_read_where_its_positions_reached(l_hat, p50, known):
    rec = _old(l_hat, p50)
    assert _known(rec) == ["a1s", "a1p"] + known
    assert _known(fx.amend(rec)) == ["a1s", "a1p"] + known
    assert _one("rec.a3_tot.a1m_short", rec) is None and _one("rec.a3_tot.a1n_short", rec) is None


def _sums(rec):
    return {c["source"]: c for c in cm.contributions(fx.records(rec, None))}


def test_a3_a_short_set_joins_no_sum_and_is_named_with_the_reason():
    got = _sums(_new(a1n_short=3))
    assert got["meas"]["withheld"] == {"a1n": ["a1n_short"], "a2n": ["a1n_short"]}
    assert got["meas"]["sums"]["a1m"][0] == 5 and got["meas"]["sums"]["a2m"][0] == 5
    assert not {"a1n", "a2n"} & set(got["meas"]["sums"])
    assert got["self"]["withheld"] == {} and set(got["self"]["sums"]) == {"a1s", "a1p", "a2s", "a2p"}


def test_a3_an_older_short_set_joins_no_sum_either():
    got = _sums(_old(323))
    assert got["meas"]["withheld"] == {"a1n": ["frame_p50_us", "l_hat"]}
    assert got["meas"]["sums"]["a1m"][0] == 5 and "a1n" not in got["meas"]["sums"]
    assert _sums(_old(322))["meas"]["withheld"] == {}                # control


def test_a3_a_lost_sample_and_a_short_one_are_both_named():
    rec = _new(a1m_short=1)
    rec["drop"][cm.DROP_FIELDS.index("vol_s")] = 1
    assert _sums(rec)["meas"]["withheld"] == {
        "a1m": ["vol_s", "a1m_short"], "a2m": ["vol_s", "a1m_short"], "a1n": ["vol_s"], "a2n": ["vol_s"]}


# -- the velocity runs --------------------------------------------------------------------

def _run(cause):
    return fx.named_row("vchg", pid=1, s_init=5, stamp=100, cause=cause, ovx=100, ovy=0, nvx=0, nvy=100)


def _moved(rec, *causes, omitted=0):
    rec["caps"] |= VCHG
    rec["vchg"] = [_run(c) for c in causes]
    rec["omit"]["vchg"] = omitted
    rec["r_tot"][cm.IX["r_tot"]["vchg"]] = len(causes) + omitted
    cm.check_record(rec)
    return rec


RUNS = ("rec.r_tot.vchg", "rec.a3_tot.plain", "rec.a3_tot.plain_turn", "rec.vchg.caused")


def _runs(rec):
    return [_one(name, rec) for name in RUNS]


def test_a3_the_ordinary_runs_the_largest_turn_and_the_others_are_read_apart():
    rec = _moved(_new(plain=50, plain_turn=41), WALL, WALL | OWN_STEP, omitted=3)
    assert _runs(rec) == [55, 50, 41, 5]
    assert _one("rec.faults", rec) == []


def test_a3_the_older_count_keeps_its_meaning_in_every_record():
    # the same 55 runs, written by a client without the bit: 50 of them in the one count with the others
    old = _moved(_old(), WALL, WALL | OWN_STEP, OWN_STEP, omitted=52)
    assert _runs(old) == [55, None, None, None]
    assert _one("rec.faults", old) == []


@pytest.mark.parametrize("plain, counted", [(12, 17), (9994, 9999), (9995, 9999), (30000, 9999)])
def test_a3_the_older_count_ends_where_an_older_client_ended_it(plain, counted):
    rec = _moved(_new(plain=plain, plain_turn=41), WALL, WALL, omitted=3)
    assert _runs(rec) == [counted, plain, 41, 5]


def test_a3_a_velocity_list_marked_incomplete_has_no_run_figure():
    rec = _moved(_new(plain=50, plain_turn=41), WALL)
    assert _runs(rec) == [51, 50, 41, 1]                                      # control
    rec["drop"][cm.DROP_FIELDS.index("unkeyed")] = 1
    assert _runs(rec)[1:] == [None, None, None]


def test_a3_no_ordinary_run_is_a_count_of_nought_and_no_turn():
    assert _runs(_moved(_new(), WALL)) == [1, 0, None, 1]
    assert _runs(_moved(_new(plain=2))) == [2, 2, 0, 0]             # two runs that did not turn


def test_a3_a_list_that_was_not_collected_has_no_run_figure():
    assert _runs(_new()) == [None, None, None, None]


@pytest.mark.parametrize("rec, faults", [
    (lambda: _moved(_new(plain=1, plain_turn=5), OWN_STEP), ["plain"]),       # an ordinary run in the list
    (lambda: _moved(_new(plain_turn=5), WALL), ["plain"]),                    # a turn, and no run to turn
    (lambda: _new(plain=1), ["plain"]),                                       # runs of a list not collected
    (lambda: _moved(_new(plain=1, plain_turn=5), WALL | OWN_STEP), []),
    (lambda: _moved(_old(), OWN_STEP), []),                                   # an older record lists them all
])
def test_a3_a_total_that_does_not_fit_the_list_is_named_as_a_fault(rec, faults):
    assert _one("rec.faults", rec()) == faults


# -- the sampler's one pace ---------------------------------------------------------------

REACT = ("b1.react.first", "b1.react.aim_on", "b1.react.err")


def _reacted(rec_of, points=(fx.point(),), onset=0):
    """One reaction of each player, both begun at `onset`: the recording player's own row and the copy's."""
    rec = fx.empty_record()
    rec["tb"] = [list(p) for p in points]
    rec["rx_s"] = [fx.named_row("rx_s", onset=onset, aim_on=120, first=260, err=15)]
    rec["rx_o"] = [fx.named_row("rx_o", onset=onset, aim_on=130, first=270, err=16)]
    return rec_of(fx.amend(rec))


def _reactions(own=True, copy=True):
    """What the three figures answer, the own row's first: a row not kept has none of them."""
    rows = {"b1.react.first": (260, 270), "b1.react.aim_on": (120, 130), "b1.react.err": (15, 16)}
    return {n: [a if own else None, b if copy else None] for n, (a, b) in rows.items()}


def test_a3_a_reaction_is_read_at_one_pace_and_not_at_the_frames():
    paced, not_paced = _reacted(fx.third), _reacted(lambda r: r)
    assert {n: _read(n, paced) for n in REACT} == _reactions()
    assert {n: _read(n, not_paced) for n in REACT} == _reactions(own=False, copy=False)
    # the rows stay, and so do the counts of what was sampled
    assert _read("b1.react.account", not_paced) == ["self", "meas"]
    assert [_one("rec.a1_tot." + f, not_paced) for f in ("rx_on_s", "rx_on_o")] == [1, 1]


# The sampler takes one sample a frame at most: 33.334 ms is 30 frames a second, 50 ms is 20.
@pytest.mark.parametrize("p50, kept", [(1, True), (33334, True), (34000, True), (34001, False), (50000, False), (0, False)])
def test_a3_a_reaction_is_read_only_where_the_frames_kept_the_pace(p50, kept):
    rec = _reacted(fx.third)
    rec["frame_p50_us"] = p50
    cm.check_record(rec)
    assert {n: _read(n, rec) for n in REACT} == _reactions(own=kept, copy=kept)


@pytest.mark.parametrize("longest, kept", [(21000, True), (34000, True), (34001, False), (2500000, False), (0, False)])
def test_a3_a_copys_reaction_needs_the_longest_frame_of_its_point(longest, kept):
    """The copy's row is of the other player and timed by the recording seat's frames, of which the median says
    nothing about one long one; a point that counted no frame says nothing at all. The own row stays as it is."""
    rec = _reacted(fx.third, points=(fx.point(dt_max_us=longest),))
    assert _one("rec.frame_p50_us", rec) == 16667
    assert {n: _read(n, rec) for n in REACT} == _reactions(copy=kept)
    assert _read("b1.react.account", rec) == ["self", "meas"]


# A first point of 4 s with one frame of 2 s in it, and a second one, 6 s behind its end, without.
STALLED = (fx.point(0, real=4000, srv=4000, dt_max_us=2000000),
           fx.point(1, ps=10000, real=4000, srv=4000, dt_max_us=20000))


@pytest.mark.parametrize("onset, kept", [(100, False), (7000, False), (10100, True), (13900, True), (13990, False)])
def test_a3_a_copys_reaction_asks_the_point_it_began_in(onset, kept):
    """Not known behind the stall of its own point, between two points, and within the last frame of one."""
    rec = _reacted(fx.third, points=STALLED, onset=onset)
    assert {n: _read(n, rec) for n in REACT} == _reactions(copy=kept)
    assert cm.pair_view(fx.records(rec, None))["react"][0]["copy_paced"] == [kept]


def test_a3_each_row_of_a_copy_answers_for_itself():
    rec = _reacted(fx.third, points=STALLED, onset=100)
    rec["rx_o"].append(fx.named_row("rx_o", onset=10100, aim_on=140, first=280, err=17))
    assert _read("b1.react.first", rec) == [260, None, 280]


def test_a3_the_view_says_which_reactions_were_taken_at_one_pace():
    paced = cm.pair_view(fx.records(_reacted(fx.third), None))["react"][0]
    not_paced = cm.pair_view(fx.records(_reacted(lambda r: r), None))["react"][0]
    assert paced["even_pace"] is True and "even_pace" not in not_paced
    assert paced["copy_paced"] == [True] and "copy_paced" not in not_paced
    assert paced["own"] == not_paced["own"] and paced["own"][0]["first"] == 260
