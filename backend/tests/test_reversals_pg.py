"""REVERSALS against PostgreSQL: what is taken back when a series is taken back.

Both admin routes run end to end (admin_reverse_series, 1v1, and
admin_reverse_team_series, 2v2), and so does the automatic check
(_check_anti_cheat). Each case is its own schema (cf_pg.case). CF_TEST_PG_DSN
names the database; unset and not waived (CF_TEST_PG_OPTOUT=1), every case
FAILS (cf_pg.require_live_pg). Steam ids are synthetic (the 7656119000000xxxx
form); every name is invented. Every expected number is written here, none is
taken from the code under test.

The bar:
  - a reversal puts every balance back to where it was before the series, and
    the ledger's sum moves by the same amount as the balance;
  - a second press, two presses at once and a stop between two steps take or
    give nothing twice;
  - what the automatic check voided can be taken back by an admin, once.
"""
import asyncio
import collections
import json
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402
from sqlalchemy import event, text  # noqa: E402

import flag_evidence  # noqa: E402
import main  # noqa: E402
import modlog  # noqa: E402
import cf_pg  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (a fixture)

BASE = datetime(2026, 8, 1, tzinfo=timezone.utc)
CHECK_WORD = "short_duration_pattern_retro"
_N = iter(range(1, 10 ** 6))


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def admin_open(monkeypatch):
    async def _ok(*a, **k):
        return None
    monkeypatch.setattr(main, "_require_admin", _ok)
    monkeypatch.setattr(main, "_is_admin", _yes)
    monkeypatch.setattr(main, "_verify_admin_hmac", lambda *a, **k: True)


async def _yes(*a, **k):
    return True


# -- seeding -----------------------------------------------------------------

async def _player(db, **extra):
    n = next(_N)
    pid = uuid.uuid4()
    await lh._insert(db, "players", dict({
        "id": pid, "steam_id": "7656119000006%04d" % n, "display_name": "Reversal Tester %d" % n,
        "gold_earned": 1000, "gold_spent": 0, "total_xp": 0}, **extra))
    return pid


async def _rating(db, pid, rating, peak=None):
    await lh._insert(db, "glicko_ratings", {
        "player_id": pid, "rating": rating, "rating_deviation": 90.0, "volatility": 0.06,
        "peak_rating": rating if peak is None else peak})


async def _series(db, p1, p2, *, status="completed", winner=None, at=BASE, rc=None, void=None,
                  score=None, **extra):
    sid = uuid.uuid4()
    p1w, p2w = score or ((2, 0) if winner == p1 else (0, 2) if winner == p2 else (0, 0))
    row = {"id": sid, "player1_id": p1, "player2_id": p2, "status": status,
           "p1_series_wins": p1w, "p2_series_wins": p2w, "created_at": at}
    if winner is not None:
        row["winner_id"] = winner
    if status == "completed":
        row["completed_at"] = at + timedelta(hours=1)
    if rc is not None:
        row["p1_rating_change"], row["p2_rating_change"] = rc, -rc
    if void is not None:
        row["invalidated_at"], row["invalidation_reason"] = at + timedelta(hours=2), void
    row.update(extra)
    await lh._insert(db, "ranked_series", row)
    return sid


async def _game(db, p1, p2, *, winner, series=None, at=BASE, xp=(0, 0), void=None, seconds=300, ranked=True):
    gid = uuid.uuid4()
    row = {"id": gid, "player1_id": p1, "player2_id": p2, "winner_id": winner,
           "p1_rounds_won": 5 if winner == p1 else 2, "p2_rounds_won": 5 if winner == p2 else 2,
           "is_ranked": ranked, "photon_room_id": "rv-%s" % gid, "created_at": at, "ended_at": at,
           "duration_seconds": seconds, "match_duration": seconds,
           "p1_xp_gained": xp[0], "p2_xp_gained": xp[1]}
    if series is not None:
        row["series_id"] = series
    if void is not None:
        row["invalidated_at"], row["invalidation_reason"] = at + timedelta(hours=2), void
    await lh._insert(db, "matches", row)
    return gid


async def _checked(db, a, b, *, at=BASE, mark=True, valid=False):
    """A finished series that the check voided, with a game and that game's flag.
    mark: the flag names the series, as the check writes it since REVERSALS.
    valid: somebody made the series valid by hand and left the reason there."""
    s = await _series(db, a, b, winner=a, at=at, **({"invalidation_reason": CHECK_WORD} if valid
                                                    else {"void": CHECK_WORD}))
    await _flagged(db, a, b, s, at=at, mark=mark, void=None if valid else CHECK_WORD)
    return s


async def _flagged(db, a, b, s, *, at=BASE, mark=True, void=CHECK_WORD):
    """A short game of the series and the flag that the check laid on it."""
    g = await _game(db, a, b, winner=a, series=s, at=at, void=void, seconds=SHORT)
    await lh._insert(db, "flagged_matches", {
        "match_id": g, "series_id": s, "player_steam_ids": [], "flag_reason": "short_duration_pattern",
        "auto_invalidated": True, "discord_evidence_revision": 1, "flag_details": json.dumps(dict(
            {"series_to_reverse": str(s)} if mark else {}, retroactive=True, duration_seconds=SHORT))})


async def _ledger(db, pid, amount, reason, ref):
    await db.execute(text(
        "INSERT INTO gold_transactions (player_id, amount, reason, reference_id, created_at)"
        " VALUES (:p, :a, :r, :ref, NOW())"), {"p": pid, "a": amount, "r": reason, "ref": str(ref)})


async def _bet(db, pid, series, on, amount, *, kind=None, payout=None, odds=1.5):
    row = {"player_id": pid, "series_id": series, "bet_on_player_id": on, "amount": amount,
           "odds_multiplier": odds, "created_at": BASE}
    if kind is not None or payout is not None:
        row["settled_at"] = BASE + timedelta(hours=1)
        row["payout"] = payout
        if kind is not None:
            row["settlement_kind"] = kind
    await lh._insert(db, "bets", row)
    await _ledger(db, pid, -amount, "bet_stake", series)


async def _lease(db, pid, group, mode="ranked"):
    await db.execute(text(
        "INSERT INTO queue_leases (player_id, mode, group_id, generation, acquired_at, expires_at)"
        " VALUES (:p, :m, :g, :gen, NOW(), NOW() + INTERVAL '10 minutes')"),
        {"p": pid, "m": mode, "g": group, "gen": uuid.uuid4()})


# -- readings ----------------------------------------------------------------

async def _one(sm, sql, **params):
    async with sm() as db:
        return (await db.execute(text(sql), params)).first()


async def _purse(sm, pid):
    """(gold_earned, gold_spent, total_xp)."""
    return tuple(await _one(sm, "SELECT gold_earned, gold_spent, total_xp FROM players WHERE id = :i", i=pid))


async def _worth(sm, pid):
    r = await _purse(sm, pid)
    return r[0] - r[1]


async def _booked(sm, pid):
    """The sum of the player's ledger rows."""
    return (await _one(sm, "SELECT COALESCE(SUM(amount), 0) FROM gold_transactions WHERE player_id = :i",
                       i=pid))[0]


async def _elo(sm, pid):
    return float((await _one(sm, "SELECT rating FROM glicko_ratings WHERE player_id = :i", i=pid))[0])


async def _reverse(sm, sid, reason="a test reversal"):
    async with sm() as db:
        return await main.admin_reverse_series(main._AdminReverseSeriesReq(
            admin_steam_id="76561190000069999", series_id=str(sid), reason=reason), db=db)


# -- parts 9 and 2: which series the 1v1 route takes back ----------------------

async def _finished(db, *, void=None):
    """A finished 2-0 of two players at 1520 and 1480 after it (20 moved), with
    40 series gold to the winner and 10 to the loser. The first game gave 100
    XP to each. Before it both stood at 1000 gold."""
    a, b = await _player(db, gold_earned=1040, total_xp=700), await _player(db, gold_earned=1010, total_xp=700)
    await _rating(db, a, 1520.0)
    await _rating(db, b, 1480.0)
    s = await _series(db, a, b, winner=a, rc=20.0, void=void)
    for k in range(2):
        await _game(db, a, b, winner=a, series=s, at=BASE + timedelta(minutes=10 * k),
                    xp=(100, 100) if k == 0 else (0, 0), void=void)
    await _ledger(db, a, 40, "series_win", s)
    await _ledger(db, b, 10, "series_loss", s)
    return a, b, s


def test_pg_a_series_the_check_voided_is_taken_back_by_the_admin_once(admin_open):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvcheck") as (c, sm):
            async with sm() as db:
                a, b, s = await _finished(db, void=CHECK_WORD)
                await db.commit()
            first = await _reverse(sm, s)
            after = (await _elo(sm, a), await _elo(sm, b), await _purse(sm, a), await _purse(sm, b))
            why = (await _one(sm, "SELECT invalidation_reason FROM ranked_series WHERE id = :s", s=s))[0]
            second = await _reverse(sm, s)
            again = (await _elo(sm, a), await _elo(sm, b), await _purse(sm, a), await _purse(sm, b))
            return first, after, why, second, again

    first, after, why, second, again = _run(go())
    assert first["status"] == "reversed"
    # the rating and the series gold go; the XP stays, because the check took
    # each game's pay back when it voided the game
    assert after == (1500.0, 1500.0, (1000, 0, 700), (1000, 0, 700))
    assert why == "a test reversal"
    assert second == {"status": "already_invalidated"}
    assert again == after


def test_pg_the_checks_own_word_as_a_reason_still_marks_the_reversal(admin_open):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvword") as (c, sm):
            async with sm() as db:
                a, b, s = await _finished(db)
                await db.commit()
            answers = [(await _reverse(sm, s, reason=CHECK_WORD))["status"] for _ in range(2)]
            why = (await _one(sm, "SELECT invalidation_reason FROM ranked_series WHERE id = :s", s=s))[0]
            return answers, why, await _elo(sm, a), await _purse(sm, a)

    answers, why, elo, purse = _run(go())
    assert answers == ["reversed", "already_invalidated"]
    assert why == "admin_reverse"
    assert elo == 1500.0 and purse == (1000, 0, 600)


@pytest.mark.parametrize("void", [None, CHECK_WORD], ids=["running", "voided_by_the_check_while_running"])
def test_pg_a_running_series_is_voided_and_no_rating_moves(admin_open, void):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvrun") as (c, sm):
            async with sm() as db:
                a, b = await _player(db, total_xp=700), await _player(db, total_xp=700)
                fan = await _player(db, gold_spent=60)
                await _rating(db, a, 1520.0)
                await _rating(db, b, 1480.0)
                # a planted rating change must not be read on a running series
                s = await _series(db, a, b, status="active", score=(1, 0), rc=20.0, void=void)
                await _game(db, a, b, winner=a, series=s, xp=(100, 100))
                await _bet(db, fan, s, a, 60)
                await _lease(db, a, s)
                await _lease(db, b, uuid.uuid4())     # b plays another series by now
                await db.commit()
            answers = [(await _reverse(sm, s))["status"] for _ in range(2)]
            leases = [(await _one(sm, "SELECT COUNT(*) FROM queue_leases WHERE player_id = :i", i=i))[0]
                      for i in (a, b)]
            return (answers, await _elo(sm, a), await _elo(sm, b), await _purse(sm, a), await _purse(sm, b),
                    await _purse(sm, fan), leases)

    answers, elo_a, elo_b, pa, pb, fan, leases = _run(go())
    assert answers == ["reversed", "already_invalidated"]
    assert (elo_a, elo_b) == (1520.0, 1480.0)
    assert pa == (1000, 0, 600) and pb == (1000, 0, 600)     # the game's XP is taken back
    assert fan == (1000, 0, 0)                               # the open stake is back
    assert leases == [0, 1]                                  # this series' lease only


def test_pg_two_presses_at_once_take_back_once(admin_open):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvtwice") as (c, sm):
            async with sm() as db:
                a, b, s = await _finished(db, void=CHECK_WORD)
                await db.commit()
            got = await asyncio.gather(*[_reverse(sm, s, reason="press %d" % k) for k in range(4)])
            return sorted(g["status"] for g in got), await _elo(sm, a), await _purse(sm, a), await _purse(sm, b)

    statuses, elo, pa, pb = _run(go())
    assert statuses == ["already_invalidated"] * 3 + ["reversed"]
    assert elo == 1500.0 and pa == (1000, 0, 700) and pb == (1000, 0, 700)


