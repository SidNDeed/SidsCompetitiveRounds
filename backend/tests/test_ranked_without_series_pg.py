"""The 1v1 board's five statements ask "is there any ranked game without a
series?" before they join every player to every game (migration 489).

The question is main._ANY_RANKED_GAME_WITHOUT_SERIES_SQL, and it stands in the
WHERE of the part that holds the join. This file checks, on PostgreSQL:

  - THE ANSWERS. Every answer the five statements feed is taken twice from one
    filled database: with the shipped text, and with the text of before (the
    question taken out, which is what the statements said until 489). The two
    must be equal, once with no such game and once with one planted, and both
    must be the numbers written out here, so two equal wrong answers fail too.
  - THE WORK. EXPLAIN ANALYZE of each statement as its caller sent it: with no
    such game the join's reading of `matches` is never run and the question is
    answered by 489's index; with one planted the join runs. The second half is
    what shows that the first can fail.

The schema is the connect-failure lane's full replayed build (cf_pg.case).
CF_TEST_PG_DSN names the database; unset and not waived
(CF_TEST_PG_OPTOUT=1), every live case FAILS (cf_pg.require_live_pg).
"""
import asyncio
import inspect
import json
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

import main  # noqa: E402
import cf_pg  # noqa: E402

INDEX = "idx_matches_ranked_no_series"
JOIN = "matches m ON (m.player1_id = p.id OR m.player2_id = p.id)"

# Synthetic Steam ids at the very end of the individual-account range, so that
# the player cards' pool admits them: no real account.
STEAM = {n: str(76561202255233023 - i) for i, n in enumerate("abcdef")}
# d has no series at all; f was last seen 200 days ago.
RATING = {"a": 2100.0, "b": 2000.0, "c": 1900.0, "d": 2500.0, "e": 1800.0, "f": 2200.0}
# (winner, loser, how many completed series)
SERIES = (("a", "b", 5), ("c", "e", 3), ("f", "e", 1))
# The planted game: ranked, no series, d beats e.

# What the answers must be, by hand. A board row: (name, games, wins, losses).
WANT = {
    False: {
        "board1": [("a", 5, 5, 0), ("b", 5, 0, 5), ("c", 3, 3, 0), ("e", 4, 0, 4)],
        "board1_all": [("f", 1, 1, 0), ("a", 5, 5, 0), ("b", 5, 0, 5), ("c", 3, 3, 0), ("e", 4, 0, 4)],
        "board5": [("a", 5, 5, 0), ("b", 5, 0, 5)],
        "podium": ["a", "b", "c"],
        "standing": {"a": (1, 4), "d": (0, 4), "e": (4, 4)},
        "ranks": {"a": 1, "b": 2},
    },
    True: {
        "board1": [("d", 1, 1, 0), ("a", 5, 5, 0), ("b", 5, 0, 5), ("c", 3, 3, 0), ("e", 5, 0, 5)],
        "board1_all": [("d", 1, 1, 0), ("f", 1, 1, 0), ("a", 5, 5, 0), ("b", 5, 0, 5), ("c", 3, 3, 0),
                       ("e", 5, 0, 5)],
        "board5": [("a", 5, 5, 0), ("b", 5, 0, 5), ("e", 5, 0, 5)],
        "podium": ["d", "a", "b"],
        "standing": {"a": (2, 5), "d": (1, 5), "e": (5, 5)},
        "ranks": {"a": 1, "b": 2, "e": 3},
    },
}


