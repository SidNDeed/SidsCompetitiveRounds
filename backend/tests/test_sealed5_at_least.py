"""A count from a list that was cut is a lower bound: a comparison answers only
what the bound decides, sums and distances over it are not known, and a finding
says which of its numbers are lower bounds. Every level here is made up."""

import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import identity_clock_fixtures as ix  # noqa: E402
import identity_clock_measures as icm  # noqa: E402
import review_calibrate as rc  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402
import seat_evidence as se  # noqa: E402

CMP = rm.REGISTRY["op.cmp"].impl[0]
IN_SET = rm.REGISTRY["op.in_set"].impl[0]
PARAMS = tk.synthetic_doc()["measure_params"]
UNRECORDED = "seat.blocks_unrecorded_by_other"
ID_LATE = "r0000e521"
T = 5_000_000


def bound(v, want):
    """`v` is the lower bound `want`, not the plain number."""
    return isinstance(v, rm.AtLeast) and v == want


def plain(v, want):
    return not isinstance(v, rm.AtLeast) and v == want


# -- the operators ---------------------------------------------------------------

# the bound is 5: the answers against 4, 5 and 6
RELATIONS = {"gt": (True, None, None), "ge": (True, True, None), "lt": (False, False, None),
             "le": (False, None, None), "eq": (False, None, None), "ne": (True, None, None)}


@pytest.mark.parametrize("five", [rm.AtLeastInt(5), rm.AtLeastFloat(5.0)])
@pytest.mark.parametrize("rel", sorted(RELATIONS))
def test_a_relation_answers_only_what_the_bound_decides(rel, five):
    assert tuple(CMP(five, rel, v) for v in (4, 5, 6)) == RELATIONS[rel]


@pytest.mark.parametrize("rel", sorted(RELATIONS))
def test_a_bound_on_the_right_or_on_both_sides_is_not_known(rel):
    five = rm.AtLeastInt(5)
    assert [CMP(v, rel, five) for v in (4, 5, 6, five)] == [None] * 4
    assert CMP(5, rel, 5) is (rel in ("ge", "le", "eq"))         # control: two plain numbers


def test_a_bound_of_nought_needs_no_case_of_its_own():
    none_yet = rm.AtLeastInt(0)
    assert CMP(none_yet, "ge", 0) is True and CMP(none_yet, "gt", 0) is None
    assert CMP(none_yet, "eq", 0) is None


def test_an_unknown_relation_is_still_refused():
    with pytest.raises(ValueError, match="unknown relation"):
        CMP(rm.AtLeastInt(5), "near", 4)


def test_a_set_of_values_cannot_hold_a_lower_bound():
    assert IN_SET(5, [4, 5]) is True and IN_SET(3, [4, 5]) is False
    assert IN_SET(rm.AtLeastInt(5), [4, 5]) is None and IN_SET(rm.AtLeastInt(3), [4, 5]) is None


@pytest.mark.parametrize("node, whole", [
    (("abs", ("v", 5)), 5), (("add", ("v", 5), ("v", 2)), 7), (("sub", ("v", 5), ("v", 2)), 3),
    (("add", ("v", 2), ("v", 5)), 7), (("sub", ("v", 2), ("v", 5)), -3)])
def test_a_sum_or_a_distance_over_a_bound_is_not_known(node, whole):
    assert rr.eval_expr(node, None, {}, None) == whole
    cut = (node[0],) + tuple(("v", rm.AtLeastInt(5)) if x == ("v", 5) else x for x in node[1:])
    assert rr.eval_expr(cut, None, {}, None) is None


def test_a_bound_is_stored_as_a_plain_number_and_shown_with_its_words():
    assert json.dumps([rm.AtLeastInt(3), rm.AtLeastFloat(1.5)]) == "[3, 1.5]"
    assert rr._render_value(rm.AtLeastInt(3), 0) == "at least 3"
    assert rr._render_value(rm.AtLeastFloat(1.5), 1) == "at least 1.5"


def test_the_tuning_tool_takes_no_bound_as_a_sample():
    assert rc._calib_value(3) == 3 and rc._calib_value(1.5) == 1.5
    assert rc._calib_value(rm.AtLeastInt(3)) is None and rc._calib_value(rm.AtLeastFloat(1.5)) is None


# -- the game measures -----------------------------------------------------------

def read(name, records):
    entry = rm.REGISTRY[name]
    ctx = rm.Ctx(records, 0, tk.MATCH, set(), PARAMS, {})
    return entry.impl[0](ctx, PARAMS[entry.family] if entry.family else None)


def _cut(rec, key):
    return dict(rec, omit=dict(rec["omit"], **{key: 1}))


def _blocks():
    """Seat A sent three blocks, seat B recorded the first; the third lies
    inside the made-up in-flight span before A's last stamp."""
    a = tk.rec(blk_sent=[[T, 0, 0, 10], [T + 4000, 0, 0, 10], [T + 9000, 0, 0, 10]])
    b = tk.rec(rounds=[3, 5], blk_recv=[[T, 0, 0, T + 40, 1]])
    return a, b


