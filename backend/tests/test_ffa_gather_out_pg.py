"""The automatic FFA queue is gone, against PostgreSQL: its join answers 404 and
writes nothing, and no poll puts players together. What stays is the word
'searching', which tells a client that the lobby it sat in is over; the
players of such a lobby can make another at once.

Every call to a route a client has goes over HTTP into main.app. The mutants
are product functions with one text changed, compiled in a copy of main's
namespace (test_qclose1_pg.mutant); each shows its case's own check failing.
Needs CF_TEST_PG_DSN, as test_qclose1_pg does. All ids are invented.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))

import main  # noqa: E402
import test_qclose1_pg as q  # noqa: E402

CLOSED = "The FFA queue is closed. Open or join an FFA lobby instead."
CLIENT = {"X-Mod-Version": "1.40.3"}              # the version gate wants one


async def http(env, path, js):
    """(status, answer) of a POST to main.app on the case's schema."""
    import database
    import httpx

    async def session():
        async with env.sm() as db:
            yield db

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),
                                     base_url="http://cf", timeout=60) as cl:
            r = await cl.post(path, json=js, headers=CLIENT)
        return r.status_code, r.json()
    env.mp.setitem(main.app.dependency_overrides, database.get_db, session)
    return tuple((await env._call(go)).body)


async def join(env, sid):
    return await http(env, "/api/v1/ffa/queue/join",
                      {"steam_id": sid, "display_name": "fgo", "region": "eu"})


async def create(env, sid):
    return await http(env, "/api/v1/ffa/lobby/create",
                      {"steam_id": sid, "display_name": "fgo", "region": "eu"})


# -- the join ---------------------------------------------------------------

def test_the_join_answers_404_and_writes_nothing(monkeypatch):
    async def body(env):
        ps = await q.people(env, 3, "join")
        got = [await join(env, sid) for _pid, sid in ps]
        assert got == [(404, {"detail": CLOSED})] * 3, got
        for table in ("ffa_queue", "ffa_lobbies", "queue_leases"):
            assert await env.conn.fetchval("SELECT count(*) FROM " + table) == 0, table
    q.run(monkeypatch, body, prefix="cf_fgo")


def test_the_join_leaves_a_locked_seat_alone(monkeypatch):
    """The old join let a seat of a running sitting in again and wrote to its
    row. The row and the lease stand as they were."""
    async def body(env):
        lob = await env.lobby(3, t=25.0)
        before = (await env.queue_row(lob, 1), await env.lease(lob, 1))
        assert before[0]["status"] == "ready_join" and before[1] is not None, before
        got = await join(env, lob.sids[1])
        assert got == (404, {"detail": CLOSED}), got
        assert (await env.queue_row(lob, 1), await env.lease(lob, 1)) == before
    q.run(monkeypatch, body, prefix="cf_fgo")


# -- the poll ---------------------------------------------------------------

async def three_searchers(env):
    ps = await q.people(env, 3, "search")
    for pid, sid in ps:
        await env.conn.execute(
            "INSERT INTO ffa_queue (player_id, steam_id, display_name, status, region,"
            "  joined_at, last_polled, mod_version)"
            " VALUES ($1, $2, 'search', 'searching', 'eu', clock_timestamp(),"
            "         clock_timestamp(), '1.41.0')", pid, sid)
    return [sid for _pid, sid in ps]


async def polled_for_two_minutes(env):
    """Three 'searching' rows, all three polling every ten seconds for 130 s of
    the process clock, the lowest Steam id first. Returns each answer's word,
    the rows' states and the number of lobbies."""
    sids = await three_searchers(env)
    words = []
    for _ in range(14):
        await env.conn.execute("UPDATE ffa_queue SET last_polled = clock_timestamp()")
        for sid in sids:
            a = await env.poll(None, 0, steam_id=sid)
            assert a.status == 200, a
            words.append(a["status"])
        env.mono += 10.0
    rows = [(r["status"], r["series_id"]) for r in await env.conn.fetch(
        "SELECT status, series_id FROM ffa_queue")]
    return words, rows, await env.conn.fetchval("SELECT count(*) FROM ffa_lobbies")


def test_no_poll_puts_three_searching_players_together(monkeypatch):
    async def body(env):
        words, rows, lobbies = await polled_for_two_minutes(env)
        assert lobbies == 0, ("a poll made a lobby", lobbies, words)
        assert rows == [("searching", None)] * 3, rows
        assert words == ["searching"] * 42, words
    q.run(monkeypatch, body, prefix="cf_fgo")


