"""GET /api/v1/cards on a real PostgreSQL (CARDS-HELD, commit 1): the cheaper
statement and the kept rarity give what the statement before them gave.

OLD_CARDS is that statement as it stood at de6d1398, its comments taken out and
the card name added as the second sort key: it left the order of equal figures
to the database. Its part on the offers is not of that commit: it is the hand
rule (a card once a game, player and round, picked if any row of it is, and
only in a round of three cards or more), written in another form than main's.
A voided game stands in no figure (VOID-COUNTERS-1): the old statement counted
its picks, wins and offers, and its form here does not.
The data hold what the two forms could disagree about: cards taken twice in one
game, voided games, games without a winner, 5-0 wins, a rarity that varies, a
card row of a player of neither seat, equal counts, offers stored twice, rounds
that are no hand.

One case schema for the module, built by the ladder harness's procedure:
    LADDER_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<lane database>
    LADDER_TEST_PG_OPTOUT=1   waives the live cases deliberately (else they FAIL)
Ids are synthetic (below the first individual-account SteamID64).
"""
import asyncio
import os
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import database  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402
import ladder_pg_harness as harness  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402

PLAYERS = ["765611904280000%02d" % n for n in range(14)]
GONE = PLAYERS[13]                      # deleted before anything is asked
CARDS = ["BOMBS AWAY", "Bombs-away", "quick shot", "Quick Reload", "Leech", "leach", "Homing",
         "Shields Up", "Abyssal Countdown", "Drill Ammo"]
RARITIES = ["Common", "Uncommon", "Rare", "Unknown", None]
RANKED = (None, "true", "false")

OLD_CARDS = """
WITH stored AS (
    SELECT co.match_id, co.player_id, co.round_number, co.card_name, CASE WHEN co.was_picked THEN 1 ELSE 0 END AS taken
    FROM card_offers co {offer_join} {offer_filter}),
hands AS (
    SELECT match_id, player_id, round_number FROM stored
    GROUP BY match_id, player_id, round_number HAVING COUNT(DISTINCT card_name) >= 3),
shown AS (
    SELECT match_id, player_id, round_number, card_name, MAX(taken) AS taken FROM stored
    WHERE (match_id, player_id, round_number) IN (SELECT match_id, player_id, round_number FROM hands)
    GROUP BY match_id, player_id, round_number, card_name),
offers AS (
    SELECT card_name, COUNT(*) AS times_offered, ROUND(1.0 - SUM(taken)::numeric / COUNT(*), 4) AS pass_rate
    FROM shown GROUP BY card_name),
rarity_votes AS (SELECT card_name, card_rarity, COUNT(*) AS votes FROM match_cards
    WHERE match_id IN (SELECT id FROM matches WHERE invalidated_at IS NULL) GROUP BY card_name, card_rarity),
rarity AS (
    SELECT DISTINCT ON (card_name) card_name, card_rarity FROM rarity_votes
    ORDER BY card_name, (card_rarity IS NOT NULL AND card_rarity <> 'Unknown') DESC, votes DESC, card_rarity),
sweeps AS (
    SELECT mc.card_name, COUNT(DISTINCT mc.match_id) AS sweeps_with_card
    FROM match_cards mc JOIN matches m ON m.id = mc.match_id
    WHERE m.winner_id = mc.player_id AND m.invalidated_at IS NULL
      AND CASE WHEN m.player1_id = mc.player_id THEN m.p2_rounds_won ELSE m.p1_rounds_won END = 0
      {player_filter} {ranked_filter}
    GROUP BY mc.card_name),
stacks AS (
    SELECT s.card_name, COUNT(*) AS stacked_builds
    FROM (SELECT mc.match_id, mc.player_id, mc.card_name
            FROM match_cards mc JOIN matches m ON m.id = mc.match_id
           WHERE m.invalidated_at IS NULL {player_filter} {ranked_filter}
           GROUP BY mc.match_id, mc.player_id, mc.card_name HAVING COUNT(*) >= 2) s
    GROUP BY s.card_name)
SELECT mc.card_name, COALESCE(r.card_rarity, 'Unknown') AS card_rarity, COUNT(*) AS times_picked,
       COUNT(DISTINCT mc.match_id) AS matches_appeared, COUNT(DISTINCT mc.player_id) AS unique_players,
       SUM(CASE WHEN m.winner_id = mc.player_id THEN 1 ELSE 0 END) AS wins_with_card,
       ROUND(SUM(CASE WHEN m.winner_id = mc.player_id THEN 1 ELSE 0 END)::numeric / NULLIF(COUNT(*), 0), 4) AS win_rate,
       COALESCE(o.times_offered, 0) AS times_offered, COALESCE(o.pass_rate, 0) AS pass_rate,
       COALESCE(sw.sweeps_with_card, 0) AS sweeps_with_card, COALESCE(st.stacked_builds, 0) AS stacked_builds
FROM match_cards mc JOIN matches m ON m.id = mc.match_id
LEFT JOIN offers o ON o.card_name = mc.card_name
LEFT JOIN rarity r ON r.card_name = mc.card_name
LEFT JOIN sweeps sw ON sw.card_name = mc.card_name
LEFT JOIN stacks st ON st.card_name = mc.card_name
WHERE m.invalidated_at IS NULL {player_filter} {ranked_filter}
GROUP BY mc.card_name, r.card_rarity, o.times_offered, o.pass_rate, sw.sweeps_with_card, st.stacked_builds
HAVING COUNT(*) >= :min_picks
ORDER BY {by} {way}, card_name
LIMIT :limit
"""


