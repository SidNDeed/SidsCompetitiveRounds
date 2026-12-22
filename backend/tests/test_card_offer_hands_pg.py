"""The pass rate of a card, from the stored rows of card_offers, on PostgreSQL.

Three readers of main.py read card_offers: a player's top cards
(get_player_stats), the card statistics (get_card_stats) and the Luckiest
board (get_records_board). All three take their hands from one piece of SQL,
main._CARD_OFFER_HANDS_CTE:

  - a card counts once per match, player and round, picked when any stored
    row of it is picked (released clients store the picked card twice);
  - a round counts only when it holds at least three distinct cards (released
    clients store the first hand as the picked card alone).

Everyone's figures (get_card_stats without a player) are read in ranges of
match_id and kept (main._card_offer_totals): from ten minutes on they are still
served while one task reads them again, up to six hours. One player's are read
at each call.

Each case plants rows and calls the real handlers. Expected numbers are
written out, never computed from the module under test. The generated tables
are compared with REFERENCE, the plain form of the same rule, which stands in
this file.

The schema is cf_pg's replayed build. CF_TEST_PG_DSN names the database; unset
and not waived (CF_TEST_PG_OPTOUT=1), every database case FAILS.

    CF_TEST_PG_DSN="postgresql+asyncpg://postgres@127.0.0.1:55432/cftest" \\
        python -m pytest backend/tests/test_card_offer_hands_pg.py
"""
import asyncio
import collections
import inspect
import os
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402

import cf_pg  # noqa: E402
import database  # noqa: E402
import main  # noqa: E402

# Synthetic steam ids, no real account.
ME = "76561190000028401"
OPP = "76561190000028402"
BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)

T, F = True, False
A, B, C, D, E, FF, G = ("Card A", "Card B", "Card C", "Card D", "Card E", "Card F", "Card G")
ALL = (A, B, C, D, E, FF, G)


def _forget_kept():
    """Drops everyone's kept figures (a main.py that keeps none has no such name)."""
    getattr(main, "_CARD_OFFER_TOTALS_CACHE", {}).clear()
    getattr(main, "_CARD_OFFER_TOTALS_TASKS", set()).clear()


@pytest.fixture(autouse=True)
def _no_kept_figures(monkeypatch):
    """Each test starts without kept figures and with a lock of its own (a lock
    that was waited for belongs to that test's event loop)."""
    _forget_kept()
    monkeypatch.setattr(main, "_CARD_OFFER_TOTALS_LOCK", asyncio.Lock(), raising=False)
    yield
    _forget_kept()


def _match(hands, *, opp_hands=None, ranked=False, invalidated=False, mid=None):
    """One match that ME reported. hands: {round_number: [(card, was_picked)]},
    the stored rows of ME's seat in this order; opp_hands: the other seat's.
    mid: the match's id, a random one unless given."""
    return {"hands": hands, "opp_hands": opp_hands or {}, "ranked": ranked,
            "invalidated": invalidated, "id": mid}


async def _plant_match(conn, mid, p1, p2, at, *, ranked, invalidated=False):
    await conn.execute(
        "INSERT INTO matches (id, player1_id, player2_id, winner_id, reported_by,"
        " p1_rounds_won, p2_rounds_won, p1_points_total, p2_points_total,"
        " is_ranked, invalidated_at, ended_at, created_at)"
        " VALUES ($1, $2, $3, $2, $2, 5, 3, 0, 0, $4, $5, $6, $7)",
        mid, p1, p2, ranked, at if invalidated else None, at, at)


async def _plant_picks(conn, mid, pid):
    """One match_cards row for every card of ALL; Card A is Rare."""
    for n, card in enumerate(ALL):
        await conn.execute(
            "INSERT INTO match_cards (id, match_id, player_id, card_name, card_rarity,"
            " pick_order, round_number) VALUES ($1, $2, $3, $4, $5, $6, $7)",
            uuid.uuid4(), mid, pid, card, "Rare" if card == A else "Common", n, n)


async def _plant_offers(conn, rows):
    """rows: [(match_id, player_id, round_number, card_name, was_picked)]"""
    await conn.executemany(
        "INSERT INTO card_offers (match_id, player_id, round_number, card_name,"
        " was_picked) VALUES ($1, $2, $3, $4, $5)", rows)