async def _seed(c, sm, *, planted, games):
    """The players, their ratings and series, `games` games that are not the
    question's subject (every second one ranked with a series, the others
    casual without one), and the planted game when asked. {name: player id}."""
    now = datetime.now(timezone.utc)
    ids = {}
    async with sm() as db:
        for n, steam in STEAM.items():
            ids[n] = (await main.get_or_create_player(db, steam, "Player " + n)).id
        await db.commit()
    for n, pid in ids.items():
        await c.conn.execute(
            "UPDATE players SET last_seen = $2, mod_seen_at = $2 WHERE id = $1",
            pid, now - timedelta(days=200 if n == "f" else 1))
        await c.conn.execute(
            "INSERT INTO glicko_ratings (player_id, rating, rating_deviation, volatility,"
            " games_in_period, last_calculated, updated_at) VALUES ($1, $2, 60, 0.06, 0, $3, $3)"
            " ON CONFLICT (player_id) DO UPDATE SET rating = EXCLUDED.rating", pid, RATING[n], now)
    series = None
    for winner, loser, count in SERIES:
        for k in range(count):
            series = uuid.uuid4()
            at = now - timedelta(hours=k + 1)
            await c.conn.execute(
                "INSERT INTO ranked_series (id, player1_id, player2_id, status, winner_id,"
                " p1_series_wins, p2_series_wins, live_p1_points, live_p2_points,"
                " is_tournament, is_private, created_at, completed_at)"
                " VALUES ($1, $2, $3, 'completed', $2, 2, 0, 0, 0, false, false, $4, $4)",
                series, ids[winner], ids[loser], at)
    await c.conn.execute(
        "INSERT INTO matches (id, player1_id, player2_id, winner_id, p1_rounds_won, p2_rounds_won,"
        " p1_points_total, p2_points_total, is_ranked, series_id, ended_at, created_at)"
        " SELECT gen_random_uuid(), CAST($1 AS uuid), CAST($2 AS uuid), CAST($1 AS uuid), 3, 1, 0, 0,"
        "        g % 2 = 0, CASE WHEN g % 2 = 0 THEN CAST($3 AS uuid) END,"
        "        now() - make_interval(mins => g), now() - make_interval(mins => g)"
        "   FROM generate_series(1, CAST($4 AS integer)) g", ids["f"], ids["e"], series, games)
    if planted:
        await c.conn.execute(
            "INSERT INTO matches (id, player1_id, player2_id, winner_id, p1_rounds_won, p2_rounds_won,"
            " p1_points_total, p2_points_total, is_ranked, series_id, ended_at, created_at)"
            " VALUES ($1, $2, $3, $3, 1, 3, 0, 0, true, NULL, $4, $4)",
            uuid.uuid4(), ids["e"], ids["d"], now - timedelta(days=2))
    await c.conn.execute("ANALYZE matches")
    return ids


class _Recorder:
    """An AsyncSession proxy that keeps every statement that asks the question."""

    def __init__(self, inner):
        self._inner, self.kept = inner, []

    async def execute(self, clause, params=None, **kw):
        sql = getattr(clause, "text", None)
        if isinstance(sql, str) and main._ANY_RANKED_GAME_WITHOUT_SERIES_SQL in sql:
            self.kept.append((sql, dict(params)))
        return await self._inner.execute(clause, params, **kw)

    def __getattr__(self, item):
        return getattr(self._inner, item)


async def _answers(db):
    """Every answer the five statements feed: {name: value}, whole answers as
    their JSON text (the leaderboard's own read time is left out)."""
    out = {}
    for key, least, everyone in (("board1", 1, False), ("board1_all", 1, True), ("board5", 5, False)):
        r = await main.get_leaderboard(limit=50, offset=0, min_matches=least,
                                       include_inactive=everyone, db=db)
        out[key] = r.model_dump_json(exclude={"last_updated"})
    main._podium_cache.update({"at": 0.0, "ok": False, "ids": [], "map": {}, "refresh_failed": False})
    out["podium"] = list(await main._podium_player_ids(db))
    for n in ("a", "d", "e"):
        r = await main.get_player_stats(steam_id=STEAM[n], viewer_steam_id=None, db=db)
        out["page_" + n] = r.model_dump_json()
    main._PC_BOARD_RANKS_CACHE.clear()
    out["ranks"] = dict(await main._pc_board_ranks(db, min_matches=5,
                                                   active_days=main.LEADERBOARD_ACTIVE_DAYS))
    rows = (await db.execute(text(main._PC_SNAPSHOT_SELECT_SQL),
                             {"min_matches": 5, "active_days": main.LEADERBOARD_ACTIVE_DAYS})).mappings().all()
    out["snapshot"] = [{k: str(v) for k, v in r.items()} for r in rows]
    return out


@pytest.fixture
def _isolated(monkeypatch):
    """No title grant (it opens a session of its own on the api's database),
    and the module's two caches as they were afterwards."""
    async def _no_grant(player_ids):
        return None
    monkeypatch.setattr(main, "_grant_podium_titles", _no_grant)
    monkeypatch.setattr(main, "_podium_cache", dict(main._podium_cache))
    monkeypatch.setattr(main, "_PC_BOARD_RANKS_CACHE", {})
    monkeypatch.setattr(main, "_rank_colors_cache", {"at": 0.0, "ok": False, "map": {}, "failed_at": None})
    return monkeypatch


def _without_the_question(sql):
    asked = " WHERE " + main._ANY_RANKED_GAME_WITHOUT_SERIES_SQL + " "
    flat = " ".join(sql.split())
    assert flat.count(asked) == 1, flat.count(asked)
    return flat.replace(asked, " ")


def _put_the_old_texts_back(mp):
    """The five statements as they were. The three built inside a handler read
    the constant when they run: `WHERE true` is the join without a question."""
    mp.setattr(main, "_PODIUM_QUERY", _without_the_question(main._PODIUM_QUERY))
    mp.setattr(main, "_PC_BOARD_RANKS_SQL", _without_the_question(main._PC_BOARD_RANKS_SQL))
    mp.setattr(main, "_PC_SNAPSHOT_SELECT_SQL", _without_the_question(main._PC_SNAPSHOT_SELECT_SQL))
    mp.setattr(main, "_ANY_RANKED_GAME_WITHOUT_SERIES_SQL", "true")


