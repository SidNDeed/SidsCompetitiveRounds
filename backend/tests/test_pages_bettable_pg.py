"""GET /ffa/bettable asks its three questions once for the whole page: who can
report live points, the players, the caller's own wagers.

OLD_BETTABLE holds the code of the route as it stood before (comments left
out), with the three questions for each lobby. Old and new run on one database
here and give the same answer, but for `is_member` of a member who left: that one
has a test of its own. The list holds 20 lobbies at most.
CF_TEST_PG_DSN names the database; unset, the cases fail (inv_pg)."""
import datetime as dt
import hashlib
import hmac
import uuid

import main
import pages_testkit as kit
from inv_pg import Req

OLD_BETTABLE = r'''
async def ffa_bettable(steam_id, db):
    lobbies = (await db.execute(text("""
        SELECT l.id, l.member_ids, l.departed_ids, l.player_count, l.games_played,
               l.created_at, l.score_target, l.live_total_points, l.live_points_game,
               (SELECT MAX(m.ended_at) FROM ffa_matches m
                 WHERE m.lobby_id = l.id AND m.invalidated_at IS NULL) AS last_game_at
          FROM ffa_lobbies l
         WHERE l.status = 'active'
           AND l.is_ranked
           AND NOT l.bets_disabled
         ORDER BY l.created_at DESC LIMIT 20
    """))).mappings().all()
    me = None
    if steam_id:
        me = (await db.execute(text(
            "SELECT id FROM players WHERE steam_id = :sid"
        ), {"sid": steam_id})).scalar()
    out = []
    for l in lobbies:
        if not _ffa_lobby_is_live(l):
            continue
        window_open = _ffa_bet_window_open(l)
        if window_open and not await _live_points_capable(db, list(l["member_ids"] or [])):
            window_open = False
        departed = set(l["departed_ids"] or [])
        live_ids = [m for m in (l["member_ids"] or []) if m not in departed]
        if len(live_ids) < 2:
            continue
        field_rows = await _ffa_lobby_field(db, live_ids)
        field = [(f["steam_id"], f["rating"], f["rd"]) for f in field_rows]
        mults = _ffa_field_odds(field, _ffa_lobby_config(l)["score_target"])
        next_game = int(l["games_played"] or 0) + 1
        already = False
        if me is not None:
            already = bool((await db.execute(text(
                "SELECT 1 FROM ffa_bets WHERE lobby_id = :lid AND game_number = :g AND player_id = :pid"
            ), {"lid": l["id"], "g": next_game, "pid": me})).scalar())
        out.append({
            "lobby_id": str(l["id"]),
            "player_count": int(l["player_count"] or len(field)),
            "game_number": next_game,
            "is_member": bool(me is not None and any(f["player_id"] == me for f in field_rows)),
            "already_bet": already,
            "bets_open": window_open,
            "players": [
                {"steam_id": f["steam_id"], "display_name": f["display_name"],
                 "rating": int(round(f["rating"])),
                 "odds_multiplier": round(mults.get(f["steam_id"], 1.01), 2),
                 "bettable": window_open and mults.get(f["steam_id"], 1.01) >= 1.10}
                for f in field_rows
            ],
        })
    return {"lobbies": out}
'''


def _now():
    return dt.datetime.now(dt.timezone.utc)


def _lobby(members, seconds_ago, **more):
    row = {"id": uuid.uuid4(), "status": "active", "player_count": len(members), "member_ids": [p.id for p in members],
           "departed_ids": [], "games_played": 0, "is_ranked": True, "bets_disabled": False, "score_target": 5,
           "created_at": _now() - dt.timedelta(seconds=seconds_ago)}
    row.update(more)
    return row


def _forget_odds():
    """The odds kept for five seconds: without this, the second of two calls
    is given the first one's numbers."""
    main._FFA_ODDS_CACHE.clear()
    main._FFA_ODDS_CACHE_AT.clear()


async def _bettable(env, caller=""):
    kit.all_due()     # the route reads none of what main keeps by time: no count depends on its age
    _forget_odds()
    before, asked_before = await kit.ask(env, kit.old(OLD_BETTABLE)["ffa_bettable"], steam_id=caller)
    _forget_odds()
    now, asked_now = await kit.ask(env, main.ffa_bettable, steam_id=caller)
    made = {str(r["id"]): r["created_at"] for r in await env.conn.fetch("SELECT id, created_at FROM ffa_lobbies")}
    tie = lambda r: made[r["lobby_id"]]                                            # noqa: E731
    # The old order of a lobby's players was the database's choice.
    plain = [[dict(r, players=sorted(r["players"], key=lambda f: f["steam_id"])) for r in a["lobbies"]]
             for a in (before, now)]
    assert kit.runs(plain[0], tie) == kit.runs(plain[1], tie)
    return now["lobbies"], (len(asked_before), len(asked_now))


