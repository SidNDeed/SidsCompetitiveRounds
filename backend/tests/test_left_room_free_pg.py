"""Who has left a 1v2 or 2v2 room is free at his next request (bug report 481).

main._left_room_free is the first step of every route that makes or joins a
queue or a lobby. On proof that the caller has left the room of his 1v2 or 2v2
series it deletes his OWN lease in a transaction of its own; the route then
runs as it always did. main._held_seat_refusal says what is true for a seat
that the proof does not free. Every database case runs the real routes of
main.py and match_hold.py on a case schema (inv_pg), with real session rows
and the real session check: the beats come through the beat route, the pings
through the presence route, the held seat through open and claim.

  0  OFF: this build ships the step off (main._LEFT_ROOM_ON). Nobody is freed, a
     refusal says what it said before, nothing else reads the switch. Sections 1
     to 9 run with it on.
  1  LEFT: a flagged room, the last beat 26 s old. Every route succeeds at once:
     a lobby made and a lobby joined in each mode, each of the four queues, an
     invite accepted, a challenge sent. The caller holds the new lease alone (a
     queue join holds none); the series, the leave records, the holds, the
     beats and every other seat's lease and queue row are unchanged. The 1v2
     queue join leaves a fresh `searching` row, not the old locked one.
  2  SECOND SERIES: the room's next series, made by the continuation route;
     the beats still name the first one. Freed.
  3  KEPT, one case for each row of the proof, each with the words it answers
     and nothing written: the session lapsed; the lease renewed by an in-match
     ping after the last beat; the last beat 10 s old; no beat since the lease;
     the room not flagged; the series now in another room; a live held seat;
     another account's session, and none; a lobby's lease; a lease of another
     mode. Where a second fact turns the answer (the session current again, the
     beat 26 s old, the hold past its end), the case goes on and is freed.
  4  THE WORDS: after two away pings the wait is 3 minutes, never 13 or 15; the
     lease's own rest when that is shorter; the lease's rest without a session.
  5  TWO AT ONCE: two requests held at the caller's identity key make one lobby
     and free one seat; a request that was held between its read and its key
     does not take the lease that another request got in the meantime.
  6  A REPORT THAT SETTLES at the same moment, both orders: both end well.
  7  The release fails: the route answers as before, nothing is written.
  8  STATIC: the step stands first in its routes, and no other function takes
     the enrolment's identity key.
  9  MUTANTS: each condition of the proof, the commit, the DELETE's own proof
     and each new sentence taken out, red at its named case; the control green.

CF_TEST_PG_DSN names the lane database; unset and not waived, every database
case FAILS (cf_pg.require_live_pg). Steam ids are inv_pg's invented ones.
"""

import ast
import asyncio
import builtins
import hashlib
import os
import sys
import time
import types
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from sqlalchemy import text  # noqa: E402

import inv_pg  # noqa: E402
import test_leave_free_1_pg as lf  # noqa: E402
import test_match_hold_pg as hold_test  # noqa: E402
import main  # noqa: E402
from inv_pg import Req  # noqa: E402

match_hold = hold_test.match_hold
MAIN_PY = os.path.join(HERE, "..", "api", "main.py")
REAL_SESSION_CHECK = main._check_steam_session      # inv_pg's case puts a stand-in in its place

LEFT_S, HERE_S = 26, 10       # a beat of somebody who left, and of somebody who is in the room
OTHER = {"ovt": "team", "team": "ovt"}
CROSS = "You're in a live match in another mode"
CROSS_OLD = "You're in a live match in another mode - finish it first"
HALF_A_MINUTE = ". If you already left it, try again in half a minute."
GAME_WAITS = (". Your game is still waiting for you - rejoin it, or try again when the wait is over.")


def minutes(n):
    return ". If you already left it, this clears by itself in about %d min." % n


# == the harness ===============================================================

class SReq(Req):
    """A request that carries a session token (inv_pg's Req carries none)."""

    def __init__(self, p, token=None):
        super().__init__(p.sid)
        if token is not None:
            self.headers = {"X-Session-Token": token}


def room_case(monkeypatch, body, prefix, secret=hold_test.SECRET, on=True):
    """inv_pg's case with the REAL session check back in place, enforcement not
    armed (a request without a current session reaches the route, as it does
    today), the signing secret set, and an aged process. `on`: the step as it is
    meant to run; this build ships it off (section 0)."""
    async def wrapped(env):
        monkeypatch.setattr(main, "_check_steam_session", REAL_SESSION_CHECK)
        monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
        monkeypatch.delenv("STEAM_AUTH_ENFORCE", raising=False)
        monkeypatch.setattr(main, "MATCH_HMAC_SECRET", secret)
        monkeypatch.setattr(main, "_LEFT_ROOM_ON", on)      # shipped False: section 0
        monkeypatch.setattr(main, "_in_match_seen", {})
        monkeypatch.setattr(main, "_PROCESS_STARTED_AT",
                            time.monotonic() - 3 * main.IN_MATCH_TTL_SEC)
        await body(env)
    inv_pg.case(monkeypatch, wrapped, prefix=prefix)


async def session(env, p):
    """A verified, current session row of `p`, written once; its token."""
    token = "lrf-session-%s" % p.sid
    await env.conn.execute(
        "INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at)"
        " VALUES ($1, $2, TRUE, NOW() - INTERVAL '1 hour', NOW() + INTERVAL '1 day')"
        " ON CONFLICT (token_hash) DO NOTHING",
        p.sid, hashlib.sha256(token.encode()).hexdigest())
    return token


async def session_ends(env, p, minutes_from_now):
    got = await env.conn.execute(
        "UPDATE steam_sessions SET expires_at = NOW() + make_interval(mins => $2) WHERE steam_id = $1",
        p.sid, int(minutes_from_now))
    assert got == "UPDATE 1", got


async def age_lease(env, p, secs):
    """All three stamps of the lease moved back together (its window stays)."""
    got = await env.conn.execute(
        "UPDATE queue_leases SET acquired_at = acquired_at - make_interval(secs => $2),"
        "       renewed_at = renewed_at - make_interval(secs => $2),"
        "       expires_at = expires_at - make_interval(secs => $2) WHERE player_id = $1",
        p.id, float(secs))
    assert got == "UPDATE 1", got


