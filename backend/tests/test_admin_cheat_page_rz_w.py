"""Round rz, lane W: a value is what the finding stored. No measure says what its
collector does and no measure is credited to a record: an answer carries two
general sentences once. An index is a measure, never a label; a label a check
shows is a value, whatever its name.

No database. Rules, values and names are MADE UP; steam ids are synthetic."""
import re

import admin_cheat_page as cp
import review_measures as rm
from test_admin_cheat_page import _cmp, _Rule, _sitting
from test_admin_cheat_page_fix_a import PA, PB, STEAM_A, _item

SIT_DK = "%s|%s|2026-12-18" % (PA, PB)
PLUG = "ic.seat.plug_names"
A = {"steam_id": STEAM_A, "name": "PlayerA", "side": "p1"}
DIRECTION = re.compile(r"\b(more|less|below|above|points at|as often|including)\b")


def _m(name):
    return rm.Entry("measure", name)


def _shown(measure, value, scope="combat"):
    rule = _Rule(scope=scope, when=_cmp(measure, "gt", 1), show=[("v", _m(measure))])
    return _item(rule, {"items": [{"v": value}]}, scope="game")["numbers"][0][0]


def _identity(*measures, show):
    return _Rule(id="r0a1b2c3d", scope="identity", when=("all", [_cmp(n, "gt", 1) for n in measures]), show=show)


def _plugin_rule():
    op = rm.Entry("operator", "op.ic_any_outside", args=(("a", "expr"), ("set", "list")))
    return _Rule(id="r0a1b2c3d", scope="identity", when=("op", op, [("m", _m(PLUG)), ("v", [])]),
                 show=[("seat", _m("ic.seat.index")), ("plugins", _m(PLUG))])


def _keys(v):
    if isinstance(v, dict):
        return set(v).union(*(_keys(x) for x in v.values()))
    if isinstance(v, list):
        return set().union(*(_keys(x) for x in v))
    return set()


def test_rz_a_value_goes_out_as_stored():
    assert _shown("ic.seat.chk_runs", 32, scope="identity") == {
        "name": "v", "label": cp.measure_info("ic.seat.chk_runs")[0], "measure": "ic.seat.chk_runs", "value": 32,
        "unit": "count", "unreadable": False}
    # null and an unreadable number: no value, told apart by `unreadable` alone
    for raw, want in ((None, (None, False)), (10 ** 400, (None, True))):
        n = _shown("b2.cycle.units", raw)
        assert (n["value"], n["unreadable"]) == want
    # what a collector writes when it read nothing is a stored value like any other; so are a boolean and a string
    for v in (True, False, "release", ["a", "b"], [], 0, -600001, 0.30000000000000004):
        n = _shown("rec.tot_s.gap_minus_rexp_min", v)
        assert n["value"] == v and type(n["value"]) is type(v) and n["unreadable"] is False, v


def test_rz_no_finding_plugin_or_rule_document_carries_a_note_or_an_attribution():
    rule = _plugin_rule()
    it = _item(rule, {"items": [{"seat": 0, "plugins": ["com.example.a"]}]}, orders={501: [PA, PB]})
    got = _keys([it, cp.rule_doc(rule), cp.player_plugins(STEAM_A, [it])])
    assert {"unreadable", "plugin", "by_player", "measures"} <= got             # the walk reaches every part
    assert not got & {"note", "measure_records", "record_words", "subset", "state", "cap"}
    # what stays: whose record the finding was made from, by its index
    assert it["recorded_by"] == [A]
    gone = [n for n in vars(cp) if n in ("MEASURE_NOTE", "MEASURE_SOURCE", "measure_note", "list_note", "every_note",
                                         "names_note", "measure_records", "_counted", "_listed", "_also")]
    assert gone == []


def test_rz_the_two_general_sentences():
    assert cp.GENERAL_NOTES == {
        "reading_note": ("Values are shown as the games recorded them. A long list or count can be cut at a limit, and "
                         "0, an empty list or a negative number can mean that nothing was measured."),
        "record_note": ("'Recorded by' names the player whose game sent the record this finding was made from. Some "
                        "values can also come from the other player's record or from the server.")}


# -- labels ----------------------------------------------------------------------------------------------

def test_rz_a_label_a_check_shows_is_a_value_whatever_its_name():
    # R15: the two keys an item's writer adds are kept apart from a rule's own labels of those names
    rule = _Rule(scope="game", when=_cmp("seat.decided_hits", "gt", 1),
                 show=[("notes", _m("seat.decided_hits")), ("subject_is_lo", _m("seat.compat"))])
    it = _item(rule, {"items": [{"notes": 3, "subject_is_lo": True}]}, scope="game")
    assert [(n["name"], n["measure"], n["value"]) for n in it["numbers"][0]] == [
        ("notes", "seat.decided_hits", 3), ("subject_is_lo", "seat.compat", True)]
    names = _Rule(scope="game", when=_cmp(PLUG, "gt", 1), show=[("notes", _m(PLUG))])
    li = _item(names, {"items": [{"notes": ["com.example.a"]}], "notes": ["the check's own"]}, scope="game")
    assert li["numbers"][0][0]["value"] == ["com.example.a"] and li["notes"] == ["the check's own"]
    # control: the writer's own keys are no values
    sit = _item(_sitting("sitting.rate_vs_own"), {"items": [{"subject_is_lo": True, "r": 0.5}], "notes": ["n"]},
                scope="sitting", dk=SIT_DK)
    assert [n["name"] for n in sit["numbers"][0]] == ["r"] and sit["notes"] == ["n"]