async def _card_stats(db, steam=None, ranked_filter=None):
    """get_card_stats' answer as {card: (times_offered, pass_rate)}."""
    rows = await main.get_card_stats(
        sort_by="times_picked", order="desc", limit=200, min_picks=1,
        steam_id=steam, is_ranked=ranked_filter, db=db)
    return {r.card_name: (r.times_offered, r.pass_rate) for r in rows}


async def _players(sm, *steams):
    ids = {}
    async with sm() as db:
        for steam in steams:
            ids[steam] = (await main.get_or_create_player(db, steam, "Hands " + steam[-2:])).id
        await db.commit()
    return ids


async def _read_async(matches, ranked_filter):
    """Plant `matches`, then ask the three readers. Every card of ALL gets one
    match_cards row by ME (Card A is Rare), so that each reader lists all
    seven whatever the offers say: the rows of match_cards are no part of what
    is measured. Returns {"top", "everyone", "player"}: {card: (times_offered,
    pass_rate)}, and "luckiest": [(percent, [cards of the counted hands])]."""
    _forget_kept()       # a test may plant more than one set
    async with cf_pg.case("offerhands") as (c, sm):
        ids = await _players(sm, ME, OPP)
        for i, m in enumerate(matches):
            mid = m["id"] or uuid.uuid4()
            await _plant_match(c.conn, mid, ids[ME], ids[OPP], BASE + timedelta(minutes=i),
                               ranked=m["ranked"], invalidated=m["invalidated"])
            await _plant_picks(c.conn, mid, ids[ME])
            await _plant_offers(c.conn, [
                (mid, ids[steam], rnd, card, picked)
                for steam, hands in ((ME, m["hands"]), (OPP, m["opp_hands"]))
                for rnd, rows in hands.items() for card, picked in rows])

        async def cards(steam):
            async with sm() as db:
                return await _card_stats(db, steam, ranked_filter)

        async with sm() as db:
            page = await main.get_player_stats(steam_id=ME, viewer_steam_id=None, db=db)
        async with sm() as db:
            board = await main.get_records_board(board="luckiest", limit=25, db=db)
        return {
            "top": {r["card_name"]: (r["times_offered"], r["pass_rate"]) for r in page.top_cards},
            "everyone": await cards(None),
            "player": await cards(ME),
            "luckiest": [(v, s.split("|")) for v, s in zip(board.values, board.cards)],
        }


def _read(*matches, ranked_filter=None):
    cf_pg.require_live_pg()
    return asyncio.run(_read_async(matches, ranked_filter))


def _expect(got, want):
    """Both pass-rate readers give `want` ({card: (offers, rate)}), and (0, 0)
    for every other card of ALL."""
    full = {card: want.get(card, (0, 0.0)) for card in ALL}
    assert got["top"] == full
    assert got["everyone"] == full
    assert got["player"] == full


def test_pg_a_picked_card_stored_twice_counts_once():
    """Card A: picked in round 1 (stored twice), passed in round 2."""
    got = _read(_match({1: [(A, T), (A, T), (B, F), (C, F)],
                        2: [(A, F), (B, T), (B, T), (C, F)]}))
    _expect(got, {A: (2, 0.5), B: (2, 0.5), C: (2, 1.0)})


def test_pg_a_first_round_of_the_picked_card_alone_is_no_hand():
    """Round 0 holds the picked card alone; round 1 is whole."""
    got = _read(_match({0: [(A, T)], 1: [(A, F), (B, T), (C, F)]}))
    _expect(got, {A: (1, 1.0), B: (1, 0.0), C: (1, 1.0)})


def test_pg_a_game_without_any_genuine_hand_answers_zero():
    got = _read(_match({0: [(A, T)]}))
    _expect(got, {})


def test_pg_a_hand_needs_three_distinct_cards_not_three_rows():
    """Three stored rows of two cards are no hand; three cards are."""
    _expect(_read(_match({1: [(A, T), (A, T), (B, F)]})), {})
    _expect(_read(_match({1: [(A, T), (B, F), (C, F)]})),
            {A: (1, 0.0), B: (1, 1.0), C: (1, 1.0)})


def test_pg_a_whole_first_round_counts():
    got = _read(_match({0: [(A, T), (B, F), (C, F), (D, F), (E, F)]}))
    _expect(got, {A: (1, 0.0), B: (1, 1.0), C: (1, 1.0), D: (1, 1.0), E: (1, 1.0)})


