"""GET /players/{steam_id}/matches asks one question for the cards of the page.

OLD_HISTORY is the route's code as it stood before (comments left out): two
card questions for each game. Both run on one database here and give the same
answer; the number of statements grows by one for each further 200 games.
The one line added since is the later field `voided`, in the query and in the entry.
The old text sums the gold ledger inside its query, twice for each game; the page
reads it with one question for all its games.
"""
import datetime as dt
import json
import uuid

import pytest
from fastapi import HTTPException

import main
import pages_testkit as kit

OLD_HISTORY = r'''
async def get_player_matches(steam_id, limit, offset, name_filter, db):
    result = await db.execute(select(Player).where(Player.steam_id == steam_id))
    player = result.scalar_one_or_none()
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")

    params = {"pid": player.id, "limit": limit, "offset": offset}
    name_sql = ""
    if name_filter:
        esc = (name_filter.replace("\\", "\\\\")
                          .replace("%", "\\%")
                          .replace("_", "\\_"))
        params["namepat"] = f"%{esc}%"
        name_sql = ("          AND (CASE WHEN m.player1_id = :pid THEN p2.display_name "
                    "ELSE p1.display_name END) ILIKE :namepat ESCAPE '\\'\n")

    query = text(f"""
        WITH {_sitting_ctes(':pid')}
        SELECT
            m.id AS match_id,
            m.ended_at,
            m.winner_id,
            m.is_ranked,
            (m.invalidated_at IS NOT NULL) AS voided,
            m.session_uuid,
            rs.rules AS series_rules,
            (m.invalidated_at IS NULL AND ROW_NUMBER() OVER (
                PARTITION BY sit.sn,
                             CASE WHEN m.player1_id = :pid THEN m.player2_id ELSE m.player1_id END,
                             m.is_ranked, (m.invalidated_at IS NULL)
                ORDER BY m.ended_at DESC, m.created_at DESC, m.id DESC) = 1) AS sitting_head,
            CASE WHEN m.player1_id = :pid THEN m.p1_rounds_won ELSE m.p2_rounds_won END AS player_rounds,
            CASE WHEN m.player1_id = :pid THEN m.p2_rounds_won ELSE m.p1_rounds_won END AS opp_rounds,
            CASE WHEN m.player1_id = :pid THEN m.p1_points_total ELSE m.p2_points_total END AS player_points,
            CASE WHEN m.player1_id = :pid THEN m.p2_points_total ELSE m.p1_points_total END AS opp_points,
            CASE WHEN m.player1_id = :pid THEN p2.steam_id ELSE p1.steam_id END AS opp_steam_id,
            CASE WHEN m.player1_id = :pid THEN p2.display_name ELSE p1.display_name END AS opp_name,
            CASE WHEN m.player1_id = :pid THEN m.player2_id ELSE m.player1_id END AS opp_id,
            CASE WHEN m.player1_id = :pid THEN si2.name        ELSE si1.name        END AS opp_title,
            CASE WHEN m.player1_id = :pid THEN si2.preview_color ELSE si1.preview_color END AS opp_title_color,
            CASE WHEN m.player1_id = :pid THEN si2.sku ELSE si1.sku END AS opp_title_sku,
            CASE WHEN m.player1_id = :pid THEN gr2.rating ELSE gr1.rating END AS opp_rating,
            m.series_id::text AS series_id,
            rs.status AS series_status,
            rs.p1_series_wins AS s_p1w,
            rs.p2_series_wins AS s_p2w,
            rs.player1_id AS s_p1id,
            CASE WHEN rs.player1_id = :pid THEN rs.p1_rating_change
                 ELSE rs.p2_rating_change END AS series_rating_change,
            CASE WHEN m.player1_id = :pid THEN m.p1_xp_gained
                 ELSE m.p2_xp_gained END AS xp_gained,
            CASE WHEN m.player1_id = :pid THEN m.p1_fps_avg ELSE m.p2_fps_avg END AS player_fps_avg,
            CASE WHEN m.player1_id = :pid THEN m.p2_fps_avg ELSE m.p1_fps_avg END AS opponent_fps_avg,
            CASE WHEN m.player1_id = :pid THEN m.p1_fps_timeline ELSE m.p2_fps_timeline END AS pl_fps_tl,
            CASE WHEN m.player1_id = :pid THEN m.p2_fps_timeline ELSE m.p1_fps_timeline END AS op_fps_tl,
            CASE WHEN m.player1_id = :pid THEN m.p1_ping_avg ELSE m.p2_ping_avg END AS pl_ping_avg,
            CASE WHEN m.player1_id = :pid THEN m.p2_ping_avg ELSE m.p1_ping_avg END AS op_ping_avg,
            CASE WHEN m.player1_id = :pid THEN m.p1_ping_timeline ELSE m.p2_ping_timeline END AS pl_ping_tl,
            CASE WHEN m.player1_id = :pid THEN m.p2_ping_timeline ELSE m.p1_ping_timeline END AS op_ping_tl,
            CASE WHEN m.player1_id = :pid THEN m.p1_hit_timeline ELSE m.p2_hit_timeline END AS pl_hit_tl,
            CASE WHEN m.player1_id = :pid THEN m.p2_hit_timeline ELSE m.p1_hit_timeline END AS op_hit_tl,
            CASE WHEN m.player1_id = :pid THEN m.p1_block_timeline ELSE m.p2_block_timeline END AS pl_block_tl,
            CASE WHEN m.player1_id = :pid THEN m.p2_block_timeline ELSE m.p1_block_timeline END AS op_block_tl,
            m.point_times,
            CASE WHEN m.player1_id = :pid THEN m.p1_bullets_fired ELSE m.p2_bullets_fired END AS pl_bf,
            CASE WHEN m.player1_id = :pid THEN m.p1_bullets_hit ELSE m.p2_bullets_hit END AS pl_bh,
            CASE WHEN m.player1_id = :pid THEN m.p1_blocks_activated ELSE m.p2_blocks_activated END AS pl_ba,
            CASE WHEN m.player1_id = :pid THEN m.p1_blocks_successful ELSE m.p2_blocks_successful END AS pl_bs,
            CASE WHEN m.player1_id = :pid THEN m.p1_keys_pressed ELSE m.p2_keys_pressed END AS pl_kp,
            CASE WHEN m.player1_id = :pid THEN m.p1_active_seconds ELSE m.p2_active_seconds END AS pl_as,
            CASE WHEN m.player1_id = :pid THEN m.p2_bullets_fired ELSE m.p1_bullets_fired END AS op_bf,
            CASE WHEN m.player1_id = :pid THEN m.p2_bullets_hit ELSE m.p1_bullets_hit END AS op_bh,
            CASE WHEN m.player1_id = :pid THEN m.p2_blocks_activated ELSE m.p1_blocks_activated END AS op_ba,
            CASE WHEN m.player1_id = :pid THEN m.p2_blocks_successful ELSE m.p1_blocks_successful END AS op_bs,
            CASE WHEN m.player1_id = :pid THEN m.p2_keys_pressed ELSE m.p1_keys_pressed END AS op_kp,
            CASE WHEN m.player1_id = :pid THEN m.p2_active_seconds ELSE m.p1_active_seconds END AS op_as,
            CASE WHEN m.player1_id = :pid THEN m.p1_damage_dealt ELSE m.p2_damage_dealt END AS pl_dmg,
            CASE WHEN m.player1_id = :pid THEN m.p2_damage_dealt ELSE m.p1_damage_dealt END AS op_dmg,
            CASE WHEN m.player1_id = :pid THEN m.p1_damage_timeline ELSE m.p2_damage_timeline END AS pl_dmg_tl,
            CASE WHEN m.player1_id = :pid THEN m.p2_damage_timeline ELSE m.p1_damage_timeline END AS op_dmg_tl,
            CASE WHEN m.player1_id = :pid THEN m.p1_deaths ELSE m.p2_deaths END AS pl_deaths,
            CASE WHEN m.player1_id = :pid THEN m.p1_deaths_boundary ELSE m.p2_deaths_boundary END AS pl_deaths_bnd,
            CASE WHEN m.player1_id = :pid THEN m.p1_deaths_own_bullet ELSE m.p2_deaths_own_bullet END AS pl_deaths_own,
            CASE WHEN m.player1_id = :pid THEN m.p2_deaths ELSE m.p1_deaths END AS op_deaths,
            CASE WHEN m.player1_id = :pid THEN m.p2_deaths_boundary ELSE m.p1_deaths_boundary END AS op_deaths_bnd,
            CASE WHEN m.player1_id = :pid THEN m.p2_deaths_own_bullet ELSE m.p1_deaths_own_bullet END AS op_deaths_own,
            CASE WHEN m.player1_id = :pid THEN m.p1_end_stats ELSE m.p2_end_stats END AS pl_end_stats,
            CASE WHEN m.player1_id = :pid THEN m.p2_end_stats ELSE m.p1_end_stats END AS op_end_stats,
            (m.player1_id = :pid) AS viewer_is_p1,
            m.point_timeline,
            COALESCE(m.duration_seconds, m.match_duration, 0) AS duration_seconds,
            COALESCE((
                SELECT SUM(gt.amount) FROM gold_transactions gt
                WHERE gt.player_id = :pid AND gt.reason IN ('xp', 'level_reward') AND gt.reference_id = m.id::text
            ), 0) AS gold_gained,
            COALESCE((
                SELECT SUM(gt.amount) FROM gold_transactions gt
                WHERE gt.player_id = :pid AND gt.reason IN ('series_win', 'series_loss') AND gt.reference_id = m.series_id::text
                  AND m.series_id IS NOT NULL
            ), 0) AS series_gold_gained
        FROM matches m
        LEFT JOIN sit ON sit.ended_at = m.ended_at
        JOIN players p1 ON p1.id = m.player1_id
        JOIN players p2 ON p2.id = m.player2_id
        LEFT JOIN shop_items si1 ON si1.id = p1.active_title_id
        LEFT JOIN shop_items si2 ON si2.id = p2.active_title_id
        LEFT JOIN glicko_ratings gr1 ON gr1.player_id = m.player1_id
        LEFT JOIN glicko_ratings gr2 ON gr2.player_id = m.player2_id
        LEFT JOIN ranked_series rs ON rs.id = m.series_id
        WHERE (m.player1_id = :pid OR m.player2_id = :pid)
          AND (m.photon_room_id IS NULL OR LEFT(m.photon_room_id, 5) != 'team_')
{name_sql}        ORDER BY m.ended_at DESC, m.created_at DESC, m.id DESC
        LIMIT :limit OFFSET :offset
    """)
    rows = (await db.execute(query, params)).mappings().all()

    _colors = await _rank_colors(db)
    _pmap, _pmap2, _pmapf = await _podium_maps_for(db, (r["opp_title_sku"] for r in rows))

    entries = []
    for row in rows:
        cards_result = await db.execute(
            select(MatchCard)
            .where(MatchCard.match_id == row["match_id"], MatchCard.player_id == player.id)
            .order_by(MatchCard.round_number, MatchCard.pick_order)
        )
        cards = [
            {"card_name": c.card_name, "card_rarity": c.card_rarity,
             "pick_order": c.pick_order, "round_number": c.round_number}
            for c in cards_result.scalars().all()
        ]

        opp_cards_result = await db.execute(
            select(MatchCard)
            .where(MatchCard.match_id == row["match_id"], MatchCard.player_id == row["opp_id"])
            .order_by(MatchCard.round_number, MatchCard.pick_order)
        )
        opp_cards = [
            {"card_name": c.card_name, "card_rarity": c.card_rarity,
             "pick_order": c.pick_order, "round_number": c.round_number}
            for c in opp_cards_result.scalars().all()
        ]

        series_id_str = row["series_id"] if "series_id" in row.keys() else None
        series_score_str = None
        series_rc = None
        if series_id_str:
            s_p1w = row["s_p1w"] or 0
            s_p2w = row["s_p2w"] or 0
            s_p1id = row["s_p1id"]
            if s_p1id == player.id:
                series_score_str = f"{s_p1w}-{s_p2w}"
            else:
                series_score_str = f"{s_p2w}-{s_p1w}"
            series_rc = float(row["series_rating_change"]) if row["series_rating_change"] is not None else None

        _opp_title, _opp_title_color = _display_title_sync(
            _colors, row["opp_title_sku"], row["opp_title"], row["opp_title_color"],
            float(row["opp_rating"]) if row["opp_rating"] is not None else None,
            podium_pos=_pmap.get(str(row["opp_id"])),
            podium_pos_2v2=_pmap2.get(str(row["opp_id"])),
            podium_pos_ffa=_pmapf.get(str(row["opp_id"])))

        entries.append(MatchHistoryEntry(
            match_id=row["match_id"],
            opponent_steam_id=row["opp_steam_id"],
            opponent_name=row["opp_name"],
            opponent_title=_opp_title,
            opponent_title_color=_opp_title_color,
            player_rounds_won=row["player_rounds"],
            opponent_rounds_won=row["opp_rounds"],
            player_points=row["player_points"] or 0,
            opponent_points=row["opp_points"] or 0,
            won=(row["winner_id"] == player.id),
            ended_at=row["ended_at"],
            is_ranked=row["is_ranked"] if "is_ranked" in row.keys() else False,
            cards_picked=cards,
            opponent_cards_picked=opp_cards,
            series_id=series_id_str,
            series_score=series_score_str,
            series_rating_change=series_rc,
            rules=_rules_history(row["series_rules"]),
            xp_gained=row["xp_gained"] or 0,
            gold_gained=row["gold_gained"] or 0,
            series_gold_gained=row["series_gold_gained"] or 0,
            player_fps_avg=row["player_fps_avg"],
            opponent_fps_avg=row["opponent_fps_avg"],
            player_fps_timeline=row["pl_fps_tl"],
            opp_fps_timeline=row["op_fps_tl"],
            player_ping_avg=row["pl_ping_avg"] or 0,
            opponent_ping_avg=row["op_ping_avg"] or 0,
            player_ping_timeline=row["pl_ping_tl"],
            opp_ping_timeline=row["op_ping_tl"],
            player_bullets_fired=row["pl_bf"], player_bullets_hit=row["pl_bh"],
            player_blocks_activated=row["pl_ba"], player_blocks_successful=row["pl_bs"],
            player_keys_pressed=row["pl_kp"], player_active_seconds=row["pl_as"],
            opp_bullets_fired=row["op_bf"], opp_bullets_hit=row["op_bh"],
            opp_blocks_activated=row["op_ba"], opp_blocks_successful=row["op_bs"],
            opp_keys_pressed=row["op_kp"], opp_active_seconds=row["op_as"],
            point_timeline=_viewer_timeline(row["point_timeline"], bool(row["viewer_is_p1"])),
            player_hit_timeline=row["pl_hit_tl"],
            opp_hit_timeline=row["op_hit_tl"],
            player_block_timeline=row["pl_block_tl"],
            opp_block_timeline=row["op_block_tl"],
            point_times=row["point_times"],
            duration_seconds=row["duration_seconds"] or 0,
            player_damage_dealt=row["pl_dmg"],
            opp_damage_dealt=row["op_dmg"],
            player_damage_timeline=row["pl_dmg_tl"],
            opp_damage_timeline=row["op_dmg_tl"],
            player_deaths=row["pl_deaths"],
            player_deaths_boundary=row["pl_deaths_bnd"],
            player_deaths_own_bullet=row["pl_deaths_own"],
            opp_deaths=row["op_deaths"],
            opp_deaths_boundary=row["op_deaths_bnd"],
            opp_deaths_own_bullet=row["op_deaths_own"],
            player_end_stats=row["pl_end_stats"],
            opp_end_stats=row["op_end_stats"],
            session_uuid=str(row["session_uuid"]) if row["session_uuid"] else None,
            sitting_head=bool(row["sitting_head"]),
            voided=bool(row["voided"]),
        ))

    return entries
'''


