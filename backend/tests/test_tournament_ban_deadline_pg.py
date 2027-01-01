"""TOURNAMENT-SETTLE part 3, on PostgreSQL (tour_frame_pg, CF_TEST_PG_DSN; the
data invented). A player whose account was banned, for however long, when a
match's deadline went off is out of the tournament, and that is no no-show. A ban
that begins later, while the match is still open, costs him this match and no
more. Any other ban costs him nothing here: nothing decides on it earlier, and the
match's series keeps its score. The games themselves: test_tournament_ban_play_pg.py."""
import ast
import asyncio
import inspect
import json
import os
import re
import uuid
from datetime import timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

import main
import tour_frame_pg as F
import tournament_noshow as noshow
import tournaments
from inv_pg import case
from test_ban_record_tournament_rows_pg import _remove


def _run(monkeypatch, body):
    case(monkeypatch, body, prefix="tser")


async def _misses(w, who):
    """The no-show count of the account as the next signup would read it."""
    pid = getattr(w, who).id

    async def go(db):
        return await tournaments._recompute_player_penalty(db, pid)
    got, _ = await F._call(w.env, go)
    assert got[0] == "ok", got
    r = await w.env.conn.fetchrow("SELECT signups_90d, missed_90d FROM player_tournament_penalty"
                                  " WHERE player_id = $1", pid)
    return got[1], r["signups_90d"], r["missed_90d"]


async def _dq(w, who):
    r = await w.env.conn.fetchrow("SELECT forfeited, disqualified_at FROM tournament_signups WHERE id = $1",
                                  getattr(w, "s" + who))
    return r["forfeited"], r["disqualified_at"] is not None


# -- at the deadline ---------------------------------------------------------------

def test_banned_for_an_hour_at_the_deadline_is_out_of_the_tournament_and_no_no_show(monkeypatch):
    async def body(env):
        w = await F.world(env)
        other = await env.conn.fetchval("SELECT id FROM tournament_matches WHERE tournament_id = $1"
                                        " AND round = 1 AND slot_idx = 1", w.tid)
        # his later match: the losers of both first matches
        later = await F.match(env, w.tid, "L", 2, 0, None, None, "pending", prereqs=[w.mid, other], roles=["L", "L"])
        await F.leads(w, "q")
        await F.present(w, "q")                          # there, and leading: it does not help him
        await F.ban(w, "q", hours=1)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp)
        assert await _dq(w, "q") == (True, True) and await _dq(w, "p") == (False, False)
        n = await F.row(w, later)
        assert (n["status"], n["winner_signup_id"]) == ("forfeit", w.ss), dict(n)
        assert (await F.row(w, w.nxt))["status"] == "ready"
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty") == 0
        assert await _misses(w, "q") == (0.0, 1, 0)
    _run(monkeypatch, body)


def test_control_an_absent_seat_is_a_miss(monkeypatch):
    async def body(env):
        w = await F.world(env)
        await F.present(w, "p")
        await F.tick(w)
        assert await _dq(w, "q") == (True, False)
        assert await _misses(w, "q") == (1.0, 1, 1)
    _run(monkeypatch, body)


def test_both_banned_at_the_deadline_are_both_out(monkeypatch):
    async def body(env):
        w = await F.world(env)
        for x in "pq":
            await F.ban(w, x, hours=1)
        await F.tick(w)
        assert (await F.row(w))["status"] == "double_forfeit"
        assert await _dq(w, "p") == await _dq(w, "q") == (True, True)
        assert await _misses(w, "p") == await _misses(w, "q") == (0.0, 1, 0)
        n = await F.row(w, w.nxt)
        assert (n["status"], n["winner_signup_id"]) == ("forfeit", w.sr)
    _run(monkeypatch, body)


# -- what the two players read -----------------------------------------------------------

async def _told(w, who):
    """(kind, why he is out or None, the match) of each result message to `who`."""
    rows = await w.env.conn.fetch("SELECT notice_type, payload FROM tournament_notices WHERE tournament_id = $1"
                                  " AND player_id = $2 AND notice_type <> 'match_ready' ORDER BY created_at",
                                  w.tid, getattr(w, who).id)
    said = [(r["notice_type"], json.loads(r["payload"])) for r in rows]
    return [(kind, p.get("out"), p["match_id"]) for kind, p in said]


async def _causes(w):
    """The cause words that the result messages of this match carry."""
    rows = await w.env.conn.fetch("SELECT payload::jsonb ->> 'cause' AS c FROM tournament_notices"
                                  " WHERE payload::jsonb ->> 'match_id' = $1 AND payload::jsonb ? 'resolution'",
                                  str(w.mid))
    return {r["c"] for r in rows}


# the deadline finds q ... -> what q reads. p is there or leads, but for the last two.
READS = {"banned": ("match_lost_out", "ban"), "away": ("match_lost_out", "absent"),
         "there": ("match_lost_lb", None), "banned since": ("match_lost_lb", None),
         "away, and p too": ("match_lost_out", "absent"), "banned, and p too": ("match_lost_out", "ban")}