async def old_cards(db, steam_id=None, is_ranked=None, sort_by="times_picked", order="desc", min_picks=1, limit=200):
    """What the old statement gives, each row a plain dict in the answer's own types."""
    who = "(SELECT id FROM players WHERE steam_id = :steam_id)"
    conds = ["mo.invalidated_at IS NULL"] + (["co.player_id = " + who] if steam_id else [])
    if is_ranked in ("true", "false"):
        conds.append("mo.is_ranked = " + is_ranked)
    sql = OLD_CARDS.format(
        offer_join="JOIN matches mo ON mo.id = co.match_id",
        offer_filter="WHERE " + " AND ".join(conds),
        player_filter="AND mc.player_id = " + who if steam_id else "",
        ranked_filter="AND m.is_ranked = " + is_ranked if is_ranked in ("true", "false") else "",
        by=sort_by if sort_by in ("times_picked", "win_rate", "card_name") else "times_picked",
        way="DESC" if order == "desc" else "ASC")
    params = {"min_picks": min_picks, "limit": limit}
    if steam_id:
        params["steam_id"] = steam_id
    rows = (await db.execute(text(sql), params)).mappings().all()
    return [{**r, "win_rate": float(r["win_rate"]), "pass_rate": float(r["pass_rate"])} for r in rows]


async def ask_cards(db, steam_id=None, is_ranked=None, sort_by="times_picked", order="desc", min_picks=1, limit=200):
    got = await main.get_card_stats(sort_by=sort_by, order=order, limit=limit, min_picks=min_picks,
                                    steam_id=steam_id, is_ranked=is_ranked, db=db)
    return [r.model_dump() for r in got]


async def _seed(schema):
    """Fixed data: the same rows in every run."""
    rnd = random.Random(1222)
    more = random.Random(28402)         # of its own, so that the draws of `rnd` give the games and picks they gave
    engine = harness.bound_engine(lh.DSN, schema)
    t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            who = [models.Player(id=uuid.UUID(int=1000 + n), steam_id=s, display_name="Cards | %02d" % n)
                   for n, s in enumerate(PLAYERS)]
            who[13].deleted_at = t0
            db.add_all(who)
            await db.flush()
            picks, offers = [], []

            def take(match, player, card, order, rarity="Rare"):
                """One pick and the stored offers of its round. In three games of four the round holds three cards
                or four, and one of them stands twice in three rounds of four. In every fourth game (the ids are
                5000 + n) it holds two cards at most, in three rows, and is no hand: test_records_shared_pg.py
                counts on those games."""
                picks.append(models.MatchCard(match_id=match.id, player_id=player.id, card_name=card,
                                              card_rarity=rarity, pick_order=order, round_number=order))
                other = rnd.choice(CARDS)
                rows = [(card, True), (other, False)]
                if match.id.int % 4 == 3:
                    rows.append((card, True))
                else:
                    left = more.sample([c for c in CARDS if c not in (card, other)], 2)
                    rows += [(c, False) for c in left]
                    rows += [[(card, True)], [(card, False)], [(left[0], False)], []][len(picks) % 4]
                offers.extend(models.CardOffer(match_id=match.id, player_id=player.id, round_number=order,
                                               card_name=c, was_picked=p) for c, p in rows)

            games = []
            for n in range(260):
                a, b = rnd.sample(who, 2)
                first, less = rnd.random() < 0.5, rnd.choice((0, 0, 1, 2, 3, 4))
                games.append(models.Match(
                    id=uuid.UUID(int=5000 + n), player1_id=a.id, player2_id=b.id,
                    p1_rounds_won=5 if first else less, p2_rounds_won=less if first else 5,
                    winner_id=None if n % 29 == 0 else (a.id if first else b.id),
                    is_ranked=rnd.random() < 0.5, photon_room_id="cards-%d" % n,
                    invalidated_at=t0 if n % 11 == 0 else None, ended_at=t0 + timedelta(minutes=n)))
                for p in (a, b):
                    for k in range(rnd.randint(1, 5)):
                        take(games[-1], p, rnd.choice(CARDS), k + 1, rnd.choice(RARITIES))
                if less == 0:           # so that every player has a 5-0 win with this card
                    take(games[-1], a if first else b, "Homing", 6)
            stranger = next(p for p in who if p.id not in (games[1].player1_id, games[1].player2_id))
            take(games[1], stranger, "Homing", 1)
            for card in ("Tie b", "Tie A", "tie c"):        # three cards of one pick each
                take(games[2], who[0], card, 9, "Unknown" if card == "Tie A" else "Common")
            db.add_all(games)
            await db.flush()
            db.add_all(picks + offers)
            await db.commit()
    finally:
        await engine.dispose()


