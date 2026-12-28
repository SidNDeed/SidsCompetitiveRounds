"""A player's match list, the old text against the new, on PostgreSQL.

GET /players/{steam_id}/matches summed the player's ledger twice a game, inside
the page's own statement. It now asks for the gold of the page's games in one
statement beside it. The ANSWER may not change by a
byte: match_page_before.frozen.txt holds the handler as it stood before (cut, not
retyped, from the main.py that this change was laid on); every case runs both on
the same rows and compares each entry's JSON.

  1. every branch: both rounds of picks, picks written in reverse, two rows of
     one pick, no cards, a deleted opponent, a rank and a podium title, a game
     without a series, without a winner, an invalid game, a team room's row,
     the name filter, an offset past the end, the other seat's page;
  2. the numbers the gold has, by hand, so that two wrong answers cannot agree;
  3. the count of statements does not grow with the page;
  4. mutants: the handler with one text changed differs from the frozen one.

Needs CF_TEST_PG_DSN, as test_casual_current_streak_pg.py does. All ids are
invented.
"""
import asyncio
import contextlib
import inspect
import io
import itertools
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cf_pg  # noqa: E402
import main  # noqa: E402

FROZEN = os.path.join(HERE, "match_page_before.frozen.txt")
BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)

ME, RIVAL, CHAMP, RANKER, GONE = ("765611900000471%02d" % n for n in range(1, 6))
NAMES = {ME: "Page Me", RIVAL: "Rival One", CHAMP: "Champ_100%", RANKER: "Ranker", GONE: "Gone"}

# (limit, offset, name_filter)
CALLS = [(100, 0, None), (1, 0, None), (3, 2, None), (2000, 0, None), (5, 1000, None),
         (100, 0, "rival"), (2, 1, "rival"), (100, 0, "_100%"), (100, 0, "deleted"), (100, 0, "nobody")]


def _compiled(source, name="get_player_matches"):
    """The handler of this text, in a copy of main's namespace."""
    ns = dict(vars(main))
    exec(compile(source, "match page", "exec"), ns)
    return ns[name]


def _before():
    with io.open(FROZEN, encoding="utf-8") as f:
        return _compiled(f.read())


def _mutant(old, new):
    src = inspect.getsource(main.get_player_matches)
    src = src[src.index("async def "):]
    assert src.count(old) == 1, "the mutant's anchor stands %d times: %r" % (src.count(old), old)
    return _compiled(src.replace(old, new))


def _gid(n):
    return uuid.UUID(int=0x4711 << 64 | n)


_CARDS = itertools.count(1)       # two rows of one pick are told apart by their id alone: the row written first has the lower one


async def _game(c, ids, n, p1, p2, winner, *, score=(3, 1), series=None, ranked=False,
                invalid=False, room=None, cards=(), created=None):
    """Game n, ended n minutes after BASE. `cards`: (steam, name, rarity, pick, round) in
    the order in which they are written."""
    await c.conn.execute(
        "INSERT INTO matches (id, player1_id, player2_id, winner_id, p1_rounds_won, p2_rounds_won,"
        " p1_points_total, p2_points_total, is_ranked, series_id, photon_room_id, invalidated_at,"
        " p1_xp_gained, p2_xp_gained, duration_seconds, match_duration, point_timeline, ended_at, created_at)"
        " VALUES ($1, $2, $3, $4, $5, $6, 11, 7, $7, $8, $9, $10, 31, 17, $11, 95, '1:0,1:1,2:1', $12, $13)",
        _gid(n), ids[p1], ids[p2], ids[winner] if winner else None, score[0], score[1], ranked, series,
        room, BASE + timedelta(days=9) if invalid else None, None if n % 2 else 240,
        BASE + timedelta(minutes=n), BASE + timedelta(minutes=n if created is None else created))
    for steam, name, rarity, pick, rnd in cards:
        await c.conn.execute(
            "INSERT INTO match_cards (id, match_id, player_id, card_name, card_rarity, pick_order, round_number)"
            " VALUES ($1, $2, $3, $4, $5, $6, $7)",
            uuid.UUID(int=0xca4d << 64 | next(_CARDS)), _gid(n), ids[steam], name, rarity, pick, rnd)


