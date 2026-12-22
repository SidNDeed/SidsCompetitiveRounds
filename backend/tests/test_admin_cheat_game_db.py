"""The Cheats tab's pictures against a real PostgreSQL 16: `play` of the game read (admin_cheat_game.py), and
`games` with `games_usual` of the play read (admin_cheat_play.py). The games are those of
test_admin_cheat_play_db.py, whose opening says what each holds; what the pictures read beside that is added here.

Live cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1.
"""

import json

import pytest
from sqlalchemy import text

import admin_cheat_game as gm
import admin_cheat_play as pl
from test_admin_cheat_page_db import OLD_REV, R_SIT, REV, _norm_run, _norm_src, live  # noqa: F401
from test_admin_cheat_play_db import (BASES, MILLION, S_BAND, S_O, S_P, S_SEEN, _play, _walk, play,  # noqa: F401
                                      weighed)
from test_admin_cheat_tab_db import _tab, held  # noqa: F401

# the five rounds of P and three of O in G1, and the second of each point
POINTS = "1:0,2:0,2:1,2:2,4:2,6:2,6:4,6:6,8:6,10:6"
TIMES = "10,20,30,45,60,75,90,110,130,150"


async def _add(live, play):
    import test_title_ladder_hooks_live as lh
    p, o = play.ids[S_P], play.ids[S_O]
    g1, g2 = play.games["g1"][0], play.games["g2"][0]
    async with live.sm() as db:
        async def run(sql, **k):
            await db.execute(text(sql), k)
        # P: 200 bullets, 50 hits, 80 seconds, ping 48, highest 112 by the report's own counter. O: only pings came
        await run("UPDATE matches SET p1_bullets_fired = 200, p1_bullets_hit = 50, p1_active_seconds = 80, "
                  " p1_ping_avg = 48, p1_ping_max = 112, p2_ping_avg = 60, p2_ping_timeline = '55,130,70', "
                  " point_timeline = CAST(:pt AS text), point_times = CAST(:tm AS text), reporter_mod_version = '1.39.4' "
                  " WHERE id = :i", pt=POINTS, tm=TIMES, i=g1)
        # four players' single games: hit shares 0.25 (P in G1), 0.5, 0.1 and 0.4
        for name, side, fired, hit in (("seen", "p1", 40, 20), ("old", "p1", 100, 10), ("auth", "p1", 50, 20)):
            await run("UPDATE matches SET %s_bullets_fired = :f, %s_bullets_hit = :h, reporter_mod_version = "
                      " COALESCE(reporter_mod_version, '1.39.4') WHERE id = :i" % (side, side),
                      f=fired, h=hit, i=play.games[name][0])
        # P's own blocks in G1: one, its Echo 205 ms later, another after a second across the clock's wrap; 2 left out
        t0 = 2 ** 31 - 648
        await run("UPDATE seat_evidence SET payload = payload || CAST(:j AS jsonb) "
                  "WHERE stable_game_key = 'plseg1' AND seat_player_id = :s",
                  j=json.dumps({"blk_sent": [[t0, 0, 0, 0], [t0, 3, 0, 205], [t0 + 1000 - 2 ** 32, 0, 0, 0]],
                                "omit": {"blk_sent": 2}}), s=p)
        lo, hi = sorted((p, o), key=str)

        async def luck(subject, recorder, source, rev, hands, obs):
            await run("INSERT INTO card_contrib (stable_game_key, pair_lo, pair_hi, recorder_player_id, "
                      " subject_player_id, source, coverage, deal_profile, rules_rev, utc_day, match_id, hands, slots, "
                      " obs_common, obs_uncommon, obs_rare, exp_common, exp_uncommon, exp_rare, var_common) "
                      "VALUES ('plcag1', :lo, :hi, :r, :s, :src, 'one', 'made_up_profile', :rev, :d, :m, :h, :sl, "
                      " :a, :b, :c, :e, :e, :e, :e)",
                      lo=lo, hi=hi, r=recorder, s=subject, src=source, rev=rev, d=play.d1, m=g1, h=hands,
                      sl=sum(obs), a=obs[0], b=obs[1], c=obs[2], e=MILLION)
        await luck(p, p, "self", REV, 1, (3, 1, 1))
        await luck(p, o, "meas", REV, 1, (0, 2, 0))
        await luck(p, p, "self", OLD_REV, 9, (90, 0, 0))                 # another rule set's: never read

        async def aim(name, subject, hist, source="self", cv=1, day=None):
            h = [hist.get(i, 0) for i in range(16)]
            a, b = sorted((subject, p if subject != p else o), key=str)
            await run("INSERT INTO combat_contrib (stable_game_key, pair_lo, pair_hi, subject_player_id, source, "
                      " consts_version, utc_day, sums) VALUES (:k, :a, :b, :s, :src, :cv, :d, CAST(:j AS jsonb))",
                      k="plone" + name, a=a, b=b, s=subject, src=source, cv=cv, d=day or play.d1,
                      j=json.dumps({"a1s": h}))
        # three players' single games: middles 2.5, 27.5 and, twice, 62.5; the last two weigh half each
        await aim("a", play.ids[S_BAND[0]], {0: 2})
        await aim("b", play.ids[S_BAND[1]], {3: 700})
        await aim("c", play.ids[S_BAND[2]], {5: 4})
        await aim("d", play.ids[S_BAND[2]], {5: 4})
        await aim("e", play.ids[S_BAND[0]], {15: 9}, source="meas")       # never read: the other seat's measure,
        await aim("f", play.ids[S_BAND[0]], {15: 9}, cv=2)                # another version
        await aim("g", play.ids[S_BAND[1]], {}, day=play.d2)              # a later game without an aim: no place taken
        # a second finding that names O, in G1, which was never posted
        await run("INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, "
                  " details, computed_at, changed_at) VALUES ('sitting', 'seat', :dk, :r, :rev, :m, "
                  " CAST(:j AS jsonb), now(), now())", dk="%s|%s|%s" % (lo, hi, play.d2.isoformat()), r=R_SIT,
                  rev=REV, m=g1, j=json.dumps({"items": [{"subject_is_lo": lo == o, "r": 0.61, "o": 0.32}]}))
        flag = (await lh._insert(db, "flagged_matches", {
            "match_id": g2, "player_steam_ids": [S_O], "flag_reason": "made_up_reason"}))["id"]
        await run("UPDATE seat_evidence_findings SET flag_id = :f WHERE match_id = :m", f=flag, m=g2)
        await db.commit()
    return play


