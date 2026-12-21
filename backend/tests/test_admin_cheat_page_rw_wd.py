"""Round rw, lane WD6: the filing of a check by bound (method M1), the words of
the measure table by code with a cap and a no-data column (method M2), and the
direction and readability of a binomial item's numbers (V30, V32).

Each test names the review finding or the method it proves. No database. Rules
here are MADE UP; no level of the real private rule store appears in this file.
The six fingerprinted rule files are only READ here (their source text, their
wire layouts), never changed."""

import ast
import asyncio
import inspect
import re
import sys
import textwrap

import admin_cheat_page as cp
import card_measures as card_m
import combat_measures as combat_m
import identity_clock_evidence as ice
import identity_clock_measures as icm
import review_measures as rm
import seat_evidence as se
from test_admin_cheat_page import _cmp, _Rule, _sitting
from test_admin_cheat_page_fix_a import PA, PB, STEAM_A, STEAM_B, _item, _marks, _RS, _row

SIT_DK = "%s|%s|2026-12-18" % (PA, PB)
GCLK = "ic.seat.gclk_rate_ppm"
PLUG = "ic.seat.plug_names"
EX = "b2.cycle.excess"
WHY = "b2.cycle.why"
GAP = _cmp("b2.cycle.gap_first", "lt", 50)


def _m(name):
    return rm.Entry("measure", name)


def _op(name, *args):
    return rm.Entry("operator", name, args=args)


def _in_set(measure, values):
    return ("op", _op("op.in_set", ("a", "expr"), ("set", "list")), [("m", _m(measure)), ("v", list(values))])


def _any_outside(measure, values):
    return ("op", _op("op.ic_any_outside", ("a", "expr"), ("set", "list")),
            [("m", _m(measure)), ("v", list(values))])


def _cmp_expr(expr, rel, level):
    return ("op", _op("op.cmp", ("a", "expr"), ("rel", "rel"), ("b", "expr")), [expr, ("v", rel), ("v", level)])


def _not(node):
    return ("not", node)


def _all(*nodes):
    return ("all", list(nodes))


def _identity(when, *keys, show=(), rid="r0a1b2c3d"):
    return _Rule(id=rid, scope="identity", when=when,
                 show=[(k, _m("ic.seat.index")) for k in keys] + list(show))


def _clock_and_plugin_guard(key="witness", rid="r0c10c4aa"):
    """V10 / W29: a clock rule that requires the recorder's plugin list to hold nothing outside []."""
    return _identity(_all(_cmp(GCLK, "gt", 9), _not(_any_outside(PLUG, []))), key,
                     show=[("plugins", _m(PLUG))], rid=rid)


# -- M1: the probing is gone ---------------------------------------------------------------------

DELETED = ("_absence_kind", "_cmp_holds", "_leaf_test", "_probes", "_decides_nothing", "_conjunction_leaves",
           "_silent_walk", "_filing_walk", "condition_measures", "plugin_condition", "filing_measures",
           "named_side", "measure_side", "CODE_BITS", "_code_conjunction", "_code_walk", "code_cheats",
           "_FOREIGN_PROBE", "_REL_NOT", "_REL_SWAP", "_NO_CONST")


def test_rw_m1_the_condition_probing_is_deleted():
    left = [n for n in DELETED if hasattr(cp, n)]
    assert left == [], left
    # control: the filing itself is still there
    assert callable(cp.rule_cheat) and callable(cp.rule_cheats_read)


def test_rw_m1_several_checks_is_a_cheat_row_of_its_own():
    assert cp.CHEAT_KEYS[-2:] == ("several", "other")
    assert cp.CHEAT_NAME["several"] == "Several checks"
    # control: no measure row is filed under it; it is a filing of rules, not of measures
    assert "several" not in {c for _p, c, _w, _u in cp.MEASURES}


# -- M1: a rule files under one cheat only when every measure it reads is that cheat's ------------

def test_rw_m1_v11_a_guard_beside_the_condition_files_under_several_checks():
    plus_zero = _cmp_expr(("add", ("m", _m(EX)), ("v", 0)), "eq", 0)      # V11: excess + 0 == 0
    for guard in (_cmp(EX, "eq", 0), _in_set(EX, [0]), _not(_cmp(EX, "gt", 0)), plus_zero):
        rule = _Rule(when=_all(GAP, guard))
        assert cp.rule_cheat(rule) == "several", guard
        assert cp.rule_cheats_read(rule) == ["extra_shots", "instant_reload"], guard
    # control: the condition alone files under its one cheat
    assert cp.rule_cheat(_Rule(when=GAP)) == "instant_reload"
    assert cp.rule_cheats_read(_Rule(when=GAP)) == ["instant_reload"]


