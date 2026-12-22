"""What a posted finding carries into flagged_matches, and how its line words a
value that is not known and a number that is only a lower bound.

No database. Rules, labels and numbers are MADE UP."""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import flag_evidence as fe  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import seat_evidence as se  # noqa: E402


class _Rule:
    id = "r0a1b2c3d"
    line = rr._compile_template("n {n} f {f:1} w {w} z {z|none}", {"n", "f", "w", "z"})


class _Rules:
    rev = "made-up"

    def render_line(self, rule, items):
        return rr.render_line(rule, items)


LIVE = [{"n": rm.at_least(3, True), "f": 0.25, "w": None, "z": None},
        {"n": 4, "f": rm.at_least(2.0, True), "w": "word", "z": 5}]


def _stored(items, **over):
    """The details as the evaluator makes them, after their way through the database."""
    return json.loads(json.dumps(dict(rr._with_bounds({"items": items}), **over)))


def _payload(details):
    return se.review_flag_payload(_Rules(), _Rule, 7, details)


# -- the wording of one value ------------------------------------------------------------------------

@pytest.mark.parametrize("value, places, words", [
    (None, 3, "not known"), (rm.at_least(3, True), 3, "at least 3"), (rm.at_least(0.25, True), 1, "at least 0.2"),
    (rm.at_least(2.0, True), 3, "at least 2.000"), (rm.at_least(0, True), 3, "at least 0"),
    # controls: a number that is no bound, a bool, a text and a list
    (rm.at_least(3, False), 3, "3"), (0.25, 1, "0.2"), (True, 3, "1"), (False, 3, "0"), ("None", 3, "None"),
    ([1, None, rm.at_least(2, True)], 3, "1/not known/at least 2"),
])
def test_a_value_is_worded_by_what_is_known_of_it(value, places, words):
    assert rr._render_value(value, places) == words


def test_a_lower_bound_is_rounded_as_the_plain_number_is():
    for value, places in ((0.25, 1), (0.35, 1), (2.5, 0), (1234.5678, 2)):
        assert rr._render_value(rm.at_least(value, True), places) == "at least " + rr._render_value(value, places)


# -- the posted finding ------------------------------------------------------------------------------

def test_a_posted_line_reads_as_the_live_one_did():
    want = rr.render_line(_Rule, LIVE)
    assert want == "n at least 3 f 0.2 w not known z none\nn 4 f at least 2.0 w word z 5"
    got = _payload(_stored(LIVE))
    assert got["line"] == want
    # the numbers beside it stay plain
    assert got["items"] == json.loads(json.dumps(LIVE)) and type(got["items"][0]["n"]) is int
    assert "at least" not in json.dumps(got["items"])


def test_the_two_lists_beside_the_items_are_carried():
    got = _payload(_stored(LIVE, subject_is_lo=[True, None]))
    assert got["subject_is_lo"] == [True, None] and got["at_least"] == [["n"], ["f"]]
    assert got["rule_id"] == _Rule.id and got["rules_rev"] == "made-up" and got["seat_finding_id"] == 7


def test_a_finding_without_the_lists_gives_the_payload_it_gave_before():
    items = [{"n": 1, "f": 0.5, "w": "word", "z": 2}]
    assert _payload({"items": items, "notes": ["a note", None, ""], "truncated": True}) == {
        "rule_id": _Rule.id, "rules_rev": "made-up", "line": "n 1 f 0.5 w word z 2\na note", "items": items,
        "seat_finding_id": 7, "truncated": True}


@pytest.mark.parametrize("details,named", [
    ({"about_steam_ids": ["7002", None, "7002"]}, ["7002"]), ({"about_steam_ids": ["7002", "7001"]}, ["7001", "7002"]),
    ({"about_steam_ids": [None]}, []), ({"about_steam_ids": ["7009"]}, []),
    ({"line": "n 1", "subject_is_lo": [True]}, [])])                 # a flag written before the list was
def test_the_feed_names_whom_the_posted_items_are_about(details, named):
    assert fe._suspects("review", details, {"p1_steam_id": "7001", "p2_steam_id": "7002"}) == named


def test_a_list_that_does_not_hold_one_entry_per_item_is_left_out():
    det = _stored(LIVE, subject_is_lo=[True])
    det["at_least"] = [["n"]]
    got = _payload(det)
    assert "subject_is_lo" not in got and "at_least" not in got
    assert "at least" not in got["line"]                      # no item is credited with another's mark


def test_a_cut_finding_keeps_the_lists_in_step_with_the_items_it_keeps():
    items = [{"n": rm.at_least(i, i % 2), "f": 0.5, "w": "w" * 60, "z": None} for i in range(60)]
    det = se.bounded_details(dict(rr._with_bounds({"items": items}), subject_is_lo=[i % 3 == 0 for i in range(60)]))
    got = _payload(json.loads(json.dumps(det)))
    kept = len(got["items"])
    assert got["truncated"] is True and 1 < kept < 60
    assert got["subject_is_lo"] == [i % 3 == 0 for i in range(kept)]
    assert got["at_least"] == [["n"] if i % 2 else [] for i in range(kept)]