@pytest.mark.parametrize("name", list(READS))
def test_who_is_out_reads_that_he_is_out_and_why_and_reads_it_once(monkeypatch, name):
    """q has a match in the losers' bracket behind this one. Who is out never plays it; who only lost
    this match reads that he goes on. A marked carrier of a double forfeit does not read that he advances. A ban
    since the deadline is told as one, by the word that the short ask uses for it."""
    async def body(env):
        w = await F.world(env)
        other = await env.conn.fetchval("SELECT id FROM tournament_matches WHERE tournament_id = $1"
                                        " AND round = 1 AND slot_idx = 1", w.tid)
        later = await F.match(env, w.tid, "L", 2, 0, None, None, "pending", prereqs=[w.mid, other], roles=["L", "L"])
        both = name.endswith("p too")
        if not both:
            await F.leads(w, "p")
        if name == "there":
            await F.present(w, "q")
        elif name == "banned since":
            await F.ban(w, "q", frm=-0.5)
        elif name.startswith("banned"):
            for x in "pq" if both else "q":
                await F.ban(w, x)
        await F.tick(w)
        await F.tick(w)
        kind, why = READS[name]
        assert await _told(w, "q") == [(kind, why, str(w.mid))]
        assert await _causes(w) == ({"nostart_ban"} if name == "banned since" else {None})
        ended = (await F.row(w, later))["winner_signup_id"] == w.ss
        assert ended == (kind == "match_lost_out"), "the match he reads of is the one the bracket has for him"
        p_reads = await _told(w, "p")
        if both:
            assert p_reads == [("match_lost_out", why, str(w.mid))]
        else:
            assert [r[0] for r in p_reads] in (["match_won_next_ready"], ["match_won_waiting"]), p_reads
    _run(monkeypatch, body)


# -- which moment counts ----------------------------------------------------------------

WHEN = {                                                 # hours from now; the deadline was one hour ago -> who loses
    "covers it and ended before the tick": (dict(frm=-3, hours=-0.5), "q, out"),
    "covers it and was lifted before the tick": (dict(frm=-3), "q, out"),
    "began after it and still runs": (dict(frm=-0.5), "q, this match"),
    "began after it and ended before the tick": (dict(frm=-0.5, hours=-0.25), "p"),
    "ended before it": (dict(frm=-3, hours=-1.5), "p"),
}


@pytest.mark.parametrize("kind", ["async", "sync"])
@pytest.mark.parametrize("when", list(WHEN))
def test_the_ban_counts_that_was_in_force_at_the_deadline_however_late_the_tick(monkeypatch, when, kind):
    async def body(env):
        span, loses = WHEN[when]
        w = await F.world(env, kind=kind)
        await F.present(w, "q")                          # q is there and p is not
        await F.ban(w, "q", **span)
        if "lifted" in when:
            await F.unban(w, "q")
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq if loses == "p" else w.sp)
        assert await _dq(w, "q") == ((True, True) if loses == "q, out" else (False, False))
        assert await _dq(w, "p") == (loses == "p", False)     # away: the ordinary mark, unless the other loses
    _run(monkeypatch, body)


@pytest.mark.parametrize("kind", ["async", "sync"])
@pytest.mark.parametrize("lead,there", [("q", ""), ("q", "q"), ("p", "p"), ("p", "")])
def test_a_ban_that_begins_behind_the_deadline_sends_the_other_one_on_at_the_next_tick(monkeypatch, lead, there, kind):
    """The last game ended half an hour ago, inside the minutes that hold the timers; the ban of q began after the
    deadline, and no game of the pair is taken any more. p goes on at once, wherever he is, also when q leads or
    was there to the last. q loses this match only: no mark, no miss. The deadline of his next match asks again."""
    async def body(env):
        w = await F.world(env, kind=kind)
        other = await env.conn.fetchval("SELECT id FROM tournament_matches WHERE tournament_id = $1"
                                        " AND round = 1 AND slot_idx = 1", w.tid)
        later = await F.match(env, w.tid, "L", 2, 0, None, None, "pending", kind=kind, prereqs=[w.mid, other],
                              roles=["L", "L"])
        await F.leads(w, lead)
        await F.game(w, ago=30 * F.MIN)
        await F.present(w, *there)
        await F.tick(w)
        assert (await F.row(w))["status"] == "ready"      # control: the minutes after the game hold it
        await F.ban(w, "q", frm=-0.25)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp)
        assert await _dq(w, "q") == await _dq(w, "p") == (False, False)
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty") == 0
        n = await F.row(w, later)
        assert (n["p1_signup_id"], n["winner_signup_id"]) == (w.sq, None), dict(n)
        await F.overdue(w, later)
        await env.conn.execute("UPDATE tournament_matches SET status = 'ready' WHERE id = $1", later)
        await F.tick(w)
        n = await F.row(w, later)
        assert (n["status"], n["winner_signup_id"]) == ("forfeit", w.ss) and await _dq(w, "q") == (True, True)
    _run(monkeypatch, body)


@pytest.mark.parametrize("kind", ["async", "sync"])
@pytest.mark.parametrize("lead", ["q", ""])
def test_two_bans_behind_the_deadline_leave_the_match_to_the_ordinary_rule(monkeypatch, lead, kind):
    """Both are banned now and neither was at the deadline: the minutes after a game hold, then the lead decides, or
    the tie rule, whose last key between two equal signups is the smaller id. Each is away by a later ban: no mark,
    no miss."""
    async def body(env):
        w = await F.world(env, kind=kind)
        if lead:
            await F.leads(w, lead)
        await F.game(w, ago=30 * F.MIN)
        for x in "pq":
            await F.ban(w, x, frm=-0.25)
        await F.tick(w)
        assert (await F.row(w))["status"] == "ready"
        await env.conn.execute("UPDATE matches SET ended_at = NOW() - INTERVAL '50 minutes' WHERE series_id = $1"
                               " AND ended_at > NOW() - INTERVAL '45 minutes'", w.sid)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == (
            ("forfeit", w.sq) if lead else ("double_forfeit", min(w.sp, w.sq, key=str))), dict(m)
        assert await F.flags(w) == (False, False)
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty") == 0
    _run(monkeypatch, body)