@pytest.fixture(scope="module")
def pictures(live, play):
    return live.run(_add(live, play))


def _game(case, pictures, name):
    st, body, _raw = case.run(_tab("game", match_id=str(pictures.games[name][0])))
    assert st == 200, body
    return body["play"]


def test_one_game_shows_how_both_players_played(weighed, pictures):
    g = _game(weighed, pictures, "g1")
    assert (g["state"], g["reason"], len(g["edges_mrad"]), len(g["build_buckets"])) == ("ok", None, 16, 7)
    a, b = g["players"]
    assert (a["side"], b["side"]) == ("p1", "p2")
    assert a["hits"] == {"state": "ok", "reason": None, "fired": 200, "hit": 50, "share": 0.25}
    assert (a["rate"]["active_s"], a["rate"]["per_second"]) == (80.0, 2.5)
    # P's newest record: 11 shots, 3 absorbed; what reached O: 700 and 700
    assert [(x["blocks"][k], x["blocks"]["share"]) for x in (a, b) for k in ("used", "faced", "absorbed", "refused")] == [
        (4, 0.2727), (11, 0.2727), (3, 0.2727), (2, 0.2727), (9, 1.0), (700, 1.0), (700, 1.0), (700, 1.0)]
    assert a["block_at"] == {"state": "ok", "reason": None, "at": [[0, 0], [205, 2], [1000, 0]], "cut": 2}
    assert (a["aim"]["state"], a["aim"]["volleys"], a["aim"]["no_sight"], a["aim"]["gun_spread_mrad"]) == ("ok", 8, 2, 10)
    assert (b["aim"]["volleys"], b["aim"]["gun_spread_mrad"]) == (700, 3000)
    assert [(x["ping"]["avg_ms"], x["ping"]["max_ms"], x["ping"]["max_from"]) for x in (a, b)] == [
        (48, 112, "counter"), (60, 130, "samples")]
    # the two records of P's hands stand apart; O's own record is there with its lists, and no sum of it
    luck = a["luck"]
    assert [[r["observed"] for r in luck[s]["rarities"]] for s in ("self", "other")] == [[3, 1, 1], [0, 2, 0]]
    assert (luck["self"]["hands"], luck["self"]["rarities"][0]["expected"]) == (1, 1.0)
    assert (b["luck"]["self"]["state"], b["luck"]["self"]["reason"]) == ("missing", "not_weighed")
    assert (a["build"]["total_picks"], b["build"]["total_picks"], len(a["build"]["counts"])) == (2, 1, 7)
    assert (a["build"]["partial"], b["build"]["partial"]) == (False, False)
    assert (g["rounds_state"], g["rounds_partial"], len(g["rounds"])) == ("ok", False, 8)
    assert g["rounds"][1] == {"number": 2, "winner": "p2", "end_s": 45, "seconds": 25}


