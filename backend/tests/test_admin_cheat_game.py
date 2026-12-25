"""The rules behind the pictures of the Cheats tab, no database: one game's play (admin_cheat_game.py), the range
over single games (admin_cheat_play.pl_games_usual), and a player's findings by cheat and day (/players). Every name,
id and number is made up and worked out beside it. Against PostgreSQL: test_admin_cheat_game_db.py."""

import asyncio
import datetime as dt
import json

import pytest

import admin_cheat_game as gm
import admin_cheat_page as cp
import admin_cheat_play as pl
import aim_normal as an
import test_admin_cheat_page_fix_a as fa
from test_admin_cheat_page_own import (A1, BUILD, NOW, PLAIN, _build_rule, _finding, _plain_rule,  # noqa: F401
                                       _three_games, loaded)


# -- a value that is not recorded is null, never 0 ---------------------------------------------------------------

def test_a_counter_that_is_not_recorded_is_null_and_a_measured_zero_is_zero():
    assert gm.cgp_hits(None, None, "nomod") == {"state": "missing", "reason": "not_recorded", "why": "nomod",
                                                "fired": None, "hit": None, "share": None}
    assert gm.cgp_hits(0, 0, None) == {"state": "none", "reason": None, "fired": 0, "hit": 0, "share": None}
    assert gm.cgp_hits(200, 50, None)["share"] == 0.25
    assert gm.cgp_rate(200, 80.0, None) == {"state": "ok", "reason": None, "active_s": 80.0, "per_second": 2.5}
    assert gm.cgp_rate(200, 0.0, None)["per_second"] is None
    for fired, seconds in ((None, 80.0), (200, None)):
        r = gm.cgp_rate(fired, seconds, None)
        assert (r["state"], r["active_s"], r["per_second"]) == ("missing", None, None)


OLD = {"state": "missing", "reason": "old_counting"}


def test_bullets_counted_the_older_way_are_no_share_and_no_rate():
    for fired, hit in ((200, 50), (0, 0)):
        assert gm.cgp_hits(fired, hit, "lost", False) == dict(OLD, fired=None, hit=None, share=None)
        assert gm.cgp_rate(fired, 80.0, "lost", False) == dict(OLD, active_s=None, per_second=None)
    # bullets that never came stay what they were: not recorded, with the proved cause
    assert gm.cgp_hits(None, None, "nomod", False) == gm.cgp_hits(None, None, "nomod")
    assert gm.cgp_rate(None, 80.0, "nomod", False) == gm.cgp_rate(None, 80.0, "nomod")


def test_the_lifetime_totals_own_rule_says_whose_bullets_count(monkeypatch):
    import main
    floor = main.BULLET_STATS_CLEAN_MIN_VERSION
    assert [pl.pl_bullets_clean(v) for v in (floor, "1.41.0", "2.0")] == [True] * 3
    assert [pl.pl_bullets_clean(v) for v in (None, "", "1.34.0", "1.39.3", "made up")] == [False] * 5
    monkeypatch.setattr(main, "BULLET_STATS_CLEAN_MIN_VERSION", "1.41.0")            # one source: moved there, moved here
    assert [pl.pl_bullets_clean(v) for v in (floor, "1.41.0")] == [False, True]


@pytest.mark.parametrize("ver, want", (("1.39.4", 0.25), ("1.39.3", None), (None, None)))
def test_the_game_read_asks_the_rule_for_both_players(ver, want):
    g = dict({"%s_%s" % (s, k): v for s in ("p1", "p2") for k, v in (
        ("bullets_fired", 200), ("bullets_hit", 50), ("active_seconds", 80.0), ("blocks_activated", 4), ("ping_avg", 48),
        ("ping_max", 112), ("ping_timeline", None))}, id="g1", ver=ver)
    for side in ("p1", "p2"):
        p = gm.cgp_player(g, side, [], [], [], [], "no_rules", [], [])
        assert p["hits"]["share"] == want and p["rate"]["per_second"] == (2.5 if want else None)
        assert [p[k]["reason"] for k in ("hits", "rate")] == [None if want else "old_counting"] * 2
        assert p["ping"]["avg_ms"] == 48


