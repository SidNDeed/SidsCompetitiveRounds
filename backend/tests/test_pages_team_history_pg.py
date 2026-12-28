"""A player's own 2v2 history asks once for the cards of the whole page.

OLD_HISTORY holds the code of GET /team/players/{steam_id}/team-matches as it
stood before, with one card question for each game (comments and docstring left
out). Old and new run on one database here and give the same answer; the rows
are those of test_pages_team_feed_pg.py.
CF_TEST_PG_DSN names the database; unset, the cases fail (inv_pg)."""
import pytest
from fastapi import HTTPException

import main
import pages_testkit as kit
from test_pages_team_feed_pg import _at, _card, _filled, _game

OLD_HISTORY = r'''
async def get_player_team_matches(
    steam_id: str,
    limit: int = Query(50, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Player).where(Player.steam_id == steam_id))
    player = result.scalar_one_or_none()
    if not player:
        raise HTTPException(404, "Player not found")

    q = text("""
        SELECT
            tm.id AS match_id, tm.ended_at, tm.winner_team, tm.series_id,
            tm.t1_rounds_won, tm.t2_rounds_won,
            tm.t1_points_total, tm.t2_points_total,
            tm.t1a_id, tm.t1b_id, tm.t2a_id, tm.t2b_id,
            tm.t1a_fps_avg, tm.t1b_fps_avg, tm.t2a_fps_avg, tm.t2b_fps_avg,
            p1a.steam_id AS t1a_sid, p1a.display_name AS t1a_name,
            p1b.steam_id AS t1b_sid, p1b.display_name AS t1b_name,
            p2a.steam_id AS t2a_sid, p2a.display_name AS t2a_name,
            p2b.steam_id AS t2b_sid, p2b.display_name AS t2b_name,
            ts.t1_series_wins, ts.t2_series_wins, ts.winner_team AS series_winner_team,
            ts.t1a_id AS s_t1a, ts.t1b_id AS s_t1b,
            ts.rules AS series_rules,
            CASE
                WHEN :pid IN (ts.t1a_id, ts.t1b_id) THEN
                    CASE WHEN ts.t1a_id = :pid THEN ts.t1a_rating_change ELSE ts.t1b_rating_change END
                ELSE
                    CASE WHEN ts.t2a_id = :pid THEN ts.t2a_rating_change ELSE ts.t2b_rating_change END
            END AS rating_change
        FROM team_matches tm
        JOIN players p1a ON p1a.id = tm.t1a_id
        JOIN players p1b ON p1b.id = tm.t1b_id
        JOIN players p2a ON p2a.id = tm.t2a_id
        JOIN players p2b ON p2b.id = tm.t2b_id
        LEFT JOIN team_series ts ON ts.id = tm.series_id
        WHERE :pid IN (tm.t1a_id, tm.t1b_id, tm.t2a_id, tm.t2b_id)
          AND tm.invalidated_at IS NULL
        ORDER BY tm.ended_at DESC
        LIMIT :lim
    """)
    rows = (await db.execute(q, {"pid": player.id, "lim": limit})).mappings().all()

    entries: list[TeamMatchHistoryEntry] = []
    for r in rows:
        my_team = 1 if player.id in (r["t1a_id"], r["t1b_id"]) else 2
        won = (r["winner_team"] == my_team)
        cards_q = await db.execute(
            text("""SELECT player_id, card_name, card_rarity, pick_order, round_number
                   FROM team_match_cards
                   WHERE match_id = :mid
                   ORDER BY player_id, round_number, pick_order"""),
            {"mid": r["match_id"]},
        )
        cards_by_player: dict[str, list] = {}
        for c in cards_q.mappings().all():
            pid_str = str(c["player_id"])
            cards_by_player.setdefault(pid_str, []).append({
                "card_name": c["card_name"], "card_rarity": c["card_rarity"],
                "pick_order": c["pick_order"], "round_number": c["round_number"],
            })
        pid_to_sid = {
            str(r["t1a_id"]): r["t1a_sid"], str(r["t1b_id"]): r["t1b_sid"],
            str(r["t2a_id"]): r["t2a_sid"], str(r["t2b_id"]): r["t2b_sid"],
        }
        cards_by_steam: dict[str, list] = {}
        for pid_str, lst in cards_by_player.items():
            sid_for = pid_to_sid.get(pid_str)
            if sid_for:
                cards_by_steam[sid_for] = lst

        fps_by_steam: dict[str, int] = {}
        if r["t1a_fps_avg"]: fps_by_steam[r["t1a_sid"]] = int(r["t1a_fps_avg"])
        if r["t1b_fps_avg"]: fps_by_steam[r["t1b_sid"]] = int(r["t1b_fps_avg"])
        if r["t2a_fps_avg"]: fps_by_steam[r["t2a_sid"]] = int(r["t2a_fps_avg"])
        if r["t2b_fps_avg"]: fps_by_steam[r["t2b_sid"]] = int(r["t2b_fps_avg"])

        series_score = None
        if r["series_id"] is not None and r["t1_series_wins"] is not None:
            t1w, t2w = r["t1_series_wins"] or 0, r["t2_series_wins"] or 0
            in_series_team1 = player.id in (r["s_t1a"], r["s_t1b"])
            if in_series_team1:
                series_score = f"{t1w}-{t2w}"
            else:
                series_score = f"{t2w}-{t1w}"

        rating_change = None
        if r["rating_change"] is not None:
            rating_change = float(r["rating_change"])

        entries.append(TeamMatchHistoryEntry(
            match_id=r["match_id"],
            series_id=str(r["series_id"]) if r["series_id"] else "",
            ended_at=r["ended_at"],
            won=won,
            my_team=my_team,
            t1a_steam_id=r["t1a_sid"], t1a_name=r["t1a_name"],
            t1b_steam_id=r["t1b_sid"], t1b_name=r["t1b_name"],
            t2a_steam_id=r["t2a_sid"], t2a_name=r["t2a_name"],
            t2b_steam_id=r["t2b_sid"], t2b_name=r["t2b_name"],
            t1_rounds_won=r["t1_rounds_won"],
            t2_rounds_won=r["t2_rounds_won"],
            t1_points_total=r["t1_points_total"] or 0,
            t2_points_total=r["t2_points_total"] or 0,
            cards_by_player=cards_by_steam,
            series_score=series_score,
            series_rating_change=rating_change,
            fps_by_player=fps_by_steam,
            rules=_rules_history(r["series_rules"]),
        ))
    return entries
'''


