"""R-229 and R-020: every sentence of the Cheats page says what the check computes and whose play it is about, a stored
value that stands for no reading is no number, and each sentence keeps its important part inside the length the
released client draws.

No database. Rules, players, values and names are MADE UP; the Steam ids are Sid's own test accounts.
"""
import datetime
import json
import uuid

import pytest

import admin_cheat_page as cp
import review_measures as rm
from test_admin_cheat_page_fix_a import PA, PB, PC, _Rule, _cmp, _item, _m, _marks

SIT_DK = "%s|%s|2026-12-18" % (PA, PB)
HITS = ("side.shots_hit", "side.shots_fired")
BLOCKS = ("side.blocks_successful", "side.blocks_activated")
UPDATES = ("reporter.observed_batches", "row.duration_s")
LEVEL = "tested against all players' games"
HUGE = 10 ** 400
LONG_A, LONG_B = "A" * 32, "B" * 32                     # the longest Steam name
# What the released client draws (plugin/CheatTabUI.cs, AdminDisplay(text, N)): a longer text keeps N - 2 characters.
SENTENCE_1V1, SENTENCE_MODE, TITLE_ROW, TITLE_POPUP, TITLE_OVERVIEW, CHEAT_NAME = 400, 600, 90, 160, 40, 24


def _rule(kind, pair, *show):
    num, den = pair
    args = {"num": num, "den": den, "successes": num, "trials": den, "mode": "mode.ffa"}
    return _Rule(id="r0c0c0c0c", scope="mode_sitting" if kind.startswith("mode.") else "sitting",
                 sitting=(rm.Entry("sitting", kind), args, {}), show=[(c, c) for c in show])


def _rate(*show, pair=HITS):
    return _rule("sitting.rate_vs_own", pair, *(show or ("rate", "own_rate")))


def _binomial(*show, pair=BLOCKS):
    return _rule("sitting.binomial_vs_own", pair, *(show or ("z",)))


def _step():
    return _rule("sitting.step_ratio", UPDATES, "steps")


def _line(rule, names=("PlayerA", "PlayerB"), named=True, **item):
    return cp.sitting_sentence(rule, dict({"subject_is_lo": True}, **item), names, "2026-12-18", named=named)


def _found(rule, *items, **over):
    return _item(rule, {"items": [dict(i) for i in items]}, **dict({"scope": "sitting", "dk": SIT_DK}, **over))


# -- a day's rate against all players' games, then the player's own ---------------------------------

@pytest.mark.parametrize("item, end", [
    ({"rate": 0.5, "own_rate": 0.3}, " and above their own usual."),
    ({"rate": 0.3, "own_rate": 0.5}, "."),               # the level of all players' games alone can raise it
    ({"rate": 0.5, "own_rate": 0.5}, "."),
    ({"rate": 0.5, "own_rate": None}, "; no other counted games to compare."),
    ({"rate": 0.5}, "."),                                # no own rate shown: nothing is said of it
    ({"rate": None, "own_rate": 0.3}, "."),
    ({"rate": 0.5, "own_rate": HUGE}, " (" + cp.TOO_LARGE_WORDS + ")."),
])
def test_words_a_rate_sentence_says_the_level_it_was_tested_against(item, end):
    line = _line(_rate(), **item)
    assert line == "PlayerA: shots that hit out of their shots against PlayerB on 2026-12-18, " + LEVEL + end


def test_words_a_rate_finding_names_no_opponent():
    it = _found(_rate(), {"subject_is_lo": True, "rate": 0.5, "own_rate": 0.3})
    assert _marks(it) == [("p1", True, "marked"), ("p2", False, None)]
    assert "PlayerB" not in it["sentence"] and "named" not in it["sentence"], it["sentence"]


# -- a day against the usual rate: the opponent is named, and why -----------------------------------

@pytest.mark.parametrize("item, word", [
    ({"z": -0.01}, "lower than"), ({"z": 0}, "compared with"), ({"z": 2.5}, "compared with"),
    ({"z": None}, "compared with"), ({}, "compared with"), ({"z": -HUGE}, "compared with"),
])
def test_words_a_day_is_lower_than_usual_only_where_the_item_shows_it(item, word):
    line = _line(_binomial(), **item)
    assert ("on 2026-12-18, %s their usual rate" % word) in line, line
    assert ("lower than" in line) is (word == "lower than"), line


