"""SPEED-SERVER step 2: the parameter is cast, not the indexed column.

Each case runs the real function on one filled schema (inv_pg.case). For a
read, the same call runs twice: once with the statement turned back into its
former text on its way to the server (inv_pg's Env.rewriting, which says
whether it reached a statement), once as it stands. The two answers are equal,
and the plan of the new statement asks an index for the id, which the former
text cannot do. For an acknowledgement the former statement runs by hand in a
transaction that is rolled back.

"control" in a docstring: green on the code before the change too.
CF_TEST_PG_DSN names the database; unset, the cases fail."""

import contextlib
import datetime as dt
import json
import os
import re
import sys
import uuid

import pytest
from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import database  # noqa: E402
import inv_pg  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402
import tournaments  # noqa: E402

KEY = "speed-casts-key"
NEW_UUID = re.compile(r"([\w.]+) = ANY\(CAST\((\$\d+) AS uuid\[\]\)\)")
OLD_UUID = r"\1::text = ANY(\2)"


def _u(n):
    """A fixed uuid with letters in it, so that its capitals are another text."""
    return uuid.UUID("0a1b2c3d-0000-4000-8000-%012d" % n)


def _game(n):
    """A game's id: its first twelve digits are its code, so they differ."""
    return uuid.UUID("%08d-0000-4000-8000-000000000000" % n)


@contextlib.contextmanager
def _recording(env, mark):
    """The statements holding `mark` that the case's engine sends, with their
    parameters."""
    got = []

    def rec(conn, cursor, statement, parameters, context, executemany):
        if mark in statement:
            got.append((statement, tuple(parameters)))
    event.listen(env.engine.sync_engine, "before_cursor_execute", rec)
    try:
        yield got
    finally:
        event.remove(env.engine.sync_engine, "before_cursor_execute", rec)


def _nodes(plan):
    yield plan
    for sub in plan.get("Plans", ()):
        yield from _nodes(sub)


async def _index_conditions(env, statement, params, *off):
    """The index conditions of the statement's plan with whole-table reads
    priced out: a form that no index can serve has none on the id."""
    for name in ("enable_seqscan", *off):
        await env.conn.execute("SET %s = off" % name)
    try:
        out = json.loads(await env.conn.fetchval("EXPLAIN (FORMAT JSON) " + statement, *params))
    finally:
        for name in ("enable_seqscan", *off):
            await env.conn.execute("RESET %s" % name)
    return [n["Index Cond"] for n in _nodes(out[0]["Plan"]) if "Index Cond" in n]


# {table: the statement that puts 5,000 more rows into it}, for _crowd.
CROWD = {
    "matches":
        "INSERT INTO matches (id, player1_id, player2_id, p1_rounds_won, p2_rounds_won, p1_points_total,"
        " p2_points_total, is_ranked, ended_at, created_at)"
        " SELECT gen_random_uuid(), m.player1_id, m.player2_id, 5, 2, 0, 0, FALSE,"
        "        NOW() - make_interval(secs => g), NOW()"
        "   FROM (SELECT player1_id, player2_id FROM matches LIMIT 1) m, generate_series(1, 5000) AS g",
    "tournament_matches":
        "INSERT INTO tournament_matches (id, tournament_id, round, bracket_side, slot_idx, prereq_match_ids,"
        " prereq_roles, is_bye, status, early_ok_signup_ids)"
        " SELECT gen_random_uuid(), t.tournament_id, 9, 'W', g, '{}'::uuid[], '{}'::varchar[], FALSE, 'pending',"
        "        '{}'::uuid[]"
        "   FROM (SELECT tournament_id FROM tournament_matches LIMIT 1) t, generate_series(1, 5000) AS g",
    "pending_dms":
        "INSERT INTO pending_dms (steam_id, content) SELECT 'crowd', 'text' FROM generate_series(1, 5000)",
}


async def _crowd(env, table):
    """5,000 more rows in `table`, and its statistics, before a plan is asked
    for. In a table of a few rows another index, read whole, can be the cheaper
    way, and the plan then says nothing about the form of the statement. The
    answers are compared before this."""
    await env.conn.execute(CROWD[table])
    await env.conn.execute("ANALYZE %s" % table)


# == commit 2: our own uuids ==================================================================

