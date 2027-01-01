"""BOARD R-287: the in-room line and the profile count the same ranked series.

GET /h2h/{caller}/{opponent} and GET /players/{opponent}?viewer_steam_id= run
over inv_pg's case schema for one pair whose completed series ended 2:0, 2:1,
1:0 and 1:1. A series counts when a side won two of its games; a row closed
before that counts in neither answer.
"""

import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from inv_pg import Req, case  # noqa: E402

import main  # noqa: E402


async def _series(env, a, b, wins, **cols):
    await env.conn.execute(
        "INSERT INTO ranked_series (id, player1_id, player2_id, p1_series_wins, p2_series_wins, status,"
        "  live_p1_points, live_p2_points, is_tournament, is_private, created_at, completed_at, invalidated_at)"
        " VALUES ($1, $2, $3, $4, $5, $6::varchar, 0, 0, FALSE, FALSE, NOW(),"
        "         CASE WHEN $6::varchar = 'completed' THEN NOW() END, CASE WHEN $7::boolean THEN NOW() END)",
        uuid.uuid4(), a.id, b.id, wins[0], wins[1], cols.get("status", "completed"), cols.get("voided", False))


async def _both(env, me, opp):
    """(won, lost, total) of the line and of the profile, and the line's ties."""
    env.mp.setattr(main, "_h2h_last_read", {})
    line = await env.ok(lambda db: main.h2h_summary(me.sid, opp.sid, Req(me.sid), db))
    page = await env.ok(lambda db: main.get_player_stats(
        steam_id=opp.sid, viewer_steam_id=me.sid, db=db))
    line, page = line.body, page.body
    return ((line.series_won, line.series_lost, line.series_total),
            (page.h2h_series_wins, page.h2h_series_losses,
             page.h2h_series_wins + page.h2h_series_losses), line.series_tied)


async def scene(env):
    async def session(request, steam_id, db):
        return True
    env.mp.setattr(main, "_strict_steam_session_ok", session)
    me, opp = await env.players(2)
    want = [0, 0]
    for wins, won, lost in (((2, 0), 1, 0), ((1, 0), 0, 0), ((1, 1), 0, 0), ((2, 1), 1, 0),
                            ((0, 1), 0, 0), ((1, 2), 0, 1)):
        for a, b, w in ((me, opp, wins), (opp, me, wins[::-1])):      # either seat
            await _series(env, a, b, w)
            want[0] += won
            want[1] += lost
            line, page, tied = await _both(env, me, opp)
            assert (line, tied) == ((want[0], want[1], sum(want)), 0), ("HS line", wins, line, tied, want)
            assert page == line, ("HS profile", wins, page, line)
    await _series(env, me, opp, (2, 0), status="active")
    await _series(env, me, opp, (2, 0), voided=True)
    line, page, tied = await _both(env, me, opp)
    assert (line, page, tied) == ((4, 2, 6), (4, 2, 6), 0), ("HS open or voided", line, page, tied)
    back, page, _ = await _both(env, opp, me)
    assert back == page == (2, 4, 6), ("HS the other player's view", back, page)


def test_the_line_and_the_profile_count_the_same_series(monkeypatch):
    async def body(env):
        await scene(env)
    case(monkeypatch, body, prefix="h2hs")


RULE = "AND (rs.p1_series_wins >= 2 OR rs.p2_series_wins >= 2)"
# name -> (old, new, a text of the statement it belongs to, tag)
MUTANTS = {
    "HS.LINE_COUNTS_ALL": (RULE, "", "pair_series", "HS line"),
    "HS.PROFILE_COUNTS_ALL": (RULE, "", "rs.player1_id AS p1, rs.p1_series_wins AS p1w", "HS profile"),
    "HS.ONE_SIDE_ONLY": (RULE, "AND rs.p1_series_wins >= 2", "pair_series", "HS line"),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_is_seen(monkeypatch, name):
    old, new, where, tag = MUTANTS[name]

    async def body(env):
        with env.rewriting(old, new, where=where) as hits:
            with pytest.raises(AssertionError) as got:
                await scene(env)
        assert hits, ("the mutant met no statement", name)
        # pytest turns the tuple after an assert into its text; the tag stands first in it.
        assert ("('" + tag + "'") in str(got.value)[:200], (name, str(got.value)[:400])
    case(monkeypatch, body, prefix="h2hsm")
