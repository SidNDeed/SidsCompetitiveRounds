"""A leave report that names no series but says how old its observation is
(`seen_ago_s`), through the real handler against a PostgreSQL built from the
migrations; and the 1v1 poll that forms a pair.

The report is filed for the ONE series of the pair that was open at the leave,
and refused with 403 otherwise. Each course has a pair of players of its own
in one shared schema; every row's time is counted back from the DATABASE's
clock. A course returns the answer's status, the series a dc_events row was
written for, and the leaver's ranked_dc_count.

Two courses let another session commit between the route's two asks. They act
inside the service-account check that follows the choice of the series, where
the route holds no row lock yet.

LADDER_TEST_PG_DSN names the database; without it the cases FAIL (the gate of
test_title_ladder_hooks_live.py, whose schema builder this file shares).
"""

import asyncio
import datetime as dt
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

import main
import test_title_ladder_hooks_live as live

STEAM_BASE = 76561190040700000
MINUTE, HOUR, DAY = 60, 3600, 86400


class _Before:
    """A session that runs `first` once ahead of its first statement."""

    def __init__(self, db, first):
        self._db, self._first = db, first

    def __getattr__(self, name):
        return getattr(self._db, name)

    async def execute(self, *args, **kw):
        first, self._first = self._first, None
        if first is not None:
            await first()
        return await self._db.execute(*args, **kw)


def _clock(monkeypatch, ahead):
    """The api's clock from now on: `ahead()` seconds ahead of the real one."""
    class _Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime.now(tz) + dt.timedelta(seconds=ahead())
    monkeypatch.setattr(main, "datetime", _Clock)


class Pair:
    """Two players: `a` reports, `b` left."""

    def __init__(self, sm, steams, ids):
        self.sm = sm
        self.steam_a, self.steam_b = steams
        self.a, self.b = (ids[s] for s in steams)

    async def series(self, *, issued, seen=None, ended=None, invalidated=None,
                     reason=None, granted=True, tournament=False):
        """A series of the pair with its grants. Every time is seconds before
        now, by the database's clock. Three points were scored, so the
        evidence rule is satisfied."""
        async with self.sm() as db:
            now = (await db.execute(text("SELECT clock_timestamp()"))).scalar_one()

            def ago(s):
                return now - dt.timedelta(seconds=s)
            status = ("completed" if ended is not None
                      else "abandoned" if invalidated is not None else "active")
            row = {"id": uuid.uuid4(), "player1_id": self.a, "player2_id": self.b,
                   "status": status, "created_at": ago(issued),
                   "last_activity_at": ago(issued if seen is None else seen),
                   "live_p1_points": 2, "live_p2_points": 1, "is_tournament": tournament}
            if ended is not None:
                row["completed_at"] = ago(ended)
            if invalidated is not None:
                row.update(invalidated_at=ago(invalidated), invalidation_reason=reason)
            await live._insert(db, "ranked_series", row)
            if granted:
                await self.grant(db, row["id"], ago(issued), ago(issued if seen is None else seen))
            await db.commit()
        return row["id"]

    async def grant(self, db, sid, issued_at, last_seen_at):
        await db.execute(text(
            "INSERT INTO series_dc_grants"
            " (holder_id, counterparty_id, series_id, issued_at, last_seen_at)"
            " VALUES (:a, :b, :s, :i, :l), (:b, :a, :s, :i, :l)"),
            {"a": self.a, "b": self.b, "s": sid, "i": issued_at, "l": last_seen_at})

    async def report(self, ago=None, series=None, first=None):
        """(status code, the answer or the refusal's text). `first` runs once,
        ahead of the request's first statement."""
        async with self.sm() as db:
            try:
                kw = {} if ago is None else {"seen_ago_s": str(ago)}
                body = await main.report_disconnect(
                    live._FakeRequest(), self.steam_a, self.steam_b,
                    None if series is None else str(series), _Before(db, first), **kw)
                return 200, body["status"]
            except main.HTTPException as ex:
                return ex.status_code, ex.detail

    async def counted(self):
        """(the series a leave of `b` is filed for, `b`'s count)."""
        async with self.sm() as db:
            rows = (await db.execute(text(
                "SELECT series_id FROM dc_events WHERE disconnected_player_id = :b"
                "  ORDER BY id"), {"b": self.b})).scalars().all()
            n = (await db.execute(text(
                "SELECT COALESCE(ranked_dc_count, 0) FROM players WHERE id = :b"),
                {"b": self.b})).scalar_one()
        return [str(r) for r in rows], n


