"""The pass rate of a card, from the stored rows of card_offers, on PostgreSQL.

Three readers of main.py read card_offers: a player's top cards
(get_player_stats), the card statistics (get_card_stats, by _card_stats_rows)
and the Luckiest board (get_records_board, by _records_rows). All three take
their hands from one piece of SQL, main._CARD_OFFER_HANDS_CTE:

  - a card counts once per match, player and round, picked when any stored
    row of it is picked (released clients store the picked card twice);
  - a round counts only when it holds at least three distinct cards (released
    clients store the first hand as the picked card alone).

Everyone's figures (get_card_stats without a player) are kept by
main._shared_answer, one answer for each of the three questions of is_ranked;
how old they may be and what a failed read does is test_shared_answer.py's.
One player's figures are read at each call.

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
import contextlib
import inspect
import os
import random
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402
from sqlalchemy.dialects import postgresql  # noqa: E402
from sqlalchemy.schema import CreateColumn  # noqa: E402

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
    """Drops every kept answer. No work may be under way."""
    for held in (main._shared_kept, main._shared_failed, main._shared_tasks):
        held.clear()


@pytest.fixture(autouse=True)
def _no_kept_figures(monkeypatch):
    """Each test has maps of its own, empty, and gives main's own back."""
    for name in ("_shared_kept", "_shared_failed", "_shared_tasks"):
        monkeypatch.setattr(main, name, {})
    monkeypatch.setattr(main, "_shared_turn", asyncio.Lock())


@contextlib.asynccontextmanager
async def _case():
    """cf_pg's case, with nothing kept from before it. The works of the kept
    answers open their sessions on it, and all have ended before it is given
    back. A turn of its own: a lock that was waited for belongs to its event loop."""
    _forget_kept()
    main._shared_turn = asyncio.Lock()
    async with cf_pg.case("offerhands") as (c, sm):
        real, database.async_session = database.async_session, sm
        try:
            yield c, sm
        finally:
            await asyncio.gather(*main._shared_tasks.values(), return_exceptions=True)
            database.async_session = real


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
    async with _case() as (c, sm):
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


@contextlib.asynccontextmanager
async def _is_ranked_of_the_model(conn):
    """matches.is_ranked as the model makes it, until the block ends.

    No migration makes this column, so the replayed schema has it from the
    ladder suite's _widen, which adds every such column without its NOT NULL.
    Here it is made again from models.Match, and every migration statement that
    names matches runs once more on top, so one that loosens the column shows.
    All of it stands in one transaction that is rolled back."""
    whole = conn.transaction()
    await whole.start()
    try:
        await conn.execute("ALTER TABLE matches DROP COLUMN is_ranked")
        await conn.execute("ALTER TABLE matches ADD COLUMN %s" % CreateColumn(
            cf_pg.models.Match.__table__.c.is_ranked).compile(dialect=postgresql.dialect()))
        for name, statement in cf_pg.ddl_statements():
            if not re.search(r"\bmatches\b", statement):
                continue
            try:
                async with conn.transaction():
                    await conn.execute(statement)
            except cf_pg._asyncpg.PostgresError as e:
                # What the build's own second pass admits, and nothing else.
                if (e.sqlstate not in cf_pg.lh._ALREADY
                        and (name, e.sqlstate) not in cf_pg.lh.REPLAY_KNOWN):
                    raise
        yield
    finally:
        await whole.rollback()


def test_pg_the_columns_everyones_read_relies_on_are_never_null():
    """A row with a null match_id, or of a match with a null is_ranked, would count
    for everyone and in neither the ranked nor the casual figures. The schema allows neither."""
    cf_pg.require_live_pg()

    async def go():
        async with _case() as (c, _sm):
            async with _is_ranked_of_the_model(c.conn):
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


# The same rule in its plain form, over the whole scope at once, written out here:
# a change of the shared SQL in main.py does not change it.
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
    """Forty seeded tables in twelve matches, half of them ranked: everyone's three figures and one player's three equal
    REFERENCE's for every card."""
    cf_pg.require_live_pg()

    async def go():
        shapes, offers_seen = collections.Counter(), collections.Counter()
        async with _case() as (c, sm):
            ids = await _players(sm, ME, OPP, THIRD)
            rng = random.Random(28402)
            mids = [uuid.UUID(int=i) for i in range(4)]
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


def test_pg_without_a_row_the_answer_is_empty_and_without_an_offer_the_picks_still_show():
    cf_pg.require_live_pg()

    async def go():
        async with _case() as (c, sm):
            ids = await _players(sm, ME, OPP)
            async with sm() as db:
                for scope in (None, "true", "false"):
                    assert await _card_stats(None, None, scope) == {}
                    assert await _card_stats(db, ME, scope) == {}
            mid = uuid.uuid4()
            await _plant_match(c.conn, mid, ids[ME], ids[OPP], BASE, ranked=True)
            await _plant_picks(c.conn, mid, ids[ME])
            _forget_kept()
            async with sm() as db:
                for scope, cards in ((None, ALL), ("true", ALL), ("false", ())):
                    assert await _card_stats(None, None, scope) == {card: (0, 0.0) for card in cards}
                    assert await _card_stats(db, ME, scope) == {card: (0, 0.0) for card in cards}
    asyncio.run(go())


