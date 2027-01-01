"""What some routes require before they read or write, against a real
PostgreSQL: each refusal with no table changed behind it, and the answer the
route gives when the requirement is met.

    LADDER_TEST_PG_DSN = the lane database
"""
import asyncio
import hashlib
import json
import os
import sys
import time
import uuid
from datetime import timedelta
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi import FastAPI, HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402

import main  # noqa: E402
import tournaments  # noqa: E402
from ban_sweep_pg_bounds import bounded_pg  # noqa: E402,F401  (autouse: every session bounded)
import test_ban_sweep_live as L  # noqa: E402
from test_ban_sweep_live import case, soft  # noqa: E402,F401  (fixtures)
import test_title_ladder_hooks_live as lh  # noqa: E402
from test_title_ladder_hooks_live import opened  # noqa: E402,F401  (fixture)
from soft_check_standin import SoftCheckStandIn  # noqa: E402


async def _players(sm, n):
    """n new players in ascending order: [(steam id, player id)]."""
    async with sm() as db:
        out = []
        for _ in range(n):
            sid = L._sid()
            out.append((sid, await L._player(db, sid)))
        await db.commit()
    return out


def _no_session(*args, **kw):
    raise HTTPException(401, "session_required")


# -- a report filed as casual soon after a restart ----------------------------

@pytest.mark.parametrize("process_age,stamp_age,ranked,what", [
    (100, 30, True, "plain"),           # red without the change
    (100, 150, True, "plain"),          # red without the change
    (100, 30, True, "second reports"),  # red without the change: the first player is the opponent
    (100, 200, False, "plain"),         # control: too old for the map as well
    (100, None, False, "plain"),        # control: the account has no stamp
    (1000, 30, False, "plain"),         # control: the process is old enough for its own map to answer
    (100, 30, False, "reporter off"),   # control: one of the two has ranked off
    (100, 30, False, "opponent off"),   # control
])
def test_a_casual_report_after_a_restart_reads_the_stored_presence(
        case, opened, monkeypatch, process_age, stamp_age, ranked, what):
    monkeypatch.setattr(main, "_presence_seen", {})
    monkeypatch.setattr(main, "_PROCESS_STARTED_AT", time.monotonic() - process_age)
    monkeypatch.setattr(main, "_podium_cache",
                        {**main._podium_cache, "at": 0.0, "ok": False, "ids": [], "map": {}})
    room = "zz-restart-" + uuid.uuid4().hex[:12]

    async def body(sm):
        a, b = L._sid(), L._sid()
        async with sm() as db:
            pa = (await main.get_or_create_player(db, a, "zz a")).id
            pb = (await main.get_or_create_player(db, b, "zz b")).id
            await db.execute(text(
                "UPDATE players SET mod_seen_at = NOW(), ranked_enabled = TRUE, presence_seen_at = NULL"
                " WHERE id IN (:a, :b)"), {"a": pa, "b": pb})
            if stamp_age is not None:       # the opponent's stamp; the reporter has none
                await db.execute(text(
                    "UPDATE players SET presence_seen_at = clock_timestamp()"
                    " - make_interval(secs => CAST(:s AS double precision)) WHERE id = :o"),
                    {"s": stamp_age, "o": pa if what == "second reports" else pb})
            if what.endswith(" off"):
                await db.execute(text("UPDATE players SET ranked_enabled = FALSE WHERE id = :p"),
                                 {"p": pa if what == "reporter off" else pb})
            await db.commit()
        report = lh._report_1v1(room, a=a, b=b, ranked=False)
        if what == "second reports":
            report.reported_by_steam_id = b
        ans, exc, lines = await lh._submit(sm, main.submit_match, report)
        assert exc is None, exc
        async with sm() as db:
            stored = (await db.execute(text(
                "SELECT is_ranked, series_id IS NOT NULL FROM matches WHERE photon_room_id = :r"),
                {"r": room})).all()
            series = (await db.execute(text(
                "SELECT count(*) FROM ranked_series WHERE player1_id IN (:a, :b)"
                " AND player2_id IN (:a, :b)"), {"a": pa, "b": pb})).scalar()
        return ans, lines, [tuple(r) for r in stored], series
    ans, lines, stored, series = L._with_sm(case, body)
    assert stored == [(ranked, ranked)], (stored, lines)
    assert series == (1 if ranked else 0)
    assert (ans.series_status == "active") is ranked, ans
    word = "upgraded to ranked via stored presence" if ranked else "upgrade skipped"
    # with ranked off the upgrade is not looked at, and nothing is printed
    assert any(word in ln for ln in lines) is not what.endswith(" off"), lines


# -- a spawn confirmation comes from a member of the series -------------------

def test_a_spawn_confirm_from_outside_the_series_is_refused(case, soft):
    async def body(sm):
        who = await _players(sm, 5)
        steams = [s for s, _ in who]
        sid = await lh._team_series(sm, dict(who), "zz-spawn-" + uuid.uuid4().hex[:8], roster=steams[:4])

        def confirm(db, steam, series=sid):
            return L._call(main.team_series_spawn_confirm, series_id=str(series), steam_id=steam,
                           hmac_sig=L._sig(f"{steam}:{series}:spawn"), db=db)
        await L._expect_refused_no_row(sm, lambda db: confirm(db, steams[4]),
                                       (403, "Not a member of that series"))
        # controls: a member is counted once, and a series that is not there is still a 404
        for want in ({"confirmations": 1, "status": "active", "already_recorded": False},
                     {"confirmations": 1, "status": "active", "already_recorded": True}):
            async with sm() as db:
                assert await confirm(db, steams[3]) == want
        await L._expect_refused_no_row(sm, lambda db: confirm(db, steams[4], uuid.uuid4()),
                                       (404, "Series not found"))
    L._with_sm(case, body)