def _old():
    return kit.old(OLD_HISTORY)["get_player_team_matches"]


def _plain(rows):
    """The page with games of equal time as a set and two cards of one round
    and pick by name: before, the database chose both orders."""
    def cards(picks):
        return sorted(picks, key=lambda c: c["card_name"]) if picks[0]["card_name"].startswith("TIE") else picks
    return kit.runs([dict(r, cards_by_player={k: cards(v) for k, v in r["cards_by_player"].items()}) for r in rows],
                    lambda r: r["ended_at"])


async def _both(env, sid, limit=50):
    """(the new answer, statements before, statements now), after both agree."""
    kit.all_due()     # the route reads none of what main keeps by time: no count depends on its age
    before, asked_before = await kit.ask(env, _old(), sid, limit=limit)
    now, asked_now = await kit.ask(env, main.get_player_team_matches, sid, limit=limit)
    assert _plain(before) == _plain(now), (sid, limit)
    return now, len(asked_before), len(asked_now)


def test_the_history_answers_as_before(monkeypatch):
    async def body(env):
        (p1, p2, p3, gone, extra, none), s = await _filled(env)
        for p, games in ((p1, 6), (p2, 6), (p3, 6), (gone, 4), (extra, 2), (none, 0)):
            assert len((await _both(env, p.sid))[0]) == games
        page = (await _both(env, p1.sid))[0]
        for limit in (1, 2, 4, 5):                                   # not 3: that cuts between two games of one moment
            assert (await _both(env, p1.sid, limit))[0] == page[:limit]
        tied = sorted((str(s["c1"]["id"]), str(s["c2"]["id"])), reverse=True)
        assert [r["match_id"] for r in page[:4]] == [str(s["a2"]["id"]), str(s["a1"]["id"])] + tied   # new: by id
        a2, a1 = page[:2]
        assert {k: [c["card_name"] for c in v] for k, v in a1["cards_by_player"].items()} == {
            p1.sid: ["P1-R1-1", "P1-R1-2", "P1-R2"], gone.sid: ["GONE-A1"]}           # a card of no slot is left out
        assert [c["card_name"] for c in a2["cards_by_player"][p3.sid]] == ["TIE-1", "TIE-2"]           # new: by id
        assert (a1["my_team"], a2["my_team"], page[4]["series_id"]) == (1, 2, "")
        for fn in (_old(), main.get_player_team_matches):
            with pytest.raises(HTTPException) as refused:
                await kit.ask(env, fn, str(int(none.sid) + 1000), limit=1)
            assert refused.value.status_code == 404
    kit.case(monkeypatch, body)


def test_the_statements_do_not_grow_with_the_page(monkeypatch):
    """And the loop is given back before each 200 games: _rules_history is
    called once for each entry the page builds."""
    async def body(env):
        ps = await env.players(4)
        assert await _both(env, ps[0].sid) == ([], 2, 2)
        games = [_game(ps, _at(n + 1)) for n in range(401)]
        await kit.put(env, "team_matches", *games)
        await kit.put(env, "team_match_cards", *[_card(g, ps[n % 4], "C%d" % n, 1, 1) for n, g in enumerate(games)])
        for limit, before, after in ((1, 3, 3), (50, 52, 3), (200, 202, 3), (201, 203, 4)):
            rows, asked_before, asked_now = await _both(env, ps[0].sid, limit)
            assert (len(rows), asked_before, asked_now) == (limit, before, after)

        async def page():
            await kit.ask(env, main.get_player_team_matches, ps[0].sid, limit=500)
        got = await kit.stretches(env, "_rules_history", page)
        assert got == [0, 200, 200, 1], got
    kit.case(monkeypatch, body)
