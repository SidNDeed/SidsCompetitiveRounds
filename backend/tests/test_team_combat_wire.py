"""The combat record of a team game is held to the 1v1 route's own check.

A record of the first, the second and the third wire amendment is put into the
team form here by tables written out in this file, and the store must take it
exactly where combat_measures.check_record takes the 1v1 record it came from.
Anything the store answers that is not its own refusal is a failed test.

Every value added to the shared fixture is made up."""

import copy
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_measures as cbm  # noqa: E402
import team_evidence as te  # noqa: E402
import team_evidence_fixtures as fx  # noqa: E402

# The amendments a record carries, and the caps value that says so.
CAPS = {"first": 63, "second": 127, "third": 255, "third_alone": 191}
CASES = tuple(CAPS)

# The split rows, written out: 1v1 key -> (name, places) in `s` and in each o[j].
SPLITS = {"b5_tot": (("b5_tot_s", (0, 2, 3)), ("b5_tot_o", (1, 4, 5, 6, 7))),
          "r_tot": (("r_tot_s", (0, 2, 3, 4, 6)), ("r_tot_o", (1, 5, 7))),
          "a3_tot": (("a3_tot_s", (2, 3)), ("a3_tot_o", (0, 1)))}
ADDED_IN_S = ("drop", "cost_a1", "bsrc")
TARGET, SENDER = 3, 23         # a bsel row's target, an amended death row's newest sender
HEALTH = [-2147483648, 10000, 1, 0]


def one(case):
    """The 1v1 record: the shared fixture (first amendment), with the later
    amendments' values added as `case` says."""
    with open(fx.COMBAT_FIXTURE, encoding="utf-8") as f:
        rec = json.loads(f.read())
    rec["caps"] = CAPS[case]
    if case in ("second", "third"):
        for key in ("bd_s", "bd_o"):
            rec[key] = [row + HEALTH for row in rec[key]]
    if case in ("third", "third_alone"):
        rec["a2h"] = [[0] * 15 + [99999] for _ in range(4)]
        rec["a2sum"] = [[1, -3142, 3142, 7, 0, 2] for _ in range(4)]
        rec["bsrc"] = list(range(11))
        rec["a3_tot"] = [0, 2, 57, 1204]
    return rec


def team(rec, k):
    """`rec` in the team form with k others, each given the same other part."""
    def part(side):
        out = {}
        for key, v in rec.items():
            if key in SPLITS:
                name, places = SPLITS[key][side]
                out[name] = [v[i] for i in places]
            elif key == "omit":
                out[key] = ({n: c if (n in te.COMBAT_SELF) == (side == 0) else 0 for n, c in v.items()}
                            if isinstance(v, dict) else v)
            elif (key in te.COMBAT_SELF or key in ADDED_IN_S) == (side == 0):
                out[key] = copy.deepcopy(v)
        return out
    return {"schema": 1, "s": part(0), "o": [part(1) for _ in range(k)], "x": {"late": 0}}


def said(rec, k, mode="ffa"):
    """None when the store takes the record, else (status, word, place)."""
    env = fx.env_of("combat", mode, fx.dumps(rec), others_=fx.OTHERS9[:k])
    try:
        back = te.parse_team_record(env)
    except te.TeamRefused as r:
        return (r.status, r.field, r.at)
    except Exception as ex:               # noqa: BLE001 -- anything else is what must not happen
        raise AssertionError("the check failed with %r" % (ex,))
    assert back == rec                    # what is stored is what was sent, slots and all
    return None


def refused_at(place):
    return (422, "team.record", place)


# -- accepted -------------------------------------------------------------------------

@pytest.mark.parametrize("mode,k", [("ffa", 1), ("2v2", 3), ("ffa", 9)])
@pytest.mark.parametrize("case", CASES)
def test_a_record_of_each_amendment_is_accepted(case, mode, k):
    whole = one(case)
    cbm.check_record(whole)
    rec = team(whole, k)
    assert rec["s"]["caps"] == {"first": 63, "second": 127, "third": 255, "third_alone": 191}[case]
    assert ("a2h" in rec["o"][0]) == ("bsrc" in rec["s"]) == ("a3_tot_s" in rec["s"]) == case.startswith("third")
    assert len(rec["s"]["bd_s"][0]) == (39 if case in ("second", "third") else 35)
    assert said(rec, k, mode) is None