def test_mutant_a_poll_that_makes_a_lobby_is_red(monkeypatch):
    """Control for the case above: its three readings see a poll that seats
    the searching rows in a lobby."""
    async def body(env):
        tail = '    return {"status": "searching", "queue_count": 0,\n'
        fn = q.mutant(
            main._ffa_queue_poll_inner, tail,
            '    await db.execute(text("WITH l AS (INSERT INTO ffa_lobbies (id, status,"\n'
            '        " player_count, member_ids, host_player_id)"\n'
            '        " VALUES (gen_random_uuid(), \'open\', 0, \'{}\', CAST(:pid AS uuid))"\n'
            '        " RETURNING id) UPDATE ffa_queue SET status = \'lobby\', series_id = l.id"\n'
            '        " FROM l"), {"pid": me["player_id"]})\n'
            '    await db.commit()\n' + tail)
        env.mp.setattr(main, "_ffa_queue_poll_inner", fn)
        words, rows, lobbies = await polled_for_two_minutes(env)
        print("RED poll-forms", lobbies, sorted(set(words)), rows)
        assert lobbies >= 1 and rows != [("searching", None)] * 3
        assert words != ["searching"] * 42
    q.run(monkeypatch, body, prefix="cf_fgo")


# -- what 'searching' still means -------------------------------------------

async def by_a_leave(env):
    """One of four leaves before the first game."""
    lob = await env.lobby(4, t=25.0, gated=False)
    assert (await env.leave(lob, 3)).status == 200
    return lob, "leave_dissolve"


async def by_the_assembly(env):
    """Two of four are ready when the assembly's time is over; one has left."""
    lob = await env.lobby(4, t=40.0)
    await env.set_seat(lob, 3, left_at=8.0, verdict="left", verdict_at=8.0)
    await env.conn.execute("DELETE FROM ffa_queue WHERE player_id = $1", lob.pids[3])
    await env.ready_all(lob, [0, 1])
    await env.census_of(lob, 0, [0, 1])
    return lob, "asm_dissolve"


async def by_the_dead_lock(env):
    """Nobody ever played in it; a member's own poll closes it."""
    lob = await env.lobby(4, t=700.0, gated=False)
    await q.age_queue(env, lob, matched_s=700)
    assert (await env.poll(lob, 2)).status == 200
    return lob, "poll_dead_lock"


async def the_way_on(env, close):
    """Close a lobby by `close`; then seats 0 and 1 poll, seat 0 leaves as the
    client does at that word, and both make a lobby. Returns (the two words,
    the two answers of the create)."""
    lob, path = await close(env)
    r = await env.lobby_row(lob)
    assert (r["status"], r["dissolve_path"]) == ("canceled", path), dict(r)
    words = [(await env.poll(lob, slot))["status"] for slot in (0, 1)]
    assert (await env.leave(lob, 0)).status == 200
    assert await env.queue_row(lob, 0) is None
    return lob, words, [await create(env, lob.sids[slot]) for slot in (0, 1)]


@pytest.mark.parametrize("close", [by_a_leave, by_the_assembly, by_the_dead_lock])
def test_the_players_of_a_closed_lobby_hear_it_and_make_another(monkeypatch, close):
    """Control, green before and after."""
    async def body(env):
        lob, words, made = await the_way_on(env, close)
        assert words == ["searching", "searching"], words
        for slot, (status, js) in enumerate(made):
            assert status == 200, (slot, status, js)
            row = await env.queue_row(lob, slot)
            assert (row["status"], str(row["series_id"])) == ("lobby", js["lobby_id"]), row
    q.run(monkeypatch, body, prefix="cf_fgo")


async def dead_lock_poll(env):
    lob = await env.lobby(4, t=700.0, gated=False)
    await q.age_queue(env, lob, matched_s=700)
    return lob, "poll_dead_lock"


async def assembly_poll(env):
    lob = await env.lobby(4, t=40.0)
    await env.set_seat(lob, 3, left_at=8.0, verdict="left", verdict_at=8.0)
    await env.conn.execute("DELETE FROM ffa_queue WHERE player_id = $1", lob.pids[3])
    await env.ready_all(lob, [0, 1])
    return lob, "asm_dissolve"


@pytest.mark.parametrize("setup", [dead_lock_poll, assembly_poll])
def test_the_poll_that_closes_a_lobby_counts_nobody(monkeypatch, setup):
    """Its answer has two keys, and the count is 0 although it has just put
    players back to 'searching'."""
    async def body(env):
        lob, path = await setup(env)
        a = await env.poll(lob, 0)
        assert (await env.lobby_row(lob))["dissolve_path"] == path, a
        assert await env.conn.fetchval(
            "SELECT count(*) FROM ffa_queue WHERE status = 'searching'") >= 2
        said = {k: v for k, v in a.body.items() if k != "asm_notice"}
        assert said == {"status": "searching", "queue_count": 0}, a
    q.run(monkeypatch, body, prefix="cf_fgo")


def test_mutant_a_kept_lease_holds_the_player_out_is_red(monkeypatch):
    """The assembly's dissolve without its lease release: the create of a
    player it put back is refused."""
    async def body(env):
        env.mp.setattr(main, "_asm_dissolve", q.mutant(
            main._asm_dissolve, "group_id = :lid AND player_id = ANY(:ids)\"),\n",
            "group_id = :lid AND FALSE AND player_id = ANY(:ids)\"),\n"))
        _lob, _words, made = await the_way_on(env, by_the_assembly)
        print("RED kept-lease", made)
        assert 409 in [status for status, _js in made], made
    q.run(monkeypatch, body, prefix="cf_fgo")
