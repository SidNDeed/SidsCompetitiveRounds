"""LEAVE-FREE-1: a leave before two points costs nothing (migration 438).

What this file proves, cell by cell. Every database case runs the real
handlers of main.py and match_hold.py on a case schema built by cf_pg (438's
table and column are replayed with every other numbered migration).

  1  room_exit_frees_at_once. POST /api/v1/team/queue/room-exit, with 0 games
     and live in-match evidence, and with one team_matches row: the caller's
     team lease and team_queue row are gone, the other three seats' leases
     and rows are kept, the series row is unchanged outside the columns of
     IN_MATCH_HOLD_COLUMNS, and one room_exit_leaves row (room, caller,
     'team', series) is written.
  2  room_exit_never_dissolves. 0 games, no evidence: the series stays
     'active' and the other three rows are unchanged. CONTROL: the queue
     leave on the same state cancels the series (today's behaviour).
  3  room_exit_fence. A lease of another room's series is kept; a same-room
     successor series' lease is released; the route requires the caller's
     session (a stand-in check that answers 401: nothing changes) and a seat
     of the named series (403: nothing changes). room_exit_after_a_relock: an
     exit that arrives within 90 s of the same four taking the series up again
     (relocked_at) answers "stale" and moves nothing; a later one frees.
  4  settle_releases. The lead-forfeit and dc_incomplete writes of the
     report-dc route delete the series' team leases in the same transaction
     (a failing release statement rolls the whole report back), keep a lease
     of another group, and answer as they do without the release; the
     fallback sweep releases the same way, skips a lease row another
     transaction holds (SKIP LOCKED) and waits on no lock. A report with
     is_fallback set releases nothing.
  5  continuation_after_leave_refused. The 2v2 and 1v2 continuations, on the
     create path and on the idempotent-return path, answer 409
     LF_LEFT_ROOM_DETAIL when (room, roster seat) has a record; without one
     they answer as today ("created" / "existing").
  6  hold_open_refused_left / room_exit_closes_hold / drop_still_held. The
     hold-open route refuses with reason "left" for a held seat with a
     record; without one the hold opens as today. The room-exit closes the
     seat's open hold with closed_reason 'left' in its own transaction.
  7  ovt_in_room_exit_records: the 1v2 queue leave with cause exactly
     in_room_exit writes the record (mode 'ovt'); in_room_timeout writes none.
  8  casual both ways. report_casual_dc below two points answers
     "below_two_points" and writes nothing (no event, no count, no players
     row for a new leaver); 1-1 and a 4-0 game are recorded and counted; no
     score answers "unscored" and moves nothing.
  9  the ping rule. Four presence pings that name no group keep the lease
     (away_pings 4); the fifth deletes the caller's own lease of that group
     and nothing else; the group's in_match ping sets the count back to 0; a
     ping whose session names another seat changes nothing; a ranked lease
     is never counted. THE FAILURE DIRECTION: with the count's UPDATE failing,
     five pings keep the lease and its expiry. THE BEAT: while a beat of the
     caller's own from that series' room is under 60 s old, a ping counts like
     the group's in_match ping (nothing is counted, a count goes back to 0); a
     beat that is older, another seat's or from another room keeps nothing.
 10  a seat released by the ping rule is not leased again by the group's next
     in_match ping: the evidence is published as today, the lease stays gone
     (_lease_renew cannot create), the series stays active. The next battle
     goes on (M-b): every seat's in_match ping, the released seat's signed
     report that ends the series, the settlement; every seat's result, counts
     and lease row equal a control's with no release, but the released seat's
     lease.
 11  ranked room-exit: the caller's (ranked, series) lease is released and
     nothing else; another group or no lease answers 200 released 0; a
     non-seat 403; the session is required.
 12  (q1 e) account deletion: the deletion answers anonymized and commits the
     leaver's rewritten steam_id (the seats carry numeric invented ids: an id
     outside main._mod_target_ok is answered not_found with no statement);
     then no room_exit_leaves row names the deleted id, another seat's record
     is kept, and the stayers' continuation is refused before (409, the
     record) and after the deletion (404, the leaver's steam_id no longer
     resolves). MQ1E: without its forget step the deletion is red there by
     the leaver's own record.
 13  STATIC: 438's table has exactly one uuid column naming a player
     (player_id), and the forget step deletes by it.
 14  STATIC: the readers census of queue_leases.
  Q1 (the record's key, main._lf_room_key): a stored room of 64 characters
     is found by a continuation naming it, and one naming a longer id is
     refused by the admission (b1); a stored room with outer blanks is written
     and read under the stripped key, by the continuation naming the stripped
     room and by the hold-open check, and the name with its blanks is refused
     by the admission (b2); a series with no room writes no record (c).
  H1 (the admission, main._lf_room_admitted): both continuations refuse a
     room name outside normal form (over 64 characters, or changed by
     str.strip()) with 409 LF_ROOM_FORM_DETAIL and write no row: outer U+00A0
     and outer 0x1f (i), 65 characters and blanks alone (ii). THE CONTROL in
     the same cell: the plain name meets the leave record's refusal, and with
     no record it continues (iii). With LF_H1_RED_FIRST=1 the (i) nodes run
     their cell under red_at: the red first at 3aec7d76's main.py. One mutant
     per route (iv); a static node holds the admission's place and rule.
  MUTANTS (the nodes named *mutant*): each mutant is red at its named assert
     (red_at) or its named check (MQ1E; the static order census), a red at
     any other assert fails the node, and each control is green.

CF_TEST_PG_DSN names the lane database; unset and not waived, every database
case FAILS (cf_pg.require_live_pg). The static cases run without it. Steam
ids are the harnesses' invented ids.
"""

import ast
import asyncio
import hashlib
import hmac
import inspect
import os
import re
import sys
import textwrap
import time
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402

import inv_pg  # noqa: E402
import migration_table_ddl  # noqa: E402
import test_match_hold_pg as hold_test  # noqa: E402
import main  # noqa: E402
from inv_pg import Req  # noqa: E402

match_hold = hold_test.match_hold     # the copy the hold routes run (MATCH_HOLD_SRC aware)

API_DIR = os.path.join(HERE, "..", "api")
SECRET = "lf1-test-secret"
# Invented account ids no case seeds: a leaver the casual report has never seen.
NEW_LEAVER_BASE = inv_pg.STEAM_BASE + 900000
AUTO = object()
# H1 (the integrator's ruling of 2026-12-01T17:05:45Z, point 2): the
# admission's detail, main.LF_ROOM_FORM_DETAIL, pinned here so that a cell
# also runs at a main.py that has no admission (3aec7d76's).
FORM_DETAIL = "Continuation refused: the room name is not in normal form"
# LF_H1_RED_FIRST=1: each (i) node runs its cell under red_at (the red first).
H1_RED_FIRST = os.environ.get("LF_H1_RED_FIRST") == "1"


# == the harness ===============================================================

async def _own_seat(request, db):
    """Stand-in for main._session_seat: the request's session names the seat
    the Req carries."""
    return getattr(request, "sid", None)


async def _refuse_session(request, steam_id, db, **_kw):
    """A session check that rejects the caller."""
    raise HTTPException(401, "session_required")


def lf_case(monkeypatch, body, prefix):
    """inv_pg's case, with the HMAC secret set, the in-match evidence map
    emptied, the process aged past the evidence window (a young process
    vetoes every settle) and the session-seat stand-in installed."""
    async def wrapped(env):
        monkeypatch.setattr(main, "MATCH_HMAC_SECRET", SECRET)
        monkeypatch.setattr(main, "_in_match_seen", {})
        monkeypatch.setattr(main, "_PROCESS_STARTED_AT",
                            time.monotonic() - 3 * main.IN_MATCH_TTL_SEC)
        monkeypatch.setattr(main, "_session_seat", _own_seat)
        got = await env.conn.fetchrow(
            "SELECT to_regclass('room_exit_leaves') IS NOT NULL AS t,"
            "       EXISTS (SELECT 1 FROM information_schema.columns"
            "                WHERE table_schema = current_schema() AND table_name = 'queue_leases'"
            "                  AND column_name = 'away_pings') AS c")
        assert (got["t"], got["c"]) == (True, True), ("the case build lacks 438", dict(got))
        await body(env)
    inv_pg.case(monkeypatch, wrapped, prefix=prefix)


