"""Team-game evidence, the server's checks without a database (slice A1,
contract team-evidence-v1): the body's reader and its byte cap, the one strict
decode, the envelope, the canonical and its digest, each kind's team form, the
changed bounds, the cap by fighters, the migration's shape, and the shared
vectors file. Every refusal case has its control beside it: the same input
with the one change undone is accepted. Numbers that a test proves are
written in the test, never read from the module."""

import asyncio
import base64
import hashlib
import hmac
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import seat_evidence as se  # noqa: E402
import team_evidence as te  # noqa: E402
import team_evidence_fixtures as fx  # noqa: E402
import test_activity_hourly_migration_shape as shape  # noqa: E402

SQL = os.path.join(HERE, "..", "sql")


def _accept(kind, mode, rec, **kw):
    b = fx.body(kind, mode, rec, **kw)
    env = te.parse_team_envelope(b, kind)
    assert te.verify_team_sig(fx.KEY, env)
    te.parse_team_record(env)
    te.check_others(env)
    return env


def _refused(kind, mode, rec=None, *, body=None, step="record", **kw):
    b = body if body is not None else fx.body(kind, mode, rec, **kw)
    with pytest.raises(se.EvidenceRefused) as ex:
        env = te.parse_team_envelope(b, kind)
        if step in ("record", "others"):
            te.parse_team_record(env)
        if step == "others":
            te.check_others(env)
    return ex.value


def _read(raw: bytes, kind: str, declared=None, chunk: int = 4096):
    """te.read_body over `raw` streamed in chunks of `chunk` bytes."""
    async def chunks():
        for i in range(0, len(raw), chunk):
            yield raw[i:i + chunk]
    return asyncio.run(te.read_body(chunks(), declared, kind))


def _read_refused(raw: bytes, kind: str, declared=None):
    with pytest.raises(te.TeamRefused) as ex:
        _read(raw, kind, declared)
    return ex.value


# -- each kind's team form ---------------------------------------------------------

@pytest.mark.parametrize("kind", te.ACCEPTED_KINDS)
@pytest.mark.parametrize("mode,k", [("2v2", 3), ("ffa", 1), ("ffa", 2), ("ffa", 5), ("ffa", 9)])
def test_each_kind_is_accepted_in_its_team_form(kind, mode, k):
    _accept(kind, mode, fx.record_for(kind, mode, k))


def test_all_five_kinds_are_open_the_combat_kind_too(monkeypatch):
    """The accepted kinds are the five written here, and a combat record of
    this tree's wire passes in both modes. The other direction: a kind taken
    out of ACCEPTED_KINDS is answered 404 `team.kind` at the envelope."""
    assert te.ACCEPTED_KINDS == ("seat", "card", "combat", "identity_clock", "movement")
    for mode, k in (("2v2", 3), ("ffa", 9)):
        rec = fx.combat_record(k)
        assert rec["s"]["caps"] == 63
        _accept("combat", mode, rec)
    monkeypatch.setattr(te, "ACCEPTED_KINDS", ("seat", "card", "identity_clock", "movement"))
    r = _refused("combat", "2v2", fx.combat_record(3), step="env")
    assert (r.status, r.field, r.at) == (404, "team.kind", "not_open")


@pytest.mark.parametrize("caps,place", [(64, "s.drop"), (95, "s.drop"), (96, "s.bd_s"), (127, "s.bd_s")])
def test_a_later_amendments_bit_on_a_record_of_the_first_is_a_form_error(caps, place):
    """Without the first amendment's bit its keys do not belong there; with it
    the death rows lack the second's four values. Control: 63 is accepted.
    Records that do carry them: test_team_combat_wire.py."""
    rec = fx.combat_record(3)
    _accept("combat", "2v2", rec)
    rec["s"]["caps"] = caps
    r = _refused("combat", "2v2", rec)
    assert (r.status, r.field, r.at) == (422, "team.record", place)
    assert te.answer_body(r) == {"detail": "team.record", "at": place}
    for other in (128, 128 + caps, -1, True, "127"):
        rec["s"]["caps"] = other
        r = _refused("combat", "2v2", rec)
        assert (r.status, r.field) == (422, "team.record"), other


@pytest.mark.parametrize("k,mode", [(1, "ffa"), (3, "ffa"), (9, "ffa")])
def test_the_combat_team_form_on_this_trees_wire(k, mode):
    rec = fx.combat_record(k)
    _accept("combat", mode, rec)
    bad = fx.clone(rec)
    bad["o"][k - 1]["b5_tot_o"] = bad["o"][k - 1]["b5_tot_o"] + [0]      # a split row's width
    assert _refused("combat", mode, bad).at == "o[%d].b5_tot_o" % (k - 1)
    bad = fx.clone(rec)
    bad["s"]["b5_tot"] = bad["s"].pop("b5_tot_s")                         # the 1v1 name
    assert _refused("combat", mode, bad).at.startswith("s.")
    bad = fx.clone(rec)
    del bad["o"][0]["a1_tot"]                                             # amended: a1_tot per other
    assert _refused("combat", mode, bad).at == "o[0].a1_tot"


@pytest.mark.parametrize("k", [1, 3, 9])
def test_the_combat_slot_fields_stop_at_the_last_slot(k):
    """Contract 4.3: a block's target is 0 none, 1 self, 1+j slot j; a death
    row's force sender is 0 this seat, j slot j. The last slot, k, is
    accepted in all three lists; one slot more is refused in each."""
    rec = fx.combat_record_last_slot(k)
    assert (rec["s"]["bsel"][0][3], rec["s"]["bd_s"][0][23], rec["o"][k - 1]["bd_o"][0][23]) == (k + 1, k, k)
    _accept("combat", "ffa", rec)
    bad = fx.clone(rec)
    bad["s"]["bsel"][0][3] = k + 2
    assert _refused("combat", "ffa", bad).at == "s.bsel"
    bad = fx.clone(rec)
    bad["s"]["bd_s"][0][23] = k + 1
    assert _refused("combat", "ffa", bad).at == "s.bd_s"
    bad = fx.clone(rec)
    bad["o"][k - 1]["bd_o"][0][23] = k + 1
    assert _refused("combat", "ffa", bad).at == "o[%d].bd_o" % (k - 1)


def test_a_team_seat_record_may_state_its_files_module_id():
    def stated(value):
        rec = fx.seat_record(3)
        rec["s"] = {k: v for key, old in rec["s"].items()
                    for k, v in ([(key, old), ("dll_id", value)] if key == "dll" else [(key, old)])}
        return rec
    made_up = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
    assert "dll_id" in stated([made_up, 5])["s"] and "dll_id" not in fx.seat_record(3)["s"]
    _accept("seat", "2v2", stated([made_up, 5]))
    _accept("seat", "2v2", fx.seat_record(3))                      # control: without it, as before
    assert _refused("seat", "2v2", stated([made_up, 0])).at == "s.dll_id"
    rec = fx.seat_record(3)
    rec["o"][1] = dict(rec["o"][1], dll_id=[made_up, 5])
    assert _refused("seat", "2v2", rec).at == "o[1].dll_id"


def test_a_team_seat_record_may_say_that_another_player_was_not_observed():
    """The part of each other player takes null for `obs`, as the 1v1 record does, and one part's
    null says nothing of the next."""
    rec = fx.seat_record(3)
    rec["o"][1]["obs"] = None
    env = _accept("seat", "2v2", rec)
    assert [part["obs"] for part in te.parse_team_record(env)["o"]] == [[0] * 10, None, [0] * 10]
    _accept("seat", "ffa", fx.seat_record(9, obs=None))
    _accept("seat", "2v2", fx.seat_record(3))                      # control: ten zeros, as before
    for bad in ([0] * 9, [0] * 11, [None] * 10, 0):
        rec["o"][1]["obs"] = bad
        assert _refused("seat", "2v2", rec).at == "o[1].obs"


