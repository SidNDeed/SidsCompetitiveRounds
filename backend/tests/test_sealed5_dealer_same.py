"""Beside a hand that one player's record shows of the OTHER player: whether that
player's own record of the same deal shows the same cards."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import card_measures as cm  # noqa: E402
import card_revision_kit as k  # noqa: E402
import review_measures as rm  # noqa: E402

NAME = "b4.hand.dealer_same"


def same(edit=None, names=None, alone=False):
    """The measure over every hand: four of the first record (its second and
    third are the other player's), then the same four in the second record."""
    full = k.fixture_record("full_game")
    other = k.renamed(k.mirror(full), names or {})
    if edit is not None:
        edit(other)
    records = [("a", "b", full)] + ([] if alone else [("b", "a", other)])
    return [r[NAME] for r, _m in k.view(records)["hands"]]


def test_the_other_players_hands_are_confirmed_and_the_own_ones_are_not_asked():
    assert same() == [None, 1, 1, None, 1, None, None, 1]


def test_another_card_in_the_dealers_own_record_is_a_no():
    def edit(rec):
        rec["hd"][1][6] = [5, 6, 7, 8, 0]
    assert same(edit) == [None, 0, 1, None, 1, None, None, 1]


def test_the_name_decides_and_not_the_pools_number():
    assert same(names={9: "Other"}) == [None, 0, 1, None, 1, None, None, 1]


def test_a_card_without_a_name_is_not_known():
    assert same(names={9: ""}) == [None, None, 1, None, 1, None, None, 1]


def test_a_missing_record_or_deal_is_not_known():
    assert same(alone=True) == [None, None, None, None]

    def another_deal(rec):
        rec["hd"][1][14] = 9999
    assert same(another_deal) == [None, None, 1, None, 1, None, None, 1]


def test_a_dealers_record_that_lost_something_confirms_nothing():
    def lost(rec):
        rec["inc"] = cm.INC["lost"]
    assert same(lost) == [None] * 8


def test_the_measure_stands_in_the_vocabulary_and_the_catalog():
    assert rm.REGISTRY[NAME].subject == "card.hand" and NAME in cm.MEASURES["card.hand"]
    assert set(cm.NEEDS[NAME]) == {"whole", "hd", "sl", "cards"}