def _sig(canonical, secret=SECRET):
    return hmac.new(secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()


def new_room(tag="team"):
    return "%s_%s" % (tag, uuid.uuid4().hex[:10])


def _mutant_fn(module, name, old, new):
    """A function of `module` rebuilt from its source with `old` replaced."""
    src = textwrap.dedent(inspect.getsource(getattr(module, name)))
    assert src.count(old) == 1, (name, old)
    ns = {}
    exec(compile(src.replace(old, new), module.__file__, "exec"), module.__dict__, ns)
    return ns[name]


def _mutant_route(module, name, old, new):
    """_mutant_fn for a route: the rebuilt function drops its one decorator,
    so the rebuild registers no second route on the app."""
    src = textwrap.dedent(inspect.getsource(getattr(module, name)))
    assert src.count(old) == 1, (name, old)
    tree = ast.parse(src.replace(old, new))
    (fn,) = tree.body
    assert fn.name == name and len(fn.decorator_list) == 1, (name, len(fn.decorator_list))
    fn.decorator_list = []
    ns = {}
    exec(compile(tree, module.__file__, "exec"), module.__dict__, ns)
    return ns[name]


async def red_at(marker, scenario, *a):
    """red, and red at the assertion whose message holds `marker`: a red at
    any other assertion fails the mutant node."""
    try:
        await scenario(*a)
    except AssertionError as e:
        assert marker in str(e), ("red at another assertion", marker, str(e)[:300])
        return True
    return False


class Group:
    __slots__ = ("mode", "sid", "room", "ps")

    def __init__(self, mode, sid, room, ps):
        self.mode, self.sid, self.room, self.ps = mode, sid, room, ps


TEAM_SQL = (
    "INSERT INTO team_series (id, t1a_id, t1b_id, t2a_id, t2b_id, t1_series_wins,"
    " t2_series_wins, status, rebalance_count, created_at, completed_at,"
    " spawn_confirmations, spawn_confirmed_by, photon_room_id, region)"
    " VALUES (gen_random_uuid(), $1, $2, $3, $4, 0, $5, $6, 0, clock_timestamp(),"
    "         CASE WHEN $8 THEN clock_timestamp() END, 0, '[]'::jsonb, $7, 'eu')"
    " RETURNING id")
OVT_SQL = (
    "INSERT INTO ovt_series (solo_id, duo_a_id, duo_b_id, status, photon_room_id, region,"
    " completed_at) VALUES ($1, $2, $3, $4, $5, 'eu', CASE WHEN $6 THEN clock_timestamp() END)"
    " RETURNING id")
# ASK G: every NOT NULL column of models.RankedSeries (models.py:499-525)
# whose default is the ORM's, not the database's, is written here; the case
# schema carries no server default for them (be363f7e's red row:
# p1_series_wins).
RANKED_SQL = (
    "INSERT INTO ranked_series (id, player1_id, player2_id, status, live_p1_points,"
    " live_p2_points, p1_series_wins, p2_series_wins, created_at, is_tournament,"
    " is_private) VALUES (gen_random_uuid(), $1, $2, 'active', $3, $4, 0, 0,"
    " clock_timestamp(), FALSE, FALSE) RETURNING id")
TEAM_MATCH_SQL = (
    "INSERT INTO team_matches (series_id, t1a_id, t1b_id, t2a_id, t2b_id, t1_rounds_won,"
    " t2_rounds_won, t1_points_total, t2_points_total, winner_team, ended_at, photon_room_id)"
    " VALUES ($1, $2, $3, $4, $5, 3, 1, 0, 0, 1, NOW(), $6)")
RECORD_SQL = ("INSERT INTO room_exit_leaves (room_name, player_id, mode, series_id)"
              " VALUES ($1, $2, $3, $4)")


async def team_series(env, ps=None, *, room=AUTO, status="active", t2_wins=0, queue=True):
    """A 2v2 series of four players (seat i = t1a, t1b, t2a, t2b), each with a
    matched team_queue row naming it when `queue`."""
    ps = ps or await env.players(4)
    room = new_room() if room is AUTO else room
    sid = await env.conn.fetchval(TEAM_SQL, ps[0].id, ps[1].id, ps[2].id, ps[3].id,
                                  t2_wins, status, room, status == "completed")
    if queue:
        for p in ps:
            await hold_test.queue_row(env.conn, "team", p.id, p.sid, "rjs1", sid)
    return Group("team", sid, room, ps)


async def ovt_series(env, ps=None, *, room=AUTO, status="active", queue=True):
    ps = ps or await env.players(3)
    room = new_room("ovt") if room is AUTO else room
    sid = await env.conn.fetchval(OVT_SQL, ps[0].id, ps[1].id, ps[2].id, status, room,
                                  status == "completed")
    if queue:
        for p in ps:
            await hold_test.queue_row(env.conn, "ovt", p.id, p.sid, "rjs1", sid)
    return Group("ovt", sid, room, ps)


async def lease(env, p, mode, gid, ttl=None):
    """`p`'s lease, written by the code's own acquire (the gate is the
    caller's, as at a formation that already holds it)."""
    async with env.sm() as db:
        await db.execute(text("DELETE FROM queue_leases WHERE player_id = :pid"), {"pid": p.id})
        assert await main._lease_acquire(db, p.id, mode, gid,
                                         main.LEASE_TTL_INGAME if ttl is None else ttl,
                                         _gate_held=True)
        await db.commit()


async def lease_of(env, p):
    r = await env.conn.fetchrow(
        "SELECT mode, group_id, away_pings, expires_at, renewed_at FROM queue_leases"
        " WHERE player_id = $1", p.id)
    return dict(r) if r is not None else None


async def queue_of(env, p, table="team_queue"):
    return await env.conn.fetchval(
        "SELECT CAST(q AS text) FROM %s q WHERE player_id = $1" % table, p.id)


# The in-match hold's columns: QCLOSE-1's design D8 and migration 437 (the
# integrator's ruling of 2026-12-02T03:09:36Z, point 4). D8 stores a published
# in-match claim in the group's own row, in the columns that migration 437
# adds; each entry is one such column with the tables 437 adds it to. The hold
# writes them by design (the presence ping, for a published in-match claim; the
# 1v1 live-points post, inside its own UPDATE), and no rule of this lane writes
# them. Every whole-row compare in this file of a row of those tables (through
# series_text and state) reads it by row_text, which leaves out exactly that
# table's columns named here and nothing else. row_text reads the row as
# to_jsonb minus those keys: at a tip without migration 437 a key is absent and
# removes nothing, so each compare holds at both tips.
IN_MATCH_HOLD_COLUMNS = (
    ("last_in_match_at", ("ffa_lobbies", "team_series", "ovt_series")),
    ("live_points_at", ("ranked_series",)),
)


def row_text(table, alias):
    """The SQL of one whole row of `table`, named `alias` in its FROM, as a
    compare reads it: the row cast to text, or, for a table named in
    IN_MATCH_HOLD_COLUMNS, the row's jsonb text without that table's columns."""
    keys = [col for col, tables in IN_MATCH_HOLD_COLUMNS if table in tables]
    if not keys:
        return "CAST(%s AS text)" % alias
    return "CAST(to_jsonb(%s) - CAST(ARRAY[%s] AS text[]) AS text)" % (
        alias, ", ".join("'%s'" % key for key in keys))


async def series_text(env, sid, table="team_series"):
    return await env.conn.fetchval(
        "SELECT %s FROM %s s WHERE id = $1" % (row_text(table, "s"), table), sid)


async def series_status(env, sid, table="team_series"):
    return await env.conn.fetchval("SELECT status FROM %s WHERE id = $1" % table, sid)


async def records(env, room=None, pid=None):
    rows = await env.conn.fetch(
        "SELECT room_name, player_id, mode, series_id FROM room_exit_leaves"
        " ORDER BY room_name, player_id")
    return [tuple(r) for r in rows
            if (room is None or r["room_name"] == room) and (pid is None or r["player_id"] == pid)]


async def record(env, room, pid, mode, sid):
    await env.conn.execute(RECORD_SQL, room, pid, mode, sid)


STATE_TABLES = ("queue_leases", "team_queue", "team_series", "ovt_queue", "ovt_series",
                "ranked_series", "room_exit_leaves", "match_seat_holds", "players")


async def state(env):
    out = {}
    for t in STATE_TABLES:
        if await env.conn.fetchval("SELECT to_regclass($1) IS NOT NULL", t):
            rows = await env.conn.fetch("SELECT %s AS r FROM %s x" % (row_text(t, "x"), t))
            out[t] = sorted(r["r"] for r in rows)
    return out


# -- the calls -------------------------------------------------------------------

def room_exit(p, sid, *, seat=None):
    req = Req(seat.sid if seat is not None else p.sid)
    return lambda db: main.team_queue_room_exit(
        request=req, steam_id=p.sid, expected_series_id=str(sid), db=db)


def ranked_exit(p, sid):
    return lambda db: main.ranked_queue_room_exit(
        request=Req(p.sid), steam_id=p.sid, expected_series_id=str(sid), db=db)


def team_leave(p):
    return lambda db: main.team_queue_leave(Req(p.sid), steam_id=p.sid,
                                            expected_series_id=None, db=db)


def ovt_leave(p, cause):
    return lambda db: main.ovt_queue_leave(Req(p.sid), steam_id=p.sid, cause=cause,
                                           expected_series_id=None, db=db)


def report_dc(g, dc, rep, *, fallback=False):
    sig = _sig("%s:%s:%s:dc" % (rep.sid, g.sid, dc.sid))
    return lambda db: main.team_series_report_dc(
        series_id=str(g.sid), reporter_steam_id=rep.sid, dc_player_steam_id=dc.sid,
        t1_points_total=0, t2_points_total=0, photon_room_id=None, is_fallback=fallback,
        hmac_sig=sig, game_token=None, token_sig=None, db=db)


def continuation(mode, steams, room, *, reporter=None, secret=SECRET):
    """The signed continuation request of `mode` for `steams` in `room`; the
    reporter is the lowest numeric id (the route's rule) unless named."""
    numeric = [s for s in steams if s.isdigit()]
    rep = reporter or (min(numeric, key=int) if numeric else steams[0])
    if mode == "team":
        sig = _sig("team-continuation:%s:%s:%s:%s:%s:%s" % (
            steams[0], steams[1], steams[2], steams[3], room, rep), secret)
        req = main._TeamContinuationReq(
            reporter_steam_id=rep, room_id=room, region="eu", t1a_steam=steams[0],
            t1b_steam=steams[1], t2a_steam=steams[2], t2b_steam=steams[3], hmac_signature=sig)
        return lambda db: main.team_series_continuation(req, db=db)
    sig = _sig("ovt-continuation:%s:%s:%s:%s:%s" % (steams[0], steams[1], steams[2], room, rep),
               secret)
    req = main._TeamContinuationReq(
        reporter_steam_id=rep, room_id=room, region="eu", t1a_steam=steams[0],
        t1b_steam=steams[1], t2a_steam=steams[2], t2b_steam=steams[2], hmac_signature=sig)
    return lambda db: main.ovt_series_continuation(req, db=db)


def ping(p, in_match=None, *, seat=None):
    req = Req(seat.sid if seat is not None else p.sid)
    return lambda db: main.presence_ping(
        request=req, steam_id=p.sid, in_match=str(in_match) if in_match else None, db=db)


def casual(rep, leaver_sid, room, pts, rounds):
    return lambda db: main.report_casual_dc(
        request=Req(rep.sid), reporter_steam_id=rep.sid, leaver_steam_id=leaver_sid,
        room_id=room, leaver_display_name=None, game_room_id=None, pts=pts, rounds=rounds,
        db=db)


async def sweep(env):
    async with env.sm() as db:
        return await main._team_dc_fallback_sweep_once(db)


# == 1. room_exit_frees_at_once ===================================================

async def sc_room_exit_frees(env, games=0):
    g = await team_series(env)
    for p in g.ps:
        await lease(env, p, "team", g.sid)
    if games:
        await env.conn.execute(TEAM_MATCH_SQL, g.sid, *[p.id for p in g.ps], g.room + "_123456_r4")
    else:
        main._in_match_touch(str(g.sid))          # live evidence of game 1
    me, others = g.ps[0], g.ps[1:]
    before = [(await lease_of(env, p), await queue_of(env, p)) for p in others]
    series_before = await series_text(env, g.sid)
    ans = await env.call(room_exit(me, g.sid))
    assert ans.status == 200 and ans.body == {"status": "left", "released": 1, "recorded": True}, \
        ("B1 answer", games, ans)
    assert await lease_of(env, me) is None, "B1: the caller's team lease is kept"
    assert await queue_of(env, me) is None, "B1: the caller's team_queue row is kept"
    assert [(await lease_of(env, p), await queue_of(env, p)) for p in others] == before, \
        "B1: another seat's lease or row moved"
    assert await series_text(env, g.sid) == series_before, "B1: the series row moved"
    assert await records(env, g.room) == [(g.room, me.id, "team", g.sid)], "B1: the leave record"


def test_room_exit_frees_at_once(monkeypatch):
    async def body(env):
        await sc_room_exit_frees(env, games=0)
        await sc_room_exit_frees(env, games=1)
    lf_case(monkeypatch, body, "lf1")


# == 2. room_exit_never_dissolves =================================================

def test_room_exit_never_dissolves(monkeypatch):
    async def body(env):
        g = await team_series(env)                # 0 games, no evidence
        others = g.ps[1:]
        before = [await queue_of(env, p) for p in others]
        ans = await env.call(room_exit(g.ps[0], g.sid))
        assert ans.status == 200 and ans["status"] == "left", ans
        assert await series_status(env, g.sid) == "active", "B1: the room-exit dissolved the series"
        assert [await queue_of(env, p) for p in others] == before, "B1: another seat's row moved"
        # CONTROL: the queue leave on the same state cancels it, as today.
        c = await team_series(env)
        ans = await env.call(team_leave(c.ps[0]))
        assert ans.status == 200, ans
        assert await series_status(env, c.sid) == "cancelled", "CONTROL: today's leave cancels"
    lf_case(monkeypatch, body, "lf2")


# == 3. room_exit_fence ===========================================================

def test_room_exit_fence(monkeypatch):
    async def body(env):
        # A lease of another room's series is kept.
        g = await team_series(env)
        me = g.ps[0]
        o = await team_series(env, g.ps, room=new_room(), status="completed", queue=False)
        await lease(env, me, "team", o.sid)
        kept = await lease_of(env, me)
        ans = await env.call(room_exit(me, g.sid))
        assert ans.status == 200 and ans["released"] == 0, ans
        assert await lease_of(env, me) == kept, "fence: another room's lease was released"

        # A same-room successor (a continuation keeps the room): its lease goes.
        s1 = await team_series(env, room=new_room(), status="completed", queue=False)
        s2 = await team_series(env, s1.ps, room=s1.room, status="active", queue=True)
        me = s1.ps[0]
        await lease(env, me, "team", s2.sid)
        ans = await env.call(room_exit(me, s1.sid))
        assert ans.status == 200 and ans.body == {"status": "left", "released": 1,
                                                  "recorded": True}, ans
        assert await lease_of(env, me) is None, "fence: the successor's lease was kept"
        assert await queue_of(env, me) is None, "fence: the successor's row was kept"
        assert await records(env, s1.room) == [(s1.room, me.id, "team", s1.sid)]

        # The caller's own session is required: 401, nothing changes.
        x = await team_series(env)
        for p in x.ps:
            await lease(env, p, "team", x.sid)
        snap = await state(env)
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_check_steam_session", _refuse_session)
            ans = await env.call(room_exit(x.ps[0], x.sid))
        assert ans.status == 401, ans
        assert await state(env) == snap, "a refused session changed a row"

        # A seat of the named series is required: 403, nothing changes.
        stranger = await env.player()
        snap = await state(env)
        ans = await env.call(room_exit(stranger, x.sid))
        assert (ans.status, ans.body) == (403, "Not a member of that series"), ans
        assert await state(env) == snap, "a non-member's exit changed a row"
    lf_case(monkeypatch, body, "lf3")


# The client repeats a confirmed exit that was not answered, up to 64 seconds
# long. When the same four take the series up again in the meantime
# (relocked_at), a late try names the new sitting, and he has not left that one.

async def _exit_after_relock(env, secs):
    """The same four took the series up again `secs` seconds ago; now seat 0's
    room-exit arrives: (series, answer, the rows before it)."""
    g = await team_series(env)
    for p in g.ps:
        await lease(env, p, "team", g.sid)
    got = await env.conn.execute(
        "UPDATE team_series SET relocked_at = clock_timestamp() - make_interval(secs => $2)"
        " WHERE id = $1", g.sid, float(secs))
    assert got == "UPDATE 1", got
    before = await state(env)
    ans = await env.call(room_exit(g.ps[0], g.sid))
    assert ans.status == 200, ("RELOCK", secs, ans)
    return g, ans, before


async def sc_late_try_after_a_relock(env):
    g, ans, before = await _exit_after_relock(env, 30)
    assert ans.body == {"status": "left", "stale": True}, ("RELOCK 30 s: the answer", ans)
    assert await state(env) == before, "RELOCK 30 s: a late try moved a row"


async def sc_exit_of_the_new_sitting(env):
    g, ans, _ = await _exit_after_relock(env, 120)
    assert ans.body == {"status": "left", "released": 1, "recorded": True}, \
        ("RELOCK 120 s: the answer", ans)
    assert await lease_of(env, g.ps[0]) is None, "RELOCK 120 s: the caller's lease is kept"
    assert await records(env, g.room) == [(g.room, g.ps[0].id, "team", g.sid)], \
        "RELOCK 120 s: the leave record"


def test_room_exit_after_a_relock(monkeypatch):
    async def body(env):
        await sc_late_try_after_a_relock(env)
        await sc_exit_of_the_new_sitting(env)
        for old, new, sc, marker in (
                ('if s["relocked"]:', "if False:", sc_late_try_after_a_relock, "RELOCK 30 s"),
                ("INTERVAL '90 seconds'", "INTERVAL '10 minutes'", sc_exit_of_the_new_sitting,
                 "RELOCK 120 s"),
                ("INTERVAL '90 seconds'", "INTERVAL '20 seconds'", sc_late_try_after_a_relock,
                 "RELOCK 30 s")):
            with pytest.MonkeyPatch.context() as m:
                m.setattr(main, "team_queue_room_exit",
                          _mutant_route(main, "team_queue_room_exit", old, new))
                assert await red_at(marker, sc, env), ("not red", old, new)
            await sc(env)                                            # control
    lf_case(monkeypatch, body, "lf3r")


def test_q1_c_null_room_writes_no_record(monkeypatch):
    """A series with no room: 200, only the exact series' lease and the
    caller's team_queue row there are deleted, no room_exit_leaves row."""
    async def body(env):
        a = await team_series(env, room=None)
        b = await team_series(env, a.ps, room=None, status="completed", queue=False)
        me = a.ps[0]
        await lease(env, me, "team", b.sid)
        kept = await lease_of(env, me)
        ans = await env.call(room_exit(me, a.sid))
        assert ans.status == 200 and ans.body == {"status": "left", "released": 0,
                                                  "recorded": False}, ans
        assert await lease_of(env, me) == kept, "Q1 (c): another NULL-room series' lease went"
        assert await queue_of(env, me) is None, "Q1 (c): the exact series' row was kept"
        ans = await env.call(room_exit(me, b.sid))
        assert ans.status == 200 and ans.body == {"status": "left", "released": 1,
                                                  "recorded": False}, ans
        assert await lease_of(env, me) is None, "Q1 (c): the exact series' lease was kept"
        assert await records(env, pid=me.id) == [], "Q1 (c): a NULL room wrote a record"
        for p in a.ps[1:]:
            assert await queue_of(env, p) is not None, "Q1 (c): another seat's row went"
    lf_case(monkeypatch, body, "lfq1c")


# == Q1 (b): the record's key =====================================================

def test_q1_b1_room_over_64_characters(monkeypatch):
    """A stored room of 64 characters (a continuation stores the name it
    admits, `_c_room = (req.room_id or "")[:64]`): the room-exit writes the
    record under that key, a continuation naming it meets the record's
    refusal, and one naming the full id (over 64) is refused by the admission
    (H1)."""
    async def body(env):
        long_room = "team_" + uuid.uuid4().hex * 3          # 101 characters
        assert len(long_room) > 64
        g = await team_series(env, room=long_room[:64])
        me = g.ps[1]
        await lease(env, me, "team", g.sid)
        ans = await env.call(room_exit(me, g.sid))
        assert ans.status == 200 and ans.body == {"status": "left", "released": 1,
                                                  "recorded": True}, ans
        assert await records(env, pid=me.id) == [(long_room[:64], me.id, "team", g.sid)]
        for named, detail in ((long_room, FORM_DETAIL), (long_room[:64], main.LF_LEFT_ROOM_DETAIL)):
            ans = await env.call(continuation("team", [p.sid for p in g.ps], named))
            assert (ans.status, ans.body) == (409, detail), \
                ("Q1 (b1): the continuation's refusal", len(named), ans)
    lf_case(monkeypatch, body, "lfq1b1")


def test_q1_b2_outer_blanks(monkeypatch):
    """A stored room with outer blanks: the room-exit releases the lease and
    writes the stripped key; a continuation naming the stripped room meets
    the record's refusal, and one naming it with the blanks is refused by
    the admission (H1)."""
    async def body(env):
        core = new_room()
        g = await team_series(env, room=" %s " % core)
        me = g.ps[2]
        await lease(env, me, "team", g.sid)
        ans = await env.call(room_exit(me, g.sid))
        assert ans.status == 200 and ans.body == {"status": "left", "released": 1,
                                                  "recorded": True}, ans
        assert await lease_of(env, me) is None
        assert await records(env, pid=me.id) == [(core, me.id, "team", g.sid)], \
            "Q1 (b2): the record's key is not the stripped room"
        for named, detail in ((" %s " % core, FORM_DETAIL), (core, main.LF_LEFT_ROOM_DETAIL)):
            ans = await env.call(continuation("team", [p.sid for p in g.ps], named))
            assert (ans.status, ans.body) == (409, detail), (named, ans)
    lf_case(monkeypatch, body, "lfq1b2")


# == H1: the continuation's room name, admitted in normal form ====================

H1_REFUSED = "H1: the continuation was not refused by the admission"
H1_ADMISSION = "if not _lf_room_admitted(req.room_id): raise HTTPException(409, LF_ROOM_FORM_DETAIL)"
H1_ROUTES = {"team": "team_series_continuation", "ovt": "ovt_series_continuation"}
NBSP, US, IDSP, TAB = chr(0xA0), chr(0x1F), chr(0x3000), chr(9)
# (i): an outer blank that str.strip() removes and LF_ROOM_BLANKS does not;
# (ii): a name of 65 characters, and a name of blanks alone.
H1_FORMS = {
    "u00a0": lambda r: NBSP + r + NBSP,
    "x1f": lambda r: US + r + US,
    "len65": lambda r: (r + "0" * 65)[:65],
    "blanks": lambda r: " " + NBSP + TAB + IDSP + " ",
}


async def sc_h1_admission(env, mode, form):
    """H1 (i) to (iii): a completed series in room R and a leave recorded
    there for seat 1. The continuation naming R in `form` is refused by the
    admission's own detail and writes no series, lease or record row. THE
    CONTROL, in the same cell: the plain name R meets the record's refusal,
    and with no record it continues as before ("created")."""
    if mode == "team":
        g = await team_series(env, status="completed", queue=False)
    else:
        g = await ovt_series(env, status="completed", queue=False)
    await record(env, g.room, g.ps[1].id, mode, g.sid)
    named = H1_FORMS[form](g.room)
    assert len(named) > 64 or named.strip() != named, ("H1: the form is in normal form", form)
    steams = [p.sid for p in g.ps]
    before = await state(env)
    ans = await env.call(continuation(mode, steams, named))
    assert (ans.status, ans.body) == (409, FORM_DETAIL), (H1_REFUSED, mode, form, ans)
    assert await state(env) == before, ("H1: a refused continuation wrote a row", mode, form)
    ans = await env.call(continuation(mode, steams, g.room))
    assert (ans.status, ans.body) == (409, main.LF_LEFT_ROOM_DETAIL), (
        "H1 CONTROL: the plain name with a record", mode, ans)
    assert await state(env) == before, ("H1 CONTROL: the record's refusal wrote a row", mode)
    await env.conn.execute("DELETE FROM room_exit_leaves WHERE room_name = $1", g.room)
    ans = await env.call(continuation(mode, steams, g.room))
    assert ans.status == 200 and ans["status"] == "created", (
        "H1 CONTROL: the plain name with no record", mode, ans)


H1_I = [("team", "u00a0"), ("team", "x1f"), ("ovt", "u00a0"), ("ovt", "x1f")]


@pytest.mark.parametrize("mode, form", H1_I, ids=["%s-%s" % mf for mf in H1_I])
def test_h1_admission_refuses_an_outer_blank(monkeypatch, mode, form):
    """(i) and (iii). With LF_H1_RED_FIRST=1 the node runs the cell under
    red_at and is green only when the cell is red at H1_REFUSED: the red
    first at 3aec7d76's main.py, where the name misses the record, passes the
    continuity check and is stored as a second name of the room."""
    async def body(env):
        if H1_RED_FIRST:
            assert await red_at(H1_REFUSED, sc_h1_admission, env, mode, form), (
                "H1 (i): not red first", mode, form)
        else:
            await sc_h1_admission(env, mode, form)
    lf_case(monkeypatch, body, "lfh1%s%s" % (mode[0], form[0]))


@pytest.mark.parametrize("mode", ["team", "ovt"])
def test_h1_admission_refuses_a_long_or_blank_name(monkeypatch, mode):
    """(ii) and (iii): a name of 65 characters and a name of blanks alone,
    each refused by the admission's own detail. At 3aec7d76 the continuity
    check refuses each, so neither is a red first."""
    async def body(env):
        for form in ("len65", "blanks"):
            await sc_h1_admission(env, mode, form)
    lf_case(monkeypatch, body, "lfh1%sb" % mode[0])


@pytest.mark.parametrize("mode", ["team", "ovt"])
def test_h1_mutant_admission_removed_red_with_control_green(monkeypatch, mode):
    """(iv), one mutant per route: the route without its admission line is
    red at H1_REFUSED on both (i) forms; the control is green."""
    route = H1_ROUTES[mode]

    async def body(env):
        mutant = _mutant_route(main, route, H1_ADMISSION, "pass")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, route, mutant)
            for form in ("u00a0", "x1f"):
                assert await red_at(H1_REFUSED, sc_h1_admission, env, mode, form), (
                    "H1 mutant not red", mode, form)
        for form in ("u00a0", "x1f"):
            await sc_h1_admission(env, mode, form)                      # control
    lf_case(monkeypatch, body, "lfh1m%s" % mode[0])