SERIES = {"team": "team_series", "ovt": "ovt_series"}
QUEUE = {"team": "team_queue", "ovt": "ovt_queue", "ffa": "ffa_queue", "ranked": "ranked_queue"}


async def in_room(env, mode, *, leased=300, flag=True, me=None, t2_wins=0):
    """A series of `mode` in its room: every seat's queue row matched, every
    seat's game lease taken `leased` seconds ago, the room flagged as the
    server flags it (hold_v2, hold_room). `me` is seat 1; every seat has a
    session row."""
    ps = await env.players(4 if mode == "team" else 3)
    if me is not None:
        ps[1] = me
    g = await (lf.team_series(env, ps, t2_wins=t2_wins) if mode == "team" else lf.ovt_series(env, ps))
    if flag:
        await env.conn.execute("UPDATE %s SET hold_v2 = TRUE, hold_room = photon_room_id WHERE id = $1"
                               % SERIES[mode], g.sid)
    tokens = {}
    for p in ps:
        await lf.lease(env, p, mode, g.sid)
        if leased:
            await age_lease(env, p, leased)
        tokens[p.sid] = await session(env, p)
    return types.SimpleNamespace(mode=mode, g=g, room=g.room, sid=g.sid, ps=ps, me=ps[1],
                                 token=tokens[ps[1].sid], tokens=tokens)


async def beat(env, w, p=None, sid=None):
    """One presence beat of `p` through the route, naming himself."""
    p = p or w.me
    req = match_hold.BeatReq(steam_id=p.sid, mode=w.mode, series_id=str(sid or w.sid), room=w.room,
                             actor=10 + w.ps.index(p))
    ans = await env.call(lambda db: match_hold.match_hold_beat(req, SReq(p, w.tokens[p.sid]), db))
    assert (ans.status, ans.body) == (200, {"status": "ok"}), ("the beat was refused", ans)


async def last_beat(env, w, secs, p=None):
    """`p`'s last beat from this room is `secs` seconds old."""
    got = await env.conn.execute(
        "UPDATE match_seat_presence SET present_at = clock_timestamp() - make_interval(secs => $3),"
        "       beat_at = clock_timestamp() - make_interval(secs => $3)"
        " WHERE room_name = $1 AND player_id = $2", w.room, (p or w.me).id, float(secs))
    assert got == "UPDATE 1", got


async def left(env, mode, secs=LEFT_S, **kw):
    """Everybody was in the room and beat; `me` stopped `secs` seconds ago."""
    w = await in_room(env, mode, **kw)
    for p in w.ps:
        await beat(env, w, p)
    await last_beat(env, w, secs)
    return w


async def ping(env, w, in_match=None):
    await env.ok(lambda db: main.presence_ping(
        request=SReq(w.me, w.token), steam_id=w.me.sid, in_match=in_match, db=db))


# -- the calls: `at` names a route, `lid` the lobby a join names ------------------

def create(mode, p, token):
    if mode == "ffa":
        req = main._FfaLobbyCreateReq(steam_id=p.sid, display_name=p.name)
        return lambda db: main.ffa_lobby_create(req, SReq(p, token), db)
    req = main._LobbyCreateReq(steam_id=p.sid, display_name=p.name)
    route = {"team": main.team_lobby_create, "ovt": main.ovt_lobby_create}[mode]
    return lambda db: route(req, SReq(p, token), db)


def join(mode, p, token, lid):
    if mode == "ffa":
        req = main._FfaLobbyJoinReq(steam_id=p.sid, display_name=p.name, lobby_id=str(lid))
        return lambda db: main.ffa_lobby_join(req, SReq(p, token), db)
    req = main._LobbyJoinReq(steam_id=p.sid, display_name=p.name, lobby_id=str(lid))
    route = {"team": main.team_lobby_join, "ovt": main.ovt_lobby_join}[mode]
    return lambda db: route(req, SReq(p, token), db)


def queue(mode, p, token):
    model, route = {
        "ranked": (main.QueueJoinRequest, main.queue_join),
        "team": (main.TeamQueueJoinRequest, main.team_queue_join),
        "ovt": (main._OvtQueueJoinReq, main.ovt_queue_join),
        "ffa": (main._FfaQueueJoinReq, main.ffa_queue_join)}[mode]
    req = model(steam_id=p.sid, display_name=p.name)
    return lambda db: route(req, SReq(p, token), db)


# -- what is read back ------------------------------------------------------------

async def rows_of(env, table):
    rows = await env.conn.fetch("SELECT %s AS r FROM %s x" % (lf.row_text(table, "x"), table))
    return sorted(r["r"] for r in rows)


async def nothing_else(env, w):
    """What the release may never write: the series, the leave records, the
    holds, the beats, and every other seat's lease and queue row."""
    out = {t: await rows_of(env, t) for t in
           ("team_series", "ovt_series", "room_exit_leaves", "match_seat_holds", "match_seat_presence",
            "team_matches", "ovt_matches")}
    out["others"] = [(await lf.lease_of(env, p), await lf.queue_of(env, p, QUEUE[w.mode]))
                     for p in w.ps if p is not w.me]
    return out


async def everything(env):
    return dict(await lf.state(env), presence=await rows_of(env, "match_seat_presence"),
                lobbies=[await rows_of(env, t) for t in ("team_lobbies", "ovt_lobbies", "ffa_lobbies")],
                ffa=await rows_of(env, "ffa_queue"), ranked=await rows_of(env, "ranked_queue"))


async def open_lobbies(env, p, mode):
    return [r["id"] for r in await env.conn.fetch(
        "SELECT id FROM %s WHERE host_player_id = $1 AND status = 'open'" % inv_pg.LOBBY_TABLE[mode], p.id)]


async def holds_only(env, p, mode, group_id, tag):
    got = await lf.lease_of(env, p)
    assert got is not None and (got["mode"], got["group_id"]) == (mode, group_id), (tag, "the lease", got)


