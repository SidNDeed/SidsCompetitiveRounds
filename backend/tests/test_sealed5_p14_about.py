"""Whom the third amendment's measures speak about (goes with SEALED-5's P11 and P14-about-combat_measures.patch)."""

import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402

FIGURES = ("n", "mean", "sd", "up_mean", "up_sd", "skip")
SOURCES = ("right", "echo", "charge", "card", "revive",
           "abs_right", "abs_echo", "abs_charge", "abs_card", "abs_revive", "abs_unsure")


@pytest.mark.parametrize("name, who", [("a2s", "row"), ("a2p", "row"), ("a2m", "other"), ("a2n", "other")])
def test_p14_an_aim_set_speaks_about_the_player_who_aimed(name, who):
    assert [cm.measure_about("combat.record", "rec.a2sum.%s.%s" % (name, f)) for f in FIGURES] == [who] * 6


def _named_seat(ctx, about):
    """The seat a check with this answer names on this row: the lower id's, the higher id's, or None."""
    lower = cm.about_is_lo(ctx, about)
    return None if lower is None else fx.SEAT_A if lower else fx.SEAT_B


def test_p14_a_check_on_block_sources_names_the_recorder_and_beside_the_others_aim_nobody():
    assert [cm.measure_about("combat.record", "rec.bsrc." + s) for s in SOURCES] == ["row"] * 11
    alone, mixed = (rr.rule_about(types.SimpleNamespace(
        scope="combat", subject="combat.record", when=("op", None, [("m", rm.REGISTRY[name]) for name in names])))
        for names in (("rec.bsrc.echo", "rec.bsrc.abs_unsure"), ("rec.bsrc.echo", "rec.a2sum.a2m.mean")))
    assert (alone, mixed) == ("row", "open")
    rows = cm.combat_subjects(cm.pair_view(fx.records(fx.empty_record(), fx.empty_record())))["combat.record"]
    assert [ctx.row["seat"] for ctx in rows] == [fx.SEAT_A, fx.SEAT_B]
    assert [_named_seat(ctx, alone) for ctx in rows] == [fx.SEAT_A, fx.SEAT_B]
    assert [_named_seat(ctx, mixed) for ctx in rows] == [None, None]


@pytest.mark.parametrize("name, who", [
    ("rec.a3_tot.a1m_short", "none"), ("rec.a3_tot.a1n_short", "none"),        # how the record was made
    ("rec.a3_tot.plain", "row"), ("rec.a3_tot.plain_turn", "row"), ("rec.vchg.caused", "row"),
    ("rec.r_tot.vchg", "row"),                                                   # as before
])
def test_p14_the_velocity_runs_speak_about_the_recorder_and_the_position_counts_about_nobody(name, who):
    assert cm.measure_about("combat.record", name) == who
