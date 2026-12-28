"""Two answers of the server that this batch leaves as they are, on PostgreSQL. Nothing in it leans on another one.

1. A free-for-all game told again under the lobby's next number is recorded as that number: nothing compares its
   cards with the game before. (The change that asks comes with the held reports of free-for-all games.)
2. A 2v2 game told behind the end of its series is refused with 400 and kept for the staff under the series' state;
   the games, the score and the pay stay. (The change that gives it an answer of its own comes later too.)
Whoever changes one of the two changes its case here. Needs CF_TEST_PG_DSN.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import group_ends_pg as ge  # noqa: E402
import schemas  # noqa: E402
import test_finished_2v2_score_pg as score  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402
import test_qapply_pg as q  # noqa: E402

SEATS = 4


async def tell(env, lob, number, cards_of, *, slot=0):
    """Seat `slot` reports the game `number`; every seat's cards are those of the game `cards_of`."""
    rep = await env.report_req(lob, number, q.res(lob), reporter=lob.sids[slot])
    for p in rep.players:
        seat = lob.sids.index(p.steam_id)
        p.cards = [schemas.CardPick(card_name="QZ %d %d-%d" % (cards_of, seat, k), pick_order=k + 1, round_number=1)
                   for k in range(4)]
    return await env.submit(rep)


def test_an_ffa_game_told_again_as_the_next_one_is_recorded_as_that_one(monkeypatch):
    async def body(env):
        lob = await env.lobby(SEATS, gated=False, ranked=True)
        for game in (1, 2):
            a = await tell(env, lob, game, game)
            assert (a.status, a.body["message"]) == (200, "FFA match recorded"), ("fixture", game, a)
        a = await tell(env, lob, 3, 2, slot=1)
        assert (a.status, a.body["message"]) == (200, "FFA match recorded"), a
        numbers = [r["game_number"] for r in await env.conn.fetch(
            "SELECT game_number FROM ffa_matches WHERE lobby_id = $1 ORDER BY game_number", lob.lid)]
        assert numbers == [1, 2, 3]
        assert await env.conn.fetchval("SELECT count(*) FROM match_report_quarantine WHERE group_id = $1", lob.lid) == 0
    q.run_env(monkeypatch, body)


def test_a_2v2_game_told_behind_the_end_of_its_series_is_refused_and_kept(monkeypatch):
    async def body(env):
        g = await LF.team_series(env)
        for game in (1, 2):
            ans = await env.call(ge.send2v2(ge.report2v2(g, 5, 2, game=game)))
            assert (ans.status, ans.body.series_score) == (200, "%d-0" % game), ("fixture", game, ans)
        before = await score.written(env, g)
        assert before[:2] == (2, ("completed", 2, 0)), before
        ans = await env.call(ge.send2v2(ge.report2v2(g, 2, 5, game=3)))
        assert (ans.status, ans.body) == (400, "team_series is completed"), ans
        assert await score.written(env, g) == before
        assert await score.held(env, g.sid) == [("series_completed", 400, "pending", g.ps[0].id, "2", "5")]
    LF.lf_case(monkeypatch, body, "ge10z")