def _old():
    return kit.old(OLD_HISTORY)["get_player_matches"]


def _at(minutes_ago):
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0) - dt.timedelta(minutes=minutes_ago)


def _game(p1, p2, winner, at, **more):
    row = {"id": uuid.uuid4(), "player1_id": p1.id, "player2_id": p2.id, "winner_id": winner.id,
           "p1_rounds_won": 5 if winner is p1 else 2, "p2_rounds_won": 5 if winner is p2 else 2,
           "p1_points_total": 11, "p2_points_total": 7, "is_ranked": False, "ended_at": at, "created_at": at}
    row.update(more)
    return row


def _card(game, p, name, round_number, pick_order):
    return {"match_id": game["id"], "player_id": p.id, "card_name": name, "card_rarity": "Common",
            "round_number": round_number, "pick_order": pick_order}


async def _both(env, p, **kw):
    args = dict({"limit": 100, "offset": 0, "name_filter": None}, **kw)
    await kit.held(env, main.get_player_matches, p.sid, limit=1, offset=0, name_filter=None)
    before, asked_before = await kit.ask(env, _old(), p.sid, **args)
    await kit.held(env, main.get_player_matches, p.sid, limit=1, offset=0, name_filter=None)
    now, asked_now = await kit.ask(env, main.get_player_matches, p.sid, **args)
    # The order of the list is complete, so the two texts are equal whole.
    assert json.dumps(before) == json.dumps(now)
    return now, (len(asked_before), len(asked_now))


