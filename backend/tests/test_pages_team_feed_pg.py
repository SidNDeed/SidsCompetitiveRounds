"""The feed of all 2v2 series asks once for the games, the cards and the
telemetry of the whole page.

OLD_FEED holds the code of GET /team/all-series-paged as it stood before, with
three questions for each series (comments and docstring left out). Old and new
run on one database here and give the same answer.
CF_TEST_PG_DSN names the database; unset, the cases fail (inv_pg)."""
import datetime as dt
import types
import uuid

from starlette.datastructures import Headers

import main
import pages_testkit as kit

OLD_FEED = r'''
async def team_all_series_paged(
    page: int = Query(0, ge=0),
    page_size: int = Query(3, ge=1, le=20),
    participant_steam_id: str = Query(None, max_length=32),
    db: AsyncSession = Depends(get_db),
    request: Request = None,
):
    reads_null = _reads_not_recorded(request)
    participant_clause = ""
    count_params: dict = {}
    if participant_steam_id:
        prow = (await db.execute(text(
            "SELECT id FROM players WHERE steam_id = :sid"
        ), {"sid": participant_steam_id})).first()
        if prow is None:
            return {"series": [], "page": page, "page_size": page_size,
                    "total": 0, "total_pages": 0}
        participant_clause = " AND :pid IN (s.t1a_id, s.t1b_id, s.t2a_id, s.t2b_id)"
        count_params["pid"] = prow[0]
    total_q = await db.execute(text(
        "SELECT COUNT(*) FROM team_series s WHERE s.status='completed'" + participant_clause
    ), count_params)
    total = total_q.scalar() or 0

    series_q = text("""
        SELECT s.id AS series_id, s.completed_at, s.created_at,
               s.t1_series_wins, s.t2_series_wins, s.winner_team, s.rules,
               s.t1a_id, s.t1b_id, s.t2a_id, s.t2b_id,
               s.t1a_rating_change, s.t1b_rating_change, s.t2a_rating_change, s.t2b_rating_change,
               s.t1a_gold_earned, s.t1b_gold_earned, s.t2a_gold_earned, s.t2b_gold_earned,
               s.t1a_xp_earned,   s.t1b_xp_earned,   s.t2a_xp_earned,   s.t2b_xp_earned,
               p1a.steam_id AS t1a_sid, p1a.display_name AS t1a_name, ti1a.name AS t1a_title, ti1a.preview_color AS t1a_title_color,
               p1b.steam_id AS t1b_sid, p1b.display_name AS t1b_name, ti1b.name AS t1b_title, ti1b.preview_color AS t1b_title_color,
               p2a.steam_id AS t2a_sid, p2a.display_name AS t2a_name, ti2a.name AS t2a_title, ti2a.preview_color AS t2a_title_color,
               p2b.steam_id AS t2b_sid, p2b.display_name AS t2b_name, ti2b.name AS t2b_title, ti2b.preview_color AS t2b_title_color,
               ti1a.sku AS t1a_title_sku, ti1b.sku AS t1b_title_sku,
               ti2a.sku AS t2a_title_sku, ti2b.sku AS t2b_title_sku,
               g1a.rating AS t1a_rating, g1b.rating AS t1b_rating,
               g2a.rating AS t2a_rating, g2b.rating AS t2b_rating,
               v1a.rating AS t1a_rating_1v1, v1b.rating AS t1b_rating_1v1,
               v2a.rating AS t2a_rating_1v1, v2b.rating AS t2b_rating_1v1
          FROM team_series s
          JOIN players p1a ON p1a.id = s.t1a_id
          JOIN players p1b ON p1b.id = s.t1b_id
          JOIN players p2a ON p2a.id = s.t2a_id
          JOIN players p2b ON p2b.id = s.t2b_id
          LEFT JOIN shop_items ti1a ON ti1a.id = p1a.active_title_id
          LEFT JOIN shop_items ti1b ON ti1b.id = p1b.active_title_id
          LEFT JOIN shop_items ti2a ON ti2a.id = p2a.active_title_id
          LEFT JOIN shop_items ti2b ON ti2b.id = p2b.active_title_id
          LEFT JOIN glicko_ratings_2v2 g1a ON g1a.player_id = s.t1a_id
          LEFT JOIN glicko_ratings_2v2 g1b ON g1b.player_id = s.t1b_id
          LEFT JOIN glicko_ratings_2v2 g2a ON g2a.player_id = s.t2a_id
          LEFT JOIN glicko_ratings_2v2 g2b ON g2b.player_id = s.t2b_id
          LEFT JOIN glicko_ratings v1a ON v1a.player_id = s.t1a_id
          LEFT JOIN glicko_ratings v1b ON v1b.player_id = s.t1b_id
          LEFT JOIN glicko_ratings v2a ON v2a.player_id = s.t2a_id
          LEFT JOIN glicko_ratings v2b ON v2b.player_id = s.t2b_id
         WHERE s.status = 'completed'""" + participant_clause + """
         ORDER BY s.completed_at DESC, s.id DESC
         LIMIT :lim OFFSET :off
    """)
    page_params = {"lim": page_size, "off": page * page_size}
    page_params.update(count_params)
    rows = (await db.execute(series_q, page_params)).mappings().all()

    _tcolors = {}
    try:
        async with db.begin_nested():
            if rows:
                for c in (await db.execute(text(
                    "SELECT id::text AS sid, t1_color_name, t1_color_hex,"
                    "       t2_color_name, t2_color_hex FROM team_series"
                    "  WHERE id = ANY(CAST(:sids AS uuid[]))"
                ), {"sids": [str(r["series_id"]) for r in rows]})).mappings().all():
                    _tcolors[c["sid"]] = c
    except Exception:
        pass

    _colors = await _rank_colors(db)
    _pmap, _pmap2, _pmapf = await _podium_maps_for(
        db, (r[f"{pfx}_title_sku"]
             for r in rows for pfx in ("t1a", "t1b", "t2a", "t2b")))
    out_series = []
    for r in rows:
        m_q = text("""
            SELECT id AS match_id, ended_at, t1_rounds_won, t2_rounds_won,
                   t1_points_total, t2_points_total, duration_seconds,
                   t1a_fps_avg, t1b_fps_avg, t2a_fps_avg, t2b_fps_avg,
                   t1a_end_stats, t1b_end_stats, t2a_end_stats, t2b_end_stats,
                   t1a_id, t1b_id, t2a_id, t2b_id
              FROM team_matches
             WHERE series_id = :sid AND invalidated_at IS NULL
             ORDER BY ended_at ASC
        """)
        m_rows = (await db.execute(m_q, {"sid": r["series_id"]})).mappings().all()
        matches = []
        match_ids = [m["match_id"] for m in m_rows]
        pid_to_sid = {
            str(r["t1a_id"]): r["t1a_sid"], str(r["t1b_id"]): r["t1b_sid"],
            str(r["t2a_id"]): r["t2a_sid"], str(r["t2b_id"]): r["t2b_sid"],
        }
        cards_by_match: dict = {}
        tele_by_match: dict = {}
        if match_ids:
            c_q = text("""
                SELECT match_id, player_id, card_name, pick_order, round_number
                  FROM team_match_cards
                 WHERE match_id = ANY(:mids)
                 ORDER BY match_id, player_id, round_number, pick_order
            """)
            c_rows = (await db.execute(c_q, {"mids": match_ids})).mappings().all()
            for c in c_rows:
                mid_key = str(c["match_id"])
                sid_for = pid_to_sid.get(str(c["player_id"]))
                if not sid_for: continue
                cards_by_match.setdefault(mid_key, {}).setdefault(sid_for, []).append(c["card_name"])
            t_rows = (await db.execute(text("""
                SELECT match_id, player_id, fps_timeline, ping_timeline, ping_avg,
                       hit_timeline, block_timeline, damage_dealt_timeline,
                       bullets_fired, bullets_hit,
                       blocks_activated, blocks_successful
                  FROM team_match_telemetry
                 WHERE match_id = ANY(:mids)
            """), {"mids": match_ids})).mappings().all()
            for t in t_rows:
                sid_for = pid_to_sid.get(str(t["player_id"]))
                if not sid_for: continue
                tele_by_match.setdefault(str(t["match_id"]), {})[sid_for] = {
                    "fps_timeline": _sample_out(t["fps_timeline"], 1),
                    "ping_timeline": _sample_out(t["ping_timeline"], 1),
                    "ping_avg": _history_counter(t["ping_avg"], reads_null),
                    "hit_timeline": _sample_out(t["hit_timeline"], 2),
                    "block_timeline": _sample_out(t["block_timeline"], 2),
                    "damage_dealt_timeline": _sample_out(t["damage_dealt_timeline"], 1),
                    "bullets_fired": _history_counter(t["bullets_fired"], reads_null),
                    "bullets_hit": _history_counter(t["bullets_hit"], reads_null),
                    "blocks_activated": _history_counter(t["blocks_activated"], reads_null),
                    "blocks_successful": _history_counter(t["blocks_successful"], reads_null),
                }
        for m in m_rows:
            fps_by_player = {}
            end_stats_by_player = {}
            for pfx in ("t1a", "t1b", "t2a", "t2b"):
                sid_for = pid_to_sid.get(str(m[f"{pfx}_id"]))
                if not sid_for:
                    continue
                if m[f"{pfx}_fps_avg"]:
                    fps_by_player[sid_for] = int(m[f"{pfx}_fps_avg"])
                if m[f"{pfx}_end_stats"]:
                    end_stats_by_player[sid_for] = m[f"{pfx}_end_stats"]
            matches.append({
                "match_id": str(m["match_id"]),
                "ended_at": m["ended_at"].isoformat() if m["ended_at"] else None,
                "t1_rounds_won": m["t1_rounds_won"], "t2_rounds_won": m["t2_rounds_won"],
                "t1_points_total": m["t1_points_total"] or 0, "t2_points_total": m["t2_points_total"] or 0,
                "duration_seconds": m["duration_seconds"] or 0,
                "fps_by_player": fps_by_player,
                "end_stats_by_player": end_stats_by_player,
                "cards_by_player": cards_by_match.get(str(m["match_id"]), {}),
                "telemetry_by_player": tele_by_match.get(str(m["match_id"]), {}),
            })

        def slot(prefix):
            _t, _tc = _display_title_sync(
                _colors, r[f"{prefix}_title_sku"], r[f"{prefix}_title"], r[f"{prefix}_title_color"],
                float(r[f"{prefix}_rating_1v1"]) if r[f"{prefix}_rating_1v1"] is not None else None,
                podium_pos=_pmap.get(str(r[f"{prefix}_id"])),
                podium_pos_2v2=_pmap2.get(str(r[f"{prefix}_id"])),
                podium_pos_ffa=_pmapf.get(str(r[f"{prefix}_id"])))
            return {
                "steam_id": r[f"{prefix}_sid"], "name": r[f"{prefix}_name"],
                "title": _t, "title_color": _tc,
                "rating": float(r[f"{prefix}_rating"]) if r[f"{prefix}_rating"] is not None else 1500.0,
                "rating_change": float(r[f"{prefix}_rating_change"] or 0),
                "gold_earned": int(r[f"{prefix}_gold_earned"] or 0),
                "xp_earned":   int(r[f"{prefix}_xp_earned"] or 0),
            }
        _tc = _tcolors.get(str(r["series_id"])) or {}
        out_series.append({
            "series_id": str(r["series_id"]),
            "completed_at": r["completed_at"].isoformat() if r["completed_at"] else None,
            "winner_team": r["winner_team"],
            "t1_series_wins": r["t1_series_wins"], "t2_series_wins": r["t2_series_wins"],
            "rules": _rules_history(r["rules"]),
            "t1a": slot("t1a"), "t1b": slot("t1b"),
            "t2a": slot("t2a"), "t2b": slot("t2b"),
            "t1_color_name": _tc.get("t1_color_name") or "",
            "t1_color_hex": _tc.get("t1_color_hex") or "",
            "t2_color_name": _tc.get("t2_color_name") or "",
            "t2_color_hex": _tc.get("t2_color_hex") or "",
            "color_decided": any(_tc.get(k) is not None
                                 for k in ("t1_color_name", "t1_color_hex",
                                           "t2_color_name", "t2_color_hex")),
            "matches": matches,
        })

    return {
        "series": out_series,
        "page": page, "page_size": page_size, "total": total,
        "total_pages": (total + page_size - 1) // page_size if total else 0,
    }
'''