async def _solo_world(env):
    """Three completed series (the first of a tournament, with two games that
    stand, one that is voided and a bet), one active tournament series, and a
    game and a tournament row that belong to none of them."""
    a, b, c = await env.players(3)
    now = dt.datetime.now(dt.timezone.utc)
    async with env.sm() as db:
        db.add_all([models.GlickoRating(player_id=p.id, rating=r)
                    for p, r in ((a, 1700.0), (b, 1600.0), (c, 1500.0))])
        t = models.Tournament(id=_u(1), kind="async", status="running", default_start_ts=now, lock_at=now)
        db.add(t)
        await db.flush()
        for n, (x, y) in enumerate(((a, b), (b, c), (a, c))):
            db.add(models.RankedSeries(
                id=_u(10 + n), player1_id=x.id, player2_id=y.id, status="completed", winner_id=x.id,
                p1_series_wins=2, p2_series_wins=0, p1_rating_change=5.0, p2_rating_change=-5.0,
                completed_at=now - dt.timedelta(minutes=n + 1)))
        db.add(models.RankedSeries(id=_u(13), player1_id=a.id, player2_id=b.id, status="active",
                                   is_tournament=True, tournament_id=_u(1)))
        await db.flush()
        for n, (sid, minutes, void) in enumerate(((10, 9, None), (10, 5, None), (10, 7, now), (11, 4, None),
                                                  (None, 3, None))):
            db.add(models.Match(id=_game(20 + n), player1_id=a.id, player2_id=b.id, p1_rounds_won=5,
                                p2_rounds_won=2, winner_id=a.id, is_ranked=sid is not None,
                                series_id=_u(sid) if sid else None, invalidated_at=void,
                                ended_at=now - dt.timedelta(minutes=minutes)))
        for slot, (rnd, side, sid, status) in enumerate((
                (2, "W", 10, "completed"), (3, "L", 13, "ready"), (1, "W", None, "pending"))):
            db.add(models.TournamentMatch(tournament_id=_u(1), round=rnd, bracket_side=side, slot_idx=slot,
                                          series_id=_u(sid) if sid else None, status=status))
        await db.commit()
    await env.conn.execute(
        "INSERT INTO bets (player_id, series_id, bet_on_player_id, amount, odds_multiplier, created_at, settled_at,"
        " payout, settlement_kind) VALUES ($1, $2, $3, 500, 1.5, NOW(), NOW(), 750, 'won')", c.id, _u(10), a.id)
    return a, b, c


async def _team_world(env):
    """A completed and an active 2v2 series with their colours, one game that
    stands and one that is voided."""
    ps = await env.players(4)
    slots = dict(zip(("t1a_id", "t1b_id", "t2a_id", "t2b_id"), (p.id for p in ps)))
    now = dt.datetime.now(dt.timezone.utc)
    async with env.sm() as db:
        db.add(models.TeamSeries(id=_u(30), status="completed", winner_team=1, t1_series_wins=2,
                                 completed_at=now - dt.timedelta(minutes=1), **slots))
        db.add(models.TeamSeries(id=_u(31), status="active", **slots))
        await db.flush()
        for n, void in ((40, None), (41, now)):
            db.add(models.TeamMatch(id=_game(n), series_id=_u(30), t1_rounds_won=5, t2_rounds_won=1, winner_team=1,
                                    invalidated_at=void, ended_at=now - dt.timedelta(minutes=n - 38), **slots))
        await db.commit()
    for n, name, colour in ((30, "Red", "#FF0000"), (31, "Blue", "#0000FF")):
        await env.conn.execute(
            "UPDATE team_series SET t1_color_name = $2, t1_color_hex = $3 WHERE id = $1", _u(n), name, colour)


def _recent(db):
    return main.get_recent_series(minutes=60, limit=20, db=db)


def _code(n):
    """The code of game n: the first twelve digits of its id."""
    return "%08d0000" % n


def _first(ans, sid):
    return next(s for s in ans["series"] if s["series_id"] == str(_u(sid)))


# (name, world, a text of the statement, the call, what the changed statement brings, its value,
#  plan asserted: True, or the table that _crowd fills before)
READS = [
    ("bets of the recent series", _solo_world, "FROM bets b JOIN", _recent,
     lambda a: [(x["amount"], x["payout"], x["won"]) for x in _first(a, 10)["bets"]], [(500, 750, True)], True),
    ("game codes of the recent series", _solo_world, "id FROM matches WHERE series_id", _recent,
     lambda a: [_first(a, n)["game_codes"] for n in (10, 11, 12)], [[_code(20), _code(21)], [_code(23)], []],
     "matches"),
    # swallows an error: a cast that fails takes the label away without a trace
    ("labels of the recent series", _solo_world, "FROM tournament_matches tm", _recent,
     lambda a: [_first(a, n)["tournament_label"] for n in (10, 11, 12)],
     ["Async Tournament - Winners R2", "", ""], "tournament_matches"),
    # swallows an error
    ("label of the active series", _solo_world, "FROM tournament_matches tm", lambda db: main.get_active_series(db=db),
     lambda a: _first(a, 13)["tournament_label"], "Async Tournament - Losers R3", "tournament_matches"),
    # swallows an error
    ("colours of the active 2v2 series", _team_world, "t2_color_name, t2_color_hex FROM team_series",
     lambda db: main.get_active_team_series(db=db),
     lambda a: (_first(a, 31)["t1_color_name"], _first(a, 31)["t1_color_hex"], _first(a, 31)["color_decided"]),
     ("Blue", "#0000FF", True), True),
    # its index is migration 053's idx_team_matches_series, which the case's build replays
    ("game codes of the recent 2v2 series", _team_world, "id FROM team_matches WHERE series_id",
     lambda db: main.team_series_recent(minutes=60, db=db),
     lambda a: _first(a, 30)["game_codes"], [_code(40)], True),
    # swallows an error
    ("colours of the 2v2 series page", _team_world, "t2_color_name, t2_color_hex FROM team_series",
     lambda db: main.team_all_series_paged(page=0, page_size=3, participant_steam_id=None, db=db),
     lambda a: (_first(a, 30)["t1_color_name"], _first(a, 30)["t1_color_hex"]), ("Red", "#FF0000"), True),
]