def test_a_game_with_more_card_names_than_are_read_says_so(weighed, pictures, monkeypatch):
    monkeypatch.setattr(gm, "CGP_PICKS_MAX", 1)
    assert [x["build"]["partial"] for x in _game(weighed, pictures, "g1")["players"]] == [True, True]


def test_the_ranges_say_when_older_games_were_left_out(weighed, pictures, monkeypatch):
    pl._pl_an._AN_CACHE.clear()
    monkeypatch.setattr(pl, "PL_ONE_AIMS_MAX", 4)
    b = _play(weighed)
    # four games hold an aim and four are read: the later one that holds none is not one of them
    assert (b["games_usual"]["partial"], b["games_usual"]["aim_middle_mrad"]["games"]) == (False, 4)
    assert b["blocking"]["usual"]["players_capped"] is False
    pl._pl_an._AN_CACHE.clear()
    monkeypatch.setattr(pl, "PL_ONE_AIMS_MAX", 3)
    u = _play(weighed)["games_usual"]
    assert (u["partial"], u["aim_middle_mrad"]["games"]) == (True, 3)
    pl._pl_an._AN_CACHE.clear()
    monkeypatch.setattr(pl, "PL_ONE_AIMS_MAX", 10000)
    monkeypatch.setattr(pl, "PL_ONE_GAMES_MAX", 1)
    b = _play(weighed)
    assert (b["games_usual"]["partial"], b["blocking"]["usual"]["players_capped"]) == (True, True)
    assert b["games_usual"]["block_share"]["games"] <= 2                    # one game, a value for each player at most
    pl._pl_an._AN_CACHE.clear()


def test_what_a_game_does_not_hold_is_null_and_never_zero(weighed, pictures):
    # O's counters did not come in G1; nothing at all came of the player the mod never saw, nor of the opponent there
    b = _game(weighed, pictures, "g1")["players"][1]
    assert (b["hits"]["state"], b["hits"]["fired"], b["hits"]["share"], b["rate"]["per_second"]) == (
        "missing", None, None, None)
    g = _game(weighed, pictures, "bare")
    assert (g["state"], g["rounds_state"], g["rounds"]) == ("ok", "missing", None)
    leaves = list(_walk(g["players"]))
    states = [(p, v) for p, v in leaves if str(p[-1]).endswith("state")]
    assert len(states) >= 2 * 12 and [x for x in states if x[1] != "missing"] == []
    assert [(p, v) for p, v in leaves if v == 0 and not isinstance(v, bool) and p[-1] not in BASES] == []
    assert g["players"][0]["hits"]["why"] == "nomod"


def test_bullets_from_a_client_before_the_lifetime_totals_floor_make_no_share(weighed, live, pictures):
    """G1 as a report of 1.39.3 would have stored it: no share in the game, none in the list, no place in the range."""
    def report_of(ver):
        async def go():
            async with live.sm() as db:
                await db.execute(text("UPDATE matches SET reporter_mod_version = :v WHERE id = :i"),
                                 {"v": ver, "i": pictures.games["g1"][0]})
                await db.commit()
        live.run(go())
        pl._pl_an._AN_CACHE.clear()
    try:
        report_of("1.39.3")
        g = _game(weighed, pictures, "g1")
        assert g["players"][0]["hits"] == {"state": "missing", "reason": "old_counting", "fired": None, "hit": None,
                                           "share": None}
        assert g["players"][0]["rate"]["reason"] == "old_counting" and g["players"][1]["hits"]["reason"] == "not_recorded"
        assert g["usual"]["hit_share"]["players"] == 3 and g["usual"]["ping_ms"]["players"] == 2
        row = next(r for r in _play(weighed)["games"] if r["match_id"] == str(pictures.games["g1"][0]))
        assert (row["fired"], row["hit_share"], row["hit_share_reason"], row["ping_ms"]) == (None, None, "old_counting", 48)
    finally:
        report_of("1.39.4")
    assert _game(weighed, pictures, "g1")["usual"]["hit_share"]["players"] == 4                          # control


