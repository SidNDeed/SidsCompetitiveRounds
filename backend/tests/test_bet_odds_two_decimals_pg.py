"""A new 1v1 or 2v2 wager stores the odds that the panel shows, two decimals,
as FFA does: stake x shown odds is what a win pays.

The price is 1.5987 here, shown as 1.6: a stake of 1000 pays 1600, where the
full odds pay 1598 or 1599. The amounts are chosen so that they are the same
whether a payout is rounded or cut off. Asked: the two routes, a lobby's wager
that is bound to the series at Start, the floor of 1.10 (still asked of the full
odds) and a wager that was open before (it keeps the odds it stored).
Needs CF_TEST_PG_DSN.
"""

import hashlib
import hmac
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

from fastapi import HTTPException  # noqa: E402

import cf_asm  # noqa: E402
import group_ends_pg as ge  # noqa: E402
import main  # noqa: E402
import test_leave_free_1_pg as LF  # noqa: E402
import test_qclose1_pg as q  # noqa: E402
from inv_pg import Req  # noqa: E402

SECRET = "ge-odds-test-secret"
RAW = 1.5987
SHOWN = (1.6, 1.6, 1600, 1600)      # stored, answered, quoted, paid


def price(env, raw):
    env.mp.setattr(main, "_odds_multiplier", lambda *_a, **_k: raw)
    ge.every_pair_reports_live_points(env)


async def solo(env, route=None, raw=RAW):
    """One wager of 1000 through the 1v1 route, and its series' end."""
    env.mp.setattr(main, "MATCH_HMAC_SECRET", SECRET)
    price(env, raw)
    gid = await q.ranked_with_bet(env, age_s=300)
    p1 = await env.conn.fetchrow(
        "SELECT p.id, p.steam_id FROM ranked_series s JOIN players p ON p.id = s.player1_id"
        " WHERE s.id = $1", gid)
    pid, sid = await env.bettor()
    sig = hmac.new(SECRET.encode(), ("bet:%s:%s:%s:1000" % (sid, gid, p1["steam_id"])).encode(),
                   hashlib.sha256).hexdigest()
    async with env.sm() as db:
        ans = await (route or main.place_bet)(
            steam_id=sid, series_id=str(gid), bet_on_steam_id=p1["steam_id"], amount=1000,
            sig=sig, db=db, request=cf_asm.FakeRequest())
    await ge.complete_solo(env, gid, p1["id"])
    await ge.settle_solo(env, gid)
    odds, paid = await env.conn.fetchrow(
        "SELECT odds_multiplier, payout FROM bets WHERE series_id = $1 AND player_id = $2", gid, pid)
    return odds, ans["odds_multiplier"], ans["potential_payout"], paid


async def end_team(env, g):
    for game in (1, 2):
        ans = await env.call(ge.send2v2(ge.report2v2(g, 5, 1, game=game)))
        assert ans.status == 200, ans


async def team(env, route=None, raw=RAW):
    """The same through the 2v2 route."""
    price(env, raw)
    g = await LF.team_series(env)
    p, = await ge.bettors(env, 1)
    ans = await env.call(lambda db: (route or main.place_team_bet)(
        Req(p.sid), steam_id=p.sid, team_series_id=str(g.sid), bet_on_team=1, amount=1000,
        sig=LF._sig("team-bet:%s:%s:1:1000" % (p.sid, g.sid)), db=db))
    assert ans.status == 200, ans
    await end_team(env, g)
    odds, paid = await env.conn.fetchrow(
        "SELECT odds_multiplier, payout FROM team_bets WHERE team_series_id = $1", g.sid)
    return odds, ans["odds_multiplier"], ans["potential_payout"], paid


