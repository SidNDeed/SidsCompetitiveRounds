"""A flagged finding of a 2v2 or FFA day, on a real PostgreSQL 16: a reviewed
flag keeps its details, and a finding the pass no longer produces is marked, with
the rule set only where the player's day could be judged. No mode posts, so
every case takes the module's refusal out first (MODE_POSTS), as
test_cheat_modes_sql_pg.py does; the last case holds that refusal in place.

The world, its games and its made-up rules are that file's. C is the marked
player: his day of three days ago stands against four ordinary days."""

import asyncio
import types

import pytest
from sqlalchemy import text

import cheat_modes_kit as mk
import flag_now as fn
import mode_evidence as me
import review_rules as rr
import seat_evidence as se
import test_cheat_modes_sql_pg as t
from test_cheat_modes_sql_pg import live, make_state, world  # noqa: F401  (that suite's case and skip rule)

both = pytest.mark.parametrize("mode", mk.MODES)
SEATS = {"2v2": ("team_match_telemetry", "team_matches"), "ffa": ("ffa_match_players", "ffa_matches")}
TIMES = ("rules_rev", "first_found_at", "computed_at", "changed_at", "details", "flag_id")


@pytest.fixture
def posting(monkeypatch):
    monkeypatch.setattr(me, "MODE_POSTS", mk.MODES)


def _count(world, mode, day, who, column, value):  # noqa: F811
    """What `who`'s counter says in every game of that day; None: not reported."""
    seats, games = SEATS[mode]
    world.do("UPDATE %s AS s SET %s = CAST(:v AS int) FROM %s m WHERE m.id = s.match_id AND s.player_id = :p "
             "AND (m.ended_at AT TIME ZONE 'UTC')::date = :d" % (seats, column, games),
             v=value, p=world.ids[who], d=world.day(day))


def _hits(world, mode, who, hits):  # noqa: F811
    _count(world, mode, 3, who, "bullets_hit", hits)


def _said(world, flag, rs):  # noqa: F811
    async def run(sql, binds):
        async with world.sm() as db:
            return [dict(r) for r in (await db.execute(text(sql), binds)).mappings().all()]
    return world.live.run(fn.fn_read(run, [flag], rs, world.now.date())).get(str(flag), {}).get("state")


def _flag(world, flag):  # noqa: F811
    (f,) = world.rows("SELECT flag_details, reviewed_at FROM flagged_matches WHERE id = :i", i=flag)
    return f


def _raised(world, mode, st):  # noqa: F811
    """C's flagged finding, after one pass over his high day."""
    t._hit_days(world, mode, 60)
    out = world.run_pass(st)
    assert (out["fired"], out["rule_errors"], out["cut"]) == (1, 0, 0), out
    (f,) = world.findings()
    assert f["flag_id"] is not None and f["unfound_at"] is None and _said(world, f["flag_id"], st.ruleset) == "found"
    return f


@both
def test_a_reviewed_flag_keeps_the_details_its_verdict_was_given_on(world, make_state, posting, mode):  # noqa: F811
    st = make_state(mk.hit_rule(mode, post=True))
    flag = _raised(world, mode, st)["flag_id"]
    said = []
    for hits, reviewed in ((60, False), (70, False), (80, True)):
        _hits(world, mode, "C", hits)
        if reviewed:
            world.do("UPDATE flagged_matches SET reviewed_at = now() WHERE id = :i", i=flag)
        assert world.run_pass(st)["rule_errors"] == 0
        (f,) = world.findings()
        said.append((se._jsonv(f["details"])["items"][0]["hits"],
                     se._jsonv(_flag(world, flag)["flag_details"])["items"][0]["hits"]))
    assert said == [(120, 120), (140, 140), (160, 140)]          # the finding moves on, the reviewed flag does not


@both
def test_the_open_flag_follows_its_finding_to_a_newer_last_game(world, make_state, posting, mode):  # noqa: F811
    """A newer game with the same counts takes the place of the day's last one,
    which is made invalid: the finding says the same and names the newer game,
    and so does its open flag, one revision on and due to be posted again. A
    reviewed flag stays on the game its verdict was given on."""
    st = make_state(mk.hit_rule(mode, post=True))
    one = _raised(world, mode, st)
    games, said = [str(one["game_id"])], []
    for column in ("discord_posted_at", "reviewed_at"):
        games.append(world.game(mode, 3, [("A", 20, 20), ("B", 20, 20), ("C", 60, 20), ("D", 20, 20)]))
        world.do("UPDATE %s SET invalidated_at = now() WHERE id = CAST(:g AS uuid)" % SEATS[mode][1], g=games[-2])
        world.do("UPDATE flagged_matches SET %s = now() WHERE id = :i" % column, i=one["flag_id"])
        out = world.run_pass(st)
        assert (out["fired"], out["rule_errors"]) == (1, 0), out
        (f,) = world.findings()
        assert (f["id"], f["flag_id"], f["details"]) == (one["id"], one["flag_id"], one["details"])
        (flag,) = world.rows(
            "SELECT %s AS game, discord_posted_at AS posted, discord_evidence_revision AS revision "
            "FROM flagged_matches WHERE id = :i" % me.FLAG_COLUMN[mode], i=one["flag_id"])
        said.append((str(f["game_id"]), str(flag["game"]), flag["posted"], flag["revision"]))
    assert said == [(games[1], games[1], None, 2), (games[2], games[1], None, 2)]


