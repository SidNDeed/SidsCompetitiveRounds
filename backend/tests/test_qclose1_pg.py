"""QCLOSE-1, the database half (design D11): the stored in-match hold against
PostgreSQL, through the real closers in main.py.

Each case builds a cf_pg case schema (every numbered migration, 437
included) and drives the closer the way production does: one pass of the
janitor loop, the leave and poll routes, the 2v2 state route, the DC sweep
and the 1v1 prune. A group is HELD by writing its stored time
(last_in_match_at, or ranked_series.live_points_at) a few seconds or
minutes before now; the same fixture without it, or with a stored time
outside the rule, is the control and closes as today.

Mutants are run in this repository's form: the product's function source,
or one of its module constants, is changed in a COPY of main's namespace and
that copy is driven; the case's own check is shown to fail on it beside the
unchanged product.

Needs CF_TEST_PG_DSN (cf_pg.require_live_pg fails, not skips, without it).
All ids are invented (QBASE below, and cf_asm's STEAM_BASE).
"""

import asyncio
import inspect
import os
import re
import sys
import textwrap
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import cf_asm  # noqa: E402
import cf_pg  # noqa: E402
import main  # noqa: E402

# Invented steam ids, outside the range cf_asm's fixtures use.
QBASE = 76561190043700000


class _StopTick(BaseException):
    """Ends a janitor loop after one pass (the loops catch Exception)."""


def run(monkeypatch, body, prefix="cf_qc1"):
    """One case: a built schema, cf_asm's Env (frozen process age far past
    the trust window, nobody online, no session enforcement), the body."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case(prefix) as (c, sm):
            env = cf_asm.Env(c, sm, monkeypatch)
            monkeypatch.setattr(main, "IS_REPLICA", False)
            try:
                await body(env)
            finally:
                env.close()
    asyncio.run(go())


async def tick(env, loop_fn):
    """One pass of a janitor loop (queue_cleanup_loop or
    team_queue_cleanup_loop) on the case schema: its first 60 s sleep returns
    at once, its second ends the pass; any other sleep is cut short."""
    import database
    real_sleep = asyncio.sleep
    n = {"k": 0}

    async def fake_sleep(delay, *a, **k):
        if delay == 60:
            n["k"] += 1
            if n["k"] > 1:
                raise _StopTick()
            return None
        return await real_sleep(min(float(delay), 0.05))
    env.mp.setattr(database, "async_session", env.sm)
    env.mp.setattr(asyncio, "sleep", fake_sleep)
    try:
        await env._call(loop_fn)
    except _StopTick:
        pass
    finally:
        env.mp.setattr(asyncio, "sleep", real_sleep)


def mutant(fn, old=None, new=None, **consts):
    """`fn` compiled in a copy of main's namespace, with `old` replaced by
    `new` in its source and each named module constant replaced."""
    src = textwrap.dedent(inspect.getsource(fn))
    if old is not None:
        assert src.count(old) == 1, (fn.__name__, old)
        src = src.replace(old, new)
    ns = dict(vars(main))
    for k, v in consts.items():
        assert k in ns, k
        ns[k] = v
    exec(compile(src, "<qclose1-mutant>", "exec"), ns)
    return ns[fn.__name__]


# Every mutant that takes a hold term away puts this boolean expression in its
# place. The server accepts a comparison both in a filter (NOT 0 = 1 is TRUE,
# as NOT FALSE was) and in an ORDER BY, where r1 item 1 put two hold terms. A
# bare constant there is refused as a non-integer constant.
_NO_HOLD = "0 = 1"


def held_mutant(fn, const, uses):
    """`fn` with the hold term `const` replaced by _NO_HOLD at every use. The
    reach is asserted: the name stands exactly `uses` times in fn's source."""
    src = inspect.getsource(fn)
    assert len(re.findall(r"\b%s\b" % const, src)) == uses, (fn.__name__, const, uses)
    return mutant(fn, **{const: _NO_HOLD})


# -- fixtures ---------------------------------------------------------------

_TABLES = {"ffa": "ffa_lobbies", "team": "team_series", "ovt": "ovt_series"}


async def stamp(env, kind, gid, secs_ago):
    """Store an in-match time `secs_ago` seconds before now."""
    await env.conn.execute(
        "UPDATE %s SET last_in_match_at = clock_timestamp() - make_interval(secs => $2)"
        " WHERE id = $1" % _TABLES[kind], gid, float(secs_ago))


async def stored(env, kind, gid):
    return await env.conn.fetchval(
        "SELECT last_in_match_at FROM %s WHERE id = $1" % _TABLES[kind], gid)


async def age_queue(env, lob, *, matched_s=None, polled_s=None):
    if matched_s is not None:
        await env.conn.execute(
            "UPDATE ffa_queue SET matched_at = clock_timestamp() - make_interval(secs => $2)"
            " WHERE series_id = $1", lob.lid, float(matched_s))
    if polled_s is not None:
        await env.conn.execute(
            "UPDATE ffa_queue SET last_polled = clock_timestamp() - make_interval(secs => $2)"
            " WHERE series_id = $1", lob.lid, float(polled_s))


async def people(env, n, tag):
    env.serial += 1
    out = []
    for i in range(n):
        sid = str(QBASE + env.serial * 10 + i)
        pid = await env.conn.fetchval(
            "INSERT INTO players (id, steam_id, display_name, mod_version)"
            " VALUES ($1, $2, $3, '1.41.0') RETURNING id",
            cf_asm.fixture_uuid("qc1-player", sid), sid, "qc1 %s %d" % (tag, i))
        out.append((pid, sid))
    return out


