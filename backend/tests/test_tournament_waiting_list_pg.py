"""TOURNAMENT-SETTLE, the waiting list, on PostgreSQL (tour_frame_pg, CF_TEST_PG_DSN;
the data invented). Who waits is told so at the lock; who is called up after it is
told that too, and without that message a miss costs no penalty. A sign-up ends at
the close itself."""
import json
from datetime import timedelta

import pytest

import main
import tour_frame_pg as F
import tournament_noshow
import tournaments
from inv_pg import Req, case
from schemas import TournamentSignupRequest
from test_tournament_ban_deadline_pg import _dq, _misses

KEY = "waiting-list-test"


def _run(monkeypatch, body):
    case(monkeypatch, body, prefix="twl")


async def _dms(env, p):
    return await env.conn.fetch("SELECT * FROM pending_dms WHERE steam_id = $1 ORDER BY id", p.sid)


async def _links(env, tid, kind):
    return await env.conn.fetch("SELECT * FROM tournament_notices WHERE tournament_id = $1"
                                " AND notice_type = $2", tid, kind)


async def _ack(env, dm_id, undeliverable=False):
    """The bot's answer about one message, through the route it uses."""
    env.mp.setenv("API_SECRET_KEY", KEY)
    body = main._PendingDmAck(dm_ids=[str(dm_id)], undeliverable=undeliverable)
    await env.ok(lambda db: main.ack_pending_dms(body, x_internal_key=KEY, db=db))


# -- called up after the lock ----------------------------------------------------

async def _called_up(env, kind, start=None):
    """A locked tournament of two and one who waits; the first one leaves."""
    tid = await F._tournament(env, "locked", kind)
    start = start or F._now().replace(microsecond=0) + F.DAY
    await env.conn.execute("UPDATE tournaments SET scheduled_start_ts = $2 WHERE id = $1", tid, start)
    leaver, stays, waits = [await env.player(n) for n in ("Leaver Name", "Stays Name", "Waits Name")]
    a, b = await F._signup(env, tid, leaver), await F._signup(env, tid, stays)
    c = await F._signup(env, tid, waits, speculative=True)
    mid = await F.match(env, tid, "W", 1, 0, a, b, "pending", kind=kind)
    got, _ = await F._call(env, lambda db: tournaments._handle_leaving_signup(db, tid, a))
    assert got[0] == "ok", got
    assert await env.conn.fetchval("SELECT p1_signup_id FROM tournament_matches WHERE id = $1", mid) == c
    return tid, start, leaver, stays, waits


@pytest.mark.parametrize("kind", ["sync", "async"])
def test_the_one_called_up_gets_one_message_that_says_when_and_how_to_say_no(monkeypatch, kind):
    async def body(env):
        tid, start, leaver, stays, waits = await _called_up(env, kind)
        (dm,) = await _dms(env, waits)
        said = dm["content"]
        label = "Sync" if kind == "sync" else "Async"
        assert said.startswith(f"You are in: a place in the {label} tournament became free"), said
        assert ("<t:%d:F>" % start.timestamp() in said and "Have ROUNDS open" in said) == (kind == "sync"), said
        assert "press Forfeit in the game (F5, Tournaments) for each of your matches when it is ready" in said, said
        assert "That costs no penalty." in said, said
        assert ("closed when the time for it is over, you can be out of the whole tournament, and that counts as "
                "a no-show." in said), said
        assert not [n for n in ("Leaver", "Stays", "Waits") if n in said], said
        assert dm["delivered_at"] is None and not dm["undeliverable"]
        assert await _dms(env, leaver) == await _dms(env, stays) == []
        (link,) = await _links(env, tid, "called_up")
        assert link["player_id"] == waits.id and json.loads(link["payload"]) == {"dm_id": dm["id"]}
        assert link["notified_at"] is not None           # the bot's notice feed reads the open ones only
    _run(monkeypatch, body)


