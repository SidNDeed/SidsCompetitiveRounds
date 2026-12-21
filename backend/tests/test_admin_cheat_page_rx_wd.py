"""Round rx, lane WD7: the Cheats tab's read side.

P1(b): a finding files under the cheat its rule's author declared for its
(rules_rev, rule_id) (rule_cheat, migration 447); no row is `unlabelled`. No
filing is inferred from a rule's condition, measures or codes.
P2: every value goes out as a measure object holding what the finding stored
(round rz: test_admin_cheat_page_rz_w.py); no rendered text reaches the mod.
Each test named test_rx_<n>_... is the proof of physical line n of
codex-rx/rx.out (several lines share one where the same method covers them).
Rules, values and names are MADE UP; steam ids are synthetic."""
import asyncio
import json

import admin_cheat_page as cp
import review_measures as rm
from test_admin_cheat_page import _cmp, _Rule, _sitting
from test_admin_cheat_page_fix_a import PA, PB, STEAM_A, _item, _row

SIT_DK = "%s|%s|2026-12-18" % (PA, PB)
GCLK = "ic.seat.gclk_rate_ppm"
PLUG = "ic.seat.plug_names"


def _m(name):
    return rm.Entry("measure", name)


def _identity(when, *keys, show=(), rid="r0a1b2c3d"):
    return _Rule(id=rid, scope="identity", when=when,
                 show=[(k, _m("ic.seat.index")) for k in keys] + list(show))


def _any_outside(measure, values):
    op = rm.Entry("operator", "op.ic_any_outside", args=(("a", "expr"), ("set", "list")))
    return ("op", op, [("m", _m(measure)), ("v", list(values))])


def _num(it, name, i=0):
    return next(n for n in it["numbers"][i] if n["name"] == name)


# -- P1(b): filing by the declared cheat ------------------------------------------------------------

def test_rx_1_a_finding_files_under_the_declared_cheat_else_unlabelled():
    # rx 1: a hand-size rule; rx 3: a hit-over-blocks rule; rx 5-10: coverage, duration and gap rows. None of them
    # files by what it reads: only the author's declaration files it.
    hand = ("any", [_cmp("b4.hand.n", "gt", 3), _cmp("b4.hand.w0", "gt", 0)])
    rules = [_Rule(id="r00000001", scope="card", when=hand),
             _Rule(id="r00000002", scope="identity", when=_cmp("seat.compat", "eq", 0)),
             _Rule(id="r00000003", when=_cmp("b5.chain.msg_transit", "gt", 9)),
             _Rule(id="r00000004", when=_cmp("b3.tb.gap", "gt", 9))]
    for r in rules:
        it = cp.finding_item(_row(r.id, {"items": [{"x": 1}]}), {r.id: r}, None, declared={})
        assert (it["check"]["cheat"], it["check"]["cheat_name"]) == ("unlabelled", "Unlabelled"), r.id
        assert "cheats_read" not in it["check"]
        assert cp.rule_doc(r)["cheat"] == "unlabelled" and "cheats_read" not in cp.rule_doc(r)
    # control: the declaration files each one, whatever it reads; a key that is no declared key is unlabelled
    decl = {"r00000001": "card_draw", "r00000002": "other", "r00000003": "game_speed"}
    got = [cp.finding_item(_row(r.id, {"items": []}), {r.id: r}, None, declared=decl)["check"]["cheat"]
           for r in rules]
    assert got == ["card_draw", "other", "game_speed", "unlabelled"]
    assert cp.rule_doc(rules[0], decl)["cheat"] == "card_draw"


def test_rx_1_the_cheat_keys_end_in_other_and_unlabelled_and_no_inference_is_left():
    assert cp.CHEAT_KEYS[-2:] == ("other", "unlabelled") and "several" not in cp.CHEAT_KEYS
    assert cp.DECLARED_KEYS == cp.CHEAT_KEYS[:-1]
    gone = ("rule_cheat", "rule_cheats_read", "cheats_read_doc", "_stated_cheat", "_sitting_cheat", "SITTING_CHEAT",
            "SITTING_FILED_BY", "MEASURE_CONTEXT", "MEASURE_EVIDENCE", "measure_class", "number_words",
            "baseline_words", "_cp_pct")
    assert [n for n in gone if hasattr(cp, n)] == []
    # no MEASURES row names a cheat: each is (name, words, unit)
    assert {len(r) for r in cp.MEASURES} == {3}
    assert not {w for _n, w, _u in cp.MEASURES} & set(cp.CHEAT_KEYS)


