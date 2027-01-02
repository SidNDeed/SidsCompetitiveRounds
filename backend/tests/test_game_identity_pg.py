"""GAME-IDENTITY: one played game is recorded, credited and paid once, however
its reports list the players, their side, their round total or their series.

Each case drives the real routes (main.app) on a PostgreSQL case schema built
by cf_pg, and reads the rows back. A case is an async function of the case
environment: the tests run it on the tree, and test_a_mutant_goes_red runs it
again with one rule of the build changed and expects it to fail. The controls
are real games of their own (a rematch in the same room) that must stay two.
The pure rules have their own table in test_game_identity.py.
"""

import asyncio
import contextlib
import inspect
import io
import os
import re
import sys
import textwrap
import types
import uuid
from datetime import timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import test_game_identity as rules  # noqa: E402
import test_match_hold_pg as hold_test  # noqa: E402
import test_match_hold_reports_pg as R  # noqa: E402
import game_identity  # noqa: E402
import main  # noqa: E402

MODES = ("team", "ovt")


# -- reports ----------------------------------------------------------------------

def _lowest_first(s):
    return sorted(range(len(s.seats)), key=lambda i: (len(s.steam(i)), s.steam(i)))


def _stamp(body, at, dur=300):
    """The times a report carries when `at` names its start: that start and its length. One known by its digits alone
    names neither, and the older rules answer it (R0, R1, R2)."""
    if at is not None:
        body["match_duration"] = dur
        body["started_at"] = at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return body


def _no_length(body):
    """The same report without its length: the games over cannot be compared, and the older rules answer."""
    return {k: v for k, v in body.items() if k != "match_duration"}


def _token(token, at):
    return token if token is not None else at.astimezone(timezone.utc).strftime("%H%M%S")


def _team(s, rep, *, token=None, at=None, score=(3, 1), order=(0, 1, 2, 3), sid=None, g=None):
    """A signed 2v2 report: `order` lists the seats as t1a, t1b, t2a, t2b and
    `score` is (first listed team, second listed team). `at` is its start,
    and its token when none is given. A 2v2 game ends at five rounds, so the
    winner's three stand for five here (the 1v2 cases share the scores)."""
    score = tuple(5 if r == max(score) else r for r in score)
    room = "%s_%s_r%d" % (s.room, _token(token, at), sum(score))
    win = 1 if score[0] > score[1] else 2
    sid = str(sid or s.sid)
    body = {"series_id": sid, "t1_rounds_won": score[0], "t2_rounds_won": score[1],
            "winner_team": win, "photon_room_id": room, "is_ranked": True,
            "reported_by_steam_id": s.steam(rep)}
    for key, seat in zip(("t1a", "t1b", "t2a", "t2b"), order):
        body[key] = R._pmd(s, seat)
    body["hmac_signature"] = R._sig("%s:%d:%d:true:%s:%s:%d:%s" % (
        ":".join(s.steam(i) for i in order), score[0], score[1], s.steam(rep), room, win, sid))
    R._game_fields(body, s, s.steam(rep), g)
    return _stamp(body, at)


def _ovt(s, rep, *, token=None, at=None, score=(3, 1), order=(0, 1, 2), sid=None, g=None, start=False):
    """A signed 1v2 report. The shipped client sends no started_at; with
    `start` it is the next client's, which does."""
    room = "%s_%s_r%d" % (s.room, _token(token, at), sum(score))
    win = 1 if score[0] > score[1] else 2
    sid = str(sid or s.sid)
    solo, da, db = order
    body = {"series_id": sid, "solo": R._pmd(s, solo), "duo_a": R._pmd(s, da), "duo_b": R._pmd(s, db),
            "solo_rounds_won": score[0], "duo_rounds_won": score[1], "winner_side": win,
            "photon_room_id": room, "is_ranked": False, "reported_by_steam_id": s.steam(rep)}
    body["hmac_signature"] = R._sig("%s:%d:%d:false:%s:%s:%d:%s" % (
        ":".join(s.steam(i) for i in order), score[0], score[1], s.steam(rep), room, win, sid))
    R._game_fields(body, s, s.steam(rep), g)
    body = _stamp(body, at)
    if not start:
        body.pop("started_at", None)
    return body


def _report(mode, s, rep, **kw):
    return _team(s, rep, **kw) if mode == "team" else _ovt(s, rep, **kw)


def _solo(a, b, rep, room, score, ranked=True, at=None):
    body = {"player1": {"steam_id": a, "display_name": "pa"}, "player2": {"steam_id": b, "display_name": "pb"},
            "p1_rounds_won": score[0], "p2_rounds_won": score[1], "photon_room_id": room,
            "is_ranked": ranked, "reported_by_steam_id": rep, "match_duration": 300}
    body["hmac_signature"] = R._sig("%s:%s:%d:%d:%s:%s:%s" % (
        a, b, score[0], score[1], "true" if ranked else "false", rep, room))
    return _stamp(body, at)


async def _post(mode, body):
    """(status, answer) of one report; an exception that leaves the app is
    what a client sees as a 500."""
    path = "/api/v1/matches" if mode == "1v1" else "/api/v1/%s/matches" % mode
    try:
        r = await R._call("POST", path, body["reported_by_steam_id"], body)
    except Exception as exc:
        return 500, type(exc).__name__
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text[:200]


# -- what is on record -------------------------------------------------------------

async def _state(env, mode, s, sid=None):
    """(games on record, wins of side 1, wins of side 2, status, XP paid)."""
    sid = sid or s.sid
    if mode == "team":
        w = await env.conn.fetchrow("SELECT t1_series_wins a, t2_series_wins b, status FROM team_series"
                                    " WHERE id = $1", sid)
        n = await env.conn.fetchval("SELECT count(*) FROM team_matches WHERE series_id = $1", sid)
    else:
        w = await env.conn.fetchrow("SELECT solo_series_wins a, duo_series_wins b, status FROM ovt_series"
                                    " WHERE id = $1", sid)
        n = await env.conn.fetchval("SELECT count(*) FROM ovt_matches WHERE series_id = $1", sid)
    xp = await env.conn.fetchval("SELECT coalesce(sum(total_xp), 0) FROM players WHERE id = ANY($1::uuid[])",
                                 [s.pid(i) for i in range(len(s.seats))])
    return n, w["a"], w["b"], w["status"], int(xp)


async def _expire(env, s):
    await env.conn.execute("UPDATE match_report_windows SET settle_after = clock_timestamp() - interval '1 s'"
                           " WHERE room_name = $1 AND settled_at IS NULL", s.room)
    await main._report_window_janitor()


async def _started(env, g, secs):
    """Move a started game's row `secs` into the past; its start, whole seconds."""
    return await env.conn.fetchval(
        "UPDATE match_games SET started_at = date_trunc('second', clock_timestamp()) - make_interval(secs => $2)"
        " WHERE id = $1::uuid RETURNING started_at", str(g), float(secs))


async def _came_in(env, mode, s, at):
    """Every report and stored game so far reached the server at `at`: a report comes a few seconds behind its game
    over, and the server's own times are proofs (game_of, same_game)."""
    await env.conn.execute("UPDATE match_report_journal SET received_at = $2 WHERE room_name = $1 AND received_at > $2",
                           s.room, at)
    await env.conn.execute("UPDATE %s_matches SET ended_at = $2 WHERE series_id = $1 AND ended_at > $2" % mode, s.sid, at)


async def _start_at(env, g, at):
    """Set a started game's row to the time `at`."""
    await env.conn.execute("UPDATE match_games SET started_at = $2 WHERE id = $1::uuid", str(g), at)


@contextlib.contextmanager
def _received(at, looks=None):
    """A report that is posted inside comes in at `at`, whatever time it is now. A look at the stored games that is not
    told when the report came has `looks` for the time, or `at` when that is None."""
    rule, clock = main._game_identity, main._match_hold._ctx_now

    async def then(_db):
        return at

    async def look(*args, received=None, **asked):
        row = await rule.recorded_game(*args, received=received or looks or at, **asked)
        return None if row is None else {**row, "received": looks or at}
    main._match_hold._ctx_now = then
    main._game_identity = types.SimpleNamespace(**{**vars(rule), "recorded_game": look})
    try:
        yield
    finally:
        main._game_identity, main._match_hold._ctx_now = rule, clock


async def _the_row(env, mode, s):
    """The id of the series' first game on record, as an answer names it."""
    return str(await env.conn.fetchval(
        "SELECT id FROM %s_matches WHERE series_id = $1 ORDER BY ended_at LIMIT 1" % mode, s.sid))


async def _filed(env, s, g, seat):
    """The journal state of a seat's report under G, None when it has none."""
    return await env.conn.fetchval("SELECT state FROM match_report_journal WHERE room_name = $1"
                                   " AND game_id = $2::uuid AND reporter_id = $3", s.room, str(g), s.pid(seat))


def _ended(answer):
    """The answer that ends a report which is on file nowhere: the client sends it no more."""
    return answer[0] == 202 and answer[1].get("status") == "not_journaled"


async def _another_series(env, mode, s):
    """An active series of the same players in the same room (a continuation)."""
    if mode == "team":
        return await env.conn.fetchval(
            "INSERT INTO team_series (id, t1a_id, t1b_id, t2a_id, t2b_id, t1_series_wins, t2_series_wins,"
            " status, rebalance_count, created_at, spawn_confirmations, spawn_confirmed_by, photon_room_id, region)"
            " VALUES (gen_random_uuid(), $1, $2, $3, $4, 0, 0, 'active', 0, clock_timestamp(), 0, '[]'::jsonb,"
            " $5, 'eu') RETURNING id", *[s.pid(i) for i in range(4)], s.room)
    return await env.conn.fetchval(
        "INSERT INTO ovt_series (solo_id, duo_a_id, duo_b_id, status, photon_room_id, region)"
        " VALUES ($1, $2, $3, 'active', $4, 'eu') RETURNING id", *[s.pid(i) for i in range(3)], s.room)


# -- 1. a late report of game one, after game two started ----------------------------

async def late_game_one(env, mode):
    """Game one is on record; another seat's report of it, with no game id,
    arrives after game two started, 300 s late: it is ended, and nothing is written."""
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 600)
    first, late = _lowest_first(s)[:2]
    a = await _post(mode, _report(mode, s, first, at=at1, g=g1))
    await _expire(env, s)
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), ("game one is recorded", mode, a, one)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    assert g2 != g1
    b = await _post(mode, _report(mode, s, late, at=at1 + timedelta(seconds=2), score=(3, 0)))
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert (_ended(b), two) == (True, one), (mode, b, one, two)


async def late_game_one_not_on_record(env, mode, **kw):
    """Nobody's report of game one has arrived yet. The late one, with no game
    id, waits in game ONE's window, and both games are recorded."""
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at1, at2 = await _started(env, g1, 600), await _started(env, g2, 60)
    low, late = _lowest_first(s)[:2]
    a = await _post(mode, _report(mode, s, late, at=at1, **kw))
    assert a[0] == 202 and (await _filed(env, s, g1, late), await _filed(env, s, g2, late)) == ("journaled", None), \
        ("the late report is in game one's window", mode, a)
    b = await _post(mode, _report(mode, s, low, at=at2, g=g2))
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert two[:4] == (2, 2, 0, "completed"), (mode, b, two)


async def late_game_one_with_no_start_on_record(env, mode):
    """Game one's start was never recorded, game two's was: game one's report
    settles directly and game two keeps its window."""
    s = await hold_test.seed_series(env.conn, mode)
    g2 = (await hold_test.game_start(env, s, 0))["game_id"]
    at2 = await _started(env, g2, 60)
    low, late = _lowest_first(s)[:2]
    a = await _post(mode, _report(mode, s, late, at=at2 - timedelta(seconds=540)))
    one = await _state(env, mode, s)
    assert (a[0], one[:4]) == (200, (1, 1, 0, "active")), ("game one settled directly", mode, a, one)
    b = await _post(mode, _report(mode, s, low, at=at2, g=g2))
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert two[:4] == (2, 2, 0, "completed"), (mode, b, two)


async def late_by_two_games(env, mode):
    """Three games have started when a report with no game id and no length comes
    for game one: its start places it, and it waits in game one's window."""
    s = await hold_test.seed_series(env.conn, mode)
    games, g = [], None
    for ago in (900, 600, 300):
        g = (await hold_test.game_start(env, s, 0, prev=g))["game_id"]
        games.append((g, await _started(env, g, ago)))
    seat = _lowest_first(s)[1]
    body = _no_length(_report(mode, s, seat, at=games[0][1] + timedelta(seconds=20),
                              **({"start": True} if mode == "ovt" else {})))
    a = await _post(mode, body)
    filed = [await _filed(env, s, g, seat) for g, _at in games]
    assert (a[0], filed) == (202, ["journaled", None, None]), (mode, a, filed)


@pytest.mark.parametrize("mode", MODES)
def test_gi1_a_report_two_games_late_waits_there_too(monkeypatch, mode):
    _run(monkeypatch, late_by_two_games, mode)


@pytest.mark.parametrize("mode", MODES)
def test_gi1_a_late_report_of_game_one_is_never_game_two(monkeypatch, mode):
    _run(monkeypatch, late_game_one, mode)


@pytest.mark.parametrize("mode", MODES)
def test_gi1_a_late_report_waits_in_the_window_of_its_own_game(monkeypatch, mode):
    _run(monkeypatch, late_game_one_not_on_record, mode)


def test_gi1_the_next_clients_late_1v2_report_waits_there_too(monkeypatch):
    _run(monkeypatch, lambda env: late_game_one_not_on_record(env, "ovt", start=True))


@pytest.mark.parametrize("mode", MODES)
def test_gi1_a_report_older_than_every_started_game_settles_directly(monkeypatch, mode):
    _run(monkeypatch, late_game_one_with_no_start_on_record, mode)


# -- R3. the game id of the game before ----------------------------------------------

async def _game_one_by(env, mode, seat_of, ago=900):
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g1, ago)
    seat = seat_of(s)
    await _post(mode, _report(mode, s, seat, at=at, g=g1))
    await _expire(env, s)
    await _came_in(env, mode, s, at + timedelta(seconds=303))
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), ("game one is recorded", mode, one)
    return s, g1, at, seat


async def left_over_game_id(env, mode, named=True, bare=False):
    """Game two's start was not recorded, so its report still names game one
    (or names none, when the seat holds no id): it is recorded, once. `bare`
    reports carry no length: then nothing shows that the other seat's report,
    whose clock is 2 s off, is of game two, and it is ended."""
    s, g1, at, low = await _game_one_by(env, mode, lambda s: _lowest_first(s)[0])
    g, form = g1 if named else None, _no_length if bare else dict
    b = await _post(mode, form(_report(mode, s, low, at=at + timedelta(seconds=595), g=g)))
    two = await _state(env, mode, s)
    assert (b[0], two[:4]) == (200, (2, 2, 0, "completed")), (mode, b, two)
    other = _lowest_first(s)[1]     # it holds no id: a report that names game one would be ended (LIMIT ONE)
    c = await _post(mode, form(_report(mode, s, other, at=at + timedelta(seconds=597))))
    three = await _state(env, mode, s)
    assert three == two, ("the other seat's report of game two", mode, c, two, three)
    if bare:
        assert _ended(c), (mode, c)
    else:
        assert (c[0], c[1].get("match_id")) == (200, b[1]["match_id"]), ("it is answered as game two", mode, b, c)


async def left_over_game_id_near_game_ones_start(env, mode):
    """The same with clocks two minutes slow: the reports of game two, which
    still name game one, begin 118 s behind game one's recorded start. Game one
    is on record from another seat, and each of these seats has filed its own
    report of it. No report names a length. Game two is recorded, once."""
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g1, 600)
    first, *slow = _lowest_first(s)
    for seat in slow:
        a = await _post(mode, _no_length(_report(mode, s, seat, at=at + timedelta(seconds=8 - 120), g=g1)))
        assert a[0] == 202, (mode, a)
    await _post(mode, _no_length(_report(mode, s, first, at=at + timedelta(seconds=8), g=g1)))
    await _expire(env, s)
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, one)
    said = [await _post(mode, _no_length(_report(mode, s, seat, at=at + timedelta(seconds=238 - 120), score=(1, 3),
                                                 g=g1))) for seat in slow]
    two = await _state(env, mode, s)
    assert ([r[0] for r in said], two[:4]) == ([200] * len(slow), (2, 1, 1, "active")), (mode, said, two)
    assert len({r[1]["match_id"] for r in said}) == 1, (mode, said)


@pytest.mark.parametrize("mode", MODES)
def test_r3_a_seat_that_filed_game_one_is_never_answered_with_it_for_game_two(monkeypatch, mode):
    _run(monkeypatch, left_over_game_id_near_game_ones_start, mode)


async def left_over_game_id_before_the_decision(env, mode):
    """Game one still waits in its window when the same seat's report of game
    two arrives under game one's id: 503, which the client keeps and sends
    again. After game one settled, the next try records game two."""
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g1, 900)
    late = _lowest_first(s)[1]
    a = await _post(mode, _report(mode, s, late, at=at, g=g1))
    assert (a[0], await _filed(env, s, g1, late)) == (202, "journaled"), (mode, a)
    body = _report(mode, s, late, at=at + timedelta(seconds=595), g=g1)
    b = await _post(mode, body)
    assert (b[0], (await _state(env, mode, s))[0]) == (503, 0), ("game one is decided first", mode, b)
    await _expire(env, s)
    await _came_in(env, mode, s, at + timedelta(seconds=303))
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, one)
    c = await _post(mode, body)
    two = await _state(env, mode, s)
    assert (c[0], two[:4]) == (200, (2, 2, 0, "completed")), (mode, c, two)


async def left_over_game_id_at_an_expired_window(env, mode, later=300, **start):
    """The same, but game one's window is past its time and the janitor has not
    run yet: the report of game two, which began `later` seconds after game
    one, neither settles game one nor is answered with it."""
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g1, later + 305)
    late = _lowest_first(s)[1]
    a = await _post(mode, _report(mode, s, late, at=at, g=g1, **start))
    assert (a[0], await _filed(env, s, g1, late)) == (202, "journaled"), (mode, a)
    await env.conn.execute("UPDATE match_report_windows SET settle_after = clock_timestamp() - interval '1 s'"
                           " WHERE room_name = $1 AND settled_at IS NULL", s.room)
    body = _report(mode, s, late, at=at + timedelta(seconds=later), score=(3, 0), g=g1, **start)
    b = await _post(mode, body)
    assert (b[0], (await _state(env, mode, s))[0], await _filed(env, s, g1, late)) == (503, 0, "journaled"), (mode, b)
    await _expire(env, s)
    await _came_in(env, mode, s, at + timedelta(seconds=303))
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, one)
    c = await _post(mode, body)
    two = await _state(env, mode, s)
    assert (c[0], two[:4]) == (200, (2, 2, 0, "completed")), (mode, c, two)


async def left_over_game_id_on_another_day(env, mode):
    """The same, and the seat's two games began at one clock second of two
    days: its reports carry the same digits, and only their starts differ (a
    1v2 report names its start from the next client on)."""
    await left_over_game_id_at_an_expired_window(env, mode, 86400, **({"start": True} if mode == "ovt" else {}))


async def left_over_game_id_on_another_day_with_no_start(env, bare=False):
    """Game one was decided a day ago, and game two, whose start was not
    recorded, began at the same clock second. The released 1v2 client names no
    start: only the times at which the two reports came tell the games apart."""
    s, g1, at, low = await _game_one_by(env, "ovt", lambda s: _lowest_first(s)[0], ago=305)
    await env.conn.execute("UPDATE match_report_journal SET received_at = received_at - interval '1 day'"
                           " WHERE room_name = $1", s.room)
    await env.conn.execute("UPDATE ovt_matches SET ended_at = ended_at - interval '1 day' WHERE series_id = $1", s.sid)
    body = _report("ovt", s, low, at=at + timedelta(days=1), score=(3, 0), g=g1)
    b = await _post("ovt", _no_length(body) if bare else body)
    two = await _state(env, "ovt", s)
    assert (b[0], two[:4]) == (200, (2, 2, 0, "completed")), (b, two)


async def left_over_game_id_of_a_finished_series(env, mode):
    """A finished series takes no further game, and refuses no report: that of a third game, which still names game one,
    is ended, and no other game is given as its answer."""
    s, g1, at, low = await _game_one_by(env, mode, lambda s: _lowest_first(s)[0])
    await _post(mode, _report(mode, s, low, at=at + timedelta(seconds=595), g=g1))
    done = await _state(env, mode, s)
    assert done[:4] == (2, 2, 0, "completed"), (mode, done)
    c = await _post(mode, _no_length(_report(mode, s, low, at=at + timedelta(seconds=895), g=g1)))
    after = await _state(env, mode, s)
    assert (_ended(c), after) == (True, done), (mode, c, done, after)


async def left_over_game_id_after_the_last_game(env, mode):
    """Game one is on record from one seat and game two, which ended the
    series, from another. The first seat's report of game two names a start 100 s
    from the other's, and still game one: it is answered with game two."""
    s, g1, _at, low = await _game_one_by(env, mode, lambda s: _lowest_first(s)[0])
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at2 = await _started(env, g2, 400)
    body = _report(mode, s, _lowest_first(s)[1], at=at2, g=g2)
    b = await _post(mode, body)
    await _expire(env, s)
    await _came_in(env, mode, s, at2 + timedelta(seconds=303))
    done = await _state(env, mode, s)
    assert done[:4] == (2, 2, 0, "completed"), (mode, b, done)
    two = await env.conn.fetchval("SELECT id FROM %s_matches WHERE photon_room_id = $1" % mode, body["photon_room_id"])
    c = await _post(mode, _report(mode, s, low, at=at2 + timedelta(seconds=100), g=g1))
    assert (c[0], c[1].get("match_id")) == (200, str(two)), (mode, c, two)
    assert await _state(env, mode, s) == done, (mode, c)


@pytest.mark.parametrize("named", [True, False], ids=["game_id", "no_game_id"])
@pytest.mark.parametrize("mode", MODES)
def test_r3_the_id_of_the_game_before_never_loses_game_two(monkeypatch, mode, named):
    _run(monkeypatch, left_over_game_id, mode, named)


@pytest.mark.parametrize("mode", MODES)
def test_r3_the_id_of_the_game_before_with_no_length_never_loses_game_two(monkeypatch, mode):
    _run(monkeypatch, left_over_game_id, mode, True, True)


@pytest.mark.parametrize("mode", MODES)
def test_r3_game_two_waits_until_game_one_is_decided(monkeypatch, mode):
    _run(monkeypatch, left_over_game_id_before_the_decision, mode)


@pytest.mark.parametrize("mode", MODES)
def test_r3_an_expired_window_does_not_answer_game_two(monkeypatch, mode):
    _run(monkeypatch, left_over_game_id_at_an_expired_window, mode)


@pytest.mark.parametrize("mode", MODES)
def test_r3_the_same_clock_second_of_another_day_is_another_game(monkeypatch, mode):
    _run(monkeypatch, left_over_game_id_on_another_day, mode)


@pytest.mark.parametrize("bare", [False, True], ids=["length", "no_length"])
def test_r3_the_same_clock_second_of_another_day_with_no_start_is_another_game(monkeypatch, bare):
    _run(monkeypatch, left_over_game_id_on_another_day_with_no_start, bare)


@pytest.mark.parametrize("mode", MODES)
def test_r3_a_finished_series_records_nothing(monkeypatch, mode):
    _run(monkeypatch, left_over_game_id_of_a_finished_series, mode)


@pytest.mark.parametrize("mode", MODES)
def test_r3_a_finished_series_answers_with_the_last_game(monkeypatch, mode):
    _run(monkeypatch, left_over_game_id_after_the_last_game, mode)


async def a_game_of_the_other_mode(env, mode, named):
    """A row of the other mode under this series' id and room, later than game
    one: its window takes no report of this series, not even one that names it."""
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g1, 600)
    foreign = await env.conn.fetchval(
        "INSERT INTO match_games (mode, series_id, room_name, seq, prev_game, started_at)"
        " VALUES ($1, $2, $3, 2, $4::uuid, $5) RETURNING id",
        "ovt" if mode == "team" else "team", s.sid, s.room, str(g1), at)
    seat = _lowest_first(s)[0]
    a = await _post(mode, _report(mode, s, seat, at=at, g=foreign if named else None))
    filed = await _filed(env, s, g1, seat), await _filed(env, s, foreign, seat)
    assert (a[0], filed) == (202, ("journaled", None)), (mode, a, filed)