@pytest.mark.parametrize("rows", [[(A, T), (A, F)], [(A, F), (A, T)]],
                         ids=["picked_row_first", "picked_row_last"])
def test_pg_a_card_picked_and_listed_as_passed_is_one_picked_offer(rows):
    got = _read(_match({1: rows + [(B, F), (C, F)]}))
    _expect(got, {A: (1, 0.0), B: (1, 1.0), C: (1, 1.0)})


def test_pg_a_card_stored_three_times_is_one_offer():
    """Picked, passed and picked again: one offer, picked. Passed three times:
    one offer, passed."""
    got = _read(_match({1: [(A, T), (A, F), (A, T), (B, F), (B, F), (B, F), (C, F)]}))
    _expect(got, {A: (1, 0.0), B: (1, 1.0), C: (1, 1.0)})


def test_pg_a_hand_is_one_match_one_player_one_round():
    """Pairs that would make three or more cards only if rounds, matches or
    seats were pooled: none of them is a hand."""
    _expect(_read(_match({1: [(A, T), (B, F)], 2: [(C, T), (D, F)]})), {})
    _expect(_read(_match({1: [(A, T), (B, F)]}), _match({1: [(C, T), (D, F)]})), {})
    _expect(_read(_match({1: [(A, T), (B, F)]}, opp_hands={1: [(C, T), (D, F)]})), {})


# One game, as the released clients store it and as the next client stores it.
LATER = {1: [(A, F), (B, T), (C, F)], 2: [(A, T), (D, F), (E, F)]}
OLD_FORM = {0: [(A, T)],
            1: [(A, F), (B, T), (B, T), (C, F)],
            2: [(A, T), (A, T), (D, F), (E, F)]}
LATER_NUMBERS = {A: (2, 0.5), B: (1, 0.0), C: (1, 1.0), D: (1, 1.0), E: (1, 1.0)}


def test_pg_old_and_new_form_of_one_game_give_the_same_numbers():
    """The old form gives the same numbers as the new form of the same later
    rounds. The new form's whole first hand (A picked; F and G passed) then
    adds exactly its own three offers, and nothing else moves: the old form
    never stored that hand, so no reader can count it."""
    _expect(_read(_match(OLD_FORM)), LATER_NUMBERS)
    _expect(_read(_match(LATER)), LATER_NUMBERS)
    whole = dict(LATER)
    whole[0] = [(A, T), (FF, F), (G, F)]
    want = dict(LATER_NUMBERS)
    want.update({A: (3, 0.3333), FF: (1, 1.0), G: (1, 1.0)})
    _expect(_read(_match(whole)), want)


# Ten offers in two genuine hands; every fault of the stored rows is in it.
PLANTED = {0: [(A, T)],
           1: [(A, T), (A, T), (B, F), (C, F), (D, F), (E, F)],
           2: [(A, F), (B, T), (B, F), (C, F), (FF, F), (G, F)],
           3: [(G, T), (G, T), (FF, F)]}


def test_pg_the_three_readers_agree_on_one_planted_set():
    got = _read(_match(PLANTED))
    _expect(got, {A: (2, 0.5), B: (2, 0.5), C: (2, 1.0), D: (1, 1.0),
                  E: (1, 1.0), FF: (1, 1.0), G: (1, 1.0)})
    # Two Rare offers (Card A) of ten; the hands in round and name order.
    assert got["luckiest"] == [(20, [A, B, C, D, E, A, B, C, FF, G])]
    counted = got["luckiest"][0][1]
    assert {card: counted.count(card) for card in ALL} == {
        card: offers for card, (offers, _rate) in got["top"].items()}


def test_pg_invalidated_matches_count_in_both_rates_and_not_on_the_board():
    """What each reader did with an invalidated match before the shared rule,
    unchanged: both pass rates count it, the Luckiest board leaves it out."""
    hands = {1: PLANTED[1], 2: PLANTED[2]}
    one = _read(_match(hands))
    assert len(one["luckiest"]) == 1
    got = _read(_match(hands), _match(hands, invalidated=True))
    _expect(got, {A: (4, 0.5), B: (4, 0.5), C: (4, 1.0), D: (2, 1.0),
                  E: (2, 1.0), FF: (2, 1.0), G: (2, 1.0)})
    assert len(got["luckiest"]) == 1