def _names(cards):
    return [c["card_name"] for c in cards]


def test_the_page_answers_as_before(monkeypatch):
    async def body(env):
        v, a, gone, other, none = await env.players(5)
        series, = await kit.put(env, "ranked_series", {
            "player1_id": a.id, "player2_id": v.id, "winner_id": v.id, "status": "completed",
            "p1_series_wins": 1, "p2_series_wins": 2, "p1_rating_change": -3.5, "p2_rating_change": 3.5})
        same = _at(5)
        first = _game(v, a, v, _at(1), photon_room_id="pages-1", p1_fps_avg=60, p2_fps_avg=55)
        second = _game(a, v, v, _at(2), is_ranked=True, series_id=series["id"])       # the viewer is player 2
        bare = _game(v, gone, gone, _at(3))                                         # no card of either side
        void = _game(v, a, a, _at(4), invalidated_at=_at(3))
        pair = [_game(v, a, v, same, series_id=series["id"]), _game(gone, v, v, same)]  # equal times
        foreign = _game(a, other, a, _at(1))                                          # not the viewer's
        await kit.put(env, "matches", first, second, bare, void, *pair, foreign)
        await kit.put(
            env, "match_cards",
            # Stored out of order: the answer goes by round, then by pick.
            _card(first, v, "V-R2", 2, 1), _card(first, v, "V-R1-P2", 1, 2), _card(first, v, "V-R1-P1", 1, 1),
            _card(first, a, "A-R1", 1, 1),
            _card(second, a, "A-ONLY", 1, 1),                                         # one side only
            _card(void, v, "V-VOID", 1, 1), _card(void, a, "A-VOID", 1, 1),
            _card(pair[0], v, "V-PAIR0", 1, 1), _card(pair[1], gone, "GONE-PAIR1", 1, 1),
            _card(foreign, a, "A-FOREIGN", 1, 1), _card(foreign, other, "O-FOREIGN", 1, 1))
        await kit.put(env, "gold_transactions", *[
            {"player_id": p.id, "amount": amount, "reason": reason, "reference_id": reference}
            for p, amount, reason, reference in (
                (v, 7, "xp", str(first["id"])), (v, 50, "level_reward", str(first["id"])),
                (v, 3, "xp", str(second["id"])),
                (v, 40, "series_win", str(series["id"])), (a, 11, "series_loss", str(series["id"])),
                (a, 900, "xp", str(first["id"])),                                    # the other player's own
                (v, 500, "bet_payout", str(first["id"])),                             # no reason of this page
                (v, 600, "xp", str(foreign["id"])))])                                 # no game of this page
        await kit.delete_player(env, gone)

        rows, _ = await _both(env, v)
        got = {r["match_id"]: (_names(r["cards_picked"]), _names(r["opponent_cards_picked"])) for r in rows}
        assert got == {
            str(first["id"]): (["V-R1-P1", "V-R1-P2", "V-R2"], ["A-R1"]),
            str(second["id"]): ([], ["A-ONLY"]),
            str(bare["id"]): ([], []),
            str(void["id"]): (["V-VOID"], ["A-VOID"]),
            str(pair[0]["id"]): (["V-PAIR0"], []),
            str(pair[1]["id"]): ([], ["GONE-PAIR1"]),
        }
        # A game has its own gold, and each game of a series the series' bonus.
        def gold(page):
            return {r["match_id"]: (r["gold_gained"], r["series_gold_gained"])
                    for r in page if r["gold_gained"] or r["series_gold_gained"]}
        assert gold(rows) == {str(first["id"]): (57, 0), str(second["id"]): (3, 40), str(pair[0]["id"]): (0, 40)}
        assert gold((await _both(env, a))[0]) == {
            str(first["id"]): (900, 0), str(second["id"]): (0, 11), str(pair[0]["id"]): (0, 11)}
        assert rows[0]["cards_picked"][1] == {
            "card_name": "V-R1-P2", "card_rarity": "Common", "pick_order": 2, "round_number": 1, "rolled": False}
        assert rows[3]["match_id"] == str(void["id"]) and rows[3]["sitting_head"] is False
        assert rows[1]["series_score"] == "2-1" and rows[2]["opponent_name"] == "[Deleted User]"

        # The other players' pages, a later page, a name search, no game, nobody.
        assert len((await _both(env, a))[0]) == 5
        assert [r["match_id"] for r in (await _both(env, v, limit=2, offset=1))[0]] == [
            str(second["id"]), str(bare["id"])]
        assert len((await _both(env, v, name_filter="deleted"))[0]) == 2
        assert (await _both(env, none))[0] == []
        for fn in (_old(), main.get_player_matches):
            with pytest.raises(HTTPException) as refused:
                await kit.ask(env, fn, str(int(none.sid) + 1000), limit=1, offset=0, name_filter=None)
            assert refused.value.status_code == 404
    kit.case(monkeypatch, body)


