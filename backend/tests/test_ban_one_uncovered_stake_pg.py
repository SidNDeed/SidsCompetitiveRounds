"""A ban of a player in a running 1v1 stands although one bettor's stake cannot
go back.

Three accounts have a bet on the series. The balance of one (gold_spent 5)
does not cover the stake of 10 that its bet records, so that refund is refused
(StakeRefundRefused). Through the admin route and through the ban of a
moderation case alike: the ban is written, the series is void, the two other
stakes are back once with their ledger rows, the third bet stays open and its
account is unchanged, and one line without an account says that the sweep of
void series tries it again. That sweep gives it back once, in the first pass
after the balance covers it; nobody pays by hand.
The ban's record in the moderator log and its answer say that one stake stayed
open.

  * control: three balances that cover their stakes: all three are back, and
    the record and the answer have the keys they had before, no other;
  * control: a service hold on a bettor still ends the ban with nothing
    written;
  * mutant: one savepoint round all bets of the series instead of one for
    each: the two good stakes stay out too.

The series that a bracket match names stays, with its score and its open
stakes: the match's deadline ends it. A tournament's series that no match names
is void too, and every stake on it goes back. A stake on either that its
bettor's balance does not cover refuses the ban whole (409), nothing is written,
and what that bettor has open on the other series counts. A forfeit
without a ban gives all stakes back or none as well. Both forms of the refund
hold all bets, taken in one order, before a balance is written, and ask the
service hold with the bettors' Steam ids of today.

The frame (case schema, ids, signatures, seeding) is test_ban_sweep_live's.
Each case uses one session at a time, so no statement waits for another; only
the case of the order has three.

    LADDER_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<lane database>
"""
import asyncio
import json
import os
import re
import sys
import time
import uuid
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

import main  # noqa: E402
import tournaments  # noqa: E402
from models import TournamentMatch  # noqa: E402
import test_ban_sweep_live as L  # noqa: E402
from test_ban_sweep_live import case, soft  # noqa: E402,F401  (the module's schema; HMAC keys)
import test_title_ladder_hooks_live as lh  # noqa: E402

ROUTES = ("admin_ban", "moderation_case")
OPEN = (False, None, None)


async def _rows(sm, sql, **params):
    async with sm() as db:
        return [tuple(r) for r in (await db.execute(text(sql), params)).all()]


async def _world(sm, bettors, last_first=False):
    """x against y in an active 1v1 series, one bet on y for each (stake,
    gold_spent) of `bettors`. The bettors' ids rise in the order given, which
    is the order the refund takes them in. With `last_first` the bets are
    placed the other way round, the highest bettor's first."""
    async with sm() as db:
        admin = await L._admin(db)
        await L._player(db, admin)
        xs, ys = L._sid(), L._sid()
        x, y = await L._player(db, xs), await L._player(db, ys)
        series = uuid.uuid4()
        await lh._insert(db, "ranked_series", {"id": series, "player1_id": x, "player2_id": y,
                                               "status": "active"})
        pids = [uuid.UUID(hex=str(n) + uuid.uuid4().hex[1:]) for n in range(1, len(bettors) + 1)]
        placed = list(zip(pids, bettors))
        for pid, (stake, spent) in reversed(placed) if last_first else placed:
            await L._player(db, L._sid(), id=pid, gold_earned=1000, gold_spent=spent)
            await lh._insert(db, "bets", {"player_id": pid, "series_id": series, "bet_on_player_id": y,
                                          "amount": stake, "odds_multiplier": 1.5})
        cid = str((await db.execute(text(
            "INSERT INTO moderation_cases (kind, subject_player_id, evidence, bucket_key, status)"
            " VALUES ('mail_report', :p, CAST(:ev AS jsonb), :b, 'open') RETURNING id"),
            {"p": x, "ev": json.dumps({"hits": 1}), "b": "us-" + xs})).scalar())
        await db.commit()
    return SimpleNamespace(admin=admin, xs=xs, ys=ys, x=x, y=y, series=series, pids=pids, case=cid)