async def kept(env, w, words, tag, *, call=None, first=CROSS):
    """Refused, in exactly these words, with nothing written: by default at the
    free-for-all lobby (a refusal about another mode's seat)."""
    before = await everything(env)
    assert await lf.lease_of(env, w.me) is not None, (tag, "the case holds no lease")
    ans = await env.call(call or create("ffa", w.me, w.token))
    assert (ans.status, ans.body) == (409, first + words), (tag, ans)
    assert await everything(env) == before, (tag, "the refusal wrote a row")


async def freed(env, w, tag, mode=None, token=None):
    """A lobby of `mode` made at once; the seat of the room is gone."""
    mode = mode or OTHER[w.mode]
    before = await nothing_else(env, w)
    ans = await env.call(create(mode, w.me, token or w.token))
    assert ans.status == 200, (tag, ans)
    await holds_only(env, w.me, mode, uuid.UUID(ans["lobby_id"]), tag)
    assert await nothing_else(env, w) == before, (tag, "another row moved")


# == 0. THE STEP IS OFF IN THIS BUILD ================================================

SHIPPED_ON = main._LEFT_ROOM_ON       # read before any case sets it


async def sc_off(env, mode):
    """Whoever has left is refused as before the step: his lease stands, no row
    moves, and the words are the ones the server used before it."""
    w = await left(env, mode)
    left_s, window_s = await env.conn.fetchrow(
        "SELECT EXTRACT(EPOCH FROM (expires_at - clock_timestamp())),"
        "       EXTRACT(EPOCH FROM (expires_at - renewed_at)) FROM queue_leases WHERE player_id = $1", w.me.id)
    before = main._held_seat_text("", main._held_seat_minutes(left_s, window_s))
    assert "if a round had just started" in before, ("the case", before)
    await kept(env, w, before, "OFF")
    await kept(env, w, before, "OFF at a queue", call=queue("ranked", w.me, w.token))


def test_the_build_ships_the_step_off():
    assert SHIPPED_ON is False


def reads_of(tree, name):
    """Every function that reads the module's `name`, once for each read."""
    return sorted(fn.name for fn in ast.walk(tree)
                  if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
                  for n in ast.walk(fn)
                  if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load))


def test_nothing_else_reads_whether_the_step_is_on():
    """The switch stands in the step and in the refusal's words, nowhere else in
    the api: with it off, no other route or pass can answer differently."""
    want = ["_held_seat_refusal", "_held_seat_refusal", "_left_room_free"]
    with open(MAIN_PY, encoding="utf-8") as fh:
        src = fh.read()
    assert reads_of(ast.parse(src), "_LEFT_ROOM_ON") == want
    api = os.path.dirname(MAIN_PY)
    others = [f for f in sorted(os.listdir(api)) if f.endswith(".py") and f != "main.py"]
    assert others
    for name in others:
        with open(os.path.join(api, name), encoding="utf-8") as fh:
            assert "_LEFT_ROOM_ON" not in fh.read(), name
    # control: one more reader is seen
    planted = src + "\n\nasync def _planted():\n    return _LEFT_ROOM_ON\n"
    assert reads_of(ast.parse(planted), "_LEFT_ROOM_ON") == sorted(want + ["_planted"])


@pytest.mark.parametrize("mode", ["ovt", "team"])
def test_off_nobody_is_freed_and_the_words_are_the_old_ones(monkeypatch, mode):
    async def body(env):
        await sc_off(env, mode)
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_LEFT_ROOM_ON", True)
            assert await lf.red_at("OFF", sc_off, env, mode), "not red with the step on"
        await sc_off(env, mode)                                      # control
    room_case(monkeypatch, body, "lrfo%s" % mode[0], on=SHIPPED_ON)


# == 1. LEFT ======================================================================

LOBBY_MODES = ("team", "ovt", "ffa")
QUEUES = ("ranked", "team", "ovt", "ffa")
LEFT_CASES = tuple(("create", m) for m in LOBBY_MODES) + tuple(("join", m) for m in LOBBY_MODES) \
    + tuple(("queue", m) for m in QUEUES) + tuple(("accept", m) for m in LOBBY_MODES) \
    + tuple(("challenge", m) for m in LOBBY_MODES)


async def sc_left(env, mode, what, target):
    tag = "LEFT %s: %s %s" % (mode, what, target)
    me = await env.player()
    lid = iid = None
    if what in ("join", "accept"):
        host = await env.player()
        lid = await env.create(target, host)
        if what == "accept":
            iid = await env.invite(host, me, target, lid)
    w = await left(env, mode, me=me)
    await holds_only(env, me, mode, w.sid, tag)                     # the seat that blocked him
    before = await nothing_else(env, w)
    if what == "create":
        call = create(target, me, w.token)
    elif what == "join":
        call = join(target, me, w.token, lid)
    elif what == "queue":
        call = queue(target, me, w.token)
    elif what == "accept":
        req = main._InviteAcceptReq(display_name=me.name, idempotency_key=inv_pg.key())
        call = lambda db: main.invite_accept(str(iid), req, SReq(me, w.token), db)     # noqa: E731
    else:
        other = await env.player()
        req = main._InviteSendReq(invitee_steam_id=other.sid, mode=target, display_name=me.name,
                                  idempotency_key=inv_pg.key())
        call = lambda db: main.invite_send(req, SReq(me, w.token), db)                 # noqa: E731
    ans = await env.call(call)
    assert ans.status == 200, (tag, ans)
    assert await nothing_else(env, w) == before, (tag, "another row moved")
    if what == "queue":
        assert await lf.lease_of(env, me) is None, (tag, "a seat is still held")
        row = await env.conn.fetchrow("SELECT to_jsonb(q) ->> 'status' AS status,"
                                      "       to_jsonb(q) ->> 'series_id' AS series_id"
                                      "  FROM %s q WHERE player_id = $1" % QUEUE[target], me.id)
        assert row is not None and tuple(row) == ("searching", None), (tag, "the queue row", row)
        return
    if what in ("create", "challenge"):
        lid = uuid.UUID(ans["lobby_id"])
        assert await open_lobbies(env, me, target) == [lid], (tag, "his open lobbies")
    await holds_only(env, me, target, lid, tag)
    assert me.id in await env.members(target, lid), (tag, "he is no member of the lobby")


