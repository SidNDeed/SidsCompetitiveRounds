"""LOBBY-BET-AGAIN: a bettor who cancelled a lobby-phase wager may bet on that
lobby again.

A refunded lobby_bets row is taken over by the new wager, in the one
transaction that debits the stake and writes its ledger row; every other
status keeps its row and the answer "Already bet on this lobby". Run on the
real routes (place_lobby_bet, cancel_lobby_bet) over inv_pg's case schema.

Each scene is a function that asserts with a tag as the first element.
test_each_mutant_is_seen runs a scene with one statement rewritten on its way
to the database and expects exactly that tag, so a scene that would pass
without the rule is named here.
"""

import asyncio
import hashlib
import hmac
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from inv_pg import Req, case  # noqa: E402

import main  # noqa: E402
from test_mail_case_scrub_pg import _arm, _finish, _name, _parked, _parks, _settle  # noqa: E402

START_GOLD = 500


def _sig(canonical):
    return hmac.new(main.MATCH_HMAC_SECRET.encode(), canonical.encode(), hashlib.sha256).hexdigest()


class Table:
    """One open lobby with its members, and one bettor outside it."""

    def __init__(self, env, mode, lid, members, bettor):
        self.env, self.mode, self.lid, self.members, self.bettor = env, mode, lid, members, bettor

    def target(self, k):
        """The k-th possible target, in the form the row stores."""
        n = 2 if self.mode == "team" else 1
        return ":".join(sorted(p.sid for p in self.members[k * n:k * n + n]))

    def bet(self, amount, k=0):
        t, b = self.target(k), self.bettor
        sig = _sig("lobby-bet:%s:%s:%s:%s:%d" % (b.sid, self.mode, self.lid, t, amount))
        return self.env.call(lambda db: main.place_lobby_bet(
            steam_id=b.sid, mode=self.mode, lobby_id=str(self.lid), target_steams=t,
            amount=amount, sig=sig, db=db, request=Req(b.sid)))

    def cancel(self):
        b = self.bettor
        sig = _sig("lobby-bet-cancel:%s:%s:%s" % (b.sid, self.mode, self.lid))
        return self.env.call(lambda db: main.cancel_lobby_bet(
            steam_id=b.sid, mode=self.mode, lobby_id=str(self.lid), sig=sig, db=db,
            request=Req(b.sid)))

    async def rows(self):
        return [dict(r) for r in await self.env.conn.fetch(
            "SELECT id, amount, target_steams, status, resolved_at, resolve_reason, created_at"
            "  FROM lobby_bets WHERE mode = $1 AND lobby_id = $2 AND player_id = $3",
            self.mode, self.lid, self.bettor.id)]

    async def spent(self):
        return await self.env.conn.fetchval(
            "SELECT COALESCE(gold_spent, 0) FROM players WHERE id = $1", self.bettor.id)

    async def ledger(self):
        return sorted((r["reason"], r["amount"]) for r in await self.env.conn.fetch(
            "SELECT reason, amount FROM gold_transactions WHERE player_id = $1 AND reference_id = $2",
            self.bettor.id, str(self.lid)))

    async def force(self, status):
        await self.env.conn.execute(
            "UPDATE lobby_bets SET status = $4, resolve_reason = 'set by the test', resolved_at ="
            " CASE WHEN CAST($4 AS varchar) = 'open' THEN NULL ELSE NOW() END"
            " WHERE mode = $1 AND lobby_id = $2 AND player_id = $3",
            self.mode, self.lid, self.bettor.id, status)


async def table(env, mode):
    _arm(env)
    lid, members = await env.lobby(mode, 4)
    if mode == "ffa":
        await env.conn.execute("UPDATE ffa_lobbies SET is_ranked = TRUE WHERE id = $1", lid)
    (bettor,) = await env.players(1)
    await env.conn.execute(
        "UPDATE players SET gold_earned = $2, gold_spent = 0 WHERE id = $1", bettor.id, START_GOLD)
    await env.fresh(mode, lid)
    return Table(env, mode, lid, members, bettor)


# -- scenes ---------------------------------------------------------------------

