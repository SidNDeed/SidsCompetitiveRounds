"""Combat evidence, the third wire amendment: the aim error without the game's own upward term (`a2h`, `a2sum`)
and the source of each block and absorbed bullet (`bsrc`), under caps bit 128. The totals of the same bit
(`a3_tot`) are nought here; what they say is tested in test_sealed5_p14_a3_totals.py.

Every record here is SYNTHETIC. The expected numbers are written in this file and not read from the module.
"""

import hashlib
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)

import combat_evidence as ce  # noqa: E402
import combat_evidence_fixtures as fx  # noqa: E402
import combat_measures as cm  # noqa: E402
import review_guard as guard  # noqa: E402
import review_measures as rm  # noqa: E402

BIT = 128
NEW_KEYS = ("a2h", "a2sum", "bsrc", "a3_tot")
SETS = ("a2s", "a2p", "a2m", "a2n")
FIGURES = ("n", "mean", "sd", "up_mean", "up_sd", "skip")
TOTALS = ("rec.a3_tot.a1m_short", "rec.a3_tot.a1n_short",
          "rec.a3_tot.plain", "rec.a3_tot.plain_turn", "rec.vchg.caused")
SOURCES = ("right", "echo", "charge", "card", "revive",
           "abs_right", "abs_echo", "abs_charge", "abs_card", "abs_revive", "abs_unsure")
NEW_NAMES = (tuple("rec.a2sum.%s.%s" % (s, f) for s in SETS for f in FIGURES)
             + tuple("rec.bsrc." + s for s in SOURCES))

HISTS = [[100 * (row + 1) + b for b in range(16)] for row in range(4)]
SUMMARIES = [[40, -12, 30, 5, 20, 1], [41, 13, 31, -6, 21, 2], [42, -14, 32, 7, 22, 3], [0, 0, 0, 0, 0, 7]]
BLOCKS = [9, 3, 2, 1, 4, 19, 13, 12, 11, 14, 5]


def _aim(rec, **drop):
    """`rec` amended and given the third amendment (in place, returned)."""
    fx.amend(rec, **drop)
    rec["caps"] |= BIT
    rec["a2h"] = [list(r) for r in HISTS]
    rec["a2sum"] = [list(r) for r in SUMMARIES]
    rec["bsrc"] = list(BLOCKS)
    rec["a3_tot"] = [0, 0, 0, 0]
    return rec


def _pair(first=True, second=True):
    """The addendum pair (seat A dies, seat B sees it), each amended, and each with the third amendment as asked."""
    a, b = fx.r_sections_pair()
    return (_aim(a) if first else fx.amend(a)), (_aim(b) if second else fx.amend(b))


def _refused(rec):
    with pytest.raises(cm.Refusal) as e:
        cm.check_record(rec)
    return e.value.field


def _read(name, records, seat=fx.SEAT_A):
    ctx, = [c for c in cm.combat_subjects(cm.pair_view(records))["combat.record"] if c.row["seat"] == str(seat)]
    return rm.REGISTRY[name].impl[0](ctx, None)


def _all_new(records, seat=fx.SEAT_A):
    return {name: _read(name, records, seat) for name in NEW_NAMES}


# -- the bit and the keys -----------------------------------------------------------------

def test_p14_the_bit_needs_the_first_amendments_bit():
    assert (cm.CAPS_AIM_SOURCE, cm.A3_KEYS) == (BIT, NEW_KEYS)
    good = _aim(fx.empty_record())
    assert good["caps"] == 128 | 32 | 16
    cm.check_record(good)
    alone = fx.empty_record()
    alone["caps"] |= BIT
    assert _refused(alone) == "caps"


@pytest.mark.parametrize("caps", (128 | 32, 191, 255))
def test_p14_the_bit_stands_with_and_without_the_health_bit(caps):
    rec = _aim(fx.empty_record())
    rec["caps"] = caps
    cm.check_record(rec)


@pytest.mark.parametrize("caps", (256 | 128 | 32, 256 | 255, 512 | 128 | 32))
def test_p14_a_bit_above_it_is_refused_at_caps(caps):
    rec = _aim(fx.empty_record())
    rec["caps"] = caps
    assert _refused(rec) == "caps"


@pytest.mark.parametrize("key", NEW_KEYS)
def test_p14_the_bit_without_a_key_is_refused_by_that_keys_name(key):
    rec = _aim(fx.empty_record())
    del rec[key]
    assert _refused(rec) == key