def test_a_ban_that_is_being_written_is_waited_for(monkeypatch):
    """Dated before the deadline, not yet committed, the account's key in its writer's hand: no read can see it, so
    the tick leaves the match alone, and the next one finds the ban. p leads and would have gone on."""
    async def body(env):
        w = await F.world(env)
        await F.leads(w, "p")
        async with env.conn.transaction():
            await env.conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", w.p.sid)
            await F.ban(w, "p", void=False)
            await F.tick(w, ["_apply_no_show_forfeits"])
            assert (await F.row(w))["status"] == "ready"
        await F.tick(w, ["_apply_no_show_forfeits"])
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq) and await _dq(w, "p") == (True, True), dict(m)
    _run(monkeypatch, body)


def test_a_late_ban_that_ends_while_the_tick_waits_counts_no_more(monkeypatch):
    """The tick's transaction began while q was banned, and the ban ended before the match was read: the clock
    says who is banned now, not the transaction. The leader goes on, as without a ban."""
    async def body(env):
        w = await F.world(env)
        await F.leads(w, "q")
        await F.ban(w, "q", frm=-0.25)

        async def waited(db, tid):
            await db.execute(text("SELECT NOW()"))
            await env.conn.execute("UPDATE player_bans SET expires_at = clock_timestamp()")
            await tournaments._apply_no_show_forfeits(db, tid)
        await F.tick(w, [waited])
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq), dict(m)
        assert await _dq(w, "q") == (False, False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("gave_up", [False, True], ids=["nobody gave up", "the other gave up"])
def test_a_ban_behind_the_deadline_does_not_wait_for_a_running_fight(monkeypatch, gave_up):
    """A fight in the match's room holds the match, a concession too. Not when one of the two is banned since: the
    report of that fight would not be taken, so there is nothing to wait for. Whom the other's concession sends on is
    the banned one, at that same tick."""
    async def body(env):
        w = await F.world(env, kind="sync")
        await F.leads(w, "q")
        if gave_up:
            await F.conceded(w, "p")
        await env.conn.execute(
            "INSERT INTO spectate_games (id, mode, source_ref, room_name, room_region, roster, fighter_target,"
            " room_capacity, spectator_cap, protocol_min, phase, started_at, last_attest_at, last_battle_at)"
            " VALUES ($1, '1v1', $2, $3, '', '', 2, 4, 5, 1, 'battle', NOW(), NOW(), NOW())",
            uuid.uuid4(), str(w.mid), (await F.row(w))["photon_room_name"])
        await F.tick(w)
        assert (await F.row(w))["status"] == "ready"      # control: the fight holds it
        await F.ban(w, "q", frm=-0.25)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq if gave_up else w.sp)
        assert await _dq(w, "q") == await _dq(w, "p") == (False, False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("past,seen", [(3, 125), (11, 0)], ids=["both fell silent", "both are still there"])
def test_two_bans_behind_the_deadline_leave_a_pair_that_was_there_its_question(monkeypatch, past, seen):
    """Decided as if neither were banned goes for the way there too: with a start time and both there as the deadline
    went off the short ask opens and runs its ten minutes, and only then the record decides. Nobody is marked."""
    async def body(env):
        w = await F.world(env, kind="sync", past=past * F.MIN)
        await F.present(w, "p", "q", ago=timedelta(seconds=seen))
        for x in "pq":
            await F.ban(w, x, frm=-0.01)
        await F.tick(w)
        assert (await F.row(w))["status"] == "noshow_ask"
        ask = await env.conn.fetchrow("SELECT * FROM tournament_noshow_asks WHERE match_id = $1", w.mid)
        assert (ask["state"], ask["ask_minutes"]) == ("asking", 10)
        await env.conn.execute("UPDATE tournament_noshow_asks SET due_at = NOW() - INTERVAL '1 minute' WHERE id = $1",
                               ask["id"])
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp)      # the earlier signup
        assert await _causes(w) == {"nostart_effort"}
        assert await _dq(w, "q") == await _dq(w, "p") == (False, False)
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty") == 0
    _run(monkeypatch, body)


@pytest.mark.parametrize("both", [False, True], ids=["their own press", "both pressed"])
@pytest.mark.parametrize("seat", ["q", "p"])
def test_a_press_of_who_is_banned_behind_the_deadline_changes_nothing(monkeypatch, seat, both):
    """A player pressed Forfeit and is banned since: the other one goes on, and the player loses this match only, as
    with either alone. With both presses it stays a single forfeit: the tie rule, by which the lead would carry them,
    is not asked."""
    async def body(env):
        stays = "p" if seat == "q" else "q"
        w = await F.world(env)
        await F.leads(w, seat)
        for x in "pq" if both else seat:
            await F.conceded(w, x)
        await F.ban(w, seat, frm=-0.25)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", getattr(w, "s" + stays))
        assert await _dq(w, "q") == await _dq(w, "p") == (False, False)
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty") == 0
    _run(monkeypatch, body)