async def ovt_group(env, *, age_s, polled_s=60.0, queue=True):
    ps = await people(env, 3, "ovt")
    gid = cf_asm.fixture_uuid("qc1-ovt", env.serial)
    await env.conn.execute(
        "INSERT INTO ovt_series (id, solo_id, duo_a_id, duo_b_id, status, created_at)"
        " VALUES ($1, $2, $3, $4, 'active', clock_timestamp() - make_interval(secs => $5))",
        gid, ps[0][0], ps[1][0], ps[2][0], float(age_s))
    if queue:
        for i, (pid, sid) in enumerate(ps):
            await env.conn.execute(
                "INSERT INTO ovt_queue (player_id, steam_id, display_name, status, series_id,"
                "  side_assigned, matched_at, last_polled)"
                " VALUES ($1, $2, $3, 'ready_join', $4, $5,"
                "         clock_timestamp() - make_interval(secs => $6),"
                "         clock_timestamp() - make_interval(secs => $7))",
                pid, sid, "qc1 ovt %d" % i, gid, 1 if i == 0 else 2, float(age_s),
                float(polled_s))
    return gid, ps


async def team_group(env, *, age_s, room_s=None, polled_s=None, marker_s=None):
    """An active 2v2 series of age `age_s`; a room issued `room_s` ago; queue
    rows polled `polled_s` ago (none when None); a DC deferral marker filed
    `marker_s` ago (none when None)."""
    ps = await people(env, 4, "team")
    gid = cf_asm.fixture_uuid("qc1-team", env.serial)
    await env.conn.execute(
        "INSERT INTO team_series (id, t1a_id, t1b_id, t2a_id, t2b_id, status, created_at,"
        "  room_issued_at, spawn_confirmations)"
        " VALUES ($1, $2, $3, $4, $5, 'active', clock_timestamp() - make_interval(secs => $6),"
        "         CASE WHEN $7::float8 IS NULL THEN NULL"
        "              ELSE clock_timestamp() - make_interval(secs => $7::float8) END, 0)",
        gid, ps[0][0], ps[1][0], ps[2][0], ps[3][0], float(age_s),
        None if room_s is None else float(room_s))
    if marker_s is not None:
        await env.conn.execute(
            "UPDATE team_series SET dc_fallback_at = clock_timestamp() - make_interval(secs => $2),"
            "  dc_fallback_player_id = $3 WHERE id = $1", gid, float(marker_s), ps[0][0])
    if polled_s is not None:
        for i, (pid, sid) in enumerate(ps):
            await env.conn.execute(
                "INSERT INTO team_queue (player_id, steam_id, display_name, status, series_id,"
                "  team_assigned, matched_at, last_polled)"
                " VALUES ($1, $2, $3, 'matched', $4, $5,"
                "         clock_timestamp() - make_interval(secs => $6),"
                "         clock_timestamp() - make_interval(secs => $7))",
                pid, sid, "qc1 team %d" % i, gid, 1 if i < 2 else 2, float(age_s),
                float(polled_s))
    return gid, ps


async def row(env, kind, gid):
    r = await env.conn.fetchrow(
        "SELECT status, invalidation_reason FROM %s WHERE id = $1" % _TABLES[kind], gid)
    return tuple(r) if r is not None else None


# -- the rule itself, evaluated by PostgreSQL ---------------------------------

async def _held_now(env, lob, sql=None):
    return await env.conn.fetchval(
        "SELECT " + (sql or main._QCLOSE_HELD_FFA) + " FROM ffa_lobbies WHERE id = $1", lob.lid)


def test_pg_the_ffa_rule_at_its_edges(monkeypatch):
    """D2 in PostgreSQL's own arithmetic: equal-to-anchor is not held and one
    second after is; W and C at their edges (5 players at first-to-5, and 10
    at first-to-10); no stored time holds nothing."""
    async def body(env):
        lob = await env.lobby(5, t=7200.0)
        await env.set_lobby(lob, player_count=5, score_target=5)
        assert await _held_now(env, lob) is False                     # nothing stored
        # W = 90 min
        await stamp(env, "ffa", lob.lid, 90 * 60 + 30)
        assert await _held_now(env, lob) is False
        await stamp(env, "ffa", lob.lid, 90 * 60 - 60)
        assert await _held_now(env, lob) is True
        # the anchor: a recorded game ending at X
        x = await env.conn.fetchval("SELECT clock_timestamp() - make_interval(secs => 600)")
        await env.conn.execute(
            "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, ended_at)"
            " VALUES ($1, $2, $3, 5, $4)",
            cf_asm.fixture_uuid("qc1-match", 1), lob.lid, "ffa_qc1_edge_r1", x)
        await env.conn.execute("UPDATE ffa_lobbies SET last_in_match_at = $2 WHERE id = $1",
                               lob.lid, x)
        assert await _held_now(env, lob) is False                     # equal to the anchor
        await env.conn.execute(
            "UPDATE ffa_lobbies SET last_in_match_at = CAST($2 AS timestamptz) + make_interval(secs => 1)"
            " WHERE id = $1", lob.lid, x)
        assert await _held_now(env, lob) is True
        # C = 3 h
        old = await env.lobby(5, t=3 * 3600 + 60.0)
        await stamp(env, "ffa", old.lid, 60)
        assert await _held_now(env, old) is False
        young = await env.lobby(5, t=3 * 3600 - 120.0)
        await stamp(env, "ffa", young.lid, 60)
        assert await _held_now(env, young) is True
        # 10 players at first-to-10: W = 300 min, C = 360 min
        big = await env.lobby(5, t=330 * 60.0)
        await env.set_lobby(big, player_count=10, score_target=10)
        await stamp(env, "ffa", big.lid, 299 * 60)
        assert await _held_now(env, big) is True
        await stamp(env, "ffa", big.lid, 300 * 60 + 30)
        assert await _held_now(env, big) is False
    run(monkeypatch, body)


