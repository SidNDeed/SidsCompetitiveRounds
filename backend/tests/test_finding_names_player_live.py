"""Whom a finding of the seat, identity and combat lanes is about, on a real
PostgreSQL 16, through each lane's own per-game function and compiled rules: the
answer about the player an earlier finding names, and the item that stays, in
the finding and in the open flag, when only the other player is found.

The case, its marker and its skip rule are test_admin_cheat_page_db.py's
(`live`); the games and readers are test_flag_unfound_live.py's, the rules and
records test_finding_names_player_unit.py's. The card lane's case is in
test_card_evidence_live.py, the sitting pass's in test_seat_evidence_live.py.
Rules, players, keys and values are MADE UP."""

import json
import os
from datetime import datetime, timedelta, timezone

import pytest

import combat_evidence as cbe
import review_rules as rr
import review_testkit as tk
import test_finding_names_player_unit as fu
import test_flag_unfound_live as t
import test_no_answer_live as na
from test_admin_cheat_page_db import live  # noqa: F401  (the suite's own case and skip rule)
from test_flag_unfound_live import pair, trigger  # noqa: F401

HIGH, FINE = 778, 1
LANES = ("combat", "identity", "seat")


@pytest.fixture(scope="module")
def sets(tmp_path_factory):
    """The made-up rules, armed, compiled three times: three rule sets of one text."""
    tmp = tmp_path_factory.mktemp("whom_live")
    doc = fu.whom_doc()
    for r in doc["rules"]:
        if r["id"] in fu.RULE.values():
            r["post"] = True
            r["post_since"] = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = []
    for name in ("one", "two", "three"):
        store, rev = tk.build_revision(tmp, doc, fu.whom_cases(), name=name)
        out.append(rr.load_dir(os.path.join(store, "rules-" + rev)))
    assert len({rs.rev for rs in out}) == 3
    return out


async def _say(sm, lane, key, lo, hi, about_lo, about_hi):
    """What the two stored records say about each player."""
    if lane == "combat":
        return await na._aim(sm, key, lo, hi, about_lo, about_hi)
    payload = {"seat": fu.seat_payload, "identity": fu.identity_payload}[lane]
    for seat, value in ((lo, about_hi), (hi, about_lo)):            # each record speaks of the other seat
        n = await t._exec(sm, "UPDATE %s SET payload = CAST(:p AS jsonb) WHERE stable_game_key = :k "
                              "AND seat_player_id = :s" % t.TABLE[lane], p=json.dumps(payload(value)), k=key, s=seat)
        assert n == 1


def _details(row):
    return t.se._jsonv(row["details"])


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("named", (True, False), ids=("lower id", "higher id"))
@pytest.mark.parametrize("own,other,state", [
    (FINE, FINE, "not_found"), (FINE, None, "not_found"), (None, FINE, "no_answer"), (None, None, "no_answer")])
def test_a_flag_is_answered_for_the_player_it_names(live, pair, sets, lane, named, own, other, state):  # noqa: F811
    lo, hi, rid = pair.lo, pair.hi, fu.RULE[lane]

    def order(mine, theirs):
        return (mine, theirs) if named else (theirs, mine)

    async def go():
        sm = live.sm
        key, _mid, _room = await t._game(sm, lane, lo, hi)
        dk = t._dedup(lane, key, lo, hi)
        await _say(sm, lane, key, lo, hi, *order(HIGH, FINE))
        await t._judge(sm, lane, key, lo, hi, sets[0])
        one = await t._finding(sm, dk, rid)
        await _say(sm, lane, key, lo, hi, *order(own, other))
        await t._judge(sm, lane, key, lo, hi, sets[1])
        two = await t._finding(sm, dk, rid)
        return one, two, await t._said(sm, one["flag_id"], sets[1])
    one, two, said = live.run(go())
    assert one["flag_id"] is not None and _details(one)["subject_is_lo"] == [named]
    assert said == state and two["unfound_rev"] == (sets[1].rev if state == "not_found" else None)
    assert _details(two) == _details(one)


