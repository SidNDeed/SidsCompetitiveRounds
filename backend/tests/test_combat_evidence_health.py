"""Combat evidence, the second wire amendment A2 (lane HD, HEALTH-AT-DEATH-1;
ORDER-HD-E1 and the rulings on its H0): the server half.

A record whose caps carry the health bit (64) beside the first amendment's bit
(32) has death rows (bd_s, bd_o) with four more fields after the first
amendment's fifteen: hp and hp_max (this seat's count of the dying player's
health and maximum health, centi, all of int32, the lowest value the no-value
mark), sent_here (0 or 1) and kind (0 the game's death, 1 a death with a revive
left). The server checks them and stores them as sent; nothing it derives moves
on them.

The records here are SYNTHETIC (the server's own table, bounds and refusals).
The client-made records, pinned by sha256, come with the client half in a
second server commit (the integrator, 2026-12-08T16:58:01Z item 3).
"""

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

INT32 = (-2147483648, 2147483647)
HEALTH_NAMES = ("hp", "hp_max", "sent_here", "kind")
# Report 472's case in centi: the victim's own count 9197.65 of 9750, and the
# other seat's count below zero, that seat's own damage call having sent it.
VICTIM_OWN = (919765, 975000, 0, 0)
SENDER_SEEN = (-5000, 975000, 1, 0)


def _a2(rec, *extras):
    """`rec`, an amended record, as a second-amendment record (in place,
    returned): the health bit, and each death row given its four fields, the
    i-th row of each death list extras[i] (the last one for every later row)."""
    rec["caps"] |= cm.CAPS_HEALTH
    for key in cm.DEATH_LISTS:
        rec[key] = [list(r) + list(extras[min(i, len(extras) - 1)]) for i, r in enumerate(rec[key])]
    return rec


def _pair(health=True):
    """The addendum pair (seat A dies at the boundary, seat B sees it), both
    amended, and with `health` both of the second amendment."""
    v, s = fx.r_sections_pair()
    fx.amend(v)
    fx.amend(s)
    if health:
        _a2(v, VICTIM_OWN)
        _a2(s, SENDER_SEEN)
    return v, s


def _refused(rec):
    with pytest.raises(cm.Refusal) as e:
        cm.check_record(rec)
    return e.value.field


# -- the table -------------------------------------------------------------------------

def test_a2_the_table_is_pinned_and_the_earlier_pins_are_unchanged():
    assert guard.PINNED_SHA[("combat_measures", "COMBAT_WIRE")] == (
        "cf51bb58df95b57e062ad4dcbfc90c6d34b57469d58012e85108c308561b295f")
    assert guard.PINNED_SHA[("combat_measures", "COMBAT_WIRE_A1")] == (
        "d303b52f7c482bce35db16627a29380a364bb8acfe0230c358b594ffc007c412")
    assert ("combat_measures", "COMBAT_WIRE_A2") in guard.PINNED_SHA


def test_a2_its_fields_follow_the_first_amendment_and_move_no_index():
    assert cm.CAPS_HEALTH == 64 and cm.WA2["caps_hi"] == 127
    claimed = [v for v in cm.W["caps"].values()] + [v for v in cm.WA["caps"].values()]
    assert not any(cm.CAPS_HEALTH & c for c in claimed)
    assert cm.WA2["caps_hi"] == cm.WA["caps_hi"] | cm.CAPS_HEALTH
    assert set(cm.A2_FIELDS) == set(cm.DEATH_LISTS)
    for key in cm.DEATH_LISTS:
        f = cm.A2_FIELDS[key]
        assert len(f) == len(cm.AMENDED_FIELDS[key]) + 4 == 39, key
        assert f[:35] == cm.AMENDED_FIELDS[key], key
        assert tuple(x[0] for x in f[35:]) == HEALTH_NAMES, key
        assert all(cm.IX_A2[key][n] == i for n, i in cm.IX_A1[key].items()), key
        bounds = {x[0]: x[1:] for x in f[35:]}
        assert bounds["hp"] == bounds["hp_max"] == INT32, key
        assert bounds["sent_here"] == bounds["kind"] == (0, 1), key
    assert cm.HEALTH_NONE == INT32[0]
    assert cm.HEALTH_KIND == {"die": 0, "phoenix": 1}


# -- acceptance, bounds and refusals -------------------------------------------------------