@both
@pytest.mark.parametrize("own,other,state", [
    (20, 20, "not_found"),
    (20, None, "not_found"),                   # the player the flag names is known, another one is not
    (None, 20, "no_answer"),                   # the others are known, the player named is not
    (None, None, "no_answer")])
def test_a_day_no_longer_found_is_marked_as_judged_only_where_it_was(
        world, make_state, posting, mode, own, other, state):  # noqa: F811
    st = make_state(mk.hit_rule(mode, post=True))
    one = _raised(world, mode, st)
    before = _flag(world, one["flag_id"])
    _hits(world, mode, "C", own)
    _hits(world, mode, "D", other)
    out = world.run_pass(st)
    assert (out["fired"], out["removed"], out["rule_errors"], out["cut"]) == (0, 0, 0, 0), out
    (two,) = world.findings()
    assert two["unfound_rev"] == (st.ruleset.rev if state == "not_found" else None)
    assert two["unfound_at"] > two["computed_at"]
    assert _said(world, one["flag_id"], st.ruleset) == state
    assert {k: two[k] for k in TIMES} == {k: one[k] for k in TIMES} and _flag(world, one["flag_id"]) == before
    _hits(world, mode, "C", 60)                                   # found again: cleared
    assert world.run_pass(st)["fired"] == 1
    (three,) = world.findings()
    assert (three["unfound_rev"], three["unfound_at"]) == (None, None)
    assert _said(world, one["flag_id"], st.ruleset) == "found"


@both
@pytest.mark.parametrize("held,state", [(t.USUAL, "not_found"), (None, "no_answer")])
def test_the_opponents_check_answers_only_with_the_opponents_counts(
        world, make_state, posting, mode, held, state):  # noqa: F811
    t.own_records(world, mode)
    t.bad_day(world, mode)
    st = make_state(mk.block_rule(mode, post=True))
    assert world.run_pass(st)["fired"] == 1
    (one,) = world.findings()
    for who in "ABDE":                                            # everyone C met that day; in an FFA D and E too
        _count(world, mode, 2, who, "blocks_successful", held)
    out = world.run_pass(st)
    assert (out["fired"], out["rule_errors"]) == (0, 0), out
    (two,) = world.findings()
    assert two["id"] == one["id"] and _said(world, one["flag_id"], st.ruleset) == state


@both
def test_a_failed_check_marks_nothing_and_a_failed_second_reading_names_no_rule_set(
        world, make_state, posting, monkeypatch, mode):  # noqa: F811
    """A check that fails at its own statement leaves everything as it was. One that fails at the second statement over
    the same days was judged: the day it no longer finds is marked, and nobody says that nothing is found there. Where
    an earlier run of the same rule set could say so, that stands, until a reading finds the day cannot be judged."""
    st = make_state(mk.hit_rule(mode, post=True))
    one = _raised(world, mode, st)
    _hits(world, mode, "C", 20)
    real, calls = rr.Ruleset.mode_statement, []

    def fails_at(n):
        def statement(self, rule):
            calls.append(rule.id)
            if len(calls) == n:
                raise RuntimeError("made up")
            return real(self, rule)
        return statement
    for n, marked in ((1, False), (2, True)):
        del calls[:]
        monkeypatch.setattr(rr.Ruleset, "mode_statement", fails_at(n))
        out = world.run_pass(st)
        assert (out["evaluated"], out["rule_errors"], len(calls)) == (int(marked), 1, n), out
        (two,) = world.findings()
        assert (two["unfound_at"] is not None, two["unfound_rev"]) == (marked, None)
        assert {k: two[k] for k in TIMES} == {k: one[k] for k in TIMES}
    del calls[:]
    monkeypatch.setattr(rr.Ruleset, "mode_statement", fails_at(0))        # control: it fails nowhere
    assert world.run_pass(st)["rule_errors"] == 0 and len(calls) == 2
    (said,) = world.findings()
    assert said["unfound_rev"] == st.ruleset.rev
    del calls[:]
    monkeypatch.setattr(rr.Ruleset, "mode_statement", fails_at(2))
    assert world.run_pass(st)["rule_errors"] == 1 and world.findings() == [said]
    monkeypatch.setattr(rr.Ruleset, "mode_statement", real)
    _hits(world, mode, "C", None)
    assert world.run_pass(st)["rule_errors"] == 0
    (unknown,) = world.findings()
    assert unknown["unfound_at"] is not None and unknown["unfound_rev"] is None


def _noted(calls, word, real):
    async def put(*a):
        calls.append(word)
        return await real(*a)
    return put


