"""A card whose name one record could not read answers "not known"; it is never
another card. A difference that needs no name still counts."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import card_measures as cm  # noqa: E402
import card_revision_kit as k  # noqa: E402

# the full game's pairs in the view's order: phase of the hand
PHASES = [0, 3, 1, 2]


def pairs(names):
    """The pair rows of the full game where the second record names `names`."""
    full = k.fixture_record("full_game")
    v = k.view([("a", "b", full), ("b", "a", k.renamed(k.mirror(full), names))])
    assert [r["b4.pair.phase"] for r, _m in v["pairs"]] == PHASES
    return {part: [r["b4.pair." + part] for r, _m in v["pairs"]] for part in ("slot", "pick", "held")}


def test_the_control_agrees_everywhere():
    assert pairs({}) == {"slot": [0, 0, 0, 0], "pick": [0, 0, 0, 0], "held": [0, 0, 0, 0]}


def test_another_name_is_a_difference_in_every_measure_that_reads_it():
    # Card9 is in the hand of phase 1, was its pick, and is held in phase 2
    assert pairs({9: "Other"}) == {"slot": [0, 0, 1, 0], "pick": [0, 0, 1, 0], "held": [0, 0, 0, 1]}


def test_an_empty_name_is_not_known_in_every_measure_that_reads_it():
    assert pairs({9: ""}) == {"slot": [0, 0, None, 0], "pick": [0, 0, None, 0], "held": [0, 0, 0, None]}


def test_an_empty_name_beside_the_pick_leaves_the_pick_known():
    # Card8 is in the hands of phase 1 and 3 and is picked in neither
    assert pairs({8: ""}) == {"slot": [0, None, None, 0], "pick": [0, 0, 0, 0], "held": [0, 0, 0, 0]}


def test_a_difference_that_needs_no_name_still_counts():
    full = k.fixture_record("full_game")
    other = k.renamed(k.mirror(full), {9: "", 5: ""})
    other["hd"][1][9] = 0                                        # another slot picked in phase 1
    v = k.view([("a", "b", full), ("b", "a", other)])
    assert [r["b4.pair.pick"] for r, _m in v["pairs"]] == [0, 0, 1, 0]


class _Names:
    def __init__(self, names):
        self.names = names


def test_held_lists_of_two_lengths_differ_without_any_name():
    a, b = _Names({1: "A", 2: ""}), _Names({1: "A", 2: ""})
    assert cm._held_differs(a, [1, 2], b, [1]) == 1
    assert cm._held_differs(a, [1, 2], b, [1, 2]) is None
    assert cm._held_differs(a, [1], b, [1]) == 0
    assert cm._held_differs(a, None, b, [1]) is None


@pytest.mark.parametrize("name, want", [("Card4", 0), ("Other", 1), ("", None)])
def test_the_shared_opening_hands(name, want):
    g2 = k.fixture_record("game2_held_samecards")
    v = k.view([("a", "b", g2), ("b", "a", k.renamed(g2, {4: name}))], [], "on")
    assert v["game"]["b4.sc.open"] == want


@pytest.mark.parametrize("name, want", [("Card8", 0), ("", None)])
def test_the_later_shared_hands(name, want):
    """Both records without the name: equal texts, and still not known."""
    c = k.fixture_census("game2_held_samecards")
    g2 = k.on_census(k.renamed(k.fixture_record("game2_held_samecards"), {8: name}), c)
    v = k.view([("a", "b", g2), ("b", "a", g2)], [c], "on")
    assert v["game"]["b4.sc.k"] == want


@pytest.mark.parametrize("name, want", [("Card4", (0, 0)), ("", (None, None))])
def test_the_picks_against_the_report(name, want):
    full = k.renamed(k.fixture_record("full_game"), {4: name})
    v = k.view([("a", "b", full)], report={"a": ["Card2", "Card4"]})
    row = v["records"][0][0]
    part = "b4.report.picks." + cm.WORD["self"]
    assert (row[part + ".rec"], row[part + ".rep"]) == want
