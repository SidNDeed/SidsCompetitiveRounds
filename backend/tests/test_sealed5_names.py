"""The player a combat finding is about. Each item of a finding says, beside
its values, whether the player its row names is the lower id of the pair; a row
that names nobody says nothing. Every value here is made up."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402

LO, HI = fx.SEAT_A, fx.SEAT_B
ID_ANY = "r0000e501"


def _subjects(owner, meas=None):
    return cm.combat_subjects(cm.pair_view(fx.records(owner, meas)))


def _revision(tmp_path, subject, when, show, fire):
    doc = tk.synthetic_doc()
    doc["rules"].append({"id": ID_ANY, "scope": "combat", "subject": subject, "effect": "flag",
                         "post": False, "post_since": None, "when": when, "show": show,
                         "line": "synthetic {x}"})
    cases = tk.quiet_cases() + [{"combat": fx.records(*fx.a24_pair()), "fire": fire},
                                {"combat": fx.records(fx.empty_record(), None), "fire": []}]
    store, rev = tk.build_revision(tmp_path, doc, cases, name="names")
    return rr.load_dir(os.path.join(store, "rules-" + rev))


def test_every_combat_subject_states_which_field_names_its_player():
    assert LO < HI
    assert set(cm.ROW_PLAYER) == set(rm.COMBAT_SUBJECTS)
    assert {role for _f, role in cm.ROW_PLAYER.values()} == {"own", "hit", "recorder"}
    assert sorted(s for s, (_f, role) in cm.ROW_PLAYER.items() if role == "hit") == \
        ["combat.chain", "combat.contact", "combat.push"]


def test_the_rows_of_a_hit_a_push_and_a_death_name_the_right_player():
    victim, shooter = fx.r_sections_pair()
    subs = _subjects(victim, shooter)
    named = {s: {cm.row_player(c) for c in subs[s]} for s in
             ("combat.push", "combat.chain", "combat.death", "combat.vchange", "combat.bounce",
              "combat.tbounce")}
    # seat A (the lower id) is hit, pushed and dies; the projectile, its new
    # velocity and its target bounce are seat B's
    assert named == {"combat.push": {LO}, "combat.chain": {LO}, "combat.death": {LO},
                     "combat.vchange": {HI}, "combat.bounce": {HI}, "combat.tbounce": {HI}}


def test_a_flight_sample_names_the_player_whose_projectile_it_was():
    rec = fx.empty_record()
    rec["p3top"] = [[lo for _n, lo, _hi in cm.SPEC["p3top"][3]]]
    (row,) = _subjects(rec)["combat.top"]
    assert row.row["measuring_seat"] == LO and cm.row_player(row) == HI


def test_a_row_without_the_field_names_nobody():
    (row,) = _subjects(fx.empty_record())["combat.record"]
    assert cm.row_player(row) == LO                              # control
    row.row = {k: v for k, v in row.row.items() if k != "seat"}
    assert cm.row_player(row) is None and cm.row_player_is_lo(row) is None


def test_a_finding_carries_one_entry_per_item_in_the_items_order(tmp_path):
    rs = _revision(tmp_path, "combat.cycle", tk.cmp(tk.M("b2.cycle.rexp"), "gt", tk.V(777)),
                   [["x", "b2.cycle.units"], ["acct", "b2.cycle.account"]], [ID_ANY])
    owner, meas = fx.a24_pair()
    ((_rule, det),), fired, errors = rs.evaluate_combat(fx.records(owner, meas))
    assert fired == [ID_ANY] and errors == 0
    assert len(det["items"]) == 2 and det["subject_is_lo"] == [True, True]     # both accounts: A's gun
    # the same game with the seats exchanged: the gun is the higher id's
    ((_rule, det),), _fired, _errors = rs.evaluate_combat(fx.records(owner, meas, a=HI, b=LO))
    assert len(det["items"]) == 2 and det["subject_is_lo"] == [False, False]
