"""GET /api/v1/records from kept answers, on a real PostgreSQL (RECORDS-HELD).

The OLD_ statements are the route's as they stood on server batch 2 (its text
of de6d1398), without their comments. They left the order of equal values open
but for the end of the game; here the earlier game, then its id, decides, as
in the new ones. The case is test_cards_page_pg.py's; _records_data gives its
260 games a reporting seat, telemetry, offers and removed records. Voided games,
games without a winner and a deleted player are in it already.

    LADDER_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<lane database>
"""
import asyncio
import os
import sys
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from test_cards_page_pg import CARDS, PLAYERS, case, harness, lh, live, main, models  # noqa: E402,F401

SEAT = {"single_hit": ("p1_max_single_hit", "p2_max_single_hit", True),
        "max_health": ("p1_max_health", "p2_max_health", True),
        "bounce_kill": ("p1_best_bounce_kill", "p2_best_bounce_kill", False)}
LENGTH = {"longest_game": ("DESC", 1), "shortest_game": ("ASC", 30)}
BOARDS = [*SEAT, "avg_dps", "rarest_hand", "luckiest", *LENGTH]
FIELDS = ("values", "match_ids", "dates", "steam_ids", "display_names", "steam_ids2", "names2",
          "cards", "cards2", "ratings", "ratings2", "durations", "scores")

OLD_CARDS_PER = """
cards_per AS (
    SELECT mc.match_id, mc.player_id, COUNT(*) AS n,
           BOOL_OR(LOWER(REPLACE(mc.card_name, ' ', '')) = 'grow') AS has_growth,
           COUNT(*) FILTER (WHERE mc.card_rarity = 'Rare') AS rares,
           LEFT(STRING_AGG(REPLACE(mc.card_name, '|', '/'), '|' ORDER BY mc.pick_order), 2000) AS cards
      FROM match_cards mc GROUP BY mc.match_id, mc.player_id)"""
OLD_EXCL = """NOT EXISTS (
    SELECT 1 FROM record_exclusions re WHERE re.match_id = s.match_id
       AND (re.board = :board OR re.board = '*') AND (re.player_id IS NULL OR re.player_id = s.pid))"""
OLD_DETAILS = """
       COALESCE(mm.duration_seconds, mm.match_duration) AS dur,
       CASE WHEN mm.player1_id = x.pid THEN mm.p1_rounds_won ELSE mm.p2_rounds_won END AS my_r,
       CASE WHEN mm.player1_id = x.pid THEN mm.p1_points_total ELSE mm.p2_points_total END AS my_p,
       CASE WHEN mm.player1_id = x.pid THEN mm.p2_rounds_won ELSE mm.p1_rounds_won END AS op_r,
       CASE WHEN mm.player1_id = x.pid THEN mm.p2_points_total ELSE mm.p1_points_total END AS op_p,
       p.id AS player_id, p.display_name, p.steam_id,
       gr.rating, si.name AS title, si.preview_color AS title_color,
       si.sku AS title_sku, op.display_name AS opp_name, op.steam_id AS opp_steam"""
OLD_JOINS = """
  JOIN matches mm ON mm.id = x.match_id
  JOIN players p ON p.id = x.pid AND p.deleted_at IS NULL
  LEFT JOIN players op ON op.id = x.opp
  LEFT JOIN glicko_ratings gr ON gr.player_id = p.id
  LEFT JOIN shop_items si ON si.id = p.active_title_id"""

OLD_SEAT = """
WITH {cards},
seat AS (
    SELECT m.id AS match_id, m.ended_at, m.player1_id AS pid,
           m.player2_id AS opp, m.{c1} AS metric
      FROM matches m
     WHERE m.invalidated_at IS NULL AND m.{c1} > 0
       AND m.reported_by = m.player1_id
    UNION ALL
    SELECT m.id, m.ended_at, m.player2_id, m.player1_id, m.{c2}
      FROM matches m
     WHERE m.invalidated_at IS NULL AND m.{c2} > 0
       AND m.reported_by = m.player2_id
),
qual AS (
    SELECT s.*, cp.cards
      FROM seat s
      LEFT JOIN cards_per cp
        ON cp.match_id = s.match_id AND cp.player_id = s.pid
    {qual_where}
),
best AS (
    SELECT DISTINCT ON (q.pid) q.*
      FROM qual q ORDER BY q.pid, q.metric DESC, q.ended_at ASC
)
SELECT b.metric AS val, b.ended_at, b.cards, b.match_id,
{details}
  FROM best b
{joins}
 ORDER BY b.metric DESC, b.ended_at, b.match_id LIMIT :lim
"""