def test_unrecorded_blocks_with_own_blocks_missing_are_a_lower_bound():
    a, b = _blocks()
    assert plain(read(UNRECORDED, tk.game(a, b)), 1)
    assert bound(read(UNRECORDED, tk.game(_cut(a, "blk_sent"), b)), 1)
    empty = tk.game(_cut(tk.rec(), "blk_sent"), tk.rec(rounds=[3, 5]))
    assert bound(read(UNRECORDED, empty), 0)


def test_unrecorded_blocks_with_hits_missing_are_one_only_where_a_block_hangs_on_them():
    a, b = _blocks()
    assert bound(read(UNRECORDED, tk.game(_cut(a, "hit_recv"), b)), 1)       # the third may be old after all
    b["blk_recv"].append([T + 9000, 0, 0, T + 9040, 1])
    assert plain(read(UNRECORDED, tk.game(_cut(a, "hit_recv"), b)), 1)


def _through():
    """One block of A in time at B, whose own window let a hit through."""
    a = tk.rec(blk_sent=[[T, 0, 0, 0]], hit_recv=[[0, T + 100, 0, 0, T + 101, 0, 1, -1]])
    b = tk.rec(rounds=[3, 5], blk_recv=[[T, 0, 0, T + 10, 1]],
               hit_sent=[[0, T + 100, 0, 0, 50, 0, T, 0, 0, 1]])
    return a, b


CASES = [("seat.blocks_case_a_late", 0), ("seat.blocks_case_b", 0), ("seat.blocks_case_c", 1)]


@pytest.mark.parametrize("name, want", CASES)
def test_a_block_case_with_own_blocks_missing_is_a_lower_bound(name, want):
    a, b = _through()
    assert plain(read(name, tk.game(a, b)), want)
    assert bound(read(name, tk.game(_cut(a, "blk_sent"), b)), want)


@pytest.mark.parametrize("name, want", CASES)
def test_a_block_case_with_a_block_undecided_is_a_lower_bound(name, want):
    a, b = _through()
    a["blk_sent"].append([T + 5000, 0, 1, 0])
    a["hit_recv"].append([0, T + 5100, 0, 0, T + 5101, 0, 1, -1])
    assert plain(read(name, tk.game(a, b)), want)                # the hit is known not to be there
    assert bound(read(name, tk.game(a, _cut(b, "hit_sent"))), want)


# -- the identity measures -------------------------------------------------------

def seat(name, rec):
    entry = rm.REGISTRY["ic.seat." + name]
    rows = icm.icm_subjects([{"seat": "A", "other": "B", "rec": rec}], {"release": {}, "game_files": set()})
    return entry.impl[0](rows[entry.subject][0], {"window": 2} if entry.family else None)


ORIGINS = [["One", "1.0", 4], ["Two", "1.0", 5], ["Three", "1.0", 5], ["Four", "1.0", 6], ["Five", "1.0", 0]]


@pytest.mark.parametrize("name, key, want", [
    ("asm_origin_other", "asm", 1), ("asm_origin_none", "asm", 2), ("asm_origin_unreadable", "asm", 1),
    ("hp_foreign_methods", "hp", 1), ("rpc_total", "rpc_o", 440)])
def test_a_count_over_a_cut_list_is_a_lower_bound(name, key, want):
    rec = ix.base_record(asm=ORIGINS)
    assert plain(seat(name, rec), want)
    assert bound(seat(name, _cut(rec, key)), want)


def test_the_largest_step_found_in_a_cut_list_is_a_lower_bound_and_its_place_is_not_known():
    rec = ix.base_record(cad_b=[[i, 300, 33 if i < 3 else 66, 33, 0] for i in range(5)])
    assert plain(seat("cad_step_ratio", rec), 2) and seat("cad_step_bucket", rec) == 3
    cut = _cut(rec, "cad_b")
    assert bound(seat("cad_step_ratio", cut), 2) and seat("cad_step_bucket", cut) is None
    assert seat("cad_step_ratio", _cut(ix.base_record(), "cad_b")) is None   # too few buckets for a step


def _steps(*rows):
    """A record of these buckets: (time between updates, stated time, updates at the limit, updates or else 300).
    They are the buckets from 1 on: bucket 0, with the game's first update, is the first of them once more."""
    return ix.base_record(cad_b=[[i, (row + (300,))[3], *row[:3]] for i, row in enumerate(rows[:1] + rows)])


@pytest.mark.parametrize("first, then, want", [
    ((33, 33), (50, 50), 1), ((28, 28), (50, 50), 1), ((25, 25), (50, 50), 1), ((33, 33), (67, 67), 1),
    ((28, 27), (50, 49), 1372 / 1350)],
    ids=["60 to 40 pictures", "144 to 40", "a steady 40", "60 to 15", "144 to 40, rounded apart"])