@pytest.mark.parametrize("world,mark,call,effect,want,plan", [r[1:] for r in READS], ids=[r[0] for r in READS])
def test_a_read_by_our_own_uuids_answers_as_before_and_asks_an_index(monkeypatch, world, mark, call, effect, want, plan):
    async def body(env):
        await world(env)
        with env.rewriting(NEW_UUID, OLD_UUID, where=mark) as hits:
            before = await env.ok(call)
        assert len(hits) == 1, ("the statement in its new form was not met once", hits)
        assert effect(before) == want, before
        with _recording(env, mark) as sent:
            after = await env.ok(call)
        assert effect(after) == want, after
        assert after == before
        if plan:
            sent = [s for s in sent if NEW_UUID.search(s[0])]
            assert len(sent) == 1, sent
            if plan in CROWD:
                await _crowd(env, plan)
            conds = await _index_conditions(env, *sent[0])
            assert any("ANY" in c for c in conds), conds
    inv_pg.case(monkeypatch, body, prefix="spd")


@pytest.mark.parametrize("call,key", [
    (_recent, "series"), (lambda db: main.get_active_series(db=db), "series"),
    (lambda db: main.get_active_team_series(db=db), "series"),
    (lambda db: main.team_series_recent(minutes=60, db=db), "series"),
    (lambda db: main.team_all_series_paged(page=0, page_size=3, participant_steam_id=None, db=db), "series"),
], ids=["recent", "active", "active 2v2", "recent 2v2", "2v2 page"])
def test_an_empty_page_is_an_empty_page(monkeypatch, call, key):
    """control."""
    async def body(env):
        assert (await env.ok(call))[key] == []
    inv_pg.case(monkeypatch, body, prefix="spd")


# == rows of one moment =======================================================================

SCRAMBLED = (12, 10, 13, 11)     # the order of writing: neither the ids' order nor its reverse


async def _solo_ties(env):
    """Four 1v1 series that ended at one moment; four games and four bets of
    the series _u(12), those too of one moment."""
    a, b, *bettors = await env.players(6)
    now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)
    async with env.sm() as db:
        for n in SCRAMBLED:
            db.add(models.RankedSeries(
                id=_u(n), player1_id=a.id, player2_id=b.id, status="completed", winner_id=a.id,
                p1_series_wins=2, p2_series_wins=0, p1_rating_change=5.0, p2_rating_change=-5.0, completed_at=now))
            await db.flush()
        for n in SCRAMBLED:
            db.add(models.Match(id=_game(n), player1_id=a.id, player2_id=b.id, p1_rounds_won=5, p2_rounds_won=2,
                                winner_id=a.id, is_ranked=True, series_id=_u(12), ended_at=now))
            await db.flush()
        await db.commit()
    for n, p in enumerate(bettors):
        await env.conn.execute(
            "INSERT INTO bets (player_id, series_id, bet_on_player_id, amount, odds_multiplier, created_at,"
            " settled_at, payout, settlement_kind) VALUES ($1, $2, $3, $4, 1.5, $5, $5, 750, 'won')",
            p.id, _u(12), a.id, 100 + n, now)


async def _team_ties(env):
    """Four 2v2 series that ended at one moment and four games of _u(12)."""
    slots = dict(zip(("t1a_id", "t1b_id", "t2a_id", "t2b_id"), (p.id for p in await env.players(4))))
    now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)
    async with env.sm() as db:
        for n in SCRAMBLED:
            db.add(models.TeamSeries(id=_u(n), status="completed", winner_team=1, t1_series_wins=2,
                                     completed_at=now, **slots))
            await db.flush()
        for n in SCRAMBLED:
            db.add(models.TeamMatch(id=_game(n), series_id=_u(12), t1_rounds_won=5, t2_rounds_won=1, winner_team=1,
                                    ended_at=now, **slots))
            await db.flush()
        await db.commit()


def _page(page, size):
    return lambda db: main.team_all_series_paged(page=page, page_size=size, participant_steam_id=None, db=db)


def _limited(limit):
    return lambda db: main.get_recent_series(minutes=60, limit=limit, db=db)


async def _asks_the_index_of_the_end(env, mark, call, index):
    """With whole-table reads and full sorts priced out, the read walks
    `index` and sorts by the id only within one moment."""
    with _recording(env, mark) as sent:
        await env.ok(call)
    assert len(sent) == 1, sent
    off = ("enable_seqscan", "enable_bitmapscan", "enable_sort")
    for name in off:
        await env.conn.execute("SET %s = off" % name)
    try:
        out = json.loads(await env.conn.fetchval("EXPLAIN (FORMAT JSON) " + sent[0][0], *sent[0][1]))
    finally:
        for name in off:
            await env.conn.execute("RESET %s" % name)
    nodes = list(_nodes(out[0]["Plan"]))
    assert index in [n.get("Index Name") for n in nodes], out
    assert "Incremental Sort" in [n["Node Type"] for n in nodes], out