def test_pg_the_ranked_filter_still_splits_the_offers():
    """One ranked and one casual game: each filter reads its own hands, and
    the player's page reads both."""
    games = (_match({1: [(A, T), (A, T), (B, F), (C, F)]}, ranked=True),
             _match({1: [(A, F), (D, T), (D, T), (E, F)]}))
    ranked = _read(*games, ranked_filter="true")
    casual = _read(*games, ranked_filter="false")
    rest = {card: (0, 0.0) for card in ALL}
    assert ranked["everyone"] == {**rest, A: (1, 0.0), B: (1, 1.0), C: (1, 1.0)}
    assert casual["everyone"] == {**rest, A: (1, 1.0), D: (1, 0.0), E: (1, 1.0)}
    assert ranked["player"] == ranked["everyone"] and casual["player"] == casual["everyone"]
    assert ranked["top"] == {**rest, A: (2, 0.5), B: (1, 1.0), C: (1, 1.0),
                             D: (1, 0.0), E: (1, 1.0)}


# Ids at the ends of the ranges that everyone's offers are read in, and one
# step beside them.
EDGE_IDS = [uuid.UUID(s) for s in (
    "00000000-0000-0000-0000-000000000000", "0fffffff-ffff-ffff-ffff-ffffffffffff",
    "10000000-0000-0000-0000-000000000000", "10000000-0000-0000-0000-000000000001",
    "7fffffff-ffff-ffff-ffff-ffffffffffff", "80000000-0000-0000-0000-000000000000",
    "efffffff-ffff-ffff-ffff-ffffffffffff", "f0000000-0000-0000-0000-000000000000",
    "ffffffff-ffff-ffff-ffff-ffffffffffff")]


def test_pg_a_match_at_the_edge_of_a_range_counts_once():
    """One hand in each of nine matches, two of them ranked."""
    games = [_match({1: [(A, T), (A, T), (B, F), (C, F)]}, mid=mid, ranked=i in (2, 8))
             for i, mid in enumerate(EDGE_IDS)]
    _expect(_read(*games), {A: (9, 0.0), B: (9, 1.0), C: (9, 1.0)})
    ranked = _read(*games, ranked_filter="true")
    assert (ranked["everyone"][A], ranked["everyone"][B]) == ((2, 0.0), (2, 1.0))
    casual = _read(*games, ranked_filter="false")
    assert (casual["everyone"][A], casual["everyone"][B]) == ((7, 0.0), (7, 1.0))


def test_pg_every_uuid_is_in_exactly_one_range():
    """The ranges themselves, asked of PostgreSQL: the edges and 2,000 random
    ids, for the number of ranges in use and for two others."""
    cf_pg.require_live_pg()
    rng = random.Random(28401)
    some = EDGE_IDS + [uuid.UUID(int=rng.getrandbits(128)) for _ in range(2000)]

    async def go():
        async with cf_pg.case("offerhands") as (c, _sm):
            for n in (main._CARD_OFFER_SLICES, 2, 256):
                hits = " + ".join("CAST((%s) AS integer)" % main._uuid_slice("x.u", i, n)
                                  for i in range(n))
                rows = await c.conn.fetch(
                    "SELECT %s AS hits FROM unnest(CAST($1 AS uuid[])) AS x(u)" % hits, some)
                assert [r["hits"] for r in rows] == [1] * 2009, n
    asyncio.run(go())


def test_pg_the_columns_the_ranges_rely_on_are_never_null():
    """A row with a null match_id would be in no range, and a match with a null
    is_ranked would be read as casual. The schema allows neither."""
    cf_pg.require_live_pg()

    async def go():
        async with cf_pg.case("offerhands") as (c, _sm):
            rows = await c.conn.fetch(
                "SELECT c.relname, a.attname, a.attnotnull FROM pg_attribute a"
                " JOIN pg_class c ON c.oid = a.attrelid"
                " WHERE a.attrelid IN (to_regclass('card_offers'), to_regclass('matches'))"
                " AND (c.relname, a.attname) IN (('card_offers', 'match_id'),"
                " ('card_offers', 'player_id'), ('card_offers', 'round_number'),"
                " ('card_offers', 'card_name'), ('card_offers', 'was_picked'),"
                " ('matches', 'is_ranked'))")
            assert len(rows) == 6
            assert all(r["attnotnull"] for r in rows), rows
            linked = await c.conn.fetchval(
                "SELECT COUNT(*) FROM pg_constraint WHERE contype = 'f'"
                " AND conrelid = to_regclass('card_offers')"
                " AND confrelid = to_regclass('matches')")
            assert linked == 1
    asyncio.run(go())