# -- FFA: the janitor's three closers ----------------------------------------

async def _three_janitor_lobbies(env, held):
    dead = await env.lobby(5, t=1900.0)
    await age_queue(env, dead, polled_s=1200)
    disp = await env.lobby(5, t=3700.0)
    quiet = await env.lobby(5, t=600.0)
    if held:
        for lob in (dead, disp, quiet):
            await stamp(env, "ffa", lob.lid, 120)
    return dead, disp, quiet


def test_pg_ffa_janitor_dead_lock_dispersed_and_quiet_keep_a_held_lobby(monkeypatch):
    async def body(env):
        held = await _three_janitor_lobbies(env, True)
        free = await _three_janitor_lobbies(env, False)
        await tick(env, main.queue_cleanup_loop)
        for lob in held:
            r = await env.lobby_row(lob)
            assert (r["status"], r["dissolve_path"]) == ("active", None), r["status"]
        dead, disp, quiet = free
        r = await env.lobby_row(dead)
        assert (r["status"], r["dissolve_path"]) == ("canceled", "janitor_dead_lock")
        r = await env.lobby_row(disp)
        assert (r["status"], r["dissolve_path"]) == ("completed", "dispersed_close")
        r = await env.lobby_row(quiet)
        assert (r["status"], r["dissolve_path"]) == ("completed", "quiet_close")
    run(monkeypatch, body)


def test_pg_ffa_janitor_without_the_hold_mutant_is_red(monkeypatch):
    """Control: the product keeps the held lobbies (the test above). The
    mutant, every FFA closer of the loop with its hold replaced by a false
    comparison (_NO_HOLD; the loop's three closers), closes all three."""
    async def body(env):
        held = await _three_janitor_lobbies(env, True)
        await tick(env, held_mutant(main.queue_cleanup_loop, "_QCLOSE_HELD_FFA", 3))
        statuses = [(await env.lobby_row(lob))["status"] for lob in held]
        print("RED ffa-janitor-without-hold", statuses)
        assert statuses == ["canceled", "completed", "completed"], statuses
    run(monkeypatch, body)


async def _quiet_with_wager(env, held):
    lob = await env.lobby(5, t=600.0)
    bid, _ = await env.bettor()
    await env.wager(lob, bid, lob.pids[0])
    if held:
        await stamp(env, "ffa", lob.lid, 120)
    return lob


def test_pg_reconcile_follows_only_a_returned_row(monkeypatch):
    """A held quiet lobby keeps its wager unsettled; the unheld one closes and
    its wager is refunded as today."""
    async def body(env):
        held = await _quiet_with_wager(env, True)
        free = await _quiet_with_wager(env, False)
        await tick(env, main.queue_cleanup_loop)
        assert (await env.lobby_row(held))["status"] == "active"
        assert all(b["settled_at"] is None for b in await env.bets(held))
        assert await env.refunds(held) == 0
        assert (await env.lobby_row(free))["status"] == "completed"
        assert all(b["settled_at"] is not None for b in await env.bets(free))
    run(monkeypatch, body)


def test_pg_reconcile_without_the_returned_row_gate_mutant_is_red(monkeypatch):
    """The mutant drops the quiet close's `no row -> continue`: the lobby
    stays active (the UPDATE still holds) but its wager is settled under it."""
    async def body(env):
        held = await _quiet_with_wager(env, True)
        await tick(env, mutant(main.queue_cleanup_loop, "if _qc_quiet is None:", "if False:"))
        assert (await env.lobby_row(held))["status"] == "active"
        settled = [b["settled_at"] is not None for b in await env.bets(held)]
        print("RED reconcile-gate", settled)
        assert settled == [True], settled
    run(monkeypatch, body)


# -- FFA: the poll's dead lock, the leave's dissolve and the all-but-one close --

def test_pg_ffa_poll_dead_lock_keeps_a_held_lobby(monkeypatch):
    async def body(env):
        lob = await env.lobby(5, gated=False, t=700.0)
        await age_queue(env, lob, matched_s=700)
        await stamp(env, "ffa", lob.lid, 60)
        await env.poll(lob, 0)
        r = await env.lobby_row(lob)
        assert (r["status"], r["dissolve_path"]) == ("active", None), r["status"]
        q = await env.queue_row(lob, 1)
        assert q is not None and q["series_id"] == lob.lid, q
        assert await env.lease(lob, 1) is not None
        # control: the same lobby without a stored time
        lob = await env.lobby(5, gated=False, t=700.0)
        await age_queue(env, lob, matched_s=700)
        await env.poll(lob, 0)
        r = await env.lobby_row(lob)
        assert (r["status"], r["dissolve_path"]) == ("canceled", "poll_dead_lock")
        q = await env.queue_row(lob, 1)
        assert q is not None and q["status"] == "searching", q
    run(monkeypatch, body)


