"""EVIDENCE-FORGET-1, first commit: a game with a deleted player is closed for
judging (seat_evidence.open_pair), and one number per day says how many of them
were never judged (evidence_forget.COUNT_CLOSED).

It wants LADDER_TEST_PG_DSN and SEAT_EVIDENCE_TEST_PG_DSN. The scene is deletion_scene.py's; the 2v2 and FFA days
are test_cheat_modes_sql_pg's world, the 2v2 and FFA games test_team_attach_pg's.
"""
import json
import re
import time
import types
import uuid

import pytest
from sqlalchemy import text

import card_evidence as cev
import card_measures as cm
import card_revision_kit as crk
import cheat_modes_kit as mk
import combat_evidence as cbev
import deletion_scene as ds
import evidence_forget as ef
import identity_clock_evidence as ice
import main
import mode_evidence as me
import review_rules as rr
import review_testkit as tk
import seat_evidence as se
import team_attach as ta
import team_evidence_fixtures as tfx
import test_alt_signals_delete_pg as ad
import test_card_evidence_live as cl
import test_cheat_modes_sql_pg as cms
import test_team_attach_pg as tap
import test_team_evidence_pg as tep
import test_team_pairs as ttp
import test_title_ladder_hooks_live as lh
from test_alt_signals_delete_pg import case, secret  # noqa: F401 -- fixtures
from test_card_evidence_live import live as card_live, revs as card_revs  # noqa: F401 -- fixtures
from test_cheat_modes_sql_pg import live, make_state, world  # noqa: F401 -- fixtures
from test_team_attach_pg import live as pairs_live  # noqa: F401 -- fixture

LANES = {"seat": (se, "evaluate_one", se.games_pass, "seat_evidence_games"),
         "card": (cev, "evaluate_card_game", cev.games_pass, "card_games"),
         "combat": (cbev, "evaluate_game", cbev.games_pass, "combat_games"),
         "identity_clock": (ice, "ice_evaluate_one", ice.ice_games_pass, "identity_clock_games")}
PURGE = {"seat": se.purge_pass, "card": cev.purge_pass, "combat": cbev.purge_pass, "identity_clock": ice.ice_purge_pass}
lanes = pytest.mark.parametrize("lane", sorted(LANES))


@pytest.fixture(scope="module")
def revs(tmp_path_factory):
    """Two loaded revisions of the suite's made-up rules."""
    out = []
    for n in (1, 2):
        doc = tk.synthetic_doc()
        doc["rules"].append({"id": "r0000b00%d" % n, "scope": "game", "subject": "seat", "effect": "flag",
                             "post": False, "post_since": None, "show": [["seat", "seat.index"]],
                             "when": tk.cmp(tk.M("seat.decided_hits"), "gt", tk.V(0)), "line": "made up {seat}"})
        # every record of the trial games has decided hits, so the added rule fires in each of them too
        cases = [dict(c, fire=sorted(c["fire"] + [doc["rules"][-1]["id"]])) for c in tk.quiet_cases()]
        store, rev = tk.build_revision(tmp_path_factory.mktemp("closed%d" % n), doc, cases)
        rs = rr.load_dir(store + "/rules-" + rev)
        out.append(rr.State(rs.rev, rs))
    return out


async def _judge(sm, lane, state):
    """The lane's pass, until it takes no game of this schema any more."""
    total = {}
    for _n in range(6):                                       # other tests' games share the queue
        for k, v in (await LANES[lane][2](sm, state)).items():
            total[k] = total.get(k, 0) + (v if isinstance(v, int) else 0)
    return total


async def _game_row(sm, lane, key):
    return await ds.one(sm, "SELECT CAST(g AS text) FROM %s g WHERE stable_game_key = :k" % LANES[lane][3], k=key)


# -- the games of two players ------------------------------------------------------------------

@lanes
def test_a_closed_game_is_tied_to_its_match_and_not_judged_for_the_first_time(case, revs, lane):  # noqa: F811
    async def body(sm):
        _s, p, one, two = await ds.scene(sm)
        await ds.gone(sm, p["G"])
        before = await ds.about(sm, p["L"], tables=ds.TOLD)
        await _judge(sm, lane, revs[0])
        rows = []
        async with sm() as db:
            for t in (one, two):
                rows.append((await db.execute(text(
                    "SELECT match_id, evaluated_rev FROM %s WHERE stable_game_key = :k" % LANES[lane][3]),
                    {"k": t.key})).one_or_none())
        return before, await ds.about(sm, p["L"], tables=ds.TOLD), rows, (one.match, two.match)
    before, after, (closed, control), (m1, m2) = ad._with(case, body)
    assert control is not None and control[0] == m2, "the control's game was not visited: this proves nothing"
    assert tuple(closed) == (m1, None) and after == before


