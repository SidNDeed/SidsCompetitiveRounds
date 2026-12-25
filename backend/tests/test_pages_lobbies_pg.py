"""The 2v2, 1v2 and FFA lobby browsers ask once for the members of all lobbies.

OLD_LOBBIES holds the code of the two functions as it stood before (comments
left out), with one member question for each lobby. Old and new run on one
database here and give the same answer. The lists hold 20 lobbies at most.
CF_TEST_PG_DSN names the database; unset, the cases fail (inv_pg)."""
import datetime as dt

import main
import pages_testkit as kit

OLD_LOBBIES = r'''
async def _lobby_browser_impl(mode, db, viewer_steam_id=None):
    cfg = _lobby_cfg(mode)
    lobbies = (await db.execute(text(f"""
        SELECT l.id, l.host_player_id, l.created_at,
               (l.password_hash IS NOT NULL) AS has_password,
               COUNT(q.player_id) FILTER (WHERE {LOBBY_MEMBER_FRESH_SQL}) AS live_n
          FROM {cfg['lobbies']} l
          LEFT JOIN {cfg['queue']} q ON q.series_id = l.id AND q.status = 'lobby'
         WHERE l.status = 'open'
         GROUP BY l.id, l.host_player_id, l.created_at, l.password_hash
        HAVING COUNT(q.player_id) FILTER (WHERE {LOBBY_MEMBER_FRESH_SQL}) > 0
         ORDER BY l.created_at DESC
         LIMIT 20
    """))).mappings().all()
    now = datetime.now(timezone.utc)
    lobby_live = []
    for l in lobbies:
        live = await _lobby_live_members(db, mode, l["id"])
        if not live:
            continue
        lobby_live.append((l, live))
    titles = await _lobby_browser_titles(
        db, [m["steam_id"] for _, live in lobby_live for m in live])
    _my_bets = await _lobby_my_bet_targets(
        db, mode, viewer_steam_id, [l["id"] for l, _ in lobby_live])
    out = []
    for l, live in lobby_live:
        host_id = _lobby_effective_host(l["host_player_id"], live)
        host = next((m for m in live if m["player_id"] == host_id), None)
        members = []
        for m in live:
            t, tc = titles.get(m["steam_id"], ("", ""))
            if mode == "team":
                est = int(m["completed_series"] or 0) >= TEAM_TRUST_2V2_RATING_AFTER
                rating = float(m["rating"]) if est else float(m["fallback_rating"] or 1500.0)
            else:
                est = True
                rating = float(m["rating"] or m["fallback_rating"] or 1500.0)
            members.append({
                "rating": int(round(rating)),
                "established": bool(est),
                "title_color": tc,
                "title": t,
                "name": (m["display_name"] or "?"),
            })
        out.append({
            "lobby_id": str(l["id"]),
            "host_name": (host["display_name"] if host else "?") or "?",
            "player_count": len(live),
            "max_players": cfg["players"],
            "has_password": bool(l["has_password"]),
            "age_seconds": int((now - l["created_at"]).total_seconds()) if l["created_at"] else 0,
            "bets_open": (mode in _LOBBY_BET_PARENT) and len(live) >= 2,
            "my_bet_targets": (_my_bets.get(str(l["id"])) or ("", 0))[0],
            "my_bet_amount": (_my_bets.get(str(l["id"])) or ("", 0))[1],
            "bet_targets": [{"id": m["steam_id"], "name": (m["display_name"] or "?")}
                            for m in live],
            "members": members,
        })
    return {"lobbies": out, "count": len(out)}


async def ffa_lobby_browser(steam_id, db):
    lobbies = (await db.execute(text(f"""
        SELECT l.id, l.host_player_id, l.created_at, l.is_ranked,
               (l.password_hash IS NOT NULL) AS has_password,
               COUNT(q.player_id) FILTER (WHERE {FFA_LOBBY_MEMBER_FRESH_SQL}) AS live_n
          FROM ffa_lobbies l
          LEFT JOIN ffa_queue q ON q.series_id = l.id AND q.status = 'lobby'
         WHERE l.status = 'open'
         GROUP BY l.id, l.host_player_id, l.created_at, l.is_ranked, l.password_hash
        HAVING COUNT(q.player_id) FILTER (WHERE {FFA_LOBBY_MEMBER_FRESH_SQL}) > 0
         ORDER BY l.created_at DESC
         LIMIT 20
    """))).mappings().all()
    now = datetime.now(timezone.utc)
    lobby_live = []
    for l in lobbies:
        live = await _ffa_live_lobby_members(db, l["id"])
        if not live:
            continue
        lobby_live.append((l, live))
    titles = await _lobby_browser_titles(
        db, [m["steam_id"] for _, live in lobby_live for m in live])
    _ffa_my_bets = await _lobby_my_bet_targets(
        db, "ffa", steam_id, [l["id"] for l in lobbies])
    out = []
    for l, live in lobby_live:
        host_id = _ffa_effective_host(l["host_player_id"], live)
        host = next((m for m in live if m["player_id"] == host_id), None)
        members = []
        for m in live:
            t, tc = titles.get(m["steam_id"], ("", ""))
            est = int(m["games_played"] or 0) >= 10
            rating = float(m["rating"]) if est else float(m["fallback_rating"] or 1500.0)
            members.append({
                "rating": int(round(rating)),
                "established": bool(est),
                "title_color": tc,
                "title": t,
                "name": (m["display_name"] or "?"),
            })
        out.append({
            "lobby_id": str(l["id"]),
            "host_name": (host["display_name"] if host else "?") or "?",
            "player_count": len(live),
            "max_players": FFA_MAX_PLAYERS,
            "has_password": bool(l["has_password"]),
            "age_seconds": int((now - l["created_at"]).total_seconds()) if l["created_at"] else 0,
            "bets_open": bool(l["is_ranked"] if l["is_ranked"] is not None else True),
            "my_bet_targets": (_ffa_my_bets.get(str(l["id"])) or ("", 0))[0],
            "my_bet_amount": (_ffa_my_bets.get(str(l["id"])) or ("", 0))[1],
            "bet_targets": [{"id": m["steam_id"], "name": (m["display_name"] or "?")}
                            for m in live],
            "members": members,
        })
    return {"lobbies": out, "count": len(out)}
'''