def test_pg_ffa_leave_does_not_dissolve_a_held_lobby(monkeypatch):
    async def body(env):
        lob = await env.lobby(5, gated=False, t=25.0)
        await stamp(env, "ffa", lob.lid, 10)
        a = await env.leave(lob, 4)
        assert a.status == 200, a
        r = await env.lobby_row(lob)
        assert (r["status"], r["dissolve_path"]) == ("active", None), r["status"]
        assert await env.queue_row(lob, 4) is None                     # the leaver is freed
        assert (await env.queue_row(lob, 0))["series_id"] == lob.lid  # the rest are not
        lob = await env.lobby(5, gated=False, t=25.0)
        await env.leave(lob, 4)
        r = await env.lobby_row(lob)
        assert (r["status"], r["dissolve_path"]) == ("canceled", "leave_dissolve")
    run(monkeypatch, body)


def test_pg_ffa_all_but_one_leave_does_not_complete_a_held_lobby(monkeypatch):
    async def body(env):
        lob = await env.lobby(3, gated=False, t=100.0, games_played=1)
        await stamp(env, "ffa", lob.lid, 30)
        await env.leave(lob, 1)
        await env.leave(lob, 2)
        assert (await env.lobby_row(lob))["status"] == "active"
        lob = await env.lobby(3, gated=False, t=100.0, games_played=1)
        await env.leave(lob, 1)
        await env.leave(lob, 2)
        assert (await env.lobby_row(lob))["status"] == "completed"
    run(monkeypatch, body)


# -- 1v2 -----------------------------------------------------------------------

def test_pg_1v2_janitor_dead_lock_keeps_a_held_series(monkeypatch):
    async def body(env):
        held, _ = await ovt_group(env, age_s=2400, polled_s=1200)
        await stamp(env, "ovt", held, 300)
        free, _ = await ovt_group(env, age_s=2400, polled_s=1200)
        await tick(env, main.queue_cleanup_loop)
        assert await row(env, "ovt", held) == ("active", None)
        assert await row(env, "ovt", free) == ("canceled", "janitor_dead_lock")
    run(monkeypatch, body)


async def _ovt_leave(env, sid):
    async def go():
        async with env.sm() as db:
            return await main.ovt_queue_leave(None, steam_id=sid, cause="",
                                              expected_series_id=None, db=db)
    return await env._call(go)


def test_pg_1v2_leave_does_not_dissolve_a_held_series(monkeypatch):
    async def body(env):
        held, ps = await ovt_group(env, age_s=300)
        await stamp(env, "ovt", held, 30)
        a = await _ovt_leave(env, ps[1][1])
        assert a.status == 200, a
        assert await row(env, "ovt", held) == ("active", None)
        left = await env.conn.fetch("SELECT player_id, series_id, status FROM ovt_queue"
                                    " WHERE series_id = $1 ORDER BY player_id", held)
        assert sorted(r["player_id"] for r in left) == sorted([ps[0][0], ps[2][0]])
        free, ps = await ovt_group(env, age_s=300)
        await _ovt_leave(env, ps[1][1])
        assert await row(env, "ovt", free) == ("canceled", "assembly_timeout")
    run(monkeypatch, body)


# -- 2v2 -----------------------------------------------------------------------

def test_pg_2v2_stale_queue_rows_keep_a_held_series(monkeypatch):
    async def body(env):
        held, _ = await team_group(env, age_s=600, room_s=500, polled_s=120)
        await stamp(env, "team", held, 60)
        free, _ = await team_group(env, age_s=600, room_s=500, polled_s=120)
        await tick(env, main.team_queue_cleanup_loop)
        assert await row(env, "team", held) == ("active", None)
        assert await row(env, "team", free) == ("cancelled", "stale_queue_rows")
    run(monkeypatch, body)


def test_pg_2v2_rowless_husk_keeps_a_held_series(monkeypatch):
    async def body(env):
        held, _ = await team_group(env, age_s=7200, room_s=7200)
        await stamp(env, "team", held, 300)
        free, _ = await team_group(env, age_s=7200, room_s=7200)
        await tick(env, main.team_queue_cleanup_loop)
        assert await row(env, "team", held) == ("active", None)
        assert await row(env, "team", free) == ("cancelled", "rowless_husk")
    run(monkeypatch, body)


def test_pg_2v2_husk_veto_yields_at_c(monkeypatch):
    """The husk's in-memory veto gains C: past 3 h a positive in-memory
    claim no longer keeps the series; under it, it still does."""
    async def body(env):
        past, _ = await team_group(env, age_s=3 * 3600 + 60, room_s=3 * 3600 + 60)
        under, _ = await team_group(env, age_s=3 * 3600 - 120, room_s=3 * 3600 - 120)
        for gid in (past, under):
            env.mp.setitem(main._in_match_seen, str(gid), env.mono)
            await stamp(env, "team", gid, 60)
        await tick(env, main.team_queue_cleanup_loop)
        assert await row(env, "team", past) == ("cancelled", "rowless_husk")
        assert await row(env, "team", under) == ("active", None)
    run(monkeypatch, body)


async def _state(env, gid):
    async def go():
        async with env.sm() as db:
            return await main.team_series_state(str(gid), db=db)
    return await env._call(go)


def test_pg_2v2_assembly_timeout_keeps_a_held_series(monkeypatch):
    async def body(env):
        held, _ = await team_group(env, age_s=400, room_s=300)
        await stamp(env, "team", held, 60)
        a = await _state(env, held)
        assert a.status == 200 and a["status"] != "canceled", a
        assert await row(env, "team", held) == ("active", None)
        free, _ = await team_group(env, age_s=400, room_s=300)
        a = await _state(env, free)
        assert a["status"] == "canceled" and a["reason"] == "assembly_timeout", a
        assert await row(env, "team", free) == ("canceled", "assembly_timeout")
    run(monkeypatch, body)