def test_rz_a_measure_shown_under_an_index_label_is_a_measure():
    # ry 23: the record index stands under `witness`, the plugin names under `seat`
    rule = _identity("ic.seat.gclk_rate_ppm", show=[("witness", _m("ic.seat.index")), ("seat", _m(PLUG))])
    it = _item(rule, {"items": [{"witness": 0, "seat": ["com.example.a"]}]}, orders={501: [PA, PB]})
    assert [(n["name"], n["measure"], n["value"]) for n in it["numbers"][0]] == [("seat", PLUG, ["com.example.a"])]
    assert it["about_state"] == "named" and it["recorded_by"] == [A]
    # R16: the shown index is listed in the rule document, in words
    docs = {m["name"]: m["words"] for m in cp.rule_doc(rule)["measures"]}
    assert list(docs) == ["ic.seat.gclk_rate_ppm", "ic.seat.index", PLUG]
    assert docs["ic.seat.index"] == "which of the two records this is"
    # control: two shown indexes in one item name nobody, and neither is a number
    both = _identity("ic.seat.gclk_rate_ppm", show=[("witness", _m("ic.seat.index")), ("seat", _m("ic.seat.index"))])
    two = _item(both, {"items": [{"witness": 0, "seat": 1}]}, orders={501: [PA, PB]})
    assert two["numbers"] == [[]] and two["about_state"] == "unknown"


# -- sitting values and sentences ------------------------------------------------------------------------

def test_rz_a_sittings_basis_is_a_legal_string():
    rule = _sitting("sitting.binomial_vs_own", successes="side.blocks_successful", trials="side.blocks_activated")
    rule.show = list(rule.show) + [("basis", "basis")]
    it = _item(rule, {"items": [{"subject_is_lo": True, "s": 3, "t": 40, "p": 0.4, "basis": "all"}]},
               scope="sitting", dk=SIT_DK)
    b = next(n for n in it["numbers"][0] if n["name"] == "basis")
    assert (b["value"], b["unreadable"], it["unreadable_items"]) == ("all", False, [])
    assert cp.TOO_LARGE_WORDS not in it["sentence"]
    # controls: text where a number belongs, and a number where the text belongs
    assert cp.sitting_value("p", "0.4") == (None, True) and cp.sitting_value("basis", 3) == (None, True)


def test_rz_a_rate_sentence_says_when_there_was_no_own_rate():
    # R19: a first sitting fires on few other games, with no own rate
    rule = _sitting("sitting.rate_vs_own", num="side.shots_hit", den="side.shots_fired")

    def line(**item):
        return cp.sitting_sentence(rule, dict({"subject_is_lo": True}, **item), ("PlayerA", "PlayerB"), "2026-12-01")
    head = "PlayerA: shots that hit out of their shots against PlayerB on 2026-12-01"
    for item in ({"r": 0.5, "o": None}, {"r": 0.5}):
        assert line(**item) == head + "; no rate of their own from other games was available to compare with.", item
    for own in (0.3, 0):
        assert line(r=0.5, o=own) == head + ", compared with their own rate in their other games."
    # a check that does not show the own rate stores nothing that says whether there was one
    rule.show = [("r", "rate")]
    assert line(r=0.5) == head + "."


def test_rz_a_step_sentence_speaks_of_the_checks_own_windows():
    # R20
    rule = _sitting("sitting.step_ratio", num="reporter.observed_batches", den="row.duration_s")
    assert cp.sitting_sentence(rule, {"subject_is_lo": True}, ("PlayerA", "PlayerB"), "2026-12-01") == (
        "PlayerA's record of PlayerB on 2026-12-01: in network updates received from the other player per the game's "
        "length, the check compared the games before and the games after each game, over the check's own windows, and "
        "at least one game was outside the check's range.")
    assert "over the check's own windows" in cp.rule_sentence(rule)


def test_rz_no_sentence_says_a_direction():
    for kind, args in (("sitting.binomial_vs_own", {"successes": "side.blocks_successful",
                                                    "trials": "side.blocks_activated"}),
                       ("sitting.rate_vs_own", {"num": "side.shots_hit", "den": "side.shots_fired"}),
                       ("sitting.step_ratio", {"num": "reporter.observed_batches", "den": "row.duration_s"})):
        rule = _sitting(kind, **args)
        rule.show = list(rule.show) + [("z", "z")]
        it = _item(rule, {"items": [{"subject_is_lo": True, "s": 1, "t": 99, "p": 0.9, "z": -8}]}, scope="sitting",
                   dk=SIT_DK)
        assert it["sentence"].startswith("PlayerA") and not DIRECTION.search(it["sentence"]), it["sentence"]
        assert not DIRECTION.search(cp.rule_sentence(rule)), cp.rule_sentence(rule)         # R29


def test_rz_the_words_claim_no_more_than_was_recorded():
    assert cp.CHEAT_PAGE_MODES[0]["words"] == "Judged: ranked 1v1 games."                   # R3
    # R13: a collector's extreme is said of what it recorded
    assert cp.measure_info("b2.ivl.vmax")[0] == "volleys inside one stated time between shots, as counted"
    for name, words, _unit in cp.MEASURES:
        if re.search(r"\b(longest|shortest|largest|lowest)\b", words):
            assert "recorded" in words, (name, words)
        assert not re.search(r"\b(maximum|highest|the most volleys)\b", words), (name, words)


def test_rz_a_plugin_sentence_says_only_what_the_client_listed():
    # R21: the mod's own patch owner can be among the names
    it = _item(_plugin_rule(), {"items": [{"seat": 0, "plugins": ["scr.ic.postboot", "com.example.a"]}]},
               orders={501: [PA, PB]})
    assert it["sentence"] == (
        "PlayerA's client listed names this check does not expect: scr.ic.postboot, com.example.a.")
    (row,) = cp.player_plugins(STEAM_A, [it])
    assert row["sentence"] == it["sentence"]
