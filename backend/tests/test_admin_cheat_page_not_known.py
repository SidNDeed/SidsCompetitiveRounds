"""What the Cheats page says of a value that is not known, of a number that is
only a lower bound, and of the player a combat finding is about.

No database. Rules, values and names are MADE UP; the Steam ids are Sid's own
test accounts."""
import pytest

import admin_cheat_page as cp
import card_measures  # noqa: F401  (registers its measures)
import combat_measures  # noqa: F401
import identity_clock_measures  # noqa: F401
import review_measures as rm
from test_admin_cheat_page_fix_a import PA, PB, PC, UNKNOWN, _cmp, _item, _m, _marks, _Rule

HUGE = 10 ** 400
COMBAT_DK = "combat key1|%s|%s" % (PA, PB)

# The measures that answer null where they gave a number before, and the number where no reading gives it.
OLD_NUMBER = {
    "rec.tot_s.gap_minus_rexp_min": -600001, "rec.tot_o.gap_minus_rexp_min": -600001, "rec.tot_s.atk_msg": 0,
    "rec.tot_o.emit": 0, "rec.tot_o.gate": 0, "rec.tot_o.why_gate_reloading": 0, "rec.b5_tot.own_gaps_below_cd": 0,
    "rec.frame_p50_us": 0, "tb.point.dt_med_us": 0, "tb.point.dt_max_us": 0, "b5.ctl.fr": 0,
    "b5.contact.pred_since": 600000, "b1.react.err": 3142, "seat.published_fps": 0, "ic.point.seen_pub_fps": 0,
    "ic.seat.ser_rate_start": 0, "ic.seat.ser_rate_end": 0, "b4.ph.role": -1,
}
NULL_ONLY = """
rec.r_tot.push_own rec.r_tot.push_other rec.r_tot.vchg rec.r_tot.bsel rec.r_tot.chain_own rec.r_tot.chain_other
rec.r_tot.death_own rec.r_tot.death_other rec.omitted.push_s rec.omitted.push_o rec.omitted.vchg rec.omitted.bsel
rec.omitted.ch_s rec.omitted.ch_o rec.omitted.bd_s rec.omitted.bd_o rec.omitted.rx_s rec.omitted.rx_o
rec.a1_tot.rx_on_s rec.a1_tot.rx_on_o rec.a1_tot.rx_samples rec.tb_tot.real rec.tb_tot.game rec.tb_tot.srv
rec.tb_tot.frames rec.tb_tot.slow rec.tb_tot.ramp rec.tb_tot.clamp rec.a1sum b5.pair.d_open b5.pair.d_pred_lo
b5.pair.d_pred_hi b5.pair.frame_bound b5.ctl.press b5.chain.dmg_transit b5.chain.hp_to_frame
b5.chain.decision_to_screen seat.blocks_unrecorded_by_other seat.blocks_case_a_late seat.blocks_case_b
seat.blocks_case_c game.drift_first game.drift_second game.drift_sum game.age_sum_budget game.age_sum_excess
seat.cadence_interval_median ic.seat.asm_total ic.seat.asm_dynamic ic.seat.asm_added ic.seat.asm_removed
ic.seat.asm_names ic.seat.asm_origin_other ic.seat.asm_origin_none ic.seat.asm_origin_unreadable
ic.seat.hp_foreign_methods ic.seat.hp_owner_names ic.seat.hp_all_patched ic.seat.hp_all_owner_names
ic.seat.cad_step_bucket ic.seat.send_cfg_changes ic.seat.fit_photon_ppm ic.seat.fit_photon_err_ppm
ic.seat.fit_photon_points ic.seat.fit_photon_span_ms b4.sc.k b4.sc.open b4.pair.slot b4.pair.pick b4.pair.held
b4.report.picks.self.rec b4.report.picks.self.rep b4.report.picks.meas.rec b4.report.picks.meas.rep
b5.ctl.press_after_shot rec.b5_vol.contacts rec.b5_vol.contacts_in_own_window b4.hand.dealer_same
match.refused_figures b3.hm.ratio_pm b3.hm.packages b3.hm.max_ratio_pm b3.hm.hist
""".split()
AIM = ["rec.a1sum.%s.%s" % (s, f) for s in ("a1s", "a1p", "a1m", "a1n")
       for f in ("n", "no_sight", "mean", "sd", "size")]
LEVEL = ["rec.a2sum.%s.%s" % (s, f) for s in ("a2s", "a2p", "a2m", "a2n")
         for f in ("n", "mean", "sd", "up_mean", "up_sd", "skip")]