NOT_FRESH_LISTED = ("HAVING COUNT(q.player_id) FILTER (WHERE last_polled > clock_timestamp()"
                    " - INTERVAL '75 seconds') > 0", "HAVING COUNT(q.player_id) > 0")


def _now():
    return dt.datetime.now(dt.timezone.utc)


async def _browse(env, mode, viewer=None):
    """The mode's browser, old and new: (new answer, statements of both). The
    age of a lobby is counted from the call, so it is compared apart."""
    olds = kit.old(OLD_LOBBIES)
    if mode == "ffa":
        await kit.held(env, main.ffa_lobby_browser, steam_id=None)
        before, asked_before = await kit.ask(env, olds["ffa_lobby_browser"], steam_id=viewer)
        await kit.held(env, main.ffa_lobby_browser, steam_id=None)
        now, asked_now = await kit.ask(env, main.ffa_lobby_browser, steam_id=viewer)
    else:
        await kit.held(env, main._lobby_browser_impl, mode, viewer_steam_id=None)
        before, asked_before = await kit.ask(env, olds["_lobby_browser_impl"], mode, viewer_steam_id=viewer)
        await kit.held(env, main._lobby_browser_impl, mode, viewer_steam_id=None)
        now, asked_now = await kit.ask(env, main._lobby_browser_impl, mode, viewer_steam_id=viewer)
    made = {str(r["id"]): r["created_at"] for r in await env.conn.fetch(
        "SELECT id, created_at FROM %s" % {"team": "team_lobbies", "ovt": "ovt_lobbies", "ffa": "ffa_lobbies"}[mode])}
    ages = [{r["lobby_id"]: r.pop("age_seconds") for r in a["lobbies"]} for a in (before, now)]
    assert ages[0].keys() == ages[1].keys() and all(0 <= ages[1][k] - ages[0][k] <= 5 for k in ages[0])
    tie = lambda r: made[r["lobby_id"]]                                            # noqa: E731
    assert kit.runs(before["lobbies"], tie) == kit.runs(now["lobbies"], tie)
    assert before["count"] == now["count"] == len(now["lobbies"])
    return now, (len(asked_before), len(asked_now))


def _browser_case(monkeypatch, mode):
    async def body(env):
        table = {"team": "team_lobbies", "ovt": "ovt_lobbies", "ffa": "ffa_lobbies"}[mode]
        queue = {"team": "team_queue", "ovt": "ovt_queue", "ffa": "ffa_queue"}[mode]
        assert await _browse(env, mode) == ({"lobbies": [], "count": 0}, (1, 1))

        full, (host, second, third) = await env.lobby(mode, 3)
        gone, (gone_host, stays) = await env.lobby(mode, 2)
        alone, (single,) = await env.lobby(mode, 1)
        husk, (away,) = await env.lobby(mode, 1)
        for lid in (full, gone, alone, husk):
            await env.fresh(mode, lid)
        # Equal joining times: the order goes on by the player's id. The host
        # of `gone` is not fresh: another member is shown as the host.
        await env.conn.execute("UPDATE %s SET joined_at = NOW() WHERE series_id = $1" % queue, full)
        await env.stale(mode, gone_host, gone)
        await env.stale(mode, away, husk)
        await env.conn.execute("UPDATE %s SET created_at = $2 WHERE id = ANY($1::uuid[])" % table,
                               [gone, alone], _now() - dt.timedelta(minutes=9))
        await env.conn.execute("UPDATE %s SET rating = 1711, fallback_rating = 1622 WHERE player_id = $1" % queue, second.id)
        await kit.delete_player(env, third)
        if mode != "ovt":
            await env.conn.execute(
                "INSERT INTO lobby_bets (mode, lobby_id, player_id, amount, target_steams) VALUES ($1, $2, $3, 10, $4)",
                mode, full, single.id, host.sid)

        mine, counts = await _browse(env, mode, single.sid if mode != "ovt" else None)
        rows = {r["lobby_id"]: r for r in mine["lobbies"]}
        assert set(rows) == {str(full), str(gone), str(alone)}
        assert [t["id"] for t in rows[str(full)]["bet_targets"]] == [
            p.sid for p in sorted((host, second, third), key=lambda p: str(p.id))]
        assert [t["id"] for t in rows[str(gone)]["bet_targets"]] == [stays.sid]
        assert rows[str(gone)]["host_name"] == stays.name and rows[str(full)]["host_name"] == host.name
        assert [r["my_bet_amount"] for r in rows.values()].count(10) == (0 if mode == "ovt" else 1)
        assert [r["lobby_id"] for r in mine["lobbies"]][1:] == sorted((str(gone), str(alone)), reverse=True)
        assert counts == ((5, 3) if mode == "ovt" else (6, 4)), counts
        # Another caller sees the same lobbies and no wager of this one.
        other, _ = await _browse(env, mode, host.sid if mode != "ovt" else None)
        assert [r["my_bet_amount"] for r in other["lobbies"]] == [0, 0, 0]

        # A lobby that is listed and has no fresh member at the second read is left out.
        with env.rewriting(*NOT_FRESH_LISTED) as hits:
            again, _ = await _browse(env, mode)
        assert len(hits) == 4 and str(husk) not in {r["lobby_id"] for r in again["lobbies"]}
        assert again["count"] == 3
    kit.case(monkeypatch, body)


