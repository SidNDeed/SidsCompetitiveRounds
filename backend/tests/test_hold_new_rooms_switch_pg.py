"""The switch of new held seats: runtime_settings row hold_new_rooms (match_hold._open_decide, its last refusal).

While the row has exactly the value 'off', POST /match/hold/open opens no hold
and answers refused, switched_off. A room keeps its flag and its game ids, a
hold that is open already runs to its end, and every earlier refusal keeps its
own word. PostgreSQL through cf_pg, with the harness of test_match_hold_pg
(imported first; MATCH_HOLD_SRC has its meaning there). The mutants are the
patches hsout, hsfirst, hsopen and hsfold of the batch.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import test_match_hold_pg as h  # noqa: E402

KEY = "hold_new_rooms"
OFF = {"status": "refused", "reason": "switched_off"}
MODES = ("team", "ovt")


async def put(env, value, key=KEY):
    """The setting's row set to `value`; None deletes it."""
    if value is None:
        await env.conn.execute("DELETE FROM runtime_settings WHERE key = $1", key)
    else:
        await env.conn.execute(
            "INSERT INTO runtime_settings (key, value) VALUES ($1, $2)"
            " ON CONFLICT (key) DO UPDATE SET value = $2, updated_at = NOW()", key, value)


async def holds(env, s):
    return await env.conn.fetchval(
        "SELECT count(*) FROM match_seat_holds WHERE room_name = $1", s.room)


async def ask(env, s, held, opener, g, **over):
    """(the answer, the request's own rows in the attempts table)."""
    rid = over.setdefault("rid", "req-" + os.urandom(8).hex())
    r = await h.open_hold(env, s, held, opener, g, **over)
    assert r.status_code == 200, (r.status_code, r.text)
    rows = await env.conn.fetch(
        "SELECT outcome, reason, hold_id FROM match_hold_open_attempts WHERE request_id = $1", rid)
    return r.json(), [(x["outcome"], x["reason"], x["hold_id"]) for x in rows]


def run(monkeypatch, body, prefix):
    async def inside(env):
        await body(env)
        await env.conn.execute("DELETE FROM runtime_settings WHERE key = ANY($1::varchar[])",
                               [KEY, KEY + "_x", "read_gate_mode"])
    h.run_env(monkeypatch, inside, prefix=prefix)


@pytest.mark.parametrize("mode", MODES)
def test_off_opens_no_hold_and_leaves_the_game_ids(monkeypatch, mode):
    """A drop in a flagged room while the row says 'off': refused, no hold,
    one attempt row with the word; the next game of the room still gets its
    id, and a room issued now still gets its flag. With the row gone the
    same drop, asked again under a new request id, opens."""
    async def body(env):
        s, g, _ = await h.opened_series(env, mode)
        await put(env, "off")
        got, rows = await ask(env, s, 1, 0, g)
        assert got == OFF, ("HS2 off refuses", got)
        assert rows == [("refused", "switched_off", None)], ("HS2 the attempt row", rows)
        assert await holds(env, s) == 0, ("HS2 no hold",)
        start = await h.game_start(env, s, 0, prev=g)
        assert start["status"] == "ok" and start["game_id"] != str(g), ("HS2 the game id", start)
        new = await h.seed_series(env.conn, mode, flag=False)
        async with env.sm() as db:
            assert await h.match_hold._hold_latch(db, mode, new.sid, new.room) is True, \
                ("HS2 the room's flag",)
            await db.commit()
        await put(env, None)
        got, rows = await ask(env, s, 1, 0, start["game_id"])
        assert got["status"] == "opened" and got["repeat"] is False, ("HS2 the way back", got)
        assert [x[0] for x in rows] == ["opened"] and await holds(env, s) == 1
    run(monkeypatch, body, "hsv1")


@pytest.mark.parametrize("mode", MODES)
def test_the_file_525_is_the_switch_and_its_rollback_the_way_back(monkeypatch, mode):
    """The word that migration 525 writes is the word the api reads: behind the file a drop opens no hold,
    behind its rollback the same drop does."""
    async def body(env):
        async def run_file(name):
            with open(os.path.join(HERE, "..", "sql", name), encoding="utf-8") as fh:
                await env.conn.execute(fh.read())
        s, g, _ = await h.opened_series(env, mode)
        await put(env, None)
        await run_file("525_hold_new_rooms_off.sql")
        got, _rows = await ask(env, s, 1, 0, g)
        assert got == OFF and await holds(env, s) == 0, ("HS2 off behind 525", got)
        await run_file("rollback_525_hold_new_rooms_off.sql")
        got, _rows = await ask(env, s, 1, 0, g)
        assert got["status"] == "opened" and await holds(env, s) == 1, ("HS2 the way back of 525", got)
    run(monkeypatch, body, "hsv6")