def test_a2_rows_at_each_bound_are_accepted_and_one_past_each_bound_is_refused():
    v, _s = _pair()
    cm.check_record(v)                                              # control
    ix = cm.IX_A2["bd_s"]
    at = {"hp": INT32, "hp_max": INT32, "sent_here": (0, 1), "kind": (0, 1)}
    n = 0
    for name, (lo, hi) in at.items():
        for value, ok in ((lo, True), (hi, True), (lo - 1, False), (hi + 1, False)):
            m = fx.clone(v)
            m["bd_s"][0][ix[name]] = value
            if ok:
                cm.check_record(m)
            else:
                assert _refused(m) == "bd_s", (name, value)
            n += 1
    m = fx.clone(v)
    m["bd_s"][0][ix["hp"]] = cm.HEALTH_NONE                         # the no-value mark itself
    m["bd_s"][0][ix["hp_max"]] = cm.HEALTH_NONE
    cm.check_record(m)
    assert n == 16
    print("\nPROOF SIZE a2 bounds: %d values at and past the four bounds" % n)


def test_a2_mutant_a_row_of_the_wrong_width_is_refused():
    v, _s = _pair()
    for key in cm.DEATH_LISTS:
        rec = v if key == "bd_s" else _pair()[1]
        short = fx.clone(rec)
        short[key] = [r[:-1] for r in short[key]]                   # one field missing
        assert _refused(short) == key
        long_ = fx.clone(rec)
        long_[key] = [r + [0] for r in long_[key]]                  # one field more
        assert _refused(long_) == key
        a1_rows = fx.clone(rec)
        a1_rows[key] = [r[:35] for r in a1_rows[key]]               # the bit, but A1's rows
        assert _refused(a1_rows) == key


def test_a2_the_rows_need_the_bit_and_the_bit_needs_the_first_amendment():
    v, _s = _pair()
    no_bit = fx.clone(v)
    no_bit["caps"] &= ~cm.CAPS_HEALTH                               # A2's rows, A1's caps
    assert _refused(no_bit) == "bd_s"
    alone = fx.empty_record()
    alone["caps"] |= cm.CAPS_HEALTH                                 # the health bit alone
    assert _refused(alone) == "caps"
    cm.check_record(fx.empty_record())                              # control
    over = fx.clone(v)
    over["caps"] = cm.WA2["caps_hi"]
    cm.check_record(over)                                           # every bit: accepted
    over["caps"] = (cm.WA2["caps_hi"] + 1) | cm.CAPS_AMEND | cm.CAPS_HEALTH  # past the bound, both bits kept
    assert _refused(over) == "caps"


def test_a2_a_server_without_the_amendment_refuses_the_record_at_caps(monkeypatch):
    """What a server older than A2 answers (H1's rollback line): its caps bound
    under the first amendment is 63, so a record with the health bit is
    refused as `caps`, a 422 at the route."""
    v, _s = _pair()
    cm.check_record(v)                                              # control
    monkeypatch.setattr(cm, "CAPS_HEALTH", 0)                       # the health bit unknown
    assert _refused(fx.clone(v)) == "caps"
    env = ce.parse_envelope(fx.envelope(v))
    with pytest.raises(ce.EvidenceRefused) as e:
        ce.parse_record(env)
    assert (e.value.status, e.value.field) == (422, "caps")


def test_a2_the_earlier_forms_are_accepted_as_before():
    v1, s1 = _pair(health=False)                                    # A1 records, no health bit
    cm.check_record(v1)
    cm.check_record(s1)
    assert not cm.health_rows(v1) and all(len(r) == 35 for r in v1["bd_s"])
    legacy = fx.empty_record()
    cm.check_record(legacy)
    assert not cm.amended(legacy) and not cm.health_rows(legacy)
    for name in fx.A1_FIXTURES:
        with open(os.path.join(fx.A1_FIXTURE_DIR, name), "rb") as f:
            raw = f.read()
        rec = json.loads(raw.decode("ascii"))
        cm.check_record(rec)
        assert not cm.health_rows(rec), name
        assert cm.budget_record(json.loads(raw)).encode("ascii") == raw, name


def test_a2_a_float_or_a_non_finite_value_never_reaches_the_check():
    v, _s = _pair()
    text = cm.budget_record(v)
    ix = cm.IX_A2["bd_s"]
    good = json.loads(text)
    assert good["bd_s"][0][ix["hp"]] == VICTIM_OWN[0]
    for bad in ("919765.0", "NaN", "Infinity"):
        row = list(good["bd_s"][0])
        row[ix["hp"]] = "@@"
        t = cm.dumps(dict(good, bd_s=[row] + good["bd_s"][1:])).replace('"@@"', bad)
        env = ce.parse_envelope(fx.envelope(v, text=t))
        with pytest.raises(ce.EvidenceRefused) as e:
            ce.parse_record(env)
        assert e.value.status == 422, bad


# -- T2: the wire round-trips; T3: stored as sent -------------------------------------------

def _stored_as_sent(rec, parse):
    """Whether the record the route stores (`parse`'s value, and the bytes the
    store hashes) is the record as sent: the same value, the same bytes."""
    env = ce.parse_envelope(fx.envelope(rec))
    got = parse(env)
    return got == json.loads(env["record_text"]) and env["record_bytes"] == env["record_text"].encode("ascii")