def test_rw_m1_v38_w38_a_reason_code_files_under_other_checks_whatever_it_admits():
    for when in (_in_set(WHY, [0, 1]), _in_set(WHY, [1, 8]), _cmp(WHY, "eq", 1), _cmp(WHY, "ge", 2)):
        assert cp.rule_cheat(_Rule(when=when)) == "other", when             # W38: [0, 1]; the code is "other"
    rule = _Rule(when=_all(_in_set(WHY, [1, 8]), _cmp(EX, "ge", 0)))         # V38: reason 1 or 8, with excess
    assert cp.rule_cheat(rule) == "several"
    assert cp.rule_cheats_read(rule) == ["extra_shots", "other"]


def test_rw_m1_w30_a_fractional_bound_files_by_its_measure():
    rare = "b4.rar.dev.rare"
    rule = _Rule(scope="card", when=_all(_cmp(rare, "gt", 0), _cmp(rare, "lt", 1)))
    assert cp.rule_cheat(rule) == "card_draw"
    # ruling 2026-12-20: a context measure beside it (a sample count) never files
    both = _Rule(scope="card", when=_all(_cmp(rare, "gt", 0), _cmp("b4.rar.hands", "gt", 3)))
    assert cp.rule_cheat(both) == "card_draw" and cp.rule_cheats_read(both) == ["card_draw"]
    # the draw's expected count is a baseline (context): alone it files under other
    assert cp.rule_cheat(_Rule(scope="card", when=_cmp("b4.rar.exp.rare", "gt", 0))) == "other"


# -- the class column (M1 ruling 2026-12-20: context measures do not file) --------------------------

def test_rw_m1_every_measures_row_has_exactly_one_class():
    rows = [p for p, _c, _w, _u in cp.MEASURES]
    none = [p for p in rows if p not in cp.MEASURE_CONTEXT and p not in cp.MEASURE_EVIDENCE]
    both = [p for p in rows if p in cp.MEASURE_CONTEXT and p in cp.MEASURE_EVIDENCE]
    extra = sorted((cp.MEASURE_CONTEXT | cp.MEASURE_EVIDENCE) - set(rows))
    assert (none, both, extra) == ([], [], [])
    assert len(rows) == len(set(rows)) and len(cp.MEASURE_CONTEXT) + len(cp.MEASURE_EVIDENCE) == len(rows)
    assert {cp.measure_class(p) for p in rows} == {"context", "evidence"}


def test_rw_m1_the_class_column_fails_on_a_row_without_a_class_negative_control(monkeypatch):
    monkeypatch.setattr(cp, "MEASURE_EVIDENCE", cp.MEASURE_EVIDENCE - {EX})
    assert cp.measure_class(EX) is None
    rows = [p for p, _c, _w, _u in cp.MEASURES]
    assert [p for p in rows if p not in cp.MEASURE_CONTEXT and p not in cp.MEASURE_EVIDENCE] == [EX]


def test_rw_m1_a_context_measure_beside_the_evidence_never_files():
    vol = "rec.tot_s.volleys"                       # a sample count: context
    assert cp.measure_class(vol) == "context" and cp.measure_class(EX) == "evidence"
    rule = _Rule(when=_all(GAP, _cmp(vol, "gt", 3), _cmp("b2.cycle.rexp", "gt", 1)))
    assert cp.rule_cheat(rule) == "instant_reload" and cp.rule_cheats_read(rule) == ["instant_reload"]
    # context alone reads no evidence measure: other, with no cheat read
    alone = _Rule(when=_cmp(vol, "gt", 3))
    assert cp.rule_cheat(alone) == "other" and cp.rule_cheats_read(alone) == []
    # a context row tied to a cheat (the hand's size) does not file under that cheat either
    hand = _Rule(scope="card", when=_all(_cmp("b4.hand.n", "gt", 3), _cmp("b2.cycle.gap_first", "lt", 9)))
    assert cp.rule_cheat(hand) == "instant_reload"
    # measure_records still lists every measure the check reads, context ones included
    it = _item(rule, {"items": [{"x": 1}]})
    assert [m["name"] for m in it["measure_records"]] == ["b2.cycle.gap_first", vol, "b2.cycle.rexp"]
    assert [c["key"] for c in it["check"]["cheats_read"]] == ["instant_reload"]


