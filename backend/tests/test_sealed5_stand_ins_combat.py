"""Combat measures: a number the client writes where it had nothing to read
answers None, and a real reading beside it answers as before."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_measures as rm  # noqa: E402


def read(name, owner, meas=None):
    entry = rm.REGISTRY[name]
    view = cm.pair_view(fx.records(owner, meas))
    return [entry.impl[0](c, None) for c in cm.combat_subjects(view)[entry.subject]]


def _with(key, **fields):
    rec = fx.empty_record()
    for f, v in fields.items():
        rec[key][cm.IX[key][f]] = v
    return rec


@pytest.mark.parametrize("key", ["tot_s", "tot_o"])
def test_a_magazine_never_emptied_has_no_gap(key):
    name = "rec.%s.gap_minus_rexp_min" % key
    assert read(name, _with(key, gap_minus_rexp_min=-600001)) == [None]
    assert read(name, _with(key, gap_minus_rexp_min=-600000)) == [-600000]
    assert read(name, _with(key, gap_minus_rexp_min=0)) == [0]


@pytest.mark.parametrize("key,field", [
    ("tot_s", "atk_msg"), ("tot_o", "emit"), ("tot_o", "gate"), ("tot_o", "why_gate_reloading"),
    ("b5_tot", "own_gaps_below_cd")])
def test_a_count_the_client_never_makes_is_not_known(key, field):
    name = "rec.%s.%s" % (key, field)
    assert read(name, fx.empty_record()) == [None]
    assert read(name, _with(key, **{field: 4})) == [4]           # any other value goes out as stored


@pytest.mark.parametrize("name", ["rec.tot_s.emit", "rec.tot_s.gate", "rec.tot_o.atk_msg",
                                  "rec.tot_s.why_gate_reloading", "rec.tot_o.why_short_gap"])
def test_the_counts_beside_them_still_read_nought(name):
    assert read(name, fx.empty_record()) == [0]


def test_the_view_compares_no_gap_that_is_a_stand_in():
    owner, meas = fx.empty_record(), fx.empty_record()

    def diff():
        d = cm.pair_view(fx.records(owner, meas))["directions"][0]
        return d["totals"]["diff"]["d_gap_minus_rexp_min"], "totals" in d["differs_by"]
    assert diff()[0] is None
    owner["tot_s"][cm.TOT["gap_minus_rexp_min"]] = 70
    assert diff() == (None, True)                                # still said to differ
    meas["tot_o"][cm.TOT["gap_minus_rexp_min"]] = 30
    assert diff() == (40, True)


def _block(open_s=None, open_c=50, tb=7000, press=-10):
    """A block without a wait, pressed `press` against its message and opened with the press."""
    open_s = press if open_s is None else open_s
    victim, shooter = fx.empty_record(), fx.empty_record()
    victim["caps"] = fx.CAPS_ALL                                 # the deaths were collected, and there were none
    victim["b5_s"] = [fx.named_row("b5_s", tb=tb, kind=1, ord=0, press=press, open=open_s, len=300,
                                   len_g=300, cd=1000, gap_prev=-1, fr=17)]
    shooter["b5_o"] = [fx.named_row("b5_o", tb=tb, kind=1, ord=0, ta=60, open_c=open_c, started=1,
                                    len_c=300, len_cg=300, o_pred=0, cd_c=1000, gap_prev_s=-1, fr=16)]
    victim["tb"], shooter["tb"] = [fx.point()], [fx.point()]     # the point the block lies in
    return victim, shooter


PAIR = ("b5.pair.d_open", "b5.pair.d_pred_lo", "b5.pair.d_pred_hi")


def test_a_block_that_never_opened_has_no_opening_to_compare():
    assert None not in [read(n, *_block())[0] for n in PAIR]     # control
    assert [read(n, *_block(open_s=600000))[0] for n in PAIR] == [None, None, None]


def test_a_copy_that_never_started_the_block_leaves_the_prediction_alone():
    got = [read(n, *_block(open_c=600000))[0] for n in PAIR]
    assert got[0] is None and got[1:] == [read(n, *_block())[0] for n in PAIR[1:]]


def test_a_press_that_was_never_sent_is_not_known():
    assert read("b5.ctl.press", *_block(press=-40)) == [-40]
    assert read("b5.ctl.press", *_block(open_s=600000, tb=0, press=0)) == [None]
    assert read("b5.ctl.press", *_block(press=0)) == [0]         # its block opened and was sent: a real nought


def test_a_message_beside_a_press_that_opened_no_block_is_not_known_as_its_own():
    """The client writes the player's next block message beside a press, also beside one that opened no block."""
    assert [read("b5.ctl.press", *_block(open_s=600000, press=n)) for n in (0, -40)] == [[None], [None]]
    assert [read("b5.ctl.press", *_block(press=n)) for n in (0, -40)] == [[0], [-40]]        # control: it opened


