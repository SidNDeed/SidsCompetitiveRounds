"""A stake that waits for its bettor's balance takes no other group's place in
the stranded-bet sweep, against PostgreSQL.

queue_cleanup_loop reads at most ten groups of each of three kinds a minute:
closed FFA lobbies, ended 2v2 series and stalled 2v2 series with unsettled
wagers. A group whose one stake its bettor's gold_spent does not cover stays
among them until the balance is right. Eleven of those and one group behind
them: the one that a pass can move goes first, and the others share the places
that are left, so each of them is looked at and said. What a pass can move is
a stake that is covered, or a wager whose game's result is recorded: that one
is settled whatever its bettor's balance.

"Behind" is in the order of the ids: the group that can move has the highest
of the twelve. A read that asks for no order may hand its groups out in that
one; a mutant is the product's loop with that order written into one of the
three reads. Needs CF_TEST_PG_DSN, as test_qclose1_pg does. All ids are
invented.
"""

import os
import sys
from typing import NamedTuple

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import cf_asm  # noqa: E402
import main  # noqa: E402
import test_ffa_poll_cleanup_pg as fpc  # noqa: E402
import test_open_stake_seen_pg as seen  # noqa: E402
import test_qclose1_pg as q  # noqa: E402
import test_refund_uncovered_stake_pg as rus  # noqa: E402

PLACES = 10                 # the LIMIT of each of the three reads
WAITS = (False, 0, 0)       # rus.stake of a bettor whose gold_spent is 0


class Read(NamedTuple):
    bets: str
    key: str
    reason: str     # the refund's ledger reason
    at: str         # the read's own order, a text that stands once in the loop


READS = {
    "ffa": Read("ffa_bets", "lobby_id", "ffa_bet_refund",
                "GROUP BY b.lobby_id ORDER BY MIN(CASE WHEN b.amount"),
    "team": Read("team_bets", "team_series_id", "team_bet_refund",
                 "GROUP BY b.team_series_id ORDER BY MIN(CASE WHEN CASE"),
    "stalled": Read("team_bets", "team_series_id", "team_bet_refund",
                    "GROUP BY b.team_series_id ORDER BY MIN(CASE WHEN b.amount"),
}


async def group(env, kind):
    """One group as its read wants it, with one covered 100-gold wager of
    eleven minutes: (group id, bettor)."""
    r = READS[kind]
    if kind == "ffa":
        lob = await env.lobby(4, t=600.0, gated=False)
        bettor, _sid = await env.bettor()
        await env.wager(lob, bettor, lob.pids[0])
        gid = lob.lid
        await env.conn.execute(
            "UPDATE ffa_lobbies SET status = 'completed', completed_at = NOW() WHERE id = $1", gid)
    else:
        gid, _ps = await q.team_group(env, age_s=7200)
        bettor = await fpc.team_wager(env, gid)
        if kind == "team":
            await env.conn.execute("UPDATE team_series SET status = 'cancelled' WHERE id = $1", gid)
    await env.conn.execute(
        "UPDATE %s SET created_at = clock_timestamp() - interval '11 minutes' WHERE %s = $1"
        % (r.bets, r.key), gid)
    return gid, bettor


async def eleven_and_one(env, kind):
    """(the group with the highest id, the eleven before it, whose bettors'
    gold_spent is 0)."""
    made = sorted([await group(env, kind) for _ in range(PLACES + 2)], key=lambda g: str(g[0]))
    for _gid, bettor in made[:-1]:
        await rus.set_spent(env, bettor, 0)
    return made[-1], made[:-1]


async def record(env, kind, gid):
    """The result the wager was placed on: its game is recorded and won."""
    if kind == "ffa":
        await env.conn.execute(
            "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, winner_id, game_number,"
            "  ended_at) SELECT $1::uuid, b.lobby_id, 'ffa_turns_r1', 4, b.bet_on_player_id, b.game_number,"
            "  clock_timestamp() FROM ffa_bets b WHERE b.lobby_id = $2",
            cf_asm.fixture_uuid("turns-match", gid), gid)
    else:
        await env.conn.execute(
            "UPDATE team_series SET status = 'completed', winner_team = 1, completed_at = NOW()"
            " WHERE id = $1", gid)