def test_rw_m1_v10_w29_a_plugin_guard_beside_a_clock_names_no_modified_client():
    rule = _clock_and_plugin_guard()
    assert cp.rule_cheat(rule) == "several"
    assert cp.rule_cheats_read(rule) == ["game_speed", "modified_client"]
    it = _item(rule, {"items": [{"witness": 0, "plugins": []}]}, orders={501: [PA, PB]})
    assert it["check"]["cheat"] == "several" and it["check"]["cheat_name"] == "Several checks"
    assert it["check"]["cheats_read"] == [{"key": "game_speed", "name": "Game speed or timing changes"},
                                          {"key": "modified_client", "name": "A modified client or mod"}]
    # the finding's own field (witness, record 0 = A) names B and A as the witness; no plugin statement
    assert _marks(it) == [("p1", False, "witness"), ("p2", True, "marked")]
    assert it["plugin"] is None
    # control: with the same stored item, a clock rule alone files under game speed and names the same players
    clock = _identity(_cmp(GCLK, "gt", 9), "witness")
    plain = _item(clock, {"items": [{"witness": 0}]}, orders={501: [PA, PB]})
    assert plain["check"]["cheat"] == "game_speed" and _marks(plain) == _marks(it)


def test_rw_m1_a_stored_plugin_name_never_marks_a_player():
    rule = _clock_and_plugin_guard()
    foreign = "com.example.madeup.helper"
    it = _item(rule, {"items": [{"witness": 0, "plugins": [foreign]}]}, orders={501: [PA, PB]})
    # the names are shown with the record that holds them; the players named are the finding's own
    assert _marks(it) == [("p1", False, "witness"), ("p2", True, "marked")]
    assert [(b["steam_id"], b["names"]) for b in it["plugin"]["by_player"]] == [(STEAM_A, [foreign])]
    assert it["sentence"].startswith("PlayerA's client had a plugin loaded")


def test_rw_m1_each_measure_says_which_clients_record_it_came_from():
    rule = _clock_and_plugin_guard()
    it = _item(rule, {"items": [{"witness": 0, "plugins": []}]}, orders={501: [PA, PB]})
    a = {"steam_id": STEAM_A, "name": "PlayerA", "side": "p1"}
    assert it["measure_records"] == [
        {"name": GCLK, "words": cp.measure_info(GCLK)[1], "records": [a], "record_words": None},
        {"name": PLUG, "words": cp.measure_info(PLUG)[1], "records": [a], "record_words": None}]
    # control: a measure no record names (a game measure, or an item without its index)
    game = _Rule(scope="game", when=_cmp("game.age_sum_excess", "gt", 9))
    g = _item(game, {"items": [{"x": 1}]})
    assert g["measure_records"] == [{"name": "game.age_sum_excess", "words": cp.measure_info("game.age_sum_excess")[1],
                                     "records": [], "record_words": "record not named"}]
    unindexed = _item(rule, {"items": [{"plugins": []}]}, orders={501: [PA, PB]})
    assert {m["record_words"] for m in unindexed["measure_records"]} == {"record not named"}
    # a point measure pairs one seat's own statement with the other record's view of it
    # (identity_clock_measures.icm_subjects): no one record, though the finding's index names one
    point = "ic.point.inpos_late"
    mixed = _identity(_all(_cmp(GCLK, "gt", 9), _cmp(point, "gt", 9)), "witness")
    m = _item(mixed, {"items": [{"witness": 0}]}, orders={501: [PA, PB]})
    assert [(x["name"], x["records"], x["record_words"]) for x in m["measure_records"]] == [
        (GCLK, [a], None), (point, [], "record not named")]


def test_rw_m1_per_cheat_counts_follow_the_same_filing():
    mixed = _Rule(id="r00000001", when=_all(GAP, _cmp(EX, "eq", 0)))
    one = _Rule(id="r00000002", when=GAP)
    binds = cp.base_binds({mixed.id: mixed, one.id: one})
    assert dict(zip(binds["rids"], binds["cheats"])) == {"r00000001": "several", "r00000002": "instant_reload"}
    doc = cp.rule_doc(mixed)
    assert doc["cheat"] == "several" and [c["key"] for c in doc["cheats_read"]] == ["extra_shots", "instant_reload"]


