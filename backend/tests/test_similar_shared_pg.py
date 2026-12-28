"""GET /api/v1/players/{id}/similar from the kept pool, on a real PostgreSQL
(SIMILAR-HELD).

old_similar is the route as it stood at 821c09d39: its three statements without
their comments, the pool's with the player's id as the second sort key (equal
counts of games were left to the database), and its scoring. The case is
test_cards_page_pg.py's; _similar_data makes its games ranked but for one
player's, and gives the seats damage and lengths, some of them missing, and the
players their lifetime counters. Voided games and a deleted player are in it.

    LADDER_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<lane database>
"""
import asyncio
import math
import os
import sys
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from test_cards_page_pg import GONE, PLAYERS, case, harness, lh, live, main, models  # noqa: E402,F401

FEW = PLAYERS[12]       # three ranked games: never in the pool
MUTE = PLAYERS[11]      # no damage recorded in any game

OLD_POOL = """
WITH rm AS (
    SELECT m.player1_id AS pid FROM matches m
     WHERE COALESCE(m.is_ranked, false) AND m.invalidated_at IS NULL
    UNION ALL
    SELECT m.player2_id FROM matches m
     WHERE COALESCE(m.is_ranked, false) AND m.invalidated_at IS NULL
),
counts AS (SELECT rm.pid, COUNT(*) AS ranked_matches FROM rm GROUP BY rm.pid)
SELECT p.id, p.steam_id, p.display_name, p.bullets_fired, p.bullets_hit,
       p.blocks_activated, p.blocks_successful,
       p.keys_pressed_total, p.active_seconds_total, c.ranked_matches
  FROM counts c JOIN players p ON p.id = c.pid
 WHERE p.deleted_at IS NULL AND p.id != :pid AND c.ranked_matches >= 10
 ORDER BY c.ranked_matches DESC, p.id
 LIMIT :size
"""
OLD_DPS = """
SELECT s.pid, SUM(s.dmg) AS dmg, SUM(s.dur) AS dur
  FROM (
    SELECT m.player1_id AS pid, m.p1_damage_dealt AS dmg,
           COALESCE(m.duration_seconds, m.match_duration) AS dur
      FROM matches m
     WHERE m.player1_id = ANY(:pids)
       AND COALESCE(m.is_ranked, false) AND m.invalidated_at IS NULL
       AND m.p1_damage_dealt IS NOT NULL
       AND COALESCE(m.duration_seconds, m.match_duration, 0) > 0
    UNION ALL
    SELECT m.player2_id, m.p2_damage_dealt,
           COALESCE(m.duration_seconds, m.match_duration)
      FROM matches m
     WHERE m.player2_id = ANY(:pids)
       AND COALESCE(m.is_ranked, false) AND m.invalidated_at IS NULL
       AND m.p2_damage_dealt IS NOT NULL
       AND COALESCE(m.duration_seconds, m.match_duration, 0) > 0
  ) s
 GROUP BY s.pid
"""
OLD_CARDS = """
SELECT mc.player_id, mc.card_name, COUNT(*) AS picks
  FROM match_cards mc JOIN matches m ON m.id = mc.match_id
 WHERE mc.player_id = ANY(:pids)
   AND COALESCE(m.is_ranked, false) AND m.invalidated_at IS NULL
 GROUP BY mc.player_id, mc.card_name
"""