@lanes
def test_the_record_of_the_one_who_stayed_outlives_the_wait_for_a_match(case, revs, lane):  # noqa: F811
    """A record of no match goes after some days; a closed game has its match, so its records stay."""
    table = ds.TABLE[lane]

    async def body(sm):
        _s, p, one, _two = await ds.scene(sm)
        async with sm() as db:                                # the same without a match: this one is to go
            await ds.record(db, lane, "ranked_%s_000009" % uuid.uuid4().hex[:8], "nowhere_r1", p["L"], p["G"])
            await db.commit()
        await ds.gone(sm, p["G"])
        await ds.setting(sm, table + "_purge", "1")
        await _judge(sm, lane, revs[0])
        await ds.do(sm, "UPDATE %s SET received_at = now() - interval '30 days' WHERE seat_player_id = :p" % table, p=p["L"])
        await PURGE[lane](sm)
        async with sm() as db:
            return one.key, (await db.execute(text(
                "SELECT stable_game_key FROM %s WHERE seat_player_id = :p" % table), {"p": p["L"]})).scalars().all()
    key, left = ad._with(case, body)
    assert left == [key]


@lanes
def test_a_new_rule_set_changes_nothing_about_the_other_player(case, revs, lane):  # noqa: F811
    """Judged once, then the opponent goes and another rule set is loaded."""
    async def body(sm):
        _s, p, one, two = await ds.scene(sm)
        await _judge(sm, lane, revs[0])
        first = [await _game_row(sm, lane, t.key) for t in (one, two)]
        await ds.gone(sm, p["G"])
        before = await ds.about(sm, p["L"])
        await _judge(sm, lane, revs[1])
        return first, [await _game_row(sm, lane, t.key) for t in (one, two)], before, await ds.about(sm, p["L"])
    first, second, before, after = ad._with(case, body)
    assert None not in first and second[1] != first[1], "the control was not judged again: this proves nothing"
    assert second[0] == first[0] and after == before


@lanes
def test_a_closed_game_does_not_hold_the_place_of_one_behind_it(case, revs, lane):  # noqa: F811
    """Both games are judged to their end, one is closed, and a new rule set is loaded. The closed game is the
    older one in the queue, and a pass takes one game: it has to be the open one behind it."""
    module, _fn, one_pass, table = LANES[lane]

    async def body(sm):
        _s, p, one, two = await ds.scene(sm)
        await _judge(sm, lane, revs[0])
        await ds.gone(sm, p["G"])
        for t, days in ((one, 901), (two, 900)):              # in front of every other test's game
            await ds.do(sm, "UPDATE %s SET processed_at = now() - make_interval(days => CAST(:d AS int)) "
                            "WHERE stable_game_key = :k" % table, d=days, k=t.key)
        before = [await _game_row(sm, lane, t.key) for t in (one, two)]
        await one_pass(sm, revs[1], limit=1)
        await one_pass(sm, revs[1], limit=1)
        return before, [await _game_row(sm, lane, t.key) for t in (one, two)]
    before, after = ad._with(case, body)
    assert None not in before and after[0] == before[0]
    assert after[1] != before[1], "%s: the closed game kept the place in every pass" % module.__name__


@lanes
def test_a_visit_is_rolled_back_when_the_deletion_ends_meanwhile(case, revs, lane, monkeypatch):  # noqa: F811
    mod, fn = LANES[lane][:2]
    real = getattr(mod, fn)

    async def body(sm):
        _s, p, one, _two = await ds.scene(sm)
        before = await ds.about(sm, p["L"], tables=ds.TOLD)

        async def visit(db, key, *args):
            got = await real(db, key, *args)
            if key == one.key:
                await ds.gone(sm, p["G"])
            return got
        monkeypatch.setattr(mod, fn, visit)
        stats = await _judge(sm, lane, revs[0])
        return stats, before, await ds.about(sm, p["L"], tables=ds.TOLD)
    stats, before, after = ad._with(case, body)
    assert stats.get("closed") == 1 and after == before


def test_a_finding_of_a_closed_game_is_not_posted(case, monkeypatch):  # noqa: F811
    rule = types.SimpleNamespace(id="r1", effect="flag", post=True, post_since=None, sitting=None)
    rs = types.SimpleNamespace(rev="rev1", rule=lambda _i: rule)
    monkeypatch.setattr(se, "review_flag_payload", lambda *_a, **_k: {"rule_id": "r1"})

    async def body(sm):
        _s, p, one, two = await ds.scene(sm)
        await ds.gone(sm, p["G"])
        said = []
        for t in (one, two):
            async with sm() as db:
                said.append(await se.post_finding(db, t.found["both"], rs))
                await db.commit()
        return said, await ds.one(sm, "SELECT count(*) FROM flagged_matches WHERE match_id = :m", m=one.match)
    assert ad._with(case, body) == (["closed", "posted"], 0)