async def bound(env, bind=None):
    """A lobby's wager of 1000 on the pair t1, bound to the series."""
    g = await LF.team_series(env)
    p, = await ge.bettors(env, 1)
    sides = {1: sorted(x.sid for x in g.ps[:2]), 2: sorted(x.sid for x in g.ps[2:])}
    await env.conn.execute("UPDATE players SET gold_spent = 1000 WHERE id = $1", p.id)
    lid = main.uuid.uuid4()
    bid = await env.conn.fetchval(
        "INSERT INTO lobby_bets (mode, lobby_id, player_id, amount, target_steams)"
        " VALUES ('team', $1, $2, 1000, $3) RETURNING id", lid, p.id, ":".join(sides[1]))
    ctx = {"series_id": g.sid, "roster_pids": {x.id for x in g.ps}, "sides": sides,
           "mults": {1: RAW, 2: RAW}}
    async with env.sm() as db:
        why = await (bind or main._bind_one_lobby_bet)(
            db, "team", lid, ctx,
            {"id": bid, "player_id": p.id, "amount": 1000, "target_steams": ":".join(sides[1])})
        await db.commit()
    assert why is None, why
    await end_team(env, g)
    return tuple(await env.conn.fetchrow(
        "SELECT odds_multiplier, payout FROM team_bets WHERE team_series_id = $1", g.sid))


def test_pg_a_1v1_wager_pays_the_shown_odds(monkeypatch):
    async def body(env):
        assert await solo(env) == SHOWN
        full = await solo(env, LF._mutant_route(
            main, "place_bet", "    mult = round(mult, 2)\n", ""))
        assert full[:2] == (RAW, 1.6) and full[3] != 1600, "RED: shown 1.6, paid by 1.5987"
    q.run(monkeypatch, body, prefix="ge_odds1")


def test_pg_a_2v2_wager_pays_the_shown_odds(monkeypatch):
    async def body(env):
        assert await team(env) == SHOWN
        full = await team(env, LF._mutant_route(
            main, "place_team_bet", "    mult = round(mult, 2)   #", "    #"))
        assert full[:2] == (RAW, 1.6) and full[3] != 1600, "RED: shown 1.6, paid by 1.5987"
    LF.lf_case(monkeypatch, body, "ge_odds2")


def test_pg_a_lobbys_wager_is_bound_at_the_shown_odds(monkeypatch):
    async def body(env):
        assert await bound(env) == (1.6, 1600)
        odds, paid = await bound(env, LF._mutant_fn(
            main, "_bind_one_lobby_bet", '"amt": bet["amount"], "mult": round(mult, 2)})).scalar()   #',
            '"amt": bet["amount"], "mult": mult})).scalar()   #'))
        assert odds == RAW and paid != 1600, "RED: bound at the full odds"
    LF.lf_case(monkeypatch, body, "ge_odds3")


def test_pg_the_floor_is_asked_of_the_full_odds(monkeypatch):
    async def body(env):
        with pytest.raises(HTTPException) as no:
            await solo(env, raw=1.0987)              # 1.1 at two decimals
        assert no.value.status_code == 409 and "no meaningful profit" in no.value.detail
        assert (await solo(env, raw=1.1013))[:2] == (1.1, 1.1)
        assert (await solo(env, raw=1.10))[:2] == (1.1, 1.1), "the floor itself is taken"
    q.run(monkeypatch, body, prefix="ge_odds4")

    async def two_v_two(env):
        assert (await team(env, raw=1.10))[:2] == (1.1, 1.1), "the floor itself is taken"
    LF.lf_case(monkeypatch, two_v_two, "ge_odds7")


def test_pg_an_open_wager_keeps_the_odds_it_stored(monkeypatch):
    """10000 x 1.5987 is 15987, rounded or cut off."""
    async def one_v_one(env):
        gid = await q.ranked_with_bet(env, age_s=300)
        p1 = await env.conn.fetchval("SELECT player1_id FROM ranked_series WHERE id = $1", gid)
        pid, _sid = await env.bettor(20000)
        bid = await ge.solo_bet(env, gid, pid, p1, amount=10000, odds=RAW)
        await ge.complete_solo(env, gid, p1)
        await ge.settle_solo(env, gid)
        assert (await ge.outcome(env, "bets", bid))[:2] == (15987, "won")
    q.run(monkeypatch, one_v_one, prefix="ge_odds5")

    async def two_v_two(env):
        g = await LF.team_series(env)
        p, = await ge.bettors(env, 1, gold=20000)
        bid = await ge.team_bet(env, g.sid, p, 1, amount=10000, odds=RAW)
        await end_team(env, g)
        assert (await ge.outcome(env, "team_bets", bid))[:2] == (15987, "won")
    LF.lf_case(monkeypatch, two_v_two, "ge_odds6")