@pytest.mark.parametrize("seat", ["q", "p"])
def test_a_concession_comes_before_a_ban_that_begins_behind_the_deadline(monkeypatch, seat):
    async def body(env):
        stays = "p" if seat == "q" else "q"
        w = await F.world(env)
        await F.conceded(w, seat)
        await F.ban(w, stays, frm=-0.5)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", getattr(w, "s" + stays))
        assert await F.flags(w) == (False, False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("kind", ["async", "sync"])
def test_the_real_deadline_is_still_on_the_row_after_a_concession(monkeypatch, kind):
    """The next match as the tick itself opens it: what it wrote as the deadline
    is what _real_deadline reads, before and after the button pulled it."""
    async def body(env):
        w = await F.world(env, kind=kind)
        await env.conn.execute("UPDATE tournament_matches SET status = 'completed', winner_signup_id = $2"
                               " WHERE id = $1", w.mid, w.sp)
        await F.tick(w)
        if kind == "sync":                               # the break before it is over
            await env.conn.execute("UPDATE tournament_matches SET scheduled_ready_at = NOW() - INTERVAL '1 second'"
                                   " WHERE id = $1", w.nxt)
            await F.tick(w, ["_flip_scheduled_matches"])
        due = (await F.row(w, w.nxt))["ready_deadline_at"]

        async def reads(db):
            return tournaments._real_deadline(await db.get(tournaments.TournamentMatch, w.nxt))
        got, _ = await F._call(env, reads)
        assert abs(got[1] - due) < timedelta(seconds=1), (got, due)
        w.mid = w.nxt
        await F.conceded(w, "p")
        assert (await F.row(w))["ready_deadline_at"] < due - F.MIN
        got, _ = await F._call(env, reads)
        assert abs(got[1] - due) < timedelta(seconds=1), (got, due)
    _run(monkeypatch, body)


# -- a concession comes before a ban ----------------------------------------------------

@pytest.mark.parametrize("past", [-3 * F.DAY, F.H], ids=["early", "late tick"])
@pytest.mark.parametrize("seat", ["q", "p"])
def test_the_one_who_gives_up_loses_to_a_banned_player_who_is_asked_again_later(monkeypatch, seat, past):
    """The button pulls the deadline to now, three days early; or it was pressed
    in time and the tick comes an hour after the deadline."""
    async def body(env):
        gone, stays = seat, "p" if seat == "q" else "q"
        w = await F.world(env, past=past)
        await F.present(w, gone)                         # there, but he gave up
        await F.conceded(w, gone)
        await F.ban(w, stays)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", getattr(w, "s" + stays)), dict(m)
        assert await _dq(w, "p") == await _dq(w, "q") == (False, False)
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty") == 0
        n = await F.row(w, w.nxt)
        assert (n["status"], n["p1_signup_id"], n["winner_signup_id"]) == ("ready", getattr(w, "s" + stays), None)
        await F.overdue(w, w.nxt)
        await F.tick(w)                                  # his own next deadline: still banned
        n = await F.row(w, w.nxt)
        assert (n["status"], n["winner_signup_id"]) == ("forfeit", w.sr)
        assert await _dq(w, stays) == (True, True) and await _dq(w, gone) == (False, False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("kind", ["async", "sync"])
@pytest.mark.parametrize("who_gave_up", ["q", "pq"])
def test_a_banned_player_who_gives_up_himself_loses_this_match_and_no_more(monkeypatch, who_gave_up, kind):
    """Before the real deadline no ban counts: it ends as any concession."""
    async def body(env):
        w = await F.world(env, kind=kind, past=-3 * F.DAY if kind == "async" else -5 * F.MIN)
        for x in who_gave_up:
            await F.conceded(w, x)
        await F.ban(w, "q")
        await F.tick(w)
        m = await F.row(w)
        assert m["status"] == ("forfeit" if who_gave_up == "q" else "double_forfeit"), dict(m)
        assert who_gave_up == "pq" or m["winner_signup_id"] == w.sp
        assert await _dq(w, "q") == await _dq(w, "p") == (False, False)
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty") == 0
    _run(monkeypatch, body)


@pytest.mark.parametrize("who_gave_up", ["q", "pq"])
def test_his_own_concession_does_not_save_him_once_the_deadline_is_over(monkeypatch, who_gave_up):
    async def body(env):
        w = await F.world(env)
        for x in who_gave_up:
            await F.conceded(w, x)
        await F.ban(w, "q")
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp)
        assert await _dq(w, "q") == (True, True) and await _dq(w, "p") == (False, False)
    _run(monkeypatch, body)


def test_a_deadline_that_comes_while_the_sweep_takes_the_keys_finds_the_ban(monkeypatch):
    """The sweep holds the match a moment before the real deadline and has the two
    accounts' keys a moment after it: the ban that stood at the deadline counts."""
    async def body(env):
        w = await F.world(env, past=-3 * F.DAY)
        await F.conceded(w, "q")
        await F.ban(w, "q")
        keys, real, due = tournaments._a_ban_is_being_written, tournaments._real_deadline, []

        async def then(db, *sigs):
            busy = await keys(db, *sigs)
            due.append(await env.conn.fetchval("SELECT clock_timestamp()"))
            return busy
        monkeypatch.setattr(tournaments, "_a_ban_is_being_written", then)
        monkeypatch.setattr(tournaments, "_real_deadline", lambda m: due[0] if due and m.id == w.mid else real(m))
        await F.tick(w, ("_apply_no_show_forfeits",))
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp) and m["ended_at"] > due[0]
        assert await _dq(w, "q") == (True, True) and await _dq(w, "p") == (False, False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("short", [False, True])
def test_two_later_bans_that_end_while_they_are_read_are_never_one_ban(monkeypatch, short):
    """Both began behind the deadline, and both end while the tick decides. One reading finds both of them: there was
    no moment with one of them alone, so nobody goes on by it: the sweep, and the step of a short ask, which stays open."""
    async def body(env):
        w = await F.world(env, kind="sync" if short else "async", past=11 * F.MIN)
        if short:
            await F.present(w, "p", "q")
            await F.tick(w)
            assert (await F.row(w))["status"] == "noshow_ask"
        for x in "pq":
            await F.ban(w, x, frm=-0.1)
        real, seen = tournaments._evidence, []

        async def read(db, p1, p2, due):
            got = await real(db, p1, p2, due)
            if not seen:
                for x in "pq":
                    await F.unban(w, x)
            seen.append(sorted(got.banned))
            return got
        monkeypatch.setattr(tournaments, "_evidence", read)
        await F.tick(w, [noshow.advance_asks if short else "_apply_no_show_forfeits"])
        assert seen == [sorted([str(w.sp), str(w.sq)])], seen
        m = await F.row(w)
        if short:
            state = await env.conn.fetchval("SELECT state FROM tournament_noshow_asks WHERE match_id = $1", w.mid)
            assert (m["status"], m["winner_signup_id"], state) == ("noshow_ask", None, "asking"), dict(m)
        else:                                            # as if neither were banned: nobody came
            assert m["status"] == "double_forfeit", dict(m)
        assert await _dq(w, "p") == await _dq(w, "q") == (False, False)      # both were kept away by a ban
    _run(monkeypatch, body)


@pytest.mark.parametrize("ago,marked", [(timedelta(seconds=60), False), (timedelta(minutes=5), True)])
def test_a_ban_that_ended_less_than_a_beat_ago_explains_the_silence(monkeypatch, ago, marked):
    """The deadline went off half a minute ago, behind the end of q's ban. A beat counts for
    READY_STALE_SECONDS: q had no time to send one, or had it for minutes and stayed away."""
    async def body(env):
        w = await F.world(env, past=timedelta(seconds=30) if ago < F.MIN * 2 else F.MIN)
        await F.present(w, "p")
        await F.ban(w, "q", void=False)
        await F.unban(w, "q", ago)
        await F.tick(w, ("_apply_no_show_forfeits",))
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp)
        assert await _dq(w, "q") == (marked, False) and await _dq(w, "p") == (False, False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("frm,to,marked", [(95, 35, False), (200, 130, True)])
def test_a_ban_of_one_minute_right_before_the_deadline_explains_the_silence(monkeypatch, frm, to, marked):
    """The deadline went off five seconds ago. q's ban began and ended before it: within the time that a beat counts,
    or, for the control, before that time."""
    async def body(env):
        w = await F.world(env, past=timedelta(seconds=5))
        await F.present(w, "p")
        await F.ban(w, "q", frm=-frm / 3600, void=False)
        await F.unban(w, "q", timedelta(seconds=to))
        await F.tick(w, ("_apply_no_show_forfeits",))
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp)
        assert await _dq(w, "q") == (marked, False) and await _dq(w, "p") == (False, False)
    _run(monkeypatch, body)


