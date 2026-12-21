"""Round rw, lane WD6: the filing of a check by bound (method M1), the words of
the measure table by code, and the fixed notes the code of each measure's reader
asks for (method M2, round rz).

Each test names the review finding or the method it proves. No database. Rules
here are MADE UP; no level of the real private rule store appears in this file.
The six fingerprinted rule files are only READ here (their source text, their
wire layouts), never changed."""

import ast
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
from test_admin_cheat_page import _cmp, _Rule
from test_admin_cheat_page_fix_a import PA, PB, STEAM_A, _item, _marks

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
    # round rx: every filing inference is gone too; a check files only by its author's declaration
    gone = [n for n in ("rule_cheat", "rule_cheats_read", "MEASURE_CONTEXT", "MEASURE_EVIDENCE",
                        "measure_class", "number_words", "MEASURE_SENTINEL", "SITTING_FILED_BY",
                        "SITTING_CHEAT", "baseline_words", "_cp_pct") if hasattr(cp, n)]
    assert gone == [], gone
    # control: the declared filing is there
    assert callable(cp.filed_cheat) and callable(cp.declared_cheats)




# -- M1: a rule files under one cheat only when every measure it reads is that cheat's ------------







# -- the class column (M1 ruling 2026-12-20: context measures do not file) --------------------------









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
        {"name": GCLK, "words": cp.measure_info(GCLK)[0], "records": [a], "record_words": None},
        {"name": PLUG, "words": cp.measure_info(PLUG)[0], "records": [a], "record_words": None}]
    # control: a measure no record names (a game measure, or an item without its index)
    game = _Rule(scope="game", when=_cmp("game.age_sum_excess", "gt", 9))
    g = _item(game, {"items": [{"x": 1}]})
    assert g["measure_records"] == [{"name": "game.age_sum_excess", "words": cp.measure_info("game.age_sum_excess")[0],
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


def _card_needs():
    """{name: (sentinels, caps, True)} of every card measure that needs a kept list whole: card_measures' own
    NEEDS names the coverage facts, a kept list among them by its key. A hand's own row of the hands list
    (_HAND alone) is no list it reads."""
    caps = card_m.W["caps"]
    out = {}
    for name, needs in card_m.NEEDS.items():
        lists = set(needs) & set(caps)
        if name.startswith(("b4.hand.", "b4.pick.")) or name == "b4.pair.spawn":
            lists -= {"hd"}
        if name in rm.REGISTRY and not name.startswith("b4.rar."):     # sums over hands already whole
            out[name] = (set(), {caps[k] for k in lists}, bool(lists))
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


# Readers whose code reads a no-data value but never returns it (why, per row).
SENTINEL_READ = {
    "b3.top.mask": "an unscanned mask answers no value",
}
# Readers whose code counts, sums or tests something that is no cut list (why, per row).
NO_LIST = {
    "b1.hist.meas_volleys": "adds a histogram's bins; no value when its set is marked incomplete",
    "b1.hist.self_volleys": "adds a histogram's bins; no value when its set is marked incomplete",
    "b2.refill.owner_only_units": "no value when either record's event list is incomplete",
    "b2.refill.meas_only_units": "no value when either record's event list is incomplete",
    "ic.point.inpos_late": "the length only tests that the rung is inside the recorded ladder",
    "ic.point.input_after_inpos": "the length only tests that the rung is inside the recorded ladder",
    "ic.point.move_after_inpos": "the length only tests that the rung is inside the recorded ladder",
    "ic.point.release_seen_minus_stated": "the length only tests that the rung is inside the recorded ladder",
    "ic.seat.omitted": "adds the record's own counts of entries left out",
    "ic.seat.asm_omitted": "reads the record's own count of entries left out, not the list",
    "ic.seat.tdg_unexplained_share": "the kept bins are every bin there is (the bins' sum is the count)",
}


def _missing(needs, list_note, default_of):
    """The measures whose reader the walk shows a list or a no-data value for, without the note of it."""
    bad = []
    for name, (sentinels, caps, takes) in sorted(needs.items()):
        for s in sorted(sentinels):
            if default_of(name) != s and name not in SENTINEL_READ:
                bad.append("%s: no-data value %s has no default note" % (name, s))
        if (caps or takes) and name not in NO_LIST and list_note(name) is None:
            bad.append("%s: reads a list of at most %s, no list note" % (name, sorted(caps)))
    return bad


def _default_of(name):
    row = cp.MEASURE_NOTE.get(name)
    return row[1][0] if row and row[1] else None


def test_rz_every_measure_whose_reader_reads_a_kept_list_has_a_list_note():
    needs = _all_needs()
    assert len(needs) > 300
    # the walk finds what its literal sources say
    assert needs["rec.tot_s.gap_minus_rexp_min"][0] == {-600001}
    assert 16 in needs["ic.seat.plug_count"][1] and 64 in needs["ic.seat.rpc_total"][1]
    assert 16 in needs["ic.seat.hp_all_owner_names"][1] and 160 in needs["seat.blocks_unrecorded_by_other"][1]
    assert 16 in needs["b4.hand.heldrej"][1] and 40 in needs["b4.rec.hands"][1]        # ry 26
    bad = _missing(needs, cp.list_note, _default_of)
    assert bad == [], "\n".join(bad)
    # each note about an identity list names a cap of the lists its reader reads
    for name, (_s, caps, _t) in needs.items():
        if name.startswith("ic.seat.") and caps and name not in NO_LIST:
            nums = {int(x) for x in re.findall(r"\d+", cp.list_note(name))}
            assert nums & (caps | {512}), (name, caps, cp.list_note(name))
    # every row names a registered measure, or the start of one
    assert [k for k in cp.MEASURE_NOTE if k not in rm.REGISTRY
            and not (k[-1] in "._" and any(n.startswith(k) for n in rm.REGISTRY))] == []


def test_rz_the_walk_names_a_measure_without_its_note_negative_control():
    needs = _all_needs()

    def without(gone):
        return lambda n: None if n == gone else cp.list_note(n)
    assert _missing(needs, without("ic.seat.plug_count"), _default_of) == [
        "ic.seat.plug_count: reads a list of at most [16], no list note"]
    assert len(_missing(needs, without("b4.hand.heldrej"), _default_of)) == 1          # ry 26: the bounded loop
    assert _missing(needs, cp.list_note, lambda n: None if n == "rec.tot_o.gap_minus_rexp_min" else _default_of(n)) == [
        "rec.tot_o.gap_minus_rexp_min: no-data value -600001 has no default note"]


# -- M2: the rows the WORDS lines, V44 and W37 name say what their code computes --------------------

WORDS_ROWS = [
    # (row, words that must stand, words that must be gone)
    ("b4.hand.spo", "created-card list", "in number or order"),                             # W40 :338
    ("b4.ph.notdone", "except the last phase of a record that states a cut game", None),    # W41 :355
    ("rec.tot_s.why_in_reload", "beyond the burst tail the gun allows", "after the magazine ran out"),  # W43 :179
    ("rec.tot_o.why_in_reload", "beyond the burst tail the gun allows", "after the magazine ran out"),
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
    ("seat.blocks_unrecorded_by_other", "latest sent block or received hit", "last stamp"),  # V44
    ("b3.counts", "counters about the other player's bullets", "the counts of bullets"),       # W37 :519
]


def test_rw_m2_each_named_row_says_what_its_code_computes():
    for name, stand, gone in WORDS_ROWS:
        w = cp.measure_info(name)[0]
        assert stand in w, (name, w)
        assert gone is None or gone not in w, (name, w)
        assert w == w.strip() and len(w) <= 120 and not w.endswith("."), (name, len(w))
        assert not any(c in w for c in "_{}|<>"), name


def test_rw_m2_the_cap_and_no_data_classes_left_the_prose():
    # the cap and the no-data value are notes, never words of a row
    for name in cp.MEASURE_NOTE:
        w = cp.measure_info(name)[0] or ""
        assert "at most" not in w and "no data" not in w and "600001" not in w, name
