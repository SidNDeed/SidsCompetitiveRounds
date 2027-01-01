"""BAN-LEFT-CLOCK-1 on PostgreSQL: a ban's seconds left are read from the clock of the statement that answers them,
and a length change that waited on the identity key writes its end from the clock of its own UPDATE
(DESIGN-BAN-LEFT-CLOCK-1 sections 2 to 6; GAP3, the LEAST form; ORDER-BAN-LEFT-CLOCK-1 B1 to B8 with its ADDENDUM-1).

Through inv_pg's case (its schema, env.side(), env.rewriting, waiting_on), main.app for the mint, and the readers and
admin_ban called with a session of the case. Every wait is made on the identity key,
pg_advisory_xact_lock(hashtext(steam_id)), taken by a writer on env.side() and held once waiting_on shows the waiter.

The first row (B1 to B5):
  test_a_reader_held_through_a_writers_commit_answers_at_most_the_length
  test_a_ban_that_ends_inside_the_readers_transaction_answers_one
  test_each_reference_reads_the_one_clock
The second row (B7, the LEAST form):
  test_a_waited_change_under_the_cap_ends_at_the_writes_clock_plus_the_length
  test_a_waited_full_year_ends_at_its_start_plus_the_maximum
  test_a_waited_change_keeps_its_refusals (the 422 and the 409)
  test_a_change_only_request_judges_the_ban_after_its_wait (409 no_active_ban, nothing written)

MUTANTS (env.rewriting), each with its control in the same test; a mutant arm whose rewrite changed no statement is red:
  the reading is NOW(): the first test answers the hold too long (603 or more; expires_in 86400 for a year).
  a floor of 0: the second test answers 0 where its control answers 1.
  the LEAST removed, the bound kept: the waited full year's write is refused by the table's CHECK
  player_bans_max_one_year (backend/sql/418_player_bans_max_one_year.sql:179-181).

Red first: at the tests' commit the first five tests are red (the controls by the base's values, the mutant arms by
zero hits); the refusals keep the base's answers there and at the tip.

Every id and number is invented (inv_pg.STEAM_BASE plus a serial). CF_TEST_PG_DSN names the lane database.
"""

import asyncio
import contextlib
import json
import math
import os
import re
import sys
from datetime import timedelta

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from inv_pg import case, waiting_on  # noqa: E402

import main  # noqa: E402
import models  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from test_ban_record_pg import KEY_SQL, _admin, _client, _open, _row, _sig  # noqa: E402
from test_mail_case_scrub_pg import BOUND  # noqa: E402
from ban_mail_kit import mint as _mint, seen as _seen, steam as _steam, world as _world  # noqa: E402

CLOCK = "ban_clock AS (SELECT clock_timestamp() AS t)"   # B1: the one module constant, main._BAN_CLOCK_SQL
READING = "(SELECT t FROM ban_clock)"                     # each reference to the statement's one reading
HOLD_S = 3.0          # section 6: the writer holds the identity key this long once the mint waits on it
# admin_ban takes the identity keys through _identity_lock_many under FORMATION_LOCK_TIMEOUT_MS (2500 ms), so a
# wait longer than that answers 503 queue_contended; its waits here hold the key a shorter time.
ADMIN_HOLD_S = 1.0
assert ADMIN_HOLD_S + 1.0 < main.FORMATION_LOCK_TIMEOUT_MS / 1000.0
BAND_S = 20           # what a slow seat may add between the writer's commit and a reader's statement
DAY_S = main.BAN_SESSION_TTL_SECONDS
YEAR = timedelta(hours=models.BAN_MAX_HOURS)
CONSTRAINT = "player_bans_max_one_year"
UPDATE_HEAD = "UPDATE player_bans pb SET expires_at = "
# A ban written as the new ban's INSERT writes it (one reading of the clock for its start): its start `$3` seconds
# before the reading, its end a day after it.
PLANT_SQL = ("INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
             " SELECT gen_random_uuid(), $1, 'clock-test', $2, c.t - make_interval(secs => $3), c.t + INTERVAL '1 day'"
             "   FROM (SELECT clock_timestamp() AS t) c RETURNING id, banned_at, expires_at")
