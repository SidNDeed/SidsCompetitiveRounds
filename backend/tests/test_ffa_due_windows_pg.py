"""The janitor's pass over the due report windows of FFA lobbies (RANKED 136):
a window that does not settle keeps no later one from being looked at. Against
a local PostgreSQL through cf_pg (CF_TEST_PG_DSN), with the lobbies, reports
and janitor tick of test_ffa_report_journal_pg.py.

The windows nobody can settle hold one report each of a continuous seat ('c')
whose kept body is no report ('{}'): it is chosen, cannot be read, and stays
held. A window whose reports are all of a class that never counts ('u') stands
in no list at all (test_game_points_ffa_pg.py).
"""
import datetime as _dt
import os
import sys
import uuid

import pytest
from sqlalchemy.exc import DBAPIError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import main  # noqa: E402
import test_ffa_assembly_pg as A  # noqa: E402
import test_ffa_report_journal_pg as J  # noqa: E402


async def _stuck(env, count):
    """`count` windows of one lobby, games 2 and up, due for a day and more, the
    oldest first; the one report in each cannot be read, so none settles."""
    lob = await J._lobby(env)
    await env.conn.execute(
        "INSERT INTO ffa_report_windows (lobby_id, game, opened_at, settle_after)"
        " SELECT $1::uuid, g, now() - interval '3 days', now() - interval '2 days' + make_interval(secs => g)"
        "   FROM generate_series(2, $2::int + 1) g", lob.lid, count)
    await env.conn.execute(
        "INSERT INTO ffa_report_journal (lobby_id, game, reporter_id, cls, received_at, payload)"
        " SELECT $1::uuid, g, $2::uuid, 'c', now() - interval '3 days', '{}'::jsonb"
        "   FROM generate_series(2, $3::int + 1) g", lob.lid, lob.pids[0], count)
    return lob


async def _untouched(env, lob, count):
    """No window of `lob` was settled or closed and no report in it changed."""
    assert await env.conn.fetchval(
        "SELECT count(*) FROM ffa_report_windows w JOIN ffa_report_journal j USING (lobby_id, game)"
        " WHERE w.lobby_id = $1 AND w.settled_at IS NULL AND w.settled_cls IS NULL AND j.state = 'held'",
        lob.lid) == count


def _looks(monkeypatch):
    """[(lobby, game)] in the order the windows are looked at."""
    seen, real = [], main._ffa_settle_window

    async def look(db, lid, g):
        seen.append((lid, g))
        return await real(db, lid, g)
    monkeypatch.setattr(main, "_ffa_settle_window", look)
    return seen


async def _pass(env, lobby_id=None):
    async def go():
        async with env.sm() as db:
            return await main._ffa_settle_due_windows(db, lobby_id)
    return (await env._call(go)).body


def test_the_good_window_behind_fifty_that_nobody_can_settle_is_settled(monkeypatch):
    monkeypatch.setattr(main, "_rdm_due_behind", None)

    async def body(env):
        stuck = await _stuck(env, 50)
        good = await J._journaled_r(env)
        await A._janitor_tick(env)
        if not await J._matches(env, good):     # the first pass or the next
            await A._janitor_tick(env)
        m = await J._matches(env, good)
        assert [(r["rep_sid"], r["fallback_cls"]) for r in m] == [(good.sids[2], "r")], m
        await _untouched(env, stuck, 50)
        assert await J._matches(env, stuck) == []
    J.run_env(monkeypatch, body)


def test_a_pass_that_ends_early_goes_on_behind_its_last_window_and_then_in_front(monkeypatch):
    """With no time at all a pass looks at one window. No window comes twice before each came once."""
    monkeypatch.setattr(main, "_rdm_due_behind", None)
    monkeypatch.setattr(main, "RDM_DUE_PASS_S", 0.0)
    seen = _looks(monkeypatch)

    async def body(env):
        stuck = await _stuck(env, 3)
        good = await J._journaled_r(env)
        assert [await _pass(env) for _ in range(4)] == [0, 0, 0, 1]
        assert seen == [(stuck.lid, 2), (stuck.lid, 3), (stuck.lid, 4), (good.lid, 1)], seen
        assert await _pass(env) == 0 and len(seen) == 4, "a window was looked at behind the last one"
        assert await _pass(env) == 0 and seen[4:] == [(stuck.lid, 2)], "the pass did not begin in front again"
        await _untouched(env, stuck, 3)
    J.run_env(monkeypatch, body)


def test_windows_that_fall_due_meanwhile_keep_no_pass_from_the_front(monkeypatch):
    """One more falls due after every pass of one look: the third pass finds the end, the fourth begins in front."""
    monkeypatch.setattr(main, "_rdm_due_behind", None)
    monkeypatch.setattr(main, "RDM_DUE_PASS_S", 0.0)
    seen = _looks(monkeypatch)

    async def body(env):
        stuck = await _stuck(env, 2)
        for game in range(10, 16):
            assert await _pass(env) == 0
            # A pass asks the harness's clock, which stands still until a test moves it: a second goes by on it,
            # and the next window falls due at that moment.
            env.now = env.now + _dt.timedelta(seconds=1)
            await env.conn.execute(
                "INSERT INTO ffa_report_windows (lobby_id, game, opened_at, settle_after)"
                " VALUES ($1::uuid, $2::int, $3::timestamptz - interval '1 hour', $3::timestamptz)",
                stuck.lid, game, env.now)
            await env.conn.execute(
                "INSERT INTO ffa_report_journal (lobby_id, game, reporter_id, cls, received_at, payload)"
                " VALUES ($1::uuid, $2::int, $3::uuid, 'c', now(), '{}'::jsonb)", stuck.lid, game, stuck.pids[0])
        assert seen == [(stuck.lid, g) for g in (2, 3, 2, 3, 10)], seen
        await _untouched(env, stuck, 8)
    J.run_env(monkeypatch, body)