def test_pg_a_stop_between_two_steps_leaves_nothing_half_done(admin_open, monkeypatch):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvstop") as (c, sm):
            async with sm() as db:
                a, b, s = await _finished(db)
                await db.commit()
            real = main._refund_series_bets

            async def _stop(*args, **kw):
                raise RuntimeError("stopped here")
            monkeypatch.setattr(main, "_refund_series_bets", _stop)
            with pytest.raises(RuntimeError, match="stopped here"):
                await _reverse(sm, s)
            half = (await _elo(sm, a), await _purse(sm, a), await _purse(sm, b))
            monkeypatch.setattr(main, "_refund_series_bets", real)
            status = (await _reverse(sm, s))["status"]
            return half, status, (await _elo(sm, a), await _purse(sm, a), await _purse(sm, b))

    half, status, whole = _run(go())
    assert half == (1520.0, (1040, 0, 700), (1010, 0, 700))
    assert status == "reversed"
    assert whole == (1500.0, (1000, 0, 600), (1000, 0, 600))


def test_pg_the_admin_list_offers_the_reversal_of_what_the_check_voided(admin_open):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvlist") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                ids = {
                    "check_finished": await _checked(db, a, b),
                    "check_long_ago": await _checked(db, a, b, mark=False),
                    "check_running": await _series(db, a, b, status="active", void=CHECK_WORD),
                    "admin": await _series(db, a, b, winner=a, void="a test reversal"),
                    "plain": await _series(db, a, b, winner=a),
                }
                await db.commit()
            async with sm() as db:
                got = await main.admin_recent_series(admin_steam_id="76561190000069999",
                                                     hmac_signature="x", limit=30, db=db)
            by_id = {e["series_id"]: (e["status"], e["incomplete"]) for e in got["series"]}
            return {k: by_id[str(v)] for k, v in ids.items()}

    assert _run(go()) == {
        "check_finished": ("completed", False),
        "check_long_ago": ("cancelled", False),       # taken back by its id only
        "check_running": ("cancelled", False),
        "admin": ("cancelled", False),
        "plain": ("completed", False),
    }


# -- part 3: what the automatic check gives back in its own step ---------------

SHORT = main.ANTICHEAT_SHORT_DURATION_SEC - 1


async def _registered(sm, n):
    """n players as a first report creates them (with their rating row):
    [(steam id, player id)]."""
    out = []
    async with sm() as db:
        for _ in range(n):
            steam = "7656119000007%04d" % next(_N)
            out.append((steam, (await main.get_or_create_player(db, steam, "Reversal " + steam[-3:])).id))
        await db.commit()
    return out


async def _play(sm, room, a, b, *, a_wins=True, seconds=300, ranked=True):
    """One reported 1v1 game through the real handler; a and b are Steam ids. Each game has a room
    token of its own: two reports of one token, with no start, are one game told twice."""
    answer, exc, lines = await lh._submit(sm, main.submit_match, lh._report_1v1(
        room, a=a, b=b, a_wins=a_wins, duration=seconds, ranked=ranked))
    assert exc is None, (exc, lines)
    return answer


def test_pg_a_running_series_the_check_voids_gives_stakes_and_lease_back(opened):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvstake") as (c, sm):
            (sa, a), (sb, b) = await _registered(sm, 2)
            await _play(sm, "ranked_rvstake_000001_r1", sa, sb, seconds=SHORT)
            s = await lh._ranked_series_id(sm, {sa: a, sb: b}, sa, sb)
            async with sm() as db:
                fan, other = await _player(db, gold_spent=60), await _player(db, gold_spent=25)
                await _bet(db, fan, s, a, 60)
                await _bet(db, other, s, b, 25)
                await _lease(db, a, s)
                await _lease(db, b, s)
                await db.commit()
            answer = await _play(sm, "ranked_rvstake_000002_r2", sa, sb, seconds=SHORT)
            row = await _one(sm, "SELECT status, invalidation_reason FROM ranked_series WHERE id = :s", s=s)
            kinds = await _one(sm, "SELECT COUNT(*) FILTER (WHERE settlement_kind = 'refunded'), COUNT(*)"
                                   " FROM bets WHERE series_id = :s", s=s)
            leases = (await _one(sm, "SELECT COUNT(*) FROM queue_leases WHERE group_id = :s", s=s))[0]
            return (answer.series_status, tuple(row), await _purse(sm, fan), await _purse(sm, other),
                    await _booked(sm, fan), tuple(kinds), leases)

    status, row, fan, other, booked, kinds, leases = _run(go())
    assert status == "invalidated"                # the present game's report answers
    assert row == ("active", CHECK_WORD)
    assert fan == (1000, 0, 0) and other == (1000, 0, 0)
    assert booked == 0                            # -60 and +60
    assert kinds == (2, 2)
    assert leases == 0


def test_pg_a_stake_that_cannot_go_back_ends_neither_the_report_nor_the_other_series(opened):
    """Two voided series: one bettor's balance does not cover the stake on the
    first, a finished one. The present report goes on, both series are void, the
    other one's bettor is paid, and the refused stake stays open. The sweep
    leaves it while the balance is short and gives it back, once, when the
    balance covers it."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvrefuse") as (c, sm):
            now = datetime.now(timezone.utc)
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                poor, fan = await _player(db, gold_spent=10), await _player(db, gold_spent=60)
                bad = await _series(db, a, b, winner=a, at=now - timedelta(minutes=50), rc=20.0)
                good = await _series(db, a, b, status="active", score=(1, 0), at=now - timedelta(minutes=30))
                for s, minutes in ((bad, 45), (good, 25)):
                    await _game(db, a, b, winner=a, series=s, at=now - timedelta(minutes=minutes), seconds=SHORT)
                await _bet(db, poor, bad, a, 60)
                await _bet(db, fan, good, a, 60)
                present = await _game(db, a, b, winner=a, at=now, seconds=SHORT)
                await db.commit()
            async with sm() as db:
                p1, p2 = await db.get(main.Player, a), await db.get(main.Player, b)
                out = await main._check_anti_cheat(
                    db, await db.get(main.Match, present),
                    lh._report_1v1("ranked_rvrefuse_000002_r1", a=p1.steam_id, b=p2.steam_id, duration=SHORT),
                    p1, p2)
                await db.commit()
            voids = await _one(sm, "SELECT COUNT(*) FROM ranked_series WHERE invalidation_reason = :w", w=CHECK_WORD)
            still_open = "SELECT COUNT(*) FROM bets WHERE settled_at IS NULL AND series_id = :s"
            open_bets = (await _one(sm, still_open, s=bad))[0]
            swept = []
            for booked in (10, 60, None):       # still short, then the stake is covered, then once more
                async with sm() as db:
                    if booked is not None:
                        await db.execute(text("UPDATE players SET gold_spent = :g WHERE id = :p"),
                                         {"g": booked, "p": poor})
                        await db.commit()
                async with sm() as db:
                    changed = await main._prune_stale_series(db)
                swept.append((changed, (await _one(sm, still_open, s=bad))[0], await _purse(sm, poor)))
            row = await _one(sm, "SELECT status, invalidation_reason FROM ranked_series WHERE id = :s", s=bad)
            return out["retro_stamped"], voids[0], open_bets, swept, tuple(row), await _purse(sm, fan)

    stamped, voids, open_bets, swept, row, fan = _run(go())
    assert stamped == 2 and voids == 2
    assert open_bets == 1
    assert swept == [(0, 1, (1000, 10, 0)), (1, 0, (1000, 0, 0)), (0, 0, (1000, 0, 0))]
    assert row == ("completed", CHECK_WORD)      # the sweep gives stakes back and changes nothing else
    assert fan == (1000, 0, 0)


@pytest.mark.parametrize("void, want", [(None, (0, 1)), (CHECK_WORD, (1, 0))], ids=["valid", "void"])
def test_pg_the_sweep_leaves_the_open_bet_of_a_valid_finished_series(void, want):
    """An open bet on a finished series that counts is to be settled, by the
    janitor's catch-up, never given back: (series changed, bets still open)."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvvalid") as (c, sm):
            async with sm() as db:
                a, b, fan = await _player(db), await _player(db), await _player(db, gold_spent=60)
                s = await _series(db, a, b, winner=a, void=void)
                await _bet(db, fan, s, a, 60)
                await db.commit()
            async with sm() as db:
                changed = await main._prune_stale_series(db)
            return changed, (await _one(sm, "SELECT COUNT(*) FROM bets WHERE settled_at IS NULL"))[0]

    assert _run(go()) == want


def test_pg_a_full_pass_of_void_series_keeps_no_stale_one_out():
    """Fifty void series without a game stood in the first mode's picks at every
    pass and were dropped at the re-read; a stale valid one with a higher id
    was never reached."""
    cf_pg.require_live_pg()
    last = uuid.UUID(int=2 ** 127)

    async def go():
        async with cf_pg.case("rvfull") as (c, sm):
            async with sm() as db:
                a, b, fan = await _player(db), await _player(db), await _player(db, gold_spent=60)
                for k in range(50):
                    await _series(db, a, b, status="active", void=CHECK_WORD, id=uuid.UUID(int=k + 1))
                await _series(db, a, b, status="active", id=last)
                await _bet(db, fan, last, a, 60)
                await db.commit()
            async with sm() as db:
                changed = await main._prune_stale_series(db)
            return changed, await _purse(sm, fan), (await _one(
                sm, "SELECT status FROM ranked_series WHERE id = :s", s=last))[0]

    assert _run(go()) == (1, (1000, 0, 0), "abandoned")


async def _flag_lines(sm, sid):
    """What the staff feed says on each flag of a series, oldest first."""
    async with sm() as db:
        return [main.flag_payload(r)["evidence_summary"] for r in await main.fetch_flag_context_rows(
            db, "fm.series_id = :s", {"s": sid}, "fm.created_at ASC, fm.id ASC", 50)]


def test_pg_a_paid_series_that_a_report_voids_goes_back_once_when_staff_presses(admin_open, opened):
    """A finished series with its rating, series gold, a won and a lost bet. A
    later report of the pair makes the check void it: the money stands and the
    staff line names the series. The reversal then puts the fighters and both
    bettors back to where they were before the series and ends the line; a
    second press moves nothing."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvpaid") as (c, sm):
            (sa, a), (sb, b) = await _registered(sm, 2)
            now = datetime.now(timezone.utc)
            async with sm() as db:
                # 1000 gold and 600 XP before the series; 40 and 10 series gold, 5 tax
                for pid, gold, rating in ((a, 1045, 1520.0), (b, 1010, 1480.0)):
                    await db.execute(text("UPDATE players SET gold_earned = :g, total_xp = 700 WHERE id = :p"),
                                     {"g": gold, "p": pid})
                    await db.execute(text("UPDATE glicko_ratings SET rating = :r WHERE player_id = :p"),
                                     {"r": rating, "p": pid})
                s = await _series(db, a, b, winner=a, at=now - timedelta(minutes=50), rc=20.0)
                for minutes, xp in ((45, (100, 100)), (35, (0, 0))):
                    await _game(db, a, b, winner=a, series=s, at=now - timedelta(minutes=minutes), xp=xp,
                                seconds=SHORT)
                for pid, amount, reason in ((a, 40, "series_win"), (b, 10, "series_loss"), (a, 5, "bet_tax")):
                    await _ledger(db, pid, amount, reason, s)
                won, lost = await _player(db, gold_earned=1145, gold_spent=100), await _player(db, gold_spent=40)
                await _bet(db, won, s, a, 100, kind="won", payout=145)
                await _ledger(db, won, 145, "bet_win", s)
                await _bet(db, lost, s, b, 40, kind="lost", payout=0)
                await db.commit()

            async def standing():
                return ([await _elo(sm, i) for i in (a, b)], [await _purse(sm, i) for i in (a, b, won, lost)])
            answer = await _play(sm, "ranked_rvpaid_000003_r1", sa, sb, seconds=SHORT)
            checked = await standing()
            lines, seen = [await _flag_lines(sm, s)], []
            for _ in range(2):
                seen.append(((await _reverse(sm, s))["status"], await standing()))
                lines.append(await _flag_lines(sm, s))
            return s, answer.series_status, checked, lines, seen, [await _booked(sm, i) for i in (won, lost)]

    s, status, checked, (lines, *later), seen, booked = _run(go())
    assert status == "invalidated"
    # the check takes the games' XP back and nothing else
    assert checked == ([1520.0, 1480.0], [(1045, 0, 600), (1010, 0, 600), (1145, 100, 0), (1000, 40, 0)])
    named = [ln for ln in lines if "stand until staff takes them back: in-game Admin tab, Recent Ranked Series,"
                                   " Reverse, or \"Reverse Series...\" with the series id %s." % s in ln]
    assert len(lines) == 2 and len(named) == 1            # one line for the series, not one for each game
    # the flags stay, the request ends with the reversal
    assert [(len(after), sum("until staff" in ln for ln in after)) for after in later] == [(2, 0), (2, 0)]
    before = ([1500.0, 1500.0], [(1000, 0, 600), (1000, 0, 600), (1000, 0, 0), (1000, 0, 0)])
    assert seen == [("reversed", before), ("already_invalidated", before)]
    assert booked == [0, 0]


@pytest.mark.parametrize("reason,asks", [(main._VOID_BY_CHECK_REASON, True), ("admin_reverse", False), (None, False)],
                         ids=["as_the_check_left_it", "taken_back", "made_valid_again"])
def test_the_checks_line_asks_staff_while_the_series_waits(reason, asks):
    row = collections.defaultdict(lambda: None, {
        "id": "f1", "match_id": "m1", "discord_evidence_revision": 1, "flag_reason": "short_duration_pattern",
        "p1_steam_id": "76561190000071001", "p2_steam_id": "76561190000071002",
        "flag_details": {"retroactive": True, "duration_seconds": 20, "series_to_reverse": "a-made-up-id"},
        "series_void_reason": reason})
    assert ("until staff" in flag_evidence.flag_payload(row)["evidence_summary"]) is asks


def test_pg_the_checks_line_asks_nothing_about_a_series_that_is_valid_again():
    """Made valid by hand, with the check's reason left on the row: its result
    counts, so no line asks staff to take it back."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvvalid") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                ids = [await _checked(db, a, b, valid=valid) for valid in (False, True)]
                await db.commit()
            return [["until staff" in ln for ln in await _flag_lines(sm, s)] for s in ids]

    assert _run(go()) == [[True], [False]]