# The first test's writes, each from the writer's own reading of the clock (returned as t).
END_SQL = {
    "600 seconds": "c.t + make_interval(secs => 600)",
    "a year": models.ban_cap_sql("pb.banned_at"),
}
OPEN_ONCE_SQL = (" SELECT count(DISTINCT (SELECT t FROM ban_clock WHERE g > 0)) AS probe,"
                 " count(DISTINCT clock_timestamp()) AS control,"
                 " (SELECT t FROM ban_clock) = (SELECT t FROM ban_clock) AS pair"
                 " FROM generate_series(1, 100000) g")


async def _held_while(env, sid, start, *, write=None, hold=ADMIN_HOLD_S):
    """`start()` begun while a writer on env.side() holds the identity key of `sid`. Once waiting_on shows a waiter
    the writer holds the key `hold` seconds, runs `write(side, waiters)`, reads its clock and commits. Returns
    (waiters, what write returned, the writer's clock just before its commit, the outcome: start()'s answer or the
    exception it raised)."""
    side = await env.side()
    side_pid = await side.fetchval("SELECT pg_backend_pid()")
    await side.execute("BEGIN")
    await side.execute(KEY_SQL, sid)
    task = asyncio.ensure_future(start())
    waiters = await waiting_on(env, side_pid)
    await asyncio.sleep(hold)
    written = await write(side, waiters) if write is not None else None
    w = await side.fetchval("SELECT clock_timestamp()")
    await side.execute("COMMIT")
    try:
        outcome = await asyncio.wait_for(task, BOUND)
    except Exception as ex:   # the refusal or the error is the outcome the test judges
        outcome = ex
    return waiters, written, w, outcome


async def _clock_past(conn, at):
    """Returns once `conn`'s clock_timestamp() is at or past `at` (bounded by BOUND)."""
    for _ in range(int(BOUND / 0.05)):
        if not await conn.fetchval("SELECT clock_timestamp() < $1", at):
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the clock did not pass %s" % at)


async def _readers(rdb, admin, sid):
    """The seconds left the three readers answer in the reader's session: _active_ban_details (GET
    /api/v1/mod/check/{steam_id}, POST /api/v1/admin/ban), admin_list_bans (GET /api/v1/admin/banned-users) and
    _ban_session_ban (the mint, GET /api/v1/ban/me), with the list's entries for `sid`."""
    details = await main._active_ban_details(rdb, sid)
    listed = await main.admin_list_bans(admin_steam_id=admin, hmac_signature=_sig(admin, "list_bans", ""),
                                        search="", limit=None, offset=0, db=rdb)
    session = await main._ban_session_ban(rdb, sid)
    return {"details": None if details is None else details["seconds_left"],
            "list": [b["seconds_left"] for b in listed["bans"] if b["steam_id"] == sid],
            "session": None if session is None else session["seconds_left"]}


async def _admin_ban(env, admin, target, minutes, **fields):
    """POST /api/v1/admin/ban's handler with a length, a real signature and a session of the case."""
    req = main._AdminBanReq(admin_steam_id=admin, target_steam_id=target, reason="clock-length",
                            hmac_signature=_sig(admin, "ban", target), duration_minutes=minutes, **fields)
    async with env.sm() as db:
        return await main.admin_ban(req, _slot=None, db=db)


def _least_rx():
    """The second row's SET in a compiled statement (any paramstyle): LEAST(the length from the statement's reading,
    the ban's start plus the maximum). Group 1 is its first argument."""
    end = re.escape(main._ban_end_sql(1, READING)).replace(
        re.escape(":ban_minutes"), r"(?:\$\d+|%s|%\(ban_minutes\)s|:ban_minutes)")
    return re.compile(re.escape("LEAST(") + "(" + end + ")" + re.escape(", " + models.ban_cap_sql("pb.banned_at") + ")"))