def test_the_statements_do_not_grow_with_the_page(monkeypatch):
    async def body(env):
        v, a = await env.players(2)
        assert await _both(env, v) == ([], (2, 3))
        games = [_game(v, a, v, _at(n + 1)) for n in range(400)]
        await kit.put(env, "matches", *games)
        await kit.put(env, "match_cards", *[_card(g, p, "C%d" % n, 1, 1)
                                            for n, g in enumerate(games) for p in (v, a)])
        counts = {}
        for limit in (1, 50, 200, 201, 400):
            rows, counts[limit] = await _both(env, v, limit=limit)
            assert [_names(r["cards_picked"]) for r in rows] == [["C%d" % n] for n in range(limit)]
        # One card question for at most 200 games: the 201st game asks a second one.
        # One gold question for the whole page, also for an empty one.
        assert counts == {1: (4, 4), 50: (102, 4), 200: (402, 4), 201: (404, 5), 400: (802, 5)}, counts
    kit.case(monkeypatch, body)


def test_the_loop_is_given_back_before_each_200_games(monkeypatch):
    """_rules_history is called once for each entry the page builds."""
    async def body(env):
        v, a = await env.players(2)
        await kit.put(env, "matches", *[_game(v, a, v, _at(n + 1)) for n in range(401)])

        async def page():
            rows, _ = await kit.ask(env, main.get_player_matches, v.sid, limit=2000, offset=0, name_filter=None)
            assert len(rows) == 401
        got = await kit.stretches(env, "_rules_history", page)
        # The 0: after the last card question a turn comes before the first entry.
        assert got == [0, 200, 200, 1], got
    kit.case(monkeypatch, body)