@pytest.mark.parametrize("mode", ["ovt", "team"])
def test_who_has_left_is_free_at_every_route(monkeypatch, mode):
    async def body(env):
        for what, target in LEFT_CASES:
            await sc_left(env, mode, what, target)
    room_case(monkeypatch, body, "lrfl%s" % mode[0])


# == 2. SECOND SERIES ===============================================================

async def sc_second_series(env, mode):
    """The room's next series by the continuation route; the client's beats go
    on naming the first one (its pinned series)."""
    tag = "SECOND SERIES %s" % mode
    ps = await env.players(4 if mode == "team" else 3)
    g = await (lf.team_series(env, ps, status="completed", queue=False) if mode == "team"
               else lf.ovt_series(env, ps, status="completed", queue=False))
    await env.conn.execute("UPDATE %s SET hold_v2 = TRUE, hold_room = photon_room_id WHERE id = $1"
                           % SERIES[mode], g.sid)
    ans = await env.call(lf.continuation(mode, [p.sid for p in ps], g.room, secret=hold_test.SECRET))
    assert ans.status == 200 and ans["status"] == "created", (tag, ans)
    second = uuid.UUID(ans["series_id"])
    tokens = {p.sid: await session(env, p) for p in ps}
    w = types.SimpleNamespace(mode=mode, g=g, room=g.room, sid=second, ps=ps, me=ps[1],
                              token=tokens[ps[1].sid], tokens=tokens)
    await age_lease(env, w.me, 60)
    for p in ps:
        await beat(env, w, p, sid=g.sid)
    await last_beat(env, w, LEFT_S)
    got = await env.conn.fetchrow(
        "SELECT s.hold_v2, s.hold_room, b.series_id FROM %s s, match_seat_presence b"
        " WHERE s.id = $1 AND b.player_id = $2" % SERIES[mode], second, w.me.id)
    assert tuple(got) == (True, g.room, g.sid), (tag, "the case is not a second series", got)
    await holds_only(env, w.me, mode, second, tag)
    await freed(env, w, tag)


def test_the_second_series_of_a_room(monkeypatch):
    async def body(env):
        await sc_second_series(env, "ovt")
        await sc_second_series(env, "team")
    room_case(monkeypatch, body, "lrf2")


# == 3. KEPT, one case a row ========================================================

async def sc_lapsed_session(env, mode):
    """His session has lapsed: no beat of his would be accepted now, so an old
    beat proves nothing. The same request with the session current is freed."""
    w = await left(env, mode)
    await session_ends(env, w.me, -1)
    await kept(env, w, minutes(5), "KEPT lapsed session")
    await session_ends(env, w.me, 60)
    await freed(env, w, "FREED session current")


async def sc_renewed_after_the_beat(env, mode):
    """His in-match ping renewed the lease after his last beat."""
    tag = "KEPT renewed after the last beat"
    w = await left(env, mode)
    await ping(env, w, in_match=str(w.sid))
    got = await env.conn.fetchrow(
        "SELECT l.acquired_at < b.present_at AS here_under_it, l.renewed_at > b.present_at AS renewed_since"
        "  FROM queue_leases l JOIN match_seat_presence b ON b.player_id = l.player_id"
        " WHERE l.player_id = $1", w.me.id)
    assert tuple(got) == (True, True), (tag, "the case", got)
    await kept(env, w, minutes(5), tag)


async def sc_young_beat(env, mode):
    """His last beat is 10 s old, another seat's is 26 s old: he may be in the
    room. The words say when to ask again; then he is free."""
    w = await left(env, mode, secs=HERE_S)
    await last_beat(env, w, LEFT_S, p=w.ps[0])
    await kept(env, w, HALF_A_MINUTE, "KEPT young beat")
    await kept(env, w, HALF_A_MINUTE, "KEPT young beat, at a queue", call=queue("ranked", w.me, w.token))
    await last_beat(env, w, LEFT_S)
    await freed(env, w, "FREED the beat has aged")


async def sc_no_beat_since_the_lease(env, mode):
    """He beat in this room before this lease was taken, not since."""
    tag = "KEPT no beat since the lease"
    w = await left(env, mode)
    await lf.lease(env, w.me, mode, w.sid)
    assert await env.conn.fetchval(
        "SELECT b.present_at < l.acquired_at FROM queue_leases l"
        "  JOIN match_seat_presence b ON b.player_id = l.player_id WHERE l.player_id = $1", w.me.id) is True, \
        (tag, "the case")
    await kept(env, w, minutes(5), tag)


async def sc_no_flag(env, mode):
    """The room holds no seats (hold_v2 off): no beats are expected from it."""
    w = await left(env, mode)
    await env.conn.execute("UPDATE %s SET hold_v2 = FALSE WHERE id = $1" % SERIES[mode], w.sid)
    await kept(env, w, minutes(5), "KEPT no flag")


async def sc_another_room(env, mode):
    """The series plays in another room now; the beats are from the old one."""
    w = await left(env, mode)
    await env.conn.execute("UPDATE %s SET photon_room_id = $2 WHERE id = $1" % SERIES[mode],
                           w.sid, lf.new_room(mode))
    await kept(env, w, minutes(5), "KEPT the series is in another room")