@pytest.mark.parametrize("order", [("finished",), ("running",), ("finished", "running"), ("running", "finished")],
                         ids=["with_a_finished_series", "with_a_running_series", "finished_then_running",
                              "running_then_finished"])
def test_pg_the_checks_line_says_which_credits_it_left(opened, order):
    """The check voids a game with a gold ladder claim that keeps no amount: the
    count stays, and one staff line says so. When the check voided a finished
    series too, it is the line that asks for the reversal, whichever series of
    the pair it met first."""
    cf_pg.require_live_pg()
    finished = "finished" in order

    async def go():
        async with cf_pg.case("rvcredit") as (c, sm):
            (sa, a), (sb, b) = await _registered(sm, 2)
            now, ids = datetime.now(timezone.utc), {}
            async with sm() as db:
                for n, kind in enumerate(order):
                    at = now - timedelta(minutes=50 - 25 * n)
                    ids[kind] = s = await _series(db, a, b, at=at, **(
                        {"winner": a} if kind == "finished" else {"status": "active", "score": (1, 0)}))
                    for k in range(2 if kind == "finished" else 1):
                        g = await _game(db, a, b, winner=a, series=s, at=at + timedelta(minutes=5 + 5 * k),
                                        seconds=SHORT)
                await db.commit()
            s = ids["finished" if finished else "running"]
            async with sm() as db:
                await lh._insert(db, "title_ladder_credits", {
                    "player_id": a, "reference_id": str(g), "line": "gold_rush", "mode": "1v1"})
                await lh._insert(db, "title_ladder_progress", {
                    "player_id": a, "line": "gold_rush", "games": 700, "tier": 1})
                await db.commit()
            answer = await _play(sm, "ranked_rvcredit_000002_r2", sa, sb, seconds=SHORT)
            left = (await _one(sm, "SELECT games FROM title_ladder_progress WHERE player_id = :i"
                                   " AND line = 'gold_rush'", i=a))[0]
            other = await _flag_lines(sm, ids["running"]) if len(order) == 2 else []
            return answer.series_status, left, await _flag_lines(sm, s), other

    status, left, lines, other = _run(go())
    assert status == "invalidated" and left == 700
    said = [ln for ln in lines if " Title ladder credits without a stored amount, left as counted: 1." in ln]
    assert len(said) == 1 and len(lines) == (2 if finished else 1)
    assert ("stand until staff" in said[0]) is finished
    assert len(other) == len(order) - 1
    assert not any("left as counted" in ln or "until staff" in ln for ln in other)


def test_pg_the_checks_line_names_no_series_that_was_still_running(opened):
    """A series the check voids before its end has paid no result, and its
    games' counts went back whole: no line asks staff for anything."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvnoline") as (c, sm):
            (sa, a), (sb, b) = await _registered(sm, 2)
            for k in (1, 2):
                await _play(sm, "ranked_rvnoline_00000%d_r%d" % (k, k), sa, sb, seconds=SHORT)
            async with sm() as db:
                rows = await main.fetch_flag_context_rows(db, "TRUE", {}, "fm.created_at ASC, fm.id ASC", 50)
                return [(r["flag_details"].get("retroactive"),
                         any(w in main.flag_payload(r)["evidence_summary"]
                             for w in ("until staff", "left as counted")))
                        for r in rows if r["flag_reason"] == "short_duration_pattern"]

    found = _run(go())
    assert (True, False) in found                         # a control: the older game has its line
    assert not any(asks for _retro, asks in found)


@pytest.mark.parametrize("tournament", [False, True], ids=["stalled", "under_a_closed_bracket_row"])
def test_pg_the_sweep_takes_a_void_series_whose_stakes_are_still_open(tournament):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvsweep") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                fan = await _player(db, gold_spent=60)
                s = await _series(db, a, b, status="active", score=(1, 0), void=CHECK_WORD,
                                  is_tournament=tournament)
                await _game(db, a, b, winner=a, series=s, void=CHECK_WORD)
                await _bet(db, fan, s, a, 60)
                if tournament:
                    t = uuid.uuid4()
                    await lh._insert(db, "tournaments", {"id": t})
                    await lh._insert(db, "tournament_matches", {
                        "tournament_id": t, "series_id": s, "status": "forfeit", "round": 1, "slot_idx": 0})
                await db.commit()
            async with sm() as db:
                changed = [await main._prune_stale_series(db) for _ in range(2)]
            return changed, await _purse(sm, fan), await _booked(sm, fan)

    changed, fan, booked = _run(go())
    assert changed == [1, 0]
    assert fan == (1000, 0, 0) and booked == 0


# -- part 1: the stakes ----------------------------------------------------------

async def _team(db, members, *, status="completed", winner_team=1, rc=None, **extra):
    sid = uuid.uuid4()
    slots = ("t1a", "t1b", "t2a", "t2b")
    row = {"id": sid, "status": status, "created_at": BASE}
    row.update({"%s_id" % s: p for s, p in zip(slots, members)})
    if status == "completed":
        row.update({"winner_team": winner_team, "completed_at": BASE + timedelta(hours=1),
                    "t1_series_wins": 2 if winner_team == 1 else 0,
                    "t2_series_wins": 2 if winner_team == 2 else 0})
    if rc is not None:
        row.update({"%s_rating_change" % s: (rc if s[1] == str(winner_team) else -rc) for s in slots})
    row.update(extra)
    await lh._insert(db, "team_series", row)
    return sid


async def _team_bet(db, pid, series, team, amount, *, kind=None, payout=None, odds=1.5):
    row = {"player_id": pid, "team_series_id": series, "bet_on_team": team, "amount": amount,
           "odds_multiplier": odds, "created_at": BASE}
    if kind is not None or payout is not None:
        row["settled_at"], row["payout"] = BASE + timedelta(hours=1), payout
        if kind is not None:
            row["settlement_kind"] = kind
    await lh._insert(db, "team_bets", row)
    await _ledger(db, pid, -amount, "team_bet_stake", series)


async def _reverse_team(sm, sid, reason="a test reversal"):
    async with sm() as db:
        return await main.admin_reverse_team_series(main._AdminReverseTeamSeriesReq(
            admin_steam_id="76561190000069999", series_id=str(sid), reason=reason), db=db)


async def _bettors(db, mode, series, a, b):
    """Five bettors who each had 1000 gold and nothing spent before their bet,
    as a settlement leaves them: won (100 at 1.5: 145 paid, 5 tax to the
    fighter), lost, still open, refunded while the series stood still, and
    settled before the kind was kept."""
    who = {
        "won": await _player(db, gold_earned=1145, gold_spent=100),
        "lost": await _player(db, gold_spent=40),
        "open": await _player(db, gold_spent=25),
        "refunded": await _player(db),
        "no_kind": await _player(db, gold_spent=70),
    }
    if mode == "1v1":
        put, win, lose = _bet, a, b
        paid, back = "bet_win", "refund_abandoned"
    else:
        put, win, lose = _team_bet, 1, 2
        paid, back = "team_bet_payout", "team_bet_refund"
    await put(db, who["won"], series, win, 100, kind="won", payout=145)
    await _ledger(db, who["won"], 145, paid, series)
    await put(db, who["lost"], series, lose, 40, kind="lost", payout=0)
    await put(db, who["open"], series, win, 25)
    await put(db, who["refunded"], series, win, 30, kind="refunded", payout=30)
    await _ledger(db, who["refunded"], 30, back, series)
    await put(db, who["no_kind"], series, lose, 70, payout=0)
    return who


@pytest.mark.parametrize("mode", ["1v1", "2v2"])
def test_pg_every_bettor_is_where_he_was_before_the_series(admin_open, mode):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvbets") as (c, sm):
            async with sm() as db:
                a, b = await _player(db, gold_earned=1005), await _player(db)
                if mode == "1v1":
                    s = await _series(db, a, b, winner=a)
                    await _ledger(db, a, 5, "bet_tax", s)
                else:
                    s = await _team(db, [a, await _player(db), b, await _player(db)])
                    await _ledger(db, a, 5, "team_bet_tax", s)
                who = await _bettors(db, mode, s, a, b)
                await db.commit()
            press = _reverse if mode == "1v1" else _reverse_team
            answers, purses = [], []
            for _ in range(2):
                answers.append((await press(sm, s))["status"])
                purses.append({k: (await _purse(sm, p))[:2] for k, p in dict(who, fighter=a).items()})
            booked = {k: await _booked(sm, p) for k, p in who.items()}
            table, key = ("bets", "series_id") if mode == "1v1" else ("team_bets", "team_series_id")
            async with sm() as db:
                kinds = [tuple(r) for r in (await db.execute(text(
                    "SELECT settlement_kind, payout, amount, COUNT(*) FROM %s WHERE %s = :s"
                    " GROUP BY 1, 2, 3 ORDER BY amount" % (table, key)), {"s": s})).all()]
                record = (await db.execute(text(
                    "SELECT details FROM admin_actions WHERE target_series_id = :s"), {"s": s})).scalars().all()
                no_kind = (await db.execute(text(
                    "SELECT id FROM %s WHERE player_id = :p" % table), {"p": who["no_kind"]})).scalar()
            return answers, purses, booked, kinds, record, no_kind

    answers, purses, booked, kinds, record, no_kind = _run(go())
    assert answers[0] == "reversed" and answers[1] in ("already_invalidated", "noop")
    assert purses[0] == {"won": (1000, 0), "lost": (1000, 0), "open": (1000, 0), "refunded": (1000, 0),
                         "no_kind": (1000, 70), "fighter": (1000, 0)}
    assert purses[1] == purses[0]
    # the ledger says the same as the balance
    assert booked == {"won": 0, "lost": 0, "open": 0, "refunded": 0, "no_kind": -70}
    assert kinds == [("refunded", 25, 25, 1), ("refunded", 30, 30, 1), ("refunded", 40, 40, 1),
                     (None, 0, 70, 1), ("refunded", 100, 100, 1)]
    assert len(record) == 1
    assert record[0]["stakes_returned"] == 2 and record[0]["bets_without_kind"] == [no_kind]


@pytest.mark.parametrize("second", ["1v1", "2v2"])
def test_pg_two_reversals_with_the_same_bettors_at_once_do_not_wait_for_each_other(
        admin_open, monkeypatch, second):
    """x won on the first series and lost on the second, y the other way
    round. Each reversal takes payouts back and then gives stakes back; both
    are held between the two passes until the other one is there too, or three
    seconds went by. Without one lock pass before the first write each would
    hold the bettor the other one needs."""
    cf_pg.require_live_pg()
    real = main._return_settled_stakes
    there = []

    async def _meet(*args, **kw):
        there.append(1)
        for _ in range(60):
            if len(there) >= 2:
                break
            await asyncio.sleep(0.05)
        return await real(*args, **kw)
    monkeypatch.setattr(main, "_return_settled_stakes", _meet)

    async def go():
        async with cf_pg.case("rvshared") as (c, sm):
            async with sm() as db:
                f = [await _player(db) for _ in range(6)]
                x, y = [await _player(db, gold_earned=1150, gold_spent=140) for _ in range(2)]
                one = await _series(db, f[0], f[1], winner=f[0])
                await _bet(db, x, one, f[0], 100, kind="won", payout=150)
                await _ledger(db, x, 150, "bet_win", one)
                await _bet(db, y, one, f[1], 40, kind="lost", payout=0)
                if second == "1v1":
                    two = await _series(db, f[2], f[3], winner=f[2])
                    await _bet(db, y, two, f[2], 100, kind="won", payout=150)
                    await _ledger(db, y, 150, "bet_win", two)
                    await _bet(db, x, two, f[3], 40, kind="lost", payout=0)
                else:
                    two = await _team(db, f[2:])
                    await _team_bet(db, y, two, 1, 100, kind="won", payout=150)
                    await _ledger(db, y, 150, "team_bet_payout", two)
                    await _team_bet(db, x, two, 2, 40, kind="lost", payout=0)
                await db.commit()
            other = _reverse if second == "1v1" else _reverse_team
            got = await asyncio.gather(_reverse(sm, one), other(sm, two), return_exceptions=True)
            return got, await _purse(sm, x), await _purse(sm, y)

    got, px, py = _run(go())
    assert [g if isinstance(g, Exception) else g["status"] for g in got] == ["reversed", "reversed"]
    assert px == (1000, 0, 0) and py == (1000, 0, 0)


@pytest.mark.parametrize("mode", ["1v1", "1v1_open", "2v2"])
def test_pg_a_stake_the_balance_cannot_cover_ends_the_reversal_with_nothing_moved(admin_open, mode):
    """The admin reads whose stake it is and why, and nothing has moved. The bet
    of the bettor who cannot cover it is a lost one, or one that is still open."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvcover") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                fan = await _player(db, gold_earned=1150, gold_spent=100)
                poor = await _player(db, gold_spent=10, display_name="Short Of Spent")
                if mode != "2v2":
                    s = await _series(db, a, b, winner=a)
                    await _bet(db, fan, s, a, 100, kind="won", payout=150)
                    await _ledger(db, fan, 150, "bet_win", s)
                    if mode == "1v1":
                        await _bet(db, poor, s, b, 40, kind="lost", payout=0)
                    else:
                        await _bet(db, poor, s, b, 40)
                else:
                    s = await _team(db, [a, await _player(db), b, await _player(db)])
                    await _team_bet(db, fan, s, 1, 100, kind="won", payout=150)
                    await _ledger(db, fan, 150, "team_bet_payout", s)
                    await _team_bet(db, poor, s, 2, 40, kind="lost", payout=0)
                await db.commit()
            with pytest.raises(main.HTTPException) as said:
                await (_reverse_team if mode == "2v2" else _reverse)(sm, s)
            assert said.value.status_code == 409
            assert said.value.detail == (
                "Nothing was reversed. A stake of 40 gold cannot go back to Short Of Spent: their account has "
                "less than that booked as spent. Have that account looked at, then reverse the series again.")
            table = "team_series" if mode == "2v2" else "ranked_series"
            void = (await _one(sm, "SELECT invalidated_at FROM %s WHERE id = :s" % table, s=s))[0]
            return void, await _purse(sm, fan), await _purse(sm, poor), await _booked(sm, fan)

    void, fan, poor, booked = _run(go())
    assert void is None
    assert fan == (1150, 100, 0) and poor == (1000, 10, 0) and booked == 50


