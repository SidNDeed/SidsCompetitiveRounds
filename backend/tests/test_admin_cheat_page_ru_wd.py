"""Round ru, lane WD3: the filing of a check under a cheat and the words the
cheat page says about a check and a measure.

Each test names the review finding it proves. No database. Rules here are
MADE UP; no level of the real private rule store appears in this file."""

import admin_cheat_page as cp
import card_measures  # noqa: F401  (registers its measures)
import combat_measures  # noqa: F401
import identity_clock_measures  # noqa: F401
import review_measures as rm
from test_admin_cheat_page import _cmp, _Rule, _sitting
from test_admin_cheat_page_fix_a import PA, PB, STEAM_A, X, _item, _marks


def _m(name):
    return rm.Entry("measure", name)


def _identity(when, *keys, show=()):
    return _Rule(scope="identity", when=when,
                 show=[(k, _m("ic.seat.index")) for k in keys] + list(show))


def _not(node):
    return ("not", node)


def _truth(measure):
    op = rm.Entry("operator", "op.truth", args=(("a", "expr"),))
    return ("op", op, [("m", _m(measure))])


def _cmp_left(level, rel, measure):
    """`level rel measure`: the constant on the left."""
    op = rm.Entry("operator", "op.cmp", args=(("a", "expr"), ("rel", "rel"), ("b", "expr")))
    return ("op", op, [("v", level), ("v", rel), ("m", _m(measure))])


# -- U17 to U19, as round rw (M1) files a check: by the cheats of the measures it reads ----------
# The side and guard probing these findings were first fixed with is deleted; the index key names the
# players, and the filing never reads which client a measure describes or what a comparison admits.

def test_ru_u17_a_witness_check_files_by_its_measures_cheat():
    for keys in (("witness",), ("seat",), (), ("seat", "witness")):
        assert cp.rule_cheat(_identity(_cmp("ic.seat.plug_count", "gt", 0), *keys)) == "modified_client", keys
        assert cp.rule_cheat(_identity(_cmp("ic.seat.gclk_rate_ppm", "gt", 9), *keys)) == "game_speed", keys
    assert cp.rule_cheat(_identity(_cmp("ic.point.inpos_late", "gt", 9), "seat", "witness")) == "game_speed"


def _plugin_and_clock(key):
    when = ("all", [_cmp("ic.seat.gclk_rate_ppm", "gt", 9), _cmp("ic.seat.plug_names", "ne", 0)])
    return _identity(when, key, show=[("plugins", _m("ic.seat.plug_names"))])


def test_ru_u18_a_plugin_and_clock_check_is_several_and_names_by_its_key():
    rule = _plugin_and_clock("witness")
    assert cp.rule_cheat(rule) == "several"
    assert cp.rule_cheats_read(rule) == ["game_speed", "modified_client"]
    it = _item(rule, {"items": [{"witness": 0, "plugins": [X]}]}, orders={501: [PA, PB]})
    # the witness key names B; A's record holds the plugin name, shown beside A's record only
    assert _marks(it) == [("p1", False, "witness"), ("p2", True, "marked")]
    assert it["check"]["cheat"] == "several"
    assert {b["steam_id"]: b["names"] for b in it["plugin"]["by_player"]} == {STEAM_A: [X]}
    # control: with no stored name, no plugin block and the same key reading
    bare = _item(rule, {"items": [{"witness": 0}]}, orders={501: [PA, PB]})
    assert bare["plugin"] is None and _marks(bare) == [("p1", False, "witness"), ("p2", True, "marked")]


def test_ru_u19_a_guard_of_another_cheats_measure_makes_several():
    gap = _cmp("b2.cycle.gap_first", "lt", 50)
    for guard in (_cmp("b2.cycle.excess", "eq", 0), _not(_cmp("b2.cycle.excess", "gt", 0)),
                  _cmp_left(0, "eq", "b2.cycle.excess"), _not(_truth("b3.tb.has_retarget"))):
        assert cp.rule_cheat(_Rule(when=("all", [gap, guard]))) == "several", guard
    # control: the gap alone files under instant reload, its label from its own measure
    alone = _Rule(when=gap)
    assert cp.rule_cheat(alone) == "instant_reload"
    assert cp.rule_label(alone).startswith("The time from the magazine's last shot")


# -- U20: what a sitting check counts out of never files it --------------------------------------

def test_ru_u20_the_trials_of_a_binomial_check_never_file_it():
    miss = _sitting("sitting.binomial_vs_own", successes="side.shots_hit", trials="side.blocks_successful")
    assert cp.rule_cheat(miss) == "other"
    # control: the counted measure files it
    low = _sitting("sitting.binomial_vs_own", successes="side.blocks_successful", trials="side.blocks_activated")
    assert cp.rule_cheat(low) == "modified_client"
    assert cp.SITTING_FILED_BY == ("num", "successes")


# -- U21: a sitting at its usual rate is never said to be far below it ---------------------------

def _binomial_with_z():
    rule = _sitting("sitting.binomial_vs_own", successes="side.blocks_successful", trials="side.blocks_activated")
    rule.show = list(rule.show) + [("z", "z")]
    return rule