def test_rw_m1_w31_the_overview_plugin_scan_reads_only_checks_filed_under_modified_client(monkeypatch):
    seen = {}

    async def rows(db, sql, binds):
        seen.update(binds)
        return []

    async def orders(db, rows_, rules_by_id):
        return {}
    monkeypatch.setattr(cp, "_cp_rows", rows)
    monkeypatch.setattr(cp, "seat_orders", orders)
    clock = _clock_and_plugin_guard(rid="r0000000a")
    plug = _identity(_cmp(PLUG, "ne", 0), "seat", show=[("plugins", _m(PLUG))], rid="r0000000b")
    count_only = _identity(_cmp("ic.seat.plug_count", "gt", 0), "seat", rid="r0000000c")    # shows no names
    asyncio.run(cp.overview_plugins(None, _RS([clock, plug, count_only]), None))
    assert seen["rules"] == ["r0000000b"]
    assert cp.plugin_scan_rules({r.id: r for r in (clock, plug, count_only)}) == ["r0000000b"]


# -- V30, V32: the direction of a binomial item --------------------------------------------------

def _binomial():
    rule = _sitting("sitting.binomial_vs_own", successes="side.blocks_successful", trials="side.blocks_activated")
    rule.show = list(rule.show) + [("z", "z")]
    return rule


def _line(item):
    return cp.sitting_sentence(_binomial(), dict({"subject_is_lo": True}, **item), ("PlayerA", "PlayerB"),
                               "2026-12-01")


def test_rw_v30_direction_words_never_disagree_with_the_sign_of_z():
    line = _line({"s": 16666, "t": 50000, "p": 0.3333, "z": -1.2})           # V30: a rounded stored baseline
    assert "more often" not in line and "less often" not in line and "points at" not in line
    assert "were counted against their usual rate" in line
    # control: counts and z that agree keep the direction, and point
    low = _line({"s": 4999, "t": 10000, "p": 0.5, "z": -0.02})
    assert "worked less often than usual" in low and low.endswith("This points at PlayerB's shots, not at PlayerA.")


def test_rw_v30_the_baseline_has_digits_enough_for_its_direction_words():
    line = _line({"s": 3333, "t": 10000, "p": 0.33335, "z": -0.1})
    # 33.33 percent of the day is below 33.335 percent; one digit (33.3) would put it above
    assert "worked less often than usual" in line and "usually about 33.335 percent" in line
    assert "usually about 33.3 percent" not in line
    # control: one digit is kept when one digit already agrees
    assert "usually about 14.0 percent" in _line({"s": 12, "t": 230, "p": 0.14, "z": -3.1})


def test_rw_v32_an_unreadable_stored_number_marks_its_item_and_stops_the_direction():
    rule = _binomial()
    text = '{"items": [{"subject_is_lo": true, "s": %s, "t": 5, "p": 0.5, "z": -1}]}' % ("9" * 4301)
    row = _row(rule.id, None, scope="sitting", dk=SIT_DK, details_text=text)
    it = cp.finding_item(row, {rule.id: rule}, None)
    assert cp.TOO_LARGE_WORDS in it["sentence"] and "points at" not in it["sentence"]
    assert it["unreadable_items"] == [0]
    by_name = {n["name"]: n for n in it["numbers"][0]}
    assert by_name["s"]["unreadable"] is True and by_name["s"]["value"] is None
    assert by_name["z"]["unreadable"] is False and by_name["z"]["value"] == -1
    # control: the same item with a readable count marks nothing and points
    ok = cp.finding_item(_row(rule.id, None, scope="sitting", dk=SIT_DK, details_text=text.replace("9" * 4301, "1")),
                         {rule.id: rule}, None)
    assert ok["unreadable_items"] == [] and "points at" in ok["sentence"]


# -- M2: the cap and no-data columns, applied by the display --------------------------------------