NULLS = types.SimpleNamespace(headers=Headers(raw=[(b"x-reads-not-recorded", b"1")]))


def _old():
    return kit.old(OLD_FEED)["team_all_series_paged"]


def _at(minutes_ago):
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0) - dt.timedelta(minutes=minutes_ago)


def _slots(four):
    return dict(zip(("t1a_id", "t1b_id", "t2a_id", "t2b_id"), (p.id for p in four)))


def _series(four, at, **more):
    row = dict(_slots(four), id=uuid.uuid4(), status="completed", winner_team=1, t1_series_wins=2, t2_series_wins=1,
               t1a_rating_change=5.0, t1b_rating_change=4.0, t2a_rating_change=-4.0, t2b_rating_change=-5.0,
               completed_at=at, created_at=at - dt.timedelta(minutes=30))
    row.update(more)
    return row


def _game(four, at, series=None, **more):
    row = dict(_slots(four), id=uuid.uuid4(), winner_team=1, t1_rounds_won=5, t2_rounds_won=3,
               t1_points_total=12, t2_points_total=9, ended_at=at, created_at=at, is_ranked=True,
               t1a_fps_avg=60, t2b_fps_avg=144)
    if series is not None:
        row["series_id"] = series["id"]
    row.update(more)
    return row


def _card(game, p, name, round_number, pick_order, **more):
    return dict({"match_id": game["id"], "player_id": p.id, "card_name": name, "card_rarity": "Common",
                 "round_number": round_number, "pick_order": pick_order}, **more)