@pytest.mark.parametrize("named", [True, False], ids=["game_id", "no_game_id"])
@pytest.mark.parametrize("mode", MODES)
def test_a_window_is_chosen_among_the_games_of_the_reports_mode(monkeypatch, mode, named):
    _run(monkeypatch, a_game_of_the_other_mode, mode, named)


# -- a window that ran out with nothing in it ------------------------------------------

async def _empty_window(env, mode, s, g):
    """G's window is past its time and holds no report, as a return more than 30 s before the game's end leaves it."""
    await env.conn.execute(
        "INSERT INTO match_report_windows (room_name, game_id, mode, opened_at, settle_after)"
        " VALUES ($1, $2::uuid, $3, clock_timestamp() - interval '40 s', clock_timestamp() - interval '10 s')",
        s.room, str(g), mode)


async def the_room_string_of_the_day_before(env, mode):
    """Game two's window ran out empty. A report that names no game carries the
    very room string of game one, played a day earlier, and lists the players
    in another order; its start is neither game's, and it names no length. It
    is not answered with game one: it is ended, and nothing is written. Game two's own report settles the
    window, and the next try is ended too: nothing shows that it is game two's."""
    start = {} if mode == "team" else {"start": True}
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    day = timedelta(days=1)
    at1 = await _started(env, g1, 86400 + 300)
    first, second = _lowest_first(s)[:2]
    a = _report(mode, s, first, at=at1, g=g1, **start)
    await _post(mode, a)
    await _expire(env, s)
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), ("game one is recorded", mode, one)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at2 = await _started(env, g2, 600)
    await _empty_window(env, mode, s, g2)
    order, score = ((2, 3, 0, 1), (1, 3)) if mode == "team" else ((0, 2, 1), (3, 1))
    body = _no_length(_report(mode, s, second, at=at1 + day, order=order, score=score, **start))
    assert body["photon_room_id"] == a["photon_room_id"], (mode, a, body)
    b = await _post(mode, body)
    assert (_ended(b), await _state(env, mode, s), await _filed(env, s, g2, second)) == (True, one, None), (mode, b)
    own = dict(_report(mode, s, first, at=at2, g=g2, **start), match_duration=597)
    c = await _post(mode, own)
    two = await _state(env, mode, s)
    assert (c[0], two[:4]) == (200, (2, 2, 0, "completed")), (mode, c, two)
    d = await _post(mode, body)
    assert (_ended(d), d[1].get("match_id"), await _state(env, mode, s)) == (True, None, two), (mode, c, d)


async def the_games_own_start(env, mode, named, apart=2):
    """Game two's window ran out empty, and the only report of game two names
    game one, or no game. Its first combat lies `apart` seconds behind game
    two's row (127 s is the most seen). Game one has a result with another
    game over, so the report is game two's and settles the window."""
    s, g1, _at, low = await _game_one_by(env, mode, lambda s: _lowest_first(s)[0])
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at2 = await _started(env, g2, 193 + apart)
    await _empty_window(env, mode, s, g2)
    b = await _post(mode, dict(_report(mode, s, low, at=at2 + timedelta(seconds=apart), g=g1 if named else None),
                               match_duration=190))
    after, filed = await _state(env, mode, s), await _filed(env, s, g2, low)
    assert (b[0], after[:4], filed) == (200, (2, 2, 0, "completed"), "settled"), (mode, b, after, filed)


@pytest.mark.parametrize("apart", [2, 127])
@pytest.mark.parametrize("named", [True, False], ids=["game_id", "no_game_id"])
@pytest.mark.parametrize("mode", MODES)
def test_an_empty_window_takes_the_report_that_names_the_games_own_start(monkeypatch, mode, named, apart):
    _run(monkeypatch, the_games_own_start, mode, named, apart)


async def another_start_in_an_ended_1v2_series(env, began=300, lasted=300):
    """In a 1v2 series that has ended such a window takes no report: that can be of a game which the players have begun
    since in another series, and a cancelled series is paid. Neither one whose game over lies 150 s ahead, nor one that
    began beside the row and was over 50 s behind it, nor one of a seat that came back and tells its game over 2 s
    behind it. Each is ended, and nothing is written."""
    s, g1, _at, low = await _game_one_by(env, "ovt", lambda s: _lowest_first(s)[0])
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at2 = await _started(env, g2, 450)
    await _empty_window(env, "ovt", s, g2)
    await env.conn.execute("UPDATE ovt_series SET status = 'abandoned' WHERE id = $1", s.sid)
    one = await _state(env, "ovt", s)
    b = await _post("ovt", dict(_report("ovt", s, low, at=at2 + timedelta(seconds=began)), match_duration=lasted))
    assert (_ended(b), await _state(env, "ovt", s), await _filed(env, s, g2, low)) == (True, one, None), b


@pytest.mark.parametrize("began, lasted", [(300, 300), (10, 40), (240, 208)],
                         ids=["another_start", "a_return_into_game_one", "a_return_into_game_two"])
def test_an_empty_window_of_an_ended_1v2_series_asks_for_the_games_own_start(monkeypatch, began, lasted):
    _run(monkeypatch, another_start_in_an_ended_1v2_series, began, lasted)


async def another_games_id_at_an_empty_window(env, mode, of, late):
    """A window that ran out empty takes no report of another game, whatever id that names. `of` two: game one's window
    is empty, and a seat that never heard game two's id reports game two under game one's. `of` one: game one is on
    record, game two's window is empty, and another seat's report of game one names game two; `untold`: the same, and
    game one is not on record. Each comes `late` seconds behind
    its game over and is ended, and nothing is written. Game two is recorded by the report that names it, once, with its
    own winner."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]

    def told(seat, at, score, g):
        return dict(_report(mode, s, seat, at=at + timedelta(seconds=5), score=score, g=g), match_duration=210)

    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, late + (452 if of == "two" else 215))
    if of == "one":
        await _post(mode, told(a, at1, (3, 1), g1))
        await _expire(env, s)
        await _came_in(env, mode, s, at1 + timedelta(seconds=218))
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at2 = await _started(env, g2, late + (215 if of == "two" else -22))
    await _empty_window(env, mode, s, g1 if of == "two" else g2)
    body = told(b, at2, (1, 3), g1) if of == "two" else told(b, at1, (3, 1), g2)
    one = (await _state(env, mode, s))[:4]
    assert one == ((1, 1, 0, "active") if of == "one" else (0, 0, 0, "active")), (mode, one)
    for _ in range(2):
        x = await _post(mode, body)
        assert (_ended(x), (await _state(env, mode, s))[:4]) == (True, one), (mode, of, late, x)
    if of != "two" and late == 40:
        return      # game two still runs
    y = await _post(mode, told(a, at2, (1, 3), g2))
    await _expire(env, s)
    two = (one[0] + 1, one[1], 1, "active")
    assert (await _state(env, mode, s))[:4] == two, (mode, of, late, y)
    if of == "two":     # game two is on record now, under its own id
        x = await _post(mode, body)
        assert (_ended(x), (await _state(env, mode, s))[:4]) == (True, two), (mode, late, x)


@pytest.mark.parametrize("of, late", [("one", 40), ("one", 235), ("untold", 40), ("two", 3), ("two", 100)],
                         ids=["game_one_40_s", "game_one_235_s", "game_one_untold", "game_two_3_s", "game_two_100_s"])
@pytest.mark.parametrize("mode", MODES)
def test_an_empty_window_takes_no_report_of_another_game_under_its_id(monkeypatch, mode, of, late):
    _run(monkeypatch, another_games_id_at_an_empty_window, mode, of, late)


async def game_two_stands_under_the_id_of_game_one(env, mode, slow=0):
    """Game one has no result, and a seat that never heard game two's id reports game two on time under game one's: it
    is stored there (LIMIT ONE). Game two's window ran out empty, and another seat reports game two on time with its own
    id: its game is on record already, also when the first seat's clock is `slow` seconds slow and its receipt confirms
    nothing. So that window does not take it, and game two stands once."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 455)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at2 = await _started(env, g2, 455 - 237)
    await _empty_window(env, mode, s, g2)
    said = []
    for seat, at, g in ((b, at1 + timedelta(seconds=242 - slow), g1), (a, at2 + timedelta(seconds=5), g2)):
        said.append(await _post(mode, dict(_report(mode, s, seat, at=at, score=(1, 3), g=g), match_duration=210)))
        await _expire(env, s)
        have = (await _state(env, mode, s))[:4]
        assert have == (1, 0, 1, "active"), (mode, said, have)
    assert _ended(said[1]), (mode, said)


@pytest.mark.parametrize("slow", [0, 90])
@pytest.mark.parametrize("mode", MODES)
def test_an_empty_window_takes_no_game_that_stands_under_another_id(monkeypatch, mode, slow):
    _run(monkeypatch, game_two_stands_under_the_id_of_game_one, mode, slow)


async def game_two_beside_a_game_one_of_a_fast_clock(env, mode, named):
    """Game one stands on record by the report of a clock 240 s fast alone, so by its own words it was over when game
    two is. Game two's window ran out empty, and another seat reports game two on time. A stored game counts there
    whatever its receipt says, so the report is ended and game two is not on record: a named limit. Behind a clock up to
    96 s fast the two games over lie more than 102 s apart, and game two is recorded."""
    for fast, have, answered in ((96, (2, 1, 1, "active"), 200), (240, (1, 1, 0, "active"), 202)):
        s = await hold_test.seed_series(env.conn, mode)
        a, b = _lowest_first(s)[:2]
        g1 = (await hold_test.game_start(env, s, 0))["game_id"]
        at1 = await _started(env, g1, 455)
        x = await _post(mode, dict(_report(mode, s, a, at=at1 + timedelta(seconds=5 + fast), g=g1), match_duration=210))
        await _expire(env, s)
        await _came_in(env, mode, s, at1 + timedelta(seconds=218))
        assert (await _state(env, mode, s))[:4] == (1, 1, 0, "active"), (mode, x)
        g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
        at2 = await _started(env, g2, 218)
        await _empty_window(env, mode, s, g2)
        y = await _post(mode, dict(_report(mode, s, b, at=at2 + timedelta(seconds=5), score=(1, 3),
                                           g=g2 if named else None), match_duration=210))
        assert (y[0], _ended(y), (await _state(env, mode, s))[:4]) == (answered, answered == 202, have), (
            mode, named, fast, y)


@pytest.mark.parametrize("named", [True, False], ids=["game_id", "no_game_id"])
@pytest.mark.parametrize("mode", MODES)
def test_an_empty_window_asks_a_stored_game_whatever_its_receipt_says(monkeypatch, mode, named):
    _run(monkeypatch, game_two_beside_a_game_one_of_a_fast_clock, mode, named)


async def game_one_waits_in_game_twos_window(env, mode):
    """A seat came back into game one 50 s before its game over, so game one's window ran out empty. Its report names no
    game and comes 50 s behind the game over: game two is on for 25 s, and the report waits in game two's window. Now
    another seat's report of game one settles game one's own window. Game two's is decided 50 s later: the report that
    waited is asked by the time it came, so it is found to be of the stored game. It is kept: game one stands once."""
    s = await hold_test.seed_series(env.conn, mode)
    back, other = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 315)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    await _start_at(env, g2, at1 + timedelta(seconds=240))
    await _empty_window(env, mode, s, g1)
    with _received(at1 + timedelta(seconds=265)):
        x = await _post(mode, dict(_report(mode, s, back, at=at1 + timedelta(seconds=165)), match_duration=50))
    assert (x[0], await _filed(env, s, g2, back)) == (202, "journaled"), (mode, x)
    # the other seat's clock is 60 s fast, so that now, 100 s behind the game over, its receipt confirms it
    y = await _post(mode, dict(_report(mode, s, other, at=at1 + timedelta(seconds=65), g=g1), match_duration=210))
    assert (y[0], (await _state(env, mode, s))[:4]) == (200, (1, 1, 0, "active")), (mode, y)
    await _expire(env, s)
    have = (await _state(env, mode, s))[:4], await _filed(env, s, g2, back)
    assert have == ((1, 1, 0, "active"), "kept"), (mode, have, x)


@pytest.mark.parametrize("mode", MODES)
def test_a_report_that_waited_is_asked_by_the_time_it_came(monkeypatch, mode):
    _run(monkeypatch, game_one_waits_in_game_twos_window, mode)


async def a_rematch_told_under_the_ended_series(env, named):
    """A 1v2 series was given up during its game, whose window ran out empty, and its players began another series in
    the same room. A seat that never heard of that one reports its first game on time under the old series, with the old
    game's id (`named`) or without one: the old game does not take it, and nothing is written."""
    s = await hold_test.seed_series(env.conn, "ovt")
    g = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g, 455)
    await _empty_window(env, "ovt", s, g)
    await env.conn.execute("UPDATE ovt_series SET status = 'abandoned' WHERE id = $1", s.sid)
    rematch = await _another_series(env, "ovt", s)
    await env.conn.execute("INSERT INTO match_games (mode, series_id, room_name, seq, started_at)"
                           " VALUES ('ovt', $1, $2, 1, $3)", rematch, s.room, at + timedelta(seconds=237))
    x = await _post("ovt", dict(_report("ovt", s, _lowest_first(s)[1], at=at + timedelta(seconds=242),
                                        g=g if named else None), match_duration=210))
    have = await env.conn.fetchval("SELECT count(*) FROM ovt_matches WHERE photon_room_id LIKE $1 || '%'", s.room)
    assert (_ended(x), have) == (True, 0), (named, x)


@pytest.mark.parametrize("named", [True, False], ids=["game_id", "no_game_id"])
def test_an_ended_1v2_series_takes_no_game_of_the_next_series(monkeypatch, named):
    _run(monkeypatch, a_rematch_told_under_the_ended_series, named)


async def a_game_a_day_behind_the_row(env, mode):
    """The latest started game of an active series began a day ago, and its window ran out empty. A report on time that
    names no game and only the clock of its digits is of a game that the server never saw start: digits do not tell the
    day, so that window does not take it."""
    s = await hold_test.seed_series(env.conn, mode)
    g = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g, 86400 + 213)
    await _empty_window(env, mode, s, g)
    body = dict(_report(mode, s, 0, at=at + timedelta(days=1)), match_duration=210)
    body.pop("started_at", None)
    x = await _post(mode, body)
    assert (_ended(x), (await _state(env, mode, s))[0]) == (True, 0), (mode, x)


@pytest.mark.parametrize("mode", MODES)
def test_an_empty_window_a_day_old_takes_no_game_by_its_digits(monkeypatch, mode):
    _run(monkeypatch, a_game_a_day_behind_the_row, mode)


async def a_game_with_a_return_is_over(env, mode, named, order, off):
    """A seat came back into game one, so its window ran out with no report in it, and the game was over minutes later.
    Every seat reports it on time, the one that came back with its return as the start and a clock `off` seconds fast.
    The first report that its receipt confirms is recorded, whoever sends it, and the others are answered with it: the
    game is on record once. A clock 90 s off is confirmed by no receipt: its report is not taken when it comes first."""
    s = await hold_test.seed_series(env.conn, mode)
    back, *others = _lowest_first(s)
    g = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g, 903)
    await _empty_window(env, mode, s, g)
    said = {}
    for seat in ([back, *others] if order == "first" else [*others, back]):
        began, lasted = (605 + off, 295) if seat == back else (5, 895)
        said[seat] = await _post(mode, dict(
            _report(mode, s, seat, at=at + timedelta(seconds=began), g=g if named else None), match_duration=lasted))
    stored = str(await env.conn.fetchval("SELECT id FROM %s_matches WHERE series_id = $1" % mode, s.sid))
    assert (await _state(env, mode, s))[:4] == (1, 1, 0, "active"), (mode, said)
    assert all((said[seat][0], said[seat][1].get("match_id")) == (200, stored) for seat in others), (mode, said)
    if off and (order == "first" or not named):
        assert _ended(said[back]), (mode, said)
    else:
        assert (said[back][0], said[back][1].get("match_id")) == (200, stored), (mode, said)


@pytest.mark.parametrize("off", [0, 90, -90])
@pytest.mark.parametrize("order", ["first", "last"], ids=["the_returned_seat_first", "the_returned_seat_last"])
@pytest.mark.parametrize("named", [True, False], ids=["game_id", "no_game_id"])
@pytest.mark.parametrize("mode", MODES)
def test_a_game_with_a_return_is_on_record_once(monkeypatch, mode, named, order, off):
    _run(monkeypatch, a_game_with_a_return_is_over, mode, named, order, off)


async def late_game_one_at_an_empty_window(env, mode, late):
    """Game two's window ran out empty. A report of game one comes `late`
    seconds behind game two's start; its clock is 108 s fast and it names a
    game of another series. While game two is younger than that report's length
    it waits in game one's own window, later it can be of either game: it is
    ended, and nothing is written. The other seat's report of
    game one is recorded, and game two is recorded with its winner. The two games one lie 108 s apart by the two clocks,
    so the late report never hears another report's game: its own journal row answers it, or it is ended."""
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at1 = await _started(env, g1, 232 + late)
    await _started(env, g2, late)
    await _empty_window(env, mode, s, g2)
    low, fast = _lowest_first(s)[:2]
    body = dict(_report(mode, s, fast, at=at1 + timedelta(seconds=118), g=uuid.uuid4()), match_duration=210)
    a = await _post(mode, body)
    filed = await _filed(env, s, g1, fast), await _filed(env, s, g2, fast)
    assert (a[0], _ended(a), filed) == ((202, False, ("journaled", None)) if late < 155 else (202, True, (None, None))), \
        (mode, a, filed)
    if late >= 155:     # until another seat's report settles a game, each sending is answered so, and writes nothing
        for _ in range(3):
            a = await _post(mode, body)
        left = await env.conn.fetchval("SELECT count(*) FROM match_report_journal WHERE room_name = $1", s.room)
        assert (_ended(a), left, (await _state(env, mode, s))[0]) == (True, 0, 0), (mode, a, left)
    b = await _post(mode, dict(_report(mode, s, low, at=at1 + timedelta(seconds=10), g=g1), match_duration=210))
    await _expire(env, s)
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, b, one)
    again = await _post(mode, body)
    assert (again[0], _ended(again), await _state(env, mode, s)) == (202, late >= 155, one), (mode, again)
    if late < 155:
        return      # game two still runs
    at2 = at1 + timedelta(seconds=232)
    c = await _post(mode, dict(_report(mode, s, low, at=at2 + timedelta(seconds=13), score=(1, 3), g=g2),
                               match_duration=late - 20))
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert two[:4] == (2, 1, 1, "active"), (mode, c, two)
    again = await _post(mode, body)
    assert (_ended(again), await _state(env, mode, s)) == (True, two), (mode, again)


@pytest.mark.parametrize("late", [64, 190, 3600])
@pytest.mark.parametrize("mode", MODES)
def test_an_empty_window_takes_no_report_of_the_game_before(monkeypatch, mode, late):
    _run(monkeypatch, late_game_one_at_an_empty_window, mode, late)


async def a_late_game_one_at_its_own_empty_window(env, mode, told_by):
    """Game one's window ran out empty, as a return leaves it. One seat's report of game one names no game, comes late,
    and its clock is 130 s slow, so that its receipt does not confirm it. Its first answer is its last: 202, not stored.
    A 503 would keep it alive in the client, which sends it again; when game two is older than game one was long, it is
    taken for game two's and stored in its place. Another seat tells game one meanwhile, late and `with_its_id`: that
    window does not take it either, for a report of game two under the old id looks the same. Or one has told it on
    time, game one's start being recorded 120 s late, `outside_it`; or `nobody` does. Game one is on record at most once, and
    game two with its own winner."""
    s = await hold_test.seed_series(env.conn, mode)
    low, late = _lowest_first(s)[:2]
    now = (await hold_test.dbclock(env)).replace(microsecond=0)
    at1 = now - timedelta(seconds=495)

    def told(seat, at, score=(3, 1), g=None, lasted=210):
        return dict(_report(mode, s, seat, at=at, score=score, g=g), match_duration=lasted)

    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    await _empty_window(env, mode, s, g1)
    if told_by == "outside_it":     # on time, 3 s behind its game over; then that time is set back to game one's
        await _started(env, g1, 113)
        x = await _post(mode, told(low, now - timedelta(seconds=213)))
        assert (x[0], await _filed(env, s, g1, low)) == (200, None), (mode, x)
        await env.conn.execute("UPDATE %s_matches SET started_at = $2, ended_at = $3, photon_room_id = $4"
                               " WHERE series_id = $1" % mode, s.sid, at1, at1 + timedelta(seconds=213),
                               told(low, at1)["photon_room_id"])
    await _started(env, g1, 395 if told_by == "outside_it" else 515)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    await _started(env, g2, 78)
    body = told(late, at1 - timedelta(seconds=130))
    said = [await _post(mode, body)]
    if told_by == "with_its_id":
        x = await _post(mode, told(low, at1, g=g1))
        assert (_ended(x), await _filed(env, s, g1, low)) == (True, None), (mode, x)
    await _started(env, g2, 218)
    if said[0][0] == 503:   # the client keeps it and sends it again
        said.append(await _post(mode, body))
    await _expire(env, s)
    one = (await _state(env, mode, s))[:4]
    at2 = await _started(env, g2, 263)
    y = await _post(mode, told(low, at2 + timedelta(seconds=20), score=(1, 3), g=g2, lasted=240))
    await _expire(env, s)
    two = (await _state(env, mode, s))[:4]
    due = (((0, 0, 0, "active"), (1, 0, 1, "active")) if told_by != "outside_it" else
           ((1, 1, 0, "active"), (2, 1, 1, "active")))
    assert (one, two) == due, ("games on record", mode, told_by, [x[0] for x in said], y)
    assert [(x[0], x[1].get("status"), x[1].get("state")) for x in said] == [
        (202, "not_journaled", "not_stored")], (mode, told_by, said)


@pytest.mark.parametrize("told_by", ["with_its_id", "outside_it", "nobody"])
@pytest.mark.parametrize("mode", MODES)
def test_a_late_game_one_is_not_stored_in_game_twos_place(monkeypatch, mode, told_by):
    _run(monkeypatch, a_late_game_one_at_its_own_empty_window, mode, told_by)


# -- which started game takes a report -------------------------------------------------