@pytest.mark.parametrize("mode", ["team", "ovt"])
def test_h1_admission_place_and_rule_static(mode):
    """The admission is the statement right after the route's signature check
    and before its first await (every lock and read), once, with the pinned
    detail; the rule admits a name of at most 64 characters that str.strip()
    leaves unchanged, the empty and the absent name included."""
    admitted = getattr(main, "_lf_room_admitted", None)
    assert admitted is not None and getattr(main, "LF_ROOM_FORM_DETAIL", None) == FORM_DETAIL, (
        "H1: no admission in main")
    fn = ast.parse(textwrap.dedent(inspect.getsource(getattr(main, H1_ROUTES[mode])))).body[0]
    body = [st for st in fn.body
            if not (isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant))]
    texts = [ast.unparse(st) for st in body]
    want = ast.unparse(ast.parse(H1_ADMISSION).body[0])
    sig = [i for i, t in enumerate(texts) if t.startswith("if not _verify_action_sig(")]
    assert len(sig) == 1 and [i for i, t in enumerate(texts) if t == want] == [sig[0] + 1], (
        "H1: the admission's place", mode, texts[:6])
    first_await = min(i for i, st in enumerate(body)
                      if any(isinstance(n, ast.Await) for n in ast.walk(st)))
    assert sig[0] + 1 < first_await, ("H1: an await before the admission", mode, first_await)
    for name, ok in (("", True), (None, True), ("team_0123456789ab", True), ("x" * 64, True),
                     ("x" * 65, False), (" team_a", False), ("team_a" + NBSP, False),
                     (US + "team_a", False), (IDSP, False), (chr(0x200B) + "team_a", True)):
        assert admitted(name) is ok, ("H1: the rule", repr(name), ok)


# == 4. settle_releases ===========================================================

async def settle_world(env, *, t2_wins=0):
    """A series whose seats 0-2 hold its team lease, seat 3 a lease it took
    elsewhere, and an outsider a team lease of another group."""
    g = await team_series(env, t2_wins=t2_wins)
    for p in g.ps[:3]:
        await lease(env, p, "team", g.sid)
    await lease(env, g.ps[3], "team", uuid.uuid4())
    out = await env.player()
    await lease(env, out, "team", uuid.uuid4())
    return g, out


async def _kept(env, ps):
    return [await lease_of(env, p) for p in ps]


async def sc_settle_dc_incomplete(env):
    g, out = await settle_world(env)
    kept = await _kept(env, (g.ps[3], out))
    ans = await env.call(report_dc(g, g.ps[0], g.ps[2]))
    assert ans.status == 200 and ans["status"] == "dc_incomplete", ans
    assert await _kept(env, g.ps[:3]) == [None] * 3, "B2: a seat of the settled series kept its lease"
    assert await _kept(env, (g.ps[3], out)) == kept, "B2 fence: a lease of another group went"
    assert await series_status(env, g.sid) == "dc_incomplete"


async def _crossed_two(*_a, **_k):
    """Stand-in for the per-game record's verdict: the abandoned game reached
    two points (no live client posts the per-game record in this harness)."""
    return True


async def _no_release(db, series_id):
    return None


def _pick(ans):
    return tuple(ans.get(k) for k in ("status", "winner_team", "reason", "deferred"))


def test_settle_releases_at_the_report_dc_writes(monkeypatch):
    async def body(env):
        # dc_incomplete.
        await sc_settle_dc_incomplete(env)

        # The release rides the report's own transaction: a failing release
        # statement rolls the settle back with it.
        g, _ = await settle_world(env)
        before = await state(env)
        with env.rewriting("DELETE FROM queue_leases WHERE mode = 'team' AND group_id",
                           "DELETE FROM queue_leases WHERE lf_absent_column = 'team' AND group_id"
                           ) as hits:
            with pytest.raises(DBAPIError):
                await env.call(report_dc(g, g.ps[0], g.ps[2]))
        assert hits, "the settle's release statement was never sent"
        assert await series_status(env, g.sid) == "active", "the settle committed without its release"
        assert await state(env) == before

        # Lead-forfeit: released, and the answer and series as without the release.
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_team_game_crossed_two", _crossed_two)
            g, out = await settle_world(env, t2_wins=1)
            kept = await _kept(env, (g.ps[3], out))
            ans = await env.call(report_dc(g, g.ps[0], g.ps[2]))
            assert ans.status == 200 and _pick(ans) == ("completed", 2, "dc_leadforfeit", False), ans
            assert await _kept(env, g.ps[:3]) == [None] * 3, "B2: lead-forfeit kept a seat's lease"
            assert await _kept(env, (g.ps[3], out)) == kept, "B2 fence at the lead-forfeit"
            assert await series_status(env, g.sid) == "completed"
            # The twin without the release: the same outcome; the leases stay.
            u, _ = await settle_world(env, t2_wins=1)
            m.setattr(main, "_lf_settle_release", _no_release)
            twin = await env.call(report_dc(u, u.ps[0], u.ps[2]))
            assert _pick(twin) == _pick(ans), ("the release changed the outcome", twin, ans)
            assert await series_status(env, u.sid) == "completed"
            assert None not in await _kept(env, u.ps[:3])

        # report_dc_fallback_releases_nothing.
        g, _ = await settle_world(env)
        before = await env.conn.fetch("SELECT CAST(l AS text) FROM queue_leases l ORDER BY 1")
        ans = await env.call(report_dc(g, g.ps[0], g.ps[2], fallback=True))
        assert ans.status == 200 and ans["status"] == "deferred", ans
        assert await env.conn.fetch("SELECT CAST(l AS text) FROM queue_leases l ORDER BY 1") == before, \
            "a deferred report released a lease"
    lf_case(monkeypatch, body, "lf4")


SWEEP_WAITED = "B2 sweep: the sweep waited on a held lease"
SWEEP_S2_WAIT = 3.0   # S2's bound on the one sweep step, in seconds
# The sweep release's inner read, as its compiled statement carries it: the
# `where` of S1 and S2 (asserted to stand once in the statement).
SWEEP_WHERE = "SELECT player_id FROM queue_leases   WHERE mode = 'team' AND group_id"


async def sc_sweep_skips_locked(env, wait=20.0, made=None):
    """B2 at the fallback sweep: a seat whose lease row another transaction
    holds is skipped, the sweep waits on no lock, and no other group's lease
    goes. `wait` bounds the one sweep step; a sweep still waiting at the bound
    is red at SWEEP_WAITED. `made`, when given, collects the series id."""
    bound = float(main._DC_FALLBACK_DEFER_SECONDS + 60)
    g, out = await settle_world(env)
    if made is not None:
        made.append(g.sid)
    await env.conn.execute(
        "UPDATE team_series SET dc_fallback_at = clock_timestamp() - make_interval(secs => $2),"
        "       dc_fallback_player_id = $3 WHERE id = $1", g.sid, bound, g.ps[0].id)
    held = g.ps[1]
    kept = await _kept(env, (held, g.ps[3], out))
    side = await env.side()
    tr = side.transaction()
    await tr.start()
    try:
        assert await side.fetchval(
            "SELECT 1 FROM queue_leases WHERE player_id = $1 FOR UPDATE", held.id) == 1
        try:
            n = await asyncio.wait_for(sweep(env), timeout=wait)   # waits on no lock
        except asyncio.TimeoutError:
            raise AssertionError("%s (bound %.1f s)" % (SWEEP_WAITED, wait)) from None
        assert n == 1, n
        assert await series_status(env, g.sid) == "dc_incomplete"
        assert await _kept(env, (held, g.ps[3], out)) == kept, \
            "B2 sweep: the locked row or another group's lease went"
        assert await _kept(env, (g.ps[0], g.ps[2])) == [None, None], \
            "B2 sweep: an unlocked seat kept its lease"
    finally:
        await tr.rollback()


def _sweep_sql():
    """The sweep release's statement as main.py writes it (one literal)."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(main._lf_sweep_release)))
    found = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
             and isinstance(n.value, str) and n.value.startswith("DELETE FROM queue_leases")]
    assert len(found) == 1, found
    return found[0]


def _only_the_sweep(hits):
    """Every statement a mutant changed is the sweep release's statement."""
    stmt = _sweep_sql()
    rx = inv_pg.placeholder_rx("group_id")
    return bool(hits) and all(rx.sub("group_id = :sid", h) == stmt for h in hits)


def test_settle_release_at_the_sweep_skips_a_locked_lease(monkeypatch):
    async def body(env):
        bound = float(main._DC_FALLBACK_DEFER_SECONDS + 60)
        await sc_sweep_skips_locked(env)
        # CONTROL: nothing held, every seat of the series is released.
        c, _ = await settle_world(env)
        await env.conn.execute(
            "UPDATE team_series SET dc_fallback_at = clock_timestamp() - make_interval(secs => $2),"
            "       dc_fallback_player_id = $3 WHERE id = $1", c.sid, bound, c.ps[0].id)
        assert await sweep(env) == 1
        assert await _kept(env, c.ps[:3]) == [None] * 3
    lf_case(monkeypatch, body, "lf4s")


