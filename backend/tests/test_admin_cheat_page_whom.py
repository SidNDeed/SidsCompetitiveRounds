"""Whom the Cheats page names for a finding of one game: the word each item
carries (`subject_is_lo`), in every lane; without it, what was proved before.

No database. Rules, values and names are MADE UP; the Steam ids are Sid's own
test accounts."""
import pytest

import admin_cheat_page as cp
import card_evidence
import card_measures  # noqa: F401  (registers its measures)
import combat_measures  # noqa: F401
import identity_clock_measures  # noqa: F401
import seat_evidence
from test_admin_cheat_page_fix_a import (DK, PA, PB, PC, STEAM_A, STEAM_B, UNKNOWN, X, Y, _cmp, _item, _m, _marks,
                                         _plug_rule, _row, _Rule, _sitting)

BOTH = {501: [PA, PB]}           # the checked order of the game's two records, by the finding's id
A_NAMED = [("p1", True, "marked"), ("p2", False, None)]
B_NAMED = [("p1", False, None), ("p2", True, "marked")]
TWO_NAMED = [("p1", True, "marked"), ("p2", True, "marked")]
KEPT = seat_evidence.KEPT_NOTE

# lane: (the rule's scope, the row's domain, the key's form, a measure about the row's own player, one about the
# other player that the row's record holds (None: the lane has none), one that is open)
LANES = {
    "seat": ("game", "seat", "%s|%s|%s", "seat.decided_hits", "seat.published_hits", "seat.observed_hits"),
    "card": ("card", "card", "card %s|%s|%s", "b4.rec.unreg", None, "b4.hand.dealer_same"),
    "identity_clock": ("identity", "seat", "identity %s|%s|%s", "ic.seat.gdig_not_ok", "ic.seat.rpc_total",
                       "ic.seat.gclk_rate_ppm"),
    "combat": ("combat", "combat", "combat %s|%s|%s", "rec.tot_s.gate", "rec.tot_o.emit", "b5.pair.d_open"),
}


def _check(lane, side="row"):
    scope, _dom, _key, row, other, both = LANES[lane]
    measure = {"row": row, "other": other, "open": both}[side]
    rule = _Rule(scope=scope, when=_cmp(measure), show=[("v", _m(measure))])
    rule.subject = "combat.record" if lane == "combat" else "seat"
    return rule


def _key(lane, lo=PA, hi=PB):
    return LANES[lane][2] % ("key1", lo, hi)


def _found(lane, words, side="row", orders=None, details=None, **over):
    det = {"items": [{"v": i} for i in range(len(words) or 1)], "subject_is_lo": words}
    det.update(details or {})
    return _item(_check(lane, side), det, orders=orders, **dict({"domain": LANES[lane][1], "dk": _key(lane)}, **over))


def _index_check(key="seat", measure="ic.seat.gdig_not_ok"):
    """An identity check that shows the place of the record under `key`."""
    return _Rule(scope="identity", when=_cmp(measure), show=[(key, _m("ic.seat.index")), ("n", _m(measure))])


# -- the word decides, in every lane -----------------------------------------------------------------

@pytest.mark.parametrize("lane", sorted(LANES))
@pytest.mark.parametrize("words, marks", [
    ([True], A_NAMED), ([False], B_NAMED), ([None], UNKNOWN), ([True, False], TWO_NAMED), ([None, False], B_NAMED),
    ([None, None], UNKNOWN),
])
def test_a_finding_names_the_players_its_items_say(lane, words, marks):
    it = _found(lane, words)
    assert it["lane"] == lane and _marks(it) == marks
    assert it["about_state"] == ("unknown" if marks == UNKNOWN else "named") and it["recorded_by"] == []


@pytest.mark.parametrize("lane", ["combat", "identity_clock", "seat"])
@pytest.mark.parametrize("word, marks", [(True, A_NAMED), (False, B_NAMED)])
def test_a_check_about_the_other_player_names_whom_the_word_says(lane, word, marks):
    # the word is of the player described, already turned by the evaluator: the page never turns it again
    it = _found(lane, [word], side="other")
    assert _marks(it) == marks and it["notes"] == [cp.FROM_OPPONENT_NOTE]
    assert _found(lane, [word])["notes"] == []                       # control: the player's own record


def test_the_word_is_the_lower_id_whatever_the_places_of_the_game():
    for lane in LANES:
        assert _marks(_found(lane, [True], player1_id=PB, player2_id=PA)) == B_NAMED, lane