def test_rw_m2_a_no_data_value_is_shown_as_no_data():
    name = "rec.tot_s.gap_minus_rexp_min"
    assert cp.number_words(name, -600001) == {"value": None, "value_words": "no data", "no_data": True,
                                              "cap": None}
    assert cp.number_words(name, 120) == {"value": 120, "value_words": None, "no_data": False, "cap": None}
    rule = _Rule(when=_cmp(name, "gt", 1), show=[("g", _m(name))])
    it = _item(rule, {"items": [{"g": -600001}]}, scope="game")
    n = it["numbers"][0][0]
    assert (n["value"], n["value_words"], n["no_data"]) == (None, "no data", True)


def test_rw_m2_a_value_at_its_lists_cap_is_shown_as_at_least():
    assert cp.number_words("ic.seat.plug_count", 16)["value_words"] == "at least 16 (list kept at most 16)"
    assert cp.number_words("ic.seat.plug_count", 15)["value_words"] is None                     # below the cap
    names = ["n%d" % i for i in range(16)]
    assert cp.number_words(PLUG, names)["value_words"] == "at least 16 names (list kept at most 16)"
    assert cp.number_words(PLUG, names[:3])["value_words"] is None
    # a sum over a kept list is a lower bound at every value
    assert cp.number_words("ic.seat.rpc_total", 5)["value_words"] == "at least 5 (summed over a list kept at most 64)"
    assert cp.number_words("ic.seat.rpc_total", 5)["cap"] == 64
    # control: a measure with neither column
    assert cp.number_words("b1.react.first", 16) == {"value": 16, "value_words": None, "no_data": False, "cap": None}


def test_rw_m2_the_rule_doc_carries_both_columns():
    rule = _Rule(scope="identity", when=_all(_cmp("ic.seat.plug_count", "gt", 0),
                                              _cmp("rec.tot_s.gap_minus_rexp_min", "lt", 5)))
    got = {m["name"]: (m["cap"], m["sentinel"]) for m in cp.rule_doc(rule)["measures"]}
    assert got == {"ic.seat.plug_count": ({"max": 16, "form": "count"}, None),
                   "rec.tot_s.gap_minus_rexp_min": (None, -600001)}


# -- M2: a test reads each measure's code for literal sentinels and bounded lists -----------------

def _strings(src):
    return {n.value for n in ast.walk(ast.parse(textwrap.dedent(src)))
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _calls(src, names=("len", "sum")):
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in names
               for n in ast.walk(ast.parse(textwrap.dedent(src))))


def _source(fn):
    """The reader's own source and that of every function of its module it calls by name (one level)."""
    mod = sys.modules[fn.__module__]
    own = textwrap.dedent(inspect.getsource(fn))
    out = [own]
    for n in ast.walk(ast.parse(own)):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            h = getattr(mod, n.func.id, None)
            if inspect.isfunction(h) and h.__module__ == mod.__name__ and h is not fn:
                out.append(textwrap.dedent(inspect.getsource(h)))
    return "\n".join(out)


def _closure(check):
    return inspect.getclosurevars(check).nonlocals


def _is_list(check):
    nl = _closure(check)
    return "entry" in nl and "cap" in nl


def _list_caps(spec, fields):
    """{key: cap} of a record layout's top-level lists, and {(key, field): cap} of the lists inside its
    fixed arrays and list entries, read from the layout's own check functions."""
    top, inner = {}, {}
    for key, check in spec:
        nl = _closure(check)
        if _is_list(check):
            top[key] = nl["cap"]
            parts = _closure(nl["entry"]).get("parts", ())
        else:
            parts = nl.get("parts", ())
        for i, p in enumerate(parts):
            if callable(p) and _is_list(p) and key in fields and i < len(fields[key]):
                inner[(key, fields[key][i])] = _closure(p)["cap"]
    return top, inner


def _combat_sentinels():
    keys = {k: v for k, v in combat_m.W.items() if k.endswith("_none") and isinstance(v, int)}
    keys.update({k: v for k, v in combat_m.WA.items()
                 if k.endswith(("_none", "_unknown", "_unkeyed")) and isinstance(v, int)})
    return keys


