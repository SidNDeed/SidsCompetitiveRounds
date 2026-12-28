"""ADMIN-OVERVIEW-1 against a real PostgreSQL: every block of the overview on
rows made for it, the ended bans, one player's file beside the stats route's
own numbers, the loop's statement, migration 432 and its rollback as files,
and one mutant per predicate.

One case schema for the module, built by the ladder harness's procedure
(test_title_ladder_hooks_live._build), dropped at the end:

    LADDER_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<lane database>
    LADDER_TEST_PG_OPTOUT=1   waives the live cases deliberately (else they FAIL)

Each check seeds and reads in ONE transaction that is rolled back, so every
check starts from the empty tables. The series blocks are asked at a fixed
instant far from the clock's (NOW_AT), under a session time zone that is not
UTC. Every player is a synthetic id and every name is invented.

A mutant replaces one piece of one statement (a module attribute, never a
file): the same check must fail on it by an assertion, which prints its red
line, with the unchanged check green before and after it.

The sweep of the three routes' declared text inputs sends each place a NUL, a
lone surrogate and, for the signature, a letter outside ASCII, through the
whole app past its edge check for such text, and holds each answer to its row
(WANTED, SHARED).
"""
import asyncio
import collections
import hashlib
import hmac
import inspect
import io
import itertools
import json
import os
import re
import sys
import textwrap
import traceback
import typing
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg
import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import event, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.datastructures import QueryParams

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import admin_overview as ao  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402
import player_reports  # noqa: E402
import read_gate  # noqa: E402
import ladder_pg_harness as harness  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402

PG_VAR = "LADDER_TEST_PG_DSN"
assert lh.DSN_VAR == PG_VAR
SQL = os.path.join(HERE, "..", "sql")
M432 = os.path.join(SQL, "432_activity_hourly.sql")
R432 = os.path.join(SQL, "rollback_432_activity_hourly.sql")
CLOSER = "system:expired"
UTC = timezone.utc
NOW_AT = datetime(2026, 3, 10, 10, 30, tzinfo=UTC)        # two days after New York's clock change
_IDS = itertools.count(1)
_N = itertools.count(1)


def _sid():
    return "76561190432%06d" % next(_IDS)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(scope="module")
def case():
    lh._require_live_pg()
    built = {}

    async def build():
        c = harness.CaseSchema(lh.DSN, "adminov")
        await c.__aenter__()
        try:
            await lh._build(c)
        except BaseException:
            await c.__aexit__(None, None, None)
            raise
        built.update(schema=c.schema, own=c.own)
        await c.conn.close()
    _run(build())
    try:
        yield built["schema"]
    finally:
        async def drop():
            conn = await harness.connect_bound(lh.DSN, built["schema"])
            try:
                await harness.drop_case_schema(conn, built["schema"], built["own"])
            finally:
                await conn.close()
        _run(drop())


def _with_sm(schema, body):
    async def go():
        engine = harness.bound_engine(lh.DSN, schema)
        try:
            return await body(async_sessionmaker(engine, expire_on_commit=False))
        finally:
            await engine.dispose()
    return _run(go())


def _go(schema, check):
    """Run one check in a transaction of its own that is rolled back."""
    async def body(sm):
        async with sm() as db:
            try:
                await db.execute(text("SET LOCAL TIME ZONE 'America/New_York'"))
                return await check(db)
            finally:
                await db.rollback()
    ao._usual["at"] = None
    return _with_sm(schema, body)


# -- rows ---------------------------------------------------------------------

async def ins(db, table, **values):
    return await lh._insert(db, table, values)


async def player(db, **extra):
    pid, sid = uuid.uuid4(), extra.pop("steam_id", None) or _sid()
    await ins(db, "players", id=pid, steam_id=sid,
              display_name=extra.pop("display_name", None) or "Tester " + sid[-4:], **extra)
    return pid, sid


async def admin(db, name="Mod Example"):
    pid, sid = await player(db, display_name=name)
    await ins(db, "admin_users", steam_id=sid)
    return sid


async def db_now(db):
    return (await db.execute(text("SELECT NOW()"))).scalar()


def room():
    return "room-%d" % next(_N)


async def game(db, table, at, *, created=None, **extra):
    """One game row ended at `at`; its created_at is another day's."""
    ids = []
    for _ in range(4):
        ids.append((await player(db))[0])
    base = {"photon_room_id": room(), "ended_at": at, "created_at": created or NOW_AT - timedelta(days=200)}
    if table == "matches":
        base.update(player1_id=ids[0], player2_id=ids[1], p1_rounds_won=5, p2_rounds_won=3,
                    winner_id=ids[0], is_ranked=True)
    elif table == "team_matches":
        base.update(t1a_id=ids[0], t1b_id=ids[1], t2a_id=ids[2], t2b_id=ids[3], winner_team=1)
    elif table == "ovt_matches":
        base.update(solo_id=ids[0], duo_a_id=ids[1], duo_b_id=ids[2], winner_side=1)
    else:
        base.update(player_count=3, game_number=1)
    base.update(extra)
    return await ins(db, table, **base)


async def build(db, **kw):
    args = {"online": 3, "maintenance": False, "log": main._modlog_answer,
            "fresh_s": main.SPECTATE_ATTEST_FRESH_SECONDS, "now": NOW_AT}
    args.update(kw)
    return await ao.build(db, **args)


def day(i, **kw):
    """The instant `kw` after 00:00Z of the axis's day i (0 the oldest)."""
    return datetime(2026, 3, 10, tzinfo=UTC) - timedelta(days=29 - i) + timedelta(**kw)


# The contract's keys of the overview, in full.
KEYS = set("""now build online queue_1v1 queue_2v2 queue_1v2 queue_ffa live_games active_bans bans_ending_7d
active_mutes games_today games_avg7 dc_today dc_avg7 lockdown alert maintenance wait_player_reports
wait_player_reports_at wait_bug_reports wait_bug_reports_at wait_held wait_held_at wait_flagged wait_flagged_at
wait_mail_reports wait_mail_reports_at wait_cosmetics wait_cosmetics_at days g_ranked g_2v2 g_1v2 g_ffa g_casual
new_players dcs m_bans m_mutes m_deleted m_results m_reversed m_other hours h_online h_queue months b_month
versions version_players last""".split())
SERIES = ("g_ranked", "g_2v2", "g_1v2", "g_ffa", "g_casual", "new_players", "dcs", "m_bans", "m_mutes",
          "m_deleted", "m_results", "m_reversed", "m_other")


# -- the overview's checks ------------------------------------------------------

async def check_empty(db):
    """Every table empty: zeroes where the server measures, null where it
    does not, every axis complete."""
    a = await build(db, online=None)
    assert set(a) == KEYS, (KEYS - set(a), set(a) - KEYS)
    assert a["build"] == 1 and a["online"] is None and a["now"] == "2026-03-10T10:30:00Z"
    for k in ("queue_1v1", "queue_2v2", "queue_1v2", "queue_ffa", "live_games", "active_bans", "bans_ending_7d",
              "active_mutes", "games_today", "dc_today", "lockdown", "maintenance", "wait_bug_reports", "wait_held",
              "wait_flagged", "wait_mail_reports", "wait_cosmetics", "wait_player_reports"):
        assert a[k] == 0 and type(a[k]) is int, (k, a[k])
    assert (a["games_avg7"], a["dc_avg7"], a["alert"]) == (0.0, 0.0, "")
    for k in KEYS:
        if k.startswith("wait_") and k.endswith("_at"):
            assert a[k] is None, k
    assert len(a["days"]) == 30 and a["days"][0] == "2026-02-09" and a["days"][-1] == "2026-03-10"
    for k in SERIES:
        assert a[k] == [0] * 30, (k, a[k])
    assert len(a["hours"]) == 168 and a["hours"][-1] == "2026-03-10T10:00:00Z"
    assert a["h_online"] == [None] * 168 and a["h_queue"] == [None] * 168
    assert len(a["months"]) == 12 and (a["months"][0], a["months"][-1]) == ("2025-04", "2026-03")
    assert a["b_month"] == [0] * 12 and a["versions"] == [] and a["version_players"] == [] and a["last"] == []


async def ffa_seat(db, lobby, status, polled):
    """A player's FFA row; `lobby` None = in no lobby."""
    pid, sid = await player(db)
    seat = {"series_id": lobby} if lobby else {}
    await ins(db, "ffa_queue", player_id=pid, steam_id=sid, display_name="Q", status=status,
              last_polled=polled, **seat)


async def ffa_lobby(db, status):
    lid = uuid.uuid4()
    await ins(db, "ffa_lobbies", id=lid, status=status)
    return lid


async def check_ffa_waiting(db):
    """The players of open FFA lobbies, 75 s fresh. None are: a silent one, one
    whose lobby closed ('searching', in no lobby), a seat of a lobby that is no
    longer open, a seat locked for a game."""
    now = await db_now(db)
    opened, active = await ffa_lobby(db, "open"), await ffa_lobby(db, "active")
    for lobby, status, age in [(opened, "lobby", 74)] * 4 + [
            (opened, "lobby", 76), (None, "searching", 0), (active, "lobby", 0), (opened, "ready_join", 0)]:
        await ffa_seat(db, lobby, status, now - timedelta(seconds=age))
    a = await build(db)
    assert a["queue_ffa"] == 4, a["queue_ffa"]


async def check_queues(db):
    """Each queue by its own freshness rule, one second inside and outside."""
    now = await db_now(db)
    want = {"queue_1v1": ("ranked_queue", 30, 1), "queue_2v2": ("team_queue", 90, 2),
            "queue_1v2": ("ovt_queue", 75, 3)}
    for table, limit, n in want.values():
        rows = [("searching", limit - 1)] * n + [("searching", limit + 1), ("matched", 0)]
        for status, age in rows:
            pid, sid = await player(db)
            await ins(db, table, player_id=pid, steam_id=sid, display_name="Q", status=status,
                      last_polled=now - timedelta(seconds=age))
    a = await build(db, maintenance=True, online=41)
    assert {k: a[k] for k in want} == {k: v[2] for k, v in want.items()}, {k: a[k] for k in want}
    assert a["online"] == 41 and a["maintenance"] == 1


async def check_live_games(db):
    now = await db_now(db)
    for age, ended in ((149, None), (0, None), (151, None), (0, now)):
        extra = {"ended_at": ended} if ended else {}
        await ins(db, "spectate_games", mode="1v1", room_name=room(), fighter_target=2, room_capacity=4,
                  spectator_cap=2, protocol_min=1, last_attest_at=now - timedelta(seconds=age), **extra)
    a = await build(db)
    assert a["live_games"] == 2, a["live_games"]


async def ban(db, sid, by, start, end, **extra):
    return await ins(db, "player_bans", steam_id=sid, reason="griefing", banned_by_steam_id=by, banned_at=start,
                     expires_at=end, **extra)


async def check_bans(db):
    now, m = await db_now(db), await admin(db)
    d = timedelta(days=1)
    for end, extra in ((now + 6 * d, {}), (now + 8 * d, {}), (now + 7 * d, {}), (now - d, {}),
                       (now + 3 * d, {"unbanned_at": now, "unbanned_by_steam_id": m})):
        await ban(db, _sid(), m, now - 10 * d, end, **extra)
    a = await build(db)
    assert (a["active_bans"], a["bans_ending_7d"]) == (3, 2), (a["active_bans"], a["bans_ending_7d"])


async def check_mutes(db):
    """Chat mutes and bridge mutes apart and added: 2 + 3; a mute run out
    and a revoked one are none."""
    now = await db_now(db)
    h = timedelta(hours=1)
    late = [{"expires_at": now - h}, {"revoked_at": now - h}, {"revoked_at": now - h, "expires_at": now + h}]
    for extra in [{}, {"expires_at": now + h}] + late:
        await ins(db, "chat_mutes", steam_id=_sid(), channel="ALL", **extra)
    for extra in [{}, {}, {"expires_at": now + h}] + late:
        await ins(db, "bridge_mutes", platform="twitch", platform_user_id=room(), muted_by="x", **extra)
    a = await build(db)
    assert a["active_mutes"] == 5, a["active_mutes"]


async def check_lockdown_and_alert(db):
    now = await db_now(db)
    h = timedelta(hours=1)
    await db.execute(text("DELETE FROM runtime_settings WHERE key = 'chat_lockdown'"))
    await ins(db, "runtime_settings", key="chat_lockdown", value=" 1 ")
    for msg, at, extra in (("old", now - 5 * h, {}), ("live", now - 4 * h, {"expires_at": now + h}),
                           ("ended", now - 3 * h, {"expires_at": now - h}),
                           ("revoked", now - 2 * h, {"revoked_at": now - h})):
        await ins(db, "admin_alerts", admin_steam_id="x", category="info", message=msg, created_at=at, **extra)
    a = await build(db)
    assert (a["lockdown"], a["alert"]) == (1, "live"), (a["lockdown"], a["alert"])
    await db.execute(text("UPDATE runtime_settings SET value = '0' WHERE key = 'chat_lockdown'"))
    assert (await build(db))["lockdown"] == 0


async def report(db, reporter, reported, at, status="open", **extra):
    """One player report filed at `at`; a closed one was closed then."""
    values = {"reason": "cheating", "game_kind": "1v1", "details": "", **({} if status == "open" else {"closed_at": at})}
    values.update(extra)
    return await ins(db, "player_reports", id=uuid.uuid4(), reporter_id=reporter, reported_id=reported, created_at=at,
                     game_id=uuid.uuid4(), game_ended_at=at, status=status,
                     **values)      # no closing time for an open one: the shared insert writes NOW() for a None


async def check_waiting(db):
    """Each list's own predicate, and the oldest waiting row's time."""
    now = await db_now(db)

    def h(n):
        return now - timedelta(hours=n)
    for status, kind, at in (("open", "report", h(5)), ("open", "report", h(6)), ("open", "auto", h(9)),
                             ("fixed", "report", h(10))):
        extra = {"bug_number": -next(_N)} if kind == "auto" else {"bug_number": 900000 + next(_N)}
        await ins(db, "bug_reports", description="d", status=status, kind=kind, created_at=at, **extra)
    for status, at in (("pending", h(7)), ("accepted", h(11))):
        await ins(db, "match_report_quarantine", mode="1v1", reason="r", http_status=409, photon_room_id=room(),
                  payload="{}", status=status, created_at=at)
    m = await game(db, "matches", h(1))
    for at, extra in ((h(3), {}), (h(4), {"reviewed_at": h(1), "restoration_required": True}), (h(12), {"reviewed_at": h(1)})):
        await ins(db, "flagged_matches", match_id=m["id"], flag_reason="r", player_steam_ids=[], created_at=at, **extra)
    subj, _ = await player(db)
    for status, at in (("open", h(2)), ("resolved", h(13)), ("dismissed", h(14))):
        await ins(db, "moderation_cases", kind="mail", subject_player_id=subj, evidence="{}", bucket_key=room(),
                  status=status, created_at=at)
    _, art = await player(db)
    await ins(db, "artist_users", steam_id=art)
    for status, placed, created, extra in (
            ("pending", "approved", h(8), {}), ("approved", "pending", h(40), {"placement_submitted_at": h(1)}),
            ("approved", "approved", h(50), {}), ("denied", "pending", h(60), {})):
        await ins(db, "cosmetic_submissions", artist_steam_id=art, name="n", slot="hat", png_data=b"x", png_bytes=1,
                  status=status, placement_status=placed, created_at=created, submission_fingerprint=room(), **extra)
    by, _ = await player(db)
    for status, at in (("open", h(15)), ("open", h(16)), ("dismissed", h(17)), ("actioned", h(18))):
        await report(db, by, subj, at, status)
    a = await build(db)
    got = {k: (a["wait_" + k], a[f"wait_{k}_at"]) for k in ao._WAIT_KEYS}
    assert got == {"player_reports": (2, ao.iso(h(16))),
                   "bug_reports": (2, ao.iso(h(6))), "held": (1, ao.iso(h(7))), "flagged": (2, ao.iso(h(4))),
                   "mail_reports": (1, ao.iso(h(2))), "cosmetics": (2, ao.iso(h(8)))}, got