async def _series(c, ids, p1, p2, winner, *, rules=None, change=(12.5, -12.5)):
    sid = uuid.uuid4()
    await c.conn.execute(
        "INSERT INTO ranked_series (id, player1_id, player2_id, status, winner_id, p1_series_wins,"
        " p2_series_wins, live_p1_points, live_p2_points, is_tournament, is_private, p1_rating_change,"
        " p2_rating_change, rules, created_at, completed_at)"
        " VALUES ($1, $2, $3, 'completed', $4, $5, $6, 0, 0, false, false, $7, $8, $9::text::jsonb, $10, $10)",
        sid, ids[p1], ids[p2], ids[winner], 2 if winner == p1 else 1, 2 if winner == p2 else 1,
        change[0], change[1], rules, BASE)
    return sid


async def _gold(c, ids, steam, amount, reason, ref):
    await c.conn.execute(
        "INSERT INTO gold_transactions (player_id, amount, reason, reference_id, created_at)"
        " VALUES ($1, $2, $3, $4, $5)", ids[steam], amount, reason, None if ref is None else str(ref), BASE)


async def _title(c, ids, steam, sku, name):
    item = await c.conn.fetchval(
        "INSERT INTO shop_items (sku, kind, name, description, price, rarity, catalog_ready)"
        " VALUES ($1, 'title', $2, 'd', 1, 'common', TRUE)"
        " ON CONFLICT (sku) DO UPDATE SET name = EXCLUDED.name RETURNING id", sku, name)
    await c.conn.execute("UPDATE players SET active_title_id = $1 WHERE id = $2", item, ids[steam])


def _picks(n):
    """Both seats' cards of game n: round 2 before round 1, pick 2 before pick 1."""
    return [(ME, "Mine %d r2" % n, "Rare", 1, 2), (RIVAL, "Theirs %d r1b" % n, "Common", 2, 1),
            (ME, "Mine %d r1b" % n, None, 2, 1), (RIVAL, "Theirs %d r1a" % n, "Common", 1, 1),
            (ME, "Mine %d r1a" % n, "Common", 1, 1)]


async def _plant(c, sm):
    ids = {}
    async with sm() as db:
        for steam, name in NAMES.items():
            ids[steam] = (await main.get_or_create_player(db, steam, name)).id
        await db.commit()
    await c.conn.execute("UPDATE players SET deleted_at = now(), display_name = '[Deleted User]' WHERE id = $1",
                         ids[GONE])
    await c.conn.execute("UPDATE glicko_ratings SET rating = 2000 WHERE player_id = $1", ids[RANKER])
    await _title(c, ids, RANKER, main.TITLE_RANK_SKU, "Current Rank")
    await _title(c, ids, CHAMP, main.TITLE_PODIUM_SKU, "Podium")
    await _title(c, ids, RIVAL, "title_page_plain", "Plain Title")

    won = await _series(c, ids, ME, RIVAL, ME, rules='{"ff": true, "sc": false}')
    lost = await _series(c, ids, RIVAL, ME, RIVAL, change=(8.0, -8.0))
    await _game(c, ids, 1, ME, RIVAL, ME, series=won, ranked=True, cards=_picks(1))
    await _game(c, ids, 2, RIVAL, ME, ME, score=(0, 3), series=won, ranked=True, cards=_picks(2))
    await _game(c, ids, 3, RIVAL, ME, RIVAL, series=lost, ranked=True, cards=_picks(3))
    # No series; the opponent's account is gone; two rows of one pick, in the order written.
    await _game(c, ids, 4, ME, GONE, GONE, score=(2, 3),
                cards=[(GONE, "First written", None, 1, 1), (GONE, "Then this", "Rare", 1, 1),
                       (ME, "Zeta", "Rare", 1, 1), (ME, "Alpha", "Rare", 1, 1)])
    await _game(c, ids, 5, CHAMP, ME, ME, score=(1, 3), invalid=True, cards=[(CHAMP, "Void", "Rare", 1, 1)])
    await _game(c, ids, 6, ME, CHAMP, CHAMP, cards=[(CHAMP, "Crown", "Rare", 1, 1)])
    await _game(c, ids, 7, ME, RANKER, None, score=(1, 1))
    await _game(c, ids, 8, ME, RIVAL, ME, room="team_page", cards=_picks(8))
    # Two games that ended together: the later created one stands first.
    await _game(c, ids, 9, ME, RIVAL, ME, created=20, cards=_picks(9))
    await c.conn.execute("UPDATE matches SET ended_at = $1 WHERE id = ANY($2::uuid[])",
                         BASE + timedelta(minutes=9), [_gid(9), _gid(7)])

    # Game 1: 10 + 5 + 50 = 65. Beside it, rows that are not this game's gold.
    for amount, reason in ((10, "xp"), (5, "xp"), (50, "level_reward"), (1000, "achievement"), (2000, "series_win")):
        await _gold(c, ids, ME, amount, reason, _gid(1))
    await _gold(c, ids, RIVAL, 999, "xp", _gid(1))
    await _gold(c, ids, ME, 4, "xp", _gid(5))
    # The won series: 120 for ME and an "xp" row under the series' id that is no bonus.
    await _gold(c, ids, ME, 120, "series_win", won)
    await _gold(c, ids, ME, 3000, "xp", won)
    await _gold(c, ids, RIVAL, 40, "series_loss", won)
    await _gold(c, ids, ME, 40, "series_loss", lost)
    await _gold(c, ids, ME, 7, "xp", None)
    await _gold(c, ids, ME, -30, "purchase", "title_page_plain")
    return ids