NOT_ONE = (403, "no single series of this pair was open at the leave")
NOTHING = ([], 0)


@pytest.fixture(scope="module")
def world():
    """One schema for the file. `world(course)` runs one course on a new pair."""
    live._require_live_pg()
    from soft_check_standin import SoftCheckStandIn

    async def _admit(*_a, **_k):
        return True

    loop = asyncio.new_event_loop()
    case = live._case()
    made = iter(range(1, 1000))
    with pytest.MonkeyPatch.context() as mp:
        admits = SoftCheckStandIn()
        mp.setattr(main, "_check_steam_session", admits)
        mp.setattr(main, "_strict_steam_session_ok", _admit)
        mp.delenv("DC_REQUIRE_VERIFIED_SEAT", raising=False)
        schema, sm = loop.run_until_complete(case.__aenter__())

        async def _pair():
            steams = [str(STEAM_BASE + next(made)) for _ in range(2)]
            return Pair(sm, steams, await live._seed(sm, wear={}, plain=tuple(steams)))

        def run(course):
            async def _go():
                return await course(await _pair())
            return loop.run_until_complete(_go())
        run.schema, run.pair = schema, _pair
        try:
            yield run
        finally:
            loop.run_until_complete(case.__aexit__(None, None, None))
            loop.close()


# -- the courses of the order -------------------------------------------------

def test_a_report_sent_forty_minutes_later_is_counted_once_for_its_series(world):
    async def course(p):
        await p.series(issued=7 * DAY, ended=7 * DAY - HOUR)
        sid = await p.series(issued=60 * MINUTE, seen=55 * MINUTE)
        first = await p.report(ago=40 * MINUTE)
        again = await p.report(ago=41 * MINUTE)
        return sid, first, again, await p.counted()
    sid, first, again, counted = world(course)
    assert first == (200, "recorded")
    assert again == (200, "already_recorded")
    assert counted == ([str(sid)], 1)


def test_a_leave_of_a_sitting_that_a_new_one_replaced_is_counted_nowhere(world):
    """The control on the same state: a report without the value is filed for
    the running series, in which nobody left."""
    async def course(p):
        await p.series(issued=60 * MINUTE, invalidated=10 * MINUTE,
                       reason=main.PRUNE_REASON_NO_MATCH)
        new = await p.series(issued=5 * MINUTE)
        aged = await p.report(ago=40 * MINUTE)
        after = await p.counted()
        plain = await p.report()
        return new, aged, after, plain, await p.counted()
    new, aged, after, plain, control = world(course)
    assert aged == NOT_ONE
    assert after == NOTHING
    assert plain == (200, "recorded") and control == ([str(new)], 1)


def test_the_same_series_resumed_since_is_counted_beside_many_old_ones(world):
    async def course(p):
        for week in range(1, 6):
            await p.series(issued=week * 7 * DAY, ended=week * 7 * DAY - HOUR)
        sid = await p.series(issued=3 * HOUR, seen=2 * MINUTE)
        return sid, await p.report(ago=40 * MINUTE), await p.counted()
    sid, answer, counted = world(course)
    assert answer == (200, "recorded")
    assert counted == ([str(sid)], 1)


def test_a_game_whose_series_was_never_granted_is_not_counted_on_last_weeks(world):
    """This game's own request for a series failed, so the pair's newest grant
    is the finished series of last week. The control on the same state: the
    single try without the value counts the leave there."""
    async def course(p):
        old = await p.series(issued=7 * DAY, ended=7 * DAY - HOUR)
        aged = await p.report(ago=40 * MINUTE)
        after = await p.counted()
        plain = await p.report()
        return old, aged, after, plain, await p.counted()
    old, aged, after, plain, control = world(course)
    assert aged == NOT_ONE
    assert after == NOTHING
    assert plain == (200, "recorded") and control == ([str(old)], 1)


