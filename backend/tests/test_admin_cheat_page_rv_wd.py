"""Round rv, lane WD4: the filing of a check under a cheat (V10, V11) and the
words the cheat page says about a check and a measure (V12 to V15, V30 to
V32, V38 to V44).

Each test names the review finding it proves. No database. Rules here are
MADE UP; no level of the real private rule store appears in this file."""

import admin_cheat_page as cp
import card_measures  # noqa: F401  (registers its measures)
import combat_measures  # noqa: F401
import identity_clock_measures  # noqa: F401
import review_measures as rm
from test_admin_cheat_page import _cmp, _Rule, _sitting
from test_admin_cheat_page_fix_a import PA, PB, _item, _marks

FOREIGN = "com.example.madeup.helper"
MOD = "com.competitiverounds.mod"              # plugin/Plugin.cs ModId, written here, not imported
SIT_DK = "%s|%s|2026-12-18" % (PA, PB)


def _m(name):
    return rm.Entry("measure", name)


def _in_set(measure, values):
    op = rm.Entry("operator", "op.in_set", args=(("a", "expr"), ("set", "list")))
    return ("op", op, [("m", _m(measure)), ("v", list(values))])


def _not(node):
    return ("not", node)


def _all(*nodes):
    return ("all", list(nodes))


def _any(*nodes):
    return ("any", list(nodes))


def _identity(when, *keys, show=()):
    return _Rule(scope="identity", when=when,
                 show=[(k, _m("ic.seat.index")) for k in keys] + list(show))


GAP = _cmp("b2.cycle.gap_first", "lt", 50)          # the condition: files under instant reload


def _cheat_with(guard):
    return cp.rule_cheat(_Rule(when=_all(GAP, guard)))


# -- V11: every spelling of "requires none" is a guard, never the filing --------------------------

def test_rv_v11_every_spelling_of_requires_none_never_files_its_measure():
    ex = "b2.cycle.excess"
    for guard in (_in_set(ex, [0]), _in_set(ex, [0, 0.0]), _in_set(ex, [-1, 0]), _in_set(ex, [0, "zero"]),
                  _all(_cmp(ex, "ge", 0), _cmp(ex, "le", 0)),                 # between 0 and 0
                  _all(_cmp(ex, "ge", -3), _cmp(ex, "lt", 0.5)),              # between, fractional top
                  _not(_any(_cmp(ex, "lt", 0), _cmp(ex, "gt", 0))),            # between 0 and 0 under a not
                  _all(_cmp(ex, "ge", 0), _all(_cmp(ex, "le", 0))),            # nested conjunction
                  _not(_not(_in_set(ex, [0]))), _cmp(ex, "eq", False), _not(_cmp(ex, "ne", 0))):
        assert _cheat_with(guard) == "instant_reload", guard
    # a yes/no measure and a signed difference by their own kind
    assert _cheat_with(_in_set("b3.tb.has_retarget", [0])) == "instant_reload"
    assert _cheat_with(_in_set("b3.tb.has_retarget", [False])) == "instant_reload"
    assert _cheat_with(_in_set("b2.shot.d_ammo", [0])) == "instant_reload"
    assert _cheat_with(_all(_cmp("b2.shot.d_ammo", "ge", 0), _cmp("b2.shot.d_ammo", "le", 0))) == "instant_reload"


def test_rv_v11_a_comparison_that_admits_something_still_files_control():
    ex = "b2.cycle.excess"
    for need in (_in_set(ex, [0, 1]), _in_set(ex, [3]), _not(_in_set(ex, [0])),
                 _all(_cmp(ex, "ge", 0), _cmp(ex, "le", 1)), _all(_cmp(ex, "ge", 1), _cmp(ex, "le", 1)),
                 _any(_cmp(ex, "le", 0), _cmp(ex, "ge", 0)),                  # a disjunction: each alone
                 _cmp(ex, "eq", True), _cmp(ex, "gt", 0)):
        assert _cheat_with(need) == "extra_shots", need
    # a signed difference shows something on either side of 0
    assert _cheat_with(_in_set("b2.shot.d_ammo", [-1, 0])) == "extra_shots"
    assert _cheat_with(_all(_cmp("b2.shot.d_ammo", "ge", -1), _cmp("b2.shot.d_ammo", "le", 0))) == "extra_shots"
    # a time at 0 is no absence: a zero reload gap is the behaviour itself
    assert cp.rule_cheat(_Rule(when=_in_set("b2.cycle.gap_first", [0]))) == "instant_reload"