def test_a_look_at_the_list_that_fails_loses_no_place(monkeypatch):
    """The second look at the list fails, after fifty windows: the next pass goes on behind the fiftieth."""
    monkeypatch.setattr(main, "_rdm_due_behind", None)
    seen, good_sql = _looks(monkeypatch), main._RDM_DUE_WINDOWS_SQL

    async def body(env):
        stuck = await _stuck(env, 60)
        bad_sql = good_sql.replace("SELECT w.lobby_id", "SELECT 1 / (CASE WHEN CAST(:at AS timestamptz) IS NULL"
                                   " THEN 1 ELSE 0 END) AS one, w.lobby_id", 1)
        assert bad_sql != good_sql
        monkeypatch.setattr(main, "_RDM_DUE_WINDOWS_SQL", bad_sql)
        with pytest.raises(DBAPIError):
            await _pass(env)
        assert len(seen) == 50, len(seen)
        monkeypatch.setattr(main, "_RDM_DUE_WINDOWS_SQL", good_sql)
        assert await _pass(env) == 0
        assert seen == [(stuck.lid, g) for g in range(2, 62)], len(seen)
        await _untouched(env, stuck, 60)
    J.run_env(monkeypatch, body)


def test_a_first_look_at_the_list_that_fails_keeps_the_time_of_its_pass(monkeypatch):
    """The first look fails and a window falls due before the next pass. That pass asks with the time of the
    failed one and finds the end; the window comes with the pass behind it. Red before the change: at once."""
    monkeypatch.setattr(main, "_rdm_due_behind", None)
    seen, good_sql = _looks(monkeypatch), main._RDM_DUE_WINDOWS_SQL

    async def body(env):
        stuck = await _stuck(env, 2)
        bad_sql = good_sql.replace("SELECT w.lobby_id", "SELECT 1 / (CASE WHEN CAST(:at AS timestamptz) IS NULL"
                                   " THEN 0 ELSE 1 END) AS one, w.lobby_id", 1)
        assert bad_sql != good_sql
        monkeypatch.setattr(main, "_RDM_DUE_WINDOWS_SQL", bad_sql)
        with pytest.raises(DBAPIError):
            await _pass(env)
        assert seen == []
        monkeypatch.setattr(main, "_RDM_DUE_WINDOWS_SQL", good_sql)
        # A second goes by on the harness's clock, the one a pass asks, and the window falls due at that moment.
        env.now = env.now + _dt.timedelta(seconds=1)
        await env.conn.execute(
            "INSERT INTO ffa_report_windows (lobby_id, game, opened_at, settle_after)"
            " VALUES ($1::uuid, 10, $2::timestamptz - interval '1 hour', $2::timestamptz)", stuck.lid, env.now)
        await env.conn.execute(
            "INSERT INTO ffa_report_journal (lobby_id, game, reporter_id, cls, received_at, payload)"
            " VALUES ($1::uuid, 10, $2::uuid, 'c', now(), '{}'::jsonb)", stuck.lid, stuck.pids[0])
        assert await _pass(env) == 0
        assert seen == [(stuck.lid, 2), (stuck.lid, 3)], seen
        assert await _pass(env) == 0
        assert seen[2:] == [(stuck.lid, 2), (stuck.lid, 3), (stuck.lid, 10)], seen
        await _untouched(env, stuck, 3)
    J.run_env(monkeypatch, body)


def test_windows_of_one_moment_are_each_looked_at_once(monkeypatch):
    monkeypatch.setattr(main, "_rdm_due_behind", None)
    seen = _looks(monkeypatch)

    async def body(env):
        stuck = await _stuck(env, 120)
        await env.conn.execute("UPDATE ffa_report_windows SET settle_after = opened_at WHERE lobby_id = $1", stuck.lid)
        assert await _pass(env) == 0
        assert seen == [(stuck.lid, g) for g in range(2, 122)], len(seen)
        assert main._rdm_due_behind is None
    J.run_env(monkeypatch, body)


def test_the_look_before_a_report_sees_its_own_lobby_alone_and_moves_no_pass(monkeypatch):
    place = (_dt.datetime(2020, 1, 1, tzinfo=_dt.timezone.utc), uuid.UUID(int=1), 1)
    monkeypatch.setattr(main, "_rdm_due_behind", place)
    monkeypatch.setattr(main, "RDM_DUE_PASS_S", 0.0)
    seen = _looks(monkeypatch)

    async def body(env):
        await _stuck(env, 3)
        own = await _stuck(env, 2)
        assert await _pass(env, own.lid) == 0
        assert seen == [(own.lid, 2), (own.lid, 3)], seen
        assert main._rdm_due_behind == place
    J.run_env(monkeypatch, body)