def test_a_self_key_inside_an_other_part_is_refused():
    rec = fx.seat_record(3)
    rec["o"][1] = dict(rec["o"][1], master=1)
    r = _refused("seat", "2v2", rec)
    assert (r.status, r.field, r.at) == (422, "team.record", "o[1].master")
    _accept("seat", "2v2", fx.seat_record(3))


def test_an_other_key_inside_the_self_part_is_refused():
    rec = fx.identity_clock_record(3)
    s = dict(rec["s"])
    s["gclk"] = rec["o"][0]["gclk"]
    rec["s"] = s
    assert _refused("identity_clock", "2v2", rec).at.startswith("s.")


def test_the_part_count_must_equal_the_others_count():
    for kind, make in (("movement", fx.movement_record), ("combat", fx.combat_record)):
        rec = make(3)
        short, over = fx.clone(rec), fx.clone(rec)
        short["o"].pop()
        over["o"].append(fx.clone(rec["o"][-1]))
        for bad in (short, over):
            assert _refused(kind, "2v2", bad, others_=fx.OTHERS9[:3]).at == "o", kind
        _accept(kind, "2v2", rec)


@pytest.mark.parametrize("late,ok", [(0, True), (9, True), (10, False), (-1, False)])
def test_x_late_is_0_to_9(late, ok):
    rec = fx.movement_record(2)
    rec["x"]["late"] = late
    if ok:
        _accept("movement", "ffa", rec)
    else:
        assert _refused("movement", "ffa", rec).at == "x"


def test_seat_rounds_take_10_in_the_team_form_and_1v1_still_stops_at_9():
    rec = fx.seat_record(3)
    rec["o"][2]["rounds"] = [10, 7]
    _accept("seat", "2v2", rec)
    rec["o"][2]["rounds"] = [11, 7]
    assert _refused("seat", "2v2", rec).at == "o[2].rounds"
    with pytest.raises(se.EvidenceRefused):
        se.check_record(fx.sfx.base_record(rounds=[10, 7]))


def test_the_2v2_seat_fixture_gives_the_teammate_this_seats_own_score():
    """Contract 4.1: in each o[j], [this seat's team score, slot j+1's team
    score]; the teammate is on this seat's team."""
    rec = fx.record_for("seat", "2v2", 3)
    own = rec["o"][1]["rounds"][0]
    assert rec["o"][fx.TEAMMATE_SLOT - 1]["rounds"] == [own, own]
    assert rec["o"][1]["rounds"] != [own, own] and rec["o"][2]["rounds"] != [own, own]


def test_a_seat_event_rule_is_checked_in_each_other_part():
    rec = fx.seat_record(3)
    # a received hit is always path 0 (seat_evidence.check_events)
    rec["o"][1]["hit_recv"] = [[1, 5, 0, 1, 7, 0, 0, -1]]
    assert _refused("seat", "2v2", rec).at == "o[1].hit_recv.path"
    rec["o"][1]["hit_recv"] = [[0, 5, 0, 1, 7, 0, 0, -1]]
    _accept("seat", "2v2", rec)


def test_an_identity_clock_rule_is_checked_against_each_other_part():
    rec = fx.identity_clock_record(3)
    n, sat, bins = rec["o"][2]["tdg"]
    rec["o"][2]["tdg"] = [n + 1, sat, bins]
    assert _refused("identity_clock", "2v2", rec).at == "o[2].tdg"


def test_movement_peaks_are_descending():
    rec = fx.movement_record(1)
    rec["o"][0]["pk"] = [100, 200]
    assert _refused("movement", "ffa", rec).at == "o[0].pk"
    rec["o"][0]["pk"] = [200, 100]
    _accept("movement", "ffa", rec)


# -- R4: an omit count belongs to the part that owns the list (contract 4.1) ---------

def test_seat_the_self_part_counts_no_list_and_each_other_part_counts_its_own():
    """The seat's five lists are all other-part lists: `s.omit` must be all 0,
    and each o[j] may count its own."""
    rec = fx.seat_record(3)
    rec["s"]["omit"]["hit_recv"] = 1
    r = _refused("seat", "2v2", rec)
    assert (r.status, r.field, r.at) == (422, "team.record", "s.omit.hit_recv")
    rec = fx.seat_record(3)
    rec["o"][2]["omit"]["hit_recv"] = 1                     # control: the owner counts it
    _accept("seat", "2v2", rec)


def test_identity_clock_omit_counts_stay_with_their_parts():
    rec = fx.identity_clock_record(3)
    rec["s"]["omit"]["rpc_o"] = 1                           # rpc_o is an other-part list
    assert _refused("identity_clock", "2v2", rec).at == "s.omit.rpc_o"
    rec = fx.identity_clock_record(3)
    rec["o"][1]["omit"]["asm"] = 1                          # asm is a self-part list
    assert _refused("identity_clock", "2v2", rec).at == "o[1].omit.asm"
    rec = fx.identity_clock_record(3)
    rec["o"][1]["omit"]["rpc_o"] = 1                        # control: the owner counts it
    _accept("identity_clock", "2v2", rec)


def test_combat_omit_counts_stay_with_their_parts():
    rec = fx.combat_record(3)
    rec["s"]["omit"]["gun_o"] = 1                           # gun_o is an other-part list
    assert _refused("combat", "2v2", rec).at == "s.omit.gun_o"
    rec = fx.combat_record(3)
    rec["o"][0]["omit"]["gun_s"] = 1                        # gun_s is a self-part list
    assert _refused("combat", "2v2", rec).at == "o[0].omit.gun_s"
    rec = fx.combat_record(3)
    rec["o"][0]["omit"]["gun_o"] = 1                        # control: the owner counts it
    rec["s"]["omit"]["gun_s"] = 1
    _accept("combat", "2v2", rec)


# -- card: role widened to slot (contract 4.2) ---------------------------------------

def test_card_po_holds_ten_slots_and_no_more():
    rec = fx.card_record_ffa(9)
    rec["po"] = list(range(10))
    _accept("card", "ffa", rec)
    rec["po"] = list(range(10)) + [0]
    assert _refused("card", "ffa", rec).at == "po"


def test_card_slot_values_stop_at_k():
    rec = fx.card_record(3)
    rec["ap"][0][0] = 3
    _accept("card", "2v2", rec)
    rec["ap"][0][0] = 4
    assert _refused("card", "2v2", rec).at == "ap"


@pytest.mark.parametrize("key", ["held0", "tot"])
def test_card_slot_rows_are_k_plus_one(key):
    rec = fx.card_record(3)
    assert len(rec[key]) == 4
    # one row short and one row over are both refused
    for rows in (rec[key][:-1], rec[key] + [rec[key][-1]]):
        bad = dict(rec)
        bad[key] = rows
        assert _refused("card", "2v2", bad, others_=fx.OTHERS9[:3]).at == key


def test_card_schema_2_appends_sk_and_rg_and_schema_1_refuses_them():
    _accept("card", "2v2", fx.card_record(3, schema=2))
    rec = fx.card_record(3, schema=2)
    rec["schema"] = 1
    assert _refused("card", "2v2", rec).at == "ph"
    rec = fx.card_record(3, schema=2)
    rec["hd"][1][18] = 1
    assert _refused("card", "2v2", rec).at == "hd"


def test_card_in_ffa_holds_only_this_seats_own_hands():
    rec = fx.card_record(3)
    assert any(row[2] != 0 for row in rec["hd"])
    assert _refused("card", "ffa", rec).at == "hd.w"
    _accept("card", "2v2", rec)
    _accept("card", "ffa", fx.card_record_ffa(3))


def test_card_x_is_last():
    rec = fx.card_record(3)
    x = rec.pop("x")
    rec = dict([("x", x)] + list(rec.items()))
    assert _refused("card", "2v2", rec).at == "key_order"
    rec = fx.card_record(3)
    rec["x"] = {"late": 10}
    assert _refused("card", "2v2", rec).at == "x"


# -- the envelope (contract 2.3) ------------------------------------------------------

def _good():
    return fx.body("movement", "2v2", fx.movement_record(3))