async def held_seat(env, mode):
    """A held seat by the routes: game start, the drop, the open (his lease
    goes), his claim (it is taken again), a beat from inside the room, and he
    is gone again while the hold is still live."""
    w = await in_room(env, mode)
    opener = w.ps[0]
    start = match_hold.GameStartReq(steam_id=opener.sid, mode=mode, series_id=str(w.sid), room=w.room)
    game = (await env.ok(lambda db: match_hold.match_game_start(
        start, SReq(opener, w.tokens[opener.sid]), db)))["game_id"]
    for p in w.ps:
        await beat(env, w, p)
    await last_beat(env, w, 30)
    body = {"request_id": "req" + uuid.uuid4().hex[:16], "opener_steam_id": opener.sid, "mode": mode,
            "room": w.room, "game_id": str(game), "held_steam_id": w.me.sid, "slot": 1,
            "team": 0 if mode == "team" else 1, "t1_points": 1, "t2_points": 0}
    opened = match_hold.HoldOpenReq(hmac=hold_test.sign_open(body), **body)
    ans = await env.ok(lambda db: match_hold.match_hold_open(opened, SReq(opener, w.tokens[opener.sid]), db))
    assert ans["status"] == "opened", ans
    assert await lf.lease_of(env, w.me) is None, "the open kept the dropped seat's lease"
    hid = uuid.UUID(str(ans["hold_id"]))
    ans = await env.ok(lambda db: match_hold.match_hold_claim(
        hid, match_hold.HoldClaimReq(steam_id=w.me.sid), SReq(w.me, w.token), db))
    assert ans["status"] == "claimed", ans
    await beat(env, w)
    await age_lease(env, w.me, 60)
    await last_beat(env, w, LEFT_S)
    assert await env.conn.fetchval(
        "SELECT closed_at IS NULL AND held_until > clock_timestamp() FROM match_seat_holds WHERE id = $1",
        hid) is True, "the case holds no live seat"
    await holds_only(env, w.me, mode, w.sid, "HELD")
    return w, hid


async def sc_held_seat(env, mode):
    """The others wait for him. Once the hold is past its end he is free."""
    w, hid = await held_seat(env, mode)
    await kept(env, w, GAME_WAITS, "KEPT held seat")
    await kept(env, w, GAME_WAITS, "KEPT held seat, at a queue", call=queue("ranked", w.me, w.token))
    await hold_test.shift_hold(env, hid, 200)
    await freed(env, w, "FREED the hold is past its end")


async def sc_another_session(env, mode):
    """Another account's session, and none: nothing is freed, no ping of his is
    known to count, so the words name the lease's rest (600 s)."""
    w = await left(env, mode)
    stranger = await env.player()
    other = await session(env, stranger)
    await kept(env, w, minutes(10), "KEPT another session", call=create("ffa", w.me, other))
    await kept(env, w, minutes(10), "KEPT no session", call=create("ffa", w.me, None))
    await freed(env, w, "FREED his own session")


async def sc_lobby_lease(env, mode):
    """His lease is a hosted lobby's, though a room he was in is on record."""
    tag = "KEPT a lobby's lease"
    w = await left(env, mode)
    await env.conn.execute("DELETE FROM queue_leases WHERE player_id = $1", w.me.id)
    await env.conn.execute("DELETE FROM %s WHERE player_id = $1" % QUEUE[mode], w.me.id)
    lid = await env.create(mode, w.me)
    await age_lease(env, w.me, 100)
    await holds_only(env, w.me, mode, lid, tag)
    await kept(env, w, "Leave your current lobby first", tag, call=create(mode, w.me, w.token), first="")
    await kept(env, w, " - finish it first", tag + ", from another mode")


async def sc_another_mode(env, mode):
    """A free-for-all lease is never this rule's, whatever its group names;
    its words stay as they are."""
    w = await left(env, mode)
    await env.conn.execute("UPDATE queue_leases SET mode = 'ffa' WHERE player_id = $1", w.me.id)
    await kept(env, w, ". If you already left it, this clears by itself in about 10 min"
                       " (about 15 if a round had just started when you left).",
               "KEPT a free-for-all lease", call=create(mode, w.me, w.token))


KEPT_CASES = (sc_lapsed_session, sc_renewed_after_the_beat, sc_young_beat, sc_no_beat_since_the_lease,
              sc_no_flag, sc_another_room, sc_held_seat, sc_another_session, sc_lobby_lease, sc_another_mode)


@pytest.mark.parametrize("mode", ["ovt", "team"])
def test_the_seat_is_kept_when_one_row_is_missing(monkeypatch, mode):
    async def body(env):
        for sc in KEPT_CASES:
            await sc(env, mode)
    room_case(monkeypatch, body, "lrfk%s" % mode[0])


# == 4. THE WORDS ===================================================================

async def sc_two_away_pings(env, mode):
    """A room with a client that sends no beats (not flagged), the lease new:
    fifteen minutes are left, and three pings are missing."""
    tag = "WORDS after two away pings"
    w = await in_room(env, mode, flag=False, leased=0)
    for _ in range(2):
        await ping(env, w)
    assert (await lf.lease_of(env, w.me))["away_pings"] == 2, (tag, "the case")
    await kept(env, w, minutes(3), tag)
    await kept(env, w, minutes(3), tag + ", at a queue", call=queue("ranked", w.me, w.token))
    await kept(env, w, minutes(15), "WORDS without a session", call=create("ffa", w.me, None))


async def sc_rest_is_shorter(env, mode):
    w = await in_room(env, mode, flag=False, leased=800)            # 100 s left -> 2
    await kept(env, w, minutes(2), "WORDS the lease's rest is shorter")


def test_the_words_of_the_refusal(monkeypatch):
    async def body(env):
        for mode in ("ovt", "team"):
            await sc_two_away_pings(env, mode)
            await sc_rest_is_shorter(env, mode)
    room_case(monkeypatch, body, "lrfw")


def test_half_a_minute_covers_the_quiet_time():
    """The client beats every ten seconds: two lost beats do not free a seat,
    and "half a minute" is long enough for the proof's own bound."""
    assert 20 < main._LEFT_ROOM_QUIET_S <= 30


# == 5. TWO AT ONCE =================================================================

async def until(cond, why, tries=400):
    for _ in range(tries):
        if await cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError(why)


async def reached(event, task, why):
    """`event` set by `task`; a task that ends without it is red here."""
    async def cond():
        return event.is_set() or task.done()
    await until(cond, why)
    assert event.is_set(), (why, "the task ended first", task.exception() or task.result())


async def ends(*tasks):
    return await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=60)