class _After:
    """A session that runs `then` once behind the first statement with `words`
    in it, before the caller sees the answer."""

    def __init__(self, db, words, then):
        self._db, self._words, self._then = db, words, then

    def __getattr__(self, name):
        return getattr(self._db, name)

    async def execute(self, statement, *args, **kw):
        got = await self._db.execute(statement, *args, **kw)
        if self._then is not None and self._words in str(statement):
            then, self._then = self._then, None
            await then()
        return got


async def _ban(sm, w, route, wrap=lambda db: db):
    """The ban through its route function: its whole answer. What it raises
    goes to the test. `wrap` may put something round its session."""
    async with sm() as db:
        db = wrap(db)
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
    lines = [ln for ln in printed.splitlines() if "could not go back" in ln]
    assert lines == [f"[SERIES] void series {w.series}: bet {bet} over 10 gold could not go back "
                     f"and stays open; the sweep of void series tries it again"], lines
    assert not any(str(p) in printed for p in w.pids), printed
    assert re.search(r"\d{17}", lines[0]) is None, lines
    assert list(again) == ["status", "reason", "expires_at", "seconds_left"], again
    assert again["status"] == "already_banned", again
    assert vars(second) == vars(first), (vars(first), vars(second))
    assert [r[:2] for r in records] == [("ban", "1"), ("ban_repeat", None)], records


@pytest.mark.parametrize("route", ROUTES)
def test_the_sweep_gives_back_what_the_ban_left_open(case, soft, route):  # noqa: F811
    """A ban leaves one stake open. The first pass of the sweep finds the balance as it was, and nothing moves.
    Then the account has 17 booked as spent, which covers the stake of 10: the next pass gives it back once, with
    its ledger row, and the bet is settled. The pass behind that one finds nothing. (Other cases of this file leave
    void series in the same tables, so what is read is this series and its three bettors.)"""
    async def body(sm):
        w = await _world(sm, UNCOVERED)
        assert (await _ban(sm, w, route))["stakes_left_open"] == 1, "setup: one stake stays open"
        seen = [await _seen(sm, w)]
        for booked in (None, 17, None):
            async with sm() as db:
                if booked is not None:
                    await db.execute(text("UPDATE players SET gold_spent = :g WHERE id = :p"),
                                     {"g": booked, "p": w.pids[1]})
                    await db.commit()
                await main._prune_stale_series(db)
            seen.append(await _seen(sm, w))
        return w, seen
    w, (left, refused, paid, after) = L._with_sm(case, body)
    back = "refund_abandoned"
    assert left.bets[1] == OPEN and left.gold[1] == (1000, 5), vars(left)
    assert vars(refused) == vars(left), "a stake that the balance does not cover moves nothing"
    assert paid.bets == [(True, "refunded", 20), (True, "refunded", 10), (True, "refunded", 30)], paid.bets
    assert paid.gold == [(1000, 100), (1000, 7), (1000, 100)], paid.gold
    assert paid.ledger == [[(n, back, str(w.series))] for n in (20, 10, 30)], paid.ledger
    assert (paid.bans, paid.series) == (left.bans, left.series), "the ban and the series' end stay"
    assert vars(after) == vars(paid), "a second pass pays nothing"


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
    assert "could not go back" not in capsys.readouterr().out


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


# A series of a tournament: the one a match names stays, and a stake its bettor cannot cover refuses the ban whole.

COVERED = ((20, 120), (10, 10), (30, 130))


async def _bracket(sm, w):
    """The series of `w` as the running first match of a bracket, x in seat 1
    and y in seat 2, at 0-1. The match's id and the two signups'."""
    async with sm() as db:
        await db.execute(text("UPDATE tournaments SET status = 'completed' WHERE status = 'running'"))
        tour = (await lh._insert(db, "tournaments", {
            "kind": "sync", "status": "running", "format": "double_elim_bo3",
            "min_players": 8, "max_players": 8}))["id"]
        seats = [(await lh._insert(db, "tournament_signups", {"tournament_id": tour, "player_id": p}))["id"]
                 for p in (w.x, w.y)]
        await db.execute(text("UPDATE ranked_series SET is_tournament = TRUE, tournament_id = :t,"
                              " p2_series_wins = 1 WHERE id = :i"), {"t": tour, "i": w.series})
        match = (await lh._insert(db, "tournament_matches", {
            "tournament_id": tour, "round": 1, "bracket_side": "W", "slot_idx": 0, "status": "ready",
            "p1_signup_id": seats[0], "p2_signup_id": seats[1], "series_id": w.series}))["id"]
        await db.commit()
    return match, seats