@lanes
def test_a_visit_is_rolled_back_when_a_player_of_no_part_in_it_is_deleted_meanwhile(  # noqa: F811
        case, revs, lane, monkeypatch):
    """C is in neither player's games. Which other games a judging reads differs by lane and by rule, so every lane
    asks for all deleted accounts. The next pass judges the game."""
    mod, fn = LANES[lane][:2]
    real, sql = getattr(mod, fn), "SELECT evaluated_rev FROM %s WHERE stable_game_key = :k" % LANES[lane][3]

    async def body(sm):
        _s, p, one, _two = await ds.scene(sm)
        before = await ds.about(sm, p["L"], tables=ds.TOLD)

        async def visit(db, key, *args):
            got = await real(db, key, *args)
            if key == one.key:
                seen.append(key)
                if len(seen) == 1:
                    await ds.gone(sm, p["C"])
            return got
        seen = []
        monkeypatch.setattr(mod, fn, visit)
        state = revs[0]
        for _n in range(6):                                   # other tests' games share the queue
            stats = await LANES[lane][2](sm, state)
            if seen:
                break
        first = await ds.about(sm, p["L"], tables=ds.TOLD), await ds.one(sm, sql, k=one.key), len(seen)
        await _judge(sm, lane, state)
        return stats, before, first, await ds.one(sm, sql, k=one.key)
    stats, before, (after, rev, visits), judged = ad._with(case, body)
    assert visits == 1 and stats.get("closed", 0) >= 1 and after == before and rev is None
    assert judged is not None, "the game is not judged at the next pass either"


# -- the windows of the player who stays, over a change of the rule set --------------------------

async def _windows(sm, pid):
    """Every window finding about `pid`: (source, coverage, last day, rule) -> (its numbers, its rule set)."""
    out = {}
    for r in await cl._rows(sm, "SELECT dedup_key k, rule_id r, rules_rev v, details d FROM seat_evidence_findings "
                                " WHERE domain = 'card' AND starts_with(dedup_key, :p)", p="card win %s|" % pid):
        _who, source, coverage, _profile, day = r["k"].split("|")
        (item,) = ds.jv(r["d"])["items"]
        out[source, coverage, day, r["r"]] = item["hands"], item["games"], r["v"]
    return out


async def _story(sm, sets, deleted, ago=(3, 2, 0), one_sided=False, facts=None):
    """L played G three days ago and O two days ago (`ago`), judged under sets[0]. Then G deletes the account, or
    not. L plays O again today, and sets[1] is loaded. Half of L's findings are flagged. `one_sided`: O sends no
    record, so L's games with O are of another class (coverage) than the one with G. `facts`: takes G's id. Returns
    L's windows before the deletion, after it, and at the end; the days; and the flagged findings' and flags' text
    at both."""
    el, g, o = ad._sid(), ad._sid(), ad._sid()
    ids = await cl._players(sm, el, g, o)
    if facts is not None:
        facts["G"] = str(ids[g])
    rec, mirror, census = cl._pair()
    await cl._register(sm, crk.census_dump(census.cards))

    async def played(other, days):
        key = "ranked_cardh%s_000001" % uuid.uuid4().hex[:8]
        await cl._store(sm, ids, el, other, key, rec)
        if other == g or not one_sided:
            await cl._store(sm, ids, other, el, key, mirror)
        mid = await cl._match(sm, ids, el, other, key + "_r5", minutes_ago=10 + days * 1440, sc="off")
        return mid, str(await cl._scalar(sm, "SELECT (ended_at AT TIME ZONE 'UTC')::date FROM matches WHERE id = :m", m=mid))

    async def judged(state):
        for _n in range(3):
            assert not cl._errors(await cev.games_pass(sm, state))
        return await _windows(sm, ids[el])

    async def flagged():
        return await cl._rows(sm, "SELECT CAST(f AS text) f, CAST(m AS text) m FROM seat_evidence_findings f "
                                  "  JOIN flagged_matches m ON m.id = f.flag_id "
                                  " WHERE starts_with(f.dedup_key, :p) ORDER BY 1", p="card win %s|" % ids[el])
    (mid, d1), (_m, d2) = await played(g, ago[0]), await played(o, ago[1])
    stood = await judged(sets[0])
    async with sm() as db:
        flag = (await lh._insert(db, "flagged_matches", {
            "match_id": mid, "player_steam_ids": [el, g], "flag_reason": "review",
            "flag_details": json.dumps({"rule_id": crk.ID_WIN})}))["id"]
        await db.execute(text("UPDATE seat_evidence_findings SET flag_id = :f WHERE starts_with(dedup_key, :p)"),
                         {"f": flag, "p": "card win %s|self|" % ids[el]})
        await db.commit()
    was = await flagged()
    if deleted:
        await ds.gone(sm, ids[g])
    same = await judged(sets[0])
    async with sm() as db:
        stands = {k.split("|")[-1] for _s, k, _r in await cev._on_closed(db, sets[1].ruleset.rev, {str(ids[el])})}
    _m, d3 = await played(o, ago[2])
    end = await judged(sets[1])
    return types.SimpleNamespace(stood=stood, same=same, end=end, days=(d1, d2, d3), was=was, now=await flagged(),
                                 stands=stands, revs=[s.ruleset.rev for s in sets])


def _both_ways(card_live, sets, **how):  # noqa: F811
    return [card_live.run(_story(card_live.sm, sets, deleted, **how)) for deleted in (True, False)]


def _at(windows, day):
    """(hands, games, rule set) per source of the windows that end on `day`."""
    return {k[0]: v for k, v in windows.items() if k[2] == day}


def test_a_window_wholly_before_the_change_is_the_same_with_and_without_the_deletion(card_live, card_revs):  # noqa: F811
    gone, there = _both_ways(card_live, (card_revs.shadow, card_revs.again))
    assert {k[2] for k in gone.stood} == set(gone.days[:2])
    assert gone.same == gone.stood == there.same == there.stood              # literally, the rule set's name too


