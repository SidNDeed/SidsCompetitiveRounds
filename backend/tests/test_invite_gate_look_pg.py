"""An invite's sender without a seat never waits for the lobby, on PostgreSQL.

invite_send holds the sender's players row when it comes to the lobby gates.
Whoever closes a lobby holds the lobby's row and may want that players row, to
give a stake back. _invite_look asks the gates' first two questions without a
lock, so a sender who has no live seat in an open lobby is answered while a
second session holds the lobby row; a member of an open lobby waits for it, as
before, and the gates decide under the lock.

A mutant is _invite_look left out. Needs CF_TEST_PG_DSN, as the other invite
files do (inv_pg). All ids are invented.
"""

import asyncio
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from inv_pg import LOBBY_TABLE, MODES, case, waiting_on  # noqa: E402

import main  # noqa: E402

BOUND = 30                      # seconds: no wait in this file is longer


async def behind_a_held_lobby(env, mode, lid, sender, invitee):
    """The send while a second session holds the lobby's row: (did it wait,
    its answer). The row is let go once the send waits or has answered."""
    side = await env.side()
    await side.execute("BEGIN")
    await side.fetch("SELECT id FROM %s WHERE id = $1 FOR UPDATE" % LOBBY_TABLE[mode], lid)
    task = asyncio.ensure_future(env.send(sender, invitee, mode, lid))
    waited = False
    try:
        for _ in range(200):
            if task.done():
                break
            if await waiting_on(env, side.get_server_pid(), tries=1):
                waited = True
                break
            await asyncio.sleep(0.05)
        assert waited or task.done(), "the send neither waited nor answered"
    finally:
        await side.execute("ROLLBACK")
    return waited, await asyncio.wait_for(task, BOUND)


async def left_out(db, mode, lobby_id, me):
    """The mutant: no look before the lock."""


@pytest.mark.parametrize("mode", MODES)
def test_only_a_member_of_an_open_lobby_waits_for_its_row(monkeypatch, mode):
    async def body(env):
        lid, (h,) = await env.lobby(mode, 1)
        outsider, x, y = await env.players(3)
        before = await env.snapshot()
        waited, ans = await behind_a_held_lobby(env, mode, lid, outsider, x)
        assert (waited, ans.status, ans.body) == (False, 403, "not_in_lobby"), (waited, ans)
        assert await env.snapshot() == before, "a refused send wrote rows"
        waited, ans = await behind_a_held_lobby(env, mode, lid, h, x)      # control
        assert waited and ans.status == 200, (waited, ans)

        await env.conn.execute(
            "UPDATE %s SET status = 'canceled' WHERE id = $1" % LOBBY_TABLE[mode], lid)
        for who in (h, outsider):
            waited, ans = await behind_a_held_lobby(env, mode, lid, who, y)
            assert (waited, ans.status, ans.body) == (False, 409, "lobby_closed"), (waited, ans)

        env.mp.setattr(main, "_invite_look", left_out)
        waited, ans = await behind_a_held_lobby(env, mode, lid, outsider, y)
        print("RED invite-look", mode, waited, ans.status)
        assert (waited, ans.status, ans.body) == (True, 409, "lobby_closed"), (waited, ans)
    case(monkeypatch, body)


def test_a_seat_lost_after_the_look_is_refused_under_the_lock(monkeypatch):
    """The look admits nobody. Seen as a member, the sender waits for the
    lobby's row; the session that holds it ends his seat; the gates' own
    question, under the lock, refuses him."""
    async def body(env):
        lid, (h, s) = await env.lobby("team", 2)
        x = await env.player()
        side = await env.side()
        await side.execute("BEGIN")
        await side.fetch("SELECT id FROM team_lobbies WHERE id = $1 FOR UPDATE", lid)
        task = asyncio.ensure_future(env.send(s, x, "team", lid))
        try:
            assert await waiting_on(env, side.get_server_pid()), "the member did not wait"
            await side.execute("DELETE FROM team_queue WHERE player_id = $1", s.id)
        finally:
            await side.execute("COMMIT")
        ans = await asyncio.wait_for(task, BOUND)
        assert (ans.status, ans.body) == (403, "not_in_lobby"), ans
    case(monkeypatch, body)
