"""The FFA poll and a player who sits in another mode by now, against PostgreSQL.

An FFA seat is a live lease of mode 'ffa'. The poll of a locked lobby answers
not_in_queue, and drops the caller's own row, when he has no such lease: also
when his live lease belongs to another mode. Before, any live lease counted,
and he was sent back to the FFA room from his other seat. The lobby, the
others and the other seat are left alone.

A mutant is main._ffa_queue_poll_inner with one text changed, put in its place
in main. Needs CF_TEST_PG_DSN, as test_qclose1_pg does. All ids are invented.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import main  # noqa: E402
import test_ffa_poll_cleanup_pg as fpc  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

OTHER_MODES = ("ranked", "team", "ovt")


async def seated_elsewhere(env, mode):
    """A locked lobby of three whose first player has a live seat of `mode`."""
    lob = await env.lobby(3, t=5.0, gated=False)
    await env.conn.execute("DELETE FROM ffa_assembly_seats WHERE lobby_id = $1", lob.lid)
    for sid in lob.sids:                          # control: three FFA seats
        assert (await fpc.poll_as(env, sid))["status"] == "ready_join"
    assert await env.conn.execute(
        "UPDATE queue_leases SET mode = $2, group_id = gen_random_uuid() WHERE player_id = $1",
        lob.pids[0], mode) == "UPDATE 1"
    return lob


async def rows(env, lob):
    return {r["player_id"] for r in await env.conn.fetch(
        "SELECT player_id FROM ffa_queue WHERE series_id = $1", lob.lid)}


@pytest.mark.parametrize("mode", OTHER_MODES)
def test_a_seat_of_another_mode_is_no_seat_in_the_ffa_lobby(monkeypatch, mode):
    async def body(env):
        lob = await seated_elsewhere(env, mode)
        a = await fpc.poll_as(env, lob.sids[0])
        assert a["status"] == "not_in_queue", a
        assert await rows(env, lob) == set(lob.pids[1:]), "only his own row goes"
        assert (await env.lobby_row(lob))["status"] == "active"
        assert await env.conn.fetchval(
            "SELECT mode FROM queue_leases WHERE player_id = $1 AND expires_at > clock_timestamp()",
            lob.pids[0]) == mode, "his other seat was touched"
        for sid in lob.sids[1:]:
            assert (await fpc.poll_as(env, sid))["status"] == "ready_join"
        assert (await fpc.poll_as(env, lob.sids[0]))["status"] == "not_in_queue"
    q.run(monkeypatch, body)


def test_mutant_that_counts_any_live_lease_is_red(monkeypatch):
    async def body(env):
        lob = await seated_elsewhere(env, "team")
        env.mp.setattr(main, "_ffa_queue_poll_inner", q.mutant(
            main._ffa_queue_poll_inner,
            'await _lease_live_mode(db, me["player_id"]) != "ffa":',
            'await _lease_live_mode(db, me["player_id"]) is None:'))
        a = await fpc.poll_as(env, lob.sids[0])
        print("RED other-seat", a["status"])
        assert a["status"] == "ready_join", a
        assert await rows(env, lob) == set(lob.pids)
    q.run(monkeypatch, body)