def test_the_entries_do_not_read_the_players_row(monkeypatch):
    """The session forgets its loaded rows once the page's games are read: the
    cards, the score and the winner are still the viewer's."""
    async def body(env):
        v, a = await env.players(2)
        series, = await kit.put(env, "ranked_series", {
            "player1_id": v.id, "player2_id": a.id, "winner_id": v.id, "status": "completed",
            "p1_series_wins": 2, "p2_series_wins": 1, "p1_rating_change": 3.5, "p2_rating_change": -3.5})
        game = _game(v, a, v, _at(1), is_ranked=True, series_id=series["id"])
        await kit.put(env, "matches", game)
        await kit.put(env, "match_cards", _card(game, v, "V", 1, 1), _card(game, a, "A", 1, 1))
        real = main._podium_maps_for

        async def forgetting(db, skus):
            maps = await real(db, skus)
            db.expire_all()
            return maps
        with env.mp.context() as patch:
            patch.setattr(main, "_podium_maps_for", forgetting)
            (row,), _ = await kit.ask(env, main.get_player_matches, v.sid, limit=1, offset=0, name_filter=None)
        assert (_names(row["cards_picked"]), _names(row["opponent_cards_picked"])) == (["V"], ["A"])
        assert (row["series_score"], row["won"]) == ("2-1", True)
    kit.case(monkeypatch, body)


def test_without_the_hold_the_page_sends_the_colour_read_besides(monkeypatch):
    async def body(env):
        v, a = await env.players(2)
        await kit.put(env, "matches", _game(v, a, v, _at(1)))
        await kit.only_the_colours_fall_due(env, main.get_player_matches, v.sid, limit=5, offset=0, name_filter=None)
    kit.case(monkeypatch, body)