# Game one starts 232 s before game two, the shortest time seen between two games, and is over 22 s before it. Behind
# first picks of more than 20 s game two starts 212 s behind game one's first combat: 339 s behind game one's start when
# they took 127 s. One seat's report is posted, with a clock that is wrong by each of OFFSETS (96 s is the most seen
# between two seats), and posted again; then the other seat reports the game that was played, and the first seat's
# report comes once more. Each of its three answers names a row of the game that the report is of, or none. A 1v2 report
# names no start, as the released clients send it: its digits and its length are all it says. A row says
#   of      the game that was played: one or two
#   names   the game id in the report: own (signed, that game's), old (signed, the game's before it) or none
#   first   what is known of game one: open (started, no result yet), result (recorded from another seat), mine
#           (recorded from this seat), kept (this seat told it, and it has no result), back and return (as open and
#           as result, and this seat came back into it 170 s behind its start, which is the start its report names; 30 s
#           later the window of back ran out with no report in it),
#           spent (started, and its window ran out with no report in it, as a return into it leaves it),
#           away (recorded from the seat that came back so), loose (its start was never recorded; its result came 60 s
#           behind game two's start), never (nothing is known of it)
#   length  the report's own, seconds. A game that is left sends no such report (the mod sends one at a game over
#           only, GameStateWatcher.TryReportTeamMatch and TryReportOvtMatch; a leave goes to report-dc). 204 s is the
#           shortest whole game seen; 90 is shorter than any
#   late    of game two: seconds from its end to the receipt; of game one: from game two's start
#   row     seconds by which game two's row on the server is late, or `lost`: there is none. It is at most 43 s late:
#           client 1.42.0 asks twice and gives up about 35 s behind the start, the server ends a request after 8 s; a
#           client before it asks once, 28 s. 90 lies outside that bound; it shows that such a report too is on record
#           in the end
#   picks   seconds from a game's start to its first combat, 127 the most seen; two numbers are game one's and game two's
#   window  empty: game two's window ran out with no report in it, as a return into game two leaves it
# and then, for each offset, what takes the report: game one, game two (its window, or the answer with its stored
# game), itself (the report is recorded at once as a game of its own, and the other seats' reports find it there) or
# lost (heard, and recorded nowhere).
# A game over that lies over 60 s from its receipt proves nothing: by a clock 96 s off, or of a report that is late. The
# report is then of the game it names, or of the latest one, and nothing but the times both games have on the server
# speaks against that. A report that carries the room string of a stored game is that game's (here: at clock 0), unless
# the two name two games, or their receipts confirm games over that lie over 102 s apart.
# A word in capitals is a named limit; the server before this rule did the same or lost the report. What is on record in
# the end is asked there too (_on_record).
#   ONE     a report of game two that names game one, while game one has no result: the id decides which game it is.
#           Only when this seat's own report of game one is on file (mine, kept) is that id known to be left over. And a
#           report of game two that names no game when game two has no row, while game one has no result.
#           At game one's empty window (spent, back) only when game two has no row.
#   TWO     a late report of game one that names no game, when game two has run as long as that report says, less 55 s:
#           where game one has no result, or one from a clock over 102 s apart from the report's.
#   LOST    the same at game two's empty window, and there a report of game two that names no game, from a clock 96 s off:
#           nothing proves that it is game two's. Game one's empty window takes no report of game two that has a row, also
#           when it names game one. An empty window, game one's or game two's, takes no report that its
#           receipt does not confirm, also with that game's own id: such a report can be another game's. And a report of
#           game two from such a clock that names game one, or none at a row outside the bound, while this seat's own report
#           of game one is kept without a result. And where game one has its result, a report of game two that fell to
#           it: a stored game is no answer to a report that its times do not show to be of it, nor to one that names it
#           when the games over that the two say lie over 102 s apart. So also game one's own late report, when game one
#           is on record: with its id from a clock 120 s off, and without one from such a clock and from any clock when
#           only times that its receipt does not confirm put it there, for a game two from a slow clock looks the same.
#   ITSELF  outside the bound for a late row: the game is stored under its own row a second time. At game two's empty
#           window only from a clock 120 s off: that window takes no game that is on record within 102 s of this one.
# A row that took the wrong game answers the reports that name it, and a report that names the right row is recorded
# there too.
OFFSETS = (-120, -96, 0, 96, 120)
TABLE = """
    of   names first   length  late  row   picks  window | -120    -96     0       96      120
    # game one's report, late
    one  none  open    190     16    0     20     -      | one     one     one     one     one
    one  none  open    190     64    0     20     -      | one     one     one     one     one
    one  none  open    190     190   0     20     -      | TWO     TWO     TWO     TWO     TWO
    one  none  open    190     3600  0     20     -      | TWO     TWO     TWO     TWO     TWO
    one  none  open    190     190   0     50     -      | TWO     TWO     TWO     TWO     TWO
    one  none  open    190     190   0     20     empty  | LOST    LOST    LOST    LOST    LOST
    one  none  result  190     16    0     20     -      | LOST    LOST    one     one     LOST
    one  none  result  190     190   0     20     -      | TWO     LOST    one     LOST    TWO
    one  none  result  190     3600  0     20     -      | TWO     LOST    one     LOST    TWO
    one  none  mine    190     190   0     20     -      | one     one     one     one     one
    one  none  never   190     16    0     20     -      | itself  itself  itself  itself  itself
    one  none  never   190     64    0     20     -      | itself  itself  itself  itself  itself
    one  none  never   190     190   0     20     -      | TWO     TWO     TWO     TWO     TWO
    one  none  never   190     3600  0     20     -      | TWO     TWO     TWO     TWO     TWO
    one  none  never   190     190   0     20     empty  | LOST    LOST    LOST    LOST    LOST
    one  none  spent   190     16    0     20     -      | LOST    LOST    one     one     LOST
    one  none  spent   190     190   0     20     -      | TWO     TWO     TWO     TWO     TWO
    one  none  back    40      64    0     20     -      | TWO     TWO     TWO     TWO     TWO
    one  none  back    40      3600  0     20     -      | TWO     TWO     TWO     TWO     TWO
    one  none  return  40      16    0     20     -      | TWO     LOST    one     one     TWO
    one  none  return  40      64    0     20     -      | TWO     LOST    LOST    one     TWO
    one  none  return  40      3600  0     20     -      | TWO     LOST    LOST    LOST    TWO
    one  own   open    190     190   0     20     -      | one     one     one     one     one
    one  own   open    190     3600  0     50     -      | one     one     one     one     one
    one  own   spent   190     16    0     20     -      | LOST    LOST    one     one     LOST
    one  own   spent   190     190   0     20     -      | LOST    LOST    LOST    LOST    LOST
    one  own   result  190     3600  0     20     -      | LOST    one     one     one     LOST
    one  own   back    40      190   0     20     -      | LOST    LOST    LOST    LOST    LOST
    one  own   return  40      190   0     20     -      | LOST    one     one     one     LOST
    one  old   open    190     190   0     20     -      | TWO     TWO     TWO     TWO     TWO
    one  old   result  190     190   0     20     -      | TWO     LOST    one     LOST    TWO
    one  none  result  190     190   28    20     -      | TWO     LOST    one     LOST    TWO
    one  none  return  40      190   0     20     empty  | LOST    LOST    LOST    LOST    LOST
    one  none  open    190     190   0     110    -      | TWO     TWO     TWO     TWO     TWO
    one  none  open    190     190   0     127    -      | TWO     TWO     TWO     TWO     TWO
    # game two's report with its own id
    two  own   open    210     0     0     20     -      | two     two     two     two     two
    two  own   open    204     0     28    4      -      | two     two     two     two     two
    two  own   open    210     0     0     20     empty  | LOST    LOST    two     LOST    LOST
    two  own   result  210     0     0     20     -      | two     two     two     two     two
    two  own   result  210     3600  0     20     -      | two     two     two     two     two
    two  own   open    204     0     28    50     -      | two     two     two     two     two
    two  own   result  204     0     30    20     -      | two     two     two     two     two
    two  own   result  210     0     30    20     -      | two     two     two     two     two
    two  own   result  204     0     90    20     -      | two     two     two     two     two
    two  own   result  210     0     90    20     -      | two     two     two     two     two
    two  own   loose   210     0     0     20     -      | two     two     two     two     two
    two  own   never   210     0     0     20     -      | two     two     two     two     two
    two  own   never   204     0     30    20     -      | two     two     two     two     two
    two  own   never   210     0     90    20     -      | two     two     two     two     two
    two  own   open    204     0     0     127    -      | two     two     two     two     two
    two  own   open    204     0     0     127    empty  | LOST    LOST    two     LOST    LOST
    two  own   result  204     0     0     110    -      | two     two     two     two     two
    two  own   result  204     0     0     127    -      | two     two     two     two     two
    two  own   away    204     0     0     50     -      | two     two     two     two     two
    two  own   away    204     0     0     127    -      | two     two     two     two     two
    two  own   result  204     0     0     127/4  -      | two     two     two     two     two
    # game two's report with the id of game one
    two  old   result  204     0     0     20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   result  204     0     28    20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   result  210     190   0     20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   result  210     0     lost  20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   open    210     0     0     20     -      | ONE     ONE     ONE     ONE     ONE
    two  old   open    210     0     28    20     -      | ONE     ONE     ONE     ONE     ONE
    two  old   open    204     0     28    20     -      | ONE     ONE     ONE     ONE     ONE
    two  old   open    210     0     lost  20     -      | ONE     ONE     ONE     ONE     ONE
    two  old   mine    210     0     0     20     -      | LOST    LOST    two     LOST    LOST
    two  old   mine    210     0     lost  20     -      | LOST    LOST    itself  LOST    LOST
    two  old   kept    210     0     0     20     -      | LOST    LOST    two     LOST    LOST
    two  old   back    210     0     0     20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   spent   210     0     0     20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   spent   204     100   28    20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   spent   210     0     lost  20     -      | LOST    LOST    ONE     LOST    LOST
    two  old   return  210     0     0     20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   return  204     0     28    20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   return  210     0     lost  20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   away    204     0     0     20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   away    204     0     lost  20     -      | LOST    LOST    LOST    LOST    LOST
    two  old   result  204     0     0     127/4  -      | LOST    LOST    LOST    LOST    LOST
    two  old   open    204     0     0     127    -      | ONE     ONE     ONE     ONE     ONE
    # game two's report with no id
    two  none  open    210     0     0     20     -      | two     two     two     two     two
    two  none  open    204     0     28    4      -      | two     two     two     two     two
    two  none  open    210     0     28    50     -      | two     two     two     two     two
    two  none  open    204     0     28    20     -      | two     two     two     two     two
    two  none  open    204     0     0     20     empty  | LOST    LOST    two     LOST    LOST
    two  none  result  210     0     0     20     -      | two     two     two     two     two
    two  none  result  210     3600  0     20     -      | two     two     two     two     two
    two  none  result  204     0     28    20     -      | two     two     two     two     two
    two  none  result  210     0     28    20     empty  | LOST    LOST    two     LOST    LOST
    two  none  result  210     0     lost  20     -      | LOST    LOST    itself  LOST    LOST
    two  none  result  204     0     30    20     -      | two     two     two     two     two
    two  none  result  210     0     30    20     -      | two     two     two     two     two
    two  none  result  204     0     90    20     -      | LOST    LOST    itself  LOST    LOST
    two  none  result  210     0     90    20     -      | LOST    LOST    itself  LOST    LOST
    two  none  loose   210     0     0     20     -      | two     two     two     two     two
    two  none  mine    210     190   0     20     -      | two     two     two     two     two
    two  none  mine    210     0     lost  20     -      | LOST    LOST    itself  LOST    LOST
    two  none  kept    210     0     90    20     -      | LOST    LOST    itself  LOST    LOST
    two  none  back    210     0     0     20     -      | two     two     two     two     two
    two  none  spent   210     0     0     20     -      | two     two     two     two     two
    two  none  spent   210     0     lost  20     -      | LOST    LOST    ONE     LOST    LOST
    two  none  return  210     0     0     20     -      | two     two     two     two     two
    two  none  never   210     0     0     20     -      | two     two     two     two     two
    two  none  never   210     0     0     20     empty  | LOST    LOST    two     LOST    LOST
    two  none  never   204     0     30    20     -      | two     two     two     two     two
    two  none  never   210     0     30    20     -      | two     two     two     two     two
    two  none  open    210     0     43    4      -      | two     two     two     two     two
    two  none  result  210     0     43    4      -      | two     two     two     two     two
    two  none  never   210     0     43    4      -      | two     two     two     two     two
    two  none  never   210     0     90    20     -      | ITSELF  ITSELF  itself  ITSELF  ITSELF
    two  none  never   210     0     90    20     empty  | ITSELF  itself  itself  itself  ITSELF
    two  none  away    204     0     0     20     -      | two     two     two     two     two
    two  none  away    204     3600  0     20     -      | two     two     two     two     two
    two  none  away    204     0     lost  20     -      | LOST    LOST    itself  LOST    LOST
    two  none  result  204     0     0     127    -      | two     two     two     two     two
    two  none  result  204     0     0     127    empty  | LOST    LOST    two     LOST    LOST
    two  none  result  204     0     28    50/5   -      | two     two     two     two     two
    two  none  result  204     0     0     127/4  -      | two     two     two     two     two
    two  none  never   204     0     0     127    empty  | LOST    LOST    two     LOST    LOST
    two  none  kept    90      0     90    20     -      | LOST    LOST    itself  LOST    LOST
"""
CELLS, PARTS = {}, {}     # what takes each (row, offset); the cells of each part of the table, by its heading
for _line in TABLE.strip().splitlines()[1:]:
    if "#" in _line:
        _part = PARTS.setdefault(_line.strip(" #"), [])
        continue
    _row, _words = (part.split() for part in _line.split("|"))
    CELLS.update({(" ".join(_row), off): word for off, word in zip(OFFSETS, _words, strict=True)})
    _part += [(" ".join(_row), off) for off in OFFSETS]


def _on_record(row, off, due):
    """(count, wins of side 1, wins of side 2) in the end: the game that was played, once, beside a stored game one. At a
    limit it can be another number:
      TWO     game one stands under game two's row, and again under its own when that has a report of its own string (an
              empty window of game one takes no late report);
      LOST    a late game one of which the server knows neither start nor result is on record nowhere, nor one whose
              window ran out empty before any report of it came in time, nor a game two that every seat reports under
              the id of game one, whose window is empty;
      ITSELF  game two stands twice;
      ONE and LOST  game two is on record nowhere when it has no row and no seat but the one that reports it has told
              game one."""
    of, names, first, _length, late, lag, _picks, _window = row.split()
    want = CELLS[row, off]
    if want == "TWO":
        n = 1 if first in ("never", "spent", "back") or first == "open" and off == 0 else 2
        return n, n, 0
    if want == "LOST" and of == "one" and (first == "never" or first in ("spent", "back") and late == "190"):
        return 0, 0, 0
    if want == "LOST" and (of, names, first) == ("two", "old", "back"):
        return 0, 0, 0
    if want == "ITSELF":
        return 2, 0, 2
    return (1, 1, 0) if want in ("ONE", "LOST") and (first, lag) == ("mine", "lost") else due


_OTHERS = "answered with the row of the other game"


async def _who_takes(env, mode, row, off):
    """(what took the report, the games on record when every seat has been
    heard: (count, wins of side 1, wins of side 2), the games that were played).
    An answer with a row names one of the report's own game, the last answer
    too: side 1 won game one, side 2 game two."""
    of, names, first, length, late, lag, picks, window = row.split()
    length, late, two, skew = int(length), int(late), of == "two", timedelta(seconds=off)
    picks1, picks2 = (int(p) for p in (picks.split("/") * 2)[:2])
    picks = picks2 if two else picks1
    s = await hold_test.seed_series(env.conn, mode)
    me, other = _lowest_first(s)[:2]
    now = (await hold_test.dbclock(env)).replace(microsecond=0)
    at2 = now - timedelta(seconds=picks + length + late if two else late)
    at1 = at2 - timedelta(seconds=232 if picks1 <= 20 else picks1 + 212)

    def report(seat, game, g, lasted, skew=timedelta(0), picks=None):
        at, score, first_combat = (at2, (1, 3), picks2) if game == "two" else (at1, (3, 1), picks1)
        at += timedelta(seconds=first_combat if picks is None else picks) + skew
        return dict(_report(mode, s, seat, at=at, score=score, g=g), match_duration=lasted)

    async def start(prev, at):
        g = (await hold_test.game_start(env, s, 0, prev=prev))["game_id"]
        await env.conn.execute("UPDATE match_games SET started_at = $2 WHERE id = $1::uuid", str(g), at)
        return str(g)

    async def took(body):
        code, said = await _post(mode, body)
        g = await env.conn.fetchval(
            "SELECT game_id FROM match_report_journal WHERE room_name = $1 AND reporter_id = $2"
            "   AND payload ->> 'photon_room_id' = $3", s.room, s.pid(me), body["photon_room_id"])
        if code not in (200, 202):
            return code
        named = said.get("match_id")
        row = None if not named else await env.conn.fetchrow(
            "SELECT m.photon_room_id AS room, ARRAY(SELECT j.game_id::text FROM match_report_journal j"
            "   WHERE j.room_name = $2 AND j.state = 'settled' AND j.payload ->> 'photon_room_id' = m.photon_room_id)"
            "    AS of, %s AS side_one FROM %s_matches m WHERE m.id = $1::uuid" % (
                "t1_rounds_won > t2_rounds_won" if mode == "team" else "solo_rounds_won > duo_rounds_won", mode),
            str(named), s.room)
        if row is not None and row["side_one"] is two:
            return _OTHERS
        if g is not None:     # the game it is filed under, and an answer with a stored game names no other one
            word = "one" if str(g) == g1 else "two"
            return word if row is None or str(g) in row["of"] else "filed under %s, answered with another" % word
        if not named:
            return "lost"     # heard, and recorded nowhere
        if str(named) == str(stored):
            return "one"
        return "itself" if row["room"] == body["photon_room_id"] else "another"

    g1 = stored = None
    if first not in ("never", "loose"):
        g1 = await start(None, at1)
    if first in ("result", "mine", "return", "away", "loose"):
        mine, away = first == "mine", first == "away"
        await _post(mode, report(me if mine else other, "one", g1, picks1 + 20 if away else 190,
                                 skew if mine else timedelta(0), 170 if away else None))
        await _expire(env, s)
        stored = await env.conn.fetchval("SELECT id FROM %s_matches WHERE series_id = $1" % mode, s.sid)
        assert stored is not None, ("game one is on record", mode, row, off)
        await _came_in(env, mode, s, at2 + timedelta(seconds=60) if first == "loose"
                       else at1 + timedelta(seconds=picks1 + 193))
    if first == "kept":
        await _post(mode, report(me, "one", g1, 190, skew))
        await env.conn.execute("UPDATE match_report_journal SET state = 'kept' WHERE room_name = $1", s.room)
    if first in ("back", "return"):
        await R.entered_hold(env, s, me, g1, at=at1 + timedelta(seconds=170))
    g2 = None if lag == "lost" else await start(g1, at2 + timedelta(seconds=int(lag)))
    if first == "spent":
        await _empty_window(env, mode, s, g1)
    if window == "empty":
        await _empty_window(env, mode, s, g2)
    came_back = first in ("back", "return") and not two
    own = g2 or g1 if two else g1
    g = {"own": own, "old": g1 if two else uuid.uuid4(), "none": None}[names]
    body = report(me, of, g, length, skew, 170 if came_back else None)
    taken = await took(body)
    again = await took(body)     # the next sending
    await _expire(env, s)
    # every seat holds the same id: the one before, when game two's start was not answered to anybody
    theirs = g if names == "old" and two and first in ("open", "back") else own
    await _post(mode, report(other, of, theirs, 190 if came_back else length))
    await _expire(env, s)
    last, wins = await took(body), (int(stored is not None or not two), int(two))
    if last == _OTHERS:
        again = last
    elif last not in ("one", "two", "itself", "another") and taken != "lost":
        again = "never answered"
    return (taken if taken == again else (taken, again)), (await _state(env, mode, s))[:3], (sum(wins), *wins)


async def started_games(env, mode, cells):
    """Each cell of TABLE: what takes the report, and what is on record in the end: the game played, once, with its own
    winner, or at a limit what _on_record says."""
    wrong = []
    for row, off in cells:
        want = CELLS[row, off]
        taken, have, due = await _who_takes(env, mode, row, off)
        due = _on_record(row, off, due)
        if (taken, have) != (want.lower(), due):
            wrong.append("%s, clock %+d s: taken %s, not %s; on record %s, due %s" % (row, off, taken, want, have, due))
    assert not wrong, "%s: %d of %d cells\n%s" % (mode, len(wrong), len(cells), "\n".join(wrong))


@pytest.mark.parametrize("part", list(PARTS))
@pytest.mark.parametrize("mode", MODES)
def test_every_report_goes_to_the_game_it_is_of(monkeypatch, mode, part):
    _run(monkeypatch, started_games, mode, PARTS[part])


async def a_second_game_whose_start_was_answered_with_the_first_games_id(env, mode):
    """The seat that told game one starts game two and gets game one's id again, and no row of game two is made. Its report
    of game two, under that old id, is stored as a game of its own, once, with its own winner; sent again it is answered
    with that game."""
    taken, have, due = await _who_takes(env, mode, "two old mine 210 0 lost 20 -", 0)
    assert (taken, have, due) == ("itself", (2, 1, 1), (2, 1, 1)), (mode, taken, have, due)


@pytest.mark.parametrize("mode", MODES)
def test_a_second_game_reported_under_the_first_games_id_is_stored_as_its_own(monkeypatch, mode):
    _run(monkeypatch, a_second_game_whose_start_was_answered_with_the_first_games_id, mode)


async def a_report_waits_in_the_window_that_game_two_settles(env, mode):
    """Game two's start was never recorded. A second seat's late report of game one waits in its window when game two's
    report, which still names game one, settles it (limit ONE): the waiting report is kept and never sent again. That
    seat's own report of game two, by a clock 40 s fast, is answered with game two, which stays on record once."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 470)
    one, two = [lambda seat, at=at1 + timedelta(seconds=sec), score=score, lasted=lasted: dict(
        _report(mode, s, seat, at=at, score=score, g=g1), match_duration=lasted)
        for sec, score, lasted in ((20, (3, 1), 190), (252, (1, 3), 210))]
    x = await _post(mode, one(b))
    assert (x[0], await _filed(env, s, g1, b)) == (202, "journaled"), (mode, x)
    y = await _post(mode, two(a))
    await _expire(env, s)
    filed = await _filed(env, s, g1, a), await _filed(env, s, g1, b)
    assert filed == ("settled", "kept"), ("the limit", mode, y, filed)
    stored = await env.conn.fetchval("SELECT id FROM %s_matches WHERE series_id = $1" % mode, s.sid)
    z = await _post(mode, two(b, at1 + timedelta(seconds=252 + 40)))
    have = await _state(env, mode, s)
    assert (z[0], z[1].get("match_id"), have[:4]) == (200, str(stored), (1, 0, 1, "active")), (mode, z, have)


@pytest.mark.parametrize("mode", MODES)
def test_game_two_is_on_record_once_when_another_seats_report_waited(monkeypatch, mode):
    _run(monkeypatch, a_report_waits_in_the_window_that_game_two_settles, mode)


async def a_clock_minutes_off(env, mode, off, cells=None):
    """One seat's clock is wrong by minutes, and every report names its own game, or none does (`named`). A series'
    game one, or its game two behind a game one that `teller` told, is over; three seats report it, the wrong clock
    (`turn`) first or second. The first report alone puts the game on record, and every other one is answered with it.
    But game two from a clock 250 s slow, with no game named, is over by that clock when game one was: it is not taken,
    and gets no other game's row; the next seat's report puts game two on record."""
    wrong = []
    for named, game, turn, teller in cells or [(named, *cell) for named in (True, False) for cell in (
            (1, 0, 0), (1, 1, 0), (2, 0, 0), (2, 0, 1), (2, 1, 0), (2, 1, 1))]:
        s = await hold_test.seed_series(env.conn, mode)
        seats = _lowest_first(s)[:3]
        now = (await hold_test.dbclock(env)).replace(microsecond=0)

        def told(seat, at, score, g):
            at += timedelta(seconds=20 + (off if seat == seats[turn] else 0))
            return dict(_report(mode, s, seat, at=at, score=score, g=g if named else None), match_duration=210)

        g, said = None, []
        for n, at in [(1, now - timedelta(seconds=485))] * (game - 1) + [(game, now - timedelta(seconds=233))]:
            g = (await hold_test.game_start(env, s, 0, prev=g))["game_id"]
            await env.conn.execute("UPDATE match_games SET started_at = $2 WHERE id = $1::uuid", str(g), at)
            for seat in seats if n == game else [seats[teller]]:
                x = await _post(mode, told(seat, at, (3, 1) if n == 1 else (1, 3), g))
                await _expire(env, s)
                said.append((x[0], (await _state(env, mode, s))[:4]))
            await _came_in(env, mode, s, at + timedelta(seconds=233))
        one, two = (1, 1, 0, "active"), (2, 1, 1, "active")
        due = [one] * 3 if game == 1 else [one] + [two] * 3
        slow = (named, off, game, turn, teller) == (False, -250, 2, 0, 1)
        if slow:
            due[1] = one
        if ([have for _code, have in said] != due or slow and said[1][0] != 202
                or any(code not in (200, 202) for code, _have in said)):
            wrong.append((named, game, turn, teller, said))
    assert not wrong, (mode, off, wrong)


async def a_late_game_one_behind_a_slow_clock(env, mode):
    """Game two is on record from a seat whose clock is 250 s slow, so that its game over is game one's by that clock; or
    from a right clock, and the late report of game one comes from one 200 s fast, so that its game over is game two's.
    That report names game one, and is recorded: the ids are two games, whatever the times say."""
    for slow, fast in ((250, 0), (0, 200)):
        s = await hold_test.seed_series(env.conn, mode)
        a, b = _lowest_first(s)[:2]
        g1 = (await hold_test.game_start(env, s, 0))["game_id"]
        at1 = await _started(env, g1, 485)
        g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
        at2 = at1 + timedelta(seconds=252)
        await env.conn.execute("UPDATE match_games SET started_at = $2 WHERE id = $1::uuid", str(g2), at2)
        for seat, at, score, g, have in ((a, at2 + timedelta(seconds=20 - slow), (1, 3), g2, (1, 0, 1, "active")),
                                         (b, at1 + timedelta(seconds=20 + fast), (3, 1), g1, (2, 1, 1, "active"))):
            x = await _post(mode, dict(_report(mode, s, seat, at=at, score=score, g=g), match_duration=210))
            await _expire(env, s)
            assert (await _state(env, mode, s))[:4] == have, (mode, slow, fast, x, have)


@pytest.mark.parametrize("mode", MODES)
def test_a_late_game_one_is_not_answered_with_a_game_two_of_a_slow_clock(monkeypatch, mode):
    _run(monkeypatch, a_late_game_one_behind_a_slow_clock, mode)


async def a_left_over_id_and_a_clock_minutes_off(env, mode):
    """The answer to a game's start was lost, so every seat reports game two with game one's id. The seat with a clock
    298 s fast told game one too. Its report of game two is ended: its place at game one is taken, and nothing shows
    which game it is. The other seats' reports are recorded as game two, once."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b, fast = _lowest_first(s)[:3]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 545)

    def told(seat, at, score):
        at += timedelta(seconds=298 if seat == fast else 0)
        return dict(_report(mode, s, seat, at=at, score=score, g=g1), match_duration=268)

    for seat in (fast, a, b):
        await _post(mode, told(seat, at1 + timedelta(seconds=5), (3, 1)))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=275))
    said = [await _post(mode, told(seat, at1 + timedelta(seconds=275), (1, 3))) for seat in (fast, a, b)]
    have = await _state(env, mode, s)
    assert (_ended(said[0]), [x[0] for x in said[1:]]) == (True, [200] * 2), (mode, said)
    assert have[:4] == (2, 1, 1, "active"), (mode, said, have)
    assert said[1][1]["match_id"] == said[2][1]["match_id"], (mode, said)