@pytest.mark.parametrize("key", NEW_KEYS)
def test_p14_a_key_without_the_bit_is_refused_by_its_name(key):
    amended, plain = fx.amend(fx.empty_record()), fx.empty_record()
    for rec in (amended, plain):
        cm.check_record(rec)
        rec[key] = _aim(fx.empty_record())[key]
        assert _refused(rec) == key


def test_p14_the_keys_stand_last_and_in_order():
    rec = _aim(fx.empty_record())
    assert list(rec)[-7:] == ["drop", "a1_tot", "cost_a1", "a2h", "a2sum", "bsrc", "a3_tot"]
    moved = {k: rec[k] for k in list(rec)[:-4] + ["a2sum", "a2h", "bsrc", "a3_tot"]}
    assert _refused(moved) == "key_order"


def _set(rec, key, path, value):
    place = rec[key]
    for i in path[:-1]:
        place = place[i]
    place[path[-1]] = value


@pytest.mark.parametrize("key, path, low, high", [
    ("a2h", (0, 0), 0, 99999), ("a2h", (3, 15), 0, 99999),
    ("a2sum", (0, 0), 0, 99999), ("a2sum", (1, 1), -3142, 3142), ("a2sum", (2, 2), 0, 3142),
    ("a2sum", (3, 3), -3142, 3142), ("a2sum", (0, 4), 0, 3142), ("a2sum", (3, 5), 0, 99999),
    ("a3_tot", (0,), 0, 99999), ("a3_tot", (1,), 0, 99999), ("a3_tot", (2,), 0, 9999999), ("a3_tot", (3,), 0, 3142),
] + [("bsrc", (i,), 0, 99999) for i in range(11)])
def test_p14_each_value_has_its_bounds(key, path, low, high):
    rec = _aim(fx.empty_record())
    for value in (low, high):
        _set(rec, key, path, value)
        cm.check_record(rec)
    for value in (low - 1, high + 1, True, 1.0, "1", None):
        _set(rec, key, path, value)
        assert _refused(rec) == key, value


@pytest.mark.parametrize("key, change", [
    ("a2h", lambda v: v[:3]), ("a2h", lambda v: v + [v[0]]), ("a2h", lambda v: [v[0][:15]] + v[1:]),
    ("a2h", lambda v: v[:3] + [v[3] + [0]]), ("a2h", lambda v: sum(v, [])), ("a2h", lambda v: None),
    ("a2sum", lambda v: v[:3]), ("a2sum", lambda v: v + [v[0]]), ("a2sum", lambda v: [v[0][:5]] + v[1:]),
    ("a2sum", lambda v: v[:3] + [v[3] + [0]]), ("a2sum", lambda v: {}),
    ("bsrc", lambda v: v[:10]), ("bsrc", lambda v: v + [0]), ("bsrc", lambda v: {"right": 1}),
    ("a3_tot", lambda v: v[:3]), ("a3_tot", lambda v: v + [0]), ("a3_tot", lambda v: {"plain": 1}),
])
def test_p14_each_key_has_its_shape(key, change):
    rec = _aim(fx.empty_record())
    rec[key] = change(rec[key])
    assert _refused(rec) == key


def test_p14_the_shared_field_check_does_not_know_the_bit():
    # a caller that checks one caps value without the four keys keeps its old bound
    assert cm.check_field("caps", 63, True) is True
    assert [cm.check_field("caps", v, True) for v in (64, 128 | 32, 191, 255)] == [False] * 4
    assert cm.check_field("caps", 127, True, True) is True
    assert [cm.check_field("caps", v, True, True) for v in (128 | 32, 255)] == [False] * 2


# -- the bytes ----------------------------------------------------------------------------

def test_p14_the_record_is_written_and_read_back_as_sent():
    for rec in _pair():
        text = cm.budget_record(rec)
        back = json.loads(text)
        assert list(back) == list(rec) and back == rec
        cm.check_record(back)
        assert cm.budget_record(back) == text
        got = ce.parse_record(ce.parse_envelope(fx.envelope(rec, text=text)))
        assert got == rec


