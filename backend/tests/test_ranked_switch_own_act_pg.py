"""A 2v2 search leaves the Ranked setting as the player set it.

players.ranked_enabled says whether the player's 1v1 games in a code room are
rated. It is given a value by the player's own switch (toggle_ranked; client
1.41.0 sends ON itself for a new active tournament match and tells the player),
by the 1v1 queue's join (its button is the opt-in), at the creation of the row
(on) and by the account's deletion (off). The 2v2 queue's join gives it none:
2v2 has a rating of its own, which does not read the setting.

The routes run as written, on PostgreSQL, through inv_pg's case. The request
signatures are made with the case's own secret.
"""

import collections
import contextlib
import hashlib
import hmac
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.join(HERE, "..", "api")
sys.path.insert(0, API)
sys.path.insert(0, HERE)

from sqlalchemy import event  # noqa: E402

import cf_pg  # noqa: E402
import main  # noqa: E402
from inv_pg import STEAM_BASE, P, Req, case  # noqa: E402

SECRET = "ranked-switch-own-act-secret"
ROOM = "rsoaroom"                       # a code room: neither ranked_ nor sct-
GAME = ROOM + "_000001_r7"              # its first game, as a report names it
QUEUE_LOCK = "SELECT status, series_id FROM team_queue WHERE player_id = ? FOR UPDATE"
BIND = re.compile(r"\$\d+|%\(\w+\)s|%s|(?<![:\w]):\w+")      # a bind, whatever the dialect's paramstyle


def _sig(canonical):
    return hmac.new(SECRET.encode(), canonical.encode(), hashlib.sha256).hexdigest()


def _armed(env):
    env.mp.setattr(main, "MATCH_HMAC_SECRET", SECRET)


# -- the requests ----------------------------------------------------------------------------------

async def _stored(env, p):
    return await env.conn.fetchval("SELECT ranked_enabled FROM players WHERE steam_id = $1", p.sid)


async def _turn(env, p, on):
    """The player's own switch, through its route."""
    sig = _sig("toggle-ranked:%s:%s" % (p.sid, "true" if on else "false"))
    ans = await env.ok(lambda db: main.toggle_ranked(
        steam_id=p.sid, request=Req(p.sid), enabled=on, sig=sig, display_name=None, name_sig=None, db=db))
    assert ans["ranked_enabled"] is on, ans
    assert await _stored(env, p) is on, "the player's own switch was not stored"


async def _join_2v2(env, p, queue_type="auto"):
    req = main.TeamQueueJoinRequest(steam_id=p.sid, display_name=p.name, queue_type=queue_type)
    ans = await env.ok(lambda db: main.team_queue_join(req, Req(p.sid), db))
    assert (ans["status"], ans["queue_type"]) == ("searching", queue_type), ans
    row = await env.conn.fetchrow("SELECT status, queue_type FROM team_queue WHERE steam_id = $1", p.sid)
    assert row is not None and tuple(row) == ("searching", queue_type), row


async def _join_1v1(env, p):
    req = main.QueueJoinRequest(steam_id=p.sid, display_name=p.name)
    ans = await env.ok(lambda db: main.queue_join(req, Req(p.sid), db))
    assert ans["status"] == "searching", ans


async def _poll_2v2(env, p):
    return (await env.ok(lambda db: main.team_queue_poll(p.sid, Req(p.sid), db=db, rdm=0))).body


async def _friend_reads(env, p):
    """What another player's client reads about `p` when they meet in a room."""
    return (await env.ok(lambda db: main.check_player_registered(p.sid, db)))["ranked"]


async def _preflight(env, a, b):
    """The code room's request for a rated sitting: (its answer's status, the pair's series rows)."""
    sig = _sig("preflight:%s:%s" % tuple(sorted((a.sid, b.sid))))
    ans = await env.ok(lambda db: main.series_preflight(
        p1_steam_id=a.sid, p2_steam_id=b.sid, sig=sig, p1_name=a.name, p2_name=b.name, room_id=ROOM, db=db))
    return ans["status"], await env.conn.fetchval("SELECT count(*) FROM ranked_series")


async def _report(env, a, b):
    """`a` reports the room's game as a ranked one: whether it was recorded as rated."""
    env.mp.setattr(main, "MATCH_HMAC_SECRET", "")
    rep = cf_pg.lh._report_1v1(GAME, a=a.sid, b=b.sid, ranked=True)
    await env.ok(lambda db: main.submit_match(rep, cf_pg.lh._FakeRequest(), db))
    rows = await env.conn.fetch("SELECT is_ranked FROM matches WHERE photon_room_id = $1", GAME)
    assert len(rows) == 1, rows
    return rows[0]["is_ranked"]


@contextlib.contextmanager
def _sent(env):
    """The statements the case's engine sends while the block runs, each on one line, a bind as `?`."""
    rows = []

    def before(conn, cursor, statement, parameters, context, executemany):
        rows.append(BIND.sub("?", " ".join(statement.split())))
    event.listen(env.engine.sync_engine, "before_cursor_execute", before)
    try:
        yield rows
    finally:
        event.remove(env.engine.sync_engine, "before_cursor_execute", before)


# -- the 2v2 search --------------------------------------------------------------------------------

@pytest.mark.parametrize("on", (False, True), ids=("off", "on"))
def test_a_2v2_search_leaves_the_setting_as_the_player_set_it(monkeypatch, on):
    """The player sets the switch, joins the 2v2 queue three times (either
    kind of it) and polls: the stored setting and what a friend's client
    reads are the player's own word each time."""
    async def body(env):
        _armed(env)
        p = await env.player("Switch P")
        await _turn(env, p, on)
        for kind in ("auto", "manual", "auto"):
            await _join_2v2(env, p, kind)
            assert await _stored(env, p) is on, (kind, "the 2v2 join wrote the Ranked setting")
            assert await _friend_reads(env, p) is on, kind
        assert (await _poll_2v2(env, p)).status == "searching"
        assert await _stored(env, p) is on, "the 2v2 poll wrote the Ranked setting"
    case(monkeypatch, body, prefix="rsoa_set")