@pytest.mark.parametrize("edit,field,status", [
    (lambda b: b.update(contract="team-evidence-v2"), "team.contract", 400),
    (lambda b: b.pop("mode"), "team.contract", 400),
    (lambda b: b.update(extra=1), "team.contract", 400),
    (lambda b: b.update(kind="seat"), "team.kind", 400),
    (lambda b: b.update(kind="clock"), "team.kind", 400),
    (lambda b: b.update(seat_steam_id="12345"), "team.steam_ids", 400),
    (lambda b: b.update(others=[]), "team.others", 400),
    (lambda b: b.update(others=fx.OTHERS9 + ["1000000000001110"]), "team.others", 400),
    (lambda b: b.update(others=[1000000000001101]), "team.others", 400),
    (lambda b: b.update(mode="1v1"), "team.mode", 400),
    (lambda b: b.update(evidence_key="room_team_test_12345"), "team.evidence_key", 400),
    (lambda b: b.update(evidence_key="x" * 54 + "_000001"), "team.evidence_key", 400),
    (lambda b: b.update(record="{\"schema\":1,\"s\":\"\u00e9\"}"), "team.record", 422),
])
def test_envelope_refusals_each_with_its_word(edit, field, status):
    b = _good()
    edit(b)
    r = _refused("movement", "2v2", body=b, step="env")
    assert (r.status, r.field) == (status, field)
    te.parse_team_envelope(_good(), "movement")


# -- the modes: 2v2 and FFA only ------------------------------------------------------

@pytest.mark.parametrize("kind", ["seat", "card", "combat", "identity_clock", "movement"])
def test_a_1v2_envelope_is_refused_with_the_word_of_any_unknown_mode(kind):
    """1v2 is neither judged nor recorded. A signed, well-formed record of
    three fighters under the mode `1v2` gets the very answer of a mode that
    never existed, 400 `team.mode` with no place, before its record is read.
    Control: the same record under `ffa` is accepted."""
    assert te.TEAM_MODES == ("2v2", "ffa") and tuple(te.ROSTER) == ("2v2", "ffa")
    rec = fx.record_for(kind, "ffa", 2)
    answers = []
    for mode in ("1v2", "zz9"):
        r = _refused(kind, mode, rec, step="env")
        answers.append((r.status, te.answer_body(r)))
    assert answers == [(400, {"detail": "team.mode"})] * 2
    _accept(kind, "ffa", rec)


# -- R2: the roster's length is the mode's --------------------------------------------

@pytest.mark.parametrize("mode,good,bad", [
    ("2v2", [3], [1, 2, 4, 9]),
    ("ffa", [1, 2, 9], [10]),
])
def test_the_number_of_others_is_the_modes(mode, good, bad):
    """2v2 has three others, FFA 1..9 (contract 2.3). Each bad
    count carries that many `o` parts, so only the roster rule can refuse it,
    before the signature is read."""
    for k in good:
        _accept("movement", mode, fx.movement_record(k), others_=fx.OTHERS9[:k])
    others10 = fx.OTHERS9 + ["1000000000001110"]
    for k in bad:
        b = fx.body("movement", mode, fx.movement_record(k), others_=others10[:k])
        r = _refused("movement", mode, body=b, step="env")
        assert (r.status, r.field, r.at) == (400, "team.others", "roster"), (mode, k)


# -- R3: one spelling for an identity -------------------------------------------------

SPELLINGS = [
    "0" + fx.SEAT,                         # a leading zero (17 digits, inside 15..20)
    "+" + fx.SEAT,                         # a sign
    fx.SEAT[:-1] + "\u0661",               # an Arabic-Indic digit, a Unicode decimal
    fx.SEAT[:-1] + "\uff11",               # a fullwidth digit
    fx.SEAT + "\n",                        # a line end after the digits
    " " + fx.SEAT,                         # a space
]


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_a_seat_id_not_in_its_canonical_spelling_is_refused(spelling):
    b = fx.body("movement", "ffa", fx.movement_record(1))
    b["seat_steam_id"] = spelling
    r = _refused("movement", "ffa", body=b, step="env")
    assert (r.status, r.field) == (400, "team.steam_ids")
    r = _read_refused(fx.body_bytes(b), "movement")
    assert (r.status, r.field) == (400, "team.steam_ids")


@pytest.mark.parametrize("spelling", SPELLINGS)
def test_an_other_id_not_in_its_canonical_spelling_is_refused(spelling):
    b = fx.body("movement", "ffa", fx.movement_record(2), others_=[fx.OTHERS9[0], spelling])
    r = _refused("movement", "ffa", body=b, step="env")
    assert (r.status, r.field) == (400, "team.others")


def test_the_reporters_own_id_with_a_leading_zero_is_not_another_fighter():
    """The review's case: the seat's id with a 0 in front, as the sole other
    of an FFA record. Refused at the envelope by the spelling rule; and the
    seat rule compares numbers, the comparison that orders the slots."""
    b = fx.body("movement", "ffa", fx.movement_record(1), others_=["0" + fx.SEAT])
    r = _refused("movement", "ffa", body=b, step="env")
    assert (r.status, r.field) == (400, "team.others")
    # check_others on its own (the spelling rule bypassed): the seat is found
    # among the others by number, the comparison the slot order uses
    env = fx.env_of("movement", "ffa", "{}", others_=["0" + fx.SEAT])
    with pytest.raises(te.TeamRefused) as ex:
        te.check_others(env)
    assert (ex.value.status, ex.value.at) == (422, "seat_in_others")
    te.check_others(fx.env_of("movement", "ffa", "{}", others_=fx.OTHERS9[:1]))   # control


@pytest.mark.parametrize("version,ok", [("1.2.3", True), ("", True), ("\u0661.2", False),
                                        ("1.\uff12", False)])
def test_an_assembly_version_takes_ascii_digits_only(version, ok):
    """The record's one digit pattern from a 1v1 module (identity clock `asm`
    versions): a Unicode decimal digit is refused in the team form."""
    rec = fx.identity_clock_record(3)
    assert rec["s"]["asm"], "the fixture holds no assembly entry to change"
    rec["s"]["asm"][0][1] = version
    if ok:
        _accept("identity_clock", "2v2", rec)
    else:
        assert _refused("identity_clock", "2v2", rec).at == "s.asm"


def test_the_spelling_rule_holds_the_seat_and_the_others_alike():
    assert te._TEAM_STEAM.fullmatch(fx.SEAT) and all(te._TEAM_STEAM.fullmatch(o) for o in fx.OTHERS9)
    assert te._TEAM_STEAM.fullmatch("1" + "0" * 14) and te._TEAM_STEAM.fullmatch("9" * 20)
    assert not te._TEAM_STEAM.fullmatch("1" + "0" * 13) and not te._TEAM_STEAM.fullmatch("9" * 21)


# -- R1: one strict decode, both layers -----------------------------------------------

def _record_text_refused(kind, mode, rec, text):
    r = _refused(kind, mode, body=fx.body(kind, mode, rec, text=text))
    return (r.status, r.field, r.at)


@pytest.mark.parametrize("old,new", [
    ('"x":{"late":0}', '"x":{"late":"unchecked","late":0}'),       # the review's case
    ('"schema":1,', '"schema":1,"schema":1,'),                      # the top level
    ('"omit":{"ms":0}', '"omit":{"ms":0,"ms":0}'),                  # inside s, depth 3
])
def test_a_member_name_twice_in_one_object_is_refused_in_the_record(old, new):
    rec = fx.movement_record(1)
    text = fx.dumps(rec)
    assert old in text
    assert _record_text_refused("movement", "ffa", rec, text.replace(old, new, 1)) == (
        422, "team.record", "record_dup")
    _accept("movement", "ffa", rec, text=text)


@pytest.mark.parametrize("const", ["NaN", "Infinity", "-Infinity"])
def test_a_number_constant_that_is_not_finite_is_refused_in_the_record(const):
    rec = fx.movement_record(1)
    text = fx.dumps(rec).replace('"n":160', '"n":' + const, 1)
    assert _record_text_refused("movement", "ffa", rec, text) == (422, "team.record", "record_number")


