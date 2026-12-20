"""Round rv, lane WD4: the filing of a check under a cheat (V10, V11) and the
words the cheat page says about a check and a measure (V12 to V15, V30 to
V32, V38 to V44).

Each test names the review finding it proves. No database. Rules here are
MADE UP; no level of the real private rule store appears in this file."""

import pytest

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


# V10 and V11 (a guard never files, a plugin guard never names): the condition probing they tested was
# deleted in round rw (M1, filing by bound); test_admin_cheat_page_rw_wd.py proves the filing that replaced it.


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
    # the counts decide over a stored z when both agree; a z of the other sign stops the direction (rw V30)
    assert "less often" in _line(rule, {"s": 4999, "t": 10000, "p": 0.5, "z": -0.1})
    assert "were counted against their usual rate" in _line(rule, {"s": 4999, "t": 10000, "p": 0.5, "z": 0.0})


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
    # WD5: a test of b2.cycle.why files by the bits the values it admits carry (test_wd5_why_*)
    for name in ("b2.shot.owner_gate_flags", "b3.vchange.cause"):
        assert cp.rule_cheat(_Rule(when=_cmp(name, "eq", 2))) == "other", name
    assert "2, 4, 8 or 16 for reload reasons" in _info("b2.cycle.why")[1]
    # round rw, filing by bound: a reload condition beside the code reads two cheats' measures
    assert cp.rule_cheat(_Rule(when=_all(GAP, _cmp("b2.cycle.why", "eq", 2)))) == "several"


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
    assert "window-opening" in w and "in flight at this player's last stamp" in w and "0 if it omits some" in w


def test_rv_every_changed_row_keeps_the_page_word_rules():
    for name in ("b2.cycle.why", "b2.shot.owner_gate_flags", "b3.vchange.cause", "rec.p3n.edge", "rec.p3n.target",
                 "ic.seat.gdig_not_ok", "ic.seat.hp_foreign_methods", "ic.seat.hp_owner_names",
                 "ic.point.seen_td_max", "ic.point.seen_td_sat", "ic.point.seen_gap_max", "ic.point.seen_n_pk",
                 "rec.a1sum", "seat.blocks_unrecorded_by_other", "seat.blocks_case_a_late", "seat.blocks_case_b"):
        w = _info(name)[1]
        assert w == w.strip() and len(w) <= 120 and not w.endswith("."), (name, len(w))
        assert not any(c in w for c in "_{}|<>"), name


# -- WD5: the sweep of the rows checked by class only, each against the code that writes it ---------
#
# b2.cycle.why is written by CombatEvidenceCore.CloseCycle (and rebuilt by combat_measures.rebuild_cycle):
# 1 more shots than the magazine and its regeneration hold; 2, 4, 8 and 16 reload reasons.

WHY = "b2.cycle.why"


def _why(rel, level):
    return cp.rule_cheat(_Rule(when=_cmp(WHY, rel, level)))


def test_wd5_why_files_under_other_whatever_values_it_admits():
    # round rw, filing by bound: the code is an `other` measure; what values a test admits is never read
    for rel, level in (("eq", 1), ("eq", 2), ("ge", 2), ("eq", 16), ("eq", 3), ("ne", 0), ("gt", 0), ("eq", 0)):
        assert _why(rel, level) == "other", (rel, level)
    assert cp.rule_cheat(_Rule(when=_in_set(WHY, [1, 3, 5]))) == "other"
    assert cp.rule_cheat(_Rule(when=_any(_cmp(WHY, "eq", 1), _cmp(WHY, "eq", 8)))) == "other"


def test_wd5_why_beside_another_cheats_measure_is_several():
    rule = _Rule(when=_all(_cmp("b4.hand.dup", "gt", 0), _cmp(WHY, "eq", 1)))
    assert cp.rule_cheat(rule) == "several"
    assert cp.rule_cheats_read(rule) == ["extra_cards", "other"]
    # the codes of the gun's and the bullet's state stay with no cheat
    assert cp.rule_cheat(_Rule(when=_cmp("b2.shot.owner_gate_flags", "eq", 4))) == "other"
    assert cp.rule_cheat(_Rule(when=_cmp("b3.vchange.cause", "eq", 1))) == "other"


def test_wd5_the_created_cards_count_is_a_signed_difference():
    spx = "b4.hand.spx"
    # round rw: any test of it files by its measure, alone under extra cards, beside a reload gap as several
    assert cp.rule_cheat(_Rule(when=_cmp(spx, "lt", 0))) == "extra_cards"
    assert cp.rule_cheat(_Rule(when=_all(GAP, _cmp(spx, "eq", 0)))) == "several"
    assert " minus " in _info(spx)[1]