def test_series_games_and_bets_of_one_moment_come_in_the_order_of_their_ids(monkeypatch):
    async def body(env):
        await _solo_ties(env)
        want = [str(_u(n)) for n in (13, 12, 11, 10)]
        for limit in (1, 2, 3, 4):
            ans = await env.ok(_limited(limit))
            assert [s["series_id"] for s in ans["series"]] == want[:limit], limit
        first = _first(ans, 12)
        assert first["game_codes"] == [_code(n) for n in (10, 11, 12, 13)]
        assert [b["amount"] for b in first["bets"]] == [103, 102, 101, 100]
        await _asks_the_index_of_the_end(env, "ORDER BY rs.completed_at DESC, rs.id DESC", _limited(2),
                                         "idx_ranked_series_completed")
    inv_pg.case(monkeypatch, body, prefix="spd")


def test_2v2_series_and_games_of_one_moment_come_in_the_order_of_their_ids(monkeypatch):
    """The pages together hold each series once."""
    async def body(env):
        await _team_ties(env)
        pages = [await env.ok(_page(n, 1)) for n in range(4)]
        assert [[s["series_id"] for s in p["series"]] for p in pages] == [[str(_u(n))] for n in (13, 12, 11, 10)]
        ans = await env.ok(lambda db: main.team_series_recent(minutes=60, db=db))
        assert _first(ans, 12)["game_codes"] == [_code(n) for n in (10, 11, 12, 13)]
        await _asks_the_index_of_the_end(env, "ORDER BY s.completed_at DESC, s.id DESC", _page(0, 2),
                                         "idx_team_series_completed")
    inv_pg.case(monkeypatch, body, prefix="spd")


async def _ffa_ties(env):
    """Four ranked FFA games that ended at one moment."""
    now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)
    for n in SCRAMBLED:
        await env.conn.execute(
            "INSERT INTO ffa_matches (id, photon_room_id, player_count, is_ranked, ended_at, game_number)"
            " VALUES ($1, $2, 3, TRUE, $3, 1)", _u(n), "tie_%d" % n, now)


async def _ovt_ties(env):
    """Four 1v2 series that ended at one moment."""
    solo, duo_a, duo_b = await env.players(3)
    now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)
    for n in SCRAMBLED:
        await env.conn.execute(
            "INSERT INTO ovt_series (id, solo_id, duo_a_id, duo_b_id, status, winner_side, completed_at)"
            " VALUES ($1, $2, $3, $4, 'completed', 1, $5)", _u(n), solo.id, duo_a.id, duo_b.id, now)


def test_ffa_games_of_one_moment_stand_on_one_page_each(monkeypatch):
    def page(n):
        return lambda db: main.ffa_recent(page=n, page_size=2, ranked=True, participant_steam_id=None, db=db)

    async def body(env):
        await _ffa_ties(env)
        pages = [[m["match_id"] for m in (await env.ok(page(n)))["matches"]] for n in (0, 1)]
        assert pages == [[str(_u(13)), str(_u(12))], [str(_u(11)), str(_u(10))]]
        await _asks_the_index_of_the_end(env, "ORDER BY m.ended_at DESC, m.id DESC", page(0), "idx_ffa_matches_ended")
    inv_pg.case(monkeypatch, body, prefix="spd")


def test_the_feed_of_the_other_modes_orders_rows_of_one_moment_by_their_ids(monkeypatch):
    """Each mode is written after the one before it, so it ended later and
    fills the two places."""
    async def body(env):
        for mode, world in (("ffa", _ffa_ties), ("1v2", _ovt_ties), ("2v2", _team_ties)):
            await world(env)
            ans = await env.ok(lambda db: main.get_recent_multimode_series(minutes=60, limit=2, db=db))
            assert [(e["mode"], e["id"]) for e in ans["entries"]] == [(mode, str(_u(13))), (mode, str(_u(12)))]
    inv_pg.case(monkeypatch, body, prefix="spd")


def test_the_podium_title_goes_to_the_three_and_leaves_the_fourth(monkeypatch):
    """_sync_podium_holders swallows an error: the holders themselves are read."""
    sku = main.TITLE_PODIUM_SKU
    mark = "INSERT INTO player_items"

    async def body(env):
        ps = await env.players(5)
        await env.conn.execute(
            "INSERT INTO shop_items (sku, kind, name, price) VALUES ($1, 'title', 'Podium', 0)"
            " ON CONFLICT (sku) DO NOTHING", sku)
        item = await env.conn.fetchval("SELECT id FROM shop_items WHERE sku = $1", sku)
        env.mp.setattr(database, "async_session", env.sm)
        env.mp.setattr(main, "IS_REPLICA", False)
        three = [str(p.id) for p in ps[:3]]

        async def run():
            await env.conn.execute("DELETE FROM player_items WHERE item_id = $1", item)
            await env.conn.execute(
                "INSERT INTO player_items (player_id, item_id, purchase_price) VALUES ($1, $2, 0)", ps[3].id, item)
            await env.conn.execute("UPDATE players SET active_title_id = $2 WHERE id = $1", ps[3].id, item)
            await main._sync_podium_holders(sku, three)
            held = await env.conn.fetch("SELECT player_id FROM player_items WHERE item_id = $1", item)
            worn = await env.conn.fetchval("SELECT active_title_id FROM players WHERE id = $1", ps[3].id)
            return sorted(str(r["player_id"]) for r in held), worn

        with env.rewriting(NEW_UUID, OLD_UUID, where=mark) as hits:
            before = await run()
        assert len(hits) == 1, hits
        with _recording(env, mark) as sent:
            after = await run()
        assert before == after == (sorted(three), None)
        conds = await _index_conditions(env, *sent[0])
        assert any("ANY" in c for c in conds), conds
        await main._sync_podium_holders(sku, [])      # an empty podium takes nothing away
        assert await env.conn.fetchval("SELECT count(*) FROM player_items WHERE item_id = $1", item) == 3
    inv_pg.case(monkeypatch, body, prefix="spd")