def _clock_shape(sql, plan):
    """(the statement holds CLOCK, its clock_timestamp() count, its plan's CTE ban_clock count, its CTE Scans of
    ban_clock)."""
    nodes, stack = [], [plan[0]["Plan"]]
    while stack:
        n = stack.pop()
        nodes.append(n)
        stack.extend(n.get("Plans", []))
    ctes = sum(1 for n in nodes if n.get("Subplan Name") == "CTE ban_clock")
    scans = sum(1 for n in nodes if n.get("Node Type") == "CTE Scan" and n.get("CTE Name") == "ban_clock")
    return CLOCK in sql, sql.count("clock_timestamp()"), ctes, scans


# -- the first row: the reading -------------------------------------------------------------------------------------

@pytest.mark.parametrize("mutant", [None, "the reading is NOW()"])
@pytest.mark.parametrize("end", ["600 seconds", "a year"])
def test_a_reader_held_through_a_writers_commit_answers_at_most_the_length(monkeypatch, end, mutant):
    """Section 6, the first test. Over a planted ban the reader opens its transaction; a writer on env.side() takes
    the identity key, holds it HOLD_S once waiting_on shows the mint waiting on it, writes the end from its own
    reading of the clock (600 seconds after it, or the ban's start plus the maximum) and commits. The mint, which
    read under the key, and the reader's _active_ban_details, admin_list_bans and _ban_session_ban, read after the
    commit in the transaction opened before it, answer at most the seconds from the writer's reading to the end and
    at least that less BAND_S (600 seconds: 580 to 600). The mint's expires_in is its ban_seconds_left (600 seconds),
    or the session's seconds from the reading (a year: 86377 to 86397).
    MUTANT: the reading is NOW(), each statement's transaction start: every answer counts the hold (603 or more;
    expires_in 86400)."""
    out = {}

    async def body(env):
        _world(env)
        _steam(env), _seen(env)
        admin = await _admin(env, "Clock Admin")
        p = await env.player("Clock Target")
        ban = await env.conn.fetchrow(PLANT_SQL, p.sid, admin, 600.0)

        async def write(side, waiters):
            return await side.fetchrow(
                "UPDATE player_bans pb SET expires_at = " + END_SQL[end] + " FROM (SELECT clock_timestamp() AS t) c"
                " WHERE pb.id = $1 RETURNING pb.expires_at, c.t", ban["id"])
        async with _client(env) as c, env.sm() as rdb:
            with contextlib.ExitStack() as stack:
                hits = []
                if mutant:
                    hits = stack.enter_context(env.rewriting(CLOCK, CLOCK.replace("clock_timestamp()", "NOW()")))
                out["t0"] = (await rdb.execute(text("SELECT now()"))).scalar()      # the reader's transaction
                waiters, written, _w, r = await _held_while(env, p.sid, lambda: _mint(c, p.sid), write=write,
                                                            hold=HOLD_S)
                out["readers"] = await _readers(rdb, admin, p.sid)
                out["t0_after"] = (await rdb.execute(text("SELECT now()"))).scalar()
                out["hits"] = len(hits)
        out["waiters"], out["limit"] = waiters, math.ceil((written["expires_at"] - written["t"]).total_seconds())
        out["mint"] = (r.status_code, r.json()) if hasattr(r, "status_code") else (None, repr(r))
    case(monkeypatch, body, prefix="bclock")
    status, ans = out["mint"]
    assert status == 200, out["mint"]
    assert out["waiters"], "the mint did not wait on the identity key"
    assert out["t0_after"] == out["t0"], "the reader's transaction ended before its reads"
    rd, lim = out["readers"], out["limit"]
    assert len(rd["list"]) == 1, rd
    got = {"details": rd["details"], "list": rd["list"][0], "session": rd["session"], "mint": ans["ban_seconds_left"]}
    if mutant:
        # the mutant reached the statements: red, by the hold every answer counts
        assert out["hits"] >= 1 and all(v >= lim + HOLD_S for v in got.values()), (out, got)
        if end == "a year":
            assert ans["expires_in"] == DAY_S, ans
        return
    assert all(lim - BAND_S <= v <= lim for v in got.values()), (lim, got)
    if end == "600 seconds":
        assert lim == 600 and ans["expires_in"] == ans["ban_seconds_left"], ans
    else:
        assert DAY_S - HOLD_S - BAND_S <= ans["expires_in"] <= DAY_S - HOLD_S, ans