def test_rx_1_the_unlabelled_filter_and_the_counts_read_the_declarations():
    decl = {"r00000002": "aimbot", "r00000001": "aimbot", "r00000003": "other"}
    assert cp._rules_of_cheat(decl, "unlabelled") == (None, ["r00000001", "r00000002", "r00000003"])
    assert cp._rules_of_cheat(decl, "aimbot") == (["r00000001", "r00000002"], None)
    assert cp._rules_of_cheat(decl, "other") == (["r00000003"], None)
    assert cp._rules_of_cheat({}, "unlabelled") == (None, None)          # nothing declared: every finding
    assert cp._rules_of_cheat({}, "aimbot") == ([""], None)
    gap = _cmp("b3.tb.gap", "gt", 1)
    a, b = _Rule(id="r00000001", when=gap), _Rule(id="r00000009", when=gap)
    binds = cp.base_binds({a.id: a, b.id: b}, decl)
    assert dict(zip(binds["rids"], binds["cheats"])) == {"r00000001": "aimbot", "r00000009": "unlabelled"}
    assert list(zip(binds["dcrids"], binds["dccheats"])) == sorted(decl.items())
    assert "COALESCE(dc.cheat, 'unlabelled') cheat" in cp.RULE_STATS_SQL and "LEFT JOIN dc ON" in cp.RULE_STATS_SQL


def test_rx_1_declared_cheats_reads_the_loaded_revision_and_keeps_only_declared_keys(monkeypatch):
    seen = []

    async def rows(db, sql, binds=None):
        seen.append((sql, binds))
        if sql == cp.RULE_CHEAT_TABLE_SQL:
            return [{"t": True}]
        return [{"rule_id": "r00000001", "cheat": "aimbot"}, {"rule_id": "r00000002", "cheat": "several"},
                {"rule_id": "r00000003", "cheat": "unlabelled"}, {"rule_id": "r00000004", "cheat": "other"}]
    monkeypatch.setattr(cp, "_cp_rows", rows)
    got = asyncio.run(cp.declared_cheats(None, "rev9"))
    assert got == {"r00000001": "aimbot", "r00000004": "other"}
    assert seen[-1] == (cp.RULE_CHEAT_SQL, {"rev": "rev9"})
    # control: before migration 447 (no table) and with no revision, nothing is declared and nothing is read
    seen.clear()

    async def none(db, sql, binds=None):
        seen.append(sql)
        return [{"t": False}]
    monkeypatch.setattr(cp, "_cp_rows", none)
    assert asyncio.run(cp.declared_cheats(None, "rev9")) == {} and seen == [cp.RULE_CHEAT_TABLE_SQL]
    assert asyncio.run(cp.declared_cheats(None, None)) == {}


def test_rx_2_measure_records_list_the_condition_and_the_shown_measures():
    rule = _identity(_cmp(GCLK, "gt", 9), "witness", show=[("plugins", _m(PLUG))])
    it = _item(rule, {"items": [{"witness": 0, "plugins": []}]}, orders={501: [PA, PB]})
    # the record index shown under the index key says whose record it is, not what was measured: not listed
    assert [m["name"] for m in it["measure_records"]] == [GCLK, PLUG]
    a = {"steam_id": STEAM_A, "name": "PlayerA", "side": "p1"}
    assert {m["name"]: m["records"] for m in it["measure_records"]}[PLUG] == [a]
    assert [m["name"] for m in cp.rule_doc(rule)["measures"]] == [GCLK, PLUG]


def test_rx_38_a_relayed_build_and_a_server_observation_name_their_sources():
    rule = _identity(("all", [_cmp("ic.seat.build_relayed_match", "eq", 0), _cmp("ic.seat.conn_class", "eq", 2),
                              _cmp(GCLK, "gt", 1)]), "seat")
    it = _item(rule, {"items": [{"seat": 0}]}, orders={501: [PA, PB]})
    got = {m["name"]: (m["records"], m["record_words"]) for m in it["measure_records"]}
    a = {"steam_id": STEAM_A, "name": "PlayerA", "side": "p1"}
    # round rz: a comparison of the two clients' records is neither one's
    assert got["ic.seat.build_relayed_match"] == (
        [], "this record's stated build against the build the other client's record relayed")
    assert got["ic.seat.conn_class"] == ([], "observed by the server")
    assert got[GCLK] == ([a], None)                    # control: the record's own observation