def test_a_ping_of_zero_is_not_recorded_and_the_highest_says_where_it_comes_from():
    assert gm.cgp_ping(0, 0, "0,0", "lost") == {"state": "missing", "reason": "not_recorded", "avg_ms": None,
                                                "max_ms": None, "max_from": None}
    assert gm.cgp_ping(None, None, None, "nomod")["why"] == "nomod"       # the one cause that holds for a ping too
    top = [gm.cgp_ping(48, *x, None) for x in ((112, "50,60"), (None, "50,130,60"), (0, "0"), (None, None))]
    assert [(p["max_ms"], p["max_from"]) for p in top] == [(112, "counter"), (130, "samples"), (None, None), (None, None)]


@pytest.mark.parametrize("line, want", (("50,130,60", (130, "samples")), ("v2|130,50", (130, "samples")),
                                        ("50,130,2147483648", (None, None))))
def test_a_line_of_samples_with_one_bad_sample_is_read_as_none_kept(line, want):
    """The one rule of a stored line of samples (schemas.sample_stream_out): no good part of a bad line is used, and the
    mark in front of a good one takes no sample away."""
    g = dict({"%s_%s" % (s, k): v for s in ("p1", "p2") for k, v in (
        ("bullets_fired", 200), ("bullets_hit", 50), ("active_seconds", 80.0), ("blocks_activated", 4), ("ping_avg", 48),
        ("ping_max", None), ("ping_timeline", line))}, id="g1", ver="1.39.4")
    for side in ("p1", "p2"):
        ping = gm.cgp_player(g, side, [], [], [], [], "no_rules", [], [])["ping"]
        assert (ping["avg_ms"], ping["max_ms"], ping["max_from"]) == (48,) + want


# -- the times of the blocks -------------------------------------------------------------------------------------

def _seat(blocks, purged=False, cut="0"):
    return {"blocks": json.dumps(blocks) if blocks is not None else None, "purged": purged, "cut": cut}


def test_the_blocks_stand_in_order_of_time_from_the_first_across_the_clocks_wrap():
    # 648 ms before the signed 32-bit clock wraps, then 1000 ms after it; the Echo repeats the first, 205 ms later
    t0 = 2 ** 31 - 648
    out = gm.cgp_block_at(_seat([[t0, 0, 0, 0], [t0 + 1000 - 2 ** 32, 0, 0, -1], [t0, 3, 0, 205], [t0 + 300, 1, 0, 2]],
                                cut="2"), None)
    assert out == {"state": "ok", "reason": None, "at": [[0, 0], [205, 2], [300, 1], [1000, 0]], "cut": 2}


@pytest.mark.parametrize("row, state, why, at", [
    (None, "missing", "lost", None),
    (_seat(None), "missing", "lost", None),
    (_seat([[1, 0]]), "missing", "lost", None),                 # another shape is no list of blocks
    (_seat([[1, 0, 0, 0]], purged=True), "missing", "gone", None),
    (_seat([]), "none", None, [])])
def test_no_list_of_blocks_is_missing_and_an_empty_one_is_no_block(row, state, why, at):
    out = gm.cgp_block_at(row, "lost")
    assert (out["state"], out.get("why"), out["at"]) == (state, why, at)
    assert out["cut"] == (0 if state == "none" else None)


@pytest.mark.parametrize("cut, told", [("3", 3), (None, None), ("x", None)])
def test_an_empty_list_of_blocks_is_no_zero_when_blocks_were_left_out_of_it(cut, told):
    out = gm.cgp_block_at(_seat([], cut=cut), None)
    assert out == {"state": "missing", "reason": "not_recorded", "at": None, "cut": told}


# -- the rounds --------------------------------------------------------------------------------------------------

def test_the_rounds_come_from_the_line_of_points():
    # p1 takes the first round at 20 s, p2 the second at 45; the winning point of the last counts back, then the round
    out = gm.cgp_rounds("1:0,2:0,2:1,2:2,3:2,2:2,4:2", "10,20,30,45,50,60,60", (2, 1))
    assert out == {"rounds_state": "ok", "rounds_reason": None, "rounds_partial": False, "rounds": [
        {"number": 1, "winner": "p1", "end_s": 20, "seconds": 20},
        {"number": 2, "winner": "p2", "end_s": 45, "seconds": 25},
        {"number": 3, "winner": "p1", "end_s": 60, "seconds": 15}]}