def test_the_series_resumed_last_before_the_leave_is_the_one(world):
    """The first was resumed after the second had begun, and the leave came
    after that: the second is the one the pair had moved on from."""
    async def course(p):
        first = await p.series(issued=3 * HOUR, seen=50 * MINUTE)
        await p.series(issued=60 * MINUTE)
        return first, await p.report(ago=40 * MINUTE), await p.counted()
    first, answer, counted = world(course)
    assert answer == (200, "recorded")
    assert counted == ([str(first)], 1)


@pytest.mark.parametrize("second", [
    {"issued": 125 * MINUTE, "ended": 95 * MINUTE},
    {"issued": 200 * MINUTE, "seen": 95 * MINUTE, "ended": 95 * MINUTE},
], ids=["begun after it", "begun before it and resumed"])
def test_a_series_resumed_only_after_the_leave_is_not_taken_for_it(world, second):
    """The first at 09:00, the second from 10:00 to 10:30, the leave at 11:00
    between sittings, the first again at 12:00; now it is 12:05. The first
    grant's last stamp does not say where the pair was at 11:00. The same when
    the second was issued at 08:45, before the first, and resumed until 10:30:
    its last stamp counts, not its issue (a control: green before this change)."""
    async def course(p):
        await p.series(issued=185 * MINUTE, seen=5 * MINUTE)
        await p.series(**second)
        return await p.report(ago=65 * MINUTE), await p.counted()
    assert world(course) == (NOT_ONE, NOTHING)


def test_two_sittings_with_one_stamp_are_not_told_apart(world):
    async def course(p):
        await p.series(issued=60 * MINUTE)
        await p.series(issued=60 * MINUTE)
        async with p.sm() as db:
            await db.execute(text(
                "UPDATE series_dc_grants SET issued_at = NOW() - INTERVAL '1 hour',"
                " last_seen_at = NOW() - INTERVAL '1 hour' WHERE holder_id = :a"), {"a": p.a})
            await db.commit()
        return await p.report(ago=40 * MINUTE), await p.counted()
    assert world(course) == (NOT_ONE, NOTHING)


def test_a_series_broken_off_before_the_next_one_is_not_open_at_a_later_leave(world):
    """An evening of two leaves: the first series was left in its first game
    and nobody closed it; half an hour later the pair met again, and that
    game was left too."""
    async def course(p):
        first = await p.series(issued=41 * MINUTE)
        second = await p.series(issued=11 * MINUTE)
        return first, second, await p.report(ago=1 * MINUTE), await p.counted()
    _first, second, answer, counted = world(course)
    assert answer == (200, "recorded")
    assert counted == ([str(second)], 1)


def test_a_forfeited_tournament_series_does_not_stand_beside_every_later_one(world):
    """It stays active for good, with both of its ends empty."""
    async def course(p):
        await p.series(issued=30 * DAY, tournament=True)
        sid = await p.series(issued=60 * MINUTE)
        return sid, await p.report(ago=40 * MINUTE), await p.counted()
    sid, answer, counted = world(course)
    assert answer == (200, "recorded")
    assert counted == ([str(sid)], 1)


def test_a_pair_without_any_grant_is_not_guessed_about(world):
    async def course(p):
        await p.series(issued=60 * MINUTE, granted=False)
        return await p.report(ago=40 * MINUTE), await p.counted()
    assert world(course) == (NOT_ONE, NOTHING)


@pytest.mark.parametrize("after_the_leave", [4, 60])
def test_a_series_issued_after_the_leave_is_not_its(world, after_the_leave):
    async def course(p):
        await p.series(issued=40 * MINUTE - after_the_leave)
        return await p.report(ago=40 * MINUTE), await p.counted()
    assert world(course) == (NOT_ONE, NOTHING)


def test_a_series_issued_just_before_the_leave_is_its(world):
    """The control of the test above."""
    async def course(p):
        sid = await p.series(issued=40 * MINUTE + 4)
        return sid, await p.report(ago=40 * MINUTE), await p.counted()
    sid, answer, counted = world(course)
    assert answer == (200, "recorded")
    assert counted == ([str(sid)], 1)


def test_a_series_that_ended_after_the_leave_was_open_at_it(world):
    async def course(p):
        sid = await p.series(issued=60 * MINUTE, ended=20 * MINUTE)
        return sid, await p.report(ago=40 * MINUTE), await p.counted()
    sid, answer, counted = world(course)
    assert answer == (200, "recorded") and counted == ([str(sid)], 1)


