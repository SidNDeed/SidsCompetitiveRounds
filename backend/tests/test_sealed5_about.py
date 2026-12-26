"""Whom a combat finding is about: the player the check speaks about, never the
one whose record happens to hold the row, and nobody where that is not decided.
Every level here is made up."""

import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402

LO, HI = fx.SEAT_A, fx.SEAT_B
ID_ANY = "r0000e511"
OWN = tk.cmp(tk.M("rec.tot_s.units"), "gt", tk.V(3))
OTHERS = tk.cmp(tk.M("rec.tot_o.units"), "gt", tk.V(3))
MADE = tk.cmp(tk.M("rec.omitted.b5_c"), "ge", tk.V(0))


def lows(tmp_path, when, **seats):
    doc = tk.synthetic_doc()
    doc["rules"].append({"id": ID_ANY, "scope": "combat", "subject": "combat.record", "effect": "flag",
                         "post": False, "post_since": None, "when": when,
                         "show": [["x", "rec.tot_o.units"]], "line": "synthetic {x}"})
    owner, meas = fx.a24_pair()
    cases = tk.quiet_cases() + [{"combat": fx.records(owner, meas), "fire": [ID_ANY]}]
    store, rev = tk.build_revision(tmp_path, doc, cases, name="about")
    rs = rr.load_dir(os.path.join(store, "rules-" + rev))
    ((_rule, det),), fired, errors = rs.evaluate_combat(fx.records(owner, meas, **seats))
    assert fired == [ID_ANY] and errors == 0
    return det["subject_is_lo"]


def test_a_check_on_the_other_players_gun_names_the_other_player(tmp_path):
    """The gun is the lower id's; the higher id's record measured it."""
    assert lows(tmp_path, OTHERS) == [True]


def test_the_same_with_the_seats_exchanged(tmp_path):
    assert lows(tmp_path, OTHERS, a=HI, b=LO) == [False]


def test_a_check_on_the_recorders_own_gun_names_the_recorder(tmp_path):
    assert lows(tmp_path, OWN) == [True]


def test_how_the_record_was_made_does_not_decide_whom(tmp_path):
    assert lows(tmp_path, {"all": [OTHERS, MADE]}) == [True]


def test_a_check_on_both_players_guns_names_nobody(tmp_path):
    assert lows(tmp_path, {"any": [OWN, OTHERS]}) == [None, None]


@pytest.mark.parametrize("subject, names, want", [
    ("combat.cycle", {"b2.cycle.units"}, "row"),
    ("combat.record", {"rec.b5_tot.other_blocks"}, "other"),
    ("combat.record", {"rec.b5_tot.contacts"}, "open"),
    ("combat.record", {"rec.b5_tot.own_blocks", "rec.b5_tot.contacts"}, "open"),
    ("combat.record", {"rec.omitted.b5_c"}, "none"),
    ("combat.record", {"rec.tot_o.units", "rec.omitted.b5_c"}, "other"),
    ("combat.contact", {"b5.contact.since_c"}, "open"),
    ("combat.push", {"b5.push.d_fx"}, "open"),
    ("combat.chain", {"b5.chain.dmg_transit"}, "open"),
    ("combat.block", {"b5.ctl.press"}, "row"),
    ("combat.block", {"b5.ctl.press", "b5.pair.d_open"}, "open"),
    ("combat.death", {"death.boundary.edge"}, "row"),
    ("combat.death", {"death.boundary.d_px"}, "open"),
])
def test_whom_the_measures_of_a_check_speak_about(subject, names, want):
    when = ("all", [("op", None, [("m", rm.REGISTRY[name])]) for name in sorted(names)])
    assert rr.rule_about(types.SimpleNamespace(scope="combat", subject=subject, when=when)) == want


def test_every_name_in_the_table_is_a_measure_of_a_row_that_needs_it():
    """The aim sets one by one are another part's measures and may be absent."""
    assert [n for n in cm.MEASURE_ABOUT if n not in rm.REGISTRY and not n.startswith("rec.a1sum.")] == []
    # no contact, push or chain: a row that says who was hit is open as it is
    hit = {subject for subject in cm.ROW_PLAYER if cm.row_player_role(subject) == "hit"}
    assert hit & {rm.REGISTRY[n].subject for n in cm.MEASURE_ABOUT if n in rm.REGISTRY} == set()
    assert set(cm.MEASURE_ABOUT.values()) == {"row", "other", "open", "none"}


def test_a_row_that_names_nobody_names_nobody():
    (row,) = cm.combat_subjects(cm.pair_view(fx.records(fx.empty_record(), None)))["combat.record"]
    assert (cm.about_is_lo(row, "row"), cm.about_is_lo(row, "other")) == (True, False)
    assert cm.about_is_lo(row, "open") is None
    row.row = {n: v for n, v in row.row.items() if n != "seat"}
    assert cm.about_is_lo(row, "other") is None
