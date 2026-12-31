"""A voided 1v1 game in the match history, GET /api/v1/players/{steam_id}/matches.

The list keeps the game and says `voided`: true exactly when the game's own
matches.invalidated_at is set. The next client reads the word in every place it
draws a 1v1 history row (plugin/HistoryVoidRules.cs): it marks the row, leaves
it out of its tallies and hides the row's XP and gold.

What the word does not say, held here too:
- a series that a member's ban ended is void, its recorded games are not: they
  keep their results and their pay, so their rows are not marked;
- xp_gained and gold_gained of a voided game stay what the game once paid. What
  a void took back stands in rows of its own and in no field of the list.

    CF_TEST_PG_DSN="postgresql+asyncpg://postgres@127.0.0.1:55432/cftest" \\
        python -m pytest backend/tests/test_history_voided_mark_pg.py
"""
import asyncio
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cf_pg  # noqa: E402
import main  # noqa: E402

A, B = "76561190000048101", "76561190000048102"   # synthetic ids, no real account
BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


async def _rows(sm, steam):
    """The player's list as the route's model writes it, {game: row}."""
    async with sm() as db:
        got = await main.get_player_matches(steam_id=steam, limit=100, offset=0, name_filter=None, db=db)
    assert all(('"voided":true' in e.model_dump_json()) is e.voided for e in got), "the client looks for the literal"
    return {e.match_id: e.model_dump(mode="json") for e in got}


async def _world(c, sm):
    """Four games of A against B, all won by A, each of them paid."""
    async with sm() as db:
        a, b = [(await main.get_or_create_player(db, s, "Mark " + s[-2:])).id for s in (A, B)]
        await db.commit()
    done, going = uuid.uuid4(), uuid.uuid4()
    for sid, status, wins, winner, at in ((done, "completed", 2, a, 20), (going, "active", 1, None, 30)):
        await c.conn.execute(
            "INSERT INTO ranked_series (id, player1_id, player2_id, status, winner_id,"
            " p1_series_wins, p2_series_wins, live_p1_points, live_p2_points,"
            " is_tournament, is_private, created_at, completed_at)"
            " VALUES ($1, $2, $3, $4, $5, $6, 0, 0, 0, false, false, $7, $8)",
            sid, a, b, status, winner, wins, BASE, BASE + timedelta(minutes=at) if winner else None)
    games = {}
    for name, series, at in (("first", done, 10), ("second", done, 20), ("going", going, 30), ("casual", None, 40)):
        games[name] = gid = uuid.uuid4()
        await c.conn.execute(
            "INSERT INTO matches (id, player1_id, player2_id, winner_id, p1_rounds_won, p2_rounds_won,"
            " p1_points_total, p2_points_total, is_ranked, series_id, p1_xp_gained, p2_xp_gained,"
            " ended_at, created_at) VALUES ($1, $2, $3, $2, 5, 2, 0, 0, $4, $5, 50, 20, $6, $6)",
            gid, a, b, series is not None, series, BASE + timedelta(minutes=at))
        for pid, amount in ((a, 7), (b, 3)):
            await c.conn.execute(
                "INSERT INTO gold_transactions (player_id, amount, reason, reference_id, created_at)"
                " VALUES ($1, $2, 'xp', $3, $4)", pid, amount, str(gid), BASE + timedelta(minutes=at))
    return games, going


async def _void(sm, gid):
    """As every writer that voids a 1v1 game does it: the mark, and what the game paid is taken back."""
    async with sm() as db:
        game = await db.get(main.Match, gid)
        game.invalidated_at, game.invalidation_reason = datetime.now(timezone.utc), "admin_reverse"
        await main._reverse_match_gold_xp(db, game)
        await db.commit()


def test_the_list_marks_a_voided_game_and_changes_nothing_else():
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("histvoid") as (c, sm):
            games, going = await _world(c, sm)
            before = {s: await _rows(sm, s) for s in (A, B)}
            for name in ("second", "casual"):
                await _void(sm, games[name])
            # a member's ban ends an open series (_ban_void_apply); its recorded game stands
            await c.conn.execute("UPDATE ranked_series SET status = 'abandoned', invalidated_at = NOW(),"
                                 " invalidation_reason = 'member_banned' WHERE id = $1", going)
            taken = await c.conn.fetchval("SELECT count(*) FROM gold_transactions WHERE reason = 'reversal'")
            return games, before, {s: await _rows(sm, s) for s in (A, B)}, taken

    games, before, after, taken = asyncio.run(go())
    assert taken == 4, "two games of two players were taken back"
    for steam, paid in ((A, (50, 7)), (B, (20, 3))):
        was, now = before[steam], after[steam]
        assert set(was) == set(now) == set(games.values()), "a voided game stays in the list"
        assert not any(r["voided"] for r in was.values())
        marked = {name for name, gid in games.items() if now[gid]["voided"]}
        assert marked == {"second", "casual"}, (steam, marked)
        for name, gid in games.items():
            assert (now[gid]["xp_gained"], now[gid]["gold_gained"]) == paid, (steam, name)
            # the Session button moves to a game that stands (sitting_head); no other key moves
            moved = {k for k in now[gid] if now[gid][k] != was[gid][k]}
            assert moved - {"sitting_head"} == ({"voided"} if name in marked else set()), (steam, name, moved)


def test_a_row_without_the_word_is_a_game_that_stands():
    word = main.MatchHistoryEntry.model_fields["voided"]
    assert (word.default, word.annotation) == (False, bool)