def _bet(lobby, game, who, on):
    return {"lobby_id": lobby["id"], "game_number": game, "player_id": who.id, "bet_on_player_id": on.id,
            "amount": 10, "odds_multiplier": 2.0}


async def _betting(env):
    a, b, c, d, caller, other = await env.players(6)
    outdated, = await env.players(1, version="1.38.0")
    silent, = await env.players(1, version=None)
    nobody = uuid.uuid4()
    same = _now() - dt.timedelta(seconds=70)
    lobbies = {
        "open": _lobby((a, b, caller), 10),
        "game2": _lobby((a, b, c), 20, games_played=1),
        "outdated": _lobby((a, b, outdated), 30),
        "silent": _lobby((a, b, silent), 40),
        "scored": _lobby((a, b, c), 50, live_points_game=1, live_total_points=2),
        "stale score": _lobby((a, b, c), 60, games_played=1, live_points_game=1, live_total_points=9),
        "tie 1": _lobby((c, d), 70, created_at=same), "tie 2": _lobby((d, c, b), 70, created_at=same, score_target=3),
        # A member who left is out of the field, and still counts for the live points.
        "left": _lobby((a, b, outdated), 80, departed_ids=[outdated.id]),
        "no row": _lobby((a, b), 90, member_ids=[a.id, nobody, b.id]),
        # Not listed: one player left, casual, no new wagers, ended long ago, over.
        "one left": _lobby((a, b), 100, departed_ids=[a.id]),
        "casual": _lobby((a, b), 110, is_ranked=False),
        "no wagers": _lobby((a, b), 120, bets_disabled=True),
        "yesterday": _lobby((a, b), 86400),
        "over": _lobby((a, b), 130, status="completed"),
    }
    await kit.put(env, "ffa_lobbies", *lobbies.values())
    await kit.put(env, "ffa_bets", _bet(lobbies["open"], 1, caller, a), _bet(lobbies["game2"], 1, caller, a),
                  _bet(lobbies["silent"], 1, other, a), _bet(lobbies["scored"], 1, other, a))
    await kit.put(env, "glicko_ratings_ffa", {"player_id": a.id, "rating": 1750.0, "rating_deviation": 80.0,
                                              "volatility": 0.06, "games_played": 12})
    await kit.put(env, "glicko_ratings", {"player_id": b.id, "rating": 1610.0, "rating_deviation": 90.0,
                                          "volatility": 0.06})
    await kit.delete_player(env, d)
    return lobbies, caller, other


def test_bettable_answers_as_before(monkeypatch):
    async def body(env):
        lobbies, caller, other = await _betting(env)
        name = {str(l["id"]): n for n, l in lobbies.items()}
        listed = ["open", "game2", "outdated", "silent", "scored", "stale score", "tie 1", "tie 2", "left", "no row"]
        mine, _ = await _bettable(env, caller.sid)
        assert sorted(name[r["lobby_id"]] for r in mine) == sorted(listed)
        ties = [r["lobby_id"] for r in mine if name[r["lobby_id"]].startswith("tie")]
        assert ties[0] > ties[1]                                                     # new: the higher id first
        # A wager on game 1 is not one on game 2 of the same lobby.
        assert [name[r["lobby_id"]] for r in mine if r["already_bet"]] == ["open"]
        assert [name[r["lobby_id"]] for r in mine if r["is_member"]] == ["open"]
        assert {name[r["lobby_id"]] for r in mine if r["bets_open"]} == {
            "open", "game2", "stale score", "tie 1", "tie 2"}
        by = {name[r["lobby_id"]]: r for r in mine}
        assert len(by["left"]["players"]) == len(by["no row"]["players"]) == 2
        assert {f["rating"] for f in by["open"]["players"]} == {1750, 1610, 1500}
        # Each caller has an own answer.
        theirs, _ = await _bettable(env, other.sid)
        assert sorted(name[r["lobby_id"]] for r in theirs if r["already_bet"]) == ["scored", "silent"]
        for nobody in ("", str(int(other.sid) + 1000)):
            assert not any(r["already_bet"] or r["is_member"] for r in (await _bettable(env, nobody))[0])
    kit.case(monkeypatch, body)