def _needs(name, fn, data):
    """(sentinels, caps, takes_len_or_sum) the reader's code shows for measure `name`."""
    sentinels, caps = set(), set()
    module = fn.__module__
    src = _source(fn)
    strings = _strings(src)
    if module == "combat_measures":
        sk = _combat_sentinels()
        field = (data or {}).get("field")
        if field is not None:
            sub, key, clock = field
            spec = combat_m.SPEC.get(sub)
            if not clock and spec is not None and spec[0] == "row":
                for f in spec[1]:
                    if f[0] == key and f[1] in sk.values() and f[1] < 0:
                        sentinels.add(f[1])
            return sentinels, caps, False
        for n in ast.walk(ast.parse(textwrap.dedent(src))):
            if isinstance(n, ast.Subscript) and isinstance(n.value, ast.Name) and n.value.id in ("W", "WA") \
                    and isinstance(n.slice, ast.Constant) and n.slice.value in sk:
                sentinels.add(sk[n.slice.value])
            if isinstance(n, ast.Name) and n.id.isupper() and n.id.endswith(("_UNKNOWN", "_NONE")):
                v = getattr(combat_m, n.id, None)
                if isinstance(v, int) and v in sk.values():
                    sentinels.add(v)
    elif module in ("identity_clock_measures", "review_measures"):
        spec, fields = ((ice.RECORD_SPEC, icm.ICM_FIELDS) if module == "identity_clock_measures"
                        else (se.RECORD_SPEC, {}))
        top, inner = _list_caps(spec, fields)
        caps |= {c for k, c in top.items() if k in strings}
        caps |= {c for (k, f), c in inner.items() if k in strings and f in strings}
    return sentinels, caps, _calls(src)


_CARD_ROW = re.compile(r'(?:row|prow)\["(b4\.[\w.]+)"\]\s*=\s*(.+)|^\s*"(b4\.[\w.]+)":\s*(.+)$')


def _card_needs():
    """{name: (sentinels, caps, takes_len_or_sum)} of every card row whose value is written on one line of
    card_measures' row builders (the card readers are one generic function over the built rows)."""
    out = {}
    caps = card_m.W["caps"]
    for line in inspect.getsource(card_m).split("\n"):
        mt = _CARD_ROW.search(line)
        if not mt:
            continue
        name, expr = (mt.group(1), mt.group(2)) if mt.group(1) else (mt.group(3), mt.group(4))
        if name not in rm.REGISTRY:
            continue
        sent = {card_m.W["pk_none"]} if 'W["pk_none"]' in expr else set()
        if 'GEN["unknown"]' in expr:
            sent.add(card_m.GEN["unknown"])
        listed = {c for k, c in caps.items() if re.search(r"\b%s\b" % re.escape(k), expr)}
        takes = "len(" in expr or "sum(" in expr
        old = out.get(name, (set(), set(), False))
        out[name] = (old[0] | sent, old[1] | (listed if takes else set()), old[2] or takes)
    return out


def _all_needs():
    out = {}
    for name, e in rm.REGISTRY.items():
        if e.kind != "measure" or not e.impl or not callable(e.impl[0]):
            continue
        fn = e.impl[0]
        if fn.__module__ not in ("combat_measures", "identity_clock_measures", "review_measures"):
            continue
        out[name] = _needs(name, fn, e.data)
    out.update(_card_needs())
    return out


def _missing(needs, cap_col, sent_col, sent_read, uncapped):
    """The rows the code shows a column for that the table lacks."""
    bad = []
    for name, (sentinels, caps, takes) in sorted(needs.items()):
        for s in sorted(sentinels):
            if sent_col.get(name) != s and name not in sent_read:
                bad.append("%s: no-data value %s has no SENTINEL row" % (name, s))
        got = cap_col.get(name)
        if caps and name not in uncapped and (got is None or got[0] not in caps):
            bad.append("%s: kept at most %s, CAP row %r" % (name, sorted(caps), got))
        elif takes and not caps and got is None and name not in uncapped:
            bad.append("%s: counts or sums, neither CAP nor UNCAPPED row" % name)
    return bad


def test_rw_m2_every_measure_whose_code_writes_a_no_data_value_or_reads_a_kept_list_has_its_column():
    needs = _all_needs()
    assert len(needs) > 300
    # the reading finds what its literal sources say (the classes of the WORDS lines)
    assert needs["rec.tot_s.gap_minus_rexp_min"][0] == {-600001}
    assert 16 in needs["ic.seat.plug_count"][1] and 64 in needs["ic.seat.rpc_total"][1]
    assert 16 in needs["ic.seat.hp_all_owner_names"][1] and 160 in needs["seat.blocks_unrecorded_by_other"][1]
    bad = _missing(needs, cp.MEASURE_CAP, cp.MEASURE_SENTINEL, cp.MEASURE_SENTINEL_READ, cp.MEASURE_UNCAPPED)
    assert bad == [], "\n".join(bad)
    # every column row names a registered measure
    for col in (cp.MEASURE_CAP, cp.MEASURE_SENTINEL, cp.MEASURE_SENTINEL_READ, cp.MEASURE_UNCAPPED):
        assert [n for n in col if n not in rm.REGISTRY] == []