@pytest.mark.parametrize("mode", MODES)
def test_a_left_over_id_and_a_clock_minutes_off_make_no_second_game(monkeypatch, mode):
    _run(monkeypatch, a_left_over_id_and_a_clock_minutes_off, mode)


@pytest.mark.parametrize("off", [-600, -250, -130, 130, 250, 600])
@pytest.mark.parametrize("mode", MODES)
def test_a_clock_that_is_minutes_off_makes_no_second_game(monkeypatch, mode, off):
    _run(monkeypatch, a_clock_minutes_off, mode, off)


# -- one seat's report of game one near game two ------------------------------------------

async def a_return_into_a_game_with_no_row(env, mode):
    """Game one's start was never recorded, and its result came from a clock 70 s slow, which its receipt does not
    confirm. A seat that had come back into it 5 s before its game over reports it when game two's window ran out empty:
    its return is the only start it names, and it lies behind game two's row. Nothing tells the report from one of game
    two: it is ended, and nothing is written. Game two is recorded with its own winner."""
    s = await hold_test.seed_series(env.conn, mode)
    slow, back = _lowest_first(s)[:2]
    at1 = (await hold_test.dbclock(env)).replace(microsecond=0) - timedelta(seconds=300)
    x = await _post(mode, dict(_report(mode, s, slow, at=at1 + timedelta(seconds=5 - 70)), match_duration=220))
    await _came_in(env, mode, s, at1 + timedelta(seconds=225))
    one = await _state(env, mode, s)
    assert (x[0], one[:4]) == (200, (1, 1, 0, "active")), (mode, x, one)
    g2 = (await hold_test.game_start(env, s, 0))["game_id"]
    await _started(env, g2, 68)
    await _empty_window(env, mode, s, g2)
    y = await _post(mode, dict(_report(mode, s, back, at=at1 + timedelta(seconds=246)), match_duration=5))
    assert (_ended(y), await _state(env, mode, s), await _filed(env, s, g2, back)) == (True, one, None), (mode, y)
    at2 = await _started(env, g2, 268)
    z = await _post(mode, dict(_report(mode, s, slow, at=at2 + timedelta(seconds=4), score=(1, 3), g=g2),
                               match_duration=260))
    await _expire(env, s)
    assert (await _state(env, mode, s))[:4] == (2, 1, 1, "active"), (mode, z)


@pytest.mark.parametrize("mode", MODES)
def test_an_empty_window_takes_no_return_into_a_game_that_has_no_row(monkeypatch, mode):
    _run(monkeypatch, a_return_into_a_game_with_no_row, mode)


async def a_late_game_one_in_game_twos_place(env, mode, named, order="in front"):
    """A seat's report of game one had no answer. It names no game, and when it comes game two has run nearly as long as
    that report says, so it is taken for game two's (limit TWO): in front of that game's first report, or behind it. The
    same seat's own report of game two, with its id (`named`) or without one, is sent three times, 2 s apart, and again
    by the queue. What is filed there tells nothing of game two: its report gets 503 until game two has a result, then
    that result, and game two is on record once. The other seat's clock is 130 s slow."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at1, at2 = await _started(env, g1, 462), await _started(env, g2, 230)

    def told(seat, at, score, g):
        at += timedelta(seconds=-130 if seat == b else 0)
        return dict(_report(mode, s, seat, at=at, score=score, g=g), match_duration=210)

    await _post(mode, told(b, at1 + timedelta(seconds=4), (3, 1), g1))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=215))
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, one)
    late = told(a, at1 + timedelta(seconds=4), (3, 1), None)
    own = told(a, at2 + timedelta(seconds=12), (1, 3), g2 if named else None)
    if order == "in front":
        x = await _post(mode, late)
        filed = await _filed(env, s, g1, a), await _filed(env, s, g2, a)
        assert (x[0], filed) == (202, (None, "journaled")), (mode, x, filed)
        for _ in range(3):
            x = await _post(mode, own)
            assert (x[0], await _state(env, mode, s)) == (503, one), (mode, x)
    y = await _post(mode, told(b, at2 + timedelta(seconds=12), (1, 3), g2))
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert two[:4] == (2, 1, 1, "active"), (mode, y, two)
    if order == "behind":
        x = await _post(mode, late)
        assert x[0] in (200, 202) and await _state(env, mode, s) == two, (mode, x, two)
    for _ in range(4):
        x = await _post(mode, own)
        assert x[0] in (200, 202) and await _state(env, mode, s) == two, (mode, x, two)


@pytest.mark.parametrize("order", ["in front", "behind"])
@pytest.mark.parametrize("named", [True, False], ids=["game_id", "no_game_id"])
@pytest.mark.parametrize("mode", MODES)
def test_a_late_game_one_filed_under_game_two_makes_no_second_game_two(monkeypatch, mode, named, order):
    _run(monkeypatch, a_late_game_one_in_game_twos_place, mode, named, order)


async def a_late_game_one_that_settled_game_two(env, mode):
    """The same report of game one, and no other seat is heard: it gives game two its result. The seat's own report of
    game two names game two: one seat with two digit groups is two games, so it is stored directly, with its own winner."""
    s = await hold_test.seed_series(env.conn, mode)
    a = _lowest_first(s)[0]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at1, at2 = await _started(env, g1, 462), await _started(env, g2, 230)
    x = await _post(mode, dict(_report(mode, s, a, at=at1 + timedelta(seconds=4)), match_duration=210))
    await _expire(env, s)
    one, filed = await _state(env, mode, s), await _filed(env, s, g2, a)
    assert (one[:4], filed) == ((1, 1, 0, "active"), "settled"), (mode, x, one, filed)
    for _ in range(3):
        x = await _post(mode, dict(_report(mode, s, a, at=at2 + timedelta(seconds=12), score=(1, 3), g=g2),
                                   match_duration=210))
        two = await _state(env, mode, s)
        assert (x[0], two[:4]) == (200, (2, 1, 1, "active")), (mode, x, two)


@pytest.mark.parametrize("mode", MODES)
def test_game_two_is_on_record_though_the_same_seats_late_game_one_took_its_place(monkeypatch, mode):
    _run(monkeypatch, a_late_game_one_that_settled_game_two, mode)


async def two_games_over_108_s_apart(env, mode, left_over, row=True, told=True):
    """The shortest game seen lasted 204 s. Game one is on record from a clock 48 s fast, a game two of 204 s is told by
    one 48 s slow: by the two clocks they are over 108 s apart, and both receipts confirm them. The report of game two
    names no game, or still game one, of which its seat has told (`left_over`): it is recorded, with its own winner.
    LIMIT THREE: without game two's start on record (`row`), and with no game named, it is ended and not stored.
    LIMIT ONE: so is the one that names game one when its seat has not `told` game one; game one's row is no answer."""
    s = await hold_test.seed_series(env.conn, mode)
    fast, slow = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 434)
    for seat, off in ((fast, 48), (slow, -48))[:2 if left_over and told else 1]:
        x = await _post(mode, dict(_report(mode, s, seat, at=at1 + timedelta(seconds=5 + off), g=g1), match_duration=225))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=230))
    one = await _state(env, mode, s)
    assert (one[:4], await _filed(env, s, g1, fast)) == ((1, 1, 0, "active"), "settled"), (mode, x, one)
    if row:
        g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
        await _started(env, g2, 434 - 232)
    y = await _post(mode, dict(_report(mode, s, slow, at=at1 + timedelta(seconds=230 - 48), score=(1, 3),
                                       g=g1 if left_over else None), match_duration=204))
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert two[:4] == (2, 1, 1, "active") if row and told else (_ended(y), two) == (True, one), (mode, y, two)


@pytest.mark.parametrize("left_over", [False, True], ids=["no_game_id", "the_id_of_game_one"])
@pytest.mark.parametrize("mode", MODES)
def test_two_games_over_108_s_apart_by_two_clocks_are_two_games(monkeypatch, mode, left_over):
    _run(monkeypatch, two_games_over_108_s_apart, mode, left_over)


async def a_game_three_with_no_row(env, mode):
    """Nobody has told game one, and its window is open. Game two is on record from another seat. Game three's start post
    was lost, and a seat reports game three on time without an id. Game two's own game over speaks against it there, and
    game two's start speaks against it at game one, for game one was over before game two began: it is of no started game
    and is recorded as its own."""
    s = await hold_test.seed_series(env.conn, mode)
    me, other = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    await _started(env, g1, 700)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at2 = await _started(env, g2, 465)
    await _post(mode, dict(_report(mode, s, other, at=at2 + timedelta(seconds=5), score=(1, 3), g=g2), match_duration=225))
    await _expire(env, s)
    await _came_in(env, mode, s, at2 + timedelta(seconds=230))
    two = await _state(env, mode, s)
    assert two[:4] == (1, 0, 1, "active"), (mode, two)
    x = await _post(mode, dict(_report(mode, s, me, at=at2 + timedelta(seconds=240)), match_duration=225))
    await _expire(env, s)
    three = await _state(env, mode, s)
    assert (three[:4], await _filed(env, s, g1, me)) == ((2, 1, 1, "active"), None), (mode, x, three)


@pytest.mark.parametrize("mode", MODES)
def test_a_game_three_with_no_row_is_not_told_as_game_one(monkeypatch, mode):
    _run(monkeypatch, a_game_three_with_no_row, mode)


async def a_late_game_one_in_front_of_game_two(env, mode, behind=61):
    """Game one's window ran out empty, and a report of it, which names no game, is received 59 s behind the game over
    that it names, or 61 s (`behind`). The first is confirmed and is recorded as game one. The second is not, and it is
    ended, as the server did before: a report that lives on is sent again in front of game two's own report, by then game
    two is as old as its length, and it takes that game's place. So what the client still holds is sent just before the
    same seat's report of game two, which names its game: game two is on record, once, with its own winner."""
    s = await hold_test.seed_series(env.conn, mode)
    seat = _lowest_first(s)[0]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 215)
    await _empty_window(env, mode, s, g1)
    x = await _post(mode, dict(_report(mode, s, seat, at=at1 + timedelta(seconds=5 - behind)), match_duration=210))
    lives, one = x[0] == 503, int(behind < 60)
    assert (await _state(env, mode, s))[0] == one, (mode, x)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at1, at2 = await _started(env, g1, 462), await _started(env, g2, 230)
    if lives:
        x = await _post(mode, dict(_report(mode, s, seat, at=at1 + timedelta(seconds=5 - behind)), match_duration=210))
    y = await _post(mode, dict(_report(mode, s, seat, at=at2 + timedelta(seconds=12), score=(1, 3), g=g2),
                               match_duration=210))
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert (two[:4], await _filed(env, s, g2, seat)) == ((1 + one, one, 1, "active"), "settled"), (mode, lives, x, y, two)
    assert not lives, (mode, x)


@pytest.mark.parametrize("behind", [58, 61], ids=["59_s", "61_s"])   # the start on record is up to 1 s older than read
@pytest.mark.parametrize("mode", MODES)
def test_game_two_keeps_its_place_when_an_old_report_of_game_one_is_still_with_the_client(monkeypatch, mode, behind):
    _run(monkeypatch, a_late_game_one_in_front_of_game_two, mode, behind)


# -- what a stored game answers ------------------------------------------------------------

# Game one lasts from 5 to 215 s behind its start, game two from 237 to 447 s, and game two's start was never recorded.
# Game one is on record from one seat, or its window ran out with no report in it (window empty). One report is posted
# twice, by the seat that told game one (told) or by another. id g1 is signed, and of game two it is the one left over;
# late is seconds from its game over to the receipt, clock the seconds its clock is fast, back the seconds by which its
# seat came back into the game behind its start. The answer: game-one or its-own is a 200 with that row; not_stored,
# and not_journaled where this seat's place at game one is taken, is a 202, and nothing is written.
ANSWERS = """
    of   told id   late clock back window  | answer        on record
    # game one's own report
    one  yes  g1   3    0     0    settled | game-one      1
    one  no   g1   3    40    0    settled | game-one      1
    one  no   g1   600  40    0    settled | game-one      1
    one  no   none 40   0     165  settled | game-one      1
    # LIMIT ONE: late, and from a clock over 102 s off, it says what a game two that names game one can say
    one  no   g1   600  300   0    settled | not_stored    1
    # the same start to the second and the same rounds: the whole room string is game one's
    one  no   none 600  0     0    settled | game-one      1
    # only times that its receipt does not confirm put it at game one: a game two from a slow clock looks the same
    one  no   none 600  2     0    settled | not_stored    1
    one  no   none 600  96    0    settled | not_stored    1
    one  no   none 600  0     165  settled | not_stored    1
    one  no   none 600  300   0    settled | not_stored    1
    # game two's report, at the window that game one settled
    two  no   none 3    0     0    settled | its-own       2
    two  no   none 100  0     0    settled | not_stored    1
    two  no   none 3    70    0    settled | not_stored    1
    two  no   none 3    -235  0    settled | not_stored    1
    two  yes  g1   3    0     0    settled | its-own       2
    two  yes  g1   100  0     0    settled | not_journaled 1
    # the id of game one is left over: the games over that the two reports say lie 232 s apart, confirmed or not
    two  no   g1   3    0     0    settled | not_stored    1
    two  no   g1   100  0     0    settled | not_stored    1
    # game one's window ran out empty
    one  no   g1   3    0     0    empty   | its-own       1
    one  no   none 3    0     0    empty   | its-own       1
    # such a window takes nothing that its receipt does not confirm, whatever id it names
    one  no   g1   100  0     0    empty   | not_stored    0
    one  no   none 100  0     0    empty   | not_stored    0
    # LIMIT ONE: and it takes game two's, when nothing shows that there is a game two
    two  no   none 3    0     0    empty   | its-own       1
    two  no   g1   3    0     0    empty   | its-own       1
"""


async def an_answer_names_the_games_own_row(env, mode, only=None):
    """Each line of ANSWERS, or `only` those that begin so: a 200 names the row of the game that the report is of."""
    wrong, lines = [], [line for line in ANSWERS.splitlines()[2:] if line.strip() and "#" not in line]
    for line in lines:
        course, want = (" ".join(part.split()) for part in line.split("|"))
        if only is not None and course not in only:
            continue
        of, told, named, late, clock, back, window = course.split()
        began, over, score = (5, 215, (3, 1)) if of == "one" else (237, 447, (1, 3))
        s = await hold_test.seed_series(env.conn, mode)
        a, b = _lowest_first(s)[:2]
        g1, stored = (await hold_test.game_start(env, s, 0))["game_id"], None
        at1 = await _started(env, g1, over + int(late))
        if window == "empty":
            await _empty_window(env, mode, s, g1)
        else:
            await _post(mode, dict(_report(mode, s, a, at=at1 + timedelta(seconds=5), g=g1), match_duration=210))
            await _expire(env, s)
            await _came_in(env, mode, s, at1 + timedelta(seconds=218))
            stored = str(await env.conn.fetchval("SELECT id FROM %s_matches WHERE series_id = $1" % mode, s.sid))
            assert (await _state(env, mode, s))[0] == 1, (mode, course)
        at = at1 + timedelta(seconds=began + int(back) + int(clock))
        body = dict(_report(mode, s, a if told == "yes" else b, at=at, score=score, g=g1 if named == "g1" else None),
                    match_duration=over - began - int(back))
        have = []
        for _ in range(2):
            code, said = await _post(mode, body)
            if code != 200:
                word = said.get("state", said.get("status")) if _ended((code, said)) else str((code, said))
            elif said["match_id"] == stored:
                word = "game-one"
            else:
                room = await env.conn.fetchval("SELECT photon_room_id FROM %s_matches WHERE id = $1::uuid" % mode,
                                               said["match_id"])
                word = "its-own" if room == body["photon_room_id"] else "another"
            have.append("%s %d" % (word, (await _state(env, mode, s))[0]))
        if have != [want, want]:
            wrong.append("%s: %s, not %s" % (course, have, want))
    assert not wrong, "%s\n%s" % (mode, "\n".join(wrong))


async def the_receipt_that_settles_the_window(env, mode, late=3):
    """Game one's window ran out with one report in it, and another seat's report of game one, which names no game,
    comes before the janitor: the window settles from the report it holds. This one is answered with that game when its
    receipt confirms it, 3 s behind the game over; 100 s `late` it is ended, as at every settled window."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g1, 230 + late)
    x = await _post(mode, dict(_report(mode, s, a, at=at + timedelta(seconds=20), g=g1), match_duration=210))
    assert (x[0], await _filed(env, s, g1, a)) == (202, "journaled"), (mode, x)
    await env.conn.execute("UPDATE match_report_windows SET settle_after = clock_timestamp() - interval '1 s'"
                           " WHERE room_name = $1 AND settled_at IS NULL", s.room)
    y = await _post(mode, dict(_report(mode, s, b, at=at + timedelta(seconds=10)), match_duration=210))
    stored = await env.conn.fetchval("SELECT id FROM %s_matches WHERE series_id = $1" % mode, s.sid)
    assert (await _state(env, mode, s))[:4] == (1, 1, 0, "active"), (mode, y)
    assert (y[0], y[1].get("match_id")) == (200, str(stored)) if late < 60 else _ended(y), (mode, late, y)


@pytest.mark.parametrize("late", [3, 100])
@pytest.mark.parametrize("mode", MODES)
def test_the_receipt_that_settles_a_window_is_answered_with_its_game(monkeypatch, mode, late):
    _run(monkeypatch, the_receipt_that_settles_the_window, mode, late)


@pytest.mark.parametrize("mode", MODES)
def test_a_stored_game_answers_only_the_reports_of_that_game(monkeypatch, mode):
    _run(monkeypatch, an_answer_names_the_games_own_row, mode)


# -- the named limits, and the line that counts them -------------------------------------

async def limit_one_a_left_over_id(env, mode):
    """LIMIT ONE. The answer to game two's start was lost, so its report names game one, and this seat never told game
    one: the id decides, and the report is not stored. Both games over are confirmed and lie 597 s apart, so it is ended
    without game one's row; ANSWERS has the one that comes late. Game two is on record when a seat that told game one
    reports it."""
    s, g1, at, low = await _game_one_by(env, mode, lambda s: _lowest_first(s)[0])
    one, other = await _state(env, mode, s), _lowest_first(s)[1]
    body = _report(mode, s, other, at=at + timedelta(seconds=597), score=(1, 3), g=g1)
    x = await _post(mode, body)
    assert (_ended(x), await _state(env, mode, s)) == (True, one), (mode, x)
    y = await _post(mode, _report(mode, s, low, at=at + timedelta(seconds=595), score=(1, 3), g=g1))
    two = await _state(env, mode, s)
    assert (y[0], two[:4]) == (200, (2, 1, 1, "active")), (mode, y, two)
    x = await _post(mode, body)
    assert (_ended(x), await _state(env, mode, s)) == (True, two), (mode, x)


async def limit_two_no_id_a_fast_clock_and_late(env, mode, off=300):
    """LIMIT TWO. A report of game one names no game, its clock is `off` seconds fast, and it comes late by the same
    time: it looks like the report of a game that is just over, and game one is stored a second time. Only the id of
    the game closes this. The line of note_clocks names both."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g1, 233 + off)
    x = await _post(mode, dict(_report(mode, s, a, at=at + timedelta(seconds=20), g=g1), match_duration=210))
    await _expire(env, s)
    await _came_in(env, mode, s, at + timedelta(seconds=233))
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, x, one)
    y, lines = await _clock_lines(_post(mode, dict(
        _report(mode, s, b, at=at + timedelta(seconds=20 + off)), match_duration=210)))
    two = await _state(env, mode, s)
    assert (y[0], two[:4], len(lines)) == (200, (2, 2, 0, "completed"), 1), ("the limit", mode, y, two, lines)


@pytest.mark.parametrize("mode", MODES)
def test_named_limit_one_a_report_with_a_left_over_id_is_not_stored(monkeypatch, mode):
    _run(monkeypatch, limit_one_a_left_over_id, mode)


@pytest.mark.parametrize("off", [180, 300, 600])
@pytest.mark.parametrize("mode", MODES)
def test_named_limit_two_no_id_a_fast_clock_and_late_by_the_same_stores_twice(monkeypatch, mode, off):
    _run(monkeypatch, limit_two_no_id_a_fast_clock_and_late, mode, off)


@pytest.mark.parametrize("mode", MODES)
def test_named_limit_three_games_over_near_each_other_and_no_row_of_game_two(monkeypatch, mode):
    _run(monkeypatch, two_games_over_108_s_apart, mode, False, False)


@pytest.mark.parametrize("mode", MODES)
def test_a_left_over_id_108_s_from_game_one_is_not_answered_with_game_one(monkeypatch, mode):
    _run(monkeypatch, two_games_over_108_s_apart, mode, True, True, False)


async def _clock_lines(answer):
    """(the answer, the lines of note_clocks that it wrote)."""
    with contextlib.redirect_stdout(io.StringIO()) as out:
        said = await answer
    return said, [line for line in out.getvalue().splitlines() if "[GAME-CLOCK]" in line]