def _behind_the_clock(monkeypatch, then):
    """`then` runs once, in the other session, right behind the first statement by which
    the sweep, with the accounts' keys in hand, asks for the time. Returns the runs."""
    real, keys, armed, runs = AsyncSession.execute, tournaments._a_ban_is_being_written, [], []

    async def arm(db, *sigs):
        busy = await keys(db, *sigs)
        armed.append(True)
        return busy

    async def execute(self, statement, *a, **k):
        got = await real(self, statement, *a, **k)
        if armed and not runs and "clock_timestamp()" in str(statement):
            runs.append(str(statement))
            await then()
        return got
    monkeypatch.setattr(tournaments, "_a_ban_is_being_written", arm)
    monkeypatch.setattr(AsyncSession, "execute", execute)
    return runs


def test_two_seats_that_come_back_in_one_moment_are_read_together(monkeypatch):
    """Both were silent for longer than a beat counts. Both beat right behind the sweep's reading: it has neither of
    them there, and none of them alone, so nobody wins by it and no beat behind it counts."""
    async def body(env):
        w = await F.world(env)
        runs = _behind_the_clock(monkeypatch, lambda: F.present(w, "p", "q"))
        await F.tick(w, ("_apply_no_show_forfeits",))
        m = await F.row(w)
        assert m["status"] == "double_forfeit" and runs, dict(m)
        assert await _dq(w, "p") == await _dq(w, "q") == (True, False)
    _run(monkeypatch, body)