OLD_AVG_DPS = """
WITH {cards},
seat AS (
    SELECT m.id AS match_id, m.ended_at, m.player1_id AS pid,
           m.player2_id AS opp, m.p1_damage_dealt AS dmg,
           COALESCE(m.duration_seconds, m.match_duration) AS dur
      FROM matches m
     WHERE m.invalidated_at IS NULL AND m.p1_damage_dealt > 0
       AND m.reported_by = m.player1_id
    UNION ALL
    SELECT m.id, m.ended_at, m.player2_id, m.player1_id,
           m.p2_damage_dealt,
           COALESCE(m.duration_seconds, m.match_duration)
      FROM matches m
     WHERE m.invalidated_at IS NULL AND m.p2_damage_dealt > 0
       AND m.reported_by = m.player2_id
),
qual AS (
    SELECT s.*, cp.cards, (s.dmg * 10.0 / s.dur) AS dps10
      FROM seat s
      LEFT JOIN cards_per cp
        ON cp.match_id = s.match_id AND cp.player_id = s.pid
     WHERE s.dur >= 120 AND NOT COALESCE(cp.has_growth, FALSE)
       AND {excl}
),
best AS (
    SELECT DISTINCT ON (q.pid) q.*
      FROM qual q ORDER BY q.pid, q.dps10 DESC, q.ended_at ASC
)
SELECT ROUND(b.dps10)::int AS val, b.ended_at, b.cards, b.match_id,
{details}
  FROM best b
{joins}
 ORDER BY b.dps10 DESC, b.ended_at, b.match_id LIMIT :lim
"""

OLD_RAREST = """
WITH {cards},
seat AS (
    SELECT m.id AS match_id, m.ended_at, m.player1_id AS pid, m.player2_id AS opp
      FROM matches m WHERE m.invalidated_at IS NULL
       AND m.reported_by = m.player1_id
    UNION ALL
    SELECT m.id, m.ended_at, m.player2_id, m.player1_id
      FROM matches m WHERE m.invalidated_at IS NULL
       AND m.reported_by = m.player2_id
),
qual AS (
    SELECT s.*, cp.cards, cp.n, cp.rares,
           (cp.rares * 100.0 / cp.n) AS pct
      FROM seat s
      JOIN cards_per cp
        ON cp.match_id = s.match_id AND cp.player_id = s.pid
     WHERE cp.n >= 4 AND cp.rares > 0
       AND {excl}
),
best AS (
    SELECT DISTINCT ON (q.pid) q.*
      FROM qual q ORDER BY q.pid, q.pct DESC, q.n DESC, q.ended_at ASC
)
SELECT ROUND(b.pct)::int AS val, b.ended_at, b.cards, b.match_id,
{details}
  FROM best b
{joins}
 ORDER BY b.pct DESC, b.n DESC, b.ended_at, b.match_id LIMIT :lim
"""