class _After:
    """A session that runs `then` once behind each statement with `words` in it,
    before the caller sees the answer."""

    def __init__(self, db, words, then, times=1):
        self._db, self._words, self._then, self._left = db, words, then, times

    def __getattr__(self, name):
        return getattr(self._db, name)

    async def execute(self, statement, *args, **kw):
        got = await self._db.execute(statement, *args, **kw)
        if self._left and self._words in str(statement):
            self._left -= 1
            await self._then()
        return got


def test_a_spawn_confirm_is_not_counted_in_a_series_made_behind_its_look(case, soft):
    """The look at the four seats finds no series; the series is there before
    the answer. The one who confirms is not a member."""
    async def body(sm):
        who = await _players(sm, 5)
        steams, made = [s for s, _ in who], []
        sid = uuid.uuid4()

        async def make():
            made.append(1)
            async with sm() as other:
                await other.execute(text(
                    "INSERT INTO team_series (id, t1a_id, t1b_id, t2a_id, t2b_id, status, photon_room_id)"
                    " VALUES (:i, :a, :b, :c, :d, 'active', :r)"),
                    dict(zip("iabcd", [sid] + [p for _, p in who[:4]]), r="zz-late-" + sid.hex[:8]))
                await other.commit()
        async with sm() as db:
            got = await L._refused(L._call(
                main.team_series_spawn_confirm, series_id=str(sid), steam_id=steams[4],
                hmac_sig=L._sig(f"{steams[4]}:{sid}:spawn"),
                db=_After(db, "SELECT t1a_id, t1b_id, t2a_id, t2b_id", make)))
        async with sm() as db:
            count = (await db.execute(text("SELECT spawn_confirmations FROM team_series WHERE id = :i"),
                                      {"i": sid})).scalar_one()
        assert made == [1] and tuple(got) == (404, "Series not found"), (made, got)
        assert (count or 0) == 0, count
    L._with_sm(case, body)


# -- one alert for a repeated request -----------------------------------------

@pytest.fixture
def alerts(soft, monkeypatch):
    monkeypatch.setattr(main, "_alerts_cache", None)
    monkeypatch.setattr(main, "_alerts_rev", 0)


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


async def _alert(sm, admin, message, category="info", minutes=None, first=None, arrived=None):
    digest = hashlib.sha256(message.encode("utf-8")).hexdigest()[:16]
    req = main._AdminAlertCreateReq(
        admin_steam_id=admin, category=category, message=message, expires_minutes=minutes,
        hmac_signature=L._admin_sig(admin, "alert_create", f"{category}:{digest}"))
    kw = {} if arrived is None else {"request": SimpleNamespace(state=SimpleNamespace(arrived_at=arrived))}
    async with sm() as db:
        return await main.admin_alert_create(req, db=_Before(db, first), **kw)


async def _alert_ids(sm, message):
    async with sm() as db:
        return [int(i) for i in (await db.execute(text(
            "SELECT id FROM admin_alerts WHERE message = :m ORDER BY id"), {"m": message})).scalars()]


async def _new_admin(sm):
    async with sm() as db:
        admin = await L._admin(db)
        await db.commit()
    return admin


def test_a_repeated_alert_request_writes_nothing_and_answers_the_same(case, alerts):
    message = "zz alert " + uuid.uuid4().hex

    async def body(sm):
        admin = await _new_admin(sm)
        first = await _alert(sm, admin, message)
        assert first == {"status": "ok", "alert_id": (await _alert_ids(sm, message))[0],
                         "rev": main._alerts_rev}
        before = await L._digest(sm)
        assert await _alert(sm, admin, message) == first
        # another duration makes it no other alert, and the first one's stands (none: until revoked)
        assert await _alert(sm, admin, message, minutes=60) == first
        assert await L._digest(sm) == before
        async with sm() as db:
            assert (await db.execute(text("SELECT expires_at FROM admin_alerts WHERE id = :i"),
                                     {"i": first["alert_id"]})).scalar_one() is None
        # after a restart the revision is seeded before the answer, never 0
        main._alerts_cache, main._alerts_rev = None, 0
        again = await _alert(sm, admin, message)
        assert again["alert_id"] == first["alert_id"] and again["rev"] > 0
        assert await L._digest(sm) == before
    L._with_sm(case, body)


@pytest.mark.parametrize("what", ["category", "admin", "revoked", "expired", "older"])
def test_an_alert_that_is_no_repeat_is_written(case, alerts, what):
    """Control: green with and without the change."""
    message = "zz alert " + uuid.uuid4().hex
    change = {"revoked": "revoked_at = NOW()",
              "expired": "expires_at = NOW() - INTERVAL '1 second'",
              "older": "created_at = NOW() - INTERVAL '6 minutes'"}.get(what)

    async def body(sm):
        admin = await _new_admin(sm)
        first = await _alert(sm, admin, message)
        if change:
            async with sm() as db:
                await db.execute(text(f"UPDATE admin_alerts SET {change} WHERE id = :i"),
                                 {"i": first["alert_id"]})
                await db.commit()
        second = await _alert(sm, await _new_admin(sm) if what == "admin" else admin, message,
                              "update" if what == "category" else "info")
        assert await _alert_ids(sm, message) == [first["alert_id"], second["alert_id"]]
    L._with_sm(case, body)


@pytest.mark.parametrize("minutes,alike", [(6, False), (4, True)])
def test_an_alert_made_long_after_a_requests_arrival_is_not_its_repeat(case, alerts, minutes, alike):
    """The body of a request comes in slowly: it arrived `minutes` before an
    alert with the same words was made, and looks for one only after that."""
    message = "zz alert " + uuid.uuid4().hex

    async def body(sm):
        admin = await _new_admin(sm)
        first = (await _alert(sm, admin, message))["alert_id"]
        async with sm() as db:
            made = (await db.execute(text("SELECT created_at FROM admin_alerts WHERE id = :i"),
                                     {"i": first})).scalar_one()
        second = (await _alert(sm, admin, message, arrived=made - timedelta(minutes=minutes)))["alert_id"]
        assert (second == first) is alike, (first, second)      # red before this change with six: the first one's id
        assert await _alert_ids(sm, message) == ([first] if alike else [first, second])
    L._with_sm(case, body)