SOURCES = ["rec.bsrc." + k for k in ("right", "echo", "charge", "card", "revive", "abs_right", "abs_echo", "abs_charge",
                                     "abs_card", "abs_revive", "abs_unsure")]
THIRD = ["rec.a3_tot.a1m_short", "rec.a3_tot.a1n_short", "rec.a3_tot.plain", "rec.a3_tot.plain_turn",
         "rec.vchg.caused", "b1.react.first", "b1.react.aim_on"]


def _numbers(details, *measures, dk=COMBAT_DK, domain="combat"):
    """The numbers of a combat finding whose rule shows `measures` under v0, v1, ..."""
    rule = _Rule(scope="combat", when=_cmp(measures[0]), show=[("v%d" % i, _m(n)) for i, n in enumerate(measures)])
    return _item(rule, details, scope="game", domain=domain, dk=dk)["numbers"]


def _said(measure, value, **over):
    n = _numbers(dict({"items": [{"v0": value}]}, **over), measure)[0][0]
    return n["value"], n["unit"], n["unreadable"]


# -- a value that is not known -----------------------------------------------------------------------

def test_the_table_holds_every_measure_that_answers_not_known_and_no_other():
    assert {n: old for n, (old, _w) in cp.NO_READING.items() if old is not None} == OLD_NUMBER
    null_only = sorted(n for n, (old, _w) in cp.NO_READING.items() if old is None)
    assert null_only == sorted(NULL_ONLY + AIM + LEVEL + SOURCES + THIRD)
    # a measure stands in one row only: a later row would replace the earlier one's words
    named = [n for _why, _old, names in cp._NO_READING for n in names]
    assert len(named) == len(set(named)) == len(cp.NO_READING)
    assert set(named) <= {n for n, e in rm.REGISTRY.items() if e.kind == "measure"}


def test_the_words_for_no_reading_are_plain_and_hold_no_number():
    for name, (_old, words) in cp.NO_READING.items():
        assert words == "not known" or (words.startswith("not known (") and words.endswith(")")), name
        assert len(words) <= 120 and not any(c.isdigit() or c in "_{}|<>" for c in words), (name, words)


def test_each_table_name_is_the_pages_own():
    # combat_measures has a table STAND_INS of its own, by list and field
    assert not hasattr(cp, "STAND_INS") and not hasattr(cp, "stand_in")


@pytest.mark.parametrize("measure", sorted(OLD_NUMBER))
def test_a_null_and_the_number_that_stood_for_none_are_said_alike(measure):
    words = cp.NO_READING[measure][1]
    old = OLD_NUMBER[measure]
    assert _said(measure, None) == _said(measure, old) == _said(measure, float(old)) == (words, None, False)
    # controls: another number, a bool and a number no float can hold
    unit = cp.measure_info(measure)[1]
    assert _said(measure, 17) == (17, unit, False)
    assert _said(measure, False) == (False, unit, False)
    assert _said(measure, HUGE) == (None, unit, True)


@pytest.mark.parametrize("measure", ["rec.r_tot.vchg", "game.drift_sum", "ic.seat.asm_total", "b5.ctl.press",
                                     "rec.a1sum.a1s.mean", "rec.bsrc.echo", "b4.hand.dealer_same"])
def test_a_null_is_said_in_words_and_a_nought_that_can_be_a_reading_stays_a_number(measure):
    assert _said(measure, None) == (cp.NO_READING[measure][1], None, False)
    assert _said(measure, 0) == (0, cp.measure_info(measure)[1], False)


def test_a_null_of_any_other_measure_goes_out_as_stored():
    assert _said("b2.cycle.units", None) == (None, "count", False)


def test_the_cause_is_said_where_it_is_known():
    assert _said("b5.ctl.press", None)[0] == "not known (the block's own sending is not known)"
    assert _said("b5.pair.d_open", None)[0] == (
        "not known (the two records do not both show when this block started, or its own sending is not known)")
    assert _said("rec.tb_tot.real", None)[0] == "not known (the game had more points than the record lists)"
    assert _said("ic.seat.ser_rate_end", 0)[0] == "not known (the rate was not read)"
    # every cause of the null is named where the null cannot tell them apart
    assert _said("b1.react.first", None)[0] == (
        "not known (no such moment was seen, or not at an even pace, or only in the other player's record)")
    assert _said("b1.react.err", 3142)[0] == (
        "not known (the aim was not measured, or not at an even pace, or only in the other player's record)")
    assert _said("rec.a3_tot.plain_turn", None)[0] == "not known (no such change, or this record does not hold it)"
    # a homing figure of a record that lost bullet updates
    lost = "bullet updates were lost while recording"
    assert _said("b3.hm.packages", None)[0] == "not known (%s)" % lost
    assert all(lost in _said("b3.hm." + k, None)[0] for k in ("ratio_pm", "hist", "max_ratio_pm"))
    # these measures' own words give the cause already
    assert _said("rec.tot_o.emit", None)[0] == _said("rec.b5_tot.own_gaps_below_cd", 0)[0] == "not known"