@pytest.mark.parametrize("lane", sorted(LANES))
@pytest.mark.parametrize("over", [
    {"details": {"subject_is_lo": [True, True]}}, {"details": {"subject_is_lo": [1]}},
    {"details": {"subject_is_lo": "true"}}, {"details": {"subject_is_lo": None}}, {"keyed": (PB, PA)},
    {"keyed": (PA, PC)}, {"domain": "mode"}, {"match_id": None},
])
def test_a_finding_that_does_not_prove_whom_it_is_about_names_nobody(lane, over):
    assert _marks(_found(lane, [True])) == A_NAMED                   # control
    over = dict(over)
    if "keyed" in over:
        over["dk"] = _key(lane, *over.pop("keyed"))
    it = _found(lane, [True], **over)
    assert it["about_state"] == "unknown" and [p["marked"] for p in it["players"]] in ([None, None], [])


@pytest.mark.parametrize("lane", sorted(LANES))
@pytest.mark.parametrize("words, marks", [([True], A_NAMED), ([False], B_NAMED), ([None], UNKNOWN)])
def test_a_cut_finding_names_the_players_of_the_items_that_are_there_and_says_it_was_cut(lane, words, marks):
    it = _found(lane, words, details={"truncated": True})
    assert _marks(it) == marks and it["truncated"] is True
    assert it["notes"] == ([cp.EITHER_NOTE] if words == [None] else []) + [seat_evidence.CUT_WORDS]
    # a cut finding stored before the word was says no more than it did
    old = _item(_check(lane), {"items": [{"v": 0}], "truncated": True}, domain=LANES[lane][1], dk=_key(lane))
    assert _marks(old) == UNKNOWN and old["notes"] == []


@pytest.mark.parametrize("lane", sorted(LANES))
def test_a_key_that_does_not_fit_is_the_reason_given(lane):
    for keyed in ((PB, PA), (PA, PC)):                               # the higher id first; a player not of this game
        it = _found(lane, [True], dk=_key(lane, *keyed))
        assert _marks(it) == UNKNOWN and it["notes"] == [cp.NO_KEY_NOTE], keyed


# a measure of each lane that says how the record was made, or what the server refused of the game's report
MADE = {"seat": "seat.record_conflict", "card": "b4.rec.conflict", "identity_clock": "ic.seat.record_conflict",
        "combat": "rec.caps"}


@pytest.mark.parametrize("lane", sorted(LANES))
def test_a_check_of_how_the_record_was_made_says_it_is_of_neither_player(lane):
    def notes(*names):
        rule = _Rule(scope=LANES[lane][0], when=("all", [_cmp(n) for n in names]), show=[("v", _m(names[0]))])
        rule.subject = "combat.record" if lane == "combat" else "seat"
        return _item(rule, {"items": [{"v": 1}], "subject_is_lo": [None]}, domain=LANES[lane][1], dk=_key(lane))["notes"]
    assert notes(MADE[lane]) == [cp.NOTHING_NOTE]
    assert notes(MADE[lane], LANES[lane][5]) == [cp.EITHER_NOTE]     # control: a part of it can come from either


def test_a_check_of_the_games_report_says_it_is_of_neither_player():
    rule = _Rule(scope="game", when=_cmp("match.refused_figures"), show=[("v", _m("match.refused_figures"))])
    rule.subject = "game"
    it = _item(rule, {"items": [{"v": 1}], "subject_is_lo": [None]}, domain="seat", dk=_key("seat"))
    assert it["notes"] == [cp.NOTHING_NOTE]


@pytest.mark.parametrize("relayed, words, note", [
    ([True], [True], True), ([False], [True], False), ([True, False], [None, True], False),
    ([True, False], [True, None], True), ([True], [True, True], False), (None, [True], False),
])
def test_a_row_that_says_it_is_of_the_other_record_says_so_on_the_page(relayed, words, note):
    """Rows of either record: the word is the item's own. An item that names nobody takes none."""
    rule = _Rule(scope="combat", when=_cmp("b2.cycle.units"), show=[("v", _m("b2.cycle.units"))])
    rule.subject = "combat.cycle"
    it = _item(rule, {"items": [{"v": 1} for _w in words], "subject_is_lo": words, "relayed": relayed},
               domain="combat", dk=_key("combat"))
    assert (cp.FROM_OPPONENT_NOTE in it["notes"]) is note