def test_rw_m2_the_column_reading_fails_on_a_row_without_its_column_negative_control():
    needs = _all_needs()
    cap = dict(cp.MEASURE_CAP)
    del cap["ic.seat.plug_count"]
    assert _missing(needs, cap, cp.MEASURE_SENTINEL, cp.MEASURE_SENTINEL_READ, cp.MEASURE_UNCAPPED) == [
        "ic.seat.plug_count: kept at most [16], CAP row None"]
    sent = dict(cp.MEASURE_SENTINEL)
    del sent["rec.tot_o.gap_minus_rexp_min"]
    assert _missing(needs, cp.MEASURE_CAP, sent, cp.MEASURE_SENTINEL_READ, cp.MEASURE_UNCAPPED) == [
        "rec.tot_o.gap_minus_rexp_min: no-data value -600001 has no SENTINEL row"]
    # a made-up reader of a kept list is found by the same reading
    fake = {"x.fake": _needs("x.fake", icm.icm_plug_count, None)}
    assert _missing(fake, {}, {}, {}, {}) == ["x.fake: kept at most [16], CAP row None"]


# -- M2: the rows the WORDS lines, V44 and W37 name say what their code computes --------------------

WORDS_ROWS = [
    # (row, words that must stand, words that must be gone)
    ("b4.hand.spo", "created-card list", "in number or order"),                             # W40 :338
    ("b4.ph.notdone", "except the last phase of a record that states a cut game", None),    # W41 :355
    ("rec.tot_s.why_in_reload", "after the magazine ran out", None),                         # W43 :179
    ("rec.tot_o.why_in_reload", "after the magazine ran out", None),
    ("b2.refill.d_st_end", "a point's end can close", "the moment a reload ended"),           # W44 :471
    ("b3.tb.gap", "next recorded flight, new direction or not", "to the bullet's new direction"),   # W45 :508
    ("b3.tb.min_gap", "next recorded flight, new direction or not", "to the bullet's new direction"),
    ("b3.bounce.meas_gap", "next recorded flight", "to the bullet's new direction"),
    ("rec.p3n.hits_checked", "the comparison run or not", "whose bullet was compared"),       # W46 :612
    ("ic.seat.ldir_plugins_files", "DLL files", None),                                         # W47 :702
    ("ic.seat.ldir_patchers_files", "DLL files", None),
    ("ic.seat.plug_count", "the record's list of loaded plugins", "beside the mod"),           # W48 :680
    ("ic.seat.plug_names", "the record's list of loaded plugins", "beside the mod"),
    ("ic.seat.hp_all_owner_names", "the record's list of code", "all code"),                   # W49 :712
    ("ic.seat.rpc_total", "summed over the record's list of call names", None),               # W50 :714
    ("ic.seat.tdg_unexplained_share", "from the check's cut bin up", "does not explain"),      # W51 :727
    ("ic.point.seen_dist_start", "at the first update of the point the other game received", "at a point's start"),
    ("ic.point.wall_minus_game", "from release to the end of a point", "the length of a point"),   # W53 :795
    ("seat.blocks_unrecorded_by_other", "in flight at this player's last stamp", "the game's last moments"),  # V44
    ("b3.counts", "counters about the other player's bullets", "the counts of bullets"),       # W37 :519
]


def test_rw_m2_each_named_row_says_what_its_code_computes():
    for name, stand, gone in WORDS_ROWS:
        w = cp.measure_info(name)[1]
        assert stand in w, (name, w)
        assert gone is None or gone not in w, (name, w)
        assert w == w.strip() and len(w) <= 120 and not w.endswith("."), (name, len(w))
        assert not any(c in w for c in "_{}|<>"), name


def test_rw_m2_the_cap_and_no_data_classes_left_the_prose():
    # the cap and the no-data value are columns, never words of a row
    for name in list(cp.MEASURE_CAP) + list(cp.MEASURE_SENTINEL):
        w = cp.measure_info(name)[1] or ""
        assert "at most" not in w and "no data" not in w and "600001" not in w, name