@pytest.mark.parametrize("kind,first,order", [
    ("sync", "A match waits 10 minutes from the moment it is ready.",
     ("you are both asked who goes on, if you were both there: 10 minutes later, or as soon as one of you is gone.",
      "has the game open", "leads the series",
      "missed the smaller share of tournaments")),
    ("async", "A match is open for 7 days from the moment it is ready.",
     ("leads the series", "answered the check-in or has the game open, if the other did neither",
      "you can both be asked who goes on", "missed the smaller share of tournaments"))])
def test_the_one_called_up_reads_the_time_of_a_match_and_what_decides_behind_it(monkeypatch, kind, first, order):
    """The lengths the server uses, and the order of _resolve_overdue_match for this kind of tournament."""
    async def body(env):
        _tid, _start, _leaver, _stays, waits = await _called_up(env, kind)
        (dm,) = await _dms(env, waits)
        said = dm["content"]
        assert first in said and "For 45 minutes after a game of the match the time decides nothing." in said, said
        at = [said.find(words) for words in order]
        assert -1 not in at and at == sorted(at), (at, said)
        assert len(said) <= 2000, len(said)              # Discord's own limit for one message
        # control: the numbers in the words are those the server counts with
        assert (tournaments.MATCH_READY_GRACE_SECONDS * 2, tournaments.ASYNC_MATCH_DEADLINE_DAYS,
                tournaments.IN_PLAY_MINUTES, tournament_noshow.SHORT_WAIT_MINUTES) == (600, 7, 45, 10)
    _run(monkeypatch, body)


def test_the_losers_bracket_is_named_where_there_is_one():
    from types import SimpleNamespace
    words = "after the first loss you still have one in the losers' bracket"
    for kind in ("sync", "async"):
        for fmt, there in (("double_elim_bo3", True), ("single_elim_bo3", False)):
            said = tournaments._called_up_text(SimpleNamespace(kind=kind, format=fmt, scheduled_start_ts=F._now(),
                                                               default_start_ts=None))
            assert (words in said) == there, said


@pytest.mark.parametrize("again", [True, False])
def test_forfeit_costs_no_penalty_only_for_the_match_it_is_pressed_for(monkeypatch, again):
    """What the message says of Forfeit, by the server: q was told, gives up his first match, and drops into the
    losers' bracket. That match he gives up too, or leaves alone."""
    async def body(env):
        w = await F.world(env, past=-F.DAY)
        other = await env.conn.fetchval("SELECT id FROM tournament_matches WHERE tournament_id = $1"
                                        " AND round = 1 AND slot_idx = 1", w.tid)
        low = await F.match(env, w.tid, "L", 2, 0, None, None, "pending", prereqs=[w.mid, other], roles=["L", "L"])

        async def tell(db):
            await tournaments._tell_called_up(db, await tournaments._get_tournament(db, w.tid), w.q.id)
        got, _ = await F._call(env, tell)
        assert got[0] == "ok", got
        (dm,) = await _dms(env, w.q)
        await _ack(env, dm["id"])
        await env.conn.execute("UPDATE pending_dms SET delivered_at = delivered_at - INTERVAL '1 minute'")
        await F.conceded(w, "q")
        await F.tick(w)
        assert (await F.row(w))["winner_signup_id"] == w.sp and await _misses(w, "q") == (0.0, 1, 0)
        n = await F.row(w, low)
        assert (n["status"], n["p1_signup_id"]) == ("ready", w.sq), dict(n)
        w.mid = low
        if again:
            await F.conceded(w, "q")
        else:
            await F.overdue(w, low)
        await env.conn.execute("UPDATE tournament_signups SET ready_at = NOW() WHERE id = $1", w.ss)
        await F.tick(w)
        assert (await F.row(w))["winner_signup_id"] == w.ss
        assert await _misses(w, "q") == ((0.0, 1, 0) if again else (1.0, 1, 1))
    _run(monkeypatch, body)