def test_pg_a_stake_that_came_back_is_no_income(admin_open):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvpie") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                fan = await _player(db, gold_spent=40)
                s = await _series(db, a, b, winner=a)
                await _bet(db, fan, s, b, 40, kind="lost", payout=0)
                await _ledger(db, fan, 7, "level_reward", "level-5")
                # the word for level gold that went back is no source, whatever stands beside it
                await _ledger(db, fan, 3, "level_reward_reversal", "level-5")
                await db.commit()
                steam = (await db.execute(text("SELECT steam_id FROM players WHERE id = :i"), {"i": fan})).scalar()
            assert (await _reverse(sm, s))["status"] == "reversed"
            async with sm() as db:
                got = await main.get_gold_sources(steam, db=db)
            return got.buckets, got.amounts, await _purse(sm, fan)

    buckets, amounts, purse = _run(go())
    assert (buckets, amounts) == (["level_ups"], [7])
    assert purse == (1000, 0, 0)


# -- part 4: what each 2v2 game paid ---------------------------------------------

_STANDING = ("SELECT gold_earned, gold_spent, team_gold_earned, total_xp, team_xp_earned"
             "  FROM players WHERE id = :i")


async def _play_team(sm, room, sid, steams, *, winner_team=1):
    answer, exc, lines = await lh._submit(sm, main.submit_team_match, lh._report_2v2(
        sid, room, roster=tuple(steams), winner_team=winner_team))
    assert exc is None, (exc, lines)
    return answer


def test_pg_a_reversed_2v2_series_leaves_no_xp_and_no_gold_of_its_games(admin_open, opened):
    """A 2-0 through the real handler, then the reversal: every member stands
    where he stood before the first game. The winners' first game crosses into
    level 5 (100 gold), which goes back too. All four hold Rising Star before: the
    series lifts the winners over 1700, and a reversal leaves an achievement and
    its gold (main._REVERSAL_LEAVES_BOTH)."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvteam") as (c, sm):
            people = await _registered(sm, 4)
            ids = [i for _s, i in people]
            steams = [s for s, _i in people]
            async with sm() as db:
                # level 5 starts at 2,819 XP (100 + 282 + 519 + 800 + 1,118);
                # 1,969 is 850 below it, a won game pays 1,350, a lost one 900
                await db.execute(text("UPDATE players SET total_xp = 1969, gold_earned = 500"
                                      " WHERE id = ANY(:ids)"), {"ids": ids})
                await db.execute(text("INSERT INTO player_achievements (player_id, achievement_key, unlocked_at)"
                                      " SELECT id, 'rising_star', NOW() FROM players WHERE id = ANY(:ids)"),
                                 {"ids": ids})
                await db.commit()
            before = [tuple(await _one(sm, _STANDING, i=i)) for i in ids]
            series = await lh._team_series(sm, dict(people), "team_rvteam", roster=tuple(steams))
            for g in (1, 2):
                await _play_team(sm, "team_rvteam_00000%d_r%d" % (g, g), series, steams)
            played = [tuple(await _one(sm, _STANDING, i=i)) for i in ids]
            paid = (await _one(sm, "SELECT COALESCE(SUM(amount) FILTER (WHERE reason = 'level_reward'), 0),"
                                   " COALESCE(SUM(amount) FILTER (WHERE reason = 'team_xp'), 0),"
                                   " COALESCE(SUM(amount) FILTER (WHERE reason LIKE 'achievement%'), 0)"
                                   "  FROM gold_transactions WHERE player_id = :i", i=ids[0]))
            answers = [(await _reverse_team(sm, series))["status"] for _ in range(2)]
            after = [tuple(await _one(sm, _STANDING, i=i)) for i in ids]
            booked = [await _booked(sm, i) for i in ids]
            return before, played, tuple(paid), answers, after, booked

    before, played, paid, answers, after, booked = _run(go())
    assert before == [(500, 0, 0, 1969, 0)] * 4
    # a control: the games did pay, and the winner did cross a border
    assert played[0][3] == 1969 + 2700 and played[0][4] == 2700 and played[2][4] == 1800
    assert paid == (100, 27, 0)
    assert answers == ["reversed", "noop"]
    assert after == before
    assert booked == [0, 0, 0, 0]


async def _void_team(sm, sid):
    async with sm() as db:
        return await main.admin_resolve_team_series(
            str(sid), action="void", winner_team=None, x_internal_key=None,
            admin_steam_id="76561190000069999", hmac_signature="x", db=db)


async def _listed(sm, sid):
    async with sm() as db:
        got = await main.admin_recent_series(admin_steam_id="76561190000069999", hmac_signature="x",
                                             limit=30, db=db)
    return next(e["status"] for e in got["series"] if e["series_id"] == str(sid))


def test_pg_a_voided_2v2_series_gives_back_what_its_game_paid_once(admin_open, opened):
    """One game through the real handler, then the staff void: the players keep
    what the game paid, and the panel still offers the reversal. The reversal
    puts every member back to where he stood, moves no rating, and a second
    press finds nothing. The game then carries the reversal's word, with the
    time of the void."""
    cf_pg.require_live_pg()
    rating = "SELECT rating, completed_series FROM glicko_ratings_2v2 WHERE player_id = :i"
    stamp = "SELECT invalidated_at, invalidation_reason FROM team_matches WHERE series_id = :s"

    async def go():
        async with cf_pg.case("rvvoid") as (c, sm):
            people = await _registered(sm, 4)
            ids, steams = [i for _s, i in people], [s for s, _i in people]
            async with sm() as db:
                await db.execute(text("UPDATE players SET total_xp = 1969, gold_earned = 500"
                                      " WHERE id = ANY(:ids)"), {"ids": ids})
                await db.commit()
            before = [tuple(await _one(sm, _STANDING, i=i)) for i in ids]
            series = await lh._team_series(sm, dict(people), "team_rvvoid", roster=tuple(steams))
            await _play_team(sm, "team_rvvoid_000001_r1", series, steams)
            async with sm() as db:
                await db.execute(text("DELETE FROM glicko_ratings_2v2 WHERE player_id = ANY(:ids)"), {"ids": ids})
                await lh._insert(db, "glicko_ratings_2v2", {
                    "player_id": ids[0], "rating": 1520.0, "rating_deviation": 90.0, "volatility": 0.06,
                    "completed_series": 3})
                # a planted rating change must not be read on a series that never ended
                await db.execute(text("UPDATE team_series SET t1a_rating_change = 20 WHERE id = :s"), {"s": series})
                await db.commit()
            played = [tuple(await _one(sm, _STANDING, i=i)) for i in ids]
            listed = [await _listed(sm, series)]
            voided = (await _void_team(sm, series))["status"]
            kept = [tuple(await _one(sm, _STANDING, i=i)) for i in ids]
            listed.append(await _listed(sm, series))
            stamps = [tuple(await _one(sm, stamp, s=series))]
            answers = [await _reverse_team(sm, series) for _ in range(2)]
            stamps.append(tuple(await _one(sm, stamp, s=series)))
            listed.append(await _listed(sm, series))
            after = [tuple(await _one(sm, _STANDING, i=i)) for i in ids]
            details = (await _one(sm, "SELECT details FROM admin_actions WHERE target_series_id = :s"
                                      " AND action = 'reverse_team_series'", s=series))[0]
            return (before, played, voided, kept, answers, after, listed, [await _booked(sm, i) for i in ids],
                    tuple(await _one(sm, rating, i=ids[0])), details, stamps)

    before, played, voided, kept, answers, after, listed, booked, rated, details, stamps = _run(go())
    assert stamps[0][0] is not None and stamps[0][1] == "admin_void", stamps
    assert stamps[1] == (stamps[0][0], "admin_reverse"), stamps
    # a control: the game did pay, and the winner did cross the border of level 5
    assert played[0][3:] == (1969 + 1350, 1350) and played[2][3:] == (1969 + 900, 900)
    assert played[0][0] >= 600
    assert voided == "voided" and kept == played
    assert [a["status"] for a in answers] == ["reversed", "noop"]
    assert answers[0]["game_xp_reversed"] == 2 * (1350 + 900) and answers[0]["rating_reversed"] is False
    assert after == before and booked == [0, 0, 0, 0]
    assert (float(rated[0]), rated[1]) == (1520.0, 3)
    assert listed == ["active", "completed", "cancelled"]
    assert modlog.sentence("reverse_team_series", details) == (
        "Took back what the games of a voided 2v2 series had paid. Not taken back: "
        "achievements and their gold, title ladder rungs and best runs.")


@pytest.mark.parametrize("played", [True, False], ids=["with_a_played_game", "before_any_game"])
def test_pg_the_void_says_what_stays_and_what_takes_it_back(admin_open, played):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvstays") as (c, sm):
            async with sm() as db:
                members = [await _player(db, total_xp=700) for _ in range(4)]
                pay = {} if not played else {
                    "t1a_xp_earned": 1350, "t1b_xp_earned": 1350, "t2a_xp_earned": 900, "t2b_xp_earned": 900,
                    "t1a_gold_earned": 14, "t1b_gold_earned": 13, "t2a_gold_earned": 9, "t2b_gold_earned": 9}
                s = await _team(db, members, status="active", **pay)
                await db.commit()
            answer = await _void_team(sm, s)
            details = (await _one(sm, "SELECT details FROM admin_actions WHERE target_series_id = :s", s=s))[0]
            return answer, details

    answer, details = _run(go())
    xp, gold = (4500, 45) if played else (0, 0)
    assert answer["status"] == "voided" and answer["ladder_credits_left"] == 0
    assert (answer["game_xp_left"], answer["game_gold_left"]) == (xp, gold)
    assert (details["game_xp_left"], details["game_gold_left"]) == (xp, gold)
    said = modlog.sentence("resolve_team_series", details)
    if played:
        assert "4500 XP and 45 gold" in answer["note"] and "Admin tab, Recent Ranked Series, Reverse" in answer["note"]
        assert "takes nothing" not in answer["note"]      # open stakes and title counts do go back with a void
        assert said == ("Voided a 2v2 series with no result. The players keep what its games paid"
                        " (4500 XP, 45 gold) until the series is reversed.")
    else:
        assert answer["note"] == "No game of this series had paid anything."
        assert said == "Voided a 2v2 series with no result."
    # a record from before this said nothing about pay, and is read as it was
    assert modlog.sentence("resolve_team_series", {"action": "void", "winner_team": None}) == (
        "Voided a 2v2 series with no result.")


def test_pg_a_series_that_waits_for_reverse_stands_first_whatever_its_age(admin_open):
    """The panel asks for a number of rows and takes a series back by its row.
    So the newest that wait, up to half of the list, stand before the others
    whatever their age. A void from before the marks (the 2v2 record does not
    say what stayed, no flag names the 1v1 series) is listed as cancelled, and
    a series that is valid again as any other."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvfirst") as (c, sm):
            async with sm() as db:
                members = [await _player(db, total_xp=700) for _ in range(4)]
                a, b = members[:2]
                pay = {"%s_xp_earned" % seat: 100 for seat in ("t1a", "t1b", "t2a", "t2b")}
                day = [BASE + timedelta(days=n) for n in range(10)]
                ids = {
                    "valid_again": await _checked(db, a, b, valid=True, at=BASE - timedelta(days=1)),
                    "checked_long_ago": await _checked(db, a, b, mark=False, at=day[0]),
                    "checked": await _checked(db, a, b, at=day[1]),
                    "voided": await _team(db, members, status="active", created_at=day[2], **pay),
                    "voided_long_ago": await _team(db, members, status="cancelled", created_at=day[3],
                                                   invalidation_reason="admin_void", **pay),
                    "ran_out": await _team(db, members, status="cancelled", created_at=day[4]),
                }
                for n in range(5, 10):
                    ids["day_%d" % n] = await _series(db, a, b, winner=a, at=day[n])
                await db.commit()
            await _void_team(sm, ids["voided"])
            name, out = {str(v): k for k, v in ids.items()}, {}
            for limit in (4, 2, 30):
                async with sm() as db:
                    got = await main.admin_recent_series(admin_steam_id="76561190000069999", hmac_signature="x",
                                                         limit=limit, db=db)
                out[limit] = [(name[e["series_id"]], e["status"], e["pay_left"]) for e in got["series"]]
            return out

    out = _run(go())
    voided, checked = ("voided", "completed", True), ("checked", "completed", False)
    newest = [("day_%d" % n, "completed", False) for n in (9, 8, 7, 6, 5)]
    assert out[4] == [voided, checked] + newest[:2]
    assert out[2] == [voided, newest[0]]                  # half of the list, so the newest has its place
    assert out[30] == [voided, checked] + newest + [
        ("ran_out", "cancelled", False), ("voided_long_ago", "cancelled", False),
        ("checked_long_ago", "cancelled", False), ("valid_again", "completed", False)]