def test_a_series_that_ended_a_moment_before_the_leave_was_not_open_at_it(world):
    async def course(p):
        await p.series(issued=60 * MINUTE, ended=40 * MINUTE + 2)
        return await p.report(ago=40 * MINUTE), await p.counted()
    assert world(course) == (NOT_ONE, NOTHING)


def test_the_word_for_no_series_counts_only_beside_an_age(world):
    """Alone it is a malformed id, as it is to a server that does not know it:
    such a report is dropped by its client and not filed by a guess."""
    async def course(p):
        sid = await p.series(issued=60 * MINUTE)
        alone = await p.report(series=main.DC_AT_LEAVE_SERIES)
        before = await p.counted()
        return sid, alone, before, await p.report(ago=40 * MINUTE, series="at-leave"), await p.counted()
    sid, alone, before, aged, counted = world(course)
    assert alone == (400, "invalid series id") and before == NOTHING
    assert aged == (200, "recorded") and counted == ([str(sid)], 1)


def test_the_leave_and_a_completion_are_read_from_one_clock(world, monkeypatch):
    """The api stamps completed_at. Its clock is a minute behind, and the
    series was completed twenty seconds after the leave: 2,440 seconds ago by
    that stamp, the leave 2,460."""
    async def course(p):
        sid = await p.series(issued=60 * MINUTE, ended=40 * MINUTE - 20 + 60)
        _clock(monkeypatch, lambda: -60)
        return sid, await p.report(ago=40 * MINUTE), await p.counted()
    sid, answer, counted = world(course)
    # red before this change: 403, the leave was 2,400 seconds ago by the database's clock
    assert answer == (200, "recorded") and counted == ([str(sid)], 1)


def test_a_series_granted_while_the_report_waits_for_a_connection_is_not_its(world):
    """The leave was seen as the request left (age 0). Its first statement
    waits a second, and the pair's next series is granted meanwhile."""
    async def course(p):
        async def wait():
            await asyncio.sleep(1)
            await p.series(issued=0)
        return await p.report(ago=0, first=wait), await p.counted()
    assert world(course) == (NOT_ONE, NOTHING)      # red before this change: recorded for the new series


def test_a_named_series_that_holds_is_judged_as_without_the_value(world):
    """A day old by its age, the series an hour: read, this would be a 403."""
    async def course(p):
        sid = await p.series(issued=60 * MINUTE)
        return sid, await p.report(ago=DAY, series=sid), await p.counted()
    sid, answer, counted = world(course)
    assert answer == (200, "recorded") and counted == ([str(sid)], 1)


def test_a_named_series_of_another_pair_leaves_the_judgement_to_the_age(world):
    """A name that does not hold is no name. The leave is counted for the
    pair's own series that was open then; where only last week's finished one
    stands, it is refused, though that is the pair's newest grant."""
    async def course(p):
        other, late = await world.pair(), await world.pair()
        foreign = await other.series(issued=60 * MINUTE)
        await p.series(issued=7 * DAY, ended=7 * DAY - HOUR)
        sid = await p.series(issued=60 * MINUTE)
        await late.series(issued=7 * DAY, ended=7 * DAY - HOUR)
        return (sid, await p.report(ago=40 * MINUTE, series=foreign), await p.counted(),
                await late.report(ago=40 * MINUTE, series=foreign), await late.counted(),
                await other.counted())
    sid, mine, counted, refused, late, other = world(course)
    assert mine == (200, "recorded") and counted == ([str(sid)], 1)
    assert refused == NOT_ONE and late == NOTHING
    assert other == NOTHING


# -- what is committed between the two asks -----------------------------------

def _between_the_asks(monkeypatch, action):
    """Run `action` once, right after the route chose its series."""
    real, done = main._assert_no_service_subject, []

    async def _spy(db, affected_player_ids=(), affected_steam_ids=()):
        await real(db, affected_player_ids, affected_steam_ids)
        if affected_player_ids and not done:
            done.append(1)
            await action()
    monkeypatch.setattr(main, "_assert_no_service_subject", _spy)
    return done


class _Deadlock(Exception):
    sqlstate = "40P01"