async def _ordinary(sm, w, spent, stake=40, bettor=None, series=None):
    """x against a third player in an active ordinary series, with one bet of
    `stake` on it: by `bettor`, or by a new account that has spent `spent`. The
    series' id."""
    series = series or uuid.uuid4()
    async with sm() as db:
        z = await L._player(db, L._sid())
        if bettor is None:
            bettor = uuid.uuid4()
            await L._player(db, L._sid(), id=bettor, gold_earned=1000, gold_spent=spent)
        await lh._insert(db, "ranked_series", {"id": series, "player1_id": w.x, "player2_id": z,
                                               "status": "active"})
        await lh._insert(db, "bets", {"player_id": bettor, "series_id": series, "bet_on_player_id": z,
                                      "amount": stake, "odds_multiplier": 1.5})
        await db.commit()
    return series


async def _match_row(sm, match):
    return await _rows(sm, "SELECT status, winner_signup_id FROM tournament_matches WHERE id = :m", m=match)


async def _series_row(sm, series):
    return await _rows(sm, "SELECT status, p1_series_wins, p2_series_wins, invalidated_at IS NOT NULL,"
                           " invalidation_reason FROM ranked_series WHERE id = :i", i=series)


@pytest.mark.parametrize("named", [True, False], ids=["a_match_names_it", "no_match_names_it"])
@pytest.mark.parametrize("route", ROUTES)
def test_a_ban_leaves_the_series_a_match_names_and_ends_one_that_none_names(case, soft, route, named):  # noqa: F811
    """The series of a bracket match stays as it is, with its score and its
    open stakes. One of the tournament that no match names any more ends, and
    every stake on it goes back. A stake on x's ordinary series beside it
    cannot go back: it alone is left open by the ban, which goes through. y's
    place in the queue is free either way."""
    async def body(sm):
        w = await _world(sm, COVERED)
        match, _seats = await _bracket(sm, w)
        if not named:
            async with sm() as db:
                await db.execute(text("UPDATE tournament_matches SET series_id = NULL WHERE id = :m"), {"m": match})
                await db.commit()
        other = await _ordinary(sm, w, spent=5)
        async with sm() as db:
            for a, b in ((w.x, w.y), (w.y, w.x)):
                await lh._insert(db, "ranked_queue", {"player_id": a, "status": "matched", "matched_with": b})
            await L._lease(db, w.y, "ranked", None)
            await db.commit()
        answer = await _ban(sm, w, route)
        return SimpleNamespace(
            sid=str(w.series), answer=answer, record=await _records(sm, w), seen=await _seen(sm, w),
            series=await _series_row(sm, w.series), other=await _series_row(sm, other),
            match=await _match_row(sm, match),
            held=await _rows(sm, "SELECT (SELECT count(*) FROM ranked_queue WHERE player_id IN (:x, :y)),"
                                 " (SELECT count(*) FROM queue_leases WHERE player_id = :y)", x=w.x, y=w.y),
            left=await _rows(sm, "SELECT b.settled_at IS NULL, p.gold_spent FROM bets b JOIN players p"
                                 " ON p.id = b.player_id WHERE b.series_id = :i", i=other))
    got = L._with_sm(case, body)
    assert got.match == [("ready", None)], got.match
    if named:
        assert got.series == [("active", 0, 1, False, None)], got.series
        assert got.seen.bets == [OPEN, OPEN, OPEN] and got.seen.ledger == [[], [], []], vars(got.seen)
        assert got.seen.gold == [(1000, 120), (1000, 10), (1000, 130)], got.seen.gold
    else:
        assert got.series == [("abandoned", 0, 1, True, "member_banned")], got.series
        assert got.seen.bets == [(True, "refunded", 20), (True, "refunded", 10), (True, "refunded", 30)], got.seen.bets
        assert got.seen.gold == [(1000, 100), (1000, 0), (1000, 100)], got.seen.gold
        assert got.seen.ledger == [[(n, "refund_abandoned", got.sid)] for n in (20, 10, 30)], got.seen.ledger
    key, value = SAYS[route]
    assert got.answer[key] == value and got.answer["stakes_left_open"] == 1, got.answer
    assert got.record == [("ban", "1", sorted(RECORD_KEYS[route] + ["stakes_left_open"]))], got.record
    assert got.seen.bans == [(True, True)], got.seen.bans
    assert got.other == [("abandoned", 0, 0, True, "member_banned")] and got.left == [(True, 5)], vars(got)
    assert got.held == [(0, 0)], got.held