async def _waiting(sm):
    async with sm() as probe:
        return (await probe.execute(text(
            "SELECT count(*) FROM pg_locks l JOIN pg_stat_activity a ON a.pid = l.pid"
            " WHERE NOT l.granted AND l.locktype = 'advisory'"
            " AND a.datname = current_database() AND l.pid <> pg_backend_pid()"))).scalar()


@pytest.mark.parametrize("first_fails", [False, True])
def test_two_alert_requests_at_once_give_one_alert(case, alerts, monkeypatch, first_fails):
    """The first request is held between its insert and its commit until the
    second either waits for the lock or has written too. first_fails: the
    first rolls back, so the second writes its own (a control: green with and
    without the change)."""
    message = "zz alert " + uuid.uuid4().hex
    entered = []
    real = main._modlog_write

    async def body(sm):
        admin = await _new_admin(sm)
        first_in = asyncio.Event()

        async def write(db, **kw):
            entered.append(1)
            if len(entered) == 1:
                first_in.set()
                for _ in range(100):                 # bound: about five seconds
                    if len(entered) > 1 or await _waiting(sm):
                        break
                    await asyncio.sleep(0.05)
                else:
                    raise AssertionError("the second request neither waited nor wrote")
                if first_fails:
                    raise RuntimeError("the first request fails")
            return await real(db, **kw)
        monkeypatch.setattr(main, "_modlog_write", write)
        one = asyncio.create_task(_alert(sm, admin, message))
        await asyncio.wait_for(first_in.wait(), 10)
        two = asyncio.create_task(_alert(sm, admin, message))
        got = await asyncio.gather(one, two, return_exceptions=True)
        return got, await _alert_ids(sm, message)
    got, ids = L._with_sm(case, body)
    assert len(ids) == 1, (got, ids)
    if first_fails:
        assert isinstance(got[0], RuntimeError), got
        assert got[1]["alert_id"] == ids[0] and len(entered) == 2
    else:
        assert [g["alert_id"] for g in got] == [ids[0], ids[0]], got
        assert [g["status"] for g in got] == ["ok", "ok"] and len(entered) == 1


async def _nearly_five_minutes_old(sm, alert_id):
    async with sm() as db:
        await db.execute(text(
            "UPDATE admin_alerts SET created_at = clock_timestamp() - INTERVAL '5 minutes'"
            " + INTERVAL '4 seconds' WHERE id = :i"), {"i": alert_id})
        await db.commit()


async def _until_older(sm, alert_id):
    for _ in range(100):                             # bound: about ten seconds
        async with sm() as db:
            if (await db.execute(text(
                    "SELECT created_at < clock_timestamp() - INTERVAL '5 minutes'"
                    " FROM admin_alerts WHERE id = :i"), {"i": alert_id})).scalar_one():
                return
        await asyncio.sleep(0.1)
    raise AssertionError("the alert did not become five minutes old")


def test_the_wait_for_a_connection_does_not_make_a_repeat_a_new_alert(case, alerts):
    """The first alert is not yet five minutes old when the repeat arrives, and
    it is older when the repeat gets its connection."""
    message = "zz alert " + uuid.uuid4().hex

    async def body(sm):
        admin = await _new_admin(sm)
        first = (await _alert(sm, admin, message))["alert_id"]
        await _nearly_five_minutes_old(sm, first)
        second = await _alert(sm, admin, message, first=lambda: _until_older(sm, first))
        assert second["alert_id"] == first          # red before this change: a second alert
        assert await _alert_ids(sm, message) == [first]
    L._with_sm(case, body)


@pytest.mark.parametrize("held", [True, False])
def test_the_wait_for_the_lock_does_not_make_a_repeat_a_new_alert(case, alerts, held):
    """The first alert is about to be five minutes old when the repeat arrives;
    the lock is let go when it is older. held False: the repeat arrives only
    then and is a new alert (a control: green with and without the change)."""
    message = "zz alert " + uuid.uuid4().hex

    async def body(sm):
        admin = await _new_admin(sm)
        first = (await _alert(sm, admin, message))["alert_id"]
        digest = hashlib.sha256(message.encode("utf-8")).hexdigest()[:16]
        async with sm() as holder:
            await holder.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(CAST(:k AS text), 0))"),
                                 {"k": f"alert_create:{admin}:info:{digest}"})
            await _nearly_five_minutes_old(sm, first)
            task = asyncio.create_task(_alert(sm, admin, message)) if held else None
            await _until_older(sm, first)
            assert not held or await _waiting(sm)
            await holder.rollback()
        second = (await (task or _alert(sm, admin, message)))["alert_id"]
        assert (second == first) is held, (first, second)
        assert await _alert_ids(sm, message) == ([first] if held else [first, second])
    L._with_sm(case, body)


def test_the_wait_for_the_body_does_not_make_a_repeat_a_new_alert(case, alerts):
    """The first alert is not yet five minutes old when the repeat arrives, and
    it is older when the repeat's body has come in whole."""
    message = "zz alert " + uuid.uuid4().hex

    async def body(sm):
        admin = await _new_admin(sm)
        first = (await _alert(sm, admin, message))["alert_id"]
        await _nearly_five_minutes_old(sm, first)
        digest = hashlib.sha256(message.encode("utf-8")).hexdigest()[:16]
        sent = json.dumps({"admin_steam_id": admin, "category": "info", "message": message,
                           "hmac_signature": L._admin_sig(admin, "alert_create", f"info:{digest}")}).encode()

        async def slowly():
            yield sent[:10]
            await _until_older(sm, first)
            yield sent[10:]
        async with lh._app(case) as client:
            r = await client.post("/api/v1/admin/alerts", content=slowly(),
                                  headers={"Content-Type": "application/json"})
        assert r.status_code == 200, r.text
        assert r.json()["alert_id"] == first        # red before this change: a second alert
        assert await _alert_ids(sm, message) == [first]
    L._with_sm(case, body)