async def _review(sm, sid, verdict):
    """Staff closes the one flag of a series. True: the route asks for a repair by hand."""
    flag = (await _one(sm, "SELECT id FROM flagged_matches WHERE series_id = :s", s=sid))[0]
    async with sm() as db:
        return (await main.admin_review_flag(main._AdminReviewFlagReq(
            admin_steam_id="76561190000069999", flag_id=str(flag), review_action=verdict,
            evidence_revision=1, signature_version=3), db=db))["restoration_required"]


def test_pg_a_flag_closed_as_a_false_positive_asks_for_no_reversal(admin_open):
    """Staff closes the flag of a series that waits. As a false positive the void
    was wrong and a person puts the series right, so neither the list nor the
    flag's line asks for its reversal, until a later flag does. As a confirmed one
    it waits as before."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvverdict") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                ids = {name: await _checked(db, a, b, at=BASE + timedelta(days=n)) for n, name in enumerate(
                    ("not_reviewed", "false_positive", "voided_again_since", "confirmed"))}
                ids["newest"] = await _series(db, a, b, winner=a, at=BASE + timedelta(days=9))
                await db.commit()
            by_hand = [await _review(sm, ids[name], verdict) for name, verdict in (
                ("false_positive", "false_positive"), ("voided_again_since", "false_positive"),
                ("confirmed", "confirmed_cheat"))]
            async with sm() as db:
                await _flagged(db, a, b, ids["voided_again_since"], at=BASE + timedelta(days=5))
                await db.commit()
            async with sm() as db:
                got = await main.admin_recent_series(admin_steam_id="76561190000069999", hmac_signature="x",
                                                     limit=30, db=db)
            name = {str(v): k for k, v in ids.items()}
            asks = {k: ["until staff" in ln for ln in await _flag_lines(sm, v)] for k, v in ids.items()}
            return by_hand, [(name[e["series_id"]], e["status"]) for e in got["series"]], asks

    by_hand, listed, asks = _run(go())
    assert by_hand == [True, True, False]
    assert listed == [("confirmed", "completed"), ("voided_again_since", "completed"),
                      ("not_reviewed", "completed"), ("newest", "completed"), ("false_positive", "cancelled")]
    assert asks == {"not_reviewed": [True], "false_positive": [False], "voided_again_since": [False, True],
                    "confirmed": [True], "newest": []}


# A cancelled 2v2 series, each seat's XP from its games, and the answers to three
# presses at once: only a staff void that nobody has taken back yet gives back.
CANCELLED_2V2 = {
    "a_staff_void": ("admin_void", None, 100, ["noop", "noop", "reversed"]),
    "a_staff_void_before_any_game": ("admin_void", None, 0, ["noop"] * 3),
    "ended_by_a_ban": ("member_banned", BASE, 100, ["noop"] * 3),
    "set_aside_by_a_new_queue": ("superseded_requeue", None, 100, ["noop"] * 3),
    "reversed_before_with_the_voids_word_as_reason": ("admin_void", BASE, 100, ["noop"] * 3),
}


@pytest.mark.parametrize("case", sorted(CANCELLED_2V2))
def test_pg_which_cancelled_2v2_series_still_gives_back(admin_open, case):
    cf_pg.require_live_pg()
    reason, stamped, xp, want = CANCELLED_2V2[case]

    async def go():
        async with cf_pg.case("rvcanc") as (c, sm):
            async with sm() as db:
                members = [await _player(db, total_xp=700, team_xp_earned=xp) for _ in range(4)]
                extra = {"%s_xp_earned" % seat: xp for seat in ("t1a", "t1b", "t2a", "t2b")}
                if stamped is not None:
                    extra["invalidated_at"] = stamped
                s = await _team(db, members, status="cancelled", invalidation_reason=reason, **extra)
                await db.commit()
            got = await asyncio.gather(*[_reverse_team(sm, s, reason="admin_void") for _ in range(3)])
            return sorted(g["status"] for g in got), [(await _purse(sm, m))[2] for m in members]

    statuses, left = _run(go())
    assert statuses == want
    assert left == [700 - (xp if "reversed" in want else 0)] * 4


@pytest.mark.parametrize("later_xp, kept", [(0, 0), (5000, 100)], ids=["falls_back", "stays_above"])
def test_pg_a_level_reward_goes_back_only_for_a_border_that_is_uncrossed(admin_open, later_xp, kept):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvlevel") as (c, sm):
            async with sm() as db:
                # the seat earned 1,350 in the series' one game, from 1,969 to
                # 3,319: over the border of level 5 at 2,819; later XP keeps
                # one of them above it
                me = await _player(db, gold_earned=1000 + 14 + 100, team_gold_earned=14,
                                   total_xp=1969 + 1350 + later_xp, team_xp_earned=1350)
                rest = [await _player(db) for _ in range(3)]
                s = await _team(db, [me] + rest, t1a_xp_earned=1350)
                g = uuid.uuid4()
                await lh._insert(db, "team_matches", {
                    "id": g, "series_id": s, "t1a_id": me, "t1b_id": rest[0], "t2a_id": rest[1],
                    "t2b_id": rest[2], "winner_team": 1, "photon_room_id": "rv-%s" % g})
                await _ledger(db, me, 14, "team_xp", g)
                await _ledger(db, me, 100, "level_reward", g)
                # a second reward they hold: one border is fallen under, so one goes back
                await _ledger(db, me, 100, "level_reward", uuid.uuid4())
                await db.commit()
            assert (await _reverse_team(sm, s))["status"] == "reversed"
            return tuple(await _one(sm, _STANDING, i=me))

    assert _run(go()) == (1000 + kept, 0, 0, 1969 + later_xp, 0)


# -- part 8: the balance moves by what the ledger says -----------------------------

def test_pg_earned_gold_moves_by_exactly_the_ledgers_amount(admin_open):
    """Balances that no longer hold what is taken back: every step still moves
    them by the whole amount it books. 1v1: the series gold (40) and one
    game's XP gold (6) and level reward (100); 2v2: the series gold (50, which
    is also 2v2 gold)."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvfloor") as (c, sm):
            async with sm() as db:
                # 2,900 XP is level 5; the game's 100 take it below 2,819
                a = await _player(db, gold_earned=10, total_xp=2900)
                b = await _player(db, gold_earned=5)
                s = await _series(db, a, b, winner=a)
                g = await _game(db, a, b, winner=a, series=s, xp=(100, 0))
                await _ledger(db, a, 40, "series_win", s)
                await _ledger(db, a, 6, "xp", g)
                await _ledger(db, a, 100, "level_reward", g)
                m = [await _player(db, gold_earned=10, team_gold_earned=10) for _ in range(4)]
                t = await _team(db, m)
                await _ledger(db, m[0], 50, "team_series_win", t)
                await db.commit()
            assert (await _reverse(sm, s))["status"] == "reversed"
            assert (await _reverse_team(sm, t))["status"] == "reversed"
            return (await _purse(sm, a), await _booked(sm, a),
                    tuple(await _one(sm, _STANDING, i=m[0])), await _booked(sm, m[0]))

    one, booked_one, two, booked_two = _run(go())
    assert one == (10 - 146, 0, 2800) and booked_one == 0
    assert two == (10 - 50, 0, 10 - 50, 0, 0) and booked_two == 0


# -- the ledger is asked by reference ----------------------------------------------

def test_pg_the_index_of_495_answers_what_a_reversal_asks_the_ledger(admin_open):
    """A reversal asks the ledger for the rows of a game or a series while it holds the players' rows, so
    none of these questions may read the whole ledger. They are caught as the two routes send them, and
    each is planned as it was sent, over 24,000 other rows and with no planner switch set. Migration
    495's index leaves out the rows that name nothing; no question here can ask for such a row."""
    cf_pg.require_live_pg()
    with open(os.path.join(HERE, "..", "sql", "495_player_and_feed_indexes.sql"), encoding="utf-8") as fh:
        (build,) = re.findall(r"^CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_gold_tx_reference\n[^;]*",
                              fh.read(), re.M)
    asked = []

    def note(_conn, _cursor, statement, parameters, _context, _many):
        if statement.lstrip().startswith("SELECT") and "gold_transactions" in statement \
                and "reference_id =" in statement:
            asked.append((statement, parameters))

    async def go():
        async with cf_pg.case("rvledger") as (c, sm):
            async with sm() as db:
                _a, _b, s = await _finished(db)
                m = [await _player(db) for _ in range(4)]
                t = await _team(db, m)
                g = uuid.uuid4()
                await lh._insert(db, "team_matches", {
                    "id": g, "series_id": t, "t1a_id": m[0], "t1b_id": m[1], "t2a_id": m[2],
                    "t2b_id": m[3], "winner_team": 1, "photon_room_id": "rv-%s" % g})
                await _ledger(db, m[0], 14, "team_xp", g)
                await _ledger(db, m[0], 50, "team_series_win", t)
                await db.execute(text(
                    "INSERT INTO gold_transactions (player_id, amount, reason, reference_id, created_at)"
                    " SELECT p.id, 1, 'xp', CAST(gen_random_uuid() AS text), NOW()"
                    "   FROM players p, generate_series(1, 4000)"))
                await db.execute(text(build.replace(" CONCURRENTLY", "")))
                await db.commit()
            try:
                async with sm() as db:
                    await db.execute(text("ANALYZE gold_transactions"))
                    await db.commit()
                engine = sm.kw["bind"].sync_engine
                event.listen(engine, "before_cursor_execute", note)
                try:
                    assert (await _reverse(sm, s))["status"] == "reversed"
                    assert (await _reverse_team(sm, t))["status"] == "reversed"
                finally:
                    event.remove(engine, "before_cursor_execute", note)
                async with sm() as db:
                    raw = (await (await db.connection()).get_raw_connection()).driver_connection
                    return ["\n".join(r[0] for r in await raw.fetch("EXPLAIN " + q, *p)) for q, p in asked]
            finally:    # the schema is dropped only when it holds what its build left there
                async with sm() as db:
                    await db.execute(text("DROP INDEX idx_gold_tx_reference"))
                    await db.commit()

    plans = _run(go())
    # a game's rows and the series' rows, in each of the two routes
    assert len({q for q, _p in asked}) == 4, [q for q, _p in asked]
    for (q, _p), plan in zip(asked, plans):
        assert "idx_gold_tx_reference" in plan and "Seq Scan on gold_transactions" not in plan, (q, plan)