@pytest.mark.parametrize("route", ROUTES)
def test_a_stake_on_a_tournaments_series_that_cannot_go_back_refuses_the_whole_ban(
        case, soft, route):  # noqa: F811
    """No table changes: not the ban, not the two covered stakes, not x's
    ordinary series beside it with its covered stake."""
    async def body(sm):
        w = await _world(sm, UNCOVERED)
        await _bracket(sm, w)
        await _ordinary(sm, w, spent=40)
        before = await L._digest(sm)
        with pytest.raises(HTTPException) as refused:    # asked first: the series itself would stay, and no refund would say no
            await _ban(sm, w, route)
        after = await L._digest(sm)
        return refused.value, sorted(t for t in before if before[t] != after.get(t)), await _seen(sm, w)
    refused, changed, seen = L._with_sm(case, body)
    assert refused.status_code == 409 and refused.detail.startswith("Ban refused, nothing changed: bet "), refused.detail
    assert changed == [], changed
    assert seen.bans == [] and seen.series == [("active", None)], vars(seen)
    assert seen.bets == [OPEN, OPEN, OPEN] and seen.ledger == [[], [], []], vars(seen)


def _ends_behind_the_search(sm, w, ended):
    """For _ban: another connection ends the series when the ban has found it
    and has not locked it yet, as the sweep of series without a game does."""
    async def end_it():
        async with sm() as other:
            ended.extend((await other.execute(text(
                "UPDATE ranked_series SET status = 'abandoned', invalidated_at = clock_timestamp(),"
                " invalidation_reason = 'no_match_reported' WHERE id = :i AND status = 'active'"
                " RETURNING id"), {"i": w.series})).scalars().all())
            await other.commit()
    return lambda db: _After(db, "SELECT id FROM ranked_series WHERE status IN", end_it)


@pytest.mark.parametrize("names,left", [("this series", 0), ("a newer series", 1), ("no series", 1)])
def test_a_partners_hold_goes_by_the_series_it_names_when_the_queue_row_is_gone(
        case, soft, names, left):  # noqa: F811
    """The clean-up of the queue has deleted y's row already. A hold that names
    the series with the banned account goes; one of another game, or one that
    names none, stays."""
    ended = []

    async def body(sm):
        w = await _world(sm, COVERED)
        async with sm() as db:
            newer = (await lh._insert(db, "ranked_series", {
                "id": uuid.uuid4(), "player1_id": w.y, "player2_id": await L._player(db, L._sid()),
                "status": "active"}))["id"]
            group = {"this series": w.series, "a newer series": newer, "no series": None}[names]
            await L._lease(db, w.y, "ranked", group)
            await db.commit()
        answer = await _ban(sm, w, "admin_ban", _ends_behind_the_search(sm, w, ended))
        return group, answer, await _rows(sm, "SELECT mode, group_id FROM queue_leases WHERE player_id = :y", y=w.y)
    group, answer, held = L._with_sm(case, body)
    assert len(ended) == 1 and answer["status"] == "banned", (ended, answer)
    assert held == [("ranked", group)] * left, held      # red before this change for this series: the hold stayed


