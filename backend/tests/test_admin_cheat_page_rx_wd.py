"""Round rx, lane WD7: the Cheats tab's read side.

P1(b): a finding files under the cheat its rule's author declared for its
(rules_rev, rule_id) (rule_cheat, migration 447); no row is `unlabelled`. No
filing is inferred from a rule's condition, measures or codes.
P2: every value goes out as a measure object whose state (measured, at_cap,
no_data, unreadable) is computed at read; no rendered text reaches the mod.
Each test named test_rx_<n>_... is the proof of physical line n of
codex-rx/rx.out (several lines share one where the same method covers them).
Rules, values and names are MADE UP; steam ids are synthetic."""
import asyncio
import json

import admin_cheat_page as cp
import identity_clock_evidence as ice
import review_measures as rm
from test_admin_cheat_page import _cmp, _Rule, _sitting
from test_admin_cheat_page_fix_a import PA, PB, STEAM_A, STEAM_B, _item, _RS, _row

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


def _shown(rule_measure, value, scope="combat", **kw):
    rule = _Rule(scope=scope, when=_cmp(rule_measure, "gt", 1), show=[("v", _m(rule_measure))])
    return _num(_item(rule, {"items": [{"v": value}]}, scope="game", **kw), "v")


class _Ord(dict):
    """A stand-in seat_orders answer carrying the proven records."""

    def __init__(self, order, recs):
        super().__init__({501: order})
        self.recs = {501: recs}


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
    b = {"steam_id": STEAM_B, "name": "PlayerB", "side": "p2"}
    assert got["ic.seat.build_relayed_match"] == ([a, b], cp.RELAYED_WORDS)
    assert got["ic.seat.conn_class"] == ([], "observed by the server")
    assert got[GCLK] == ([a], None)                    # control: the record's own observation


# -- P2: measures as data -----------------------------------------------------------------------------

def test_rx_11_no_rendered_text_and_a_reload_gap_with_no_data_is_no_data():
    rule = _Rule(when=_cmp("rec.tot_s.gap_minus_rexp_min", "gt", 1), show=[("g", _m("rec.tot_s.gap_minus_rexp_min"))])
    it = cp.finding_item(_row(rule.id, {"items": [{"g": -600001}, {"g": 120}]}, scope="game"), {rule.id: rule},
                         _RS([rule]))
    assert "rendered" not in it
    n0, n1 = it["numbers"][0][0], it["numbers"][1][0]
    assert (n0["value"], n0["state"]) == (None, "no_data")
    assert (n1["value"], n1["state"], n1["cap"]) == (120, "measured", None)
    assert set(n0) == {"name", "label", "measure", "value", "unit", "state", "cap", "subset", "inputs_state"}
    assert not any(k in n0 for k in ("value_words", "no_data", "unreadable", "compare_to"))


def test_rx_11_a_count_at_its_lists_cap_is_a_lower_bound():
    for name, v in (("ic.seat.plug_count", 16),):
        n = _shown(name, v, scope="identity")
        assert (n["value"], n["state"]) == (v, "at_cap"), name
    assert _shown("ic.seat.plug_count", 15, scope="identity")["state"] == "measured"      # control
    names = ["com.example.n%d" % i for i in range(16)]
    n = _shown(PLUG, names, scope="identity")
    assert (n["state"], n["subset"], n["cap"]) == ("at_cap", True, 16)
    assert _shown(PLUG, names[:2], scope="identity")["state"] == "measured"
    # a sum or a name list derived from a trimmed list (distinct owners of patched methods): only the record can
    # say, and without it nothing shows the cap was reached (WD7b ruling 3)
    assert _shown("ic.seat.rpc_total", 5, scope="identity")["state"] == "no_data"
    assert _shown("ic.seat.hp_owner_names", names[:2], scope="identity")["state"] == "no_data"