def _load_fails_once(monkeypatch):
    """The next read of the alert list into memory fails, the ones after it work."""
    real, failed = main._alerts_load, []

    async def load(db):
        if not failed:
            failed.append(1)
            raise RuntimeError("the list is not read")
        return await real(db)
    monkeypatch.setattr(main, "_alerts_load", load)


async def _shown(sm):
    """What players are answered: (the revision, the alert ids)."""
    async with sm() as db:
        got = await main.alerts_active(db)
    return got["rev"], [a["id"] for a in got["alerts"]]


def test_a_new_alert_is_shown_although_its_first_load_failed(case, alerts, monkeypatch):
    message = "zz alert " + uuid.uuid4().hex

    async def body(sm):
        admin = await _new_admin(sm)
        await _alert(sm, admin, "zz earlier " + uuid.uuid4().hex)     # a list stands in memory
        rev, _ = await _shown(sm)
        _load_fails_once(monkeypatch)
        with pytest.raises(RuntimeError, match="the list is not read"):
            await _alert(sm, admin, message)
        now, shown = await _shown(sm)       # the first request behind the failed load
        ids = await _alert_ids(sm, message)
        assert len(ids) == 1 and ids[0] in shown and now > rev, (ids, shown, rev, now)
        assert await _alert(sm, admin, message) == {"status": "ok", "alert_id": ids[0], "rev": now}
        assert await _alert_ids(sm, message) == ids and await _shown(sm) == (now, shown)
    L._with_sm(case, body)


@pytest.mark.parametrize("times", [1, 3])
@pytest.mark.parametrize("what", ["create", "revoke"])
def test_an_older_load_does_not_hide_a_newer_change(case, alerts, monkeypatch, what, times):
    """A load has read the list; before it goes on, an alert is made or revoked
    and that request's own load fails. times 3: this happens to three reads one
    after the other, and the fourth is kept and shown."""
    async def body(sm):
        admin = await _new_admin(sm)
        ids = [(await _alert(sm, admin, "zz alert " + uuid.uuid4().hex))["alert_id"] for _ in range(3)]
        main._alerts_cache = None
        known, wanted = set(ids), set(ids)

        async def change():
            _load_fails_once(monkeypatch)
            with pytest.raises(RuntimeError, match="the list is not read"):
                if what == "create":
                    message = "zz alert " + uuid.uuid4().hex
                    try:
                        await _alert(sm, admin, message)
                    finally:
                        made = await _alert_ids(sm, message)
                        known.update(made)
                        wanted.update(made)
                else:
                    aid = ids.pop()
                    wanted.discard(aid)
                    req = main._AdminAlertRevokeReq(admin_steam_id=admin, alert_id=aid,
                                                    hmac_signature=L._admin_sig(admin, "alert_revoke", str(aid)))
                    async with sm() as db:
                        await main.admin_alert_revoke(req, db=db)
        started = main._alerts_rev
        async with sm() as db:
            got = await main.alerts_active(_After(db, "ORDER BY created_at DESC", change, times))
        assert main._alerts_rev >= started + times      # one a change, or the clock's second when that is more
        assert main._alerts_cache is not None      # red before this change with three
        now, shown = await _shown(sm)
        assert set(shown) & known == wanted and now == main._alerts_rev, (shown, wanted)
        assert (got["rev"], [a["id"] for a in got["alerts"]]) == (now, shown), got
    L._with_sm(case, body)


@pytest.mark.parametrize("what", ["create", "revoke"])
def test_a_change_behind_a_restart_takes_no_number_of_before(case, alerts, what):
    """A client holds the number of the list it read. The server starts again,
    and an alert is made or revoked before anybody reads the list. The number
    of that change is none that the client can hold, so it reads the list again."""
    async def body(sm):
        admin = await _new_admin(sm)
        aid = (await _alert(sm, admin, "zz alert " + uuid.uuid4().hex))["alert_id"]
        async with sm() as db:      # the other tests' alerts end, and an hour passes
            await db.execute(text(
                "UPDATE admin_alerts SET created_at = created_at - INTERVAL '1 hour',"
                " revoked_at = COALESCE(revoked_at, CASE WHEN id <> :i THEN NOW() END) - INTERVAL '1 hour'"), {"i": aid})
            await db.commit()
        main._alerts_cache, main._alerts_rev = None, 0
        held, shown = await _shown(sm)
        assert aid in shown and held > 1, (held, shown)
        await asyncio.sleep(max(0.0, held + 1.01 - time.time()))      # a start takes longer than the second it began in
        main._alerts_cache, main._alerts_rev = None, 0      # the restart
        if what == "create":
            rev = (await _alert(sm, admin, "zz alert " + uuid.uuid4().hex))["rev"]
        else:
            req = main._AdminAlertRevokeReq(admin_steam_id=admin, alert_id=aid,
                                            hmac_signature=L._admin_sig(admin, "alert_revoke", str(aid)))
            async with sm() as db:
                rev = (await main.admin_alert_revoke(req, db=db))["rev"]
        assert rev > held, (rev, held)              # red before this change: 1
        now, shown = await _shown(sm)
        assert now == rev and (aid in shown) is (what == "create"), (now, rev, shown)
    L._with_sm(case, body)