# == 5. continuation_after_leave_refused ==========================================

async def sc_continuation(env, mode, path, left):
    """`path` create: a completed prior in the room; existing: a live series
    in the room. With `left`, seat 1 has a record for the room."""
    status = "completed" if path == "create" else "active"
    if mode == "team":
        g = await team_series(env, status=status, queue=False)
        table, col = "team_series", "t1a_id"
    else:
        g = await ovt_series(env, status=status, queue=False)
        table, col = "ovt_series", "solo_id"
    if left:
        await record(env, g.room, g.ps[1].id, mode, g.sid)
    count = "SELECT count(*) FROM %s WHERE %s = $1" % (table, col)
    n0 = await env.conn.fetchval(count, g.ps[0].id)
    ans = await env.call(continuation(mode, [p.sid for p in g.ps], g.room))
    if left:
        assert (ans.status, ans.body) == (409, main.LF_LEFT_ROOM_DETAIL), \
            ("B4: continuation after a leave", mode, path, ans)
        assert await env.conn.fetchval(count, g.ps[0].id) == n0, "B4: a refused continuation minted"
    else:
        want = "created" if path == "create" else "existing"
        assert ans.status == 200 and ans["status"] == want, ("CONTROL", mode, path, ans)


def test_continuation_after_leave_refused(monkeypatch):
    async def body(env):
        for mode in ("team", "ovt"):
            for path in ("create", "existing"):
                await sc_continuation(env, mode, path, True)
                await sc_continuation(env, mode, path, False)          # CONTROL
    lf_case(monkeypatch, body, "lf5")


# == 6. the hold-open (match_hold harness) ========================================

async def hcall(env, fn):
    async with env.sm() as db:
        try:
            out = await fn(db)
        except HTTPException as exc:
            return inv_pg.Answer(exc.status_code, exc.detail)
    return inv_pg.Answer(200, out)


def hreq(steam):
    """A request carrying the hold harness's session token for `steam`."""
    r = Req(steam)
    r.headers = {"X-Session-Token": "tok:" + steam}
    return r


def h_room_exit(s, i):
    steam = s.steam(i)
    return lambda db: main.team_queue_room_exit(
        request=hreq(steam), steam_id=steam, expected_series_id=str(s.sid), db=db)


async def holds_in(env, room):
    return await env.conn.fetchval("SELECT count(*) FROM match_seat_holds WHERE room_name = $1", room)


async def sc_hold_open_refused_left(env):
    s, g, _ = await hold_test.opened_series(env)
    await env.conn.execute(RECORD_SQL, s.room, s.pid(1), "team", s.sid)
    out = (await hold_test.open_hold(env, s, 1, 0, g)).json()
    assert (out.get("status"), out.get("reason")) == ("refused", "left"), ("B5: held a leaver", out)
    assert await holds_in(env, s.room) == 0, "B5: a hold row was written for a leaver"


async def sc_drop_still_held(env):
    s, g, _ = await hold_test.opened_series(env)
    out = (await hold_test.open_hold(env, s, 1, 0, g)).json()
    assert out.get("status") == "opened", ("CONTROL: a drop is held as today", out)
    return s, g, out


def test_hold_open_refused_left_and_drop_still_held(monkeypatch):
    async def body(env):
        await sc_hold_open_refused_left(env)
        await sc_drop_still_held(env)                 # CONTROL
    hold_test.run_env(monkeypatch, body, prefix="lf6")


def test_room_exit_closes_hold(monkeypatch):
    async def body(env):
        s, _g, out = await sc_drop_still_held(env)
        hid = out["hold_id"]
        # Every write rides the route's one transaction: its commit turned
        # into a rollback leaves the hold open and no record.
        async with env.sm() as db:
            async def _rollback_instead():
                await db.rollback()
            db.commit = _rollback_instead
            got = await h_room_exit(s, 1)(db)
        assert got["recorded"] is True, got
        assert (await hold_test.hold_db(env, hid))["closed_at"] is None
        assert await env.conn.fetchval("SELECT count(*) FROM room_exit_leaves WHERE room_name = $1",
                                       s.room) == 0
        ans = await hcall(env, h_room_exit(s, 1))
        assert ans.status == 200 and ans["recorded"] is True, ans
        h = await hold_test.hold_db(env, hid)
        assert (h["closed_reason"], h["closed_at"] is not None) == ("left", True), dict(h)
        rows = await env.conn.fetch(
            "SELECT room_name, player_id, mode, series_id FROM room_exit_leaves WHERE room_name = $1",
            s.room)
        assert [tuple(r) for r in rows] == [(s.room, s.pid(1), "team", s.sid)]
    hold_test.run_env(monkeypatch, body, prefix="lf6c")


async def sc_q1_b2_hold(env):
    """A room stored with outer blanks: the room-exit writes the stripped key,
    and the hold-open check for that room refuses with "left"; a
    continuation naming the stripped room meets the record's refusal, and one
    naming it with the blanks is refused by the admission (H1)."""
    core = new_room()
    sent = " %s " % core
    # ASK G: the request's room keeps its outer blanks; only the seeded
    # hold_room is stored stripped, as the real latch stores it (match_hold's
    # latch: `room = (room or "").strip()`). photon_room_id keeps the blanks.
    assert sent != sent.strip(), "ASK G: the sent room lost its outer blanks"
    s = await hold_test.seed_series(env.conn, "team", room=sent)
    await env.conn.execute(
        "UPDATE team_series SET hold_room = $2 WHERE id = $1", s.sid, sent.strip())
    g = (await hold_test.game_start(env, s, 0))["game_id"]
    for i in range(len(s.seats)):
        await hold_test.beat(env, s, i)
    await hold_test.backdate_presence(env, s, 1, 30)
    ans = await hcall(env, h_room_exit(s, 1))
    assert ans.status == 200 and ans["recorded"] is True, ans
    assert await env.conn.fetchval(
        "SELECT room_name FROM room_exit_leaves WHERE player_id = $1", s.pid(1)) == core, \
        "Q1 (b2): the record's key is not the stripped room"
    out = (await hold_test.open_hold(env, s, 1, 0, g)).json()
    assert (out.get("status"), out.get("reason")) == ("refused", "left"), \
        ("Q1 (b2): the hold-open did not refuse the leaver", out)
    steams = [s.steam(i) for i in range(4)]
    for named, detail in ((sent, FORM_DETAIL), (core, main.LF_LEFT_ROOM_DETAIL)):
        ans = await hcall(env, continuation("team", steams, named, secret=hold_test.SECRET))
        assert (ans.status, ans.body) == (409, detail), (named, ans)


def test_q1_b2_outer_blanks_hold_open_left(monkeypatch):
    hold_test.run_env(monkeypatch, sc_q1_b2_hold, prefix="lfq1b2h")


# == 7. the 1v2 leave with cause in_room_exit =====================================

def test_ovt_in_room_exit_records_and_timeout_does_not(monkeypatch):
    async def body(env):
        g = await ovt_series(env)
        me = g.ps[1]
        ans = await env.call(ovt_leave(me, "in_room_exit"))
        assert ans.status == 200, ans
        assert await records(env, g.room) == [(g.room, me.id, "ovt", g.sid)], \
            "B1 (1v2): in_room_exit wrote no record"
        assert await queue_of(env, me, "ovt_queue") is None
        h = await ovt_series(env)
        ans = await env.call(ovt_leave(h.ps[1], "in_room_timeout"))
        assert ans.status == 200, ans
        assert await records(env, h.room) == [], "B1 (1v2): in_room_timeout wrote a record"
    lf_case(monkeypatch, body, "lf7")


# == 8. the casual gate ===========================================================

def test_casual_gate_table():
    """B7's gate as a pure function (no database)."""
    gate = main._lf_casual_gate
    assert gate("1", "0") == "below_two_points"
    assert gate("0", "0") == "below_two_points"
    assert gate("2", "0") is None and gate("0", "1") is None and gate("4", "1") is None
    for pts, rounds in ((None, None), ("2", None), (None, "1"), ("x", "0"), ("-1", "0"), ("1", "-2")):
        assert gate(pts, rounds) == "unscored", (pts, rounds)


async def _events(env, room):
    return await env.conn.fetchval("SELECT count(*) FROM casual_dc_events WHERE room_id = $1", room)


async def _dc_count(env, p):
    return await env.conn.fetchval(
        "SELECT COALESCE(casual_dc_count, 0) FROM players WHERE id = $1", p.id)


async def sc_casual_below_bar(env):
    rep, lv = await env.player(), await env.player()
    fresh = str(NEW_LEAVER_BASE + env.serial)           # an account no row names
    room = new_room("casual")
    ans = await env.ok(casual(rep, fresh, room, "1", "0"))
    assert ans.body == {"status": "below_two_points"}, ("B7 below the bar", ans)
    assert await _events(env, room) == 0, "B7: an event below the bar"
    assert await env.conn.fetchval("SELECT count(*) FROM players WHERE steam_id = $1", fresh) == 0, \
        "B7: a players row created below the bar"
    room = new_room("casual")
    ans = await env.ok(casual(rep, lv.sid, room, "1", "0"))
    assert ans.body == {"status": "below_two_points"}, ans
    assert (await _events(env, room), await _dc_count(env, lv)) == (0, 0), "B7: the count moved"


def test_casual_both_ways(monkeypatch):
    async def body(env):
        await sc_casual_below_bar(env)
        rep, lv = await env.player(), await env.player()
        for pts, rounds, want in (("2", "0", 1), ("4", "1", 2)):          # 1-1; a 4-0 game
            room = new_room("casual")
            ans = await env.ok(casual(rep, lv.sid, room, pts, rounds))
            assert ans.body == {"status": "recorded"}, (pts, rounds, ans)
            assert (await _events(env, room), await _dc_count(env, lv)) == (1, want)
        room = new_room("casual")
        ans = await env.ok(casual(rep, lv.sid, room, None, None))
        assert ans.body == {"status": "unscored"}, ans
        assert (await _events(env, room), await _dc_count(env, lv)) == (0, 2), "B7: no score moved"
    lf_case(monkeypatch, body, "lf8")


# == 9 and 10. the ping rule ======================================================

async def _team_queue_rows(env, sid):
    rows = await env.conn.fetch(
        "SELECT CAST(q AS text) AS r FROM team_queue q WHERE series_id = $1", sid)
    return sorted(r["r"] for r in rows)


async def sc_ping_rule(env):
    g = await team_series(env)
    for p in g.ps:
        await lease(env, p, "team", g.sid)
    me, others = g.ps[0], g.ps[1:]
    other_before = await _kept(env, others)
    queue_before = await _team_queue_rows(env, g.sid)
    series_before = await series_text(env, g.sid)
    for n in range(1, 5):
        await env.ok(ping(me))
        got = await lease_of(env, me)
        assert got is not None and got["away_pings"] == n, ("B3: ping %d" % n, got)
    await env.ok(ping(me, in_match=g.sid))
    got = await lease_of(env, me)
    assert got is not None and got["away_pings"] == 0, ("B3: the in_match ping's reset", got)
    for _ in range(4):
        await env.ok(ping(me))
    got = await lease_of(env, me)
    assert got is not None and got["away_pings"] == 4, ("B3: four pings keep the lease", got)
    await env.ok(ping(me))
    assert await lease_of(env, me) is None, "B3: the fifth ping kept the lease"
    assert await _kept(env, others) == other_before, "B3: another seat's lease moved"
    assert await _team_queue_rows(env, g.sid) == queue_before, "B3: a team_queue row moved"
    assert await series_text(env, g.sid) == series_before, "B3: the series row moved"
    assert await records(env, g.room) == [], "B3: the ping rule wrote a leave record"


def test_ping_rule(monkeypatch):
    async def body(env):
        await sc_ping_rule(env)
        # A ping whose session names another seat changes nothing.
        u = await team_series(env)
        for p in u.ps:
            await lease(env, p, "team", u.sid)
        snap = await env.conn.fetch("SELECT CAST(l AS text) FROM queue_leases l ORDER BY 1")
        for _ in range(5):
            await env.ok(ping(u.ps[0], seat=u.ps[1]))
        assert await env.conn.fetch("SELECT CAST(l AS text) FROM queue_leases l ORDER BY 1") == snap, \
            "B3: a ping under another seat's session moved a lease"
        # A ranked lease is never counted.
        a, b = await env.players(2)
        rsid = await env.conn.fetchval(RANKED_SQL, a.id, b.id, 0, 0)
        await lease(env, a, "ranked", rsid)
        before = await lease_of(env, a)
        for _ in range(5):
            await env.ok(ping(a))
        assert await lease_of(env, a) == before, "B3: a ranked lease was counted"
    lf_case(monkeypatch, body, "lf9")


def test_ping_rule_failure_direction(monkeypatch):
    """The count's UPDATE fails: five pings keep the lease and its expiry."""
    async def body(env):
        g = await team_series(env)
        me = g.ps[0]
        await lease(env, me, "team", g.sid)
        before = await lease_of(env, me)
        with env.rewriting("SET away_pings = away_pings + 1",
                           "SET away_pings_lf_absent = away_pings + 1") as hits:
            for _ in range(5):
                await env.ok(ping(me))
        assert len(hits) == 5, ("the count's UPDATE was not reached five times", len(hits))
        assert await lease_of(env, me) == before, "B3: a failed count released or moved the lease"
    lf_case(monkeypatch, body, "lf9f")


# -- the beat keeps the seat: a player whose client goes on beating from the
# series' room is in it, whatever his pings say (their in_match claim is
# missing or is dropped by the server). The beat only ever keeps.

KEEP_S = 60         # main._lf_away_ping's bound on the age of the beat


async def beat_row(env, g, p, secs, room=None):
    """`p`'s beat from the room of `g` (or from `room`), `secs` seconds old, as
    the beat route stores one that names no actor of his: beat_at alone."""
    await env.conn.execute(
        "INSERT INTO match_seat_presence (room_name, player_id, mode, series_id, beat_at)"
        " VALUES ($1, $2, $3, $4, clock_timestamp() - make_interval(secs => $5))"
        " ON CONFLICT (room_name, player_id) DO UPDATE SET beat_at = EXCLUDED.beat_at",
        room or g.room, p.id, g.mode, g.sid, float(secs))


async def _beat_world(env, mode):
    g = await (team_series(env) if mode == "team" else ovt_series(env))
    for p in g.ps:
        await lease(env, p, mode, g.sid)
    return g, g.ps[0]