def _chk(n):
    return [[0, 1, 1000, 0, 0, 0, 0] for _ in range(n)]


def test_rx_12_a_filtered_count_is_decided_from_its_list_before_the_filter():
    rule = _identity(_cmp("ic.seat.chk_findings", "eq", 0), "seat", show=[("f", _m("ic.seat.chk_findings"))])
    full = {"chk": _chk(32), "omit": {}}
    it = _item(rule, {"items": [{"seat": 0, "f": 0}]}, orders=_Ord([PA, PB], [full, None]))
    assert (_num(it, "f")["value"], _num(it, "f")["state"], _num(it, "f")["cap"]) == (0, "at_cap", 32)
    # no record identified: nothing shows the cap was reached (WD7b ruling 3)
    assert _num(_item(rule, {"items": [{"seat": 0, "f": 0}]}, orders={501: [PA, PB]}), "f")["state"] == "no_data"
    # control: a short list with nothing left out is exact
    short = _item(rule, {"items": [{"seat": 0, "f": 0}]}, orders=_Ord([PA, PB], [{"chk": _chk(5), "omit": {}}, None]))
    assert _num(short, "f")["state"] == "measured"


def test_rx_12_a_byte_budget_trim_below_the_cap_is_a_lower_bound():
    rule = _identity(_cmp("ic.seat.rpc_total", "gt", 0), "seat", show=[("t", _m("ic.seat.rpc_total"))])
    trimmed = {"rpc_o": [["Call", 3]] * 10, "omit": {"rpc_o": 2}}
    it = _item(rule, {"items": [{"seat": 0, "t": 30}]}, orders=_Ord([PA, PB], [trimmed, None]))
    assert _num(it, "t")["state"] == "at_cap"
    whole = _item(rule, {"items": [{"seat": 0, "t": 30}]},
                  orders=_Ord([PA, PB], [{"rpc_o": [["Call", 3]] * 10, "omit": {"rpc_o": 0}}, None]))
    assert _num(whole, "t")["state"] == "measured"
    # a record whose lists were purged keeps no list: no data ("not kept")
    purged = _item(rule, {"items": [{"seat": 0, "t": 30}]}, orders=_Ord([PA, PB], [{"omit": {}}, None]))
    assert (_num(purged, "t")["value"], _num(purged, "t")["state"]) == (None, "no_data")
    # so is a point measure, uncapped, once both point lists are gone; control: a record that keeps them
    point = _identity(_cmp("ic.point.inpos_late", "gt", 9), "seat", show=[("p", _m("ic.point.inpos_late"))])
    gone = _item(point, {"items": [{"seat": 0, "p": 40}]}, orders=_Ord([PA, PB], [{"omit": {}}, None]))
    kept = _item(point, {"items": [{"seat": 0, "p": 40}]},
                 orders=_Ord([PA, PB], [{"pt_s": [], "pt_o": [], "omit": {}}, None]))
    assert (_num(gone, "p")["state"], _num(kept, "p")["state"], _num(kept, "p")["value"]) == ("no_data", "measured", 40)


def test_rx_13_the_angle_collectors_zero_is_no_data():
    n = _shown("b3.tb.ang_to_me", 0)
    assert (n["value"], n["state"]) == (None, "no_data")
    assert _shown("b3.tb.ang_to_me", 15)["state"] == "measured"                            # control


def test_rx_14_a_derived_ratio_keeps_its_value_and_carries_its_inputs_coverage():
    n = _shown("ic.seat.cad_step_ratio", 2, scope="identity")
    assert (n["value"], n["state"], n["inputs_state"]) == (2, "measured", "no_data")  # no record: cover unknown
    rule = _identity(_cmp("ic.seat.cad_step_ratio", "gt", 1), "seat", show=[("r", _m("ic.seat.cad_step_ratio"))])
    rec = {"cad_b": [[1, 1, 1, 1, 1]] * 4, "omit": {"cad_b": 0}}
    it = _item(rule, {"items": [{"seat": 0, "r": 2}]}, orders=_Ord([PA, PB], [rec, None]))
    assert (_num(it, "r")["value"], _num(it, "r")["inputs_state"]) == (2, "whole")