@pytest.mark.parametrize("planted", [False, True], ids=["no_such_game", "one_planted"])
def test_every_answer_is_the_one_of_before(planted, _isolated):
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rws489") as (c, sm):
            ids = await _seed(c, sm, planted=planted, games=6)
            async with sm() as db:
                new = await _answers(db)
            _put_the_old_texts_back(_isolated)
            async with sm() as db:
                old = await _answers(db)
            return {str(v): k for k, v in ids.items()}, new, old

    name_of, new, old = asyncio.run(go())
    assert set(new) == set(old)
    for key in new:
        assert new[key] == old[key], key

    want = WANT[planted]
    by_steam = {v: k for k, v in STEAM.items()}
    for key in ("board1", "board1_all", "board5"):
        got = json.loads(new[key])
        assert [(by_steam[e["steam_id"]], e["total_matches"], e["wins"], e["losses"])
                for e in got["entries"]] == want[key], key
        assert got["total_players"] == len(want[key]), key
    assert [name_of[p] for p in new["podium"]] == want["podium"]
    for n, standing in want["standing"].items():
        page = json.loads(new["page_" + n])
        assert (page["standing"], page["standing_population"]) == standing, n
    assert {name_of[p]: r for p, r in new["ranks"].items()} == want["ranks"]
    assert {name_of[r["player_id"]]: int(r["board_rank"]) for r in new["snapshot"]
            if r["board_rank"] != "None"} == want["ranks"]


def _nodes(plan):
    yield plan
    for child in plan.get("Plans", ()):
        yield from _nodes(child)


@pytest.mark.parametrize("planted", [False, True], ids=["no_such_game", "one_planted"])
def test_the_join_runs_only_when_there_is_such_a_game(planted, _isolated):
    """3000 other games, half of them ranked and half without a series, so the
    planner expects the question's games to be common, as on the primary."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("rws489") as (c, sm):
            await _seed(c, sm, planted=planted, games=3000)
            async with sm() as inner:
                db = _Recorder(inner)
                await _answers(db)
                plans = []
                for sql, params in db.kept:
                    got = (await inner.execute(text("EXPLAIN (ANALYZE, FORMAT JSON) " + sql), params)).scalar()
                    got = json.loads(got) if isinstance(got, (str, bytes)) else got
                    plans.append((sql, got[0]["Plan"]))
                return plans

    plans = asyncio.run(go())
    # three boards of two statements, the podium, three pages, the ranks, the snapshot
    assert len(plans) == 12, len(plans)
    assert len({sql for sql, _plan in plans}) == 6
    for sql, plan in plans:
        nodes = list(_nodes(plan))
        joined = [n for n in nodes if n.get("Alias") == "m"]
        asked = [n for n in nodes if n.get("Alias") == "matches"]
        assert joined, sql
        assert [(n.get("Index Name"), n["Actual Loops"]) for n in asked] == [(INDEX, 1)], (sql, asked)
        ran = any(n["Actual Loops"] > 0 for n in joined)
        assert ran is planted, (sql, joined)


def test_every_join_of_all_players_to_all_games_asks_first():
    """The sweep: five such joins stand in main.py, and each has the question
    as its WHERE. A sixth, or one that lost its question, fails here."""
    src = " ".join(inspect.getsource(main).split())
    joins = [m.end() for m in re.finditer(re.escape(JOIN), src)]
    assert len(joins) == 5, len(joins)
    tail = (" AND m.is_ranked = true AND m.series_id IS NULL AND m.invalidated_at IS NULL"
            " WHERE {_ANY_RANKED_GAME_WITHOUT_SERIES_SQL} GROUP BY p.id")
    for at in joins:
        assert src[at:at + len(tail)] == tail, src[at:at + 200]


def test_the_model_declares_the_migrations_index():
    got = [i for i in main.Match.__table__.indexes if i.name == INDEX]
    assert len(got) == 1 and [c.name for c in got[0].columns] == ["id"] and not got[0].unique
    where = str(got[0].dialect_options["postgresql"]["where"])
    with open(os.path.join(cf_pg.SQL_DIR, "489_matches_ranked_no_series_index.sql"), encoding="utf-8") as f:
        sql = " ".join(line for line in f.read().splitlines() if not line.startswith("--"))
    assert ("CREATE INDEX CONCURRENTLY IF NOT EXISTS %s ON matches (id) WHERE %s;" % (INDEX, where)
            in " ".join(sql.split()))
