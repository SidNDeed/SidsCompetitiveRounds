"""The 1v1 and the FFA leave free the place of their own mode, and no other: the
two other callers of main._lease_release_by_steam that can come without a group.

The 1v1 leave can never name one. The client sends it whenever its 1v1 search is
still armed, also when the player has just landed in the room of a 2v2, 1v2 or
FFA game, whose place it then deleted. The FFA leave comes without a lobby when
the client no longer knows which one it means.

The scenarios are test_leave_own_mode_pg's, run for these two leaves; its text
says what each one holds. Added here: the FFA lobby fence, a 1v1 leave in the
middle of a 2v2 and of a 1v2 series, and the list of every caller with the mode
it names.

And two terms of the client's side:

  THE ROOM'S FIRST SECONDS: a 1v1 leave frees the player's 1v1 place WHATEVER
  series it carries. One to three seconds after the room's issue the place
  already holds the series' id; the leave of either seat frees it, the other
  seat's stays, and a new 1v1 search is taken at once.
  LEAVE ALL QUEUES asks for no mode and no group: the place of every mode goes.

CF_TEST_PG_DSN names the lane database; unset and not waived, every database
case FAILS (cf_pg.require_live_pg).
"""

import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import test_leave_free_1_pg as lf  # noqa: E402
import test_leave_own_mode_pg as own  # noqa: E402
import main  # noqa: E402

MODES = ("ranked", "ffa")
KINDS = {"ranked": ("a series", "a pair before its series"), "ffa": ("a hosted lobby",)}
MID_SERIES = "the 1v1 leave took the place of the series he is in"
FRESH = "the 1v1 leave in the room's first seconds kept his 1v1 place"
AT_ONCE = "his new 1v1 search is not taken at once"
ESCAPE = "Leave All Queues kept a place"


async def sc_ffa_fence(env):
    p = await env.player()
    old = await env.create("ffa", p)
    await env.ok(own.leave("ffa", p, old))
    await env.create("ffa", p)
    before = await own.place(env, p)
    assert before is not None, "the case holds no newer place"
    await env.ok(own.leave("ffa", p, old))
    assert await own.place(env, p) == before, (own.FENCE, "ffa")


async def sc_mid_series(env, mode):
    """He is in a running series, and his 1v1 search row is still there."""
    p, _sid = await own.own_place(env, mode, "a series")
    await own.search_row(env, "ranked", p)
    before = (await own.place(env, p), await lf.queue_of(env, p, own.QUEUE[mode]))
    assert None not in before, "the case holds no place"
    await env.ok(own.leave("ranked", p))
    assert (await own.place(env, p), await lf.queue_of(env, p, own.QUEUE[mode])) == before, (
        MID_SERIES, mode)
    assert await lf.queue_of(env, p, "ranked_queue") is None, (own.ROW_STAYED, "ranked")


async def committed(env, p):
    """What the 1v1 poll asks of both seats of a NEW pair: None when `p` holds
    no place at all."""
    async with env.sm() as db:
        got = await main._formation_lease_conflict(db, [(p.sid, p.id)])
        await db.rollback()
    return got


async def room_just_issued(env, ages):
    """What the 1v1 room's issue leaves: the series, both queue rows matched and
    ready with the room's name, and both seats' place with the SERIES' id (the
    code's own acquire), `ages` seconds old."""
    ps = await env.players(2)
    sid = await env.conn.fetchval(lf.RANKED_SQL, ps[0].id, ps[1].id, 0, 0)
    for p in ps:
        await own.search_row(env, "ranked", p)
    for p, other, age in ((ps[0], ps[1], ages[0]), (ps[1], ps[0], ages[1])):
        await env.conn.execute(
            "UPDATE ranked_queue SET status = 'matched', matched_with = $2, ready = true,"
            " room_name = $3, room_region = 'us', matched_at = NOW() WHERE player_id = $1",
            p.id, other.id, "ranked_first_seconds")
        await lf.lease(env, p, "ranked", sid)
        await env.conn.execute(
            "UPDATE queue_leases SET"
            " acquired_at = acquired_at - make_interval(secs => CAST($2 AS double precision)),"
            " renewed_at = renewed_at - make_interval(secs => CAST($2 AS double precision)),"
            " expires_at = expires_at - make_interval(secs => CAST($2 AS double precision))"
            " WHERE player_id = $1", p.id, float(age))
    return ps, sid