# One rule set judges a game again only while the game is not final and only where what the lane's pass compares moved.
# Both records are there from the first judging on, so the game is final at once: the case opens it again.
MOVED = {"seat": "UPDATE seat_evidence_games SET signature = '', finalized_at = NULL WHERE stable_game_key = :k",
         "identity": "UPDATE identity_clock_games SET signature = '', finalized_at = NULL WHERE stable_game_key = :k",
         "combat": "UPDATE combat_games SET readiness_sig = '', finalized_at = NULL WHERE stable_game_key = :k"}


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("named", (True, False), ids=("lower id", "higher id"))
@pytest.mark.parametrize("one_set", (True, False), ids=("one rule set", "three rule sets"))
def test_a_later_finding_about_the_other_player_keeps_the_first_ones_item(live, pair, trigger, sets, lane,  # noqa: F811
                                                                          named, one_set):
    """Found for one player; then for the other alone, with no answer about the
    first; then again with an answer about the first. Under one rule set the
    first player's item stays at the second judging, and the flag's new text is
    posted again. Under another rule set it goes, and the flag is not posted
    again."""
    lo, hi, rid = pair.lo, pair.hi, fu.RULE[lane]
    used = sets[:1] * 3 if one_set else sets

    def order(mine, theirs):
        return (mine, theirs) if named else (theirs, mine)

    async def go():
        sm, out = live.sm, []
        key, _mid, _room = await t._game(sm, lane, lo, hi)
        dk = t._dedup(lane, key, lo, hi)
        for rs, own, other in zip(used, (HIGH, None, FINE), (FINE, HIGH, HIGH)):
            await _say(sm, lane, key, lo, hi, *order(own, other))
            await t._exec(sm, MOVED[lane], k=key)
            await t._judge(sm, lane, key, lo, hi, rs)
            f = await t._finding(sm, dk, rid)
            (g,) = await t._rows(sm, "SELECT flag_details, discord_evidence_revision rev, discord_posted_at posted "
                                     "FROM flagged_matches WHERE id = :i", i=f["flag_id"])
            out.append((_details(f), t.se._jsonv(g["flag_details"]), g, await t._said(sm, f["flag_id"], rs)))
            if len(out) == 1:
                await t._exec(sm, "UPDATE flagged_matches SET discord_posted_at = now() WHERE id = :i", i=f["flag_id"])
        steams = {str(r["id"]): r["steam_id"] for r in await t._rows(
            sm, "SELECT id, steam_id FROM players WHERE id = :a OR id = :b", a=lo, b=hi)}
        return out, [steams[str(p)] for p in order(lo, hi)]
    ((d1, f1, _g1, s1), (d2, f2, g2, s2), (d3, f3, g3, s3)), (mine, theirs) = live.run(go())
    assert (s1, s2, s3) == ("found",) * 3
    kept = [named] if one_set else []
    assert [d["subject_is_lo"] for d in (d1, d2, d3)] == [[named], [not named] + kept, [not named]]
    assert d2["items"] == d3["items"] + (d1["items"] if one_set else []) and "notes" not in d3
    assert d2.get("notes") == ([fu.NOTE] if one_set else None)
    assert d2.get("kept") == ([False, True] if one_set else None) and "kept" not in d1 and "kept" not in d3
    # the flag says the same by Steam id, beside the items and in its line
    assert mine != theirs
    assert [f["about_steam_ids"] for f in (f1, f2, f3)] == [[mine], [theirs] + ([mine] if one_set else []), [theirs]]
    lines = f2["line"].splitlines()
    assert lines[0].startswith("(about player %s" % theirs)
    assert not one_set or lines[1].startswith("(kept from an earlier judging; about player %s" % mine)
    assert [f["items"] for f in (f1, f2, f3)] == [d["items"] for d in (d1, d2, d3)]
    assert [f["line"].splitlines().count(fu.NOTE) for f in (f1, f2, f3)] == [0, int(one_set), 0]
    assert (g2["rev"], g3["rev"]) == (2, 3)                         # each change of the text raised the revision
    if one_set:
        assert (g2["posted"], g3["posted"]) == (None, None)
    else:
        assert g2["posted"] is not None and g3["posted"] == g2["posted"]


class _OneMoreFailed:
    """A rule set of which one check more raised in every judging."""

    def __init__(self, rs):
        self._rs = rs

    def __getattr__(self, name):
        real = getattr(self._rs, name)
        if not name.startswith("evaluate_"):
            return real

        def run(*args):
            findings, fired, errors = real(*args)
            return findings, fired, errors + 1
        return run


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("first", (True, False), ids=("lower id", "higher id"))
@pytest.mark.parametrize("last,failed,kept", [
    ((None, HIGH), False, False), ((HIGH, None), False, True), ((None, HIGH), True, True)],
    ids=("the other one is found", "the same one is found", "a check failed between"))
