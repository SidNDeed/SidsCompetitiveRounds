"""Round rz, lane W: a value is what the finding stored. No measure says what its
collector does and no measure is credited to a record: an answer carries two
general sentences once. An index is a measure, never a label.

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
        "name": "v", "label": cp.measure_info("ic.seat.chk_runs")[0], "measure": "ic.seat.chk_runs",
        "column": None, "value": 32, "unit": "count", "unreadable": False}
    # null and an unreadable number: no value, told apart by `unreadable` alone
    for raw, want in ((None, (None, False)), (10 ** 400, (None, True))):
        n = _shown("b2.cycle.units", raw)
        assert (n["value"], n["unreadable"]) == want
    # a boolean, a string and a list are stored values like any other; so is a stand-in value of another measure
    # (NO_READING: what a measure's own stand-in gives is test_admin_cheat_page_not_known.py's)
    for v in (True, False, "release", ["a", "b"], [], 0, -600001, 0.30000000000000004):
        n = _shown("b2.cycle.units", v)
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
        "reading_note": ("Values are shown as the finding stored them, 'not known' where the stored value stands for "
                         "no reading, and 'at least' where a number was counted from a list that was cut. A long "
                         "list or count can be cut at a limit, and 0, an empty list or a "
                         "negative number can mean that nothing was measured."),
        "record_note": ("'Recorded by' names the player whose game sent the record this finding was made from. Some "
                        "values can also come from the other player's record or from the server.")}


# -- labels ----------------------------------------------------------------------------------------------

def test_rz_what_an_items_writer_adds_is_no_value_and_any_other_value_is():
    # rz2 line 2: a list under `notes` is the evaluator's, whatever the check shows under that name
    rule = _Rule(scope="game", when=_cmp("seat.decided_hits", "gt", 1),
                 show=[("notes", _m("seat.decided_hits")), ("subject_is_lo", _m("seat.compat"))])
    it = _item(rule, {"items": [{"notes": 3, "subject_is_lo": True}]}, scope="game")
    assert [(n["name"], n["measure"], n["value"]) for n in it["numbers"][0]] == [
        ("notes", "seat.decided_hits", 3), ("subject_is_lo", "seat.compat", True)]
    noted = _item(rule, {"items": [{"notes": ["a card note"], "subject_is_lo": True}]}, scope="game")
    assert [n["name"] for n in noted["numbers"][0]] == ["subject_is_lo"] and noted["notes"] == ["a card note"]
    # a sitting item's `subject_is_lo` is its writer's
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
    assert docs["ic.seat.index"] == "which record this is"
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


def test_rz_a_sitting_sentence_says_who_what_when_and_against_what():
    rate = _sitting("sitting.rate_vs_own", num="side.shots_hit", den="side.shots_fired")
    binomial = _sitting("sitting.binomial_vs_own", successes="side.shots_hit", trials="side.shots_fired")
    step = _sitting("sitting.step_ratio", num="reporter.observed_batches", den="row.duration_s")

    def line(rule, **item):
        return cp.sitting_sentence(rule, dict({"subject_is_lo": True}, **item), ("PlayerA", "PlayerB"), "2026-12-01")
    for item, tail in (({}, "."), ({"r": 0.5, "o": None}, "; no other counted games to compare."),
                       ({"r": None, "o": 0.3}, "."), ({"r": 0.5, "o": 0.3}, " and above their own usual.")):
        assert line(rate, **item) == (
            "PlayerA: shots that hit out of their shots against PlayerB on 2026-12-01, tested against all players' "
            "games" + tail), item
        assert line(binomial, **item) == (
            "PlayerA: shots that hit out of their shots against PlayerB on 2026-12-01, compared with their usual rate. "
            "PlayerB is named as the opponent in those games; PlayerA playing badly or a poor connection can give the "
            "same numbers."), item
    assert line(step) == (
        "PlayerA's game on 2026-12-01: network updates received from PlayerB for the game's length, the average from "
        "one game on against the one before it. This can come from either player's connection, so nobody is named.")
    assert "over the check's own windows" in cp.rule_sentence(step)


def test_rz_no_sentence_says_a_direction():
    for kind, args in (("sitting.binomial_vs_own", {"successes": "side.blocks_successful",
                                                    "trials": "side.blocks_activated"}),
                       ("sitting.rate_vs_own", {"num": "side.shots_hit", "den": "side.shots_fired"}),
                       ("sitting.step_ratio", {"num": "reporter.observed_batches", "den": "row.duration_s"})):
        rule = _sitting(kind, **args)
        rule.show = list(rule.show) + [("z", "z")]
        it = _item(rule, {"items": [{"subject_is_lo": True, "s": 1, "t": 99, "p": 0.9, "z": -8}]}, scope="sitting",
                   dk=SIT_DK)
        who = "One player" if kind == "sitting.step_ratio" else "PlayerA"                   # a step names nobody
        assert it["sentence"].startswith(who) and not DIRECTION.search(it["sentence"]), it["sentence"]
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
    # the two answers say the same of the same record
    it = _item(_plugin_rule(), {"items": [{"seat": 0, "plugins": ["scr.ic.postboot", "com.example.a"]}]},
               orders={501: [PA, PB]})
    assert it["sentence"] == (
        "PlayerA's client listed these names: scr.ic.postboot, com.example.a.")
    (row,) = cp.player_plugins(STEAM_A, [it])
    assert row["sentence"] == it["sentence"]
    # a name sent as a digest is a name, of a plugin or of a patch owner alike
    assert cp.names_shown(["h:0123456789ab"]) == ["a name the client did not send in clear"]


def _owner_rule():
    rule = _plugin_rule()                             # tests the plugin list alone, and also shows the patch owners
    rule.show = list(rule.show) + [("harmony_owners", _m("ic.seat.hp_owner_names"))]
    return rule


def test_rz_a_listed_name_the_check_does_not_test_is_only_listed():
    # rz3 line 4: the owner stands under a shown measure the check does not test, and can be the mod's own
    it = _item(_owner_rule(), {"items": [
        {"seat": 0, "plugins": ["com.example.a"], "harmony_owners": ["scr.ic.postboot"]}]}, orders={501: [PA, PB]})
    assert it["sentence"] == "PlayerA's client listed these names: com.example.a, scr.ic.postboot."


def test_rz_names_of_two_records_in_no_known_order_have_no_owner():
    # rz3 line 1
    rule = _plugin_rule()
    x, y = {"seat": 0, "plugins": ["com.example.a"]}, {"seat": 1, "plugins": ["com.example.b"]}
    it = _item(rule, {"items": [x, y]}, orders={})
    assert it["sentence"] == "These names were listed in this game's records: com.example.a, com.example.b."
    # controls: one record's list, and the same two with their order known
    for items in ([x], [x, dict(y, plugins=[])]):
        assert _item(rule, {"items": items}, orders={})["sentence"] == (
            "A client in this game listed these names: com.example.a."), items
    two = _item(rule, {"items": [x, y]}, orders={501: [PA, PB]})["sentence"]
    assert two.count("client listed these names: ") == 2 and "this game's records" not in two


def test_rz_a_sitting_sentence_reads_no_number_under_the_writers_key_and_knows_three_kinds():
    # rz3 lines 6 and 7
    names = ("PlayerA", "PlayerB")
    rule = _sitting("sitting.rate_vs_own", num="side.shots_hit", den="side.shots_fired")
    rule.show = [("subject_is_lo", "rate"), ("o", "own_rate")]
    line = cp.sitting_sentence(rule, {"subject_is_lo": True, "o": 0.3}, names, "2026-12-01")
    assert line and cp.TOO_LARGE_WORDS not in line
    # control: another label that cannot be read is still said
    assert cp.TOO_LARGE_WORDS in cp.sitting_sentence(rule, {"subject_is_lo": True, "o": 10 ** 400}, names, "2026-12-01")
    assert cp.sitting_sentence(_sitting("sitting.other"), {"subject_is_lo": True}, names, "2026-12-01") is None