async def check_days(db):
    """The thirty days: each key on its own day, the day's edge at
    23:59:59.999Z, the voided games and the deleted account left out, a game
    in two tables counted once."""
    edge = timedelta(hours=23, minutes=59, seconds=59, milliseconds=999)
    await game(db, "matches", day(0))                                  # 00:00Z of the oldest day
    await game(db, "matches", day(-1) + edge)                          # the day before the axis
    await game(db, "matches", day(28) + edge)
    await game(db, "matches", day(29))
    await game(db, "matches", day(29) + edge)
    await game(db, "matches", day(30))                                 # tomorrow
    for i, n in ((10, 2), (11, 1)):
        for _ in range(n):
            await game(db, "matches", day(i, hours=3), is_ranked=False)
    await game(db, "matches", day(12, hours=3), invalidated_at=NOW_AT)
    for table, i, n in (("team_matches", 13, 2), ("ovt_matches", 14, 3), ("ffa_matches", 15, 4)):
        for k in range(n):
            # the first of each stands in matches too: the 1v1 row is not counted
            g = await game(db, table, day(i, hours=2))
            if k == 0:
                await game(db, "matches", day(i, hours=2), photon_room_id=g["photon_room_id"])
        await game(db, table, day(i, hours=2), invalidated_at=NOW_AT)
    for i, extra in ((16, {}), (16, {}), (17, {"deleted_at": NOW_AT})):
        await player(db, steam_auth_seen_at=day(i) + edge, first_seen=day(3), **extra)
    for k in range(2):
        a, b = (await player(db))[0], (await player(db))[0]
        s = await ins(db, "ranked_series", player1_id=a, player2_id=b, status="completed")
        await ins(db, "dc_events", series_id=s["id"], disconnected_player_id=a, reporter_player_id=b,
                  created_at=day(18, hours=1), leave_anchor_at=day(2))
    a, b = (await player(db))[0], (await player(db))[0]
    for _ in range(3):
        await ins(db, "casual_dc_events", room_id=room(), leaver_id=a, reporter_id=b, created_at=day(19, hours=1))
    await game(db, "team_matches", day(5), dc_player_id=a, dc_at=day(20, hours=1))
    await game(db, "team_matches", day(5), dc_at=day(20, hours=1))      # no player recorded: none
    await game(db, "ovt_matches", day(6), dc_player_id=a, dc_at=day(21, hours=1))
    await game(db, "ovt_matches", day(6), dc_at=day(21, hours=1))
    words = {22: ["ban", "ban_length", "chat_mute", "evidence_report", "cheat_tab_read", "cheat_page_read"], 23: ["chat_purge_user", "record_exclude"],
             24: ["reverse_match", "reverse_series", "unban", "a_word_of_an_old_build"]}
    for i, ws in words.items():
        for w in ws:
            await ins(db, "admin_actions", admin_steam_id="x", action=w, created_at=day(i) + edge,
                      affected_steam_ids=[])
    for part in (1, 2, 3):
        await ins(db, "admin_actions", admin_steam_id="x", action="mail_bulk_grant", created_at=day(25),
                  details='{"batch": "b", "batch_part": %d, "batch_parts": 3}' % part, affected_steam_ids=[])

    a = await build(db)
    got = {k: {i: n for i, n in enumerate(a[k]) if n} for k in SERIES}
    assert got == {
        "g_ranked": {0: 1, 28: 1, 29: 2}, "g_casual": {10: 2, 11: 1}, "g_2v2": {5: 2, 13: 2},
        "g_1v2": {6: 2, 14: 3}, "g_ffa": {15: 4}, "new_players": {16: 2},
        "dcs": {18: 2, 19: 3, 20: 1, 21: 1}, "m_bans": {22: 2}, "m_mutes": {22: 1}, "m_deleted": {23: 1},
        "m_results": {23: 1}, "m_reversed": {24: 2}, "m_other": {24: 2, 25: 1}}, got
    assert a["days"][28] == "2026-03-09" and (a["games_today"], a["dc_today"]) == (2, 0)
    assert a["games_avg7"] == round(1 / 7, 1) and a["dc_avg7"] == 0.0


async def check_day_sums(db):
    """Today's and the seven days' numbers over all five kinds of games."""
    for table, extra in (("matches", {}), ("matches", {"is_ranked": False}), ("team_matches", {}),
                         ("ovt_matches", {}), ("ffa_matches", {})):
        await game(db, table, day(29, hours=1), **extra)
        await game(db, table, day(28, hours=1), **extra)
        await game(db, table, day(22, hours=1), **extra)
        await game(db, table, day(21, hours=1), **extra)               # eight days before: not in the mean
    a, b = (await player(db))[0], (await player(db))[0]
    for i, n in ((29, 2), (28, 3), (22, 1), (21, 9)):
        for _ in range(n):
            await ins(db, "casual_dc_events", room_id=room(), leaver_id=a, reporter_id=b, created_at=day(i))
    r = await build(db)
    assert (r["games_today"], r["games_avg7"], r["dc_today"], r["dc_avg7"]) == (5, 1.4, 2, 0.6), r["games_avg7"]


async def check_hours(db):
    h = timedelta(hours=1)
    last = datetime(2026, 3, 10, 10, tzinfo=UTC)
    for at, on, q in ((last, 7, 2), (last - h, 0, 0), (last - 167 * h, 5, 1), (last - 168 * h, 99, 98),
                      (last + h, 97, 96)):
        await ins(db, "activity_hourly", hour=at, online=on, queue=q)
    a = await build(db)
    assert {i: v for i, v in enumerate(a["h_online"]) if v is not None} == {167: 7, 166: 0, 0: 5}
    assert {i: v for i, v in enumerate(a["h_queue"]) if v is not None} == {167: 2, 166: 0, 0: 1}


async def check_months(db):
    """Bans by the month they were written in; a longer end and a lift write
    no other month's number."""
    m = await admin(db)
    d = timedelta(days=1)
    for start in (datetime(2025, 4, 1, tzinfo=UTC), datetime(2025, 3, 31, 23, 59, 59, 999000, tzinfo=UTC),
                  datetime(2026, 1, 31, 23, 59, 59, 999000, tzinfo=UTC), datetime(2026, 2, 1, tzinfo=UTC),
                  datetime(2026, 3, 1, 0, 30, tzinfo=UTC)):
        await ban(db, _sid(), m, start, start + d, unbanned_at=start + 60 * d, unbanned_by_steam_id=m)
    await ins(db, "admin_actions", admin_steam_id=m, action="ban_length", created_at=NOW_AT, affected_steam_ids=[])
    a = await build(db)
    assert dict(zip(a["months"], a["b_month"])) == {
        **{x: 0 for x in a["months"]}, "2025-04": 1, "2026-01": 1, "2026-02": 1, "2026-03": 1}, a["b_month"]


async def check_versions(db):
    async def signed(version, ago, **extra):
        kw = {} if version is None else {"mod_version": version}
        _, sid = await player(db, **kw, **extra)
        for k, days_ago in enumerate(ago):
            at = NOW_AT - timedelta(days=days_ago)
            await ins(db, "steam_sessions", steam_id=sid, token_hash=hashlib.sha256(
                (sid + str(k)).encode()).hexdigest(), issued_at=at, expires_at=at + timedelta(days=30))
    for _ in range(3):
        await signed("1.41.0", [6.9])
    await signed("1.40.2", [1.0, 2.0])                 # two sessions: one player
    await signed("1.39.0", [7.1])                      # before the seven days
    await signed("1.38.0", [1.0], deleted_at=NOW_AT)   # a deleted account
    await signed("", [1.0])
    await signed(None, [1.0])
    await signed("x" * 16, [1.0])                      # the column holds no longer word
    await signed("1.37.0", [])
    a = await build(db)
    assert (a["versions"], a["version_players"]) == (["1.41.0", "1.40.2", "x" * 16], [3, 1, 1]), \
        (a["versions"], a["version_players"])


async def check_new_player_counted_on_the_stamps_day(db):
    """Errata E4 and E7: an account whose row was made on one UTC day (23:30Z)
    and stamped on the next (00:30Z; one day in the session's time zone,
    America/New_York) is counted on the stamp's UTC day; a second live
    account, made on the first day and never stamped, is in no day's count."""
    await player(db, first_seen=day(20, hours=23, minutes=30), steam_auth_seen_at=day(21, minutes=30))
    await player(db, first_seen=day(20, hours=10))
    a = await build(db)
    got = {i: n for i, n in enumerate(a["new_players"]) if n}
    assert got == {21: 1}, got


def test_an_account_made_on_one_utc_day_and_stamped_on_the_next_is_counted_on_the_stamps_day(case):
    _go(case, check_new_player_counted_on_the_stamps_day)


async def check_versions_and_removed_sessions(db):
    """Erratum E5: an account that holds a sign-in of the last seven days in
    the session table is counted by its row's version; the same account after
    its session rows were removed, as a ban removes them, is not. Another
    account's sign-in of the seven days stands throughout."""
    async def signed(version):
        _, sid = await player(db, mod_version=version)
        at = NOW_AT - timedelta(days=1)
        await ins(db, "steam_sessions", steam_id=sid, token_hash=hashlib.sha256(sid.encode()).hexdigest(),
                  issued_at=at, expires_at=at + timedelta(days=30))
        return sid
    sid = await signed("1.41.0")
    await signed("1.40.2")
    a = await build(db)
    before = dict(zip(a["versions"], a["version_players"]))
    await db.execute(text("DELETE FROM steam_sessions WHERE steam_id = :sid"), {"sid": sid})   # as a ban does
    a = await build(db)
    after = dict(zip(a["versions"], a["version_players"]))
    assert (before, after) == ({"1.41.0": 1, "1.40.2": 1}, {"1.40.2": 1}), (before, after)


def test_version_players_count_an_account_with_a_session_of_the_seven_days_and_not_once_its_sessions_are_removed(case):
    _go(case, check_versions_and_removed_sessions)


async def check_last(db):
    """The last ten records, newest first, the reads left out, as the log's
    page renders them."""
    m = await admin(db, "Mod Alpha")
    _, p = await player(db, display_name="Player One")
    _, q = await player(db, display_name="Player Two")
    for i in range(11):
        await ins(db, "admin_actions", admin_steam_id=m, action="chat_mute", affected_steam_ids=[p],
                  reason="r%d" % i, created_at=NOW_AT + timedelta(minutes=i))
    await ins(db, "admin_actions", admin_steam_id="system", action="chat_automute", affected_steam_ids=[p, q],
              created_at=NOW_AT + timedelta(minutes=20))
    await ins(db, "admin_actions", admin_steam_id=m, action="evidence_report", affected_steam_ids=[p],
              created_at=NOW_AT + timedelta(minutes=30))
    last = (await build(db))["last"]
    assert len(last) == 10 and all(set(x) == {"at", "actor", "action", "who", "why"} for x in last)
    assert [x["why"] for x in last] == [""] + ["r%d" % i for i in range(10, 1, -1)]
    assert last[0]["who"] == "Player One, Player Two" and last[0]["actor"] and last[0]["at"].endswith("Z")
    assert (last[1]["actor"], last[1]["who"]) == ("Mod Alpha", "Player One")
    log = await main._modlog_answer(db, ao._log_filter(10))
    assert [x["action"] for x in last] == [r["action_label"] for r in log["rows"]]


OVERVIEW_CHECKS = [check_empty, check_queues, check_ffa_waiting, check_live_games, check_bans, check_mutes,
                   check_lockdown_and_alert,
                   check_waiting, check_days, check_day_sums, check_hours, check_months, check_versions, check_last]


# -- the ended bans -------------------------------------------------------------

async def ended(db, **kw):
    args = {"limit": 20, "offset": 0, "search": "", "closer": CLOSER, "actor_name": main._modlog_actor_name}
    args.update(kw)
    return await ao.ended_bans(db, **args)


async def _ended_world(db):
    now, d = await db_now(db), timedelta(days=1)
    m1, m2 = await admin(db, "Mod Alpha"), await admin(db, "Mod Beta")
    w = {"now": now, "d": d, "m1": m1}
    _, w["ran"] = await player(db, display_name="Ran Out")
    _, w["lift"] = await player(db, display_name="Lifted 50%")
    _, w["repl"] = await player(db, display_name="Replaced_X")
    _, w["dele"] = await player(db, display_name="Deleted Account", deleted_at=now)
    _, w["act"] = await player(db, display_name="Active One")
    w["none"] = _sid()
    b = {}
    b["ran"] = await ban(db, w["ran"], m1, now - 9 * d, now - 2 * d)
    b["lift"] = await ban(db, w["lift"], m1, now - 9 * d, now + 5 * d, unbanned_at=now - 1 * d,
                          unbanned_by_steam_id=m2)
    b["late"] = await ban(db, w["lift"], m1, now - 30 * d, now - 20 * d, unbanned_at=now - 10 * d,
                          unbanned_by_steam_id=m2)      # a lift written after its expiry: the server writes none today
    b["repl"] = await ban(db, w["repl"], m1, now - 9 * d, now - 3 * d, unbanned_at=now - 3 * d,
                          unbanned_by_steam_id=CLOSER)
    b["later"] = await ban(db, w["repl"], m1, now - 2 * d, now + 5 * d)  # the ban that closed it: active
    b["dele"] = await ban(db, w["dele"], m1, now - 9 * d, now - 4 * d)
    b["none"] = await ban(db, w["none"], m1, now - 9 * d, now - 5 * d)
    b["act"] = await ban(db, w["act"], m1, now - 9 * d, now + d)
    w["b"] = b
    return w


async def check_ended(db):
    assert await ended(db) == {"bans": [], "total": 0}
    w = await _ended_world(db)
    now, d, b = w["now"], w["d"], w["b"]
    a = await ended(db)
    assert a["total"] == 6 and [x["ban_id"] for x in a["bans"]] == [
        str(b[k]["id"]) for k in ("lift", "ran", "repl", "dele", "none", "late")], [x["how"] for x in a["bans"]]
    assert [x["how"] for x in a["bans"]] == ["lifted", "ended", "replaced", "ended", "ended", "ended"]
    assert [x["ended_by_name"] for x in a["bans"]] == ["Mod Beta", None, None, None, None, None]
    assert [x["display_name"] for x in a["bans"]] == ["Lifted 50%", "Ran Out", "Replaced_X", None, None, "Lifted 50%"]
    assert [x["ended_at"] for x in a["bans"]] == [ao.iso(now - n * d) for n in (1, 2, 3, 4, 5, 20)]
    first = a["bans"][0]
    assert first == {"ban_id": str(b["lift"]["id"]), "steam_id": w["lift"], "display_name": "Lifted 50%",
                     "reason": "griefing", "banned_at": ao.iso(now - 9 * d), "banned_by_name": "Mod Alpha",
                     "expires_at": ao.iso(now + 5 * d), "ended_at": ao.iso(now - d), "how": "lifted",
                     "ended_by_name": "Mod Beta"}


async def check_ended_page_and_search(db):
    w = await _ended_world(db)

    async def ids(**kw):
        a = await ended(db, **kw)
        return a["total"], [x["steam_id"] for x in a["bans"]]
    assert await ids(limit=2) == (6, [w["lift"], w["ran"]])
    assert await ids(limit=2, offset=4) == (6, [w["none"], w["lift"]])
    assert await ids(offset=6) == (6, [])
    assert await ids(search="ran o") == (1, [w["ran"]])
    assert await ids(search="50%") == (2, [w["lift"], w["lift"]])       # the wildcard is text
    assert await ids(search="d_") == (1, [w["repl"]])
    assert await ids(search="%") == (2, [w["lift"], w["lift"]])
    assert await ids(search=w["none"][-6:]) == (1, [w["none"]])
    assert await ids(search="Deleted Account") == (0, [])               # no name of a deleted account is searched
    assert await ids(search="no such name") == (0, [])


ENDED_KEYS = {"ban_id", "steam_id", "display_name", "reason", "banned_at", "banned_by_name", "expires_at", "ended_at",
              "how", "ended_by_name"}


async def check_ended_kept_name(db):
    """display_name of an ended ban (CONTRACT-ADMIN-1124 section 2): the live
    row's name where a live row stands, the kept name losing to it; else the
    name kept with the ban (migration 429), for a deleted account and for an
    id with no account row; else null. No other key is answered."""
    now, d = await db_now(db), timedelta(days=1)
    m = await admin(db, "Mod Gamma")
    _, live = await player(db, display_name="Live Now")
    _, gone = await player(db, display_name="Gone Live", deleted_at=now)
    none, bare = _sid(), _sid()
    await ban(db, live, m, now - 9 * d, now - 2 * d, display_name_at_ban="Kept Old")
    await ban(db, gone, m, now - 9 * d, now - 3 * d, display_name_at_ban="Kept Gone")
    await ban(db, none, m, now - 9 * d, now - 4 * d, display_name_at_ban="Kept Nobody")
    await ban(db, bare, m, now - 9 * d, now - 5 * d)
    a = await ended(db)
    by = {x["steam_id"]: x["display_name"] for x in a["bans"]}
    assert (a["total"], by[live], by[gone], by[none], by[bare]) == (4, "Live Now", "Kept Gone", "Kept Nobody", None), by
    assert all(set(x) == ENDED_KEYS for x in a["bans"]), [sorted(x) for x in a["bans"]]


