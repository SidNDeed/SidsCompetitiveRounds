"""What a reader needs to draw a finding about a whole day as bars, without a database: `column` says which number an
entry of `numbers` is, and a 1v1 day finding says its `day` and, per item, whose games were counted against whom
(`item_about`), naming only players the finding names already.

Every rule, id, name and value is MADE UP, and so is every column name here: they are of this file alone.
"""

import json
import uuid

import admin_cheat_page as cp
import review_measures as rm
from test_admin_cheat_page import _cmp
from test_admin_cheat_page_fix_a import PA, PB, STEAM_A, STEAM_B, _item, _row, _Rule
from test_cheat_modes_page import AT, GAME, P, seats

DAY = "2026-12-18"
KEY = "%s|%s|%s" % (PA, PB, DAY)
NOBODY = {"counted": None, "against": None}
BOTH = [("today", "zz_that_day"), ("before", "zz_other_days")]
COUNTED = {"successes": "side.shots_hit", "trials": "side.shots_fired", "num": "side.shots_hit",
           "den": "side.shots_fired"}


def day_rule(kind="sitting.binomial_vs_own", show=BOTH):
    return _Rule(id="r0b0b0b0b", scope="sitting", sitting=(rm.Entry("sitting", kind), COUNTED, {}), show=list(show))


def day_item(rule, *items, dk=KEY, **over):
    return _item(rule, {"items": list(items)}, scope="sitting", dk=dk, **over)


def of(lower, today=0.75, before=0.5):
    return {"subject_is_lo": lower, "today": today, "before": before}


def columns(finding):
    return [{n["column"]: n["value"] for n in nums} for nums in finding["numbers"]]


def named(finding):
    return {p["steam_id"] for p in finding["players"] if p["role"] in ("marked", "witness")}


def test_a_day_with_both_sides_says_each_number_and_whose_it_is():
    it = day_item(day_rule(), of(True), of(False, 0.25, 0.125))
    assert columns(it) == [{"zz_that_day": 0.75, "zz_other_days": 0.5}, {"zz_that_day": 0.25, "zz_other_days": 0.125}]
    assert [n["name"] for n in it["numbers"][0]] == ["today", "before"]
    assert it["day"] == DAY
    assert it["item_about"] == [{"counted": STEAM_A, "against": STEAM_B}, {"counted": STEAM_B, "against": STEAM_A}]
    json.dumps(it, allow_nan=False)


def test_a_day_with_one_side_names_only_the_player_the_finding_names():
    # a check about the counted player alone: the other one is in `players` with no role, so no item says him
    for lower, who in ((True, STEAM_A), (False, STEAM_B)):
        it = day_item(day_rule("sitting.rate_vs_own"), of(lower))
        assert it["item_about"] == [{"counted": who, "against": None}] and named(it) == {who}
    # a check about nobody: no player is said, the day is
    it = day_item(day_rule("sitting.step_ratio"), of(True), of(False))
    assert (it["day"], it["item_about"], named(it)) == (DAY, [NOBODY, NOBODY], set())


def test_a_number_that_is_not_stored_stands_under_no_other_column():
    # the check does not show the second number: one column alone
    alone = day_item(day_rule(show=BOTH[:1]), {"subject_is_lo": True, "today": 0.75})
    assert columns(alone) == [{"zz_that_day": 0.75}]
    # it shows it, and there was none to store: the column is there without a value
    assert columns(day_item(day_rule(), of(True, before=None))) == [{"zz_that_day": 0.75, "zz_other_days": None}]
    # the loaded rule set no longer holds the check: the numbers stand, and none says which one it is
    gone = cp.finding_item(_row("r0b0b0b0b", {"items": [of(True)]}, scope="sitting", dk=KEY), {}, None)
    assert [(n["name"], n["column"]) for n in gone["numbers"][0]] == [("today", None), ("before", None)]
    assert (gone["day"], gone["item_about"]) == (DAY, [NOBODY])


def test_every_item_has_its_entry_whatever_the_key_says():
    it = day_item(day_rule(), of(True), of(False), dk="%s|%s|%s" % (PB, PA, DAY))
    assert (it["day"], it["item_about"], len(it["numbers"])) == (None, [NOBODY, NOBODY], 2)


def test_a_deleted_player_is_said_nowhere_he_is_not_named_already():
    # the player's row is gone: the finding names nobody, and no item does
    gone = day_item(day_rule(), of(True), of(False), s2=None, n2=None)
    assert (named(gone), gone["item_about"], gone["day"]) == (set(), [NOBODY, NOBODY], DAY)
    # the account was deleted and its row kept under a new id: that id, as in `players`, and no other
    kept = "deleted_00000000000000aa"
    it = day_item(day_rule(), of(True), s2=kept, n2="[Deleted User]")
    assert it["item_about"] == [{"counted": STEAM_A, "against": kept}] and named(it) == {STEAM_A, kept}


def test_a_finding_of_one_game_or_of_several_days_has_no_day_and_no_item_about():
    rule = _Rule(id="r0a1b2c3d", scope="combat", when=_cmp("b1.hist.meas_volleys", "gt", 1),
                 show=[("v", rm.Entry("measure", "b1.hist.meas_volleys"))])
    one = _item(rule, {"items": [{"v": 4}]}, scope="game")
    (num,) = one["numbers"][0]
    assert (num["measure"], num["column"], num["value"]) == ("b1.hist.meas_volleys", None, 4)
    day = day_item(day_rule(), of(True))
    assert set(day) - set(one) == {"day", "item_about"} and set(one) <= set(day)
    assert set(num) == set(day["numbers"][0][0])
    window = cp.finding_item(_row("r0b0b0b0b", {"items": [{"v": 4}]}, scope="sitting", domain="card",
                                  dk="card win %s|a|b|c|%s" % (PA, DAY)), {}, None)
    assert set(window) == set(one)


def test_a_day_in_2v2_or_ffa_says_which_number_is_which():
    rule = _Rule(id="r0000c0de", scope="mode_sitting", show=BOTH + [(cp.SEAT_KEY, cp.SEAT_KEY)],
                 sitting=(rm.Entry("mode_sitting", "mode.rate_vs_own_days"),
                          {"num": "counter.shots_hit", "den": "counter.shots_fired"}, {}))
    details = {"items": [{"today": 0.75, "before": 8, cp.SEAT_KEY: 2}], "player": P[2], "not_separable": [],
               "at_least": [["before"]]}
    row = {"id": 5, "mode": "ffa", "game_id": uuid.UUID(GAME), "scope": "sitting", "domain": "mode",
           "dedup_key": "mode ffa|%s|%s" % (P[2], DAY), "rule_id": rule.id, "rules_rev": "made-up",
           "details_text": json.dumps(details), "first_found_at": AT, "computed_at": AT, "changed_at": AT,
           "ended_at": AT, "flag_id": None}
    it = cp.mode_item(row, seats(), {}, rule, {})
    assert columns(it) == [{"zz_that_day": 0.75, "zz_other_days": "at least 8"}]
    assert it["day"] == DAY and "item_about" not in it
    assert [p["steam_id"] for p in it["players"] if p["marked"]] == [seats()[2]["steam_id"]]