async def settled_as(env, kind, gid):
    r = READS[kind]
    return await env.conn.fetchval(
        "SELECT settlement_kind FROM %s WHERE %s = $1" % (r.bets, r.key), gid)


def by_id(kind, *, after_the_cover):
    """The loop with one read's groups in the order of their ids: at once, or
    behind the question whether a stake is covered, asked alone."""
    r = READS[kind]
    first = "MIN(CASE WHEN b.amount <= p.gold_spent THEN 0 ELSE 1 END), " if after_the_cover else ""
    return q.mutant(main.queue_cleanup_loop, r.at,
                    r.at.replace("ORDER BY ", "ORDER BY %sb.%s, " % (first, r.key)))


@pytest.mark.parametrize("kind", sorted(READS))
def test_the_stake_that_can_go_back_does_not_wait_behind_eleven_that_cannot(monkeypatch, kind):
    async def body(env):
        (gid, bettor), waiting = await eleven_and_one(env, kind)
        await q.tick(env, main.queue_cleanup_loop)
        assert await rus.stake(env, READS[kind], gid, bettor) == rus.BACK
        assert len(await seen.posts(env)) == PLACES - 1, "the other places of the pass are used"
        for _ in range(40):         # ten of the eleven a pass, by lot
            if len(await seen.posts(env)) == len(waiting):
                break
            await q.tick(env, main.queue_cleanup_loop)
        assert len(await seen.posts(env)) == len(waiting), "one of the eleven is never looked at"
        for w, who in waiting:
            assert await rus.stake(env, READS[kind], w, who) == WAITS
        assert await rus.stake(env, READS[kind], gid, bettor) == rus.BACK
    q.run(monkeypatch, body)


@pytest.mark.parametrize("kind", ["ffa", "team"])
def test_a_recorded_game_is_settled_first_whatever_the_balance(monkeypatch, kind):
    async def body(env):
        (gid, bettor), _waiting = await eleven_and_one(env, kind)
        await rus.set_spent(env, bettor, 0)
        await record(env, kind, gid)
        await q.tick(env, main.queue_cleanup_loop)
        assert await settled_as(env, kind, gid) == "won"
    q.run(monkeypatch, body)


@pytest.mark.parametrize("kind", sorted(READS))
def test_mutant_groups_in_the_order_of_their_ids_is_red(monkeypatch, kind):
    async def body(env):
        (gid, bettor), _waiting = await eleven_and_one(env, kind)
        loop = by_id(kind, after_the_cover=False)
        for _ in range(3):
            await q.tick(env, loop)
        got = await rus.stake(env, READS[kind], gid, bettor)
        print("RED stake-turns by-id", kind, got)
        assert got == rus.TAKEN, got
    q.run(monkeypatch, body)


@pytest.mark.parametrize("kind", sorted(READS))
def test_mutant_the_waiting_ones_in_a_fixed_order_is_red(monkeypatch, kind):
    async def body(env):
        (gid, bettor), waiting = await eleven_and_one(env, kind)
        loop = by_id(kind, after_the_cover=True)
        for _ in range(4):
            await q.tick(env, loop)
        assert await rus.stake(env, READS[kind], gid, bettor) == rus.BACK
        got = len(await seen.posts(env))
        print("RED stake-turns fixed-order", kind, got)
        assert got == PLACES and len(waiting) == PLACES + 1, got
    q.run(monkeypatch, body)


@pytest.mark.parametrize("kind", ["ffa", "team"])
def test_mutant_a_read_that_asks_for_the_cover_alone_is_red(monkeypatch, kind):
    async def body(env):
        (gid, bettor), _waiting = await eleven_and_one(env, kind)
        await rus.set_spent(env, bettor, 0)
        await record(env, kind, gid)
        loop = by_id(kind, after_the_cover=True)
        for _ in range(3):
            await q.tick(env, loop)
        got = await settled_as(env, kind, gid)
        print("RED stake-turns cover-alone", kind, got)
        assert got is None, got
    q.run(monkeypatch, body)