@contextlib.asynccontextmanager
async def _world(monkeypatch):
    async with cf_pg.case("matchpage") as (c, sm):
        ids = await _plant(c, sm)

        async def podium(db):
            return {str(ids[CHAMP]): 1}

        monkeypatch.setattr(main, "_podium_map", podium)
        for key, value in (("ok", True), ("at", time.monotonic()), ("failed_at", None),
                           ("map", {main._rank_name_for(2000.0): "#123456"})):
            monkeypatch.setitem(main._rank_colors_cache, key, value)
        yield c, sm, ids


async def _page(sm, handler, steam, limit, offset, name_filter):
    async with sm() as db:
        got = await handler(steam_id=steam, limit=limit, offset=offset, name_filter=name_filter, db=db)
    return [entry.model_dump_json() for entry in got]


async def _all(sm, handler):
    return {(steam,) + call: await _page(sm, handler, steam, *call)
            for steam in (ME, RIVAL, GONE) for call in CALLS}


def test_the_page_is_the_same_byte_for_byte(monkeypatch):
    cf_pg.require_live_pg()

    async def go():
        async with _world(monkeypatch) as (_c, sm, _ids):
            old, new = await _all(sm, _before()), await _all(sm, main.get_player_matches)
        for call in old:
            assert new[call] == old[call], call
        # The calls reach what they are for.
        assert len(old[(ME, 100, 0, None)]) == 8
        assert len(old[(ME, 3, 2, None)]) == 3
        assert old[(ME, 5, 1000, None)] == old[(ME, 100, 0, "nobody")] == []
        assert len(old[(ME, 100, 0, "rival")]) == 4
        assert len(old[(ME, 100, 0, "_100%")]) == 2
        assert len(old[(ME, 100, 0, "deleted")]) == 1

    asyncio.run(go())


def test_the_values_by_hand(monkeypatch):
    cf_pg.require_live_pg()

    async def go():
        async with _world(monkeypatch) as (_c, sm, _ids):
            async with sm() as db:
                got = await main.get_player_matches(steam_id=ME, limit=100, offset=0, name_filter=None, db=db)
        by = {e.match_id: e for e in got}
        assert [e.match_id for e in got] == [_gid(n) for n in (9, 7, 6, 5, 4, 3, 2, 1)]
        assert {n: (by[_gid(n)].gold_gained, by[_gid(n)].series_gold_gained) for n in (1, 2, 3, 4, 5, 6)} == {
            1: (65, 120), 2: (0, 120), 3: (0, 40), 4: (0, 0), 5: (4, 0), 6: (0, 0)}
        assert [c.card_name for c in by[_gid(1)].cards_picked] == ["Mine 1 r1a", "Mine 1 r1b", "Mine 1 r2"]
        assert [c.card_name for c in by[_gid(1)].opponent_cards_picked] == ["Theirs 1 r1a", "Theirs 1 r1b"]
        assert by[_gid(1)].cards_picked[1].card_rarity is None
        assert [c.card_name for c in by[_gid(4)].opponent_cards_picked] == ["First written", "Then this"]
        assert [c.card_name for c in by[_gid(4)].cards_picked] == ["Zeta", "Alpha"]
        assert by[_gid(7)].cards_picked == by[_gid(7)].opponent_cards_picked == []
        assert by[_gid(4)].opponent_name == "[Deleted User]"
        assert (by[_gid(6)].opponent_title, by[_gid(7)].opponent_title, by[_gid(1)].opponent_title) == (
            "1v1 1st Place", main._rank_name_for(2000.0), "Plain Title")

    asyncio.run(go())