@pytest.mark.parametrize("first", ["given up", "left alone"])
def test_the_message_is_compared_with_the_match_that_marked_the_seat(monkeypatch, first):
    """The message reaches q right behind the end of his first match, and his next match ends later. He gave the first
    one up and leaves the next alone: that one marks him, and he was told before it, so it is a miss. He left the first
    one alone: it marked him and he was not told before it, and the next only ends as it opens, so it is none."""
    async def body(env):
        given = first == "given up"
        w = await F.world(env, past=-F.DAY if given else F.H)
        other = await env.conn.fetchval("SELECT id FROM tournament_matches WHERE tournament_id = $1"
                                        " AND round = 1 AND slot_idx = 1", w.tid)
        low = await F.match(env, w.tid, "L", 2, 0, None, None, "pending", prereqs=[w.mid, other], roles=["L", "L"])

        async def tell(db):
            await tournaments._tell_called_up(db, await tournaments._get_tournament(db, w.tid), w.q.id)
        got, _ = await F._call(env, tell)
        assert got[0] == "ok", got
        (dm,) = await _dms(env, w.q)
        if given:
            await F.conceded(w, "q")
        else:
            await F.present(w, "p")
        await F.tick(w, ["_apply_no_show_forfeits"])     # the first match alone: the next is not open yet
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp) and await _dq(w, "q") == (not given, False)
        await _ack(env, dm["id"])
        await env.conn.execute("UPDATE pending_dms SET delivered_at = $2 WHERE id = $1", dm["id"],
                               m["ended_at"] + timedelta(milliseconds=1))
        await F.tick(w)
        if given:
            assert (await F.row(w, low))["status"] == "ready"
            await F.overdue(w, low)
            await env.conn.execute("UPDATE tournament_signups SET ready_at = NOW() WHERE id = $1", w.ss)
            await F.tick(w)
        n = await F.row(w, low)
        assert (n["status"], n["winner_signup_id"], n["started_at"] is not None) == ("forfeit", w.ss, given), dict(n)
        assert n["ended_at"] > m["ended_at"] + timedelta(milliseconds=1) and await _dq(w, "q") == (True, False)
        stored = await env.conn.fetchval("SELECT missed_90d FROM player_tournament_penalty WHERE player_id = $1", w.q.id)
        assert (stored, await _misses(w, "q")) == ((1, (1.0, 1, 1)) if given else (0, (0.0, 1, 0)))
    _run(monkeypatch, body)


async def _missed_by_q(env, before=None, after=None, there="p"):
    """q was called up and does not come to the match, and with there="" p does not
    either; `before` and `after` the tick that decides it, something becomes of the
    message."""
    w = await F.world(env)

    async def tell(db):
        await tournaments._tell_called_up(db, await tournaments._get_tournament(db, w.tid), w.q.id)
    got, _ = await F._call(env, tell)
    assert got[0] == "ok", got
    (dm,) = await _dms(env, w.q)
    if before:
        await before(dm["id"])
    if there:
        await F.present(w, there)
    await F.tick(w)
    m = await F.row(w)                                   # the match itself ends as ever
    assert m["status"] == ("forfeit" if there else "double_forfeit") and await _dq(w, "q") == (True, False)
    assert not there or m["winner_signup_id"] == w.sp
    stored = await env.conn.fetchval("SELECT missed_90d FROM player_tournament_penalty WHERE player_id = $1", w.q.id)
    if after:
        await after(dm["id"])
    return stored, await _misses(w, "q")


@pytest.mark.parametrize("there", ["p", ""])
def test_a_miss_counts_when_the_message_was_sent_before_it(monkeypatch, there):
    """Also in the rate that is stored with the loss, and also when neither came: the end stands before the count."""
    async def body(env):
        async def sent(i):
            await _ack(env, i)
            await env.conn.execute("UPDATE pending_dms SET delivered_at = delivered_at - INTERVAL '1 minute'"
                                   " WHERE id = $1", i)
        assert await _missed_by_q(env, sent, there=there) == (1, (1.0, 1, 1))
    _run(monkeypatch, body)