def test_a_float_or_a_nul_in_the_record_is_refused():
    rec = fx.movement_record(1)
    text = fx.dumps(rec).replace('"n":160', '"n":160.0', 1)
    assert _record_text_refused("movement", "ffa", rec, text) == (422, "team.record", "record_number")
    text = fx.dumps(rec).replace('"x":{"late":0}', '"x":{"late":0,"z":"\\u0000"}', 1)
    assert _record_text_refused("movement", "ffa", rec, text) == (422, "team.record", "record_json")


# The text member of each open kind that the next test writes into: the first
# string member of the kind's 2v2 fixture, found by a walk in the record's own
# order. A kind with no string member in its team form says None, and the test
# asserts that the walk finds none. Combat's only text member is a closed word.
FREE_TEXT = {"seat": "the first text member (a build or capability name)",
             "card": "the first text member (a card name)",
             "combat": "the one text member (t0_src, the clock's source)",
             "identity_clock": "the first text member (an assembly name)",
             "movement": None}
_MARK = "STX-MARK-0"


def _first_text(obj, path=()):
    if isinstance(obj, str):
        return path
    items = obj.items() if isinstance(obj, dict) else enumerate(obj) if isinstance(obj, list) else ()
    for k, v in items:
        found = _first_text(v, path + (k,))
        if found is not None:
            return found
    return None


@pytest.mark.parametrize("escape", ["\\ud800", "\\udfff", "a\\udc00b"])
@pytest.mark.parametrize("kind", sorted(FREE_TEXT))
def test_a_text_that_cannot_be_stored_is_refused_before_the_decode_in_every_kind(kind, escape):
    """A lone surrogate written as an escape passes the record's ASCII check;
    the storable-text check that parse_team_record runs first for every kind
    (team_evidence.parse_team_record -> seat_evidence.record_storable) refuses it,
    422 at `record_json`, never a 500 at the bind. Control: the record as
    built is taken."""
    rec = fx.record_for(kind, "2v2", 3)
    path = _first_text(rec)
    if FREE_TEXT[kind] is None:
        assert path is None, (kind, path)
        return
    assert path, kind
    _accept(kind, "2v2", rec)
    marked = json.loads(fx.dumps(rec))
    at = marked
    for k in path[:-1]:
        at = at[k]
    at[path[-1]] = _MARK
    text = fx.dumps(marked)
    assert text.count('"%s"' % _MARK) == 1
    text = text.replace('"%s"' % _MARK, '"%s"' % escape, 1)
    assert _record_text_refused(kind, "2v2", marked, text) == (422, "team.record", "record_json")


def test_a_record_nested_past_the_decoders_depth_is_a_422_not_a_500():
    """50000 levels of brackets: 100000 bytes, inside the seat cap at nine
    others (114688). The decoder's depth refusal is answered 422."""
    rec = fx.seat_record(9)
    text = "[" * 50000 + "]" * 50000
    assert len(text) <= 114688
    assert _record_text_refused("seat", "ffa", rec, text) == (422, "team.record", "record_depth")


@pytest.mark.parametrize("where,old,new,at", [
    ("x.late", '"x":{"late":0}', '"x":{"late":false}', "x"),
    ("s.n", '"n":160', '"n":true', "s.n"),
    ("s.h", '"h":[0,', '"h":[true,', "s.h"),
])
def test_true_or_false_where_a_number_is_required_is_refused(where, old, new, at):
    rec = fx.movement_record(1)
    text = fx.dumps(rec)
    assert old in text, where
    assert _record_text_refused("movement", "ffa", rec, text.replace(old, new, 1)) == (
        422, "team.record", at)


def test_a_member_name_twice_in_the_body_is_refused_before_the_session():
    b = fx.body("movement", "ffa", fx.movement_record(1))
    raw = fx.body_bytes(b)
    dup = raw.replace(b'"mode":"ffa"', b'"mode":"ffa","mode":"ffa"', 1)
    assert dup != raw
    r = _read_refused(dup, "movement")
    assert (r.status, r.field, r.at) == (422, "team.record", "body_dup")
    seat, got = _read(raw, "movement")                     # control
    assert seat == fx.SEAT and got == b


@pytest.mark.parametrize("raw,at", [
    (b'{"seat_steam_id":"1000000000001100","n":NaN}', "body_number"),
    (b'{"seat_steam_id":"1000000000001100","n":-Infinity}', "body_number"),
    (b'{"seat_steam_id":"1000000000001100","n":1.5}', "body_number"),
    (b"[" * 50000 + b"]" * 50000, "body_depth"),
    (b'{"seat_steam_id":"1000000000001100"', "body_json"),
    (b'{"seat_steam_id":"\xff"}', "body_json"),
], ids=["nan", "infinity", "fraction", "depth", "unclosed", "not_utf8"])
def test_the_body_decode_refuses_each_malformed_text_with_one_answer(raw, at):
    # named ids: the depth case's own text as its id (100000 characters) is
    # longer than a Windows environment value may be, and pytest puts the id in one
    r = _read_refused(raw, "seat")
    assert (r.status, r.field, r.at) == (422, "team.record", at)


def test_the_stored_text_is_the_serialization_of_the_checked_object():
    """store_team_record binds stored_text(rec), never the text as sent: a record
    sent with spaces is stored as the object the checks read."""
    rec = fx.movement_record(1)
    spaced = json.dumps(rec, separators=(", ", ": "))
    b = fx.body("movement", "ffa", rec, text=spaced)
    env = te.parse_team_envelope(b, "movement")
    checked = te.parse_team_record(env)
    db = _CaptureDb()
    out = asyncio.run(te.store_team_record(db, env, checked, "seat-id", ["other-id"]))
    assert out == {"status": "stored"}
    assert db.payload == fx.dumps(rec) and db.payload != spaced
    assert db.n_bytes == len(spaced.encode("ascii"))
    assert db.digest == hashlib.sha256(spaced.encode("ascii")).hexdigest()


class _Result:
    def __init__(self, scalar=None):
        self._scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return None

    def scalar_one(self):
        return self._scalar


class _CaptureDb:
    """A session for store_team_record's first-record path: no prior row, a count
    of 0, the insert's id; it keeps the parent insert's bound values."""
    def __init__(self):
        self.payload = self.n_bytes = self.digest = None

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        if sql.startswith("INSERT INTO team_evidence ("):
            self.payload, self.n_bytes, self.digest = params["p"], params["nb"], params["dg"]
            return _Result(7)
        if sql.startswith("SELECT count(*)"):
            return _Result(0)
        return _Result()

    async def commit(self):
        pass


# -- R5: the bytes are bounded before anything is decoded -----------------------------

# The largest request of each kind, written here (the sum is in team_evidence
# at BODY_FIXED): 474 + len(kind) + 2 x record_cap(kind, 9).
BODY_CAPS = {"seat": 229854, "card": 156126, "combat": 328160, "identity_clock": 180712,
             "movement": 31202}


def test_the_body_cap_of_each_kind_is_the_written_sum():
    assert {k: te.body_cap(k) for k in te.TEAM_KINDS} == BODY_CAPS


@pytest.mark.parametrize("kind", te.TEAM_KINDS)
def test_the_envelopes_fixed_part_is_474_bytes_plus_the_kind_word(kind):
    """Every variable field of the envelope at its bound and an empty record:
    the compact body is 474 bytes plus the kind word, so BODY_FIXED is the
    envelope's largest length outside the record."""
    b = {"contract": "team-evidence-v1", "kind": kind, "seat_steam_id": "9" * 20,
         "others": ["9" * 20] * 9, "mode": "2v2", "evidence_key": "k" * 53 + "_000000",
         "record": "", "sig": "f" * 64}
    assert len(fx.dumps(b).encode("ascii")) == 474 + len(kind)


