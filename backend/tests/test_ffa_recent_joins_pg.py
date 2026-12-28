"""/ffa/queue/recent-joins lists lobby seats alone, against PostgreSQL.

The Discord bot posts one line for each row of this answer: "opened" or
"joined an FFA lobby" for a row with a lobby id, "is searching for FFA" for a
row without one. A lobby that closes puts its players back to 'searching' with
joined_at set to that moment, so each of them read as a new search.

The mutant is the product's own function with one text changed, compiled in a
copy of main's namespace (test_qclose1_pg.mutant); its test shows the case's
own check failing on it. Needs CF_TEST_PG_DSN, as test_qclose1_pg does. All
ids are invented.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import cf_asm  # noqa: E402
import main  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

_SEATS_ALONE = "           AND q.status = 'lobby' AND l.status = 'open'\n"
_AND_SEARCHES = ("           AND (q.status = 'searching'\n"
                 "                OR (q.status = 'lobby' AND l.status = 'open'))\n")


async def recent(env, fn=None):
    async def go():
        async with env.sm() as db:
            return await (fn or main.ffa_queue_recent_joins)(seconds=20, db=db)
    a = await env._call(go)
    assert a.status == 200, a
    return a


async def host_and_joiner(env):
    """An open lobby: its host sat down 9 s ago, one player joined it 4 s ago.
    Returns (lobby id, host's steam id, joiner's steam id)."""
    (host, hsid), (joiner, jsid) = await q.people(env, 2, "seat")
    lid = cf_asm.fixture_uuid("frj-lobby", hsid)
    await env.conn.execute(
        "INSERT INTO ffa_lobbies (id, status, host_player_id, created_at, player_count, member_ids)"
        " VALUES ($1, 'open', $2, clock_timestamp() - interval '9 seconds', 0, '{}')", lid, host)
    for pid, sid, name, ago in ((host, hsid, "the host", 9), (joiner, jsid, "the joiner", 4)):
        await env.conn.execute(
            "INSERT INTO ffa_queue (player_id, steam_id, display_name, status, series_id,"
            "  joined_at, last_polled)"
            " VALUES ($1, $2, $3, 'lobby', $4, clock_timestamp() - make_interval(secs => $5),"
            "         clock_timestamp())", pid, sid, name, lid, float(ago))
    return lid, hsid, jsid


async def broken_up(env):
    """A locked lobby of three before its first game; one leaves, and the
    leave route puts the other two back to 'searching'. Returns their ids."""
    lob = await env.lobby(3, t=25.0, gated=False)
    assert (await env.leave(lob, 2)).status == 200
    assert (await env.lobby_row(lob))["status"] == "canceled"
    for slot in (0, 1):
        assert (await env.queue_row(lob, slot))["status"] == "searching"
    return lob.sids[:2]


async def the_list(env, fn=None):
    """(the answer, the expected steam ids, the ids of the broken-up two)."""
    freed = await broken_up(env)
    lid, host, joiner = await host_and_joiner(env)
    return await recent(env, fn), lid, [joiner, host], freed


def test_the_players_of_a_closed_lobby_are_not_listed(monkeypatch):
    async def body(env):
        a, _lid, seats, freed = await the_list(env)
        listed = [j["steam_id"] for j in a["joins"]]
        assert not set(listed) & set(freed), ("a closed lobby's player is listed", listed)
        assert listed == seats, listed
    q.run(monkeypatch, body, prefix="cf_frj")


def test_a_hosts_and_a_joiners_row_carry_every_field(monkeypatch):
    """Control, green before and after: the two rows of an open lobby, every
    field written out but the time."""
    async def body(env):
        lid, host, joiner = await host_and_joiner(env)
        a = await recent(env)
        assert set(a.body) == {"joins", "queue_size"}, a
        rows = [dict(j) for j in a["joins"]]
        assert all(isinstance(r.pop("joined_at"), str) for r in rows), a
        same = {"rating": 1500, "discord_display_name": None, "lobby_id": str(lid),
                "lobby_members": 2}
        assert rows == [
            {"display_name": "the joiner", "steam_id": joiner, "is_host": False, **same},
            {"display_name": "the host", "steam_id": host, "is_host": True, **same}], rows
    q.run(monkeypatch, body, prefix="cf_frj")


async def on_a_started_lobby(env, fn=None):
    """What the list says when the two 'lobby' rows stand on a lobby that is
    not open any more (the poll of such a row takes it away)."""
    lid, _host, _joiner = await host_and_joiner(env)
    await env.conn.execute("UPDATE ffa_lobbies SET status = 'active' WHERE id = $1", lid)
    return (await recent(env, fn))["joins"]


def test_a_seat_of_a_lobby_that_is_not_open_is_not_listed(monkeypatch):
    """Control, green before and after."""
    async def body(env):
        assert await on_a_started_lobby(env) == []
    q.run(monkeypatch, body, prefix="cf_frj")


def test_mutant_any_lobbys_seats_listed_is_red(monkeypatch):
    async def body(env):
        fn = q.mutant(main.ffa_queue_recent_joins, _SEATS_ALONE,
                      "           AND q.status = 'lobby'\n", app=_NoApp())
        joins = await on_a_started_lobby(env, fn)
        print("RED any-lobby", len(joins))
        assert len(joins) == 2, joins
    q.run(monkeypatch, body, prefix="cf_frj")


def test_mutant_the_searching_rows_listed_too_is_red(monkeypatch):
    async def body(env):
        fn = q.mutant(main.ffa_queue_recent_joins, _SEATS_ALONE, _AND_SEARCHES,
                      app=_NoApp())
        a, _lid, _seats, freed = await the_list(env, fn)
        listed = [j["steam_id"] for j in a["joins"]]
        print("RED searching-listed", listed)
        assert set(freed) <= set(listed), listed
    q.run(monkeypatch, body, prefix="cf_frj")


class _NoApp:
    """Stands for main.app while a mutant is compiled: its decorator registers
    no second route on the real one."""

    def get(self, *_a, **_k):
        return lambda fn: fn
