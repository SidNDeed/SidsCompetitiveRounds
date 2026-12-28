"""GROUP-ENDS part 7, the places that were left: the 1v1 payout and its
janitor, the 2v2 completion without a game, the refund of a 1v1 series, and
the refund of a lobby's wagers with its queue.

The rule is test_refused_bettor_pg's. In a payout a bettor who may not be paid
gets the stake back and the others are settled; a refund leaves nobody out; a
503 (the list cannot be read) stops the whole. Before, the 1v1 payout and the
three refunds were refused as a whole, and the 1v1 janitor and the completion
without a game asked nobody and paid such an account its win.

Each scene runs the real function on a cf_pg schema. Needs CF_TEST_PG_DSN.
"""

import os
import sys
from types import SimpleNamespace

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

from fastapi import HTTPException  # noqa: E402

import group_ends_pg as ge  # noqa: E402
import main  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402
import test_qclose1_pg as q  # noqa: E402
import test_refused_bettor_pg as r7  # noqa: E402
from test_refused_bettor_pg import BACK, LOST, OPEN, SETTLED, WON  # noqa: E402


def refuse_in(env, refuse, bettor, winner):
    if refuse == "bettor":
        ge.not_payable(env, bettor)
    elif refuse == "winner":
        ge.not_payable(env, winner)
    elif refuse == "503":
        ge.list_unreadable(env)


async def refused_or_done(coro):
    """The status a direct call was refused with, or None."""
    try:
        await coro
    except HTTPException as exc:
        return exc.status_code


# -- 1v1 -----------------------------------------------------------------------------------

async def solo_six(env, *, complete=True):
    """Six wagers on one 1v1 series, as in test_refused_bettor_pg: the sixth
    bettor has the lowest id and comes first in the janitor's order."""
    gid = await q.ranked_with_bet(env, age_s=1800)
    p1, p2 = await env.conn.fetchrow(
        "SELECT player1_id, player2_id FROM ranked_series WHERE id = $1", gid)
    ps = [p[0] for p in await r7.ffa_people(env, 6)]
    ps = ps[1:] + ps[:1]
    bids = [await ge.solo_bet(env, gid, p, p2 if i in (3, 4) else p1) for i, p in enumerate(ps)]
    if complete:
        await ge.complete_solo(env, gid, p1)
    return SimpleNamespace(gid=gid, p1=p1, ps=ps, bids=bids)


async def states(env, table, bids):
    return [await ge.outcome(env, table, b) for b in bids]


async def solo_settle(env, refuse="bettor"):
    s = await solo_six(env)
    refuse_in(env, refuse, s.ps[5], s.p1)
    said = await refused_or_done(ge.settle_solo(env, s.gid))
    return said, await states(env, "bets", s.bids)


async def solo_janitor(env, refuse="bettor", *, short=False, loop=None):
    s = await solo_six(env)
    refuse_in(env, refuse, s.ps[5], s.p1)
    if short:                           # their balance no longer covers the stake
        await env.conn.execute("UPDATE players SET gold_spent = 0 WHERE id = $1", s.ps[5])
    await q.tick(env, loop or main.queue_cleanup_loop)
    return await states(env, "bets", s.bids)


async def solo_refund(env, refuse="bettor"):
    s = await solo_six(env, complete=False)
    refuse_in(env, refuse, s.ps[5], s.p1)

    async def go():
        async with env.sm() as db:
            await main._refund_series_bets(db, s.gid)
            await db.commit()
    said = await refused_or_done(go())
    return said, await states(env, "bets", s.bids)


def test_pg_1v1_five_are_settled_and_the_sixth_gets_the_stake_back(monkeypatch):
    async def body(env):
        assert await solo_settle(env) == (None, SETTLED)
        assert await solo_janitor(env) == SETTLED
        assert await solo_refund(env) == (None, [BACK] * 6), "a refund leaves nobody out"
    q.run(monkeypatch, body, prefix="ge7bs")


def test_pg_1v1_a_refused_winner_or_an_unreadable_list_stops_the_whole(monkeypatch):
    async def body(env):
        assert await solo_settle(env, "winner") == (403, [OPEN] * 6)
        assert await solo_settle(env, "503") == (503, [OPEN] * 6)
        assert await solo_refund(env, "503") == (503, [OPEN] * 6)
        assert await solo_janitor(env, "503") == [OPEN] * 6
    q.run(monkeypatch, body, prefix="ge7bt")


def test_pg_1v1_a_stake_that_cannot_go_back_stays_open_and_the_sweep_goes_on(monkeypatch):
    """The sixth is the first of the sweep, so a sweep that ends there pays
    nobody, at this pass and at each one after it."""
    async def body(env):
        got = await solo_janitor(env, short=True)
        assert got[:5] == [WON, WON, WON, LOST, LOST] and got[5][:2] == (None, None), got
        ends = q.mutant(main.queue_cleanup_loop,
                        "except StakeRefundRefused as ex:", "except ZeroDivisionError as ex:")
        assert await solo_janitor(env, short=True, loop=ends) == [OPEN] * 5 + [(None, None, 5000, -100)], (
            "RED: one stake that cannot go back ends the sweep")
    q.run(monkeypatch, body, prefix="ge7bu")