async def one_line_when_the_times_decide(env, mode):
    """A report with no game id that is answered with a stored game, or recorded beside one, because of the times,
    leaves one line: which of the two, the room, and for both reports the start, the game over and the receipt. A
    report that names its game leaves none, also when the stored game has no id, and so does one sent again. No line
    names a player."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b, c = _lowest_first(s)[:3]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g1, 233)

    def told(seat, secs, g=None, score=(3, 1)):
        return dict(_report(mode, s, seat, at=at + timedelta(seconds=secs), score=score, g=g), match_duration=210)

    x, lines = await _clock_lines(_post(mode, told(a, 20, g1)))
    await _expire(env, s)
    assert (x[0], lines) == (202, []), (mode, x, lines)
    x, answered = await _clock_lines(_post(mode, told(b, -10)))
    one = await _state(env, mode, s)
    assert (x[0], one[:4], len(answered)) == (200, (1, 1, 0, "active"), 1), (mode, x, one, answered)
    for body in (told(c, 22, g1), told(a, 20, g1), told(a, 20)):
        x, lines = await _clock_lines(_post(mode, body))
        assert (x[0], lines, await _state(env, mode, s)) == (200, [], one), (mode, x, lines)
    s, g1, at, low = await _game_one_by(env, mode, lambda s: _lowest_first(s)[0])
    x, stored = await _clock_lines(_post(mode, _report(mode, s, low, at=at + timedelta(seconds=595), score=(1, 3))))
    two = await _state(env, mode, s)
    assert (x[0], two[:4], len(stored)) == (200, (2, 1, 1, "active"), 1), (mode, x, two, stored)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    await _started(env, g2, 310)
    x, lines = await _clock_lines(_post(mode, _report(mode, s, _lowest_first(s)[1], at=at + timedelta(seconds=597),
                                                      score=(1, 3), g=g2)))
    assert (x[0], lines, await _state(env, mode, s)) == (200, [], two), (mode, x, lines)
    times = r"start=\S+ over=start\+\d+s receipt=over[+-]\d+s"
    for line, words in ((answered[0], "answered with a stored game"),
                        (stored[0], "taken as another game than the stored one")):
        assert re.fullmatch(r"\[GAME-CLOCK\] mode=%s room=\S+ %s; this report: %s; the stored game: %s"
                            % (mode, words, times, times), line), line
        assert not [seat for seat in range(len(s.seats)) if s.steam(seat) in line or str(s.pid(seat)) in line], line


@pytest.mark.parametrize("mode", MODES)
def test_one_line_counts_each_game_that_the_times_decided(monkeypatch, mode):
    _run(monkeypatch, one_line_when_the_times_decide, mode)


async def _paid(env):
    """Everything a game or a series pays: gold, its ledger, the bets, the ratings and the series they count."""
    return [tuple(r) for r in await env.conn.fetch(
        "SELECT 'gold', count(*), sum(gold_earned)::numeric FROM players UNION ALL"
        " SELECT 'ledger', count(*), sum(amount)::numeric FROM gold_transactions UNION ALL"
        " SELECT 'bets', count(settled_at), sum(payout)::numeric FROM team_bets UNION ALL"
        " SELECT '2v2', sum(completed_series), sum(rating)::numeric FROM glicko_ratings_2v2 UNION ALL"
        " SELECT '1v2', count(*), sum(completed_series)::numeric FROM glicko_ratings_1v2")]


async def one_game_over_two_starts(env, mode, order):
    """Game two's start was never recorded, and one seat left it and came back: its report names no game, its return as
    the start, 170 s behind the others', and the same game over. The first report is recorded as a game of its own, and
    the other two are answered with it, whichever comes first and when two come at once: one row, one win, one rating,
    one payout of the bet."""
    s, g1, at1, _seat = await _game_one_by(env, mode, lambda s: _lowest_first(s)[0])
    if mode == "team":
        (bettor, _steam), = await hold_test.seed_players(env.conn, 1)
        await env.conn.execute("INSERT INTO team_bets (player_id, team_series_id, bet_on_team, amount, odds_multiplier)"
                               " VALUES ($1, $2, 1, 100, 2.0)", bettor, s.sid)
    a, b, back = _lowest_first(s)[:3]
    at2 = at1 + timedelta(seconds=635)
    told = {"first": dict(_report(mode, s, a, at=at2, g=g1), match_duration=260),
            "second": dict(_report(mode, s, b, at=at2 + timedelta(seconds=60), g=None), match_duration=240),
            "back": dict(_report(mode, s, back, at=at2 + timedelta(seconds=170), g=None), match_duration=90)}
    if order == "at once":
        said = await asyncio.gather(*(_post(mode, told[n]) for n in ("back", "first")))
    else:
        said = [await _post(mode, told[order])]
    two, paid = await _state(env, mode, s), await _paid(env)
    assert ({r[0] for r in said}, two[:4]) == ({200}, (2, 2, 0, "completed")), (mode, said, two)
    said += [await _post(mode, body) for body in told.values()]
    assert [r[0] for r in said] == [200] * len(said) and len({r[1]["match_id"] for r in said}) == 1, (mode, said)
    assert (await _state(env, mode, s), await _paid(env)) == (two, paid), (mode, two, paid)
    if mode == "team":
        assert await env.conn.fetchval("SELECT count(*) FROM team_bets WHERE payout > 0") == 1


@pytest.mark.parametrize("order", ["first", "back", "at once"])
@pytest.mark.parametrize("mode", MODES)
def test_a_game_with_no_row_and_a_seat_that_came_back_is_one_game(monkeypatch, mode, order):
    _run(monkeypatch, one_game_over_two_starts, mode, order)


async def a_game_of_an_ended_series(env, named):
    """A 2v2 series ended during game two and takes no game. Game two's window
    ran out with one seat's refused report in it. Another seat's report names
    game one, or no game, and a start that is not game two's: it is refused as
    the first one was, sent again too, and each stands once on file for staff."""
    s, g1, _at, seat = await _game_one_by(env, "team", lambda s: _lowest_first(s)[1])
    one = await _state(env, "team", s)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at2 = await _started(env, g2, 500)
    await env.conn.execute("UPDATE team_series SET status = 'abandoned' WHERE id = $1", s.sid)
    first = _lowest_first(s)[0]
    a = await _post("team", _report("team", s, first, at=at2, g=g2))
    await _expire(env, s)
    assert (a[0], await _filed(env, s, g2, first)) == (202, "kept"), a
    body = _report("team", s, seat, at=at2 + timedelta(seconds=200 if named else 100), g=g1 if named else None)
    refused = 400, {"detail": "team_series is abandoned"}
    b, c = await _post("team", body), await _post("team", body)
    held = await env.conn.fetchval("SELECT count(*) FROM match_report_quarantine WHERE group_id = $1", s.sid)
    assert (b, c, await _filed(env, s, g2, seat), held) == (refused, refused, "kept", 2), (b, c, held)
    d = await _post("team", _report("team", s, first, at=at2 + timedelta(seconds=300), score=(3, 0)))
    assert (d[0], d[1].get("status")) == (202, "not_journaled"), ("another report is not refused as the first was", d)
    assert await _state(env, "team", s) == (*one[:3], "abandoned", one[4]), (one, b)


@pytest.mark.parametrize("named", [True, False], ids=["game_id", "no_game_id"])
def test_a_report_of_an_ended_2v2_series_is_refused_not_asked_for_again(monkeypatch, named):
    _run(monkeypatch, a_game_of_an_ended_series, named)


@pytest.mark.parametrize("mode", MODES)
def test_an_empty_window_answers_no_report_by_its_room_string(monkeypatch, mode):
    _run(monkeypatch, the_room_string_of_the_day_before, mode)


# -- R0. two seats that each name their game ------------------------------------------

async def two_named_games_with_near_clocks(env, mode):
    """Games one and two start 200 s apart. Game one's reporter has a clock
    96 s ahead, so the two reports' starts lie 104 s apart; each names its
    own game and no length, and both are recorded."""
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    a, b = _lowest_first(s)[:2]
    at1 = await _started(env, g1, 600)
    x = await _post(mode, _no_length(_report(mode, s, a, at=at1 + timedelta(seconds=96), g=g1)))
    await _expire(env, s)
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, x, one)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    at2 = await _started(env, g2, 400)
    y = await _post(mode, _no_length(_report(mode, s, b, at=at2, g=g2)))
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert two[:4] == (2, 2, 0, "completed"), (mode, y, one, two)


@pytest.mark.parametrize("mode", MODES)
def test_two_seats_that_name_two_games_report_two_games(monkeypatch, mode):
    _run(monkeypatch, two_named_games_with_near_clocks, mode)


async def one_clock_set_back(env, mode):
    """Game two starts 90 s after game one, and the reporter's clock was set
    back by 90 s in between: its two reports name one second of the day, each
    with its own game's id and its own total, and no length. Both games are
    recorded."""
    s = await hold_test.seed_series(env.conn, mode)
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at = await _started(env, g1, 600)
    seat = _lowest_first(s)[0]
    x = await _post(mode, _no_length(_report(mode, s, seat, at=at, g=g1)))
    await _expire(env, s)
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, x, one)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    await _started(env, g2, 510)
    y = await _post(mode, _no_length(_report(mode, s, seat, at=at, score=(3, 0), g=g2)))
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert two[:4] == (2, 2, 0, "completed"), (mode, y, one, two)


@pytest.mark.parametrize("mode", MODES)
def test_one_seat_that_names_two_games_in_one_clock_second_reports_two_games(monkeypatch, mode):
    _run(monkeypatch, one_clock_set_back, mode)


async def _game_one_without_an_id(env, mode, *, ended):
    """Game one settled directly, because its start was never recorded: no
    started game stands behind its row, and it names no length. It began 172 s before game two and was
    on record `ended` seconds after game two's start (below 0: before it)."""
    s = await hold_test.seed_series(env.conn, mode)
    at1 = (await hold_test.dbclock(env)).replace(microsecond=0) - timedelta(seconds=417)
    at2 = at1 + timedelta(seconds=172)
    x = await _post(mode, _no_length(_report(mode, s, _lowest_first(s)[0], at=at1)))
    one = await _state(env, mode, s)
    assert (x[0], one[:4]) == (200, (1, 1, 0, "active")), ("game one settled directly", mode, x, one)
    await env.conn.execute("UPDATE %s_matches SET ended_at = $2 WHERE series_id = $1" % mode,
                           s.sid, at2 + timedelta(seconds=ended))
    g2 = (await hold_test.game_start(env, s, 0))["game_id"]
    await env.conn.execute("UPDATE match_games SET started_at = $2 WHERE id = $1::uuid", str(g2), at2)
    return s, at1, at2, g2


async def game_one_over_before_the_named_start(env, mode, ended=-20):
    """Game two's report comes from another seat, whose clock is a minute
    slow, so that the two reports' starts lie 112 s apart. It names game two,
    and game one was on record before that game started, or before it can have
    lasted as long as its report says: both are recorded."""
    s, at1, _at2, g2 = await _game_one_without_an_id(env, mode, ended=ended)
    y = await _post(mode, _report(mode, s, _lowest_first(s)[1], at=at1 + timedelta(seconds=112), g=g2))
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert two[:4] == (2, 2, 0, "completed"), (mode, y, two)


async def the_named_games_row_first(env, mode):
    """Both games are on record, game one only 190 s after game two started. A
    third seat's report names game two and no length; its slow clock lies 80 s from
    game one and 92 s from game two. It is answered with the game it names."""
    s, at1, at2, g2 = await _game_one_without_an_id(env, mode, ended=190)
    body = _report(mode, s, _lowest_first(s)[1], at=at2, g=g2)
    y = await _post(mode, body)
    await _expire(env, s)
    two = await _state(env, mode, s)
    assert two[:4] == (2, 2, 0, "completed"), (mode, y, two)
    z = await _post(mode, _no_length(_report(mode, s, _lowest_first(s)[2], at=at1 + timedelta(seconds=80), g=g2)))
    stored = await env.conn.fetchval("SELECT id FROM %s_matches WHERE photon_room_id = $1" % mode,
                                     body["photon_room_id"])
    assert z[0] == 200 and z[1]["match_id"] == str(stored), (mode, z, stored)
    assert await _state(env, mode, s) == two, (mode, z)


async def the_nearest_start(env, mode):
    """Two games on record 172 s apart. A third seat's report without a game
    id lies 112 s from the first and 60 s from the second: the second answers."""
    s = await hold_test.seed_series(env.conn, mode, flag=False)
    a, b, c = _lowest_first(s)[:3]
    await _post(mode, _report(mode, s, a, token="120000"))
    y = await _post(mode, _report(mode, s, b, token="120252"))
    two = await _state(env, mode, s)
    assert (y[0], two[:4]) == (200, (2, 2, 0, "completed")), (mode, y, two)
    z = await _post(mode, _report(mode, s, c, token="120152"))
    assert z[0] == 200 and z[1]["match_id"] == y[1]["match_id"], (mode, y, z)
    assert await _state(env, mode, s) == two, (mode, z)


@pytest.mark.parametrize("ended", [-20, 108])
@pytest.mark.parametrize("mode", MODES)
def test_a_game_on_record_before_the_named_one_started_is_another_game(monkeypatch, mode, ended):
    _run(monkeypatch, game_one_over_before_the_named_start, mode, ended)


@pytest.mark.parametrize("mode", MODES)
def test_of_two_games_that_fit_the_named_one_answers(monkeypatch, mode):
    _run(monkeypatch, the_named_games_row_first, mode)


@pytest.mark.parametrize("mode", MODES)
def test_of_two_games_that_fit_the_nearest_start_answers(monkeypatch, mode):
    _run(monkeypatch, the_nearest_start, mode)


# -- 2 and 3. two reports of one game under two keys --------------------------------

async def two_reports(env, mode, flag, second, want="one"):
    """One game reported by the lowest id, then `second`: (which seat, start
    or token, score). `want` is "one" game or "two". No report names a length
    or a game. The settle of a room with no `flag` answers with the stored
    game; behind the window's rule a report must show that it is its own, so
    another room string is ended there. Either way nothing is stored."""
    s = await hold_test.seed_series(env.conn, mode, flag=flag)
    seats = _lowest_first(s)
    a = await _post(mode, _report(mode, s, seats[0], token="120000"))
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), ("the first report is recorded", mode, a, one)
    who, token, score = second
    b = await _post(mode, _report(mode, s, seats[who], token=token, score=score))
    two = await _state(env, mode, s)
    if want == "one" and flag:
        assert (_ended(b), two) == (True, one), (mode, second, b, one, two)
    elif want == "one":
        assert (b[0], b[1].get("match_id") if isinstance(b[1], dict) else None, two) == \
            (200, a[1]["match_id"], one), (mode, second, b, one, two)
    else:
        assert b[0] == 200 and two[:4] == (2, 2, 0, "completed") and two[4] > one[4], (mode, second, b, one, two)


@pytest.mark.parametrize("mode", MODES)
def test_gi2_gi3_two_round_totals_of_one_game_are_one_game(monkeypatch, capsys, mode):
    """An unflagged room: the same game token, another total. The second
    account's other score is named in one log line."""
    _run(monkeypatch, two_reports, mode, False, (0, "120000", (3, 0)))
    lines = [x for x in capsys.readouterr().out.splitlines() if x.startswith("[GAME-ID]")]
    won = 5 if mode == "team" else 3
    assert len(lines) == 1 and "stored=%d-1 reported=%d-0" % (won, won) in lines[0], lines


@pytest.mark.parametrize("mode", MODES)
def test_gi2b_every_seat_files_in_a_flagged_room_with_no_started_game(monkeypatch, mode):
    """What v1.41.0 sends when the game start was not recorded: each seat
    files the same score under its own clock's start time (HHmmss)."""
    _run(monkeypatch, two_reports, mode, True, (1, "120001", (3, 1)))


@pytest.mark.parametrize("mode", MODES)
def test_two_seats_whose_clocks_differ_by_96_s_report_one_game(monkeypatch, mode):
    _run(monkeypatch, two_reports, mode, False, (1, "120136", (3, 1)))


@pytest.mark.parametrize("mode", MODES)
def test_two_seats_232_s_apart_report_two_games(monkeypatch, mode):
    _run(monkeypatch, two_reports, mode, False, (1, "120352", (3, 1)), "two")


@pytest.mark.parametrize("mode", MODES)
def test_one_seat_with_two_tokens_100_s_apart_reports_two_games(monkeypatch, mode):
    _run(monkeypatch, two_reports, mode, False, (0, "120140", (3, 1)), "two")


@pytest.mark.parametrize("mode", MODES)
def test_gi_control_a_rematch_in_the_same_room_is_a_second_game(monkeypatch, mode):
    _run(monkeypatch, two_reports, mode, False, (0, "120400", (3, 1)), "two")


async def around_midnight(env, mode):
    """Two seats' clocks 2 s apart around midnight, no length and no game named: one game, and the second is ended."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    await _post(mode, _report(mode, s, a, token="235959"))
    one = await _state(env, mode, s)
    x = await _post(mode, _report(mode, s, b, token="000001"))
    assert (_ended(x), one[0], await _state(env, mode, s)) == (True, 1, one), (mode, x, one)


@pytest.mark.parametrize("mode", MODES)
def test_two_seats_around_midnight_report_one_game(monkeypatch, mode):
    _run(monkeypatch, around_midnight, mode)


async def same_token_another_day(env, mode):
    """A room name and a clock second that come back a day later."""
    s = await hold_test.seed_series(env.conn, mode, flag=False)
    seat = _lowest_first(s)[0]
    at = await hold_test.dbclock(env) - timedelta(days=1)
    await _post(mode, _no_length(_report(mode, s, seat, at=at)))
    one = await _state(env, mode, s)
    await env.conn.execute("UPDATE %s SET ended_at = ended_at - interval '1 day' WHERE series_id = $1"
                           % ("team_matches" if mode == "team" else "ovt_matches"), s.sid)
    b = await _post(mode, _no_length(_report(mode, s, seat, at=at + timedelta(days=1), score=(3, 0))))
    two = await _state(env, mode, s)
    assert (one[0], b[0], two[:4]) == (1, 200, (2, 2, 0, "completed")), (mode, one, b, two)


@pytest.mark.parametrize("mode", MODES)
def test_the_same_token_on_another_day_is_another_game(monkeypatch, mode):
    _run(monkeypatch, same_token_another_day, mode)


# -- 4. a continuation series that receives the preceding series' game ----------------

async def continuation(env, order, flag=False):
    """The second game of a finished sitting is reported again under the id of
    the sitting's next series. With `flag` both series are flagged, and the
    report window answers it before it looks for a started game."""
    s = await hold_test.seed_series(env.conn, "team", flag=flag)
    rep = _lowest_first(s)[0]
    for token in ("120000", "120500"):
        await _post("team", _team(s, rep, token=token))
    before = await _state(env, "team", s)
    assert before[:4] == (2, 2, 0, "completed"), before
    nxt = await _another_series(env, "team", s)
    if flag:
        await env.conn.execute("UPDATE team_series n SET hold_v2 = o.hold_v2, hold_room = o.hold_room"
                               " FROM team_series o WHERE n.id = $1 AND o.id = $2", nxt, s.sid)
    b = await _post("team", _team(s, rep, token="120500", order=order, sid=nxt))
    after = await _state(env, "team", s, nxt)
    assert (b[0], after) == (200, (0, 0, 0, "active", before[4])), (b, before, after)
    # the answer is about the stored game: its series, and that series' score from this reporter's side
    assert (b[1]["series_id"], b[1]["series_score"]) == (str(s.sid), "2-0" if rep in (0, 1) else "0-2"), b


@pytest.mark.parametrize("flag", [False, True], ids=["unflagged", "flagged"])
@pytest.mark.parametrize("order", [(1, 0, 2, 3), (0, 1, 2, 3)], ids=["reversed_pair", "same_order"])
def test_gi4_a_retry_that_names_a_continuation_is_answered_with_the_stored_game(monkeypatch, order, flag):
    _run(monkeypatch, continuation, order, flag)


async def the_series_before(env, mode):
    """The other way round: a game of the sitting's next series is reported again
    under the id of the series before it, which is over (the client's queue
    file kept that id). It is on record, so nothing is put aside."""
    s = await hold_test.seed_series(env.conn, mode, flag=False)
    rep = _lowest_first(s)[0]
    for token in ("120000", "120500"):
        await _post(mode, _report(mode, s, rep, token=token))
    old = await _state(env, mode, s)
    assert old[:4] == (2, 2, 0, "completed"), (mode, old)
    nxt = await _another_series(env, mode, s)
    a = await _post(mode, _report(mode, s, rep, token="121000", sid=nxt))
    one = await _state(env, mode, s, nxt)
    assert (a[0], one[:4]) == (200, (1, 1, 0, "active")), (mode, a, one)
    b = await _post(mode, _report(mode, s, rep, token="121000"))
    after = ((await _state(env, mode, s))[:4], await _state(env, mode, s, nxt))
    assert (b[0], after) == (200, (old[:4], one)), (mode, b, one, after)
    # the answer names the series the game stands in, not the one the report named
    score = "1-0" if rep in ((0, 1) if mode == "team" else (0,)) else "0-1"
    assert (b[1]["series_id"], b[1]["series_status"], b[1]["series_score"]) == (str(nxt), "active", score), (mode, b)


@pytest.mark.parametrize("mode", MODES)
def test_gi4b_a_retry_that_names_the_series_before_is_answered_with_the_stored_game(monkeypatch, mode):
    _run(monkeypatch, the_series_before, mode)


@pytest.mark.parametrize("mode", MODES)
def test_gi4b_control_a_look_up_by_the_named_series_alone_refuses_it(monkeypatch, mode):
    """The older look-up. Without this the test above could pass for another reason."""
    _rule(_ONE_SERIES_OLD.replace("team_series", "%s_series" % mode),
          "         WHERE series_id = CAST(:sid AS uuid)\n")(monkeypatch)
    with pytest.raises(AssertionError):
        _run(monkeypatch, the_series_before, mode)


async def another_four(env, outsider=False):
    """A 2v2 game on record is reported again under a series of four other
    players, or (`outsider`) under its own series by a player who was not in
    it: refused as any such report is, and not answered with the stored game."""
    s = await hold_test.seed_series(env.conn, "team", flag=False)
    others = await hold_test.seed_series(env.conn, "team", flag=False)
    rep = _lowest_first(s)[0]
    a = await _post("team", _team(s, rep, token="120000"))
    before = await _state(env, "team", s), await _state(env, "team", others)
    assert (a[0], before[0][:4], before[1][:4]) == (200, (1, 1, 0, "active"), (0, 0, 0, "active")), (a, before)
    if outsider:
        who, body = others.steam(0), _team(s, rep, token="120000")
        body["reported_by_steam_id"] = who
        body["hmac_signature"] = R._sig("%s:3:1:true:%s:%s:1:%s" % (
            ":".join(s.steam(i) for i in range(4)), who, body["photon_room_id"], s.sid))
        want = 400, {"detail": "Reporter must be one of the four participants"}
    else:
        body = _team(s, rep, token="120000", sid=others.sid)
        want = 403, {"detail": "Report players must be exactly the series roster"}
    b = await _post("team", body)
    assert b == want, (outsider, b)
    assert (await _state(env, "team", s), await _state(env, "team", others)) == before, (outsider, b)


@pytest.mark.parametrize("outsider", [False, True], ids=["another_series", "another_reporter"])
def test_a_2v2_report_that_is_not_the_named_series_own_gets_no_stored_game(monkeypatch, outsider):
    _run(monkeypatch, another_four, outsider)


async def two_series_at_once(env, mode, one_key=False):
    """Two seats report one game at the same moment, one under the sitting's
    series and one under its continuation, with other seats listed first and
    another total, so that no unique key can meet. The first is held on a
    players row after it looked for the game; the second must wait for it.
    With `one_key` both list the game alike, and the caller has taken the
    room's lock away: the second looked before the game was on record too, and
    its INSERT meets the unique key."""
    s = await hold_test.seed_series(env.conn, mode, flag=False)
    nxt = await _another_series(env, mode, s)
    a, b = _lowest_first(s)[:2]
    other = {} if one_key else {"score": (3, 0), "order": (1, 0, 2, 3) if mode == "team" else (1, 0, 2)}
    gate = min((s.pid(i) for i in range(len(s.seats))), key=str)

    async def waiting(n, tasks):
        for _ in range(100):
            got = await env.conn.fetchval(
                "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                " AND pid <> pg_backend_pid() AND wait_event_type = 'Lock'")
            if got >= n:
                return
            assert not any(t.done() for t in tasks), ("a report did not wait", mode, [t.done() for t in tasks])
            await asyncio.sleep(0.1)
        raise RuntimeError("the reports never met their locks")

    async with env.sm() as holder:
        await holder.execute(main.text("SELECT 1 FROM players WHERE id = :p FOR NO KEY UPDATE"), {"p": gate})
        tasks = [asyncio.ensure_future(_post(mode, _report(mode, s, a, token="120000")))]
        try:
            await waiting(1, tasks)
            tasks.append(asyncio.ensure_future(
                _post(mode, _report(mode, s, b, token="120000", sid=nxt, **other))))
            await waiting(2, tasks)
        finally:
            await holder.rollback()
            answers = await asyncio.wait_for(asyncio.gather(*tasks), 60)
    one, two = await _state(env, mode, s), await _state(env, mode, s, nxt)
    assert ([x[0] for x in answers], one[0] + two[0], two[:4]) == ([200, 200], 1, (0, 0, 0, "active")), \
        (mode, answers, one, two)
    # the second is answered with the stored game and the series it stands in, not the one its report named
    stored = await env.conn.fetchval("SELECT id FROM %s_matches WHERE series_id = $1" % mode, s.sid)
    score = "1-0" if b in ((0, 1) if mode == "team" else (0,)) else "0-1"
    got = answers[1][1]
    assert (one[:4], got["match_id"], got["series_id"], got["series_status"], got["series_score"]) == \
        ((1, 1, 0, "active"), str(stored), str(s.sid), "active", score), (mode, answers, one)


@pytest.mark.parametrize("mode", MODES)
def test_two_seats_at_once_under_two_series_record_one_game(monkeypatch, mode):
    _run(monkeypatch, two_series_at_once, mode)


@pytest.mark.parametrize("mode", MODES)
def test_two_seats_at_once_under_two_series_meet_the_unique_key(monkeypatch, mode):
    """Without the room's lock the unique key alone is left: one game, and no 500 for the second report."""
    _no_room_lock(monkeypatch)
    _run(monkeypatch, two_series_at_once, mode, True)


# -- the unique keys, as the backstop --------------------------------------------------

def _blind_lookup(rule=game_identity):
    """recorded_game as it answers when the row is not visible yet: it finds a
    game only after the unique key was met."""
    async def look(db, mode, report, ids, *, at_key=False, **asked):
        return (await rule.recorded_game(db, mode, report, ids, at_key=True, **asked)) if at_key else None
    return types.SimpleNamespace(**{**vars(rule), "recorded_game": look})