# -- part 7: what stays is said ----------------------------------------------------

LEAVES_BOTH = ["achievements and their gold", "opened card packs", "title ladder rungs and best runs",
               "rating uncertainty and the period's game count"]
LEAVES = {"1v1": LEAVES_BOTH + ["lifetime hit and block counters", "lifetime key counts", "disconnect counts",
                                "tournament brackets and prizes"],
          "2v2": LEAVES_BOTH + ["the 2v2 peak rating"]}


@pytest.mark.parametrize("mode", ["1v1", "2v2"])
def test_pg_the_answer_and_the_record_name_what_stays(admin_open, mode):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvsays") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                s = (await _series(db, a, b, winner=a) if mode == "1v1" else
                     await _team(db, [a, await _player(db), b, await _player(db)]))
                fan = await _player(db, gold_spent=40)
                await (_bet(db, fan, s, b, 40, kind="lost", payout=0) if mode == "1v1" else
                       _team_bet(db, fan, s, 2, 40, kind="lost", payout=0))
                await db.commit()
            got = await (_reverse if mode == "1v1" else _reverse_team)(sm, s)
            details = (await _one(sm, "SELECT details FROM admin_actions WHERE target_series_id = :s", s=s))[0]
            return got, details

    got, details = _run(go())
    assert got["status"] == "reversed"
    assert got["not_reversed"] == LEAVES[mode] and details["not_reversed"] == LEAVES[mode]
    assert got["stakes_returned"] == 1 and got["bets_without_kind"] == 0
    word = "reverse_series" if mode == "1v1" else "reverse_team_series"
    head = "Reversed a 1v1 series: 0 games voided" if mode == "1v1" else "Reversed a 2v2 series"
    assert modlog.sentence(word, details) == (
        head + ", 1 stake returned. Not taken back: " + ", ".join(LEAVES[mode]) + ".")


def test_an_old_records_sentence_is_as_it_was():
    assert modlog.sentence("reverse_team_series", {"reason": "x"}) == "Reversed a 2v2 series."
    assert modlog.sentence("reverse_series", {"matches_reversed": 2, "bets_refunded": 1}) == (
        "Reversed a 1v1 series: 2 games voided, 1 bet refunded.")
    assert modlog.sentence("reverse_series", {"matches_reversed": 1, "bets_without_kind": [7, 9]}) == (
        "Reversed a 1v1 series: 1 game voided. The stake of 2 old bets without a stored outcome was not moved;"
        " a person has to look at each.")


@pytest.mark.parametrize("small_win", [False, True], ids=["a_refund", "a_small_win"])
@pytest.mark.parametrize("mode", ["1v1", "2v2"])
def test_pg_the_stake_of_an_old_bet_without_an_outcome_is_not_moved(admin_open, mode, small_win):
    """A settled bet from before bets kept their outcome, whose payout is just
    its stake: the stake went back at the time, or the bet won at odds near 1.
    The bet does not say which. A reversal takes a win's payout back with all
    the others and gives no stake for either; the record says that much and
    asks for a look, and the bet itself stays as it is."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvoldbet") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                fan = await (_player(db, gold_earned=1040, gold_spent=40) if small_win else _player(db))
                if mode == "1v1":
                    s = await _series(db, a, b, winner=a)
                    await _bet(db, fan, s, a, 40, payout=40)
                else:
                    s = await _team(db, [a, await _player(db), b, await _player(db)])
                    await _team_bet(db, fan, s, 1, 40, payout=40)
                await _ledger(db, fan, 40, "refund_abandoned" if not small_win else
                              "bet_win" if mode == "1v1" else "team_bet_payout", s)
                await db.commit()
            got = await (_reverse if mode == "1v1" else _reverse_team)(sm, s)
            details = (await _one(sm, "SELECT details FROM admin_actions WHERE target_series_id = :s", s=s))[0]
            bet = await _one(sm, "SELECT payout, settlement_kind FROM %s WHERE player_id = :i"
                                 % ("bets" if mode == "1v1" else "team_bets"), i=fan)
            return got, details, await _purse(sm, fan), await _booked(sm, fan), tuple(bet)

    got, details, purse, booked, bet = _run(go())
    assert (got["status"], got["stakes_returned"], got["bets_without_kind"]) == ("reversed", 0, 1)
    assert (purse, booked) == (((1000, 40, 0), -40) if small_win else ((1000, 0, 0), 0)) and bet == (40, None)
    said = modlog.sentence("reverse_series" if mode == "1v1" else "reverse_team_series", details)
    assert (". The stake of 1 old bet without a stored outcome was not moved; a person has to look at it."
            " Not taken") in said


@pytest.mark.parametrize("mode", ["1v1", "2v2"])
def test_pg_a_reversal_says_how_many_ladder_credits_it_could_not_take_back(admin_open, mode):
    """Two claims of one game, made before a claim kept its amount: the ladder
    of games goes back by one, the gold ladder cannot and is counted in the
    answer and in the record."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvladder") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                if mode == "1v1":
                    s = await _series(db, a, b, winner=a)
                    g = await _game(db, a, b, winner=a, series=s)
                else:
                    seats = [a, await _player(db), b, await _player(db)]
                    s, g = await _team(db, seats), uuid.uuid4()
                    await lh._insert(db, "team_matches", dict(
                        zip(("t1a_id", "t1b_id", "t2a_id", "t2b_id"), seats), id=g, series_id=s,
                        winner_team=1, photon_room_id="rv-%s" % g))
                for pid, line, games in ((a, "gold_rush", 700), (b, "clown", 5)):
                    await lh._insert(db, "title_ladder_credits", {
                        "player_id": pid, "reference_id": str(g), "line": line, "mode": mode})
                    await lh._insert(db, "title_ladder_progress", {
                        "player_id": pid, "line": line, "games": games, "tier": 1})
                await db.commit()
            got = await (_reverse if mode == "1v1" else _reverse_team)(sm, s)
            details = (await _one(sm, "SELECT details FROM admin_actions WHERE target_series_id = :s", s=s))[0]
            counts = [(await _one(sm, "SELECT games FROM title_ladder_progress WHERE player_id = :i", i=i))[0]
                      for i in (a, b)]
            return got, details, counts

    got, details, counts = _run(go())
    assert got["status"] == "reversed" and counts == [700, 4]
    assert got["ladder_credits_left"] == 1 and details["ladder_credits_left"] == 1
    said = modlog.sentence("reverse_series" if mode == "1v1" else "reverse_team_series", details)
    assert " 1 title ladder credit without a stored amount left as counted. Not taken back: " in said


def test_pg_a_reversal_reads_who_won_before_it_clears_the_winner(admin_open):
    """Claims made before per-game ids name the series and hold no amount: the
    winner's ladder of wins and the loser's of losses go back by one at the
    reversal, and only then has the series no winner."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvpast") as (c, sm):
            async with sm() as db:
                seats = [await _player(db) for _ in range(4)]
                s = await _team(db, seats)
                for pid, line in ((seats[0], "decent"), (seats[2], "idiot")):
                    await lh._insert(db, "title_ladder_credits", {
                        "player_id": pid, "reference_id": str(s), "line": line, "mode": "2v2"})
                    await lh._insert(db, "title_ladder_progress", {
                        "player_id": pid, "line": line, "games": 5, "tier": 1})
                await db.commit()
            got = await _reverse_team(sm, s)
            games = [(await _one(sm, "SELECT games FROM title_ladder_progress WHERE player_id = :i", i=i))[0]
                     for i in (seats[0], seats[2])]
            return got, games, tuple(await _one(
                sm, "SELECT status, winner_team FROM team_series WHERE id = :s", s=s))

    got, games, series = _run(go())
    assert got["status"] == "reversed" and got["ladder_credits_left"] == 0
    assert games == [4, 4] and series == ("cancelled", None)


@pytest.mark.parametrize("void, want", [(None, 2), (CHECK_WORD, 0)], ids=["standing", "voided_by_the_check"])
def test_pg_the_answer_counts_the_games_that_this_press_voided(admin_open, void, want):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvcount") as (c, sm):
            async with sm() as db:
                _a, _b, s = await _finished(db, void=void)
                await db.commit()
            got = await _reverse(sm, s)
            return got["status"], got["matches_reversed"], (await _one(
                sm, "SELECT details FROM admin_actions WHERE target_series_id = :s", s=s))[0]["matches_reversed"]

    assert _run(go()) == ("reversed", want, want)


# -- part 6: the graph and the peak ------------------------------------------------

async def _point(db, pid, rating, *, series=None, at=BASE):
    n = uuid.uuid4()
    await lh._insert(db, "rating_history", {
        "id": n, "player_id": pid, "rating": rating, "rating_deviation": 90.0, "volatility": 0.06,
        "period_end": at, "created_at": at})
    if series is not None:
        await db.execute(text("UPDATE rating_history SET series_id = :s WHERE id = :i"), {"s": series, "i": n})


async def _peak(sm, pid):
    return float((await _one(sm, "SELECT peak_rating FROM glicko_ratings WHERE player_id = :i", i=pid))[0])


async def _graph(sm, pid):
    async with sm() as db:
        return [p["rating"] for p in await main._rating_history_window(db, pid)]


def test_pg_a_reversed_series_leaves_the_graph_and_takes_its_own_peak_along(admin_open):
    """The winner's peak IS the reversed point (1520): it goes to the highest
    point that counts (1512). The loser's peak (1600, written by hand once) is
    no point of this series: it stays. Rows stay in the table."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvpeak") as (c, sm):
            async with sm() as db:
                a, b, s = await _finished(db)
                await _point(db, a, 1512.0, at=BASE - timedelta(days=2))
                await _point(db, a, 1500.0, at=BASE - timedelta(days=1), series=uuid.uuid4())
                await _point(db, a, 1520.0, at=BASE, series=s)
                await _point(db, b, 1500.0, at=BASE - timedelta(days=1))
                await _point(db, b, 1480.0, at=BASE, series=s)
                await db.execute(text("UPDATE glicko_ratings SET peak_rating = 1600 WHERE player_id = :p"), {"p": b})
                await db.commit()
            before = await _graph(sm, a), await _graph(sm, b), await _peak(sm, a)
            got = await _reverse(sm, s)
            rows = (await _one(sm, "SELECT COUNT(*), COUNT(reversed_at) FROM rating_history"))
            return before, got, await _graph(sm, a), await _graph(sm, b), await _peak(sm, a), await _peak(sm, b), rows

    before, got, graph_a, graph_b, peak_a, peak_b, rows = _run(go())
    assert before == ([1512, 1500, 1520], [1500, 1480], 1520.0)
    assert graph_a == [1512, 1500] and graph_b == [1500]
    assert (peak_a, peak_b) == (1512.0, 1600.0)
    assert (got["rating_points_marked"], got["peaks_lowered"]) == (2, 1)
    assert tuple(rows) == (5, 2)


@pytest.mark.parametrize("today, points, want", [
    # won 20 to 1520, then up to 1560 by a later series: the peak is that one's
    (1560.0, (1500.0, 1560.0), 1560.0),
    # the reversed point was the peak, today's rating less the 20 is above every point left
    (1520.0, (1490.0,), 1500.0),
    # the series was his only one: no point counts, the peak is today's rating
    (1520.0, (), 1500.0)], ids=["another_series_peak", "never_below_today", "no_point_left"])
def test_pg_the_peak_after_a_reversal(admin_open, today, points, want):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvpeaks") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                await _rating(db, a, today, peak=max((1520.0, *points)))
                await _rating(db, b, 1480.0)
                s = await _series(db, a, b, winner=a, rc=20.0)
                await _point(db, a, 1520.0, series=s)
                for k, r in enumerate(points):
                    await _point(db, a, r, at=BASE + timedelta(days=k + 1))
                await db.commit()
            await _reverse(sm, s)
            return await _elo(sm, a), await _peak(sm, a)

    assert _run(go()) == (today - 20.0, want)


