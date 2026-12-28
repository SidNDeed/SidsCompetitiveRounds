"""NUMBERS-AGREE against PostgreSQL: the figures of a player's page say one thing.

One player's few games are written by hand, and so is every expected figure: a
voided win, a voided series, a series without a winner and cards that were
stored twice in one offer. The page, the cards tab, the pickers and /game are
the shipped routes, called as functions.
Each case is its own schema (cf_pg.case); CF_TEST_PG_DSN names the database.
Unset and not waived (CF_TEST_PG_OPTOUT=1), every case FAILS.
"""
import ast
import asyncio
import os
import sys
import uuid
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import pytest  # noqa: E402
from sqlalchemy import text  # noqa: E402

import database  # noqa: E402
import main  # noqa: E402
import cf_pg  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402
from test_reversals_pg import _rating  # noqa: E402
from test_void_counters_pg import (BASE, _compiled, _fn_source, _game, _player,  # noqa: E402
                                   _series)

A, B, C = "Agree A", "Agree B", "Agree C"


def _run(coro):
    cf_pg.require_live_pg()
    return asyncio.run(coro)


async def _offer(db, game, pid, rnd, *cards):
    """One round's offer: each card is (name, was_picked), stored as given."""
    for name, picked in cards:
        await lh._insert(db, "card_offers", {"match_id": game, "player_id": pid, "round_number": rnd,
                                             "card_name": name, "was_picked": picked})


async def _world(sm):
    """ME's games, one an hour: what counts, and beside it what does not."""
    async with sm() as db:
        me, foe = await _player(db), await _player(db)

        def at(h):
            return BASE + timedelta(hours=h)
        won = await _game(db, me, foe, winner=me, r1=5, r2=0, at=at(0), cards=[(me, A)])
        lost = await _game(db, foe, me, winner=foe, r1=5, r2=2, at=at(1), cards=[(me, B)])
        await _game(db, me, foe, winner=me, r1=5, r2=3, at=at(2), ranked=True)          # ranked, of no series
        void = await _game(db, me, foe, winner=me, r1=5, r2=0, at=at(3), voided=True, region="na", fps=144,
                           cards=[(me, A), (me, A)])
        await _game(db, me, foe, winner=me, r1=5, r2=0, at=at(4), voided=True, ranked=True, region="na")
        # the first round of the won game holds its picked card twice, the second is one card alone
        await _offer(db, won, me, 1, (A, True), (A, False), (B, False), (C, False))
        await _offer(db, won, me, 2, (A, True))
        await _offer(db, lost, me, 1, (A, False), (B, True), (C, False))
        await _offer(db, void, me, 1, (A, True), (B, False), (C, False))
        # the series: a win, a voided loss, one that ended without a winner, a win
        await _series(db, me, foe, winner=me, at=at(6), rc=8)
        await _series(db, me, foe, winner=foe, at=at(7), rc=8, voided=True)
        await lh._insert(db, "ranked_series", {"player1_id": me, "player2_id": foe, "status": "completed",
                                               "created_at": at(8), "completed_at": at(8)})
        await _series(db, me, foe, winner=me, at=at(9), rc=8)
        await db.commit()
        return (await db.execute(text("SELECT steam_id FROM players WHERE id = :i"), {"i": me})).scalar()


PAGE = {
    "total_matches": 3, "wins": 2, "losses": 1, "casual_wins": 1, "casual_losses": 1,
    "sweeps_given": 1, "sweeps_taken": 0, "avg_fps": 60,
    "avg_cards_per_game": 0.67,                              # two picks in three games
    "region_breakdown": [{"region": "eu", "matches": 3}],
    "ranked_series_wins": 3, "ranked_series_losses": 0,      # two series and the ranked game of no series
    "best_ranked_series_streak": 2, "current_ranked_series_streak": 2,
    "best_ranked_game_streak": 1, "current_ranked_game_streak": 1,
    "best_casual_streak": 1, "current_casual_streak": -1,
}