async def _dc_sweep(env):
    async def go():
        async with env.sm() as db:
            return await main._team_dc_fallback_sweep_once(db)
    return await env._call(go)


def test_pg_2v2_dc_settle_keeps_a_series_pinged_after_its_marker(monkeypatch):
    async def body(env):
        held, _ = await team_group(env, age_s=1800, room_s=1700, marker_s=600)
        await stamp(env, "team", held, 60)                 # after the marker
        before, _ = await team_group(env, age_s=1800, room_s=1700, marker_s=600)
        await stamp(env, "team", before, 700)              # before the marker
        a = await _dc_sweep(env)
        assert a.status == 200 and a.body == 1, a
        assert (await row(env, "team", held))[0] == "active"
        assert (await row(env, "team", before))[0] == "dc_incomplete"
    run(monkeypatch, body)


async def _team_leave(env, sid):
    async def go():
        async with env.sm() as db:
            return await main.team_queue_leave(None, steam_id=sid, expected_series_id=None,
                                               db=db)
    return await env._call(go)


def test_pg_2v2_leave_does_not_dissolve_a_held_series(monkeypatch):
    async def body(env):
        held, ps = await team_group(env, age_s=300, room_s=200, polled_s=5)
        await stamp(env, "team", held, 30)
        a = await _team_leave(env, ps[3][1])
        assert a.status == 200, a
        assert await row(env, "team", held) == ("active", None)
        kept = await env.conn.fetchval(
            "SELECT count(*) FROM team_queue WHERE series_id = $1", held)
        assert kept == 3, kept
        free, ps = await team_group(env, age_s=300, room_s=200, polled_s=5)
        await _team_leave(env, ps[3][1])
        assert await row(env, "team", free) == ("cancelled", "pre_match_leaver")
    run(monkeypatch, body)


# -- 1v1 ------------------------------------------------------------------------

async def ranked_with_bet(env, *, age_s, points_s=None, gid=None):
    (p1, _), (p2, _), (bettor, _) = await people(env, 3, "ranked")
    gid = gid or cf_asm.fixture_uuid("qc1-ranked", env.serial)
    await env.conn.execute(
        "INSERT INTO ranked_series (id, player1_id, player2_id, p1_series_wins, p2_series_wins,"
        "  status, created_at, live_p1_points, live_p2_points, is_tournament, is_private,"
        "  live_points_at)"
        " VALUES ($1, $2, $3, 0, 0, 'active', clock_timestamp() - make_interval(secs => $4),"
        "         0, 0, FALSE, FALSE,"
        "         CASE WHEN $5::float8 IS NULL THEN NULL"
        "              ELSE clock_timestamp() - make_interval(secs => $5::float8) END)",
        gid, p1, p2, float(age_s), None if points_s is None else float(points_s))
    await env.conn.execute("UPDATE players SET gold_earned = 1000, gold_spent = 100 WHERE id = $1",
                           bettor)
    await env.conn.execute(
        "INSERT INTO bets (player_id, series_id, bet_on_player_id, amount, odds_multiplier,"
        "  created_at) VALUES ($1, $2, $3, 100, 2.0, clock_timestamp())", bettor, gid, p1)
    return gid


async def _prune(env, fn=None):
    async def go():
        async with env.sm() as db:
            return await (fn or main._prune_stale_series)(db)
    return await env._call(go)


async def _ranked_state(env, gid):
    st = await env.conn.fetchval("SELECT status FROM ranked_series WHERE id = $1", gid)
    bet = await env.conn.fetchrow("SELECT settled_at, settlement_kind FROM bets"
                                  " WHERE series_id = $1", gid)
    refunds = await env.conn.fetchval(
        "SELECT count(*) FROM gold_transactions WHERE reason = 'refund_abandoned'"
        "   AND reference_id = $1", str(gid))
    return st, bet["settlement_kind"], refunds


def test_pg_1v1_prune_holds_a_series_with_a_recent_live_points_post(monkeypatch):
    """Held: no abandon and no refund written. Not held (no post, or a post
    older than W): abandoned and refunded as today."""
    async def body(env):
        held = await ranked_with_bet(env, age_s=40 * 60, points_s=120)
        stale = await ranked_with_bet(env, age_s=100 * 60, points_s=95 * 60)
        none = await ranked_with_bet(env, age_s=40 * 60)
        await _prune(env)
        assert await _ranked_state(env, held) == ("active", None, 0)
        assert await _ranked_state(env, stale) == ("abandoned", "refunded", 1)
        assert await _ranked_state(env, none) == ("abandoned", "refunded", 1)
    run(monkeypatch, body)


def test_pg_1v1_prune_without_the_hold_mutant_is_red(monkeypatch):
    async def body(env):
        held = await ranked_with_bet(env, age_s=40 * 60, points_s=120)
        # two uses: mode 1's read orders by it (r1 item 1), its locked re-read
        # filters by it
        await _prune(env, held_mutant(main._prune_stale_series, "_QCLOSE_HELD_RANKED_RS", 2))
        got = await _ranked_state(env, held)
        print("RED prune-without-hold", got)
        assert got == ("abandoned", "refunded", 1), got
    run(monkeypatch, body)


# -- the writer (presence_ping) --------------------------------------------------

async def _ping(env, steam_id, gid, *, seat=None):
    async def own_seat(request, db):
        return seat or steam_id
    env.mp.setattr(main, "_session_seat", own_seat)

    async def go():
        async with env.sm() as db:
            return await main.presence_ping(cf_asm.FakeRequest(), steam_id=steam_id,
                                            in_match=str(gid), db=db)
    return await env._call(go)