@pytest.mark.parametrize("mutant", [None, "a floor of 0"])
def test_a_ban_that_ends_inside_the_readers_transaction_answers_one(monkeypatch, mutant):
    """Section 6, the second test; section 3's case B. The readers: an end two seconds after the reader's now(), read
    three seconds after that now(); the ban is active by NOW() and the reading is past its end, so each reader
    answers it with 1 second left. The mint: its key's writer sets the end two seconds after the waiting mint's
    transaction start (pg_stat_activity.xact_start, that backend's now()) and commits once its clock is three seconds
    past it; the mint answers 200 with ban_seconds_left 1 and expires_in 1.
    MUTANT: a floor of 0 (GREATEST(0, ...)): 0 where the control answers 1."""
    out = {}

    async def body(env):
        _world(env)
        _steam(env), _seen(env)
        admin = await _admin(env, "Edge Admin")
        reader_p, mint_p = await env.player("Edge Reader Target"), await env.player("Edge Mint Target")
        rban = await env.conn.fetchrow(PLANT_SQL, reader_p.sid, admin, 600.0)
        mban = await env.conn.fetchrow(PLANT_SQL, mint_p.sid, admin, 600.0)

        async def write(side, waiters):
            assert waiters, "the mint did not wait on the identity key"
            xs = await env.conn.fetchval("SELECT xact_start FROM pg_stat_activity WHERE pid = $1", waiters[0])
            await side.execute("UPDATE player_bans SET expires_at = CAST($2 AS timestamptz) + INTERVAL '2 seconds'"
                               " WHERE id = $1", mban["id"], xs)
            await _clock_past(side, xs + timedelta(seconds=3))
            return xs
        async with _client(env) as c:
            with contextlib.ExitStack() as stack:
                hits = []
                if mutant:
                    hits = stack.enter_context(env.rewriting("GREATEST(1, CEIL(", "GREATEST(0, CEIL("))
                async with env.sm() as rdb:
                    out["t0"] = t0 = (await rdb.execute(text("SELECT now()"))).scalar()
                    await env.conn.execute("UPDATE player_bans SET expires_at = CAST($2 AS timestamptz)"
                                           " + INTERVAL '2 seconds' WHERE id = $1", rban["id"], t0)
                    await _clock_past(env.conn, t0 + timedelta(seconds=3))
                    out["readers"] = await _readers(rdb, admin, reader_p.sid)
                    out["t0_after"] = (await rdb.execute(text("SELECT now()"))).scalar()
                waiters, _xs, _w, r = await _held_while(env, mint_p.sid, lambda: _mint(c, mint_p.sid), write=write,
                                                        hold=0)
                out["hits"] = len(hits)
        out["waiters"] = waiters
        out["mint"] = (r.status_code, r.json()) if hasattr(r, "status_code") else (None, repr(r))
    case(monkeypatch, body, prefix="bclock")
    status, ans = out["mint"]
    assert status == 200 and out["waiters"], out
    assert out["t0_after"] == out["t0"], "the reader's transaction ended before its reads"
    rd = out["readers"]
    got = [rd["details"], *rd["list"], rd["session"], ans["ban_seconds_left"]]
    if mutant:
        assert out["hits"] >= 1 and got == [0, 0, 0, 0] and ans["expires_in"] == 1, out   # the mutant reached: red
        return
    assert got == [1, 1, 1, 1] and ans["expires_in"] == 1, out