async def old_similar(db, steam, limit=5, size=200):
    """What the old route gives: [(name, steam id, score), ...]."""
    async def rows(sql, **params):
        return (await db.execute(text(sql), params)).mappings().all()

    me = (await rows("SELECT * FROM players WHERE steam_id = :s", s=steam))[0]
    pool = await rows(OLD_POOL, pid=me["id"], size=size)
    if not pool:
        return []
    ids = [r["id"] for r in pool] + [me["id"]]
    dps = {r["pid"]: float(r["dmg"] or 0) / float(r["dur"])
           for r in await rows(OLD_DPS, pids=ids) if float(r["dur"] or 0) > 0}
    picks = {}
    for r in await rows(OLD_CARDS, pids=ids):
        picks.setdefault(r["player_id"], {})[r["card_name"]] = int(r["picks"] or 0)

    def shares(pid):
        counts = main._build_bucket_counts(picks.get(pid, {}))
        total = sum(counts.values())
        return {b: counts[b] / total if total > 0 else 0.0 for b in main.BUILD_TYPE_BUCKETS}

    def scalars(r):
        fired, raised, seconds = int(r["bullets_fired"]), int(r["blocks_activated"]), float(r["active_seconds_total"])
        return (int(r["bullets_hit"]) / fired if fired > 0 else 0.0,
                int(r["blocks_successful"]) / raised if raised > 0 else 0.0,
                float(r["keys_pressed_total"]) / seconds if seconds >= 60 else 0.0)

    hit, block, keys = scalars(me)
    mine = shares(me["id"])
    dps_scale = max([dps.get(pid, 0.0) for pid in ids]) or 1.0
    keys_scale = max([keys] + [scalars(r)[2] for r in pool]) or 1.0
    scored = []
    for r in pool:
        r_hit, r_block, r_keys = scalars(r)
        theirs = shares(r["id"])
        d2, dims = (hit - r_hit) ** 2 + (block - r_block) ** 2, 2
        if me["id"] in dps and r["id"] in dps:
            d2 += (dps[me["id"]] / dps_scale - dps[r["id"]] / dps_scale) ** 2
            dims += 1
        d2 += (keys / keys_scale - r_keys / keys_scale) ** 2
        for b in main.BUILD_TYPE_BUCKETS:
            d2 += (mine[b] - theirs[b]) ** 2
        dims += 1 + len(main.BUILD_TYPE_BUCKETS)
        score = max(0.0, round(100.0 * (1.0 - math.sqrt(d2) / math.sqrt(dims)), 1))
        scored.append((r["display_name"] or r["steam_id"], r["steam_id"], score))
    scored.sort(key=lambda s: (-s[2], s[0]))
    return scored[:limit]


async def ask(db, steam, limit=5):
    got = await main.get_similar_players(steam, limit=limit, db=db)
    return list(zip(got.display_names, got.steam_ids, got.similarity_scores, strict=True))


async def _similar_data(schema):
    engine = harness.bound_engine(lh.DSN, schema)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            who = {p.id: p for p in (await db.execute(select(models.Player))).scalars() if p.steam_id in PLAYERS}
            few = 0
            games = (await db.execute(select(models.Match).order_by(models.Match.ended_at))).scalars().all()
            for n, m in enumerate(games):
                seats = [who[m.player1_id].steam_id, who[m.player2_id].steam_id]
                few += FEW in seats
                m.is_ranked = FEW not in seats or few <= 3
                m.duration_seconds = None if n % 13 == 0 else 60 + n * 7 % 400
                m.match_duration = None if n % 26 == 0 else 200
                m.p1_damage_dealt = None if n % 7 == 0 or seats[0] == MUTE else 300 + n * 37 % 2000
                m.p2_damage_dealt = None if n % 5 == 0 or seats[1] == MUTE else 200 + n * 53 % 2500
            for n, p in enumerate(sorted(who.values(), key=lambda p: p.steam_id)):
                p.bullets_fired, p.bullets_hit = (0, 0) if n == 4 else (1000, 200 + 41 * n)
                p.blocks_activated, p.blocks_successful = (0, 0) if n == 5 else (300, 40 + 17 * n)
                p.keys_pressed_total, p.active_seconds_total = 900 * n, 59.0 if n == 6 else 400.0 + 10 * n
            await db.commit()
    finally:
        await engine.dispose()


@pytest.fixture(scope="module", autouse=True)
def similar(case):          # noqa: F811
    asyncio.run(_similar_data(case))


