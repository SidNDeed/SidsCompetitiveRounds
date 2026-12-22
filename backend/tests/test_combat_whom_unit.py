"""Whom the combat measures speak about, held against the code's own structure:
which measure is computed from both players' records is found by moving every
number of each record in turn, not from a list.

No database. Seats, levels and numbers are MADE UP."""

import copy
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402

COMBAT = {name: entry.subject for name, entry in rm.REGISTRY.items()
          if entry.kind == "measure" and entry.subject in cm.ROW_PLAYER}
# what makes a row the same row before and after a number moved
SAME_ROW = ("account", "owner", "seat", "subject", "victim", "measuring_seat", "s0", "tb", "kind", "ord", "pid",
            "s_init", "cord", "stamp")


def word(name):
    return cm.measure_about(COMBAT[name], name)


# -- one row for each word ---------------------------------------------------------------------------

@pytest.mark.parametrize("about,names", [
    ("row", "b2.cycle.units b2.cycle.why b2.stat.self.mag b2.stat.meas.mag b2.refill.self_rl_s b2.refill.meas_rl_s "
            "b2.regen.amt b2.regen.gap_s b1.hist.self_volleys b1.hist.meas_volleys b1.react.first b2.ivl.gmin "
            "tb.point.real tb.point.game tb.point.game_real rec.tb_tot.real rec.tb_tot.game rec.tot_s.units "
            "b5.ctl.press b3.tb.gap b3.tb.min_gap b3.bounce.meas_gap death.boundary.edge rec.r_tot.vchg"),
    ("other", "rec.tot_o.units rec.b5_tot.other_blocks rec.p3n.seen rec.r_tot.death_other"),
    ("open", "b2.stat.d_mag b2.stat.d_rexp b2.stat.fields_differing b2.shot.d_ammo b2.shot.d_first b2.shot.absent "
             "b2.cycle.partner_absent b2.refill.d_rl_g b2.refill.d_rl_r b2.refill.d_st_end b2.refill.owner_only_units "
             "b2.refill.meas_only_units b2.atk.d_count b2.direction.case b2.direction.differs_by b2.totals.d_units "
             "b1.hist.compatible "                                                    # both records
             "tb.point.srv tb.point.srv_real rec.tb_tot.srv b5.ctl.press_after_shot b2.refill.meas_rl_g "
             "b2.refill.meas_rl_r b2.regen.gap_g b2.regen.gap_r "                     # another clock than the player's
             "b3.top.d_perp b3.top.d_along b3.top.ang b3.top.dt b3.top.speed b3.top.mask b3.hm.ratio_pm "
             "b3.hm.packages b3.hm.max_ratio_pm b3.hm.hist b3.counts rec.p3n.sync "   # the recorder's connection
             "b5.contact.since_c b5.push.d_fx b5.chain.msg_transit b5.pair.d_open death.boundary.d_px"),
    ("none", "b2.cycle.account b1.react.account b2.ivl.account rec.caps rec.l_hat rec.omitted.b5_c")])
def test_the_word_of_a_combat_measure(about, names):
    assert set(names.split()) <= set(COMBAT)                         # control: no name is misspelt
    assert {name: word(name) for name in names.split()} == dict.fromkeys(names.split(), about)


def test_every_difference_is_of_both_players_records():
    """A difference is named d_<what>: whatever is added to the layout or to
    the comparison is found here by its name."""
    differences = {name for name in COMBAT if name.split(".")[-1].startswith("d_")}
    fields = [f[0] for f in cm.SPEC["gun_s"][3] if f[0] != "pt"]
    assert len(fields) > 5 and {"b2.stat.d_" + f for f in fields} <= differences       # control
    assert {name: word(name) for name in differences} == dict.fromkeys(differences, "open")


# -- the measures of both records, found by moving them -------------------------------------------------

def whole_pair():
    """One game with something in nearly every list of both records: seat A's
    gun as both seats saw it, a block, a push, a chain, a death and a bounce."""
    first, second = fx.r_sections_pair()
    owner, meas = fx.a24_pair("regen")
    for key in ("gun_s", "sh_s", "cx_s", "tot_s", "tb", "tb_tot"):
        first[key] = owner[key]
    for key in ("gun_o", "sh_o", "cx_o", "tot_o", "tb", "tb_tot"):
        second[key] = meas[key]
    # both seats list the one regeneration, so either of them can move it alone
    ((header, _shots, refills),) = owner["sh_s"]
    ((_header, copies, _none),) = meas["sh_o"]
    second["sh_o"] = [[list(header), copies, copy.deepcopy(refills)]]
    first["b5_s"] = [fx.named_row("b5_s", tb=4000, press=3990, open=4010, len=300, len_g=300, cd=4000, gap_prev=900)]
    second["b5_o"] = [fx.named_row("b5_o", tb=4000, open_c=4020, len_c=300, len_cg=300, o_pred=4005, cd_c=4000,
                                   gap_prev_s=900)]
    first["b5_c"] = [fx.named_row("b5_c", pid=fx.HIT[0], s_init=fx.HIT[1], cord=0, tc=4290, since_c=50, own_since=60)]
    second["b5_h"] = [fx.named_row("b5_h", pid=fx.HIT[0], s_init=fx.HIT[1], cord=0, stamp=4300, since_ms=55,
                                   pred_since=58)]
    return copy.deepcopy(first), copy.deepcopy(second)