def test_words_the_opponent_is_named_with_the_reason():
    it = _found(_binomial(), {"subject_is_lo": True, "z": -3})
    assert _marks(it) == [("p1", False, "witness"), ("p2", True, "marked")]
    assert it["sentence"] == (
        "PlayerA: right-click blocks that stopped a shot out of their right-click blocks against PlayerB on 2026-12-18, "
        "lower than their usual rate. PlayerB is named as the opponent in those games; PlayerA playing badly or a poor "
        "connection can give the same numbers.")


def test_words_a_step_sentence_says_whose_updates_they_are():
    assert _line(_step(), steps=1) == (
        "PlayerA's game on 2026-12-18: network updates received from PlayerB for the game's length, the average from "
        "one game on against the one before it. This can come from either player's connection, so nobody is named.")


def test_words_a_step_finding_names_nobody_and_says_why_once():
    one = _found(_step(), {"subject_is_lo": True, "steps": 1})
    two = _found(_step(), {"subject_is_lo": True, "steps": 1}, {"subject_is_lo": False, "steps": 2})
    for it, lines in ((one, 1), (two, 2)):
        s = it["sentence"]
        assert it["about_state"] == "unknown" and "PlayerA" not in s and "PlayerB" not in s, s
        assert s.count("network updates received from the other player") == lines, s
        assert s.count("is named") == 1 and s.endswith(
            ". This can come from either player's connection, so nobody is named."), s


def test_words_a_finding_that_names_nobody_gives_no_reason_for_a_name():
    for rule in (_binomial(), _rate()):
        it = _found(rule, {"subject_is_lo": True, "z": -3, "steps": 1}, dk="%s|%s|2026-12-18" % (PA, PC))
        assert it["about_state"] == "unknown" and it["sentence"].startswith("One player"), it["sentence"]
        assert " is named" not in it["sentence"] and "PlayerA" not in it["sentence"], it["sentence"]
        assert "PlayerB" not in it["sentence"], it["sentence"]


def test_words_two_items_say_both_countings_first_and_the_reason_once():
    it = _found(_binomial(), {"subject_is_lo": True, "z": -3}, {"subject_is_lo": False, "z": -2})
    s = it["sentence"]
    assert s.startswith("PlayerA: ") and s.index(". PlayerB: ") < s.index("In each, the opponent is named")
    assert s.count(" is named") == 1 and s.endswith("the cause can also lie with the counted player."), s


# -- what the check looks at, and its label ---------------------------------------------------------

def test_words_the_rule_sentence_says_why_an_opponent_is_named_where_the_check_is_about_one():
    for kind, about, pair in (("sitting.rate_vs_own", "subject", HITS), ("sitting.binomial_vs_own", "opponent", BLOCKS),
                              ("sitting.step_ratio", None, UPDATES)):
        rule = _rule(kind, pair)
        assert cp.rule_about(rule) == about
        assert (" is named, as the one" in cp.rule_sentence(rule)) is (about == "opponent"), cp.rule_sentence(rule)
    s = cp.rule_sentence(_rate())
    assert s.index("a level taken from all players' games") < s.index("their own rate in their other games")


@pytest.mark.parametrize("kind, pair, label", [
    ("sitting.rate_vs_own", HITS, "Shots that hit: day rate against all players' games"),
    ("sitting.binomial_vs_own", BLOCKS, "Right-click blocks that stopped a shot: day result against own usual"),
    ("sitting.step_ratio", UPDATES, "Network updates received from the other player: averages within one day"),
    ("mode.rate_vs_own_days", ("counter.shots_hit", "counter.shots_fired"),
     "Shots that hit: day rate against own other days"),
    ("mode.opponents_shortfall", ("counter.blocks_successful", "counter.blocks_activated"),
     "Right-click blocks that stopped a shot: opponents' day against their own usual"),
])
def test_words_a_label_says_what_is_counted_before_it_is_cut(kind, pair, label):
    got = cp.rule_label(_rule(kind, pair))
    assert got == label
    assert len(got) <= TITLE_ROW
    # the overview's cut keeps what is counted, or as much of it as the line holds
    assert got[:TITLE_OVERVIEW - 2].startswith(label.split(":")[0][:TITLE_OVERVIEW - 2])