def test_a_window_that_never_closed_counted_no_frame():
    victim, shooter = _block()
    assert read("b5.ctl.fr", victim, shooter) == [17]
    victim["b5_s"][0][cm.IX["b5_s"]["fr"]] = 0
    assert read("b5.ctl.fr", victim, shooter) == [None]


@pytest.mark.parametrize("stored,said", [(10, 10), (-5, -5), (0, 0), (600000, None)])
def test_a_hit_without_a_predicted_block_has_no_time_since_it(stored, said):
    victim, shooter = fx.empty_record(), fx.empty_record()
    victim["b5_c"] = [fx.named_row("b5_c", pid=9, s_init=100, cord=0, tc=1500, since_c=40, own_since=-2)]
    shooter["b5_h"] = [fx.named_row("b5_h", path=0, stamp=1530, pid=9, s_init=100, cord=0, ord=0,
                                    since_ms=30, pred_since=stored)]
    assert read("b5.contact.pred_since", victim, shooter) == [said]


def _played_at(pt, listed, left_out):
    """The four shots of the shared pair (a magazine of three) fired at the point `pt`; each seat's list of the gun's
    states holds one for each point of `listed`, and `left_out` more are not in it."""
    pair = fx.a24_pair()
    for rec, side in zip(pair, "so"):
        rec["sh_" + side][0][0][cm.HDR["pt"]] = pt
        rec["gun_" + side] = [fx.gun(pt=p) for p in listed]
        rec["omit"]["gun_" + side] = left_out
    return pair


# What a cycle answers by its gun's state, the owner's account first and the other seat's second.
BY_STATE = {"b2.cycle.mag_plus_regen": [3, 3], "b2.cycle.rexp": [1500, 1500], "b2.cycle.excess": [1, 1],
            "b2.cycle.why": [fx.A24_WHY_OWN, fx.A24_WHY_COPY], "b2.cycle.gap_first": [200, 200],
            "b2.cycle.in_rl": [1, 1], "b2.cycle.tail": [0, 0]}


@pytest.mark.parametrize("pt,left_out,known", [
    (4, 2, True), (9, 2, True), (10, 1, False), (98, 1, False), (10, 0, True), (98, 0, True)])
def test_behind_a_cut_list_of_gun_states_a_cycle_has_no_magazine(pt, left_out, known):
    """The states of the points 0 to 9 are listed. With others left out they came later, and the last one listed says
    nothing about a point behind it: four shots are not more than a magazine nobody knows."""
    pair = _played_at(pt, range(10), left_out)
    assert {n: read(n, *pair) for n in BY_STATE} == (BY_STATE if known else {n: [None, None] for n in BY_STATE})
    assert read("b2.cycle.units", *pair) == [4, 4]               # what the shots themselves say stays
    case = [(d["case"], d["cycles"][0]["not_run"]) for d in cm.pair_view(fx.records(*pair))["directions"] if d["cycles"]]
    assert case == [("both_agree", None) if known else ("not_run", "no_stat_block")]


def test_the_last_number_of_a_point_is_the_layouts():
    """Every point number of a record ends at the same one: the client counts a room's points on and writes no higher."""
    ends = {f[2] for f in cm.SPEC["sh_s"][3] + cm.SPEC["sh_o"][3] if f[0] == "pt"}
    ends |= {f[2] for key, spec in cm.W["spec"] for f in cm._fields(spec) if f[0] == "pt"}
    assert ends == {cm.POINT_LAST} == {99}


@pytest.mark.parametrize("listed", [range(10), (0, 99)], ids=["listed-before-it", "listed-with-it"])
def test_a_cycle_at_the_last_point_number_has_no_magazine(listed):
    """A cycle with this number is of that point or of any later one, and so is an entry of the gun's list: neither
    account knows which of the states was in force, with no entry left out."""
    pair = _played_at(99, listed, 0)
    assert {n: read(n, *pair) for n in BY_STATE} == {n: [None, None] for n in BY_STATE}
    assert read("b2.cycle.units", *pair) == [4, 4]
    case = [(d["case"], d["cycles"][0]["not_run"]) for d in cm.pair_view(fx.records(*pair))["directions"] if d["cycles"]]
    assert case == [("not_run", "no_stat_block")]
    assert {n: read(n, *_played_at(98, listed, 0)) for n in BY_STATE} == BY_STATE       # control: a point of its own