def test_each_reference_reads_the_one_clock(monkeypatch):
    """Section 6, the third test; B1 and OPEN-ONCE. The four statements that format _BAN_END_COLS_SQL
    (_active_ban_details, _BAN_LIST_SQL, _ban_set_length_core's UPDATE, _BAN_SESSION_BAN_SQL) each hold the one
    module constant main._BAN_CLOCK_SQL and one clock_timestamp(). Each plan (EXPLAIN (FORMAT JSON) with the
    statement's own binds, run just before it) holds ONE CTE ban_clock and a CTE Scan of it per reference: one in
    the first two, two in the UPDATE (the second row's SET and the RETURNING), two in the mint's read (seconds_left
    and read_at). A WITH holding a volatile function is computed once for all its references: OPEN-ONCE's statement,
    built from the module constant, reads probe 1, control above 1, pair true."""
    out, plans = {}, []

    async def body(env):
        _world(env)
        admin = await _admin(env, "Plan Admin")
        p = await env.player("Plan Target")
        await env.conn.fetchrow(PLANT_SQL, p.sid, admin, 600.0)
        real = AsyncSession.execute

        async def explaining(self, statement, params=None, *args, **kwargs):
            sql = getattr(statement, "text", None)
            if isinstance(sql, str) and "ban_clock" in sql:
                plan = (await real(self, text("EXPLAIN (FORMAT JSON) " + sql), params)).scalar()
                plans.append((sql, json.loads(plan) if isinstance(plan, str) else plan))
            return await real(self, statement, params, *args, **kwargs)
        env.mp.setattr(AsyncSession, "execute", explaining)
        shapes = {}
        async with env.sm() as db:
            calls = (("details", lambda: main._active_ban_details(db, p.sid)),
                     ("list", lambda: main.admin_list_bans(admin_steam_id=admin,
                                                           hmac_signature=_sig(admin, "list_bans", ""),
                                                           search="", limit=None, offset=0, db=db)),
                     ("session", lambda: main._ban_session_ban(db, p.sid)))
            for name, call in calls:
                plans.clear()
                await call()
                shapes[name] = [_clock_shape(s, pl) for s, pl in plans]
            active = await main._active_ban_details(db, p.sid)
            plans.clear()
            await main._ban_set_length_core(db, admin_steam_id=admin, target_steam_id=p.sid, active=active,
                                            duration_minutes=30)
            shapes["update"] = [_clock_shape(s, pl) for s, pl in plans]
            await db.rollback()
        out["shapes"] = shapes
        out["constant"] = clock = getattr(main, "_BAN_CLOCK_SQL", None)
        if clock is not None:
            out["once"] = dict(await env.conn.fetchrow("WITH " + clock + OPEN_ONCE_SQL))
    case(monkeypatch, body, prefix="bclock")
    assert out["constant"] == CLOCK, out["constant"]
    assert out["shapes"] == {"details": [(True, 1, 1, 1)], "list": [(True, 1, 1, 1)],
                             "session": [(True, 1, 1, 2)], "update": [(True, 1, 1, 2)]}, out["shapes"]
    once = out["once"]
    assert once["probe"] == 1 and once["control"] > 1 and once["pair"] is True, once


# -- the second row: a waited length change (GAP3, the LEAST form) --------------------------------------------------

def test_a_waited_change_under_the_cap_ends_at_the_writes_clock_plus_the_length(monkeypatch):
    """B7 (a): a 30-minute change on an active ban, sent while a writer holds the target's identity key, ends 30
    minutes after its UPDATE's reading: not before the writer's clock read just before its commit plus the length,
    not after a reading taken once the handler answered plus the length. The decision clock is unchanged."""
    out = {}

    async def body(env):
        _open(env)
        admin = await _admin(env, "Length Admin")
        p = await env.player("Length Target")
        await env.conn.fetchrow(PLANT_SQL, p.sid, admin, 600.0)
        waiters, _written, w, outcome = await _held_while(env, p.sid, lambda: _admin_ban(env, admin, p.sid, 30))
        out.update(waiters=waiters, w=w, outcome=outcome, after=await env.conn.fetchval("SELECT clock_timestamp()"),
                   row=await _row(env, p.sid))
    case(monkeypatch, body, prefix="bclock")
    res, row, length = out["outcome"], out["row"], timedelta(minutes=30)
    assert out["waiters"], "the change did not wait on the identity key"
    assert isinstance(res, dict) and res["status"] == "length_changed", res
    assert out["w"] + length <= row["expires_at"] <= out["after"] + length, (out["w"], row["expires_at"], out["after"])
    assert res["expires_at"] == main._ban_end_iso(row["expires_at"]), (res, row)