def test_the_first_list_behind_a_restart_shows_the_second_of_two_alerts_of_one_second(case, alerts):
    """A client read the list behind the first of two alerts that the database made in
    one second; the second one's number stood one ahead. The server starts again. Red
    before the change: the first list then had the number the client held."""
    async def body(sm):
        admin = await _new_admin(sm)
        held = (await _alert(sm, admin, "zz alert " + uuid.uuid4().hex))["rev"]
        second = (await _alert(sm, admin, "zz alert " + uuid.uuid4().hex))["alert_id"]
        async with sm() as db:      # nothing in the table is younger than the number held
            await db.execute(text(
                "UPDATE admin_alerts SET created_at = LEAST(created_at, to_timestamp(CAST(:h AS double precision))),"
                " revoked_at = CASE WHEN revoked_at IS NOT NULL"
                "   THEN LEAST(revoked_at, to_timestamp(CAST(:h AS double precision))) END"), {"h": held})
            await db.commit()
        await asyncio.sleep(max(0.0, held + 1.01 - time.time()))
        main._alerts_cache, main._alerts_rev = None, 0      # the restart
        now, shown = await _shown(sm)       # another player asks first
        assert second in shown and now > held, (now, held, shown)
    L._with_sm(case, body)


def test_two_alerts_of_one_second_have_two_numbers(case, alerts):
    """The number stands ahead of the clock, as after two changes in one
    second: each change still moves it by one."""
    async def body(sm):
        admin = await _new_admin(sm)
        ahead = main._alerts_rev = int(time.time()) + 100
        revs = [(await _alert(sm, admin, "zz alert " + uuid.uuid4().hex))["rev"] for _ in range(2)]
        assert revs == [ahead + 1, ahead + 2], (ahead, revs)
    L._with_sm(case, body)


def test_the_first_list_and_its_revision_are_there_together(case, alerts):
    """A request between the first load's two reads is not answered with revision 0."""
    async def body(sm):
        seen = []

        async def look():
            seen.append(await _shown(sm))
        async with sm() as db:
            got = await main.alerts_active(_After(db, "EXTRACT(EPOCH", look))
        assert len(seen) == 1 and seen[0][0] > 0, seen
        assert got["rev"] == seen[0][0] == main._alerts_rev, (got, seen)
    L._with_sm(case, body)


def test_the_first_list_is_never_older_than_its_number(case, alerts):
    """After a restart an alert is committed right behind the first read of the
    list; the request that made it has not moved the revision yet."""
    async def body(sm):
        admin, made = await _new_admin(sm), []
        await _alert(sm, admin, "zz earlier " + uuid.uuid4().hex)
        main._alerts_cache, main._alerts_rev = None, 0

        async def commit_one():
            async with sm() as other:
                made.append((await other.execute(text(
                    "INSERT INTO admin_alerts (admin_steam_id, admin_name, category, message, created_at)"
                    " SELECT :a, 'zz', 'info', :m, MAX(GREATEST(created_at, COALESCE(revoked_at, created_at)))"
                    "        + INTERVAL '20 seconds' FROM admin_alerts"
                    " RETURNING id, CAST(EXTRACT(EPOCH FROM created_at) AS bigint)"),
                    {"a": admin, "m": "zz late " + uuid.uuid4().hex})).one())
                await other.commit()
        async with sm() as db:
            got = await main.alerts_active(_After(db, "ORDER BY created_at DESC", commit_one))
        [(late, its_number)] = made
        assert late not in [a["id"] for a in got["alerts"]], got
        assert 0 < got["rev"] < its_number, (got, made)     # red before this change: the late alert's own number
    L._with_sm(case, body)


def test_an_overtaken_load_shows_no_ended_alert_in_the_place_of_a_standing_one(case, alerts):
    """A hundred alerts with an end stand ahead of an older one without. They
    end behind a load's read, and one more is made and loaded. The first load
    reads again, in the transaction that began before they ended."""
    async def body(sm):
        admin, made = await _new_admin(sm), []
        async with sm() as db:                               # the other tests' alerts
            await db.execute(text("UPDATE admin_alerts SET revoked_at = NOW() WHERE revoked_at IS NULL"))
            await db.commit()
        old = (await _alert(sm, admin, "zz stays " + uuid.uuid4().hex))["alert_id"]
        async with sm() as db:
            await db.execute(text(
                "INSERT INTO admin_alerts (admin_steam_id, admin_name, category, message, created_at, expires_at)"
                " SELECT :a, 'zz', 'info', 'zz ends ' || n, clock_timestamp(), clock_timestamp() + INTERVAL '5 minutes'"
                "   FROM generate_series(1, 100) AS n"), {"a": admin})
            await db.commit()

        async def change():
            async with sm() as db:
                await db.execute(text("UPDATE admin_alerts SET expires_at = clock_timestamp()"
                                      " WHERE revoked_at IS NULL AND expires_at IS NOT NULL"))
                await db.commit()
            made.append((await _alert(sm, admin, "zz new " + uuid.uuid4().hex))["alert_id"])
            assert (await _shown(sm))[1] == [made[0], old]
        main._alerts_cache = None
        async with sm() as db:
            got = await main.alerts_active(_After(db, "ORDER BY created_at DESC", change))
        assert [a["id"] for a in got["alerts"]] == [made[0], old], (got, made, old)
        assert (await _shown(sm))[1] == [made[0], old]
    L._with_sm(case, body)


