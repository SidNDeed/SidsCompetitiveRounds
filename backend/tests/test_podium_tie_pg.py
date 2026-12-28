"""The 1v1 podium and the 1v1 board put equal ratings in one order.

Both sort by rating; the board has always had the player's id as its second
term, the podium had none, so two players with the same rating could change
places on the podium from one refresh to the next, away from the board. The
title item and the podium bonus go by the podium. Needs CF_TEST_PG_DSN, as
test_ranked_without_series_pg does, whose players it uses. No real account.
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cf_pg  # noqa: E402
import main  # noqa: E402
import test_ranked_without_series_pg as rws  # noqa: E402
from test_ranked_without_series_pg import _isolated  # noqa: E402,F401  (the fixture)

ON_THE_BOARD = ("a", "b", "c", "e")          # those with a completed series, seen this month
TERM = "ORDER BY gr.rating DESC, p.id\n"


def test_the_podium_names_the_boards_second_term():
    assert main._PODIUM_QUERY.count(TERM) == 1
    any_game = main._ANY_RANKED_GAME_WITHOUT_SERIES_SQL            # a question of its own, asked before the join
    assert main._PODIUM_QUERY.replace(any_game, "").count("ORDER BY") == 1


def test_four_equal_ratings_stand_on_the_podium_as_on_the_board(_isolated):   # noqa: F811
    cf_pg.require_live_pg()

    async def podium(db):
        main._podium_cache.update({"at": 0.0, "ok": False, "ids": [], "map": {},
                                   "refresh_failed": False})
        return list(await main._podium_player_ids(db))

    async def go():
        async with cf_pg.case("podtie") as (c, sm):
            ids = await rws._seed(c, sm, planted=False, games=2)
            await c.conn.execute(
                "UPDATE glicko_ratings SET rating = 2000 WHERE player_id = ANY($1::uuid[])",
                [ids[n] for n in ON_THE_BOARD])
            async with sm() as db:
                board = await main.get_leaderboard(limit=50, offset=0, min_matches=1,
                                                   include_inactive=False, db=db)
                got = await podium(db)
                _isolated.setattr(main, "_PODIUM_QUERY",
                                  main._PODIUM_QUERY.replace(TERM, "ORDER BY gr.rating DESC, p.id DESC\n"))
                red = await podium(db)
            return ids, [e.steam_id for e in board.entries], got, red

    ids, board, got, red = asyncio.run(go())
    want = sorted(str(ids[n]) for n in ON_THE_BOARD)
    steam = {str(ids[n]): rws.STEAM[n] for n in ON_THE_BOARD}
    assert board == [steam[i] for i in want], board
    assert got == want[:3], got
    print("RED podium-tie", red != want[:3])
    assert red == want[::-1][:3], red