async def _final(env):
    """A final with both seats filled: (first player, second player)."""
    a, b = await env.players(2)
    now = dt.datetime.now(dt.timezone.utc)
    async with env.sm() as db:
        db.add(models.Tournament(id=_u(1), kind="sync", status="running", default_start_ts=now, lock_at=now))
        await db.flush()
        db.add_all([models.TournamentSignup(id=_u(50), tournament_id=_u(1), player_id=a.id),
                    models.TournamentSignup(id=_u(51), tournament_id=_u(1), player_id=b.id)])
        await db.flush()
        db.add(models.TournamentMatch(id=_u(60), tournament_id=_u(1), round=1, bracket_side="W", slot_idx=0,
                                      p1_signup_id=_u(50), p2_signup_id=_u(51), status="ready"))
        await db.commit()
    return a, b


@pytest.mark.parametrize("which", ["ready", "ended"])
def test_both_players_of_a_match_get_their_notice(monkeypatch, which):
    """The ready notices swallow an error; the notices of an ended match do so
    one call higher. Both are read off the table."""
    mark = "FROM tournament_signups ts JOIN players p"

    async def body(env):
        a, b = await _final(env)

        async def run():
            await env.conn.execute("DELETE FROM tournament_notices")
            async with env.sm() as db:
                m = await db.get(models.TournamentMatch, _u(60))
                if which == "ready":
                    await tournaments._enqueue_match_ready_notices(db, await db.get(models.Tournament, _u(1)), m)
                else:
                    m.status, m.winner_signup_id = "completed", _u(50)
                    await db.flush()
                    await tournaments._enqueue_match_completion_notices(db, m)
                await db.commit()
            return {(r["player_id"], r["notice_type"]): json.loads(r["payload"]) for r in await env.conn.fetch(
                "SELECT player_id, notice_type, payload FROM tournament_notices")}

        with env.rewriting(NEW_UUID, OLD_UUID, where=mark) as hits:
            before = await run()
        assert len(hits) == 1, hits
        with _recording(env, mark) as sent:
            after = await run()
        assert after == before
        if which == "ready":
            assert {k: v["opponent_name"] for k, v in after.items()} == {
                (a.id, "match_ready"): b.name, (b.id, "match_ready"): a.name}
        else:
            assert set(after) == {(a.id, "tournament_won"), (b.id, "match_lost_out")}
        conds = await _index_conditions(env, *sent[0])
        assert any("ANY" in c for c in conds), conds
    inv_pg.case(monkeypatch, body, prefix="spd")


# == commit 3: uuids from the request =========================================================

def _bad_uuids(good):
    """Texts that are no id in the form the server prints. Four of them name
    `good`'s row to UUID()."""
    g = str(good)
    return ["r1", g.upper(), "{%s}" % g, g.replace("-", ""), "urn:uuid:" + g, g + " ", g[:-1]]


async def _changed(env, table, column, statement, *args):
    """The rows whose `column` the former statement would set, by id; the
    transaction is rolled back."""
    await env.conn.execute("BEGIN")
    try:
        await env.conn.execute(statement, *args)
        return await _set(env, table, column)
    finally:
        await env.conn.execute("ROLLBACK")


async def _set(env, table, column):
    return {r["id"] for r in await env.conn.fetch("SELECT id FROM %s WHERE %s IS NOT NULL" % (table, column))}


def test_the_notices_a_bad_id_beside_good_ones_marks_nothing_and_stops_nothing(monkeypatch):
    """Two acknowledgements: the plain ones and those with a revision. A
    revision is found by the TEXT of the request."""
    async def body(env):
        env.mp.setenv("API_SECRET_KEY", KEY)
        ps = await env.players(5)
        now = dt.datetime.now(dt.timezone.utc)
        async with env.sm() as db:
            db.add(models.Tournament(id=_u(1), kind="sync", status="running", default_start_ts=now, lock_at=now))
            await db.commit()
        for n, (kind, match) in enumerate((("availability_check", None), ("availability_check", None),
                                           ("match_ready", "m1"), ("match_ready", "m2"), ("match_ready", "m3"))):
            await env.conn.execute(
                "INSERT INTO tournament_notices (id, tournament_id, player_id, notice_type, payload)"
                " VALUES ($1, $2, $3, $4, $5)", _u(70 + n), _u(1), ps[n].id, kind, json.dumps({"match_id": match}))
        plain = _bad_uuids(_u(71)) + [str(_u(70)), str(_u(74))]     # 74 is no availability row: a bare id leaves it
        revised = _bad_uuids(_u(73)) + [str(_u(72))]
        revs = {**{i: "m2" for i in _bad_uuids(_u(73)) if i != "r1"}, str(_u(72)): "m1"}
        want = await _changed(
            env, "tournament_notices", "notified_at",
            "UPDATE tournament_notices SET notified_at = NOW() WHERE notified_at IS NULL AND ("
            " (id::text = ANY($1::text[]) AND notice_type = 'availability_check')"
            " OR (id::text = ANY($2::text[]) AND COALESCE(payload::jsonb ->> 'match_id', '') = 'm1'))",
            plain, [i for i in revised if i in revs])
        assert want == {_u(70), _u(72)}
        req = main._TournamentNoticeAck(notice_ids=plain + revised, revisions=revs)
        for acked in (2, 0):                                        # the second time nothing is left to mark
            ans = await env.ok(lambda db: main.ack_tournament_notices(req, x_internal_key=KEY, db=db))
            assert ans.body == {"acked": acked}
            assert await _set(env, "tournament_notices", "notified_at") == want
        stale = main._TournamentNoticeAck(notice_ids=[str(_u(73))], revisions={str(_u(73)): "m1"})
        ans = await env.ok(lambda db: main.ack_tournament_notices(stale, x_internal_key=KEY, db=db))
        assert ans.body == {"acked": 0}, "another match's revision marked the row"
    inv_pg.case(monkeypatch, body, prefix="spd")


