"""A stake that cannot go back keeps no other stake back, against PostgreSQL.

A closing lobby or series returns the wagers on games that were never
recorded, and _return_stake_exactly refuses a stake that the bettor's
gold_spent does not cover. No route of the product makes such a balance; a
correction by hand can. The refund's claim leaves that one wager open: the
others of the same lobby or series go back, the lobby or series closes, and
the open one goes back in a later pass once its balance covers it.

Every case is one real pass of a janitor loop. The mutant is the product's
refund whose claim does not ask for the cover: there one such wager keeps
every stake of its lobby or series. Needs CF_TEST_PG_DSN, as test_qclose1_pg
does. All ids are invented.
"""

import os
import sys
from typing import Any, NamedTuple

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import main  # noqa: E402
import test_ffa_poll_cleanup_pg as fpc  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

# (is the wager settled, its refunds in the ledger, the bettor's gold_spent)
TAKEN = (False, 0, 100)
SHORT = (False, 0, 60)
BACK = (True, 1, 0)


async def ffa_group(env):
    """A locked lobby whose players run the mod no more, two 100-gold wagers."""
    lob = await env.lobby(4, t=600.0, gated=False)
    bettors = []
    for _ in range(2):
        pid, _sid = await env.bettor()
        await env.wager(lob, pid, lob.pids[0])
        bettors.append(pid)
    return lob.lid, bettors


async def team_group(env):
    """A 2v2 series whose queue rows went stale, two 100-gold wagers."""
    gid, _ps = await q.team_group(env, age_s=600, room_s=500, polled_s=120)
    return gid, [await fpc.team_wager(env, gid) for _ in range(2)]


class Kind(NamedTuple):
    make: Any
    loop: str       # the janitor loop that closes the group
    refund: str     # the helper whose claim is measured
    table: str
    closed: str     # the status the closer writes
    bets: str
    key: str
    reason: str     # the refund's ledger reason
    said: str       # what the pass prints of one refunded and one left open


KINDS = {
    "ffa": Kind(ffa_group, "queue_cleanup_loop", "_refund_ffa_lobby_bets", "ffa_lobbies",
                "completed", "ffa_bets", "lobby_id", "ffa_bet_refund", "refunded 1 of 2 bet(s)"),
    "team": Kind(team_group, "team_queue_cleanup_loop", "_reconcile_team_series_bets", "team_series",
                 "cancelled", "team_bets", "team_series_id", "team_bet_refund", "0 settled, 1 refunded"),
}


async def set_spent(env, bettor, gold):
    await env.conn.execute("UPDATE players SET gold_spent = $2 WHERE id = $1", bettor, gold)


async def status(env, k, gid):
    return await env.conn.fetchval("SELECT status FROM %s WHERE id = $1" % k.table, gid)


async def stake(env, k, gid, bettor):
    settled = await env.conn.fetchval(
        "SELECT settled_at IS NOT NULL FROM %s WHERE %s = $1 AND player_id = $2" % (k.bets, k.key),
        gid, bettor)
    paid = await env.conn.fetchval(
        "SELECT count(*) FROM gold_transactions WHERE player_id = $1 AND reason = $2",
        bettor, k.reason)
    spent = await env.conn.fetchval("SELECT gold_spent FROM players WHERE id = $1", bettor)
    return settled, paid, spent


@pytest.mark.parametrize("short", [0, 1])
@pytest.mark.parametrize("kind", sorted(KINDS))
def test_the_other_stake_goes_back_and_the_short_one_once_it_is_covered(monkeypatch, kind, short):
    """`short` is the place of the uncovered wager in the order the refund
    reads them, so the case does not rest on which of the two comes first."""
    k = KINDS[kind]

    async def body(env):
        gid, bettors = await k.make(env)
        bettors.sort(key=str)
        poor, other = bettors[short], bettors[1 - short]
        await set_spent(env, poor, 60)
        await q.tick(env, getattr(main, k.loop))
        assert await status(env, k, gid) == k.closed
        assert await stake(env, k, gid, other) == BACK
        assert await stake(env, k, gid, poor) == SHORT
        assert any(k.said in ln and str(gid) in ln for ln in env.lines), env.lines
        # The balance is put right by hand; the sweep of the wagers left on
        # closed groups (ten minutes old and more) returns the stake, once.
        await set_spent(env, poor, 100)
        await env.conn.execute(
            "UPDATE %s SET created_at = clock_timestamp() - interval '11 minutes' WHERE %s = $1"
            % (k.bets, k.key), gid)
        for _ in range(2):
            await q.tick(env, main.queue_cleanup_loop)
            assert await stake(env, k, gid, poor) == BACK
            assert await stake(env, k, gid, other) == BACK
    q.run(monkeypatch, body)


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_mutant_a_claim_that_does_not_ask_for_the_cover_is_red(monkeypatch, kind):
    k = KINDS[kind]

    async def body(env):
        gid, (poor, other) = await k.make(env)
        await set_spent(env, poor, 60)
        env.mp.setattr(main, k.refund, q.mutant(getattr(main, k.refund), "amount <=", "0 <="))
        await q.tick(env, getattr(main, k.loop))
        got = [await stake(env, k, gid, b) for b in (poor, other)]
        print("RED claim-without-the-cover", kind, got)
        assert await status(env, k, gid) == k.closed
        assert got == [SHORT, TAKEN], got
    q.run(monkeypatch, body)
