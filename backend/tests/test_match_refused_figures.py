"""The measure of the match row's list of refused figures.

No database. The entries are MADE UP."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import review_measures as rm  # noqa: E402

NAME = "match.refused_figures"


def _count(match):
    return rm.REGISTRY[NAME].impl[0](rm.Ctx([], None, match, frozenset(), {}, {}), None)


@pytest.mark.parametrize("held, count", [
    ([], 0), (["p1_ping_avg"], 1), (["p1_ping_avg", "p2_ping_avg", "match_duration"], 3),
])
def test_it_counts_the_entries_of_the_rows_list(held, count):
    assert _count({"id": 1, "refused_figures": held}) == count


@pytest.mark.parametrize("match", [
    None,                                                  # no match row
    {"id": 1},                                             # a statement that does not read the column
    {"id": 1, "refused_figures": None},                    # none refused, or a row older than the column
    {"id": 1, "refused_figures": "p1_ping_avg"},           # no list
])
def test_without_a_list_it_is_not_known(match):
    assert _count(match) is None


def test_it_is_about_the_game_and_not_about_a_player():
    assert rm.REGISTRY[NAME].kind == "measure" and rm.REGISTRY[NAME].subject == "game"
