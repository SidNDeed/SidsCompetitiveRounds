"""A ban of a player in a running 1v1 stands although one bettor's stake cannot
go back.

Three accounts have a bet on the series. The balance of one (gold_spent 5)
does not cover the stake of 10 that its bet records, so that refund is refused
(StakeRefundRefused). Through the admin route and through the ban of a
moderation case alike: the ban is written, the series is void, the two other
stakes are back once with their ledger rows, the third bet stays open and its
account is unchanged, and one line without an account asks for an operator.
The ban's record in the moderator log and its answer say that one stake stayed
open.

  * control: three balances that cover their stakes: all three are back, and
    the record and the answer have the keys they had before, no other;
  * control: a service hold on a bettor still ends the ban with nothing
    written;
  * mutant: one savepoint round all bets of the series instead of one for
    each: the two good stakes stay out too.

The frame (case schema, ids, signatures, seeding) is test_ban_sweep_live's.
Each case uses one session at a time, so no statement waits for another.

    LADDER_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<lane database>
"""
import json
import os
import re
import sys
import uuid
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402

import main  # noqa: E402
import test_ban_sweep_live as L  # noqa: E402
from test_ban_sweep_live import case, soft  # noqa: E402,F401  (the module's schema; HMAC keys)
import test_title_ladder_hooks_live as lh  # noqa: E402

ROUTES = ("admin_ban", "moderation_case")
OPEN = (False, None, None)


async def _rows(sm, sql, **params):
    async with sm() as db:
        return [tuple(r) for r in (await db.execute(text(sql), params)).all()]


async def _world(sm, bettors):
    """x against y in an active 1v1 series, one bet on y for each (stake,
    gold_spent) of `bettors`. The bettors' ids rise in the order given, which
    is the order the refund takes them in."""
    async with sm() as db:
        admin = await L._admin(db)
        await L._player(db, admin)
        xs = L._sid()
        x, y = await L._player(db, xs), await L._player(db, L._sid())
        series = uuid.uuid4()
        await lh._insert(db, "ranked_series", {"id": series, "player1_id": x, "player2_id": y,
                                               "status": "active"})
        pids = []
        for n, (stake, spent) in enumerate(bettors, start=1):
            pid = uuid.UUID(hex=str(n) + uuid.uuid4().hex[1:])
            await L._player(db, L._sid(), id=pid, gold_earned=1000, gold_spent=spent)
            await lh._insert(db, "bets", {"player_id": pid, "series_id": series, "bet_on_player_id": y,
                                          "amount": stake, "odds_multiplier": 1.5})
            pids.append(pid)
        cid = str((await db.execute(text(
            "INSERT INTO moderation_cases (kind, subject_player_id, evidence, bucket_key, status)"
            " VALUES ('mail_report', :p, CAST(:ev AS jsonb), :b, 'open') RETURNING id"),
            {"p": x, "ev": json.dumps({"hits": 1}), "b": "us-" + xs})).scalar())
        await db.commit()
    return SimpleNamespace(admin=admin, xs=xs, series=series, pids=pids, case=cid)


async def _ban(sm, w, route):
    """The ban through its route function: its whole answer. What it raises
    goes to the test."""
    async with sm() as db:
        if route == "admin_ban":
            return await main.admin_ban(main._AdminBanReq(
                admin_steam_id=w.admin, target_steam_id=w.xs, reason="us",
                hmac_signature=L._admin_sig(w.admin, "ban", w.xs)), _slot=None, db=db)
        return await main.admin_moderation_case_act(w.case, main._AdminModCaseActReq(
            admin_steam_id=w.admin, action="ban",
            hmac_signature=L._admin_sig(w.admin, "modcase_act", w.case)), _slot=None, db=db)