async def scene_again(env, mode):
    """Bet 100 on the first target, cancel, bet 60 on the second."""
    t = await table(env, mode)
    a = await t.bet(100, 0)
    assert a.status == 200, ("LB first bet", a)
    c = await t.cancel()
    assert c.status == 200 and c["refunded"] == 100, ("LB cancel", c)
    await env.conn.execute(
        "UPDATE lobby_bets SET created_at = NOW() - INTERVAL '7 hours' WHERE lobby_id = $1", t.lid)
    b = await t.bet(60, 1)
    assert b.status == 200, ("LB second bet", b)
    rows = await t.rows()
    assert len(rows) == 1, ("LB one row", len(rows))
    r = rows[0]
    assert (r["amount"], r["target_steams"], r["status"], r["resolved_at"], r["resolve_reason"]) == (
        60, t.target(1), "open", None, None), ("LB row", r)
    assert await env.conn.fetchval(
        "SELECT created_at > NOW() - INTERVAL '5 minutes' FROM lobby_bets WHERE id = $1", r["id"]), (
        "LB age", r["created_at"])
    assert await t.spent() == 60, ("LB gold", await t.spent())
    assert await t.ledger() == [("lobby_bet_refund", 100), ("lobby_bet_stake", -100),
                                ("lobby_bet_stake", -60)], ("LB ledger", await t.ledger())
    return t


async def scene_other_status(env, mode):
    """Any status but refunded keeps its row; nothing is debited."""
    t = await table(env, mode)
    a = await t.bet(100, 0)
    assert a.status == 200, ("LB first bet", a)
    for status in ("open", "refund_pending", "bound", "cancelled"):
        await t.force(status)
        before = await t.rows()
        b = await t.bet(60, 1)
        assert (b.status, b.body) == (409, "Already bet on this lobby"), ("LB other status", status, b)
        assert await t.rows() == before, ("LB other status", status)
        assert await t.spent() == 100, ("LB other status gold", status)
        assert await t.ledger() == [("lobby_bet_stake", -100)], ("LB other status ledger", status)


async def scene_flush(env):
    """The refund flush pays this bettor's old wager on this lobby (a wager past
    its time limit) while the bettor bets again: it holds the wager row and
    still needs the players row. The bet waits for the wager row before it
    touches the players row, so both finish."""
    t = await table(env, "ffa")
    a = await t.bet(100, 0)
    assert a.status == 200, ("LB first bet", a)
    await t.force("refund_pending")
    spot = _parks(env)("UPDATE lobby_bets SET status = 'refunded'", "after")
    flush = asyncio.create_task(env.call(
        lambda db: main._flush_lobby_bet_refunds(db, "ffa", t.lid, limit=1)))
    await _parked(spot, flush)
    bet = asyncio.create_task(t.bet(60, 1))
    state, w = await _settle(env, bet, by=spot.pid)
    assert state == "waits", ("LB flush the bet waits", state, w)
    f, b = await _finish([flush, bet], [spot])
    assert not isinstance(f, BaseException) and f.body == 1, ("LB flush paid", _name(f))
    assert not isinstance(b, BaseException) and b.status == 200, ("LB flush bet", _name(b))
    assert await t.spent() == 60, ("LB flush gold", await t.spent())
    assert await t.ledger() == [("lobby_bet_refund", 100), ("lobby_bet_stake", -100),
                                ("lobby_bet_stake", -60)], ("LB flush ledger", await t.ledger())


# -- the tests --------------------------------------------------------------------

@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_a_cancelled_wager_may_be_placed_again(monkeypatch, mode):
    async def body(env):
        await scene_again(env, mode)
    case(monkeypatch, body, prefix="lba")


@pytest.mark.parametrize("mode", ["ffa", "team"])
def test_a_wager_in_any_other_status_is_not_taken_over(monkeypatch, mode):
    async def body(env):
        await scene_other_status(env, mode)
    case(monkeypatch, body, prefix="lba")


def test_a_second_cancel_returns_nothing(monkeypatch):
    async def body(env):
        t = await table(env, "ffa")
        assert (await t.bet(100)).status == 200
        assert (await t.cancel()).status == 200
        assert (await t.cancel()).status == 404, "LB cancel twice"
        assert await t.spent() == 0
        assert await t.ledger() == [("lobby_bet_refund", 100), ("lobby_bet_stake", -100)]
    case(monkeypatch, body, prefix="lba")


def test_a_bound_wager_cannot_be_cancelled(monkeypatch):
    async def body(env):
        t = await table(env, "ffa")
        assert (await t.bet(100)).status == 200
        await env.conn.execute("UPDATE ffa_lobbies SET status = 'active' WHERE id = $1", t.lid)
        await t.force("bound")
        assert (await t.cancel()).status == 404
        assert await t.spent() == 100
    case(monkeypatch, body, prefix="lba")