def test_every_player_gets_what_the_old_route_gave_and_the_pool_is_worked_out_once(live):  # noqa: F811
    async def body(sm):
        async with sm() as db:
            sizes, kept = {}, None
            for steam in PLAYERS:
                for limit in (1, 5, 10):
                    want = await old_similar(db, steam, limit)
                    assert await ask(db, steam, limit) == want, (steam, limit)
                assert not {steam, GONE, FEW} & {row[1] for row in want}, "the asked, the deleted or the seldom player"
                sizes[steam] = len(await old_similar(db, steam, 99))
                kept = kept or main._shared_kept["similar pool"]
                assert main._shared_kept["similar pool"] is kept, "worked out anew for a caller"
            # twelve in the pool; who is in it is not compared with himself
            assert sizes == {s: 12 if s in (GONE, FEW) else 11 for s in PLAYERS}
            assert list(main._shared_kept) == ["similar pool"]
            dps = {pid: d for pid, d, _shares in kept[1]}
            mute = uuid.UUID(int=1000 + PLAYERS.index(MUTE))
            assert dps[mute] is None and sum(d is None for d in dps.values()) == 1
    live(body)


def test_at_the_edge_of_the_pool_a_deleted_player_gives_the_place_to_the_next_and_ends_the_pool(live, monkeypatch):  # noqa: F811
    monkeypatch.setattr(main, "_SIMILAR_POOL", 5)
    monkeypatch.setattr(main, "_SIMILAR_KEPT", 8)

    async def body(sm):
        async with sm() as db:
            async def all_equal():
                for steam in PLAYERS:
                    want = await old_similar(db, steam, 10, size=5)
                    assert len(want) == 5 and await ask(db, steam, 10) == want, steam
            await all_equal()
            first = main._shared_kept["similar pool"][1][0][0]
            asker = PLAYERS[1] if first == uuid.UUID(int=1000) else PLAYERS[0]
            await db.execute(text("UPDATE players SET deleted_at = NOW() WHERE id = :p"), {"p": first})
            await db.commit()
            try:
                assert await ask(db, asker, 10) == await old_similar(db, asker, 10, size=5)
                assert "similar pool" not in main._shared_kept, "a pool with a deleted player is still kept"
                await all_equal()
                kept = main._shared_kept["similar pool"]
                assert len(kept[1]) == 8 and first not in [row[0] for row in kept[1]]
                await all_equal()
                assert main._shared_kept["similar pool"] is kept, "worked out anew with nobody deleted since"
            finally:
                await db.execute(text("UPDATE players SET deleted_at = NULL WHERE id = :p"), {"p": first})
                await db.commit()
    live(body)


def test_a_pool_renewed_meanwhile_stays_when_an_older_one_had_a_deleted_player(live, monkeypatch):  # noqa: F811
    """A request holds the older pool; the newer one is kept before it asks who still lives."""
    real = main._shared_answer

    async def body(sm):
        async with sm() as db:
            await ask(db, PLAYERS[0])
            began, older = main._shared_kept["similar pool"]
            gone = older[0][0]
            asker = PLAYERS[1] if gone == uuid.UUID(int=1000) else PLAYERS[0]
            newer = (began + 1, older[1:])

            async def answer(*args):
                kept = await real(*args)
                assert kept is older
                main._shared_kept["similar pool"] = newer
                return kept
            monkeypatch.setattr(main, "_shared_answer", answer)
            await db.execute(text("UPDATE players SET deleted_at = NOW() WHERE id = :p"), {"p": gone})
            await db.commit()
            try:
                assert await ask(db, asker, 10) == await old_similar(db, asker, 10)
                assert main._shared_kept.get("similar pool") is newer, "the newer pool was dropped for the older one"
            finally:
                await db.execute(text("UPDATE players SET deleted_at = NULL WHERE id = :p"), {"p": gone})
                await db.commit()
    live(body)


def test_a_pool_of_half_an_hour_is_not_given_any_more(live, monkeypatch):  # noqa: F811
    now = [1000.0]
    monkeypatch.setattr(main, "_shared_clock", lambda: now[0])

    async def body(sm):
        async with sm() as db:
            want = await old_similar(db, PLAYERS[0])
            # nobody is in the kept pool: an answer from it is empty, one from a new pool is not
            main._shared_kept["similar pool"] = (1000.0, ())
            # the last failure is a moment old: no renewal starts behind the kept pool
            now[0] += 1799
            main._shared_failed["similar pool"] = now[0]
            assert await ask(db, PLAYERS[0]) == [] != want
            assert main._shared_kept["similar pool"][0] == 1000.0 and not main._shared_tasks
            # without that failure, which would make it 503 (the next test)
            del main._shared_failed["similar pool"]
            now[0] += 1
            assert await ask(db, PLAYERS[0]) == want, "a pool of half an hour was given"
            assert main._shared_kept["similar pool"][0] == 2800.0
    live(body)