def test_a_round_nobody_saw_is_said_and_a_line_without_its_times_is_no_line():
    jump = gm.cgp_rounds("2:0,6:0,6:2", "20,60,80", (3, 1))                    # two rounds in one step
    assert [r["number"] for r in jump["rounds"]] == [1, 4] and jump["rounds_partial"] is True
    short = gm.cgp_rounds("2:0", "20", (2, 0))                                 # the result knows one more
    assert short["rounds_partial"] is True and len(short["rounds"]) == 1
    for points, times in ((None, None), ("2:0", None), ("2:0,4:0", "20"), ("2:0", "x"), ("2", "20"), ("1:0", "20")):
        out = gm.cgp_rounds(points, times, (2, 0))
        assert (out["rounds_state"], out["rounds_reason"], out["rounds"]) == ("missing", "not_recorded", None), points
    assert gm.cgp_rounds("1:0", "20", (0, 0))["rounds_state"] == "none"        # left before a round ended


def test_a_mark_in_front_of_a_line_of_points_or_times_takes_no_round_away():
    """"v2|" is no part of the first point or time (sample_rule.py): the rounds are the ones of the line without it."""
    points, times, won = "1:0,2:0,2:1,2:2", "10,20,30,45", (1, 1)
    plain = gm.cgp_rounds(points, times, won)
    assert [(r["winner"], r["end_s"]) for r in plain["rounds"]] == [("p1", 20), ("p2", 45)]
    for marked in (("v2|" + points, times), (points, "v2|" + times), ("v2|" + points, "v2|" + times)):
        assert gm.cgp_rounds(*marked, won) == plain, marked
    for bad in (("v2|v2|" + points, times), (points, times + ":1")):       # a line that fails the rule is no line
        assert gm.cgp_rounds(*bad, won)["rounds_state"] == "missing", bad


# -- the range over single games ---------------------------------------------------------------------------------

def test_every_player_weighs_the_same_and_a_game_below_the_least_count_is_out(monkeypatch):
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 3)
    monkeypatch.setitem(pl.PL_ONE_LEAST, "hit_share", 10)
    values = [("a", 50, 0.1)] * 4 + [("b", 10, 0.2), ("c", 10, 0.4), ("d", 9, 0.9)]
    r = pl.pl_one_range("hit_share", values)
    # weights: a's four games a quarter each, b's and c's one. Of 3: 0.3 lies in a, 1.5 in b, 2.7 in c
    assert (r["state"], r["p10"], r["p50"], r["p90"]) == ("ok", 0.1, 0.2, 0.4)
    assert (r["players"], r["games"], r["min_players"], r["min_count"]) == (3, 6, 3, 10)
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 4)
    few = pl.pl_one_range("hit_share", values)
    assert (few["state"], few["reason"], few["players"], few["p10"]) == ("missing", "few_players", 3, None)
    assert list(few) == list(r)


def test_a_stored_zero_enters_no_range_of_pings(monkeypatch):
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    game = {"p1": "a", "fired1": None, "hit1": None, "ping1": 0, "p2": "b", "fired2": 40, "hit2": 10, "ping2": 48,
            "ver": "1.39.4"}
    u = pl.pl_one_usual([game], pl.pl_one_range("block_share", []), [])
    assert (u["ping_ms"]["p50"], u["ping_ms"]["players"]) == (48, 1)
    assert (u["hit_share"]["p50"], u["hit_share"]["players"]) == (0.25, 1)
    assert u["block_share"]["reason"] == "few_players" and u["partial"] is False