def test_the_card_key_read_here_is_the_one_the_card_pass_writes():
    assert cp.game_key_of("card", card_evidence.game_key("key1", PA, PB)) == ("key1", PA, PB)
    assert cp.game_key_of("card", "key1|%s|%s" % (PA, PB)) is None


# -- a finding stored before the word was ------------------------------------------------------------

@pytest.mark.parametrize("lane", ["card", "combat", "seat"])
def test_an_older_finding_without_a_proved_place_names_nobody(lane):
    it = _item(_check(lane), {"items": [{"v": 1}]}, orders=BOTH, domain=LANES[lane][1], dk=_key(lane))
    assert _marks(it) == UNKNOWN and it["about_state"] == "unknown" and it["notes"] == []


@pytest.mark.parametrize("key, marks", [
    ("seat", B_NAMED), ("witness", [("p1", True, "marked"), ("p2", False, "witness")]),
])
def test_an_older_identity_finding_is_read_by_its_place_as_before(key, marks):
    it = _item(_index_check(key), {"items": [{key: 1, "n": 3}]}, orders=BOTH, dk=DK)
    assert _marks(it) == marks and [p["steam_id"] for p in it["recorded_by"]] == [STEAM_B] and it["notes"] == []


# -- the word and the place --------------------------------------------------------------------------

def test_a_word_and_a_place_that_agree_name_the_player_and_the_record():
    it = _item(_index_check(), {"items": [{"seat": 1, "n": 3}], "subject_is_lo": [False]}, orders=BOTH, dk=DK)
    assert _marks(it) == B_NAMED and [p["steam_id"] for p in it["recorded_by"]] == [STEAM_B] and it["notes"] == []
    seen = _item(_index_check("witness", "ic.seat.rpc_total"),
                 {"items": [{"witness": 1, "n": 3}], "subject_is_lo": [True]}, orders=BOTH, dk=DK)
    assert _marks(seen) == [("p1", True, "marked"), ("p2", False, "witness")]
    assert [p["steam_id"] for p in seen["recorded_by"]] == [STEAM_B] and seen["notes"] == [cp.FROM_OPPONENT_NOTE]


@pytest.mark.parametrize("items, words", [
    ([{"seat": 0}], [False]), ([{"witness": 0}], [True]),
    ([{"seat": 0}, {"seat": 1}], [False, True]),                     # the same two players, each at the other's item
    ([{"seat": 0}, {"seat": 1}], [None, True]),
])
def test_where_the_word_and_the_place_disagree_nobody_is_named(items, words):
    it = _item(_index_check("witness" if "witness" in items[0] else "seat"),
               {"items": items, "subject_is_lo": words}, orders=BOTH, dk=DK)
    assert _marks(it) == UNKNOWN and it["about_state"] == "unknown" and it["recorded_by"] == []
    assert it["notes"] == [cp.NO_MATCH_NOTE]


@pytest.mark.parametrize("words", [None, [], [True, True], [1], "true"])
def test_a_list_of_words_that_cannot_be_read_never_falls_back_to_the_place(words):
    it = _item(_index_check(), {"items": [{"seat": 0, "n": 3}], "subject_is_lo": words}, orders=BOTH, dk=DK)
    assert _marks(it) == UNKNOWN and it["recorded_by"] == []


def test_without_a_checked_place_the_word_alone_decides():
    det = {"items": [{"seat": 0, "n": 3}], "subject_is_lo": [False]}
    for orders in (None, {}, {501: []}):
        it = _item(_index_check(), det, orders=orders, dk=DK)
        assert _marks(it) == B_NAMED and [p["steam_id"] for p in it["recorded_by"]] == [STEAM_B], orders


# -- an item kept from an earlier judging -------------------------------------------------------------

@pytest.mark.parametrize("items, words, marks", [
    ([{"seat": 0}], [False], B_NAMED),                               # the kept item's place is the other player's
    ([{"seat": 0}, {"seat": 0}], [True, False], TWO_NAMED),          # the kept one last
    ([{"seat": 0}, {"seat": 0}], [False, True], TWO_NAMED),          # the kept one first
])
def test_a_kept_item_goes_by_its_word_and_its_note_is_shown(items, words, marks):
    det = {"items": items, "subject_is_lo": words, "notes": ["a made-up line", KEPT]}
    it = _item(_index_check(), det, orders=BOTH, dk=DK)
    assert _marks(it) == marks and it["notes"] == ["a made-up line", KEPT]
    # control: the same finding without the line is one whose word and place disagree
    assert _marks(_item(_index_check(), dict(det, notes=[]), orders=BOTH, dk=DK)) == UNKNOWN