# -- 2v2, completed without a game ------------------------------------------------------------

async def team_forfeit(env, refuse="bettor"):
    g = await LF.team_series(env, queue=False)
    ps, bids = await r7.six(env, lambda p, on: ge.team_bet(env, g.sid, p, 1 if on else 2))
    if refuse == "503":
        ge.only_the_bettors_unreadable(env)
    else:
        ge.not_payable(env, ps[5].id)
    async with env.sm() as db:
        await main._complete_team_series_with_ratings(db, g.sid, 1, "ge7b")
        await db.commit()
    assert await env.conn.fetchval(
        "SELECT status FROM team_series WHERE id = $1", g.sid) == "completed"
    return await states(env, "team_bets", bids)


def test_pg_a_completion_without_a_game_leaves_the_sixth_out(monkeypatch):
    async def body(env):
        assert await team_forfeit(env) == SETTLED
        assert await team_forfeit(env, "503") == [OPEN] * 6, "the series stands, its wagers wait"
    LF.lf_case(monkeypatch, body, "ge7bv")


# -- a lobby that never started ------------------------------------------------------------------

async def lobby_wagers(env, *, status):
    """Three wagers of 100; the first, by age, is the refused account's."""
    lid, (host,) = await env.lobby("team", 1)
    ps, bids = await ge.bettors(env, 3), []
    for i, p in enumerate(ps):
        await env.conn.execute("UPDATE players SET gold_spent = 100 WHERE id = $1", p.id)
        bids.append(await env.conn.fetchval(
            "INSERT INTO lobby_bets (mode, lobby_id, player_id, amount, target_steams, status,"
            " resolved_at, created_at) VALUES ('team', $1, $2, 100, $3, CAST($4 AS text),"
            " CASE WHEN CAST($4 AS text) = 'open' THEN NULL ELSE NOW() END,"
            " NOW() - make_interval(mins => $5)) RETURNING id",
            lid, p.id, host.sid, status, 30 - i))
    return lid, ps, bids


async def lobby_states(env, bids):
    return [tuple(await env.conn.fetchrow(
        "SELECT b.status, p.gold_earned - p.gold_spent FROM lobby_bets b"
        "  JOIN players p ON p.id = b.player_id WHERE b.id = $1", b)) for b in bids]


async def lobby_refund(env, refuse="bettor"):
    lid, ps, bids = await lobby_wagers(env, status="open")
    refuse_in(env, refuse, ps[0].id, None)
    async with env.sm() as db:
        await main._refund_lobby_bets(db, "team", lid, "lobby_disbanded")
        await db.commit()
    return await lobby_states(env, bids)


async def lobby_queue(env, refuse="bettor"):
    lid, ps, bids = await lobby_wagers(env, status="refund_pending")
    refuse_in(env, refuse, ps[0].id, None)
    async with env.sm() as db:
        await main._flush_lobby_bet_refunds(db, "team", lid)
    return await lobby_states(env, bids)


RETURNED = [("refunded", 5000)] * 3


@pytest.mark.parametrize("refund,waits", [(lobby_refund, "open"), (lobby_queue, "refund_pending")],
                         ids=["dissolved", "queue"])
def test_pg_a_lobbys_refund_leaves_nobody_out(monkeypatch, refund, waits):
    async def body(env):
        assert await refund(env) == RETURNED
        assert await refund(env, "503") == [(waits, 4900)] * 3
        env.mp.setattr(main, "_refused_bettors", r7._as_before)
        assert await refund(env) == [(waits, 4900)] * 3, "RED: one refusal, no stake back"
    LF.lf_case(monkeypatch, body, "ge7bw")


# -- mutants ------------------------------------------------------------------------------------

def test_pg_the_mutants_are_red(monkeypatch):
    async def solo(env):
        env.mp.setattr(main, "_refused_bettors", r7._as_before)
        assert await solo_settle(env) == (403, [OPEN] * 6), "RED: one refusal, nobody paid"
        assert await solo_refund(env) == (403, [OPEN] * 6), "RED: one refusal, no stake back"
        env.mp.setattr(main, "_refused_bettors", r7._nobody_is_left_out)
        assert (await solo_janitor(env))[5] == WON, "RED: the janitor pays the refused account"
        assert (await solo_settle(env))[1][5] == WON
        env.mp.setattr(main, "_refused_bettors", r7._every_answer_leaves_out)
        assert await solo_refund(env, "503") == (None, [BACK] * 6), (
            "RED: a pass that could not read the list moved gold")
    q.run(monkeypatch, solo, prefix="ge7bm")

    async def team(env):
        env.mp.setattr(main, "_refused_bettors", r7._nobody_is_left_out)
        assert (await team_forfeit(env))[5] == WON, "RED: the completion pays the refused account"
    LF.lf_case(monkeypatch, team, "ge7bn")