def test_pg_a_series_the_real_route_finished_is_marked_whole(opened, admin_open):
    """A reported 2-0 through the real handler: its two points carry the series,
    so the reversal finds both, and both players are where they began: rating
    1500, an empty graph, no peak above it."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvgraph") as (c, sm):
            (sa, a), (sb, b) = await _registered(sm, 2)
            for k in (1, 2):
                await _play(sm, "ranked_rvgraph_00000%d_r%d" % (k, k), sa, sb)
            s = await lh._ranked_series_id(sm, {sa: a, sb: b}, sa, sb)
            drawn = len(await _graph(sm, a)), len(await _graph(sm, b)), await _elo(sm, a) > 1500.0
            got = await _reverse(sm, s)
            return (drawn, got["rating_points_marked"], await _graph(sm, a), await _graph(sm, b),
                    abs(await _elo(sm, a) - 1500.0), abs(await _peak(sm, a) - await _elo(sm, a)))

    drawn, marked, graph_a, graph_b, off, over = _run(go())
    assert drawn == (1, 1, True) and marked == 2
    assert graph_a == [] and graph_b == []
    assert off <= 0.05 and over == 0.0      # the change is stored to one decimal


def test_pg_a_running_series_marks_no_point(admin_open):
    """The other side: no rating moved, so no point and no peak is touched."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvnopoint") as (c, sm):
            async with sm() as db:
                a, b = await _player(db), await _player(db)
                await _rating(db, a, 1520.0)
                await _rating(db, b, 1480.0)
                s = await _series(db, a, b, status="active", score=(1, 0))
                await _point(db, a, 1520.0)
                await db.commit()
            got = await _reverse(sm, s)
            return got["rating_points_marked"], got["peaks_lowered"], await _graph(sm, a), await _peak(sm, a)

    assert _run(go()) == (0, 0, [1520], 1520.0)


# -- a voided series in what counts finished ones (REVERSALS 5) ----------------

@pytest.mark.parametrize("mode", ["1v1", "2v2"])
@pytest.mark.parametrize("void, want", [(None, "won"), (CHECK_WORD, "refunded")])
def test_pg_an_old_bet_on_a_voided_series_reads_as_given_back(void, want, mode):
    """A bet without a stored outcome, paid exactly what was staked: a win at
    even odds if the series stands, a stake given back if it was voided."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvbetlist") as (c, sm):
            async with sm() as db:
                a, b, x, y, bettor = [await _player(db) for _ in range(5)]
                if mode == "1v1":
                    s = await _series(db, a, b, winner=a, void=void)
                    await _bet(db, bettor, s, a, 40, payout=40, odds=1.0)
                else:
                    off = {"invalidated_at": BASE, "invalidation_reason": void} if void else {}
                    s = await _team(db, (a, b, x, y), **off)
                    await _team_bet(db, bettor, s, 1, 40, payout=40, odds=1.0)
                await db.commit()
            steam = (await _one(sm, "SELECT steam_id FROM players WHERE id = :p", p=bettor))[0]
            async with sm() as db:
                return await main.get_player_bets(steam_id=steam, limit=20, db=db)

    assert [bet["state"] for bet in _run(go())["bets"]] == [want]


def test_pg_the_2v2_rebuild_leaves_a_voided_series_out(monkeypatch):
    cf_pg.require_live_pg()
    monkeypatch.setenv("API_SECRET_KEY", "reversal-key")

    async def go():
        async with cf_pg.case("rvrebuild") as (c, sm):
            async with sm() as db:
                four = [await _player(db) for _ in range(4)]
                await _team(db, four, winner_team=1)
                await _team(db, four, winner_team=2, invalidated_at=BASE + timedelta(days=1),
                            invalidation_reason=CHECK_WORD)
                await db.commit()
            async with sm() as db:
                said = await main.admin_rebuild_team_glicko(x_internal_key="reversal-key", db=db)
            async with sm() as db:
                rows = (await db.execute(text(
                    "SELECT player_id, rating, completed_series FROM glicko_ratings_2v2"))).all()
            return four, said, {r[0]: (float(r[1]), r[2]) for r in rows}

    four, said, rows = _run(go())
    assert (said["status"], said["series_replayed"], said["players_written"]) == ("rebuilt", 1, 4)
    assert [rows[p][1] for p in four] == [1, 1, 1, 1]
    assert rows[four[0]][0] == rows[four[1]][0] > 1500 > rows[four[2]][0] == rows[four[3]][0]


# -- a 1v1 series gives its level rewards back once, for all its games together ------

# The border of level 5 lies at 2,819 XP and pays 100. The player began the
# series at 2,700. For each game: XP, the reward it paid, and what became of it
# before the reversal: None = it stands; "left" = the check voided it and took
# its XP and gold back but not the reward, because the player still stood above
# the border; "taken" = the check took the reward back too, under the word of the
# time before REVERSALS 4b; "taken_now" = the same under today's word.
LEVEL_CASES = {
    "the_first_game_crossed": (((200, 100, None), (300, 0, None)), 0, 0),
    "the_second_game_crossed": (((100, 0, None), (300, 100, None)), 0, 0),
    "later_xp_keeps_the_player_above": (((200, 100, None), (300, 0, None)), 5000, 100),
    "the_check_had_left_the_reward": (((200, 100, "left"), (300, 0, None)), 0, 0),
    "the_check_had_taken_the_reward": (((200, 100, "taken"), (100, 0, None)), 0, 0),
    "the_check_took_it_under_todays_word": (((200, 100, "taken_now"), (100, 0, None)), 0, 0),
    "the_check_voided_both_games": (((200, 100, "left"), (300, 0, "left")), 0, 0),
}


@pytest.mark.parametrize("case", sorted(LEVEL_CASES))
def test_pg_a_1v1_series_gives_a_level_reward_back_once(admin_open, case):
    cf_pg.require_live_pg()
    games, later, kept = LEVEL_CASES[case]

    async def go():
        async with cf_pg.case("rvlevels") as (c, sm):
            async with sm() as db:
                xp = 2700 + later + sum(g[0] for g in games if g[2] is None)
                # each game's XP paid 3 gold as well
                gold = 1000 + sum((g[1] if g[2] in (None, "left") else 0) + (3 if g[2] is None else 0) for g in games)
                a, b = await _player(db, gold_earned=gold, total_xp=xp), await _player(db)
                s = await _series(db, a, b, winner=a)
                for k, (gain, reward, fate) in enumerate(games):
                    g = await _game(db, a, b, winner=a, series=s, at=BASE + timedelta(minutes=10 * k),
                                    xp=(gain, 0), void=None if fate is None else CHECK_WORD)
                    await _ledger(db, a, 3, "xp", g)
                    if reward:
                        await _ledger(db, a, reward, "level_reward", g)
                    if fate is not None:
                        await _ledger(db, a, -3, "reversal", g)
                    if fate in ("taken", "taken_now"):
                        await _ledger(db, a, -reward, "reversal" if fate == "taken" else "level_reward_reversal", g)
                # a second reward they hold: one border is fallen under, so one goes back
                await _ledger(db, a, 100, "level_reward", uuid.uuid4())
                await db.commit()
            statuses = [(await _reverse(sm, s))["status"] for _ in range(2)]
            return statuses, await _purse(sm, a), await _booked(sm, a)

    statuses, purse, booked = _run(go())
    assert statuses == ["reversed", "already_invalidated"]
    assert purse == (1000 + kept, 0, 2700 + later)
    assert booked == 100 + kept           # the ledger moved by the same amount


# -- a settlement and a reversal that share their bettors ----------------------------

async def _someone_waits(sm):
    """Until one connection waits for a row that another one holds, at most
    five seconds; says whether it came to that."""
    for _ in range(100):
        if (await _one(sm, "SELECT COUNT(*) FROM pg_stat_activity"
                           " WHERE datname = current_database() AND wait_event_type = 'Lock'"))[0]:
            return True
        await asyncio.sleep(0.05)
    return False


@pytest.mark.parametrize("first", ["settlement", "reversal"])
def test_pg_a_settlement_and_a_reversal_with_the_same_bettors_both_end(admin_open, monkeypatch, first):
    """x and y (x's id sorts first) have a stake on a series that is settled
    now and on another one that is taken back now. Whoever starts first stands
    still with its first bettor in hand until the other one waits for a row.
    y's bet was placed first: a settlement that takes the bettors as the bets
    come holds y when it asks for x, while the reversal holds x and asks for y."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvsettle") as (c, sm):
            async with sm() as db:
                f = [await _player(db) for _ in range(4)]
                x, y = sorted([await _player(db, gold_spent=140) for _ in range(2)], key=str)
                settled = await _series(db, f[0], f[1], winner=f[0])
                for p in (y, x):
                    await _bet(db, p, settled, f[0], 100, odds=4.0)
                back = await _series(db, f[2], f[3], winner=f[2])
                for p in (y, x):
                    await _bet(db, p, back, f[3], 40, kind="lost", payout=0)
                await db.commit()
            there, met = asyncio.Event(), []

            async def _stand_still():
                there.set()
                met.append(await _someone_waits(sm))

            async def _settle():
                async with sm() as db:
                    await main._settle_series_bets(db, await db.get(main.RankedSeries, settled))
                    await db.commit()

            async def _take_back():
                async with sm() as db:
                    if first == "reversal":
                        plain = db.execute

                        async def _execute(stmt, params=None, *args, **kw):
                            got = await plain(stmt, params, *args, **kw)
                            if (not there.is_set() and isinstance(params, dict)
                                    and str(params.get("pid")) == str(x) and "FOR NO KEY UPDATE" in str(stmt)):
                                await _stand_still()
                            return got
                        db.execute = _execute
                    return (await main.admin_reverse_series(main._AdminReverseSeriesReq(
                        admin_steam_id="76561190000069999", series_id=str(back), reason="a test reversal"),
                        db=db))["status"]

            if first == "settlement":
                real = main._credit_bet_fighter_tax          # runs after each bettor's credit

                async def _credit(*args, **kw):
                    if not there.is_set():
                        await _stand_still()
                    return await real(*args, **kw)
                monkeypatch.setattr(main, "_credit_bet_fighter_tax", _credit)

            async def _second(job):
                await asyncio.wait_for(there.wait(), 20)
                return await job()
            one, two = (_settle, _take_back) if first == "settlement" else (_take_back, _settle)
            got = await asyncio.gather(one(), _second(two), return_exceptions=True)
            return got, met, await _purse(sm, x), await _purse(sm, y)

    got, met, px, py = _run(go())
    assert [repr(g)[:300] for g in got if isinstance(g, BaseException)] == []
    assert met == [True]                      # they did meet
    # 400 for the bet that won, and the 40 of the reversed series are back
    assert px == (1400, 100, 0) and py == (1400, 100, 0)


# -- a void and a report of the same series ------------------------------------------

def _stand_still_after(sm, db, there, met, *marks):
    """The session `db` stands still once, right after its first statement that
    holds every one of `marks`, until another connection waits for a row.
    `there` says it has come that far, `met` whether another one did wait."""
    plain = db.execute

    async def _execute(stmt, params=None, *args, **kw):
        got = await plain(stmt, params, *args, **kw)
        if not there.is_set() and all(m in str(stmt) for m in marks):
            there.set()
            met.append(await _someone_waits(sm))
        return got
    db.execute = _execute


async def _both(sm, one, two, *marks):
    """one(db), which stands still at `marks`, and two(db), which begins then:
    [both answers or exceptions], [whether the second waited for the first]."""
    there, met = asyncio.Event(), []

    async def _first():
        async with sm() as db:
            _stand_still_after(sm, db, there, met, *marks)
            return await one(db)

    async def _second():
        await asyncio.wait_for(there.wait(), 20)
        async with sm() as db:
            return await two(db)
    return await asyncio.gather(_first(), _second(), return_exceptions=True), met