def test_a_window_across_the_change_stands_as_it_was_and_is_not_written_again(card_live, card_revs):  # noqa: F811
    """Named difference: without the deletion the new rule set writes the finding again, under its own name. With it
    the finding keeps the old set's name, its numbers, its flag and the flag's post."""
    gone, there = _both_ways(card_live, (card_revs.shadow, card_revs.again))
    old, new = gone.revs
    assert gone.stands == set(gone.days[:2]) and there.stands == set()       # a closed game alone makes a finding stand
    for day in gone.days[:2]:
        a, b = _at(gone.end, day), _at(there.end, day)
        assert a == _at(gone.stood, day) and {v[2] for v in a.values()} == {old}
        assert {v[2] for v in b.values()} == {new}
        assert {k: v[:2] for k, v in a.items()} == {k: v[:2] for k, v in b.items()}   # whom, which window, its numbers
    assert gone.was and gone.now == gone.was                                 # flagged: neither marked nor posted again
    # the second named difference: a new window with the closed game on one of its days says nothing
    assert _at(gone.end, gone.days[2]) == {}
    assert {v[1:] for v in _at(there.end, there.days[2]).values()} == {(3, new)}


def test_a_window_finding_stands_when_the_other_games_player_is_deleted_meanwhile(  # noqa: F811
        card_live, card_revs, monkeypatch):
    """L's windows span a game with G and one with O, and the new rule set has no window rule. While L's game with O is
    judged under it, G's deletion commits behind the reading of the closed games (_on_closed) and before the findings
    it withdraws are removed. That visit is rolled back; at the next one the game with G is closed, and L's findings
    over it stand as they were. Without the deletion the same visit removes them."""
    sm, on_closed = card_live.sm, cev._on_closed

    async def told(deleted):
        el, g, o = ad._sid(), ad._sid(), ad._sid()
        ids = await cl._players(sm, el, g, o)
        rec, mirror, census = cl._pair()
        await cl._register(sm, crk.census_dump(census.cards))
        keys = {}
        for other, days in ((g, 3), (o, 2)):
            key = keys[other] = "ranked_cardh%s_000001" % uuid.uuid4().hex[:8]
            await cl._store(sm, ids, el, other, key, rec)
            await cl._store(sm, ids, other, el, key, mirror)
            await cl._match(sm, ids, el, other, key + "_r5", minutes_ago=10 + days * 1440, sc="off")
        for _n in range(3):
            assert not cl._errors(await cev.games_pass(sm, card_revs.shadow))
        stood, went = await _windows(sm, ids[el]), []
        lo, hi = sorted((ids[el], ids[o]), key=str)

        async def read_then_gone(db, rev, subjects):
            got = await on_closed(db, rev, subjects)
            if deleted and not went:
                went.append(got)
                await ds.gone(sm, ids[g])
            return got
        rules = card_revs.nowindow.ruleset
        said = []
        with monkeypatch.context() as m:
            m.setattr(cev, "_on_closed", read_then_gone)
            for _n in range(2):
                async with sm() as db:
                    said.append((await se.visit(db, (lo, hi), rules, lambda rs: cev.evaluate_card_game(
                        db, keys[o], lo, hi, rs)))[0])
                said.append(await _windows(sm, ids[el]))
        return stood, went, said, len(went)
    stood, went, (first, one, second, two), n = card_live.run(told(True))
    # every window that ends on or behind the game with G rests on it
    assert stood and n == 1 and went == [frozenset()], "the deletion did not fall behind the reading: this proves nothing"
    assert (first, second) == ("closed", "final") and one == stood and two == stood
    there, _went, (first, one, _second, _two), n = card_live.run(told(False))
    assert there and n == 0 and first == "final" and one == {}, "the rule set withdraws nothing: this proves nothing"


def test_a_window_wholly_behind_the_change_is_the_same_with_and_without_the_deletion(card_live, card_revs):  # noqa: F811
    """Every game was judged under the set that is loaded, so the closed game's rows are of that set."""
    gone, there = _both_ways(card_live, (card_revs.again, card_revs.again))
    assert gone.end == there.end and {v[1] for v in _at(gone.end, gone.days[2]).values()} == {3}


def test_no_new_finding_arises_from_the_rows_of_an_older_rule_set(card_live, card_revs):  # noqa: F811
    """The old set had no window rule. Known limit: what the new set would have raised over the closed game's day
    is not raised, not from the old rows and not from the other games alone."""
    gone, there = _both_ways(card_live, (card_revs.nowindow, card_revs.again))
    assert gone.stood == {} == gone.end
    assert [{v[1] for v in _at(there.end, d).values()} for d in there.days] == [{1}, {2}, {3}]


@pytest.fixture(scope="module")
def share_revs(tmp_path_factory):
    """Two sets whose window rule asks how far the rare cards are above what is expected, and one with a longer window."""
    tmp = tmp_path_factory.mktemp("share")

    def built(name, days=None, share=True):
        doc = crk.card_doc()
        if days is not None:
            doc["measure_params"][cm.WINDOW] = {cm.WINDOW_KEY: days}
        if share:
            (rule,) = [r for r in doc["rules"] if r["id"] == crk.ID_WIN]
            rule["when"] = crk.cmp(crk.M("b4.rar.dev.rare"), "gt", crk.V(3.2))
        return crk.load(*crk.build_card_revision(tmp, doc, name=name))
    return types.SimpleNamespace(first=built("first"), second=built("second"), long=built("long", 20, False))