def test_the_second_stake_comes_back_when_the_lobby_ends(monkeypatch):
    """The taken-over row is an ordinary open wager: a disband refunds the
    second stake, once."""
    async def body(env):
        t = await scene_again(env, "ffa")

        async def end(db):
            n = await main._refund_lobby_bets(db, "ffa", t.lid, "lobby_disbanded")
            await db.commit()
            return n
        assert (await env.call(end)).body == 1 and (await env.call(end)).body == 0
        assert await t.spent() == 0
        ledger = await t.ledger()
        assert len(ledger) == 4 and sum(x for _, x in ledger) == 0, ledger
    case(monkeypatch, body, prefix="lba")


def test_two_new_bets_at_once_after_a_cancel(monkeypatch):
    async def body(env):
        t = await table(env, "ffa")
        assert (await t.bet(100)).status == 200
        assert (await t.cancel()).status == 200
        spot = _parks(env)("INSERT INTO lobby_bets", "after")
        one = asyncio.create_task(t.bet(60, 1))
        await _parked(spot, one)
        two = asyncio.create_task(t.bet(70, 2))
        state, w = await _settle(env, two, by=spot.pid)
        assert state == "waits", (state, w)
        a, b = await _finish([one, two], [spot])
        assert (a.status, b.status) == (200, 409), (_name(a), _name(b))
        assert await t.spent() == 60
        assert [(r["amount"], r["status"]) for r in await t.rows()] == [(60, "open")]
        assert await t.ledger() == [("lobby_bet_refund", 100), ("lobby_bet_stake", -100),
                                    ("lobby_bet_stake", -60)]
    case(monkeypatch, body, prefix="lba")


def test_a_start_that_comes_first_refuses_the_new_bet(monkeypatch):
    """The lobby row is held by a start that then commits: the bet waited for
    it, is refused, and the refunded row stays as it is."""
    async def body(env):
        t = await table(env, "ffa")
        assert (await t.bet(100)).status == 200
        assert (await t.cancel()).status == 200
        before = await t.rows()
        side = await env.side()
        pid = await side.fetchval("SELECT pg_backend_pid()")
        tr = side.transaction()
        await tr.start()
        await side.execute("UPDATE ffa_lobbies SET status = 'active' WHERE id = $1", t.lid)
        bet = asyncio.create_task(t.bet(60, 1))
        state, w = await _settle(env, bet, by=pid)
        assert state == "waits", (state, w)
        await tr.commit()
        (b,) = await _finish([bet], [])
        assert b.status == 409 and "no longer open" in b.body, _name(b)
        assert await t.rows() == before and await t.spent() == 0
    case(monkeypatch, body, prefix="lba")


def test_a_bet_during_the_refund_flush_waits_for_it(monkeypatch):
    async def body(env):
        await scene_flush(env)
    case(monkeypatch, body, prefix="lba")


TAKE = "INSERT INTO lobby_bets"
MUTANTS = {
    "LB.NOTHING": (scene_again, re.compile(r"DO UPDATE.*?= 'refunded'", re.S), "DO NOTHING", TAKE,
                   "LB second bet"),
    "LB.ANY": (scene_other_status, "WHERE lobby_bets.status = 'refunded'", "WHERE TRUE", TAKE,
               "LB other status"),
    "LB.PENDING": (scene_other_status, "WHERE lobby_bets.status = 'refunded'",
                   "WHERE lobby_bets.status IN ('refunded', 'refund_pending')", TAKE, "LB other status"),
    "LB.AMOUNT": (scene_again, "SET amount = EXCLUDED.amount", "SET amount = lobby_bets.amount", TAKE,
                  "LB row"),
    "LB.TARGET": (scene_again, "target_steams = EXCLUDED.target_steams",
                  "target_steams = lobby_bets.target_steams", TAKE, "LB row"),
    "LB.REASON": (scene_again, "resolve_reason = NULL", "resolve_reason = lobby_bets.resolve_reason",
                  TAKE, "LB row"),
    "LB.AGE": (scene_again, "created_at = NOW()", "created_at = lobby_bets.created_at", TAKE, "LB age"),
    "LB.LOCK": (scene_flush, " FOR NO KEY UPDATE", "", "SELECT 1 FROM lobby_bets WHERE mode",
                "LB flush"),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_is_seen(monkeypatch, name):
    scene, old, new, where, tag = MUTANTS[name]

    async def body(env):
        with env.rewriting(old, new, where=where) as hits:
            with pytest.raises(AssertionError) as got:
                await (scene(env) if scene is scene_flush else scene(env, "ffa"))
        assert hits, ("the mutant met no statement", name)
        # pytest turns the tuple after an assert into its text; the tag stands first in it.
        assert ("('" + tag) in str(got.value)[:200], (name, str(got.value)[:400])
    case(monkeypatch, body, prefix="lbam")