def _tele(game, p, fired, **more):
    return dict({"match_id": game["id"], "player_id": p.id, "bullets_fired": fired}, **more)


async def _filled(env):
    p1, p2, p3, gone, extra, none = ps = await env.players(6)
    four, turned = (p1, p2, p3, gone), (p3, p2, p1, gone)
    same, tied = _at(20), _at(15)
    sa = _series(four, _at(10))                                # two standing games and a void one
    sb, sc = _series(four, same), _series(four, same)          # equal ends; no game / two games of equal time
    sd = _series((p1, p2, extra, p3), _at(50))                 # p3 and extra: in this one, extra is a slot
    live = _series((p1, p2, p3, extra), _at(30), status="active")
    del live["completed_at"]
    await kit.put(env, "team_series", sa, sb, sc, sd, live)
    a1 = _game(four, _at(12), sa, t1a_end_stats="1,2,3")
    a2 = _game(turned, _at(11), sa)                            # the slots of the game row are not the series row's
    void = _game(four, _at(13), sa, invalidated_at=_at(10))
    c1, c2 = _game(four, tied, sc), _game(four, tied, sc)
    d1, loose = _game((p1, p2, extra, p3), _at(52), sd), _game((extra, p2, p3, p1), _at(40))
    await kit.put(env, "team_matches", a1, a2, void, c1, c2, d1, loose)
    await kit.put(
        env, "team_match_cards",
        _card(a1, p1, "P1-R2", 2, 1), _card(a1, p1, "P1-R1-2", 1, 2), _card(a1, p1, "P1-R1-1", 1, 1),
        _card(a1, gone, "GONE-A1", 1, 1), _card(a1, extra, "NOT-A-SLOT", 1, 1),
        _card(a2, p3, "TIE-2", 1, 1, id=uuid.UUID(int=2)), _card(a2, p3, "TIE-1", 1, 1, id=uuid.UUID(int=1)),
        _card(void, p1, "VOID", 1, 1), _card(c1, p1, "P1-C1", 1, 1), _card(c2, p1, "P1-C2", 1, 1),
        _card(d1, extra, "EXTRA-D1", 1, 1), _card(loose, extra, "LOOSE", 1, 1))
    await kit.put(
        env, "team_match_telemetry",
        _tele(a1, p1, 10, fps_timeline="60,61", ping_avg=30, damage_dealt_timeline="0,5",
              hit_timeline="1:2,3:4", block_timeline="v2|1:0,2:1"),
        # each stream of this one has a part that is no number of its rule: answered as not recorded
        _tele(a1, p2, 20, fps_timeline="60,,61", ping_timeline="30,x", damage_dealt_timeline="0:5",
              hit_timeline="1:2,3", block_timeline="7"),
        _tele(a1, extra, 99), _tele(a2, p1, 0), _tele(void, p1, 40), _tele(c1, gone, 50), _tele(d1, extra, 60))
    await kit.delete_player(env, gone)
    return ps, {"sa": sa, "sb": sb, "sc": sc, "sd": sd, "a1": a1, "a2": a2, "c1": c1, "c2": c2, "d1": d1}