def test_every_standing_alert_is_shown_newest_first(case, alerts):
    """Eleven alerts stand, and a twelfth, the newest, runs out in memory."""
    async def body(sm):
        admin = await _new_admin(sm)
        async with sm() as db:                               # the other tests' alerts
            await db.execute(text("UPDATE admin_alerts SET revoked_at = NOW() WHERE revoked_at IS NULL"))
            made = (await db.execute(text(
                "INSERT INTO admin_alerts (admin_steam_id, admin_name, category, message, created_at, expires_at)"
                " SELECT :a, 'zz', 'info', 'zz ' || n, clock_timestamp() - make_interval(secs => n),"
                "        CASE WHEN n = 1 THEN clock_timestamp() + INTERVAL '4 seconds' END"
                "   FROM generate_series(1, 12) AS n RETURNING created_at, id"), {"a": admin})).all()
            await db.commit()
        newest_first = [i for _at, i in sorted(made, reverse=True)]
        rev, shown = await _shown(sm)
        assert shown == newest_first, (shown, newest_first)      # red before this change: the last two are missing
        await asyncio.sleep(4.5)
        assert await _shown(sm) == (rev, newest_first[1:])
    L._with_sm(case, body)


def test_an_old_alert_that_stands_is_shown_when_a_hundred_newer_ones_have_run_out(case, alerts):
    """The list is kept in memory while the hundred stand. When they have run
    out, the older one is in the answer, without another read."""
    async def body(sm):
        admin = await _new_admin(sm)
        async with sm() as db:                               # the other tests' alerts
            await db.execute(text("UPDATE admin_alerts SET revoked_at = NOW() WHERE revoked_at IS NULL"))
            await db.commit()
        old = (await _alert(sm, admin, "zz stays " + uuid.uuid4().hex))["alert_id"]
        async with sm() as db:
            await db.execute(text(
                "INSERT INTO admin_alerts (admin_steam_id, admin_name, category, message, created_at, expires_at)"
                " SELECT :a, 'zz', 'info', 'zz ends ' || n, clock_timestamp(), clock_timestamp() + INTERVAL '4 seconds'"
                "   FROM generate_series(1, 100) AS n"), {"a": admin})
            await db.commit()
        main._alerts_cache = None
        rev, shown = await _shown(sm)
        assert len(shown) == 101 and shown[-1] == old, (len(shown), shown[-1], old)     # red before this change: a hundred, without it
        await asyncio.sleep(4.5)
        assert await _shown(sm) == (rev, [old])
    L._with_sm(case, body)


def test_a_revoked_alert_is_gone_although_the_load_behind_it_failed(case, alerts, monkeypatch):
    async def body(sm):
        admin = await _new_admin(sm)
        aid = (await _alert(sm, admin, "zz alert " + uuid.uuid4().hex))["alert_id"]
        rev, shown = await _shown(sm)
        assert aid in shown
        _load_fails_once(monkeypatch)
        req = main._AdminAlertRevokeReq(admin_steam_id=admin, alert_id=aid,
                                        hmac_signature=L._admin_sig(admin, "alert_revoke", str(aid)))
        async with sm() as db:
            with pytest.raises(RuntimeError, match="the list is not read"):
                await main.admin_alert_revoke(req, db=db)
        now, shown = await _shown(sm)
        assert aid not in shown and now > rev, (aid, shown, rev, now)
    L._with_sm(case, body)


# -- the caller's own check stands before the reads behind it -----------------

def test_a_casual_dc_report_asks_for_the_session_before_it_reads_a_player(case, soft, monkeypatch):
    async def body(sm):
        [(rep, _), (lv, _)] = await _players(sm, 2)

        def report(db, reporter, leaver):
            return L._call(main.report_casual_dc, request=L._req("/api/v1/casual-dc"),
                           reporter_steam_id=reporter, leaver_steam_id=leaver,
                           room_id="zz_room_" + uuid.uuid4().hex[:8], pts="2", rounds="0", db=db)
        nobody = L._sid()
        refuses = SoftCheckStandIn(behave=_no_session)
        monkeypatch.setattr(main, "_check_steam_session", refuses)
        for who in (nobody, lv):
            await L._expect_refused_no_row(sm, lambda db: report(db, who, lv), (401, "session_required"))
        # controls: with a session the two answers behind it are today's
        admits = SoftCheckStandIn()
        monkeypatch.setattr(main, "_check_steam_session", admits)
        await L._expect_refused_no_row(sm, lambda db: report(db, nobody, lv), (404, "Player not found"))
        await L._expect_refused_no_row(sm, lambda db: report(db, rep, rep), (400, "Cannot report yourself"))
    L._with_sm(case, body)


def test_a_2v2_continuation_checks_its_reporter_before_it_takes_a_lock(case, soft, monkeypatch):
    async def body(sm):
        steams = [s for s, _ in await _players(sm, 5)]
        four, room = steams[:4], "zz-cont-" + uuid.uuid4().hex[:8]
        await L._ban(sm, four[3])
        taken = []
        real = main._identity_lock_many

        async def recorded(db, sids, **kw):
            taken.append(list(sids))
            return await real(db, sids, **kw)
        monkeypatch.setattr(main, "_identity_lock_many", recorded)

        def ask(db, reporter):
            return main.team_series_continuation(main._TeamContinuationReq(
                reporter_steam_id=reporter, room_id=room, t1a_steam=four[0], t1b_steam=four[1],
                t2a_steam=four[2], t2b_steam=four[3],
                hmac_signature=L._sig("team-continuation:" + ":".join(four + [room, reporter]))), db=db)
        await L._expect_refused_no_row(sm, lambda db: ask(db, steams[4]),
                                       (403, "Reporter not part of the match"))
        await L._expect_refused_no_row(sm, lambda db: ask(db, four[1]),
                                       (403, "Reporter must be the lowest Steam ID"))
        assert taken == []
        # control: the right reporter gets today's answer about the banned member, behind the lock
        await L._expect_refused_no_row(sm, lambda db: ask(db, four[0]),
                                       (409, "Continuation refused: a participant is banned"))
        assert taken == [four]
    L._with_sm(case, body)