async def sc_first_seconds(env, seat, age):
    """Seat `seat` leaves `age` seconds after the grant, and searches again."""
    ps, sid = await room_just_issued(env, (age, age))
    p, other = ps[seat], ps[1 - seat]
    held = await lf.lease_of(env, p)
    assert held is not None and (held["mode"], held["group_id"]) == ("ranked", sid), (
        "the case holds no place of the series", held)
    assert await committed(env, p) == (p.sid, "lease_held_elsewhere"), "the case's place bars no new pair"
    before = (await own.place(env, other), await lf.queue_of(env, other, "ranked_queue"),
              await lf.series_text(env, sid, "ranked_series"))
    await env.ok(own.leave("ranked", p))
    assert await own.place(env, p) is None, (FRESH, "seat %d" % seat, age)
    assert (await own.place(env, other), await lf.queue_of(env, other, "ranked_queue"),
            await lf.series_text(env, sid, "ranked_series")) == before, (
        "the leave moved the other seat or the series", "seat %d" % seat, age)
    req = main.QueueJoinRequest(steam_id=p.sid, display_name=p.name)
    ans = await env.call(lambda db: main.queue_join(req, own.Req(p.sid), db))
    assert ans.status == 200 and ans.body["status"] == "searching", (AT_ONCE, ans)
    assert await env.conn.fetchval(
        "SELECT status FROM ranked_queue WHERE player_id = $1", p.id) == "searching", AT_ONCE
    assert await committed(env, p) is None, (AT_ONCE, "a new pair is refused")


async def sc_escape(env, mode, gid):
    p, stranger = await env.players(2)
    await lf.lease(env, p, mode, gid)
    await lf.lease(env, stranger, mode, gid)
    kept = await own.place(env, stranger)
    ans = await env.ok(lambda db: main.queues_escape(own.Req(p.sid), steam_id=p.sid, db=db))
    assert await own.place(env, p) is None, (ESCAPE, mode, gid is not None)
    assert ans.body == {"status": "ok", "freed": True}, (ESCAPE, mode, ans)
    assert await own.place(env, stranger) == kept, (own.STRANGER, mode)


@pytest.mark.parametrize("mode", MODES)
def test_a_leave_frees_the_place_of_its_own_mode(monkeypatch, mode):
    async def body(env):
        for kind in KINDS[mode]:
            for named in (False,) if mode == "ranked" else (True, False):
                await own.sc_own_freed(env, mode, kind, named)
        if mode == "ffa":
            await sc_ffa_fence(env)
    lf.lf_case(monkeypatch, body, "lon1%s" % mode[0])


@pytest.mark.parametrize("mode", MODES)
def test_a_leave_keeps_the_place_of_another_mode(monkeypatch, mode):
    async def body(env):
        for other in own.others_of(mode):
            for row in (False, True):
                await own.sc_other_kept(env, mode, other, None, row)
            if mode == "ffa":
                await own.sc_other_kept(env, mode, other, "an old series", False)
        if mode == "ranked":
            for series in ("team", "ovt"):
                await sc_mid_series(env, series)
    lf.lf_case(monkeypatch, body, "lon2%s" % mode[0])


@pytest.mark.parametrize("mode", MODES)
def test_a_row_alone_a_place_alone_and_a_repeat(monkeypatch, mode):
    async def body(env):
        await own.sc_row_without_place(env, mode)
        await own.sc_place_without_row(env, mode)
        await own.sc_twice(env, mode)
        if mode == "ffa":
            await own.sc_own_commit(env, mode)
    lf.lf_case(monkeypatch, body, "lon3%s" % mode[0])


