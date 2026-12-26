"""A flagged finding whose check cannot be tested on a later judging, on a real
PostgreSQL 16: the mark holds the time alone and the flag says "no answer",
never "finds nothing here now". The seat, identity and combat lanes' own
per-game functions, and the combat lane's compiled rule about one player of a
game while the other's value is not known.

The case, its marker and its skip rule are test_admin_cheat_page_db.py's
(`live`), the made-up rules, games and readers test_flag_unfound_live.py's. The
card lane's case is in test_card_evidence_live.py, the sitting pass's in
test_seat_evidence_live.py. Rules, players, keys and values are MADE UP."""

import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest

import review_rules as rr
import review_testkit as tk
import test_flag_unfound_live as t
import test_no_answer_unit as nu
from test_admin_cheat_page_db import live  # noqa: F401  (the suite's own case and skip rule)
from test_flag_unfound_live import pair  # noqa: F401

TIMES = ("rules_rev", "first_found_at", "computed_at", "changed_at", "details", "flag_id")


async def _finding(sm, dedup, rule_id):
    (f,) = await t._rows(sm, "SELECT id, rules_rev, first_found_at, computed_at, changed_at, details, flag_id, "
                             "unfound_rev, unfound_at FROM seat_evidence_findings "
                             "WHERE scope = 'game' AND dedup_key = :k AND rule_id = :r", k=dedup, r=rule_id)
    return f


def _kept(f):
    return {k: f[k] for k in TIMES}


@pytest.mark.parametrize("lane", t.LANES)
@pytest.mark.parametrize("counts,state", [
    ((2, 2), "not_found"),                                    # the control: every row answered
    ((2, 1), "no_answer"), ((2, 0), "no_answer"), ((0, 0), "no_answer")])
def test_a_check_that_left_a_row_open_gives_no_answer(live, pair, lane, counts, state):  # noqa: F811
    lo, hi, rid = pair.lo, pair.hi, t.RULES[lane][0].id

    async def go():
        sm = live.sm
        key, _mid, _room = await t._game(sm, lane, lo, hi)
        dk = t._dedup(lane, key, lo, hi)
        rs = t._RS(t.REVS[0])
        rs.fire = [(rid, 1)]
        await t._judge(sm, lane, key, lo, hi, rs)
        one = await _finding(sm, dk, rid)
        flag = await t._flag(sm, one["flag_id"])
        rs = t._RS(t.REVS[1])
        rs.counts = {rid: counts}
        await t._judge(sm, lane, key, lo, hi, rs)
        two = await _finding(sm, dk, rid)
        return one, two, await t._said(sm, one["flag_id"], rs), flag, await t._flag(sm, one["flag_id"])
    one, two, said, before, after = live.run(go())
    assert one["flag_id"] is not None and one["unfound_at"] is None
    assert said == state
    assert two["unfound_rev"] == (t.REVS[1] if state == "not_found" else None)
    assert two["unfound_at"] > two["computed_at"]
    assert _kept(two) == _kept(one) and after == before      # first and last found times, items and flag as they were


@pytest.mark.parametrize("lane", t.LANES)
def test_an_answer_of_an_earlier_rule_set_does_not_stand_for_one_that_has_none(live, pair, lane):  # noqa: F811
    lo, hi, rid = pair.lo, pair.hi, t.RULES[lane][0].id

    async def go():
        sm = live.sm
        key, _mid, _room = await t._game(sm, lane, lo, hi)
        dk, said = t._dedup(lane, key, lo, hi), []
        for rev, fire, counts in zip(t.REVS, ([(rid, 1)], [], []), ({}, {}, {rid: (2, 1)})):
            rs = t._RS(rev)
            rs.fire, rs.counts = fire, counts
            await t._judge(sm, lane, key, lo, hi, rs)
            f = await _finding(sm, dk, rid)
            said.append((await t._said(sm, f["flag_id"], rs), f["unfound_rev"]))
        return said
    assert live.run(go()) == [("found", None), ("not_found", t.REVS[1]), ("no_answer", None)]


@pytest.mark.parametrize("lane", t.LANES)
def test_an_error_still_answers_for_no_check(live, pair, lane):  # noqa: F811
    """The rule followed answered every row; another check of the judging failed."""
    lo, hi, rid, other = pair.lo, pair.hi, t.RULES[lane][0].id, t.RULES[lane][1].id

    async def go():
        sm = live.sm
        key, _mid, _room = await t._game(sm, lane, lo, hi)
        rs = t._RS(t.REVS[0])
        rs.fire = [(rid, 1)]
        await t._judge(sm, lane, key, lo, hi, rs)
        rs = t._RS(t.REVS[1])
        rs.errors, rs.counts = 1, {other: (0, 0)}
        await t._judge(sm, lane, key, lo, hi, rs)
        f = await _finding(sm, t._dedup(lane, key, lo, hi), rid)
        return f["unfound_rev"], f["unfound_at"] is not None, await t._said(sm, f["flag_id"], rs)
    assert live.run(go()) == (None, True, "no_answer")