@pytest.mark.parametrize("kind", te.ACCEPTED_KINDS)
def test_the_largest_request_of_each_kind_is_read_and_one_byte_more_is_not(kind, monkeypatch):
    """At exactly the cap (the record at its own cap, the body padded with
    spaces after its closing brace) the body is read and its envelope and
    record pass; at the cap plus one byte of the same padding the reader
    answers 413 `team.cap` and the decoder is never called."""
    cap = BODY_CAPS[kind]
    b = fx.largest_body(kind)
    raw = fx.body_bytes(b, cap)
    assert len(raw) == cap
    seat, got = _read(raw, kind)
    env = te.parse_team_envelope(got, kind)
    assert len(env["record_bytes"]) == te.record_cap(kind, 9)
    assert te.verify_team_sig(fx.KEY, env)
    te.parse_team_record(env)
    calls = []
    real = te.strict_loads
    monkeypatch.setattr(te, "strict_loads", lambda *a: calls.append(a) or real(*a))
    r = _read_refused(raw + b" ", kind)
    assert (r.status, r.field, r.at) == (413, "team.cap", "body_bytes")
    assert calls == []
    _read(raw, kind)                                       # control: the counter sees a decode
    assert len(calls) == 1


def test_a_declared_length_over_the_cap_is_refused_before_a_byte_is_read():
    taken = []

    async def chunks():
        taken.append(1)
        yield b"{}"

    async def run(declared):
        return await te.read_body(chunks(), declared, "movement")

    with pytest.raises(te.TeamRefused) as ex:
        asyncio.run(run(str(31202 + 1)))
    assert (ex.value.status, ex.value.field) == (413, "team.cap") and taken == []
    with pytest.raises(te.TeamRefused) as ex:                # control: at the cap it reads
        asyncio.run(run(str(31202)))
    assert taken == [1] and ex.value.field == "team.steam_ids"


class _Chunk(bytes):
    """A chunk that records the stop of every slice taken of it."""
    stops = []

    def __getitem__(self, k):
        if isinstance(k, slice):
            _Chunk.stops.append(k.stop)
        return bytes.__getitem__(self, k)


def test_a_stream_of_one_large_chunk_is_taken_only_up_to_the_cap():
    """One chunk of 131202 bytes for movement (cap 31202): the reader takes a
    slice of it ending at cap + 1 = 31203, never the whole chunk, then
    refuses 413 `team.cap` at `body_bytes`. Control: the same reader over
    many small chunks refuses the same way."""
    raw = b" " * (31202 + 100000)
    r = _read_refused(raw, "movement")
    assert (r.status, r.field, r.at) == (413, "team.cap", "body_bytes")

    async def one():
        yield _Chunk(raw)
    _Chunk.stops = []
    with pytest.raises(te.TeamRefused) as ex:
        asyncio.run(te.read_body(one(), None, "movement"))
    assert (ex.value.status, ex.value.field, ex.value.at) == (413, "team.cap", "body_bytes")
    assert _Chunk.stops == [31203], _Chunk.stops


# -- M1: one answer for one kind of fault ---------------------------------------------

@pytest.mark.parametrize("bad", ["upper", "short", "number", "nonascii"])
def test_a_sig_not_of_the_contracts_form_is_a_signature_that_does_not_hold(bad):
    """Contract 2.6: `team.sig` is the 403. A `sig` of another form passes the
    envelope and fails verify_team_sig, so the route answers it 403 `team.sig`."""
    b = _good()
    env = te.parse_team_envelope(b, "movement")
    assert te.verify_team_sig(fx.KEY, env)                     # control: the true sig holds
    b["sig"] = {"upper": b["sig"].upper(), "short": b["sig"][:63], "number": 7,
                "nonascii": b["sig"][:63] + "\u00e9"}[bad]
    env = te.parse_team_envelope(b, "movement")
    assert te.verify_team_sig(fx.KEY, env) is False


# -- the others rule -------------------------------------------------------------------

def test_others_distinct_ascending_and_without_the_seat():
    rec = fx.movement_record(3)
    o = fx.OTHERS9
    # the seat case is in ascending order, so only the seat rule can refuse it
    for bad, seat, at in (([o[1], o[0], o[2]], fx.SEAT, "order"),
                          ([o[0], o[0], o[2]], fx.SEAT, "order"),
                          ([o[0], o[1], o[2]], o[1], "seat_in_others")):
        r = _refused("movement", "2v2", rec, others_=bad, seat=seat, step="others")
        assert (r.status, r.field, r.at) == (422, "team.others", at)
    _accept("movement", "2v2", rec, others_=o[:3])


def test_the_cap_is_self_plus_k_others():
    assert te.record_cap("seat", 9) == 114688
    assert te.record_cap("card", 9) == 77824
    assert te.record_cap("identity_clock", 9) == 90112
    assert te.record_cap("movement", 9) == 15360
    assert te.record_cap("combat", 9) == 163840
    for k, cap in ((1, 3072), (3, 6144), (9, 15360)):
        assert te.record_cap("movement", k) == cap
        pad = " " * (cap - 2)
        b = fx.body("movement", "ffa", fx.movement_record(k), text="{}" + pad)
        te.parse_team_envelope(b, "movement")                     # at the cap: past the size check
        b = fx.body("movement", "ffa", fx.movement_record(k), text="{}" + pad + " ")
        r = _refused("movement", "ffa", body=b, step="env")
        assert (r.status, r.field) == (413, "team.cap")


# -- the canonical and its digest (contract 2.4) --------------------------------------

def test_the_canonical_is_the_contract_string_field_by_field():
    rec = fx.movement_record(2)
    b = fx.body("movement", "ffa", rec)
    env = te.parse_team_envelope(b, "movement")
    h = lambda s: hashlib.sha256(s).hexdigest()  # noqa: E731
    want = ("team-evidence:v1:movement:" + fx.SEAT + ":" + fx.OTHERS9[0] + "," + fx.OTHERS9[1]
            + ":" + h(fx.EVIDENCE_KEY.encode()) + ":ffa:" + h(b["record"].encode()))
    assert te.team_canonical(env) == want
    assert te.canon_digest(env) == h(want.encode())


@pytest.mark.parametrize("field,value", [("mode", "ffa"), ("evidence_key", "room_team_test_000418"),
                                         ("kind", "seat")])
def test_the_signature_covers_mode_key_and_kind(field, value):
    b = _good()
    env = te.parse_team_envelope(b, "movement")
    assert te.verify_team_sig(fx.KEY, env)
    env2 = dict(env, **{{"evidence_key": "key"}.get(field, field): value})
    assert not te.verify_team_sig(fx.KEY, env2)
    # no key is no signature, even for a sig made under the empty key
    env3 = dict(env, sig=te.team_sign("", env))
    assert env3["sig"] != env["sig"]
    assert not te.verify_team_sig("", env3)


def test_two_records_equal_in_bytes_differ_in_canon_digest_when_one_other_differs():
    """K25: two unknown Steam ids store NULL alike; the digest still tells them apart."""
    rec = fx.movement_record(3)
    a = te.parse_team_envelope(fx.body("movement", "2v2", rec), "movement")
    other = list(fx.OTHERS9[:2]) + ["1000000000001199"]
    b = te.parse_team_envelope(fx.body("movement", "2v2", rec, others_=other), "movement")
    assert a["record_bytes"] == b["record_bytes"]
    assert te.canon_digest(a) != te.canon_digest(b)


# -- the shared vectors file (contract 4.9) ------------------------------------------

def _vectors():
    with open(fx.VECTORS_PATH, encoding="utf-8") as f:
        return f.read()


def test_the_vectors_file_is_what_the_fixtures_build():
    assert _vectors() == fx.vectors_text()