@pytest.mark.parametrize("there", ["p", ""])
def test_no_miss_counts_when_the_message_was_sent_while_the_tick_decided(monkeypatch, there):
    """The match ends at the moment that the tick read, and the message goes out behind it: the rate that is stored
    with the loss counts no miss, as no later count does; also when neither came."""
    async def body(env):
        sent = []

        async def meanwhile(i):
            real = tournaments._evidence

            async def read(db, p1, p2, due):
                got = await real(db, p1, p2, due)
                if not sent:
                    sent.append(await _ack(env, i))
                return got
            monkeypatch.setattr(tournaments, "_evidence", read)
        assert await _missed_by_q(env, meanwhile, there=there) == (0, (0.0, 1, 0))
        assert sent, "the message did not go out while the tick decided"
    _run(monkeypatch, body)


@pytest.mark.parametrize("why", ["not sent yet", "could not be sent", "sent after the match was lost",
                                 "sent as the match was lost", "no record"])
def test_a_miss_costs_no_penalty_when_the_player_was_not_told(monkeypatch, why):
    """`could not be sent` is how it ends for a player with no linked Discord or
    with closed messages: the bot gives the message up, and the row says so."""
    async def body(env):
        async def refused(i):
            await _ack(env, i, undeliverable=True)
            assert await env.conn.fetchval("SELECT delivered_at IS NOT NULL FROM pending_dms WHERE id = $1", i)
            await env.conn.execute("UPDATE pending_dms SET delivered_at = delivered_at - INTERVAL '1 minute'"
                                   " WHERE id = $1", i)

        async def late(i, ms=1):
            await _ack(env, i)
            # right behind the loss, and long before the rate is asked for again
            await env.conn.execute("UPDATE pending_dms SET delivered_at = (SELECT ended_at + $2::interval"
                                   " FROM tournament_matches WHERE status = 'forfeit') WHERE id = $1",
                                   i, timedelta(milliseconds=ms))

        async def then(i):
            await late(i, 0)

        async def gone(i):
            await env.conn.execute("DELETE FROM pending_dms WHERE id = $1", i)
        before, after = {"not sent yet": (None, None), "could not be sent": (refused, None),
                         "sent after the match was lost": (None, late), "sent as the match was lost": (None, then),
                         "no record": (gone, None)}[why]
        assert await _missed_by_q(env, before, after) == (0, (0.0, 1, 0))
    _run(monkeypatch, body)


@pytest.mark.parametrize("opened", [None, False, True])
def test_a_marked_seat_without_a_lost_match_that_was_open_has_no_miss(monkeypatch, opened):
    """q was told a minute ago and his seat is marked. Without a match of his that ended, or with one that ended as it
    opened, there is nothing that he missed, however often the rate is asked for. Control: one that had been open."""
    async def body(env):
        w = await F.world(env, past=-F.DAY)

        async def tell(db):
            await tournaments._tell_called_up(db, await tournaments._get_tournament(db, w.tid), w.q.id)
        got, _ = await F._call(env, tell)
        assert got[0] == "ok", got
        (dm,) = await _dms(env, w.q)
        await _ack(env, dm["id"])
        await env.conn.execute("UPDATE pending_dms SET delivered_at = delivered_at - INTERVAL '1 minute'")
        await env.conn.execute("UPDATE tournament_signups SET forfeited = TRUE WHERE id = $1", w.sq)
        if opened is not None:
            await env.conn.execute(
                "UPDATE tournament_matches SET status = 'forfeit', winner_signup_id = $2, ended_at = NOW(),"
                " started_at = CASE WHEN $3 THEN started_at END WHERE id = $1", w.mid, w.sp, opened)
        assert await _misses(w, "q") == ((1.0, 1, 1) if opened else (0.0, 1, 0))
        assert await _misses(w, "q") == ((1.0, 1, 1) if opened else (0.0, 1, 0))
    _run(monkeypatch, body)