async def _reports(env):
    for n in (80, 81):
        await env.conn.execute(
            "INSERT INTO bug_reports (id, description, bug_number) VALUES ($1, 'text', $2)", _u(n), 900000 + n)


def test_the_report_events_a_bad_id_beside_good_ones_marks_nothing_and_stops_nothing(monkeypatch):
    async def body(env):
        env.mp.setenv("API_SECRET_KEY", KEY)
        await _reports(env)
        for n in (90, 91, 92):
            await env.conn.execute(
                "INSERT INTO bug_report_events (id, bug_report_id, actor_name, event_type)"
                " VALUES ($1, $2, 'Sid', 'comment')", _u(n), _u(80))
        ids = _bad_uuids(_u(91)) + [str(_u(90)), str(_u(92))]
        want = await _changed(env, "bug_report_events", "notified_at",
                              "UPDATE bug_report_events SET notified_at = NOW()"
                              " WHERE id::text = ANY($1::text[]) AND notified_at IS NULL", ids)
        assert want == {_u(90), _u(92)}
        for sent, acked in ((ids, 2), (ids, 0), (_bad_uuids(_u(91)), 0)):
            req = main._BugEventAck(event_ids=sent)
            ans = await env.ok(lambda db: main.ack_bug_report_events(req, x_internal_key=KEY, db=db))
            assert ans.body == {"acked": acked}
            assert await _set(env, "bug_report_events", "notified_at") == want
    inv_pg.case(monkeypatch, body, prefix="spd")


def test_a_posted_report_is_marked_by_its_id_in_the_servers_form_only(monkeypatch):
    async def body(env):
        env.mp.setenv("API_SECRET_KEY", KEY)
        await _reports(env)
        for bad in _bad_uuids(_u(81)):
            ans = await env.ok(lambda db: main.ack_bug_report_posted(bad, x_internal_key=KEY, db=db))
            assert ans.body == {"acked": 0}, bad
        assert await _set(env, "bug_reports", "channel_posted_at") == set()
        for acked in (1, 0):
            ans = await env.ok(lambda db: main.ack_bug_report_posted(str(_u(80)), x_internal_key=KEY, db=db))
            assert ans.body == {"acked": acked}
            assert await _set(env, "bug_reports", "channel_posted_at") == {_u(80)}
    inv_pg.case(monkeypatch, body, prefix="spd")


@pytest.mark.parametrize("mark,call", [
    ("UPDATE tournament_notices", lambda db: main.ack_tournament_notices(
        main._TournamentNoticeAck(notice_ids=[str(_u(70))]), x_internal_key=KEY, db=db)),
    ("UPDATE tournament_notices", lambda db: main.ack_tournament_notices(
        main._TournamentNoticeAck(notice_ids=[str(_u(70))], revisions={str(_u(70)): "m"}), x_internal_key=KEY, db=db)),
    ("UPDATE bug_report_events", lambda db: main.ack_bug_report_events(
        main._BugEventAck(event_ids=[str(_u(70))]), x_internal_key=KEY, db=db)),
    ("UPDATE bug_reports", lambda db: main.ack_bug_report_posted(str(_u(70)), x_internal_key=KEY, db=db)),
], ids=["notices", "notices with a revision", "events", "report"])
def test_an_acknowledgement_by_uuid_asks_the_key(monkeypatch, mark, call):
    async def body(env):
        env.mp.setenv("API_SECRET_KEY", KEY)
        with _recording(env, mark) as sent:
            assert (await env.ok(call)).body == {"acked": 0}
        assert len(sent) == 1, sent
        conds = await _index_conditions(env, *sent[0])
        assert any(re.match(r"\(id = ", c) for c in conds), conds
    inv_pg.case(monkeypatch, body, prefix="spd")


# == commit 4: BIGSERIAL ids ==================================================================

BASE = 1000050      # int() reads "1_000_050" as this number