async def check_ended_search_kept_name_not_details(db):
    """The search finds a row by its kept name where no live row stands, never
    by a word that stands only in a ban's details, never by a deleted account's
    own name; the total is the search's own count, whatever the page."""
    now, d = await db_now(db), timedelta(days=1)
    m = await admin(db, "Mod Delta")
    _, gone = await player(db, display_name="Gone Live", deleted_at=now)
    _, live = await player(db, display_name="Live Now")
    none = _sid()
    await ban(db, gone, m, now - 9 * d, now - 3 * d, display_name_at_ban="Kept Gone 9z", details="Only Words Here")
    await ban(db, none, m, now - 9 * d, now - 4 * d, display_name_at_ban="Kept 9z Nobody")
    await ban(db, live, m, now - 9 * d, now - 5 * d, details="9z in the details alone")

    async def ids(**kw):
        a = await ended(db, **kw)
        return a["total"], [x["steam_id"] for x in a["bans"]]
    assert await ids(search="kept gone") == (1, [gone])               # by the kept name alone: no live row
    assert await ids(search="only words") == (0, [])                  # a word only in the details
    assert await ids(search="gone live") == (0, [])                   # a deleted account's own name
    assert await ids(search="9z") == (2, [gone, none])                # not the row whose details hold it
    assert await ids(search="9z", limit=1) == (2, [gone])
    assert await ids(search="9z", limit=1, offset=1) == (2, [none])
    assert await ids(search="live now") == (1, [live])


# -- one player -----------------------------------------------------------------

async def pfile(db, sid, **kw):
    args = {"online": False, "rank_info": main._rank_info, "level_from_xp": main.level_from_xp,
            "default_rating": main.GLICKO2_DEFAULT_RATING, "purged": main._is_steam_id_purged,
            "log": main._modlog_answer, "actor_name": main._modlog_actor_name, "closer": CLOSER,
            "fresh_s": main.SPECTATE_ATTEST_FRESH_SECONDS}
    args.update(kw)
    return await ao.player_file(db, sid, **args)


FILE_KEYS = set("""steam_id display_name account presence last_seen first_seen mod_version rating rank level
games_ranked games_casual dc_share dc_share_usual reports_by_players held reversed bans mutes reports log
bans_total mutes_total reports_total log_total""".split())


async def _file_world(db):
    now, d = await db_now(db), timedelta(days=1)
    m = await admin(db, "Mod Alpha")
    pid, sid = await player(db, display_name="File Player", mod_version="1.41.0", total_xp=2500,
                            ranked_dc_count=3, first_seen=now - 50 * d, last_seen=now - d)
    oid, osid = await player(db, display_name="Other")
    await ins(db, "glicko_ratings", player_id=pid, rating=1712.34, rating_deviation=60.0, volatility=0.06)
    for k in range(4):                                   # decided: three won, one lost as the second seat
        one, two = (pid, oid) if k < 3 else (oid, pid)
        await ins(db, "ranked_series", player1_id=one, player2_id=two, status="completed", winner_id=one,
                  completed_at=now)
    open_s = await ins(db, "ranked_series", player1_id=pid, player2_id=oid, status="active")
    await ins(db, "ranked_series", player1_id=pid, player2_id=oid, status="completed", completed_at=now)
    for ranked, legacy, winner in ((True, True, True), (True, True, False), (True, False, True), (False, True, True),
                                   (False, True, True)):
        extra = {} if legacy else {"series_id": open_s["id"]}
        if winner:
            extra["winner_id"] = oid
        await ins(db, "matches", player1_id=oid, player2_id=pid, p1_rounds_won=5, p2_rounds_won=1,
                  photon_room_id=room(), is_ranked=ranked, ended_at=now - d, **extra)
    # a voided series and voided games: in no number of the file, as on the page
    void = {"invalidated_at": now, "invalidation_reason": "ao_test"}
    await ins(db, "ranked_series", player1_id=pid, player2_id=oid, status="completed", winner_id=pid,
              completed_at=now, **void)
    for ranked in (True, False):
        await ins(db, "matches", player1_id=pid, player2_id=oid, p1_rounds_won=5, p2_rounds_won=1, winner_id=pid,
                  photon_room_id=room(), is_ranked=ranked, ended_at=now - d, **void)
    return {"now": now, "d": d, "m": m, "pid": pid, "sid": sid, "oid": oid, "osid": osid, "series": open_s["id"]}


async def check_file_numbers(db):
    w = await _file_world(db)
    a = await pfile(db, w["sid"])
    assert set(a) == FILE_KEYS, (FILE_KEYS - set(a), set(a) - FILE_KEYS)
    page = await main.get_player_stats(steam_id=w["sid"], viewer_steam_id=None, db=db)
    p = page if isinstance(page, dict) else page.model_dump()
    assert (a["rating"], a["rank"], a["level"]) == (p["rating"], p["rank_name"], p["level"]), (a["rank"], p["rank_name"])
    assert a["rating"] == 1712.3
    decided = p["ranked_series_wins"] + p["ranked_series_losses"]
    assert a["dc_share"] == round(p["ranked_dc_count"] / (decided + p["ranked_dc_count"]), 4) == round(3 / 8, 4), \
        (a["dc_share"], decided)
    assert (a["games_ranked"], a["games_casual"]) == (3, 2) and sum((3, 2)) == p["total_matches"]
    assert (a["account"], a["display_name"], a["mod_version"]) == ("live", "File Player", "1.41.0")
    assert (a["last_seen"], a["first_seen"]) == (ao.iso(w["now"] - w["d"]), ao.iso(w["now"] - 50 * w["d"]))
    assert a["reports_by_players"] == 0 and a["reports"] == [] and a["dc_share_usual"] is None
    _, fresh = await player(db)
    # the share of three players beside the page's own three numbers: one with
    # a completed series, one with a ranked game of no series, one with neither
    lone, lone_sid = await player(db, ranked_dc_count=2)
    await ins(db, "matches", player1_id=lone, player2_id=w["oid"], p1_rounds_won=5, p2_rounds_won=1, winner_id=lone,
              photon_room_id=room(), is_ranked=True, ended_at=w["now"])
    for s, share in ((w["sid"], 3 / 8), (lone_sid, 2 / 3), (fresh, None)):
        pg = await main.get_player_stats(steam_id=s, viewer_steam_id=None, db=db)
        pg = pg if isinstance(pg, dict) else pg.model_dump()
        dc, won, lost = pg["ranked_dc_count"], pg["ranked_series_wins"], pg["ranked_series_losses"]
        want = round(dc / (won + lost + dc), 4) if won + lost + dc else None
        got = (await pfile(db, s))["dc_share"]
        assert got == want == (None if share is None else round(share, 4)), (got, want, share, dc, won, lost)
    b = await pfile(db, fresh)
    assert (b["rating"], b["dc_share"], b["games_ranked"], b["held"], b["reversed"]) == (
        main.GLICKO2_DEFAULT_RATING, None, 0, 0, 0) and b["rank"] and b["bans"] == [] and b["log"] == []


async def check_file_presence(db):
    w = await _file_world(db)
    now = w["now"]

    async def say(**kw):
        return (await pfile(db, w["sid"], **kw))["presence"]
    assert [await say(online=x) for x in (True, False, None)] == ["online", "offline", None]
    for roster, age, extra in ((w["osid"] + "0," + w["sid"] + "9", 0, {}), (w["sid"], 151, {}),
                               (w["sid"], 0, {"ended_at": now})):
        await ins(db, "spectate_games", mode="1v1", room_name=room(), fighter_target=2, room_capacity=4,
                  spectator_cap=2, protocol_min=1, roster=roster, last_attest_at=now - timedelta(seconds=age), **extra)
    assert await say(online=True) == "online"
    await ins(db, "spectate_games", mode="1v1", room_name=room(), fighter_target=2, room_capacity=4, spectator_cap=2,
              protocol_min=1, roster=w["osid"] + "," + w["sid"], last_attest_at=now - timedelta(seconds=149))
    assert await say(online=True) == "in_game" and await say(online=None) is None


async def check_file_held_and_reversed(db):
    w = await _file_world(db)
    for status, ids in (("pending", [w["oid"], w["pid"]]), ("pending", [w["pid"]]), ("accepted", [w["pid"]]),
                        ("pending", [w["oid"]])):
        await ins(db, "match_report_quarantine", mode="1v1", reason="r", http_status=409, photon_room_id=room(),
                  payload="{}", status=status, player_ids=ids)
    s1, s2, s3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    for word, series, who in (("reverse_series", s1, [w["sid"], w["osid"]]), ("reverse_series", s1, [w["sid"]]),
                              ("reverse_team_series", s2, [w["sid"]]), ("reverse_match", s3, [w["sid"]]),
                              ("reverse_series", s3, [w["osid"]])):
        await ins(db, "admin_actions", admin_steam_id=w["m"], action=word, target_series_id=series,
                  affected_steam_ids=who)
    a = await pfile(db, w["sid"])
    assert (a["held"], a["reversed"]) == (2, 2), (a["held"], a["reversed"])


async def check_file_record(db):
    """Bans of each how, the active one's end null; mutes; the log's rows."""
    w = await _file_world(db)
    now, d, sid, m = w["now"], w["d"], w["sid"], w["m"]
    await ban(db, sid, m, now - 40 * d, now - 35 * d, unbanned_at=now - 35 * d, unbanned_by_steam_id=CLOSER)
    await ban(db, sid, m, now - 30 * d, now - 25 * d, unbanned_at=now - 28 * d, unbanned_by_steam_id=m)
    await ban(db, sid, m, now - d, now + d)
    await ban(db, w["osid"], m, now - 9 * d, now - 8 * d)
    await ins(db, "chat_mutes", steam_id=sid, channel="ALL", muted_by_steam_id=m, reason="spam", created_at=now - d,
              expires_at=now - timedelta(hours=1), revoked_at=now - timedelta(hours=2))
    await ins(db, "chat_mutes", steam_id=sid, channel="ALL", muted_by_steam_id="system", created_at=now - 2 * d)
    await ins(db, "chat_mutes", steam_id=w["osid"], channel="ALL", muted_by_steam_id=m)
    for k in range(22):
        await ins(db, "chat_mutes", steam_id=sid, channel="ALL", muted_by_steam_id=m, created_at=now - (60 + k) * d)
        await ins(db, "admin_actions", admin_steam_id=m, action="chat_mute", affected_steam_ids=[sid],
                  reason="r%d" % k, created_at=now - timedelta(minutes=k))
    await ins(db, "admin_actions", admin_steam_id=m, action="evidence_report", affected_steam_ids=[sid])
    await ins(db, "admin_actions", admin_steam_id=m, action="ban", affected_steam_ids=[w["osid"]], reason="other")
    a = await pfile(db, sid)
    assert [(x["how"], x["ended_at"]) for x in a["bans"]] == [
        ("active", None), ("lifted", ao.iso(now - 28 * d)), ("replaced", ao.iso(now - 35 * d))], a["bans"]
    assert a["bans"][0] == {"banned_at": ao.iso(now - d), "ended_at": None, "expires_at": ao.iso(now + d),
                            "how": "active", "reason": "griefing", "banned_by_name": "Mod Alpha"}
    assert len(a["mutes"]) == 20 and a["mutes"][0] == {
        "at": ao.iso(now - d), "until": ao.iso(now - timedelta(hours=1)),
        "revoked_at": ao.iso(now - timedelta(hours=2)), "reason": "spam", "by_name": "Mod Alpha"}, a["mutes"][0]
    assert a["mutes"][1]["until"] is None and a["mutes"][1]["by_name"]
    assert a["mutes"][-1]["at"] == ao.iso(now - 77 * d)
    assert [x["why"] for x in a["log"]] == ["r%d" % k for k in range(20)]
    assert all(set(x) == {"at", "actor", "action", "why"} and x["actor"] == "Mod Alpha" for x in a["log"])
    totals = ("bans_total", "mutes_total", "reports_total", "log_total")   # every row, those not listed too
    assert [a[k] for k in totals] == [3, 24, 0, 22], [a[k] for k in totals]
    run_out = await pfile(db, w["osid"])
    assert [x["how"] for x in run_out["bans"]] == ["ended"]
    assert [run_out[k] for k in totals] == [1, 1, 0, 1], [run_out[k] for k in totals]


async def check_file_accounts(db):
    """A deleted account and an id no account holds answer when a ban row
    names them; otherwise no answer."""
    w = await _file_world(db)
    now, d = w["now"], w["d"]
    gone, never = _sid(), _sid()
    assert await pfile(db, gone) is None and await pfile(db, never) is None
    _, dele = await player(db, display_name="Deleted Account", deleted_at=now, total_xp=99)
    assert await pfile(db, dele) is None
    for s in (gone, never, dele):
        await ban(db, s, w["m"], now - 9 * d, now - 4 * d)

    async def purged(db_, sid):
        return sid == gone
    for s, account in ((gone, "deleted"), (dele, "deleted"), (never, "none")):
        a = await pfile(db, s, purged=purged)
        assert set(a) == FILE_KEYS and (a["account"], a["display_name"]) == (account, None), (s, a["account"])
        assert all(a[k] is None for k in ("rating", "rank", "level", "games_ranked", "games_casual", "dc_share",
                                          "held", "reversed", "last_seen", "first_seen", "mod_version",
                                          "reports_by_players")) and a["reports"] == []
        assert [x["how"] for x in a["bans"]] == ["ended"]
        assert (a["bans_total"], a["mutes_total"], a["reports_total"], a["log_total"]) == (1, 0, 0, 0), s
    assert await pfile(db, _sid(), purged=purged) is None              # another account's ban names no one else


async def check_usual(db):
    """The middle share of the live players with at least twenty ranked 1v1
    games; the stats page's numbers make each share."""
    assert await ao.dc_share_usual(db) is None
    ao._usual["at"] = None
    now = await db_now(db)
    foe = (await player(db))[0]

    async def one(games, dcs, series, **extra):
        pid, _ = await player(db, ranked_dc_count=dcs, **extra)
        s = await ins(db, "ranked_series", player1_id=pid, player2_id=foe, status="active")
        for k in range(games):
            kw = {} if k < games - 4 else {"series_id": s["id"]}        # four games of a series: no legacy result
            one_, two_ = (foe, pid) if k % 4 else (pid, foe)
            await ins(db, "matches", player1_id=one_, player2_id=two_, p1_rounds_won=5, p2_rounds_won=1,
                      winner_id=pid, photon_room_id=room(), is_ranked=True, ended_at=now, **kw)
        for k in range(series):
            one_, two_ = (foe, pid) if k % 4 else (pid, foe)
            await ins(db, "ranked_series", player1_id=one_, player2_id=two_, status="completed", winner_id=pid,
                      completed_at=now)
        return pid
    void = {"invalidated_at": now, "invalidation_reason": "ao_test"}
    first = await one(20, 4, 4)            # 4 / (16 + 4 + 4), and a voided series is none of the four
    for one_, two_ in ((first, foe), (foe, first)):
        await ins(db, "ranked_series", player1_id=one_, player2_id=two_, status="completed", winner_id=first,
                  completed_at=now, **void)
    await one(20, 0, 2)                    # 0
    await one(24, 12, 16)                  # 12 / (20 + 16 + 12)
    short = await one(19, 50, 0)           # under twenty games: a voided game is not the twentieth
    for one_, two_ in ((short, foe), (foe, short)):
        await ins(db, "matches", player1_id=one_, player2_id=two_, p1_rounds_won=5, p2_rounds_won=1, winner_id=short,
                  photon_room_id=room(), is_ranked=True, ended_at=now, **void)
    await one(20, 60, 0, deleted_at=now)   # deleted
    # `foe` has every game above: 103 ranked games, no disconnect, so a fourth share of 0
    v = await ao.dc_share_usual(db)
    assert v == round((0 + 4 / 24) / 2, 4), v
    await one(20, 60, 0)
    assert await ao.dc_share_usual(db) == v                             # kept in the process
    ao._usual["at"] = None
    assert await ao.dc_share_usual(db) == round(4 / 24, 4)