def test_a_beat_that_ran_out_is_not_counted_beside_one_that_came_later(monkeypatch):
    """A match with a start time; both were there as its deadline went off. p's last beat runs out, and only then q,
    who was silent, is back. There was no moment with both of them there, so the two are asked at this tick and not
    after ten minutes."""
    async def body(env):
        w = await F.world(env, kind="sync", past=timedelta(seconds=100))
        await F.present(w, "q", ago=timedelta(seconds=130))
        await F.present(w, "p", ago=timedelta(seconds=117))
        out = F._now() + timedelta(seconds=3)            # p's beat counts until then

        async def back():
            await asyncio.sleep(max(0.0, (out - F._now()).total_seconds()) + 0.2)
            await F.present(w, "q")
        runs = _behind_the_clock(monkeypatch, back)
        await F.tick(w, ("_apply_no_show_forfeits",))
        m = await F.row(w)
        assert m["status"] == "noshow_ask" and runs, dict(m)
        assert await _dq(w, "p") == await _dq(w, "q") == (False, False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("both", [False, True])
def test_a_deadline_that_comes_behind_the_reading_is_behind_the_end_too(monkeypatch, both):
    """q is banned and gave this match up before its real deadline, which goes off right behind the sweep's reading.
    It put nobody out, so the match has ended before it: the end is the moment that was read. So too when both
    gave up."""
    async def body(env):
        w = await F.world(env, past=-3 * F.DAY)
        for x in "pq" if both else "q":
            await F.conceded(w, x)
        await F.ban(w, "q")
        due = F._now() + timedelta(seconds=3)
        await env.conn.execute("UPDATE tournament_matches SET deadline_at = $2 WHERE id = $1", w.mid, due)

        async def goes_off():
            await asyncio.sleep(max(0.0, (due - F._now()).total_seconds()) + 0.2)
        runs = _behind_the_clock(monkeypatch, goes_off)
        await F.tick(w, ("_apply_no_show_forfeits",))
        m = await F.row(w)
        assert m["status"] == ("double_forfeit" if both else "forfeit") and runs, dict(m)
        assert m["ended_at"] < due and await _dq(w, "q") == await _dq(w, "p") == (False, False), dict(m)
    _run(monkeypatch, body)


@pytest.mark.parametrize("gave_up", [False, True])
def test_a_match_that_the_one_reading_finds_not_yet_due_is_left_alone(monkeypatch, gave_up):
    """The API's clock runs ahead and brings the match to the sweep; the database's reading says that its deadline is
    still to come. Nothing is decided and nobody is marked, whether q is only away or gave the match up. Once the
    deadline is over for both, the next tick decides."""
    async def body(env):
        w = await F.world(env, kind="sync", past=-9 * F.MIN)
        await F.present(w, "p")
        if gave_up:
            await F.answered(w, "q", "self_forfeit")

        class Ahead(tournaments.datetime):
            @classmethod
            def now(cls, tz=None):
                return F._now() + F.H
        with monkeypatch.context() as mp:
            mp.setattr(tournaments, "datetime", Ahead)
            await F.tick(w, ("_apply_no_show_forfeits",))
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"], m["ended_at"]) == ("ready", None, None), dict(m)
        assert await F.flags(w) == (False, False)
        due = F._now() - F.MIN
        await env.conn.execute("UPDATE tournament_matches SET ready_deadline_at = $2, started_at = $3 WHERE id = $1",
                               w.mid, due, due - 10 * F.MIN)
        await F.present(w, "p")
        await F.tick(w, ("_apply_no_show_forfeits",))
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp) and m["ended_at"] > due, dict(m)
        assert await F.flags(w) == (False, not gave_up)
    _run(monkeypatch, body)


@pytest.mark.parametrize("banned", ["at it", "since", ""])
def test_a_yes_behind_a_deadline_at_which_one_was_banned_moves_nothing(monkeypatch, banned):
    """The deadline is over and the tick has not come yet. With q banned at it, or since, the match is p's: his "yes" sets
    no new deadline that would ask about the ban again. Without a ban the answer counts as ever."""
    async def body(env):
        w = await F.world(env, past=timedelta(seconds=20))
        if banned:
            await F.ban(w, "q", void=False, **({"frm": -10 / 3600} if banned == "since" else {}))

        async def yes(db):
            return await tournaments.handle_tournament_checkin_response(db, w.mid, w.p.sid, "yes")
        got, _ = await F._call(env, yes)
        assert got[0] == "ok" and got[1]["result"] == ("match_closed" if banned else "extended"), got
        m = await F.row(w)
        assert (m["deadline_at"] == w.deadline) is bool(banned) and m["deadline_at"] == m["ready_deadline_at"]
        if banned:
            await F.tick(w, ("_apply_no_show_forfeits",))
            m = await F.row(w)
            assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp) and await _dq(w, "q") == (banned == "at it",) * 2
    _run(monkeypatch, body)


async def _press_yes(env, w):
    """The bot's call for p's Yes, through its route."""
    env.mp.setenv("API_SECRET_KEY", "yes-test")
    press = main._TournamentCheckinResponseBody(match_id=w.mid, steam_id=w.p.sid, answer="yes")
    got, _ = await F._call(env, lambda db: main.internal_tournament_checkin_response(
        press, x_internal_key="yes-test", db=db))
    return got


@pytest.mark.parametrize("over", [True, False])
def test_a_yes_beside_a_ban_that_is_being_written_moves_no_deadline_that_is_over(monkeypatch, over):
    """q's ban is dated, before the deadline, and not yet committed: its writer holds the account's key. Behind the
    deadline p's Yes writes nothing and he is asked to press again; once the ban stands the match is closed to him, and
    his at the next tick. Before the deadline no ban counts yet, and his Yes does."""
    async def body(env):
        w = await F.world(env, past=timedelta(seconds=20) if over else -F.H)
        async with env.conn.transaction():
            await env.conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", w.q.sid)
            await F.ban(w, "q", void=False)
            got = await _press_yes(env, w)
        written = await env.conn.fetchval("SELECT (SELECT count(*) FROM tournament_match_checkins)"
                                          " + (SELECT count(*) FROM tournament_deadline_extensions)")
        if not over:
            assert got[0] == "ok" and (got[1]["result"], written) == ("extended", 2), (got, written)
            return
        assert got[:2] == ("http", 503) and written == 0, (got, written)
        assert (await F.row(w))["deadline_at"] == w.deadline
        got = await _press_yes(env, w)
        assert got[0] == "ok" and got[1]["result"] == "match_closed", got
        await F.tick(w, ("_apply_no_show_forfeits",))
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp) and await _dq(w, "q") == (True, True)
    _run(monkeypatch, body)