def test_a_casual_game_has_no_play(weighed, pictures):
    assert _game(weighed, pictures, "g5") == {"state": "missing", "reason": "not_ranked", "players": [],
                                              "rounds": None, "usual": None}


def test_no_answer_holds_an_account_where_only_its_play_belongs(weighed, pictures):
    ids = {str(v) for v in pictures.ids.values()} | set(pictures.ids)
    game = json.dumps(_game(weighed, pictures, "g1"))
    b = _play(weighed)
    lists = json.dumps([b["games"], b["games_usual"]])
    assert [i for i in ids if i in game or i in lists] == []
    assert [i for i in ids if i in json.dumps(b["player"])] == [S_P]            # control: the search finds one


def test_the_ranges_over_single_games_are_one_reading_for_both_pages(weighed, pictures):
    u = _game(weighed, pictures, "g1")["usual"]
    # middles 2.5, 27.5 and 62.5 twice at half a weight: 0.3, 1.5 and 2.7 of 3
    aim = u["aim_middle_mrad"]
    assert (aim["state"], aim["p10"], aim["p50"], aim["p90"], aim["players"], aim["games"], aim["consts_version"]) == (
        "ok", 2.5, 27.5, 62.5, 3, 4, 1)
    # P in G1 and three more; places 0.4, 2 and 3.6 of four
    hit = u["hit_share"]
    assert (hit["p10"], hit["p50"], hit["p90"], hit["players"]) == (0.1, 0.25, 0.5, 4)
    assert (u["ping_ms"]["reason"], u["ping_ms"]["players"]) == ("few_players", 2)
    assert u["block_share"]["state"] == "ok" and u["days"] == 60
    n = len(weighed.stmts)
    assert _play(weighed)["games_usual"] == u
    ran = {_norm_run(s) for s in weighed.stmts[n:]}
    assert [s for s in (pl.PL_ONE_GAMES_SQL, pl.PL_ONE_AIM_SQL, pl.PL_USUAL_SQL) if _norm_src(s) in ran] == []


def test_a_range_that_fails_leaves_both_pages_standing(weighed, pictures, monkeypatch):
    monkeypatch.setattr(pl, "PL_ONE_AIM_SQL", "SELECT 1 / (count(*) - count(*)) FROM combat_contrib c")
    g = _game(weighed, pictures, "g1")
    assert g["usual"]["aim_middle_mrad"]["reason"] == "not_read" and g["players"][0]["hits"]["fired"] == 200
    b = _play(weighed)
    assert b["games_usual"]["hit_share"]["reason"] == "not_read" and b["blocking"]["usual"]["state"] == "ok"


NOT_READ = {"state": "missing", "reason": "not_read", "players": [], "rounds": None, "usual": None}


@pytest.mark.parametrize("broken", ("SELECT pg_sleep(9) FROM matches m WHERE m.id = CAST(:id AS uuid) AND :lim > 0",
                                    "SELECT 1 / (count(*) - count(*)) FROM matches m WHERE m.id = CAST(:id AS uuid) "
                                    "AND :lim > 0"))
def test_a_play_that_runs_out_of_time_or_fails_leaves_the_game_read_standing(weighed, pictures, monkeypatch, broken):
    def read():
        st, body, _raw = weighed.run(_tab("game", match_id=str(pictures.games["g1"][0])))
        assert st == 200, body
        body.pop("generated_at")
        return body.pop("play"), body
    play, rest = read()
    assert play["state"] == "ok"
    monkeypatch.setattr(pl, "PL_ONE_KEEP_MS", 13000)             # two of the read's fifteen seconds are the play's
    monkeypatch.setattr(gm, "CGP_PICKS_SQL", broken.replace(":lim", "CAST(:lim AS int)"))
    assert read() == (NOT_READ, rest)