def test_pg_the_ping_stores_at_most_once_per_60_s_plus_once_per_new_anchor(monkeypatch):
    async def body(env):
        lob = await env.lobby(5, t=120.0)
        assert await stored(env, "ffa", lob.lid) is None
        a = await _ping(env, lob.sids[0], lob.lid)
        assert a.status == 200, a
        first = await stored(env, "ffa", lob.lid)
        assert first is not None
        for slot in (1, 2):
            await _ping(env, lob.sids[slot], lob.lid)
            assert await stored(env, "ffa", lob.lid) == first     # inside 60 s: no write
        # a recorded game after the stored time is a new anchor: the next
        # ping writes at once
        await env.conn.execute(
            "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, ended_at)"
            " VALUES ($1, $2, $3, 5, clock_timestamp())",
            cf_asm.fixture_uuid("qc1-match", 2), lob.lid, "ffa_qc1_ping_r1")
        await _ping(env, lob.sids[3], lob.lid)
        assert await stored(env, "ffa", lob.lid) > first
        # a stored time older than 60 s is replaced
        await stamp(env, "ffa", lob.lid, 61)
        old = await stored(env, "ffa", lob.lid)
        await _ping(env, lob.sids[4], lob.lid)
        assert await stored(env, "ffa", lob.lid) > old
    run(monkeypatch, body)


def test_pg_a_claim_for_another_seat_stores_nothing(monkeypatch):
    async def body(env):
        lob = await env.lobby(5, t=120.0)
        await _ping(env, lob.sids[0], lob.lid, seat=lob.sids[1])
        assert await stored(env, "ffa", lob.lid) is None
        await _ping(env, lob.sids[0], lob.lid)
        assert await stored(env, "ffa", lob.lid) is not None
    run(monkeypatch, body)


def test_pg_the_2v2_and_1v2_pings_store_too(monkeypatch):
    async def body(env):
        tg, tps = await team_group(env, age_s=600, room_s=500)
        await _ping(env, tps[0][1], tg)
        assert await stored(env, "team", tg) is not None
        og, ops = await ovt_group(env, age_s=600)
        await _ping(env, ops[0][1], og)
        assert await stored(env, "ovt", og) is not None
    run(monkeypatch, body)


# -- the 2v2 writer's DC marker term (the integrator's ask (d), 08:11:04Z) -------
# The 2v2 writer's anchor is GREATEST(the last game, else the room, else the
# creation; dc_fallback_at), so the first ping after a DC deferral is stored
# at once whatever the 60 s throttle says, and the DC settle's hold, which
# needs a stamp later than the marker, reads it. Driven through the writer
# itself, never by setting the stamp.

async def _store(env, gid, fn=None):
    async def go():
        async with env.sm() as db:
            await (fn or main._qclose_store_in_match)(db, "team", gid)
    return await env._call(go)


async def _marker_case(env, *, with_marker, fn=None):
    """A 2v2 series stored once through the writer; then (with_marker) a DC
    deferral marker later than that stamp; then the writer again inside
    60 s. Returns (first stamp, marker, second stamp, the DC settle's hold)."""
    gid, ps = await team_group(env, age_s=1800, room_s=1700)
    await _store(env, gid, fn)
    first = await stored(env, "team", gid)
    assert first is not None
    marker = None
    if with_marker:
        marker = await env.conn.fetchval(
            "UPDATE team_series SET dc_fallback_at = clock_timestamp(), dc_fallback_player_id = $2"
            " WHERE id = $1 RETURNING dc_fallback_at", gid, ps[0][0])
        assert marker > first
    await _store(env, gid, fn)
    second = await stored(env, "team", gid)
    held = await env.conn.fetchval(
        "SELECT " + main._QCLOSE_HELD_TEAM_DC + " FROM team_series WHERE id = $1", gid)
    assert not any("[QCLOSE] in-match stamp failed" in ln for ln in env.lines), env.lines[-5:]
    return first, marker, second, held


def test_pg_the_2v2_writer_stores_at_once_after_a_dc_marker(monkeypatch):
    async def body(env):
        first, marker, second, held = await _marker_case(env, with_marker=True)
        assert second > marker > first, (first, marker, second)
        assert held is True
    run(monkeypatch, body)


def test_pg_the_2v2_writer_without_a_marker_keeps_the_throttle(monkeypatch):
    """Control: no marker (NULL); the second call inside 60 s leaves the
    stamp as it was, and nothing errors on the NULL."""
    async def body(env):
        first, marker, second, held = await _marker_case(env, with_marker=False)
        assert marker is None and second == first, (first, second)
        assert held is False                       # no marker: the DC hold reads nothing
    run(monkeypatch, body)


_MARKER_TERM = re.compile(r",\s*team_series\.dc_fallback_at\)")


def test_pg_the_2v2_writer_without_the_marker_anchor_mutant_is_red(monkeypatch):
    """Mutant: the writer's anchor without team_series.dc_fallback_at (the
    GREATEST keeps its first argument alone). The case is red (the stamp
    stays before the marker, the DC hold reads false); the control is green
    on the same mutant."""
    sql, n = _MARKER_TERM.subn(")", main._QCLOSE_STAMP_TEAM_SQL)
    assert n == 1, n                               # the replaced fragment stood exactly once
    assert "dc_fallback_at" not in sql

    async def body(env):
        fn = mutant(main._qclose_store_in_match, _QCLOSE_STAMP_TEAM_SQL=sql)
        first, marker, second, held = await _marker_case(env, with_marker=True, fn=fn)
        print("RED writer-without-marker-anchor", first, marker, second, held)
        assert second == first and held is False, (first, marker, second, held)
        first, marker, second, held = await _marker_case(env, with_marker=False, fn=fn)
        assert marker is None and second == first and held is False    # control green
    run(monkeypatch, body)