async def _away(env, p, n):
    for _ in range(n):
        await env.ok(ping(p))
    return await lease_of(env, p)


async def sc_beat_keeps(env, mode):
    """Three pings away; then his client beats: the count is 0 and stays 0 over
    five more pings. It stops beating: five pings later the seat is free."""
    tag = "K %s: " % mode
    g, me = await _beat_world(env, mode)
    got = await _away(env, me, 3)
    assert got is not None and got["away_pings"] == 3, (tag + "the case", got)
    before = got
    await beat_row(env, g, me, 20)
    for n in range(1, 6):
        got = await _away(env, me, 1)
        assert got is not None and got["away_pings"] == 0, (tag + "a fresh beat did not keep the seat", n, got)
    assert dict(got, away_pings=3) == before, (tag + "the lease's window moved", before, got)
    await beat_row(env, g, me, KEEP_S + 5)
    got = await _away(env, me, 4)
    assert got is not None and got["away_pings"] == 4, (tag + "four pings after the last beat", got)
    assert await _away(env, me, 1) is None, tag + "five pings after the last beat kept the seat"


async def sc_beat_keeps_nothing(env, mode, what):
    """Five pings and no fresh beat of his own from that room: free, as today."""
    g, me = await _beat_world(env, mode)
    if what == "an old beat":
        await beat_row(env, g, me, KEEP_S + 5)
    elif what == "another seat's beat":
        for p in g.ps[1:]:
            await beat_row(env, g, p, 5)
    elif what == "a beat from another room":
        await beat_row(env, g, me, 5, room=new_room(mode))
    else:
        assert what == "no beat", what
    assert await _away(env, me, 5) is None, "K %s: %s kept the seat" % (mode, what)


BEAT_KEEPS_NOTHING = ("no beat", "an old beat", "another seat's beat", "a beat from another room")


@pytest.mark.parametrize("mode", ["team", "ovt"])
def test_ping_rule_a_fresh_beat_keeps_the_seat(monkeypatch, mode):
    async def body(env):
        await sc_beat_keeps(env, mode)
        for what in BEAT_KEEPS_NOTHING:
            await sc_beat_keeps_nothing(env, mode, what)
    lf_case(monkeypatch, body, "lf9k%s" % mode[0])


BEAT_MUTANTS = (
    # (rule taken out, old, new, marker, scenario, its arguments)
    ("the beat is asked", 'row["here"] or ', "", "a fresh beat did not keep the seat", sc_beat_keeps, ()),
    ("a beat under 60 s", "secs => 60)", "secs => 15)", "a fresh beat did not keep the seat", sc_beat_keeps, ()),
    ("no older beat", "secs => 60)", "secs => 600)", "an old beat kept the seat",
     sc_beat_keeps_nothing, ("an old beat",)),
    ("his own beat", "WHERE b.player_id = l.player_id", "WHERE b.player_id IS NOT NULL",
     "another seat's beat kept the seat", sc_beat_keeps_nothing, ("another seat's beat",)),
    ("a beat from the series' room", "b.room_name = COALESCE(ts.photon_room_id, os.photon_room_id)",
     "b.room_name IS NOT NULL", "a beat from another room kept the seat",
     sc_beat_keeps_nothing, ("a beat from another room",)),
)


@pytest.mark.parametrize("mode", ["team", "ovt"])
def test_ping_rule_beat_mutants_each_red_with_control_green(monkeypatch, mode):
    async def body(env):
        for rule, old, new, marker, sc, args in BEAT_MUTANTS:
            mutant = _mutant_fn(main, "_lf_away_ping", old, new)
            with pytest.MonkeyPatch.context() as m:
                m.setattr(main, "_lf_away_ping", mutant)
                assert await red_at(marker, sc, env, mode, *args), ("not red", rule)
            await sc(env, mode, *args)                                  # control
    lf_case(monkeypatch, body, "lf9m%s" % mode[0])


SEAT_SQL = ("SELECT total_xp, team_xp_earned, gold_earned, team_gold_earned"
            " FROM players WHERE id = $1")
RATING_SQL = ("SELECT rating, rating_deviation, volatility, peak_rating, completed_series"
              " FROM glicko_ratings_2v2 WHERE player_id = $1")
RESULT_SQL = ("SELECT status, t1_series_wins, t2_series_wins, winner_team,"
              " t1a_rating_change, t1b_rating_change, t2a_rating_change, t2b_rating_change,"
              " t1a_xp_earned, t1b_xp_earned, t2a_xp_earned, t2b_xp_earned,"
              " t1a_gold_earned, t1b_gold_earned, t2a_gold_earned, t2b_gold_earned"
              " FROM team_series WHERE id = $1")


def next_game(g, rep, *, t1=1, t2=5, winner=2, token="123456"):
    """The signed report of the series' next game, its seats in the stored
    order (t1a, t1b, t2a, t2b), sent by the seat `rep`."""
    room = "%s_%s_r4" % (g.room, token)
    s = [p.sid for p in g.ps]
    sig = _sig("%s:%s:%s:%s:%d:%d:true:%s:%s:%d:%s" % (
        s[0], s[1], s[2], s[3], t1, t2, rep.sid, room, winner, g.sid))
    seats = {slot: {"steam_id": s[i], "display_name": "seat%d" % i}
             for i, slot in enumerate(("t1a", "t1b", "t2a", "t2b"))}
    report = main.TeamMatchReport(
        series_id=str(g.sid), t1_rounds_won=t1, t2_rounds_won=t2, winner_team=winner,
        photon_room_id=room, is_ranked=True, reported_by_steam_id=rep.sid,
        hmac_signature=sig, **seats)
    return lambda db: main.submit_team_match(report, Req(rep.sid), db)


async def _settled(env, g, ans):
    """After the settlement: the series' result and games, each seat's counts,
    2v2 rating row and team_queue row (present or not), and the answer with
    its ids left out; then each seat's lease row as (mode, of this series,
    away pings)."""
    out = {"series": dict(await env.conn.fetchrow(RESULT_SQL, g.sid)),
           "games": [tuple(r) for r in await env.conn.fetch(
               "SELECT t1_rounds_won, t2_rounds_won, winner_team FROM team_matches"
               " WHERE series_id = $1", g.sid)],
           "answer": ans.body.model_dump(exclude={"match_id", "series_id"}),
           "seats": []}
    leases = []
    for p in g.ps:
        rating = await env.conn.fetchrow(RATING_SQL, p.id)
        out["seats"].append((dict(await env.conn.fetchrow(SEAT_SQL, p.id)),
                             None if rating is None else dict(rating),
                             await queue_of(env, p) is not None))
        got = await lease_of(env, p)
        leases.append(None if got is None
                      else (got["mode"], got["group_id"] == g.sid, got["away_pings"]))
    return out, leases


async def sc_next_battle(env, released):
    """ASK 8 (M-b): a series one game from its end (team 2 holds a game)
    whose four seats hold its lease; with `released`, the ping rule first
    frees seat 0. Then the next battle: every seat's in_match ping (its
    start), seat 0's signed report of team 2's win, the settlement."""
    g = await team_series(env, t2_wins=1)
    for p in g.ps:
        await lease(env, p, "team", g.sid)
    me = g.ps[0]
    if released:
        for _ in range(main.LF_AWAY_PINGS_RELEASE):
            await env.ok(ping(me))
        assert await lease_of(env, me) is None, "ASK 8: the ping rule kept the lease"
    assert str(g.sid) not in main._in_match_seen
    for p in g.ps:                                              # the next battle starts
        await env.ok(ping(p, in_match=g.sid))
    assert str(g.sid) in main._in_match_seen, "the in_match evidence was not published"
    if released:
        assert await lease_of(env, me) is None, "the in_match ping recreated a released lease"
    assert await series_status(env, g.sid) == "active"
    ans = await env.call(next_game(g, me))
    assert ans.status == 200 and ans.body.series_status == "completed", (
        "ASK 8: the next battle's report", released, ans)
    return await _settled(env, g, ans)


def test_ping_release_is_not_resurrected_by_the_next_battle(monkeypatch):
    """ASK 8's added row. The renewal that the group's in_match ping carries is
    main.py's `await _lease_renew(db, _im_pid, _im_mode, _gid, LEASE_TTL_INGAME,`
    in presence_ping (line 21638 when written); _lease_renew renews a live
    lease and never creates one. M-b (the integrator's ruling of 17:05:45Z,
    point 3): the next battle goes on through its start, a report and the
    settlement, and every seat's result, counts and lease row are compared
    with a control that had no release: all equal, but the released seat's
    lease, which stays gone."""
    async def body(env):
        got, leases = await sc_next_battle(env, True)
        want, want_leases = await sc_next_battle(env, False)            # CONTROL: no release
        assert got == want, ("ASK 8 (M-b): a result or count moved with the release", got, want)
        assert want_leases == [("team", True, 0)] * 4, ("ASK 8 (M-b): the control's leases",
                                                        want_leases)
        assert leases == [None] + want_leases[1:], (
            "ASK 8 (M-b): a lease row other than the released seat's moved", leases)
    lf_case(monkeypatch, body, "lf10")


def test_ping_rule_wiring_static():
    src = inspect.getsource(main.presence_ping)
    assert src.count("await _lf_away_ping(request, db, steam_id, in_match)") == 1
    assert src.count("await _lease_renew(db, _im_pid") == 1
    assert src.index("await _lease_renew(db, _im_pid") < src.index("await _lf_away_ping(")


# == 11. ranked room-exit =========================================================

async def sc_ranked_other_group(env):
    """Another group, and no lease: 200, released 0. Returns the series and
    its first seat."""
    a, b = await env.players(2)
    rsid = await env.conn.fetchval(RANKED_SQL, a.id, b.id, 0, 0)
    await lease(env, a, "ranked", uuid.uuid4())
    kept = await lease_of(env, a)
    ans = await env.call(ranked_exit(a, rsid))
    assert ans.status == 200 and ans.body == {"status": "ok", "released": 0}, \
        ("B6 fence: a ranked lease of another group was released", ans)
    assert await lease_of(env, a) == kept
    ans = await env.call(ranked_exit(b, rsid))
    assert ans.status == 200 and ans.body == {"status": "ok", "released": 0}, ans
    return rsid, a


def test_ranked_room_exit(monkeypatch):
    async def body(env):
        async def players_text(ps):
            rows = await env.conn.fetch(
                "SELECT CAST(p AS text) AS r FROM players p WHERE id = ANY($1::uuid[]) ORDER BY id",
                [p.id for p in ps])
            return [r["r"] for r in rows]

        for p1, p2 in ((0, 1), (2, 2)):                        # below the bar, at it
            a, b = await env.players(2)
            rsid = await env.conn.fetchval(RANKED_SQL, a.id, b.id, p1, p2)
            await lease(env, a, "ranked", rsid)
            await lease(env, b, "ranked", rsid)
            kept, rs, pl = await lease_of(env, b), await series_text(env, rsid, "ranked_series"), \
                await players_text((a, b))
            ans = await env.call(ranked_exit(a, rsid))
            assert ans.status == 200 and ans.body == {"status": "ok", "released": 1}, ans
            assert await lease_of(env, a) is None, "B6: the caller's ranked lease was kept"
            assert await lease_of(env, b) == kept, "B6: the other seat's lease moved"
            assert await series_text(env, rsid, "ranked_series") == rs, "B6: the series moved"
            assert await players_text((a, b)) == pl, "B6: a players row (rating) moved"
            assert await records(env, pid=a.id) == [], "B6: a ranked exit wrote a leave record"
        rsid, a = await sc_ranked_other_group(env)
        # A non-seat: 403. The session is required: 401. Nothing changes.
        stranger = await env.player()
        snap = await state(env)
        ans = await env.call(ranked_exit(stranger, rsid))
        assert (ans.status, ans.body) == (403, "Not a seat of that series"), ans
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_check_steam_session", _refuse_session)
            ans = await env.call(ranked_exit(a, rsid))
        assert ans.status == 401, ans
        assert await state(env) == snap
    lf_case(monkeypatch, body, "lf11")


# == 12 (Q1 e). account deletion ==================================================

# The marker of the count's assertion (MQ1E reads it).
Q1E_NAMED = "ASK 9: a leave record names the deleted id"
UUID_TEXT = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


async def q1e_seed_players(conn, n):
    """hold_test.seed_players with ids in the account deletion's domain
    (main._mod_target_ok: digits only). The shared seeder's ids ("s2" and
    hex) are outside it, and the deletion answers such an id not_found with
    no statement (test_match_hold_deletion_pg's _seed_players_in_id_domain
    seeds "22" and twelve digits for the same reason). Ascending by seat, so
    seat 0 is the lowest: the continuation's reporter rule."""
    assert n < 10, n
    head = "22" + "%011d" % (uuid.uuid4().int % 10 ** 11)
    out = []
    for i in range(n):
        steam = "%s%d" % (head, i)
        assert main._mod_target_ok(steam), steam
        pid = await conn.fetchval(
            "INSERT INTO players (steam_id, display_name) VALUES ($1, $2) RETURNING id",
            steam, "rjs2 " + steam[-4:])
        out.append((pid, steam))
    return out


async def sc_q1_e_delete(env, seen=None):
    """Cell 12 on the hold harness (the node below says what it proves); the
    caller mounts the routes (test_match_hold_reports_pg._mount). `seen` gets
    the leaver's room and id and the other seat's room before the count."""
    import cf_asm
    import test_match_hold_reports_pg as reports_test
    with pytest.MonkeyPatch.context() as m:
        m.setattr(hold_test, "seed_players", q1e_seed_players)
        s = await hold_test.seed_series(env.conn, "team")
    pid = str(s.pid(1))
    # The count's text clause stays: room_exit_leaves.player_id is UUID NOT
    # NULL (438_room_exit_leaves.sql), so the deleted id's text is a uuid's 36
    # characters, which no other row here holds (rooms are a tag and hex
    # characters, the series id is another uuid). This guard holds that form.
    assert UUID_TEXT.fullmatch(pid), ("Q1 (e): the text clause needs a uuid id", pid)
    await env.conn.execute(RECORD_SQL, s.room, s.pid(1), "team", s.sid)
    other_room = new_room()
    await env.conn.execute(RECORD_SQL, other_room, s.pid(2), "team", s.sid)
    if seen is not None:
        seen.update(room=s.room, pid=pid, other_room=other_room)
    steams = [s.steam(i) for i in range(4)]
    cont = continuation("team", steams, s.room, reporter=steams[0], secret=hold_test.SECRET)
    ans = await hcall(env, cont)
    assert (ans.status, ans.body) == (409, main.LF_LEFT_ROOM_DETAIL), (ans.status, ans.body)
    leaver = s.steam(1)
    # FIRST the deletion's answer and the committed players row: a refused or
    # uncommitted deletion makes the count below say nothing about ASK 9.
    done = await hcall(env, lambda db: main.delete_player_data(
        leaver, cf_asm.FakeRequest(), sig=reports_test._sig("delete:%s" % leaver),
        _slot=None, db=db))
    answer = done.body if isinstance(done.body, dict) else {}
    assert (done.status, answer.get("status"), answer.get("steam_id")) == \
        (200, "anonymized", leaver), ("ASK 9: the deletion's answer", done.status, done.body)
    row = await env.conn.fetchrow(
        "SELECT steam_id, deleted_at IS NOT NULL AS gone FROM players WHERE id = $1", s.pid(1))
    assert row is not None and row["gone"] and row["steam_id"] == answer.get("placeholder") \
        and row["steam_id"].startswith("deleted_"), \
        ("ASK 9: the leaver's players row after the deletion", row and dict(row), done.body)
    named = await env.conn.fetch(
        "SELECT room_name, player_id, mode FROM room_exit_leaves x WHERE x.player_id = $1"
        "    OR strpos(CAST(x AS text), $2) > 0 ORDER BY room_name", s.pid(1), pid)
    assert not named, "%s: %s" % (Q1E_NAMED, [(r["room_name"], str(r["player_id"]), r["mode"])
                                              for r in named])
    assert await env.conn.fetchval(
        "SELECT count(*) FROM room_exit_leaves WHERE room_name = $1 AND player_id = $2",
        other_room, s.pid(2)) == 1, "ASK 9: another seat's record went"
    ans = await hcall(env, cont)
    assert (ans.status, ans.body) == (404, "One or more players not registered"), \
        (ans.status, ans.body)