def test_the_record_of_a_kept_item_is_worked_out_from_the_word():
    det = {"items": [{"witness": 1}], "subject_is_lo": [False], "notes": [KEPT]}
    it = _item(_index_check("witness", "ic.seat.rpc_total"), det, orders=BOTH, dk=DK)
    assert _marks(it) == [("p1", False, "witness"), ("p2", True, "marked")]
    assert [p["steam_id"] for p in it["recorded_by"]] == [STEAM_A]


@pytest.mark.parametrize("lane", sorted(LANES))
def test_the_kept_line_is_shown_in_every_lane_also_of_a_cut_finding(lane):
    assert _found(lane, [True], details={"notes": [KEPT]})["notes"] == [KEPT]
    cut = _found(lane, [True], details={"notes": [KEPT], "truncated": True})
    assert cut["notes"] == [KEPT, seat_evidence.CUT_WORDS] and cut["truncated"] is True and _marks(cut) == A_NAMED


# -- the words for nobody ------------------------------------------------------------------------------

@pytest.mark.parametrize("lane", sorted(LANES))
def test_a_finding_that_says_nobody_says_why(lane):
    assert _found(lane, [None], side="open")["notes"] == [cp.EITHER_NOTE]
    assert _found(lane, [True, None])["notes"] == [cp.SOME_EITHER_NOTE]


def test_an_item_about_nobody_makes_nobody_a_witness():
    it = _item(_index_check(), {"items": [{"seat": 0}, {"seat": 1}], "subject_is_lo": [True, None]}, orders=BOTH, dk=DK)
    assert _marks(it) == A_NAMED and [p["steam_id"] for p in it["recorded_by"]] == [STEAM_A, STEAM_B]


def test_the_lines_the_page_adds_are_short_plain_and_name_nobody():
    for line in (cp.FROM_OPPONENT_NOTE, cp.EITHER_NOTE, cp.SOME_EITHER_NOTE, cp.NO_MATCH_NOTE, cp.NO_KEY_NOTE,
                 cp.NOTHING_NOTE, seat_evidence.CUT_WORDS):
        assert len(line) <= 100 and line.endswith(".") and not any(c.isdigit() or c in "_{}|<>%" for c in line), line


def test_the_answers_form_is_the_same_with_and_without_the_word():
    old = _item(_check("seat"), {"items": [{"v": 0}]}, domain="seat", dk=_key("seat"))
    new = _found("seat", [True])
    assert set(old) == set(new) and old["numbers"] == new["numbers"]
    assert [set(p) for p in old["players"]] == [set(p) for p in new["players"]]


# -- plugin names stand beside the record that holds them ----------------------------------------------

@pytest.mark.parametrize("words, orders, by", [
    ([True, False], BOTH, [(STEAM_A, [X]), (STEAM_B, [Y])]),         # word and place
    ([True, False], None, [(STEAM_A, [X]), (STEAM_B, [Y])]),         # the word alone
    ([None, None], BOTH, [(STEAM_A, [X]), (STEAM_B, [Y])]),          # nobody named: the place still says whose
    ([None, None], None, []), ([False, True], BOTH, []),
])
def test_plugin_names_are_given_to_the_player_whose_record_lists_them(words, orders, by):
    det = {"items": [{"seat": 0, "plugins": [X]}, {"seat": 1, "plugins": [Y]}], "subject_is_lo": words}
    got = _item(_plug_rule(), det, orders=orders, dk=DK)["plugin"]
    assert [(b["steam_id"], b["names"]) for b in got["by_player"]] == by and got["names"] == [X, Y]


# -- the counts ---------------------------------------------------------------------------------------------

def _counted(row, rule, orders=None):
    """{steam id: (findings, games naming the player, games naming nobody)} of the ranking."""
    got, _total = cp.players_rows([dict(row, in_base=True)], {rule.id: rule}, orders or {}, {}, 10)
    return {p["steam_id"]: (p["findings"], p["games_named"], p["games_unnamed"]) for p in got}