# The same rule in its plain form, over the whole scope at once: what everyone's
# figures were read with before they were read in ranges.
REFERENCE = """
    WITH offer_rows AS (SELECT co.* FROM card_offers co %s),
    offer_cards AS (SELECT r.match_id, r.player_id, r.round_number, r.card_name, BOOL_OR(r.was_picked) AS was_picked
                      FROM offer_rows r GROUP BY r.match_id, r.player_id, r.round_number, r.card_name),
    offer_sizes AS (SELECT c.*, COUNT(*) OVER (PARTITION BY c.match_id, c.player_id, c.round_number) AS round_size
                      FROM offer_cards c),
    offer_hands AS (SELECT s.* FROM offer_sizes s WHERE s.round_size >= 3)
    SELECT h.card_name, COUNT(*) AS times_offered,
           ROUND(1.0 - COUNT(*) FILTER (WHERE h.was_picked)::numeric / COUNT(*), 4) AS pass_rate
      FROM offer_hands h GROUP BY h.card_name
"""
RANKED_JOIN = "JOIN matches mo ON mo.id = co.match_id WHERE mo.is_ranked = "
THIRD = "76561190000028403"
TABLES = 40


def _generated(rng, match_ids, player_ids):
    """One small table: each seat's rounds hold one to six cards, each card one
    to three rows, each row picked or not, in any order."""
    rows = []
    for mid in match_ids:
        for pid in player_ids:
            for rnd in range(rng.randint(0, 3)):
                for card in rng.sample(ALL, rng.randint(1, 6)):
                    for _ in range(rng.choice((1, 1, 1, 2, 3))):
                        rows.append((mid, pid, rnd, card, rng.random() < 0.3))
    rng.shuffle(rows)
    return rows


def _shapes(rows):
    """Which of the awkward shapes a table holds."""
    rounds, cards = collections.defaultdict(set), collections.defaultdict(list)
    for mid, pid, rnd, card, picked in rows:
        rounds[mid, pid, rnd].add(card)
        cards[mid, pid, rnd, card].append(picked)
    sizes = {len(names) for names in rounds.values()}
    seen = {"round of %d" % n for n in sizes if n <= 3}
    seen |= {"stored %d times" % len(p) for p in cards.values()}
    if any(len(set(p)) == 2 for p in cards.values()):
        seen.add("picked and passed")
    return seen


def test_pg_generated_tables_give_what_the_plain_form_gives():
    """Forty seeded tables in twelve matches (four at the edges of ranges, half
    of them ranked): everyone's three figures and one player's three equal
    REFERENCE's for every card."""
    cf_pg.require_live_pg()

    async def go():
        shapes, offers_seen = collections.Counter(), collections.Counter()
        async with cf_pg.case("offerhands") as (c, sm):
            ids = await _players(sm, ME, OPP, THIRD)
            rng = random.Random(28402)
            mids = [EDGE_IDS[i] for i in (0, 1, 2, 8)]
            mids += [uuid.UUID(int=rng.getrandbits(128)) for _ in range(8)]
            for i, mid in enumerate(mids):
                await _plant_match(c.conn, mid, ids[ME], ids[OPP], BASE + timedelta(minutes=i),
                                   ranked=i % 2 == 0)
            for mid in mids[:2]:        # one ranked and one casual: every card is listed in each scope
                await _plant_picks(c.conn, mid, ids[ME])
            for n in range(TABLES):
                table = _generated(rng, mids, list(ids.values()))
                shapes.update(_shapes(table))
                await c.conn.execute("DELETE FROM card_offers")
                await _plant_offers(c.conn, table)
                _forget_kept()
                for scope in (None, "true", "false"):
                    cut = RANKED_JOIN + scope if scope else ""
                    mine = (cut + " AND " if cut else "WHERE ") + "co.player_id = $1"
                    for steam, want in ((None, await c.conn.fetch(REFERENCE % cut)),
                                        (ME, await c.conn.fetch(REFERENCE % mine, ids[ME]))):
                        full = {card: (0, 0.0) for card in ALL}
                        full.update({r["card_name"]: (r["times_offered"], float(r["pass_rate"]))
                                     for r in want})
                        async with sm() as db:
                            assert await _card_stats(db, steam, scope) == full, (n, scope, steam)
                        offers_seen[scope, steam] += sum(o for o, _rate in full.values())
        # The tables held what they are for, in at least ten of the forty each.
        for shape in ("round of 1", "round of 2", "round of 3", "stored 1 times", "stored 2 times",
                      "stored 3 times", "picked and passed"):
            assert shapes[shape] >= 10, (shape, shapes)
        assert len(offers_seen) == 6 and min(offers_seen.values()) > 100, offers_seen
    asyncio.run(go())