@pytest.mark.parametrize("deadlock", [False, True])
def test_every_ask_of_one_report_judges_the_same_moment(world, monkeypatch, deadlock):
    """All asks of one request judge one value, to the microsecond, those of
    an attempt that follows a deadlock too, although an hour of the api's
    clock has passed by then. The series ends in between; it was open at the
    leave."""
    passed, moments = [0], []
    _clock(monkeypatch, lambda: passed[0])
    ask = main._dc_series_open_at

    async def _heard(db, reporter_id, disconnected_id, left_at):
        moments.append(left_at)
        return await ask(db, reporter_id, disconnected_id, left_at)
    monkeypatch.setattr(main, "_dc_series_open_at", _heard)

    async def course(p):
        sid = await p.series(issued=3 * HOUR)

        async def end_it():
            async with p.sm() as db:
                await db.execute(text(
                    "UPDATE ranked_series SET status = 'completed',"
                    " completed_at = clock_timestamp() WHERE id = :s"), {"s": sid})
                await db.commit()
            if deadlock:
                passed[0] = HOUR
                raise DBAPIError("SELECT 1", {}, _Deadlock("deadlock detected"))
        done = _between_the_asks(monkeypatch, end_it)
        return sid, await p.report(ago=5), done, await p.counted()
    sid, answer, done, counted = world(course)
    assert done == [1]
    assert answer == (200, "recorded") and counted == ([str(sid)], 1)
    assert len(moments) == (3 if deadlock else 2)
    assert len(set(moments)) == 1, moments


def test_a_grant_committed_since_the_first_ask_is_seen_under_the_pairs_lock(world, monkeypatch):
    """A second sitting whose transaction began before the leave is committed
    after the first ask. Its grant is older than the resumed series' own, so
    the newest grant is unchanged and only the second ask can see that another
    sitting was stamped since that series' issue. The count is given back."""
    async def course(p):
        await p.series(issued=3 * HOUR, seen=1 * MINUTE)

        async def commit_another():
            await p.series(issued=50 * MINUTE)
        done = _between_the_asks(monkeypatch, commit_another)
        return await p.report(ago=40 * MINUTE), done, await p.counted()
    answer, done, counted = world(course)
    assert done == [1]
    assert answer == NOT_ONE and counted == NOTHING


# -- the wire -----------------------------------------------------------------

def test_a_leave_is_counted_although_its_series_ends_before_the_route_begins(world, monkeypatch):
    """The request has arrived and waits in a layer ahead of the route. The
    series that was open at the leave (age 0) is completed meanwhile."""
    real, waited = main._storable_text.stx_gate, []

    async def course(p):
        sid = await p.series(issued=60 * MINUTE)

        async def gate(request, call_next):
            waited.append(1)
            await asyncio.sleep(0.5)
            async with p.sm() as db:
                await db.execute(text(
                    "UPDATE ranked_series SET status = 'completed',"
                    " completed_at = clock_timestamp() WHERE id = :s"), {"s": sid})
                await db.commit()
            await asyncio.sleep(0.5)
            return await real(request, call_next)
        monkeypatch.setattr(main._storable_text, "stx_gate", gate)
        async with live._app(world.schema) as client:
            r = await client.post("/api/v1/report-disconnect", params={
                "reporter_steam_id": p.steam_a, "disconnected_steam_id": p.steam_b, "seen_ago_s": "0"})
        return sid, (r.status_code, r.json().get("detail") or r.json().get("status")), await p.counted()
    sid, answer, counted = world(course)
    assert waited == [1]
    assert answer == (200, "recorded") and counted == ([str(sid)], 1)       # red before this change: NOT_ONE


