"""One press of the bot's bet button costs one stake, by the server's record
alone, on each of the four boards that take a wager.

The bot sends one request a press (test_bot_bets.py). Here are the routes it
calls and what they store. THE LOST ANSWER: the first request is carried out
and its answer is thrown away. The player's bet list then holds the wager, so
the bot can name it; a lobby's wager is in no list before the host starts, and
there the bot says that it does not know. THE SECOND PRESS, on purpose or at
the same moment: while the first wager stands the route refuses in words
("Already bet on this ..."), and neither gold nor a row moves for it.

Needs CF_TEST_PG_DSN.
"""

import asyncio
import os
import sys
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

from fastapi import HTTPException  # noqa: E402

import group_ends_pg as ge  # noqa: E402
import inv_pg  # noqa: E402
import main  # noqa: E402
import test_ffa_broken_up_pg as broken  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402
import test_lobby_bet_again_pg as again  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

KEY = "one-press-key"
STAKE = 100


def board(route, table, p, listed, **where):
    return SimpleNamespace(route=route, table=table, pid=p[0], sid=p[1], listed=listed, where=where)


async def solo(env):
    gid = await q.ranked_with_bet(env, age_s=300)
    on = await env.conn.fetchval(
        "SELECT p.steam_id FROM ranked_series s JOIN players p ON p.id = s.player1_id WHERE s.id = $1", gid)
    return board(main.place_discord_bet, "bets", await env.bettor(), [(str(gid), "0-0")],
                 series_id=str(gid), bet_on_steam_id=on)


async def team(env):
    g = await LF.team_series(env)
    p, = await ge.bettors(env, 1)
    return board(main.place_discord_team_bet, "team_bets", (p.id, p.sid), [(str(g.sid), "0-0")],
                 team_series_id=str(g.sid), bet_on_team=1)


async def ffa(env):
    lob = await broken.bettable_sitting(env, (2, 3, 4))
    return board(main.place_discord_ffa_bet, "ffa_bets", await env.bettor(), [(str(lob.lid), "game 2")],
                 lobby_id=str(lob.lid), bet_on_steam_id=lob.sids[0], game_number=2)


async def lobby(env):
    t = await again.table(env, "team")
    return board(main.place_discord_lobby_bet, "lobby_bets", (t.bettor.id, t.bettor.sid), [],
                 mode="team", lobby_id=str(t.lid), target_steams=t.target(0))


async def press(env, b):
    """One request of the bot: (status, the refusal's words or the answer)."""
    async with env.sm() as db:
        try:
            return 200, await b.route(discord_user_id="d" + b.sid, amount=STAKE, db=db,
                                      x_internal_key=KEY, **b.where)
        except HTTPException as no:
            return no.status_code, no.detail


async def stands(env, b):
    """(gold spent, the player's ledger, their wagers of this kind, their bet list)."""
    async with env.sm() as db:
        bets = (await main.get_player_bets(b.sid, limit=100, db=db))["bets"]
    return (await env.conn.fetchval("SELECT COALESCE(gold_spent, 0) FROM players WHERE id = $1", b.pid),
            [r["amount"] for r in await env.conn.fetch(
                "SELECT amount FROM gold_transactions WHERE player_id = $1", b.pid)],
            [r["amount"] for r in await env.conn.fetch(
                "SELECT amount FROM %s WHERE player_id = $1" % b.table, b.pid)],
            [(x["series_id"], x["series_score"]) for x in bets])


BOARDS = [(q.run, solo, "series"), (LF.lf_case, team, "series"), (q.run, ffa, "game"),
          (inv_pg.case, lobby, "lobby")]


@pytest.mark.parametrize("at_once", [False, True], ids=["answer-lost", "at-once"])
@pytest.mark.parametrize("case,make,word", BOARDS, ids=[b[1].__name__ for b in BOARDS])
def test_pg_a_second_press_moves_nothing_while_the_first_wager_stands(monkeypatch, case, make, word, at_once):
    """MUTATION: a lobby's open wager may be taken over like a refunded one;
    the second press stakes again (red at [lobby])."""
    async def body(env):
        env.mp.setenv("API_SECRET_KEY", KEY)
        env.mp.setattr(main, "MATCH_HMAC_SECRET", KEY)
        env.mp.setattr(main, "_odds_multiplier", lambda *_a, **_k: 1.6)
        ge.every_pair_reports_live_points(env)
        b = await make(env)
        await env.conn.execute("UPDATE players SET discord_id = $2 WHERE id = $1", b.pid, "d" + b.sid)
        refused = (409, "Already bet on this " + word)
        once = (STAKE, [-STAKE], [STAKE], b.listed)
        if at_once:
            heard = sorted(await asyncio.gather(press(env, b), press(env, b)), key=lambda a: a[0])
            assert [a[0] for a in heard] == [200, 409] and heard[1] == refused, heard
        else:
            await press(env, b)                       # carried out; nobody hears its answer
            assert await stands(env, b) == once, "the record holds the wager of the lost answer"
            assert await press(env, b) == refused
        assert await stands(env, b) == once
    case(monkeypatch, body, "one_press")