OLD_LUCKIEST = """
WITH rarity_map AS (
    SELECT v.card_name,
           MODE() WITHIN GROUP (ORDER BY v.card_rarity) AS rarity
      FROM (SELECT DISTINCT mc.match_id, mc.player_id,
                   mc.card_name, mc.card_rarity
              FROM match_cards mc
              JOIN matches mv ON mv.id = mc.match_id
                   AND mv.invalidated_at IS NULL
             WHERE mc.card_rarity IS NOT NULL
               AND mc.card_rarity <> 'Unknown'
               AND mc.player_id = mv.reported_by
               AND NOT EXISTS (SELECT 1 FROM record_exclusions rex
                                WHERE rex.match_id = mc.match_id)) v
     GROUP BY v.card_name
),
dedup AS (
    SELECT DISTINCT co.match_id, co.player_id, co.round_number, co.card_name
      FROM card_offers co
),
counted AS (
    SELECT d.*, COUNT(*) OVER (
        PARTITION BY d.match_id, d.player_id, d.round_number) AS round_size
      FROM dedup d
),
offer_stats AS (
    SELECT c.match_id, c.player_id, COUNT(*) AS n,
           COUNT(*) FILTER (WHERE rm.rarity = 'Rare') AS rares,
           LEFT(STRING_AGG(REPLACE(c.card_name, '|', '/'), '|'
                      ORDER BY c.round_number, c.card_name), 2000) AS cards
      FROM counted c
      LEFT JOIN rarity_map rm ON rm.card_name = c.card_name
     WHERE c.round_size >= 3
     GROUP BY c.match_id, c.player_id
),
seat AS (
    SELECT m.id AS match_id, m.ended_at, m.player1_id AS pid, m.player2_id AS opp
      FROM matches m WHERE m.invalidated_at IS NULL
       AND m.reported_by = m.player1_id
    UNION ALL
    SELECT m.id, m.ended_at, m.player2_id, m.player1_id
      FROM matches m WHERE m.invalidated_at IS NULL
       AND m.reported_by = m.player2_id
),
qual AS (
    SELECT s.*, os.cards, os.n, os.rares,
           (os.rares * 100.0 / os.n) AS pct
      FROM seat s
      JOIN offer_stats os
        ON os.match_id = s.match_id AND os.player_id = s.pid
     WHERE os.n >= 8 AND os.rares > 0
       AND {excl}
)
SELECT ROUND(q.pct)::int AS val, q.ended_at, q.cards, q.match_id,
{details}
  FROM qual q
{joins}
 ORDER BY q.pct DESC, q.n DESC, q.ended_at, q.match_id LIMIT :lim
"""

OLD_LENGTH = """
WITH {cards}
SELECT COALESCE(m.duration_seconds, m.match_duration) AS val,
       COALESCE(m.duration_seconds, m.match_duration) AS dur,
       m.p1_rounds_won AS my_r, m.p1_points_total AS my_p,
       m.p2_rounds_won AS op_r, m.p2_points_total AS op_p,
       m.ended_at, m.id AS match_id,
       p1.id AS player_id, p1.display_name, p1.steam_id,
       gr.rating, si.name AS title, si.preview_color AS title_color,
       si.sku AS title_sku,
       p2.display_name AS opp_name,
       p2.steam_id AS opp_steam,
       cp1.cards AS cards, cp2.cards AS cards2,
       gr2.rating AS rating2
  FROM matches m
  JOIN players p1 ON p1.id = m.player1_id AND p1.deleted_at IS NULL
  JOIN players p2 ON p2.id = m.player2_id AND p2.deleted_at IS NULL
  LEFT JOIN cards_per cp1 ON cp1.match_id = m.id AND cp1.player_id = m.player1_id
  LEFT JOIN cards_per cp2 ON cp2.match_id = m.id AND cp2.player_id = m.player2_id
  LEFT JOIN glicko_ratings gr ON gr.player_id = p1.id
  LEFT JOIN glicko_ratings gr2 ON gr2.player_id = p2.id
  LEFT JOIN shop_items si ON si.id = p1.active_title_id
 WHERE m.invalidated_at IS NULL AND m.winner_id IS NOT NULL
   AND COALESCE(m.duration_seconds, m.match_duration) >= :floor
   AND COALESCE(m.duration_seconds, m.match_duration) <= 21600
   AND NOT EXISTS (
        SELECT 1 FROM record_exclusions re
         WHERE re.match_id = m.id
           AND (re.board = :board OR re.board = '*')
           AND (re.player_id IS NULL
                OR re.player_id IN (m.player1_id, m.player2_id)))
 ORDER BY val {order}, m.ended_at, m.id LIMIT :lim
"""

OLD = {**dict.fromkeys(SEAT, OLD_SEAT), "avg_dps": OLD_AVG_DPS, "rarest_hand": OLD_RAREST,
       "luckiest": OLD_LUCKIEST, **dict.fromkeys(LENGTH, OLD_LENGTH)}