# -- P2: measures as data -----------------------------------------------------------------------------

def _binomial():
    rule = _sitting("sitting.binomial_vs_own", successes="side.blocks_successful", trials="side.blocks_activated")
    rule.show = list(rule.show) + [("z", "z")]
    return rule


def _sit_item(item, text=None):
    rule = _binomial()
    body = text if text is not None else json.dumps({"items": [dict({"subject_is_lo": True}, **item)]})
    row = _row(rule.id, None, scope="sitting", dk=SIT_DK, details_text=body)
    return cp.finding_item(row, {rule.id: rule}, None)


def test_rx_22_the_baseline_goes_out_with_every_digit_it_holds():
    it = _sit_item({"s": 16667, "t": 50000, "p": 0.3334, "z": -0.1})
    p = _num(it, "p")
    assert (p["value"], p["unit"], p["unreadable"]) == (0.3334, "fraction", False)
    assert _num(it, "s")["value"] == 16667 and not any(c.isdigit() for c in it["sentence"].split(" on ")[0])


def test_rx_23_an_unreadable_count_is_unreadable_in_the_measures_and_the_sentence_alike():
    text = '{"items": [{"subject_is_lo": true, "s": 1%s, "t": 5, "p": 0.5, "z": -1}]}' % ("0" * 400)
    it = _sit_item(None, text)
    s = _num(it, "s")
    assert (s["value"], s["unreadable"]) == (None, True) and it["unreadable_items"] == [0]
    assert cp.TOO_LARGE_WORDS in it["sentence"]
    assert (_num(it, "z")["value"], _num(it, "z")["unreadable"]) == (-1, False)                    # control: the readable value in the same item


def test_rx_37_a_probability_outside_one_is_unreadable_and_no_read_overflows():
    it = _sit_item({"s": 1, "t": 2, "p": 1e307, "z": -1})
    p = _num(it, "p")
    assert (p["value"], p["unreadable"]) == (None, True) and it["unreadable_items"] == [0]
    for bad in (-0.1, 1.5, True, "0.5"):
        assert cp.sitting_value("p", bad) == (None, True), bad
    assert cp.sitting_value("p", 0.25) == (0.25, False) and cp.sitting_value("p", 1) == (1, False)
    assert cp.sitting_value("successes", 2.5) == (None, True)


def test_rx_11_a_sitting_sentence_carries_no_measured_number():
    rule = _sitting("sitting.rate_vs_own", num="side.shots_hit", den="side.shots_fired")
    line = cp.sitting_sentence(rule, {"subject_is_lo": True, "r": 0.4242, "o": 0.1717}, ("PlayerA", "PlayerB"), "day")
    assert "42" not in line and "17" not in line and "percent" not in line
    step = _Rule(scope="sitting", sitting=(rm.Entry("sitting", "sitting.step_ratio"),
                                           {"num": "side.shots_hit", "den": "side.shots_fired"}, {}),
                 show=[("n", "steps")])
    assert "7" not in cp.sitting_sentence(step, {"subject_is_lo": True, "n": 7}, ("A", "B"), "day")


def test_rx_24_36_the_block_cutoff_and_reload_tail_words_say_what_the_code_computes():
    w = cp.measure_info("seat.blocks_unrecorded_by_other")[0]
    assert "latest sent block or received hit" in w and "last stamp" not in w
    for who in ("rec.tot_s.why_in_reload", "rec.tot_o.why_in_reload"):
        w = cp.measure_info(who)[0]
        assert "beyond the burst tail the gun allows" in w and "after the magazine ran out" not in w


def test_rx_33_a_mixed_plugin_check_is_in_the_overview_scan():
    mixed = _identity(("any", [_cmp(GCLK, "gt", 9), _any_outside(PLUG, ["com.example.allowed"])]), "seat",
                      show=[("plugins", _m(PLUG))], rid="r0000000a")
    count_only = _identity(_cmp("ic.seat.plug_count", "gt", 0), "seat", rid="r0000000c")      # shows no names
    assert cp.plugin_scan_rules({r.id: r for r in (mixed, count_only)}) == ["r0000000a"]
    b = cp.plugin_scan_binds({mixed.id: mixed}, [mixed.id])
    assert (b["lrids"], b["llabs"]) == (["r0000000a"], ["plugins"])
    assert (b["arids"], b["alabs"], b["anames"]) == (["r0000000a"], ["plugins"], ["com.example.allowed"])