# The example HANDBACK.md gives the client builder: these are the last characters of the record.
CLIENT_EXAMPLE = (
    ',"a2h":[[1,1,1,1,0,0,0,0,0,0,0,0,0,0,0,0],[1,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0],'
    '[0,0,1,1,1,0,0,0,0,0,0,0,0,0,0,0],[2,1,0,0,0,0,0,0,0,0,0,0,0,0,0,0]],'
    '"a2sum":[[4,-2,14,-2,14,1],[2,1,5,-1,5,0],[3,20,22,20,22,1],[3,-1,4,-1,4,1]],'
    '"bsrc":[9,3,0,1,0,4,1,0,0,0,1],"a3_tot":[0,1,37,52]}')


def test_p14_the_client_builders_example_is_accepted_as_written():
    rec = fx.amend(fx.empty_record())
    rec["caps"] |= BIT
    text = cm.dumps(rec)[:-1] + CLIENT_EXAMPLE
    got = ce.parse_record(ce.parse_envelope(fx.envelope(json.loads(text), text=text)))
    assert cm.budget_record(got) == text


# The four keys at their widest, written out: 400, 154, 75 and 36 characters.
WIDE_HIST = "[" + ",".join(["99999"] * 16) + "]"
WIDE_SUMMARY = "[99999,-3142,3142,-3142,3142,99999]"
WIDE_TAIL = (',"a2h":[' + ",".join([WIDE_HIST] * 4) + "]"
             + ',"a2sum":[' + ",".join([WIDE_SUMMARY] * 4) + "]"
             + ',"bsrc":[' + ",".join(["99999"] * 11) + "]"
             + ',"a3_tot":[99999,99999,9999999,3142]}')


def full_width_record(n_groups):
    """A record of the third amendment at full width: every capability bit, every never-trimmed value at its widest,
    and `n_groups` widest protected cycle groups on each gun."""
    rec = cm.max_width_aim_source()
    wide = fx.max_width_protected(n_groups)
    for key in ("omit", "cx_s", "cx_o", "sh_s", "sh_o"):
        rec[key] = wide[key]
    return rec


def test_p14_the_widest_record_is_665_bytes_wider_and_one_group_still_fits():
    assert len(WIDE_TAIL) - 1 == 665
    widest = cm.max_width_aim_source()
    cm.check_record(widest)
    assert widest["caps"] == 255
    assert cm.dumps(widest).endswith(WIDE_TAIL)
    before, after = cm.byte_proof(True, True), cm.aim_source_proof()
    assert before["never_trimmed_max"] == 11267
    assert after == {"limit": 16384, "never_trimmed_max": 11932, "group_max": 3132, "point_max": 96,
                     "protected_floor": 1}


def test_p14_a_full_width_record_is_cut_to_the_limit_and_keeps_the_four_keys():
    rec = full_width_record(4)
    cm.check_record(rec)
    assert len(cm.dumps(rec)) > 16384
    text = cm.budget_record(rec)
    assert len(text) <= 16384 and text.endswith(WIDE_TAIL)
    back = json.loads(text)
    cm.check_record(back)
    assert len(back["sh_s"]) + len(back["sh_o"]) >= 1


# -- a record without the bit -------------------------------------------------------------

def _old_records():
    out = [("layout", fx.r_sections_pair()[0]), ("layout empty", fx.empty_record()),
           ("first amendment", fx.amend(fx.r_sections_pair()[0]))]
    for folder in (fx.A1_FIXTURE_DIR, fx.A2_FIXTURE_DIR):
        for name in fx.A1_FIXTURES:
            with open(os.path.join(folder, name), encoding="ascii") as f:
                out.append((os.path.basename(folder) + "/" + name, json.loads(f.read())))
    return out


@pytest.mark.parametrize("name, rec", _old_records(), ids=lambda v: v if isinstance(v, str) else "")
def test_p14_a_record_without_the_bit_has_nothing_new(name, rec):
    cm.check_record(rec)
    text = cm.budget_record(rec)
    assert json.loads(text) == rec and not any('"%s"' % k in text for k in NEW_KEYS)
    records = fx.records(rec, None)
    row, = cm.pair_view(records)["record"]
    assert not set(NEW_KEYS) & set(row)
    assert _all_new(records) == {n: None for n in NEW_NAMES}         # absent is None, never a zero
    assert {n: _read(n, records) for n in TOTALS} == {n: None for n in TOTALS}
    for c in cm.contributions(records):
        assert not set(SETS) & (set(c["sums"]) | set(c["withheld"]))