async def sc_two_requests(env, mode):
    tag = "TWO AT ONCE %s" % mode
    w = await left(env, mode)
    target = OTHER[mode]
    side = await env.side()
    pid = await side.fetchval("SELECT pg_backend_pid()")
    lines = []
    tr = side.transaction()
    await tr.start()
    tasks = []
    try:
        await side.execute("SELECT pg_advisory_xact_lock(hashtext($1))", w.me.sid)
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "print", lambda *a, **k: lines.append(" ".join(str(x) for x in a))
                      or builtins.print(*a, **k), raising=False)
            tasks = [asyncio.create_task(env.call(create(target, w.me, w.token))) for _ in range(2)]

            async def both():
                return len(await inv_pg.waiting_on(env, pid, tries=1)) == 2
            await until(both, (tag, "the two never met at the identity key"))
            await tr.rollback()
            answers = await ends(*tasks)
    finally:
        if side.is_in_transaction():
            await tr.rollback()
        for t in tasks:
            t.cancel()
    assert not [a for a in answers if isinstance(a, BaseException)], (tag, answers)
    assert sorted((a.status for a in answers)) == [200, 409], (tag, answers)
    refused = [a for a in answers if a.status == 409][0]
    assert refused.body == "Leave your current lobby first", (tag, refused)
    lobbies = await open_lobbies(env, w.me, target)
    assert len(lobbies) == 1, (tag, "his open lobbies", lobbies)
    await holds_only(env, w.me, target, lobbies[0], tag)
    freed_lines = [l for l in lines if l.startswith("[LEASE] released at the next request")]
    assert len(freed_lines) == 1, (tag, "the seat was freed more than once or not at all", freed_lines)


async def sc_held_between_read_and_key(env, mode):
    """The first request has read the proof and stands before its identity key
    while the second runs from end to end. The first then finds the second's
    new lease, which is not the one it read about, and leaves it alone."""
    tag = "LATE REQUEST"
    w = await left(env, mode)
    target = OTHER[mode]
    real, paused, go, state = main._enrollment_identity_gate, asyncio.Event(), asyncio.Event(), {"first": True}

    async def gate(db, steam_id):
        if state["first"]:
            state["first"] = False
            paused.set()
            await go.wait()
        return await real(db, steam_id)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(main, "_enrollment_identity_gate", gate)
        first = asyncio.create_task(env.call(create(target, w.me, w.token)))
        try:
            await reached(paused, first, (tag, "the first request never reached its key"))
            second = await env.call(create(target, w.me, w.token))
            assert second.status == 200, (tag, "the second request", second)
            go.set()
            (late,) = await ends(first)
        finally:
            go.set()
            first.cancel()
    assert not isinstance(late, BaseException), (tag, late)
    assert (late.status, late.body) == (409, "Leave your current lobby first"), (tag, late)
    lid = uuid.UUID(second["lobby_id"])
    assert await open_lobbies(env, w.me, target) == [lid], (tag, "his open lobbies")
    await holds_only(env, w.me, target, lid, tag)


def test_two_requests_at_once(monkeypatch):
    async def body(env):
        for mode in ("ovt", "team"):
            await sc_two_requests(env, mode)
            await sc_held_between_read_and_key(env, mode)
    room_case(monkeypatch, body, "lrft")


# == 6. A REPORT THAT SETTLES =======================================================

SETTLED = "SETTLES: the two ended in a deadlock or an error"


async def settled(env, w, answers, tag):
    """Both ended well: the series complete, every seat of it free, his search
    fresh."""
    bad = [a for a in answers if isinstance(a, BaseException) or a.status != 200]
    assert not bad, (SETTLED, tag, answers)
    assert (answers[0]["status"], answers[0]["reason"]) == ("completed", "dc_leadforfeit"), (tag, answers[0])
    assert await lf.series_status(env, w.sid) == "completed", tag
    assert [await lf.lease_of(env, p) for p in w.ps] == [None] * 4, (tag, "a seat is still held")
    got = await env.conn.fetch("SELECT player_id, status, series_id FROM team_queue"
                               " WHERE player_id = ANY($1::uuid[])", [p.id for p in w.ps])
    assert [tuple(r) for r in got] == [(w.me.id, "searching", None)], (tag, "the queue rows", got)


async def sc_report_first(env):
    """The report holds the series, the players and the queue rows and stands
    before its own release of the leases; the request comes in between and ends
    up waiting for the report. It holds no lease row while it waits."""
    tag = "the report first"
    w = await left(env, "team", t2_wins=1)
    real, paused, go = main._lf_settle_release, asyncio.Event(), asyncio.Event()

    async def release(db, series_id):
        paused.set()
        await go.wait()
        return await real(db, series_id)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(main, "_team_game_crossed_two", lf._crossed_two)
        m.setattr(main, "_lf_settle_release", release)
        report = asyncio.create_task(env.call(lf.report_dc(w.g, w.ps[0], w.ps[2])))
        request = None
        try:
            await reached(paused, report, (tag, "the report never reached its release"))
            request = asyncio.create_task(env.call(queue("team", w.me, w.token)))

            async def waits():
                return request.done() or await env.conn.fetchval(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
                    "   AND cardinality(pg_blocking_pids(pid)) > 0") > 0
            await until(waits, (tag, "the request neither ended nor waited"))
            assert not request.done(), (tag, "the request met no lock of the report", request)
            go.set()
            answers = await ends(report, request)
        finally:
            go.set()
            for t in (report, request):
                if t is not None:
                    t.cancel()
    await settled(env, w, answers, tag)


async def sc_request_first(env):
    """The request has deleted its lease and stands before its commit; the
    report comes to its release and waits for that row, then both go on."""
    tag = "the request first"
    w = await left(env, "team", t2_wins=1)
    paused, go, seen = asyncio.Event(), asyncio.Event(), {}
    route = queue("team", w.me, w.token)

    def call(db):
        commit = db.commit

        async def first_commit():
            if "pid" not in seen:
                seen["pid"] = (await db.execute(text("SELECT pg_backend_pid()"))).scalar()
                seen["lease"] = await lf.lease_of(env, w.me)
                paused.set()
                await go.wait()
            await commit()
        db.commit = first_commit
        return route(db)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(main, "_team_game_crossed_two", lf._crossed_two)
        request = asyncio.create_task(env.call(call))
        report = None
        try:
            await reached(paused, request, (tag, "the request never came to a commit"))
            assert seen["lease"] is not None, (tag, "the delete was committed before this commit")
            report = asyncio.create_task(env.call(lf.report_dc(w.g, w.ps[0], w.ps[2])))

            async def waits():
                return report.done() or bool(await inv_pg.waiting_on(env, seen["pid"], tries=1))
            await until(waits, (tag, "the report neither ended nor waited"))
            assert not report.done(), (tag, "the report did not wait for the lease row", report)
            go.set()
            answers = await ends(report, request)
        finally:
            go.set()
            for t in (report, request):
                if t is not None:
                    t.cancel()
    await settled(env, w, answers, tag)