def test_pg_everyones_figures_are_kept_for_each_scope_and_one_players_are_not(monkeypatch):
    """One run of the statement for each scope. A later game shows for the
    player at once. For everyone it shows after the renewal behind the callers,
    and in a scope only after that scope's own."""
    cf_pg.require_live_pg()
    clock, runs, real = {"now": 1000.0}, [], main._card_stats_rows
    monkeypatch.setattr(main, "_shared_clock", lambda: clock["now"])

    async def counted(*args):
        runs.append(args[-2:])
        return await real(*args)
    monkeypatch.setattr(main, "_card_stats_rows", counted)
    hand = [(A, T), (B, F), (C, F)]

    async def behind():
        """Waits for the renewals behind the callers; returns their keys."""
        tasks = dict(main._shared_tasks)
        await asyncio.gather(*tasks.values())
        return sorted(tasks)

    async def go():
        async with _case() as (c, sm):
            ids = await _players(sm, ME, OPP)
            mids = [uuid.uuid4(), uuid.uuid4()]
            for i, mid in enumerate(mids):
                await _plant_match(c.conn, mid, ids[ME], ids[OPP], BASE + timedelta(minutes=i),
                                   ranked=i == 0)
                await _plant_picks(c.conn, mid, ids[ME])
            await _plant_offers(c.conn, [(mids[0], ids[ME], 1, card, p) for card, p in hand])

            async def everyone(scope=None):
                return (await _card_stats(None, None, scope))[A]      # no session: the caller reads nothing itself

            assert [await everyone(s) for s in (None, "true", "false")] == [(1, 0.0), (1, 0.0), (0, 0.0)]
            assert runs == [(None, None), (None, "true"), (None, "false")]
            await _plant_offers(c.conn, [(mids[1], ids[ME], 1, card, p) for card, p in hand])
            clock["now"] += 599
            async with sm() as db:
                assert (await _card_stats(db, ME))[A] == (2, 0.0)
            assert await everyone() == (1, 0.0)
            assert await behind() == []
            clock["now"] += 1
            assert await everyone() == (1, 0.0)
            assert await behind() == ["card rarity", "cards ranked=None"]
            assert await everyone() == (2, 0.0)
            assert await everyone("false") == (0, 0.0)
            assert await behind() == ["cards ranked=false"]
            assert await everyone("false") == (1, 0.0)
            assert runs[3:] == [(ME, None), (None, None), (None, "false")]
    asyncio.run(go())


def test_pg_the_limit_and_the_read_only_mark_of_the_kept_answer_stand_behind_the_cards_statement(monkeypatch):
    """The statement of /cards leaves its transaction's settings as they were:
    everyone's 30 s and read only, and the request's own when a player is asked."""
    cf_pg.require_live_pg()
    look = main.text("SELECT current_setting('transaction_read_only'), current_setting('statement_timeout')")
    seen, real = [], main._card_stats_rows

    async def watched(db, *args):
        got = await real(db, *args)
        seen.append(tuple((await db.execute(look)).one()))
        return got
    monkeypatch.setattr(main, "_card_stats_rows", watched)

    async def go():
        async with _case() as (_c, sm):
            for scope in (None, "true", "false"):
                await _card_stats(None, None, scope)
            assert seen == [("on", "30s")] * 3
            async with sm() as db:
                own = tuple((await db.execute(look)).one())
                await _card_stats(db, ME)
            assert own[0] == "off" and own[1] != "30s"
            assert seen[3:] == [own]
    asyncio.run(go())


def test_every_reader_of_card_offers_takes_the_shared_hands():
    """No database. main.py reads card_offers in three places, each the scope
    (offer_rows) of the shared SQL; a fourth reader, or one with a rule of its
    own, is red here."""
    whole = inspect.getsource(main)
    assert whole.count("FROM card_offers") == 3
    for reader, shared in ((main.get_player_stats, "_CARD_PASS_RATE_CTE + "),
                           (main._card_stats_rows, "{_CARD_PASS_RATE_CTE}"),
                           (main._records_rows, "{_CARD_OFFER_HANDS_CTE}")):
        src = inspect.getsource(reader)
        assert src.count("FROM card_offers") == 1, reader.__name__
        assert src.count("offer_rows AS (") == 1, reader.__name__
        assert src.count(shared) == 1, reader.__name__
    # One formula for the rate, behind the shared hands.
    assert main._CARD_PASS_RATE_CTE.startswith(main._CARD_OFFER_HANDS_CTE)
    assert main._CARD_PASS_RATE_CTE.endswith(main._CARD_RATE_CTE)
    assert whole.count("::numeric / t.offered") == 1
