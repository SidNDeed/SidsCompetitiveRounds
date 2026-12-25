"""The kept answers of /cards without a player, /cards/leaders-summary and
/cards/pickers-summary on a real PostgreSQL (CARDS-HELD, commit 2). The case,
its data and the old /cards statement are test_cards_page_pg.py's; OLD_LEADERS
and OLD_PICKERS are the two statements as they stood at de6d1398. The leaders'
order was complete already; the pickers' left equal picks and wins open, here
the player's id decides them.
"""
import os
import sys

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from test_cards_page_pg import PLAYERS, RANKED, ask_cards, case, live, main, old_cards  # noqa: E402,F401

OLD_LEADERS = """
WITH per AS (
    SELECT mc.card_name, mc.player_id,
           COUNT(DISTINCT mc.match_id) FILTER (WHERE m.winner_id = mc.player_id) AS wins,
           COUNT(DISTINCT mc.match_id) FILTER (
               WHERE m.winner_id = mc.player_id
                 AND CASE WHEN m.player1_id = mc.player_id THEN m.p2_rounds_won ELSE m.p1_rounds_won END = 0) AS sweeps
      FROM match_cards mc
      JOIN matches m ON m.id = mc.match_id
      JOIN players pp ON pp.id = mc.player_id AND pp.deleted_at IS NULL
     WHERE m.invalidated_at IS NULL
     GROUP BY mc.card_name, mc.player_id),
sw AS (SELECT per.*, ROW_NUMBER() OVER (PARTITION BY card_name ORDER BY sweeps DESC, wins DESC, player_id) AS rn
         FROM per WHERE sweeps > 0),
wn AS (SELECT per.*, ROW_NUMBER() OVER (PARTITION BY card_name ORDER BY wins DESC, sweeps DESC, player_id) AS rn
         FROM per WHERE wins > 0)
SELECT 's' AS grp, s.card_name, p.display_name, p.steam_id, s.sweeps AS n, s.rn
  FROM sw s JOIN players p ON p.id = s.player_id WHERE s.rn <= :lim
UNION ALL
SELECT 'w' AS grp, w.card_name, p.display_name, p.steam_id, w.wins AS n, w.rn
  FROM wn w JOIN players p ON p.id = w.player_id WHERE w.rn <= :lim
 ORDER BY grp, card_name ASC, rn ASC
"""


async def old_leaders(db, limit):
    out = {"s": [], "w": []}
    for r in (await db.execute(text(OLD_LEADERS), {"lim": limit})).mappings().all():
        name = (r["display_name"] or r["steam_id"] or "").replace("|", "/")
        out[r["grp"]].append(f"{r['card_name']}|{name}|{int(r['n'] or 0)}")
    return out["s"], out["w"]


async def ask_leaders(db, limit=5):
    got = await main.get_card_leaders_summary(limit_per_card=limit, db=db)
    return got.sweepers, got.winners


OLD_PICKERS = """
WITH per AS (
    SELECT mc.card_name, mc.player_id,
           COUNT(*) AS picks,
           COUNT(DISTINCT mc.match_id) AS games,
           COUNT(DISTINCT mc.match_id) FILTER (WHERE m.winner_id = mc.player_id) AS wins
      FROM match_cards mc
      JOIN matches m ON m.id = mc.match_id
      JOIN players pp ON pp.id = mc.player_id AND pp.deleted_at IS NULL
     WHERE m.invalidated_at IS NULL
     GROUP BY mc.card_name, mc.player_id),
ranked_per AS (
    SELECT per.*, ROW_NUMBER() OVER (PARTITION BY per.card_name
                                     ORDER BY per.picks DESC, per.wins DESC, per.player_id) AS rn
      FROM per)
SELECT r.card_name, p.display_name, p.steam_id, r.picks, r.games, r.wins
  FROM ranked_per r JOIN players p ON p.id = r.player_id
 WHERE r.rn <= :lim
 ORDER BY r.card_name ASC, r.rn ASC
"""


async def old_pickers(db, limit):
    out = []
    for r in (await db.execute(text(OLD_PICKERS), {"lim": limit})).mappings().all():
        name = (r["display_name"] or r["steam_id"] or "").replace("|", "/")
        games = int(r["games"] or 0)
        wr = round(int(r["wins"] or 0) / games, 4) if games > 0 else 0.0
        out.append(f"{r['card_name']}|{name}|{int(r['picks'] or 0)}|{wr}")
    return out


async def ask_pickers(db, limit=3):
    return (await main.get_card_pickers_summary(limit_per_card=limit, db=db)).entries


@pytest.mark.parametrize("is_ranked", RANKED)
def test_the_kept_list_gives_every_cut_the_old_statement_gave_and_asks_once(live, monkeypatch, is_ranked):
    runs, real = [], main._card_stats_rows

    async def counted(*args):
        runs.append(args[-1])
        return await real(*args)
    monkeypatch.setattr(main, "_card_stats_rows", counted)

    async def body(sm):
        async with sm() as db:
            for sort_by in ("times_picked", "win_rate", "card_name", "nonsense"):
                for order in ("desc", "asc"):
                    for min_picks, limit in ((1, 200), (2, 200), (0, 12), (5, 3)):
                        q = dict(is_ranked=is_ranked, sort_by=sort_by, order=order, min_picks=min_picks, limit=limit)
                        want = await old_cards(db, **q)
                        assert want and any(0 < r["pass_rate"] < 1 for r in want), q
                        # no session of the request is used: there is none
                        assert await ask_cards(None, **q) == want, q
        assert sorted(main._shared_kept) == ["card rarity", f"cards ranked={is_ranked}"]
        assert runs == [is_ranked], "the list was worked out again"
    live(body)


