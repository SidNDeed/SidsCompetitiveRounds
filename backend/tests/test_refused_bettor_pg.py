"""GROUP-ENDS part 7: one bettor who may not be paid does not stop the others.

Four settlements asked once whether ANY of the bettors is an account that may
not be paid, and one such account refused the whole: every other wager on that
game or series stayed open, at each pass again. The question is now asked for
each bettor. A 403 leaves that one out (their stake goes back, the wager reads
'refunded') and the rest are settled; a refusal of a fighter, and a 503 (the
list cannot be read), stop the whole as before.

The four: the FFA settle and the FFA refund, the 2v2 reconcile and the 2v2
report itself. Each runs the real function (the report through its route) on a
cf_pg schema. Needs CF_TEST_PG_DSN.
"""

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

# Six wagers of 100 at 2.5: three on the winner, two on the loser, and the
# sixth, on the winner, by the account that may not be paid.
WON = (250, "won", 5150, 150)
LOST = (0, "lost", 4900, -100)
BACK = (100, "refunded", 5000, 0)
OPEN = (None, None, 4900, -100)
SETTLED = [WON, WON, WON, LOST, LOST, BACK]


async def six(env, place):
    """Six bettors and their wagers, `place(player, on_the_winner)`; the
    sixth bettor comes first in the settlement's own order."""
    ps = sorted(await ge.bettors(env, 6), key=lambda p: str(p.id))
    ps = ps[1:] + ps[:1]
    return ps, [await place(p, i not in (3, 4)) for i, p in enumerate(ps)]


# -- FFA ---------------------------------------------------------------------------

async def ffa_people(env, n):
    out = []
    for _ in range(n):
        pid, sid = await env.bettor(5000)
        out.append((pid, sid))
    return sorted(out, key=lambda t: str(t[0]))


async def ffa_six(env, *, recorded):
    lob = await env.lobby(4, gated=False, t=900.0, games_played=1)
    if recorded:
        await env.conn.execute(
            "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, game_number,"
            " winner_id, ended_at) VALUES ($1, $2, $3, 4, 1, $4, clock_timestamp())",
            cf_asm.fixture_uuid("ge7-match", env.serial), lob.lid, "ffa_ge7_%d_r1" % env.serial,
            lob.pids[0])
    ps = await ffa_people(env, 6)
    ps = ps[1:] + ps[:1]
    bids = [await env.wager(lob, p[0], lob.pids[0 if i not in (3, 4) else 1])
            for i, p in enumerate(ps)]
    return lob, ps, bids


async def ffa_close(env, lob):
    async with env.sm() as db:
        await main._reconcile_ffa_lobby_bets(db, lob.lid, "ge7")
        await db.commit()


async def sc_ffa(env, *, recorded, refuse="bettor"):
    lob, ps, bids = await ffa_six(env, recorded=recorded)
    if refuse == "bettor":
        ge.not_payable(env, ps[5][0])
    elif refuse == "winner":
        ge.not_payable(env, lob.pids[0])
    else:
        ge.list_unreadable(env)
    await ffa_close(env, lob)
    return [await ge.outcome(env, "ffa_bets", b) for b in bids]


# -- 2v2 ---------------------------------------------------------------------------

async def team_reconcile(env, *, refuse="bettor"):
    g = await LF.team_series(env, queue=False)
    ps, bids = await six(env, lambda p, on: ge.team_bet(env, g.sid, p, 1 if on else 2))
    await env.conn.execute(
        "UPDATE team_series SET status = 'completed', winner_team = 1, t1_series_wins = 2,"
        " completed_at = NOW() WHERE id = $1", g.sid)
    if refuse == "bettor":
        ge.not_payable(env, ps[5].id)
    elif refuse == "winner":
        ge.not_payable(env, g.ps[0].id)
    else:
        ge.list_unreadable(env)
    async with env.sm() as db:
        await main._reconcile_team_series_bets(db, g.sid, "ge7")
        await db.commit()
    return [await ge.outcome(env, "team_bets", b) for b in bids]


async def team_report(env, *, refuse="bettor"):
    """The series ends through its own route: the report of the second game."""
    g = await LF.team_series(env)
    ps, bids = await six(env, lambda p, on: ge.team_bet(env, g.sid, p, 1 if on else 2))
    ans = await env.call(ge.send2v2(ge.report2v2(g, 5, 1, game=1)))
    assert ans.status == 200, ans
    if refuse == "bettor":
        ge.not_payable(env, ps[5].id)
    else:
        ge.only_the_bettors_unreadable(env)
    ans = await env.call(ge.send2v2(ge.report2v2(g, 5, 2, game=2)))
    assert ans.status == 200 and ans.body.series_status == "completed", ans
    return [await ge.outcome(env, "team_bets", b) for b in bids]


# -- the rule ------------------------------------------------------------------------

def test_pg_ffa_five_are_settled_and_the_sixth_gets_the_stake_back(monkeypatch):
    async def body(env):
        assert await sc_ffa(env, recorded=True) == SETTLED
        assert await sc_ffa(env, recorded=False) == [BACK] * 6, "a refund refuses nobody"
    q.run(monkeypatch, body, prefix="ge7f")


def test_pg_each_refused_bettor_gets_the_stake_back_not_the_first_alone(monkeypatch):
    """Two of the six may not be paid. MUTATION: the question ends at the first
    refusal; the second account is paid its win."""
    async def body(env):
        lob, ps, bids = await ffa_six(env, recorded=True)
        ge.not_payable(env, ps[5][0], ps[0][0])
        await ffa_close(env, lob)
        assert [await ge.outcome(env, "ffa_bets", b) for b in bids] == [BACK, WON, WON, LOST, LOST, BACK]
    q.run(monkeypatch, body, prefix="ge7g")