def test_an_ffa_report_settles_the_due_windows_only_behind_its_signature(case, soft, monkeypatch):
    class Settled(Exception):
        pass
    seen = []

    async def settle(db, lobby_id):
        seen.append("settle")
        raise Settled()

    def session(*args, **kw):
        seen.append("session")
    monkeypatch.setattr(main, "_ffa_settle_due_windows_for_report", settle)
    in_order = SoftCheckStandIn(behave=session)
    monkeypatch.setattr(main, "_check_steam_session", in_order)

    async def body(sm):
        steams = [s for s, _ in await _players(sm, 4)]
        lobby, room = uuid.uuid4(), "zz-ffa-" + uuid.uuid4().hex[:8]
        report = lh._report_ffa(lobby, room, lh._ffa_game(steams), steams[0])
        canonical = ":".join(
            ["ffa", str(lobby), room, steams[0], "true", steams[0], "4"]
            + [f"{s}:{r}:{p}:0" for s, (r, p) in zip(steams, ((5, 10), (3, 6), (2, 4), (1, 2)))])

        def send(db):
            return main.submit_ffa_match(report, L._req("/api/v1/ffa/matches"), db=db)
        report.hmac_signature = "0" * 64
        await L._expect_refused_no_row(sm, send, (403, "Invalid FFA match signature"))
        assert seen == ["session"]
        # control: a signed report reaches the settlement, behind the session check
        seen.clear()
        report.hmac_signature = L._sig(canonical)
        async with sm() as db:
            with pytest.raises(Settled):
                await send(db)
        assert seen == ["session", "settle"]
    L._with_sm(case, body)


async def _new_ffa_lobby(sm):
    """An active lobby of four, and a fifth player outside it: (lobby id, the four, the fifth)."""
    who = await _players(sm, 5)
    steams = [s for s, _ in who]
    return await lh._ffa_lobby(sm, dict(who), steams[:4]), steams[:4], steams[4]


@pytest.mark.parametrize("what,want", [
    ("reporter outside the lobby", (403, "Report must cover exactly the lobby roster")),
    # red before the roster was asked about every seat: the reporter's own seat was enough
    ("another seat outside the lobby", (403, "Report must cover exactly the lobby roster")),
    ("reporter not in the report", (400, "Reporter is not a participant")),
    ("winner not in the report", (400, "Winner is not among the players")),
    ("one player twice", (400, "Need at least two distinct players")),
    ("no such lobby", (404, "Lobby not found")),
    ("no lobby id", (400, "Invalid lobby_id format")),    # control: green with and without the change
])
def test_an_ffa_report_that_does_not_fit_its_lobby_settles_no_window(case, soft, monkeypatch, what, want):
    """The answers are the ones the route gave before; only the settlement ahead of them is gone."""
    settled = []

    async def settle(db, lobby_id=None):
        settled.append(lobby_id)
        return 0
    monkeypatch.setattr(main, "_ffa_settle_due_windows", settle)

    async def body(sm):
        lobby, four, fifth = await _new_ffa_lobby(sm)
        seats = {"reporter outside the lobby": [fifth] + four[1:],
                 "another seat outside the lobby": four[:3] + [fifth]}.get(what, list(four))
        report = lh._report_ffa(lobby, "zz-ffa-" + uuid.uuid4().hex[:8], lh._ffa_game(seats), seats[0])
        if what == "reporter not in the report":
            report.reported_by_steam_id = fifth
        elif what == "winner not in the report":
            report.winner_steam_id = fifth
        elif what == "one player twice":
            report.players[1].steam_id = four[0]
        elif what == "no such lobby":
            report.lobby_id = str(uuid.uuid4())
        elif what == "no lobby id":
            report.lobby_id = "none"
        report.hmac_signature = L._sig(main._ffa_hmac_canonical(report, True))
        await L._expect_refused_no_row(
            sm, lambda db: main.submit_ffa_match(report, L._req("/api/v1/ffa/matches"), db=db), want)
        assert settled == [], settled
    L._with_sm(case, body)


@pytest.mark.parametrize("left", [False, True])
def test_a_seat_of_the_lobby_still_settles_its_windows_ahead_of_its_report(case, soft, monkeypatch, left):
    """Control: green with and without the change. left: the lobby is completed, and the reporter has
    no queue row and stands in departed_ids, as after a leave; the lobby's roster still names the seat."""
    class Settled(Exception):
        pass
    settled = []

    async def settle(db, lobby_id=None):
        settled.append(lobby_id)
        raise Settled()
    monkeypatch.setattr(main, "_ffa_settle_due_windows", settle)

    async def body(sm):
        lobby, four, _ = await _new_ffa_lobby(sm)
        async with sm() as db:
            assert (await db.execute(text(
                "SELECT count(*) FROM ffa_queue q JOIN players p ON p.id = q.player_id WHERE p.steam_id = :s"),
                {"s": four[3]})).scalar() == 0
            if left:
                await db.execute(text(
                    "UPDATE ffa_lobbies SET status = 'completed', departed_ids = ARRAY("
                    "SELECT id FROM players WHERE steam_id = :s) WHERE id = :i"), {"i": lobby, "s": four[3]})
                await db.commit()
        report = lh._report_ffa(lobby, "zz-ffa-" + uuid.uuid4().hex[:8], lh._ffa_game(four), four[0])
        report.reported_by_steam_id = four[3]
        report.hmac_signature = L._sig(main._ffa_hmac_canonical(report, True))
        async with sm() as db:
            with pytest.raises(Settled):
                await main.submit_ffa_match(report, L._req("/api/v1/ffa/matches"), db=db)
        assert settled == [lobby], settled
    L._with_sm(case, body)


# -- a 1v2 report comes from one of its three players -------------------------