def test_a_change_of_the_players_own_picture_rate_is_no_step(first, then, want):
    a, b = first + (0,), then + (0,)
    assert plain(seat("cad_step_ratio", _steps(a, a, b, b)), want)
    # control: the same times between updates under one stated time are a step of their whole size
    a, b = (first[0], 33, 0), (then[0], 33, 0)
    assert plain(seat("cad_step_ratio", _steps(a, a, b, b)), then[0] / first[0]) and then[0] / first[0] > want


@pytest.mark.parametrize("first, then", [
    ((33, 33), (66, 33)), ((50, 50), (100, 50)), ((66, 33), (33, 33)), ((33, 33), (100, 50))],
    ids=["at 60 pictures", "at 40", "they end", "and fewer pictures"])
def test_lost_updates_are_a_step(first, then):
    a, b = first + (0,), then + (0,)
    rec = _steps(a, a, b, b)
    assert plain(seat("cad_step_ratio", rec), 2) and seat("cad_step_bucket", rec) == 3


@pytest.mark.parametrize("updates", [1, 3])
def test_a_player_who_stands_still_is_no_step(updates):
    even = (33, 33, 0)
    assert plain(seat("cad_step_ratio", _steps(even, even, (1000, 33, 0, updates), even, even)), 1)


def test_a_bucket_counts_when_its_updates_state_a_quarter_of_it():
    even = (50, 50, 0)
    assert plain(seat("cad_step_ratio", _steps(even, even, (200, 50, 0, 50), (200, 50, 0, 50))), 4)
    assert seat("cad_step_ratio", _steps(even, even, (200, 50, 0, 49), (200, 50, 0, 49))) is None


@pytest.mark.parametrize("sat", [150, 160, 300])
def test_a_stated_time_mostly_at_its_limit_is_no_time(sat):
    even = (33, 33, 0)
    rec = _steps(even, even, (125, 100, sat), (125, 100, sat))
    assert seat("cad_step_ratio", rec) is None and seat("cad_step_bucket", rec) is None
    # control: fewer than half at the limit
    assert plain(seat("cad_step_ratio", _steps(even, even, (120, 90, 120), (120, 90, 120))), 4 / 3)


@pytest.mark.parametrize("out", [(-1, 33, 0), (33, -1, 0), (33, 0, 0), (125, 100, 300), (1000, 33, 0, 1)])
def test_two_full_windows_are_counted_after_the_leaving_out(out):
    even, lost = (33, 33, 0), (66, 33, 0)
    assert seat("cad_step_ratio", _steps(even, even, out, lost)) is None
    rec = _steps(even, even, out, lost, lost)
    assert plain(seat("cad_step_ratio", rec), 2) and seat("cad_step_bucket", rec) == 4


# -- the finding -----------------------------------------------------------------

def _finding(tmp_path, records):
    doc = tk.synthetic_doc()
    doc["rules"].append({"id": ID_LATE, "scope": "game", "subject": "seat", "effect": "flag",
                         "post": False, "post_since": None,
                         "when": tk.cmp(tk.M(UNRECORDED), "gt", tk.V(0)),
                         "show": [["seat", "seat.index"], ["late", UNRECORDED]],
                         "line": "synthetic {late}"})
    store, rev = tk.build_revision(tmp_path, doc, tk.quiet_cases() + [tk.case(
        tk.game(*_blocks()), [tk.ID_NOT_GAP, ID_LATE])], name="late")
    rs = rr.load_dir(os.path.join(store, "rules-" + rev))
    findings, _fired, errors = rs.evaluate_game(records, tk.MATCH, tk.registry_of(records))
    assert errors == 0
    return {rule.id: det for rule, det in findings}


def test_a_finding_names_the_numbers_that_are_lower_bounds(tmp_path):
    a, b = _blocks()
    got = _finding(tmp_path, tk.game(_cut(a, "blk_sent"), b))
    # the check sets one seat's blocks against the other's record, so it names no player
    assert got[ID_LATE] == {"items": [{"seat": 0, "late": 1}], "subject_is_lo": [None], "at_least": [["late"]]}
    assert json.loads(se._dumps(got[ID_LATE])) == got[ID_LATE]
    assert set(got[tk.ID_NOT_GAP]) == {"items", "subject_is_lo"}      # another check of the same game


def test_a_finding_of_whole_lists_has_no_such_word(tmp_path):
    assert _finding(tmp_path, tk.game(*_blocks()))[ID_LATE] == {
        "items": [{"seat": 0, "late": 1}], "subject_is_lo": [None]}


def test_a_cut_finding_keeps_the_words_of_the_items_it_keeps():
    items = [{"n": i, "text": "x" * 90} for i in range(60)]
    marks = [["n"] if i % 3 == 0 else [] for i in range(60)]
    out = se.bounded_details({"items": items, "at_least": marks})
    kept = len(out["items"])
    assert out["truncated"] is True and 0 < kept < 60
    assert out["at_least"] == marks[:kept] and len(se._dumps(out)) <= 2048