def test_a_leave_that_arrives_while_the_sweep_waits_for_the_series_is_counted(world):
    """The sweep of series without a game has begun and waits for this one's
    row. The leave (age 0) arrives, and the sweep ends the series only then."""
    async def course(p):
        sid = await p.series(issued=4 * HOUR)
        async with p.sm() as db:                             # the other courses' series
            await db.execute(text("UPDATE ranked_series SET status = 'completed', completed_at = NOW()"
                                  " WHERE status = 'active' AND id <> :s"), {"s": sid})
            await db.commit()

        async def sweep():
            async with p.sm() as db:
                await main._prune_stale_series(db)
        async with p.sm() as holder, p.sm() as probe:
            await holder.execute(text("SELECT 1 FROM ranked_series WHERE id = :s FOR UPDATE"), {"s": sid})
            pid = (await holder.execute(text("SELECT pg_backend_pid()"))).scalar_one()
            task = asyncio.create_task(sweep())
            try:
                for _ in range(200):                         # bound: about ten seconds
                    waits = (await probe.execute(text(
                        "SELECT EXISTS (SELECT 1 FROM pg_stat_activity WHERE :p = ANY(pg_blocking_pids(pid)))"),
                        {"p": pid})).scalar_one()
                    await probe.rollback()
                    if waits or task.done():
                        break
                    await asyncio.sleep(0.05)

                async def let_go():
                    await holder.rollback()
                    await task
                answer = await p.report(ago=0, first=let_go)
            finally:
                await holder.rollback()
                await task
        async with p.sm() as db:
            row = tuple((await db.execute(text(
                "SELECT status, invalidation_reason FROM ranked_series WHERE id = :s"), {"s": sid})).one())
        return sid, waits, answer, row, await p.counted()
    sid, waits, answer, row, counted = world(course)
    assert waits is True, "the sweep did not wait for the series"
    assert row == ("abandoned", main.PRUNE_REASON_NO_MATCH), row
    assert answer == (200, "recorded") and counted == ([str(sid)], 1)       # red before this change: NOT_ONE


async def _banned_with_a_leave_in_its_window(p, banned):
    """A series of the pair, and a ban of `banned` that has begun more than two seconds before it ends the
    series; the ban is lifted. Returns (series, the start of the ban's transaction, an age for the report whose
    leave lies behind that start and in front of the void)."""
    sid = await p.series(issued=HOUR)
    async with p.sm() as db:
        admin = str(STEAM_BASE + 900000 + uuid.uuid4().int % 90000)
        await live._insert(db, "admin_users", {"steam_id": admin})
        await db.commit()
    async with p.sm() as ban:
        began = (await ban.execute(text("SELECT NOW()"))).scalar_one()
        await asyncio.sleep(2.2)
        said = await main._apply_ban_core(ban, admin_steam_id=admin, target_steam_id=banned, reason="a leave in its window",
                                          duration_minutes=60)
        await ban.commit()
    assert said["status"] == "banned", said
    async with p.sm() as db:
        await db.execute(text("UPDATE player_bans SET unbanned_at = NOW() WHERE steam_id = :s"), {"s": banned})
        await db.commit()
        status, why, void, now = (await db.execute(text(
            "SELECT status, invalidation_reason, invalidated_at, clock_timestamp() FROM ranked_series WHERE id = :s"),
            {"s": sid})).one()
    assert (status, why) == ("abandoned", "member_banned") and (void - began).total_seconds() > 2.1, (status, why, began, void)
    # whole seconds: the leave then lies 0.6 to 1.6 s in front of the void, less what passes until the request arrives
    return sid, began, int((now - void).total_seconds() + 0.6) + 1


async def _filed(p):
    """What stands of any leave of the pair: the rows of dc_events and both counts."""
    async with p.sm() as db:
        return ((await db.execute(text("SELECT COUNT(*) FROM dc_events WHERE disconnected_player_id IN (:a, :b)"),
                                  {"a": p.a, "b": p.b})).scalar_one(),
                (await db.execute(text("SELECT COALESCE(SUM(COALESCE(ranked_dc_count, 0)), 0) FROM players WHERE id IN (:a, :b)"),
                                  {"a": p.a, "b": p.b})).scalar_one())