@pytest.mark.parametrize("name, part", [
    # SeatEvidence.cs HitEnter: imp[2] distinct bullets of unblocked hits; dec[0] and imp[0] every hit
    ("seat.observed_hits", "distinct bullets"),
    ("seat.observed_hits", "unblocked"),
    ("seat.decided_hits", "blocked ones included"),
    ("seat.other_received_hits", "blocked ones included"),
    # [this player's rounds won, the other player's]
    ("seat.rounds_recorded", "this player's, then the other's"),
    ("seat.rounds_match", "this player's, then the other's"),
    # the registry tuple holds the file digest, and its rows are release and beta
    ("seat.build_registered", "file digest"),
    ("seat.build_registered", "(release or beta)"),
    ("ic.seat.build_registered", "file digest"),
    ("ic.seat.build_registered", "(release or beta)"),
    # card rarity sums run over counted hands; the game count also holds games with none
    ("b4.rar.obs.common", "in counted hands"),
    ("b4.rar.exp.rare", "in counted hands"),
    ("b4.rar.var.uncommon", "in counted hands"),
    ("b4.rar.dev.rare", "in counted hands"),
    ("b4.rar.games", "all left out included"),
    ("b4.hand.dup", "after its first"),
    ("b4.hand.spo", "created-card list"),
    # the shot counter is -1 on a gun that is not reloading
    ("b2.shot.d_counter", "-1 when not reloading"),
    # each refill d_ is a signed difference
    ("b2.refill.d_rl_g", "record minus the other's"),
    ("b2.refill.d_rl_s", "record minus the other's"),
    ("b2.refill.d_rl_r", "record minus the other's"),
    ("b2.refill.d_st_end", "record minus the other's"),
    # the regain gap runs from the gun's previous event
    ("b2.regen.gap_g", "previous shot, refill, regain or redraw"),
    ("b2.regen.gap_s", "previous shot, refill, regain or redraw"),
    ("b2.regen.gap_r", "previous shot, refill, regain or redraw"),
    # the shortest gap after an emptied magazine, at any magazine end
    ("rec.tot_s.gap_minus_rexp_min", "emptied magazine to the next volley"),
    ("rec.tot_o.gap_minus_rexp_min", "emptied magazine to the next volley"),
    # bullet paths
    ("b3.top.dt", "two states of the bullet"),
    ("b3.tb.ang_to_me", "the player whose record this is"),
    ("b3.hm.ratio_pm", "largest turn"),
    ("b3.hm.hist", "updates of homing bullets"),
    ("b3.counts", "seen, steered"),
    # blocks: the bound is a sum of frame counts
    ("b5.pair.frame_bound", "frame counts"),
    ("b5.pair.d_pred_lo", "less the frame counts"),
    ("b5.pair.d_pred_hi", "plus the frame counts"),
    # identity and clock
    ("ic.seat.send_cfg_changes", "update rate away from its start value"),
    ("ic.seat.tdg_n", "while they moved"),
    ("ic.seat.tdg_sat", "while they moved"),
    ("ic.point.release_seen_minus_stated", "says they could move"),
    ("ic.point.seen_aim_first", "once in position"),
    ("ic.point.seen_move_first", "once in position"),
])
def test_wd5_each_changed_row_says_what_its_code_measures(name, part):
    assert part in _info(name)[1], name


@pytest.mark.parametrize("name, gone", [
    ("seat.build_registered", "a released build"),
    ("ic.seat.build_registered", "a released build"),
    ("b2.refill.d_rl_g", "against"),
    ("b2.regen.gap_g", "between regained"),
    ("rec.tot_s.gap_minus_rexp_min", "shortest reload"),
    ("b3.top.dt", "followed"),
    ("b3.tb.ang_to_me", "flew at"),
    ("b5.pair.frame_bound", "frame lengths"),
    ("ic.seat.send_cfg_changes", "send rate"),
])
def test_wd5_the_old_words_are_gone(name, gone):
    assert gone not in _info(name)[1], name


def test_wd5_units_follow_the_code():
    assert _info("b5.pair.frame_bound")[2] == "count"            # a sum of frame counts
    assert _info("b3.counts")[2] is None                         # a set of counts, no one unit
    assert _info("b5.pair.d_pred_lo")[2] == "ms"                 # control: the row stays in ms


def test_wd5_every_changed_row_keeps_the_page_word_rules():
    for name in ("seat.observed_hits", "seat.decided_hits", "seat.other_received_hits", "seat.rounds_recorded",
                 "seat.rounds_match", "seat.build_registered", "ic.seat.build_registered", "b4.rar.games",
                 "b4.rar.var.uncommon", "b4.rar.dev.uncommon", "b4.hand.dup", "b4.hand.spx", "b4.hand.spo",
                 "b2.shot.d_counter", "b2.refill.d_rl_s", "b2.regen.gap_g", "b2.regen.gap_s", "b2.regen.gap_r",
                 "rec.tot_s.gap_minus_rexp_min", "rec.tot_o.gap_minus_rexp_min", "b3.top.dt", "b3.tb.ang_to_me",
                 "b3.hm.ratio_pm", "b3.hm.hist", "b3.counts", "b5.pair.frame_bound", "b5.pair.d_pred_lo",
                 "b5.pair.d_pred_hi", "ic.seat.send_cfg_changes", "ic.seat.tdg_n", "ic.seat.tdg_sat",
                 "ic.point.release_seen_minus_stated", "ic.point.seen_aim_first", "ic.point.seen_move_first"):
        w = _info(name)[1]
        assert w == w.strip() and len(w) <= 120 and not w.endswith("."), (name, len(w))
        assert not any(c in w for c in "_{}|<>"), name