# What each route's answer says of a new ban, and the keys of its answer and
# of its record, as they were before this change.
SAYS = {"admin_ban": ("status", "banned"), "moderation_case": ("resolution", "ban")}
ANSWER_KEYS = {
    "admin_ban": ["status", "steam_id", "reason", "expires_at", "seconds_left"],
    "moderation_case": ["status", "case_id", "kind", "action", "resolution", "subject_steam_id", "subject_name"]}
RECORD_KEYS = {
    "admin_ban": ["expires_at", "permanent", "reason"],
    "moderation_case": ["actor_name", "case_id", "expires_at", "kind", "permanent", "reason", "role", "via"]}


async def _records(sm, w):
    """The moderator log's records of this account: (action, the number of
    open stakes, the sorted keys of its details)."""
    return [(a, n, keys.split(",")) for a, n, keys in await _rows(
        sm, "SELECT action, CAST(details AS jsonb)->>'stakes_left_open',"
            "       (SELECT string_agg(k, ',' ORDER BY k COLLATE \"C\")"
            "          FROM jsonb_object_keys(CAST(details AS jsonb)) AS t(k))"
            "  FROM admin_actions WHERE target_steam_id = :s ORDER BY action", s=w.xs)]


async def _seen(sm, w):
    """Everything the ban and the refund may have written."""
    out = SimpleNamespace()
    out.bans = await _rows(sm, "SELECT unbanned_at IS NULL, banned_by_steam_id = :a FROM player_bans"
                               " WHERE steam_id = :s", s=w.xs, a=w.admin)
    out.series = await _rows(sm, "SELECT status, invalidation_reason FROM ranked_series WHERE id = :i", i=w.series)
    out.bets, out.gold, out.ledger = [], [], []
    for pid in w.pids:
        out.bets += await _rows(sm, "SELECT settled_at IS NOT NULL, settlement_kind, payout FROM bets"
                                    " WHERE player_id = :p", p=pid)
        out.gold += await _rows(sm, "SELECT gold_earned, gold_spent FROM players WHERE id = :p", p=pid)
        out.ledger.append(await _rows(sm, "SELECT amount, reason, reference_id FROM gold_transactions"
                                          " WHERE player_id = :p", p=pid))
    return out


UNCOVERED = ((20, 120), (10, 5), (30, 130))   # (stake, gold_spent); the middle one is refused


@pytest.mark.parametrize("route", ROUTES)
def test_the_ban_stands_and_only_the_stake_that_cannot_go_back_stays_open(case, soft, capsys, route):  # noqa: F811
    async def body(sm):
        w = await _world(sm, UNCOVERED)
        answer = await _ban(sm, w, route)      # red before this change: StakeRefundRefused comes out here
        first, record = await _seen(sm, w), await _records(sm, w)
        bet = (await _rows(sm, "SELECT id FROM bets WHERE player_id = :p", p=w.pids[1]))[0][0]
        printed = capsys.readouterr().out
        # the same ban once more: nothing is paid a second time, and nothing is left open by it
        again = await _ban(sm, w, "admin_ban")
        return w, answer, first, record, bet, printed, again, await _seen(sm, w), await _records(sm, w)
    w, answer, first, record, bet, printed, again, second, records = L._with_sm(case, body)
    back = "refund_abandoned"
    key, value = SAYS[route]
    assert answer[key] == value, answer
    assert answer["stakes_left_open"] == 1, answer
    assert list(answer)[1:] == ANSWER_KEYS[route], answer
    assert record == [("ban", "1", sorted(RECORD_KEYS[route] + ["stakes_left_open"]))], record
    assert first.bans == [(True, True)], first.bans
    assert first.series == [("abandoned", "member_banned")], first.series
    assert first.bets == [(True, "refunded", 20), OPEN, (True, "refunded", 30)], first.bets
    assert first.gold == [(1000, 100), (1000, 5), (1000, 100)], first.gold
    assert first.ledger == [[(20, back, str(w.series))], [], [(30, back, str(w.series))]], first.ledger
    lines = [ln for ln in printed.splitlines() if "needs an operator" in ln]
    assert lines == [f"[SERIES] void series {w.series}: bet {bet} over 10 gold could not go back "
                     f"and stays open; needs an operator"], lines
    assert not any(str(p) in printed for p in w.pids), printed
    assert re.search(r"\d{17}", lines[0]) is None, lines
    assert list(again) == ["status", "reason", "expires_at", "seconds_left"], again
    assert again["status"] == "already_banned", again
    assert vars(second) == vars(first), (vars(first), vars(second))
    assert [r[:2] for r in records] == [("ban", "1"), ("ban_repeat", None)], records