def test_what_was_answered_for_one_of_two_players_stands_for_that_one(live, pair, sets, lane, first,  # noqa: F811
                                                                      last, failed, kept):
    """One rule set. Found for both players; then nobody is found, with an answer about `first` alone: the mark holds
    it for that one, and the page has no answer, for the other one has none. Then the other one is found while
    `first` cannot be judged: `first`'s item is not kept. The control: `first` is found again while the other one
    cannot be judged, and the other one's item is kept, for nothing was ever answered about them. A judging in which
    another check failed answers for nobody, so what it could read of `first` is not held against them later."""
    lo, hi, rid = pair.lo, pair.hi, fu.RULE[lane]

    async def go():
        sm, out = live.sm, []
        key, _mid, _room = await t._game(sm, lane, lo, hi)
        dk = t._dedup(lane, key, lo, hi)
        for own, other in ((HIGH, HIGH), (FINE, None), last):
            await _say(sm, lane, key, lo, hi, *((own, other) if first else (other, own)))
            await t._exec(sm, MOVED[lane], k=key)
            fails = failed and len(out) == 1
            await t._judge(sm, lane, key, lo, hi, _OneMoreFailed(sets[0]) if fails else sets[0])
            f = await t._finding(sm, dk, rid)
            out.append((_details(f), f["unfound_rev"], await t._said(sm, f["flag_id"], sets[0])))
        return out
    (d1, m1, s1), (d2, m2, s2), (d3, m3, s3) = live.run(go())
    assert t.se.whom_named(d1) == {True, False} and d2 == d1                 # control: both, and nothing is lost
    assert (m1, m2, m3) == (None, None if failed else t.se.UNFOUND_SIDE[first], None)
    assert (s1, s2, s3) == ("found", "no_answer", "found")
    found = first if last[0] == HIGH else not first
    assert d3["subject_is_lo"] == [found] + [not found] * kept
    assert d3.get("kept") == ([False, True] if kept else None) and ("notes" in d3) is kept


async def _review(sm, fid):
    assert await t._exec(sm, "UPDATE flagged_matches SET reviewed_at = now(), review_action = 'made_up' "
                             "WHERE id = :i", i=fid) == 1


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("named", (True, False), ids=("lower id", "higher id"))
@pytest.mark.parametrize("reviewed,states", [
    (True, ["found", "found", "no_answer", "no_answer"]),
    (False, ["found", "found", "found", "not_found"])], ids=("reviewed", "open"))
def test_what_is_said_of_a_flag_is_said_of_the_player_its_evidence_names(live, pair, sets, lane, named,  # noqa: F811
                                                                         reviewed, states):
    """Found for one player, twice; then for the other alone; then not found, with an answer about the other alone.
    A reviewed flag goes on showing the first player: the last two say nothing of that player. An open one shows
    whom its finding names, and has its answer each time."""
    lo, hi, rid = pair.lo, pair.hi, fu.RULE[lane]

    def order(mine, theirs):
        return (mine, theirs) if named else (theirs, mine)

    async def go():
        sm, out = live.sm, []
        key, _mid, _room = await t._game(sm, lane, lo, hi)
        dk = t._dedup(lane, key, lo, hi)
        for rs, own, other in zip(sets + sets[:1], (HIGH, HIGH, FINE, None), (FINE, FINE, HIGH, FINE)):
            await _say(sm, lane, key, lo, hi, *order(own, other))
            await t._exec(sm, MOVED[lane], k=key)
            await t._judge(sm, lane, key, lo, hi, rs)
            f = await t._finding(sm, dk, rid)
            if reviewed and not out:
                await _review(sm, f["flag_id"])
            flag = t.se._jsonv((await t._flag(sm, f["flag_id"]))["flag_details"])
            out.append((_details(f)["subject_is_lo"], flag["subject_is_lo"], f["unfound_rev"],
                        await t._said(sm, f["flag_id"], rs)))
        return out
    out = live.run(go())
    assert [o[0] for o in out] == [[named], [named], [not named], [not named]]          # whom the finding names
    assert [o[1] for o in out] == ([[named]] * 4 if reviewed else [o[0] for o in out])  # whom the flag shows
    assert [o[2] for o in out] == [None, None, None, sets[0].rev]                       # the last one is marked
    assert [o[3] for o in out] == states