# -- at the lock -------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["async", "sync"])
def test_the_lock_tells_each_one_who_waits_once(monkeypatch, kind):
    """The sync one is locked by the force path, which asks for no agreed time."""
    async def body(env):
        tid = await F._tournament(env, "voting", kind)
        await env.conn.execute("UPDATE tournaments SET min_players = 8, max_players = 8 WHERE id = $1", tid)
        inside, waits, banned = await env.players(8), await env.players(2), await env.player()
        for x in inside:
            await F._signup(env, tid, x)
        for x in (*waits, banned):
            await F._signup(env, tid, x, speculative=True)
        await env.conn.execute("INSERT INTO player_bans (steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
                               " VALUES ($1, 'frame', '1', NOW() - INTERVAL '1 hour', NOW() + INTERVAL '1 day')",
                               banned.sid)

        async def lock(db):
            t = await tournaments._get_tournament(db, tid)
            return await tournaments.lock_tournament(db, t, force=kind == "sync")

        async def counts():
            return [[len(await _dms(env, x)) for x in who] for who in (inside, waits, [banned])]
        got, printed = await F._call(env, lock)
        assert got == ("ok", True), (got, printed)
        assert await counts() == [[0] * 8, [1, 1], [0]], printed
        said = (await _dms(env, waits[0]))[0]["content"]
        label = "Sync" if kind == "sync" else "Async"
        assert said.startswith(f"The {label} tournament is full, and you are on the waiting list."), said
        assert "You have no match now" in said and "you move up and get a message here" in said, said
        links = await _links(env, tid, "waiting_list")
        assert {r["player_id"] for r in links} == {x.id for x in waits} and all(r["notified_at"] for r in links)
        # the lock once more, from the start: nobody is told twice
        await env.conn.execute("DELETE FROM tournament_matches WHERE tournament_id = $1", tid)
        await env.conn.execute("UPDATE tournaments SET status = 'voting' WHERE id = $1", tid)
        got, printed = await F._call(env, lock)
        assert got == ("ok", True), (got, printed)
        assert await counts() == [[0] * 8, [1, 1], [0]], printed
    _run(monkeypatch, body)


# -- signing up at the close ---------------------------------------------------------

@pytest.mark.parametrize("kind", ["async", "sync"])
def test_a_sign_up_at_or_after_the_close_is_refused_before_the_tick_locks(monkeypatch, kind):
    async def body(env):
        early, late = await env.players(2)
        await env.conn.execute("UPDATE players SET discord_id = '9' || steam_id WHERE id = ANY($1::uuid[])",
                               [early.id, late.id])
        tid = await F._tournament(env, "voting", kind)
        start = F._now().replace(microsecond=0) + 3 * F.DAY

        async def closes(at):
            await env.conn.execute("UPDATE tournaments SET lock_at = $2, default_start_ts = $3 WHERE id = $1",
                                   tid, at, start)

        async def sign_up(p):
            req = TournamentSignupRequest(steam_id=p.sid, slot_ts=[start] if kind == "sync" else [])
            got, _ = await F._call(env, lambda db: tournaments.signup(tid, req, Req(p.sid), db))
            return got

        async def signed():
            rows = await env.conn.fetch("SELECT player_id FROM tournament_signups WHERE tournament_id = $1", tid)
            return {r["player_id"] for r in rows}
        await closes(F._now() + F.H)
        assert (await sign_up(early))[0] == "ok" and await signed() == {early.id}
        at = F._now() - timedelta(seconds=1)
        await closes(at)
        assert await env.conn.fetchval("SELECT status FROM tournaments WHERE id = $1", tid) == "voting"
        label = "Sync" if kind == "sync" else "Async"
        assert await sign_up(late) == ("http", 400, f"Sign-ups for the {label} tournament closed at {at:%H:%M} UTC.")
        assert await signed() == {early.id}
        assert await env.conn.fetchval("SELECT count(*) FROM tournament_time_votes WHERE player_id = $1", late.id) == 0
        assert (await sign_up(early))[0] == "ok"         # who is in already gets the answer of before
        await closes(F._now() + 7 * F.DAY)               # moved back a week: open again
        assert (await sign_up(late))[0] == "ok" and await signed() == {early.id, late.id}
        # behind the tick's lock everybody reads the same, who is in already too, and his place stands
        await env.conn.execute("UPDATE tournaments SET status = 'locked' WHERE id = $1", tid)
        assert await sign_up(early) == ("http", 400, "Tournament not accepting signups (status=locked)")
        assert await signed() == {early.id, late.id}
    _run(monkeypatch, body)