@pytest.mark.parametrize("route", ROUTES)
def test_control_three_covered_stakes_all_go_back_once(case, soft, capsys, route):  # noqa: F811
    async def body(sm):
        w = await _world(sm, ((20, 120), (10, 10), (30, 130)))
        return w, await _ban(sm, w, route), await _seen(sm, w), await _records(sm, w)
    w, answer, seen, record = L._with_sm(case, body)
    key, value = SAYS[route]
    assert answer[key] == value, answer
    assert list(answer) == ANSWER_KEYS[route], answer
    assert record == [("ban", None, RECORD_KEYS[route])], record
    assert seen.bans == [(True, True)] and seen.series == [("abandoned", "member_banned")], vars(seen)
    assert seen.bets == [(True, "refunded", 20), (True, "refunded", 10), (True, "refunded", 30)], seen.bets
    assert seen.gold == [(1000, 100), (1000, 0), (1000, 100)], seen.gold
    assert [len(rows) for rows in seen.ledger] == [1, 1, 1], seen.ledger
    assert "needs an operator" not in capsys.readouterr().out


def test_control_a_service_hold_on_a_bettor_still_ends_the_ban_with_nothing_written(
        case, soft, monkeypatch):  # noqa: F811
    async def body(sm):
        w = await _world(sm, ((20, 120), (30, 130)))
        real = main._assert_no_service_subject

        async def hold(db, affected_player_ids=(), affected_steam_ids=()):
            if str(w.pids[1]) in {str(p) for p in affected_player_ids}:
                raise HTTPException(status_code=403, detail="service_account_forbidden")
            await real(db, affected_player_ids=affected_player_ids, affected_steam_ids=affected_steam_ids)
        monkeypatch.setattr(main, "_assert_no_service_subject", hold)
        with pytest.raises(HTTPException) as refused:
            await _ban(sm, w, "admin_ban")
        return refused.value, await _seen(sm, w), await _records(sm, w)
    refused, seen, record = L._with_sm(case, body)
    assert (refused.status_code, refused.detail) == (403, "service_account_forbidden")
    assert seen.bans == [] and seen.series == [("active", None)] and record == [], (vars(seen), record)
    assert seen.bets == [OPEN, OPEN] and seen.ledger == [[], []], vars(seen)
    assert seen.gold == [(1000, 120), (1000, 130)], seen.gold


def test_mutant_one_savepoint_round_all_bets_leaves_the_good_stakes_out_too(
        case, soft, monkeypatch):  # noqa: F811
    async def whole(db, sid, reason="refund_abandoned", **options):
        try:
            async with db.begin_nested():
                return await main._refund_series_bets(db, sid, reason), 0
        except main.StakeRefundRefused:
            return 0, 3
    # raising=True: without the helper there is nothing to replace, and this test says so
    monkeypatch.setattr(main, "_refund_series_bets_each", whole)

    async def body(sm):
        w = await _world(sm, UNCOVERED)
        return await _ban(sm, w, "admin_ban"), await _seen(sm, w)
    answer, seen = L._with_sm(case, body)
    assert (answer["status"], answer["stakes_left_open"]) == ("banned", 3), answer
    assert seen.bans == [(True, True)], vars(seen)
    assert seen.bets == [OPEN, OPEN, OPEN] and seen.ledger == [[], [], []], vars(seen)
