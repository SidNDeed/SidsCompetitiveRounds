"""GROUP-ENDS part 1: a seat the janitor prunes from an open lobby is free.

The janitor drops the queue row of a member whose client stopped polling for
75 seconds. The member's lease on that lobby went on for the rest of its time,
and until then every other mode answered "You're in a live match in another
mode", which was untrue. The lease of a pruned seat now ends in the same
transaction, for the FFA lobbies and for the 2v2 and 1v2 lobbies.

The lobbies are made by the real create and join handlers (inv_pg's Env), the
seat is made stale by its poll time, and one real pass of queue_cleanup_loop
runs. A mutant changes the product and must turn the same check red.

Needs CF_TEST_PG_DSN (cf_pg.require_live_pg fails, not skips, without it).
"""

import asyncio
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import inv_pg as inv  # noqa: E402

import main  # noqa: E402

ELSEWHERE = {"ffa": "team", "team": "ovt", "ovt": "ffa"}


class _StopTick(BaseException):
    """Ends the janitor loop after one pass (the loop catches Exception)."""


async def _tick(env):
    """One pass of queue_cleanup_loop: its first 60 s sleep returns at once,
    its second ends the pass, any other sleep is cut short."""
    import database
    real_sleep = asyncio.sleep
    seen = {"k": 0}

    async def fake_sleep(delay, *a, **k):
        if delay == 60:
            seen["k"] += 1
            if seen["k"] > 1:
                raise _StopTick()
            return None
        return await real_sleep(min(float(delay), 0.05))
    env.mp.setattr(database, "async_session", env.sm)
    env.mp.setattr(main, "IS_REPLICA", False)
    env.mp.setattr(asyncio, "sleep", fake_sleep)
    try:
        await main.queue_cleanup_loop()
    except _StopTick:
        pass
    finally:
        env.mp.setattr(asyncio, "sleep", real_sleep)
    assert seen["k"] == 2, "the loop did not finish one pass"


async def _lease(env, p):
    r = await env.conn.fetchrow(
        "SELECT mode, group_id FROM queue_leases WHERE player_id = $1", p.id)
    return None if r is None else (r["mode"], r["group_id"])


async def _seated(env, mode, p):
    return await env.conn.fetchval(
        "SELECT COUNT(*) FROM %s WHERE player_id = $1" % inv.QUEUE_TABLE[mode], p.id)


async def _broken_line(env, mode):
    """A lobby of `mode` with a host who polls and a guest who does not, and
    a lobby of another mode the guest may go to."""
    lid, (host, guest) = await env.lobby(mode, 2)
    other = ELSEWHERE[mode]
    away, _ps = await env.lobby(other, 1)
    assert await _lease(env, guest) == (mode, lid)
    await env.fresh(mode, lid)
    await env.fresh(other, away)
    await env.stale(mode, guest, lid)
    return lid, host, guest, other, away


async def _free_after_the_prune(env, mode):
    lid, host, guest, other, away = await _broken_line(env, mode)
    await _tick(env)
    assert await _seated(env, mode, guest) == 0
    assert await _seated(env, mode, host) == 1
    assert await _lease(env, host) == (mode, lid), "the seat that stayed keeps its lease"
    assert await env.lobby_status(mode, lid) == "open"
    ans = await env.join(other, guest, away)
    assert ans.status == 200, (mode, ans)
    assert await _lease(env, guest) == (other, away)


@pytest.mark.parametrize("mode", inv.MODES)
def test_pg_a_pruned_seat_can_join_elsewhere(monkeypatch, mode):
    async def body(env):
        await _free_after_the_prune(env, mode)
    inv.case(monkeypatch, body, prefix="ge1")


@pytest.mark.parametrize("mode", inv.MODES)
def test_pg_without_the_release_mutant_is_red(monkeypatch, mode):
    """As the janitor was: the row goes, the lease stays, and the join
    elsewhere is refused."""
    async def body(env):
        calls = []

        async def nothing(db, m, gone):
            calls.append((m, list(gone)))
        env.mp.setattr(main, "_lease_release_pruned", nothing)
        with pytest.raises(AssertionError) as exc:
            await _free_after_the_prune(env, mode)
        assert "409" in str(exc.value), exc.value
        assert [m for m, g in calls if g] == [mode], calls
    inv.case(monkeypatch, body, prefix="ge1m")


async def _moved_on(env):
    """The guest's lease was taken for another group between the last poll
    and the prune: it is not this lobby's to end."""
    lid, _host, guest, _other, _away = await _broken_line(env, "ffa")
    group = uuid.uuid4()
    await env.conn.execute(
        "UPDATE queue_leases SET group_id = $2 WHERE player_id = $1", guest.id, group)
    await _tick(env)
    assert await _seated(env, "ffa", guest) == 0
    return await _lease(env, guest), ("ffa", group)


def test_pg_a_lease_taken_elsewhere_since_stays(monkeypatch):
    async def body(env):
        got, want = await _moved_on(env)
        assert got == want
    inv.case(monkeypatch, body, prefix="ge1f")


def test_pg_without_the_group_fence_mutant_is_red(monkeypatch):
    async def body(env):
        with env.rewriting("ON q.player_id = g.pid AND q.group_id = g.lid",
                           "ON q.player_id = g.pid", where="queue_leases q") as hits:
            got, want = await _moved_on(env)
        assert hits, "the rewrite reached no statement"
        assert got is None and want is not None
    inv.case(monkeypatch, body, prefix="ge1g")


async def _held_lease(env):
    """Another session holds the guest's lease row while the janitor runs."""
    lid, _host, guest, _other, _away = await _broken_line(env, "ffa")
    side = await env.side()
    tx = side.transaction()
    await tx.start()
    try:
        await side.fetchval(
            "SELECT 1 FROM queue_leases WHERE player_id = $1 FOR UPDATE", guest.id)
        await asyncio.wait_for(_tick(env), 60)
    finally:
        await tx.rollback()
    return await _seated(env, "ffa", guest), await _lease(env, guest), ("ffa", lid)


def test_pg_a_held_lease_is_passed_over_and_the_prune_stands(monkeypatch):
    async def body(env):
        seated, lease, was = await _held_lease(env)
        assert seated == 0
        assert lease == was, "it lapses by its own time, as before"
    inv.case(monkeypatch, body, prefix="ge1h")


def test_pg_an_error_in_place_of_the_pass_over_mutant_is_red(monkeypatch):
    """A refusal to wait that raises undoes the whole pass: the prune too."""
    async def body(env):
        with env.rewriting("FOR UPDATE OF q SKIP LOCKED", "FOR UPDATE OF q NOWAIT",
                           where="FROM queue_leases q") as hits:
            seated, _lease_now, _was = await _held_lease(env)
        assert hits, "the rewrite reached no statement"
        assert seated == 1, seated
    inv.case(monkeypatch, body, prefix="ge1n")