# -- every other number ------------------------------------------------------------------------------

def test_every_measures_number_is_shown_as_it_is_stored():
    names = {n for n, e in rm.REGISTRY.items() if e.kind == "measure"} - cp.INDEX_MEASURES
    said = {n: cp.item_numbers({"x": 17}, {}, {"x": n}, {}, ())[0] for n in names}
    assert len(said) > 100 and {n for n, v in said.items() if v["value"] != 17 or v["unreadable"]} == set()


# -- a number that is only a lower bound -------------------------------------------------------------

def test_at_least_stands_before_the_number_the_finding_marks():
    got = _numbers({"items": [{"v0": 3, "v1": 4}, {"v0": 5, "v1": 0.5}], "at_least": [["v0"], ["v1"]]},
                   "b2.cycle.units", "b2.cycle.excess")
    assert [[(n["value"], n["unit"], n["unreadable"]) for n in nums] for nums in got] == [
        [("at least 3", "count", False), (4, "count", False)], [(5, "count", False), ("at least 0.5", "count", False)]]


def test_a_nought_can_be_a_lower_bound():
    assert _said("b2.cycle.units", 0, at_least=[["v0"]]) == ("at least 0", "count", False)


@pytest.mark.parametrize("value, said", [
    (2 / 3, "0.66"), (0.125, "0.12"), (0.29, "0.29"), (0.5, "0.5"), (2.0, "2"), (10.0, "10"), (0.004, "0"), (0.0, "0"),
    (-0.0, "0"), (-1.239, "-1.24"), (12, "12"), (1e15, "1000000000000000.0"),
])
def test_a_lower_bound_has_at_most_two_places_and_is_never_rounded_up(value, said):
    assert _said("b2.cycle.units", value, at_least=[["v0"]]) == ("at least " + said, "count", False)
    assert float(said) <= value
    # control: a number that is no bound goes out as stored
    assert _said("b2.cycle.units", value) == (value, "count", False)


@pytest.mark.parametrize("marks", [None, [], [["v0"], []], "v0", {"0": ["v0"]}, [None], ["v0"], [["other"]]])
def test_a_list_of_another_shape_marks_nothing(marks):
    assert _said("b2.cycle.units", 3, at_least=marks) == (3, "count", False)


@pytest.mark.parametrize("value, want", [(True, (True, "count", False)), ("text", ("text", "count", False)),
                                         (None, (None, "count", False)), (HUGE, (None, "count", True))])
def test_only_a_readable_number_can_be_a_lower_bound(value, want):
    assert _said("b2.cycle.units", value, at_least=[["v0"]]) == want


def test_a_value_that_is_not_known_is_never_a_lower_bound():
    assert _said("rec.frame_p50_us", 0, at_least=[["v0"]]) == ("not known (no frame was counted)", None, False)


def test_a_lower_bound_is_not_said_twice():
    for part in ("other", "none", "unreadable"):
        assert "listed" not in cp.measure_info("ic.seat.asm_origin_" + part)[0]
    assert _said("ic.seat.asm_origin_none", 2, at_least=[["v0"]])[0] == "at least 2"


# -- whose the measures are --------------------------------------------------------------------------

def test_no_measure_says_this_player():
    assert [n for n, words, _u in cp.MEASURES if "this player" in words] == []


def test_the_aim_sets_say_whose_shots_they_are():
    for key, who in (("a1sum.a1s", "the recording player's shots"),
                     ("a1sum.a1p", "the recording player's shot presses"),
                     ("a2sum.a2s", "the recording player's shots"),
                     ("a2sum.a2p", "the recording player's shot presses")):
        assert cp.measure_info("rec.%s.sd" % key)[0].endswith(": " + who), key
    for key in ("a1sum.a1m", "a1sum.a1n", "a2sum.a2m", "a2sum.a2n"):
        assert ": the other player's shots" in cp.measure_info("rec.%s.sd" % key)[0], key


# -- whom a combat finding is about ------------------------------------------------------------------

def _combat(about, dk=COMBAT_DK, scope="combat", **over):
    rule = _Rule(scope=scope, when=_cmp("b2.cycle.units"), show=[("v", _m("b2.cycle.units"))])
    n = len(about) if isinstance(about, list) else 1
    det = dict({"items": [{"v": i} for i in range(max(n, 1))], "subject_is_lo": about}, **over.pop("details", {}))
    return _item(rule, det, **dict({"scope": "game", "domain": "combat", "dk": dk}, **over))