def test_rx_15_sixteen_held_card_rejections_are_a_lower_bound():
    n = _shown("b4.hand.heldrej", 16, scope="card")
    assert (n["value"], n["state"], n["cap"]) == (16, "at_cap", 16)


def test_rx_16_a_folder_survey_at_its_file_cap_is_a_lower_bound():
    rule = _identity(_cmp("ic.seat.ldir_plugins_files", "gt", 1), "seat",
                     show=[("n", _m("ic.seat.ldir_plugins_files"))])

    def at(part):
        return _num(_item(rule, {"items": [{"seat": 0, "n": part[1]}]},
                          orders=_Ord([PA, PB], [{"ldir": {"plugins": part, "patchers": [0, 0, 0, []]}}, None])), "n")
    assert (at([0, 512, 1, []])["state"], at([0, 512, 1, []])["cap"]) == ("at_cap", 512)
    assert at([0, 40, 1, []])["state"] == "at_cap"                 # the survey says it stopped
    assert at([0, 40, 0, []])["state"] == "measured"               # control
    assert _shown("ic.seat.ldir_plugins_files", 40, scope="identity")["state"] == "no_data"    # no record


def test_rx_16_the_trimmed_and_purged_lists_are_the_evidence_modules_own():
    assert set(cp.IC_TRIMMED) == set(ice.IC_TRIM)
    assert set(cp.IC_PURGED) == set(ice.ICE_PURGED_LISTS)
    assert all(m in rm.REGISTRY for m in cp.MEASURE_CAP) and all(m in rm.REGISTRY for m in cp.MEASURE_DEFAULT)
    assert all(m in rm.REGISTRY for m in cp.SERVER_OBSERVED + cp.RELAYED_BY_OTHER)


def _binomial():
    rule = _sitting("sitting.binomial_vs_own", successes="side.blocks_successful", trials="side.blocks_activated")
    rule.show = list(rule.show) + [("z", "z")]
    return rule


def _sit_item(item, text=None):
    rule = _binomial()
    body = text if text is not None else json.dumps({"items": [dict({"subject_is_lo": True}, **item)]})
    row = _row(rule.id, None, scope="sitting", dk=SIT_DK, details_text=body)
    return cp.finding_item(row, {rule.id: rule}, None)


def test_rx_21_rounding_of_the_stored_baseline_hides_the_direction():
    it = _sit_item({"s": 16666, "t": 50000, "p": 0.3333})
    assert "more often" not in it["sentence"] and "less often" not in it["sentence"]
    assert "were counted against their usual rate" in it["sentence"]
    # control: a difference beyond the stored precision tells the direction
    far = _sit_item({"s": 16000, "t": 50000, "p": 0.3333})
    assert "worked less often than usual" in far["sentence"]


def test_rx_22_the_baseline_goes_out_with_every_digit_it_holds():
    it = _sit_item({"s": 16667, "t": 50000, "p": 0.3334, "z": -0.1})
    assert "worked less often than usual" in it["sentence"]
    p = _num(it, "p")
    assert (p["value"], p["unit"], p["state"]) == (0.3334, "fraction", "measured")
    assert _num(it, "s")["value"] == 16667 and not any(c.isdigit() for c in it["sentence"].split(" on ")[0])


def test_rx_23_an_unreadable_count_is_unreadable_in_the_measures_and_the_sentence_alike():
    text = '{"items": [{"subject_is_lo": true, "s": 1%s, "t": 5, "p": 0.5, "z": -1}]}' % ("0" * 400)
    it = _sit_item(None, text)
    s = _num(it, "s")
    assert (s["value"], s["state"]) == (None, "unreadable") and it["unreadable_items"] == [0]
    assert cp.TOO_LARGE_WORDS in it["sentence"] and "points at" not in it["sentence"]
    assert _num(it, "z")["state"] == "measured"                    # control: the readable value in the same item