async def check_usual_is_the_files_share(db):
    """One player past USUAL_MIN_GAMES: the middle share is that player's
    dc_share of the file, so the two statements hold one share."""
    now = await db_now(db)
    foes = [(await player(db))[0] for _ in range(4)]
    pid, sid = await player(db, ranked_dc_count=5)
    for k in range(ao.USUAL_MIN_GAMES):
        s = await ins(db, "ranked_series", player1_id=pid, player2_id=foes[k % 4], status="active") if k < 6 else None
        kw = {"series_id": s["id"]} if s else {}
        one_, two_ = (foes[k % 4], pid) if k % 3 else (pid, foes[k % 4])
        await ins(db, "matches", player1_id=one_, player2_id=two_, p1_rounds_won=5, p2_rounds_won=1, winner_id=pid,
                  photon_room_id=room(), is_ranked=True, ended_at=now, **kw)
    for k in range(3):
        await ins(db, "ranked_series", player1_id=foes[k], player2_id=pid, status="completed", winner_id=foes[k],
                  completed_at=now)
    a = await pfile(db, sid)
    assert a["dc_share"] == a["dc_share_usual"] == round(5 / (14 + 3 + 5), 4), (a["dc_share"], a["dc_share_usual"])


async def check_dcs_of_voided_series(db):
    """RED BEFORE: seven disconnects were taken, three count. One is older than
    dc_events, one stands in a live series, one in a series that ended because
    no game was reported; the other four series were voided since, by a person's
    own words, by a ban, by the check, and one with no reason. The other seat's
    row in one of the four is that seat's own, and a sum that was put lower by
    hand shows no number below 0. The player's page, the staff file and the
    usual share hold one number, and the stored sums stay."""
    now = await db_now(db)
    pid, sid = await player(db, ranked_dc_count=7)
    foe, foe_sid = await player(db, ranked_dc_count=2)
    low, low_sid = await player(db)
    for state, void in (("active", {}), ("abandoned", {"invalidation_reason": "no_match_reported"}),
                        ("completed", {"invalidation_reason": "the wrong player was named"}),
                        ("abandoned", {"invalidation_reason": "member_banned"}),
                        ("completed", {"invalidation_reason": "short_duration_pattern_retro"}),
                        ("active", {"invalidated_at": now})):
        when = {} if not void else {"invalidated_at": now}
        s = await ins(db, "ranked_series", player1_id=foe, player2_id=pid, status=state, **{**void, **when})
        await ins(db, "dc_events", series_id=s["id"], disconnected_player_id=pid, reporter_player_id=foe)
    for who in (foe, low):
        await ins(db, "dc_events", series_id=s["id"], disconnected_player_id=who, reporter_player_id=pid)
    others = [(await player(db))[0] for _ in range(2)]
    for k in range(ao.USUAL_MIN_GAMES):                  # `pid` alone has the twenty games of the usual share
        await ins(db, "matches", player1_id=pid, player2_id=others[k % 2], p1_rounds_won=5, p2_rounds_won=1,
                  winner_id=pid, photon_room_id=room(), is_ranked=True, ended_at=now)
    got = {}
    for who in (sid, foe_sid, low_sid):
        page = await main.get_player_stats(steam_id=who, viewer_steam_id=None, db=db)
        got[who] = (page if isinstance(page, dict) else page.model_dump())["ranked_dc_count"]
    assert got == {sid: 3, foe_sid: 1, low_sid: 0}, got
    a = await pfile(db, sid)
    assert a["dc_share"] == a["dc_share_usual"] == round(3 / (20 + 3), 4), (a["dc_share"], a["dc_share_usual"])
    assert [(await pfile(db, x))["dc_share"] for x in (foe_sid, low_sid)] == [1.0, None]
    kept = (await db.execute(text("SELECT id, ranked_dc_count FROM players WHERE ranked_dc_count > 0"))).all()
    assert {r[0]: r[1] for r in kept} == {pid: 7, foe: 2}, kept


# -- the loop's statements ------------------------------------------------------

class _NoCommit:
    """The session without its COMMIT: the check's transaction is rolled back."""

    def __init__(self, db):
        self.db = db

    async def execute(self, *a, **k):
        return await self.db.execute(*a, **k)

    async def commit(self):
        pass


async def _search(db, table, n):
    now = await db_now(db)
    if table == "ffa_queue":                   # FFA's waiting players sit in an open lobby
        lobby = await ffa_lobby(db, "open")
        for _ in range(n):
            await ffa_seat(db, lobby, "lobby", now)
        return
    for _ in range(n):
        pid, sid = await player(db)
        await ins(db, table, player_id=pid, steam_id=sid, display_name="Q", status="searching", last_polled=now)


async def check_reading(db):
    """Two readings of one hour: one row, the largest of each number; the
    queue number is the four queues together; the hour is whole in UTC."""
    count = [5]

    async def online(d):
        return count[0]

    async def row():
        return (await db.execute(text("SELECT hour, online, queue, updated_at FROM activity_hourly"))).mappings().all()
    s = _NoCommit(db)
    for i, t in enumerate(("ranked_queue", "team_queue", "ovt_queue", "ffa_queue")):
        await _search(db, t, i + 1)
    await ao.take_reading(s, online)
    (r,) = await row()
    now = await db_now(db)
    assert (r["online"], r["queue"], r["updated_at"]) == (5, 10, now)
    assert r["hour"] == now.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    await db.execute(text("UPDATE activity_hourly SET updated_at = NOW() - INTERVAL '1 minute'"))
    count[0] = 2
    await _search(db, "ffa_queue", 3)
    await ao.take_reading(s, online)
    (r,) = await row()
    assert (r["online"], r["queue"], r["updated_at"]) == (5, 13, now), dict(r)
    count[0] = 9
    await db.execute(text("DELETE FROM ffa_queue"))
    await ao.take_reading(s, online)
    (r,) = await row()
    assert (r["online"], r["queue"]) == (9, 13), dict(r)


async def check_prune(db):
    """Rows older than 400 days go, at most 500 a time, the oldest first."""
    h = timedelta(hours=1)
    now = (await db_now(db)).astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    edge = now - 9600 * h
    for k in range(1, 503):
        await ins(db, "activity_hourly", hour=edge - k * h, online=0, queue=0)
    await ins(db, "activity_hourly", hour=edge + h, online=1, queue=0)
    await ins(db, "activity_hourly", hour=now, online=1, queue=0)
    assert await ao.prune(_NoCommit(db)) == 500
    left = (await db.execute(text("SELECT hour FROM activity_hourly ORDER BY hour"))).scalars().all()
    assert left == [edge - 2 * h, edge - h, edge + h, now], left
    assert await ao.prune(_NoCommit(db)) == 2 and await ao.prune(_NoCommit(db)) == 0


async def check_file_reports(db):
    """The reports that name one player, beside the signed report list's own
    statements on the same rows: the different reporters of 30 days, the
    newest 20 of every status with their reason and the start of their text,
    and no reporter. The overview's count is the list's open_total."""
    w = await _file_world(db)
    now, d, h = w["now"], w["d"], timedelta(hours=1)
    by = [await player(db, display_name="Reporter %d" % k) for k in range(4)]
    long = "0123456789" * 30
    await report(db, by[0][0], w["pid"], now - h, reason="griefing", details=long)
    await report(db, by[1][0], w["pid"], now - 2 * h, "dismissed", reason="name", details="short")
    await report(db, by[1][0], w["pid"], now - 3 * h, "actioned", reason="other", details="acted on")   # among the newest 20
    await report(db, by[2][0], w["pid"], now - 30 * d + h, "actioned")      # inside the 30 days
    await report(db, by[3][0], w["pid"], now - 30 * d - h)                  # and just before them
    await report(db, by[3][0], w["oid"], now - 3 * h, details="about another")
    await report(db, w["pid"], w["oid"], now - 4 * h, "dismissed", details="their own")
    for k in range(22):
        await report(db, by[0][0], w["pid"], now - 5 * h - k * h, details="r%d" % k)
    a = await pfile(db, w["sid"])
    assert a["reports"][:3] == [{"at": ao.iso(now - h), "kind": "griefing", "text": long[:200]},
                                {"at": ao.iso(now - 2 * h), "kind": "name", "text": "short"},
                                {"at": ao.iso(now - 3 * h), "kind": "other", "text": "acted on"}], a["reports"][:3]
    assert [x["text"] for x in a["reports"][3:]] == ["r%d" % k for k in range(17)], a["reports"]
    assert a["reports_by_players"] == 3, a["reports_by_players"]
    listed = (await db.execute(text(player_reports.LIST_SQL), {"lim": 200, "off": 0})).mappings().all()
    mine = sorted((r for r in listed if r["reported_steam_id"] == w["sid"]), key=lambda r: r["created_at"], reverse=True)
    assert len(mine) == 27 and {r["reporters_30d"] for r in mine} == {a["reports_by_players"]}, len(mine)
    assert a["reports"] == [{"at": ao.iso(r["created_at"]), "kind": r["reason"], "text": r["details"][:200]}
                            for r in mine[:20]]
    assert a["reports_total"] == 27, a["reports_total"]
    assert a["mutes"] == a["bans"] == [], "a report stands among the bans or the mutes"
    assert not any(x in repr(a) for pid, sid in by for x in (sid, str(pid))) and "Reporter" not in repr(a)
    counts = (await db.execute(text(player_reports.COUNTS_SQL))).mappings().one()
    assert (await build(db))["wait_player_reports"] == counts["open_total"] == 25, dict(counts)


FILE_CHECKS = [check_ended, check_ended_page_and_search, check_ended_kept_name, check_ended_search_kept_name_not_details,
               check_file_numbers, check_file_presence,
               check_file_held_and_reversed, check_file_record, check_file_accounts, check_usual, check_usual_is_the_files_share,
               check_dcs_of_voided_series, check_reading, check_prune, check_file_reports]


@pytest.mark.parametrize("check", OVERVIEW_CHECKS + FILE_CHECKS)
def test_block(case, check):
    _go(case, check)


# -- mutants: one per predicate -------------------------------------------------

FRESH = "last_attest_at > NOW() - make_interval(secs => CAST(:fresh AS double precision))"
BAN = ao.player_ban_active_sql("pb")
ACTIVE_AT = "FROM player_bans pb WHERE " + BAN + ") AS active_bans"


def _m(check, attr, old, new, count=1):
    return pytest.param(check, attr, old, new, count,
                        id="%s-%s-%d" % (check.__name__[6:], attr, next(_N)))