async def the_key_is_met(env, mode, flag):
    """The repeat of a recorded game reaches the INSERT: 200, the stored game,
    nothing kept -- directly and inside a report window, where it names the
    next game: the very report sent again is of its own game."""
    s = await hold_test.seed_series(env.conn, mode, flag=flag)
    seat = _lowest_first(s)[0]
    g = (await hold_test.game_start(env, s, seat))["game_id"] if flag else None
    a = await _post(mode, _report(mode, s, seat, token="120000", g=g))
    await _expire(env, s)
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, a, one)
    if flag:
        g = (await hold_test.game_start(env, s, seat, prev=g))["game_id"]
        await hold_test.beat(env, s, seat)     # the elected fighter: its report settles at its receipt
    saved = main._game_identity
    main._game_identity = _blind_lookup(saved)
    try:
        b = await _post(mode, _report(mode, s, seat, token="120000", g=g))
    finally:
        main._game_identity = saved
    stored = await env.conn.fetchval("SELECT id FROM %s WHERE series_id = $1"
                                     % ("team_matches" if mode == "team" else "ovt_matches"), s.sid)
    assert b[0] == 200, (mode, b)
    assert (b[1]["match_id"], await _state(env, mode, s)) == (str(stored), one), (mode, b, one)
    if flag:
        assert await _filed(env, s, g, seat) is None, "game two's slot of this seat is not spent"


@pytest.mark.parametrize("flag", [False, True], ids=["direct", "window"])
@pytest.mark.parametrize("mode", MODES)
def test_a_report_that_meets_the_unique_key_is_answered_as_recorded(monkeypatch, mode, flag):
    _run(monkeypatch, the_key_is_met, mode, flag)


async def another_rule_is_met(env, flag):
    """The INSERT of a 1v2 game that is on no record meets another rule of the
    table, here a second unique key that a game of three other players took:
    503, nothing written, and one line that names the rule and no player. With
    the rule gone, the same report records its game."""
    other = await hold_test.seed_series(env.conn, "ovt", flag=False)
    a = await _post("ovt", _ovt(other, _lowest_first(other)[0], token="110000"))
    assert a[0] == 200, a
    s = await hold_test.seed_series(env.conn, "ovt", flag=flag)
    seat = _lowest_first(s)[0]
    g = (await hold_test.game_start(env, s, seat))["game_id"] if flag else None
    body = _ovt(s, seat, token="120000", g=g)
    before, lines = await _state(env, "ovt", s), []
    if flag:
        await hold_test.beat(env, s, seat)     # the elected fighter: its report settles at its receipt
    await env.conn.execute("ALTER TABLE ovt_matches ADD CONSTRAINT not_the_games_key UNIQUE (is_ranked)")
    main.print = lambda *words, **_: lines.append(" ".join(map(str, words)))
    try:
        b = await _post("ovt", body)
    finally:
        del main.print
        await env.conn.execute("ALTER TABLE ovt_matches DROP CONSTRAINT not_the_games_key")
    assert (b, await _state(env, "ovt", s)) == ((503, {"detail": "report_window_retry"}), before), (flag, b, before)
    if flag:
        assert await _filed(env, s, g, seat) is None, "this seat's slot of the game is not spent"
    named = [line for line in lines if "constraint=not_the_games_key sqlstate=23505" in line]
    assert len(named) == 1 and not any(s.steam(i) in named[0] or str(s.pid(i)) in named[0] for i in range(3)), lines
    if flag:
        await hold_test.beat(env, s, seat)
    c = await _post("ovt", body)
    assert (c[0], (await _state(env, "ovt", s))[:4]) == (200, (1, 1, 0, "active")), (flag, c)


@pytest.mark.parametrize("flag", [False, True], ids=["direct", "window"])
def test_a_1v2_insert_that_meets_another_rule_is_no_recorded_game(monkeypatch, flag):
    _run(monkeypatch, another_rule_is_met, flag)


# -- 5. one 1v1 game under two keys ------------------------------------------------------

async def pair(env, first, second, want="one"):
    """Two reports of one pair; each is a function of (a, b, room, a start)
    where a is the player who won 5-1 in the first."""
    (pa, a), (pb, b) = await hold_test.seed_players(env.conn, 2)
    await env.conn.execute("UPDATE players SET ranked_enabled = TRUE WHERE id = ANY($1::uuid[])", [pa, pb])
    room = "ranked_gi_" + a[-6:]
    at = await env.conn.fetchval("SELECT date_trunc('second', clock_timestamp()) - interval '2 days'")
    x = await _post("1v1", first(a, b, room, at))

    async def read():
        n = await env.conn.fetchval("SELECT count(*) FROM matches WHERE player1_id = ANY($1::uuid[])", [pa, pb])
        w = await env.conn.fetch("SELECT CASE WHEN player1_id = $1 THEN p1_series_wins ELSE p2_series_wins END a,"
                                 " CASE WHEN player1_id = $1 THEN p2_series_wins ELSE p1_series_wins END b, status"
                                 " FROM ranked_series WHERE player1_id = ANY($2::uuid[])", pa, [pa, pb])
        # What a game pays beside the series win: XP, gold and its ledger lines.
        paid = await env.conn.fetchrow(
            "SELECT sum(total_xp), sum(gold_earned), (SELECT count(*) FROM gold_transactions"
            " WHERE player_id = ANY($1::uuid[])) FROM players WHERE id = ANY($1::uuid[])", [pa, pb])
        return (n, [tuple(r) for r in w], *map(int, paid))
    one = await read()
    assert one[:2] == (1, [(1, 0, "active")]) and min(one[2:]) > 0, (x, one)
    y = await _post("1v1", second(a, b, room, at))
    two = await read()
    if want == "one":
        assert (y[0], y[1]["match_id"], y[1]["series_status"], y[1]["winner_steam_id"], two) == \
            (200, x[1]["match_id"], "duplicate", a, one), (y, one, two)
    else:
        assert y[0] == 200 and two[:2] == (2, [(2, 0, "completed")]), (y, one, two)


def _r(token, total):
    return "_%s_r%d" % (token, total)


def _published(a, b, room, at):
    return _solo(a, b, a, room + _r("120000", 6), (5, 1))


def _clock(at):
    return at.strftime("%H%M%S")


def _own_clock(a, b, room, at):
    return _solo(a, b, a, room + _r(_clock(at), 6), (5, 1), at=at)


def _listed_the_other_way(a, b, room, at):
    return _solo(b, a, a, room + _r("120000", 6), (1, 5))


def _from_the_other_seat(a, b, room, at):
    """The loser's own report: it lists itself first."""
    return _solo(b, a, b, room + _r("120000", 6), (1, 5))


def _another_total(a, b, room, at):
    return _solo(a, b, a, room + _r("120000", 5), (5, 0))


def _other_seat_2_s_later(a, b, room, at):
    at += timedelta(seconds=2)
    return _solo(a, b, b, room + _r(_clock(at), 6), (5, 1), at=at)


def _next_day(a, b, room, at):
    return _solo(a, b, a, room + _r(_clock(at), 5), (5, 0), at=at + timedelta(days=1))


def _published_at(token):
    """A published number that is not the start it is sent with."""
    def report(a, b, room, at):
        at += timedelta(seconds=int(token[-1]))
        assert token != _clock(at)
        return _solo(a, b, a if token[-1] == "0" else b, room + _r(token, 6), (5, 1), at=at)
    return report


def _drawn(after, total):
    """A report under the published number 777777, `after` seconds on."""
    def report(a, b, room, at):
        return _solo(a, b, a, room + _r("777777", total), (5, total - 5), at=at + timedelta(seconds=after))
    return report


def test_a_published_token_drawn_again_is_another_1v1_game(monkeypatch):
    _run(monkeypatch, pair, _drawn(0, 6), _drawn(600, 5), "two")


def test_a_published_token_and_the_other_seats_clock_are_one_1v1_game(monkeypatch):
    _run(monkeypatch, pair, _drawn(0, 6), _other_seat_2_s_later)


def _number_that_is_a_later_clock(a, b, room, at):
    """Game one under a published number that is the time of the day 30 minutes after its start."""
    return _solo(a, b, a, room + _r(_clock(at + timedelta(minutes=30)), 6), (5, 1), at=at)


def _game_two_at_that_clock(a, b, room, at):
    """Game two from the other seat, with no published number: its digits are its own start, 30 minutes on."""
    at += timedelta(minutes=30)
    return _solo(a, b, b, room + _r(_clock(at), 5), (5, 0), at=at)


def test_a_published_number_that_is_a_later_games_clock_is_another_1v1_game(monkeypatch):
    _run(monkeypatch, pair, _number_that_is_a_later_clock, _game_two_at_that_clock, "two")


@pytest.mark.parametrize("second", [_listed_the_other_way, _another_total, _from_the_other_seat],
                         ids=["other_way_round", "other_total", "other_seat_mirrored"])
def test_gi5_one_token_is_one_1v1_game(monkeypatch, second):
    _run(monkeypatch, pair, _published, second)


def test_gi5b_both_seats_filing_under_their_own_clocks_report_one_1v1_game(monkeypatch):
    _run(monkeypatch, pair, _own_clock, _other_seat_2_s_later)


def test_two_published_tokens_are_two_1v1_games(monkeypatch):
    """Two seats, starts 1 s apart, two different published numbers."""
    _run(monkeypatch, pair, _published_at("999990"), _published_at("999981"), "two")


def test_the_same_token_on_another_day_is_another_1v1_game(monkeypatch):
    _run(monkeypatch, pair, _own_clock, _next_day, "two")


def test_gi5_control_a_1v1_rematch_in_the_same_room_is_a_second_game(monkeypatch):
    _run(monkeypatch, pair, _published,
         lambda a, b, room, at: _solo(a, b, a, room + _r("777777", 6), (5, 1)), "two")


# -- 6. the series counters follow the winners, not the listing -------------------------

async def listed_second_in_game_two(env):
    s = await hold_test.seed_series(env.conn, "team", flag=False)
    rep = _lowest_first(s)[0]
    a = await _post("team", _team(s, rep, token="120000"))
    one = await _state(env, "team", s)
    assert one[:4] == (1, 1, 0, "active"), (a, one)
    b = await _post("team", _team(s, rep, token="120400", score=(1, 3), order=(2, 3, 0, 1)))
    two = await _state(env, "team", s)
    assert two[:4] == (2, 2, 0, "completed"), (b, one, two)
    return s, rep, b


async def _bet_on_each_pair(env, s):
    """One bettor on each of the two pairs as the series row stores them."""
    for side, (bettor, _) in enumerate(await hold_test.seed_players(env.conn, 2), 1):
        await env.conn.execute("INSERT INTO team_bets (player_id, team_series_id, amount, odds_multiplier,"
                               " bet_on_team) VALUES ($1, $2, 100, 2.0, $3)", bettor, s.sid, side)


async def the_deciding_game(env, swapped=False):
    """1-1, then the stored first pair wins game three listed second. A bet on
    that pair is won, one on the other is lost. The stored second pair won game
    two: listed second, or (`swapped`) listed first, as winner_team 1."""
    s = await hold_test.seed_series(env.conn, "team", flag=False)
    rep = _lowest_first(s)[0]
    await _post("team", _team(s, rep, token="120000"))
    listed = {"score": (3, 1), "order": (2, 3, 0, 1)} if swapped else {"score": (1, 3)}
    b = await _post("team", _team(s, rep, token="120400", **listed))
    two = await _state(env, "team", s)
    assert two[:4] == (2, 1, 1, "active"), (b, two)
    await _bet_on_each_pair(env, s)
    c = await _post("team", _team(s, rep, token="120800", score=(1, 3), order=(2, 3, 0, 1)))
    row = await env.conn.fetchrow("SELECT status, winner_team FROM team_series WHERE id = $1", s.sid)
    up = await env.conn.fetch("SELECT player_id FROM glicko_ratings_2v2 WHERE rating > 1500"
                              " AND player_id = ANY($1::uuid[])", [s.pid(i) for i in range(4)])
    rated = sorted(i for i in range(4) if s.pid(i) in {r["player_id"] for r in up})
    bets = [r["settlement_kind"] for r in await env.conn.fetch(
        "SELECT settlement_kind FROM team_bets WHERE team_series_id = $1 ORDER BY bet_on_team", s.sid)]
    assert (row["status"], row["winner_team"], rated, bets) == ("completed", 1, [0, 1], ["won", "lost"]), \
        (c, tuple(row), rated, bets)


# Every row that a 2v2 report writes, and its players' XP and gold.
_FOUR = "(t.t1a_id, t.t1b_id, t.t2a_id, t.t2b_id)"
_WRITTEN = (
    "SELECT t::text FROM team_series t WHERE t.id = $1",
    "SELECT m::text FROM team_matches m WHERE m.series_id = $1",
    "SELECT b::text FROM team_bets b WHERE b.team_series_id = $1 ORDER BY b.id",
    "SELECT r::text FROM glicko_ratings_2v2 r JOIN team_series t ON r.player_id IN " + _FOUR
    + " WHERE t.id = $1 ORDER BY r.player_id",
    "SELECT p.id, p.total_xp, p.gold_earned, p.gold_spent FROM players p JOIN team_series t ON p.id IN " + _FOUR
    + " WHERE t.id = $1 ORDER BY p.id")


async def mixed_pairs(env, first):
    """A report whose teams mix the two stored pairs, as the `first` game of a
    series or as its second: refused by name, and no row moves. The true report
    of that game is recorded after it."""
    async def written():
        return [[tuple(r) for r in await env.conn.fetch(sql, s.sid)] for sql in _WRITTEN]
    s = await hold_test.seed_series(env.conn, "team", flag=False)
    rep = _lowest_first(s)[0]
    await _bet_on_each_pair(env, s)
    if not first:
        await _post("team", _team(s, rep, token="120000"))
    before = await written()
    assert (len(before[1]), len(before[2]), len(before[4])) == (0 if first else 1, 2, 4), before
    a = await _post("team", _team(s, rep, token="120400", order=(0, 2, 1, 3)))
    assert (a[0], a[1].get("detail")) == (400, "Report team split does not match the series partition"), a
    assert await written() == before, "the refused report moved a row"
    b = await _post("team", _team(s, rep, token="120400"))
    after = await _state(env, "team", s)
    assert (b[0], after[:4]) == (200, (1, 1, 0, "active") if first else (2, 2, 0, "completed")), (b, after)


async def the_reporters_own_labels(env):
    """The answer of a swapped game names the winner, the score and the four
    ratings in the order the reporter listed them."""
    s, rep, b = await listed_second_in_game_two(env)
    got = b[1]
    ratings = dict(await env.conn.fetch("SELECT player_id, rating FROM glicko_ratings_2v2"
                                        " WHERE player_id = ANY($1::uuid[])", [s.pid(i) for i in range(4)]))
    want = [round(ratings[s.pid(i)], 1) for i in (2, 3, 0, 1)]
    assert (got["winner_team"], got["series_score"],
            [got["new_%s_rating" % k] for k in ("t1a", "t1b", "t2a", "t2b")]) == \
        (2, "2-0" if rep in (0, 1) else "0-2", want), (rep, got, want)
    assert want[0] < 1500 < want[2], want


def test_gi6_a_team_listed_second_in_game_two_keeps_its_series_lead(monkeypatch):
    _run(monkeypatch, listed_second_in_game_two)


def test_gi6b_the_deciding_game_names_the_pair_that_won_it(monkeypatch):
    _run(monkeypatch, the_deciding_game)


def test_gi6c_a_swapped_game_two_counts_for_the_pair_that_won_it(monkeypatch):
    _run(monkeypatch, the_deciding_game, True)


@pytest.mark.parametrize("first", [True, False], ids=["first_game", "second_game"])
def test_gi6d_a_report_that_mixes_the_pairs_records_nothing(monkeypatch, first):
    _run(monkeypatch, mixed_pairs, first)


def test_gi6_the_answer_is_in_the_reporters_own_labels(monkeypatch):
    _run(monkeypatch, the_reporters_own_labels)


def test_a_turned_report_moves_every_team_field():
    """Every t1*/t2* field of the report trades places, the point events (team
    1's total on the left) are written the other way round, twice is the
    report itself, and nothing else but winner_team changes."""
    import schemas
    fields = schemas.TeamMatchReport.model_fields
    sided = {f for f in fields if f[:2] in ("t1", "t2")}
    assert {f[2:] for f in sided if f[:2] == "t1"} == {f[2:] for f in sided if f[:2] == "t2"}
    people = {k: schemas.PlayerMatchData(steam_id=k, display_name=k) for k in ("t1a", "t1b", "t2a", "t2b")}
    tele = {k + "_telemetry": schemas.TeamPlayerTelemetry(keys_pressed=i) for i, k in enumerate(people)}
    counts = {f: i % 5 for i, f in enumerate(sorted(sided - set(people) - set(tele)))}
    rep = schemas.TeamMatchReport(series_id="s", winner_team=1, reported_by_steam_id="t1a",
                                  point_timeline="1:0,1:1,2:1", point_times="10,20,30",
                                  **people, **tele, **counts)
    turned = main._team_turned(rep)
    apart = {"winner_team": 2, "point_timeline": "0:1,1:1,1:2"}
    for f in fields:
        want = getattr(rep, main._team_sides_swapped(f)) if f in sided else getattr(rep, f)
        assert getattr(turned, f) == apart.get(f, want), f
    assert main._team_turned(turned) == rep
    answer = schemas.TeamMatchResponse
    assert {f for f in answer.model_fields if main._team_sides_swapped(f) != f} == \
        {"new_%s_rating" % k for k in people}


async def teammates_reversed(env):
    s = await hold_test.seed_series(env.conn, "team", flag=False)
    rep = _lowest_first(s)[0]
    await _post("team", _team(s, rep, token="120000"))
    one = await _state(env, "team", s)
    b = await _post("team", _team(s, rep, token="120000", score=(3, 0), order=(1, 0, 2, 3)))
    two = await _state(env, "team", s)
    assert (b[0], two) == (200, one), (b, one, two)


def test_gi_control_one_series_two_teammates_reversed_is_one_game(monkeypatch):
    _run(monkeypatch, teammates_reversed)


# -- FFA: the game number, checked under the lobby lock, already is the identity --------

def test_ffa_one_game_number_listed_in_two_orders_is_one_game(monkeypatch):
    import test_ffa_report_journal_pg as J

    async def body(env):
        lob = await J._lobby(env, flag=False)
        rep = await env.report_req(lob, 1, J._results(lob))
        a = await env.submit(rep)
        turned = rep.model_copy(update={"players": list(reversed(rep.players)),
                                        "reported_by_steam_id": lob.sids[1]})
        b = await env.submit(turned)
        n = await env.conn.fetchval("SELECT count(*) FROM ffa_matches WHERE lobby_id = $1", lob.lid)
        m = await J._matches(env, lob)
        assert (a.status, b.status, n, len(m)) == (200, 200, 1, 1), (a.status, a.body, b.status, b.body, n)
        assert str(a.body["match_id"]) == str(b.body["match_id"]) == str(m[0]["id"]), (a.body, b.body)
    J.run_env(monkeypatch, body)


# -- a stored game answers only a report that shows it is its own ------------------------------

# All of these reports can be sent: no two clocks lie more than 96 s apart unless a case says so, and each time of
# receipt is given. Game one starts at 0 s and its first combat is at 5 s.

async def one_room_string_for_two_games(env, mode, lasted, received):
    """A seat whose clock is 59 s fast came back into game one, and another one's clock is 36 s slow: the return and
    game two's first combat are one second of the day by them. Both games have four rounds, so the two reports have one
    room string, which the record takes once. The report of game two names game two and meets game one's row at the
    unique key. It is ended, in time or late, also when game two is so short that the two clocks put the games over 60 s
    apart. A third seat's report puts game two on record, and the second seat's is answered with that."""
    s = await hold_test.seed_series(env.conn, mode)
    fast, slow, third = _lowest_first(s)[:3]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 540)
    with _received(at1 + timedelta(seconds=240)):
        x = await _post(mode, dict(_report(mode, s, fast, at=at1 + timedelta(seconds=213), g=g1), match_duration=85))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=240))
    one, first = await _state(env, mode, s), await _the_row(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, x, one)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    await _start_at(env, g2, at1 + timedelta(seconds=244))
    body = dict(_report(mode, s, slow, at=at1 + timedelta(seconds=213), score=(1, 3), g=g2), match_duration=lasted)
    for _ in range(2):
        with _received(at1 + timedelta(seconds=received)):
            await hold_test.beat(env, s, slow)     # the elected fighter: its report settles at its receipt
            y = await _post(mode, body)
        assert (_ended(y), await _state(env, mode, s), await _filed(env, s, g2, slow)) == (True, one, None), (mode, y)
        assert (y[1].get("state"), y[1].get("match_id")) == ("not_stored", None), (mode, y)
    with _received(at1 + timedelta(seconds=received + 2)):
        z = await _post(mode, dict(_report(mode, s, third, at=at1 + timedelta(seconds=249), score=(1, 3), g=g2),
                                   match_duration=lasted))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=received + 2))
    two = await _state(env, mode, s)
    assert two[:4] == (2, 1, 1, "active"), (mode, z, two)
    with _received(at1 + timedelta(seconds=received + 4)):
        y = await _post(mode, body)
    assert (y[0], y[1].get("match_id") not in (None, first), await _state(env, mode, s)) == (200, True, two), (mode, y)


@pytest.mark.parametrize("lasted, received", [(204, 454), (145, 395), (204, 523)], ids=["in_time", "short", "late"])
@pytest.mark.parametrize("mode", MODES)
def test_the_unique_key_answers_no_other_game_of_one_room_string(monkeypatch, mode, lasted, received):
    _run(monkeypatch, one_room_string_for_two_games, mode, lasted, received)


async def a_clock_set_between_two_games(env, mode, named, late):
    """One seat's clock was 59 s fast when it came back into game one, and was set right before game two: its return and
    game two's first combat are one second of the day by it, and its two reports have one room string. The report of
    game two, `late` seconds behind its game over, is ended: it names game two (`named`), or the receipts confirm two
    games over that lie 169 s apart. LIMIT: with no id and late, nothing tells it from game one's report sent again, and
    it is answered with game one."""
    s = await hold_test.seed_series(env.conn, mode)
    seat = _lowest_first(s)[0]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 560)
    with _received(at1 + timedelta(seconds=216)):
        x = await _post(mode, dict(_report(mode, s, seat, at=at1 + timedelta(seconds=239), g=g1), match_duration=35))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=216))
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, x, one)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    await _start_at(env, g2, at1 + timedelta(seconds=232))
    with _received(at1 + timedelta(seconds=443 + late)):
        y = await _post(mode, dict(_report(mode, s, seat, at=at1 + timedelta(seconds=239), score=(1, 3),
                                           g=g2 if named else None), match_duration=204))
    want = (202, None) if named or late < 60 else (200, await _the_row(env, mode, s))
    assert ((y[0], y[1].get("match_id")), await _state(env, mode, s)) == (want, one), (mode, named, late, y)


@pytest.mark.parametrize("late", [3, 100])
@pytest.mark.parametrize("named", [True, False], ids=["game_id", "no_game_id"])
@pytest.mark.parametrize("mode", MODES)
def test_a_clock_that_was_set_gives_two_games_one_room_string(monkeypatch, mode, named, late):
    _run(monkeypatch, a_clock_set_between_two_games, mode, named, late)