async def old_board(db, board, limit):
    """What the old statement gives, as the answer's fields."""
    alias = "q." if board == "luckiest" else "b."
    c1, c2, qualified = SEAT.get(board, ("", "", False))
    order, floor = LENGTH.get(board, ("", None))
    where = "WHERE {excl}" + (" AND COALESCE(cp.n, 0) <= 5 AND NOT COALESCE(cp.has_growth, FALSE)" if qualified else "")
    sql = OLD[board]
    for mark, put in (("{qual_where}", where), ("{cards}", OLD_CARDS_PER), ("{excl}", OLD_EXCL), ("{c1}", c1), ("{c2}", c2),
                      ("{details}", OLD_DETAILS.replace("x.", alias)), ("{joins}", OLD_JOINS.replace("x.", alias)),
                      ("{order}", order)):
        sql = sql.replace(mark, put)
    params = {"board": board, "lim": limit, **({"floor": floor} if floor else {})}
    rows = (await db.execute(text(sql), params)).mappings().all()
    return {
        "values": [int(r["val"]) for r in rows], "match_ids": [str(r["match_id"]) for r in rows],
        "dates": [r["ended_at"].isoformat() for r in rows],
        "steam_ids": [r["steam_id"] for r in rows], "display_names": [r["display_name"] for r in rows],
        "steam_ids2": [r["opp_steam"] for r in rows], "names2": [r["opp_name"] for r in rows],
        "cards": [r["cards"] or "" for r in rows], "cards2": [r.get("cards2") or "" for r in rows],
        "ratings": [int(r["rating"] or 0) for r in rows], "ratings2": [int(r.get("rating2") or 0) for r in rows],
        "durations": [int(r["dur"]) for r in rows], "scores": [main._rec_half_pair(r) for r in rows]}


async def ask(db, board, limit=10):
    got = await main.get_records_board(board=board, limit=limit, db=db)
    assert got.board == board
    return got


def fields(got):
    return {f: getattr(got, f) for f in FIELDS}


async def _records_data(schema):
    engine = harness.bound_engine(lh.DSN, schema)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            # one order of picks a game and player, and some builds with the growth card
            await db.execute(text("UPDATE match_cards SET pick_order = 10 WHERE card_name = 'Tie A'"))
            await db.execute(text("UPDATE match_cards SET pick_order = 11 WHERE card_name = 'tie c'"))
            await db.execute(text("UPDATE match_cards SET card_name = 'Grow' WHERE card_name = 'Drill Ammo' AND pick_order = 1"))
            games = (await db.execute(select(models.Match).order_by(models.Match.ended_at))).scalars().all()
            offers = []
            for n, m in enumerate(games):
                m.reported_by = m.player2_id if n % 3 == 0 else m.player1_id
                m.duration_seconds, m.match_duration = (None if n % 17 == 0 else 20 + n * 97 % 1500), 300
                m.p1_points_total, m.p2_points_total = n % 3, n % 2
                for seat, by in (("p1", 37), ("p2", 53)):
                    setattr(m, seat + "_max_single_hit", None if n % 13 == 0 else 40 + n * by % 60)
                    setattr(m, seat + "_max_health", 100 + n * by % 45)
                    setattr(m, seat + "_best_bounce_kill", n * by % 9)
                    setattr(m, seat + "_damage_dealt", 500 + n * by % 3000)
                if n % 4 != 3:      # the others keep rounds of two cards at most, which do not count
                    offers += [models.CardOffer(match_id=m.id, player_id=m.reported_by, round_number=r,
                                                card_name=CARDS[(n * r + 3 * k) % 10], was_picked=False)
                               for r in (1, 2, 3, 4) for k in range(3 + n % 3)]
            db.add_all(offers)
            db.add_all([models.GlickoRating(player_id=uuid.UUID(int=1000 + n), rating=1500.0 + n) for n in range(9)])
            await db.flush()
            for n in range(2, 80, 3):       # records removed: of a board or of all, of one seat or of both
                m = games[n]
                await remove(db, "*" if n % 5 == 0 else BOARDS[n % 8], m.id,
                             (None, m.player1_id, m.player2_id)[n % 7 % 3])
            await db.commit()
    finally:
        await engine.dispose()


async def remove(db, board, match_id, player_id):
    await db.execute(text("INSERT INTO record_exclusions (board, match_id, player_id, created_by)"
                          " VALUES (:b, CAST(:m AS uuid), CAST(:p AS uuid), 'test')"),
                     {"b": board, "m": str(match_id), "p": str(player_id) if player_id else None})


@pytest.fixture(scope="module", autouse=True)
def records(case):          # noqa: F811
    asyncio.run(_records_data(case))