MUTANTS = [
    # the queues: the status and the freshness of each
    *[_m(check_queues, "SQL_NOW", f"FROM {t} WHERE status = 'searching' AND", f"FROM {t} WHERE")
      for t in ("ranked_queue", "team_queue", "ovt_queue")],
    *[_m(check_ffa_waiting, "SQL_NOW", old, new) for old, new in (
        ("WHERE q.status = 'lobby' AND l.status", "WHERE l.status"), ("AND l.status = 'open' AND q.last_polled", "AND q.last_polled"),
        ("q.last_polled > NOW() - INTERVAL '75 seconds'", "q.last_polled > NOW() - INTERVAL '135 seconds'"),
        ("q.last_polled > NOW() - INTERVAL '75 seconds'", "q.last_polled > NOW() - INTERVAL '30 seconds'"),
        ("FROM ffa_queue q JOIN ffa_lobbies l ON l.id = q.series_id WHERE q.status = 'lobby' AND l.status = 'open' AND",
         "FROM ffa_queue q WHERE q.status = 'searching' AND"))],
    *[_m(check_queues, "SQL_NOW", f"FROM {t} WHERE status = 'searching' AND last_polled > NOW() - INTERVAL '{s} seconds'",
         f"FROM {t} WHERE status = 'searching' AND last_polled > NOW() - INTERVAL '{s + 60} seconds'")
      for t, s in (("ranked_queue", 30), ("team_queue", 90), ("ovt_queue", 75))],
    *[_m(check_queues, "SQL_NOW", f"FROM {t} WHERE status = 'searching' AND last_polled > NOW() - INTERVAL '{s} seconds'",
         f"FROM {t} WHERE status = 'searching' AND last_polled > NOW() - INTERVAL '30 seconds'")
      for t, s in (("team_queue", 90), ("ovt_queue", 75))],
    _m(check_live_games, "SQL_NOW", "ended_at IS NULL AND " + FRESH, FRESH),
    _m(check_live_games, "SQL_NOW", "ended_at IS NULL AND " + FRESH, "ended_at IS NULL"),
    _m(check_bans, "SQL_NOW", ACTIVE_AT, "FROM player_bans pb WHERE TRUE) AS active_bans"),
    _m(check_bans, "SQL_NOW", BAN + "    AND pb.expires_at <=", "TRUE    AND pb.expires_at <="),
    _m(check_bans, "SQL_NOW", "    AND pb.expires_at <= NOW() + INTERVAL '168 hours'", ""),
    *[_m(check_mutes, "SQL_NOW", old, new) for old, new in (
        ("m.revoked_at IS NULL    AND", "TRUE AND"), ("(m.expires_at IS NULL OR m.expires_at > NOW())", "TRUE"),
        ("m.expires_at IS NULL OR m.expires_at", "m.expires_at"),
        ("b.revoked_at IS NULL    AND", "TRUE AND"), ("(b.expires_at IS NULL OR b.expires_at > NOW())", "TRUE"),
        ("b.expires_at IS NULL OR b.expires_at", "b.expires_at"))],
    _m(check_lockdown_and_alert, "SQL_NOW", "s.key = 'chat_lockdown'", "s.key = 'another'"),
    _m(check_lockdown_and_alert, "SQL_NOW", "a.revoked_at IS NULL", "TRUE"),
    _m(check_lockdown_and_alert, "SQL_NOW", "(a.expires_at IS NULL OR a.expires_at > NOW())", "TRUE"),
    _m(check_lockdown_and_alert, "SQL_NOW", "a.created_at DESC", "a.created_at ASC"),
    *[_m(check_waiting, "SQL_WAITING", old, new) for old, new in (
        ("status = 'open' AND kind = 'report'", "kind = 'report'"),
        ("status = 'open' AND kind = 'report'", "status = 'open'"),
        ("WHERE status = 'pending') held", "WHERE TRUE) held"),
        ("fm.reviewed_at IS NULL OR fm.restoration_required", "fm.reviewed_at IS NULL"),
        ("fm.reviewed_at IS NULL OR fm.restoration_required", "fm.restoration_required"),
        ("fm.reviewed_at IS NULL OR fm.restoration_required", "TRUE"),
        ("WHERE status = 'open') mail", "WHERE TRUE) mail"),
        ("(cs.status = 'pending'            OR", "(FALSE            OR"),
        ("cs.status = 'approved' AND cs.placement_status = 'pending'", "FALSE"),
        ("cs.status = 'approved' AND cs.placement_status", "cs.placement_status"),
        ("AND cs.placement_status = 'pending'", ""),
        ("COALESCE(cs.placement_submitted_at, cs.created_at)", "cs.created_at"),
        ("MIN(fm.created_at)", "MAX(fm.created_at)"))],
    *[_m(check_days, "SQL_DAYS", old, new) for old, new in (
        ("m.invalidated_at IS NULL AND", "TRUE AND"),
        ("NOT EXISTS (SELECT 1 FROM team_matches t WHERE t.photon_room_id = m.photon_room_id)", "TRUE"),
        ("NOT EXISTS (SELECT 1 FROM ovt_matches o WHERE o.photon_room_id = m.photon_room_id)", "TRUE"),
        ("NOT EXISTS (SELECT 1 FROM ffa_matches f WHERE f.photon_room_id = m.photon_room_id)", "TRUE"),
        ("CASE WHEN m.is_ranked THEN 'g_ranked' ELSE 'g_casual' END", "'g_ranked'"),
        ("tm.invalidated_at IS NULL", "TRUE"), ("om.invalidated_at IS NULL", "TRUE"),
        ("ff.invalidated_at IS NULL", "TRUE"), ("p.deleted_at IS NULL", "TRUE"),
        ("td.dc_player_id IS NOT NULL", "TRUE"), ("od.dc_player_id IS NOT NULL", "TRUE"),
        ("COALESCE(aa.details->>'batch_part', '1') = '1'", "TRUE"),
        ("COALESCE(aa.details->>'batch_part', '1') = '1'", "aa.details->>'batch_part' = '1'"))],
    *[_m(check_days, "SQL_DAYS", a + ".ended_at", a + ".created_at", 3) for a in ("tm", "om", "ff")],
    _m(check_days, "SQL_DAYS", "CAST(m.ended_at AT", "CAST(m.created_at AT"),
    _m(check_days, "SQL_DAYS", "FROM matches m WHERE m.ended_at >=", "FROM matches m WHERE m.created_at >="),
    _m(check_days, "SQL_DAYS", "p.steam_auth_seen_at", "p.first_seen", 3),
    _m(check_days, "SQL_DAYS", "de.created_at", "de.leave_anchor_at", 3),
    _m(check_days, "SQL_DAYS", " >= CAST(:d0", " > CAST(:d0", 10),
    _m(check_days, "SQL_DAYS", " AT TIME ZONE 'UTC'", "", 10),
    _m(check_hours, "SQL_HOURS", "ah.online, ah.queue", "ah.queue AS online, ah.online AS queue"),
    _m(check_hours, "SQL_HOURS", ">= CAST(:h0", "> CAST(:h0"),
    _m(check_hours, "SQL_HOURS", "<= CAST(:h1", "< CAST(:h1"),
    _m(check_months, "SQL_MONTHS", " AT TIME ZONE 'UTC'", ""),
    _m(check_months, "SQL_MONTHS", ">= CAST(:m0", "> CAST(:m0"),
    _m(check_months, "SQL_MONTHS", "pb.banned_at AT", "pb.unbanned_at AT"),
    _m(check_versions, "SQL_VERSIONS", "p.deleted_at IS NULL AND", "TRUE AND"),
    _m(check_versions, "SQL_VERSIONS", " AND p.mod_version <> ''", ""),
    _m(check_versions, "SQL_VERSIONS", "s.steam_id = p.steam_id", "TRUE"),
    _m(check_versions, "SQL_VERSIONS", "                AND s.issued_at >= CAST(:w0 AS timestamptz)", ""),
    _m(check_last, "LOG_ROWS", 10, 11),
    # the ended bans
    _m(check_ended, "sql_ended", "WHERE NOT " + BAN, "WHERE TRUE"),
    _m(check_ended, "sql_ended", "AND p.deleted_at IS NULL", ""),
    _m(check_ended, "sql_ended", "LEAST(pb.unbanned_at, pb.expires_at)", "COALESCE(pb.unbanned_at, pb.expires_at)"),
    _m(check_ended, "sql_ended", "LEAST(pb.unbanned_at, pb.expires_at)", "pb.expires_at"),
    _m(check_ended, "sql_ended", "pb.unbanned_at IS NULL OR pb.unbanned_at >= pb.expires_at",
       "pb.unbanned_at >= pb.expires_at"),
    _m(check_ended, "sql_ended", "pb.unbanned_at IS NULL OR pb.unbanned_at >= pb.expires_at", "pb.unbanned_at IS NULL"),
    _m(check_ended, "sql_ended", "THEN 'replaced' ELSE 'ended' END", "THEN 'ended' ELSE 'ended' END"),
    _m(check_ended, "sql_ended", "THEN 'replaced' ELSE 'ended' END", "THEN 'replaced' ELSE 'replaced' END"),
    _m(check_ended, "sql_ended", "ELSE 'lifted' END", "ELSE 'ended' END"),
    _m(check_ended, "sql_ended", "ORDER BY pg.ended_at DESC", "ORDER BY pg.ended_at ASC"),
    _m(check_ended_page_and_search, "sql_ended", "ORDER BY e.ended_at DESC", "ORDER BY e.ended_at ASC"),
    _m(check_ended_page_and_search, "sql_ended", "p.display_name ILIKE CAST(:q AS text) ESCAPE '\\'", "FALSE"),
    _m(check_ended_page_and_search, "sql_ended", "pb.steam_id ILIKE CAST(:q AS text) ESCAPE '\\'", "FALSE"),
    _m(check_ended_page_and_search, "sql_ended", "OFFSET CAST(:off AS integer)", "OFFSET 0 * CAST(:off AS integer)"),
    # one player
    _m(check_file_presence, "SQL_FILE_PLAYER", "ended_at IS NULL AND", "TRUE AND"),
    _m(check_file_presence, "SQL_FILE_PLAYER", FRESH, "TRUE AND CAST(:fresh AS integer) > 0"),
    _m(check_file_presence, "SQL_FILE_PLAYER", "CAST(:sid AS text) = ANY(string_to_array(roster, ','))",
       "strpos(roster, CAST(:sid AS text)) > 0"),
    _m(check_file_accounts, "SQL_FILE_PLAYER", "WHERE pb.steam_id = CAST(:sid AS text)", "WHERE TRUE"),
    *[_m(check_file_numbers, "SQL_FILE_NUMBERS", old, new) for old, new in (
        ("FILTER (WHERE m.is_ranked) AS ranked", "AS ranked"), ("FILTER (WHERE NOT m.is_ranked)", ""),
        ("m.is_ranked AND m.series_id IS NULL", "m.series_id IS NULL"),
        ("m.is_ranked AND m.series_id IS NULL", "m.is_ranked"),
        ("AND m.winner_id IS NOT NULL", ""), ("AND m.winner_id IS NOT NULL) AS legacy", "AND FALSE) AS legacy"),
        ("m.player1_id = CAST(:pid AS uuid) OR m.player2_id", "m.player1_id = CAST(:pid AS uuid) AND m.player2_id"),
        ("rs.status = 'completed' AND rs.winner_id IS NOT NULL", "rs.winner_id IS NULL OR TRUE"),
        ("rs.status = 'completed' AND rs.winner_id IS NOT NULL", "rs.status = 'completed'"),
        ("OR rs.player2_id = CAST(:pid AS uuid)", ""))],
    *[_m(check_file_held_and_reversed, "SQL_FILE_NUMBERS", old, new) for old, new in (
        ("q.status = 'pending' AND", ""), ("AND q.player_ids @> ARRAY[CAST(:pid AS uuid)]", ""),
        ("COUNT(DISTINCT COALESCE(CAST(aa.target_series_id AS text), CAST(aa.id AS text)))", "COUNT(*)"),
        ("aa.affected_steam_ids @> ARRAY[CAST(:sid AS text)]           AND", ""),
        ("('reverse_series', 'reverse_team_series')", "('reverse_series')"),
        ("AND aa.action IN ('reverse_series', 'reverse_team_series')", ""))],
    _m(check_file_record, "SQL_FILE_RECORD", "FROM player_bans pb WHERE pb.steam_id = CAST(:sid AS text)",
       "FROM player_bans pb WHERE TRUE"),
    _m(check_file_record, "SQL_FILE_RECORD", "FROM chat_mutes m WHERE m.steam_id = CAST(:sid AS text)",
       "FROM chat_mutes m WHERE TRUE"),
    _m(check_file_record, "SQL_FILE_RECORD", "CASE WHEN " + BAN + " THEN NULL             ELSE LEAST",
       "CASE WHEN FALSE THEN NULL ELSE LEAST"),
    _m(check_file_record, "SQL_FILE_RECORD", "THEN 'active'", "THEN NULL"),
    _m(check_file_record, "SQL_FILE_RECORD", "LEAST(pb.unbanned_at, pb.expires_at)", "pb.expires_at"),
    _m(check_file_record, "SQL_FILE_RECORD", "THEN 'replaced' ELSE 'ended' END", "THEN 'ended' ELSE 'ended' END"),
    _m(check_file_record, "FILE_ROWS", 20, 21),
    *[_m(check_usual, "SQL_USUAL", old, new) for old, new in (
        ("AND p.deleted_at IS NULL", ""), ("HAVING COUNT(*) >=", "HAVING COUNT(*) + 1 >="),
        ("u.series_id IS NULL AND u.winner_id", "u.winner_id"), ("percentile_cont(0.5)", "percentile_cont(1.0)"),
        ("SELECT m.player2_id, m.series_id", "SELECT m.player1_id, m.series_id"),
        ("SELECT rs.player2_id FROM", "SELECT rs.player1_id FROM"))],
    # the loop
    _m(check_reading, "SQL_READING", "GREATEST(activity_hourly.online, EXCLUDED.online)", "EXCLUDED.online"),
    _m(check_reading, "SQL_READING", "GREATEST(activity_hourly.queue, EXCLUDED.queue)", "EXCLUDED.queue"),
    _m(check_reading, "SQL_READING", "updated_at = NOW()", "updated_at = activity_hourly.updated_at"),
    _m(check_reading, "SQL_READING", " + (SELECT COUNT(*) FROM ffa_queue", " + 0 * (SELECT COUNT(*) FROM ffa_queue"),
    _m(check_prune, "SQL_PRUNE", "'9600 hours'", "'9599 hours'"),
    _m(check_prune, "SQL_PRUNE", "LIMIT CAST(:rows AS integer)", "LIMIT CAST(:rows AS integer) + 9"),
    _m(check_prune, "SQL_PRUNE", "ORDER BY ah.hour LIMIT", "ORDER BY ah.hour DESC LIMIT"),
    # E4: the day is the sign-in stamp's, not the row's, and the UTC day (_DAY's AT TIME ZONE 'UTC', which SQL_DAYS
    # holds once per arm: the session's own zone is America/New_York)
    _m(check_new_player_counted_on_the_stamps_day, "SQL_DAYS", "p.steam_auth_seen_at", "p.first_seen", 3),
    _m(check_new_player_counted_on_the_stamps_day, "SQL_DAYS", " AT TIME ZONE 'UTC' AS date)", " AS date)", 10),
    # E5: the account's own session of the seven days, not any account's
    _m(check_versions_and_removed_sessions, "SQL_VERSIONS", "s.steam_id = p.steam_id", "TRUE"),
    # E7: an account never stamped is in no day's count, not counted on its row's day
    _m(check_new_player_counted_on_the_stamps_day, "SQL_DAYS", "p.steam_auth_seen_at",
       "COALESCE(p.steam_auth_seen_at, p.first_seen)", 3),
    # PART B, the kept name of the ended list (last, so that no earlier row's id moves): answered where no live
    # row stands, the live name winning; searched; the details never
    _m(check_ended_kept_name, "sql_ended", "ELSE pb.display_name_at_ban END", "ELSE NULL END"),
    _m(check_ended_kept_name, "sql_ended", "CASE WHEN p.id IS NOT NULL THEN p.display_name ELSE pb.display_name_at_ban END",
       "COALESCE(pb.display_name_at_ban, p.display_name)"),
    _m(check_ended_search_kept_name_not_details, "sql_ended", "pb.display_name_at_ban ILIKE CAST(:q AS text) ESCAPE '\\'",
       "FALSE"),
    _m(check_ended_search_kept_name_not_details, "sql_ended", "OR pb.steam_id ILIKE",
       "OR pb.details ILIKE CAST(:q AS text) ESCAPE '\\' OR pb.steam_id ILIKE"),
    # the player reports (last again): the open ones, the oldest; the reporters; the rows
    _m(check_waiting, "SQL_WAITING", "WHERE status = 'open') rep", "WHERE TRUE) rep"),
    _m(check_waiting, "SQL_WAITING", "MIN(created_at) AS at FROM player_reports",
       "MAX(created_at) AS at FROM player_reports"),
    *[_m(check_file_reports, "SQL_FILE_NUMBERS", old, new) for old, new in (
        ("COUNT(DISTINCT pr.reporter_id)", "COUNT(pr.reporter_id)"),
        ("pr.reported_id = CAST(:pid AS uuid)", "pr.reporter_id <> CAST(:pid AS uuid)"),
        ("pr.reported_id = CAST(:pid AS uuid)", "pr.reporter_id = CAST(:pid AS uuid)"),
        ("           AND pr.created_at > NOW() - (30 * INTERVAL '24 hours')", ""))],
    *[_m(check_file_reports, "SQL_FILE_RECORD", old, new) for old, new in (
        ("WHERE pr.reported_id = (SELECT rd.id FROM players rd WHERE rd.steam_id = CAST(:sid AS text))", "WHERE TRUE"),
        ("WHERE pr.reported_id =", "WHERE pr.status <> 'actioned' AND pr.reported_id ="),
        ("ORDER BY pr.created_at DESC", "ORDER BY pr.created_at ASC"),
        ("pr.reason, pr.details", "pr.game_kind, pr.details"))],
    _m(check_file_reports, "REPORT_TEXT", 200, 201),
    # the totals beside the file's lists (last too, for the same reason)
    _m(check_file_record, "SQL_FILE_RECORD", "COUNT(*) OVER () AS total", "1 AS total"),
    _m(check_file_record, "SQL_FILE_RECORD", "m.muted_by_steam_id,        COUNT(*) OVER ()",
       "m.muted_by_steam_id, 20"),
    _m(check_file_reports, "SQL_FILE_RECORD", "pr.details, NULL, COUNT(*) OVER ()",
       "pr.details, NULL, 20"),
    # REVERSALS 5: a voided game and a voided series stand in no number (again last)
    _m(check_file_numbers, "SQL_FILE_NUMBERS", " AND m.invalidated_at IS NULL", ""),
    _m(check_file_numbers, "SQL_FILE_NUMBERS", " AND rs.invalidated_at IS NULL", ""),
    _m(check_usual, "SQL_USUAL", " AND m.invalidated_at IS NULL", "", 2),
    _m(check_usual, "SQL_USUAL", " AND rs.invalidated_at IS NULL", "", 2),
]


@pytest.mark.parametrize("check,attr,old,new,count", MUTANTS)
def test_mutant(case, check, attr, old, new, count, monkeypatch, capsys):
    _go(case, check)                                                    # control before
    whole = getattr(ao, attr)
    reached = []
    if callable(whole):
        def changed(*a):
            s = whole(*a)
            if old in s:
                assert s.count(old) == count, (old, s.count(old))
                s = s.replace(old, new)
                reached.append(new)
            return s
        monkeypatch.setattr(ao, attr, changed)
    elif isinstance(whole, str):
        assert whole.count(old) == count, (old, whole.count(old))
        monkeypatch.setattr(ao, attr, whole.replace(old, new))
        reached.append(new)
    else:
        assert whole == old
        monkeypatch.setattr(ao, attr, new)
        reached.append(new)
    with pytest.raises(AssertionError) as e:
        _go(case, check)
    assert reached, "the mutant's statement was not asked for"
    with capsys.disabled():
        print("\nRED %s %s [%s] -> [%s]: %s" % (check.__name__, attr, str(old)[:60], str(new)[:40],
                                                " ".join(str(e.value).split())[:110]))
    monkeypatch.undo()
    _go(case, check)                                                    # control after


# -- whole routes -----------------------------------------------------------------

def test_the_routes_answer_an_admin_and_refuse_a_chat_moderator(case, monkeypatch):
    """The handlers with the real gate: an admin with the route's signature,
    a chat moderator with a signature of the right form (403), an actively
    banned admin (403); the whole of each answer is JSON."""
    import json
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", "test-secret")
    for k in ("at", "body"):
        monkeypatch.setitem(ao._kept, k, None)

    def sig(who, word, target=""):
        return hmac.new(b"test-secret", f"admin:{who}:{word}:{target}".encode(), hashlib.sha256).hexdigest()

    async def check(db):
        m = await admin(db)
        _, cm = await player(db, display_name="Chat Moderator")
        await ins(db, "language_grants", steam_id=cm, language_code="ru", scope="chat_moderate")
        assert (await main._chat_moderator_scope(db, cm))[0] == "moderator"
        banned = await admin(db, "Banned Mod")
        now = await db_now(db)
        await ban(db, banned, m, now - timedelta(days=1), now + timedelta(days=1))
        _, p = await player(db)
        calls = (
            ("overview", "", lambda who, s: main.admin_overview_read(admin_steam_id=who, hmac_signature=s, db=db)),
            ("bans_ended", "", lambda who, s: main.admin_bans_ended(
                admin_steam_id=who, hmac_signature=s, limit=20, offset=0, search="", db=db)),
            ("player_file", p, lambda who, s: main.admin_player_file(
                admin_steam_id=who, target_steam_id=p, hmac_signature=s, db=db)))
        for word, target, call in calls:
            json.dumps(await call(m, sig(m, word, target)))
            for who, s in ((cm, sig(cm, word, target)), (banned, sig(banned, word, target)),
                           (m, sig(m, word + "x", target)), (m, sig(m, word, target + "1")), (m, None)):
                with pytest.raises(HTTPException) as e:
                    await call(who, s)
                assert e.value.status_code == 403, (word, e.value.detail)
        with pytest.raises(HTTPException) as e:
            await main.admin_player_file(admin_steam_id=m, target_steam_id="9", hmac_signature=sig(
                m, "player_file", "9"), db=db)
        assert (e.value.status_code, e.value.detail) == (404, "unknown_player")
    _go(case, check)