# -- refused, with a place and no exception ----------------------------------------------

@pytest.mark.parametrize("case", CASES)
def test_one_unknown_key_is_refused(case):
    rec = team(one(case), 3)
    assert said(rec, 3) is None
    bad = copy.deepcopy(rec)
    bad["s"]["zz"] = 0
    assert said(bad, 3) == refused_at("s.zz")
    bad = copy.deepcopy(rec)
    bad["o"][2]["zz"] = 0
    assert said(bad, 3) == refused_at("o[2].zz")


@pytest.mark.parametrize("case,part,key", [
    ("first", "s", "drop"), ("first", "o", "a1_tot"), ("first", "o", "r_tot_o"),
    ("second", "s", "bd_s"), ("second", "o", "bd_o"),
    ("third", "s", "bsrc"), ("third", "s", "a3_tot_s"), ("third", "o", "a3_tot_o"),
    ("third", "o", "a2h"), ("third", "o", "a2sum"), ("third_alone", "s", "bd_s")])
def test_one_wrong_length_is_refused_at_its_place(case, part, key):
    rec = team(one(case), 3)
    assert said(rec, 3) is None
    value = (rec["s"] if part == "s" else rec["o"][2])[key]
    if isinstance(value[0], list):
        value[0] = value[0][:-1]
    else:
        value.append(0)
    assert said(rec, 3) == refused_at(("s." if part == "s" else "o[2].") + key)


@pytest.mark.parametrize("case,caps,place", [
    ("third", 127, "s.bsrc"),             # the third's keys without its bit
    ("second", 255, "s.bsrc"),            # its bit without its keys
    ("second", 63, "s.bd_s"),             # the second's values without its bit
    ("first", 127, "s.bd_s"),             # its bit without its values
    ("third", 511, "s.caps"),             # a bit nobody knows
    ("third", 254, "s.caps")])            # chain and death claimed without the push section
def test_the_caps_and_the_record_must_agree(case, caps, place):
    rec = team(one(case), 3)
    assert said(rec, 3) is None
    rec["s"]["caps"] = caps
    assert said(rec, 3) == refused_at(place)


@pytest.mark.parametrize("part", ["s", "o"])
@pytest.mark.parametrize("form", ["list", "empty", "one_short", "not_a_number"])
def test_an_omit_of_another_form_is_refused(part, form):
    rec = team(one("third"), 3)
    assert said(rec, 3) is None
    at = rec["s"] if part == "s" else rec["o"][2]
    theirs = "gun_o" if part == "s" else "gun_s"            # a list of the other place, whose count is 0
    if form == "list":
        at["omit"] = []
    elif form == "empty":
        at["omit"] = {}
    elif form == "one_short":
        del at["omit"][theirs]
    else:
        at["omit"][theirs] = False                          # equal to 0, and no whole number
    assert said(rec, 3) == refused_at("s.omit" if part == "s" else "o[2].omit")


# -- the slots --------------------------------------------------------------------------------

def last_slot(case, k):
    rec = team(one(case), k)
    rec["s"]["bsel"][0][TARGET] = k + 1
    rec["s"]["bd_s"][0][SENDER] = k
    rec["o"][k - 1]["bd_o"][0][SENDER] = k
    return rec


@pytest.mark.parametrize("k", [1, 3, 9])
@pytest.mark.parametrize("case", CASES)
def test_the_last_slot_is_accepted(case, k):
    assert said(last_slot(case, k), k) is None


@pytest.mark.parametrize("k", [1, 3, 9])
@pytest.mark.parametrize("case", CASES)
def test_one_slot_more_is_refused_in_each_list(case, k):
    for part, key, place, most in (("s", "bsel", TARGET, k + 1), ("s", "bd_s", SENDER, k), ("o", "bd_o", SENDER, k)):
        rec = last_slot(case, k)
        at = rec["s"] if part == "s" else rec["o"][k - 1]
        assert at[key][0][place] == most
        at[key][0][place] = most + 1
        assert said(rec, k) == refused_at("s." + key if part == "s" else "o[%d].%s" % (k - 1, key))