def test_each_of_the_three_readings_says_when_it_left_games_out(monkeypatch):
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    monkeypatch.setattr(pl, "PL_ONE_GAMES_MAX", 1)
    monkeypatch.setattr(pl, "PL_ONE_AIMS_MAX", 2)
    blocks = pl.pl_one_range("block_share", [])
    game = {"p1": "a", "fired1": 40, "hit1": 10, "ping1": 30, "p2": "b", "fired2": 40, "hit2": 10, "ping2": 48,
            "ver": "1.39.4"}
    aims = [{"p": p, "hist": json.dumps([20] + [0] * 15)} for p in "abc"]
    assert pl.pl_one_usual([game], blocks, aims[:2])["partial"] is False
    more_games, more_aims = pl.pl_one_usual([game] * 2, blocks, []), pl.pl_one_usual([game], blocks, aims)
    assert (more_games["partial"], more_games["hit_share"]["games"]) == (True, 2)       # two players' one game each
    assert (more_aims["partial"], more_aims["aim_middle_mrad"]["games"]) == (True, 2)
    assert pl.pl_one_usual([game], blocks, [], True)["partial"] is True
    # the blocks' reading: the row without a player says how many games it found
    shot = {"p": "a", "faced": 40, "absorbed": 10}
    for found, cut in ((1, False), (2, True)):
        over, single = pl._pl_usual_both([{"p": None, "faced": found, "absorbed": 0}, shot])
        assert (over["players_capped"], single["games"], single["p50"]) == (cut, 1, 0.25)


def test_a_game_counted_the_older_way_is_in_no_range_of_hit_shares(monkeypatch):
    monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
    game = {"p1": "a", "fired1": 40, "hit1": 10, "ping1": 30, "p2": "b", "fired2": 40, "hit2": 10, "ping2": 48}
    blocks = pl.pl_one_range("block_share", [])
    u = pl.pl_one_usual([dict(game, ver=v) for v in ("1.39.3", None, "1.39.4")], blocks, [])
    assert (u["hit_share"]["games"], u["ping_ms"]["games"]) == (2, 6)               # its pings are as good as any


@pytest.mark.parametrize("ver, want", (("1.39.4", (40, 0.25, None)), ("1.39.3", (None, None, "old_counting")),
                                       (None, (None, None, "old_counting"))))
def test_a_listed_game_says_why_its_bullets_make_no_share(ver, want):
    game = {"id": "g1", "ended_at": NOW, "opponent": "Made-up 02", "bullets": 40, "hit": 10, "ping": 48, "ver": ver}
    with pytest.MonkeyPatch.context() as m:
        m.setattr(cp._ae, "_code", lambda mid: "code of " + str(mid))
        rows = pl.pl_games([game, dict(game, bullets=None, hit=None)], {}, (), None, {})
    assert [(r["fired"], r["hit_share"], r["hit_share_reason"]) for r in rows] == [want, (None, None, None)]
    assert rows[0]["ping_ms"] == 48


def _listed(judged, named, cut, combat=()):
    game = {"id": "g1", "ended_at": NOW, "opponent": "Made-up 02", "bullets": None, "hit": None, "ping": None}
    with pytest.MonkeyPatch.context() as m:
        m.setattr(cp._ae, "_code", lambda mid: "code of " + str(mid))
        (row,) = pl.pl_games([game], {}, combat, judged, named, cut)
    return row["judged"], row["findings"], row["posted"]


def test_no_game_has_a_count_of_findings_when_only_a_part_of_them_was_read():
    assert _listed({"g1"}, {}, False) == (True, 0, 0)
    assert _listed({"g1"}, {"g1": [2, 1]}, False) == (True, 2, 1)
    assert _listed({"g1"}, {}, True) == _listed({"g1"}, {"g1": [2, 1]}, True) == (True, None, None)


def test_only_the_records_of_the_games_listed_are_opened():
    broken = {"match_id": "g2", "cv": pl.PL_CONSTS_NOW, "hist": "not json", "summed": None, "caps": None, "lost": None}
    assert _listed({"g1"}, {}, False, [broken]) == (True, 0, 0)
    with pytest.raises(ValueError):                             # control: the listed game's own record is opened
        _listed({"g1"}, {}, False, [dict(broken, match_id="g1")])