def test_pg_a_stake_that_cannot_go_back_leaves_the_whole_game_open(monkeypatch):
    """The sixth's own row (40 spent) does not cover the stake of 100. In a
    game's settlement and in a report's nothing of it stays: every wager is
    open, and the reported game stands. MUTATION: that one is passed over."""
    short = (None, None, 4960, -100)

    async def ffa(env):
        lob, ps, bids = await ffa_six(env, recorded=True)
        ge.not_payable(env, ps[5][0])
        await env.conn.execute("UPDATE players SET gold_spent = 40 WHERE id = $1", ps[5][0])
        await ffa_close(env, lob)
        assert [await ge.outcome(env, "ffa_bets", b) for b in bids] == [OPEN] * 5 + [short]
    q.run(monkeypatch, ffa, prefix="ge7u")

    async def team(env):
        g = await LF.team_series(env)
        ps, bids = await six(env, lambda p, on: ge.team_bet(env, g.sid, p, 1 if on else 2))
        assert (await env.call(ge.send2v2(ge.report2v2(g, 5, 1, game=1)))).status == 200
        ge.not_payable(env, ps[5].id)
        await env.conn.execute("UPDATE players SET gold_spent = 40 WHERE id = $1", ps[5].id)
        ans = await env.call(ge.send2v2(ge.report2v2(g, 5, 2, game=2)))
        assert ans.status == 200 and ans.body.series_status == "completed", ans
        assert await env.conn.fetchval(
            "SELECT count(*) FROM team_matches WHERE series_id = $1", g.sid) == 2, "the game stands"
        assert [await ge.outcome(env, "team_bets", b) for b in bids] == [OPEN] * 5 + [short]
    LF.lf_case(monkeypatch, team, "ge7v")


@pytest.mark.parametrize("settle", [team_reconcile, team_report], ids=["reconcile", "report"])
def test_pg_2v2_five_are_settled_and_the_sixth_gets_the_stake_back(monkeypatch, settle):
    async def body(env):
        assert await settle(env) == SETTLED
    LF.lf_case(monkeypatch, body, "ge7t")


def test_pg_a_refused_fighter_or_an_unreadable_list_stops_the_whole(monkeypatch):
    async def ffa(env):
        for refuse in ("winner", "503"):
            assert await sc_ffa(env, recorded=True, refuse=refuse) == [OPEN] * 6, refuse
        assert await sc_ffa(env, recorded=False, refuse="503") == [OPEN] * 6
    q.run(monkeypatch, ffa, prefix="ge7w")

    async def team(env):
        for refuse in ("winner", "503"):
            assert await team_reconcile(env, refuse=refuse) == [OPEN] * 6, refuse
    LF.lf_case(monkeypatch, team, "ge7x")


def test_pg_an_unreadable_list_leaves_the_reports_wagers_open(monkeypatch):
    async def body(env):
        assert await team_report(env, refuse="503") == [OPEN] * 6
    LF.lf_case(monkeypatch, body, "ge7y")


# -- mutants --------------------------------------------------------------------------

async def _as_before(db, bettor_ids, where):
    """The question of today's text: all of them at once."""
    await main._assert_no_service_subject(db, affected_player_ids=list(bettor_ids))
    return set()


async def _every_answer_leaves_out(db, bettor_ids, where):
    """The 503 taken for a refusal of that bettor."""
    out = set()
    for pid in dict.fromkeys(bettor_ids):
        try:
            await main._assert_no_service_subject(db, affected_player_ids=[pid])
        except HTTPException:
            out.add(pid)
    return out


async def _nobody_is_left_out(db, bettor_ids, where):
    return set()


def test_pg_the_mutants_are_red(monkeypatch):
    async def ffa(env):
        env.mp.setattr(main, "_refused_bettors", _as_before)
        assert await sc_ffa(env, recorded=True) == [OPEN] * 6, "RED: one refusal, nobody paid"
        assert await sc_ffa(env, recorded=False) == [OPEN] * 6, "RED: one refusal, no stake back"
        env.mp.setattr(main, "_refused_bettors", _nobody_is_left_out)
        got = await sc_ffa(env, recorded=True)
        assert got[5] == WON, "RED: the account that may not be paid is paid"
        env.mp.setattr(main, "_refused_bettors", _every_answer_leaves_out)
        assert await sc_ffa(env, recorded=False, refuse="503") == [BACK] * 6, (
            "RED: a pass that could not read the list moved gold")
    q.run(monkeypatch, ffa, prefix="ge7m")

    async def team(env):
        env.mp.setattr(main, "_refused_bettors", _as_before)
        assert await team_reconcile(env) == [OPEN] * 6, "RED: one refusal, nobody paid"
        assert await team_report(env) == [OPEN] * 6, "RED: one refusal, nobody paid"
        env.mp.setattr(main, "_refused_bettors", _nobody_is_left_out)
        assert (await team_reconcile(env))[5] == WON
        assert (await team_report(env))[5] == WON
        env.mp.setattr(main, "_refused_bettors", _every_answer_leaves_out)
        assert await team_report(env, refuse="503") == [BACK] * 6, (
            "RED: an unreadable list refunds every winner")
    LF.lf_case(monkeypatch, team, "ge7n")
