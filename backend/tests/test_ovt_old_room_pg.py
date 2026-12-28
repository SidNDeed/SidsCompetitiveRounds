"""The 1v2 poll and a player who has no seat there any more, against PostgreSQL.

A 1v2 match locks three queue rows and three leases. The lease is the seat;
the row outlives it (POST /queues/escape deletes the lease alone, and a lease
lapses by itself). The poll of a player whose row is left without a live lease
on that series answers not_in_queue: not the old room. A live held seat
(match_seat_holds) is a seat without a lease, and the two others keep theirs:
all of them still read the room.

A mutant is main._ovt_poll_locked_payload or main._ovt_join_roster with one
text changed, put in its place in main. Needs CF_TEST_PG_DSN, as
test_match_hold_wiring_pg does. All ids are invented.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import test_match_hold_wiring_pg as wiring  # noqa: E402
import main  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

GONE = {"status": "not_in_queue", "queue_count": 0}


async def poll(w, steam):
    return await w.ok("GET", "/api/v1/ovt/queue/poll/%s" % steam, steam, tag="ovt poll")


async def escaped(w, pid, steam, row):
    got = await w.ok("POST", "/api/v1/queues/escape", steam, params={"steam_id": steam}, tag="escape")
    assert got["freed"] is True, got


async def lapsed(w, pid, steam, row):
    assert await w.conn.execute(
        "UPDATE queue_leases SET acquired_at = acquired_at - interval '20 minutes',"
        "       renewed_at = renewed_at - interval '20 minutes',"
        "       expires_at = expires_at - interval '20 minutes'"
        " WHERE player_id = $1", pid) == "UPDATE 1"


async def another_mode(w, pid, steam, row):
    assert await w.conn.execute(
        "UPDATE queue_leases SET mode = 'ffa', group_id = gen_random_uuid()"
        " WHERE player_id = $1", pid) == "UPDATE 1"


async def another_series(w, pid, steam, row):
    assert await w.conn.execute(
        "UPDATE queue_leases SET group_id = gen_random_uuid() WHERE player_id = $1", pid) == "UPDATE 1"


ENDS = {f.__name__: f for f in (escaped, lapsed, another_mode, another_series)}


async def held(w, pid, steam, row, opener):
    """Seat 1 is held for its player: no lease, an open hold of 120 s."""
    await w.conn.execute("DELETE FROM queue_leases WHERE player_id = $1", pid)
    game = await w.conn.fetchval(
        "INSERT INTO match_games (mode, series_id, room_name, seq)"
        " VALUES ('ovt', $1, $2, 1) RETURNING id", row["id"], row["photon_room_id"])
    await w.conn.execute(
        "INSERT INTO match_seat_holds (mode, room_name, series_id, game_id, player_id, n,"
        "        slot, team, opener_player_id, held_anchor_at, held_at, held_until)"
        " VALUES ('ovt', $1, $2, $3, $4, 1, 1, 1, $5, clock_timestamp(),"
        "         clock_timestamp(), clock_timestamp() + make_interval(secs => 120))",
        row["photon_room_id"], row["id"], game, pid, opener)


@pytest.mark.parametrize("how", sorted(ENDS))
def test_a_player_without_a_seat_is_not_sent_to_the_old_room(monkeypatch, how):
    async def body(w):
        ps, start, row = await wiring.ovt_start(w, [0, 0, 0])
        for _pid, steam in ps:                    # control: three seats, one room
            got = await poll(w, steam)
            assert (got["status"], got["room_name"]) == ("ready_join", start["room_name"]), got
        pid, steam = ps[1]
        await ENDS[how](w, pid, steam, row)
        assert await poll(w, steam) == GONE
        assert await poll(w, steam) == GONE       # and again: the answer changes nothing
        # the poll frees nobody and ends nothing: the row stays, the match goes on
        assert await w.conn.fetchval(
            "SELECT series_id FROM ovt_queue WHERE player_id = $1", pid) == row["id"]
        assert await w.conn.fetchval(
            "SELECT status FROM ovt_series WHERE id = $1", row["id"]) == "active"
        for _pid, other in (ps[0], ps[2]):
            got = await poll(w, other)
            assert (got["status"], got["room_name"]) == ("ready_join", start["room_name"]), got
    wiring.run_w(monkeypatch, body)


def test_after_leaving_every_queue_the_1v2_queue_takes_him_again(monkeypatch):
    """What v1.41.0 does with not_in_queue: it stops, and joins again by itself
    if the player had joined the queue. That join finds no obstacle."""
    async def body(w):
        ps, start, row = await wiring.ovt_start(w, [0, 0, 0])
        pid, steam = ps[1]
        await escaped(w, pid, steam, row)
        assert await poll(w, steam) == GONE
        await w.ok("POST", "/api/v1/ovt/queue/join", steam, {"steam_id": steam}, tag="join")
        got = await poll(w, steam)
        assert got["status"] == "searching" and "room_name" not in got, got
    wiring.run_w(monkeypatch, body)


def test_a_held_seat_still_reads_its_room(monkeypatch):
    async def body(w):
        ps, start, row = await wiring.ovt_start(w, [0, 0, 0])
        pid, steam = ps[1]
        await held(w, pid, steam, row, ps[0][0])
        got = await poll(w, steam)
        assert (got["status"], got["room_name"]) == ("ready_join", start["room_name"]), got
        await w.conn.execute(
            "UPDATE match_seat_holds SET held_anchor_at = held_anchor_at - interval '130 seconds',"
            "       held_until = held_until - interval '130 seconds' WHERE player_id = $1", pid)
        assert await poll(w, steam) == GONE
    wiring.run_w(monkeypatch, body)


@pytest.mark.parametrize("name, fn, old, new", [
    ("seat-not-asked", "_ovt_poll_locked_payload", ' or not s["me_seat"]', ""),
    ("any-lease-counts", "_ovt_join_roster", " AND l.mode = 'ovt' AND l.group_id = s.id", ""),
    ("lapsed-counts", "_ovt_join_roster", "AND l.expires_at > clock_timestamp()", "")])
def test_mutants_that_answer_the_old_room_are_red(monkeypatch, name, fn, old, new):
    how = {"seat-not-asked": escaped, "any-lease-counts": another_mode, "lapsed-counts": lapsed}[name]

    async def body(w):
        ps, start, row = await wiring.ovt_start(w, [0, 0, 0])
        pid, steam = ps[1]
        await how(w, pid, steam, row)
        assert await poll(w, steam) == GONE
        monkeypatch.setattr(main, fn, q.mutant(getattr(main, fn), old, new))
        got = await poll(w, steam)
        print("RED old-room", name, got["status"])
        assert got["status"] == "ready_join" and got["room_name"] == start["room_name"], got
    wiring.run_w(monkeypatch, body)