def _clock(monkeypatch):
    """Gives main a monotonic clock of the test's own; returns its cell."""
    cell, real = {"now": 1000.0}, main.time

    class _Time:
        def __getattr__(self, name):
            return (lambda: cell["now"]) if name == "monotonic" else getattr(real, name)

    monkeypatch.setattr(main, "time", _Time())
    return cell


async def _settle():
    """Waits for the reads behind the callers; returns how many were running."""
    tasks = list(main._CARD_OFFER_TOTALS_TASKS)
    for task in tasks:
        await task
    await asyncio.sleep(0)
    assert not main._CARD_OFFER_TOTALS_TASKS
    return len(tasks)


class _CountingSession:
    """A session that counts the statements of everyone's offers."""

    def __init__(self, db):
        self.db, self.asked = db, 0

    async def execute(self, statement, *args, **kw):
        self.asked += str(statement) in main._CARD_OFFER_RANGE_SQL
        return await self.db.execute(statement, *args, **kw)


def test_pg_everyones_figures_are_kept_and_one_players_are_not(monkeypatch):
    """One read of sixteen statements serves all, ranked and casual. A later
    game shows for the player at once. For everyone it shows after the read
    behind the callers, which uses a session of its own."""
    cf_pg.require_live_pg()
    clock = _clock(monkeypatch)
    hand = [(A, T), (B, F), (C, F)]

    async def go():
        async with cf_pg.case("offerhands") as (c, sm):
            monkeypatch.setattr(database, "async_session", sm)
            ids = await _players(sm, ME, OPP)
            mids = [uuid.uuid4(), uuid.uuid4()]
            for i, mid in enumerate(mids):
                await _plant_match(c.conn, mid, ids[ME], ids[OPP], BASE + timedelta(minutes=i),
                                   ranked=i == 0)
                await _plant_picks(c.conn, mid, ids[ME])
            await _plant_offers(c.conn, [(mids[0], ids[ME], 1, card, p) for card, p in hand])
            async with sm() as raw:
                db = _CountingSession(raw)
                got = [(await _card_stats(db, None, s))[A] for s in (None, "true", "false")]
                assert (got, db.asked) == ([(1, 0.0), (1, 0.0), (0, 0.0)], 16)
                await _plant_offers(c.conn, [(mids[1], ids[ME], 1, card, p) for card, p in hand])
                clock["now"] += 599
                assert (await _card_stats(db, ME))[A] == (2, 0.0)
                assert (await _card_stats(db))[A] == (1, 0.0)
                assert await _settle() == 0
                clock["now"] += 1
                assert (await _card_stats(db))[A] == (1, 0.0)
                assert await _settle() == 1
                assert (await _card_stats(db))[A] == (2, 0.0)
                assert (await _card_stats(db, None, "false"))[A] == (1, 0.0)
                assert db.asked == 16
    asyncio.run(go())


class _FakeRanges:
    """No database: a session, and the factory that opens it. It answers the
    statement of each range after a turn of the event loop (or when `gate`
    opens) with `games` times the rows below; while `failing`, range 9 raises."""

    ROWS = {0: [(A, True, 3, 1)], 5: [(A, True, 1, 0), (B, False, 2, 2)], 15: [(A, False, 5, 2)]}

    def __init__(self, games=1, failing=False, gate=None):
        self.games, self.failing, self.gate = games, failing, gate
        self.asked, self.opened = [], 0

    def __call__(self):
        self.opened += 1
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, statement):
        i = main._CARD_OFFER_RANGE_SQL.index(str(statement))
        self.asked.append(i)
        await (self.gate.wait() if self.gate else asyncio.sleep(0))
        if self.failing and i == 9:
            raise RuntimeError("planted")
        self.rows = [{"card_name": card, "ranked": ranked, "offered": n * self.games,
                      "picked": p * self.games} for card, ranked, n, p in self.ROWS.get(i, [])]
        return self

    def mappings(self):
        return self

    def all(self):
        return self.rows