def test_a_series_that_ends_between_the_bans_search_and_its_lock_still_frees_the_partner(
        case, soft, capsys):  # noqa: F811
    """Another connection ends the series when the ban has found it and has not
    locked it yet. The ban ends no record and touches no stake, and y's matched
    row and its hold are gone."""
    ended = []

    async def body(sm):
        w = await _world(sm, COVERED)
        async with sm() as db:
            for a, b in ((w.x, w.y), (w.y, w.x)):
                await lh._insert(db, "ranked_queue", {"player_id": a, "status": "matched", "matched_with": b})
            await L._lease(db, w.y, "ranked", None)
            await db.commit()
        answer = await _ban(sm, w, "admin_ban", _ends_behind_the_search(sm, w, ended))
        held = await _rows(sm, "SELECT (SELECT count(*) FROM ranked_queue WHERE player_id IN (:x, :y)),"
                               " (SELECT count(*) FROM queue_leases WHERE player_id = :y)", x=w.x, y=w.y)
        return answer, held, await _seen(sm, w)
    answer, held, seen = L._with_sm(case, body)
    assert len(ended) == 1
    assert list(answer) == ANSWER_KEYS["admin_ban"] and seen.bans == [(True, True)], (answer, seen.bans)
    assert seen.series == [("abandoned", "no_match_reported")], seen.series
    assert seen.bets == [OPEN, OPEN, OPEN] and seen.ledger == [[], [], []], vars(seen)
    assert "[BAN] ended" not in capsys.readouterr().out
    assert held == [(0, 0)], held      # red before this change: y's row and its hold stayed


@pytest.mark.parametrize("ordinary_id", ["before", "after"])
@pytest.mark.parametrize("spent", [20, 10, 5], ids=["covers_both", "covers_one", "covers_none"])
def test_a_bettors_stakes_on_both_series_are_asked_together_before_one_moves(
        case, soft, capsys, spent, ordinary_id):  # noqa: F811
    """One account has 10 on each of x's two series. The ordinary series' id
    stands before or after the tournament's, and the answer is the same. A
    balance that covers both: the ban stands, the ordinary stake goes back and
    the bracket's stays open with its series. One that covers one of them, or
    neither, refuses the ban whole (ruled 22 December 2026), and no line says
    that a stake stayed open."""
    async def body(sm):
        w = await _world(sm, ((10, spent),))
        await _bracket(sm, w)
        near = uuid.UUID(int=w.series.int + (1 if ordinary_id == "after" else -1))
        other = await _ordinary(sm, w, spent, stake=10, bettor=w.pids[0], series=near)
        before = await L._digest(sm)
        try:
            answer = await _ban(sm, w, "admin_ban")
        except HTTPException as refused:
            assert refused.status_code == 409, refused.detail
            answer = None
        after = await L._digest(sm)
        return SimpleNamespace(
            answer=answer, changed=sorted(t for t in before if before[t] != after.get(t)),
            tour=await _series_row(sm, w.series), other=await _series_row(sm, other),
            bets=await _rows(sm, "SELECT series_id = :i, settled_at IS NOT NULL FROM bets WHERE player_id = :p"
                                 " ORDER BY 1", i=w.series, p=w.pids[0]),
            gold=await _rows(sm, "SELECT gold_spent FROM players WHERE id = :p", p=w.pids[0]))
    got = L._with_sm(case, body)
    lines = [ln for ln in capsys.readouterr().out.splitlines() if "could not go back" in ln]
    assert lines == [], lines
    if spent == 20:
        assert got.answer and "stakes_left_open" not in got.answer, vars(got)
        assert got.bets == [(False, True), (True, False)] and got.gold == [(10,)], vars(got)
        assert got.tour[0][:3] == ("active", 0, 1) and got.other[0][0] == "abandoned", vars(got)
    else:
        assert got.answer is None and got.changed == [], vars(got)
        assert got.bets == [(False, False), (True, False)] and got.gold == [(spent,)], vars(got)


def test_control_a_forfeit_without_a_ban_gives_all_stakes_back_or_none(case, soft):  # noqa: F811
    async def body(sm):
        w = await _world(sm, UNCOVERED)
        match, seats = await _bracket(sm, w)
        async with sm() as db:
            m = (await db.execute(select(TournamentMatch).where(
                TournamentMatch.id == match).with_for_update())).scalar_one()
            m.status, m.winner_signup_id = "forfeit", seats[1]
            with pytest.raises(main.StakeRefundRefused):
                await tournaments._apply_terminal_transitions(db, m, seats[1])
            await db.rollback()
        return await _match_row(sm, match), await _seen(sm, w)
    match, seen = L._with_sm(case, body)
    assert match == [("ready", None)], match
    assert seen.bets == [OPEN, OPEN, OPEN] and seen.ledger == [[], [], []], vars(seen)
    assert seen.gold == [(1000, 120), (1000, 5), (1000, 130)], seen.gold


