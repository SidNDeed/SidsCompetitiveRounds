"""OWN-NAMES 1: "last seen" of a player follows their own 1v1 games.

A player without the mod never calls this server. The profile card and the
admin's player file read players.last_seen, which only moved for them because
every report of an opponent stamped it. The next changes end that, so both
places read the newest 1v1 game as well: the later of the two counts. Red
before: the game two hours ago is not seen and the row's own nine days stand.

shop_pg.py says what a scene and a mutant are. All ids are invented.
"""

import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from sqlalchemy import text  # noqa: E402

import admin_overview as ao  # noqa: E402
from shop_pg import main, red, scene  # noqa: E402

HOUR = 3600
DAY = 24 * HOUR
SLACK = 300             # seconds a case may take between a seed and its read
AS_P1 = "(SELECT MAX(g.ended_at) FROM matches g WHERE g.player1_id = p.id)"
AS_P2 = "(SELECT MAX(g.ended_at) FROM matches g WHERE g.player2_id = p.id)"


async def seen(env, p, *, row_s, beat_s=None, hidden=False):
    """The player's own last contact and heartbeat, that many seconds ago."""
    await env.conn.execute(
        "UPDATE players SET last_seen = now() - make_interval(secs => $2), appear_offline = $4,"
        " presence_seen_at = now() - make_interval(secs => $3) WHERE id = $1",
        p.id, float(row_s), None if beat_s is None else float(beat_s), hidden)


async def game(env, one, two, ago_s):
    await env.conn.execute(
        "INSERT INTO matches (id, player1_id, player2_id, winner_id, p1_rounds_won, p2_rounds_won, p1_points_total,"
        " p2_points_total, is_ranked, photon_room_id, ended_at, created_at)"
        " VALUES ($1, $2, $3, $2, 5, 2, 0, 0, FALSE, $4, now() - make_interval(secs => $5), now())",
        uuid.uuid4(), one.id, two.id, "own_" + uuid.uuid4().hex[:10], float(ago_s))


async def card(env, p):
    """last_seen_s on the profile card."""
    ans = await env.ok(lambda db: main._h2h_profile_block(db, p.id, p.sid))
    assert ans.body is not None, "no card"
    return ans.body.last_seen_s


async def file_s(env, p):
    """The seconds since `last_seen` of the admin's player file, by its own statement."""
    async def read(db):
        r = (await db.execute(text(ao.SQL_FILE_PLAYER), {"sid": p.sid, "fresh": 60.0})).mappings().one()
        now = (await db.execute(text("SELECT now()"))).scalar_one()
        return (now - r["last_seen"]).total_seconds()
    return (await env.ok(read)).body


def near(got, want):
    return got is not None and want - 1 <= got <= want + SLACK


async def both(env, p, want, tag):
    got = await card(env, p), await file_s(env, p)
    assert near(got[0], want), (tag, "the card", got[0], want)
    assert near(got[1], want), (tag, "the player file", got[1], want)


async def by_games(env):
    me, one, two, lone, hidden = await env.players(5)
    for p in (one, two, lone):
        await seen(env, p, row_s=9 * DAY)
    await seen(env, me, row_s=60)
    await seen(env, hidden, row_s=9 * DAY, hidden=True)
    for ago in (5 * DAY, 2 * HOUR, 3 * DAY):
        await game(env, one, me, ago)
        await game(env, me, two, ago)
    await game(env, hidden, me, 2 * HOUR)
    await both(env, one, 2 * HOUR, "seated first")
    await both(env, two, 2 * HOUR, "seated second")
    # nothing else changes
    await both(env, lone, 9 * DAY, "no game")
    await both(env, me, 60, "a later contact of their own")
    assert await card(env, hidden) is None, "who appears offline shows nothing"


def test_last_seen_follows_the_newest_game(monkeypatch):
    scene(monkeypatch, by_games, prefix="own")


async def the_heartbeat(env):
    p, other = await env.players(2)
    await seen(env, p, row_s=9 * DAY, beat_s=HOUR)
    await game(env, p, other, 2 * HOUR)
    assert near(await card(env, p), HOUR), "the heartbeat is later than the game"


def test_control_a_later_heartbeat_counts(monkeypatch):
    """Green before and after the change."""
    scene(monkeypatch, the_heartbeat, prefix="own")


def _without(monkeypatch, leg, tag):
    async def body(env):
        with env.rewriting(leg, "CAST(NULL AS timestamptz)") as hits:
            try:
                await by_games(env)
            finally:
                assert hits, "the mutant reached no statement"
    red(monkeypatch, body, tag, prefix="own")


def test_mutant_only_the_second_seat_counts(monkeypatch):
    _without(monkeypatch, AS_P1, "seated first")


def test_mutant_only_the_first_seat_counts(monkeypatch):
    _without(monkeypatch, AS_P2, "seated second")