def test_rv_v11_two_measures_in_one_conjunction_are_judged_apart():
    # excess <= 0 guards; in_rl >= 0 with in_rl <= 0 guards too; the gap alone files
    rule = _Rule(when=_all(GAP, _cmp("b2.cycle.excess", "le", 0), _cmp("b2.cycle.in_rl", "ge", 0),
                           _cmp("b2.cycle.in_rl", "le", 0)))
    assert cp.filing_measures(rule) == ["b2.cycle.gap_first"]
    # neighbour: the same two bounds on DIFFERENT measures are no "between": excess >= 0 is not none
    rule = _Rule(when=_all(_cmp("b2.cycle.excess", "ge", 0), _cmp("b2.cycle.in_rl", "le", 0)))
    assert cp.filing_measures(rule) == ["b2.cycle.excess"]


def _abs_cmp(measure, rel, level):
    op = rm.Entry("operator", "op.cmp", args=(("a", "expr"), ("rel", "rel"), ("b", "expr")))
    return ("op", op, [("abs", ("m", _m(measure))), ("v", rel), ("v", level)])


def test_rv_v11_neighbours_absolute_values_and_odd_constants():
    d = "b2.shot.d_ammo"
    # d <= 0 alone admits -1 (something); with |d| <= 0 beside it only 0 stands
    assert _cheat_with(_all(_cmp(d, "le", 0), _abs_cmp(d, "le", 0))) == "instant_reload"
    assert _cheat_with(_abs_cmp(d, "lt", 1)) == "instant_reload"
    assert _cheat_with(_all(_cmp(d, "le", 0), _abs_cmp(d, "le", 1))) == "extra_shots"     # control: -1 stands
    assert _cheat_with(_all(_cmp(d, "le", 0), _abs_cmp(d, "ge", 3))) == "extra_shots"     # control: -3 stands
    ex = "b2.cycle.excess"
    # a constant no count can equal admits nothing: never what fires the rule
    assert _cheat_with(_in_set(ex, [-1])) == "instant_reload"
    assert _cheat_with(_in_set(ex, [])) == "instant_reload"
    # a huge constant is still read as a number (control: it admits a count above 0)
    assert _cheat_with(_in_set(ex, [1e300])) == "extra_shots"
    assert _cheat_with(_cmp(ex, "lt", 1e300)) == "extra_shots"


def test_rv_v11_a_rule_whose_whole_test_is_a_guard_files_nothing():
    ex = "b2.cycle.excess"
    # the test's own top node: an any under a not is a conjunction (0 <= x <= 0), an all is one too
    assert cp.rule_cheat(_Rule(when=_not(_any(_cmp(ex, "lt", 0), _cmp(ex, "gt", 0))))) == "other"
    assert cp.rule_cheat(_Rule(when=_all(_cmp(ex, "ge", 0), _cmp(ex, "le", 0)))) == "other"
    # neighbours: a top any under a not that admits 1, and a plain top any, still file
    assert cp.rule_cheat(_Rule(when=_not(_any(_cmp(ex, "lt", 0), _cmp(ex, "gt", 1))))) == "extra_shots"
    assert cp.rule_cheat(_Rule(when=_any(_cmp(ex, "ge", 0), _cmp(ex, "le", 0)))) == "extra_shots"


# -- V10: a plugin list tested only as a guard never files the finding against its owner ----------

def _clock_and(guard):
    when = _all(_cmp("ic.seat.gclk_rate_ppm", "gt", 9), guard)
    return _identity(when, "witness", show=[("plugins", _m("ic.seat.plug_names"))])


def test_rv_v10_an_empty_plugin_list_guard_leaves_the_clock_to_file_and_name():
    for guard in (_cmp("ic.seat.plug_names", "eq", []), _cmp("ic.seat.plug_names", "eq", [MOD]),
                  _not(_cmp("ic.seat.plug_names", "ne", [])), _cmp("ic.seat.plug_count", "eq", 0),
                  _cmp("ic.seat.plug_names", "eq", ["org.bepinex.fixes.harmonyinterop", MOD])):
        rule = _clock_and(guard)
        assert cp.rule_cheat(rule) == "game_speed", guard
        assert cp.named_side(rule) == "other" and not cp.plugin_condition(rule), guard
        it = _item(rule, {"items": [{"witness": 0, "plugins": []}]}, orders={501: [PA, PB]})
        # A's record witnessed B's clock: B is named, A is the witness, no plugin statement
        assert _marks(it) == [("p1", False, "witness"), ("p2", True, "marked")], guard
        assert it["plugin"] is None and it["check"]["cheat"] == "game_speed", guard
        # the same with the clean names A's client always carries stored
        it = _item(rule, {"items": [{"witness": 0, "plugins": [MOD]}]}, orders={501: [PA, PB]})
        assert _marks(it) == [("p1", False, "witness"), ("p2", True, "marked")], guard