@pytest.mark.parametrize("form", ["_refund_series_bets", "_refund_series_bets_each"])
@pytest.mark.parametrize("held", ["lowest", "highest"])
def test_both_forms_of_the_refund_hold_every_bet_before_a_balance_is_written(case, held, form):  # noqa: F811
    """One bet is held by another session and the refund waits for it. The
    lowest bettor's: the highest bettor's bet, which was placed first, is free
    meanwhile. The highest bettor's: the lowest bettor's balance row is free
    meanwhile."""
    async def body(sm):
        w = await _world(sm, ((20, 120), (30, 130)), last_first=True)
        low, high = [(await _rows(sm, "SELECT id FROM bets WHERE player_id = :p", p=p))[0][0] for p in w.pids]
        free_row = (("SELECT id FROM bets WHERE id = :i FOR NO KEY UPDATE SKIP LOCKED", high) if held == "lowest"
                    else ("SELECT id FROM players WHERE id = :i FOR NO KEY UPDATE SKIP LOCKED", w.pids[0]))
        async with sm() as holder, sm() as refund, sm() as probe:
            await holder.execute(text("SELECT 1 FROM bets WHERE id = :b FOR NO KEY UPDATE"),
                                 {"b": low if held == "lowest" else high})
            pid = (await refund.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            await refund.execute(text("SET LOCAL lock_timeout = '20s'"))
            task = asyncio.create_task(getattr(main, form)(refund, w.series))
            waits = free = False
            try:
                for _ in range(200):
                    waits = (await probe.execute(text(
                        "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE pid = :p AND NOT granted)"), {"p": pid})).scalar_one()
                    if waits or task.done():
                        break
                    await asyncio.sleep(0.05)
                free = (await probe.execute(text(free_row[0]), {"i": free_row[1]})).first() is not None
                await probe.rollback()
            finally:
                await holder.rollback()
                await task
            await refund.commit()
        return waits, free, await _seen(sm, w)
    waits, free, seen = L._with_sm(case, body)
    assert waits is True, "the refund did not wait for the bet that another session holds"
    # red before this change for [highest-_refund_series_bets_each]: the lowest bettor was paid already
    assert free is True, "the refund held a later row while it waited for a bet"
    assert seen.bets == [(True, "refunded", 20), (True, "refunded", 30)], seen.bets
    assert seen.gold == [(1000, 100), (1000, 100)], seen.gold


@pytest.mark.parametrize("form", ["ban", "refund"])
def test_a_service_account_newer_than_the_hourly_list_is_met_by_its_steam_id(
        case, soft, monkeypatch, form):  # noqa: F811
    """The ban is refused whole. A refund of the series refuses nobody: it only gives
    back what was the bettor's own (_refund_series_bets), so both stakes go back."""
    async def body(sm):
        w = await _world(sm, ((20, 120), (30, 130)))
        held = (await _rows(sm, "SELECT steam_id FROM players WHERE id = :p", p=w.pids[1]))[0][0]
        monkeypatch.setattr(main, "SPECTATE_BROADCAST_STEAM_IDS", frozenset({held}))
        # the list was read a moment ago and names an older row of that account
        monkeypatch.setattr(main, "_service_player_uuid_cache", {str(uuid.uuid4())})
        monkeypatch.setattr(main, "_service_uuid_cache_monotonic", time.monotonic())
        monkeypatch.setattr(main, "_service_uuid_cache_filled_monotonic", time.monotonic())
        if form == "refund":
            async with sm() as db:
                n = await main._refund_series_bets(db, w.series)
                await db.commit()
            return n, await _seen(sm, w)
        with pytest.raises(HTTPException) as refused:
            await _ban(sm, w, "admin_ban")
        return refused.value, await _seen(sm, w)
    refused, seen = L._with_sm(case, body)
    if form == "refund":
        assert refused == 2 and seen.bets == [(True, "refunded", 20), (True, "refunded", 30)], (refused, vars(seen))
        assert seen.gold == [(1000, 100), (1000, 100)], seen.gold
        return
    assert (refused.status_code, refused.detail) == (403, "service_account_forbidden")
    assert seen.bans == [] and seen.series == [("active", None)], vars(seen)
    assert seen.bets == [OPEN, OPEN] and seen.ledger == [[], []], vars(seen)
    assert seen.gold == [(1000, 120), (1000, 130)], seen.gold
