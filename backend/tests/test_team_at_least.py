"""A team finding keeps the word that one of its numbers is only a lower bound,
from the pair's rule (team_pairs) into the stored details (team_attach), and a
pair's 1v1 record comes back with every amendment's keys.

Every rule, number, label and player here is made up."""

import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_measures as cbm  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import team_attach as ta  # noqa: E402
import team_pairs as tp  # noqa: E402
import test_team_combat_wire as wire  # noqa: E402
import test_team_pairs as ttp  # noqa: E402

P = ttp.P


# -- the pair's record ---------------------------------------------------------------

@pytest.mark.parametrize("case", wire.CASES)
def test_a_pairs_record_comes_back_with_every_amendment(case):
    whole = wire.one(case)
    # the stored object may come back with its members in another order
    back = ttp.built(tp.rebuild_combat, ttp.turned_keys(wire.team(whole, 1)), 1)
    assert cbm.dumps(back) == cbm.dumps(whole)
    for slot in (1, 2, 3):
        back = ttp.built(tp.rebuild_combat, wire.team(whole, 3), slot)
        assert back.get("a3_tot") == ([0, 2, 57, 1204] if case.startswith("third") else None)


# -- from the rule to the finding -------------------------------------------------------

def finding_of(value):
    """The one finding of a made-up check that shows `value`."""
    show = rm.Entry("measure", "made.up.shown", (lambda ctx, p: value,), subject="combat.aim")
    rs = rr.Ruleset()
    rs.rules = [ttp._rule(ttp.AIM, "combat", "combat.aim", "b1.hist.meas_volleys", 40.37, show=show)]
    out = tp.judge_game("ffa", P[:3], ttp.combat_game(P[:3], hits={(P[1], P[0])}), rs, [ttp.listed(ttp.AIM)],
                        most=0.6)
    (finding,) = out["findings"]
    return finding


def test_a_lower_bound_is_named_beside_the_items():
    finding = finding_of(rm.at_least(5, True))
    assert finding["items"] == [{"show": {"value": 5}, "with": [P[1]], "n": 1}]
    assert finding["at_least"] == [["value"]]
    stored = json.loads(json.dumps(ta.finding_details(finding, [P[1]], False)))
    assert stored["items"][0]["show"] == {"value": 5} and stored["at_least"] == [["value"]]


def test_a_finding_without_a_lower_bound_has_no_such_list():
    finding = finding_of(5)
    assert finding["items"] == [{"show": {"value": 5}, "with": [P[1]], "n": 1}]
    assert "at_least" not in finding
    assert "at_least" not in ta.finding_details(finding, [P[1]], False)


def test_a_lower_bound_and_the_same_exact_number_are_two_items():
    low = rm.at_least(5, True)
    items = tp._items([("a", {"v": low}), ("b", {"v": 5}), ("c", {"v": rm.at_least(5, True)}), ("d", {"v": 5})])
    assert [(it["with"], it["n"]) for it in items] == [(["a", "c"], 2), (["b", "d"], 2)]
    assert [isinstance(it["show"]["v"], rm.AtLeast) for it in items] == [True, False]


# -- from the finding to the stored details --------------------------------------------------

def finding(n, size=1, lows=None, **more):
    out = {"kind": "combat", "rule": "r", "player": "B", "asked": ["A"], "witnesses": ["A"], "own": False,
           "own_asked": True,
           "items": [{"show": {"v": "x" * size + str(i), "w": i}, "with": ["A"], "n": 1} for i in range(n)]}
    if lows is not None:
        out["at_least"] = lows
    return dict(out, **more)


def marks(n):
    """One entry per item, no two neighbours alike, so a shifted list differs."""
    return [[["w"], [], ["v", "w"]][i % 3] for i in range(n)]


def test_the_list_is_cut_with_the_items_at_the_ceiling():
    out = ta.finding_details(finding(50, lows=marks(50)), ["A"], False)
    assert len(out["items"]) == 20 and out["items_cut"] == 30
    assert out["at_least"] == marks(20)


def test_the_list_is_cut_with_the_items_by_size_and_its_own_bytes_count():
    plain = ta.finding_details(finding(20, size=120), ["A"], False)
    long_marks = [["w", "w" * 80] for _ in range(20)]
    out = ta.finding_details(finding(20, size=120, lows=long_marks), ["A"], False)
    kept = len(out["items"])
    assert 0 < kept < len(plain["items"])
    assert out["at_least"] == long_marks[:kept] and out["items_cut"] == 20 - kept
    assert len(json.dumps(out)) <= 4096


def test_no_item_kept_leaves_no_list():
    out = ta.finding_details(finding(1, size=9000, lows=[["w"]]), ["A"], False)
    assert out["items"] == [] and out["items_cut"] == 1 and "at_least" not in out


def test_a_list_without_one_entry_per_item_is_left_out():
    assert "at_least" not in ta.finding_details(finding(3, lows=[["w"]]), ["A"], False)
    assert ta.finding_details(finding(3, lows=marks(3)), ["A"], False)["at_least"] == marks(3)


def test_the_lower_ids_word_is_not_taken_over():
    """`subject_is_lo` compares the two ids of ONE 1v1 pair. A team finding's
    items come from several pairs, and `player` says whom it is about."""
    out = ta.finding_details(finding(2, lows=marks(2), subject_is_lo=[True, False]), ["A"], False)
    assert "subject_is_lo" not in out
    assert out["player"] == "B" and out["at_least"] == marks(2)