@pytest.fixture(scope="module")
def case():
    lh._require_live_pg()
    built = {}

    async def build():
        c = harness.CaseSchema(lh.DSN, "cards_page")
        await c.__aenter__()
        try:
            await lh._build(c)
        except BaseException:
            await c.__aexit__(None, None, None)
            raise
        built.update(schema=c.schema, own=c.own)
        await c.conn.close()

    async def drop():
        conn = await harness.connect_bound(lh.DSN, built["schema"])
        try:
            await harness.drop_case_schema(conn, built["schema"], built["own"])
        finally:
            await conn.close()
    asyncio.run(build())
    try:
        asyncio.run(_seed(built["schema"]))
        yield built["schema"]
    finally:
        asyncio.run(drop())


@pytest.fixture
def live(case, monkeypatch):
    """run(body): body(session maker) on the case, with nothing kept before it.
    The helper's own sessions come from the same maker."""
    for name in ("_shared_kept", "_shared_failed", "_shared_tasks"):
        monkeypatch.setattr(main, name, {})
    monkeypatch.setattr(main, "_shared_turn", asyncio.Lock())

    def run(body):
        async def go():
            engine = harness.bound_engine(lh.DSN, case)
            sm = async_sessionmaker(engine, expire_on_commit=False)
            monkeypatch.setattr(database, "async_session", sm)
            try:
                return await body(sm)
            finally:
                await asyncio.gather(*main._shared_tasks.values(), return_exceptions=True)
                await engine.dispose()
        return asyncio.run(go())
    return run


def test_the_data_hold_what_the_two_forms_could_disagree_about(live):
    async def body(sm):
        async with sm() as db:
            rows = {r["card_name"]: r for r in await old_cards(db)}
            assert set(CARDS) <= set(rows)
            assert any(r["stacked_builds"] > 0 for r in rows.values())
            assert any(r["sweeps_with_card"] > 0 for r in rows.values())
            assert any(r["matches_appeared"] < r["times_picked"] for r in rows.values())
            assert [rows[c]["times_picked"] for c in ("Tie A", "Tie b", "tie c")] == [1, 1, 1]
            voided = (await db.execute(text(
                "SELECT COUNT(*) FROM match_cards mc JOIN matches m ON m.id = mc.match_id"
                " WHERE m.invalidated_at IS NOT NULL AND m.winner_id = mc.player_id"
                "   AND LEAST(m.p1_rounds_won, m.p2_rounds_won) = 0"))).scalar_one()
            assert voided > 0, "no 5-0 win among the voided games"
    live(body)


@pytest.mark.parametrize("is_ranked", RANKED)
def test_the_offers_hold_what_the_hand_rule_and_a_plain_count_disagree_about(live, is_ranked):
    """The control of the comparisons below: in each scope no figure of an offer is 0 for want of data, and
    each differs from the count of the stored rows, for everybody and for one player."""
    async def body(sm):
        async with sm() as db:
            for steam in (None, PLAYERS[0]):
                rows = {r["card_name"]: r for r in await old_cards(db, steam_id=steam, is_ranked=is_ranked)}
                raw = dict((await db.execute(text(
                    "SELECT co.card_name, COUNT(*) FROM card_offers co JOIN matches m ON m.id = co.match_id"
                    " JOIN players p ON p.id = co.player_id"
                    " WHERE (CAST(:s AS text) IS NULL OR p.steam_id = CAST(:s AS text))"
                    "   AND (CAST(:r AS text) IS NULL OR m.is_ranked = (CAST(:r AS text) = 'true'))"
                    " GROUP BY co.card_name"), {"s": steam, "r": is_ranked})).all())
                offered = {c: r["times_offered"] for c, r in rows.items() if c in CARDS}
                assert sum(offered.values()) < sum(raw[c] for c in offered), (steam, "nothing stands twice")
                assert any(0 < r["pass_rate"] < 1 for r in rows.values()), steam
                if steam is None:
                    assert sorted(offered) == sorted(CARDS)
                    assert all(0 < offered[c] < raw[c] for c in CARDS), (offered, raw)
            sizes = {tuple(r) for r in (await db.execute(text(
                "SELECT LEAST(COUNT(DISTINCT card_name), 3), COUNT(*) > COUNT(DISTINCT card_name) FROM card_offers"
                " GROUP BY match_id, player_id, round_number"))).all()}
            # a hand with and without a card stored twice; two cards in three rows, one card in three rows
            assert sizes == {(3, True), (3, False), (2, True), (1, True)}, sizes
    live(body)