@both
def test_the_days_are_read_again_before_anything_is_written(world, make_state, posting, monkeypatch, mode):  # noqa: F811
    """A posted finding's flag is locked from its writing to the commit, and a moderator's verdict on it waits that
    long. So the second reading, which may take a minute, stands before the first write."""
    st = make_state(mk.hit_rule(mode, post=True))
    _raised(world, mode, st)
    _hits(world, mode, "C", 20)
    _count(world, mode, 6, "C", "bullets_hit", 60)                # one day is found, an older one is left over
    real, calls = rr.Ruleset.mode_statement, []

    def statement(self, rule):
        calls.append("read")
        return real(self, rule)
    monkeypatch.setattr(rr.Ruleset, "mode_statement", statement)
    monkeypatch.setattr(me, "upsert_mode_finding", _noted(calls, "store", me.upsert_mode_finding))
    monkeypatch.setattr(me, "post_mode_finding", _noted(calls, "post", me.post_mode_finding))
    out = world.run_pass(st)
    assert (out["fired"], out["rule_errors"]) == (1, 0), out
    assert calls == ["read", "read", "store", "post"]


@both
def test_a_second_reading_that_takes_all_the_time_left_costs_no_new_finding(
        world, make_state, posting, monkeypatch, mode):  # noqa: F811
    """The second statement would run past the end of the step. The day the same run found is stored and posted, and the
    older one is marked without a rule set."""
    st = make_state(mk.hit_rule(mode, post=True))
    one = _raised(world, mode, st)
    _hits(world, mode, "C", 20)
    _count(world, mode, 6, "C", "bullets_hit", 60)                # another day is the high one now
    real, calls = rr.Ruleset.mode_statement, []

    def statement(self, rule):
        calls.append(rule.id)
        if len(calls) == 1:
            return real(self, rule)
        return "SELECT pg_sleep(60), CAST(:days_back AS int), CAST(:margin AS float), CAST(:z AS float)", {}
    monkeypatch.setattr(rr.Ruleset, "mode_statement", statement)
    out = world.run_pass(st, end=me._clock() + me.KEEP_S + 3)
    assert len(calls) == 2
    assert (out["evaluated"], out["fired"], out["rule_errors"], out["cut"]) == (1, 1, 1, 0), out
    found = {f["id"]: f for f in world.findings()}
    old = found.pop(one["id"])
    (new,) = found.values()
    assert new["dedup_key"].endswith("|" + str(world.day(6)))
    assert new["flag_id"] is not None and new["unfound_at"] is None
    assert old["unfound_at"] is not None and old["unfound_rev"] is None


@both
def test_only_the_rules_own_days_are_marked_and_an_unflagged_day_is_removed(
        world, make_state, posting, mode):  # noqa: F811
    """Beside the flagged finding the pass no longer produces: flagged ones of another
    rule, of a day before the window, and of two players of one game, none of
    them marked; and an unflagged one of the same rule, removed."""
    st = make_state(mk.hit_rule(mode, post=True))
    one = _raised(world, mode, st)
    base = "mode %s|%s|" % (mode, world.ids["A"])
    beside = {"another rule": ("sitting", base + str(world.day(3)), mk.ID_MODE_NOTE, True),
              "before the window": ("sitting", base + str(world.day(40)), mk.ID_HIT[mode], True),
              "two players": ("game", "pair %s|made up|f" % mode, mk.ID_HIT[mode], True),
              "unflagged": ("sitting", base + str(world.day(3)), mk.ID_HIT[mode], False)}
    for scope, key, rid, flagged in beside.values():
        world.do("INSERT INTO seat_evidence_findings (scope, domain, mode, game_id, dedup_key, rule_id, rules_rev, "
                 "details, flag_id) VALUES (:s, 'mode', :m, CAST(:g AS uuid), :k, :r, 'made-up', '{}', "
                 "CASE WHEN CAST(:on AS boolean) THEN CAST(:f AS uuid) END)", s=scope, m=mode, g=str(one["game_id"]),
                 k=key, r=rid, on=flagged, f=str(one["flag_id"]))
    _hits(world, mode, "C", 20)
    out = world.run_pass(st)
    assert (out["removed"], out["rule_errors"]) == (1, 0), out
    left = {(f["dedup_key"], f["rule_id"]): f["unfound_at"] is not None for f in world.findings()}
    want = {(k, r): False for name, (_s, k, r, _on) in beside.items() if name != "unflagged"}
    want[one["dedup_key"], one["rule_id"]] = True
    assert left == want


def test_no_mode_posts():
    """The module text: a mode's finding reaches no flag until this line changes."""
    assert me.MODE_POSTS == ()
    f = {"id": 1, "rule_id": "made01", "mode": "ffa", "game_id": "g", "details": {}, "flag_id": None}

    class Db:
        async def execute(self, _sql, _binds):
            return types.SimpleNamespace(mappings=lambda: types.SimpleNamespace(first=lambda: f))
    rs = types.SimpleNamespace(rule=lambda _rid: types.SimpleNamespace(effect="flag", post=True, post_since=None))
    assert asyncio.run(me.post_mode_finding(Db(), 1, rs)) == "refused"