def test_who_left_is_told_that_the_lobby_is_theirs(monkeypatch):
    """The bet route refuses every member, the departed too. The list says the same,
    and the client offers no bet where `is_member` is true (`offered`)."""
    async def body(env):
        env.mp.setattr(main, "MATCH_HMAC_SECRET", "own-lobby-secret")
        a, b, c, left, stranger = await env.players(5)
        await kit.put(env, "glicko_ratings_ffa", *[
            {"player_id": p.id, "rating": 1500.0, "rating_deviation": 80.0, "volatility": 0.06, "games_played": 20}
            for p in (a, b, c, left)])
        await env.conn.execute("UPDATE players SET gold_earned = 1000 WHERE id = ANY($1::uuid[])",
                               [a.id, left.id, stranger.id])
        lobby = _lobby((a, b, c, left), 10, departed_ids=[left.id])
        await kit.put(env, "ffa_lobbies", lobby)
        lid = str(lobby["id"])
        for name, who, theirs in (("a member", a, True), ("who left", left, True), ("a stranger", stranger, False)):
            got, _ = await kit.ask(env, main.ffa_bettable, steam_id=who.sid)
            row, = got["lobbies"]
            assert row["is_member"] is theirs, (name, "is_member")
            assert sorted(f["steam_id"] for f in row["players"]) == sorted(p.sid for p in (a, b, c)), name
            offered = [f for f in row["players"] if f["bettable"] and not row["is_member"] and not row["already_bet"]]
            assert len(offered) == (0 if theirs else 3), (name, "offered", row)
            sig = hmac.new(b"own-lobby-secret", ("ffa-bet:%s:%s:%s:100:1" % (who.sid, lid, b.sid)).encode(),
                           hashlib.sha256).hexdigest()
            ans = await env.call(lambda db: main.place_ffa_bet(
                request=Req(who.sid), steam_id=who.sid, lobby_id=lid, bet_on_steam_id=b.sid, amount=100,
                game_number=1, sig=sig, db=db))
            if theirs:
                assert (ans.status, ans.body) == (409, "Cannot bet on your own lobby"), (name, ans)
            else:
                assert ans.status == 200, (name, ans)
    kit.case(monkeypatch, body)


def test_bettable_reads_closed_when_the_live_points_question_fails(monkeypatch):
    async def body(env):
        _, caller, _ = await _betting(env)
        with env.rewriting("SELECT id, mod_version FROM players", "SELECT id, mod_version FROM no_such_table") as hits:
            got, _ = await kit.ask(env, main.ffa_bettable, steam_id=caller.sid)
        assert len(hits) == 1
        assert len(got["lobbies"]) == 10 and [r["already_bet"] for r in got["lobbies"]].count(True) == 1
        assert not any(r["bets_open"] or any(f["bettable"] for f in r["players"]) for r in got["lobbies"])
    kit.case(monkeypatch, body)


def test_bettables_statements_do_not_grow_with_the_page(monkeypatch):
    async def body(env):
        ps = await env.players(5)
        assert (await _bettable(env), await _bettable(env, ps[0].sid)) == (([], (1, 1)), ([], (2, 2)))
        counts = {}
        for lobbies in (1, 20):
            have = await env.conn.fetchval("SELECT COUNT(*) FROM ffa_lobbies")
            await kit.put(env, "ffa_lobbies", *[_lobby(ps[n % 3:n % 3 + 3], n + 1) for n in range(have, lobbies)])
            got, plain = await _bettable(env)
            assert len(got) == lobbies and all(r["bets_open"] for r in got)
            counts[lobbies] = (plain, (await _bettable(env, ps[0].sid))[1])
        assert counts == {1: ((3, 3), (5, 5)), 20: ((41, 3), (62, 5))}, counts
    kit.case(monkeypatch, body)


def test_the_odds_do_not_depend_on_the_order_of_the_players():
    """The list and the bet route build the field in different orders, and a
    bet is refused when its odds are lower than the shown ones: equal to the
    last bit, not nearly."""
    field = [("p%d" % n, 1500.0 + 37.31 * n + 0.1 * n * n, 80.0 + 7.7 * n) for n in range(10)]
    answers = set()
    for turn in range(10):
        for order in (field[turn:] + field[:turn], (field[turn:] + field[:turn])[::-1]):
            _forget_odds()
            answers.add(repr(sorted(main._ffa_field_odds(order, 5).items())))
    assert len(answers) == 1


def test_the_loop_is_given_back_before_each_lobbys_odds(monkeypatch):
    async def body(env):
        ps = await env.players(5)
        await kit.put(env, "ffa_lobbies", *[_lobby(ps[n % 3:n % 3 + 3], n + 1) for n in range(20)])

        async def page():
            got, _ = await kit.ask(env, main.ffa_bettable, steam_id="")
            assert len(got["lobbies"]) == 20
        got = await kit.stretches(env, "_ffa_field_odds", page)
        assert got == [0] + [1] * 20, got
    kit.case(monkeypatch, body)
