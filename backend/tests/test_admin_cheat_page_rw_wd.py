"""Round rw, lane WD6: the filing of a check by bound (method M1), the words of
the measure table by code (method M2).

Each test names the review finding or the method it proves. No database. Rules
here are MADE UP; no level of the real private rule store appears in this file.
"""

import admin_cheat_page as cp
import review_measures as rm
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
    assert it["sentence"].startswith("PlayerA's client listed these names: ")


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