def test_q1_e_delete_then_continuation_answers_404(monkeypatch):
    """With the record present the stayers' continuation answers 409
    LF_LEFT_ROOM_DETAIL. delete_player_data of the leaver answers anonymized
    and its rewrite of the leaver's steam_id is committed (asserted first: a
    refused deletion makes the rest say nothing); then no room_exit_leaves
    row names the deleted id (a red lists the rows it counted: room, player,
    mode), another seat's record is kept, and the continuation answers 404
    "One or more players not registered" (main.py's 404 in
    team_series_continuation: `if len(id_by_steam) != 4`)."""
    import test_match_hold_reports_pg as reports_test

    async def body(env):
        reports_test._mount(env, monkeypatch)
        monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
        await sc_q1_e_delete(env)
    hold_test.run_env(monkeypatch, body, prefix="lfq1e")


# == 13. STATIC: 438's census row =================================================

NAMES_A_SERIES = frozenset({"series_id"})
FORGET_SQL = "DELETE FROM room_exit_leaves WHERE player_id = :pid"


def _create_table(statements):
    creates = [s for s in statements if re.match(r"\s*CREATE\s+TABLE\b", s, re.I)]
    assert len(creates) == 1, statements
    return creates[0]


def _columns(create_sql):
    """{column: type word} of a CREATE TABLE, constraints left out."""
    body = create_sql[create_sql.index("(") + 1:create_sql.rindex(")")]
    parts, depth, cur = [], 0, []
    for ch in body:
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    out = {}
    for part in parts:
        words = part.split()
        if not words or words[0].upper() in ("CONSTRAINT", "PRIMARY", "UNIQUE", "CHECK",
                                             "FOREIGN", "EXCLUDE"):
            continue
        out[words[0].lower()] = words[1].upper() if len(words) > 1 else ""
    return out


def census_438_problems(create_sql, forget_src):
    probs = []
    uuid_cols = {c for c, t in _columns(create_sql).items() if t.startswith("UUID")}
    if uuid_cols - NAMES_A_SERIES != {"player_id"}:
        probs.append("uuid columns naming a player: %s" % sorted(uuid_cols - NAMES_A_SERIES))
    if FORGET_SQL not in forget_src:
        probs.append("the forget step does not delete by player_id")
    return probs


def test_438_census_row_player_columns_and_forget_static():
    create = _create_table(migration_table_ddl.table_ddl("438_room_exit_leaves.sql",
                                                         "room_exit_leaves"))
    cols = _columns(create)
    assert {c for c, t in cols.items() if t.startswith("UUID")} == {"player_id", "series_id"}, cols
    forget = inspect.getsource(main._lf_forget)
    assert census_438_problems(create, forget) == []
    # Planted: a second id column, and a forget by another column, turn it red.
    planted = create.replace("player_id  UUID", "reporter_id UUID NOT NULL,\n    player_id  UUID", 1)
    assert planted != create
    assert census_438_problems(planted, forget), "a second id column was not seen"
    assert census_438_problems(create, forget.replace("WHERE player_id = :pid",
                                                      "WHERE series_id = :pid")), \
        "a forget by another column was not seen"


# == 14. STATIC: the readers census of queue_leases ===============================
#
# Every function of backend/api whose SQL text reads queue_leases (FROM or
# JOIN; a DELETE FROM alone is a writer, not a reader), from the string
# constants the function itself holds, by an ast walk (the form of
# test_held_seat_wait_text_pg.py's census helpers). A module-level constant
# is listed under "=" and its name. The admission-gate readers
# (_lease_admission_gate, _lease_live_claim_strict and the four candidate
# predicates) are FORM-FLAG2's ranges. What it does not see: SQL assembled
# from pieces at run time ("FROM " + name), and a reader that only uses a
# constant listed here by name.

LEASE_READ_RX = re.compile(r"\b(?:FROM|JOIN)\s+queue_leases\b", re.I)
LEASE_DELETE_RX = re.compile(r"\bDELETE\s+FROM\s+queue_leases\b", re.I)

LEASE_READERS = frozenset({
    "main.py:_lease_admission_gate",
    "main.py:_lease_live_mode",
    "main.py:_lease_live_claim_strict",
    "main.py:=_RANKED_CANDIDATE_SQL",
    "main.py:=_OVT_CANDIDATE_SQL",
    "main.py:=_TEAM_CANDIDATE_SQL_TMPL",
    "main.py:_lf_sweep_release",
    # inside its own DELETE: which leases of the pruned seats still belong to that lobby
    "main.py:_lease_release_pruned",
    "main.py:_lf_away_ping",
    "main.py:_rdm_claim",
    "main.py:=_HELD_SEAT_LEASE_SQL",
    # behind its committed DELETE, for one word of its log line; the answer does not use it
    "main.py:queues_escape",
    # the minute sweep: which holds of a finished series it may delete; no admission reads it
    "main.py:queue_cleanup_loop",
    # the deletion of an account: the two leases it takes away, locked in id order first; no admission reads it
    "main.py:_ffa_deletion_frees_last",
    # the locked 1v2 lobby's poll: is the caller's own seat still held; if not, the old room is not named to him. No admission reads it
    "main.py:_ovt_join_roster",
})


def api_sources():
    out = {}
    for root, dirs, files in os.walk(API_DIR):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for f in sorted(files):
            if f.endswith(".py"):
                path = os.path.join(root, f)
                with open(path, encoding="utf-8") as fh:
                    out[os.path.relpath(path, API_DIR).replace(os.sep, "/")] = fh.read()
    return out


def _owned_constants(tree):
    """(owner, string) for every string constant: the innermost function or
    class, or "=NAME" for a module-level assignment."""
    out = []

    def walk(node, owner):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                walk(ch, (owner + "." if owner and not owner.startswith("=") else "") + ch.name)
                continue
            own = owner
            if not owner and isinstance(ch, (ast.Assign, ast.AnnAssign)):
                tgts = ch.targets if isinstance(ch, ast.Assign) else [ch.target]
                names = [t.id for t in tgts if isinstance(t, ast.Name)]
                own = "=" + (names[0] if names else "?")
            if isinstance(ch, ast.Constant) and isinstance(ch.value, str):
                out.append((own or "<module>", ch.value))
            walk(ch, own)
    walk(tree, "")
    return out


def lease_readers(sources):
    out = set()
    for rel, src in sources.items():
        for owner, s in _owned_constants(ast.parse(src)):
            if LEASE_READ_RX.search(LEASE_DELETE_RX.sub(" ", s)):
                out.add("%s:%s" % (rel, owner))
    return out


def test_queue_leases_readers_census_static():
    got = lease_readers(api_sources())
    assert got == LEASE_READERS, ("added", sorted(got - LEASE_READERS),
                                  "gone", sorted(LEASE_READERS - got))


def test_queue_leases_readers_census_turns_red_static():
    src = api_sources()["main.py"]
    planted = src + (
        "\n\nasync def _lf_planted_reader(db):\n"
        "    return await db.execute(text(\"SELECT 1 FROM players p JOIN queue_leases l"
        " ON l.player_id = p.id\"))\n"
        "\n\nasync def _lf_planted_writer(db):\n"
        "    await db.execute(text(\"DELETE FROM queue_leases WHERE player_id = :p\"))\n"
        "\n\n_LF_PLANTED_SQL = \"SELECT mode FROM queue_leases\"\n")
    got = lease_readers({"main.py": planted})
    assert got - LEASE_READERS == {"main.py:_lf_planted_reader", "main.py:=_LF_PLANTED_SQL"}, got


# == MUTANTS ======================================================================

def test_mutants_each_red_with_control_green(monkeypatch):
    async def body(env):
        # M1 (cell 1): the room-exit DELETE without its caller fence frees all
        # four seats, so the answer counts 4 for 1: red at "B1 answer".
        with env.rewriting(inv_pg.placeholder_rx("player_id"), r"CAST(\1 AS uuid) IS NOT NULL",
                           where="AND group_id = ANY(") as hits:
            assert await red_at("B1 answer", sc_room_exit_frees, env), "M1 not red"
        assert hits, "M1 never reached the room-exit DELETE"
        await sc_room_exit_frees(env)                                   # control

        # M4 (cell 4): the settle release without its (team, series) fence
        # takes the other groups' leases: red at "B2 fence".
        with env.rewriting(inv_pg.placeholder_rx("group_id"), r"CAST(\1 AS uuid) IS NOT NULL",
                           where="DELETE FROM queue_leases WHERE mode = 'team' AND group_id") as hits:
            assert await red_at("B2 fence", sc_settle_dc_incomplete, env), "M4 not red"
        assert hits, "M4 never reached the settle release"
        await sc_settle_dc_incomplete(env)                              # control

        # S1 (ASK I): the sweep release without its (team, series) fence, in
        # the inner read and in the outer DELETE.
        stmt = _sweep_sql()
        assert stmt.count(SWEEP_WHERE) == 1 and stmt.count("group_id = :sid") == 2, stmt
        with env.rewriting(inv_pg.placeholder_rx("group_id"), r"CAST(\1 AS uuid) IS NOT NULL",
                           where=SWEEP_WHERE) as hits:
            assert await red_at("B2 sweep: the locked row or another group's lease went",
                                sc_sweep_skips_locked, env), "S1 not red"
        assert _only_the_sweep(hits), ("S1 reached another statement or none", hits)
        await sc_sweep_skips_locked(env)                                # control

        # S2 (ASK I): the sweep's inner read without SKIP LOCKED, red by the
        # bounded wait of the one sweep step (SWEEP_S2_WAIT; the test's own
        # bound stays 20 s).
        assert stmt.count("FOR UPDATE SKIP LOCKED)") == 1, stmt
        made = []
        with env.rewriting("FOR UPDATE SKIP LOCKED)", "FOR UPDATE)", where=SWEEP_WHERE) as hits:
            assert await red_at(SWEEP_WAITED, sc_sweep_skips_locked, env, SWEEP_S2_WAIT, made), \
                "S2 not red"
        assert _only_the_sweep(hits), ("S2 reached another statement or none", hits)
        # The waiting sweep was ended at the bound, so its series is still
        # due: take it out of the next pass, or the control counts it.
        await asyncio.wait_for(env.conn.execute(
            "UPDATE team_series SET dc_fallback_at = NULL WHERE id = ANY($1::uuid[])", made), timeout=20)
        await sc_sweep_skips_locked(env)                                # control

        # M5 (cell 5): the continuation's record read finds nothing, so the
        # continuation is created: red at "B4: continuation after a leave".
        with env.rewriting(" LIMIT 1", " AND false LIMIT 1", where="FROM room_exit_leaves") as hits:
            assert await red_at("B4: continuation after a leave",
                                sc_continuation, env, "team", "create", True), "M5 not red"
        assert hits, "M5 never reached the continuation read"
        await sc_continuation(env, "team", "create", True)              # control

        # M8 (cell 8): the casual bar lowered to one point records the first
        # report: red at "B7 below the bar".
        low = _mutant_fn(main, "_lf_casual_gate", "if p >= 2 or r >= 1:", "if p >= 1 or r >= 1:")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_lf_casual_gate", low)
            assert await red_at("B7 below the bar", sc_casual_below_bar, env), "M8 not red"
        await sc_casual_below_bar(env)                                  # control

        # M9 (cell 9): the release at four pings frees the lease at the
        # fourth: red at "B3: ping 4".
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "LF_AWAY_PINGS_RELEASE", 4)
            assert await red_at("B3: ping 4", sc_ping_rule, env), "M9 not red"
        await sc_ping_rule(env)                                         # control
    lf_case(monkeypatch, body, "lfmut")


@pytest.mark.parametrize("scenario, marker", [
    ("cell6", "B5: held a leaver"),
    ("q1b2", "Q1 (b2): the hold-open did not refuse the leaver"),   # ASK H
], ids=["cell6", "q1b2"])
def test_mutants_hold_open_read_red_with_control_green(monkeypatch, scenario, marker):
    """M6: _open_decide without its refusal of a recorded leaver, on cell 6
    and on the Q1 (b2) node (ASK H), each red at its hold-open assertion."""
    sc = {"cell6": sc_hold_open_refused_left, "q1b2": sc_q1_b2_hold}[scenario]

    async def body(env):
        mutant = _mutant_fn(match_hold, "_open_decide", 'return "left", None, row, game', "pass")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(match_hold, "_open_decide", mutant)
            assert await red_at(marker, sc, env), "M6 not red"
        await sc(env)                                                   # control
    hold_test.run_env(monkeypatch, body, prefix="lfhmut" if scenario == "cell6" else "lfhmutb2")


_RANKED_FENCE_RX = re.compile(r"\bgroup_id = CAST\((\$\d+|%s|%\(\w+\)s|:\w+) AS uuid\)")