def test_every_vector_is_accepted_and_its_canonical_rebuilt():
    doc = json.loads(_vectors())
    assert doc["contract"] == te.TEAM_CONTRACT
    seen = set()
    for v in doc["vectors"]:
        raw = base64.b64decode(v["bytes_b64"])
        assert hashlib.sha256(raw).hexdigest() == v["sha256"], v["name"]
        text = raw.decode("ascii")
        ins = v["inputs"]
        # the inputs hold the record's keys in the record's own order: the
        # compact writing of them IS the bytes
        assert fx.dumps(ins["record"]) == text, v["name"]
        b = fx.body(v["kind"], v["mode"], ins["record"], others_=ins["others"], text=text)
        env = _accept(v["kind"], v["mode"], ins["record"], others_=ins["others"], text=text)
        assert te.team_canonical(env) == v["canonical"], v["name"]
        assert len(ins["others"]) + 1 == v["fighters"]
        assert b["record"] == text
        seen.add((v["kind"], v["mode"]))
    assert seen == {(k, m) for k in ("seat", "card", "combat", "identity_clock", "movement")
                    for m in ("2v2", "ffa")}
    names = {v["name"] for v in doc["vectors"]}
    assert {"seat_ffa10_rounds10", "card_ffa10_po10_tot10", "combat_ffa10_slot9", "card_2v2_name_escaped",
            "movement_ffa_late9", "seat_2v2_omit_all"} <= names


def test_a_writer_with_a_space_after_a_comma_builds_bytes_no_vector_holds():
    """First the baseline: the compact writing of each vector's inputs is its
    reference bytes. Then the one change, a space after each comma: those
    bytes are held by no vector."""
    doc = json.loads(_vectors())
    held = {v["bytes_b64"] for v in doc["vectors"]}
    assert len(held) == len(doc["vectors"])
    for v in doc["vectors"]:
        compact = json.dumps(v["inputs"]["record"], separators=(",", ":"), ensure_ascii=True)
        assert compact.encode("ascii") == base64.b64decode(v["bytes_b64"]), v["name"]
        spaced = json.dumps(v["inputs"]["record"], separators=(", ", ":"), ensure_ascii=True)
        assert spaced != compact, v["name"]
        assert base64.b64encode(spaced.encode()).decode() not in held, v["name"]


# One vector per kind, pinned by values written here. They are made by
# ai-collab/cheat-a1-1218/pin_vectors.py (outside the repository; hashlib and
# hmac over the vector's bytes, nothing of this repository's code): the
# canonical, its sha256, and the HMAC under the fixtures' key.
PINNED = {
    "seat_2v2": ("team-evidence:v1:seat:1000000000001100:1000000000001101,1000000000001102,1000000000001103:"
                 "27481754177262baefa84c156f3486e890189fe900480a2e86ea81c206bd96a7:2v2:"
                 "48fac715f27d61566d1411a8c28630c91133d8688ee7a64a560298bb0c420fa5",
                 "df10e24aceead96b2893d2bd0121e40b96a8c5c71ed0f41f7b98bbd63c667af1",
                 "3c6bd2b521b9193a3194cdc241453870ad98863081bf01e78f4dd142003f8e5c"),
    "card_2v2": ("team-evidence:v1:card:1000000000001100:1000000000001101,1000000000001102,1000000000001103:"
                 "27481754177262baefa84c156f3486e890189fe900480a2e86ea81c206bd96a7:2v2:"
                 "8dfa675b6ae66529eff1df1c7325e0712db1d987ca154a50500a6908d66d1adf",
                 "8885d8cbf55f555b877a118e7bce4371a6a117797a4f51d325ff887d9f7cf1f8",
                 "6fb124795ce4b310d15a065c4f26a2857f31d97476a8bfbfd067a08ab286687a"),
    "combat_2v2": ("team-evidence:v1:combat:1000000000001100:1000000000001101,1000000000001102,1000000000001103:"
                   "27481754177262baefa84c156f3486e890189fe900480a2e86ea81c206bd96a7:2v2:"
                   "b5fb22d90e2756e1583587f6835f18dd44a5cbc8e9ccd8efad6615fbe94cc92f",
                   "0d62dc59b504a62048a74d7e52f2304dbd2f32d1e7e9cc2b71c85738f9f92bbd",
                   "83d0d23e6de358fb5888a4a6e4fb3899e450e9b220b4efefd78ab0447edfe7b3"),
    "identity_clock_2v2": ("team-evidence:v1:identity_clock:1000000000001100:"
                           "1000000000001101,1000000000001102,1000000000001103:"
                           "27481754177262baefa84c156f3486e890189fe900480a2e86ea81c206bd96a7:2v2:"
                           "2feb9429265651d34fe275860d9fc9999472f2e20502ef3bcc6f010b9d8767c9",
                           "df8ac7c59ae73b2207143fc77a2b02645e4c54b3c62e1d9f3511e174370f9fd2",
                           "e9d7239c3a404ebce8cd811fc0ab81797eff086d3225ca9faea79fb543926db1"),
    "movement_2v2": ("team-evidence:v1:movement:1000000000001100:1000000000001101,1000000000001102,1000000000001103:"
                     "27481754177262baefa84c156f3486e890189fe900480a2e86ea81c206bd96a7:2v2:"
                     "980f61f0b52f9230591f2d3d46210320dc851ca1439376629560d8fdd6a63969",
                     "db4022397926c942952bb6ec6432414025b3805597e7ae64b638749260c87166",
                     "fa5208220988f2bede310db9bec097f215b45f2d41e1aff134beb0abddc19b0e"),
}


@pytest.mark.parametrize("name", sorted(PINNED))
def test_one_vector_of_each_kind_is_pinned_by_written_values(name):
    """The module's canonical, digest and signature of the vector equal the
    written values. The combat pin is of the first amendment's bytes; a
    change of them by the second one shows in that amendment's diff."""
    canonical, digest, sig = PINNED[name]
    v = {x["name"]: x for x in json.loads(_vectors())["vectors"]}[name]
    assert v["canonical"] == canonical
    assert hashlib.sha256(canonical.encode("ascii")).hexdigest() == digest
    assert hmac.new(fx.KEY.encode(), canonical.encode("ascii"), hashlib.sha256).hexdigest() == sig
    text = base64.b64decode(v["bytes_b64"]).decode("ascii")
    env = _accept(v["kind"], v["mode"], v["inputs"]["record"], others_=v["inputs"]["others"],
                  text=text)
    assert te.team_canonical(env) == canonical and te.canon_digest(env) == digest
    assert te.team_sign(fx.KEY, env) == sig


def test_the_kinds_have_one_pinned_vector_each():
    assert {n.rsplit("_", 1)[0] for n in PINNED} == {"seat", "card", "combat", "identity_clock",
                                                     "movement"}


# -- R6: the migration's shape (lesson 1072) and where its keys to players stand ------

def _sql(name):
    with open(os.path.join(SQL, name), encoding="utf-8") as fh:
        return fh.read()


TE_FILES = (("440_team_evidence.sql", "migration"), ("rollback_440_team_evidence.sql", "rollback"))
TE_TABLES = "team_evidence_others, team_evidence"


@pytest.mark.parametrize("name,kind", TE_FILES)
def test_440_and_its_rollback_hold_the_house_shape(name, kind, monkeypatch):
    """The house's structural check (test_activity_hourly_migration_shape):
    BEGIN, the four SET LOCAL lines right after it, ONE statement (the DO
    block; in the rollback the one DROP), COMMIT, and the comment's sum
    statement 25 s + idle 5 s = 30 s with the COMMIT sentence."""
    monkeypatch.setattr(shape, "TABLE", TE_TABLES)
    assert shape._problems(_sql(name), kind) == []


@pytest.mark.parametrize("name,kind,mutant", [
    (n, k, m) for n, k in TE_FILES
    for m in ("no BEGIN", "no COMMIT", "lock_timeout 6s", "idle 6s", "statement_timeout 26s",
              "synchronous_commit on", "lock and idle swapped", "a second statement",
              "a bound set again later", "no sum in the comment", "no timer sentence",
              "no standby sentence")])
def test_each_house_mutant_of_440_turns_the_check_red(name, kind, mutant, monkeypatch):
    monkeypatch.setattr(shape, "TABLE", TE_TABLES)
    text = dict(shape._mutants(_sql(name), kind))[mutant]
    assert shape._problems(text, kind)