@pytest.mark.parametrize("banned", ("the one who left", "the one who stayed"))
def test_a_leave_between_a_bans_start_and_its_void_counts_for_nobody(world, monkeypatch, banned):
    """The void of a ban carries its own moment, so a leave behind the ban's start finds the series open. The ask under
    the lock then finds it ended by the ban: 403, which a client does not send again, and nothing is written. A void with
    the older stamp, the ban's start, is refused one step earlier. CONTROL: without the lock's term the same report counts."""
    async def course(p):
        steam = p.steam_b if banned == "the one who left" else p.steam_a
        sid, began, ago = await _banned_with_a_leave_in_its_window(p, steam)
        today, filed = await p.report(ago=ago), await _filed(p)
        async with p.sm() as db:
            void = (await db.execute(text("SELECT invalidated_at FROM ranked_series WHERE id = :s"), {"s": sid})).scalar_one()
            await db.execute(text("UPDATE ranked_series SET invalidated_at = :v WHERE id = :s"), {"v": began, "s": sid})
            await db.commit()
        older, filed_older = await p.report(ago=ago), await _filed(p)
        async with p.sm() as db:
            await db.execute(text("UPDATE ranked_series SET invalidated_at = :v WHERE id = :s"), {"v": void, "s": sid})
            await db.commit()
        with monkeypatch.context() as mp:
            mp.setattr(main, "_DC_LOCKED_ROW_TERMS", main._DC_LOCKED_ROW_TERMS.replace(
                "(s.invalidated_at IS NULL OR s.invalidation_reason = :exempt)", "CAST(:exempt AS text) IS NOT NULL"))
            return today, filed, older, filed_older, await p.report(ago=ago + 1), await _filed(p)
    today, filed, older, filed_older, control, filed_control = world(course)
    assert today == (403, "series is no longer eligible for a DC report") and filed == (0, 0), (today, filed)
    assert older == NOT_ONE and filed_older == (0, 0), (older, filed_older)
    assert control == (200, "recorded") and filed_control == (1, 1), (control, filed_control)


def test_a_leave_filed_in_front_of_the_ban_counts_as_before(world):
    async def course(p):
        sid = await p.series(issued=HOUR)
        first = await p.report(ago=0)
        async with p.sm() as db:
            admin = str(STEAM_BASE + 990000 + uuid.uuid4().int % 9000)
            await live._insert(db, "admin_users", {"steam_id": admin})
            said = await main._apply_ban_core(db, admin_steam_id=admin, target_steam_id=p.steam_b, reason="behind a leave",
                                              duration_minutes=60)
            await db.commit()
        return sid, first, said["status"], await p.counted()
    sid, first, said, counted = world(course)
    assert first == (200, "recorded") and said == "banned" and counted == ([str(sid)], 1), (first, said, counted)


def test_the_route_reads_the_value_from_the_query(world):
    async def course(p):
        sid = await p.series(issued=60 * MINUTE)
        base = {"reporter_steam_id": p.steam_a, "disconnected_steam_id": p.steam_b}
        out = []
        async with live._app(world.schema) as client:
            for raw in ("-1", "1.5", "86401", "", "2400"):
                r = await client.post("/api/v1/report-disconnect", params=dict(base, seen_ago_s=raw))
                out.append((r.status_code, r.json().get("detail") or r.json().get("status")))
                if raw == "":
                    before = await p.counted()
            named = await client.post("/api/v1/report-disconnect", params=dict(
                base, series_id=str(sid), seen_ago_s="soon"))
        return sid, out, before, await p.counted(), named.status_code
    sid, out, before, counted, named = world(course)
    assert named == 400     # a malformed age is one beside a named series too
    assert out[:4] == [(400, "invalid seen_ago_s")] * 4 and before == NOTHING
    assert out[4] == (200, "recorded") and counted == ([str(sid)], 1)


# -- the poll that forms the pair ---------------------------------------------

def test_a_pair_formed_in_this_very_poll_says_not_ready(world):
    async def course(p):
        async with p.sm() as db:
            for pid, steam in ((p.a, p.steam_a), (p.b, p.steam_b)):
                await live._insert(db, "ranked_queue", {
                    "player_id": pid, "steam_id": steam, "display_name": steam,
                    "rating": 1500.0, "rating_deviation": 350.0, "status": "searching",
                    "region": "us", "ready": False, "ranked_only": False,
                    "joined_at": None, "last_polled": None})   # None: NOW()
            await db.commit()

        async def poll(steam):
            async with p.sm() as db:
                r = await main.queue_poll(steam, live._FakeRequest(), db)
                return r.status, r.my_ready, r.opponent_ready
        formed = await poll(p.steam_a)
        async with p.sm() as db:
            await db.execute(text("UPDATE ranked_queue SET ready = TRUE WHERE player_id = :a"),
                             {"a": p.a})
            await db.commit()
        return formed, await poll(p.steam_a), await poll(p.steam_b)
    formed, mine, theirs = world(course)
    assert formed == ("matched", False, False)
    assert mine == ("matched", True, False)
    assert theirs == ("matched", False, True)
