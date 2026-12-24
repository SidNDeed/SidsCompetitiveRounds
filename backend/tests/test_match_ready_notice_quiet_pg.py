"""QUIETER-LOOPS 4: "your match is ready" is written once for a match, not every 30 s.

The tick calls _enqueue_match_ready_notices for every ready match at each pass.
An upsert whose condition is false writes no new row version, so xmin does not
show it; it still locks the row, and the lock stays in xmax. Each case
therefore compares xmax too, and counts the upserts that were sent.

"control" in a docstring: green on the code before the change too.
CF_TEST_PG_DSN names the database; unset, the cases fail."""

import datetime as dt
import json
import os
import sys
import uuid

from sqlalchemy import event

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import inv_pg  # noqa: E402
import models  # noqa: E402
import tournaments  # noqa: E402

UPSERT = "INSERT INTO tournament_notices"


def _u(n):
    return uuid.UUID("0b1c2d3e-0000-4000-8000-%012d" % n)


async def _world(env):
    """A running tournament of two players with two ready matches: (first player, second player). Each player also
    holds a notice of another type whose payload is no JSON: the read must not touch it."""
    a, b = await env.players(2)
    now = dt.datetime.now(dt.timezone.utc)
    async with env.sm() as db:
        db.add(models.Tournament(id=_u(1), kind="sync", status="running", default_start_ts=now, lock_at=now))
        await db.flush()
        db.add_all([models.TournamentSignup(id=_u(50), tournament_id=_u(1), player_id=a.id),
                    models.TournamentSignup(id=_u(51), tournament_id=_u(1), player_id=b.id)])
        await db.flush()
        db.add_all([models.TournamentMatch(id=_u(60 + n), tournament_id=_u(1), round=1 + n, bracket_side="W",
                                           slot_idx=0, p1_signup_id=_u(50), p2_signup_id=_u(51), status="ready")
                    for n in (0, 1)])
        await db.commit()
    for p in (a, b):
        await env.conn.execute(
            "INSERT INTO tournament_notices (id, tournament_id, player_id, notice_type, payload)"
            " VALUES ($1, $2, $3, 'availability_check', 'no json')", uuid.uuid4(), _u(1), p.id)
    return a, b


async def _pass(env, match):
    """One pass over `match`, committed as the tick does: how many upserts it sent."""
    sent = []

    def rec(conn, cursor, statement, parameters, context, executemany):
        if UPSERT in statement:
            sent.append(statement)
    event.listen(env.engine.sync_engine, "before_cursor_execute", rec)
    try:
        async with env.sm() as db:
            await tournaments._enqueue_match_ready_notices(
                db, await db.get(models.Tournament, _u(1)), await db.get(models.TournamentMatch, _u(match)))
            await db.commit()
    finally:
        event.remove(env.engine.sync_engine, "before_cursor_execute", rec)
    return len(sent)


async def _rows(env):
    """{player: the whole row with its version and its lock mark} of the ready notices."""
    return {r["player_id"]: dict(r) for r in await env.conn.fetch(
        "SELECT id, player_id, payload, created_at, notified_at, ctid::text AS at, xmin::text AS made,"
        "       xmax::text AS locked FROM tournament_notices WHERE notice_type = 'match_ready'")}


def _match_of(row):
    return json.loads(row["payload"])["match_id"]


def test_a_second_pass_writes_nothing_and_locks_nothing(monkeypatch):
    async def body(env):
        a, b = await _world(env)
        assert await _pass(env, 60) == 2
        # One of the two was delivered: a delivered notice is left alone as well.
        await env.conn.execute("UPDATE tournament_notices SET notified_at = NOW()"
                               " WHERE notice_type = 'match_ready' AND player_id = $1", a.id)
        before = await _rows(env)
        assert {p: _match_of(r) for p, r in before.items()} == {a.id: str(_u(60)), b.id: str(_u(60))}
        sent = await _pass(env, 60)
        assert await _rows(env) == before, "a pass over a match both players know of touched a row"
        assert sent == 0
    inv_pg.case(monkeypatch, body, prefix="qlp")


def test_a_later_match_arms_both_notices_again(monkeypatch):
    """control. The notice is one row for a tournament and a player, so the match it names decides."""
    async def body(env):
        a, b = await _world(env)
        assert await _pass(env, 60) == 2
        await env.conn.execute("UPDATE tournament_notices SET notified_at = NOW() WHERE notice_type = 'match_ready'")
        assert await _pass(env, 61) == 2
        after = await _rows(env)
        assert {p: (_match_of(r), r["notified_at"]) for p, r in after.items()} == {
            a.id: (str(_u(61)), None), b.id: (str(_u(61)), None)}
    inv_pg.case(monkeypatch, body, prefix="qlp")


def test_a_missing_notice_is_made_and_the_other_is_left_alone(monkeypatch):
    async def body(env):
        a, b = await _world(env)
        assert await _pass(env, 60) == 2
        for gone, kept in ((a, b), (b, a)):
            await env.conn.execute("DELETE FROM tournament_notices WHERE notice_type = 'match_ready'"
                                   " AND player_id = $1", gone.id)
            before = await _rows(env)
            sent = await _pass(env, 60)
            after = await _rows(env)
            assert set(after) == {a.id, b.id}
            made = json.loads(after[gone.id]["payload"])
            assert (made["match_id"], made["opponent_name"]) == (str(_u(60)), kept.name)
            assert after[kept.id] == before[kept.id], "the other player's notice was touched"
            assert sent == 1
    inv_pg.case(monkeypatch, body, prefix="qlp")