def _sql_literals(text):
    """Every single-quoted string literal and double-quoted name of an SQL
    text, read by a scan that skips `--` comments (an apostrophe in a comment
    opens nothing) and reads `''` inside a literal as one quote. `$$` is
    stepped over as code: 440's DO body is read as the statements it holds.
    The scan knows no other dollar quote and no E'' string; the test asserts
    440 holds neither."""
    out = []
    i, n = 0, len(text)
    while i < n:
        if text.startswith("--", i):
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
        elif text[i] in "'\"":
            q, j, lit = text[i], i + 1, []
            while True:
                if j >= n:
                    raise AssertionError("an unclosed quote at %d" % i)
                if text[j] == q and text.startswith(q * 2, j):
                    lit.append(q)
                    j += 2
                elif text[j] == q:
                    break
                else:
                    lit.append(text[j])
                    j += 1
            out.append("".join(lit))
            i = j + 1
        else:
            i += 1
    return out


def test_the_literal_scan_skips_comments_and_reads_doubled_quotes():
    """Control of _sql_literals: a `--` inside a literal is kept, an
    apostrophe in a comment opens nothing, `''` is one quote."""
    got = _sql_literals("SELECT 'a--b', \"x\" -- it's a comment\nFROM t WHERE c = 'it''s';\n")
    assert got == ["a--b", "x", "it's"], got


def _check_words(text, column):
    """The literals of `CHECK (<column> IN (...))` in 440, in their order."""
    import re
    found = re.findall(r"CHECK \(%s IN \(([^)]*)\)\)" % column, text)
    assert len(found) == 1, (column, found)
    return _sql_literals(found[0])


def test_440s_checks_name_the_modes_the_kinds_and_the_game_tables():
    """The words 440 lets into a row, written here: the two modes, the five
    kinds, and the game tables of those two modes. The module's own names are
    held to the same words, so neither side takes a mode the other refuses."""
    text = _sql("440_team_evidence.sql")
    assert _check_words(text, "mode") == ["2v2", "ffa"] == list(te.TEAM_MODES)
    assert _check_words(text, "kind") == ["seat", "card", "combat", "identity_clock", "movement"]
    assert set(te.ACCEPTED_KINDS) == set(_check_words(text, "kind"))
    assert _check_words(text, "match_table") == ["team_matches", "ffa_matches"]


def _do_body(text):
    """The DO block's lines with every comment cut off, a whole-line one and a
    trailing one, so a statement kept only in a comment is not counted. The
    cut at the first `--` is right only while no string literal holds `--`:
    test_440s_keys_to_players_are_its_last_statements asserts that of 440 by
    its own reading (_sql_literals)."""
    lines = [ln.split("--", 1)[0].strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    start = lines.index("DO $$")
    return lines[start + 1:lines.index("END $$;")]


def _players_problems(text):
    """Every statement of the DO block that names players comes after every
    statement that names only 440's own tables, and no CREATE TABLE holds a
    key to players inline."""
    body = _do_body(text)
    joined = "\n".join(body)
    out = []
    for stmt in joined.split(";"):
        if stmt.strip().startswith("CREATE TABLE") and "REFERENCES players" in stmt:
            out.append("a key to players inline in %r" % stmt.strip()[:40])
    first_players = next((i for i, ln in enumerate(body) if "players" in ln), None)
    last_create = max((i for i, ln in enumerate(body) if ln.startswith("CREATE ")), default=-1)
    if first_players is None:
        out.append("no key to players at all")
    elif first_players < last_create:
        out.append("players is named at line %d, before the last CREATE at %d"
                   % (first_players, last_create))
    if joined.count("REFERENCES players") != 2:
        out.append("REFERENCES players %d times, not 2" % joined.count("REFERENCES players"))
    return out


def test_440s_keys_to_players_are_its_last_statements():
    import re
    text = _sql("440_team_evidence.sql")
    # _do_body's comment cut holds only while no literal of 440 carries `--`; the scan's own terms hold too
    assert re.findall(r"\$\w*\$", text) == ["$$", "$$"]
    assert not re.search(r"(?<![\w'])[eE]'", text)
    literals = _sql_literals(text)
    assert len(literals) == 20, literals
    assert [s for s in literals if "--" in s] == [], literals
    assert _players_problems(text) == []
    # mutant: the seat's key written inline in its CREATE TABLE, as before
    inline = text.replace("seat_player_id UUID        NOT NULL,",
                          "seat_player_id UUID        NOT NULL REFERENCES players(id),", 1)
    assert inline != text and _players_problems(inline)
    # mutant: the keys moved ahead of the second table
    lines = text.splitlines(keepends=True)
    i = next(n for n, ln in enumerate(lines) if "-- The two keys to players" in ln)
    j = next(n for n, ln in enumerate(lines) if ln.strip() == "END $$;")
    keys = lines[i:j]
    k = next(n for n, ln in enumerate(lines) if "CREATE TABLE IF NOT EXISTS team_evidence_others" in ln)
    moved = "".join(lines[:k] + keys + lines[k:i] + lines[j:])
    assert _players_problems(moved)


# -- the module's statements -----------------------------------------------------------

def test_a_conflict_answer_carries_the_word_todays_client_reads():
    body = te.answer_body(te.TeamRefused(409, "team.conflict", "payload"))
    assert body == {"status": "conflict", "detail": "team.conflict", "at": "payload"}
    assert te.answer_body(te.TeamRefused(422, "team.record")) == {"detail": "team.record"}


def test_every_statement_of_the_module_names_only_the_lanes_tables():
    """No statement here touches a match result, a rating, gold or a flag: the
    module's SQL names its own two tables and runtime_settings (read)."""
    import ast
    import re
    src = open(te.__file__, encoding="utf-8").read()
    # a statement is a string that begins with a statement word (a docstring
    # that mentions one in prose is not SQL)
    sql = [n.value for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Constant)
           and isinstance(n.value, str) and re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE|WITH)\b", n.value)]
    assert len(sql) >= 5, sql
    named = set()
    for s in sql:
        named |= set(re.findall(r"\b(?:FROM|INTO|UPDATE|JOIN)\s+([a-z_%]+)", s))
    assert named == {"team_evidence", "team_evidence_others", "runtime_settings"}, named
    # runtime_settings is read only: the tables written are the lane's two
    written = set()
    for s in sql:
        written |= set(re.findall(r"\b(?:INTO|UPDATE)\s+([a-z_%]+)", s))
    assert written == {"team_evidence", "team_evidence_others"}, written
    # and no statement is built as an f-string, which the scan above would not read
    assert not [n.lineno for n in ast.walk(ast.parse(src)) if isinstance(n, ast.JoinedStr) and n.values
                and isinstance(n.values[0], ast.Constant)
                and re.match(r"\s*(SELECT|INSERT|UPDATE|DELETE|WITH)\b", str(n.values[0].value))]
    assert not re.search(r"\bDELETE\b", " ".join(sql))
    assert not hasattr(te, "fill_key")


MARK, CONST = "team_evidence_build", "_TEAM_EVIDENCE_BUILD"


class _DownSession:
    async def execute(self, *a, **k):
        raise OSError("team_evidence_build: the database is down")

    async def rollback(self):
        pass