def test_rv_v10_a_plugin_list_that_admits_a_foreign_name_is_the_condition_control():
    for cond in (_cmp("ic.seat.plug_names", "ne", [MOD]), _cmp("ic.seat.plug_names", "eq", [MOD, FOREIGN]),
                 _cmp("ic.seat.plug_names", "ne", 0)):
        rule = _clock_and(cond)
        assert cp.rule_cheat(rule) == "modified_client", cond
        assert cp.named_side(rule) == "recorder" and cp.plugin_condition(rule), cond
        it = _item(rule, {"items": [{"witness": 0, "plugins": [FOREIGN]}]}, orders={501: [PA, PB]})
        assert _marks(it) == [("p1", True, "marked"), ("p2", False, None)], cond


# -- V12: the label of a binomial check claims no direction -----------------------------------------

def _binomial(show_z=True):
    rule = _sitting("sitting.binomial_vs_own", successes="side.blocks_successful", trials="side.blocks_activated")
    if show_z:
        rule.show = list(rule.show) + [("z", "z")]
    return rule


def _line(rule, item):
    return cp.sitting_sentence(rule, dict({"subject_is_lo": True}, **item), ("PlayerA", "PlayerB"), "2026-12-01")


def test_rv_v12_the_binomial_label_never_says_below():
    rule = _binomial()
    assert "below" not in cp.rule_label(rule) and cp.rule_label(rule).startswith("Day result against own usual")
    # control: an item below usual says so in its own sentence
    assert "worked less often than usual" in _line(rule, {"s": 12, "t": 230, "p": 0.14, "z": -3.1})
    assert "worked as often as usual" in _line(rule, {"s": 50, "t": 100, "p": 0.5, "z": 0.0})


# -- V13: a step check never says two averages differ ---------------------------------------------

def test_rv_v13_a_step_check_says_what_its_bound_tests():
    step = _sitting("sitting.step_ratio", num="reporter.observed_batches", den="row.duration_s")
    step.show = [("n", "steps")]
    for words in (cp.rule_sentence(step), cp.rule_label(step), _line(step, {"n": 1})):
        assert "differ" not in words and "sudden" not in words and "change" not in words, words
    one = _line(step, {"n": 1})
    assert "shows one game at which" in one and "was outside the check's range." in one
    # neighbours: no stored count, several, one too large for a float
    assert "shows at least one game at which" in _line(step, {})
    assert "shows 3 games at which" in _line(step, {"n": 3})
    big = _line(step, {"n": 10 ** 400})
    assert "at least one game" in big and cp.TOO_LARGE_WORDS in big
    assert "tested against the check's range" in cp.rule_sentence(step)


# -- V30, V31, V32: the direction of a binomial item ------------------------------------------------

def test_rv_v30_the_direction_is_exact_never_rounded():
    rule = _binomial()
    low = _line(rule, {"s": 4999, "t": 10000, "p": 0.5})
    assert "worked less often than usual" in low and low.endswith("This points at PlayerB's shots, not at PlayerA.")
    high = _line(rule, {"s": 5001, "t": 10000, "p": 0.5})
    assert "worked more often than usual" in high and "points at" not in high
    at = _line(rule, {"s": 5000, "t": 10000, "p": 0.5})
    assert "worked as often as usual" in at and "points at" not in at
    # a stored p that is no exact binary fraction: its own precision cannot tell 3 of 10 from 0.3
    tie = _line(rule, {"s": 3, "t": 10, "p": 0.3})
    assert "were counted against their usual rate" in tie and "points at" not in tie
    # the counts decide over a stored z when both stand
    assert "less often" in _line(rule, {"s": 4999, "t": 10000, "p": 0.5, "z": 0.0})


def test_rv_v31_an_item_that_cannot_tell_the_direction_points_at_nobody():
    rule = _binomial()
    for item in ({"n": 3}, {"s": 4, "t": 0, "p": 0.5}, {"s": 4, "t": 9}, {}):
        line = _line(rule, item)
        assert "were counted against their usual rate" in line and "points at" not in line, item
    # controls: a stored z below 0 points; a z of 0 or above does not
    assert _line(rule, {"z": -0.5}).endswith("This points at PlayerB's shots, not at PlayerA.")
    assert "points at" not in _line(rule, {"z": 0}) and "points at" not in _line(rule, {"z": 1.5})


def test_rv_v32_a_number_too_large_for_a_float_marks_the_item():
    rule = _binomial()
    for item in ({"s": 10 ** 400, "t": 1, "p": 0.5}, {"s": 1, "t": 10 ** 400, "p": 0.5},
                 {"s": 1, "t": 2, "p": 10 ** 400}, {"z": -(10 ** 400)}, {"s": 1, "t": 2, "p": float("inf")}):
        line = _line(rule, item)
        assert cp.TOO_LARGE_WORDS in line and "points at" not in line, item
        assert "were counted against their usual rate" in line, item
    # the whole read answers: one finding item over the same stored item
    it = _item(rule, {"items": [{"subject_is_lo": True, "s": 10 ** 400, "t": 1, "p": 0.5}]}, scope="sitting",
               dk=SIT_DK)
    assert cp.TOO_LARGE_WORDS in it["sentence"]