def test_another_word_for_ranked_is_the_question_without_it(live):
    async def body(sm):
        async with sm() as db:
            assert await ask_cards(None, is_ranked="maybe") == await old_cards(db)
        assert sorted(main._shared_kept) == ["card rarity", "cards ranked=None"]
    live(body)


def test_a_player_s_cards_never_come_from_the_kept_list_nor_go_into_it(live):
    async def body(sm):
        async with sm() as db:
            for steam in PLAYERS[:3]:
                assert await ask_cards(db, steam_id=steam) == await old_cards(db, steam_id=steam)
        assert list(main._shared_kept) == ["card rarity"]
    live(body)


def test_who_changes_an_answer_changes_no_other(live):
    async def body(sm):
        async def ask():
            return await main.get_card_stats(sort_by="times_picked", order="desc", limit=200, min_picks=1,
                                             steam_id=None, is_ranked=None, db=None)
        first = await ask()
        want = [r.model_dump() for r in first]
        for r in first:
            r.card_name, r.times_picked = "changed", -1
        first.clear()
        assert [r.model_dump() for r in await ask()] == want
    live(body)


def test_the_leaders_are_what_the_old_statement_gave_at_every_limit(live):
    async def body(sm):
        async with sm() as db:
            for limit in range(1, 9):
                want = await old_leaders(db, limit)
                assert await ask_leaders(db, limit) == want, limit
                assert max(sum(row.startswith("Homing|") for row in part) for part in want) == limit
            assert all(row.count("|") == 2 for part in want for row in part)
            assert list(main._shared_kept) == ["card leaders"]
    live(body)


def test_a_deleted_player_leaves_the_kept_leaders_and_a_renamed_one_stands_with_the_new_name(live):
    async def body(sm):
        async with sm() as db:
            _sweepers, winners = await ask_leaders(db)
            ranks = [row.split("|")[1] for row in winners if row.startswith("Homing|")]
            gone, renamed = ranks[0].replace("/", "|"), ranks[1].replace("/", "|")
            kept = main._shared_kept["card leaders"]
            await db.execute(text("UPDATE players SET deleted_at = NOW() WHERE display_name = :n"), {"n": gone})
            await db.execute(text("UPDATE players SET display_name = 'New | name' WHERE display_name = :n"), {"n": renamed})
            await db.commit()
            try:
                got = await ask_leaders(db)
                assert main._shared_kept["card leaders"] is kept, "the kept rows were worked out anew"
                rows = got[0] + got[1]
                assert not [r for r in rows if r.split("|")[1] == ranks[0]], "a deleted player is named"
                assert not [r for r in rows if r.split("|")[1] == ranks[1]], "the old name is shown"
                assert [r for r in rows if r.split("|")[1] == "New / name"]
                # the next in rank stands in the free place, as if asked anew
                assert got == await old_leaders(db, 5)
                assert await ask_leaders(db, 8) == await old_leaders(db, 8)
            finally:
                await db.execute(text("UPDATE players SET deleted_at = NULL WHERE display_name = :n"), {"n": gone})
                await db.execute(text("UPDATE players SET display_name = :n WHERE display_name = 'New | name'"),
                                 {"n": renamed})
                await db.commit()
    live(body)


def test_the_pickers_are_what_the_old_statement_gave_at_every_limit(live):
    async def body(sm):
        async with sm() as db:
            for limit in range(1, 6):
                want = await old_pickers(db, limit)
                assert await ask_pickers(db, limit) == want, limit
                assert sum(row.startswith("Homing|") for row in want) == limit
            assert all(row.count("|") == 3 for row in want)
            assert list(main._shared_kept) == ["card pickers"]
    live(body)


def test_a_deleted_picker_gives_his_place_to_the_next_and_a_new_name_shows_at_once(live):
    async def body(sm):
        async with sm() as db:
            ranks = [r.split("|")[1] for r in await ask_pickers(db, 5) if r.startswith("Homing|")]
            gone, renamed = ranks[0].replace("/", "|"), ranks[1].replace("/", "|")
            kept = main._shared_kept["card pickers"]
            await db.execute(text("UPDATE players SET deleted_at = NOW() WHERE display_name = :n"), {"n": gone})
            await db.execute(text("UPDATE players SET display_name = 'New | name' WHERE display_name = :n"), {"n": renamed})
            await db.commit()
            try:
                got = await ask_pickers(db, 5)
                assert main._shared_kept["card pickers"] is kept, "the kept rows were worked out anew"
                shown = [r.split("|")[1] for r in got if r.startswith("Homing|")]
                assert len(shown) == 5 and shown[0] == "New / name" and ranks[0] not in shown, shown
                assert got == await old_pickers(db, 5)
            finally:
                await db.execute(text("UPDATE players SET deleted_at = NULL WHERE display_name = :n"), {"n": gone})
                await db.execute(text("UPDATE players SET display_name = :n WHERE display_name = 'New | name'"),
                                 {"n": renamed})
                await db.commit()
    live(body)


def test_no_name_is_in_what_is_kept(live):
    async def body(sm):
        async with sm() as db:
            await ask_leaders(db)
            await ask_pickers(db)
            await ask_cards(None)
            held = repr(main._shared_kept)
            assert "card leaders" in held and "card pickers" in held
            assert "Cards " not in held and not [s for s in PLAYERS if s in held]
    live(body)