async def _sent(sm, handler, limit):
    """What the handler sends for a page of `limit` games: (all, on match_cards, on the ledger)."""
    seen = []

    def note(conn, cursor, statement, params, context, executemany):
        if "FROM " in statement and "pg_" not in statement:
            seen.append(statement)

    engine = sm.kw["bind"].sync_engine
    event.listen(engine, "before_cursor_execute", note)
    try:
        page = await _page(sm, handler, ME, limit, 0, None)
    finally:
        event.remove(engine, "before_cursor_execute", note)
    assert len(page) == limit
    return (len(seen), sum("match_cards" in s for s in seen), sum("gold_transactions" in s for s in seen))


def test_the_count_of_statements_does_not_grow_with_the_page(monkeypatch):
    cf_pg.require_live_pg()
    # One that asks game by game again is the control.
    by_game = _mutant(
        '        _mid = str(row["match_id"])\n',
        '        _mid = str(row["match_id"])\n'
        '        await db.execute(text("SELECT 1 FROM match_cards WHERE match_id = :m"), {"m": row["match_id"]})\n')

    async def go():
        async with _world(monkeypatch) as (c, sm, ids):
            for n in range(30, 60):
                await _game(c, ids, n, ME, RIVAL, ME, cards=_picks(n))
            new = [await _sent(sm, main.get_player_matches, limit) for limit in (1, 12, 38)]
            mut = [await _sent(sm, by_game, limit) for limit in (1, 12, 38)]
        assert [n[1:] for n in new] == [(1, 1)] * 3
        assert len({n[0] for n in new}) == 1, new
        assert [n[1] for n in mut] == [2, 13, 39]

    asyncio.run(go())


MUTANTS = {
    "cards in the order of the games only": (
        "ORDER BY match_id, player_id, round_number, pick_order, id\n", "ORDER BY match_id\n"),
    "the opponent's cards are this seat's": (
        'opp_cards = picks.get((_mid, str(row["opp_id"])), [])',
        "opp_cards = picks.get((_mid, str(viewer_id)), [])"),
    "a game's gold of any reason": (
        "SUM(gt.amount) FILTER (WHERE gt.reason IN ('xp', 'level_reward')) AS game_gold",
        "SUM(gt.amount) AS game_gold"),
    "a series' gold of any reason": (
        "SUM(gt.amount) FILTER (WHERE gt.reason IN ('series_win', 'series_loss')) AS series_gold",
        "SUM(gt.amount) AS series_gold"),
    "anybody's ledger": (
        "WHERE gt.player_id = :pid AND gt.reason", "WHERE (gt.player_id = :pid OR TRUE) AND gt.reason"),
    "the series' bonus under the game's id": (
        '(gold_by.get(row["series_id"]) or {}).get("series_gold")',
        '(gold_by.get(_mid) or {}).get("series_gold")'),
}


def test_every_mutant_answers_differently(monkeypatch):
    cf_pg.require_live_pg()
    handlers = {name: _mutant(*change) for name, change in MUTANTS.items()}

    async def go():
        async with _world(monkeypatch) as (_c, sm, _ids):
            old = await _page(sm, _before(), ME, 100, 0, None)
            assert await _page(sm, main.get_player_matches, ME, 100, 0, None) == old
            same = [name for name, handler in handlers.items()
                    if await _page(sm, handler, ME, 100, 0, None) == old]
        assert same == [], "not told apart from the right answer"

    asyncio.run(go())