@pytest.mark.parametrize("lane", LANES)
@pytest.mark.parametrize("own,other,reviewed,state", [
    (HIGH, FINE, True, "no_answer"),           # found again, and now by name: nobody can tell it is the same player
    (HIGH, FINE, False, "found"),              # the open flag is written again, with the name
    (FINE, FINE, True, "not_found"),           # both players were answered for
    (FINE, None, True, "no_answer")])
def test_a_flag_from_before_the_names_is_said_no_more_of_than_is_known(live, pair, sets, lane, own,  # noqa: F811
                                                                       other, reviewed, state):
    """The finding and its flag as they were written before the items held names, then one judging."""
    lo, hi, rid = pair.lo, pair.hi, fu.RULE[lane]

    async def go():
        sm = live.sm
        key, _mid, _room = await t._game(sm, lane, lo, hi)
        dk = t._dedup(lane, key, lo, hi)
        await _say(sm, lane, key, lo, hi, HIGH, FINE)
        await t._judge(sm, lane, key, lo, hi, sets[0])
        f = await t._finding(sm, dk, rid)
        assert await t._exec(sm, "UPDATE seat_evidence_findings SET details = details - 'subject_is_lo' "
                                 "WHERE id = :i", i=f["id"]) == 1
        assert await t._exec(sm, "UPDATE flagged_matches SET flag_details = flag_details - 'subject_is_lo' "
                                 "- 'about_steam_ids' WHERE id = :i", i=f["flag_id"]) == 1
        before = await t._said(sm, f["flag_id"], sets[0])
        if reviewed:
            await _review(sm, f["flag_id"])
        await _say(sm, lane, key, lo, hi, own, other)
        await t._judge(sm, lane, key, lo, hi, sets[1])
        return before, await t._said(sm, f["flag_id"], sets[1])
    assert live.run(go()) == ("found", state)  # before it is judged again flag and finding hold the same evidence


@pytest.mark.parametrize("lower_first", (True, False), ids=("lower id first", "higher id first"))
def test_a_flag_names_the_same_player_whoever_stands_first_in_the_match(live, pair, sets, lower_first):  # noqa: F811
    lo, hi, rid = pair.lo, pair.hi, fu.RULE["seat"]

    async def go():
        sm = live.sm
        key, mid, _room = await t._game(sm, "seat", lo, hi)
        first, second = (lo, hi) if lower_first else (hi, lo)
        assert await t._exec(sm, "UPDATE matches SET player1_id = :a, player2_id = :b WHERE id = :m",
                             a=first, b=second, m=mid) == 1
        await _say(sm, "seat", key, lo, hi, HIGH, FINE)
        await t._judge(sm, "seat", key, lo, hi, sets[0])
        f = await t._finding(sm, t._dedup("seat", key, lo, hi), rid)
        (g,) = await t._rows(sm, "SELECT flag_details FROM flagged_matches WHERE id = :i", i=f["flag_id"])
        (p,) = await t._rows(sm, "SELECT steam_id FROM players WHERE id = :a", a=lo)
        return _details(f), t.se._jsonv(g["flag_details"]), p["steam_id"]
    det, flag, lower = live.run(go())
    assert det["subject_is_lo"] == [True] and flag["about_steam_ids"] == [lower]


def test_an_unposted_finding_keeps_the_item_too(live, pair, sets):  # noqa: F811
    """The flag is not what holds the item: a finding with none keeps it as well."""
    lo, hi, rid = pair.lo, pair.hi, fu.RULE["combat"]

    async def go():
        sm = live.sm
        key, _mid, _room = await t._game(sm, "combat", lo, hi)
        dk = cbe.dedup_key(key, lo, hi)
        await _say(sm, "combat", key, lo, hi, HIGH, FINE)
        await t._judge(sm, "combat", key, lo, hi, sets[0])
        await t._exec(sm, "UPDATE seat_evidence_findings SET flag_id = NULL WHERE dedup_key = :k", k=dk)
        await _say(sm, "combat", key, lo, hi, None, HIGH)
        await t._exec(sm, MOVED["combat"], k=key)
        await t._judge(sm, "combat", key, lo, hi, sets[0])
        return _details(await t._finding(sm, dk, rid))
    assert live.run(go())["subject_is_lo"] == [False, True]