@pytest.mark.parametrize("mutant", [None, "the LEAST removed, the bound kept"])
def test_a_waited_full_year_ends_at_its_start_plus_the_maximum(monkeypatch, mutant):
    """B7 (b), GAP3: a full year (525600 minutes) sent while the writer holding the key writes the target's ban, its
    start from its own reading of the clock (the new ban's form), so the change's transaction began before that
    start. The bound keeps NOW() and admits it, as today; the SET writes LEAST(the length from the UPDATE's reading,
    the start plus the maximum): the row ends exactly at its start plus 8760 hours.
    MUTANT (ADDENDUM-1, the cell ASK 10 names): the LEAST removed and the bound kept. The SET writes the length from
    the UPDATE's reading, past the start plus 8760 hours, and the table's CHECK player_bans_max_one_year
    (backend/sql/418_player_bans_max_one_year.sql:179-181) refuses the write: IntegrityError, the row as written by
    the writer."""
    out = {}

    async def body(env):
        _open(env)
        admin = await _admin(env, "Year Admin")
        p = await env.player("Year Target")

        async def write(side, waiters):
            return await side.fetchrow(PLANT_SQL, p.sid, admin, 0.0)
        with contextlib.ExitStack() as stack:
            hits = []
            if mutant:
                hits = stack.enter_context(env.rewriting(_least_rx(), lambda m: m.group(1), where=UPDATE_HEAD))
            waiters, written, _w, outcome = await _held_while(
                env, p.sid, lambda: _admin_ban(env, admin, p.sid, models.BAN_MAX_MINUTES), write=write)
            out["hits"] = len(hits)
        out.update(waiters=waiters, written=dict(written), outcome=outcome, row=await _row(env, p.sid))
    case(monkeypatch, body, prefix="bclock")
    res, row = out["outcome"], out["row"]
    assert out["waiters"], "the change did not wait on the identity key"
    assert row["id"] == out["written"]["id"], (row, out["written"])
    if mutant:
        # the mutant reached the UPDATE: red, the CHECK refuses the end past the start plus the maximum
        assert out["hits"] >= 1 and isinstance(res, IntegrityError) and CONSTRAINT in str(res), (out["hits"], res)
        assert row["expires_at"] == out["written"]["expires_at"], row
        return
    assert isinstance(res, dict) and res["status"] == "length_changed", res
    assert row["expires_at"] == row["banned_at"] + YEAR, (row["banned_at"], row["expires_at"])
    assert res["expires_at"] == main._ban_end_iso(row["expires_at"]), (res, row)