@pytest.mark.parametrize("ordinary", [True, False])
def test_the_games_that_are_left_do_not_raise_what_all_of_them_would_not(card_live, share_revs, monkeypatch,  # noqa: F811
                                                                      ordinary):
    """L had lucky hands with O and ordinary ones with G. The numbers are made up: per game 5 rare cards are expected
    with a variance of 4, and there are 10 with O. So one game with O reads 2.5, two read 3.5, and with G's ordinary
    game 2.9; the rule asks for more than 3.2. Without the deletion nothing is found, so with it nothing either.
    The control: G's hands were as lucky (3.5 from the first two games on), and the rule does fire."""
    real, facts, fix = cm.contributions, {}, cm.W["fixed_point"]
    at = cm.RARITIES.index("rare")

    def made_up(view):
        seats = {str(p) for rf in view["facts"] for p in (rf.seat, rf.other)}
        rare = 5 if ordinary and facts["G"] in seats else 10
        rows = real(view)
        for row in rows:
            for part, value in (("obs", rare), ("exp", 5 * fix), ("var", 4 * fix)):
                row[part][at] = value
        return rows
    monkeypatch.setattr(cm, "contributions", made_up)
    gone, there = _both_ways(card_live, (share_revs.first, share_revs.second), facts=facts)
    assert gone.revs[0] != gone.revs[1]
    if ordinary:
        assert there.end == {} == there.stood, "found without the deletion too: this proves nothing"
        assert gone.end == {} == gone.stood
    else:
        assert _at(there.end, there.days[2]) and _at(gone.end, gone.days[1]) == _at(gone.stood, gone.days[1]) != {}
        assert _at(gone.end, gone.days[2]) == {}


@pytest.mark.parametrize("how", [{"ago": (9, 1, 0)}, {"one_sided": True}], ids=["nine days before", "another class"])
def test_a_closed_game_outside_the_window_silences_nothing(card_live, card_revs, how):  # noqa: F811
    """The window has nine days. Of three days in the first case the closed game lies on the first; the window that ends
    on the second still holds it, the one that ends on the third does not. In the second case the closed game is of
    another class than the windows. There a true new finding comes, the same as without the deletion."""
    gone, there = _both_ways(card_live, (card_revs.nowindow, card_revs.again), **how)
    last = _at(gone.end, gone.days[2])
    assert last and last == _at(there.end, there.days[2]) and {v[1:] for v in last.values()} == {(2, gone.revs[1])}
    second = {v[1] for v in _at(gone.end, gone.days[1]).values()}
    assert second == ({1} if "one_sided" in how else set())
    assert {v[1] for v in _at(there.end, there.days[1]).values()} == ({1} if "one_sided" in how else {2})


def test_a_finding_of_a_longer_window_stands_where_the_new_one_speaks(card_live, card_revs, share_revs):  # noqa: F811
    """The old window had twenty days, the new one has nine: the closed game is in the old one alone. The new set does
    judge the window that ends on the second day, and must not write over what stands there."""
    gone, there = _both_ways(card_live, (share_revs.long, card_revs.again), ago=(12, 2, 0))
    old, new = gone.revs
    stood = _at(gone.stood, gone.days[1])
    assert {v[1:] for v in stood.values()} == {(2, old)} and _at(gone.end, gone.days[1]) == stood
    assert {v[1:] for v in _at(there.end, there.days[1]).values()} == {(1, new)}
    assert gone.was and gone.now == gone.was
    assert {v[1:] for v in _at(gone.end, gone.days[2]).values()} == {(2, new)}


# -- a pair's day ------------------------------------------------------------------------------

def _day_state(found):
    rule = types.SimpleNamespace(id="r1", effect="flag", post=False, post_since=None,
                                 sitting=(types.SimpleNamespace(name="sitting.rate_vs_own"), {"window_days": 9}))
    return rr.State("rev2", types.SimpleNamespace(
        rev="rev2", sitting_rules=[rule], rule=lambda _i: rule, sitting_items=lambda _r, _rows: found))


async def _no_rows(*_a):
    return []


async def _none_answered(*_a):
    return [], {}


async def _day_scene(sm, monkeypatch, meanwhile=None):
    """Stored: a finding of each pair's day, and a flagged one of G and L. The run
    finds the day of G and L again with other numbers, and no other day."""
    _s, p, one, two = await ds.scene(sm)
    key = {t.key: "|".join([*sorted((str(t.a), str(t.b))), str(ds.DAY)]) for t in (one, two)}
    async with sm() as db:
        for t in (one, two):
            await ds.finding(db, "sitting", "seat", key[t.key], {"items": [{"v": 1}]}, t.match)
        flag = await ds.flag_of(db, one.match, one.sa, one.sb, True, None)
        fid = await ds.finding(db, "sitting", "seat", key[one.key].replace(str(ds.DAY), str(ds.DAY)[:8] + "99"),
                               {"items": [{"v": 1}]}, one.match, flag)
        await db.commit()
    assert fid

    async def details(_db, _rs, _rule, _days, found, _failed):
        if meanwhile is not None:
            await ds.gone(sm, p["G"])
        return [(k, mid, {"items": items}) for k, mid, items in found]
    monkeypatch.setattr(se, "_sitting_rows", _no_rows)
    monkeypatch.setattr(se, "_sitting_details", details)
    monkeypatch.setattr(se, "_sitting_answered", _none_answered)
    monkeypatch.setitem(se._SITTINGS_RAN, "at", None)
    return p, _day_state([(key[one.key], one.match, [{"v": 7}])]), key[two.key]