def test_rx_37_a_probability_outside_one_is_unreadable_and_no_read_overflows():
    it = _sit_item({"s": 1, "t": 2, "p": 1e307, "z": -1})
    p = _num(it, "p")
    assert (p["value"], p["state"]) == (None, "unreadable") and it["unreadable_items"] == [0]
    assert "less often" not in it["sentence"] and "more often" not in it["sentence"]
    for bad in (-0.1, 1.5, True, "0.5"):
        assert cp.sitting_value("p", bad) == (None, "unreadable"), bad
    assert cp.sitting_value("p", 0.25) == (0.25, "measured") and cp.sitting_value("p", 1) == (1, "measured")
    assert cp.sitting_value("successes", 2.5) == (None, "unreadable")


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


def test_rx_33_a_cut_plugin_list_says_including():
    rule = _identity(_any_outside(PLUG, []), "seat", show=[("plugins", _m(PLUG))])
    names = ["com.example.n%02d" % i for i in range(16)]
    it = _item(rule, {"items": [{"seat": 0, "plugins": names}]}, orders={501: [PA, PB]})
    assert it["plugin"]["subset"] is True and ": including com.example.n00" in it["sentence"]
    few = _item(rule, {"items": [{"seat": 0, "plugins": names[:2]}]}, orders={501: [PA, PB]})
    assert few["plugin"]["subset"] is False and "including" not in few["sentence"]
    # the player view's plugin sentence says the same, and carries no measured number
    cut, whole = cp.player_plugins(STEAM_A, [it]), cp.player_plugins(STEAM_A, [few])
    assert (cut[0]["subset"], whole[0]["subset"]) == (True, False)
    assert ": including com.example.n00" in cut[0]["sentence"] and "including" not in whole[0]["sentence"]
    assert not any(ch.isdigit() for ch in whole[0]["sentence"].replace("n00", "").replace("n01", ""))


# -- the integrator's rulings on judgement items 2, 3 and 4 (round rx, WD7b) -------------------------------------

def _seat_rec(sent=1, hits=0, omit_sent=0, omit_recv=0, drift_points=5):
    return {"blk_sent": [[1000 + i, 1, i] for i in range(sent)], "hit_recv": [[0, 2000 + i] for i in range(hits)],
            "blk_recv": [], "omit": {"blk_sent": omit_sent, "blk_recv": omit_recv}, "drift": [0, drift_points, 0]}


def test_rx_b2_a_default_is_measured_when_the_stored_records_show_the_collector_wrote_it():
    blocks = "seat.blocks_unrecorded_by_other"
    whole = [_seat_rec(), _seat_rec(sent=0, hits=2)]
    assert cp.measure_value(blocks, 0, None, whole) == (0, "measured", 160, False, None)
    # each way the collector writes its default without counting: no data
    for pair in ([_seat_rec(), _seat_rec(omit_recv=3)],          # a received list cut
                 [_seat_rec(), _seat_rec(sent=0, hits=0)],       # a player with no stamp
                 [_seat_rec()],                                  # one record
                 None):                                          # the records not read
        assert cp.measure_value(blocks, 0, None, pair)[:2] == (None, "no_data"), pair
    purged = _seat_rec()
    del purged["blk_recv"]
    assert cp.measure_value(blocks, 0, None, [_seat_rec(), purged])[:2] == (None, "no_data")
    # the same records decide the cover of a count that is not the default
    assert cp.measure_value(blocks, 3, None, whole)[:2] == (3, "measured")
    assert cp.measure_value(blocks, 3, None, [_seat_rec(), _seat_rec(omit_sent=1)])[:2] == (3, "at_cap")
    assert cp.measure_value(blocks, 3)[:2] == (3, "at_cap")
    # drift: two or more fitted points in both records
    assert cp.measure_value("game.drift_sum", 0, None, [_seat_rec(), _seat_rec(drift_points=2)])[:2] == (0, "measured")
    one = [_seat_rec(), _seat_rec(drift_points=1)]
    assert cp.measure_value("game.drift_sum", 0, None, one)[:2] == (None, "no_data")
    # the clock span: the identity record proof I names read at least one pair
    span = "ic.seat.gclk_span_ms"
    assert cp.measure_value(span, 0, {"gclk": [0, 1, 0]})[:2] == (0, "measured")
    assert cp.measure_value(span, 0, {"gclk": [0, 0, 0]})[:2] == (None, "no_data")
    assert cp.measure_value(span, 0, None)[:2] == (None, "no_data")
    # a default the records cannot tell apart stays no data whatever is read
    assert cp.measure_value("seat.cadence_interval_median", 0, None, whole)[:2] == (None, "no_data")