def test_pg_a_failed_store_does_not_fail_the_ping(monkeypatch):
    """B4: the stored write fails (its statement names a column that does not
    exist); the ping still answers 200, logs one line, and the lease renewal
    after it still commits."""
    async def body(env):
        lob = await env.lobby(5, t=120.0)
        env.mp.setattr(main, "_QCLOSE_STAMP_FFA_SQL",
                       "UPDATE ffa_lobbies SET qc1_no_such_column = clock_timestamp()"
                       " WHERE id = CAST(:gid AS uuid)")
        before = (await env.lease(lob, 0))["renewed_at"]
        a = await _ping(env, lob.sids[0], lob.lid)
        assert a.status == 200, a
        assert await stored(env, "ffa", lob.lid) is None
        assert any("[QCLOSE] in-match stamp failed for ffa" in ln for ln in env.lines), \
            env.lines[-5:]
        after = (await env.lease(lob, 0))["renewed_at"]
        assert after is not None and (before is None or after > before), (before, after)
    run(monkeypatch, body)


# -- lock order: a stamp and a close serialize on the row ------------------------

def test_pg_a_close_waiting_on_a_stamp_sees_it(monkeypatch):
    """A second session holds the writer's UPDATE open on a dead-lock
    candidate; the janitor's close waits for the row, then re-reads it with
    the stamp committed and returns no row. Control: the same wait on a plain
    row lock with no stamp, and the close proceeds."""
    async def body(env):
        for with_stamp in (True, False):
            lob = await env.lobby(5, t=1900.0)
            await age_queue(env, lob, polled_s=1200)
            conn = await cf_pg.harness.connect_bound(env.c.dsn, env.c.schema)
            tr = conn.transaction()
            await tr.start()
            if with_stamp:
                await conn.execute(
                    "UPDATE ffa_lobbies SET last_in_match_at = clock_timestamp()"
                    " WHERE id = $1", lob.lid)
            else:
                await conn.execute("SELECT 1 FROM ffa_lobbies WHERE id = $1 FOR NO KEY UPDATE",
                                   lob.lid)
            bpid = await conn.fetchval("SELECT pg_backend_pid()")
            try:
                task = asyncio.ensure_future(tick(env, main.queue_cleanup_loop))
                waited = 0
                for _ in range(400):
                    waited = await env.conn.fetchval(
                        "SELECT count(*) FROM pg_stat_activity"
                        " WHERE $1 = ANY(pg_blocking_pids(pid))", bpid)
                    if waited:
                        break
                    await asyncio.sleep(0.02)
                assert waited >= 1 and not task.done(), ("the close waits", waited)
            finally:
                await tr.commit()
                await conn.close()
            await task
            r = await env.lobby_row(lob)
            want = ("active", None) if with_stamp else ("canceled", "janitor_dead_lock")
            assert (r["status"], r["dissolve_path"]) == want, (with_stamp, r["status"])
    run(monkeypatch, body)


# -- r1: a held group takes no place ahead of an unheld one in a capped read --
#
# Each of the three capped reads that feed a held closer (the 2v2 rowless
# husk, LIMIT 10; the 2v2 DC due read, LIMIT 20; the 1v1 prune's mode 1,
# LIMIT 50) gets a full LIMIT of HELD rows and ONE unheld row. The unheld row
# is inserted LAST, with the largest id and the newest created_at that still
# qualifies, and every held row carries its stored time from its own INSERT
# (a later UPDATE would move it in the heap). So without the ORDER BY term a
# natural scan, and an order by id alone, both return the held rows and leave
# the unheld one out: the mutant's red does not depend on the plan. Each
# mutant runs three times (its `attempt` parameter).

def _ordered_id(n):
    """Invented ids that sort in insertion order."""
    return uuid.UUID("00000000-0000-4000-8000-%012x" % (0x437000 + n))


def _when(bind):
    """SQL for the time `bind` seconds before now; NULL when the bind is."""
    return ("CASE WHEN %s::float8 IS NULL THEN NULL"
            " ELSE clock_timestamp() - make_interval(secs => %s::float8) END" % (bind, bind))


async def team_row(env, n, *, age_s, room_s, held_s=None, marker_s=None):
    """One active 2v2 series with id _ordered_id(n). Its stored time
    (`held_s` ago) and its DC marker (`marker_s` ago, filed for its first
    player) are written by its INSERT."""
    ps = await people(env, 4, "cap")
    gid = _ordered_id(n)
    await env.conn.execute(
        "INSERT INTO team_series (id, t1a_id, t1b_id, t2a_id, t2b_id, status, created_at,"
        "  room_issued_at, spawn_confirmations, last_in_match_at, dc_fallback_at,"
        "  dc_fallback_player_id)"
        # $2 stands twice (t1a_id and the DC marker's player, both UUID
        # columns): each position carries the cast, so the statement gives
        # the parameter one type; $8 and $9 carry ::float8 at every position.
        " VALUES ($1, CAST($2 AS uuid), $3, $4, $5, 'active',"
        "         clock_timestamp() - make_interval(secs => $6),"
        "         clock_timestamp() - make_interval(secs => $7), 0, "
        + _when("$8") + ", " + _when("$9") + ","
        "         CASE WHEN $9::float8 IS NULL THEN NULL ELSE CAST($2 AS uuid) END)",
        gid, ps[0][0], ps[1][0], ps[2][0], ps[3][0], float(age_s), float(room_s),
        None if held_s is None else float(held_s),
        None if marker_s is None else float(marker_s))
    return gid