@pytest.mark.parametrize("deleted", [True, False])
def test_a_pairs_closed_day_is_left_as_it_is(case, monkeypatch, deleted):  # noqa: F811
    async def body(sm):
        p, state, control = await _day_scene(sm, monkeypatch)
        if deleted:
            await ds.gone(sm, p["G"])
        before = await ds.about(sm, p["L"])
        stats = await se.sitting_pass(sm, state)
        return stats, before == await ds.about(sm, p["L"]), await ds.one(
            sm, "SELECT count(*) FROM seat_evidence_findings WHERE dedup_key = :k", k=control)
    stats, same, control = ad._with(case, body)
    assert stats["evaluated"] == 1 and control == 0, "the run removed nothing at all: this proves nothing"
    assert same is deleted


def test_a_day_is_rolled_back_when_a_deletion_ends_meanwhile(case, monkeypatch):  # noqa: F811
    async def body(sm):
        p, state, _control = await _day_scene(sm, monkeypatch, meanwhile=True)
        before = await ds.about(sm, p["L"])
        stats = await se.sitting_pass(sm, state)
        return stats, before == await ds.about(sm, p["L"])
    stats, same = ad._with(case, body)
    assert stats["evaluated"] == 0 and stats["rule_errors"] == 1 and same


# -- a player's day of 2v2 or FFA -----------------------------------------------------------------

both = pytest.mark.parametrize("mode", mk.MODES)
ALL_BACK = "UPDATE players SET deleted_at = NULL"            # the worlds use the same six players in every test


@pytest.fixture
def day_world(world):  # noqa: F811
    world.do(ALL_BACK)
    yield world
    world.do(ALL_BACK)


def _gone_in(w, name):
    w.do("UPDATE players SET deleted_at = now() WHERE id = CAST(:p AS uuid)", p=str(w.ids[name]))


@both
@pytest.mark.parametrize("deleted", [True, False])
def test_a_players_closed_day_is_not_judged(day_world, make_state, mode, deleted):  # noqa: F811
    cms._hit_days(day_world, mode, 60)
    if deleted:
        _gone_in(day_world, "A")
    out = day_world.run_pass(make_state(mk.hit_rule(mode)))
    assert out["evaluated"] == 1 and out["fired"] == len(day_world.findings()) == (0 if deleted else 1)


@both
@pytest.mark.parametrize("deleted", [True, False])
def test_a_players_finding_of_a_closed_day_is_left_as_it_is(day_world, make_state, mode, deleted):  # noqa: F811
    st = make_state(mk.hit_rule(mode))
    cms._hit_days(day_world, mode, 60)
    day_world.run_pass(st)
    before = day_world.findings()
    if deleted:
        _gone_in(day_world, "A")
    seats = "team_match_telemetry" if mode == "2v2" else "ffa_match_players"
    day_world.do("UPDATE %s SET bullets_hit = 20" % seats)     # the day would not be found again
    out = day_world.run_pass(st)
    assert len(before) == 1 and out["evaluated"] == 1
    assert day_world.findings() == (before if deleted else [])


@both
def test_a_players_day_is_rolled_back_when_a_deletion_ends_meanwhile(day_world, make_state, monkeypatch, mode):  # noqa: F811
    cms._hit_days(day_world, mode, 60)
    real = me.upsert_mode_finding

    async def store(*args):
        await ds.gone(day_world.sm, day_world.ids["A"])
        return await real(*args)
    monkeypatch.setattr(me, "upsert_mode_finding", store)
    out = day_world.run_pass(make_state(mk.hit_rule(mode)))
    assert out["rule_errors"] == 1 and day_world.findings() == []


@both
def test_a_finding_of_a_closed_2v2_or_ffa_game_is_not_posted(day_world, make_state, monkeypatch, mode):  # noqa: F811
    st = make_state(mk.hit_rule(mode, post=True))
    cms._hit_days(day_world, mode, 60)
    day_world.run_pass(st)                                    # stored; no mode posts yet
    (f,) = day_world.findings()
    monkeypatch.setattr(me, "MODE_POSTS", mk.MODES)           # else "refused" hides the rule

    async def post():
        async with day_world.sm() as db:
            word = await me.post_mode_finding(db, f["id"], st.ruleset)
            await db.rollback()
            return word
    assert day_world.live.run(post()) == "posted"
    _gone_in(day_world, "A")
    assert day_world.live.run(post()) == "closed"


# -- a 2v2 or FFA game ----------------------------------------------------------------------------