@pytest.mark.parametrize("is_ranked", RANKED)
def test_one_player_s_cards_are_what_the_old_statement_gave(live, is_ranked):
    async def body(sm):
        async with sm() as db:
            for steam in (PLAYERS[0], PLAYERS[5], GONE):
                for sort_by in ("times_picked", "win_rate", "card_name", "nonsense"):
                    for order in ("desc", "asc"):
                        for min_picks, limit in ((1, 200), (3, 8), (0, 4)):
                            q = dict(steam_id=steam, is_ranked=is_ranked, sort_by=sort_by, order=order,
                                     min_picks=min_picks, limit=limit)
                            want = await old_cards(db, **q)
                            assert want, q
                            assert await ask_cards(db, **q) == want, q
            assert await ask_cards(db, steam_id="76561190428999999", is_ranked=is_ranked) == []
    live(body)


@pytest.mark.parametrize("is_ranked", RANKED)
def test_the_cards_of_everybody_are_what_the_old_statement_gave(live, is_ranked):
    async def body(sm):
        async with sm() as db:
            for sort_by in ("times_picked", "win_rate", "card_name", "nonsense"):
                for order in ("desc", "asc"):
                    for min_picks, limit in ((1, 200), (2, 200), (0, 12)):
                        q = dict(is_ranked=is_ranked, sort_by=sort_by, order=order, min_picks=min_picks, limit=limit)
                        want = await old_cards(db, **q)
                        assert want, q
                        assert await ask_cards(db, **q) == want, q
    live(body)


def test_one_player_s_figures_are_new_at_each_request_and_only_the_rarity_is_kept(live):
    async def body(sm):
        async with sm() as db:
            before = {r["card_name"]: r for r in await ask_cards(db, steam_id=PLAYERS[0])}
            assert list(main._shared_kept) == ["card rarity"]
            new = models.MatchCard(id=uuid.uuid4(), match_id=uuid.UUID(int=5002), player_id=uuid.UUID(int=1000),
                                   card_name="Never Seen", card_rarity="Rare", pick_order=10, round_number=10)
            again = models.MatchCard(id=uuid.uuid4(), match_id=uuid.UUID(int=5002), player_id=uuid.UUID(int=1000),
                                     card_name="Tie A", card_rarity="Unknown", pick_order=11, round_number=11)
            db.add_all([new, again])
            await db.commit()
            try:
                after = {r["card_name"]: r for r in await ask_cards(db, steam_id=PLAYERS[0])}
                assert after["Tie A"]["times_picked"] == before["Tie A"]["times_picked"] + 1
                # a card the kept map does not know yet
                assert "Never Seen" not in before and after["Never Seen"]["card_rarity"] == "Unknown"
                main._shared_kept.clear()
                renewed = {r["card_name"]: r for r in await ask_cards(db, steam_id=PLAYERS[0])}
                assert renewed["Never Seen"]["card_rarity"] == "Rare"
            finally:
                await db.delete(new)
                await db.delete(again)
                await db.commit()
    live(body)


def test_the_work_runs_read_only_with_the_limit_of_30_s(live):
    async def body(sm):
        async def look(db):
            return tuple((await db.execute(text(
                "SELECT current_setting('transaction_read_only'), current_setting('statement_timeout')"))).one())

        async def write(db):
            await db.execute(text("UPDATE players SET display_name = 'written' WHERE steam_id = :s"), {"s": PLAYERS[1]})

        assert await main._shared_answer("look", look) == ("on", "30s")
        with pytest.raises(Exception) as caught:
            await main._shared_answer("write", write)
        assert "read-only transaction" in str(caught.value)
        async with sm() as db:
            assert (await db.execute(text("SELECT COUNT(*) FROM players WHERE display_name = 'written'"))).scalar_one() == 0
    live(body)