@pytest.mark.parametrize("first", ["void", "report"])
def test_pg_a_1v1_void_and_a_report_of_its_series_follow_each_other(admin_open, opened, first):
    """The second game of a running series is reported while staff takes the
    series back. Both begin with the two fighters' rows, so the later one waits
    for the whole of the first. A report that came first goes back with its
    series; one that came second finds the series void and opens a new one."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvboth1v1") as (c, sm):
            (sa, a), (sb, b) = await _registered(sm, 2)
            async with sm() as db:
                await db.execute(text("UPDATE players SET gold_earned = 1000, total_xp = 700"
                                      " WHERE id IN (:a, :b)"), {"a": a, "b": b})
                await db.commit()
            booked = [await _booked(sm, i) for i in (a, b)]
            game = (await _play(sm, "ranked_rvboth_000001_r1", sa, sb)).match_id
            s = (await _one(sm, "SELECT series_id FROM matches WHERE id = :g", g=game))[0]

            async def _void(db):
                return await main.admin_reverse_series(main._AdminReverseSeriesReq(
                    admin_steam_id="76561190000069999", series_id=str(s), reason="a test reversal"), db=db)

            async def _report(db):
                return await lh._call(main.submit_match, lh._report_1v1(
                    "ranked_rvboth_000002_r2", a=sa, b=sb, a_wins=False), lh._FakeRequest(), db)
            jobs = (_void, _report) if first == "void" else (_report, _void)
            got, met = await _both(sm, *jobs, "FROM players WHERE id = :pid FOR NO KEY UPDATE")
            async with sm() as db:
                games = (await db.execute(text(
                    "SELECT series_id, invalidated_at IS NOT NULL AS void, p1_xp_gained, p2_xp_gained"
                    " FROM matches ORDER BY created_at, photon_room_id"))).all()
            purses = [await _purse(sm, i) for i in (a, b)]
            since = [await _booked(sm, i) - was for i, was in zip((a, b), booked)]
            return s, got if first == "void" else got[::-1], met, games, purses, since

    s, got, met, games, purses, since = _run(go())
    assert [repr(g)[:300] for g in got if isinstance(g, BaseException)] == []
    voided, (answer, exc, _lines) = got
    assert met == [True] and exc is None and answer.series_status == "active"
    assert voided["status"] == "reversed" and voided["matches_reversed"] == (1 if first == "void" else 2)
    assert [(g.series_id == s, g.void) for g in games] == [(True, True), (True, True) if first == "report" else
                                                           (False, False)]
    # whichever came first: the XP of the games that stand, and the gold that the ledger names
    stand = [g for g in games if not g.void]
    assert [p[2] for p in purses] == [700 + sum(g.p1_xp_gained for g in stand), 700 + sum(g.p2_xp_gained for g in stand)]
    assert [p[0] - p[1] for p in purses] == [1000 + n for n in since]


@pytest.mark.parametrize("first", ["void", "report"])
def test_pg_a_2v2_void_and_a_report_of_its_series_follow_each_other(admin_open, opened, first):
    """A game of a running 2v2 series is reported while staff voids the series.
    Both begin with the series' row, so the later one waits. A void that came
    second knows of the game's pay, and Reverse takes it back; a report that
    came second is refused, and nothing of it was paid."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvboth2v2") as (c, sm):
            people = await _registered(sm, 4)
            ids, steams = [i for _s, i in people], [s for s, _i in people]
            async with sm() as db:
                await db.execute(text("UPDATE players SET total_xp = 1969, gold_earned = 500"
                                      " WHERE id = ANY(:ids)"), {"ids": ids})
                await db.commit()
            series = await lh._team_series(sm, dict(people), "team_rvboth", roster=tuple(steams))

            async def standing():
                return [tuple(await _one(sm, _STANDING, i=i)) for i in ids]

            async def _void(db):
                return await main.admin_resolve_team_series(
                    str(series), action="void", winner_team=None, x_internal_key=None,
                    admin_steam_id="76561190000069999", hmac_signature="x", db=db)

            async def _report(db):
                return await lh._call(main.submit_team_match, lh._report_2v2(
                    series, "team_rvboth_000001_r1", roster=tuple(steams)), lh._FakeRequest(), db)
            before = await standing()
            jobs = (_void, _report) if first == "void" else (_report, _void)
            got, met = await _both(sm, *jobs, "FROM team_series WHERE id", "FOR UPDATE")
            kept = await standing()
            async with sm() as db:
                games = (await db.execute(text("SELECT invalidated_at IS NOT NULL FROM team_matches"
                                               " WHERE series_id = :s"), {"s": series})).scalars().all()
            back = (await _reverse_team(sm, series))["status"]
            return got if first == "void" else got[::-1], met, before, kept, games, back, await standing()

    got, met, before, kept, games, back, after = _run(go())
    assert [repr(g)[:300] for g in got if isinstance(g, BaseException)] == []
    voided, (_answer, exc, _lines) = got
    assert met == [True] and voided["status"] == "voided"
    gained = sum(k[3] - b[3] for k, b in zip(kept, before))          # total_xp
    assert voided["game_xp_left"] == gained
    if first == "report":
        assert exc is None and gained > 0 and games == [True] and back == "reversed"
    else:
        assert (exc.status_code, exc.detail) == (400, "team_series is cancelled")
        assert gained == 0 and games == [] and back == "noop"
    assert after == before


# -- a border is paid once, whichever game crossed it (REVERSALS 4b) -----------------

# The border of level 5 lies at 2,819 XP and pays 100; the player began the
# series at 2,700. XP of its first and second game, XP of a later game that
# stands, and which of the three crossed the border.
CROSSED_IN = {
    "game_1_of_2": (200, 300, 0, 0),
    "game_2_of_2": (100, 300, 0, 1),
    "a_later_game_that_stands": (50, 50, 100, 2),
}


@pytest.mark.parametrize("mode", ["1v1", "2v2"])
@pytest.mark.parametrize("case", sorted(CROSSED_IN))
def test_pg_a_border_is_paid_once_after_a_reversal_and_the_next_win(admin_open, case, mode):
    """The reversal takes the player under the border, so the reward goes back,
    whichever game paid it, under a word of its own. The next win crosses the
    border again and is paid by the report's own function: once in all."""
    cf_pg.require_live_pg()
    one, two, later, crossed = CROSSED_IN[case]

    async def go():
        async with cf_pg.case("rvborder") as (c, sm):
            async with sm() as db:
                me = await _player(db, gold_earned=1100, total_xp=2700 + one + two + later,
                                   team_xp_earned=one + two if mode == "2v2" else 0)
                foe = await _player(db)
                if mode == "1v1":
                    s = await _series(db, me, foe, winner=me)
                    games = [await _game(db, me, foe, winner=me, series=s, at=BASE + timedelta(minutes=10 * k),
                                         xp=(gain, 0)) for k, gain in enumerate((one, two))]
                else:
                    rest = [foe, await _player(db), await _player(db)]
                    s = await _team(db, [me] + rest, t1a_xp_earned=one + two)
                    games = [uuid.uuid4(), uuid.uuid4()]
                    for g in games:
                        await lh._insert(db, "team_matches", {
                            "id": g, "series_id": s, "t1a_id": me, "t1b_id": rest[0], "t2a_id": rest[1],
                            "t2b_id": rest[2], "winner_team": 1, "photon_room_id": "rv-%s" % g})
                games.append(await _game(db, me, foe, winner=me, at=BASE + timedelta(days=1), xp=(later, 0)))
                await _ledger(db, me, 100, "level_reward", games[crossed])
                await db.commit()
            said = (await (_reverse if mode == "1v1" else _reverse_team)(sm, s))["status"]
            taken = await _purse(sm, me)
            async with sm() as db:
                rows = (await db.execute(text(
                    "SELECT reason, amount, reference_id FROM gold_transactions WHERE player_id = :p ORDER BY id"),
                    {"p": me})).all()
                player = await db.get(main.Player, me)
                old = player.total_xp
                player.total_xp = old + 200
                await db.flush()
                await main._maybe_grant_level_rewards(db, player, old, str(uuid.uuid4()))
                await db.commit()
            return said, taken, [tuple(r) for r in rows], (str(games[crossed]), str(s)), await _purse(sm, me), \
                await _booked(sm, me)

    said, taken, rows, (paid_by, series), purse, booked = _run(go())
    assert said == "reversed"
    assert taken == (1000, 0, 2700 + later)
    assert rows == [("level_reward", 100, paid_by), ("level_reward_reversal", -100, series)]
    assert purse == (1100, 0, 2900 + later) and booked == 100      # paid once in all


def test_pg_a_reward_taken_back_under_another_id_is_not_taken_again(admin_open):
    """The series' game, which the check voided, had paid the border of level 10
    (14,264 XP); the reward went back with another series. The player stands at
    14,200 and keeps the reward of level 5."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvother") as (c, sm):
            async with sm() as db:
                a, b = await _player(db, gold_earned=1100, total_xp=14200), await _player(db)
                s = await _series(db, a, b, winner=a)
                g = await _game(db, a, b, winner=a, series=s, xp=(100, 0), void=CHECK_WORD)
                await _ledger(db, a, 100, "level_reward", uuid.uuid4())
                await _ledger(db, a, 100, "level_reward", g)
                await _ledger(db, a, -100, "level_reward_reversal", uuid.uuid4())
                await db.commit()
            return (await _reverse(sm, s))["status"], await _purse(sm, a), await _booked(sm, a)

    assert _run(go()) == ("reversed", (1100, 0, 14200), 100)


# -- the automatic check takes level gold back by the same rule ----------------------

# The player began at 2,800 XP, 19 under the border of level 5. XP of the two
# short games that the check voids, XP of a later game against somebody else that
# stands, and which of the three crossed the border and paid the 100.
CHECK_CROSSED_IN = {
    "the_first_short_game": (200, 300, 0, 0),
    "the_second_short_game": (10, 300, 0, 1),
    "a_later_game_that_stands": (5, 5, 10, 2),
}
_LEVEL_ROWS = ("SELECT reason, amount, reference_id FROM gold_transactions"
               " WHERE player_id = :p AND reason LIKE 'level_reward%' ORDER BY id")


@pytest.mark.parametrize("ranked", [True, False], ids=["ranked", "casual"])
@pytest.mark.parametrize("case", sorted(CHECK_CROSSED_IN))
def test_pg_the_check_takes_a_border_back_once_for_all_games_it_voids(opened, case, ranked):
    """The report of a third short game sets the check off. It is void itself:
    it would have crossed the border, but counts no XP and pays no reward. The
    reward of the older games goes back once, under the third game's id, and
    the next win, a real report, is paid for the border: once in all."""
    cf_pg.require_live_pg()
    one, two, later, crossed = CHECK_CROSSED_IN[case]

    async def go():
        async with cf_pg.case("rvcheck") as (c, sm):
            (sa, a), (sb, b), (_sd, d) = await _registered(sm, 3)
            now = datetime.now(timezone.utc)
            async with sm() as db:
                await db.execute(text("UPDATE players SET total_xp = :xp, gold_earned = 1100 WHERE id = :p"),
                                 {"xp": 2800 + one + two + later, "p": a})
                games = [await _game(db, a, b, winner=a, at=now - timedelta(minutes=m), xp=(gain, 0),
                                     seconds=SHORT, ranked=ranked) for m, gain in ((40, one), (30, two))]
                games.append(await _game(db, a, d, winner=a, at=now - timedelta(minutes=20), xp=(later, 0)))
                await _ledger(db, a, 100, "level_reward", games[crossed])
                await db.commit()
            kind = "ranked" if ranked else "casual"
            short = await _play(sm, "%s_rvcheck_000003_r1" % kind, sa, sb, seconds=SHORT, ranked=ranked)
            void = await _one(sm, "SELECT COUNT(*) FROM matches WHERE invalidated_at IS NOT NULL")
            paid = await _one(sm, "SELECT COUNT(*) FROM gold_transactions WHERE reference_id = :g AND amount > 0",
                              g=str(short.match_id))
            taken = await _purse(sm, a)
            async with sm() as db:
                rows = [tuple(r) for r in (await db.execute(text(_LEVEL_ROWS), {"p": a})).all()]
            win = await _play(sm, "ranked_rvcheck_000004_r1", sa, sb)
            async with sm() as db:
                after = [tuple(r) for r in (await db.execute(text(_LEVEL_ROWS), {"p": a})).all()]
            return ((short.series_status, short.xp_gained, void[0], paid[0]), taken, rows,
                    (str(games[crossed]), str(short.match_id), str(win.match_id)), after, await _purse(sm, a))

    short, taken, rows, (paid_by, third, win), after, purse = _run(go())
    assert short == ("invalidated", 0, 3, 0)            # the two older games and the present one are void
    assert taken == (1000, 0, 2800 + later)
    assert rows == [("level_reward", 100, paid_by), ("level_reward_reversal", -100, third)]
    assert after == rows + [("level_reward", 100, win)]  # paid once in all
    assert purse[2] >= 2819


def test_pg_what_the_check_took_back_the_reversal_does_not_take_again(opened, admin_open):
    """A finished series over the border of level 10 (14,264 XP): the check
    voids it and takes that reward back, then an admin reverses it. The reward
    of level 5 stays with the player both times."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rvchain") as (c, sm):
            (sa, a), (sb, b) = await _registered(sm, 2)
            now = datetime.now(timezone.utc)
            async with sm() as db:
                await db.execute(text("UPDATE players SET total_xp = 14350, gold_earned = 1200 WHERE id = :p"), {"p": a})
                s = await _series(db, a, b, winner=a, at=now - timedelta(minutes=50))
                games = [await _game(db, a, b, winner=a, series=s, at=now - timedelta(minutes=m), xp=(gain, 0),
                                     seconds=SHORT) for m, gain in ((45, 100), (35, 50))]
                await _ledger(db, a, 100, "level_reward", uuid.uuid4())      # level 5
                await _ledger(db, a, 100, "level_reward", games[0])          # level 10
                await db.commit()
            await _play(sm, "ranked_rvchain_000003_r1", sa, sb, seconds=SHORT)
            checked = await _purse(sm, a)
            return checked, (await _reverse(sm, s))["status"], await _purse(sm, a)

    assert _run(go()) == ((1100, 0, 14200), "reversed", (1100, 0, 14200))