@pytest.mark.parametrize("own_act", (False, True), ids=("left_off", "turned_on"))
def test_the_next_code_room_game_is_rated_by_the_player_s_own_act_alone(monkeypatch, own_act):
    """Off, a 2v2 search, then a 1v1 game in a code room with a friend whose
    switch is on, reported as a ranked one: no series and a casual game. The
    control turns the switch on by its own route after the search: a series
    and a rated game."""
    async def body(env):
        _armed(env)
        p, friend = await env.player("Switch P"), await env.player("Switch friend")
        await _turn(env, friend, True)
        await _turn(env, p, False)
        await _join_2v2(env, p)
        if own_act:
            await _turn(env, p, True)
        got = await _preflight(env, p, friend)
        assert got == (("created", 1) if own_act else ("not_ranked", 0)), got
        assert await _report(env, p, friend) is own_act
        assert await _stored(env, p) is own_act
    case(monkeypatch, body, prefix="rsoa_room")


def test_four_players_whose_setting_is_off_are_put_into_one_2v2(monkeypatch):
    """The 2v2 queue does not ask for the setting: four searching players with
    the switch off get their match, and it stays off."""
    async def body(env):
        _armed(env)
        ps = await env.players(4)
        for p in ps:
            await _turn(env, p, False)
        for p in ps:
            await _join_2v2(env, p)
        # every seat polled just now: the matcher takes no seat silent for ten seconds
        await env.conn.execute("UPDATE team_queue SET last_polled = clock_timestamp()")
        got = await _poll_2v2(env, ps[0])
        assert got.status == "matched" and got.series_id, got
        rows = await env.conn.fetch("SELECT steam_id, status FROM team_queue ORDER BY steam_id")
        assert [tuple(r) for r in rows] == [(p.sid, "matched") for p in sorted(ps, key=lambda p: p.sid)], rows
        assert [await _stored(env, p) for p in ps] == [False] * 4
    case(monkeypatch, body, prefix="rsoa_four")


@pytest.mark.parametrize("on", (False, True), ids=("off", "on"))
def test_the_join_writes_the_player_s_row_before_it_locks_the_queue_row(monkeypatch, on):
    """The order players, then team_queue (#197): every store on the player's
    row stands before the one lock of the queue row, at least one does, and
    none of them names the setting."""
    async def body(env):
        _armed(env)
        p = await env.player("Switch P")
        await _join_2v2(env, p)                    # the queue row the second join locks
        await _turn(env, p, on)
        with _sent(env) as rows:
            await _join_2v2(env, p)
        stores = [i for i, s in enumerate(rows) if s.startswith("UPDATE players ")]
        locks = [i for i, s in enumerate(rows) if s == QUEUE_LOCK]
        assert len(locks) == 1, rows
        assert stores and max(stores) < locks[0], [rows[i][:120] for i in sorted(stores + locks)]
        assert not [rows[i] for i in stores if "ranked_enabled" in rows[i]], "the 2v2 join stored the setting"
    case(monkeypatch, body, prefix="rsoa_lock")


# -- what stays ------------------------------------------------------------------------------------

def test_the_1v1_queue_s_join_is_the_opt_in_it_was(monkeypatch):
    async def body(env):
        _armed(env)
        p = await env.player("Switch P")
        await _turn(env, p, False)
        await _join_1v1(env, p)
        assert await _stored(env, p) is True
        assert await _friend_reads(env, p) is True
    case(monkeypatch, body, prefix="rsoa_1v1")


def test_a_player_whose_first_request_is_a_2v2_search_has_the_setting_on(monkeypatch):
    async def body(env):
        p = P(None, str(STEAM_BASE + 9001), "Switch new")
        assert await _stored(env, p) is None, "the case knows this player already"
        await _join_2v2(env, p)
        assert await _stored(env, p) is True
    case(monkeypatch, body, prefix="rsoa_new")


GIVEN = re.compile(r"\branked_enabled\s*=(?!=)")
PLACE = re.compile(r"(?:async def|def|class) (\w+)")
# Every line of backend/api/*.py outside a comment that gives a name ranked_enabled a value.
PLACES = {
    ("main.py", "get_or_create_player"): 1,     # a new row: on
    ("main.py", "get_player_stats"): 1,         # the profile's answer: a copy of the stored value
    ("main.py", "toggle_ranked"): 1,            # the player's own switch
    ("main.py", "queue_join"): 1,               # the 1v1 queue's button
    ("main.py", "delete_player_data"): 1,       # the deletion: off
    ("main.py", "_nameless_player"): 1,         # the row that stands in for deleted accounts: off
    ("models.py", "Player"): 1,                 # the column
}


def test_the_setting_is_given_a_value_at_the_known_places_only():
    """A new line that writes the setting is read against this file's first
    paragraph before it joins the table."""
    found = collections.Counter()
    for name in sorted(os.listdir(API)):
        if not name.endswith(".py"):
            continue
        place = None
        with open(os.path.join(API, name), encoding="utf-8") as fh:
            for line in fh:
                head = PLACE.match(line)
                if head:
                    place = head.group(1)
                if not line.lstrip().startswith("#"):
                    found[(name, place)] += len(GIVEN.findall(line))
    assert {k: n for k, n in found.items() if n} == PLACES