@pytest.mark.parametrize("seat", [None, 0, 1, 2])
def test_a_1v2_report_from_outside_its_three_players_is_refused(case, opened, monkeypatch, seat):
    """seat None: a fourth player reports. Without the change the game is recorded and paid.
    The seats 0 to 2 are controls: recorded with and without the change."""
    monkeypatch.setattr(main, "_podium_cache",
                        {**main._podium_cache, "at": 0.0, "ok": False, "ids": [], "map": {}})

    async def body(sm):
        three, _, series = await L._ovt_world(sm)
        (fourth, _), = await _players(sm, 1)
        report = L._ovt_report(series, *three, fourth if seat is None else three[seat])

        def send(db):
            return main.submit_ovt_match(report, L._req("/api/v1/ovt/matches"), db=db)
        if seat is None:
            await L._expect_refused_no_row(sm, send, (400, "Reporter must be one of the three participants"))
            assert await L._ovt_rows(sm, series) == 0
        else:
            async with sm() as db:
                assert (await send(db)).message != "Already recorded"
            assert await L._ovt_rows(sm, series) == 1
    L._with_sm(case, body)


# -- four reads that no game client makes require the internal key ------------

KEY = "route-requirements-internal-key"


async def _get(sm, handler, path, url, key=None):
    """One GET of `handler` alone, without the app's middleware and read gate:
    what is seen is the handler's own requirement."""
    app = FastAPI()
    app.get(path)(handler)

    async def db():
        async with sm() as s:
            yield s
    app.dependency_overrides[main.get_db] = db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://routes.test") as client:
        r = await client.get(url, headers={"X-Internal-Key": key} if key else {})
    return r.status_code, r.json()


async def _only_with_the_key(monkeypatch, sm, *where):
    """Refused without the key, with another one and with none configured, and
    no table changed; returns the answer with the key."""
    before = await L._digest(sm)
    refused = (403, {"detail": "Invalid internal key"})
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    assert await _get(sm, *where) == refused
    assert await _get(sm, *where, key=KEY + "x") == refused
    monkeypatch.delenv("API_SECRET_KEY")
    assert await _get(sm, *where, key=KEY) == refused
    assert await L._digest(sm) == before
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    status, answer = await _get(sm, *where, key=KEY)
    assert status == 200, answer
    return answer


def test_the_by_discord_lookup_requires_the_internal_key(case, soft, monkeypatch):
    async def body(sm):
        sid = L._sid()
        discord = "1000" + sid[-6:]
        async with sm() as db:
            await L._player(db, sid, discord_id=discord)
            await db.commit()
        got = await _only_with_the_key(monkeypatch, sm, main.get_player_by_discord,
                                       "/by-discord/{discord_id}", "/by-discord/" + discord)
        assert got == {"steam_id": sid, "display_name": "bs-" + sid[-4:], "discord_id": discord,
                       "rating": 1500.0, "peak_rating": 1500.0, "level": 0}
        assert await _get(sm, main.get_player_by_discord, "/by-discord/{discord_id}",
                          "/by-discord/9", key=KEY) == (
            404, {"detail": "No player linked to this Discord account"})
    L._with_sm(case, body)


def test_the_two_bug_feeds_require_the_internal_key(case, soft, monkeypatch):
    async def body(sm):
        sid = L._sid()
        rid, eid, number = uuid.uuid4(), uuid.uuid4(), 900000 + int(sid[-6:])
        async with sm() as db:
            await L._player(db, sid, discord_id="1000" + sid[-6:])
            rep = await lh._insert(db, "bug_reports", {
                "id": rid, "bug_number": number, "steam_id": sid, "display_name": "zz reporter",
                "mod_version": "9.9.9", "severity": "medium", "category": "other", "status": "open",
                "description": "zz description", "kind": "report"})
            ev = await lh._insert(db, "bug_report_events", {
                "id": eid, "bug_report_id": rid, "actor_steam_id": "1", "actor_name": "zz actor",
                "event_type": "comment", "comment": "zz comment"})
            await db.commit()
        got = await _only_with_the_key(monkeypatch, sm, main.recent_bug_reports,
                                       "/recent", "/recent?unposted=true")
        assert [r for r in got["reports"] if r["id"] == str(rid)] == [{
            "id": str(rid), "bug_number": number, "created_at": rep["created_at"].isoformat(),
            "steam_id": sid, "display_name": "zz reporter", "mod_version": "9.9.9",
            "severity": "medium", "category": "other", "status": "open",
            "description": "zz description"}]
        got = await _only_with_the_key(monkeypatch, sm, main.recent_bug_report_events,
                                       "/events", "/events?unnotified=true")
        assert [e for e in got["events"] if e["event_id"] == str(eid)] == [{
            "event_id": str(eid), "bug_report_id": str(rid), "bug_number": number,
            "description_snippet": "zz description", "reporter_steam_id": sid,
            "reporter_discord_id": "1000" + sid[-6:], "reporter_name": "bs-" + sid[-4:],
            "actor_steam_id": "1", "actor_name": "zz actor", "event_type": "comment",
            "old_status": None, "new_status": None, "comment": "zz comment",
            "created_at": ev["created_at"].isoformat()}]
    L._with_sm(case, body)


def test_the_penalty_read_requires_the_internal_key(case, soft, monkeypatch):
    """This one writes: the penalty row is made by the call with the key only."""
    async def body(sm):
        [(sid, pid)] = await _players(sm, 1)

        async def rows():
            async with sm() as db:
                return (await db.execute(text(
                    "SELECT count(*) FROM player_tournament_penalty WHERE player_id = :p"),
                    {"p": pid})).scalar()
        assert await rows() == 0
        got = await _only_with_the_key(monkeypatch, sm, tournaments.player_penalty,
                                       "/penalty/{steam_id}", "/penalty/" + sid)
        assert got == {"steam_id": sid, "cached_penalty_pct": 0.0, "signups_90d": 0,
                       "missed_90d": 0, "no_show_last_at": None}
        assert await rows() == 1
    L._with_sm(case, body)