class _Usual:
    """A session whose statements answer by their own text, with the read's own deadline when it is given one."""

    def __init__(self, monkeypatch):
        monkeypatch.setattr(an, "_AN_CACHE", {})
        monkeypatch.setattr(an, "AN_MIN_PLAYERS", 1)
        monkeypatch.setattr(pl, "PL_ONE_LEAST", dict.fromkeys(pl.PL_ONE_LEAST, 1))
        self.clock, self.asked, self.fails, self.info, self.log = [100.0], [], [True], {}, []
        monkeypatch.setattr(an, "_an_clock", lambda: self.clock[0])

        async def rows(db, sql, params):
            self.asked.append((sql, params))
            if sql == pl.PL_ONE_AIM_SQL and self.fails[0]:
                raise RuntimeError("made up")
            return [{"p": "a", "faced": 4, "absorbed": 1}] if sql == pl.PL_USUAL_SQL else []
        monkeypatch.setattr(cp, "_cp_rows", rows)

    def begin_nested(self):
        return fa._Nested(self.log)

    def read(self):
        return asyncio.run(pl.pl_games_usual(self, dt.datetime(2026, 3, 2, 15, tzinfo=dt.timezone.utc)))

    def times(self, sql):
        return sum(1 for s, _p in self.asked if s == sql)


RANGES = ("hit_share", "block_share", "aim_middle_mrad", "ping_ms")


def test_a_range_that_cannot_be_read_never_fails_the_page_and_is_read_once_until_its_time_is_up(monkeypatch):
    db = _Usual(monkeypatch)
    out = db.read()
    assert [(out[k]["state"], out[k]["reason"], out[k]["p50"]) for k in RANGES] == [("missing", "not_read", None)] * 4
    assert db.log == ["SAVEPOINT", "ROLLBACK TO SAVEPOINT"]
    db.fails[0] = False
    assert db.read()["ping_ms"]["reason"] == "not_read" and db.times(pl.PL_ONE_AIM_SQL) == 1      # not at once again
    db.clock[0] += pl.PL_ONE_AGAIN_S
    out = db.read()
    assert (out["block_share"]["p50"], out["ping_ms"]["reason"], out["days"]) == (0.25, "few_players", 60)
    assert db.times(pl.PL_USUAL_SQL) == 1                       # the range over players' own reading serves both
    out["block_share"]["p50"] = "changed by its reader"
    n = len(db.asked)
    assert db.read()["block_share"]["p50"] == 0.25 and len(db.asked) == n
    db.clock[0] += an.AN_CACHE_S
    db.read()
    assert db.times(pl.PL_ONE_AIM_SQL) == 3
    # sixty UTC days with today, and every statement under its own limit, the read's own put back at the end
    aim = next(p for s, p in db.asked if s == pl.PL_ONE_AIM_SQL)
    assert (aim["d0"], aim["d1"]) == (dt.date(2026, 1, 2), dt.date(2026, 3, 2))
    assert db.asked[-1] == (pl.PL_LIMIT_SQL, {"ms": str(cp.CP_STATEMENT_TIMEOUT_MS)})


def test_a_read_that_is_nearly_out_of_time_sends_no_statement_for_the_range(monkeypatch):
    db = _Usual(monkeypatch)
    db.info[cp._CP_DEADLINE] = cp._cp_clock() + pl.PL_ONE_KEEP_MS / 1000.0
    assert db.read()["hit_share"]["reason"] == "not_read" and db.asked == []


# -- the play of a game costs the game read nothing else ---------------------------------------------------------

NOT_READ = {"state": "missing", "reason": "not_read", "players": [], "rounds": None, "usual": None}


class _Game:
    """The game read's session at its last part: a casual game, or an exception for the statement `fails`."""

    def __init__(self, monkeypatch, left_ms, fails=None):
        self.asked, self.log, self.clock = [], [], [100.0]
        self.info = {cp._CP_DEADLINE: 100.0 + left_ms / 1000.0}
        monkeypatch.setattr(cp, "_cp_clock", lambda: self.clock[0])

        async def rows(db, sql, params=None):
            cp.cp_deadline_check(db)
            self.asked.append((sql, params))
            if sql == fails:
                raise RuntimeError("made up")
            return [{"is_ranked": False}] if sql == gm.CGP_MATCH_SQL else []
        monkeypatch.setattr(cp, "_cp_rows", rows)

    def begin_nested(self):
        return fa._Nested(self.log)

    def read(self):
        return asyncio.run(gm.cgp_with_play(self, {"game": {"match_id": "g1"}, "other": 7}))