@pytest.mark.parametrize("refusal", ["422", "409"])
def test_a_waited_change_keeps_its_refusals(monkeypatch, refusal):
    """B7 (c): the refusals keep their conditions and their answers under the LEAST form.
    422: a ban that began a day ago; a change of the maximum less a day plus ten minutes, sent while the key is held,
    ends past its start plus the maximum by NOW(): 422 ban_length_past_maximum naming that latest end; the row is
    unchanged.
    409: the active ban read under the key stops being active before the UPDATE (a connection that takes no
    identity key lifts it, run by a stand-in for _ban_active_by_wall_clock after the real check): the UPDATE
    matches no row and the cap read finds it not active: 409 ban_changed_concurrently; the end is unchanged."""
    out = {}

    async def body(env):
        _open(env)
        admin = await _admin(env, "Refusal Admin")
        p = await env.player("Refusal Target")
        if refusal == "422":
            minutes = models.BAN_MAX_MINUTES - 24 * 60 + 10
            planted = await env.conn.fetchrow(PLANT_SQL, p.sid, admin, 24 * 3600.0)
        else:
            minutes = 30
            planted = await env.conn.fetchrow(PLANT_SQL, p.sid, admin, 600.0)
            real = main._ban_active_by_wall_clock

            async def lifted_after_the_check(db, ban_id):
                got = await real(db, ban_id)
                await env.conn.execute("UPDATE player_bans SET unbanned_at = clock_timestamp(),"
                                       " unbanned_by_steam_id = $2 WHERE id = $1", ban_id, admin)
                return got
            env.mp.setattr(main, "_ban_active_by_wall_clock", lifted_after_the_check)
        before = await _row(env, p.sid)
        waiters, _written, _w, outcome = await _held_while(env, p.sid, lambda: _admin_ban(env, admin, p.sid, minutes))
        out.update(waiters=waiters, planted=dict(planted), before=before, outcome=outcome, row=await _row(env, p.sid))
    case(monkeypatch, body, prefix="bclock")
    res, row, before = out["outcome"], out["row"], out["before"]
    assert out["waiters"], "the change did not wait on the identity key"
    assert isinstance(res, HTTPException), res
    if refusal == "422":
        latest = main._ban_end_iso(before["banned_at"] + YEAR)
        assert res.status_code == 422 and res.detail.startswith("ban_length_past_maximum"), (res.status_code, res.detail)
        assert latest in res.detail, (latest, res.detail)
        assert row == before, "the refusal wrote the row"
        return
    assert (res.status_code, res.detail) == (409, "ban_changed_concurrently"), (res.status_code, res.detail)
    assert row["unbanned_at"] is not None and row["expires_at"] == before["expires_at"], (before, row)


@pytest.mark.parametrize("while_it_waits", ["the ban is lifted", "the ban ends"])
def test_a_change_only_request_judges_the_ban_after_its_wait(monkeypatch, while_it_waits):
    """A change-only request sent while a writer holds the target's identity key, over a ban that is active when it
    is sent. The writer lifts the ban, or sets its end to its own reading of the clock (so by NOW(), the waiting
    request's transaction start, the ban still reads as active), and commits. The ban is read under the key, after
    the wait: 409 no_active_ban, no second ban row, no moderator log row and no change of the player's cards."""
    out = {}
    change = {"the ban is lifted": "unbanned_at = clock_timestamp(), unbanned_by_steam_id = banned_by_steam_id",
              "the ban ends": "expires_at = clock_timestamp()"}[while_it_waits]

    async def body(env):
        _open(env)
        admin = await _admin(env, "Change Admin")
        p = await env.player("Change Target")
        planted = await env.conn.fetchrow(PLANT_SQL, p.sid, admin, 600.0)
        cards = "SELECT pc_settings_revision FROM players WHERE steam_id = $1"
        before = await env.conn.fetchval(cards, p.sid)

        async def write(side, waiters):
            return await side.fetchrow("UPDATE player_bans SET " + change + " WHERE id = $1 RETURNING *", planted["id"])
        waiters, written, _w, outcome = await _held_while(
            env, p.sid, lambda: _admin_ban(env, admin, p.sid, 30, change_only=True), write=write)
        out.update(waiters=waiters, written=dict(written), outcome=outcome, row=await _row(env, p.sid),
                   rows=await env.conn.fetchval("SELECT count(*) FROM player_bans WHERE steam_id = $1", p.sid),
                   log=await env.conn.fetchval("SELECT count(*) FROM admin_actions WHERE target_steam_id = $1", p.sid),
                   cards=(before, await env.conn.fetchval(cards, p.sid)))
    case(monkeypatch, body, prefix="bclock")
    res = out["outcome"]
    assert out["waiters"], "the request did not wait on the identity key"
    assert isinstance(res, HTTPException) and (res.status_code, res.detail) == (409, "no_active_ban"), res
    assert (out["rows"], out["log"]) == (1, 0) and out["row"] == out["written"], out
    assert out["cards"][0] == out["cards"][1], out["cards"]
