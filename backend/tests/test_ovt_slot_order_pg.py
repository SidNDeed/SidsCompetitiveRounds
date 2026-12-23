"""The slot of a 1v2 seat is one number for the whole series.

The client takes its slot once, from the answer that names the room: 0 for the
solo, 1 and 2 for the duo in the answer's order. It keeps that number as its
player id in the room, and a dropped seat is held under it. The first report
writes the duo into the series row in Steam-id order. So both makers of a 1v2
series, the queue's lock and the lobby's Start, seat the duo in that order:
otherwise the row changes under the clients, and from game 2 on a hold of a
duo seat is refused not_member.

Needs the live test database (cf_pg).
"""

import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import test_match_hold_reports_pg as rep  # noqa: E402

hold_test, main = rep.hold_test, rep.main
CAPS = "ffa_asm1,rjs1"
MAKERS = ["queue", "lobby"]
JOINED = ["low_id_first", "low_id_last"]


async def ok(method, path, steam, body=None):
    r = await rep._call(method, "/api/v1/ovt/" + path, steam, body)
    assert r.status_code == 200, (path, r.status_code, r.text[:300])
    return r.json()


def client_slot(answer, steam):
    """The released client's rule (v1.41.0, ApiClient, the ready_join answer)."""
    if answer["side_assigned"] == 1:
        return 0
    return 1 + [m["steam_id"] for m in answer["duo"]].index(steam)


async def formed(env, maker, joined):
    """Three players through the real routes; the solo joins first. The series
    with each seat at the slot its client takes."""
    solo, *duo = await hold_test.seed_players(env.conn, 3)
    duo.sort(key=lambda p: p[1], reverse=(joined == "low_id_last"))
    ps = [solo, *duo]
    if maker == "queue":
        for _, steam in ps:
            await ok("POST", "queue/join", steam, {"steam_id": steam, "caps": CAPS})
    else:
        lobby = await ok("POST", "lobby/create", solo[1], {"steam_id": solo[1], "caps": CAPS})
        for _, steam in duo:
            await ok("POST", "lobby/join", steam,
                     {"steam_id": steam, "lobby_id": lobby["lobby_id"], "caps": CAPS})
        await ok("POST", "lobby/start", solo[1], {"steam_id": solo[1]})
    seats, answer = {}, None
    for pid, steam in ps:
        answer = await ok("GET", "queue/poll/" + steam, steam)
        assert (answer["status"], answer["hold"]) == ("ready_join", True), answer
        seats[client_slot(answer, steam)] = (pid, steam)
    assert sorted(seats) == [0, 1, 2] and seats[0] == solo, seats
    return hold_test.Series("ovt", uuid.UUID(answer["series_id"]), answer["room_name"],
                            [seats[i] for i in range(3)])


async def stored(env, s):
    return list(await env.conn.fetchrow(
        "SELECT solo_id, duo_a_id, duo_b_id FROM ovt_series WHERE id = $1", s.sid))


async def play_game_1(env, s):
    """Game 1 started, reported by its reporter and recorded; game 2's id."""
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    low = min(range(3), key=lambda i: (len(s.steam(i)), s.steam(i)))
    r = await rep.post_report("ovt", s, low, g1)
    assert r.status_code == 202, r.text
    await env.conn.execute("UPDATE match_report_windows SET settle_after = clock_timestamp()"
                           " - interval '1 second' WHERE room_name = $1", s.room)
    await main._report_window_janitor()
    assert len(await rep.recorded(env, "ovt", s)) == 1
    g2 = await hold_test.game_start(env, s, 0, prev=g1)
    assert g2["seq"] == 2, g2
    return g2["game_id"]


def run(monkeypatch, body):
    async def inside(env):
        rep._mount(env, monkeypatch)
        await body(env)
    hold_test.run_env(monkeypatch, inside, prefix="ovtslot")


@pytest.mark.parametrize("joined", JOINED)
@pytest.mark.parametrize("maker", MAKERS)
def test_the_first_report_leaves_every_seat_where_the_clients_have_it(monkeypatch, maker, joined):
    async def body(env):
        s = await formed(env, maker, joined)
        clients = [s.pid(i) for i in range(3)]
        assert await stored(env, s) == clients
        await play_game_1(env, s)
        assert await stored(env, s) == clients
    run(monkeypatch, body)


@pytest.mark.parametrize("dropped", [0, 1, 2], ids=["solo", "duo_slot_1", "duo_slot_2"])
@pytest.mark.parametrize("game", [1, 2])
@pytest.mark.parametrize("joined", JOINED)
@pytest.mark.parametrize("maker", MAKERS)
def test_a_dropped_seat_is_held_and_claimed_at_its_clients_slot(monkeypatch, maker, joined, game, dropped):
    """Any other slot is refused, the other team's and the mate's; the
    client's own is held, and the claim gives the same slot back."""
    async def body(env):
        s = await formed(env, maker, joined)
        g = await play_game_1(env, s) if game == 2 else (await hold_test.game_start(env, s, 0))["game_id"]
        for i in range(3):
            await hold_test.beat(env, s, i)
        await hold_test.backdate_presence(env, s, dropped, 30)
        opener = (dropped + 1) % 3
        for slot in {0, 1, 2} - {dropped}:
            no = (await hold_test.open_hold(env, s, dropped, opener, g,
                                            slot=slot, team=0 if slot == 0 else 1)).json()
            assert no == {"status": "refused", "reason": "not_member"}, (slot, no)
        held = (await hold_test.open_hold(env, s, dropped, opener, g)).json()
        want = hold_test.seat_of(s, dropped)
        assert (held["status"], held.get("slot"), held.get("team")) == ("opened", *want), held
        back = await hold_test.claim(env, s, dropped, held["hold_id"])
        assert (back["status"], back["slot"], back["team"]) == ("claimed", *want), back
        assert [m["steam_id"] for m in back["roster"]] == [s.steam(i) for i in range(3)], back
    run(monkeypatch, body)