class _Untouched:
    """The session of a caller that must not read anything."""

    async def execute(self, *args, **kw):
        raise AssertionError("this caller read the table itself")


def _sums(games):
    return {None: {A: (9 * games, 3 * games), B: (2 * games, 2 * games)},
            "true": {A: (4 * games, 1 * games)},
            "false": {A: (5 * games, 2 * games), B: (2 * games, 2 * games)}}


ONCE = list(range(16))


def test_first_callers_wait_for_one_read(monkeypatch):
    """No database. Twenty callers with nothing kept: each range is asked once,
    in turn, and all get its sums. Control: where nothing is kept for any time,
    twenty reads."""
    async def go():
        db = _FakeRanges()
        got = await asyncio.gather(*[main._card_offer_totals(db) for _ in range(20)])
        assert db.asked == ONCE and got == [_sums(1)] * 20
        assert await _settle() == 0
        _forget_kept()
        monkeypatch.setattr(main, "_CARD_OFFER_TOTALS_TTL_S", 0)
        monkeypatch.setattr(main, "_CARD_OFFER_TOTALS_MAX_AGE_S", 0)
        db = _FakeRanges()
        await asyncio.gather(*[main._card_offer_totals(db) for _ in range(20)])
        assert db.asked == ONCE * 20
    asyncio.run(go())


def test_old_figures_are_served_while_one_task_reads_new_ones(monkeypatch):
    """No database. At 599 s nothing is read. At 600 s twenty callers all get
    the old figures and read nothing themselves; one session is opened behind
    them and reads each range once; then the new figures are served."""
    clock = _clock(monkeypatch)
    behind = _FakeRanges(games=2)
    monkeypatch.setattr(database, "async_session", behind)

    async def go():
        await main._card_offer_totals(_FakeRanges())
        clock["now"] += 599
        assert await main._card_offer_totals(_Untouched()) == _sums(1)
        assert (await _settle(), behind.opened) == (0, 0)
        clock["now"] += 1
        got = await asyncio.gather(*[main._card_offer_totals(_Untouched()) for _ in range(20)])
        assert got == [_sums(1)] * 20
        assert (await _settle(), behind.opened, behind.asked) == (1, 1, ONCE)
        assert await main._card_offer_totals(_Untouched()) == _sums(2)
        assert (await _settle(), behind.opened) == (0, 1)
    asyncio.run(go())


def test_a_failed_read_behind_the_callers_keeps_the_old_figures(monkeypatch, capsys):
    """No database. The tenth range raises: one line is logged, the old figures
    stay whole, and the next caller starts another read."""
    clock = _clock(monkeypatch)
    behind = _FakeRanges(games=2, failing=True)
    monkeypatch.setattr(database, "async_session", behind)

    async def go():
        await main._card_offer_totals(_FakeRanges())
        clock["now"] += 600
        capsys.readouterr()
        assert await main._card_offer_totals(_Untouched()) == _sums(1)
        assert (await _settle(), behind.asked) == (1, ONCE[:10])
        lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("[CARD-OFFERS]")]
        assert len(lines) == 1 and lines[0].endswith("RuntimeError: planted")
        behind.failing, behind.asked = False, []
        assert await main._card_offer_totals(_Untouched()) == _sums(1)
        assert (await _settle(), behind.opened, behind.asked) == (1, 2, ONCE)
        assert await main._card_offer_totals(_Untouched()) == _sums(2)
    asyncio.run(go())


def test_figures_of_six_hours_are_not_served(monkeypatch):
    """No database. One second before six hours the old figures are served; at
    six hours the caller waits and reads on its own session. The task that the
    first of the two started comes after that read and opens no session."""
    clock = _clock(monkeypatch)
    behind = _FakeRanges(games=2)
    monkeypatch.setattr(database, "async_session", behind)

    async def go():
        await main._card_offer_totals(_FakeRanges())
        clock["now"] += 21599
        assert await main._card_offer_totals(_Untouched()) == _sums(1)
        clock["now"] += 1
        own = _FakeRanges(games=3)
        assert await main._card_offer_totals(own) == _sums(3)
        assert own.asked == ONCE
        await _settle()
        assert behind.opened == 0
        assert await main._card_offer_totals(_Untouched()) == _sums(3)
    asyncio.run(go())