@pytest.mark.parametrize("name", ("g1", "g5", None))
def test_the_statement_after_the_play_has_the_reads_own_limit(weighed, pictures, monkeypatch, name):
    """After a play that was read, one of a casual game and one that failed."""
    if name is None:
        monkeypatch.setattr(gm, "CGP_PICKS_SQL", "SELECT 1 / 0")
    monkeypatch.setattr(pl, "PL_ONE_KEEP_MS", 11000)             # the play's statements have less than the read's five

    async def go():
        async with weighed.sm() as db:
            await gm._cgp_cp.begin_snapshot(db)
            body = await gm.cgp_with_play(db, {"game": {"match_id": str(pictures.games[name or "g1"][0])}})
            return body["play"]["reason"], (await db.execute(text("SELECT current_setting('statement_timeout')"))).scalar()
    assert weighed.run(go()) == ({"g1": None, "g5": "not_ranked", None: "not_read"}[name], "5s")


def test_the_players_games_with_a_few_values_each(weighed, pictures, monkeypatch):
    b = _play(weighed)
    rows = {r["match_id"]: r for r in b["games"]}
    order = [str(pictures.games[k][0]) for k in ("g3", "g2", "g1")]
    assert list(rows) == order and b["games_cut"] is False
    g3, g2, g1 = (rows[i] for i in order)
    assert (g1["fired"], g1["hit_share"], g1["faced"], g1["block_share"], g1["volleys"], g1["aim_middle_mrad"],
            g1["ping_ms"], g1["opponent"], g1["judged"]) == (200, 0.25, 11, 0.2727, 8, 27.5, 48, "Made-up 02", True)
    assert (g2["fired"], g2["hit_share"], g2["faced"], g2["block_share"], g2["ping_ms"]) == (None, None, 5, 0.0, None)
    # G3's record lost aim inputs: the 70 volleys are no game's aim
    assert [g3[k] for k in ("fired", "faced", "block_share", "volleys", "aim_middle_mrad")] == [None] * 5
    # the finding of G2 names O and was posted, the one of G1 was not: O's own, and G2 has none of P's
    assert (g2["findings"], g2["posted"]) == (0, 0)
    mine = {r["match_id"]: r for r in _play(weighed, steam=S_O)["games"]}
    assert [(mine[i]["findings"], mine[i]["posted"]) for i in order[1:]] == [(1, 1), (1, 0)]
    # a game nobody worked through has no count at all, and without a rule set no game has one
    (seen,) = _play(weighed, steam=S_SEEN)["games"]
    assert (seen["judged"], seen["findings"], seen["posted"]) == (False, None, None)
    # several findings of the days read are in O's games; with one of them read, no game's count is known
    assert _play(weighed, steam=S_O)["games_findings_partial"] is False
    with monkeypatch.context() as m:
        m.setitem(pl._pl_cp.BOUNDS, "SITTING_SCAN", 1)
        part = _play(weighed, steam=S_O)
        assert part["games_findings_partial"] is True and part["findings_daily"]["partial"] is True
        assert part["findings_daily"]["findings_cut"] is True
        assert {(r["findings"], r["posted"]) for r in part["games"]} == {(None, None)}
        assert True in {r["judged"] for r in part["games"]}
    monkeypatch.setitem(weighed.state, "rules", ("absent", None, "no rule set"))
    assert {(r["judged"], r["findings"]) for r in _play(weighed)["games"]} == {(None, None)}
    monkeypatch.setattr(pl, "PL_GAMES_SHOWN", 1)
    b = _play(weighed)
    assert [r["match_id"] for r in b["games"]] == order[:1] and b["games_cut"] is True


def test_the_records_behind_the_list_of_games_are_opened_off_the_event_loop(weighed, pictures, monkeypatch):
    sent, off = [], pl._pl_cp._cp_off_loop

    async def seen(fn, *args):
        sent.append(fn.__name__)
        return await off(fn, *args)
    monkeypatch.setattr(pl._pl_cp, "_cp_off_loop", seen)
    assert len(_play(weighed)["games"]) == 3 and sent.count("pl_games") == 1


def test_every_statement_of_the_game_picture_was_executed(weighed, pictures):
    _game(weighed, pictures, "g1")
    ran = {_norm_run(s) for s in weighed.stmts}
    mine = {n: v for n, v in vars(gm).items() if n.endswith("_SQL")}
    assert len(mine) == 4 and [n for n, s in mine.items() if _norm_src(s) not in ran] == []