# The time-kept states of the five measures' paths below (lesson 1395), each with its line at a0c73376 and its
# window. A refresh that falls due inside a counted call adds its statement to that call's count:
# - the rank colours, main._rank_colors_cache (main.py:409), refreshed by main._rank_colors (main.py:429, due at
#   :411) through main._rank_info (main.py:476), which admin_overview.player_file calls for a live account
#   (admin_overview.py:687): 300 s (main._RANK_COLORS_TTL_SECONDS, main.py:408; a failed read is kept the same
#   300 s, main.py:447). On the file's and the route's paths. Its read reaches Counted as one statement
#   (_whole_colours_read); its savepoint and release go through the session's begin_nested, which Counted does
#   not see (the engine's observer test holds them).
# - the usual share, admin_overview._usual (admin_overview.py:612), refreshed by dc_share_usual
#   (admin_overview.py:627, called for every answer at :668): 600 s (USUAL_KEEP_S, admin_overview.py:54). Set
#   cold on purpose right before each counted call, after the hold: its read is one of the file's four by the
#   test's own reset, never by the clock.
# - the kept overview, admin_overview._kept (admin_overview.py:539): 20 s (KEEP_S, admin_overview.py:48). Read by
#   shared_overview alone (the overview route, main.py:95745 since _activity_online_count, 90654 at a0c73376); the
#   measure calls build directly, so no measured path reads it.
# The log's read (main._modlog_answer, main.py:29268), the admin check (main._require_admin, main.py:54150) and
# build (admin_overview.py:469) keep nothing by time.
# THE HOLD (_whole_reads with hold=True): right before each counted call the colours are made due (_colours_due)
# and one whole call of the same shape, the other player's where the call names one, runs through the same path
# on the uncounted session, so the counted call a moment later finds every time-kept state of its path fresh, a
# state that a later change adds to that path included. The control (hold=False) leaves that call out and must
# meet the colours' read in the file's and the route's counts, by its text and in its place.
# RESIDUAL: a stall of the process longer than 300 s (the colours' window, the shortest on these paths) between a
# measure's warm-up call and its counted call.
def _colours_due(monkeypatch):
    """The rank colours due now: main._rank_colors reads rank_role_colors
    again at its next call (the test's monkeypatch puts the cache back after
    it)."""
    monkeypatch.setitem(main._rank_colors_cache, "ok", False)
    monkeypatch.setitem(main._rank_colors_cache, "failed_at", None)


def _whole_colours_read():
    """The colours' read by its text, as Counted receives it from
    main._rank_colors."""
    return str(select(main.RankRoleColor))


def _whole_reads(case, monkeypatch, hold):
    """The five measures, each the statements one call sends through the
    session's execute, in order. Before each counted call the colours are
    made due; with `hold`, one whole call of the same shape (the other
    player's where the call names one) then runs on the uncounted session;
    the usual share is set cold; then the counted call. The colours' cache
    is put back after the test."""
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", "test-secret")
    for k, v in list(main._rank_colors_cache.items()):
        monkeypatch.setitem(main._rank_colors_cache, k, v)

    def sig(m, sid):
        return hmac.new(b"test-secret", f"admin:{m}:player_file:{sid}".encode(), hashlib.sha256).hexdigest()

    async def check(db):
        w = await _file_world(db)
        sent = []

        class Counted:
            async def execute(self, stmt, *a, **k):
                sent.append(str(stmt))
                return await db.execute(stmt, *a, **k)

            def __getattr__(self, name):
                return getattr(db, name)
        c = Counted()
        calls = (("log", lambda on, sid: main._modlog_answer(on, ao._log_filter(10))),
                 ("log1", lambda on, sid: main._modlog_answer(on, ao._log_filter(20, sid))),
                 ("overview", lambda on, sid: build(on)),
                 ("file", lambda on, sid: pfile(on, sid)),
                 ("route", lambda on, sid: main.admin_player_file(
                     admin_steam_id=w["m"], target_steam_id=sid, hmac_signature=sig(w["m"], sid), db=on)))
        out = {}
        for name, call in calls:
            _colours_due(monkeypatch)
            if hold:
                await call(db, w["osid"])                               # the hold, not counted
            ao._usual["at"] = None                                      # cold on purpose, not by the clock
            sent.clear()
            await call(c, w["sid"])
            out[name] = list(sent)
        return out
    return _go(case, check)


def test_the_whole_reads_statement_counts(case, monkeypatch, capsys):
    """The module's own statements, exact: one per block, as the session's
    execute receives them (the transaction's control is not seen here). The
    overview sends six (now, days, waiting, hours, months, versions) and the
    log's read; the player file four (player, numbers, usual, record) and the
    log's read; the route around it three more (the timeout, the roster, the
    ban), counted on the handler itself. Each count is taken under the hold
    (_whole_reads): every time-kept state of its path is fresh at the counted
    call, and the control below proves the hold in every run. Every statement
    the engine sends for the file, warm and cold, is the engine's observer
    test's (test_the_file_routes_statements_exact_warm_and_cold_by_the_engines_observer)."""
    out = _whole_reads(case, monkeypatch, hold=True)
    own = {"overview": [("now", ao.SQL_NOW), ("days", ao.SQL_DAYS), ("waiting", ao.SQL_WAITING),
                        ("hours", ao.SQL_HOURS), ("months", ao.SQL_MONTHS), ("versions", ao.SQL_VERSIONS)],
           "file": [("player", ao.SQL_FILE_PLAYER), ("numbers", ao.SQL_FILE_NUMBERS), ("usual", ao.SQL_USUAL),
                    ("record", ao.SQL_FILE_RECORD)]}
    n = {k: len(v) for k, v in out.items()}
    with capsys.disabled():
        print("\nSTATEMENTS", n)
    for k, log in (("overview", "log"), ("file", "log1")):
        names = [name for name, _ in own[k]]
        first = [s for s in out[k]][:len(names)]
        assert first == [s for _, s in own[k]], (k, names, [s[:50] for s in first])
        assert out[k][len(names):] == out[log], (k, "after the blocks", names, "the log's read alone")
        assert n[k] == len(names) + n[log] and len(names) == {"overview": 6, "file": 4}[k], (k, names, n)
    assert n["route"] == n["file"] + 3 and out["route"][0] == "SET LOCAL statement_timeout = '5s'", n


def test_the_whole_reads_control_without_the_hold_the_file_and_the_route_meet_the_colours_read(case, monkeypatch,
                                                                                                 capsys):
    """The control of the hold, in every run: the same five measures, the
    colours made due before each the same way, no warm-up call. The file's
    count then holds, beside its own four and the log's read, exactly the
    colours' read (_whole_colours_read, by its text) after the numbers; the
    route's holds the file's whole after its three; the log's two reads and
    the overview send no colours' read. Red when the colours are no longer
    made due, when their read's statement changes, or when the file stops
    reading them: then the hold is no longer what keeps the counts above
    green, and both tests are to be read again."""
    out = _whole_reads(case, monkeypatch, hold=False)
    colours = _whole_colours_read()
    n = {k: len(v) for k, v in out.items()}
    with capsys.disabled():
        print("\nSTATEMENTS WITHOUT THE HOLD", n)
    want = [ao.SQL_FILE_PLAYER, ao.SQL_FILE_NUMBERS, colours, ao.SQL_USUAL, ao.SQL_FILE_RECORD] + out["log1"]
    assert out["file"] == want, ([s[:50] for s in out["file"]], n)
    assert out["route"][3:] == out["file"] and out["route"].count(colours) == 1, ([s[:50] for s in out["route"]], n)
    assert [k for k in ("log", "log1", "overview") if colours in out[k]] == [], n


def _indexes_of(node, table, out, heap=None):
    """Every (node type, index, index condition) of one plan that reads
    `table`; the index nodes under a bitmap heap scan count for the heap's
    table."""
    rel = node.get("Relation Name") or heap
    if rel == table and (node.get("Relation Name") or node.get("Index Name")):
        out.append((node["Node Type"], node.get("Index Name"), node.get("Index Cond", "")))
    for child in node.get("Plans", ()):
        _indexes_of(child, table, out, rel)
    return out


def _whole_or_other(reads, index, conds):
    """What is wrong with one statement's reads of a table: a read of the
    table whole, a read by another index, and a read of `index` whose index
    condition lacks one of `conds` (then it walks more of the index than the
    rows it wants). Empty when every read is as asked."""
    out = [r for r in reads if r[0] == "Seq Scan" or (r[1] or index) != index]
    named = [r for r in reads if r[1] == index]
    return out + [r for r in named if not all(re.search(c, r[2]) for c in conds)] + ([] if named else ["no " + index])


def test_a_read_of_an_index_without_its_condition_is_named():
    """The judge alone, on made plans: the index's name does not satisfy it."""
    def reads(**node):
        return _indexes_of({"Node Type": "Index Scan", "Relation Name": "t", "Index Name": "ix", **node}, "t", [])
    conds = ("a = ", "b > ")
    assert _whole_or_other(reads(**{"Index Cond": "((a = 1) AND (b > 2))"}), "ix", conds) == []
    assert _whole_or_other(reads(), "ix", conds) == [("Index Scan", "ix", "")]
    assert _whole_or_other(reads(**{"Index Cond": "(a = 1)", "Filter": "(b > 2)"}), "ix", conds)
    assert _whole_or_other(reads(**{"Index Name": "other", "Index Cond": "((a = 1) AND (b > 2))"}), "ix", conds)
    assert _whole_or_other(_indexes_of({"Node Type": "Seq Scan", "Relation Name": "t"}, "t", []), "ix", conds)
    heap = {"Node Type": "Bitmap Heap Scan", "Relation Name": "t",
            "Plans": [{"Node Type": "Bitmap Index Scan", "Index Name": "ix", "Index Cond": "((a = 1) AND (b > 2))"}]}
    assert _whole_or_other(_indexes_of(heap, "t", []), "ix", conds) == []
    del heap["Plans"][0]["Index Cond"]
    assert _whole_or_other(_indexes_of(heap, "t", []), "ix", conds) == [("Bitmap Index Scan", "ix", "")]


def test_the_reads_of_player_reports_go_through_407s_two_indexes(case, capsys):
    """20000 reports, 40 of them open, over 2000 players: the three
    statements read player_reports through 407's two indexes, never whole,
    and each index by its condition: the open status; the reported player and
    the thirty days; the reported player. The mutants: the same statements
    with the condition written so that no index can serve it are refused,
    also where the plan may not read the table whole. The control: with an
    index dropped its statement leaves it."""
    async def check(db):
        now, by_status, by_reported = await db_now(db), "ix_player_reports_status_time", "ix_player_reports_reported_time"
        await db.execute(text(
            "INSERT INTO players (id, steam_id, display_name) SELECT gen_random_uuid(),"
            " '7656119' || lpad(CAST(i AS text), 10, '0'), 'bulk' FROM generate_series(1, 2000) i"))
        await db.execute(text(
            "WITH p AS (SELECT id, row_number() OVER (ORDER BY steam_id) AS n FROM players)"
            " INSERT INTO player_reports (id, reporter_id, reported_id, created_at, game_kind, game_id, game_ended_at,"
            " reason, status, closed_at) SELECT gen_random_uuid(), a.id, b.id, t.at, '1v1', gen_random_uuid(), t.at,"
            " 'other', CASE WHEN i % 500 = 0 THEN 'open' ELSE 'dismissed' END, CASE WHEN i % 500 = 0 THEN NULL ELSE t.at END"
            " FROM generate_series(1, 20000) i"
            " CROSS JOIN LATERAL (SELECT CAST(:now AS timestamptz) - i * INTERVAL '25 minutes' AS at) t"
            " JOIN p a ON a.n = 1 + (i * 7) % 2000 JOIN p b ON b.n = 1 + (i * 7 + 1 + i % 997) % 2000"), {"now": now})
        await db.execute(text("ANALYZE players"))
        await db.execute(text("ANALYZE player_reports"))
        pid, sid = (await db.execute(text("SELECT id, steam_id FROM players ORDER BY steam_id LIMIT 1"))).one()
        binds = {"pid": pid, "sid": sid, "lim": ao.FILE_ROWS, "closer": CLOSER}

        async def reads(sql):
            for k, v in binds.items():
                sql = sql.replace("CAST(:%s AS" % k, "CAST('%s' AS" % v)
            sql = sql.replace(":closer", "'%s'" % CLOSER)
            raw = (await db.connection()).exec_driver_sql("EXPLAIN (FORMAT JSON) " + sql)
            plan = (await raw).scalar()
            plan = (json.loads(plan) if isinstance(plan, str) else plan)[0]["Plan"]
            return sorted(set(_indexes_of(plan, "player_reports", [])), key=str)
        opened, player_is, since = r"status\)?(::text)? = 'open'", r"reported_id = ", r"created_at > "
        blocks = ((ao.SQL_WAITING, by_status, (opened,)), (ao.SQL_FILE_NUMBERS, by_reported, (player_is, since)),
                  (ao.SQL_FILE_RECORD, by_reported, (player_is,)))
        for sql, index, conds in blocks:
            got = await reads(sql)
            with capsys.disabled():
                print("\nPLAN", index, got)
            assert _whole_or_other(got, index, conds) == [], got
        mutants = ((0, "WHERE status = 'open') rep", "WHERE status || '' = 'open') rep"),
                   (1, "pr.reported_id = CAST(:pid AS uuid)",
                    "CAST(pr.reported_id AS text) = CAST(CAST(:pid AS uuid) AS text)"),
                   (1, "pr.created_at > NOW()", "pr.created_at + INTERVAL '0' > NOW()"),
                   (2, "pr.reported_id = (SELECT rd.id", "CAST(pr.reported_id AS text) = (SELECT CAST(rd.id AS text)"))
        for whole in ("on", "off"):
            await db.execute(text("SET LOCAL enable_seqscan = " + whole))
            for block, old, new in mutants:
                sql, index, conds = blocks[block]
                assert sql.count(old) == 1, old
                got = await reads(sql.replace(old, new))
                with capsys.disabled():
                    print("\nPLAN MUTANT", whole, new[:50], got)
                assert _whole_or_other(got, index, conds), ("a read without its condition passes", new, got)
        await db.execute(text("SET LOCAL enable_seqscan = on"))
        for index in (by_status, by_reported):
            await db.execute(text("DROP INDEX " + index))
        for sql, index, _conds in blocks:
            assert index not in {i for _n, i, _c in await reads(sql)}, index
    _go(case, check)


def _engine_sent(db, sent):
    """Every statement the engine sends on `db`'s connection, the
    transaction's control included, into `sent`; returns the stop."""
    eng = db.bind.sync_engine

    def before(conn, cursor, statement, parameters, context, executemany):
        sent.append(" ".join(statement.split()))
    event.listen(eng, "before_cursor_execute", before)
    return lambda: event.remove(eng, "before_cursor_execute", before)


def _first_words(sql):
    s = " ".join(sql.split())
    for cut in (":", "$", "CAST("):
        s = s.split(cut)[0]
    return s


def _file_block(statement):
    """The block one statement of the file route is: the module's own by its
    first words, the base functions' by the table they read."""
    own = {"player": ao.SQL_FILE_PLAYER, "numbers": ao.SQL_FILE_NUMBERS, "usual": ao.SQL_USUAL,
           "record": ao.SQL_FILE_RECORD}
    for block, sql in own.items():
        if statement.startswith(_first_words(sql)):
            return block
    if statement == "SET LOCAL statement_timeout = '5s'":
        return "timeout"
    for word in ("SAVEPOINT", "RELEASE SAVEPOINT", "ROLLBACK TO SAVEPOINT"):
        if statement.startswith(word + " "):
            return word.lower()
    tables = {main.AdminUser.__tablename__: "roster", "player_bans": "ban", main.RankRoleColor.__tablename__: "colours",
              "admin_actions": "log page", "players": "names", "deleted_steam_ids": "purged"}
    after = statement.split(" FROM ", 1)
    return tables.get(after[1].split(" ")[0] if len(after) == 2 else "", "other: " + statement[:60])