def test_rx_b2_every_default_row_names_its_presence_and_the_positions_are_the_collectors():
    import identity_clock_measures as icm
    import os
    for name, row in cp.MEASURE_DEFAULT.items():
        assert isinstance(row, tuple) and len(row) == 2, name
        assert row[1] is None or row[1] in cp.DEFAULT_PRESENCE, name
        assert cp.measure_default(name) == row[0]
        assert (cp.default_presence_words(name) is None) == (row[1] is None)
    assert set(cp.PAIR_MEASURES) == {"seat.blocks_unrecorded_by_other", "game.drift_first", "game.drift_second",
                                     "game.drift_sum"}
    assert icm.ICM_FIELDS["gclk"][cp.GCLK_PAIRS_AT] == "pairs"
    core = open(os.path.join(os.path.dirname(cp.__file__), "..", "..", "plugin", "SeatEvidenceCore.cs"),
                encoding="utf-8").read()
    assert "if (n < 2) return new long[] { 0, n, 0 };" in core and cp.SEAT_DRIFT_POINTS_AT == 1
    rule = _Rule(id="r0000000e", scope="game", when=_cmp("seat.blocks_unrecorded_by_other", "gt", 0),
                 show=[("b", _m("seat.blocks_unrecorded_by_other")), ("c", _m("seat.cadence_interval_median"))])
    doc = {m["name"]: m for m in cp.rule_doc(rule)["measures"]}
    assert doc["seat.blocks_unrecorded_by_other"]["default_measured_when"] == \
        cp.DEFAULT_PRESENCE["seat_pair_blocks"][0]
    assert doc["seat.cadence_interval_median"]["default_measured_when"] is None


def test_rx_b2_pair_of_takes_only_the_two_records_received_before_the_finding():
    import datetime as dt
    t = dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc)
    a = {"seat": PA, "other": PB, "rat": t, "ptext": json.dumps(_seat_rec())}
    b = {"seat": PB, "other": PA, "rat": t, "ptext": json.dumps(_seat_rec(sent=2))}
    assert cp.pair_of([a, b], t) == [_seat_rec(), _seat_rec(sent=2)]
    late = dict(b, rat=t + dt.timedelta(seconds=1))
    assert cp.pair_of([a, late], t) is None                  # received after the evaluation: not what it read
    assert cp.pair_of([a, dict(a)], t) is None               # one seat twice
    assert cp.pair_of([a], t) is None
    assert cp.pair_of([a, dict(b, ptext="[1]")], t) is None
    assert cp.pair_of([a, b], None) is None