def test_a_caller_that_must_wait_takes_the_read_already_running(monkeypatch):
    """No database. The task began at 600 s and is still reading at six hours:
    the caller waits for it and reads nothing itself."""
    clock = _clock(monkeypatch)

    async def go():
        gate = asyncio.Event()
        behind = _FakeRanges(games=2, gate=gate)
        monkeypatch.setattr(database, "async_session", behind)
        await main._card_offer_totals(_FakeRanges())
        clock["now"] += 600
        assert await main._card_offer_totals(_Untouched()) == _sums(1)
        for _ in range(5):
            await asyncio.sleep(0)
        assert behind.asked == [0]
        clock["now"] += 21000
        late = asyncio.create_task(main._card_offer_totals(_Untouched()))
        for _ in range(5):
            await asyncio.sleep(0)
        assert not late.done()
        gate.set()
        assert await late == _sums(2)
        assert (await _settle(), behind.asked) in ((0, ONCE), (1, ONCE))
    asyncio.run(go())


def test_a_failed_first_read_keeps_nothing_and_the_next_caller_reads_again():
    """No database. Not even the sums of the ranges before the failure stay."""
    async def go():
        db = _FakeRanges(failing=True)
        with pytest.raises(RuntimeError, match="planted"):
            await main._card_offer_totals(db)
        assert main._CARD_OFFER_TOTALS_CACHE == {}
        db.failing, db.asked = False, []
        assert await main._card_offer_totals(db) == _sums(1)
        assert db.asked == ONCE
    asyncio.run(go())


def test_the_sixteen_statements_ask_for_the_ranges_with_open_ends():
    """No database. Statement i asks both tables for range i and for no other;
    the first has no lower and the last no upper bound."""
    sql = main._CARD_OFFER_RANGE_SQL
    assert len(sql) == 16
    for i, one in enumerate(sql):
        assert one.count("(SELECT co.* FROM card_offers co WHERE %s)," % main._uuid_slice("co.match_id", i, 16)) == 1
        assert one.count("WHERE mo.is_ranked AND %s) AS ranked" % main._uuid_slice("mo.id", i, 16)) == 1
        assert (one.count(">= '"), one.count("< '")) == (0 if i == 0 else 2, 0 if i == 15 else 2)
        assert "UNION" not in one
    assert "co.match_id < '10000000-0000-0000-0000-000000000000')" in sql[0]
    assert "co.match_id >= 'f0000000-0000-0000-0000-000000000000')" in sql[15]


def test_every_reader_of_card_offers_takes_the_shared_hands():
    """No database. main.py reads card_offers in four places, each the scope
    (offer_rows) of the shared SQL; a fifth reader, or one with a rule of its
    own, is red here."""
    whole = inspect.getsource(main)
    assert whole.count("FROM card_offers") == 4
    for handler, shared in ((main.get_player_stats, "_CARD_PASS_RATE_CTE + "),
                            (main.get_card_stats, "{_CARD_PASS_RATE_CTE}"),
                            (main.get_records_board, "{_CARD_OFFER_HANDS_CTE}")):
        src = inspect.getsource(handler)
        assert src.count("FROM card_offers") == 1, handler.__name__
        assert src.count("offer_rows AS (") == 1, handler.__name__
        assert src.count(shared) == 1, handler.__name__
    # The fourth: everyone's offers, the whole rule in the statement of each range.
    for one in main._CARD_OFFER_RANGE_SQL:
        assert (one.count("FROM card_offers"), one.count(main._CARD_OFFER_HANDS_CTE)) == (1, 1)
    # One formula for the rate, after the shared hands and after the kept counts.
    assert main._CARD_PASS_RATE_CTE.startswith(main._CARD_OFFER_HANDS_CTE)
    assert main._CARD_PASS_RATE_CTE.endswith(main._CARD_RATE_CTE)
    assert main._CARD_KEPT_RATE_CTE.endswith(main._CARD_RATE_CTE)
    assert whole.count("::numeric / t.offered") == 1