def _without_the_new(view):
    view = json.loads(json.dumps(view))
    for row in view["record"]:
        row["caps"] &= ~BIT
        for key in NEW_KEYS:
            row.pop(key, None)
    for row in view["react"]:
        row.pop("even_pace", None)
        row.pop("copy_paced", None)
    return view


# What the bit changes in an older measure: a reaction is read only at the sampler's one pace,
PACED = ("b1.react.first", "b1.react.aim_on", "b1.react.err")
# and the aim of the other seat's volleys only where the samples were counted that its positions did not cover.
COVERED = tuple("rec.a1sum.%s.%s" % (s, f) for s in ("a1m", "a1n") for f in ("n", "no_sight", "mean", "sd", "size"))


def _older_answers(records):
    """Every older measure's answers over the pair but PACED's and COVERED's, by name and row, as text."""
    out = {}
    apart = NEW_NAMES + PACED + COVERED + TOTALS + ("rec.caps", "rec.a1sum")
    for subject, ctxs in cm.combat_subjects(cm.pair_view(records)).items():
        for name, entry in rm.REGISTRY.items():
            if entry.kind == "measure" and entry.subject == subject and name not in apart:
                out[name] = [repr(entry.impl[0](ctx, None)) for ctx in ctxs]
    return out


@pytest.mark.parametrize("first, second", [(True, False), (False, True), (True, True)])
def test_p14_an_old_and_a_new_record_of_one_game_pair_in_every_comparison(first, second):
    old, new = fx.records(*_pair(False, False)), fx.records(*_pair(first, second))
    old_view, new_view = cm.pair_view(old), cm.pair_view(new)
    assert old_view["paired"] is True and new_view["paired"] is True
    assert "incompatible" not in json.dumps(new_view)
    assert _without_the_new(new_view) == json.loads(json.dumps(old_view))
    answers = _older_answers(new)
    assert len(answers) > 100 and answers == _older_answers(old)
    assert {r["rec"]["consts"] for r in new} == {1}


# -- the view and the measures ------------------------------------------------------------

def test_p14_the_record_row_names_each_value_and_leaves_an_empty_sets_angles_out():
    row = cm.pair_view(fx.records(_aim(fx.empty_record()), None))["record"][0]
    assert row["a2sum"] == {
        "a2s": {"n": 40, "mean": -12, "sd": 30, "up_mean": 5, "up_sd": 20, "skip": 1},
        "a2p": {"n": 41, "mean": 13, "sd": 31, "up_mean": -6, "up_sd": 21, "skip": 2},
        "a2m": {"n": 42, "mean": -14, "sd": 32, "up_mean": 7, "up_sd": 22, "skip": 3},
        "a2n": {"n": 0, "mean": None, "sd": None, "up_mean": None, "up_sd": None, "skip": 7}}
    assert row["bsrc"] == {"right": 9, "echo": 3, "charge": 2, "card": 1, "revive": 4, "abs_right": 19,
                           "abs_echo": 13, "abs_charge": 12, "abs_card": 11, "abs_revive": 14, "abs_unsure": 5}


def test_p14_there_are_thirty_five_new_measures_and_each_reads_its_own_value():
    assert len(NEW_NAMES) == 35
    assert {n for n in rm.REGISTRY if n.startswith(("rec.a2", "rec.bsrc"))} == set(NEW_NAMES)
    got = _all_new(fx.records(_aim(fx.empty_record()), None))
    want = {"rec.a2sum.%s.%s" % (s, f): v for s, values in zip(SETS, SUMMARIES) for f, v in zip(FIGURES, values)}
    want.update({"rec.a2sum.a2n." + f: None for f in ("mean", "sd", "up_mean", "up_sd")})
    want.update({"rec.bsrc." + s: v for s, v in zip(SOURCES, BLOCKS)})
    assert got == want


@pytest.mark.parametrize("counter, gone", [("aim", SETS), ("vol_s", ("a2m", "a2n")), ("vol_o", ("a2m", "a2n")),
                                           ("res", ())])
def test_p14_a_lost_sample_leaves_out_the_sets_it_fed(counter, gone):
    got = _all_new(fx.records(_aim(fx.empty_record(), **{counter: 1}), None))
    kept = {s for s in SETS if got["rec.a2sum.%s.n" % s] is not None}
    assert kept == set(SETS) - set(gone)
    assert got["rec.bsrc.right"] == 9                                 # no aim loss touches a block count