@pytest.mark.parametrize("board", BOARDS)
def test_a_board_is_what_the_old_statement_gave_at_every_limit(live, board):  # noqa: F811
    async def body(sm):
        async with sm() as db:
            for limit in range(1, 26):
                want = await old_board(db, board, limit)
                assert len(want["values"]) >= min(limit, 10), (limit, len(want["values"]))
                assert fields(await ask(db, board, limit)) == want, limit
            assert list(main._shared_kept) == [f"records {board}"]
    live(body)


def test_a_board_of_more_than_twenty_five_players_is_given_in_full(live):  # noqa: F811
    """The data above put thirteen players at most on a board that has one place a player, so one cut short
    there passes. Here sixteen more hold a game each, taken away again (the accounts stay, without a game)."""
    more = [uuid.UUID(int=2000 + n) for n in range(16)]
    games = [uuid.UUID(int=7000 + n) for n in range(16)]

    async def body(sm):
        async with sm() as db:
            db.add_all([models.Player(id=p, steam_id="765611904280001%02d" % n, display_name="More %02d" % n)
                        for n, p in enumerate(more)])
            await db.flush()
            db.add_all([models.Match(
                id=games[n], player1_id=p, player2_id=uuid.UUID(int=1000), winner_id=p, reported_by=p,
                p1_rounds_won=5, p2_rounds_won=1, p1_max_single_hit=30 + n, p1_max_health=90 + n,
                p1_best_bounce_kill=1 + n % 3, p1_damage_dealt=4000 + 10 * n, duration_seconds=400,
                photon_room_id="records-more-%d" % n, ended_at=datetime(2026, 12, 19, 1, n, tzinfo=timezone.utc))
                for n, p in enumerate(more)])
            await db.flush()
            db.add_all([models.MatchCard(match_id=games[n], player_id=p, card_name=CARDS[k], pick_order=k + 1,
                                         round_number=k + 1, card_rarity="Common" if k else "Rare")
                        for n, p in enumerate(more) for k in range(4)])
            await db.commit()
            try:
                for board in (*SEAT, "avg_dps", "rarest_hand"):
                    for limit in (14, 25):
                        want = await old_board(db, board, limit)
                        assert len(set(want["steam_ids"])) == len(want["values"]) == limit, (board, limit)
                        assert fields(await ask(db, board, limit)) == want, (board, limit)
            finally:
                await db.rollback()
                for table, key in (("match_cards", "match_id"), ("matches", "id")):
                    await db.execute(text(f"DELETE FROM {table} WHERE {key} = ANY(CAST(:ids AS uuid[]))"),
                                     {"ids": [str(g) for g in games]})
                await db.commit()
    live(body)


@pytest.mark.parametrize("board", [*SEAT, "avg_dps", "rarest_hand"])
def test_of_one_player_s_equal_best_games_of_one_moment_the_smallest_id_stands(live, board):  # noqa: F811
    """The holder's best game stands six times, equal in all but its id and room, the copies written in no
    order of their ids: the board shows the smallest id, once. The order asked for is written out here."""
    twins = [uuid.UUID(int=n) for n in (4005, 4009, 4001, 4007, 4003)]

    async def body(sm):
        async with sm() as db:
            before = await ask(db, board, 25)
            try:
                for twin in twins:
                    who = {"m": before.match_ids[0], "t": str(twin)}
                    await db.execute(text(
                        "INSERT INTO matches SELECT (jsonb_populate_record(m, jsonb_build_object("
                        "'id', CAST(:t AS text), 'photon_room_id', CAST(:t AS text)))).*"
                        " FROM matches m WHERE m.id = CAST(:m AS uuid)"), who)
                    await db.execute(text(
                        "INSERT INTO match_cards SELECT (jsonb_populate_record(c, jsonb_build_object("
                        "'id', gen_random_uuid(), 'match_id', CAST(:t AS text)))).*"
                        " FROM match_cards c WHERE c.match_id = CAST(:m AS uuid)"), who)
                await db.commit()
                main._shared_kept.clear()
                got = await ask(db, board, 25)
                assert got.match_ids == [str(uuid.UUID(int=4001)), *before.match_ids[1:]]
                assert got.steam_ids == before.steam_ids and got.values == before.values
            finally:
                await db.rollback()
                for table, key in (("match_cards", "match_id"), ("matches", "id")):
                    await db.execute(text(f"DELETE FROM {table} WHERE {key} = ANY(CAST(:ids AS uuid[]))"),
                                     {"ids": [str(t) for t in twins]})
                await db.commit()
    live(body)