@pytest.mark.parametrize("lane", sorted(LANES))
@pytest.mark.parametrize("words, want", [
    ([True], {STEAM_A: (1, 1, 0)}), ([False], {STEAM_B: (1, 1, 0)}),
    ([None], {STEAM_A: (1, 0, 1), STEAM_B: (1, 0, 1)}), ([True, False], {STEAM_A: (1, 1, 0), STEAM_B: (1, 1, 0)}),
])
def test_the_ranking_and_a_players_page_count_a_finding_for_those_it_names(lane, words, want):
    rule = _check(lane)
    row = _row(rule.id, {"items": [{"v": 0} for _w in words], "subject_is_lo": words}, domain=LANES[lane][1],
               dk=_key(lane))
    assert _counted(row, rule) == want
    facts = [cp.finding_facts(row, {rule.id: rule}, orders={})]
    for steam in (STEAM_A, STEAM_B):
        split = cp.games_split(steam, facts)
        assert (split["games_named"], split["games_unnamed"]) == want.get(steam, (0, 0, 0))[1:], steam


def test_a_check_whose_measures_say_whom_can_name_a_player():
    for lane in LANES:
        assert cp.rule_names_players(_check(lane)) is True, lane
        assert cp.rule_names_players(_check(lane, "open")) is False, lane
        assert LANES[lane][4] is None or cp.rule_names_players(_check(lane, "other")) is True, lane
    # controls: a check that shows the place can name a player by it, and no check names none
    assert cp.rule_names_players(_index_check(measure="ic.seat.gclk_rate_ppm")) is True
    assert cp.rule_names_players(None) is False


# -- a day's finding keeps its own meaning --------------------------------------------------------------

@pytest.mark.parametrize("kind", sorted(k for k in cp.SITTING_KINDS if k.startswith("sitting.")))
def test_a_days_word_is_the_counted_player_and_is_turned_by_the_kind(kind):
    turned = {"subject": A_NAMED, "opponent": [("p1", False, "witness"), ("p2", True, "marked")], None: UNKNOWN}
    rule = _sitting(kind)
    row = _row(rule.id, {"items": [{"subject_is_lo": True}]}, scope="sitting", dk="%s|%s|2026-12-18" % (PA, PB))
    it = cp.finding_item(row, {rule.id: rule}, None, orders={})
    about = cp.SITTING_KINDS[kind]["about"]
    assert _marks(it) == turned[about] and it["notes"] == []
    assert set(_counted(row, rule)) == {"subject": {STEAM_A}, "opponent": {STEAM_B}, None: {STEAM_A, STEAM_B}}[about]


def test_a_cut_day_names_the_players_of_the_items_that_are_there_and_says_it_was_cut():
    for kind, about in (("sitting.rate_vs_own", A_NAMED), ("sitting.step_ratio", UNKNOWN)):
        it = _item(_sitting(kind), {"items": [{"subject_is_lo": True}], "truncated": True}, scope="sitting",
                   dk="%s|%s|2026-12-18" % (PA, PB))
        assert _marks(it) == about and it["notes"] == [seat_evidence.CUT_WORDS], kind
    # a cut card window says nothing of a player, so nothing of whom the lost items were about
    window = _item(_check("card", "open"), {"items": [{"v": 1}], "truncated": True}, scope="sitting", domain="card",
                   dk="card win %s|made|up|p|2026-12-18" % PA)
    assert _marks(window) == UNKNOWN and window["notes"] == []


def test_the_page_names_whom_the_flag_names_for_a_whole_and_a_cut_finding_and_for_a_day():
    """Both readers of one stored finding: the flag's payload and the page."""
    class Rules:
        rev = "made-up"

        def render_line(self, _rule, items):
            return "made-up line %d" % len(items)

    pair, side = (STEAM_A, STEAM_B), {STEAM_A: "p1", STEAM_B: "p2"}
    cases = [(_check(lane), {"items": [{"v": 0} for _w in words], "subject_is_lo": words},
              {"domain": LANES[lane][1], "dk": _key(lane)})
             for lane in LANES for words in ([True], [False, None], [None], [False, True])]
    day = {"scope": "sitting", "dk": "%s|%s|2026-12-18" % (PA, PB)}
    cases += [(_sitting(kind), {"items": [{"subject_is_lo": word}]}, day) for word in (True, False)
              for kind in ("sitting.rate_vs_own", "sitting.binomial_vs_own", "sitting.step_ratio")]
    for rule, details, over in cases:
        for det in (details, dict(details, truncated=True)):
            flag = seat_evidence.review_flag_payload(Rules(), rule, 1, det, pair)
            it = _item(rule, det, **over)
            assert {side[s] for s in flag["about_steam_ids"] if s} == {p["side"] for p in it["players"] if p["marked"]}
            assert (seat_evidence.CUT_WORDS in flag["line"]) is (seat_evidence.CUT_WORDS in it["notes"]) is (
                "truncated" in det)