def test_mutant_ranked_exit_without_group_fence_red_with_control_green(monkeypatch):
    """M11 (cell 11, ASK H): the ranked room-exit DELETE without its group
    fence, red at the other-group assertion."""
    src = inspect.getsource(main.ranked_queue_room_exit)
    assert src.count('"   AND group_id = CAST(:sid AS uuid)"') == 1, "M11: the fence text"

    async def body(env):
        with env.rewriting(_RANKED_FENCE_RX, r"CAST(\1 AS uuid) IS NOT NULL",
                           where="mode = 'ranked'") as hits:
            assert await red_at("B6 fence", sc_ranked_other_group, env), "M11 not red"
        assert hits, "M11 never reached the ranked DELETE"
        await sc_ranked_other_group(env)                                # control
    lf_case(monkeypatch, body, "lfmut11")


def test_mutant_room_key_without_strip_red_with_control_green(monkeypatch):
    """MQ1B (Q1 (b), ASK H): _lf_room_key without its strip, red at the
    stored key's assertion of the Q1 (b2) hold node."""
    async def body(env):
        mutant = _mutant_fn(main, "_lf_room_key", ".strip(LF_ROOM_BLANKS)", "")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_lf_room_key", mutant)
            assert await red_at("Q1 (b2): the record's key", sc_q1_b2_hold, env), "MQ1B not red"
        await sc_q1_b2_hold(env)                                        # control
    hold_test.run_env(monkeypatch, body, prefix="lfq1bmut")


async def _no_forget(db, player_id):
    """MQ1E: main._lf_forget with its statement removed."""
    return None


def test_mutant_forget_step_removed_red_with_control_green(monkeypatch):
    """MQ1E (cell 12, ASK 9): delete_player_data without its forget step is
    red at the count's assertion by the leaver's own record (its room and id
    named in the red), not by the other seat's; the control is green."""
    import test_match_hold_reports_pg as reports_test

    async def body(env):
        reports_test._mount(env, monkeypatch)
        monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
        seen, red = {}, None
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_lf_forget", _no_forget)
            try:
                await sc_q1_e_delete(env, seen)
            except AssertionError as e:
                red = str(e)
        assert red is not None, "MQ1E not red"
        assert Q1E_NAMED in red, ("MQ1E red at another assertion", red[:400])
        assert seen["room"] in red and seen["pid"] in red and seen["other_room"] not in red, \
            ("MQ1E red by another row than the leaver's own record", seen, red[:400])
        await sc_q1_e_delete(env)                                       # control
    hold_test.run_env(monkeypatch, body, prefix="lfq1emut")


# == 15. ASK Z: the 1v2 in-room exit names its series (C1 to C9) ==================
#
# main._lf_ovt_room_exit, called on ovt_queue_leave's lease release line, frees
# the caller's 1v2 seat in every series of the named series' room and writes the
# room's record, in its own committed transaction before the group lock.
#   X2   a continuation sitting (the trio leased for the new series, no queue
#        rows): seat 1's in-room exit naming the prior's id, and the new id,
#        records seat 1 and frees its lease; the stayers' continuation answers
#        409 and their hold-open of seat 1 "left".
#   X1   another transaction holds the caller's identity key: the leave waits
#        on it (pg_locks, bounded poll), then records.
#   X1b  the key held past the identity bound: the leave answers as before.
#        A: a continuation sitting: no record, the lease stands, the group lock
#        ran. B: a first series: the flow after the group lock removes the
#        queue row and the old site writes the one record. One marker line each.
#   C3   a fourth account naming the trio's series, and a seat naming an id that
#        is no ovt_series: nothing written; the trio's continuation answers
#        created.
#   C4   in_room_timeout naming the series: no record, the lease kept.
#   C5   a named series of another room: the present sitting's lease, queue row
#        and room are untouched.
#   C6   a first series: ONE record.
#   ORDER 1  the leave first, then the continuation: 409.
#   MUTANTS  one per route, each red at its marker with its control green.

Z_X2 = "X2: no record of the leaver in the room"
Z_X2_LEASE = "X2: the leaver's 1v2 lease stands after its room exit"
Z_X1 = "X1: the leave did not wait on the caller's identity key"
Z_X1B = "X1b: the leave did not wait on the caller's identity key"
Z_C3 = "C3: a leave naming a series the caller holds no seat in wrote"
Z_C4 = "C4: in_room_timeout naming the series wrote or moved"
Z_ORDER1 = "ORDER 1: the continuation after the leave was not refused"
Z_ORDER = "the block's commit does not stand before the group lock"
Z_MARK = "[LF-OVT-EXIT]"
Z_POLL_S = 1.5   # the pg_locks poll's bound, under FORMATION_LOCK_TIMEOUT_MS (2.5 s)


def ovt_exit(p, sid, cause="in_room_exit"):
    """The 1v2 queue leave as the next client sends it from an ovt_ room exit:
    the cause and the series it names."""
    return lambda db: main.ovt_queue_leave(Req(p.sid), steam_id=p.sid, cause=cause,
                                           expected_series_id=str(sid), db=db)


async def z_lease(env, pid):
    """The group of `pid`'s 1v2 lease, or None."""
    return await env.conn.fetchval(
        "SELECT group_id FROM queue_leases WHERE player_id = $1 AND mode = 'ovt'", pid)


async def z_completed(env):
    """A completed series with no queue rows, its seats still leased for it:
    a 1v2 completion releases no lease."""
    g = await ovt_series(env, status="completed", queue=False)
    for p in g.ps:
        await lease(env, p, "ovt", g.sid)
    return g


async def z_sitting(env):
    """A continuation sitting: the completed prior, then the trio's
    continuation, which moves the three leases to the new series."""
    g = await z_completed(env)
    ans = await env.call(continuation("ovt", [p.sid for p in g.ps], g.room))
    assert ans.status == 200 and ans["status"] == "created", ("setup: the continuation", ans)
    new = await env.conn.fetchval(
        "SELECT id FROM ovt_series WHERE photon_room_id = $1 AND id <> $2", g.room, g.sid)
    for p in g.ps:
        assert await z_lease(env, p.id) == new, ("setup: the trio's lease", await lease_of(env, p))
    return g, new


async def z_waiter(env, holder, bound=Z_POLL_S):
    """Bounded poll of pg_locks: the pid of a backend other than `holder` whose
    request for the advisory key `holder` holds is not granted; None at the
    bound."""
    end = time.monotonic() + bound
    while True:
        pid = await env.conn.fetchval(
            "SELECT w.pid FROM pg_locks h JOIN pg_locks w"
            "    ON w.locktype = 'advisory' AND w.database IS NOT DISTINCT FROM h.database"
            "   AND w.classid = h.classid AND w.objid = h.objid AND w.objsubid = h.objsubid"
            " WHERE h.locktype = 'advisory' AND h.granted AND h.pid = $1"
            "   AND NOT w.granted AND w.pid <> $1 LIMIT 1", holder)
        if pid is not None or time.monotonic() >= end:
            return pid
        await asyncio.sleep(0.02)


async def z_hold_key(env, steam, call, *, past_bound):
    """Run `call` while another transaction holds `steam`'s identity key (the
    key of main._IDENTITY_KEY_SQL). Without `past_bound` the key is released
    when the poll ends; with it, the key is held until the call answers. The
    call is always drained. Returns (waiter, answered while held, answer)."""
    side = await env.side()
    tr = side.transaction()
    await tr.start()
    task, waiter, held = None, None, None
    try:
        holder = await side.fetchval("SELECT pg_backend_pid()")
        await side.execute("SELECT pg_advisory_xact_lock(hashtext(CAST($1 AS text)))", steam)
        task = asyncio.ensure_future(env.call(call))
        waiter = await z_waiter(env, holder)
        if past_bound:
            await asyncio.wait({task}, timeout=30)
        held = task.done()
    finally:
        await tr.rollback()
        ans = await asyncio.wait_for(task, timeout=60) if task is not None else None
    return waiter, held, ans


async def sc_z_x1(env):
    g, new = await z_sitting(env)
    me = g.ps[1]
    waiter, early, ans = await z_hold_key(env, me.sid, ovt_exit(me, g.sid), past_bound=False)
    assert waiter is not None and not early, \
        "%s (waiter %r, answered while held %r)" % (Z_X1, waiter, early)
    assert ans.status == 200, ("X1: the leave's answer", ans.status, ans.body)
    assert await records(env, g.room) == [(g.room, me.id, "ovt", g.sid)], \
        ("X1: the record after the key's release", await records(env, g.room))
    assert await z_lease(env, me.id) is None, "X1: the leaver's lease stands"


async def z_past_bound(env, me, sid):
    """The leave naming `sid` while `me`'s key is held past the identity bound.
    Returns (waiter, answered while held, answer, marker lines, group locks)."""
    lines, locks = [], []
    real = main._lock_queue_group_for_player

    async def spy(db, table, steam_id, *a, **kw):
        locks.append((table, steam_id))
        return await real(db, table, steam_id, *a, **kw)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(main, "print", lambda *a, **k: lines.append(" ".join(map(str, a))),
                  raising=False)
        m.setattr(main, "_lock_queue_group_for_player", spy)
        waiter, held, ans = await z_hold_key(env, me.sid, ovt_exit(me, sid), past_bound=True)
    return waiter, held, ans, [x for x in lines if Z_MARK in x], locks


async def sc_z_x1b(env):
    # A: a continuation sitting; the leave names the prior's id.
    g, new = await z_sitting(env)
    me = g.ps[1]
    waiter, held, ans, marks, locks = await z_past_bound(env, me, g.sid)
    assert waiter is not None, "%s (A)" % Z_X1B
    assert held, ("X1b (A): no answer while the key was held past the bound", ans)
    assert (ans.status, ans.body) == (200, {"status": "ok"}), ("X1b (A)", ans.status, ans.body)
    assert locks == [("ovt_queue", me.sid)], ("X1b (A): the group lock after the block", locks)
    assert await records(env, g.room) == [], "X1b (A): a record was written"
    assert await z_lease(env, me.id) == new, "X1b (A): the lease went"
    assert len(marks) == 1, ("X1b (A): the marker line", marks)
    # B: a first series with its queue rows; the leave names it.
    h = await ovt_series(env)
    you = h.ps[1]
    await lease(env, you, "ovt", h.sid)
    waiter, held, ans, marks, locks = await z_past_bound(env, you, h.sid)
    assert waiter is not None, "%s (B)" % Z_X1B
    assert held and ans.status == 200 and ans["status"] == "ok", ("X1b (B)", ans.status, ans.body)
    assert await queue_of(env, you, "ovt_queue") is None, "X1b (B): the queue row stands"
    assert await records(env, h.room) == [(h.room, you.id, "ovt", h.sid)], \
        ("X1b (B): the old site's one record", await records(env, h.room))
    assert await z_lease(env, you.id) is None, "X1b (B): the route's release did not run"
    assert len(marks) == 1, ("X1b (B): the marker line", marks)


async def sc_z_c3(env):
    g = await z_completed(env)
    stranger = (await env.players(1))[0]
    ans = await env.call(ovt_exit(stranger, g.sid))
    assert ans.status == 200, ("C3: the fourth account's answer", ans.status, ans.body)
    t = await team_series(env, queue=False)              # an id that is no ovt_series
    for named in (t.sid, uuid.uuid4()):
        ans = await env.call(ovt_exit(g.ps[1], named))
        assert ans.status == 200, ("C3: the answer for an id of no 1v2 series", ans.status, ans.body)
    got = await records(env, g.room) + await records(env, t.room)
    assert got == [], "%s: %s" % (Z_C3, got)
    for p in g.ps:
        assert await z_lease(env, p.id) == g.sid, ("C3: a seat's lease moved", p.id)
    ans = await env.call(continuation("ovt", [p.sid for p in g.ps], g.room))
    assert ans.status == 200 and ans["status"] == "created", \
        ("C3: the trio's continuation", ans.status, ans.body)


async def sc_z_c4(env):
    g, new = await z_sitting(env)
    me = g.ps[1]
    ans = await env.call(ovt_exit(me, g.sid, "in_room_timeout"))
    assert ans.status == 200, ("C4: the answer", ans.status, ans.body)
    got, kept = await records(env, g.room), await z_lease(env, me.id)
    assert got == [] and kept == new, "%s: %s, lease %s" % (Z_C4, got, kept)


async def sc_z_c5(env):
    h = await ovt_series(env)                                   # the present sitting
    me = h.ps[1]
    await lease(env, me, "ovt", h.sid)
    o = await ovt_series(env, h.ps, status="completed", queue=False)   # another room
    row = await queue_of(env, me, "ovt_queue")
    ans = await env.call(ovt_exit(me, o.sid))
    assert ans.status == 200 and ans["status"] == "ok", ("C5: the answer", ans.status, ans.body)
    assert await z_lease(env, me.id) == h.sid, "C5: the present sitting's lease went"
    assert await queue_of(env, me, "ovt_queue") == row, "C5: the present sitting's queue row moved"
    assert await records(env, h.room) == [], "C5: a record in the present sitting's room"


async def sc_z_c6(env):
    h = await ovt_series(env)
    me = h.ps[1]
    await lease(env, me, "ovt", h.sid)
    ans = await env.call(ovt_exit(me, h.sid))
    assert ans.status == 200, ("C6: the answer", ans.status, ans.body)
    n = await env.conn.fetchval(
        "SELECT count(*) FROM room_exit_leaves WHERE room_name = $1 AND player_id = $2",
        h.room, me.id)
    assert n == 1, ("C6: a first-series leave writes ONE record", n)
    assert await queue_of(env, me, "ovt_queue") is None, "C6: the queue row stands"
    assert await z_lease(env, me.id) is None, "C6: the lease stands"


async def sc_z_order1(env):
    g = await z_completed(env)
    me = g.ps[1]
    ans = await env.call(ovt_exit(me, g.sid))
    assert ans.status == 200, ("ORDER 1: the leave's answer", ans.status, ans.body)
    count = "SELECT count(*) FROM ovt_series WHERE photon_room_id = $1"
    n0 = await env.conn.fetchval(count, g.room)
    ans = await env.call(continuation("ovt", [p.sid for p in g.ps], g.room))
    assert (ans.status, ans.body) == (409, main.LF_LEFT_ROOM_DETAIL), \
        "%s: %r" % (Z_ORDER1, (ans.status, ans.body))
    assert await env.conn.fetchval(count, g.room) == n0, "ORDER 1: a refused continuation minted"