# -- one player known, the other not: the combat lane, whose findings name their player -------------------

@pytest.fixture(scope="module")
def aims(tmp_path_factory):
    """The made-up aim rule, armed, compiled twice: two rule sets of one text."""
    tmp = tmp_path_factory.mktemp("aims")
    doc = nu.aim_doc()
    for r in doc["rules"]:
        if r["id"] == nu.ID_AIM:
            r["post"] = True
            r["post_since"] = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cases = tk.quiet_cases() + [{"combat": nu.aim_records(nu.LEVEL + 1, 0), "fire": [nu.ID_AIM]}]
    out = []
    for name in ("one", "two"):
        store, rev = tk.build_revision(tmp, doc, cases, name=name)
        out.append(rr.load_dir(os.path.join(store, "rules-" + rev)))
    assert out[0].rev != out[1].rev
    return out


async def _aim(sm, key, lo, hi, first, second):
    """What the two stored records say of each player's own aim."""
    for seat, r in zip((lo, hi), nu.aim_records(first, second)):
        n = await t._exec(sm, "UPDATE combat_evidence SET payload = CAST(:p AS jsonb) "
                              "WHERE stable_game_key = :k AND seat_player_id = :s",
                          p=json.dumps(r["rec"]), k=key, s=seat)
        assert n == 1


@pytest.mark.parametrize("named", ("lower id", "higher id"))
@pytest.mark.parametrize("own,other,state", [
    (1, 1, "not_found"),
    (1, None, "not_found"),                    # the player the flag names is known, the other one is not
    (None, 1, "no_answer"),                    # the other one is known, the player named is not
    (None, None, "no_answer")])
def test_a_combat_flag_is_answered_for_the_player_it_names(live, pair, aims, named, own, other, state):  # noqa: F811
    lo, hi = pair.lo, pair.hi
    order = (lambda mine, theirs: (mine, theirs)) if named == "lower id" else (lambda mine, theirs: (theirs, mine))

    async def go():
        sm = live.sm
        key, _mid, _room = await t._game(sm, "combat", lo, hi)
        dk = t._dedup("combat", key, lo, hi)
        await _aim(sm, key, lo, hi, *order(nu.LEVEL + 1, 0))
        await t._judge(sm, "combat", key, lo, hi, aims[0])
        one = await _finding(sm, dk, nu.ID_AIM)
        await _aim(sm, key, lo, hi, *order(own, other))
        await t._judge(sm, "combat", key, lo, hi, aims[1])
        two = await _finding(sm, dk, nu.ID_AIM)
        return one, two, await t._said(sm, one["flag_id"], aims[1])
    one, two, said = live.run(go())
    assert one["flag_id"] is not None
    assert t.se._jsonv(one["details"])["subject_is_lo"] == [named == "lower id"]
    assert said == state and two["unfound_rev"] == (aims[1].rev if state == "not_found" else None)
    assert two["unfound_at"] > two["computed_at"] and _kept(two) == _kept(one)


def test_the_identity_lane_waits_for_both_records(live, pair):  # noqa: F811
    """An older identity finding holds the place of a record and no word of the
    player it is about, and that place is proved for the last judging alone:
    with one record open there is no answer, whichever record it is."""
    lo, hi, rid = pair.lo, pair.hi, t.RULES["identity"][0].id

    async def go():
        sm = live.sm
        key = "r478_identity_" + uuid.uuid4().hex[:8]
        _mid, room = await t.r2a._game(sm, lo, hi)
        await t._record(sm, "identity", key, room, lo, hi)
        rs = t._RS(t.REVS[0])
        rs.fire = [(rid, 1)]
        await t._judge(sm, "identity", key, lo, hi, rs)
        await t._record(sm, "identity", key, room, hi, lo, first=False)
        rs = t._RS(t.REVS[1])
        rs.counts = {rid: (2, 1)}
        await t._judge(sm, "identity", key, lo, hi, rs)
        f = await _finding(sm, t._dedup("identity", key, lo, hi), rid)
        return await t._said(sm, f["flag_id"], rs)
    assert live.run(go()) == "no_answer"
