"""Ten cold pictures at once over the real routes and the real pool: while they
wait and are drawn, the main engine has no connection checked out (part A 6).

"An ordinary request is still answered" would be green without the change (ten
of thirty connections are held), so the number read here is the pool's own
count. The public face, the bot's face, the /card preview and the pack and
binder pictures; the rule without a database, with its mutants, stands in
test_pc_pictures_connection.py. The mutants of the two values the picture
routes take from the player's row before the drawing are patches (they change
routes): strip_actor and grid_consent.

DISCORD_COLLECTION_TEST_PG_DSN as in test_discord_collection_server.py, whose
helpers these rows use.
"""
import asyncio
import threading

import discord_collection_harness as H
from test_discord_collection_server import PNG, live, pack_prints


def _hold(env, monkeypatch):
    """render_face waits until it is let go; what has started is listed."""
    go, started = threading.Event(), []
    real = env.main._pcf.render_face

    def held(spec, labels, portrait, size):
        started.append((size, portrait is not None))
        assert go.wait(25), "the drawing was never let go"
        return real(spec, labels, portrait, size)
    monkeypatch.setattr(env.main._pcf, "render_face", held)
    return go, started


async def _settled(env, started):
    """The pool's count once two pictures are drawn and nothing has moved for
    0.8 s: every other request waits where it will wait."""
    pool, last, same = env.database.engine.pool, None, 0
    for _ in range(700):
        await asyncio.sleep(0.02)
        now = pool.checkedout()
        same = same + 1 if now == last and len(started) == 2 else 0
        last = now
        if same >= 40:
            return now
    raise AssertionError(("NEVER-SETTLED", last, len(started)))


async def _ten(env, monkeypatch, ask):
    """The ten answers and the connections in use while they were waited for."""
    assert env.database.engine.pool.checkedout() == 0, ("IN-USE-BEFORE", env.database.engine.pool.checkedout())
    go, started = _hold(env, monkeypatch)
    asked = [asyncio.create_task(a) for a in ask]
    try:
        assert len(asked) == 10
        in_use = await _settled(env, started)
    finally:
        go.set()
    answers = await asyncio.gather(*asked)
    assert [r.status_code for r in answers] == [200] * 10, ("ANSWERS", [(r.status_code, r.text[:90]) for r in answers])
    assert all(r.content.startswith(PNG) for r in answers), "PICTURES"
    assert in_use == 0, ("A6-IN-USE", in_use, "connections held while two of ten pictures are drawn")
    assert env.database.engine.pool.checkedout() == 0, ("IN-USE-AFTER", env.database.engine.pool.checkedout())
    return answers, started


async def _pictured(env, n):
    subs = await H.pool(env, n)
    for i, s in enumerate(subs):
        await env.give_portrait(s, 100 + i)
    return subs


async def _two_packs(env):
    subs = await _pictured(env, 5)
    owner = await env.player("owner", rating=None)
    await env.snapshot()
    packs = [await env.open_pack(owner, subs) for _ in range(2)]
    return [p for pack in packs for p in await pack_prints(env, owner, pack)]


def test_ten_cold_faces_of_the_public_route_hold_no_connection(monkeypatch, tmp_path):
    async def body(env):
        prints = await _two_packs(env)
        _answers, started = await _ten(env, monkeypatch, [env.client.get(
            f"/api/v1/pc-face/{p['print_id']}/{p['face_rev']}/en/card.png") for p in prints])
        assert started == [("card", True)] * 10, started
    live(monkeypatch, tmp_path, body)


def test_ten_cold_faces_of_the_bots_route_hold_no_connection(monkeypatch, tmp_path):
    async def body(env):
        prints = await _two_packs(env)
        answers, _started = await _ten(env, monkeypatch, [env.client.get(
            f"/api/v1/internal/pc/face/print/{p['print_id']}/en", headers=env.ihead()) for p in prints])
        assert [r.headers["x-face-rev"] for r in answers] == [p["face_rev"] for p in prints], "HEADERS"
        assert {r.headers["x-face-still"] for r in answers} == {"base"}, "HEADERS"
    live(monkeypatch, tmp_path, body)


def test_ten_cold_previews_hold_no_connection(monkeypatch, tmp_path):
    async def body(env):
        subs = await _pictured(env, 10)
        await env.snapshot()
        await _ten(env, monkeypatch, [env.client.get(
            f"/api/v1/internal/pc/face/preview/{s.id}/en", headers=env.ihead()) for s in subs])
    live(monkeypatch, tmp_path, body)


def test_ten_cold_pack_and_binder_pictures_hold_no_connection(monkeypatch, tmp_path):
    """Two are composed and eight wait at the composites' gate. What the routes
    say about the player is taken before the drawing: the session has been
    rolled back by then, and a row read after that would fail."""
    async def body(env):
        subs = await _pictured(env, 5)
        owners = [await env.player(f"owner{i}", rating=None) for i in range(5)]
        await env.snapshot()
        packs = [await env.open_pack(o, subs) for o in owners]
        answers, _started = await _ten(
            env, monkeypatch, [env.strip(p, o.discord) for p, o in zip(packs, owners)]
            + [env.binder_page(o.id, 1, o.discord) for o in owners])
        assert [r.headers["x-strip-actor"] for r in answers[:5]] == [o.id for o in owners], "HEADERS"
        assert [r.headers["x-grid-owner"] for r in answers[5:]] == [o.id for o in owners], "HEADERS"
        revs = [str(await env.val(f"SELECT pc_settings_revision FROM {H.SCHEMA}.players WHERE id = CAST(:p AS uuid)",
                                  {"p": o.id})) for o in owners]
        assert [r.headers["x-grid-consent-rev"] for r in answers[5:]] == revs, "HEADERS"
    live(monkeypatch, tmp_path, body)