def test_a_report_that_settles_at_the_same_moment(monkeypatch):
    async def body(env):
        await sc_report_first(env)
        await sc_request_first(env)
    room_case(monkeypatch, body, "lrfs", secret=lf.SECRET)


# == 7. the release fails ===========================================================

async def sc_release_fails(env, table_sql, planted):
    """A statement of the step fails: it is rolled back, one line is printed,
    and the route answers as it does without the step."""
    tag = "FAILS at %s" % table_sql.split()[0]
    w = await left(env, "ovt")
    lines = []
    with pytest.MonkeyPatch.context() as m, env.rewriting(table_sql, planted) as hits:
        m.setattr(main, "print", lambda *a, **k: lines.append(" ".join(str(x) for x in a)), raising=False)
        await kept(env, w, HALF_A_MINUTE, tag)
    assert len(hits) == 1, (tag, hits)
    assert len([l for l in lines if l.startswith("[LEASE] left-room release failed for ")]) == 1, (tag, lines)
    await freed(env, w, tag + ": control")


def test_a_failed_release_leaves_the_route_as_it_was(monkeypatch):
    async def body(env):
        await sc_release_fails(env, "SELECT 1 FROM queue_leases l, players p",
                               "SELECT 1 FROM queue_leases_absent l, players p")
        await sc_release_fails(env, "DELETE FROM queue_leases l USING players p",
                               "DELETE FROM queue_leases_absent l USING players p")
    room_case(monkeypatch, body, "lrff")


# == 8. STATIC ======================================================================

FIRST_IN = ("queue_join", "team_queue_join", "ovt_queue_join", "ffa_queue_join",
            "_lobby_create_impl", "_lobby_join_impl", "ffa_lobby_create", "ffa_lobby_join")
STEP = "await _left_room_free(request, db, req.steam_id)"
# Every function that takes the enrolment's identity key, and who runs the step
# before it: itself, its route (the cores), or it is the step.
GATED = {
    "queue_join": "itself", "team_queue_join": "itself", "ovt_queue_join": "itself",
    "ffa_queue_join": "itself", "invite_accept": "itself",
    "_lobby_create_core": "_lobby_create_impl, invite_send",
    "_lobby_join_core": "_lobby_join_impl, invite_accept",
    "_ffa_lobby_create_core": "ffa_lobby_create, invite_send",
    "_ffa_lobby_join_core": "ffa_lobby_join, invite_accept",
    "_left_room_free": "the step",
}