# One live account's file, every statement the engine sends. Warm: the route's timeout, the gate's roster and ban,
# the module's player, numbers and record, the log's read (its timeout, its page, the names). Cold caches add the
# base function _rank_info's colour read (a savepoint, its SELECT, the release) and dc_share_usual's SQL_USUAL.
FILE_WARM = ["timeout", "roster", "ban", "player", "numbers", "record", "timeout", "log page", "names"]
FILE_COLD = ["timeout", "roster", "ban", "player", "numbers", "savepoint", "colours", "release savepoint", "usual",
             "record", "timeout", "log page", "names"]
# The file's two other paths (the ruling of 2026-11-25T06:42:34Z, N15). player_file calls dc_share_usual for every
# answer and rank_info for a live account alone: a deleted account whose row stands sends no numbers and no colours'
# read; an id with a ban row and no account row sends the purged read (main._is_steam_id_purged, when
# MATCH_HMAC_SECRET is set) after the player. From cold caches each adds SQL_USUAL.
FILE_OTHER = {
    "deleted": {"cold": ["timeout", "roster", "ban", "player", "usual", "record", "timeout", "log page", "names"],
                "warm": ["timeout", "roster", "ban", "player", "record", "timeout", "log page", "names"]},
    "ban row": {"cold": ["timeout", "roster", "ban", "player", "purged", "usual", "record", "timeout", "log page",
                         "names"],
                "warm": ["timeout", "roster", "ban", "player", "purged", "record", "timeout", "log page", "names"]}}


def _file_keep(monkeypatch):
    """The route's two secrets for the test (the purged read is sent when
    MATCH_HMAC_SECRET is set), and the colours' cache put back after it."""
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", "test-secret")
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "test-match-secret")
    for k, v in list(main._rank_colors_cache.items()):
        monkeypatch.setitem(main._rank_colors_cache, k, v)


async def _file_twice(db, admin_sid, sid):
    """The file of `sid` asked of its handler twice: from cold caches (the
    rank colours and the usual share), then on the warm process the first
    call left. Returns ({path: the block of every statement sent}, {path:
    the answer})."""
    s = hmac.new(b"test-secret", f"admin:{admin_sid}:player_file:{sid}".encode(), hashlib.sha256).hexdigest()
    main._rank_colors_invalidate()
    ao._usual["at"] = None
    blocks, answers = {}, {}
    for path in ("cold", "warm"):
        sent = []
        stop = _engine_sent(db, sent)
        try:
            answers[path] = await main.admin_player_file(admin_steam_id=admin_sid, target_steam_id=sid,
                                                         hmac_signature=s, db=db)
        finally:
            stop()
        blocks[path] = [_file_block(x) for x in sent]
    return blocks, answers


def _file_route_blocks(case, monkeypatch):
    """The blocks of every statement the file route sends for one live
    account: from cold caches (the rank colours and the usual share), then
    on the warm process the first call left."""
    _file_keep(monkeypatch)
    out = {}

    async def check(db):
        w = await _file_world(db)
        out.update((await _file_twice(db, w["m"], w["sid"]))[0])
    _go(case, check)
    return out


def _file_other_blocks(case, monkeypatch):
    """The same for the file's two other paths, each of which answers: a
    deleted account whose row stands, and an id with a ban row and no
    account row."""
    _file_keep(monkeypatch)
    out = {}

    async def check(db):
        w = await _ended_world(db)
        for path, sid, account in (("deleted", w["dele"], "deleted"), ("ban row", w["none"], "none")):
            out[path], answers = await _file_twice(db, w["m1"], sid)
            assert [a["account"] for a in answers.values()] == [account, account], (path, answers)
    _go(case, check)
    return out


def test_the_file_routes_statements_exact_warm_and_cold_by_the_engines_observer(case, monkeypatch, capsys):
    """Every statement the engine sends for one live account's file, the
    transaction's control included, exact on both paths: 9 on a warm
    process; 13 from cold caches, where the base function _rank_info adds
    the rank colours' read (a savepoint, its SELECT, the release) and
    dc_share_usual adds SQL_USUAL. The order's bound of twelve (O5) is the
    warm process's. The file's two other paths are exact the same way (the
    ruling of 2026-11-25T06:42:34Z, N15): a deleted account whose row stands
    sends 8 warm and 9 cold, an id with a ban row and no account row 9 and
    10."""
    assert len({_first_words(s) for s in (ao.SQL_FILE_PLAYER, ao.SQL_FILE_NUMBERS, ao.SQL_USUAL,
                                          ao.SQL_FILE_RECORD)}) == 4
    out = _file_route_blocks(case, monkeypatch)
    other = _file_other_blocks(case, monkeypatch)
    with capsys.disabled():
        print("\nFILE ROUTE", {k: len(v) for k, v in out.items()}, out)
        print("FILE ROUTE, THE OTHER PATHS", {p: {k: len(v) for k, v in o.items()} for p, o in other.items()}, other)
    assert out == {"cold": FILE_COLD, "warm": FILE_WARM}, out
    assert other == FILE_OTHER, other
    assert len(FILE_WARM) == 9 <= 12 and len(FILE_COLD) == 13
    assert {p: (len(o["warm"]), len(o["cold"])) for p, o in FILE_OTHER.items()} == {"deleted": (8, 9),
                                                                                    "ban row": (9, 10)}


async def _no_colour_read(db):
    return {}


@pytest.mark.parametrize("where,attr,value,path", [
    pytest.param(ao, "USUAL_KEEP_S", 0.0, "warm", id="usual-kept-no-time"),
    pytest.param(main, "_RANK_COLORS_TTL_SECONDS", -1.0, "warm", id="colours-kept-no-time"),
    pytest.param(main, "_rank_colors", _no_colour_read, "cold", id="colours-read-gone")])
def test_mutant_the_file_routes_exact_count_is_red_on_the_path_it_changes(case, monkeypatch, capsys, where, attr,
                                                                          value, path):
    """The usual share or the rank colours kept no time (the warm process
    sends their statements again), or the colours' read gone (the cold path
    sends three fewer): the exact count's case is red on that path. The
    controls before and after are green."""
    want = {"cold": FILE_COLD, "warm": FILE_WARM}
    assert _file_route_blocks(case, monkeypatch) == want                # control before
    with monkeypatch.context() as mp:
        mp.setattr(where, attr, value)
        out = _file_route_blocks(case, mp)
    with capsys.disabled():
        print("\nRED %s %s %d %s" % (attr, path, len(out[path]), out[path]))
    assert out[path] != want[path], out
    assert _file_route_blocks(case, monkeypatch) == want                # control after


def _usual_for_a_live_account_alone():
    """player_file with its call of dc_share_usual moved into the live
    branch, defined in a copy of the module's namespace (the copy of the
    mutant; admin_overview.py is not edited)."""
    old = ('        held, reversed_ = int(n["held"]), int(n["reversed"])\n'
           '    out.update(numbers)\n'
           '    out["dc_share_usual"] = await dc_share_usual(db)\n')
    new = ('        held, reversed_ = int(n["held"]), int(n["reversed"])\n'
           '        out["dc_share_usual"] = await dc_share_usual(db)\n'
           '    out.update(numbers)\n')
    src = textwrap.dedent(inspect.getsource(ao.player_file))
    assert src.count(old) == 1, src.count(old)
    ns = dict(ao.__dict__)
    exec(compile("from __future__ import annotations\n" + src.replace(old, new), "<mutant>", "exec"), ns)
    return ns["player_file"]


def test_mutant_the_usual_share_read_for_a_live_account_alone_is_red_at_the_two_cold_lists(case, monkeypatch,
                                                                                         capsys):
    """The call of dc_share_usual moved into player_file's live branch (the
    ruling of 2026-11-25T06:42:34Z, N15): the exact lists of the file's two
    other paths are red at their cold paths and only there, and the live
    account's two are unchanged. The controls before and after are green."""
    assert _file_other_blocks(case, monkeypatch) == FILE_OTHER                  # control before
    mutant = _usual_for_a_live_account_alone()
    assert mutant.__code__.co_filename == "<mutant>"
    with monkeypatch.context() as mp:
        mp.setattr(ao, "player_file", mutant)
        out = _file_other_blocks(case, mp)
        live = _file_route_blocks(case, mp)
    with capsys.disabled():
        print("\nRED usual-for-a-live-account-alone", {p: {k: len(v) for k, v in o.items()} for p, o in out.items()},
              out)
    assert live == {"cold": FILE_COLD, "warm": FILE_WARM}, live
    assert [(p, k) for p in FILE_OTHER for k in FILE_OTHER[p] if out[p][k] != FILE_OTHER[p][k]] == [
        ("deleted", "cold"), ("ban row", "cold")], out
    assert _file_other_blocks(case, monkeypatch) == FILE_OTHER                  # control after


# The one failure the file route catches and still answers after (the ruling of 2026-11-25T06:42:34Z, N16). The
# colours' read, main._rank_colors, runs its SELECT in a savepoint inside a try: when the SELECT fails, the engine is
# sent ROLLBACK TO SAVEPOINT in place of the release, the failure is kept for the colours' window, and the map served
# is the last good one ({} when there has never been one).
FILE_COLD_COLOURS_FAIL = ["timeout", "roster", "ban", "player", "numbers", "savepoint", "colours",
                          "rollback to savepoint", "usual", "record", "timeout", "log page", "names"]


def test_the_file_answers_when_the_colours_read_fails_and_its_savepoint_is_rolled_back(case, monkeypatch, capsys):
    """The colours' table renamed inside the test's transaction (no product
    line changes; the transaction's rollback puts the name back): the
    colours' SELECT fails, the engine is sent ROLLBACK TO SAVEPOINT in place
    of the release, and the handler returns its answer (200), the same as
    when the read succeeds, the rank's name included. The warm call sends
    no colours' statement: the failure is kept for the colours' window. The
    control, in the same transaction with the table's name put back: the
    lists FILE_COLD and FILE_WARM."""
    _file_keep(monkeypatch)
    table = main.RankRoleColor.__tablename__
    out = {}

    async def check(db):
        w = await _file_world(db)
        await db.execute(text(f"ALTER TABLE {table} RENAME TO {table}_away"))
        out["failed"], failed = await _file_twice(db, w["m"], w["sid"])
        await db.execute(text(f"ALTER TABLE {table}_away RENAME TO {table}"))
        out["read"], read = await _file_twice(db, w["m"], w["sid"])
        assert failed == read and failed["cold"]["account"] == "live", (failed, read)
        out["rank"] = failed["cold"]["rank"]
    _go(case, check)
    with capsys.disabled():
        print("\nFILE ROUTE, THE COLOURS' READ FAILED", {k: len(v) for k, v in out["failed"].items()}, out)
    assert out["failed"] == {"cold": FILE_COLD_COLOURS_FAIL, "warm": FILE_WARM}, out
    assert out["read"] == {"cold": FILE_COLD, "warm": FILE_WARM}, out
    assert out["rank"] is not None


def test_the_reads_answer_in_a_read_only_transaction_and_the_loops_write_is_refused(case):
    """The server's own word on "writes nothing"."""
    from sqlalchemy.exc import DBAPIError

    async def online(d):
        return 0

    async def check(db):
        w = await _ended_world(db)
        await db.execute(text("SET TRANSACTION READ ONLY"))
        assert (await build(db))["build"] == 1
        assert (await ended(db))["total"] == 6
        for sid, account in ((w["act"], "live"), (w["dele"], "deleted"), (w["none"], "none")):
            assert (await pfile(db, sid))["account"] == account
        assert await pfile(db, _sid()) is None
        with pytest.raises(DBAPIError) as e:
            await ao.take_reading(_NoCommit(db), online)
        assert "read-only transaction" in str(e.value)
    _go(case, check)


# -- the sweep of the declared text inputs -------------------------------------------
#
# The integrator's order of 2026-11-25T01:24:35Z, by class from the round on
# BAN-RECORD-1. THE PLACES are read from the route objects by code
# (_text_inputs): every path, query, header and cookie parameter of text type
# that a route, or a dependency it declares, names. THE PROBES, per place: a
# NUL inside; a lone surrogate inside, as far as the transport carries one (its
# bytes as UTF-8 would write them were surrogates allowed, percent-encoded; the
# value the handler is called with is recorded); for the signature also one
# letter outside ASCII. Every other input is valid, and the signature is made
# over the values as they reach the handler, so a request passes the signature
# check unless the signature is the probe. Each request goes through the whole
# app (its middlewares, the read gate, the framework's checks) in a transaction
# of its own that is rolled back, under an observer of every statement the
# engine sends. THE RULE: no answer is a 500, each request reaches its handler,
# and each answer is its row's in WANTED. The admin id and the signature are
# read by the shared helpers (_is_admin_roster, _verify_admin_hmac), which
# BAN-RECORD-1's fix repaired (1ed611c7, in this tree since the lane's merge of
# main, 6f878eca): those rows stand apart in SHARED, each a 403 of
# _require_admin, answered before any statement binds the value.

OV, ENDED, FILE = "/api/v1/admin/overview", "/api/v1/admin/bans/ended", "/api/v1/admin/player-file"
SWEPT = {OV: ("overview", None), ENDED: ("bans_ended", None), FILE: ("player_file", "target_steam_id")}
SIGNATURE = "hmac_signature"
VALID = {"admin_steam_id": lambda w: w["admin"], "target_steam_id": lambda w: w["player"],
         "search": lambda w: "Probe"}
PAGE0 = "page total 0 rows 0"
WANTED = {
    (OV, "", "none"): (200, "ok", None),
    (ENDED, "", "none"): (200, "page total 1 rows 1", None),
    (FILE, "", "none"): (200, "ok", None),
    (ENDED, "search", "nul"): (200, PAGE0, 0),
    (ENDED, "search", "surrogate"): (200, PAGE0, 1),      # what arrives is text that a bind carries
    (FILE, "target_steam_id", "nul"): (404, "unknown_player", 0),
    (FILE, "target_steam_id", "surrogate"): (404, "unknown_player", 0),
}
SHARED = {}
for _p in SWEPT:
    SHARED[(_p, "admin_steam_id", "nul")] = (403, "Not an admin", 0)
    SHARED[(_p, "admin_steam_id", "surrogate")] = (403, "Not an admin", 0)
    SHARED[(_p, SIGNATURE, "nul")] = (403, "Bad admin signature", 0)
    SHARED[(_p, SIGNATURE, "surrogate")] = (403, "Bad admin signature", 0)
    SHARED[(_p, SIGNATURE, "letter")] = (403, "Bad admin signature", 0)


def _sweep_route(path):
    (r,) = [r for r in main.app.routes if getattr(r, "path", None) == path and "GET" in getattr(r, "methods", ())]
    return r


def _text_inputs(route):
    """(kind, name as sent) of every declared input of text type: the path,
    query, header and cookie parameters of the route and of each dependency
    it declares, depth first, each once."""
    out, todo = [], [route.dependant]
    while todo:
        d = todo.pop(0)
        for kind in ("path", "query", "header", "cookie"):
            for f in getattr(d, kind + "_params"):
                ann = f.field_info.annotation
                if (ann is str or str in typing.get_args(ann)) and (kind, f.alias) not in out:
                    out.append((kind, f.alias))
        todo = list(d.dependencies) + todo
    return out


def _sweep_rows():
    """One valid request per route, then each place's probes."""
    rows = []
    for path in SWEPT:
        rows.append((path, "", "none"))
        for _, name in _text_inputs(_sweep_route(path)):
            rows += [(path, name, p) for p in ("nul", "surrogate") + (("letter",) if name == SIGNATURE else ())]
    return rows


def _probe_value(value, probe):
    """The valid value with the probe inside it: a NUL or a lone surrogate at
    its middle; one letter outside ASCII in place of its first character."""
    k = len(value) // 2
    if probe == "nul":
        return value[:k] + "\x00" + value[k:]
    if probe == "surrogate":
        return value[:k] + "\ud800" + value[k:]
    assert probe == "letter", probe
    return "é" + value[1:]


def _wire(value):
    """The value as the transport carries it: its UTF-8 bytes, percent-encoded.
    A lone surrogate has no UTF-8 form: its bytes are written as UTF-8 would
    write them were surrogates allowed, the most a client can send."""
    return urllib.parse.quote(value.encode("utf-8", "surrogatepass"), safe="")


def _inside(valid, arrived, probe):
    """The part of the arrived value that stands where the probe was put."""
    if probe == "letter":
        return arrived[:1]
    k = len(valid) // 2
    return arrived[k:len(arrived) - (len(valid) - k)]


