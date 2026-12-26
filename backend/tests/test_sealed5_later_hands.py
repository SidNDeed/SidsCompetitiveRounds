"""The count of later Same Cards cards that differ is a number only where a later
shared card of one player stood beside one of the other's."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import copy  # noqa: E402

import card_revision_kit as k  # noqa: E402

SRC, SQ = 12, 13                     # a hand's shared slots and its place in the sequence


def later(**change):
    """The count for the second game with its later hand (the third of the
    list) changed in the other player's record."""
    c = k.fixture_census("game2_held_samecards")
    mine = k.on_census(k.fixture_record("game2_held_samecards"), c)
    theirs = copy.deepcopy(mine)
    hand = theirs["hd"][2]
    assert (hand[SRC], hand[SQ]) == (13, 2)                      # slots 1, 3 and 4 of the second deal
    hand[SRC], hand[SQ] = change.get("src", hand[SRC]), change.get("sq", hand[SQ])
    return k.view([("a", "b", mine), ("b", "a", theirs)], [c], "on")["game"]["b4.sc.k"]


def test_a_later_hand_that_was_compared_gives_a_count():
    assert later() == 0
    assert later(src=1) == 0                                     # one shared slot in common is enough


def test_a_later_hand_without_its_partner_was_not_compared():
    assert later(sq=3) is None


def test_two_later_hands_without_a_shared_slot_in_common_were_not_compared():
    assert later(src=2) is None