async def _page(sm, sid, fn=None):
    async with sm() as db:
        got = await (fn or main.get_player_stats)(steam_id=sid, viewer_steam_id=None, db=db)
    return got.model_dump()


def _figures(page):
    out = {k: page[k] for k in PAGE}
    out["avg_fps"] = int(out["avg_fps"])
    return out


def test_pg_every_figure_of_the_page_by_hand():
    async def go():
        async with cf_pg.case("agreepage") as (c, sm):
            return await _page(sm, await _world(sm))
    page = _run(go())
    assert _figures(page) == PAGE
    assert page["last_match"] == BASE + timedelta(hours=2)
    assert [f["result"] for f in page["recent_form"]] == ["W", "W"]
    assert {k["card_name"]: (k["times_picked"], k["times_offered"], k["pass_rate"]) for k in page["top_cards"]} == {
        A: (1, 2, 0.5), B: (1, 2, 0.5)}


def test_pg_the_streak_of_the_feed_and_of_the_page_are_one():
    """The feed's streak walks newest first, the page's oldest first: neither
    takes the series without a winner for a loss."""
    async def go():
        async with cf_pg.case("agreestreak") as (c, sm):
            sid = await _world(sm)
            async with sm() as db:
                return await main.get_ranked_streak(db, sid)
    assert _run(go()) == 2


def test_pg_the_cards_tab_and_the_pickers_count_what_the_page_counts(monkeypatch):
    """These routes keep their answers and work them out in sessions of their own
    (main._shared_answer): nothing is kept before the case, and those sessions
    come from the case's maker."""
    for name in ("_shared_kept", "_shared_failed", "_shared_tasks"):
        monkeypatch.setattr(main, name, {})
    monkeypatch.setattr(main, "_shared_turn", asyncio.Lock())

    async def go():
        async with cf_pg.case("agreecards") as (c, sm):
            monkeypatch.setattr(database, "async_session", sm)
            sid = await _world(sm)
            rows = {}
            for steam in (None, sid):
                async with sm() as db:
                    got = await main.get_card_stats(sort_by="card_name", order="asc", limit=200, min_picks=0,
                                                    steam_id=steam, is_ranked=None, db=db)
                rows[steam is None] = {e.card_name: (e.times_picked, e.times_offered, e.pass_rate, e.sweeps_with_card,
                                                     e.stacked_builds) for e in got}
            async with sm() as db:
                top = await main.get_card_top_pickers(card_name=A, limit=10, db=db)
            async with sm() as db:
                pick = await main.get_card_pickers_summary(limit_per_card=5, db=db)
            async with sm() as db:
                lead = await main.get_card_leaders_summary(limit_per_card=5, db=db)
            return rows, top, pick, lead
    rows, top, pick, lead = _run(go())
    want = {A: (1, 2, 0.5, 1, 0), B: (1, 2, 0.5, 0, 0)}
    assert rows == {True: want, False: want}
    assert (top.picks, top.win_rates) == ([1], [1.0])
    assert [e.split("|")[0::2] for e in pick.entries] == [[A, "1"], [B, "1"]]
    assert [e.split("|")[0::2] for e in lead.sweepers] == [[A, "1"]]
    assert [e.split("|")[0::2] for e in lead.winners] == [[A, "1"]]


# where the rule stands (the page, or the constant that the page's statement names), its text, and the planted one
HANDS = "_CARD_PASS_RATE_CTE"
MUTANTS = {
    "a-round-of-one-card": (HANDS, "WHERE s.round_size >= 3", "WHERE s.round_size >= 1"),
    "a-card-stored-twice": (HANDS, "GROUP BY r.match_id, r.player_id, r.round_number, r.card_name)",
                            "GROUP BY r.match_id, r.player_id, r.round_number, r.card_name, r.was_picked)"),
    "no-winner-is-a-loss-in-the-streak": (
        "get_player_stats", "            if r[\"winner_id\"] is None:\n                continue\n", ""),
    "no-winner-is-a-loss-in-the-form": ("get_player_stats", "          AND rs.winner_id IS NOT NULL\n", ""),
}