def test_what_is_voided_removed_or_deleted_leaves_at_once_and_a_new_name_title_and_rating_show(live):  # noqa: F811
    async def body(sm):
        async with sm() as db:
            before = await ask(db, "single_hit", 25)
            kept = main._shared_kept["records single_hit"]
            void, removed, fourth = before.match_ids[0], before.match_ids[1], before.steam_ids[3]
            title = (await db.execute(text("SELECT id, name FROM shop_items ORDER BY id LIMIT 1"))).one()
            who = {"s": fourth}
            old = (await db.execute(text("SELECT p.display_name, p.active_title_id, gr.rating FROM players p"
                                         " LEFT JOIN glicko_ratings gr ON gr.player_id = p.id WHERE p.steam_id = :s"), who)).one()
            await db.execute(text("UPDATE matches SET invalidated_at = NOW() WHERE id = CAST(:m AS uuid)"), {"m": void})
            await remove(db, "single_hit", removed, None)
            await db.execute(text("UPDATE players SET deleted_at = NOW() WHERE steam_id = :s"), {"s": before.steam_ids[2]})
            await db.execute(text("UPDATE players SET display_name = 'New name', active_title_id = :t WHERE steam_id = :s"),
                             {**who, "t": title.id})
            await db.execute(text("INSERT INTO glicko_ratings (player_id, rating, rating_deviation, volatility, games_in_period,"
                                  " last_calculated, updated_at) SELECT id, 1777, 350, 0.06, 0, NOW(), NOW() FROM players"
                                  " WHERE steam_id = :s ON CONFLICT (player_id) DO UPDATE SET rating = 1777"), who)
            await db.commit()
            try:
                got = await ask(db, "single_hit", 25)
                assert main._shared_kept["records single_hit"] is kept, "the board was worked out anew"
                assert got.match_ids == before.match_ids[3:]
                assert (got.display_names[0], got.titles[0], got.ratings[0]) == ("New name", title.name, 1777)
                assert before.display_names[3] != "New name" and before.titles[3] == ""
                assert got.values == before.values[3:] and got.cards == before.cards[3:]
            finally:
                await db.execute(text("UPDATE matches SET invalidated_at = NULL WHERE id = CAST(:m AS uuid)"), {"m": void})
                await db.execute(text("DELETE FROM record_exclusions WHERE board = 'single_hit' AND player_id IS NULL"
                                      " AND match_id = CAST(:m AS uuid)"), {"m": removed})
                await db.execute(text("UPDATE players SET deleted_at = NULL WHERE steam_id = :s"), {"s": before.steam_ids[2]})
                await db.execute(text("UPDATE players SET display_name = :n, active_title_id = :t WHERE steam_id = :s"),
                                 {**who, "n": old.display_name, "t": old.active_title_id})
                await db.execute(text("DELETE FROM glicko_ratings WHERE player_id ="
                                      " (SELECT id FROM players WHERE steam_id = :s)"), who)
                if old.rating is not None:
                    await db.execute(text("INSERT INTO glicko_ratings (player_id, rating, rating_deviation, volatility,"
                                          " games_in_period, last_calculated, updated_at) SELECT id, :r, 350, 0.06, 0,"
                                          " NOW(), NOW() FROM players WHERE steam_id = :s"), {**who, "r": old.rating})
                await db.commit()
    live(body)