def test_a_pool_too_old_to_give_is_503_for_60_s_after_a_failure_and_then_worked_out(live, monkeypatch):  # noqa: F811
    now = [1000.0]
    monkeypatch.setattr(main, "_shared_clock", lambda: now[0])

    async def body(sm):
        async with sm() as db:
            want = await ask(db, PLAYERS[0])
            now[0] += 1800
            main._shared_failed["similar pool"] = now[0]
            for later, left in ((0, "60"), (58.5, "2"), (0.5, "1")):
                now[0] += later
                with pytest.raises(HTTPException) as no:
                    await ask(db, PLAYERS[0])
                assert (no.value.status_code, no.value.headers) == (503, {"Retry-After": left})
                assert main._shared_kept["similar pool"][0] == 1000.0 and not main._shared_tasks
            now[0] += 1
            assert await ask(db, PLAYERS[0]) == want != []
            assert main._shared_kept["similar pool"][0] == 2860.0
    live(body)


def test_a_new_name_the_lifetime_counters_and_the_asked_player_s_cards_show_at_once(live):  # noqa: F811
    async def body(sm):
        async with sm() as db:
            me, other = PLAYERS[0], PLAYERS[1]
            before = await ask(db, me, 99)        # more than the pool: all of it
            kept = main._shared_kept["similar pool"]
            for sql in ("UPDATE players SET display_name = 'New | name', bullets_hit = 990 WHERE steam_id = '%s'" % other,
                        "UPDATE match_cards SET card_name = 'Leech' WHERE player_id ="
                        " (SELECT id FROM players WHERE steam_id = '%s')" % me):
                await db.execute(text(sql))
            # not committed: this session alone sees it, and the kept pool cannot
            got = await ask(db, me, 99)
            assert got == await old_similar(db, me, 99) and got != before
            assert "New | name" in {row[0] for row in got}
            assert main._shared_kept["similar pool"] is kept, "the pool was worked out anew"
            await db.rollback()
    live(body)


def test_without_ranked_games_the_answer_is_empty_and_an_unknown_player_is_404(live):  # noqa: F811
    async def body(sm):
        async with sm() as db:
            ranked = (await db.execute(text("SELECT id FROM matches WHERE is_ranked"))).scalars().all()
            await db.execute(text("UPDATE matches SET is_ranked = false"))
            await db.commit()
            try:
                assert await ask(db, PLAYERS[0]) == [] == await old_similar(db, PLAYERS[0])
                assert main._shared_kept["similar pool"][1] == ()
                with pytest.raises(HTTPException) as no:
                    await ask(db, "nobody")
                assert no.value.status_code == 404
            finally:
                await db.rollback()
                await db.execute(text("UPDATE matches SET is_ranked = true WHERE id = ANY(CAST(:ids AS uuid[]))"),
                                 {"ids": list(ranked)})
                await db.commit()
    live(body)


def test_no_name_and_no_steam_id_is_in_what_is_kept(live):  # noqa: F811
    async def body(sm):
        async with sm() as db:
            assert await ask(db, PLAYERS[0])
            held = repr(main._shared_kept)
            assert "similar pool" in held and "Cards " not in held and not [s for s in PLAYERS if s in held]
    live(body)


def test_the_kept_pool_is_asked_for_before_the_request_s_session_is_used(live):  # noqa: F811
    """Else who waits for the work holds a connection, and the work needs one."""
    async def body(_sm):
        with pytest.raises(AttributeError):
            await main.get_similar_players(PLAYERS[0], limit=5, db=None)
        assert list(main._shared_kept) == ["similar pool"]
    live(body)