@pytest.mark.parametrize("mutant", sorted(MUTANTS))
def test_pg_each_rule_taken_out_changes_the_page(mutant):
    where, old, new = MUTANTS[mutant]
    src = _fn_source("get_player_stats")
    rule = getattr(main, HANDS) if where == HANDS else src
    assert rule.count(old) == 1, "the mutant's text is not where the test expects it"
    changed = _compiled("get_player_stats", src if where == HANDS else src.replace(old, new))
    if where == HANDS:
        changed.__globals__[HANDS] = rule.replace(old, new)      # _compiled's own copy, not main's

    async def go():
        async with cf_pg.case("agreemut") as (c, sm):
            sid = await _world(sm)
            return await _page(sm, sid), await _page(sm, sid, changed)
    was, now = _run(go())
    differs = sorted(k for k in was if was[k] != now[k])
    print("MUTANT %s differs in: %s" % (mutant, differs))
    assert differs


def test_the_offers_of_a_card_are_counted_by_one_rule():
    """One row for each game, player, round and card, and only rounds of three
    or more cards. The rule stands in one constant; the page, the cards tab and
    the luckiest board name it, each once, and none has a rule of its own."""
    rule = " ".join(main._CARD_OFFER_HANDS_CTE.split())
    assert ("BOOL_OR(r.was_picked) AS was_picked FROM offer_rows r"
            " GROUP BY r.match_id, r.player_id, r.round_number, r.card_name)") in rule
    assert rule.count("PARTITION BY c.match_id, c.player_id, c.round_number) AS round_size") == 1
    assert rule.count("WHERE s.round_size >= 3)") == 1
    assert main._CARD_PASS_RATE_CTE.startswith(main._CARD_OFFER_HANDS_CTE)
    for name, constant in (("get_player_stats", HANDS), ("_card_stats_rows", HANDS),
                           ("_records_rows", "_CARD_OFFER_HANDS_CTE")):
        src = _fn_source(name)
        assert src.count("FROM card_offers co") == 1 and "round_size" not in src, name
        assert [n.id for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Name)
                and n.id.startswith("_CARD_") and n.id.endswith("_CTE")] == [constant], name


def test_pg_game_lists_only_who_was_in_the_ffa_game():
    async def go():
        async with cf_pg.case("agreeffa") as (c, sm):
            gid = uuid.uuid4()
            async with sm() as db:
                pids = [await _player(db) for _ in range(4)]
                await lh._insert(db, "ffa_matches", {"id": gid, "player_count": 3, "game_number": 1,
                                                     "winner_id": pids[0], "photon_room_id": "agree-ffa",
                                                     "ended_at": BASE, "created_at": BASE})
                for k, pid in enumerate(pids):
                    await lh._insert(db, "ffa_match_players", {
                        "match_id": gid, "player_id": pid, "slot": k, "placement": k + 1, "absent": k == 3,
                        "left_early": k == 2})
                await db.commit()
            async with sm() as db:
                return await main.get_match_by_code(str(gid).replace("-", "")[:12], db=db)
    got = _run(go())
    assert got["mode"] == "ffa" and got["player_count"] == 3
    # who left the game early was in it and stays listed
    assert [(p["placement"], p["left_early"]) for p in got["players"]] == [(1, False), (2, False), (3, True)]


# -- the gates (REVERSALS 5): one population, and a void series is in none of it --

