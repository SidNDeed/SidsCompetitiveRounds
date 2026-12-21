"""Round rz, lane W: a value is what the finding stored, beside a note that is a
function of the measure's name and value (Q2); whose record a measure reads is
a fixed table; an index is a measure, never a label.

No database. Rules, values and names are MADE UP; steam ids are synthetic."""
import json
import re

import admin_cheat_page as cp
import combat_measures as combat_m
import identity_clock_evidence as ice
import review_measures as rm
import seat_evidence as se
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


def test_rz_a_value_goes_out_as_stored_with_its_measures_note():
    n = _shown("ic.seat.chk_runs", 32, scope="identity")
    assert n == {"name": "v", "label": cp.measure_info("ic.seat.chk_runs")[0], "measure": "ic.seat.chk_runs",
                 "value": 32, "unit": "count", "unreadable": False,
                 "note": "Counted from a list that keeps at most 32 file checks, so the real number can be higher."}
    # the list note is the measure's, whatever the value: the same at 1, at null and at the cap
    assert {_shown("ic.seat.chk_runs", v, scope="identity")["note"] for v in (0, 1, 32, None)} == {n["note"]}
    # null and an unreadable number: no value, told apart by `unreadable` alone
    assert (_shown("b2.cycle.units", None)["value"], _shown("b2.cycle.units", None)["unreadable"]) == (None, False)
    big = _shown("b2.cycle.units", 10 ** 400)
    assert (big["value"], big["unreadable"], big["note"]) == (None, True, None)
    # a boolean, a string and a list are stored values like any other
    for v in (True, False, "release", ["a", "b"], 0, 0.30000000000000004):
        assert _shown("b2.cycle.units", v)["value"] == v and _shown("b2.cycle.units", v)["unreadable"] is False, v


def test_rz_a_default_is_shown_with_its_note_and_no_other_value_carries_it():
    zero, one = _shown("b3.tb.ang_to_me", 0), _shown("b3.tb.ang_to_me", 15)
    assert (zero["value"], zero["note"]) == (
        0, "0 is also stored when the measuring player's position was not available.")
    assert (one["value"], one["note"]) == (15, None)
    assert _shown("b3.tb.ang_to_me", False)["note"] is None                # a boolean is not the number 0
    gap = _shown("rec.tot_s.gap_minus_rexp_min", -600001)
    assert (gap["value"], gap["note"]) == (-600001, "-600001 means no magazine was emptied.")
    # a list's default is the empty list, and its list note stays beside it
    empty, some = _shown(PLUG, [], scope="identity"), _shown(PLUG, ["x"], scope="identity")
    assert empty["note"] == some["note"] + " An empty list is also stored when the record keeps no plugin check that ran."
    assert some["note"] == "Read from a list that keeps at most 16 plugins, so some can be missing."


def test_rz_the_rule_document_joins_every_note_of_a_measure():
    rule = _Rule(scope="game", when=_cmp("seat.blocks_unrecorded_by_other", "gt", 0),
                 show=[("u", _m("b2.cycle.units"))])
    docs = cp.rule_doc(rule)["measures"]
    assert [set(d) for d in docs] == [{"name", "words", "unit", "note"}] * 2
    assert docs[0]["note"] == (
        "Counted from lists that keep at most 160 entries each, so the real number can be higher. 0 is also stored "
        "when the other record's block list was cut or this player's record has no block or hit time.")
    assert docs[1]["note"] is None


def test_rz_the_numbers_in_the_notes_are_the_records_own_bounds():
    # each number is written here and compared with the evidence code's own bound and with the note
    spec = dict(combat_m.W["spec"])
    for name, bound, own in (
            ("seat.blocks_case_b", 160, se.LIST_CAP), ("game.age_sum_median", 160, se.LIST_CAP),
            ("ic.seat.fit_sw_ppm", 500, ice.ICE_FIT_ROWS_MAX), ("b2.cycle.excess", 10, spec["gun_o"][1]),
            ("b2.stat.d_mag", 10, spec["gun_s"][1]), ("rec.tb_tot.real", 27, spec["tb"][1]),
            ("death.boundary.recent_hits", 3, combat_m.W["recent_hits"])):
        assert own == bound and re.search(r"\b%d\b" % bound, cp.list_note(name)), name
    assert combat_m.W["gap_none"] == -600001


def test_rz_a_note_never_says_what_this_record_is():
    for name in cp.MEASURE_NOTE:
        note = cp.every_note(name)
        assert note.endswith(".") and not DIRECTION.search(note), (name, note)
        assert "was cut." not in note and "a lower bound" not in note, (name, note)