A_NAMED = [("p1", True, "marked"), ("p2", False, None)]
B_NAMED = [("p1", False, None), ("p2", True, "marked")]


@pytest.mark.parametrize("about, marks", [
    ([True], A_NAMED), ([False], B_NAMED), ([None], UNKNOWN), ([True, True], A_NAMED), ([False, None], B_NAMED),
    ([True, False], [("p1", True, "marked"), ("p2", True, "marked")]), ([None, None], UNKNOWN),
])
def test_a_combat_finding_names_the_players_its_items_are_about(about, marks):
    it = _combat(about)
    assert _marks(it) == marks
    assert it["about_state"] == ("unknown" if marks == UNKNOWN else "named") and it["recorded_by"] == []


def test_the_names_do_not_turn_with_the_places_of_the_game():
    # the match row holds the higher id first: true still means the lower id
    it = _combat([True], player1_id=PB, player2_id=PA)
    assert _marks(it) == B_NAMED


@pytest.mark.parametrize("over", [
    {"details": {"subject_is_lo": [True, True]}},                        # not one entry per item
    {"details": {"subject_is_lo": [1]}}, {"details": {"subject_is_lo": "true"}},
    {"dk": "combat key1|%s|%s" % (PB, PA)},                              # the key's lower id does not come first
    {"dk": "combat key1|%s|%s" % (PA, PC)},                              # a player who is not in the game
    {"dk": "key1|%s|%s" % (PA, PB)}, {"dk": "combat %s|%s" % (PA, PB)},  # no key of the combat lane
    {"domain": "card"}, {"domain": "seat"}, {"scope": "card"},           # a row or a check of another lane
    {"match_id": None},
])
def test_a_combat_finding_that_does_not_prove_whom_it_is_about_names_nobody(over):
    assert _marks(_combat([True])) == A_NAMED                            # control
    it = _combat([True], **over)
    assert it["about_state"] == "unknown" and [p["marked"] for p in it["players"]] in ([None, None], [])


def test_a_combat_finding_stored_without_the_list_names_nobody():
    rule = _Rule(scope="combat", when=_cmp("b2.cycle.units"), show=[("v", _m("b2.cycle.units"))])
    it = _item(rule, {"items": [{"v": 1}]}, scope="game", domain="combat", dk=COMBAT_DK)
    assert _marks(it) == UNKNOWN and it["about_state"] == "unknown"


def test_the_list_beside_the_items_is_no_value_of_the_page():
    it = _combat([True], details={"at_least": [["v"]]})
    assert [n["name"] for n in it["numbers"][0]] == ["v"]


def test_a_combat_check_can_name_a_player_where_its_condition_says_whom_it_is_about():
    def check(subject, *measures):
        rule = _Rule(scope="combat", when=("all", [_cmp(m) for m in measures]))
        rule.subject = subject
        return cp.combat_names(rule), cp.rule_names_players(rule)
    assert check("combat.record", "rec.tot_s.gate") == (True, True)
    assert check("combat.record", "rec.tot_o.emit") == (True, True)
    assert check("combat.record", "rec.tot_s.gate", "rec.caps") == (True, True)
    # it reads both players' figures, or a difference of the two games: open
    assert check("combat.record", "rec.tot_s.gate", "rec.tot_o.emit") == (False, False)
    assert check("combat.block", "b5.pair.d_open") == (False, False)
    # controls: another lane's check, and one without a subject
    assert cp.rule_names_players(_Rule(scope="combat", when=_cmp("rec.tot_s.gate"))) is False
    other = _Rule(scope="game", when=_cmp("rec.tot_s.gate"))
    other.subject = "combat.record"
    assert cp.combat_names(other) is False


def test_the_combat_key_read_here_is_the_one_the_combat_pass_writes():
    import combat_evidence
    assert cp.COMBAT_PREFIX == combat_evidence.DEDUP_PREFIX
    assert cp.game_key_of("combat", combat_evidence.dedup_key("key1", PA, PB)) == ("key1", PA, PB)
    assert cp.game_key_of("combat", "key1|%s|%s" % (PA, PB)) is None
    # controls: the other lanes' keys are read as before
    assert cp.game_key_of("seat", "key1|%s|%s" % (PA, PB)) == ("key1", PA, PB)
    assert cp.game_key_of("identity_clock", cp.IDENTITY_PREFIX + "key1|%s|%s" % (PA, PB)) == ("key1", PA, PB)
    assert cp.game_key_of("identity_clock", COMBAT_DK) is None and cp.game_key_of("seat", "identity k|a|b") is None