async def _ladder(sm):
    """Five rated players, best first. Who has only what was voided stands
    nowhere: {name: player id}, {name: steam id}."""
    async with sm() as db:
        names = ("only_void_series", "one_series", "only_void_game", "one_game", "beaten")
        ids = {n: await _player(db) for n in names}
        for k, n in enumerate(names):
            await _rating(db, ids[n], 1900 - 50 * k)
        other = await _player(db)                          # has no rating row: the second seat of the voided ones
        await db.execute(text("UPDATE players SET last_seen = NOW()"))
        await _series(db, ids["only_void_series"], other, winner=ids["only_void_series"], at=BASE, voided=True)
        await _series(db, ids["one_series"], ids["beaten"], winner=ids["one_series"], at=BASE)
        await _series(db, ids["beaten"], ids["one_series"], winner=ids["beaten"], at=BASE, voided=True)
        await _game(db, ids["only_void_game"], other, winner=ids["only_void_game"], r1=5, r2=1, at=BASE, ranked=True,
                    voided=True)
        await _game(db, ids["one_game"], other, winner=ids["one_game"], r1=5, r2=1, at=BASE, ranked=True)
        await db.commit()
        sids = {n: (await db.execute(text("SELECT steam_id FROM players WHERE id = :i"), {"i": i})).scalar()
                for n, i in ids.items()}
    return ids, sids


def test_pg_nobody_stands_on_any_board_because_of_a_void_series():
    async def go():
        async with cf_pg.case("agreegate") as (c, sm):
            ids, sids = await _ladder(sm)
            name_of = {str(i): n for n, i in ids.items()}
            by_sid = {s: n for n, s in sids.items()}
            days = main.LEADERBOARD_ACTIVE_DAYS
            async with sm() as db:
                board = await main.get_leaderboard(limit=50, offset=0, min_matches=1, include_inactive=False, db=db)
            async with sm() as db:
                podium = (await db.execute(text(main._PODIUM_QUERY), {"active_days": days})).scalars().all()
            async with sm() as db:
                cards = (await db.execute(text(main._PC_BOARD_RANKS_SQL),
                                          {"min_matches": 1, "active_days": days})).all()
            pages = {}
            for n, s in sids.items():
                page = await _page(sm, s)
                pages[n] = (page["standing"], page["standing_population"],
                            page["ranked_series_wins"] + page["ranked_series_losses"])
            return (board.total_players,
                    [(by_sid[e.steam_id], e.rank, e.total_matches, e.wins, e.losses) for e in board.entries],
                    [name_of[str(p)] for p in podium], {name_of[str(p)]: int(r) for p, r in cards}, pages)
    total, board, podium, cards, pages = _run(go())
    # best first: the winner of the one series, who played one ranked game, and the beaten one
    assert board == [("one_series", 1, 1, 1, 0), ("one_game", 2, 1, 1, 0), ("beaten", 3, 1, 0, 1)]
    assert total == 3
    assert podium == ["one_series", "one_game", "beaten"]
    assert cards == {"one_series": 1, "one_game": 2, "beaten": 3}
    assert pages == {"one_series": (1, 3, 1), "one_game": (2, 3, 1), "beaten": (3, 3, 1),
                     "only_void_series": (0, 3, 0), "only_void_game": (0, 3, 0)}


def test_pg_leaving_the_board_takes_nothing_from_a_player():
    """The gates change who is counted. Reading them moves no gold, no XP, no
    rating and no point of the player who is not counted any more."""
    async def go():
        async with cf_pg.case("agreekeep") as (c, sm):
            ids, sids = await _ladder(sm)
            pid = ids["only_void_series"]
            async with sm() as db:
                await db.execute(text("UPDATE players SET gold_earned = 700, total_xp = 4200 WHERE id = :p"), {"p": pid})
                await db.commit()

            async def held():
                async with sm() as db:
                    return tuple((await db.execute(text(
                        "SELECT p.gold_earned, p.gold_spent, p.total_xp, gr.rating, gr.peak_rating,"
                        "       (SELECT COUNT(*) FROM rating_history h WHERE h.player_id = p.id),"
                        "       (SELECT COUNT(*) FROM gold_transactions t WHERE t.player_id = p.id)"
                        "  FROM players p JOIN glicko_ratings gr ON gr.player_id = p.id WHERE p.id = :p"),
                        {"p": pid})).one())
            before = await held()
            async with sm() as db:
                await main.get_leaderboard(limit=50, offset=0, min_matches=1, include_inactive=False, db=db)
            await _page(sm, sids["only_void_series"])
            return before, await held()
    before, after = _run(go())
    assert before[:3] == (700, 0, 4200)
    assert after == before