def test_a2_t2_t3_old_and_new_records_round_trip_and_are_stored_as_sent():
    for health in (False, True):
        v, s = _pair(health=health)
        for rec in (v, s):
            text = cm.budget_record(rec)
            back = json.loads(text)
            cm.check_record(back)
            assert back == json.loads(cm.dumps(rec)) and cm.budget_record(back) == text, health
            assert _stored_as_sent(rec, ce.parse_record), health
    v, s = _pair()
    ix = cm.IX_A2
    assert tuple(v["bd_s"][0][ix["bd_s"]["hp"]:]) == VICTIM_OWN
    assert tuple(s["bd_o"][0][ix["bd_o"]["hp"]:]) == SENDER_SEEN


def test_a2_mutant_t3_values_dropped_at_the_parse_are_seen():
    v, _s = _pair()

    def dropping(env):
        rec = ce.parse_record(env)
        for key in cm.DEATH_LISTS:
            rec[key] = [r[:35] for r in rec[key]]
        return rec

    assert _stored_as_sent(v, ce.parse_record)                      # control
    assert not _stored_as_sent(v, dropping)


# -- T4: nothing moves ----------------------------------------------------------------

def _answers(records):
    """Every answer a reader of the death rows gives for one game: the pair
    view (with each record row's caps value set aside, the one field that
    names the amendment, and its measure rec.caps beside it), every other
    registered combat measure over every subject, and the contributions."""
    view = cm.pair_view(records)
    caps = [r.pop("caps") for r in view["record"]]
    subs = cm.combat_subjects(cm.pair_view(records))
    measures = {}
    for name, e in sorted(rm.REGISTRY.items()):
        if getattr(e, "kind", None) != "measure" or e.subject not in subs:
            continue
        measures[name] = [repr(e.impl[0](ctx, None)) for ctx in subs[e.subject]]
    caps += [int(m) for m in measures.pop("rec.caps")]             # the same field, as a measure
    return {"view": json.dumps(view, sort_keys=True, default=repr),
            "measures": measures,
            "contrib": json.dumps(cm.contributions(records), sort_keys=True, default=repr)}, caps


def test_a2_t4_the_same_game_with_and_without_the_values_gives_equal_answers():
    with_v, with_s = _pair(health=True)
    without_v, without_s = _pair(health=False)
    got, caps_with = _answers(fx.records(with_v, with_s))
    want, caps_without = _answers(fx.records(without_v, without_s))
    assert got["view"] == want["view"]
    assert got["measures"] == want["measures"]
    assert got["contrib"] == want["contrib"]
    assert [c & ~cm.CAPS_HEALTH for c in caps_with] == caps_without
    assert all(c & cm.CAPS_HEALTH for c in caps_with) and not any(c & cm.CAPS_HEALTH for c in caps_without)
    deaths = [m for m in got["measures"] if m.startswith("death.")]
    assert deaths and all(got["measures"][m] for m in deaths)       # the death measures ran
    print("\nPROOF SIZE a2 t4: %d measures equal, %d of them on deaths" % (len(got["measures"]), len(deaths)))


def test_a2_mutant_t4_a_reader_that_reads_the_values_is_seen(monkeypatch):
    with_v, with_s = _pair(health=True)
    without_v, without_s = _pair(health=False)
    want, _c = _answers(fx.records(without_v, without_s))
    spec = dict(cm.SPEC)
    s = spec["bd_s"]
    monkeypatch.setitem(cm.SPEC, "bd_s", (s[0], s[1], s[2], cm.A2_FIELDS["bd_s"]))
    got, _c = _answers(fx.records(with_v, with_s))                  # deaths() names every field
    assert got["view"] != want["view"]


# -- size ------------------------------------------------------------------------------

def test_a2_the_byte_proof_moves_by_the_caps_digit_only():
    a1 = cm.byte_proof(True, False)
    a2 = cm.byte_proof(True, True)
    assert a2["never_trimmed_max"] == a1["never_trimmed_max"] + 1
    assert {k: v for k, v in a2.items() if k not in ("never_trimmed_max", "protected_floor")} == \
        {k: v for k, v in a1.items() if k not in ("never_trimmed_max", "protected_floor")}
    assert a2["protected_floor"] >= 1
    widest = cm.max_width_record(True, True)
    cm.check_record(widest)
    assert cm.health_rows(widest) and cm.budget_record(widest) == cm.dumps(widest)
    row = [str(x) for x in (INT32[0], INT32[0], 1, 1)]
    added = len("," + ",".join(row))
    assert added == 28
    print("\nPROOF SIZE a2 size: never-trimmed %d -> %d bytes; at most %d bytes added per death row, "
          "%d per record (two lists of %d rows)" % (a1["never_trimmed_max"], a2["never_trimmed_max"],
                                                     added, added * 2 * cm.SPEC["bd_s"][1],
                                                     cm.SPEC["bd_s"][1]))