async def a_waiting_game_one_settles_game_two(env, mode, fast, swept):
    """A late report of game one names no game and waits in game two's window, which it settles: game one stands there
    (TWO in the table). Another seat's report of game two, in time and with its id, settles that window by its receipt,
    or comes behind the sweep that did (`swept`): it is ended, for the row under its id is of another game. That id says
    nothing of the row, because the first report only fell to it: so also when the first seat's clock is 140 s `fast`,
    and the two reports put the games over 100 s apart."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 470)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    await _start_at(env, g2, at1 + timedelta(seconds=240))
    with _received(at1 + timedelta(seconds=423)):
        x = await _post(mode, dict(_report(mode, s, a, at=at1 + timedelta(seconds=5 + fast)), match_duration=210))
    assert (x[0], await _filed(env, s, g2, a)) == (202, "journaled"), (mode, x)
    if swept:
        await _expire(env, s)
        await _came_in(env, mode, s, at1 + timedelta(seconds=454))
    for _ in range(2):
        with _received(at1 + timedelta(seconds=456)):
            y = await _post(mode, dict(_report(mode, s, b, at=at1 + timedelta(seconds=245), score=(1, 3), g=g2),
                                       match_duration=210))
        have = (await _state(env, mode, s))[:4]
        assert (_ended(y), y[1].get("match_id"), have) == (True, None, (1, 1, 0, "active")), (mode, fast, swept, y)


@pytest.mark.parametrize("swept", [False, True], ids=["its_receipt", "the_sweep"])
@pytest.mark.parametrize("fast", [0, 140])
@pytest.mark.parametrize("mode", MODES)
def test_a_window_that_another_games_report_settled_answers_none_of_its_own(monkeypatch, mode, fast, swept):
    _run(monkeypatch, a_waiting_game_one_settles_game_two, mode, fast, swept)


async def a_waiting_game_two_settles_it(env, mode):
    """The same with a first report that is of game two and names it, from a clock 96 s slow, so that its receipt
    confirms nothing. The other seat's report comes 35 s behind the game over and settles the window from the first one:
    both name the game, and it is answered with the row."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 495)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    await _start_at(env, g2, at1 + timedelta(seconds=240))
    said = []
    for seat, began, received in ((a, 245 - 96, 456), (b, 245, 490)):
        with _received(at1 + timedelta(seconds=received)):
            said.append(await _post(mode, dict(_report(mode, s, seat, at=at1 + timedelta(seconds=began), score=(1, 3),
                                                       g=g2), match_duration=210)))
    assert (said[0][0], await _filed(env, s, g2, a), (await _state(env, mode, s))[:4]) == (
        202, "settled", (1, 0, 1, "active")), (mode, said)
    assert (said[1][0], said[1][1].get("match_id")) == (200, await _the_row(env, mode, s)), (mode, said)


@pytest.mark.parametrize("mode", MODES)
def test_a_window_that_its_own_games_report_settled_answers(monkeypatch, mode):
    _run(monkeypatch, a_waiting_game_two_settles_it, mode)


async def the_window_settles_what_its_seat_sent_before(env, mode, again):
    """Game two's start was never recorded. A seat's late report of game one names no game and waits in game one's
    window. The seat's next report comes when that time is over and settles the window from the first one. Sent `again`,
    the first report is answered with its row; a report of game two is ended: the settle answered another report."""
    s = await hold_test.seed_series(env.conn, mode)
    seat = _lowest_first(s)[0]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 485)
    late, two = [dict(_report(mode, s, seat, at=at1 + timedelta(seconds=began), score=score), match_duration=210)
                 for began, score in ((5, (3, 1)), (245, (1, 3)))]
    with _received(at1 + timedelta(seconds=443)):
        x = await _post(mode, late)
    assert (x[0], await _filed(env, s, g1, seat)) == (202, "journaled"), (mode, x)
    with _received(at1 + timedelta(seconds=480)):
        y = await _post(mode, late if again else two)
    have = (await _state(env, mode, s))[:4], await _filed(env, s, g1, seat)
    assert have == ((1, 1, 0, "active"), "settled"), (mode, again, y, have)
    want = (200, await _the_row(env, mode, s)) if again else (202, None)
    assert (y[0], y[1].get("match_id"), _ended(y)) == (*want, not again), (mode, again, y)


@pytest.mark.parametrize("again", [True, False], ids=["the_same_report", "game_two"])
@pytest.mark.parametrize("mode", MODES)
def test_a_report_that_settles_a_window_hears_nothing_of_the_one_before_it(monkeypatch, mode, again):
    _run(monkeypatch, the_window_settles_what_its_seat_sent_before, mode, again)


async def the_receipt_settles_what_its_seat_sent_before(env, mode, again):
    """The same with reports that name game one: the id is left over in game two. The seat is the elected fighter when
    it sends the second one, so its receipt settles the open window at once, from the first one. The second one is of
    game two by a clock 70 s slow, and is ended; or it is of game one `again`, with another number of rounds, and is
    answered with the row."""
    s = await hold_test.seed_series(env.conn, mode)
    seat = _lowest_first(s)[0]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 465)
    first, second = [
        dict(_report(mode, s, seat, at=at1 + timedelta(seconds=began), score=score, g=g1), match_duration=210)
        for began, score in ((5, (3, 1)), (5, (3, 0)) if again else (245 - 70, (1, 3)))]
    with _received(at1 + timedelta(seconds=443)):
        x = await _post(mode, first)
    assert (x[0], await _filed(env, s, g1, seat)) == (202, "journaled"), (mode, x)
    with _received(at1 + timedelta(seconds=458)):
        await hold_test.beat(env, s, seat)
        y = await _post(mode, second)
    have = (await _state(env, mode, s))[:4], await _filed(env, s, g1, seat)
    assert have == ((1, 1, 0, "active"), "settled"), (mode, again, y, have)
    want = (200, await _the_row(env, mode, s)) if again else (202, None)
    assert (y[0], y[1].get("match_id"), _ended(y)) == (*want, not again), (mode, again, y)


@pytest.mark.parametrize("again", [True, False], ids=["game_one_again", "game_two"])
@pytest.mark.parametrize("mode", MODES)
def test_a_receipt_that_settles_an_open_window_hears_nothing_of_the_one_before_it(monkeypatch, mode, again):
    _run(monkeypatch, the_receipt_settles_what_its_seat_sent_before, mode, again)


async def a_report_is_asked_by_the_time_it_came(env, mode):
    """A report that names no game comes 58 s behind its game over and settles the window from another seat's report,
    whose clock is 20 s fast. The stored games are looked at 6 s later: the report is still in time, and is answered."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 262)
    with _received(at1 + timedelta(seconds=216)):
        x = await _post(mode, dict(_report(mode, s, a, at=at1 + timedelta(seconds=25), g=g1), match_duration=210))
    assert (x[0], await _filed(env, s, g1, a)) == (202, "journaled"), (mode, x)
    with _received(at1 + timedelta(seconds=273), looks=at1 + timedelta(seconds=279)):
        y = await _post(mode, dict(_report(mode, s, b, at=at1 + timedelta(seconds=5)), match_duration=210))
    assert (y[0], y[1].get("match_id"), (await _state(env, mode, s))[:4]) == (
        200, await _the_row(env, mode, s), (1, 1, 0, "active")), (mode, y)


@pytest.mark.parametrize("mode", MODES)
def test_a_settled_window_asks_a_report_by_its_receipt(monkeypatch, mode):
    _run(monkeypatch, a_report_is_asked_by_the_time_it_came, mode)


async def a_row_made_long_after_its_report(env, mode, left_over):
    """The window of game one was settled more than 60 s behind the report that it was settled from: the row was made
    late, the report was not, and its journal row says when it came. A report of game two that names game one, the
    `left_over` id, is in time and is ended. And a game one of 90 s, told without an id, answers another seat that names
    it, 75 s behind the game over from a clock 50 s fast."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 460)
    lasted, came, made = (210, 218, 290) if left_over else (90, 98, 165)
    with _received(at1 + timedelta(seconds=came)):
        x = await _post(mode, dict(_report(mode, s, a, at=at1 + timedelta(seconds=5), g=g1 if left_over else None),
                                   match_duration=lasted))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=made))
    one = await _state(env, mode, s)
    assert (one[:4], await _filed(env, s, g1, a)) == ((1, 1, 0, "active"), "settled"), (mode, x, one)
    began, received, score = (237, 450, (1, 3)) if left_over else (55, 170, (3, 1))
    with _received(at1 + timedelta(seconds=received)):
        y = await _post(mode, dict(_report(mode, s, b, at=at1 + timedelta(seconds=began), score=score, g=g1),
                                   match_duration=lasted))
    want = (202, None) if left_over else (200, await _the_row(env, mode, s))
    assert (y[0], y[1].get("match_id"), await _state(env, mode, s)) == (*want, one), (mode, left_over, y)


@pytest.mark.parametrize("left_over", [True, False], ids=["game_two", "game_one"])
@pytest.mark.parametrize("mode", MODES)
def test_a_stored_report_is_asked_by_the_time_it_came(monkeypatch, mode, left_over):
    _run(monkeypatch, a_row_made_long_after_its_report, mode, left_over)


async def a_report_under_a_left_over_id_sent_again(env, mode):
    """The answer to game two's start was lost, so a seat that told game one names game one in its report of game two.
    That one was filed under game two and gave it its result. Sent again, in time or late, it is answered with game two:
    it is the very report that the row was made from, whatever id it has."""
    s, g1, at, low = await _game_one_by(env, mode, lambda s: _lowest_first(s)[0], ago=1000)
    first = await _the_row(env, mode, s)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    await _start_at(env, g2, at + timedelta(seconds=320))
    body = _report(mode, s, low, at=at + timedelta(seconds=325), score=(1, 3), g=g1)
    with _received(at + timedelta(seconds=628)):
        x = await _post(mode, body)
    assert (x[0], await _filed(env, s, g2, low)) == (202, "journaled"), (mode, x)
    await _expire(env, s)
    await _came_in(env, mode, s, at + timedelta(seconds=628))
    two = await _state(env, mode, s)
    assert (two[:4], await _filed(env, s, g2, low)) == ((2, 1, 1, "active"), "settled"), (mode, x, two)
    for received in (640, 800):
        with _received(at + timedelta(seconds=received)):
            y = await _post(mode, body)
        assert (y[0], y[1].get("match_id") not in (None, first), await _state(env, mode, s)) == (200, True, two), (
            mode, received, y)


@pytest.mark.parametrize("mode", MODES)
def test_the_report_that_a_row_was_made_from_is_answered_with_it(monkeypatch, mode):
    _run(monkeypatch, a_report_under_a_left_over_id_sent_again, mode)


async def a_wrong_clock_names_its_game(env, mode, behind):
    """A seat's clock is 600 s slow, so no receipt confirms its report of game one, which names game one. It comes
    `behind` seconds behind the game over, and is answered with that game up to 102 s behind its start on record and its
    length: no later game can be over then. LIMIT: later, a game two that still names game one looks the same."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 330)
    with _received(at1 + timedelta(seconds=218)):
        x = await _post(mode, dict(_report(mode, s, a, at=at1 + timedelta(seconds=5), g=g1), match_duration=210))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=218))
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, x, one)
    with _received(at1 + timedelta(seconds=215 + behind)):
        y = await _post(mode, dict(_report(mode, s, b, at=at1 + timedelta(seconds=5 - 600), g=g1), match_duration=210))
    want = (200, await _the_row(env, mode, s)) if behind <= 97 else (202, None)     # its first combat is at 5 s
    assert (y[0], y[1].get("match_id"), await _state(env, mode, s)) == (*want, one), (mode, behind, y)


@pytest.mark.parametrize("behind", [4, 97, 98])
@pytest.mark.parametrize("mode", MODES)
def test_a_wrong_clock_does_not_part_a_seat_from_the_game_it_names(monkeypatch, mode, behind):
    _run(monkeypatch, a_wrong_clock_names_its_game, mode, behind)


async def a_tellers_wrong_clock(env, mode, teller, other):
    """Game one is told in time by a seat whose clock is `teller` seconds off, and then by another one, `other` seconds
    off: both name it, and the second is answered with it, for by the server's clock no later game can be over. Game two
    under game one's id, the left-over one, is ended: in time from a clock 120 s fast, and 100 s late from a right one.
    Then the games over that the reports say, and the server's clock, both lie more than 102 s behind game one."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 565)
    with _received(at1 + timedelta(seconds=217)):
        x = await _post(mode, dict(_report(mode, s, a, at=at1 + timedelta(seconds=5 + teller), g=g1),
                                   match_duration=210))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=217))
    one, first = await _state(env, mode, s), await _the_row(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, teller, x, one)
    await _start_at(env, (await hold_test.game_start(env, s, 0, prev=g1))["game_id"], at1 + timedelta(seconds=240))
    said = []
    for received, began, score in ((219, 5 + other, (3, 1)), (458, 245 + 120, (1, 3)), (558, 245, (1, 3))):
        with _received(at1 + timedelta(seconds=received)):
            y = await _post(mode, dict(_report(mode, s, b, at=at1 + timedelta(seconds=began), score=score, g=g1),
                                       match_duration=210))
        said.append((y[0], y[1].get("match_id")))
        assert await _state(env, mode, s) == one, (mode, teller, other, received, y)
    assert said == [(200, first), (202, None), (202, None)], (mode, teller, other, said)


@pytest.mark.parametrize("teller, other", [(-110, 0), (110, 0), (0, -120), (0, 120)])
@pytest.mark.parametrize("mode", MODES)
def test_one_wrong_clock_keeps_no_seat_from_the_game_it_names(monkeypatch, mode, teller, other):
    _run(monkeypatch, a_tellers_wrong_clock, mode, teller, other)


async def a_later_end_by_the_servers_clock(env, mode, teller, other, picks, back):
    """The same where game one's start on record lies far from the length that its first report names: first `picks` of
    98 s, or a teller who came `back` for the last 40 s only. The second report names game one and comes 4 s behind the
    game over, from clocks over 102 s apart. NAMED LIMITS: with first picks of 99 s, or behind a return, that is more
    than 102 s behind the start and the length, a later game could be over by then, and the report is ended."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 330)
    over = picks + 210
    with _received(at1 + timedelta(seconds=over + 2)):
        x = await _post(mode, dict(_report(mode, s, a, at=at1 + timedelta(seconds=over - (back or 210) + teller), g=g1),
                                   match_duration=back or 210))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=over + 2))
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, x, one)
    with _received(at1 + timedelta(seconds=over + 4)):
        y = await _post(mode, dict(_report(mode, s, b, at=at1 + timedelta(seconds=picks + other), g=g1),
                                   match_duration=210))
    want = (200, await _the_row(env, mode, s)) if picks == 98 else (202, None)
    assert (y[0], y[1].get("match_id"), await _state(env, mode, s)) == (*want, one), (mode, teller, other, picks, y)


@pytest.mark.parametrize("teller, other, picks, back", [(-110, 0, 98, None), (-110, 0, 99, None), (0, 120, 5, 40)],
                         ids=["98_s", "99_s", "a_return"])
@pytest.mark.parametrize("mode", MODES)
def test_named_limits_a_wrong_clock_and_long_picks_or_a_return(monkeypatch, mode, teller, other, picks, back):
    _run(monkeypatch, a_later_end_by_the_servers_clock, mode, teller, other, picks, back)


async def one_report_under_two_ids(env, mode, received, longer=0):
    """Nobody has told game one. Two seats report game two, their clocks agree to the second, and so their reports have
    one room string and one length. The first names game two and gives it its result. The other one names game one: the
    answer to game two's start did not reach that seat. It settles game one's window by its receipt, meets game two's
    row at the unique key and is answered with that, in time or late. A NAMED LIMIT: when its length is a second
    `longer`, the two reports are taken for two games, and it is ended though its game is on record."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 565)
    g2 = (await hold_test.game_start(env, s, 0, prev=g1))["game_id"]
    await _start_at(env, g2, at1 + timedelta(seconds=240))
    body = {seat: dict(_report(mode, s, seat, at=at1 + timedelta(seconds=245), score=(1, 3), g=g), match_duration=n)
            for seat, g, n in ((a, g2, 210), (b, g1, 210 + longer))}
    with _received(at1 + timedelta(seconds=457)):
        x = await _post(mode, body[a])
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=457))
    two = await _state(env, mode, s)
    assert (two[:4], await _filed(env, s, g2, a)) == ((1, 0, 1, "active"), "settled"), (mode, x, two)
    with _received(at1 + timedelta(seconds=received)):
        await hold_test.beat(env, s, b)
        y = await _post(mode, body[b])
    want = (202, None) if longer else (200, await _the_row(env, mode, s))
    assert (y[0], y[1].get("match_id"), await _state(env, mode, s), await _filed(env, s, g1, b)) == (
        *want, two, None), (mode, received, longer, y)


@pytest.mark.parametrize("received", [459, 560], ids=["in_time", "late"])
@pytest.mark.parametrize("mode", MODES)
def test_one_room_string_and_length_is_one_game_whatever_id_it_names(monkeypatch, mode, received):
    _run(monkeypatch, one_report_under_two_ids, mode, received)


@pytest.mark.parametrize("received", [459, 560], ids=["in_time", "late"])
@pytest.mark.parametrize("mode", MODES)
def test_a_named_limit_one_room_string_two_ids_and_lengths_a_second_apart(monkeypatch, mode, received):
    _run(monkeypatch, one_report_under_two_ids, mode, received, 1)


async def a_left_over_id_behind_a_fast_clock(env, mode):
    """Game one is told by a clock 58 s fast. A game two of 135 s is told under game one's id by a clock 250 s slow.
    That report comes 101 s behind the game over that the first clock says, but 164 s behind game one's start and
    length by the server's clock: a later game can be over then, and it is ended."""
    s = await hold_test.seed_series(env.conn, mode)
    a, b = _lowest_first(s)[:2]
    g1 = (await hold_test.game_start(env, s, 0))["game_id"]
    at1 = await _started(env, g1, 380)
    with _received(at1 + timedelta(seconds=217)):
        x = await _post(mode, dict(_report(mode, s, a, at=at1 + timedelta(seconds=5 + 58), g=g1), match_duration=210))
    await _expire(env, s)
    await _came_in(env, mode, s, at1 + timedelta(seconds=217))
    one = await _state(env, mode, s)
    assert one[:4] == (1, 1, 0, "active"), (mode, x, one)
    with _received(at1 + timedelta(seconds=374)):
        y = await _post(mode, dict(_report(mode, s, b, at=at1 + timedelta(seconds=237 - 250), score=(1, 3), g=g1),
                                   match_duration=135))
    assert (_ended(y), y[1].get("match_id"), await _state(env, mode, s)) == (True, None, one), (mode, y)


@pytest.mark.parametrize("mode", MODES)
def test_a_fast_clock_makes_no_later_game_one_that_it_told(monkeypatch, mode):
    _run(monkeypatch, a_left_over_id_behind_a_fast_clock, mode)


# -- the mutants -----------------------------------------------------------------------

def _run(monkeypatch, case, *args):
    async def inside(env):
        R._mount(env, monkeypatch)
        await case(env, *args)
    hold_test.run_env(monkeypatch, inside, prefix="gi")


def _rule(old, new):
    """A mutant of the pure module, reached through main's one name for it."""
    return lambda patch: patch.setattr(main, "_game_identity", rules.mutated(old, new))


def _two_rules(first, second):
    """A mutant of the pure module with two texts changed."""
    def apply(patch):
        assert rules.SRC.count(first[0]) == 1, ("the mutated text moved", first[0])
        patch.setattr(main, "_game_identity", rules.mutated(*second, src=rules.SRC.replace(*first)))
    return apply


def _rule_named(name):
    old, new, _red = rules.MUTANTS[name]
    return _rule(old, new)


def _core(fn, old, new):
    """A mutant of one function of main. It reads main's own names, so a case
    that patches one of them reaches the mutant too."""
    def apply(patch):
        src = textwrap.dedent(inspect.getsource(getattr(main, fn)))
        assert src.count(old) == 1, ("the mutated text moved", fn, src.count(old), old[:80])
        ns = {}
        exec(compile(src.replace(old, new), "<mutant>", "exec"), main.__dict__, ns)
        patch.setattr(main, fn, ns[fn])
    return apply


def _window_core(old, new):
    """A mutant of the settle driver of a room's window."""
    def apply(patch):
        mod, ns = main._mrw_mod(), {}
        src = inspect.getsource(mod._receive)
        assert src.count(old) == 1, ("the mutated text moved", src.count(old), old[:80])
        exec(compile(src.replace(old, new), "<mutant>", "exec"), mod.__dict__, ns)
        patch.setattr(mod, "_receive", ns["_receive"])
    return apply


_TEAM_SET = """           AND ARRAY[t1a_id, t1b_id, t2a_id, t2b_id] @> CAST(:who AS uuid[])
           AND ARRAY[t1a_id, t1b_id, t2a_id, t2b_id] <@ CAST(:who AS uuid[])
"""
_PAIR_SET = "WHERE player1_id = ANY(CAST(:who AS uuid[])) AND player2_id = ANY(CAST(:who AS uuid[]))"
_TEAM_ASKS = "    _on_record = await _game_identity.recorded_game(db, \"team\", report, _ids_by_steam, game=_named,"
_listed_teams = _core("_settle_team_report", _TEAM_ASKS,
                      "    _ids_by_steam = {p.steam_id: _ids_by_steam[p.steam_id]\n"
                      "                     for p in (report.t1a, report.t1b, report.t2a, report.t2b)}\n" + _TEAM_ASKS)


def _in_listed_order(patch):
    """The four compared slot by slot, as the report lists them."""
    _rule(_TEAM_SET, "           AND ARRAY[t1a_id, t1b_id, t2a_id, t2b_id] = CAST(:who AS uuid[])\n")(patch)
    _listed_teams(patch)


_ONE_SERIES_OLD = """         WHERE (photon_room_id = ANY(CAST(:rooms AS varchar[]))
                OR series_id = CAST(:sid AS uuid)
                OR series_id = ANY(ARRAY(SELECT s.id FROM team_series s
                                          WHERE s.photon_room_id = CAST(:room AS varchar))))
"""
_no_room_lock = _core("_report_room_lock", '"SELECT pg_advisory_xact_lock(CAST(:cls AS integer), ',
                      '"SELECT (CAST(:cls AS integer), ')


def _key_met_in_the_named_series(mode):
    """No lock of the room, and the look-up asks for the room in the report's own series, as it did before."""
    look = _rule(_ONE_SERIES_OLD.replace("team_series", "%s_series" % mode),
                 "         WHERE photon_room_id = ANY(CAST(:rooms AS varchar[])) AND series_id = CAST(:sid AS uuid)\n")
    return lambda patch: (_no_room_lock(patch), look(patch))


_NOT_ANOTHER = ("(str(r[\"game_id\"]) not in others\n                                or ends[r[\"id\"]] is not None and "
                "ends[r[\"id\"]] <= OVER_APART_S)\n            and ")
_ACTIVE = '                                        active=active)\n'
_OWN_START = '        started, near = _game_identity.latest_start(report, now) if active else (None, 0)\n'
_OVER = '        return (game is not None\n'
_SHOWN = "        active and sure and _game_identity.is_shown_of(report, now, began, after)\n"
_NOT_STORED_YET = "        and await _game_identity.recorded_game(db, mode, report, by_steam, unproven=True) is None)\n"
_FOUND = ("        found = await _game_identity.recorded_game("
          "db, mode, report, by_steam, game=its, window=True, received=now)\n")
_IS_ITS_OWN = "        if found is None or not await _game_identity.shows_its_game(db, report, found, its, now):\n"
_OWN_ROW_ONLY = _IS_ITS_OWN + """            return await _journaled_answer(db, room, g, report, no_row=not_stored)
        return await _report_window_duplicate(db, mode, series_id, report, found)
"""
_ON_RECORD = '        if not await _game_identity.shows_its_game(db, report, recorded, named, recorded["received"]):\n'
_AT_THE_KEY = "        if not await _game_identity.shows_its_game(db, report, recorded, named, now):\n"
_TURN = "    report = _team_report_in_series_order(report, series, by_steam)\n"