def test_the_2v2_browser_answers_as_before(monkeypatch):
    _browser_case(monkeypatch, "team")


def test_the_1v2_browser_answers_as_before(monkeypatch):
    _browser_case(monkeypatch, "ovt")


def test_the_ffa_browser_answers_as_before(monkeypatch):
    _browser_case(monkeypatch, "ffa")


def test_the_page_carries_how_sure_each_rating_is(monkeypatch):
    """rating_deviation of every member, as the one-lobby read of the 2v2 and 1v2
    lobbies gives it: the rule for a trusted 2v2 rating asks for it."""
    async def body(env):
        for mode, queue in (("team", "team_queue"), ("ovt", "ovt_queue"), ("ffa", "ffa_queue")):
            lids = [(await env.lobby(mode, 2))[0] for _ in range(2)]
            want = {}
            for lid in lids:
                await env.fresh(mode, lid)
                for r in await env.conn.fetch("SELECT player_id FROM %s WHERE series_id = $1" % queue, lid):
                    want[str(r["player_id"])] = 71.5 + 40 * len(want)
                    await env.conn.execute("UPDATE %s SET rating_deviation = $2 WHERE player_id = $1" % queue,
                                           r["player_id"], want[str(r["player_id"])])
            async with env.sm() as db:
                page = await main._lobby_members_for_page(db, mode, lids)
                alone = [] if mode == "ffa" else [
                    m for lid in lids for m in await main._lobby_live_members(db, mode, lid)]
            got = {str(m["player_id"]): m["rating_deviation"] for rows in page.values() for m in rows}
            assert got == want and len(got) == 4, (mode, got)
            assert mode == "ffa" or {str(m["player_id"]): m["rating_deviation"] for m in alone} == got, mode
    kit.case(monkeypatch, body)


def test_the_browsers_statements_do_not_grow_with_the_page(monkeypatch):
    async def body(env):
        viewer, = await env.players(1)
        for mode in ("team", "ovt", "ffa"):
            counts = {}
            for lobbies in (1, 20):
                while await env.conn.fetchval(
                        "SELECT COUNT(*) FROM %s" % {"team": "team_lobbies", "ovt": "ovt_lobbies",
                                                     "ffa": "ffa_lobbies"}[mode]) < lobbies:
                    await env.lobby(mode, 2)
                await env.conn.execute(
                    "UPDATE %s SET last_polled = clock_timestamp()" % {"team": "team_queue", "ovt": "ovt_queue",
                                                                       "ffa": "ffa_queue"}[mode])
                got, plain = await _browse(env, mode)
                assert got["count"] == lobbies
                named = None if mode == "ovt" else (await _browse(env, mode, viewer.sid))[1]
                counts[lobbies] = (plain, named)
            assert counts == {1: ((3, 3), None if mode == "ovt" else (4, 4)),
                              20: ((22, 3), None if mode == "ovt" else (23, 4))}, (mode, counts)
    kit.case(monkeypatch, body)


def test_without_the_hold_a_browser_sends_the_colour_read_besides(monkeypatch):
    async def body(env):
        for mode in ("team", "ovt", "ffa"):
            lid, _ = await env.lobby(mode, 2)
            await env.fresh(mode, lid)
            if mode == "ffa":
                await kit.only_the_colours_fall_due(env, main.ffa_lobby_browser, steam_id=None)
            else:
                await kit.only_the_colours_fall_due(env, main._lobby_browser_impl, mode, viewer_steam_id=None)
    kit.case(monkeypatch, body)