@pytest.fixture
def pairs(pairs_live):  # noqa: F811
    w = tap.World(pairs_live)
    w.do(ALL_BACK)
    yield w
    w.do(ALL_BACK)


@both
def test_a_closed_team_game_is_opened_and_tied_and_not_judged(pairs, mode):
    """Its records find their game like any other's; of the deleted player the game's row notes nothing."""
    if mode == "ffa":
        gid = pairs.game("ffa", "ffa_x_r7")
        pairs.combat("ffa", "ffa_x_000007", tap.HIT)
    else:                                                     # test_team_attach_pg's 2v2 game
        gid = pairs.game("2v2", "tm_x_120000_r3")
        pairs.combat("2v2", dict(zip("ABCD", ("tm_x_%d" % n for n in range(120000, 120004)))), {("A", "C"), ("B", "C")})
        pairs.do("UPDATE team_evidence SET payload = jsonb_set(payload, '{s,t0}', '7000')")
    pairs.listed(ttp.AIM, mode=mode)
    _gone_in(pairs, "C")
    out = pairs.attach()
    assert out["opened"] == 1 and out["attached"] >= 1 and pairs.tied()
    seen = ds.jv(pairs.row(gid)["seen"])
    assert seen[str(pairs.ids["C"])] == {} and all(v for k, v in seen.items() if k != str(pairs.ids["C"]))
    assert pairs.judge()["judged"] == 0 and pairs.findings() == []
    pairs.do(ALL_BACK)
    pairs.attach()
    assert pairs.judge()["judged"] == 1, "this proves nothing"


@pytest.mark.parametrize("what", ["the list is emptied", "the wait is over"])
def test_a_judged_team_game_is_not_judged_again(pairs, what):
    gid = pairs.game("ffa", "ffa_x_r7")
    pairs.combat("ffa", "ffa_x_000007", tap.HIT, send=None if what == "the list is emptied" else "AC")
    pairs.listed(ttp.AIM)
    pairs.attach()
    pairs.judge()
    before = pairs.findings()

    def again():
        if what == "the list is emptied":
            assert pairs.listed() == "replaced"
        else:                                                 # one record is enough from now on
            pairs.do("UPDATE team_evidence_games SET ended_at = now() - interval '8 days'")
        pairs.attach()
        return pairs.judge()["judged"], pairs.findings()
    _gone_in(pairs, "D")
    assert again() == (0, before) and pairs.row(gid)
    pairs.do(ALL_BACK)
    pairs.attach()
    assert pairs.judge()["judged"] == 1 and pairs.findings() != before, "this proves nothing"


def test_the_judging_is_rolled_back_when_a_deletion_ends_meanwhile(pairs, monkeypatch):
    pairs.game("ffa", "ffa_x_r7")
    pairs.combat("ffa", "ffa_x_000007", tap.HIT)
    pairs.listed(ttp.AIM)
    pairs.attach()
    real, calls = ta._read_game, []

    async def read(*args):
        calls.append(1)
        if len(calls) == 2:                                   # the storing reads the game once more
            await ds.gone(pairs.sm, pairs.ids["D"])
        return await real(*args)
    monkeypatch.setattr(ta, "_read_game", read)
    out = pairs.judge()
    assert len(calls) == 2 and (out["closed"], out["judged"], out["errors"]) == (1, 0, 0) and pairs.findings() == []


# -- a record that comes after the deletion ----------------------------------------------------------

def test_every_evidence_route_asks_for_players_who_are_there():
    """The five 1v1 and the one 2v2/FFA lookup of the players a record names."""
    with open(main.__file__, encoding="utf-8") as f:
        lines = [ln for ln in f if re.search(r"Player\.steam_id\.in_\(\[env\[", ln)]
    assert len(lines) == 6 and all("Player.deleted_at.is_(None)" in ln for ln in lines)


def test_a_deleted_player_seen_again_sends_no_record(case, secret):  # noqa: F811
    """The api gives a purged Steam id a row with the raw id and deleted_at."""
    async def body(sm):
        await ds.setting(sm, "team_evidence_accept", "1")
        sid, other = ad._sid(), ad._sid()
        await ad._player(sm, sid)
        await ad._player(sm, other)
        assert (await ad._delete(sm, sid))["status"] == "anonymized"
        back = await ds.seen_again(sm, sid)
        said = []
        for seat, second, key in ((sid, other, "room_closed_000101"), (other, sid, "room_closed_000102")):
            token = await tep._session(sm, seat)
            env = tfx.body("movement", "ffa", tfx.movement_record(1), seat=seat, others_=[second], key=key,
                           sign_key=ad.DELETE_SECRET)
            said.append(await tep._post(sm, "movement", env, token))
        return said, await ds.one(sm, "SELECT count(*) FROM team_evidence_others WHERE other_player_id = :p", p=back)
    said, named = ad._with(case, body)
    assert said[0] == (409, {"status": "not_ready"})
    assert said[1][0] == 200 and named == 0                   # the other player's record: an empty slot


# -- the number per day --------------------------------------------------------------------------------

async def _closed_today(sm):
    return int(await ds.one(sm, "SELECT COALESCE(sum(n), 0) FROM evidence_refusal_daily WHERE kind = 'closed' "
                                "AND status = 410 AND field = 'deleted.unjudged'"))