def _bad_numbers(n):
    """Texts that the server never prints for a BIGSERIAL id. Seven of them
    are `n` to int()."""
    return ["0%d" % n, "+%d" % n, " %d" % n, "%d\n" % n, "{:_}".format(n),
            "".join(chr(0x0660 + int(d)) for d in str(n)), "%d " % n,
            "%d.0" % n, "-%d" % n, "0", "abc", "9223372036854775808", "9" * 40]


DM_STATE = ("SELECT id, delivered_at IS NOT NULL AS out, undeliverable AS und, attempts, claim_id"
            "  FROM pending_dms ORDER BY id")
# The three statements as they were before the change.
DM_LOCK = "SELECT id FROM pending_dms WHERE id::text = ANY($1::text[]) ORDER BY id FOR NO KEY UPDATE"
DM_SETTLE = ("UPDATE pending_dms u SET claim_id = NULL, claim_until = NULL, attempts = u.attempts + $3::int"
             "  FROM unnest($1::text[], $2::uuid[]) AS s(sid, sclaim)"
             " WHERE u.id::text = s.sid AND u.claim_id = s.sclaim"
             "   AND u.delivered_at IS NULL AND NOT u.undeliverable AND u.cancelled_at IS NULL")
DM_ACK = ("UPDATE pending_dms SET delivered_at = NOW(), undeliverable = $2, claim_id = NULL, claim_until = NULL"
          " WHERE id::text = ANY($1::text[]) AND delivered_at IS NULL")


async def _dms(env, n):
    """`n` handed-out rows from BASE on: {id: claim}."""
    p = await env.player()
    claims = {BASE + k: uuid.UUID("0a1b2c3d-1111-4000-8000-%012d" % k) for k in range(n)}
    for i, claim in claims.items():
        await env.conn.execute(
            "INSERT INTO pending_dms (id, steam_id, content, claim_id, claim_until)"
            " VALUES ($1, $2, 'text', $3, NOW() + INTERVAL '5 minutes')", i, p.sid, claim)
    return claims


async def _dm_state(env):
    return [tuple(r) for r in await env.conn.fetch(DM_STATE)]


@pytest.mark.parametrize("und", [False, True], ids=["delivered", "undeliverable"])
def test_the_dm_report_a_bad_id_beside_good_ones_marks_nothing_and_stops_nothing(monkeypatch, und):
    """Three acknowledgements in one report: delivered, tried, not tried. In
    each list the bad ids stand before the good one, so a claim that kept its
    place when its id was left out would meet the wrong row."""
    async def body(env):
        env.mp.setenv("API_SECRET_KEY", KEY)
        claims = await _dms(env, 6)
        out, tried, idle, x, y, z = claims
        lists = [_bad_numbers(x) + [str(out)], _bad_numbers(y) + [str(tried)], _bad_numbers(z) + [str(idle)]]
        named = {**{i: str(claims[y]) for i in lists[1]}, **{i: str(claims[z]) for i in lists[2]},
                 str(tried): str(claims[tried]), str(idle): str(claims[idle])}

        await env.conn.execute("BEGIN")
        try:                                      # the former statements, with the texts as they came
            await env.conn.execute(DM_LOCK, [i for ids in lists for i in ids])
            for ids, charge in ((lists[1], 1), (lists[2], 0)):
                ids = [i for i in ids if i not in lists[0]]
                await env.conn.execute(DM_SETTLE, ids, [named[i] for i in ids], charge)
            await env.conn.execute(DM_ACK, lists[0], und)
            want = await _dm_state(env)
        finally:
            await env.conn.execute("ROLLBACK")
        assert want == [(out, True, und, 0, None), (tried, False, False, 1, None), (idle, False, False, 0, None),
                        *((i, False, False, 0, claims[i]) for i in (x, y, z))]

        report = main._PendingDmAck(dm_ids=lists[0], undeliverable=und, claims=named,
                                    retry_ids=lists[1], not_attempted_ids=lists[2])
        for answer in ({"acked": 1, "settled": 2}, {"acked": 0, "settled": 0}):     # the second is a replay
            ans = await env.ok(lambda db: main.ack_pending_dms(report, x_internal_key=KEY, db=db))
            assert ans.body == answer
            assert await _dm_state(env) == want
    inv_pg.case(monkeypatch, body, prefix="spd")


def test_a_dm_report_of_bad_ids_alone_answers_as_a_report_that_matched_nothing(monkeypatch):
    async def body(env):
        env.mp.setenv("API_SECRET_KEY", KEY)
        claims = await _dms(env, 1)
        before = await _dm_state(env)
        bad = _bad_numbers(BASE)
        for req in (main._PendingDmAck(dm_ids=bad),
                    main._PendingDmAck(dm_ids=[], retry_ids=bad, claims={i: str(claims[BASE]) for i in bad})):
            ans = await env.ok(lambda db: main.ack_pending_dms(req, x_internal_key=KEY, db=db))
            assert ans.body == {"acked": 0, "settled": 0}
        assert await _dm_state(env) == before
    inv_pg.case(monkeypatch, body, prefix="spd")