def test_rx_b2_a_seat_finding_reads_its_pair_through_the_orders():
    rule = _Rule(id="r0000000f", scope="game", when=_cmp("seat.blocks_unrecorded_by_other", "gt", 0),
                 show=[("b", _m("seat.blocks_unrecorded_by_other"))])
    row = _row(rule.id, {"items": [{"b": 0}]})
    row.update(scope="game", domain="seat", dedup_key="cdbk|%s|%s" % (PA, PB))
    assert cp._pair_wanted(row, {rule.id: rule}) == ("cdbk", PA, PB)
    orders = cp._Orders()
    orders.pair[int(row["id"])] = [_seat_rec(), _seat_rec()]
    it = cp.finding_item(row, {rule.id: rule}, _RS([rule]), orders=orders)
    assert _num(it, "b")["state"] == "measured" and _num(it, "b")["value"] == 0
    orders.pair[int(row["id"])] = None
    it = cp.finding_item(row, {rule.id: rule}, _RS([rule]), orders=orders)
    assert _num(it, "b")["state"] == "no_data"
    # an identity finding, or one whose check shows no pair measure, is not read
    assert cp._pair_wanted(dict(row, dedup_key="identity cdbk|%s|%s" % (PA, PB)), {rule.id: rule}) is None
    assert cp._pair_wanted(dict(row, domain="combat"), {rule.id: rule}) is None         # another lane's row
    other = _Rule(id=rule.id, scope="game", when=_cmp("seat.decided_hits", "gt", 0),
                  show=[("h", _m("seat.decided_hits"))])
    assert cp._pair_wanted(row, {rule.id: other}) is None


def test_rx_b3_a_capped_measure_without_its_record_is_no_data_unless_its_value_shows_the_cover():
    owners = "ic.seat.hp_owner_names"
    assert cp.measure_value(owners, ["com.example.a"]) == (None, "no_data", None, False, None)
    assert cp.measure_value("ic.seat.asm_origin_other", 3)[:2] == (None, "no_data")
    assert cp.measure_value("ic.seat.rpc_total", 9)[:2] == (None, "no_data")
    assert cp.measure_value("ic.seat.ldir_plugins_files", 5)[:2] == (None, "no_data")
    # the value itself shows the cap was reached, or is the count of a list no budget trims
    assert cp.measure_value("ic.seat.ldir_plugins_files", 512)[:2] == (512, "at_cap")
    assert cp.measure_value("ic.seat.chk_runs", 3)[:2] == (3, "measured")
    assert cp.measure_value("ic.seat.plug_names", ["com.example.a"])[:2] == (["com.example.a"], "measured")
    # a derived value keeps its value; its inputs' cover is unknown
    assert cp.measure_value("ic.seat.cad_step_ratio", 1.5) == (1.5, "measured", 360, False, "no_data")
    # a measure no stored record keeps a list for is read as before
    assert cp.measure_value("b4.hand.dup", 2)[:2] == (2, "at_cap")
    # with the record the list decides
    assert cp.measure_value(owners, ["com.example.a"], {"hp": [[1]], "omit": {"hp": 0}})[:2] == (
        ["com.example.a"], "measured")
    # a plugin check whose owner names have no identified record says no "including"
    rule = _identity(_any_outside(owners, []), show=[("owners", _m(owners))])
    it = _item(rule, {"items": [{"owners": ["com.example.x"]}]})
    assert _num(it, "owners")["state"] == "no_data" and "including" not in (it["sentence"] or "")


def test_rx_b4_the_stored_z_decides_only_when_it_is_a_finite_number():
    # 1 of 3 against a stored 0.333: within half a unit of its last digit, the counts cannot tell
    assert cp.binomial_direction(1, 3, 0.333, -2.0) == -1
    assert cp.binomial_direction(1, 3, 0.333, 0.0) == 0
    for z in (float("nan"), float("inf"), float("-inf"), None, True, "1"):
        assert cp.binomial_direction(1, 3, 0.333, z) is None, z
        assert cp.binomial_direction(None, None, None, z) is None, z
    # counts that tell a direction still do, with or without a z
    assert cp.binomial_direction(0, 10, 0.5, None) == -1
