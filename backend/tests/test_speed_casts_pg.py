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
        "INSERT INTO bets (player_id, series_id, bet_on_player_id, amount, odds_multiplier, settled_at,"
        " payout, settlement_kind) VALUES ($1, $2, $3, 500, 1.5, NOW(), 750, 'won')", c.id, _u(10), a.id)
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


# (name, world, a text of the statement, the call, what the changed statement brings, its value, plan asserted)
READS = [
    ("bets of the recent series", _solo_world, "FROM bets b JOIN", _recent,
     lambda a: [(x["amount"], x["payout"], x["won"]) for x in _first(a, 10)["bets"]], [(500, 750, True)], True),
    ("game codes of the recent series", _solo_world, "id FROM matches WHERE series_id", _recent,
     lambda a: [_first(a, n)["game_codes"] for n in (10, 11, 12)], [[_code(20), _code(21)], [_code(23)], []], True),
    # swallows an error: a cast that fails takes the label away without a trace
    ("labels of the recent series", _solo_world, "FROM tournament_matches tm", _recent,
     lambda a: [_first(a, n)["tournament_label"] for n in (10, 11, 12)],
     ["Async Tournament - Winners R2", "", ""], True),
    # swallows an error
    ("label of the active series", _solo_world, "FROM tournament_matches tm", lambda db: main.get_active_series(db=db),
     lambda a: _first(a, 13)["tournament_label"], "Async Tournament - Losers R3", True),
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