def step_problems(src):
    fns = {n.name: n for n in ast.parse(src).body if isinstance(n, ast.AsyncFunctionDef)}

    def texts(name):
        body = fns[name].body
        doc = isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
        return [ast.unparse(st) for st in body[1 if doc else 0:]]
    out = [name for name in FIRST_IN if texts(name)[0] != STEP]
    accept, send = texts("invite_accept"), texts("invite_send")
    step = "await _left_room_free(request, db, me['steam_id'])"
    if step not in accept or accept[accept.index(step) + 1] != "await _enrollment_identity_gate(db, me['steam_id'])":
        out.append("invite_accept")
    challenge = [i for i, t in enumerate(send) if t.endswith(step)]
    if (len(challenge) != 1 or send[challenge[0]] != "if not (req.lobby_id or '').strip():\n    " + step
            or not send[challenge[0] + 1].startswith("await _mail_lock_identities(")):
        out.append("invite_send")
    gated = {name for name, fn in fns.items() for c in ast.walk(fn)
             if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_enrollment_identity_gate"}
    out += sorted(gated ^ set(GATED))
    return out


def test_the_step_stands_first_in_its_routes():
    with open(MAIN_PY, encoding="utf-8") as fh:
        src = fh.read()
    assert step_problems(src) == []
    # Planted: the step after another statement, and a new route with the key alone.
    moved = src.replace("    " + STEP + "\n    entry = await _ffa_lobby_join_core(req, request, db)\n",
                        "    entry = await _ffa_lobby_join_core(req, request, db)\n    " + STEP + "\n")
    assert moved != src and step_problems(moved) == ["ffa_lobby_join"]
    planted = src + ("\n\nasync def _planted_enrol(req, request, db):\n"
                     "    await _enrollment_identity_gate(db, req.steam_id)\n")
    assert step_problems(planted) == ["_planted_enrol"]


# == 9. MUTANTS =====================================================================
#
# A mutant takes out exactly one rule. `sql`: the text is replaced in every
# statement that holds it (the first read and the DELETE carry the same proof;
# the refusal's read carries it too, where the row says so). `code`: one
# function of main.py rebuilt from its source. Each is red at the named
# assertion of the named case (lf.red_at), and the case is run again without it.

ONLY_A = "_b.present_at <"          # in the first read and the DELETE, not in the refusal's read
SQL_MUTANTS = (
    # (rule taken out, old, new, where, case, marker)
    ("the lease not renewed after the last beat", "_b.present_at > l.renewed_at",
     "_b.present_at > l.acquired_at", None, sc_renewed_after_the_beat, "KEPT renewed after the last beat"),
    ("a beat since the lease", "_b.present_at > l.renewed_at", "_b.present_at IS NOT NULL", None,
     sc_no_beat_since_the_lease, "KEPT no beat since the lease"),
    ("his own beat", "_b.player_id = l.player_id", "_b.player_id IS NOT NULL", None,
     sc_young_beat, "KEPT young beat"),
    ("the room by its name, not by the series the beat names", "_b.player_id = l.player_id",
     "_b.player_id = l.player_id AND _b.series_id = _s.id", None, sc_second_series, "SECOND SERIES"),
    ("the lease's group is that series", " AND _s.id = l.group_id", "", None,
     sc_lobby_lease, "KEPT a lobby's lease"),
    ("the lease's mode is that series'", "_s.mode = l.mode AND ", "", None,
     sc_another_mode, "KEPT a free-for-all lease"),
    ("the room holds seats", " AND _s.hold_v2 AND", " AND", None, sc_no_flag, "KEPT no flag"),
    ("the room the series is in", "_s.hold_room = _s.photon_room_id", "_s.hold_room IS NOT NULL", None,
     sc_another_room, "KEPT the series is in another room"),
    ("no live held seat", "_h.held_until > clock_timestamp()",
     "_h.held_until > clock_timestamp() + INTERVAL '1 day'", ONLY_A, sc_held_seat, "KEPT held seat"),
    ("a hold past its end does not count", " AND _h.held_until > clock_timestamp()", "", ONLY_A,
     sc_held_seat, "FREED the hold is past its end"),
)
STRICT_A = "await _strict_steam_session_ok(request, steam_id, db):"
AWAY = "n = min(n, max(1, LF_AWAY_PINGS_RELEASE - row[\"away_pings\"]))"
YOUNG = "if row[\"left_but_age\"] and await _strict_steam_session_ok(request, row[\"steam_id\"], db):"
CODE_MUTANTS = (
    # (rule taken out, function, old, new, case, marker)
    ("the session is current", "_left_room_free", STRICT_A,
     "await _session_seat(request, db) == steam_id:", sc_lapsed_session, "KEPT lapsed session"),
    ("the session is his", "_left_room_free", STRICT_A, "True:", sc_another_session,
     "KEPT another session"),
    ("the words for a young beat", "_held_seat_refusal", YOUNG, "if False:", sc_young_beat,
     "KEPT young beat"),
    ("half a minute only for a current session", "_held_seat_refusal", YOUNG, "if row[\"left_but_age\"]:",
     sc_lapsed_session, "KEPT lapsed session"),
    ("the words for a held seat", "_held_seat_refusal", "if row[\"held\"]:", "if False:",
     sc_held_seat, "KEPT held seat"),
    ("the away pings counted", "_held_seat_refusal", AWAY, "pass", sc_two_away_pings,
     "WORDS after two away pings"),
    ("the smaller of the two", "_held_seat_refusal", AWAY,
     "n = max(1, LF_AWAY_PINGS_RELEASE - row[\"away_pings\"])", sc_rest_is_shorter,
     "WORDS the lease's rest is shorter"),
    ("pings count with his own session alone", "_held_seat_refusal",
     "if await _session_seat(request, db) == row[\"steam_id\"]:", "if True:", sc_another_session,
     "KEPT another session"),
    ("no words about a round that had just started", "_held_seat_text", "if in_series:", "if False:",
     sc_two_away_pings, "WORDS after two away pings"),
)


@pytest.mark.parametrize("mode", ["ovt", "team"])
def test_mutants_of_the_proof_red_with_control_green(monkeypatch, mode):
    async def body(env):
        for rule, old, new, where, sc, marker in SQL_MUTANTS:
            with env.rewriting(old, new, where=where) as hits:
                assert await lf.red_at(marker, sc, env, mode), ("not red", rule)
            assert hits, ("the mutant reached no statement", rule)
            await sc(env, mode)                                      # control
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_LEFT_ROOM_QUIET_S", 5)
            assert await lf.red_at("KEPT young beat", sc_young_beat, env, mode), "not red: the quiet time"
        await sc_young_beat(env, mode)                               # control
    room_case(monkeypatch, body, "lrfm%s" % mode[0])


@pytest.mark.parametrize("mode", ["ovt", "team"])
def test_mutants_of_the_code_red_with_control_green(monkeypatch, mode):
    async def body(env):
        for rule, name, old, new, sc, marker in CODE_MUTANTS:
            mutant = lf._mutant_fn(main, name, old, new)
            with pytest.MonkeyPatch.context() as m:
                m.setattr(main, name, mutant)
                assert await lf.red_at(marker, sc, env, mode), ("not red", rule)
            await sc(env, mode)                                      # control
    room_case(monkeypatch, body, "lrfc%s" % mode[0])


async def _no_step(request, db, steam_id):
    return None


def test_mutant_without_the_step_every_route_refuses(monkeypatch):
    """The step taken out: each route of case 1 is red at its own answer. The
    1v2 queue join answers 200 there and keeps the seat: red at the lease."""
    async def body(env):
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_left_room_free", _no_step)
            for mode in ("ovt", "team"):
                for what, target in LEFT_CASES:
                    assert await lf.red_at("LEFT %s: %s %s" % (mode, what, target),
                                           sc_left, env, mode, what, target), (mode, what, target)
        await sc_left(env, "ovt", "queue", "ovt")                    # control
    room_case(monkeypatch, body, "lrfn")


def test_mutant_without_the_commit_the_settling_report_deadlocks(monkeypatch):
    """The step without its own commit holds the lease row while the route waits
    for the report's rows: PostgreSQL ends one of the two (40P01)."""
    async def body(env):
        mutant = lf._mutant_fn(main, "_left_room_free", "await db.commit()", "await db.flush()")
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_left_room_free", mutant)
            assert await lf.red_at(SETTLED, sc_report_first, env), "not red: the commit"
        await sc_report_first(env)                                   # control
    room_case(monkeypatch, body, "lrfd", secret=lf.SECRET)


def test_mutant_a_delete_without_the_proof_takes_the_new_seat(monkeypatch):
    """The DELETE trusting the first read: the late request takes the lease that
    the other one got in the meantime."""
    async def body(env):
        with pytest.MonkeyPatch.context() as m:
            m.setattr(main, "_LEFT_ROOM_FREE_SQL",
                      "DELETE FROM queue_leases l USING players p"
                      " WHERE p.steam_id = :sid AND p.id = l.player_id AND CAST(:quiet_s AS integer) > 0"
                      " RETURNING l.mode, l.group_id")
            assert await lf.red_at("LATE REQUEST", sc_held_between_read_and_key, env, "ovt"), \
                "not red: the DELETE's own proof"
        await sc_held_between_read_and_key(env, "ovt")               # control
    room_case(monkeypatch, body, "lrfp")