def test_both_health_arms_carry_the_build_mark_and_the_schema_requires_it():
    """/health says that the build has the team routes, with the database and
    without it: the word the release train checks, a constant of main."""
    import ast
    import main
    import schemas
    with open(main.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    (health,) = [n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "health_check"]
    (tried,) = [n for n in ast.walk(health) if isinstance(n, ast.Try)]
    arms = [[ast.unparse(k.value) for s in part for k in ast.walk(s) if isinstance(k, ast.keyword) and k.arg == MARK]
            for part in (tried.body, tried.handlers)]
    assert arms == [[CONST], [CONST]]
    (binding,) = [n for n in tree.body if isinstance(n, ast.Assign) and [ast.unparse(t) for t in n.targets] == [CONST]]
    assert ast.unparse(binding.value) == "1"
    field = schemas.HealthResponse.model_fields.get(MARK)
    assert field is not None and field.annotation is int and field.is_required(), field
    answer = asyncio.run(main.health_check(db=_DownSession())).model_dump()
    assert answer["status"] == "degraded" and answer[MARK] == 1


def _module_bindings(tree):
    """(name, line) for these bindings at module scope, at any depth outside a
    function or class body (inside if, try, with, for and while too): def and
    class names, the targets of every assignment, of a for loop and of a with
    item, an except clause's name, and every import's name (`import json`
    binds `json`, `import json as _te_json` binds `_te_json`). Every name
    inside a target counts (a subscript's or an attribute's base too), which
    can only add names. Not read: a `match` statement's captures and a `:=`
    at module scope; neither module this reads holds either. One exception:
    `from __future__ import annotations` binds a compiler flag, not a value,
    and is left out."""
    import ast
    out = []

    def targets(node):
        return [(n.id, n.lineno) for n in ast.walk(node) if isinstance(n, ast.Name)]

    def visit(stmts):
        for node in stmts:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out.append((node.name, node.lineno))
                continue
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    out.extend(targets(t))
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
                out.extend(targets(node.target))
            elif isinstance(node, (ast.For, ast.AsyncFor)):
                out.extend(targets(node.target))
            elif isinstance(node, (ast.With, ast.AsyncWith)):
                for item in node.items:
                    if item.optional_vars is not None:
                        out.extend(targets(item.optional_vars))
            elif isinstance(node, ast.Import):
                out.extend((a.asname or a.name.split(".")[0], node.lineno) for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module != "__future__":
                out.extend((a.asname or a.name, node.lineno) for a in node.names)
            elif isinstance(node, ast.Try) or type(node).__name__ == "TryStar":
                for h in node.handlers:
                    if h.name:
                        out.append((h.name, h.lineno))
                    visit(h.body)
            for field in ("body", "orelse", "finalbody"):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    visit(getattr(node, field, None) or [])

    visit(tree.body)
    return out


def _bindings_anywhere(tree, names):
    """(name, line) for every place in the WHOLE tree, at any depth, inside a
    function or class too, where one of `names` is bound, deleted or declared:
    a Name stored or deleted (every assignment, augmented or annotated target,
    for and with target, comprehension target, `:=`, `del`), a def or class,
    a parameter (a lambda's too), an import's bound name, an except clause's
    name, a match capture, and a `global` or `nonlocal` statement."""
    import ast
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            got = [n.id]
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            got = [n.name]
        elif isinstance(n, ast.arg):
            got = [n.arg]
        elif isinstance(n, ast.Import):
            got = [a.asname or a.name.split(".")[0] for a in n.names]
        elif isinstance(n, ast.ImportFrom):
            got = [a.asname or a.name for a in n.names]
        elif isinstance(n, ast.ExceptHandler):
            got = [n.name] if n.name else []
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)):
            got = [n.name] if n.name else []
        elif isinstance(n, ast.MatchMapping):
            got = [n.rest] if n.rest else []
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            got = list(n.names)
        else:
            continue
        out.extend((name, n.lineno) for name in got if name in names)
    return sorted(out)


def test_the_whole_file_walk_sees_global_del_and_walrus():
    """Control of _bindings_anywhere: a function that declares the name
    global and assigns it, a `del`, and a `:=` inside a function are each
    named; a read of the name is not."""
    import ast
    tree = ast.parse("import x as _ice\n"
                     "def f():\n    global _ice\n    _ice = 1\n"
                     "def g():\n    if (_ice := 2):\n        pass\n"
                     "def h():\n    print(_ice)\n"
                     "del _ice\n")
    got = _bindings_anywhere(tree, ("_ice", "_tev"))
    assert got == [("_ice", 1), ("_ice", 3), ("_ice", 4), ("_ice", 6), ("_ice", 10)], got


def _module_names(path):
    """The names a module binds at module scope (see _module_bindings)."""
    import ast
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    return {name for name, _ in _module_bindings(tree)}


def test_the_binding_scan_sees_a_nested_import_and_a_rebinding():
    """Control of the scan itself: an import under a module-scope `if`, a
    name bound in a `with` and a rebinding after the import are all bindings;
    a name bound inside a function is not."""
    import ast
    tree = ast.parse("import os as _a\nif True:\n    import json\n    with open('f') as _w:\n        pass\n"
                     "try:\n    pass\nexcept Exception as _e:\n    _b = 1\n_a = _b\ndef f():\n    _inner = 1\n")
    got = sorted(_module_bindings(tree))
    assert got == [("_a", 1), ("_a", 10), ("_b", 9), ("_e", 8), ("_w", 4), ("f", 11), ("json", 3)], got


def test_main_binds_the_identity_clock_module_as_before_and_this_module_beside_it():
    """main.py's one import line for both modules: `_ice` is still the
    identity-clock module and nothing else, `_tev` this one, so a closure that
    reaches the line (the lifespan, the identity-clock routes) reads the same
    module under the same name as before the team routes. In the whole file,
    at any depth, the one import line is the only place where either name is
    bound, deleted or declared global or nonlocal (_bindings_anywhere).
    Mutants: `_ice` bound to this module on the line; `_ice = _tev` appended;
    a function that declares `global _ice` and assigns it -> named here."""
    import ast
    with open(os.path.join(HERE, "..", "api", "main.py"), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    lines = [n for n in tree.body if isinstance(n, ast.Import)
             and any(a.asname in ("_ice", "_tev") for a in n.names)]
    assert len(lines) == 1, [n.lineno for n in lines]
    assert [(a.name, a.asname) for a in lines[0].names] == [
        ("identity_clock_evidence", "_ice"), ("team_evidence", "_tev")]
    both = _bindings_anywhere(tree, ("_ice", "_tev"))
    assert both == [("_ice", lines[0].lineno), ("_tev", lines[0].lineno)], both


def _names_read(path):
    """Every name a module reads, bare or as an attribute. In main.py alone,
    its own calls into this module (`_tev.<name>`, the team routes' code) are
    left out; `_tev` there is this module and nothing else (the test above).
    In any other module a `_tev.<name>` read counts like every other."""
    import ast
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    in_main = os.path.basename(path) == "main.py"
    read = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            read.add(n.id)
        elif isinstance(n, ast.Attribute) and not (
                in_main and isinstance(n.value, ast.Name) and n.value.id == "_tev"):
            read.add(n.attr)
    return read


# The api modules that read names of this one on purpose, beside main's `_tev.`: name -> the files, exactly.
# A further reader, and a name of this list that is no longer read, are both red below.
# A function read here that shapes what a measure is given (combat_row, and the lists it reads) also needs a pin in
# tools/review_guard.py (PINNED_SRC): the guard judges nothing else of team_evidence.
TEAM_READERS = {
    "CARD_SCHEMAS": ["team_pairs.py"],
    "OTHERS_MAX": ["team_pairs.py"],
    "SWITCH": ["team_attach.py"],
    "TEAM_KINDS": ["team_attach.py"],
    "combat_row": ["team_pairs.py"],
}


def test_no_other_api_module_reads_a_top_level_name_of_the_module():
    """The route manifest's gate resolves a name a closure reads in every
    module that binds it (test_route_manifest_net_seat._walk_bindings), so a
    team name that other code also reads, as `x.setting` or a bare `MODES`,
    carries this module's code into routes that never call it, and a library
    import bound under the library's name (`import json`) carries its line
    into every closure that reads json. Each top-level name here is read
    elsewhere only through main's `_tev.` and by the readers of TEAM_READERS,
    each with exactly the names it reads.
    Mutants: one name given a spelling that others read (`strict_loads` ->
    `loads`, which every module that decodes JSON reads); `import json as
    _te_json` given back as a plain `import json` -> named here."""
    api = os.path.join(HERE, "..", "api")
    mine = _module_names(os.path.join(api, "team_evidence.py"))
    assert len(mine) > 90 and "strict_loads" in mine, len(mine)
    shared = {}
    for f in sorted(os.listdir(api)):
        if f.endswith(".py") and f != "team_evidence.py":
            for name in mine & _names_read(os.path.join(api, f)):
                shared.setdefault(name, []).append(f)
    assert shared == TEAM_READERS, shared