def test_words_every_column_a_day_check_can_show_has_its_plain_words():
    outs = {o for e in rm.REGISTRY.values() if e.kind == "sitting" for o in e.outputs}
    assert outs == set(cp.SITTING_OUTPUTS)
    assert all(w and "_" not in w for w, _u in cp.SITTING_OUTPUTS.values())
    assert len({w for w, _u in cp.SITTING_OUTPUTS.values()}) == len(outs)
    units = cp.rule_show_units(_rule("sitting.binomial_vs_own", BLOCKS, "p", "z", "trials"))
    assert units == {"p": ("the player's usual rate, from their other games", "fraction"),
                     "z": ("how far the day stands from the usual, in standard deviations", None),
                     "trials": ("tries counted that day", "count")}


# -- values that stand for no reading ---------------------------------------------------------------

def _value(measure, value):
    rule = _Rule(scope="combat", when=_cmp(measure, "gt", 1), show=[("v", _m(measure))])
    n = _item(rule, {"items": [{"v": value}]}, scope="game")["numbers"][0][0]
    assert list(n) == ["name", "label", "measure", "column", "value", "unit", "unreadable"]
    return n["value"], n["unit"], n["unreadable"]


@pytest.mark.parametrize("measure, stand_in, unit", [
    ("rec.tot_s.gap_minus_rexp_min", -600001, "ms"), ("rec.tot_o.gap_minus_rexp_min", -600001, "ms"),
    ("rec.b5_tot.own_gaps_below_cd", 0, "count"), ("rec.tot_s.atk_msg", 0, "count"),
    ("rec.tot_o.emit", 0, "count"), ("rec.tot_o.gate", 0, "count"), ("rec.tot_o.why_gate_reloading", 0, "count"),
])
def test_words_a_stand_in_is_not_known_and_a_reading_stays_a_number(measure, stand_in, unit):
    # as stored today, and as the measure answers once it gives no value of its own
    assert _value(measure, stand_in) == _value(measure, None) == (cp.NO_READING[measure][1], None, False)
    assert cp.NO_READING[measure][1].startswith("not known")
    # controls: another number of the same measure, a bool, and a number no float can hold
    assert _value(measure, 7) == (7, unit, False)
    assert _value(measure, False) == (False, unit, False)
    assert _value(measure, HUGE) == (None, unit, True)


def test_words_only_the_listed_measures_have_a_stand_in():
    assert _value("rec.tot_s.gate", 0) == (0, "count", False)          # the recorder's own gun is counted: 0 is a count
    assert _value("rec.tot_o.atk_msg", 0) == (0, "count", False)
    assert _value("rec.tot_s.why_gate_reloading", 0) == (0, "count", False)
    assert _value("rec.tot_s.gap_minus_rexp_min", 0) == (0, "ms", False)
    assert _value("rec.tot_s.gate", None) == (None, "count", False)
    assert set(cp.NO_READING) <= set(rm.REGISTRY) and cp._SHOT_ZERO.keys() == {
        tuple(n.split(".")[1:]) for n, (old, _w) in cp.NO_READING.items() if old == 0 and n.startswith("rec.tot_")}


# -- whose hands a card window counted --------------------------------------------------------------

DIGEST = "ab" * 32


def _window(dk, domain="card", scope="card"):
    rule = _Rule(id="r0d0d0d0d", scope=scope, when=_cmp("b4.hand.heldrej"), show=[("h", _m("b4.hand.heldrej"))])
    return _found(rule, {"h": 2}, dk=dk, domain=domain), cp.rule_sentence(rule)


def _card_key(*parts):
    return "card win " + "|".join(parts)