async def _team_bet(env, gid):
    """One unsettled 100-gold stake on team 1 of series `gid`."""
    ((bettor, _),) = await people(env, 1, "cap bettor")
    await env.conn.execute("UPDATE players SET gold_earned = 1000, gold_spent = 100 WHERE id = $1",
                           bettor)
    await env.conn.execute(
        "INSERT INTO team_bets (player_id, team_series_id, bet_on_team, amount, odds_multiplier)"
        " VALUES ($1, $2, 1, 100, 2.0)", bettor, gid)


async def _team_bet_settled(env, gid):
    return await env.conn.fetchval(
        "SELECT bool_and(settled_at IS NOT NULL) FROM team_bets WHERE team_series_id = $1", gid)


async def _husk_set(env):
    held = [await team_row(env, i, age_s=7200, room_s=7200, held_s=300) for i in range(10)]
    free = await team_row(env, 99, age_s=3700, room_s=3700)
    await _team_bet(env, free)
    return held, free


def test_pg_the_husk_read_takes_an_unheld_husk_past_a_full_limit_of_held_ones(monkeypatch):
    async def body(env):
        held, free = await _husk_set(env)
        await tick(env, main.team_queue_cleanup_loop)
        assert await row(env, "team", free) == ("cancelled", "rowless_husk")
        assert await _team_bet_settled(env, free) is True
        for gid in held:
            assert await row(env, "team", gid) == ("active", None), gid
    run(monkeypatch, body)


_HUSK_ORDER = 'ORDER BY """ + _QCLOSE_HELD_TEAM_TS + """, ts.id'


@pytest.mark.parametrize("attempt", [1, 2, 3])
def test_pg_the_husk_read_without_its_order_term_mutant_is_red(monkeypatch, attempt):
    async def body(env):
        held, free = await _husk_set(env)
        await tick(env, mutant(main.team_queue_cleanup_loop, _HUSK_ORDER, "ORDER BY ts.id"))
        got = await row(env, "team", free)
        print("RED husk-order", attempt, got)
        assert got == ("active", None), got
        assert await _team_bet_settled(env, free) is False
    run(monkeypatch, body)


async def _dc_set(env):
    held = [await team_row(env, i, age_s=1800, room_s=1700, held_s=60, marker_s=600)
            for i in range(20)]
    free = await team_row(env, 99, age_s=1700, room_s=1600, marker_s=600)
    return held, free


async def _dc_sweep_with(env, fn):
    async def go():
        async with env.sm() as db:
            return await fn(db)
    return await env._call(go)


def test_pg_the_dc_due_read_takes_an_unheld_series_past_a_full_limit_of_held_ones(monkeypatch):
    async def body(env):
        held, free = await _dc_set(env)
        a = await _dc_sweep_with(env, main._team_dc_fallback_sweep_once)
        assert a.status == 200 and a.body == 1, a
        assert (await row(env, "team", free))[0] == "dc_incomplete"
        for gid in held:
            assert (await row(env, "team", gid))[0] == "active", gid
    run(monkeypatch, body)


_DC_ORDER = ("ORDER BY COALESCE(ts.last_in_match_at > ts.dc_fallback_at AND ts.last_in_match_at"
             " > clock_timestamp() - make_interval(mins => 90) AND ts.created_at"
             " > clock_timestamp() - make_interval(mins => 180), FALSE), ts.id")


@pytest.mark.parametrize("attempt", [1, 2, 3])
def test_pg_the_dc_due_read_without_its_order_term_mutant_is_red(monkeypatch, attempt):
    async def body(env):
        held, free = await _dc_set(env)
        fn = mutant(main._team_dc_fallback_sweep_once, _DC_ORDER, "ORDER BY ts.id")
        a = await _dc_sweep_with(env, fn)
        got = (await row(env, "team", free))[0]
        print("RED dc-order", attempt, a.body, got)
        assert a.status == 200 and a.body == 0, a
        assert got == "active", got
    run(monkeypatch, body)


async def _prune_set(env):
    held = [await ranked_with_bet(env, age_s=40 * 60, points_s=120, gid=_ordered_id(i))
            for i in range(50)]
    free = await ranked_with_bet(env, age_s=31 * 60, gid=_ordered_id(99))
    return held, free


def test_pg_the_prune_read_takes_an_unheld_series_past_a_full_limit_of_held_ones(monkeypatch):
    async def body(env):
        held, free = await _prune_set(env)
        await _prune(env)
        assert await _ranked_state(env, free) == ("abandoned", "refunded", 1)
        for gid in held:
            assert await _ranked_state(env, gid) == ("active", None, 0), gid
    run(monkeypatch, body)


_PRUNE_ORDER = '"ORDER BY " + _QCLOSE_HELD_RANKED_RS + ", rs.id "'


@pytest.mark.parametrize("attempt", [1, 2, 3])
def test_pg_the_prune_read_without_its_order_term_mutant_is_red(monkeypatch, attempt):
    async def body(env):
        held, free = await _prune_set(env)
        await _prune(env, mutant(main._prune_stale_series, _PRUNE_ORDER, '"ORDER BY rs.id "'))
        got = await _ranked_state(env, free)
        print("RED prune-order", attempt, got)
        assert got == ("active", None, 0), got
    run(monkeypatch, body)