def test_a_ban_is_lifted_at_the_moment_the_call_has_the_keys(monkeypatch):
    """The call began, and waited for the account's key while a deadline went off. Its lifting is dated behind the
    wait, so whoever asks about that deadline, before or after its commit, finds the ban in force."""
    async def body(env):
        w = await F.world(env)
        await F.ban(w, "q", void=False)
        keys, had = main._mail_lock_identities, []

        async def wait(db, *a, **k):
            rows = await keys(db, *a, **k)
            had.append(await env.conn.fetchval("SELECT clock_timestamp()"))
            return rows

        async def staff(*a, **k):
            return None
        monkeypatch.setattr(main, "_mail_lock_identities", wait)
        monkeypatch.setattr(main, "_require_admin", staff)

        async def lift(db):
            return await main.admin_unban(main._AdminUnbanReq(admin_steam_id=w.r.sid, target_steam_id=w.q.sid,
                                                              reason="frame"), _slot=None, db=db)
        got, _ = await F._call(env, lift)
        assert got[0] == "ok" and got[1]["rows"] == 1, got
        lifted = await env.conn.fetchval("SELECT unbanned_at FROM player_bans WHERE steam_id = $1", w.q.sid)
        assert lifted > had[0], (lifted, had)
    _run(monkeypatch, body)


def test_both_banned_and_one_gave_up_the_other_goes_on(monkeypatch):
    async def body(env):
        for past, own in ((-3 * F.DAY, (False, False)), (F.H, (True, True))):
            w = await F.world(env, past=past)
            await F.conceded(w, "p")
            for x in "pq":
                await F.ban(w, x)
            await F.tick(w)
            m = await F.row(w)
            assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq)
            assert await _dq(w, "p") == own and await _dq(w, "q") == (False, False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("seat", ["q", "p"])
def test_a_removed_account_is_out_though_the_other_gave_up(monkeypatch, seat):
    async def body(env):
        gone, stays = seat, "p" if seat == "q" else "q"
        w = await F.world(env, past=-3 * F.DAY)
        await F.conceded(w, stays)
        await _remove(env, getattr(w, gone))
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", getattr(w, "s" + stays))
        assert (await _dq(w, gone))[0] is True and await _dq(w, stays) == (False, False)
    _run(monkeypatch, body)


def test_a_failed_read_of_the_answers_beside_a_ban_decides_nothing(monkeypatch):
    async def body(env):
        w = await F.world(env)
        await F.conceded(w, "p")
        await F.ban(w, "q")
        real = tournaments._match_checkin_answers

        async def unreadable(*a):
            return None
        monkeypatch.setattr(tournaments, "_match_checkin_answers", unreadable)
        printed = await F.tick(w)
        assert "unreadable beside a ban" in printed
        assert (await F.row(w))["status"] == "ready" and await F.flags(w) == (False, False)
        monkeypatch.setattr(tournaments, "_match_checkin_answers", real)
        await F.tick(w)
        assert (await F.row(w))["winner_signup_id"] == w.sq
    _run(monkeypatch, body)


# -- when the match opens -------------------------------------------------------------

async def _opens(env, act):
    """The next match opens in this tick, p seated in it, after `act`."""
    w = await F.world(env)
    await env.conn.execute("UPDATE tournament_matches SET status = 'completed', winner_signup_id = $2"
                           " WHERE id = $1", w.mid, w.sp)
    await act(w)
    await F.tick(w)
    return w, await F.row(w, w.nxt)


def test_banned_when_the_match_opens_and_free_before_the_deadline_costs_nothing(monkeypatch):
    async def body(env):
        w, n = await _opens(env, lambda w: F.ban(w, "p", hours=1))
        assert n["status"] == "ready" and n["series_id"] is not None and n["winner_signup_id"] is None, dict(n)
        assert await _dq(w, "p") == (False, False)
        await F.unban(w, "p")
        await F.tick(w)
        n2 = await F.row(w, w.nxt)
        assert (n2["status"], n2["series_id"]) == ("ready", n["series_id"])
        w.q = w.r                                        # the pair of this match
        assert await _finds(w) == n["series_id"]
    _run(monkeypatch, body)


def test_banned_when_the_match_opens_and_still_at_the_deadline_is_out(monkeypatch):
    async def body(env):
        w, n = await _opens(env, lambda w: F.ban(w, "p"))
        await F.overdue(w, w.nxt)
        await F.tick(w)
        n = await F.row(w, w.nxt)
        assert (n["status"], n["winner_signup_id"]) == ("forfeit", w.sr) and await _dq(w, "p") == (True, True)
    _run(monkeypatch, body)


def test_a_removed_account_is_out_at_once_when_the_match_opens(monkeypatch):
    async def body(env):
        w, n = await _opens(env, lambda w: _remove(env, w.p))
        assert (n["status"], n["winner_signup_id"], n["series_id"]) == ("forfeit", w.sr, None), dict(n)
        assert (await _dq(w, "p"))[0] is True
    _run(monkeypatch, body)


# -- the series -------------------------------------------------------------------------

async def _finds(w):
    async def go(db):
        s = await main._find_current_active_series(db, w.p.id, w.q.id)
        return s.id if s is not None else None
    got, _ = await F._call(w.env, go)
    assert got[0] == "ok", got
    return got[1]


@pytest.mark.parametrize("status", ["ready", "scheduled"])
def test_the_match_keeps_its_series_and_its_score_while_a_ban_comes_and_goes(monkeypatch, status):
    async def body(env):
        w = await F.world(env, past=-3 * F.DAY, status=status)
        if status == "scheduled":                         # its break runs still, or the tick would open it
            await env.conn.execute("UPDATE tournament_matches SET scheduled_ready_at = NOW() + INTERVAL '1 hour'"
                                   " WHERE id = $1", w.mid)
        await F.leads(w, "p")
        before = dict(await F.row(w))
        for x in "qp":                                   # either seat of the series
            await F.ban(w, x)
            await F.tick(w)
            await F.unban(w, x)
            await F.tick(w)
        assert dict(await F.row(w)) == before and await F.flags(w) == (False, False)
        s = await env.conn.fetchrow("SELECT * FROM ranked_series WHERE id = $1", w.sid)
        assert (s["status"], s["p1_series_wins"], s["p2_series_wins"], s["invalidated_at"]) == ("active", 1, 0, None)
        assert await _finds(w) == w.sid
        assert await env.conn.fetchval("SELECT count(*) FROM ranked_series WHERE tournament_id = $1", w.tid) == 1
    _run(monkeypatch, body)


def test_the_kept_score_decides_the_deadline_after_the_ban(monkeypatch):
    async def body(env):
        w = await F.world(env)
        await F.leads(w, "q")
        await F.ban(w, "q", frm=-3, hours=-1.5)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq) and await _dq(w, "q") == (False, False)
    _run(monkeypatch, body)