def _answer_word(path, r):
    try:
        body = r.json()
    except ValueError:
        return r.text[:60]
    if r.status_code == 200:
        if path != ENDED:
            return "ok"
        word = "page total %s rows %d" % (body.get("total"), len(body.get("bans") or []))
        return word if set(body) == {"bans", "total"} else word + " keys " + ",".join(sorted(body))
    if isinstance(body, dict):
        return str(body.get("detail", body.get("error", body)))
    return str(body)[:60]


def _raised(ex):
    """A 500's cause: the error's type and the last function of backend/api
    it passed through."""
    while isinstance(ex, BaseExceptionGroup) and ex.exceptions:
        ex = ex.exceptions[0]
    where = "?"
    for fr in traceback.extract_tb(ex.__traceback__):
        if os.path.normcase(os.path.dirname(os.path.abspath(fr.filename))) == os.path.normcase(API):
            where = fr.name
    return "%s at %s" % (type(ex).__name__, where)


def _carries(params, needle):
    if isinstance(params, dict):
        params = list(params.values())
    if isinstance(params, (list, tuple)):
        return any(_carries(p, needle) for p in params)
    return isinstance(params, str) and needle in params


def _sweep(case, monkeypatch, mutants=None):
    """Every row of _sweep_rows() through the whole app (a mutant handler in
    place of a route's own where `mutants` names one): [(row, answer)], the
    answer {status, word, carried (the statements whose binds hold the value
    that arrived at the row's place), reached, inside, arrived}. The edge check
    (storable_text.stx_gate) is passed by: it answers such text before every
    route, which test_storable_text_gate.py holds, and these rows hold what the
    routes themselves answer to it."""
    async def past_the_edge(request, call_next):
        return await call_next(request)
    monkeypatch.setattr(main._storable_text, "stx_gate", past_the_edge)
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", "test-secret")
    monkeypatch.setattr(main, "_in_maintenance", False)
    monkeypatch.setattr(main, "_RL_BUCKETS", collections.defaultdict(collections.deque))

    async def off(db=None):
        return "off"
    monkeypatch.setattr(read_gate, "current_mode", off)     # ADMIN_SIGNED: the gate refuses nothing in any stage
    for k in ("at", "body"):
        monkeypatch.setitem(ao._kept, k, None)
    hold, called, wires = {}, [], []

    async def session():
        yield hold["db"]
    monkeypatch.setitem(main.app.dependency_overrides, database.get_db, session)

    def recorder(fn):
        async def call(**kw):
            called.append({k: v for k, v in kw.items() if k != "db"})
            return await fn(**kw)
        return call
    for path in SWEPT:
        d = _sweep_route(path).dependant
        monkeypatch.setattr(d, "call", recorder((mutants or {}).get(path, d.call)))

    async def app(scope, receive, send):
        if scope["type"] == "http":
            wires.append(scope["query_string"])
        await main.app(scope, receive, send)

    def one(path, place, probe):
        async def check(db):
            m = await admin(db, "Sweep Admin")
            _, p = await player(db, display_name="Sweep Probe Person")
            now = await db_now(db)
            await ban(db, p, m, now - timedelta(days=9), now - timedelta(days=2))
            action, target = SWEPT[path]
            values = {}
            for kind, name in _text_inputs(_sweep_route(path)):
                if name != SIGNATURE:
                    assert kind == "query", (path, kind, name, "a place of this kind has no sender here")
                    assert name in VALID, (path, name, "a derived place with no valid value in VALID")
                    values[name] = VALID[name]({"admin": m, "player": p})
            valid = dict(values)
            if place and place != SIGNATURE:
                values[place] = _probe_value(values[place], probe)
            wire = {k: _wire(v) for k, v in values.items()}
            seen = QueryParams("&".join("%s=%s" % kv for kv in wire.items()).encode("ascii"))
            sig = hmac.new(b"test-secret", main._admin_canonical(
                seen["admin_steam_id"], action, seen[target] if target else "").encode("utf-8"),
                hashlib.sha256).hexdigest()
            valid[SIGNATURE] = sig
            if place == SIGNATURE:
                sig = _probe_value(sig, probe)
            wire[SIGNATURE] = _wire(sig)
            query = "&".join("%s=%s" % kv for kv in wire.items())
            sent, eng = [], db.bind.sync_engine

            def before(conn, cursor, statement, parameters, context, executemany):
                sent.append(parameters)
            ao._kept["at"] = ao._kept["body"] = None
            hold["db"] = db
            called.clear()
            wires.clear()
            event.listen(eng, "before_cursor_execute", before)
            try:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
                    try:
                        r = await c.get(path + "?" + query, headers={"X-Mod-Version": main.MIN_MOD_VERSION_EFFECTIVE})
                        status, word = r.status_code, _answer_word(path, r)
                    except Exception as ex:                     # the app's error: a 500 to the client
                        status, word = 500, _raised(ex)
            finally:
                event.remove(eng, "before_cursor_execute", before)
            assert len(wires) == 1 and list(QueryParams(wires[0]).multi_items()) == list(
                QueryParams(query.encode("ascii")).multi_items()), (wires, query)
            arrived = QueryParams(wires[0]).get(place) if place else None
            got = {"status": status, "word": word, "reached": bool(called), "arrived": arrived,
                   "carried": None if arrived is None else sum(1 for prm in sent if _carries(prm, arrived)),
                   "inside": None if arrived is None else _inside(valid[place], arrived, probe)}
            if called and place and called[0].get(place) != arrived:
                got["reached"] = "with another value: %s" % ascii(called[0].get(place))
            return got
        return _go(case, check)
    return [(row, one(*row)) for row in _sweep_rows()]


def _sweep_lines_and_problems(rows):
    """The table's lines, its problems, and the rows that are not the answer
    their table names."""
    keys = [row for row, _ in rows]
    named = set(WANTED) | set(SHARED)
    problems = ["no answer named for the derived row %s" % (k,) for k in keys if k not in named]
    problems += ["a named row that no route declares: %s" % (k,) for k in sorted(named - set(keys))]
    lines, red = [], []
    for row, got in rows:
        want = WANTED.get(row) or SHARED.get(row)
        ok = want is not None and (got["status"], got["word"]) == want[:2] and want[2] in (None, got["carried"])
        ok = ok and got["reached"] is True
        lines.append("SWEEP %-6s %-25s %-15s %-9s inside=%-22s reached=%s -> %s %s carried=%s | want %s %s" % (
            "SHARED" if row in SHARED else "LANE", row[0], row[1] or "-", row[2],
            ascii(got["inside"]), got["reached"], got["status"], got["word"], got["carried"],
            want and "%s %s carried=%s" % want, "ok" if ok else "RED"))
        if not ok:
            problems.append(lines[-1])
            red.append(row)
    return lines, problems, red


PROBE_INPUTS = [("path", "word"), ("query", "q"), ("header", "x-probe"), ("cookie", "c_probe")]


def _probe_route():
    """A route made for the walker: one text input of each kind it walks (a
    path and a query parameter on the route, a header and a cookie declared
    by its dependency) and an integer query parameter, which it leaves out."""
    from fastapi import Cookie, Depends, FastAPI, Header
    probe_app = FastAPI()

    async def needs(x_probe: str | None = Header(None), c_probe: str | None = Cookie(None)):
        return x_probe, c_probe

    @probe_app.get("/t/{word}")
    async def t(word: str, q: str = "", n: int = 0, h=Depends(needs)):
        return {}
    return probe_app.routes[-1]


def _check_the_walker(walk):
    found = walk(_probe_route())
    for kind, name in PROBE_INPUTS:
        assert (kind, name) in found, f"the {kind} input {name} not found: {found}"
    assert found == PROBE_INPUTS, found


def test_the_sweeps_walker_reads_each_kind_of_declared_input():
    """The walker on a route made for it, which declares one text input of
    each kind the walker reads, each found; then on the three routes."""
    _check_the_walker(_text_inputs)
    places = {p: _text_inputs(_sweep_route(p)) for p in SWEPT}
    print("\nSWEEP PLACES", places)
    assert all(places.values()) and all(k == "query" for v in places.values() for k, _ in v), places


_WALKED = '("path", "query", "header", "cookie")'


def _walker_changed(old, new):
    """The walker's own source with one change, defined in a copy of this
    module's namespace (the copy of the mutant; this file is not edited)."""
    src = textwrap.dedent(inspect.getsource(_text_inputs))
    assert src.count(old) == 1, (old, src.count(old))
    ns = dict(globals())
    exec(compile(src.replace(old, new), "<mutant>", "exec"), ns)
    return ns["_text_inputs"]


@pytest.mark.parametrize("kind", [k for k, _ in PROBE_INPUTS])
def test_mutant_the_walker_without_one_kinds_walk_is_red(kind):
    """That kind's walk taken out of the walker: the walker's own case is red
    there, at that kind. The unchanged copy is green."""
    rest = "(" + ", ".join('"%s"' % k for k, _ in PROBE_INPUTS if k != kind) + ")"
    with pytest.raises(AssertionError) as red:
        _check_the_walker(_walker_changed(_WALKED, rest))
    print("RED", kind, red.value)
    assert f"the {kind} input" in str(red.value), red.value
    _check_the_walker(_walker_changed(_WALKED, _WALKED))


def test_the_input_sweep(case, monkeypatch, capsys):
    rows = _sweep(case, monkeypatch)
    lines, problems, _ = _sweep_lines_and_problems(rows)
    with capsys.disabled():
        print("\n" + "\n".join(lines))
    assert problems == [], "\n".join(problems)


# The two repairs, each in its handler once the signature check has passed and
# before the first statement that binds the value: (path, the field, the test).
REPAIRS = {ENDED: ("search", "if _search_holds_no_text(search):"),
           FILE: ("target_steam_id", "if not _mod_target_ok(target_steam_id):")}


def _handler_source(path):
    src = textwrap.dedent(inspect.getsource(_sweep_route(path).endpoint))
    return src[src.index("async def "):]


def _repair_taken_out(path):
    """The route's handler with its repair's test made False, defined in a
    copy of main's namespace (the copy of the mutant; main.py is not edited)."""
    _, check = REPAIRS[path]
    src = _handler_source(path)
    assert src.count(check) == 1, (path, check, src.count(check))
    ns = dict(main.__dict__)
    exec(compile(src.replace(check, "if False:"), "<mutant>", "exec"), ns)
    return ns[_sweep_route(path).endpoint.__name__]


@pytest.mark.parametrize("path", sorted(REPAIRS))
def test_each_repair_stands_after_the_gate_and_before_the_read(path):
    src = _handler_source(path)
    _, check = REPAIRS[path]
    assert src.count(check) == 1, (path, check)
    assert src.index("await _require_admin(") < src.index(check) < src.index("await _admin_overview."), path
    assert _repair_taken_out(path).__code__.co_filename == "<mutant>"


@pytest.mark.parametrize("path", sorted(REPAIRS))
def test_mutant_a_repair_taken_out_turns_its_fields_rows_red(case, monkeypatch, capsys, path):
    """Each repair taken out: the sweep's rows of its field are red, and only
    those (the surrogate of the search arrives as text a bind carries, so its
    row is the same answer either way)."""
    field, _ = REPAIRS[path]
    _, problems, red = _sweep_lines_and_problems(_sweep(case, monkeypatch, {path: _repair_taken_out(path)}))
    with capsys.disabled():
        print("\nRED", path, field, *problems, sep="\n")
    want = {ENDED: [(ENDED, "search", "nul")],
            FILE: [(FILE, "target_steam_id", "nul"), (FILE, "target_steam_id", "surrogate")]}[path]
    assert red == want, red


# -- migration 432 as a file -------------------------------------------------------

def _on(schema, body):
    async def go():
        conn = await harness.connect_bound(lh.DSN, schema)
        try:
            return await body(conn)
        finally:
            await conn.close()
    return _run(go())


def _sql(path):
    with io.open(path, encoding="utf-8") as fh:
        return fh.read()


# A table of the name with 432's columns and default whose primary key is deferrable.
DEFERRABLE_KEY = ("CREATE TABLE activity_hourly (hour TIMESTAMPTZ PRIMARY KEY DEFERRABLE, online INTEGER NOT NULL,"
                  " queue INTEGER NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT now())")


async def _shape(conn):
    return await conn.fetch(
        "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,"
        "       pg_get_expr(d.adbin, d.adrelid) FROM pg_attribute a"
        "  LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum"
        " WHERE a.attrelid = to_regclass(format('%I.activity_hourly', current_schema()))"
        "   AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum")


def test_432_applies_twice_and_its_rollback_twice(case):
    async def body(conn):
        await conn.execute(_sql(R432))
        assert await _shape(conn) == []
        await conn.execute(_sql(R432))
        await conn.execute(_sql(M432))
        first = [tuple(r) for r in await _shape(conn)]
        assert first == [("hour", "timestamp with time zone", True, None), ("online", "integer", True, None),
                         ("queue", "integer", True, None), ("updated_at", "timestamp with time zone", True, "now()")]
        await conn.execute("INSERT INTO activity_hourly (hour, online, queue) VALUES (date_trunc('hour', now()), 4, 1)")
        await conn.execute(_sql(M432))
        assert [tuple(r) for r in await _shape(conn)] == first
        assert await conn.fetchval("SELECT count(*) FROM activity_hourly") == 1
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute("INSERT INTO activity_hourly (hour, online, queue)"
                               " SELECT hour, 9, 9 FROM activity_hourly")
        await conn.execute("DELETE FROM activity_hourly")
    _on(case, body)


@pytest.mark.parametrize("ddl,message", [
    ("CREATE TABLE activity_hourly (hour TIMESTAMPTZ PRIMARY KEY, online BIGINT NOT NULL, queue INTEGER NOT NULL,"
     " updated_at TIMESTAMPTZ NOT NULL DEFAULT now())", "has the columns"),
    ("CREATE TABLE activity_hourly (hour TIMESTAMPTZ PRIMARY KEY, online INTEGER, queue INTEGER NOT NULL,"
     " updated_at TIMESTAMPTZ NOT NULL DEFAULT now())", "has the columns"),
    ("CREATE TABLE activity_hourly (hour TIMESTAMPTZ NOT NULL, online INTEGER NOT NULL, queue INTEGER NOT NULL,"
     " updated_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (online))", "primary key"),
    ("CREATE TABLE activity_hourly (hour TIMESTAMPTZ PRIMARY KEY, online INTEGER NOT NULL, queue INTEGER NOT NULL,"
     " updated_at TIMESTAMPTZ NOT NULL)", "the default of activity_hourly.updated_at is none"),
    (DEFERRABLE_KEY, "the primary key of activity_hourly is deferrable")])
def test_432_refuses_the_name_with_another_shape(case, ddl, message):
    """Each table of the name that differs from 432's in what 432 checks is
    refused with its own message, and nothing is applied: the table keeps no
    comment of the file's DO block."""
    async def body(conn):
        await conn.execute(_sql(R432))
        try:
            await conn.execute(ddl)
            with pytest.raises(asyncpg.RaiseError) as e:
                await conn.execute(_sql(M432))
            assert message in str(e.value) and str(e.value).startswith("432:")
            await conn.execute("ROLLBACK")
            assert await conn.fetchval("SELECT obj_description(to_regclass(format('%I.activity_hourly',"
                                       " current_schema())), 'pg_class')") is None
        finally:
            await conn.execute("DROP TABLE IF EXISTS activity_hourly")
            await conn.execute(_sql(M432))
    _on(case, body)


def test_the_engine_refuses_the_loops_statement_on_a_deferrable_key(case):
    """The ground of 432's check of a deferrable key: on a table of the name
    whose primary key is deferrable, the loop's statement SQL_READING (its ON
    CONFLICT (hour) DO UPDATE) is refused by the engine itself, by the class of
    its error (object_not_in_prerequisite_state, 55000). The control: on the
    file's own table the same statement takes the reading."""
    reading = ao.SQL_READING.replace("CAST(:online AS integer)", "CAST($1 AS integer)")
    assert reading.count("$1") == 1 and ":online" not in reading

    async def body(conn):
        await conn.execute(_sql(R432))
        try:
            await conn.execute(DEFERRABLE_KEY)
            with pytest.raises(asyncpg.exceptions.ObjectNotInPrerequisiteStateError) as e:
                await conn.execute(reading, 3)
            assert e.value.sqlstate == "55000", e.value
            await conn.execute("DROP TABLE activity_hourly")
            await conn.execute(_sql(M432))
            await conn.execute(reading, 3)
            assert await conn.fetchval("SELECT count(*) FROM activity_hourly") == 1
        finally:
            await conn.execute("DROP TABLE IF EXISTS activity_hourly")
            await conn.execute(_sql(M432))
    _on(case, body)
