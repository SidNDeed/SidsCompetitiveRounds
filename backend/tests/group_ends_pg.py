"""What the GROUP-ENDS suites share: a signed 2v2 report in any seat order,
wagers on a 2v2 series and on an FFA game, and accounts that may not be paid.
No test in here. The cases run on test_leave_free_1_pg's lf_case (2v2, 1v1)
and test_qclose1_pg's run (FFA)."""

import os
import sys

from fastapi import HTTPException

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import main  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402
from inv_pg import Req  # noqa: E402

SEATS = ("t1a", "t1b", "t2a", "t2b")
TURNED = (2, 3, 0, 1)           # the same pairs, the sides the other way round


def report2v2(g, t1, t2, *, game=1, order=(0, 1, 2, 3), rep=0, winner=None, token=None, **kw):
    """The signed report of one game of the series `g`: `order` names which of
    g.ps sits in the report's t1a, t1b, t2a, t2b; `t1`-`t2` are the rounds of
    the report's OWN sides; `rep` is the index of the reporter in g.ps. The
    digits of the room are the game's start: ten minutes from game to game."""
    ps = [g.ps[i] for i in order]
    room = "%s_%s_r%d" % (g.room, token or "12%02d56" % (24 + 10 * game), game)
    winner = winner or (1 if t1 > t2 else 2)
    me = g.ps[rep].sid
    sig = LF._sig("%s:%s:%s:%s:%d:%d:true:%s:%s:%d:%s" % (
        ps[0].sid, ps[1].sid, ps[2].sid, ps[3].sid, t1, t2, me, room, winner, g.sid))
    return main.TeamMatchReport(
        series_id=str(g.sid), t1_rounds_won=t1, t2_rounds_won=t2, winner_team=winner,
        photon_room_id=room, is_ranked=True, reported_by_steam_id=me, hmac_signature=sig,
        **{slot: {"steam_id": p.sid, "display_name": p.name} for slot, p in zip(SEATS, ps)}, **kw)


def send2v2(rep, fn=None):
    return lambda db: (fn or main.submit_team_match)(rep, Req(rep.reported_by_steam_id), db)


async def bettors(env, n, gold=5000):
    """n players outside the match, each holding `gold`."""
    ps = await env.players(n)
    await env.conn.execute(
        "UPDATE players SET gold_earned = $2, gold_spent = 0 WHERE id = ANY($1::uuid[])",
        [p.id for p in ps], gold)
    return ps


async def team_bet(env, sid, p, team, amount=100, odds=2.5):
    """An unsettled 2v2 wager with its stake moved as the route moves it."""
    await env.conn.execute(
        "UPDATE players SET gold_spent = COALESCE(gold_spent, 0) + $2 WHERE id = $1", p.id, amount)
    await env.conn.execute(
        "INSERT INTO gold_transactions (player_id, amount, reason, reference_id, created_at)"
        " VALUES ($1, $2, 'team_bet_stake', $3, NOW())", p.id, -amount, str(sid))
    return await env.conn.fetchval(
        "INSERT INTO team_bets (player_id, team_series_id, bet_on_team, amount, odds_multiplier)"
        " VALUES ($1, $2, $3, $4, $5) RETURNING id", p.id, sid, team, amount, odds)


async def outcome(env, table, bid):
    """(payout, kind, the bettor's balance, the ledger's sum) of one wager."""
    r = await env.conn.fetchrow(
        "SELECT b.payout, b.settlement_kind AS kind,"
        "       COALESCE(p.gold_earned, 0) - COALESCE(p.gold_spent, 0) AS gold,"
        "       (SELECT COALESCE(SUM(t.amount), 0) FROM gold_transactions t"
        "         WHERE t.player_id = p.id) AS ledger"
        "  FROM %s b JOIN players p ON p.id = b.player_id WHERE b.id = $1" % table, bid)
    return tuple(r)


def not_payable(env, *pids):
    """Those accounts are the ones the settlement must not pay."""
    names = {str(p) for p in pids}

    async def uuids(_db):
        return set(names)
    env.mp.setattr(main, "_service_player_uuids", uuids)


def list_unreadable(env):
    """The list of those accounts cannot be read: the question answers 503."""
    async def uuids(_db):
        raise HTTPException(status_code=503, detail="service_policy_unavailable")
    env.mp.setattr(main, "_service_player_uuids", uuids)


def only_the_bettors_unreadable(env):
    """The list cannot be read when the wagers' own question is asked; every
    other question of the same pass is answered as before."""
    real = main._refused_bettors

    async def refused(db, ids, where):
        kept = main._service_player_uuids
        list_unreadable(env)
        try:
            return await real(db, ids, where)
        finally:
            env.mp.setattr(main, "_service_player_uuids", kept)
    env.mp.setattr(main, "_refused_bettors", refused)


def every_pair_reports_live_points(env):
    async def yes(*_a, **_k):
        return True
    env.mp.setattr(main, "_live_points_capable", yes)


# -- 1v1 (on test_qclose1_pg's run) ---------------------------------------------------

async def solo_bet(env, gid, pid, on_pid, amount=100, odds=2.5):
    """An unsettled 1v1 wager, old enough for the janitor, its stake moved as
    the route moves it."""
    await env.conn.execute(
        "UPDATE players SET gold_spent = COALESCE(gold_spent, 0) + $2 WHERE id = $1", pid, amount)
    await env.conn.execute(
        "INSERT INTO gold_transactions (player_id, amount, reason, reference_id, created_at)"
        " VALUES ($1, $2, 'bet_stake', $3, NOW())", pid, -amount, str(gid))
    return await env.conn.fetchval(
        "INSERT INTO bets (player_id, series_id, bet_on_player_id, amount, odds_multiplier,"
        " created_at) VALUES ($1, $2, $3, $4, $5, NOW() - INTERVAL '20 minutes') RETURNING id",
        pid, gid, on_pid, amount, odds)


async def complete_solo(env, gid, winner):
    await env.conn.execute(
        "UPDATE ranked_series SET status = 'completed', winner_id = $2, p1_series_wins = 2,"
        " completed_at = NOW() WHERE id = $1", gid, winner)


async def settle_solo(env, gid):
    async with env.sm() as db:
        series = (await db.execute(
            main.select(main.RankedSeries).where(main.RankedSeries.id == gid))).scalar_one()
        await main._settle_series_bets(db, series)
        await db.commit()