# -- V15: a sitting note's words say where it is counted ---------------------------------------------

def test_rv_v15_a_sitting_note_says_it_is_in_its_cheats_total():
    note = _sitting("sitting.rate_vs_own", num="side.shots_hit", den="side.shots_fired")
    note.effect = "note"
    w = cp.note_words(note)
    assert "counts flags only" not in w
    assert "counted in its cheat's total of findings, among the findings outside the base" in w
    # controls: a game note is only text inside a flag; a flag has no such words
    assert "inside a flag's finding" in cp.note_words(_Rule(when=_cmp("b2.cycle.excess", "gt", 0), effect="note"))
    assert cp.note_words(_Rule(when=_cmp("b2.cycle.excess", "gt", 0))) is None


# -- V14, V38 to V44: each measure's row says what its code counts --------------------------------

def _info(name):
    return cp.measure_info(name)


def test_rv_v14_case_b_is_a_block_received_by_the_hit_decision():
    assert "had by the hit decision and did not start" in _info("seat.blocks_case_b")[1]
    # a block that arrived after the decision is case a (review_measures._shooter_case), late only past the delay
    assert "late, after it decided the hit" in _info("seat.blocks_case_a_late")[1]


def test_rv_v38_a_code_of_several_reasons_files_no_one_cheat():
    for name in ("b2.cycle.why", "b2.shot.owner_gate_flags", "b3.vchange.cause"):
        assert _info(name)[0] == "other", name
        assert cp.rule_cheat(_Rule(when=_cmp(name, "eq", 2))) == "other", name
    assert "2, 4, 8 or 16 for reload reasons" in _info("b2.cycle.why")[1]
    # control: a reload condition beside the code files under instant reload
    assert cp.rule_cheat(_Rule(when=_all(GAP, _cmp("b2.cycle.why", "eq", 2)))) == "instant_reload"


def test_rv_v39_edge_and_target_counts_are_bounces():
    for name in ("rec.p3n.edge", "rec.p3n.target"):
        assert _info(name)[1].startswith("bounces of the other player's bullets"), name
        assert "each bounce counted" in _info(name)[1], name


def test_rv_v40_files_with_no_reading_include_the_pending():
    assert "not read yet" in _info("ic.seat.gdig_not_ok")[1]
    assert "could not read" not in _info("ic.seat.gdig_not_ok")[1]


def test_rv_v41_foreign_patches_are_counted_on_the_mods_own_functions():
    want = "game functions the mod depends on that code other than the mod changed"
    assert _info("ic.seat.hp_foreign_methods")[1] == want
    assert _info("ic.seat.hp_owner_names")[1].endswith("game functions the mod depends on")
    # control: the measure over every patched function keeps its words
    assert _info("ic.seat.hp_all_patched")[1] == "game functions changed by any code, the mod included"


def test_rv_v42_the_update_that_puts_the_player_in_position_is_counted():
    assert _info("ic.point.seen_td_max")[1].endswith("through the update that put them in position")
    assert _info("ic.point.seen_td_sat")[1].endswith("through the update that put the player in position")


def test_rv_v43_the_aim_summary_has_no_single_unit():
    name, words, unit = ("rec.a1sum",) + _info("rec.a1sum")[1:]
    assert unit is None and "samples" in words and "unsighted" in words, name


def test_rv_v44_the_missing_block_count_says_what_it_leaves_out():
    w = _info("seat.blocks_unrecorded_by_other")[1]
    assert "window-opening" in w and "leaving out the game's last moments" in w and "0 if it omits some" in w


def test_rv_every_changed_row_keeps_the_page_word_rules():
    for name in ("b2.cycle.why", "b2.shot.owner_gate_flags", "b3.vchange.cause", "rec.p3n.edge", "rec.p3n.target",
                 "ic.seat.gdig_not_ok", "ic.seat.hp_foreign_methods", "ic.seat.hp_owner_names",
                 "ic.point.seen_td_max", "ic.point.seen_td_sat", "ic.point.seen_gap_max", "ic.point.seen_n_pk",
                 "rec.a1sum", "seat.blocks_unrecorded_by_other", "seat.blocks_case_a_late", "seat.blocks_case_b"):
        w = _info(name)[1]
        assert w == w.strip() and len(w) <= 120 and not w.endswith("."), (name, len(w))
        assert not any(c in w for c in "_{}|<>"), name