@pytest.mark.parametrize("seat", (0, 1), ids=("first_seat", "second_seat"))
def test_a_1v1_leave_in_the_rooms_first_seconds_frees_the_place(monkeypatch, seat):
    async def body(env):
        for age in (1, 3):
            await sc_first_seconds(env, seat, age)
    lf.lf_case(monkeypatch, body, "lon5%d" % seat)


@pytest.mark.parametrize("mode", ("ranked", "team", "ovt", "ffa"))
def test_leave_all_queues_frees_the_place_of_every_mode(monkeypatch, mode):
    async def body(env):
        await sc_escape(env, mode, uuid.uuid4())
        if mode == "ranked":
            await sc_escape(env, mode, None)
    lf.lf_case(monkeypatch, body, "lon6%s" % mode[0])


def test_every_caller_and_the_mode_it_names_static():
    """None: the hosted lobbies' leave, which always names its lobby."""
    assert own.caller_modes() == {
        "queue_leave": "ranked", "team_queue_leave": "team", "ovt_queue_leave": "ovt",
        "ffa_queue_leave": "ffa", "_lobby_leave_impl": None}


MUTANTS = {   # mode: (route, the word's text, without it, another mode's)
    "ranked": ("queue_leave", ', mode="ranked")', ")", ', mode="ffa")'),
    "ffa": ("ffa_queue_leave", 'expected_lobby_id, "ffa")', "expected_lobby_id)",
            'expected_lobby_id, "ranked")'),
}


@pytest.mark.parametrize("mode", MODES)
def test_mutants_each_red_with_control_green(monkeypatch, mode):
    route, word, without, swapped = MUTANTS[mode]

    async def body(env):
        for new, marker, sc, args in (
                (without, own.KEPT, own.sc_other_kept, (mode, "team", None, False)),
                (swapped, own.GONE, own.sc_own_freed, (mode, KINDS[mode][0], False))):
            mutant = lf._mutant_route(main, route, word, new)
            with pytest.MonkeyPatch.context() as m:
                m.setattr(main, route, mutant)
                assert await lf.red_at(marker, sc, env, *args), ("not red", mode, new)
            await sc(env, *args)                                        # control
        if mode == "ranked":
            mutant = lf._mutant_route(main, route, word, without)
            with pytest.MonkeyPatch.context() as m:
                m.setattr(main, route, mutant)
                assert await lf.red_at(MID_SERIES, sc_mid_series, env, "team"), "not red in the series"
            await sc_mid_series(env, "team")
    lf.lf_case(monkeypatch, body, "lon4%s" % mode[0])


def test_mutants_a_fence_on_the_series_red_with_control_green(monkeypatch):
    """A 1v1 place freed only while it carries no series yet: red for either
    seat in the room's first seconds. The same fence on Leave All Queues: red
    for a place of each mode."""
    async def body(env):
        said = "mode = CAST(:mode AS varchar))"
        fenced = lf._mutant_fn(main, "_lease_release_by_steam", said,
                               said + " AND (mode <> 'ranked' OR group_id IS NULL)")
        for seat in (0, 1):
            with pytest.MonkeyPatch.context() as m:
                m.setattr(main, "_lease_release_by_steam", fenced)
                assert await lf.red_at(FRESH, sc_first_seconds, env, seat, 1), ("not red", seat)
            await sc_first_seconds(env, seat, 1)                        # control
        said = 'text("DELETE FROM queue_leases WHERE player_id = :pid'
        fenced = lf._mutant_route(main, "queues_escape", said, said + " AND group_id IS NULL")
        for mode in ("ranked", "team", "ovt", "ffa"):
            with pytest.MonkeyPatch.context() as m:
                m.setattr(main, "queues_escape", fenced)
                assert await lf.red_at(ESCAPE, sc_escape, env, mode, uuid.uuid4()), ("not red", mode)
            await sc_escape(env, mode, uuid.uuid4())                    # control
    lf.lf_case(monkeypatch, body, "lon7")