def test_the_lfp_pings_a_bad_id_beside_good_ones_marks_nothing_and_stops_nothing(monkeypatch):
    async def body(env):
        env.mp.setenv("API_SECRET_KEY", KEY)
        p = await env.player()
        for i in (BASE, BASE + 1, BASE + 2):
            await env.conn.execute("INSERT INTO lfp_pings (id, steam_id, expires_at)"
                                   " VALUES ($1, $2, NOW() + INTERVAL '1 hour')", i, p.sid)
        ids = _bad_numbers(BASE + 1) + [str(BASE), str(BASE + 2)]
        want = await _changed(env, "lfp_pings", "posted_at",
                              "UPDATE lfp_pings SET posted_at = NOW()"
                              " WHERE id::text = ANY($1::text[]) AND posted_at IS NULL", ids)
        assert want == {BASE, BASE + 2}
        for acked in (2, 0):
            ans = await env.ok(lambda db: main.ack_lfp_pings(main._LfpPingAck(ping_ids=ids), x_internal_key=KEY, db=db))
            assert ans.body == {"acked": acked}
            assert await _set(env, "lfp_pings", "posted_at") == want
    inv_pg.case(monkeypatch, body, prefix="spd")


def test_the_number_of_an_id_and_its_edges():
    assert main._bigint_id("1") == 1
    assert main._bigint_id("9223372036854775807") == 9223372036854775807
    for bad in _bad_numbers(BASE) + ["", "null"]:
        assert main._bigint_id(bad) is None, repr(bad)
    assert main._bigint_pairs(["x", "7", "08", "9"], ["a", "b", "c", "d"]) == {"ids": [7, 9], "claims": ["b", "d"]}


def test_the_dm_and_ping_statements_ask_the_key(monkeypatch):
    async def body(env):
        env.mp.setenv("API_SECRET_KEY", KEY)
        report = main._PendingDmAck(dm_ids=["7"], retry_ids=["8"], claims={"8": str(_u(8))})
        with _recording(env, "pending_dms") as dms, _recording(env, "UPDATE lfp_pings") as pings:
            await env.ok(lambda db: main.ack_pending_dms(report, x_internal_key=KEY, db=db))
            await env.ok(lambda db: main.ack_lfp_pings(main._LfpPingAck(ping_ids=["7"]), x_internal_key=KEY, db=db))
        assert len(dms) == 3 and len(pings) == 1, (dms, pings)      # the lock pass, the settle, the ack
        await _crowd(env, "pending_dms")
        for statement, params in dms + pings:
            conds = await _index_conditions(env, statement, params, "enable_hashjoin", "enable_mergejoin")
            assert any(re.match(r"\(id = ", c) for c in conds), (statement, conds)
    inv_pg.case(monkeypatch, body, prefix="spd")


# == commit 5: gold by source =================================================================

NEW_GOLD = re.compile(r"m\.id = CASE WHEN gt\.reason = 'xp' AND gt\.reference_id ~ CAST\((\$\d+) AS text\)"
                      r" THEN CAST\(gt\.reference_id AS uuid\) END")
OLD_GOLD = r"gt.reason = 'xp' AND m.id::text = gt.reference_id AND CAST(\1 AS text) IS NOT NULL"   # keeps the bind


def test_gold_by_source_answers_as_before_beside_references_that_are_no_uuid(monkeypatch):
    async def body(env):
        a, b = await env.players(2)
        async with env.sm() as db:
            for n, ranked in ((20, True), (21, False)):
                db.add(models.Match(id=_u(n), player1_id=a.id, player2_id=b.id, p1_rounds_won=5, p2_rounds_won=2,
                                    is_ranked=ranked))
            await db.commit()
        ranked = str(_u(20))
        rows = [("xp", ranked, 10), ("xp", str(_u(21)), 700),
                # xp that names no game: every one of these lands in "other"
                ("xp", str(_u(29)), 1), ("xp", "2026-12", 2), ("xp", None, 4), ("xp", "", 8),
                ("xp", ranked.upper(), 16), ("xp", "{%s}" % ranked, 32), ("xp", ranked.replace("-", ""), 64),
                ("achievement", "first_win", 5000), ("artist_royalty", "title_clown", 90000),
                ("purchase", "title_clown", -500), ("achievement", ranked, 20000)]
        for reason, ref, amount in rows:
            await env.conn.execute("INSERT INTO gold_transactions (player_id, amount, reason, reference_id)"
                                   " VALUES ($1, $2, $3, $4)", a.id, amount, reason, ref)
        await env.conn.execute("INSERT INTO gold_transactions (player_id, amount, reason, reference_id)"
                               " VALUES ($1, 99, 'xp', $2)", b.id, ranked)

        def call(db):
            return main.get_gold_sources(steam_id=a.sid, db=db)
        with env.rewriting(NEW_GOLD, OLD_GOLD) as hits:
            before = (await env.ok(call)).body
        assert len(hits) == 1, hits
        with _recording(env, "FROM gold_transactions gt") as sent:
            after = (await env.ok(call)).body
        assert (after.buckets, after.amounts) == (before.buckets, before.amounts)
        assert list(zip(after.buckets, after.amounts)) == [
            ("shop_sales", 90000), ("achievements", 25000), ("casual_1v1", 700), ("other", 127), ("ranked_1v1", 10)]
        await _crowd(env, "matches")
        conds = await _index_conditions(env, *sent[0], "enable_hashjoin", "enable_mergejoin")
        assert any("CASE" in c for c in conds), conds
    inv_pg.case(monkeypatch, body, prefix="spd")
