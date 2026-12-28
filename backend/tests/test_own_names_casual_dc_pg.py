"""OWN-NAMES 4: the report of a casual leave does not rename the leaver.

The player who stayed sends the leaver's id and the name their client holds.
That name counts for a new row and for a row without one; a name already there
stays, and so does last_seen. A player who deleted their account stays
deleted. Red before: the sent name was written over the leaver's own.

shop_pg.py says what a scene and a mutant are. All ids are invented.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from shop_pg import Req, main, red, remade, scene  # noqa: E402

NEW, GONE = "76561190040690021", "76561190040690022"      # no players row holds them


def left(rep, leaver_sid, name, room):
    """`rep` stayed in a casual game that stood 1-1 when the leaver went."""
    return lambda db: main.report_casual_dc(
        request=Req(rep.sid), reporter_steam_id=rep.sid, leaver_steam_id=leaver_sid, room_id=room,
        leaver_display_name=name, game_room_id=None, pts="2", rounds="0", db=db)


async def told(env, rep, leaver_sid, name, room, says="recorded"):
    ans = await env.ok(left(rep, leaver_sid, name, room))
    assert ans.body == {"status": says}, ("the leave is " + says, ans)


async def row(env, sid):
    return tuple(await env.conn.fetchrow(
        "SELECT display_name, last_seen, casual_dc_count FROM players WHERE steam_id = $1", sid))


async def the_leaver(env):
    rep, lv, bare = await env.players(3)
    await env.conn.execute("UPDATE players SET last_seen = now() - interval '9 days'")
    await env.conn.execute("UPDATE players SET display_name = steam_id WHERE id = $1", bare.id)
    was, mine = await row(env, lv.sid), await row(env, rep.sid)
    await told(env, rep, lv.sid, "A name for the leaver", "own_dc_1")
    now = await row(env, lv.sid)
    assert now[:2] == was[:2], ("the leaver keeps name and time", now, was)
    assert (now[2] or 0) == (was[2] or 0) + 1, ("the leave is counted", now, was)
    assert await row(env, rep.sid) == mine, ("the one who stayed is not written", await row(env, rep.sid), mine)
    await told(env, rep, bare.sid, "Healed", "own_dc_2")
    assert (await row(env, bare.sid))[0] == "Healed", ("a row without a name is named", await row(env, bare.sid))
    for name, room in (("New one", "own_dc_3"), ("Another word", "own_dc_4")):
        await told(env, rep, NEW, name, room)
        assert (await row(env, NEW))[0] == "New one", ("a new row is named once", await row(env, NEW))


def test_a_casual_leave_does_not_rename_the_leaver(monkeypatch):
    scene(monkeypatch, the_leaver, prefix="own")


def test_mutant_the_told_name_counts(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "report_casual_dc", remade("report_casual_dc", (", told_by_another=True)", ")")))
        await the_leaver(env)
    red(monkeypatch, body, "the leaver keeps name and time", prefix="own")


def test_control_a_deleted_player_stays_deleted(monkeypatch):
    """The leave of a deleted account is nobody's: a row that stands keeps its name, its time and its count, and an
    id without one gets none."""
    async def body(env):
        rep, gone = await env.players(2)
        for sid in (gone.sid, GONE):
            await env.conn.execute("INSERT INTO deleted_steam_ids (steam_id_hash, deleted_at) VALUES ($1, now())",
                                   main._hash_steam_id(sid))
        await env.conn.execute("UPDATE players SET display_name = '[Deleted User]', deleted_at = now(),"
                               " last_seen = now() - interval '9 days' WHERE id = $1", gone.id)
        was = await row(env, gone.sid)
        for sid, name, room in ((gone.sid, "Back again", "own_dc_5"), (gone.sid, "And again", "own_dc_6"),
                                (GONE, "No row", "own_dc_7")):
            await told(env, rep, sid, name, room, says="account_deleted")
        got = await row(env, gone.sid)
        assert got == was and got[0] == "[Deleted User]", ("a deleted player stays deleted", got, was)
        assert await env.conn.fetchval("SELECT count(*) FROM players WHERE steam_id = $1", GONE) == 0, "a new row"
    scene(monkeypatch, body, prefix="own")