def _plain(answer):
    """The answer with what the database chose before made one: games with
    equal times as a set, two cards of one round and pick by name, telemetry
    by player id. Everything else keeps its order."""
    def game(m):
        cards = {k: sorted(v) if v[0].startswith("TIE") else v for k, v in m["cards_by_player"].items()}
        return dict(m, cards_by_player=cards, telemetry_by_player=dict(sorted(m["telemetry_by_player"].items())))
    return dict(answer, series=[dict(s, matches=kit.runs([game(m) for m in s["matches"]], lambda m: m["ended_at"]))
                                for s in answer["series"]])


async def _both(env, page=0, page_size=20, who=None, request=None):
    """(the new answer, statements before, statements now), after both agree."""
    args = {"page": page, "page_size": page_size, "participant_steam_id": who, "request": request}
    await kit.held(env, main.team_all_series_paged, page=0, page_size=1, participant_steam_id=None)
    before, asked_before = await kit.ask(env, _old(), **args)
    await kit.held(env, main.team_all_series_paged, page=0, page_size=1, participant_steam_id=None)
    now, asked_now = await kit.ask(env, main.team_all_series_paged, **args)
    # As text: the order of the keys counts too.
    assert repr(_plain(before)) == repr(_plain(now)), args
    return now, len(asked_before), len(asked_now)