def test_p14_a_version_this_server_does_not_read_has_no_angles():
    rec = _aim(fx.empty_record(consts=2))
    got = _all_new(fx.records(rec, None))
    assert {n for n, v in got.items() if v is not None} == {"rec.bsrc." + s for s in SOURCES}


# -- the sums over many games -------------------------------------------------------------

def test_p14_the_new_histograms_join_the_sums_under_their_own_names():
    rec = _aim(fx.empty_record())
    rec["a1s"][0], rec["a1n"][0] = 7, 8
    own, other = cm.contributions(fx.records(rec, None))
    assert (own["subject"], own["source"], other["subject"], other["source"]) == (
        fx.SEAT_A, "self", fx.SEAT_B, "meas")
    assert {k: v for k, v in own["sums"].items() if k in SETS} == {"a2s": HISTS[0], "a2p": HISTS[1]}
    assert {k: v for k, v in other["sums"].items() if k in SETS} == {"a2m": HISTS[2], "a2n": HISTS[3]}
    assert own["sums"]["a1s"] == [7] + [0] * 15 and other["sums"]["a1n"] == [8] + [0] * 15
    assert own["withheld"] == {} and other["withheld"] == {}


def test_p14_a_marked_set_is_named_and_not_summed():
    own, other = cm.contributions(fx.records(_aim(fx.empty_record(), vol_s=2), None))
    assert set(own["sums"]) == {"a1s", "a1p", "a2s", "a2p"} and own["withheld"] == {}
    assert not {"a1m", "a1n", "a2m", "a2n"} & set(other["sums"])
    assert other["withheld"] == {k: ["vol_s"] for k in ("a1m", "a1n", "a2m", "a2n")}


# -- the check of a stored record ---------------------------------------------------------

def _as_stored(rec):
    """The record as the store gives it back: JSON, its keys in no order of ours."""
    return json.loads(json.dumps(rec, sort_keys=True))


@pytest.mark.parametrize("caps", (128 | 32, 191, 255))
def test_p14_a_stored_record_of_the_third_amendment_has_no_fault(caps):
    rec = _aim(fx.empty_record())
    rec["caps"] = caps
    assert ce.combat_record_fault(_as_stored(rec)) is None
    for key in ce.PURGED_LISTS:
        del rec[key]
    assert ce.combat_record_fault(_as_stored(rec)) is None            # after its lists were removed


@pytest.mark.parametrize("key", NEW_KEYS)
def test_p14_a_stored_record_names_the_new_key_at_fault(key):
    missing, wrong, unasked = (_aim(fx.empty_record()) for _i in range(3))
    del missing[key]
    wrong[key] = [100000]
    unasked["caps"] &= ~BIT
    for other in NEW_KEYS:
        if other != key:
            del unasked[other]
    assert [ce.combat_record_fault(_as_stored(r)) for r in (missing, wrong, unasked)] == [key] * 3


def test_p14_a_stored_caps_value_keeps_its_bound():
    rec = _aim(fx.empty_record())
    rec["caps"] |= 256
    assert ce.combat_record_fault(_as_stored(rec)) == "caps"


# -- the pin ------------------------------------------------------------------------------

def test_p14_the_table_is_pinned_and_the_earlier_pins_are_unchanged():
    # the digest was worked out from the text by hand: this test is its first check against the module
    want = hashlib.sha256(repr(cm.COMBAT_WIRE_A3).encode("utf-8")).hexdigest()
    assert guard.PINNED_SHA[("combat_measures", "COMBAT_WIRE_A3")] == want
    assert guard.PINNED_SHA[("combat_measures", "COMBAT_WIRE")] == (
        "cf51bb58df95b57e062ad4dcbfc90c6d34b57469d58012e85108c308561b295f")
    assert guard.PINNED_SHA[("combat_measures", "COMBAT_WIRE_A1")] == (
        "d303b52f7c482bce35db16627a29380a364bb8acfe0230c358b594ffc007c412")
    assert guard.PINNED_SHA[("combat_measures", "COMBAT_WIRE_A2")] == (
        "7ac073549c36697f4f281bd302c5dcb34af84175a23f23db1ad2223d6af97ba1")