async def sc_z_x2(env, named):
    """X2 in the hold harness: a completed prior with no queue rows, its seats
    leased for it; the trio's continuation (the leases move to the new series);
    a game of the new series; then seat 1's in-room exit naming `named`
    ("prior": the id a non-reporter's client keeps; "new")."""
    s = await hold_test.seed_series(env.conn, "ovt", status="completed", queue=False)
    for i in range(3):
        async with env.sm() as db:
            assert await main._lease_acquire(db, s.pid(i), "ovt", s.sid, main.LEASE_TTL_INGAME,
                                             _gate_held=True)
            await db.commit()
    steams = [s.steam(i) for i in range(3)]
    ans = await hcall(env, continuation("ovt", steams, s.room, secret=hold_test.SECRET))
    assert ans.status == 200 and ans["status"] == "created", \
        ("X2 setup: the continuation", ans.status, ans.body)
    new = await env.conn.fetchval(
        "SELECT id FROM ovt_series WHERE photon_room_id = $1 AND id <> $2", s.room, s.sid)
    for i in range(3):
        assert await z_lease(env, s.pid(i)) == new, ("X2 setup: the trio's lease", i)
    await env.conn.execute(
        "UPDATE ovt_series SET hold_v2 = TRUE, hold_room = $2 WHERE id = $1", new, s.room)
    n = hold_test.Series("ovt", new, s.room, s.seats)
    g = (await hold_test.game_start(env, n, 0))["game_id"]
    sid = s.sid if named == "prior" else new
    leaver = s.steam(1)
    ans = await hcall(env, lambda db: main.ovt_queue_leave(
        hreq(leaver), steam_id=leaver, cause="in_room_exit", expected_series_id=str(sid), db=db))
    assert ans.status == 200, ("X2: the leave's answer", named, ans.status, ans.body)
    got = [tuple(r) for r in await env.conn.fetch(
        "SELECT room_name, player_id, mode FROM room_exit_leaves WHERE room_name = $1", s.room)]
    assert got == [(s.room, s.pid(1), "ovt")], "%s (%s): %s" % (Z_X2, named, got)
    assert await z_lease(env, s.pid(1)) is None, "%s (%s)" % (Z_X2_LEASE, named)
    for i in (0, 2):
        assert await z_lease(env, s.pid(i)) == new, ("X2: a stayer's lease went", named, i)
    ans = await hcall(env, continuation("ovt", steams, s.room, secret=hold_test.SECRET))
    assert (ans.status, ans.body) == (409, main.LF_LEFT_ROOM_DETAIL), \
        ("X2: the stayers' continuation", named, ans.status, ans.body)
    out = (await hold_test.open_hold(env, n, 1, 0, g)).json()
    assert (out.get("status"), out.get("reason")) == ("refused", "left"), \
        ("X2: the stayers' hold-open of the leaver's seat", named, out)


def test_z_x2_the_leave_naming_either_series_of_the_room_frees_and_records(monkeypatch):
    async def body(env):
        for named in ("prior", "new"):
            await sc_z_x2(env, named)
    hold_test.run_env(monkeypatch, body, prefix="lfzx2")


def test_z_x1_the_leave_waits_on_the_callers_identity_key(monkeypatch):
    lf_case(monkeypatch, sc_z_x1, "lfzx1")


def test_z_x1b_the_key_held_past_the_bound_leaves_the_route_as_before(monkeypatch):
    lf_case(monkeypatch, sc_z_x1b, "lfzx1b")


def test_z_cells_c3_c4_c5_c6(monkeypatch):
    async def body(env):
        await sc_z_c3(env)
        await sc_z_c4(env)
        await sc_z_c5(env)
        await sc_z_c6(env)
    lf_case(monkeypatch, body, "lfzc")


def test_z_order1_the_leave_first_then_the_continuation_answers_409(monkeypatch):
    lf_case(monkeypatch, sc_z_order1, "lfzo1")


# The block's text each mutant replaces, as main._lf_ovt_room_exit writes it.
Z_LOCK_LINE = "        await _identity_lock_many(db, [steam_id])\n"
Z_SEAT_CHECK = ' or pid not in (s["solo_id"], s["duo_a_id"], s["duo_b_id"])'
Z_CAUSE = 'not _rdm_chosen_exit(cause)'
Z_ROOM_LINE = '        room = _lf_room_key(s["photon_room_id"])\n'
Z_QUEUE_GATE = (
    '        if (await db.execute(text("SELECT 1 FROM ovt_queue WHERE player_id = :pid"),\n'
    '                             {"pid": pid})).first() is None:\n'
    '            await db.commit()\n'
    '            return\n')
Z_ROOM_IDS = "        if room:\n"
Z_COMMIT = '"ovt", series_id)\n        await db.commit()\n'

Z_MUTANTS = {   # name: (old, new, marker, scenario, case prefix)
    "no_identity_lock": (Z_LOCK_LINE, "", Z_X1, sc_z_x1, "lfzm1"),
    "seat_check_out": (Z_SEAT_CHECK, "", Z_C3, sc_z_c3, "lfzm4"),
    "cause_widened": (Z_CAUSE, "not _is_in_room_exit_cause(cause)", Z_C4, sc_z_c4, "lfzm5"),
}
Z_X2_MUTANTS = {   # name: (old, new, marker, the id named, case prefix)
    "queue_row_gate": (Z_ROOM_LINE, Z_QUEUE_GATE + Z_ROOM_LINE, Z_X2, "prior", "lfzm2"),
    "named_id_alone": (Z_ROOM_IDS, "        if False:\n", Z_X2_LEASE, "prior", "lfzm3"),
}


@pytest.mark.parametrize("name", sorted(Z_MUTANTS))
def test_z_mutants_red_with_control_green(monkeypatch, name):
    old, new, marker, scenario, prefix = Z_MUTANTS[name]

    async def body(env):
        fn = _mutant_fn(main, "_lf_ovt_room_exit", old, new)
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_lf_ovt_room_exit", fn)
            assert await red_at(marker, scenario, env), ("ASK Z mutant not red", name)
        await scenario(env)                                             # CONTROL
    lf_case(monkeypatch, body, prefix)


@pytest.mark.parametrize("name", sorted(Z_X2_MUTANTS))
def test_z_mutants_x2_red_with_control_green(monkeypatch, name):
    old, new, marker, named, prefix = Z_X2_MUTANTS[name]

    async def body(env):
        fn = _mutant_fn(main, "_lf_ovt_room_exit", old, new)
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_lf_ovt_room_exit", fn)
            assert await red_at(marker, sc_z_x2, env, named), ("ASK Z mutant not red", name)
        await sc_z_x2(env, named)                                       # CONTROL
    hold_test.run_env(monkeypatch, body, prefix=prefix)


def z_order_problems(leave_src, block_src):
    """C1's source order: in ovt_queue_leave the block's call stands after the
    lease release and before the group lock; in the block the commit stands
    after the record."""
    out = []
    r = leave_src.find("_lease_release_by_steam(")
    a = leave_src.find("_lf_ovt_room_exit(")
    b = leave_src.find("_lock_queue_group_for_player(")
    if not 0 <= r < a < b:
        out.append("the block's call does not stand between the release and the group lock")
    if not 0 <= block_src.find("_lf_record_leave(") < block_src.rfind("await db.commit()"):
        out.append(Z_ORDER)
    return out


def _z_sources():
    return (textwrap.dedent(inspect.getsource(main.ovt_queue_leave)),
            textwrap.dedent(inspect.getsource(main._lf_ovt_room_exit)))


def test_z_the_block_commits_before_the_group_lock():
    leave, block = _z_sources()
    assert z_order_problems(leave, block) == []
    # C2: the block's row statements carry the identity bound as their lock bound.
    assert "lock_timeout = '%dms'" % main.FORMATION_LOCK_TIMEOUT_MS in block, \
        "the block's lock bound is not FORMATION_LOCK_TIMEOUT_MS"


def test_z_mutant_the_block_without_its_commit_fails_the_order_census():
    leave, block = _z_sources()
    assert block.count(Z_COMMIT) == 1, Z_COMMIT
    assert Z_ORDER in z_order_problems(leave, block.replace(Z_COMMIT, '"ovt", series_id)\n')), \
        "M6 not red"
    assert z_order_problems(leave, block) == []                         # CONTROL


# ASK Z (a), the integrator's ruling of 2026-12-01: the block reads the caller's
# id as the 2v2 room exit does, through _lf_caller_id (deleted_at IS NULL). A
# players row can keep a purged account's own steam id with deleted_at set, and
# the block writes nothing for it: the helper's 404 is rolled back and printed
# as the block's one marker line.
Z_DELETED = "A: the named exit of a caller whose account row is deleted wrote or moved"
Z_CALLER_LINE = "        pid = await _lf_caller_id(db, steam_id)\n"
Z_PLAIN_READ = (
    '        pid = (await db.execute(text(\n'
    '            "SELECT id FROM players WHERE steam_id = :sid"), {"sid": steam_id})).scalar()\n')


async def sc_z_deleted(env):
    """The block called for a seat of a completed series whose account row has
    deleted_at set: no record, the lease stands, one marker line."""
    g = await z_completed(env)
    me = g.ps[1]
    await env.conn.execute("UPDATE players SET deleted_at = now() WHERE id = $1", me.id)
    lines = []
    with pytest.MonkeyPatch.context() as m:
        m.setattr(main, "print", lambda *a, **k: lines.append(" ".join(map(str, a))),
                  raising=False)
        async with env.sm() as db:
            await main._lf_ovt_room_exit(db, me.sid, "in_room_exit", str(g.sid))
    got, kept = await records(env, g.room), await z_lease(env, me.id)
    assert got == [] and kept == g.sid, "%s: %s, lease %s" % (Z_DELETED, got, kept)
    marks = [x for x in lines if Z_MARK in x]
    assert len(marks) == 1, ("A: one marker line", marks)


def test_z_cell_a_the_deleted_callers_exit_writes_nothing(monkeypatch):
    lf_case(monkeypatch, sc_z_deleted, "lfza")


def test_z_mutant_the_plain_read_back_writes_for_a_deleted_caller(monkeypatch):
    async def body(env):
        fn = _mutant_fn(main, "_lf_ovt_room_exit", Z_CALLER_LINE, Z_PLAIN_READ)
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_lf_ovt_room_exit", fn)
            assert await red_at(Z_DELETED, sc_z_deleted, env), "ASK Z (a) mutant not red"
        await sc_z_deleted(env)                                         # CONTROL
    lf_case(monkeypatch, body, "lfzm7")


# LF-CAUSE, the integrator's ruling of 2026-12-01T22:46:15Z, point 2: both sites
# pass the cause as it came, _rdm_chosen_exit(cause). A cause with a blank at an
# edge is outside the vocabulary and grants nothing (lessons 283 and 276), so the
# 1v2 leave naming its series releases no lease of the room's other series,
# writes no record and is answered as the same leave with no cause. One mutant
# per site puts the strip back there.
Z_BLANK = "LF-CAUSE: a cause with a blank at an edge released a lease or wrote a record"
Z_BLANK_CAUSES = {"leading": " in_room_exit", "trailing": "in_room_exit "}


async def z_blank_world(env):
    """The named series h with its three queue rows, and a completed series o
    of h's room whose 1v2 lease seat 1 holds: the block's release of o's lease
    would show, and the route's own release, fenced to h, takes nothing."""
    h = await ovt_series(env)
    o = await ovt_series(env, h.ps, room=h.room, status="completed", queue=False)
    await lease(env, h.ps[1], "ovt", o.sid)
    return h, o


async def z_blank_view(env, h, o, ans):
    """The leave's answer and the world (h, o) after it, each id named by its
    role: both series' status and reason, each seat's queue row (status,
    series) and 1v2 lease, and the room's records."""
    role = {str(h.sid): "h", str(o.sid): "o"}
    role.update((str(p.id), "seat%d" % i) for i, p in enumerate(h.ps))

    def named(v):
        return None if v is None else role.get(str(v), str(v))
    series = [tuple(await env.conn.fetchrow(
        "SELECT status, invalidation_reason FROM ovt_series WHERE id = $1", s))
        for s in (h.sid, o.sid)]
    seats = []
    for p in h.ps:
        q = await env.conn.fetchrow(
            "SELECT status, series_id FROM ovt_queue WHERE player_id = $1", p.id)
        seats.append((None if q is None else (q["status"], named(q["series_id"])),
                      named(await z_lease(env, p.id))))
    recs = [(named(pid), mode, named(sid))
            for (_room, pid, mode, sid) in await records(env, h.room)]
    return (ans.status, ans.body), series, seats, recs


async def sc_z_blank(env, cause):
    """Seat 1 of h leaves naming h, in a world of its own each time: first with
    cause None (THE CONTROL), then with `cause`. Each keeps its 1v2 lease of o
    and writes no record, and the two answers and worlds are equal."""
    views = []
    for c in (None, cause):
        h, o = await z_blank_world(env)
        me = h.ps[1]
        ans = await env.call(ovt_exit(me, h.sid, c))
        assert ans.status == 200, ("LF-CAUSE: the leave's answer", c, ans.status, ans.body)
        got, kept = await records(env, h.room), await z_lease(env, me.id)
        assert got == [] and kept == o.sid, "%s (%r): %s, lease %s" % (Z_BLANK, c, got, kept)
        views.append(await z_blank_view(env, h, o, ans))
    assert views[1] == views[0], \
        ("LF-CAUSE: not answered as the same leave with no cause", cause, views)


@pytest.mark.parametrize("edge", sorted(Z_BLANK_CAUSES))
def test_z_cause_with_a_blank_at_an_edge_is_a_leave_without_a_cause(monkeypatch, edge):
    async def body(env):
        await sc_z_blank(env, Z_BLANK_CAUSES[edge])
    lf_case(monkeypatch, body, "lfzb%s" % edge[0])


Z_CAUSE_MUTANTS = {   # name: (rebuild, function, old, new, case prefix)
    "strip_back_in_the_leave": (_mutant_route, "ovt_queue_leave", "_rdm_chosen_exit(cause)",
                                '_rdm_chosen_exit((cause or "").strip())', "lfzm8"),
    "strip_back_in_the_block": (_mutant_fn, "_lf_ovt_room_exit", "_rdm_chosen_exit(cause)",
                                '_rdm_chosen_exit((cause or "").strip())', "lfzm9"),
}


@pytest.mark.parametrize("name", sorted(Z_CAUSE_MUTANTS))
def test_z_mutants_cause_red_with_control_green(monkeypatch, name):
    """One mutant per site: the strip put back in ovt_queue_leave, or in
    _lf_ovt_room_exit, is red at Z_BLANK on both edges; the control is green."""
    rebuild, target, old, new, prefix = Z_CAUSE_MUTANTS[name]

    async def body(env):
        mutant = rebuild(main, target, old, new)
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, target, mutant)
            for edge in sorted(Z_BLANK_CAUSES):
                assert await red_at(Z_BLANK, sc_z_blank, env, Z_BLANK_CAUSES[edge]), (
                    "LF-CAUSE mutant not red", name, edge)
        for edge in sorted(Z_BLANK_CAUSES):
            await sc_z_blank(env, Z_BLANK_CAUSES[edge])                 # CONTROL
    lf_case(monkeypatch, body, prefix)