# -- sitting values and sentences ---------------------------------------------------------------------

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
        assert "points at" not in cp.rule_sentence(rule)


# -- whose record a measure is read from ---------------------------------------------------------------

def test_rz_a_value_that_is_no_one_clients_record_names_none():
    names = ["ic.seat.build_relayed_match", "ic.seat.fit_sw_ppm", "ic.seat.fit_photon_points",
             "ic.seat.chain_other_game_ppm", "ic.seat.conn_class", "ic.seat.record_conflict",
             "ic.seat.build_header_match"]
    rule = _identity(*names, "ic.seat.gclk_rate_ppm", show=[("seat", _m("ic.seat.index"))])
    got = {m["name"]: m for m in _item(rule, {"items": [{"seat": 0}]}, orders={501: [PA, PB]})["measure_records"]}
    for n in names:
        assert got[n]["records"] == [] and got[n]["record_words"] not in (None, "record not named"), n
    assert "other client" in got["ic.seat.build_relayed_match"]["record_words"]
    assert "by the server" in got["ic.seat.fit_sw_ppm"]["record_words"]
    # control: the record's own reading names its record
    assert (got["ic.seat.gclk_rate_ppm"]["records"], got["ic.seat.gclk_rate_ppm"]["record_words"]) == ([A], None)
    # every row of the table names a registered measure, or the start of one
    assert [k for k in cp.MEASURE_SOURCE if not any(n == k or (k[-1] in "._" and n.startswith(k))
                                                    for n in rm.REGISTRY)] == []


def test_rz_a_measure_shown_under_an_index_label_is_a_measure():
    # ry 23: the record index stands under `witness`, the plugin names under `seat`
    rule = _identity("ic.seat.gclk_rate_ppm", show=[("witness", _m("ic.seat.index")), ("seat", _m(PLUG))])
    it = _item(rule, {"items": [{"witness": 0, "seat": ["com.example.a"]}]}, orders={501: [PA, PB]})
    assert [(n["name"], n["measure"], n["value"]) for n in it["numbers"][0]] == [("seat", PLUG, ["com.example.a"])]
    assert [(m["name"], m["records"]) for m in it["measure_records"]] == [("ic.seat.gclk_rate_ppm", [A]), (PLUG, [A])]
    assert it["about_state"] == "named" and it["recorded_by"] == [A]
    # control: the index itself is never a number or a listed measure
    both = _identity("ic.seat.gclk_rate_ppm", show=[("witness", _m("ic.seat.index")), ("seat", _m("ic.seat.index"))])
    two = _item(both, {"items": [{"witness": 0, "seat": 1}]}, orders={501: [PA, PB]})
    assert two["numbers"] == [[]] and [m["name"] for m in two["measure_records"]] == ["ic.seat.gclk_rate_ppm"]
    assert two["about_state"] == "unknown"                 # two indexes name nobody


# -- plugins ---------------------------------------------------------------------------------------------

def test_rz_a_plugin_block_carries_the_fixed_note_of_its_names_list():
    op = rm.Entry("operator", "op.ic_any_outside", args=(("a", "expr"), ("set", "list")))
    rule = _Rule(id="r0a1b2c3d", scope="identity", when=("op", op, [("m", _m(PLUG)), ("v", [])]),
                 show=[("seat", _m("ic.seat.index")), ("plugins", _m(PLUG))])
    note = "Read from a list that keeps at most 16 plugins, so some can be missing."
    for n in (1, 16):
        names = ["com.example.n%02d" % i for i in range(n)]
        it = _item(rule, {"items": [{"seat": 0, "plugins": names}]}, orders={501: [PA, PB]})
        assert it["plugin"]["note"] == note and "subset" not in it["plugin"]
        assert it["sentence"].endswith("not part of the mod: %s." % ", ".join(names))
        (row,) = cp.player_plugins(STEAM_A, [it])
        assert row["note"] == note and "subset" not in row and "including" not in row["sentence"]


def test_rz_no_record_is_read_for_a_value():
    assert all("payload" not in s for s in cp.ORDER_SQL.values())
    gone = [n for n in ("MEASURE_CAP", "MEASURE_DEFAULT", "MEASURE_STATES", "DEFAULT_PRESENCE", "PAIR_MEASURES",
                        "PAIR_RECORDS_SQL", "PURGED_SOURCE", "list_cover", "binomial_direction", "record_texts",
                        "item_record") if hasattr(cp, n)]
    assert gone == []
    json.dumps(cp.MEASURE_NOTE)                            # every row is plain data