def test_on_a_length_board_the_opponent_counts_as_the_player_does(live):  # noqa: F811
    async def body(sm):
        async with sm() as db:
            before = await ask(db, "longest_game", 25)
            single = await ask(db, "single_hit", 25)
            gone = next(s for s in before.steam_ids2 if s in single.steam_ids2)     # an opponent on both boards
            last = next(i for i in range(24, 0, -1) if gone not in (before.steam_ids[i], before.steam_ids2[i]))
            opp = (await db.execute(text("SELECT player2_id FROM matches WHERE id = CAST(:m AS uuid)"),
                                    {"m": before.match_ids[last]})).scalar_one()
            await db.execute(text("UPDATE players SET deleted_at = NOW() WHERE steam_id = :s"), {"s": gone})
            await remove(db, "longest_game", before.match_ids[last], opp)
            await db.commit()
            try:
                got = await ask(db, "longest_game", 25)
                assert gone not in got.steam_ids + got.steam_ids2
                assert before.match_ids[last] not in got.match_ids
                assert len(got.match_ids) == 25, "no spare rank moved up"
                assert fields(await ask(db, "longest_game")) == await old_board(db, "longest_game", 10)
                # on a seat board only the holder's own account counts
                assert fields(await ask(db, "single_hit")) == await old_board(db, "single_hit", 10)
            finally:
                await db.execute(text("UPDATE players SET deleted_at = NULL WHERE steam_id = :s"), {"s": gone})
                await db.execute(text("DELETE FROM record_exclusions WHERE board = 'longest_game' AND created_by = 'test'"
                                      " AND match_id = CAST(:m AS uuid) AND player_id = :p"),
                                 {"m": before.match_ids[last], "p": opp})
                await db.commit()
    live(body)


def test_how_old_a_board_may_be_ten_minutes_thirty_and_not_more(live, monkeypatch):  # noqa: F811
    """Three ages on this test's clock. Below ten minutes the kept board is given and nothing starts; from
    ten to thirty the old one is given and a renewal runs behind it; at thirty the caller waits for the new."""
    now = [1000.0]
    monkeypatch.setattr(main, "_shared_clock", lambda: now[0])
    a, b = uuid.UUID(int=1000), uuid.UUID(int=1001)
    ids = [uuid.UUID(int=9997 + n) for n in range(3)]

    async def record(db, n):
        db.add(models.Match(id=ids[n], player1_id=a, player2_id=b, winner_id=a, reported_by=a,
                            p1_rounds_won=5, p2_rounds_won=1, p1_max_single_hit=5000 + n, duration_seconds=400,
                            photon_room_id="records-new-%d" % n, ended_at=datetime(2026, 12, 20 + n, tzinfo=timezone.utc)))
        await db.commit()

    @asynccontextmanager
    async def behind():
        """Inside it a renewal can start and cannot end, for the test holds the turn; behind it that renewal has ended."""
        async with main._shared_turn:
            yield
            started = list(main._shared_tasks)
        assert started == ["records single_hit"], "no renewal started"
        await asyncio.gather(*main._shared_tasks.values())

    async def body(sm):
        async with sm() as db:
            async def values():
                return (await ask(db, "single_hit")).values
            before = await values()
            try:
                await record(db, 0)
                now[0] += main.SHARED_FRESH_S - 1
                assert await values() == before and not main._shared_tasks
                now[0] += 1
                async with behind():        # a caller that waits for the renewal ends in the TimeoutError
                    assert await asyncio.wait_for(values(), 60) == before, "ten minutes: the board changed"
                assert (await values())[0] == 5000
                await record(db, 1)
                now[0] += main._RECORDS_KEEP_S - 1
                async with behind():
                    assert (await asyncio.wait_for(values(), 60))[0] == 5000, "below thirty minutes: the board changed"
                assert (await values())[0] == 5001
                await record(db, 2)
                now[0] += main._RECORDS_KEEP_S
                assert (await values())[0] == 5002, "a board of thirty minutes was given"
                assert main._RECORDS_KEEP_S == 1800
            finally:
                await db.execute(text("DELETE FROM matches WHERE photon_room_id LIKE 'records-new-%'"))
                await db.commit()
    live(body)


def test_an_unknown_board_is_refused_and_leaves_no_key(live):  # noqa: F811
    async def body(sm):
        for board in ("", "*", "records", "single_hit ", "SINGLE_HIT"):
            with pytest.raises(HTTPException) as refused:
                await main.get_records_board(board=board, limit=10, db=None)
            assert refused.value.status_code == 400
        assert not main._shared_kept and not main._shared_tasks
    live(body)


def test_no_name_and_no_steam_id_is_in_what_is_kept(live):  # noqa: F811
    async def body(sm):
        async with sm() as db:
            for board in BOARDS:
                await ask(db, board)
        assert sorted(main._shared_kept) == sorted(f"records {b}" for b in BOARDS)
        held = repr(main._shared_kept)
        assert "Homing" in held and "Cards " not in held and not [s for s in PLAYERS if s in held]
        assert max(len(value) for _at, value in main._shared_kept.values()) == main._RECORDS_KEPT
    live(body)