# -- the same answer as the 1v1 check ---------------------------------------------------------

def alone(rec):
    try:
        cbm.check_record(rec)
    except cbm.Refusal:
        return False
    return True


def joined(rec):
    try:
        te._check_combat(rec, 1, "ffa")
    except te.TeamRefused:
        return False
    except Exception as ex:               # noqa: BLE001 -- anything else is what must not happen
        raise AssertionError("the check failed with %r" % (ex,))
    return True


def others_of(v):
    """Values to put in the place of `v`: other types, other lengths, other numbers."""
    out = [None, [], {}, "x", 7, -1, True, [None], [[None]], [0] * 40, 10 ** 12, {"a": 1}]
    return out + [v[:-1], v + [0], v + v] if isinstance(v, list) else out


@pytest.mark.parametrize("case", CASES)
def test_with_one_other_player_both_checks_give_one_answer(case):
    """Every key but the split rows (the next test), each with every value of
    others_of in its place."""
    whole, seen = one(case), {True: 0, False: 0}
    assert alone(whole) and joined(team(whole, 1))
    for key, v in whole.items():
        if key in SPLITS:
            continue
        for bad in others_of(v):
            rec = dict(whole, **{key: bad})
            want = alone(rec)
            assert joined(team(rec, 1)) == want, (key, bad)
            seen[want] += 1
    # each of the 27 lists may be empty; most other values are refused
    assert seen[True] >= 27 and seen[False] >= 300


@pytest.mark.parametrize("key", ["b5_tot", "r_tot", "a3_tot"])
def test_a_split_row_is_checked_in_every_place(key):
    whole = one("third")
    for place in range(len(whole[key])):
        for bad in (-1, True, 10 ** 9, None):
            row = list(whole[key])
            row[place] = bad
            rec = dict(whole, **{key: row})
            assert not alone(rec)
            assert said(team(rec, 1), 1) == refused_at("o[0]." + key), (place, bad)


# -- the next amendment --------------------------------------------------------------------------

def test_a_key_of_a_further_amendment_needs_no_change_here(monkeypatch):
    """combat_measures alone is taught a made-up key after the last one: the
    store asks for it whole in each other part and holds it to that check."""
    added, field = cbm.added_keys, cbm.check_amended_field
    whole = dict(one("third"), zz_new=[1, 2])
    assert not alone(whole)
    monkeypatch.setattr(cbm, "added_keys", lambda rec: added(rec) + (("zz_new",) if cbm.amended(rec) else ()))
    monkeypatch.setattr(cbm, "check_amended_field",
                        lambda key, v: v == [1, 2] if key == "zz_new" else field(key, v))
    assert alone(whole)
    rec = team(whole, 3)
    assert "zz_new" in rec["o"][0] and "zz_new" not in rec["s"]
    assert said(rec, 3) is None
    bad = copy.deepcopy(rec)
    bad["o"][2]["zz_new"] = [1, 3]
    assert said(bad, 3) == refused_at("o[2].zz_new")
    bad = copy.deepcopy(rec)
    del bad["o"][0]["zz_new"]
    assert said(bad, 3) == refused_at("o[0].zz_new")
    bad = copy.deepcopy(rec)
    bad["s"]["zz_new"] = [1, 2]
    assert said(bad, 3) == refused_at("s.zz_new")


# -- the sizes ---------------------------------------------------------------------------------------

def test_the_widest_record_of_the_third_amendment_fits_the_caps_as_they_stand():
    whole = cbm.max_width_aim_source()
    assert len(fx.dumps(whole)) == 11932
    rec = team(whole, 9)
    assert len(fx.dumps(rec["s"])) <= 16384 and all(len(fx.dumps(part)) <= 16384 for part in rec["o"])
    assert (te.record_cap("combat", 9), te.body_cap("combat")) == (163840, 328160)
    body = fx.body("combat", "ffa", rec)
    assert len(fx.body_bytes(body)) <= 328160
    te.parse_team_envelope(body, "combat")
    assert said(rec, 9) is None