def numbers(node, path=()):
    """The place of every whole number of a record."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from numbers(value, path + (key,))
    elif isinstance(node, list):
        for j, value in enumerate(node):
            yield from numbers(value, path + (j,))
    elif type(node) is int:
        yield path


def moved(record, path):
    out = copy.deepcopy(record)
    at = out
    for step in path[:-1]:
        at = at[step]
    at[path[-1]] += 1
    return out


def values(first, second):
    """{(the row, the measure's name): its value} of one game."""
    by_subject = {}
    for name, subject in COMBAT.items():
        by_subject.setdefault(subject, []).append(name)
    out = {}
    for subject, rows in cm.combat_subjects(cm.pair_view(fx.records(first, second))).items():
        for j, ctx in enumerate(rows):
            row = (subject, j) + tuple(str(ctx.row.get(f)) for f in SAME_ROW)
            for name in by_subject.get(subject, ()):
                out[row, name] = rm.REGISTRY[name].impl[0](ctx, None)
    return out


@pytest.fixture(scope="module")
def both():
    """(the names whose value on ONE row moves with a number of either record,
    how many games were judged, how many could not be)."""
    pair = whole_pair()
    before = values(*pair)
    by_record, judged, broken = [set(), set()], 0, 0
    for n, record in enumerate(pair):
        for path in list(numbers(record)):
            game = list(pair)
            game[n] = moved(record, path)
            try:
                after = values(*game)
            except Exception:      # noqa: BLE001 -- a number no stored record can hold; counted
                broken += 1
                continue
            judged += 1
            by_record[n] |= {key for key, value in before.items()
                             if value is not None and after.get(key) is not None and after[key] != value}
    return {name for _row, name in by_record[0] & by_record[1]}, judged, broken


def test_every_measure_that_either_players_record_moves_is_open(both):
    names, judged, broken = both
    assert judged > 100 and judged > 4 * broken                      # control: nearly every number was moved
    assert {"b2.shot.d_ammo", "b2.refill.d_rl_g", "b2.stat.d_mag", "b5.pair.d_open", "b5.push.d_fx",
            "death.boundary.d_px"} <= names                          # control: the search finds them
    assert {name: word(name) for name in names} == dict.fromkeys(names, "open")


# -- whose record a value stands in ----------------------------------------------------------------------

@pytest.mark.parametrize("name,account,relayed", [
    ("rec.tot_o.units", None, True), ("rec.tot_s.units", None, False), ("b3.tb.gap", None, True),
    ("b3.tb.min_gap", None, True), ("b2.stat.meas.mag", None, True), ("b2.stat.self.mag", None, False),
    ("b1.hist.meas_volleys", None, True), ("b1.hist.self_volleys", None, False), ("b3.bounce.meas_gap", None, True),
    ("b2.refill.meas_rl_s", None, True), ("b2.refill.self_rl_s", None, False),
    ("b2.cycle.units", "meas", True), ("b2.cycle.units", "self", False), ("b2.cycle.units", None, False),
    ("b2.regen.gap_s", "meas", True), ("b1.react.first", "meas", True), ("b2.ivl.gmin", "meas", True),
    # a value that names nobody is nobody's, whoever wrote it down
    ("b3.top.d_perp", None, False), ("b2.cycle.account", "meas", False), ("b2.stat.d_mag", None, False),
])
def test_a_value_the_other_player_wrote_down_says_so(name, account, relayed):
    assert cm.measure_relayed(COMBAT[name], name, account) is relayed
    rule = types.SimpleNamespace(scope="combat", subject=COMBAT[name], sitting=None,
                                 when=("op", None, [("m", rm.REGISTRY[name]), ("v", 1)]))
    assert rr.relayed(rule, account) is relayed


ID_CYCLE, ID_TOTAL = "r0000e521", "r0000e522"


def test_a_row_of_either_record_says_for_each_item_which_one(tmp_path):
    """Seat A's cycle as both seats wrote it down: two items about one player."""
    doc = tk.synthetic_doc()
    for rid, subject, name, show in ((ID_CYCLE, "combat.cycle", "b2.cycle.units", [["by", "b2.cycle.account"]]),
                                     (ID_TOTAL, "combat.record", "rec.tot_o.units", [["by", "rec.tot_o.units"]])):
        doc["rules"].append({"id": rid, "scope": "combat", "subject": subject, "effect": "flag", "post": False,
                             "post_since": None, "when": tk.cmp(tk.M(name), "gt", tk.V(3)), "show": show,
                             "line": "synthetic {by}"})
    records = fx.records(*fx.a24_pair())
    store, rev = tk.build_revision(tmp_path, doc, tk.quiet_cases() + [
        {"combat": records, "fire": [ID_CYCLE, ID_TOTAL]}], name="cycle")
    rs = rr.load_dir(os.path.join(store, "rules-" + rev))
    found, _fired, errors = rs.evaluate_combat(records)
    details = {rule.id: det for rule, det in found}
    det = details[ID_CYCLE]
    assert errors == 0 and det["subject_is_lo"] == [True, True]
    assert {it["by"]: far for it, far in zip(det["items"], det["relayed"])} == {"self": False, "meas": True}
    assert rr.relayed_items(rs.rule(ID_CYCLE), det) == det["relayed"]
    # a check whose measures say it for every row stores no list, and one that does not fit is not read
    assert "relayed" not in details[ID_TOTAL] and rr.relayed_items(rs.rule(ID_TOTAL), details[ID_TOTAL]) == [True]
    assert rr.relayed_items(rs.rule(ID_CYCLE), dict(det, relayed=[True])) == [False, False]
    for held in (None, (True, True), {"a": True, "b": True}):
        assert rr.relayed_items(rs.rule(ID_CYCLE), dict(det, relayed=held)) == [False, False]
    assert rr.relayed_items(rs.rule(ID_CYCLE), dict(det, items=[], relayed=[])) == []