@pytest.mark.parametrize("value", [None, "", "0", "OFF", "off "],
                         ids=["no_row", "empty", "zero", "upper", "space"])
def test_every_other_value_is_as_today(monkeypatch, value):
    async def body(env):
        await put(env, value)
        await put(env, "off", key="read_gate_mode")
        await put(env, "off", key=KEY + "_x")
        for mode in MODES:
            s, g, _ = await h.opened_series(env, mode)
            got, _ = await ask(env, s, 1, 0, g)
            assert got["status"] == "opened", ("HS2 any other value is as today", mode, value, got)
            assert await holds(env, s) == 1
    run(monkeypatch, body, "hsv2")


@pytest.mark.parametrize("mode", MODES)
def test_a_hold_open_before_the_turn_runs_to_its_end(monkeypatch, mode):
    """The second survivor's request answers the open hold as a repeat, and
    its player claims, binds and enters. Then, in the next game, the same
    seat gets no new hold."""
    async def body(env):
        s, g, hid = await h.held(env, mode)
        await put(env, "off")
        got, rows = await ask(env, s, 1, 2, g)
        assert (got["status"], got.get("repeat"), got.get("hold_id")) == ("opened", True, hid), \
            ("HS2 the open hold is answered", got)
        assert [x[:2] for x in rows] == [("repeat", None)], rows
        assert (await h.claim(env, s, 1, hid))["status"] == "claimed"
        await h.beat(env, s, 0, seen=[(10, s.steam(0)), (21, s.steam(1))])
        assert (await h.bind(env, s, 1, hid, 21))["status"] == "bound"
        assert (await h.entered(env, s, 1, hid, g, 21))["status"] == "entered"
        g2 = (await h.game_start(env, s, 0, prev=g))["game_id"]
        await h.beat(env, s, 1)
        await h.backdate_presence(env, s, 1, 30)
        got, _ = await ask(env, s, 1, 0, g2)
        assert got == OFF and await holds(env, s) == 1, ("HS2 no second hold", got)
    run(monkeypatch, body, "hsv3")


def test_an_open_hold_of_the_game_before_makes_no_exception(monkeypatch):
    """The seat's hold of G1 is still open when G2 has begun: a request for
    G2 would be a new hold, so it is refused by the switch."""
    async def body(env):
        s, g, hid = await h.held(env)
        g2 = (await h.game_start(env, s, 0, prev=g))["game_id"]
        await put(env, "off")
        got, _ = await ask(env, s, 1, 0, g2)
        assert got == OFF, ("HS2 another game's hold", got)
        assert await holds(env, s) == 1 and (await h.hold_db(env, hid))["closed_at"] is None
    run(monkeypatch, body, "hsv4")


def test_earlier_refusals_keep_their_words(monkeypatch):
    """With the switch at 'off': an unknown and a stale game, a wrong seat, a
    seat that left, a room without the flag and a finished series."""
    async def body(env):
        await put(env, "off")
        s, g, _ = await h.opened_series(env)

        async def word(series, game, **over):
            got, rows = await ask(env, series, 1, 0, game, **over)
            assert got["status"] == "refused" and rows[0][:2] == ("refused", got["reason"]), (got, rows)
            return got["reason"]

        assert await word(s, "00000000-0000-4000-8000-000000000000") == "not_current_game"
        assert await word(s, g, team=1) == "not_member", ("HS2 a wrong seat",)
        assert await word(s, g, slot=3) == "not_member", ("HS2 a wrong seat",)
        await env.conn.execute(
            "INSERT INTO room_exit_leaves (room_name, player_id, mode, series_id)"
            " VALUES ($1, $2, 'team', $3)", s.room, s.pid(1), s.sid)
        assert await word(s, g) == "left", ("HS2 a seat that left",)
        await h.game_start(env, s, 0, prev=g)
        assert await word(s, g) == "not_current_game", ("HS2 a stale game",)
        plain, gp, _ = await h.opened_series(env)
        await env.conn.execute(
            "UPDATE team_series SET hold_room = 'elsewhere' WHERE id = $1", plain.sid)
        assert await word(plain, gp) == "not_flagged"
        done, gd, _ = await h.opened_series(env, "ovt")
        await env.conn.execute("UPDATE ovt_series SET status = 'completed' WHERE id = $1", done.sid)
        assert await word(done, gd) == "series_closed"
    run(monkeypatch, body, "hsv5")