def test_ru_u21_a_sitting_at_its_usual_rate_is_not_said_to_be_below_it():
    rule = _binomial_with_z()
    at = cp.sitting_sentence(rule, {"subject_is_lo": True, "s": 50, "t": 100, "p": 0.5, "z": 0.0},
                             ("PlayerA", "PlayerB"), "2026-12-01")
    assert "far" not in at and "less often" not in at
    assert "PlayerA's right-click blocks worked as often as usual against PlayerB" in at
    assert "z-score 0.0" in at and "This points at" not in at
    # without a stored z, the counts against the usual rate give the direction
    no_z = cp.sitting_sentence(rule, {"subject_is_lo": True, "s": 50, "t": 100, "p": 0.5},
                               ("PlayerA", "PlayerB"), "2026-12-01")
    assert "worked as often as usual" in no_z and "This points at" not in no_z
    # control: a sitting below usual says so and points at the other player's game
    low = cp.sitting_sentence(rule, {"subject_is_lo": True, "s": 12, "t": 230, "p": 0.14, "z": -3.1},
                              ("PlayerA", "PlayerB"), "2026-12-01")
    assert "worked less often than usual" in low and "far" not in low
    assert low.endswith("This points at PlayerB's shots, not at PlayerA.")
    assert "far" not in cp.rule_sentence(rule) and "far" not in cp.rule_label(rule)


# -- U22: a step check compares the averages around one game, not one game with the next ---------

def test_ru_u22_a_step_check_says_it_compares_the_averages_before_and_from_a_game():
    step = _sitting("sitting.step_ratio", num="reporter.observed_batches", den="row.duration_s")
    s = cp.rule_sentence(step)
    assert "from one game to the next" not in s
    assert "the average over that game and the games after it divided by the average over the games before it" in s
    step.show = [("n", "steps")]
    line = cp.sitting_sentence(step, {"subject_is_lo": True, "n": 1}, ("PlayerA", "PlayerB"), "2026-12-01")
    # round rv V13: the words say what the bound tests, never that the averages differ
    assert "the average over that game and the games after it, divided by the average over the games before it, " \
        "was outside the check's range" in line


# -- U23 to U30: each measure's words say what its code counts -----------------------------------

def _words(name):
    return cp.measure_info(name)[1]


def test_ru_u23_the_lowest_delay_measure_says_it_is_the_middle_of_the_slot_lows():
    w = _words("game.age_sum_min_median")
    assert "at its lowest" not in w and "the middle, over the time slots, of each slot's lowest" in w


def test_ru_u24_the_relayed_build_check_says_it_compares_whole_builds():
    for name in ("seat.build_relayed_match", "ic.seat.build_relayed_match"):
        w = _words(name)
        assert "mod version" not in w and "mod build (version, kind and source revision)" in w, name


def test_ru_u25_case_b_counts_only_blocks_followed_by_a_hit_that_went_through():
    w = _words("seat.blocks_case_b")
    assert "followed by a hit that went through" in w and "did not start" in w
    assert "followed by a hit that went through" in _words("seat.blocks_case_a_late")


def test_ru_u26_cards_outside_the_pool_include_a_rarity_mismatch():
    assert "place, name or rarity" in _words("b4.hand.notpool")


def test_ru_u27_unpaired_hands_include_hands_whose_view_ids_differ():
    assert "without the same view id" in _words("b4.pair.unpair")
    assert "same view id" in _words("b4.pair.n")


def test_ru_u28_updates_in_a_point_are_counted_up_to_the_first_input():
    # round rv V42: the update that sets in position (or holds the first input) is counted too
    assert _words("ic.point.seen_n_pk").endswith("through the one with their first input")
    assert _words("ic.point.seen_gap_max").endswith("through the one with their first input")
    assert _words("ic.point.seen_td_max").endswith("through the update that put them in position")


def test_ru_u29_the_first_bullet_mark_is_a_signed_difference_not_agreement():
    w = _words("b2.shot.d_first")
    assert "agree" not in w and "the shooter's record minus the other's" in w


def test_ru_u30_a_list_of_names_has_no_count_unit():
    assert cp.measure_info("b2.stat.fields_differing")[1:] == (
        "the names of the gun values on which the two records differ", None)


# -- U31: a sitting note is stored as its own finding --------------------------------------------

def test_ru_u31_a_sitting_note_is_described_as_its_own_finding():
    note = _sitting("sitting.rate_vs_own", num="side.shots_hit", den="side.shots_fired")
    note.effect = "note"
    w = cp.note_words(note)
    assert "finding of its own" in w and "inside a flag" not in w
    # controls: a game note lives inside a flag's finding; a flag has no such words
    game_note = _Rule(when=_cmp("b2.cycle.excess", "gt", 0), effect="note")
    assert "inside a flag's finding" in cp.note_words(game_note)
    assert cp.note_words(_Rule(when=_cmp("b2.cycle.excess", "gt", 0))) is None


# -- the sweep of the word table ------------------------------------------------------------------

def test_ru_sweep_totals_a_record_never_counts_say_so():
    for name in ("rec.tot_s.atk_msg", "rec.tot_o.emit", "rec.tot_o.gate"):
        assert "always 0 here" in _words(name), name
    # controls: the same totals of the gun the record does count keep their plain words
    assert _words("rec.tot_o.atk_msg") == "attack messages received from the other player"
    assert _words("rec.tot_s.emit") == "attacks this player sent to the other game"


def test_ru_sweep_identity_and_aim_words_follow_their_code():
    assert "release or beta" in _words("ic.seat.build_source")
    assert _words("ic.seat.post_clock").startswith("the state of the clock stamp")
    assert "through the update that put the player in position" in _words("ic.point.seen_td_sat")
    assert "the other player's aim at them" in _words("rec.a1sum")
    assert "this player's blocks during which" in _words("seat.blocks_case_c")
    assert "right-click blocks" in _words("seat.shooter_block_faults")
    assert "each slot's middle network delay" in _words("game.age_sum_median")