def test_words_a_card_window_says_whose_hands_it_counted_and_marks_nobody():
    for pid, name in ((PA, "PlayerA"), (PB, "PlayerB")):
        it, base = _window(_card_key(pid, "self", "paired", DIGEST, "2026-12-18"))
        assert it["sentence"] == (
            "The card hands offered to %s, over the days up to and including 2026-12-18. %s" % (name, base))
        assert it["about_state"] == "unknown" and [p["marked"] for p in it["players"]] == [None, None]


@pytest.mark.parametrize("key", [
    _card_key(PC, "self", "paired", DIGEST, "2026-12-18"),             # no player of this game
    _card_key(PA.upper(), "self", "paired", DIGEST, "2026-12-18"),
    _card_key(PA, "self", "paired", DIGEST, "20261218"),
    _card_key(PA, "self", "paired", DIGEST, "soon"),
    _card_key(PA, "self", "paired", DIGEST),
    _card_key(PA, "self", "paired", DIGEST, "2026-12-18", "more"),
    _card_key(PA, "", "paired", DIGEST, "2026-12-18"),
    "card %s|%s|%s" % ("key1", PA, PB),
])
def test_words_a_key_of_another_form_names_nobody(key):
    it, base = _window(key)
    assert it["sentence"] == base


def test_words_only_a_card_finding_of_a_card_check_reads_the_card_key():
    key = _card_key(PA, "self", "paired", DIGEST, "2026-12-18")
    for domain, scope in (("seat", "card"), ("card", "combat")):
        it, base = _window(key, domain, scope)
        assert it["sentence"] == base, (domain, scope)


def test_words_the_card_key_read_here_is_the_one_the_card_pass_writes():
    import card_evidence
    key = card_evidence.window_key(PA, "self", "paired", DIGEST, datetime.date(2026, 12, 18))
    assert key.startswith(cp.CARD_WINDOW_PREFIX) and cp.card_window(key) == (PA, "2026-12-18")


# -- 2v2 and FFA: the same form of words ------------------------------------------------------------

MODE_HIT = ("counter.shots_hit", "counter.shots_fired")
MODE_BLOCK = ("counter.blocks_successful", "counter.blocks_activated")


def _mode(kind, pair, item, name="Made-up C", mode="ffa"):
    ids = [str(uuid.UUID(int=9000 + i)) for i in range(4)]
    seats = [{"game_id": "g", "pid": uuid.UUID(p), "steam_id": "100000000000920%d" % i,
              "display_name": name if i == 2 else "Made-up %d" % i, "place": i} for i, p in enumerate(ids)]
    rule = _rule(kind, pair, *item)
    at = datetime.datetime(2026, 3, 9, 20, 0, tzinfo=datetime.timezone.utc)
    row = {"id": 5, "mode": mode, "game_id": uuid.UUID(int=77), "scope": "sitting", "domain": "mode",
           "dedup_key": "mode %s|%s|2026-03-09" % (mode, ids[2]), "rule_id": rule.id, "rules_rev": "made-up",
           "details_text": json.dumps({"player": ids[2], "items": [item], "not_separable": []}),
           "first_found_at": at, "computed_at": at, "changed_at": at, "ended_at": at, "flag_id": None}
    return cp.mode_item(row, seats, {}, rule, {})


@pytest.mark.parametrize("item, word", [
    ({"rate": 0.6, "own_rate": 0.2}, "above"), ({"rate": 0.6}, "compared with"),
    ({"rate": 0.2, "own_rate": 0.6}, "compared with"), ({"rate": HUGE, "own_rate": 0.2}, "compared with")])
def test_words_a_mode_days_rate_is_said_like_a_1v1_one(item, word):
    rule = _rule("mode.rate_vs_own_days", MODE_HIT, *item)
    counted, why = cp._day_words(rule, item, "PlayerC", "", "2026-03-09 in ranked FFA", True)
    assert counted.startswith("PlayerC: shots that hit out of their shots on 2026-03-09 in ranked FFA, %s their own "
                              "rate on their other days of that mode" % word), counted
    assert why == "" and (cp.TOO_LARGE_WORDS in counted) is (item.get("rate") == HUGE)