def test_an_entry_with_the_last_point_number_is_not_compared():
    owner, meas = _played_at(0, (0, 98, 99), 0)
    assert read("b2.stat.self.mag", owner, meas) == read("b2.stat.meas.mag", owner, meas) == [3, 3, None]
    assert read("b2.stat.d_mag", owner, meas) == [0, 0, None]


def test_the_points_behind_the_last_number_are_rows_of_their_own():
    rec = fx.empty_record()
    rec["tb"] = [fx.point(pt, slow=n) for n, pt in enumerate((98, 99, 99, 99))]
    assert read("tb.point.slow", rec) == [0, 1, 2, 3]


def _beside(pair):
    """What the page shows beside the pair's one cycle: whether each seat's gun state and point are known."""
    (row,) = [d["cycles"][0] for d in cm.pair_view(fx.records(*pair))["directions"] if d["cycles"]]
    return [row[k][acct] is not None for k in ("stat", "time") for acct in ("self", "meas")]


def test_the_state_and_the_point_beside_a_cycle_are_those_of_its_point():
    """Each seat's gun state asks its own list, and a number that names no single point has neither state nor point."""
    def pair(pt, cut=None):
        out = _played_at(pt, range(10), 0)
        for rec, key in zip(out, ("gun_s", "gun_o")):
            rec["tb"] = [fx.point(p) for p in (10, 99)]
            rec["omit"][key] = int(cut == key)
        return out
    assert _beside(pair(10)) == [True] * 4
    assert _beside(pair(10, "gun_s")) == [False, True, True, True]
    assert _beside(pair(10, "gun_o")) == [True, False, True, True]
    assert _beside(pair(99)) == [False] * 4


def test_each_accounts_cycle_asks_its_own_list_of_gun_states():
    owner, meas = _played_at(10, range(10), 0)
    meas["omit"]["gun_o"] = 1
    assert {n: read(n, owner, meas) for n in BY_STATE} == {n: [v[0], None] for n, v in BY_STATE.items()}


@pytest.mark.parametrize("cut,whole", [("meas", "self"), ("self", "meas")])
def test_a_state_behind_a_cut_list_is_not_compared(cut, whole):
    owner, meas = _played_at(0, range(4), 0)
    rec, key = {"self": (owner, "gun_s"), "meas": (meas, "gun_o")}[cut]
    rec[key] = rec[key][:2]
    assert read("b2.stat.%s.mag" % cut, owner, meas) == [3] * 4  # whole: the second state is still in force
    assert read("b2.stat.d_mag", owner, meas) == [0] * 4
    rec["omit"][key] = 2
    assert read("b2.stat.%s.mag" % cut, owner, meas) == [3, 3, None, None]
    assert read("b2.stat.d_mag", owner, meas) == [0, 0, None, None]
    assert read("b2.stat.%s.mag" % whole, owner, meas) == [3] * 4
    (stat,) = [d["stat"] for d in cm.pair_view(fx.records(owner, meas))["directions"] if d["stat"]]
    assert [st["not_run"] for st in stat] == [None, None, "no_stat_block", "no_stat_block"]


def test_a_reaction_without_an_aim_has_no_error():
    rec = fx.empty_record()
    err = cm.IX["rx_s"]["err"]
    rec["rx_s"] = [[0, 1, 2, 3], [0, 1, 2, 3]]
    rec["rx_s"][0][err], rec["rx_s"][1][err] = 3141, 3142
    fx.third(fx.amend(rec))                                       # read only at the sampler's one pace
    assert read("b1.react.err", rec) == [3141, None]


def test_a_game_without_a_counted_frame_has_no_frame_time():
    rec = fx.empty_record()
    assert read("rec.frame_p50_us", rec) == [16667]
    rec["frame_p50_us"] = 0
    assert read("rec.frame_p50_us", rec) == [None]
    rec["tb"] = [fx.point(0), fx.point(1, frames=0, dt_med_us=0, dt_max_us=0)]
    assert read("tb.point.dt_med_us", rec) == [16667, None]
    assert read("tb.point.dt_max_us", rec) == [21000, None]