def test_the_play_is_read_under_its_own_limit_and_the_reads_limit_is_put_back(monkeypatch):
    db = _Game(monkeypatch, pl.PL_ONE_KEEP_MS + 700)
    assert db.read() == {"game": {"match_id": "g1"}, "other": 7, "play": dict(NOT_READ, reason="not_ranked")}
    assert db.asked == [(pl.PL_LIMIT_SQL, {"ms": "700"}), (gm.CGP_MATCH_SQL, {"id": "g1"}),
                        (pl.PL_LIMIT_SQL, {"ms": str(cp.CP_STATEMENT_TIMEOUT_MS)})]
    assert db.log == ["SAVEPOINT", "RELEASE SAVEPOINT"]
    db = _Game(monkeypatch, cp.CP_REQUEST_MS)
    db.read()
    assert db.asked[0] == (pl.PL_LIMIT_SQL, {"ms": str(cp.CP_STATEMENT_TIMEOUT_MS)})


def test_a_play_that_cannot_be_read_leaves_the_rest_of_the_answer(monkeypatch):
    for fails in (gm.CGP_MATCH_SQL, pl.PL_LIMIT_SQL):
        db = _Game(monkeypatch, cp.CP_REQUEST_MS, fails)
        assert db.read() == {"game": {"match_id": "g1"}, "other": 7, "play": NOT_READ}
        assert db.log == ["SAVEPOINT", "ROLLBACK TO SAVEPOINT"]
    db = _Game(monkeypatch, pl.PL_ONE_KEEP_MS)                   # no time that is the play's: nothing is sent
    assert db.read()["play"] == NOT_READ and db.asked == []


def test_a_game_read_past_its_deadline_is_still_no_answer(monkeypatch):
    db = _Game(monkeypatch, 0)
    with pytest.raises(cp._CpHTTPException) as e:
        db.read()
    assert e.value.status_code == 503


# -- a player's findings by cheat and day ------------------------------------------------------------------------

def test_the_findings_by_cheat_and_day_count_each_open_finding_once(loaded):
    loaded(_build_rule(), _plain_rule())
    world = _three_games()                       # findings 1 to 4 on one day; 1 is about our own test build
    world.findings.append(_finding(5, PLAIN, 4, ended_at=fa.ENDED - dt.timedelta(days=2)))
    body = fa._run(cp.build_players(fa._DB(world), fa._Req(days="7"), now=NOW))
    assert body["day_list"] == [(NOW.date() - dt.timedelta(days=6 - i)).isoformat() for i in range(7)]
    for p in body["players"]:
        assert p["findings"] == 4
        assert p["daily"] == [0, 0, 0, 0, 1, 0, 3]
        assert p["open_by_cheat"] == [{"key": "unlabelled", "findings": 4}]
        assert isinstance(p["by_cheat"], dict)                   # what a tab reads today is as it was: games by cheat


@pytest.mark.parametrize("listed, findings", [(True, 3), (False, 4)])
def test_the_play_reads_findings_leave_our_own_test_builds_out(loaded, monkeypatch, listed, findings):
    loaded(_build_rule(), _plain_rule())
    world = _three_games()
    if not listed:
        world.listed.clear()
    answer = world.answer
    monkeypatch.setattr(world, "answer", lambda sql, p: [{"lane": "all", "n": 4}, {"lane": "games", "n": 4}]
                        if sql == cp.PLAYER_GAMES_SQL else answer(sql, p))
    word, rs, _why = cp.loaded_rules()
    out = fa._run(pl._pl_findings_daily(fa._DB(world), fa.PA, A1, word, rs, NOW, {}))
    assert (out["state"], out["findings"]) == ("ok", findings)
    assert {c["rule_id"]: sum(c["daily"]) for c in out["checks"]} == {BUILD: findings - 1, PLAIN: 1}