def test_the_feed_answers_as_before(monkeypatch):
    async def body(env):
        assert (await _both(env))[0] == {"series": [], "page": 0, "page_size": 20, "total": 0, "total_pages": 0}
        (p1, p2, p3, gone, extra, none), s = await _filled(env)
        for who, total in ((None, 4), (p1.sid, 4), (extra.sid, 1), (none.sid, 0), (str(int(none.sid) + 1000), 0)):
            for request in (None, NULLS):
                now, _, _ = await _both(env, who=who, request=request)
                assert now["total"] == len(now["series"]) == total
        # More than one page, the last one and one behind it.
        feed = (await _both(env))[0]["series"]
        for size in (1, 3):
            pages = [(await _both(env, page=n, page_size=size))[0]["series"] for n in range(4 // size + 1)]
            assert [r for page in pages for r in page] == feed
        assert (await _both(env, page=9, page_size=3))[0]["series"] == []

        by = {r["series_id"]: r["matches"] for r in feed}
        a1, a2 = by[str(s["sa"]["id"])]
        assert [a1["match_id"], a2["match_id"]] == [str(s["a1"]["id"]), str(s["a2"]["id"])]     # the void one is out
        assert a1["cards_by_player"] == {p1.sid: ["P1-R1-1", "P1-R1-2", "P1-R2"], gone.sid: ["GONE-A1"]}
        assert {k: t["bullets_fired"] for k, t in a1["telemetry_by_player"].items()} == {p1.sid: 10, p2.sid: 20}
        first, second = (a1["telemetry_by_player"][p.sid] for p in (p1, p2))
        streams = ("fps_timeline", "ping_timeline", "hit_timeline", "block_timeline", "damage_dealt_timeline")
        assert [first[k] for k in streams] == ["60,61", None, "1:2,3:4", "v2|1:0,2:1", "0,5"]
        assert [second[k] for k in streams] == [None] * 5                           # a part that fails takes the stream
        assert a1["end_stats_by_player"] == {p1.sid: "1,2,3"}
        assert a2["fps_by_player"] == {p3.sid: 60, gone.sid: 144}                   # by the game row's own slots
        assert a2["cards_by_player"] == {p3.sid: ["TIE-1", "TIE-2"]}                # new: by id where all is equal
        assert by[str(s["sb"]["id"])] == []
        (d1,) = by[str(s["sd"]["id"])]
        assert d1["cards_by_player"] == {extra.sid: ["EXTRA-D1"]} and list(d1["telemetry_by_player"]) == [extra.sid]
        c1, c2 = by[str(s["sc"]["id"])]
        assert c1["ended_at"] == c2["ended_at"] and c1["match_id"] < c2["match_id"]  # new: by id where all is equal
    kit.case(monkeypatch, body)


def test_the_statements_do_not_grow_with_the_page(monkeypatch):
    """And the loop is given back before each series: _rules_history is called
    once for each series the page builds."""
    async def body(env):
        ps = await env.players(4)

        async def feed(page_size, who=None):
            now, before, after = await _both(env, page_size=page_size, who=who)
            return len(now["series"]), before, after

        assert await feed(20) == (0, 2, 2)
        await kit.put(env, "team_series", _series(ps, _at(1000)))                    # one series without a game
        assert await feed(1) == (1, 4, 4)

        series = [_series(ps, _at(n * 10 + 5)) for n in range(20)]
        games = [_game(ps, _at(n + 5), series[n % 20]) for n in range(201)]
        await kit.put(env, "team_series", *series)
        await kit.put(env, "team_matches", *games)
        await kit.put(env, "team_match_cards", *[_card(g, ps[n % 4], "C%d" % n, 1, 1) for n, g in enumerate(games)])
        await kit.put(env, "team_match_telemetry", *[_tele(g, ps[n % 4], n) for n, g in enumerate(games)])
        # 201 games on the page of 20 series: cards and telemetry ask twice each.
        assert [await feed(n) for n in (1, 3, 10, 20)] == [(1, 6, 6), (3, 12, 6), (10, 33, 6), (20, 63, 8)]
        assert await feed(1, ps[0].sid) == (1, 7, 7)

        async def page():
            await kit.ask(env, main.team_all_series_paged, page=0, page_size=20, participant_steam_id=None)
        got = await kit.stretches(env, "_rules_history", page)
        assert got == [0] + [1] * 20, got
    kit.case(monkeypatch, body)


def test_without_the_hold_the_feed_sends_the_colour_read_besides(monkeypatch):
    async def body(env):
        ps = await env.players(4)
        series = _series(ps, _at(5))
        await kit.put(env, "team_series", series)
        await kit.put(env, "team_matches", _game(ps, _at(6), series))
        await kit.only_the_colours_fall_due(env, main.team_all_series_paged, page=0, page_size=20,
                                            participant_steam_id=None)
    kit.case(monkeypatch, body)