def test_a_list_that_was_not_collected_has_no_count():
    rec = fx.empty_record()
    whole = fx.empty_record()
    whole["caps"] = fx.CAPS_ALL
    for name in ("rec.r_tot.push_own", "rec.r_tot.death_own", "rec.omitted.push_s", "rec.omitted.ch_s"):
        assert read(name, rec) == [None] and read(name, whole) == [0], name
    assert read("rec.omitted.sh_s", rec) == [0]                  # a list every record collects
    assert read("rec.listed", rec)[0]["push_s"] is None and read("rec.listed", whole)[0]["push_s"] == 0
    assert read("rec.listed", rec)[0]["sh_s"] == 0


def test_the_reaction_counts_need_the_reaction_sampler():
    without, with_ = fx.amend(fx.empty_record(), rx=False), fx.amend(fx.empty_record(), rx=True)
    for f in ("rx_on_s", "rx_on_o", "rx_samples"):
        name = "rec.%s.%s" % (cm.TOTAL_KEY, f)
        assert read(name, without) == [None] and read(name, with_) == [0], name
    assert read("rec.%s.b5_h" % cm.TOTAL_KEY, without) == [0]    # counted in every amended record


def test_sums_over_more_points_than_the_list_holds_are_not_known():
    cap = cm.SPEC["tb"][1]
    for points, said in ((cap, [510]), (cap + 1, [None])):
        rec = _with("tb_tot", game=510, points=points)
        assert read("rec.tb_tot.game", rec) == said
        assert read("rec.tb_tot.points", rec) == [points]


def test_an_aim_set_without_a_sample_has_no_mean():
    fields = [f[0] for f in cm.SPEC["a1sum"][2]]
    rec = fx.empty_record()
    rec["a1sum"][1] = [dict(n=5, mean=-12, sd=30, no_sight=0)[f] for f in fields]
    (got,) = read("rec.a1sum", rec)
    first, second = cm.A1_SETS[:2]
    assert (got[first]["n"], got[first]["mean"], got[first]["sd"]) == (0, None, None)
    assert (got[second]["n"], got[second]["mean"], got[second]["sd"]) == (5, -12, 30)


@pytest.mark.parametrize("stage,lost", [
    ("t_dmg_rcv", ("b5.chain.dmg_transit",)),
    ("t_hp", ("b5.chain.hp_to_frame",)),
    ("t_frame", ("b5.chain.hp_to_frame", "b5.chain.decision_to_screen"))])
def test_a_stage_of_a_hit_that_never_came_has_no_time(stage, lost):
    names = ("b5.chain.msg_transit", "b5.chain.dmg_transit", "b5.chain.hp_to_frame",
             "b5.chain.decision_to_screen")
    victim, shooter = fx.r_sections_pair()
    whole = {n: read(n, victim, shooter)[0] for n in names}
    assert whole == dict(zip(names, (49, 49, 17, 85)))
    victim["ch_s"][0][cm.IX["ch_s"][stage]] = -1
    assert {n: read(n, victim, shooter)[0] for n in names} == \
        {n: None if n in lost else v for n, v in whole.items()}


# -- a record that carries the health of a death (the second amendment) --------------

def _health(rec, *extra):
    rec["caps"] |= cm.CAPS_HEALTH
    for key in cm.DEATH_LISTS:
        rec[key] = [list(r) + list(extra) for r in rec[key]]
    return rec


def test_the_health_fields_have_their_stand_in_in_the_same_table():
    for key in ("bd_s", "bd_o"):
        for field in ("hp", "hp_max"):
            assert cm.STAND_INS[key, field] == -2147483648
            assert cm.A2_FIELDS[key][cm.IX_A2[key][field]][1] == -2147483648     # what the wire allows


def test_every_measure_answers_alike_with_and_without_the_health_of_a_death():
    names = [n for n, e in rm.REGISTRY.items()
             if e.kind == "measure" and e.subject in rm.COMBAT_SUBJECTS and n != "rec.caps"]
    assert len(names) > 100
    plain = [fx.amend(r) for r in fx.r_sections_pair()]
    health = [_health(fx.amend(r), -2147483648, 975000, 0, 0) for r in fx.r_sections_pair()]
    for r in health:
        cm.check_record(r)
    assert read("rec.caps", *health) != read("rec.caps", *plain)                 # it is another record
    for n in names:
        assert read(n, *health) == read(n, *plain), n