MUTANTS = [
    ("R1-whole-room", _rule_named("R1 compares the whole string"),
     [(two_reports, "team", False, (0, "120000", (3, 0))), (two_reports, "ovt", False, (0, "120000", (3, 0))),
      (pair, _published, _another_total)]),
    ("players-in-listed-order", _in_listed_order, [(continuation, (1, 0, 2, 3)), (teammates_reversed,)]),
    ("pair-in-listed-order", _rule(_PAIR_SET, "WHERE player1_id = CAST((CAST(:who AS text[]))[1] AS uuid)"
                                              " AND player2_id = CAST((CAST(:who AS text[]))[2] AS uuid)"),
     [(pair, _published, _listed_the_other_way)]),
    ("one-series-only", _rule(_ONE_SERIES_OLD, "         WHERE series_id = CAST(:sid AS uuid)\n"),
     [(continuation, order, flag) for order in ((1, 0, 2, 3), (0, 1, 2, 3)) for flag in (False, True)]),
    ("R2-removed", _rule_named("R2 removed"),
     [(two_reports, "team", True, (1, "120001", (3, 1))), (two_reports, "ovt", True, (1, "120001", (3, 1))),
      (pair, _own_clock, _other_seat_2_s_later)]),
    ("R2-any-reporter", _rule_named("R2 without another reporter"),
     [(two_reports, m, False, (0, "120140", (3, 1)), "two") for m in MODES]),
    ("R2-bound-90", _rule_named("R2 bound 90"), [(two_reports, m, False, (1, "120136", (3, 1))) for m in MODES]),
    ("R2-bound-300", _rule_named("R2 bound 300"),
     [(two_reports, m, False, (1, "120352", (3, 1)), "two") for m in MODES]),
    ("no-midnight-wrap", _rule_named("no midnight wrap"), [(around_midnight, m) for m in MODES]),
    ("no-day-rule", _rule_named("R1 without the day"),
     [(same_token_another_day, "team"), (same_token_another_day, "ovt"), (pair, _own_clock, _next_day, "two")]),
    ("1v1-any-two-tokens", _rule_named("1v1 takes any two tokens"),
     [(pair, _published_at("999990"), _published_at("999981"), "two")]),
    ("window-of-the-latest-game", _core("_report_window_game", _OWN_START, "        started, near = None, 0\n"),
     [(late_by_two_games, m) for m in MODES]),
    ("the-games-over-are-not-compared", _rule_named("the games over are not compared"),
     [(started_games, m, [("two none away 204 0 0 20 -", 0)]) for m in MODES]
     + [(one_game_over_two_starts, m, order) for m in MODES for order in ("first", "back")]),
    ("digits-name-no-start", _rule("    if own is not None or second is None or received is None:\n",
                                   "    if True:\n"),
     [(started_games, "ovt", [("two none result 210 0 lost 20 -", 0)])]),
    ("the-chosen-game-is-not-asked", _core("_report_window_game", "    if active and g is not None and g != reported:",
                                           "    if False:"),
     [(started_games, m, [cell]) for m in MODES for cell in (
         ("one none open 190 64 0 20 -", 120), ("two none result 210 0 lost 20 -", 0))]
     ),
    ("game-overs-are-not-compared", _rule("overs[at] is not None and abs(end - overs[at]) > NEAR_START_S", "False"),
     [(started_games, m, [("two none result 210 0 lost 20 -", 0)]) for m in MODES]),
    ("the-next-games-start-is-not-asked", _rule(
        "at + 1 < len(games) and end > starts[at + 1] + NEAR_START_S", "False"),
     [(a_game_three_with_no_row, m) for m in MODES]),
    ("a-start-row-comes-within-30-s", _rule("LATE_START_S = 55\n", "LATE_START_S = 30\n"),
     [(started_games, m, [("two none never 210 0 43 4 -", 0)]) for m in MODES]),
    ("a-game-younger-than-the-report", _rule("-starts[at] < length - LATE_START_S)\n", "False)\n"),
     [(started_games, m, [("one none open 190 64 0 20 -", 120)]) for m in MODES]),
    ("the-game-before-though-this-seat-filed-it", _core(
        "_report_window_game", "g = near if near in (None, g) or not await _over(near) else None\n", "g = near\n"),
     [(started_games, m, [("two none kept 90 0 90 20 -", 0)]) for m in MODES]),
    ("an-empty-window-takes-an-unsure-report", _core(
        "_report_window_receive", _SHOWN, _SHOWN.replace(" and sure", "")),
     [(a_game_a_day_behind_the_row, m) for m in MODES]),
    ("a-seat-filed-another-report-of-the-stored-game", _rule(_NOT_ANOTHER, ""),
     [(left_over_game_id_near_game_ones_start, m) for m in MODES]),
    ("that-is-asked-before-the-games-over", _rule(_NOT_ANOTHER, "str(r[\"game_id\"]) not in others and "),
     [(a_report_waits_in_the_window_that_game_two_settles, m) for m in MODES]),
    ("an-unsure-report-lives-on", _core("_journaled_answer", "    if row is None and no_row is not None:", "    if False:"),
     [(a_late_game_one_in_front_of_game_two, m) for m in MODES]),
    ("whatever-is-filed-tells-its-game", _rule("    if str(filed[\"named\"]) == str(game):\n", "    if True:\n"),
     [(a_late_game_one_in_game_twos_place, m, named) for m in MODES for named in (True, False)]),
    ("whatever-is-filed-speaks-against-the-latest-game", _core(
        "_seat_filed_another_game", "filed[\"state\"] == \"settled\" or _game_identity.tells_its_game(filed, game_id)", "True"),
     [(a_late_game_one_in_game_twos_place, m, False) for m in MODES]),
    ("the-row-that-gave-the-result-is-not-asked", _core(
        "_seat_filed_another_game", "filed[\"state\"] == \"settled\" or ", ""),
     [(a_late_game_one_that_settled_game_two, m) for m in MODES]),
    ("one-game-over-up-to-120-s", _rule_named("RE bound 120"), [(two_games_over_108_s_apart, m, False) for m in MODES]),
    ("one-game-over-up-to-95-s", _rule_named("RE bound 95"),
     [(started_games, m, [("one none never 190 16 0 20 -", 96)]) for m in MODES]),
    ("another-term-where-this-seat-filed-one", _rule(_NOT_ANOTHER, _NOT_ANOTHER.replace("OVER_APART_S", "NEAR_START_S")),
     [(two_games_over_108_s_apart, m, True) for m in MODES]),
    ("a-proof-speaks-against-the-named-game", _core(
        "_report_window_game", "    if active and g is not None and g != reported:", "    if active and g is not None:"),
     [(started_games, m, [("two own result 204 0 90 20 -", 0)]) for m in MODES]),
    ("a-named-game-counts-only-near-its-start", _core(
        "_named_game", "    own = started is not None ",
        "    own = started is not None and abs((_game_identity.own_start("
        "report, await _match_hold._ctx_now(db)) - started).total_seconds()) <= 120 "),
     [(a_late_game_one_behind_a_slow_clock, m) for m in MODES]),
    ("no-line-when-the-times-decide", _rule("    if by_times:\n", "    if False:\n"),
     [(one_line_when_the_times_decide, m) for m in MODES]),
    ("R3-by-times-that-prove-nothing", _core(
        "_report_window_game", "                and confirmed and await _seat", "                and await _seat"),
     [(started_games, m, [("two old mine 210 0 0 20 -", 96)]) for m in MODES]
     + [(a_left_over_id_and_a_clock_minutes_off, m) for m in MODES]),
    ("every-receipt-confirms", _rule(" - length) <= CONFIRMED_S", " - length) < 1e9"),
     [(a_clock_minutes_off, m, off, [cell]) for m in MODES for off in (-250, 250)
      for cell in ((False, 1, 1, 0), (False, 1, 0, 0))]),
    ("an-unconfirmed-start-chooses-the-game", _rule(
        "    if receipt_confirms(report, received) is False:\n", "    if False:\n"),
     [(a_clock_minutes_off, m, -250, [(False, 1, 0, 0)]) for m in MODES]),
    ("a-stored-games-unconfirmed-start-is-compared", _rule(
        "        return (not window or ", "        return (True or not window or "),
     [(a_clock_minutes_off, m, 250, [(False, 2, 1, 1)]) for m in MODES]),
    ("a-stored-games-unconfirmed-start-is-compared-in-the-2v2-core", _core(
        "_settle_team_report", _TEAM_ASKS + " window=in_window,", _TEAM_ASKS),
     [(a_clock_minutes_off, "team", 250, [(False, 2, 1, 1)])]),
    ("a-stored-games-unconfirmed-start-is-compared-in-the-1v2-core", _core(
        "_settle_ovt_report", "report, id_by_steam, game=_named, window=in_window,", "report, id_by_steam, game=_named,"),
     [(a_clock_minutes_off, "ovt", 250, [(False, 2, 1, 1)])]),
    ("a-late-report-without-an-id-goes-on", _core(
        "_report_window_receive", "    if (named is None and ", "    if (False and "),
     [(started_games, m, [("one none result 190 190 0 20 -", 96)]) for m in MODES]),
    ("a-report-on-time-is-asked-by-a-wrong-clock", _core(
        "_report_window_receive", " and _game_identity.receipt_confirms(report, now) is False\n", "\n"),
     [(a_clock_minutes_off, m, 250, [(False, 2, 1, 1)]) for m in MODES]),
    ("unconfirmed-times-answer-with-a-stored-game", _core(
        "_report_window_receive", "        return _not_journaled_answer(not_stored)\n    mrw = _mrw_mod()\n",
        "        return await _report_window_duplicate(db, mode, series_id, report, await _game_identity.recorded_game("
        "db, mode, report, by_steam, unproven=True))\n    mrw = _mrw_mod()\n"),
     [(a_clock_minutes_off, m, -250, [(False, 2, 0, 1)]) for m in MODES]),
    ("another-games-id-fills-an-empty-window", _core("_report_window_receive", _SHOWN, "        active and sure\n"),
     [(another_games_id_at_an_empty_window, m, *cell) for m in MODES
      for cell in (("untold", 40), ("two", 3), ("two", 100))]),
    ("the-id-of-the-window-is-enough", _window_core(
        "    if spent and (cls == CLASS_U or own_start is False):\n", "    if spent and cls == CLASS_U:\n"),
     [(another_games_id_at_an_empty_window, m, *cell) for m in MODES for cell in (("untold", 40), ("two", 3))]),
    ("an-empty-window-asks-no-start", _rule(
        "own is not None and own > OVER_APART_S and (other", "own is not None and (other"),
     [(another_games_id_at_an_empty_window, m, "untold", 40) for m in MODES]),
    ("an-empty-window-asks-no-next-start", _rule(" and (other is None or other <= OVER_APART_S)", ""),
     [(another_games_id_at_an_empty_window, m, "two", 3) for m in MODES]),
    ("an-empty-window-takes-any-receipt", _rule(
        rules._BEHIND_A_START, rules._BEHIND_A_START.replace("(start))", "(start), True)")),
     [(an_answer_names_the_games_own_row, m, ["one no g1 100 0 0 empty"]) for m in MODES]),
    ("an-ended-1v2-series-takes-a-game", _core(
        "_report_window_receive", _SHOWN, _SHOWN.replace("active and ", "")),
     [(another_start_in_an_ended_1v2_series, 240, 208)]
     + [(a_rematch_told_under_the_ended_series, named) for named in (True, False)]),
    ("an-empty-window-asks-no-stored-game", _core("_report_window_receive", "\n" + _NOT_STORED_YET, ")\n"),
     [(game_two_stands_under_the_id_of_game_one, m) for m in MODES]),
    ("an-empty-window-asks-a-stored-game-by-its-receipt", _core(
        "_report_window_receive", _NOT_STORED_YET, _NOT_STORED_YET.replace("unproven=", "window=")),
     [(game_two_stands_under_the_id_of_game_one, m, 90) for m in MODES]),
    ("a-report-that-waited-is-asked-by-the-settles-time", _core(
        "_report_window_settle", ", received=entry[\"received_at\"])", ")"),
     [(game_one_waits_in_game_twos_window, m) for m in MODES]),
    ("the-games-over-before-the-ids", _rule_named("R0 only where no games over are known"),
     [(a_late_game_one_behind_a_slow_clock, m) for m in MODES]),
    ("R0-removed", _rule_named("R0 removed"), [(two_named_games_with_near_clocks, m) for m in MODES]),
    ("R0-never-for-one-seat", _rule_named("R0 never for one seat"), [(one_clock_set_back, m) for m in MODES]),
    ("on-record-before-not-asked", _rule_named("on record before is not asked"),
     [(game_one_over_before_the_named_start, m, ended) for m in MODES for ended in (-20, 108)]),
    ("on-record-before-asks-no-length", _rule_named("on record before asks no length"),
     [(game_one_over_before_the_named_start, m, 108) for m in MODES]),
    ("oldest-game-first", _rule("        same.sort(key=rank)\n", "        pass\n"),
     [(c, m) for c in (the_named_games_row_first, the_nearest_start) for m in MODES]),
    ("nearest-start-before-the-named-game", _rule(
        "        return (row[\"photon_room_id\"] != whole, game is None or str(row[\"game_id\"]) != str(game),\n",
        "        return (row[\"photon_room_id\"] != whole,\n"), [(the_named_games_row_first, m) for m in MODES]),
    ("R0-not-in-the-2v2-core", _core("_settle_team_report", _TEAM_ASKS, _TEAM_ASKS.replace("game=_named", "game=None")),
     [(two_named_games_with_near_clocks, "team")]),
    ("R0-not-in-the-1v2-core", _core("_settle_ovt_report", "report, id_by_steam, game=_named, window",
                                     "report, id_by_steam, game=None, window"),
     [(two_named_games_with_near_clocks, "ovt")]),
    ("one-seat-with-the-term-of-two", _rule_named("one seat with the term of two"),
     [(pair, _drawn(0, 6), _drawn(600, 5), "two")]),
    ("no-other-time-read", _rule_named("no start named, no other time read"), [(same_token_another_day, "ovt")]),
    ("published-and-clock-are-two", _rule_named("1v1 a published and a clock token are two games"),
     [(pair, _drawn(0, 6), _other_seat_2_s_later)]),
    ("equal-digits-of-two-kinds", _rule_named("R1 for two kinds of number"),
     [(pair, _number_that_is_a_later_clock, _game_two_at_that_clock, "two")]),
    ("no-R3", _core("_report_window_game", _OVER, "        return (False and game is not None\n"),
     [(left_over_game_id, m, named, True) for m in MODES for named in (True, False)]),
    ("R3-before-the-decision", _core("_seat_filed_another_game",
                                     '    if other and filed["state"] in ("journaled", "held"):\n', "    if False:\n"),
     [(left_over_game_id_before_the_decision, m) for m in MODES]
     + [(left_over_game_id_at_an_expired_window, m) for m in MODES]),
    ("R3-into-the-expired-window", _core("_seat_filed_another_game",
                                         'raise HTTPException(503, "report_window_retry")', "return False"),
     [(left_over_game_id_at_an_expired_window, m) for m in MODES]),
    ("R3-by-the-digits-alone", _core("_seat_filed_another_game", 'filed["room"], began, reporter_id,',
                                     'filed["room"], None, reporter_id,'),
     [(left_over_game_id_on_another_day, m) for m in MODES]),
    ("R3-without-the-times-of-receipt", _core("_seat_filed_another_game",
                                              'received=filed["now"], other_ended=filed["received_at"])', ")"),
     [(left_over_game_id_on_another_day_with_no_start, True)]),
    ("named-game-of-any-mode", _core("_report_window_game", "WHERE id = CAST(:g AS uuid) AND mode = :mode\"",
                                     "WHERE id = CAST(:g AS uuid)\""),
     [(a_game_of_the_other_mode, m, True) for m in MODES]),
    ("latest-game-of-any-mode", _core("_report_window_game", "room_name = CAST(:room AS varchar) AND mode = :mode\"",
                                      "room_name = CAST(:room AS varchar)\""),
     [(a_game_of_the_other_mode, m, False) for m in MODES]),
    ("no-R3-for-the-id-in-a-finished-series", _core("_report_window_game", "        if await _over(g):\n",
                                                    "        if active and await _over(g):\n"),
     [(left_over_game_id_after_the_last_game, m) for m in MODES]),
    ("R3-in-a-finished-series", _core("_report_window_receive", _ACTIVE,
                                      "                                        active=True)\n"),
     [(left_over_game_id_of_a_finished_series, m) for m in MODES]),
    ("an-empty-window-takes-nothing", _core(
        "_report_window_receive", "                own_start=own_start)\n", "                own_start=False)\n"),
     [(the_games_own_start, m, named) for m in MODES for named in (True, False)]),
    ("an-ended-series-asks-for-the-start", _core(
        "_report_window_receive", "    own_start = ended or (\n", "    own_start = (\n"),
     [(a_game_of_an_ended_series, False)]),
    ("any-report-hears-the-first-ones-refusal", _core(
        "_report_window_receive", " and _journal_holds_report(refused.payload, report):\n", ":\n"),
     [(a_game_of_an_ended_series, named) for named in (True, False)]),
    ("a-settled-window-answers-whatever-falls-to-it", _core(
        "_report_window_receive", _OWN_ROW_ONLY,
        "        return await _report_window_duplicate(db, mode, series_id, report, room=room, game_id=g)\n"),
     [(an_answer_names_the_games_own_row, m, ["two no none 100 0 0 settled"]) for m in MODES]),
    ("a-settled-window-asks-unconfirmed-times", _core(
        "_report_window_receive", _FOUND + _IS_ITS_OWN,
        _FOUND.replace("window=True", "unproven=True") + "        if found is None:\n"),
     [(the_receipt_that_settles_the_window, m, 100) for m in MODES]),
    ("a-left-over-id-answers-up-to-120-s", _rule(
        rules._ONE_MOMENT, rules._ONE_MOMENT.replace("OVER_APART_S", "NEAR_START_S")),
     [(two_games_over_108_s_apart, m, True, True, False) for m in MODES]),
    ("a-left-over-id-is-asked-again", _core(
        "_report_window_receive", "        its = named if str(named) == str(g) else None\n", "        its = named\n"),
     [(left_over_game_id_after_the_last_game, m) for m in MODES]),
    ("an-id-answers-whatever-the-games-over-say", _core(
        "_report_window_receive", _ON_RECORD, "        if False:\n"),
     [(an_answer_names_the_games_own_row, m, ["two no g1 3 0 0 settled"]) for m in MODES]
     + [(a_waiting_game_one_settles_game_two, m, 0, True) for m in MODES]),
    ("games-over-of-any-receipt-end-a-report", _rule(
        rules._BOTH_OVER, "_game_over(report, now, now, True), _game_over(times, at, now, True)\n"),
     [(a_wrong_clock_names_its_game, m, 4) for m in MODES]),
    ("the-key-answers-whatever-meets-it", _core("_report_window_receive", _AT_THE_KEY, "        if False:\n"),
     [(one_room_string_for_two_games, m, 204, 454) for m in MODES]),
    ("a-settled-window-answers-by-its-id", _core(
        "_report_window_receive", _IS_ITS_OWN, "        if found is None:\n"),
     [(a_waiting_game_one_settles_game_two, m, 0, False) for m in MODES]),
    ("a-settled-window-asks-the-time-of-a-look", _core(
        "_report_window_receive", _FOUND, _FOUND.replace(", received=now", "")),
     [(a_report_is_asked_by_the_time_it_came, m) for m in MODES]),
    ("any-report-of-the-seat-hears-its-answer", _core(
        "_own_answer", "        answer is not None and _journal_holds_report(payload, report)) else None\n",
        "        answer is not None) else None\n"),
     [(case, m, False) for m in MODES
      for case in (the_window_settles_what_its_seat_sent_before, the_receipt_settles_what_its_seat_sent_before)]),
    ("a-seats-other-report-says-journaled", _core(
        "_report_window_receive", "    if str(me) in out:", "    if False:"),
     [(the_receipt_settles_what_its_seat_sent_before, m, True) for m in MODES]),
    ("two-ids-are-no-two-games", _rule(rules._TWO_IDS, ""),
     [case for m in MODES for case in ((one_room_string_for_two_games, m, 145, 395),
                                       (one_room_string_for_two_games, m, 204, 523),
                                       (a_clock_set_between_two_games, m, True, 100))]),
    ("a-report-sent-again-is-asked-its-id", _rule(
        rules._TWO_IDS, rules._TWO_IDS.replace(" and (\n                " + rules._SENT_AGAIN, "")),
     [case for m in MODES for case in ((a_report_under_a_left_over_id_sent_again, m), (the_key_is_met, m, True),
                                       (one_report_under_two_ids, m, 459))]),
    ("only-the-seat-itself-sends-a-report-again", _two_rules(rules._READS_THE_SEAT, rules._ITS_SEAT),
     [(one_report_under_two_ids, m, received) for m in MODES for received in (459, 560)]),
    ("the-games-over-show-nothing", _rule(rules._ONE_MOMENT, ""),
     [(an_answer_names_the_games_own_row, m, ["one no none 40 0 165 settled"]) for m in MODES]),
    ("the-room-string-before-the-games-over", _rule(
        rules._ONE_MOMENT + rules._ONE_STRING, rules._ONE_STRING + rules._ONE_MOMENT),
     [(a_clock_set_between_two_games, m, False, 3) for m in MODES]),
    ("one-room-string-shows-nothing", _rule(rules._ONE_STRING, ""),
     [(an_answer_names_the_games_own_row, m, ["one no none 600 0 0 settled"]) for m in MODES]),
    ("the-id-of-the-window-shows-its-game", _rule(rules._BY_ITS_ID, rules._BY_ITS_ID.replace("not tells or ", "")),
     [(a_waiting_game_one_settles_game_two, m, 140, swept) for m in MODES for swept in (False, True)]),
    ("an-id-shows-nothing", _rule(rules._BY_ITS_ID, "    return False\n"),
     [case for m in MODES for case in (
         (a_waiting_game_two_settles_it, m),
         (an_answer_names_the_games_own_row, m, ["one no g1 600 40 0 settled"]))]),
    ("an-id-shows-its-game-at-any-time", _rule(rules._NOT_APART, "    return True\n"),
     [(an_answer_names_the_games_own_row, m, ["two no g1 100 0 0 settled"]) for m in MODES]),
    ("a-wrong-clock-parts-a-seat-from-its-game", _rule(rules._SO_SOON, "    return False\n"),
     [(a_wrong_clock_names_its_game, m, behind) for m in MODES for behind in (4, 97)]
     + [(a_tellers_wrong_clock, m, *off) for m in MODES for off in ((-110, 0), (110, 0), (0, -120), (0, 120))]),
    ("so-soon-by-the-tellers-clock", _rule(rules._SO_SOON, "    return there >= -OVER_APART_S\n"),
     [(a_left_over_id_behind_a_fast_clock, m) for m in MODES]
     + [(a_tellers_wrong_clock, m, -110, 0) for m in MODES]),
    ("a-stored-report-came-when-its-row-was-made", _rule(rules._WHEN_READ, "(_filed(made), row[\"ended_at\"])"),
     [(a_row_made_long_after_its_report, m, False) for m in MODES]),
    ("no-room-lock", _no_room_lock, [(two_series_at_once, m) for m in MODES]),
    ("2v2-key-met-in-the-named-series", _key_met_in_the_named_series("team"), [(two_series_at_once, "team", True)]),
    ("1v2-key-met-in-the-named-series", _key_met_in_the_named_series("ovt"), [(two_series_at_once, "ovt", True)]),
    ("lock-on-the-report-room", _core("_report_room_lock",
                                      '_game_identity.parse((report_room or "")[:64]).room', "report_room"),
     [(two_series_at_once, m) for m in MODES]),
    ("not-in-series-order", _core("_settle_team_report", _TURN, ""),
     [(listed_second_in_game_two,), (the_deciding_game,), (the_deciding_game, True)]),
    ("1v1-question-away", lambda patch: patch.setattr(main, "_game_identity", _blind_lookup()),
     [(pair, _published, _from_the_other_seat)]),
    ("split-not-asked-in-game-one",
     _core("_settle_team_report", "            if client_t1_set != server_t2_set:\n", "            if False:\n"),
     [(mixed_pairs, True)]),
    ("split-not-asked-later",
     _core("_settle_team_report", "        if client_t1_set != server_t1_set and client_t1_set != server_t2_set:\n",
           "        if False:\n"), [(mixed_pairs, False)]),
    ("answer-not-turned", _core("_settle_team_report",
                                "    return answer if report is _sent else _team_turned(answer)\n",
                                "    return answer\n"), [(the_reporters_own_labels,)]),
    ("any-four-may-ask", _core("_settle_team_report",
                               "    if _on_record is not None and _own_four and report.reported_by_steam_id in steams:\n",
                               "    if _on_record is not None:\n"), [(another_four,), (another_four, True)]),
    ("2v2-key-conflict-escapes", _core("_settle_team_report",
                                       "        if _violated_unique(ie) not in _TEAM_MATCH_DUP_CONSTRAINTS:\n",
                                       "        if True:\n"), [(the_key_is_met, "team", False)]),
    ("1v2-any-conflict-is-the-game", _core("_settle_ovt_report",
                                           "        if _violated_unique(ie) == _OVT_MATCH_DUP_CONSTRAINT:\n",
                                           "        if True:\n"), [(another_rule_is_met, False)]),
]
_ROWS = [(name, apply, case) for name, apply, cases in MUTANTS for case in cases]


def _case_id(row):
    name, _, (fn, *args) = row
    words = [" ".join(str(w) for w in a[0]) if isinstance(a, list) else str(getattr(a, "__name__", a)) for a in args]
    return "%s-%s-%s" % (name, fn.__name__, "-".join(words))


@pytest.mark.parametrize("row", _ROWS, ids=_case_id)
def test_a_mutant_goes_red(monkeypatch, row):
    """One changed rule, and the case that rule carries fails on its own assertion."""
    _name, apply, (fn, *args) = row
    apply(monkeypatch)
    with pytest.raises(AssertionError):
        _run(monkeypatch, fn, *args)