def test_the_frames_steps_are_the_ticks_own_in_its_order():
    """The other cases run tour_frame_pg.STEPS; this holds them to the tick."""
    src = inspect.getsource(tournaments.tournament_tick)
    other = {F._asks: "_noshow.advance_asks", F._complete: "_maybe_complete_tournament"}
    names = [s if isinstance(s, str) else other[s] for s in F.STEPS]
    at = [src.index("await %s(db, " % n) for n in names]
    assert at == sorted(at), (names, at)
    assert all(src.count("await %s(db, " % n) == 1 for n in names), names


def test_no_code_closes_a_tournament_by_hand():
    """No code closes a tournament by hand: the lock, the start and the end by its
    own last match are the only writers of tournaments.status. The sweeps look at
    a running tournament only, so one more way to end it would leave its open
    matches to nobody. Who adds a writer says here who ends them. Read from the
    text: a table name put together at run time is not seen."""
    api = os.path.dirname(os.path.abspath(tournaments.__file__))
    sql = os.path.join(api, os.pardir, "sql")

    def read(folder, end):
        out = {}
        for name in sorted(os.listdir(folder)):
            if name.endswith(end):
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    out[name] = fh.read()
        return out

    def closing(source):
        """The SET part of every UPDATE of the table that sets the status."""
        parts = re.findall(r"\bUPDATE\s+(?:ONLY\s+)?(?:public\.)?tournaments\b(.*?)(?:\bWHERE\b|\Z)", source, re.I | re.S)
        return [re.sub(r'["\s]+', " ", p).strip() for p in parts if re.search(r"\bstatus\s*=", p, re.I)]

    src = read(api, ".py")
    assert {n: closing(s) for n, s in src.items() if closing(s)} == {
        "tournaments.py": ["SET status = 'completed', ended_at = NOW()"]}
    assert not [n for n, s in src.items() if re.search(r"\bINTO\s+(?:public\.)?tournaments\b", s, re.I)]
    # migrations: 089 cancelled two empty duplicates once, by their ids, both still 'voting'
    assert [n for n, s in read(sql, ".sql").items() if closing(s)] == ["089_cleanup_duplicate_tournaments.sql"]

    # main.py reads the class in one place: of a pair's open series it takes a running tournament's own first
    users = ["main.py", "tournament_noshow.py", "tournaments.py"]
    assert [n for n, s in src.items() if re.search(r"\bTournament\b *[.(),]", s)] == sorted(["models.py"] + users)
    wrote, made = [], []
    for name in users:
        assert not re.search(r"\b(?:update|insert)\(\s*Tournament\b", src[name]), name
        by_name = []
        for top in ast.parse(src[name]).body:
            for x in ast.walk(top):
                if isinstance(x, ast.Call) and getattr(x.func, "id", None) == "setattr":
                    by_name.append((getattr(top, "name", None), ast.unparse(x.args[0])))
                if isinstance(x, ast.Attribute) and x.attr == "status" and isinstance(x.ctx, ast.Store):
                    # m and _lm are matches, e is a match of the answer to /current
                    if ast.unparse(x.value) not in ("m", "_lm", "e"):
                        wrote.append((name, getattr(top, "name", None), ast.unparse(x.value)))
                if isinstance(x, ast.Call) and getattr(x.func, "id", None) == "Tournament":
                    made += [ast.unparse(k.value) for k in x.keywords if k.arg == "status"]
        # main.py sets by a name made at run time a player's worn items and the methods of a session
        in_main = [("_set_active_cosmetic", "player")] * 2 + [("_deletion_arm_every_statement", "db")] * 2
        assert by_name == (in_main if name == "main.py" else []), (name, by_name)
    # in main.py `series` is a series of two players and `report` a bug report
    assert wrote == [("main.py", "submit_match", "series"), ("main.py", "admin_change_bug_report_status", "report"),
                     ("main.py", "_complete_series_for_the_one_who_stays", "series"),
                     ("tournaments.py", "lock_tournament", "t"), ("tournaments.py", "start_tournament", "t")]
    assert made == ["'voting'", "'voting'"]