def test_a_deletion_counts_the_games_nobody_had_judged(case, secret):  # noqa: F811
    async def body(sm):
        s, _p, one, two = await ds.scene(sm)
        start = await _closed_today(sm)
        await ad._delete(sm, s["G"])
        first = await _closed_today(sm)
        await ad._delete(sm, s["L"])                          # the same game: closed already
        second = await _closed_today(sm)
        lo, hi = sorted((two.a, two.b), key=str)
        await ds.do(sm, "INSERT INTO combat_games (stable_game_key, pair_lo, pair_hi, evaluated_rev) "
                        "VALUES (:k, :lo, :hi, 'r')", k=two.key, lo=lo, hi=hi)
        await ad._delete(sm, s["C"])                          # one lane had judged it, the others not
        return first - start, second - start, await _closed_today(sm) - start, await ds.one(
            sm, "SELECT string_agg(CAST(e AS text), ' ') FROM evidence_refusal_daily e WHERE kind = 'closed'"), one, s
    first, second, third, text_, one, s = ad._with(case, body)
    assert (first, second, third) == (1, 1, 1)
    assert not any(w in text_ for w in (one.key, str(one.a), s["G"]))


def test_a_closed_team_game_counts_too(case, secret):  # noqa: F811
    async def body(sm):
        s = {n: ad._sid() for n in "GL"}
        p = {n: await ad._player(sm, sid) for n, sid in s.items()}
        start = await _closed_today(sm)
        await ds.do(sm, "INSERT INTO team_evidence_games (mode, game_id, ended_at, seen) VALUES ('2v2', "
                        "gen_random_uuid(), now(), jsonb_build_object(CAST(:a AS text), '{}'::jsonb, "
                        "CAST(:b AS text), '{}'::jsonb))", a=str(p["G"]), b=str(p["L"]))
        await ad._delete(sm, s["G"])
        return await _closed_today(sm) - start
    assert ad._with(case, body) == 1


@pytest.mark.parametrize("how", ["an error", "a held row"])
def test_the_count_never_stops_a_deletion(case, secret, monkeypatch, how):  # noqa: F811
    monkeypatch.setattr(ef, "DELETION_S", 0.5)

    async def body(sm):
        s, _p, _one, _two = await ds.scene(sm)
        async with sm() as holder:
            if how == "an error":
                monkeypatch.setattr(ef, "COUNT_CLOSED", text("SELECT no_such_column FROM players WHERE :p = :t"))
            else:
                await holder.execute(text(
                    "INSERT INTO evidence_refusal_daily (day, kind, status, field, mod_version, n, last_at) VALUES "
                    "((now() AT TIME ZONE 'UTC')::date, 'closed', 410, 'deleted.unjudged', 'other', 1, now()) "
                    "ON CONFLICT (day, kind, status, field, mod_version) DO UPDATE SET n = evidence_refusal_daily.n"))
            ans = await ad._delete(sm, s["G"])
            await holder.rollback()
        return ans["status"], await ds.one(sm, "SELECT count(*) FROM players WHERE steam_id = :s", s=s["G"])
    assert ad._with(case, body) == ("anonymized", 0)


# -- the steps' time ---------------------------------------------------------------------------------------

def test_the_steps_end_inside_the_deletions_own_time():
    now = time.monotonic()
    assert ef._until(None) <= time.monotonic() + ef.DELETION_S and ef._until(None) > now
    assert ef._until(now + 5) <= now + 5 - ef.KEPT_S          # little is left: no more than what is left over
    assert ef._until(now + 60) <= time.monotonic() + ef.DELETION_S
    assert ef.KEPT_S >= main._DELETION_ATTEMPT_MIN_S


def test_without_time_no_step_is_begun(case, secret, monkeypatch):  # noqa: F811
    """The deletion of an account whose budget is nearly used up goes through; nothing is even armed for the steps."""
    begun, real = [], main._deletion_arm_every_statement

    def arm(db, deadline):
        begun.append(deadline)
        return real(db, deadline)

    async def body(sm):
        s, _p, _one, _two = await ds.scene(sm)
        start = await _closed_today(sm)
        monkeypatch.setattr(ef, "KEPT_S", 99)                 # as if the budget left were under what is kept
        monkeypatch.setattr(main, "_deletion_arm_every_statement", arm)
        ans = await ad._delete(sm, s["G"])
        return ans["status"], await _closed_today(sm) - start
    assert ad._with(case, body) == ("anonymized", 0)
    assert len(begun) == 1, "the attempt's own arming alone"


def test_an_arming_inside_another_leaves_the_outer_one(case):  # noqa: F811
    async def body(sm):
        async with sm() as db:
            outer = main._deletion_arm_every_statement(db, time.monotonic() + 9)
            armed = {n: vars(db).get(n) for n in ("execute", "flush", "commit", "begin_nested")}
            main._deletion_arm_every_statement(db, time.monotonic() + 3)()
            same = {n: vars(db).get(n) for n in armed} == armed
            outer()
            return None not in armed.values(), same, any(n in vars(db) for n in armed)
    assert ad._with(case, body) == (True, True, False)
