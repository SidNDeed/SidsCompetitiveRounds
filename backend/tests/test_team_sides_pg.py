"""GROUP-ENDS part 9: a 2v2 series has ONE pair 1.

The first report decides which pair is team 1 (the series' slots are stamped
to it). A later report that names the same pairs the other way round was
accepted and counted by its own labels: series and bets went to one pair,
rating and gold to the other. It is now turned to the stored sides before
anything reads it, and a game on record is found whichever way round it is
asked for. The answer speaks in the reporter's own sides.

The reports run through the real route on inv_pg's case schema. Needs
CF_TEST_PG_DSN.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import group_ends_pg as ge  # noqa: E402
import main  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402


async def send(env, g, t1, t2, *, game, turned=False):
    """One game: `t1`-`t2` are the rounds of the STORED pairs, whichever way
    round the report names them."""
    if turned:
        rep = ge.report2v2(g, t2, t1, game=game, order=ge.TURNED, t2a_fps=144, t1_points_total=3,
                           t2_points_total=11, point_timeline="1:0,1:1,1:2")
    else:
        rep = ge.report2v2(g, t1, t2, game=game, t1a_fps=144, t1_points_total=11, t2_points_total=3,
                           point_timeline="0:1,1:1,2:1")
    return await env.call(ge.send2v2(rep))


async def world(env, *, turned):
    """Pair 1 wins two games, the second reported `turned`; what each reader
    of the series then says."""
    g = await LF.team_series(env)
    on1, on2 = await ge.bettors(env, 2)
    bids = [await ge.team_bet(env, g.sid, on1, 1), await ge.team_bet(env, g.sid, on2, 2)]
    ans = await send(env, g, 5, 2, game=1)
    assert ans.status == 200 and ans.body.series_score == "1-0", ans
    ans = await send(env, g, 5, 1, game=2, turned=turned)
    assert ans.status == 200, ans
    s = await env.conn.fetchrow("SELECT * FROM team_series WHERE id = $1", g.sid)
    m = await env.conn.fetchrow(
        "SELECT * FROM team_matches WHERE series_id = $1 ORDER BY photon_room_id DESC LIMIT 1", g.sid)
    ids = [p.id for p in g.ps]
    ratings = {r["player_id"]: r["rating"] for r in await env.conn.fetch(
        "SELECT player_id, rating FROM glicko_ratings_2v2 WHERE player_id = ANY($1::uuid[])", ids)}
    paid = {r["player_id"]: r["reason"] for r in await env.conn.fetch(
        "SELECT player_id, reason FROM gold_transactions WHERE reference_id = $1"
        " AND reason LIKE 'team_series_%'", str(g.sid))}
    return g, ans, {
        "series": (s["status"], s["winner_team"], s["t1_series_wins"], s["t2_series_wins"]),
        "sides": [s[k] == p for k, p in zip(("t1a_id", "t1b_id", "t2a_id", "t2b_id"), ids)],
        "row": ([m[k] == p for k, p in zip(("t1a_id", "t1b_id", "t2a_id", "t2b_id"), ids)],
                m["t1_rounds_won"], m["t2_rounds_won"], m["t1_points_total"], m["t2_points_total"],
                m["winner_team"], m["t1a_fps_avg"], m["t2a_fps_avg"], m["point_timeline"]),
        "bets": [(await ge.outcome(env, "team_bets", b))[1] for b in bids],
        "rating_up": [ratings.get(p, 1500.0) > 1500.0 for p in ids],
        "slot_change_up": [(s[k] or 0) > 0 for k in ("t1a_rating_change", "t1b_rating_change",
                                                     "t2a_rating_change", "t2b_rating_change")],
        "gold": [paid.get(p) for p in ids],
    }


WANT = {
    "series": ("completed", 1, 2, 0),
    "sides": [True] * 4,
    "row": ([True] * 4, 5, 1, 11, 3, 1, 144, None, "0:1,1:1,2:1"),
    "bets": ["won", "lost"],
    "rating_up": [True, True, False, False],
    "slot_change_up": [True, True, False, False],
    "gold": ["team_series_win"] * 2 + ["team_series_loss"] * 2,
}


def test_pg_a_turned_second_game_counts_for_the_stored_pair(monkeypatch):
    async def body(env):
        for turned in (False, True):
            g, ans, got = await world(env, turned=turned)
            assert got == WANT, ("turned", turned, got)
            # The answer, in the reporter's own sides: they sit in the
            # report's team 2 when it is turned, and they won 2-0.
            assert ans.body.winner_team == (2 if turned else 1), ans.body
            assert ans.body.series_score == "2-0", ans.body
            mine = ans.body.new_t2a_rating if turned else ans.body.new_t1a_rating
            stored = await env.conn.fetchval(
                "SELECT rating FROM glicko_ratings_2v2 WHERE player_id = $1", g.ps[0].id)
            assert mine == round(stored, 1), ans.body
    LF.lf_case(monkeypatch, body, "ge9a")


async def repeat(env):
    """A turned game 2 that pair 2 wins, sent twice, then the third game and
    the turned one once more: the answers and the number of rows. One search
    finds the game for the route and for the report window (game_identity.recorded_game: the
    four as a set); asked slot by slot it is red in test_game_identity_pg.py, "players-in-listed-order"."""
    g = await LF.team_series(env)
    first = await send(env, g, 5, 2, game=1)
    second = await send(env, g, 3, 5, game=2, turned=True)
    again = await send(env, g, 3, 5, game=2, turned=True)
    assert (first.status, second.status) == (200, 200), (first, second)
    third = await send(env, g, 5, 0, game=3)
    assert third.status == 200 and third.body.series_status == "completed", third
    late = await send(env, g, 3, 5, game=2, turned=True)
    other = await send(env, g, 3, 5, game=2)            # the same game, the other labels
    rows = await env.conn.fetchval("SELECT count(*) FROM team_matches WHERE series_id = $1", g.sid)
    return second, again, late, other, rows


def test_pg_a_repeat_finds_its_game_whichever_way_round(monkeypatch):
    async def body(env):
        second, again, late, other, rows = await repeat(env)
        assert rows == 3
        assert (second.body.winner_team, second.body.series_score) == (1, "1-1"), second.body
        for ans, won, score in ((again, 1, "1-1"), (late, 1, "2-1"), (other, 2, "2-1")):
            assert ans.status == 200 and "duplicate" in ans.body.message, ans
            assert ans.body.match_id == second.body.match_id, ans.body
            assert (ans.body.winner_team, ans.body.series_score) == (won, score), ans.body
    LF.lf_case(monkeypatch, body, "ge9b")


def test_turning_a_report_exchanges_every_side_field():
    """By the ground's own function (main._team_turned): this batch brings no second one."""
    g = LF.Group("team", "00000000-0000-0000-0000-000000000009", "team_ge9",
                 [LF.inv_pg.P(None, "7656%d" % i, "p%d" % i) for i in range(4)])
    rep = ge.report2v2(g, 5, 2, t1a_fps=1, t1b_fps=2, t2a_fps=3, t2b_fps=4, t1_points_total=9,
                       t2_points_total=4, t1a_telemetry={"keys_pressed": 7}, point_timeline="1:0,1:1,2:1")
    back = main._team_turned(rep)
    assert [back.t1a.steam_id, back.t1b.steam_id, back.t2a.steam_id, back.t2b.steam_id] == [
        g.ps[i].sid for i in ge.TURNED]
    assert (back.t1_rounds_won, back.t2_rounds_won, back.winner_team) == (2, 5, 2)
    assert (back.t1_points_total, back.t2_points_total) == (4, 9)
    assert (back.t1a_fps, back.t1b_fps, back.t2a_fps, back.t2b_fps) == (3, 4, 1, 2)
    assert back.t1a_telemetry is None and back.t2a_telemetry.keys_pressed == 7
    assert back.point_timeline == "0:1,1:1,1:2"      # team 1's total stands on the left
    kept = {n for n in type(rep).model_fields if n[:2] not in ("t1", "t2")} - {"winner_team", "point_timeline"}
    assert all(getattr(back, n) == getattr(rep, n) for n in kept)
    assert main._team_turned(back).model_dump() == rep.model_dump()
    assert not hasattr(main, "_team_report_turned"), "two functions turn a report: the point events are lost in one"


def test_pg_mutant_a_report_that_is_not_turned_is_red(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "_settle_team_report", LF._mutant_fn(
            main, "_settle_team_report",
            "    report = _team_report_in_series_order(report, series, by_steam)\n", ""))
        _g, _ans, got = await world(env, turned=True)
        print("RED not-turned", got["series"], got["row"])
        assert got["series"] == ("active", None, 1, 1), "RED: counted by the report's own label"
    LF.lf_case(monkeypatch, body, "ge9m")