@pytest.mark.parametrize("item, word", [
    ({"z": -4}, "fewer than"), ({"successes": 10, "expected": 20.5}, "fewer than"),
    ({"successes": 21, "expected": 20.5}, "compared with"), ({"z": 0}, "compared with"), ({}, "compared with")])
def test_words_a_shortfall_is_said_only_where_the_item_shows_it(item, word):
    rule = _rule("mode.opponents_shortfall", MODE_BLOCK, *item)
    counted, why = cp._day_words(rule, item, "PlayerC", "", "2026-03-09 in ranked 2v2", True)
    assert counted == (
        "Opponents of PlayerC: right-click blocks that stopped a shot out of their right-click blocks on 2026-03-09 in "
        "ranked 2v2, %s what their own rates in games without PlayerC lead to." % word)
    assert why == ("PlayerC is named as the opponent in those games; the others playing badly or poor connections can "
                   "give the same numbers.")


def test_words_a_mode_entry_carries_the_sentence_of_its_item():
    it = _mode("mode.opponents_shortfall", MODE_BLOCK, {"successes": 10, "expected": 20.5}, name=LONG_A)
    assert it["about_state"] == "named" and it["sentence"].startswith("Opponents of %s: " % LONG_A), it["sentence"]
    assert ", fewer than what " in it["sentence"] and len(it["sentence"]) <= SENTENCE_MODE


# -- the released client's limits -------------------------------------------------------------------

@pytest.mark.parametrize("rule, item", [
    (_binomial(), {"z": 0}), (_step(), {"steps": 1}), (_rate(pair=BLOCKS), {"rate": 0.5, "own_rate": None})])
def test_words_one_item_is_drawn_whole_with_the_longest_names(rule, item):
    assert len(_line(rule, (LONG_A, LONG_B), **item)) <= SENTENCE_1V1


@pytest.mark.parametrize("rule, item", [
    (_binomial(), {"z": 0}), (_step(), {"steps": 1}), (_rate(), {"rate": 0.5, "own_rate": None})])
def test_words_two_items_keep_both_countings_inside_the_clients_cut(rule, item):
    parts = [cp.sitting_parts(rule, dict({"subject_is_lo": lo}, **item), names, "2026-12-18")
             for lo, names in ((True, (LONG_A, LONG_B)), (False, (LONG_B, LONG_A)))]
    both = " ".join(counted for counted, _why in parts)
    assert cp._day_sentence(parts).startswith(both) and len(both) <= SENTENCE_1V1 - 2


def test_words_two_block_rates_keep_the_second_player_and_day_inside_the_cut():
    rule = _rate(pair=BLOCKS)
    # both players are marked, so each line names the other too
    parts = [cp.sitting_parts(rule, {"subject_is_lo": True, "rate": 0.5, "own_rate": None}, names, "2026-12-18")
             for names in ((LONG_A, LONG_B), (LONG_B, LONG_A))]
    drawn = cp._day_sentence(parts)[:SENTENCE_1V1 - 2]
    assert LONG_B + ": " in drawn and drawn.count("on 2026-12-18") == 2


def test_words_the_texts_of_a_check_fit_what_the_client_draws():
    for kind, pair in (("sitting.rate_vs_own", BLOCKS), ("sitting.binomial_vs_own", BLOCKS),
                       ("sitting.step_ratio", UPDATES), ("mode.rate_vs_own_days", MODE_BLOCK),
                       ("mode.opponents_shortfall", MODE_BLOCK)):
        rule = _rule(kind, pair)
        assert len(cp.rule_sentence(rule)) <= SENTENCE_1V1 and len(cp.rule_label(rule)) <= TITLE_POPUP, kind
    assert all(len(v) <= SENTENCE_MODE for v in cp.GENERAL_NOTES.values())


def test_words_the_vpn_row_says_what_is_looked_up():
    (key, name, words), = [c for c in cp.CHEATS if c[0] == "vpn_shared"]
    assert name == "VPN or hosting address" and len(name) <= CHEAT_NAME
    assert "sent from an address" in words and "shared line" not in words


def test_words_an_unreadable_text_column_is_no_number():
    rule = _binomial("basis")
    line = _line(rule, basis=3)
    assert "a stored value of this item could not be read" in line and "number of" not in line
