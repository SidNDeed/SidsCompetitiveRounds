"""TOUR-NOSHOW-ASK, phase 1: the ask after a tournament match that neither
player played (api/tournament_noshow.py, migration 483), on PostgreSQL (a case
schema of inv_pg, CF_TEST_PG_DSN; the data invented).

The numbers in the test names are the rows of the design's proof table
(its section 10); S is the short form for a
tournament with a start time, F the Forfeit button during it, C the hold for a
casual game, M the places of main.py that must know the new status. Every expected number is written here,
none is read from the module. Each case first asserts the state it starts from.
"""
import asyncio
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import asyncpg  # noqa: E402
import pytest  # noqa: E402
from sqlalchemy import event  # noqa: E402

import main  # noqa: E402
import modlog  # noqa: E402
import tournament_noshow as noshow  # noqa: E402
import tournaments  # noqa: E402
from inv_pg import Req, case, waiting_on  # noqa: E402
import tour_frame_pg as F  # noqa: E402
from test_ban_record_tournament_rows_pg import _call, _remove, _tournament  # noqa: E402

KEY = "noshow-test-key"
H, MIN = F.H, F.MIN
_m, _flags = F.row, F.flags


# -- the world ---------------------------------------------------------------

async def _world(env, *, policy="ask", kind="async", past=H, **kw):
    """The frame's world (tour_frame_pg.world) with this rule for an unplayed match."""
    w = await F.world(env, kind=kind, past=past, **kw)
    await env.conn.execute("UPDATE tournaments SET noshow_policy = $2 WHERE id = $1", w.tid, policy)
    w.started = w.deadline - (7 * F.DAY if kind == "async" else 10 * MIN)
    return w


_sweep = F.tick            # the tick's own steps, in its order


async def _ask(w):
    return await w.env.conn.fetchrow("SELECT * FROM tournament_noshow_asks WHERE match_id = $1", w.mid)


async def _opened(env, *, asked=True, **kw):
    """A world whose ask is open. `asked`: the bot reported both questions as sent."""
    w = await _world(env, **kw)
    await _sweep(w)
    a = await _ask(w)
    assert a is not None and a["state"] == "asking" and (await _m(w))["status"] == "noshow_ask"
    w.ask = a["id"]
    if asked:
        await _set(w, p1_dm_state="sent", p2_dm_state="sent")
    return w


async def _set(w, **cols):
    names = list(cols)
    await w.env.conn.execute(
        "UPDATE tournament_noshow_asks SET " + ", ".join(f"{c} = ${i + 2}" for i, c in enumerate(names))
        + " WHERE id = $1", w.ask, *[cols[c] for c in names])


async def _over(w):
    """The running timer of the ask is over."""
    await _set(w, due_at=datetime.now(timezone.utc) - MIN)


async def _to_organizer(w):
    await _over(w)
    await _sweep(w)
    assert (await _ask(w))["state"] == "organizer"


async def _link(env, p, n):
    did = str(900000000000001000 + n)
    await env.conn.execute("UPDATE players SET discord_id = $2 WHERE id = $1", p.id, did)
    return did


async def _answer(w, did, choice, key=KEY):
    return (await _call(w.env, lambda db: noshow.noshow_answer(
        w.ask, noshow.NoshowAnswerBody(actor_discord_id=did, choice=choice), x_internal_key=key, db=db)))[0]


async def _choose(w, did, advance, ref=None, key=KEY):
    return (await _call(w.env, lambda db: noshow.noshow_organizer_decision(
        noshow.NoshowOrganizerBody(actor_discord_id=did, advance=advance), ask_ref=ref or str(w.ask),
        x_internal_key=key, db=db)))[0]


async def _admin(env, n=90):
    a = await env.player("Organizer %d" % n)
    await env.conn.execute("INSERT INTO admin_users (steam_id) VALUES ($1)", a.sid)
    return a, await _link(env, a, n)


async def _game(w, *, series=True, ranked=True, ago=2 * H, at=None):
    await w.env.conn.execute(
        "INSERT INTO matches (id, player1_id, player2_id, p1_rounds_won, p2_rounds_won, p1_points_total,"
        " p2_points_total, winner_id, is_ranked, series_id, ended_at)"
        " VALUES ($1, $2, $3, 5, 1, 0, 0, $2, $4, $5, $6)",
        uuid.uuid4(), w.p.id, w.q.id, ranked, w.sid if series else None,
        at or datetime.now(timezone.utc) - ago)


async def _score(w, a, b):
    await w.env.conn.execute("UPDATE ranked_series SET p1_series_wins = $2, p2_series_wins = $3 WHERE id = $1",
                             w.sid, a, b)


async def _decided(w, seat, how, marked=True):
    """The end state of the one terminal writer, whole. `marked`: the seat that
    does not go on is out of the tournament, with a counted miss unless a ban
    put it out. A ban given after the match's deadline puts nobody out."""
    m, a = await _m(w), await _ask(w)
    win, lose = (w.sp, w.sq) if seat == 1 else (w.sq, w.sp)
    assert (m["status"], m["winner_signup_id"]) == ("forfeit", win), dict(m)
    assert m["ended_at"] is not None
    assert (a["state"], a["decided_by"], a["decided_signup_id"]) == ("decided", how, win), dict(a)
    assert await _flags(w) == ((False, marked) if seat == 1 else (marked, False))
    # a ban puts the seat out, and that is no miss
    loser = await w.env.conn.fetchrow("SELECT player_id, disqualified_at FROM tournament_signups WHERE id = $1", lose)
    assert (loser["disqualified_at"] is not None) == (how == "ban" and marked)
    assert (await w.env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty WHERE player_id = $1",
                                      loser["player_id"])) == int(marked and how != "ban")
    causes = await w.env.conn.fetch("SELECT payload::jsonb ->> 'cause' AS c FROM tournament_notices"
                                    " WHERE payload::jsonb ->> 'match_id' = $1 AND payload::jsonb ? 'resolution'",
                                    str(w.mid))
    word = {"series_lead": "lead"}.get(how, how)
    want = "self_forfeit" if how == "conceded" else ("noshow_" if a["ask_minutes"] == 1440 else "nostart_") + word
    assert [c["c"] for c in causes] == [want] * 2


def _run(monkeypatch, body, **env_kw):
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    case(monkeypatch, body, prefix="nsa")


# -- 1 to 5, 17, 23: the entry -------------------------------------------------

def test_01_an_async_mutual_no_show_opens_one_ask_and_changes_nothing_else(monkeypatch):
    async def body(env):
        w = await _world(env)
        assert (await _m(w))["status"] == "ready" and await _ask(w) is None
        printed = await _sweep(w)
        m, a = await _m(w), await _ask(w)
        assert (m["status"], m["winner_signup_id"], m["ended_at"]) == ("noshow_ask", None, None)
        assert await _flags(w) == (False, False)
        assert a["state"] == "asking" and a["ask_until"] - a["entered_at"] == timedelta(hours=24)
        assert a["due_at"] == a["ask_until"] and a["organizer_until"] is None
        assert (a["p1_signup_id"], a["p2_signup_id"]) == (w.sp, w.sq)
        assert (a["p1_dm_state"], a["p2_dm_state"], a["org_event_rev"], a["org_posted_rev"]) == (
            "pending", "pending", 1, 0)
        assert f"NOSHOW-ASK opened match {w.mid} policy=ask" in printed
        # 5: the next match stays empty, also on later ticks; and one ask only
        await _sweep(w)
        n = await _m(w, w.nxt)
        assert (n["status"], n["p1_signup_id"], n["p2_signup_id"]) == ("pending", None, None)
        assert await env.conn.fetchval("SELECT count(*) FROM tournament_noshow_asks") == 1
    _run(monkeypatch, body)


@pytest.mark.parametrize("kind,policy", [("async", "tiebreak"), ("sync", "ask"), ("sync", "tiebreak")])
def test_02_03_todays_tiebreak_stands_without_the_policy_and_for_a_start_time(monkeypatch, kind, policy):
    async def body(env):
        w = await _world(env, kind=kind, policy=policy)
        await _sweep(w)
        m = await _m(w)
        assert m["status"] == "double_forfeit" and m["winner_signup_id"] in (w.sp, w.sq)
        assert await _flags(w) == (True, True) and await _ask(w) is None
    _run(monkeypatch, body)


def test_04_the_leader_the_single_answer_and_the_concession_stay_above_the_ask(monkeypatch):
    async def body(env):
        w = await _world(env)                       # a leader from played games
        await _game(w)
        await _score(w, 0, 1)
        await _sweep(w)
        m = await _m(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq) and await _ask(w) is None
        assert await _flags(w) == (True, False)
        for answers, status, winner, flags in (
                ({"p": "yes_playing"}, "forfeit", "sp", (False, True)),
                ({"p": "self_forfeit", "q": "self_forfeit"}, "double_forfeit", None, (False, False))):
            w = await _world(env)
            for who, answer in answers.items():
                await env.conn.execute("INSERT INTO tournament_match_checkins (id, match_id, player_id, answer,"
                                       " answered_at) VALUES ($1, $2, $3, $4, NOW())", uuid.uuid4(), w.mid,
                                       getattr(w, who).id, answer)
            await _sweep(w)
            m = await _m(w)
            assert m["status"] == status and await _flags(w) == flags and await _ask(w) is None
            if winner:
                assert m["winner_signup_id"] == getattr(w, winner)
    _run(monkeypatch, body)


@pytest.mark.parametrize("there", ["pq", "q"])
def test_Q3_a_pair_with_something_on_each_side_at_the_deadline_is_asked(monkeypatch, there):
    """Both games open; or one player answered and the other is online."""
    async def body(env):
        w = await _world(env)
        await F.present(w, *there)
        if there == "q":
            await F.answered(w, "p")
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask" and await _flags(w) == (False, False)
    _run(monkeypatch, body)


def test_a_failed_read_of_the_policy_leaves_the_match_for_the_next_tick(monkeypatch):
    async def body(env):
        w = await _world(env)
        with env.rewriting("SELECT kind, noshow_policy FROM tournaments",
                           "SELECT kind, no_such_column FROM tournaments") as hits:
            await _sweep(w)
        assert hits, "the read was not reached"
        assert (await _m(w))["status"] == "ready" and await _flags(w) == (False, False)
        await _sweep(w)                             # control: the next tick asks
        assert (await _m(w))["status"] == "noshow_ask"
    _run(monkeypatch, body)


def test_17_a_waiting_final_keeps_the_tournament_open(monkeypatch):
    async def body(env):
        w = await _world(env)
        await env.conn.execute("UPDATE tournaments SET format = 'double_elim_bo3' WHERE id = $1", w.tid)
        await env.conn.execute("DELETE FROM tournament_matches WHERE id = $1", w.nxt)
        await env.conn.execute("UPDATE tournament_matches SET bracket_side = 'GF' WHERE id = $1", w.mid)
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask"
        assert await env.conn.fetchval("SELECT status FROM tournaments WHERE id = $1", w.tid) == "running"
    _run(monkeypatch, body)


def test_23_two_banned_players_are_never_asked(monkeypatch):
    async def body(env):
        w = await _world(env)
        for x in "pq":
            await F.ban(w, x)
        await _sweep(w)
        assert (await _m(w))["status"] == "double_forfeit" and await _ask(w) is None
    _run(monkeypatch, body)


# -- 6 to 9, 21: the answers ------------------------------------------------------

def test_06_the_same_name_from_both_decides_and_the_next_match_is_filled_in_that_tick(monkeypatch):
    async def body(env):
        w = await _opened(env)
        dp, dq = await _link(env, w.p, 1), await _link(env, w.q, 2)
        got = await _answer(w, dp, "opponent")
        assert got[0] == "ok" and got[1]["result"] == "recorded"
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask", "one answer decides nothing"
        assert (await _answer(w, dq, "self"))[1]["result"] == "agreed"
        await _sweep(w)
        await _decided(w, 2, "agreed", marked=False)
        n = await _m(w, w.nxt)
        assert (n["status"], n["p1_signup_id"], n["p2_signup_id"]) == ("ready", w.sq, w.sr)
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty") == 0
        notices = await env.conn.fetch("SELECT payload FROM tournament_notices WHERE tournament_id = $1"
                                       " AND payload LIKE '%noshow_agreed%'", w.tid)
        assert len(notices) == 2
        ended = (await _m(w))["ended_at"]
        await _sweep(w)                             # one writer, once
        assert (await _m(w))["ended_at"] == ended and (await _ask(w))["org_event_rev"] == 2
    _run(monkeypatch, body)


def test_07_an_answer_is_written_once(monkeypatch):
    async def body(env):
        w = await _opened(env)
        dp = await _link(env, w.p, 1)
        assert (await _answer(w, dp, "self"))[1]["result"] == "recorded"
        assert (await _answer(w, dp, "self"))[1]["result"] == "already_recorded"
        assert (await _answer(w, dp, "opponent"))[1]["result"] == "already_answered"
        assert (await _ask(w))["p1_choice_signup_id"] == w.sp
    _run(monkeypatch, body)


@pytest.mark.parametrize("q", ["away", "stale", "there", "answered"])
def test_Q4_the_seat_that_does_not_go_on_is_marked_only_when_it_is_away(monkeypatch, q):
    """Away: no ready beat, or one older than the sweep's two minutes. There: a beat of
    now; or an answer to the ask, whatever the beat says."""
    async def body(env):
        boss, dboss = await _admin(env)
        w = await _opened(env)
        if q == "answered":
            assert (await _answer(w, await _link(env, w.q, 2), "self"))[1]["result"] == "recorded"
        elif q != "away":
            await F.present(w, "q", ago=3 * MIN if q == "stale" else timedelta(0))
        await _to_organizer(w)
        if q == "there":
            await F.present(w, "q")
        assert (await _choose(w, dboss, 1))[1]["result"] == "recorded"
        await _sweep(w)
        marked = q in ("away", "stale")
        await _decided(w, 1, "organizer", marked=marked)
        pen = await env.conn.fetchrow("SELECT cached_penalty_pct, missed_90d FROM player_tournament_penalty"
                                      " WHERE player_id = $1", w.q.id)
        assert (pen is not None) == marked
        assert not marked or (pen["missed_90d"], pen["cached_penalty_pct"]) == (1, 1.0)
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty WHERE player_id = $1",
                                       w.p.id) == 0
    _run(monkeypatch, body)


@pytest.mark.parametrize("p_got,q_got", [("no_link", "sent"), ("sent", None), ("sent", "no_link"),
                                         ("sent", "dm_closed")])
def test_Q4_who_was_never_asked_is_not_marked(monkeypatch, p_got, q_got):
    """q is away, said nothing and does not go on. Marked, with a miss, only when the bot reported his own question as
    sent; None: no report came. The match is decided the same way each time."""
    async def body(env):
        w = await _opened(env, asked=False)
        for channel, outcome in (("dm_p1", p_got), ("dm_p2", q_got)):
            if outcome:
                assert await _deliver(w, channel, outcome) == "recorded"
        await _to_organizer(w)
        await _over(w)
        await _sweep(w)
        assert (await _ask(w))["p2_dm_state"] == (q_got or "pending")
        await _decided(w, 1, "effort", marked=q_got == "sent")
    _run(monkeypatch, body)


def test_08_who_may_answer_and_who_may_choose(monkeypatch):
    async def body(env):
        w = await _opened(env)
        dp, dq, dr = [await _link(env, x, i) for i, x in enumerate((w.p, w.q, w.r))]
        boss, dboss = await _admin(env)
        assert (await _answer(w, "900000000000009999", "self"))[1]["result"] == "not_linked"
        assert (await _answer(w, dr, "self"))[1]["result"] == "not_your_match"
        assert (await _answer(w, dp, "self", key="wrong"))[:2] == ("http", 403)
        await F.ban(w, "q", void=False)
        got = await _answer(w, dq, "self")
        assert got == ("http", 409, "Banned: this account can do this again when its ban is over")
        await F.unban(w, "q", ago=2 * MIN)              # before the end that _to_organizer gives the stage
        a = await _ask(w)
        assert (a["p1_choice_signup_id"], a["p2_choice_signup_id"]) == (None, None)
        await _to_organizer(w)
        await env.conn.execute("INSERT INTO admin_users (steam_id) VALUES ($1)", w.p.sid)
        assert (await _choose(w, dr, 1))[1]["result"] == "refused_not_organizer"
        assert (await _choose(w, "900000000000009999", 1))[1]["result"] == "refused_not_organizer"
        assert (await _choose(w, dp, 1))[1]["result"] == "refused_own_match"
        assert (await _choose(w, dboss, 1, key=None))[:2] == ("http", 403)
        assert (await _ask(w))["organizer_choice_signup_id"] is None
        assert (await _choose(w, dboss, 2))[1]["result"] == "recorded"      # control
        await _sweep(w)
        await _decided(w, 2, "organizer")
    _run(monkeypatch, body)


def test_a_deletion_that_commits_while_the_press_waits_is_read(monkeypatch):
    async def body(env):
        from test_mdpl_gate_reread_pg import _tombstone
        w = await _opened(env)
        dp = await _link(env, w.p, 1)
        side = await env.side()
        await side.execute("BEGIN")
        await side.execute("SELECT pg_advisory_xact_lock(hashtext($1))", w.p.sid)
        task = asyncio.ensure_future(_answer(w, dp, "self"))
        assert await waiting_on(env, side.get_server_pid()), "the press did not wait for the identity key"
        await _tombstone(side, w.p)
        await side.execute("COMMIT")
        assert (await task)[1]["result"] == "not_linked"
        assert (await _ask(w))["p1_choice_signup_id"] is None
    _run(monkeypatch, body)


def test_09_different_names_go_to_the_organizers_for_24_hours(monkeypatch):
    async def body(env):
        w = await _opened(env)
        dp, dq = await _link(env, w.p, 1), await _link(env, w.q, 2)
        await _answer(w, dp, "self")
        before = datetime.now(timezone.utc)
        assert (await _answer(w, dq, "self"))[1]["result"] == "to_organizers"
        a = await _ask(w)
        assert a["state"] == "organizer" and a["due_at"] == a["organizer_until"] and a["org_event_rev"] == 2
        assert abs(a["organizer_until"] - before - timedelta(hours=24)) < MIN
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask"
    _run(monkeypatch, body)


@pytest.mark.parametrize("banned", [True, False])
def test_09_a_second_answer_behind_the_stages_end_does_not_move_that_end(monkeypatch, banned):
    """The players' 24 hours are over and the tick has not come yet. q's ban was in force at that end and has run
    out since; his answer names another player than p's. The ban counts all the same. Without it (the control) the
    tick opens the organizers' time, once."""
    async def body(env):
        w = await _opened(env)
        dp, dq = await _link(env, w.p, 1), await _link(env, w.q, 2)
        await _answer(w, dp, "self")
        end = datetime.now(timezone.utc) - H
        await _set(w, due_at=end, ask_until=end)
        if banned:
            await F.ban(w, "q", hours=-0.5)
        got = (await _answer(w, dq, "self"))[1]
        assert (got["result"], got["until_ts"]) == ("to_organizers", None)
        a = await _ask(w)
        assert (a["state"], a["due_at"], a["org_event_rev"]) == ("asking", end, 1)
        assert a["p2_choice_signup_id"] == w.sq
        await _sweep(w)
        if banned:
            await _decided(w, 1, "ban")
        else:
            a = await _ask(w)
            assert (a["state"], a["org_event_rev"]) == ("organizer", 2)
            assert a["due_at"] == a["organizer_until"] > end + 24 * H
    _run(monkeypatch, body)


def test_21_a_late_answer_still_counts_and_an_organizer_stands_above_it(monkeypatch):
    async def body(env):
        boss, dboss = await _admin(env)
        for organizer in (False, True):
            w = await _opened(env)
            dp, dq = await _link(env, w.p, 1), await _link(env, w.q, 2)
            await _answer(w, dp, "self")
            await _to_organizer(w)
            until = (await _ask(w))["organizer_until"]
            if organizer:
                assert (await _choose(w, dboss, 2))[1]["result"] == "recorded"
                assert (await _choose(w, dboss, 2))[1]["result"] == "already_recorded"
                assert (await _choose(w, dboss, 1))[1]["result"] == "already_decided"
            assert (await _answer(w, dq, "opponent"))[1]["result"] == "agreed"
            assert (await _answer(w, dp, "opponent"))[1]["result"] == "already_answered"
            assert (await _ask(w))["organizer_until"] == until
            await _sweep(w)
            await _decided(w, 2 if organizer else 1, "organizer" if organizer else "agreed", marked=False)
            assert (await _answer(w, dq, "self"))[1]["result"] == "closed"
            await env.conn.execute("UPDATE players SET discord_id = NULL WHERE id IN ($1, $2)", w.p.id, w.q.id)
    _run(monkeypatch, body)


def test_the_organizers_choice_is_recorded_in_the_moderator_log_and_by_code(monkeypatch):
    async def body(env):
        w = await _opened(env)
        boss, dboss = await _admin(env)
        assert (await _choose(w, dboss, 1))[1]["result"] == "not_open_to_organizers"
        await _to_organizer(w)
        assert await env.conn.fetchval("SELECT count(*) FROM admin_actions WHERE action = 'noshow_decide'") == 0
        assert (await _choose(w, dboss, 1, ref=str(w.ask)[:8]))[1]["result"] == "recorded"
        rows = await env.conn.fetch("SELECT * FROM admin_actions WHERE action = 'noshow_decide'")
        assert len(rows) == 1
        assert rows[0]["admin_steam_id"] == boss.sid and rows[0]["target_steam_id"] == w.p.sid
        assert sorted(rows[0]["affected_steam_ids"]) == sorted([w.p.sid, w.q.sid])
        # the staff's log: the match may have games in it
        assert modlog.label("noshow_decide") == "Unfinished tournament match decided"
        assert modlog.sentence("noshow_decide", {"advance": 1}) == (
            "Chose who goes on after a tournament match that was not finished: player 1.")
        await _sweep(w)
        await _decided(w, 1, "organizer")
        assert (await _choose(w, dboss, 1, ref=str(w.ask)[:8]))[1]["result"] == "closed"
    _run(monkeypatch, body)


# -- 10 to 12, 20, 22: the timers and the rule of effort ----------------------------

def test_10_nobody_does_anything_and_the_ask_ends_by_itself(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await _sweep(w)
        assert (await _ask(w))["state"] == "asking"
        await _to_organizer(w)
        a = await _ask(w)
        assert a["org_event_rev"] == 2 and a["organizer_until"] == a["due_at"]
        await _sweep(w)
        assert (await _ask(w))["state"] == "organizer" and (await _m(w))["winner_signup_id"] is None
        await _over(w)
        await _sweep(w)
        await _decided(w, 1, "effort")              # equal in everything: the earlier signup
    _run(monkeypatch, body)


T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
A, B = uuid.UUID(int=1), uuid.UUID(int=2)


def _facts(**kw):
    ask = dict(p1_signup_id=A, p2_signup_id=B)
    for n in ("p1", "p2"):
        ask.update({f"{n}_{k}": None for k in ("last_ready_at", "checkin_answer", "checkin_at", "extension_at",
                                               "choice_signup_id")})
    ask.update({k: v for k, v in kw.items() if k[:2] in ("p1", "p2")})
    sig = [SimpleNamespace(penalty_at_signup=kw.get("pen", (0.0, 0.0))[i],
                           signed_up_at=kw.get("signed", (T0, T0))[i]) for i in (0, 1)]
    return SimpleNamespace(**ask), sig[0], sig[1]


@pytest.mark.parametrize("kw,seat,key", [
    ({"p2_last_ready_at": T0}, 2, "ready_up"),
    ({"p1_last_ready_at": T0, "p2_last_ready_at": T0 + 31 * MIN}, 2, "ready_up"),
    ({"p1_last_ready_at": T0 + 31 * MIN, "p2_last_ready_at": T0}, 1, "ready_up"),
    # 20: 29 minutes apart are equal, and so are 2 minutes on both sides of a half hour
    ({"p1_last_ready_at": T0, "p2_last_ready_at": T0 + 29 * MIN, "p1_extension_at": T0}, 1, "extension"),
    ({"p1_last_ready_at": T0 + 29 * MIN, "p2_last_ready_at": T0 + 31 * MIN, "p1_extension_at": T0}, 1, "extension"),
    ({"p1_checkin_answer": "yes_playing", "p1_checkin_at": T0 + H,
      "p2_checkin_answer": "contacted_no_response", "p2_checkin_at": T0}, 2, "checkin"),
    ({"p1_checkin_answer": "yes_playing", "p1_checkin_at": T0,
      "p2_checkin_answer": "not_yet", "p2_checkin_at": T0 + H}, 1, "checkin"),
    ({"p1_checkin_answer": "not_yet", "p1_checkin_at": T0,
      "p2_checkin_answer": "not_yet", "p2_checkin_at": T0 + H}, 2, "checkin"),
    ({"p2_extension_at": T0, "p1_choice_signup_id": A}, 2, "extension"),
    ({"p1_choice_signup_id": B, "pen": (0.0, 0.5)}, 2, "lone_answer"),
    ({"p2_choice_signup_id": B, "pen": (0.0, 0.5)}, 2, "lone_answer"),
    ({"p1_choice_signup_id": A, "p2_choice_signup_id": B, "pen": (0.5, 0.2)}, 2, "missed_share"),
    ({"pen": (0.1, 0.2), "signed": (T0 + H, T0)}, 1, "missed_share"),
    ({"signed": (T0 + H, T0)}, 2, "signed_up"),
    ({"signed": (T0, T0 + H)}, 1, "signed_up"),
])
def test_11_20_each_key_decides_alone(kw, seat, key):
    assert noshow.effort_seat(*_facts(**kw)) == (seat, key)


def test_12_the_ids_never_decide():
    for kw, seat in (({}, 1), ({"signed": (T0 + H, T0)}, 2), ({"pen": (0.5, 0.2)}, 2)):
        for a, b in ((A, B), (B, A)):
            ask, s1, s2 = _facts(**kw)
            ask.p1_signup_id, ask.p2_signup_id = s1.id, s2.id = a, b
            assert noshow.effort_seat(ask, s1, s2)[0] == seat


def test_the_facts_are_those_of_this_match_at_the_opening(monkeypatch):
    async def body(env):
        w = await _world(env)
        inside = w.deadline - 5 * H
        await env.conn.execute("UPDATE tournament_signups SET ready_at = $2 WHERE id = $1", w.sp, inside)
        await env.conn.execute("UPDATE tournament_signups SET ready_at = $2 WHERE id = $1", w.sq, w.started - H)
        for x, ans in ((w.p, "yes_playing"), (w.q, "contacted_no_response")):
            await env.conn.execute("INSERT INTO tournament_match_checkins (id, match_id, player_id, answer,"
                                   " answered_at) VALUES ($1, $2, $3, $4, $5)", uuid.uuid4(), w.mid, x.id, ans, inside)
        await env.conn.execute("INSERT INTO tournament_deadline_extensions (id, tournament_id, player_id,"
                               " opponent_player_id, extended_at) VALUES ($1, $2, $3, $4, $5)",
                               uuid.uuid4(), w.tid, w.q.id, w.p.id, inside)
        await _sweep(w)
        a = await _ask(w)
        assert a["p1_last_ready_at"] == inside
        assert a["p2_last_ready_at"] is None, "a time from before this match counts for nothing"
        assert (a["p1_checkin_answer"], a["p2_checkin_answer"]) == ("yes_playing", "contacted_no_response")
        assert (a["p1_extension_at"], a["p2_extension_at"]) == (None, inside)
    _run(monkeypatch, body)


@pytest.mark.parametrize("arm", ["agreed", "agreed, recent_game", "organizer", "nobody", "recent_game"])
def test_22_a_lead_stands_only_in_front_of_the_effort(monkeypatch, arm):
    async def body(env):
        boss, dboss = await _admin(env)
        w = await _opened(env)
        # seat 1 leads 1-0 from a game played during the wait; effort alone would name seat 2
        await _game(w, ago=10 * MIN if arm.endswith("recent_game") else H)
        await _score(w, 1, 0)
        await _set(w, p2_last_ready_at=datetime.now(timezone.utc) - 3 * H)
        if arm.startswith("agreed"):
            await _answer(w, await _link(env, w.p, 1), "opponent")
            await _answer(w, await _link(env, w.q, 2), "self")
            await _sweep(w)
            if arm != "agreed":                      # the long form waits with everything, two equal answers too
                assert (await _m(w))["status"] == "noshow_ask"
                await env.conn.execute("UPDATE matches SET ended_at = NOW() - INTERVAL '46 minutes'")
                await _sweep(w)
            return await _decided(w, 2, "agreed", marked=False)
        if arm == "recent_game":
            await _set(w, state="organizer", organizer_until=datetime.now(timezone.utc) - MIN)
            await _over(w)
            await _sweep(w)
            assert (await _m(w))["status"] == "noshow_ask"
            await env.conn.execute("UPDATE matches SET ended_at = NOW() - INTERVAL '46 minutes'")   # control
            await _sweep(w)
            return await _decided(w, 1, "series_lead")
        await _to_organizer(w)
        if arm == "organizer":
            await _choose(w, dboss, 2)
            await _sweep(w)
            return await _decided(w, 2, "organizer")
        await _over(w)
        await _sweep(w)
        await _decided(w, 1, "series_lead")
    _run(monkeypatch, body)


# -- 13 to 15: what else can happen while an ask is open ----------------------------

def test_13_a_played_result_closes_the_ask(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await _score(w, 0, 2)
        await env.conn.execute("UPDATE ranked_series SET status = 'completed', winner_id = $2,"
                               " completed_at = NOW() WHERE id = $1", w.sid, w.q.id)
        printed = await _sweep(w)                   # decided, not yet advanced: left alone
        assert "SWEEP SKIP" in printed and (await _m(w))["status"] == "noshow_ask"
        got, _ = await _call(env, lambda db: tournaments.advance_tournament_match(db, w.sid))
        assert got[0] == "ok"
        assert ((await _m(w))["status"], (await _m(w))["winner_signup_id"]) == ("completed", w.sq)
        await _over(w)
        await _sweep(w)
        a = await _ask(w)
        assert (a["state"], a["decided_by"]) == ("superseded", None)
        assert (await _m(w))["status"] == "completed" and await _flags(w) == (False, False)
    _run(monkeypatch, body)


def test_14_a_ban_counts_when_the_time_is_over_and_not_before(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await _set(w, p1_last_ready_at=datetime.now(timezone.utc) - H, p2_last_ready_at=None)   # effort names seat 1
        await F.ban(w, "p", hours=1)
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask" and await _flags(w) == (False, False)
        await F.present(w, "p")                     # being there does not help a banned seat
        await _over(w)
        await _sweep(w)
        await _decided(w, 2, "ban")
    _run(monkeypatch, body)


def test_14_a_ban_that_begins_while_the_tick_reads_waits_for_the_next_one(monkeypatch):
    """The stage runs out and p is banned, both behind the tick's reading. That tick has found the stage still
    open; the next one finds the ban. A tick that asked the clock again would open the organizers' time here."""
    async def body(env):
        w = await _opened(env)
        end = datetime.now(timezone.utc) + timedelta(seconds=6)
        await _set(w, due_at=end)
        real, seen = tournaments._evidence, []

        async def read(db, p1, p2, due):
            got = await real(db, p1, p2, due)
            if not seen:
                seen.append(got.word(p1))
                await F.ban(w, "p", frm=0.0, void=False)
                await asyncio.sleep((end - datetime.now(timezone.utc)).total_seconds() + 0.5)
            return got
        monkeypatch.setattr(tournaments, "_evidence", read)
        await _sweep(w)
        assert seen == [""] and (await _ask(w))["state"] == "asking"
        await _sweep(w)
        await _decided(w, 2, "ban")
    _run(monkeypatch, body)


@pytest.mark.parametrize("short", [True, False])
def test_a_beat_that_comes_while_the_tick_takes_the_keys_counts(monkeypatch, short):
    """The ask is at its end and q is away. His game is back, in another session, while the tick takes the accounts'
    keys. The short ask then has both there, and he goes on by his lead; in the long one an organizer chose p, and q,
    who is there, loses this match only."""
    async def body(env):
        w = await (_short(env) if short else _opened(env))
        if short:
            await F.leads(w, "q")
            await F.present(w, "p")
            await F.present(w, "q", ago=5 * MIN)
            await _over(w)
        else:
            await _to_organizer(w)
            await _set(w, organizer_choice_signup_id=w.sp)
        keys = tournaments._a_ban_is_being_written

        async def back(db, *sigs):
            busy = await keys(db, *sigs)
            await F.present(w, "q")
            return busy
        monkeypatch.setattr(tournaments, "_a_ban_is_being_written", back)
        await _sweep(w)
        await _decided(w, 2 if short else 1, "series_lead" if short else "organizer", marked=False)
    _run(monkeypatch, body)


def test_14_a_ban_that_is_being_written_is_waited_for(monkeypatch):
    """The last stage is over and p would go on. His ban is dated before its end and not yet committed: its writer
    holds the account's key, so this tick decides nothing, and the next one finds the ban."""
    async def body(env):
        w = await _opened(env)
        await _to_organizer(w)
        await F.leads(w, "p")
        await _over(w)
        async with env.conn.transaction():
            await env.conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", w.p.sid)
            await F.ban(w, "p", void=False)
            await _sweep(w)
            assert (await _ask(w))["state"] == "organizer" and (await _m(w))["status"] == "noshow_ask"
        await _sweep(w)
        await _decided(w, 2, "ban")
    _run(monkeypatch, body)


def test_14_a_ban_that_ends_in_time_costs_nothing_and_the_match_can_still_be_played(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await F.ban(w, "p", hours=1)
        await _sweep(w)
        await F.unban(w, "p", ago=5 * MIN)
        await _sweep(w)
        m = await _m(w)
        assert (m["status"], m["series_id"]) == ("noshow_ask", w.sid)
        assert await main_series(env, w) == w.sid, "a game of the pair counts for the match"
        await _to_organizer(w)
        await _over(w)
        await _sweep(w)
        await _decided(w, 1, "effort")
    _run(monkeypatch, body)


@pytest.mark.parametrize("what", ["nothing else", "p leads", "a game just now", "a fight runs", "q is gone",
                                  "the time is over"])
def test_14_a_ban_given_during_the_short_ask_puts_nobody_out(monkeypatch, what):
    """No game of the pair is taken while p is banned, so nothing is waited for: q goes on at the next tick, whatever
    else stands. p loses this match only, and the deadline of his next one asks about the ban."""
    async def body(env):
        w = await _short(env)
        other = await env.conn.fetchval("SELECT id FROM tournament_matches WHERE tournament_id = $1 AND slot_idx = 1",
                                        w.tid)
        low = await F.match(env, w.tid, "L", 2, 0, None, None, "pending", kind="sync", prereqs=[w.mid, other],
                            roles=["L", "L"])
        if what in ("p leads", "a game just now"):
            await _game(w, ago=(46 if what == "p leads" else 5) * MIN)
            await _score(w, 1, 0)
        elif what == "a fight runs":
            await _fight(w)
        elif what == "q is gone":
            await F.present(w, "q", ago=5 * MIN)
        elif what == "the time is over":
            await _over(w)
        await F.ban(w, "p", frm=-0.05)                   # three minutes ago; the deadline was eleven ago
        await _sweep(w)
        await _decided(w, 2, "ban", marked=False)
        n = await _m(w, low)
        assert (n["p1_signup_id"], n["winner_signup_id"]) == (w.sp, None), dict(n)
        await F.overdue(w, low)
        await env.conn.execute("UPDATE tournament_matches SET status = 'ready' WHERE id = $1", low)
        await _sweep(w)
        n = await _m(w, low)
        assert (n["status"], n["winner_signup_id"]) == ("forfeit", w.ss) and (await _flags(w))[0] is True
    _run(monkeypatch, body)


@pytest.mark.parametrize("arm", ["organizer", "agreed", "conceded"])
def test_14_what_a_person_said_comes_before_a_ban_given_during_the_short_ask(monkeypatch, arm):
    """An organizer, both players, or q by his concession sent p on before p was banned."""
    async def body(env):
        boss, dboss = await _admin(env)
        w = await _short(env)
        if arm == "organizer":
            assert (await _choose(w, dboss, 1))[1]["result"] == "recorded"
        elif arm == "agreed":
            await _answer(w, await _link(env, w.p, 1), "self")
            assert (await _answer(w, await _link(env, w.q, 2), "opponent"))[1]["result"] == "agreed"
        else:
            assert (await _press_forfeit(w, "q"))[0] == "ok"
        await F.ban(w, "p", frm=-0.05)
        await _sweep(w)
        await _decided(w, 1, arm, marked=False)
    _run(monkeypatch, body)


def test_14_two_bans_given_during_the_short_ask_change_nothing_in_it(monkeypatch):
    async def body(env):
        w = await _short(env)
        for x in "pq":
            await F.ban(w, x, frm=-0.05)
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask" and await _flags(w) == (False, False)
        await _over(w)
        await _sweep(w)
        await _decided(w, 1, "effort", marked=False)
    _run(monkeypatch, body)


def test_14_two_bans_at_the_end_put_both_out(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await _set(w, p2_last_ready_at=datetime.now(timezone.utc) - H)
        for x in "pq":
            await F.ban(w, x)
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask"
        await _over(w)
        await _sweep(w)
        m, a = await _m(w), await _ask(w)
        assert (m["status"], m["winner_signup_id"]) == ("double_forfeit", w.sq)
        assert (a["state"], a["decided_by"]) == ("decided", "ban") and await _flags(w) == (True, True)
        assert await env.conn.fetchval("SELECT count(disqualified_at) FROM tournament_signups") == 2
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty") == 0
        n = await _m(w, w.nxt)
        assert (n["status"], n["winner_signup_id"]) == ("forfeit", w.sr)
    _run(monkeypatch, body)


@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("how", ["agreed", "organizer"])
def test_14_a_banned_player_whom_a_person_sends_on_is_asked_at_his_next_deadline(monkeypatch, how, late):
    """late: the tick comes when the stage's time is over, and the ban was in force at its end."""
    async def body(env):
        boss, dboss = await _admin(env)
        w = await _opened(env)
        if how == "agreed":
            await _answer(w, await _link(env, w.p, 1), "self")
            await _answer(w, await _link(env, w.q, 2), "opponent")
        else:
            await _to_organizer(w)
            await _choose(w, dboss, 1)
        await F.ban(w, "p")
        if late:
            await _over(w)
        await _sweep(w)
        await _decided(w, 1, how, marked=how == "organizer")
        assert (await _m(w, w.nxt))["status"] == "ready"
        await F.overdue(w, w.nxt)
        await _sweep(w)
        n = await _m(w, w.nxt)
        assert (n["status"], n["winner_signup_id"]) == ("forfeit", w.sr) and (await _flags(w))[0] is True
    _run(monkeypatch, body)


def test_14_a_removed_account_ends_the_ask_at_once(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await _remove(env, w.p)
        await _sweep(w)
        await _decided(w, 2, "ban")
    _run(monkeypatch, body)


# -- the Forfeit button during the short ask -------------------------------------------

async def _press_forfeit(w, who):
    from schemas import TournamentReadyRequest
    return (await _call(w.env, lambda db: tournaments.forfeit_match(
        w.tid, w.mid, TournamentReadyRequest(steam_id=getattr(w, who).sid), SimpleNamespace(headers={}), db)))[0]


CLOSED = ("http", 409, "Tournament match is closed")


@pytest.mark.parametrize("arm", ["plain", "opponent banned", "organizer chose"])
def test_F_a_press_gives_this_match_up_and_nothing_more(monkeypatch, arm):
    async def body(env):
        boss, dboss = await _admin(env)
        w = await _short(env)
        if arm == "organizer chose":
            assert (await _choose(w, dboss, 1))[1]["result"] == "recorded"
        assert await _press_forfeit(w, "p") == ("ok", {"ok": True, "result": "forfeit_recorded"})
        assert (await _m(w))["status"] == "noshow_ask", "the route decides nothing"
        if arm == "opponent banned":
            await F.ban(w, "q")
        await _sweep(w)
        await _decided(w, 2, "conceded", marked=False)
        n = await _m(w, w.nxt)
        assert (n["p1_signup_id"], n["winner_signup_id"]) == (w.sq, None)
        assert await _press_forfeit(w, "p") == CLOSED
    _run(monkeypatch, body)


def test_F_both_press_a_double_forfeit_without_a_mark(monkeypatch):
    async def body(env):
        w = await _short(env)
        for x in "pq":
            assert (await _press_forfeit(w, x))[0] == "ok"
        await _sweep(w)
        m, a = await _m(w), await _ask(w)
        assert (m["status"], m["winner_signup_id"]) == ("double_forfeit", w.sp)       # effort: the earlier signup
        assert (a["state"], a["decided_by"]) == ("decided", "conceded") and await _flags(w) == (False, False)
        assert await env.conn.fetchval("SELECT count(*) FROM player_tournament_penalty") == 0
        assert await env.conn.fetchval("SELECT count(*) FROM tournament_notices"
                                       " WHERE payload::jsonb ->> 'cause' = 'mutual_concession'") == 2
    _run(monkeypatch, body)


def test_F_a_banned_players_own_press_ends_this_match_only(monkeypatch):
    """A ban given since the match's deadline. One that covers the deadline puts him out, and his press does not
    save him: the overdue sweep's own rule."""
    async def body(env):
        for over, frm in ((False, -0.05), (True, -0.05), (True, -2.0)):
            w = await _short(env)
            assert (await _press_forfeit(w, "p"))[0] == "ok"
            await F.ban(w, "p", frm=frm)
            if over:
                await _over(w)
            await _sweep(w)
            if frm == -2.0:
                await _decided(w, 2, "ban")
            else:
                await _decided(w, 2, "conceded", marked=False)
    _run(monkeypatch, body)


def test_F_the_opponents_press_comes_before_a_ban_also_on_a_late_tick(monkeypatch):
    async def body(env):
        w = await _short(env)
        assert (await _press_forfeit(w, "p"))[0] == "ok"
        await F.ban(w, "q")
        await _over(w)
        await _sweep(w)
        await _decided(w, 2, "conceded", marked=False)
    _run(monkeypatch, body)


def test_14_a_ban_that_began_after_the_time_was_over_does_not_count(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await _to_organizer(w)
        await _set(w, due_at=datetime.now(timezone.utc) - H)
        await F.ban(w, "p", frm=-0.5)
        await _sweep(w)
        await _decided(w, 1, "effort")
    _run(monkeypatch, body)


@pytest.mark.parametrize("banned", [True, False])
def test_14_a_ban_after_the_long_asks_end_costs_this_match_and_no_more(monkeypatch, banned):
    """q does not go on. He was banned after the stage's time had run out and before the tick that decides: no mark
    and no miss. Without the ban (the control) he was away and had said nothing: marked, one miss."""
    async def body(env):
        w = await _opened(env)
        await _to_organizer(w)
        await _set(w, due_at=datetime.now(timezone.utc) - H)
        if banned:
            await F.ban(w, "q", frm=-0.5)
        await _sweep(w)
        await _decided(w, 1, "effort", marked=not banned)
    _run(monkeypatch, body)


def test_F_the_button_is_closed_in_the_long_ask_and_to_others(monkeypatch):
    async def body(env):
        w = await _opened(env)
        assert await _press_forfeit(w, "p") == CLOSED
        w = await _short(env)
        assert (await _press_forfeit(w, "r"))[:2] == ("http", 403)
        await F.ban(w, "p")
        assert await _press_forfeit(w, "p") == CLOSED
        await _set(w, state="superseded")                # closed, and the match not yet moved on
        assert await _press_forfeit(w, "q") == CLOSED
        assert await env.conn.fetchval("SELECT count(*) FROM tournament_match_checkins") == 0
    _run(monkeypatch, body)


def test_F_a_failed_read_of_the_press_decides_nothing(monkeypatch):
    async def body(env):
        w = await _short(env)
        assert (await _press_forfeit(w, "p"))[0] == "ok"
        await _over(w)
        real = tournaments._match_checkin_answers

        async def unreadable(*a):
            return None
        monkeypatch.setattr(tournaments, "_match_checkin_answers", unreadable)
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask"
        monkeypatch.setattr(tournaments, "_match_checkin_answers", real)
        await _sweep(w)
        await _decided(w, 2, "conceded", marked=False)
    _run(monkeypatch, body)


def test_15_an_answer_and_the_tick_on_one_ask_wait_for_each_other(monkeypatch):
    async def body(env):
        w = await _opened(env)
        dq = await _link(env, w.q, 2)
        await _set(w, p1_choice_signup_id=w.sq, state="organizer",
                   organizer_until=datetime.now(timezone.utc) - MIN)
        await _over(w)                              # the tick alone would decide by the lone answer: effort
        async with env.sm() as db:
            pid = (await (await db.connection()).exec_driver_sql("SELECT pg_backend_pid()")).scalar_one()
            out = await noshow.noshow_answer(w.ask, noshow.NoshowAnswerBody(actor_discord_id=dq, choice="opponent"),
                                             x_internal_key=KEY, db=_NoCommit(db))
            assert out["result"] == "to_organizers"
            tick = asyncio.ensure_future(_call(env, lambda s: noshow.advance_asks(s, w.tid)))
            assert await waiting_on(env, pid), "the tick did not wait for the answer"
            await db.commit()
        assert (await tick)[0][0] == "ok"
        await _decided(w, 1, "effort", marked=False)    # both answered, not alike: the earlier signup
    _run(monkeypatch, body)


class _NoCommit:
    """The session, its commit left to the test."""

    def __init__(self, db):
        self._db = db

    def __getattr__(self, name):
        return getattr(self._db, name)

    async def commit(self):
        return None


def test_the_locks_are_taken_in_the_one_order(monkeypatch):
    """The routes: identity key, the match's key, the match's row, the ask's row.
    The tick: the match's row, the ask's row, and only then the signup."""
    async def body(env):
        w = await _opened(env)
        dp = await _link(env, w.p, 1)
        sent = []

        def seen(conn, cursor, statement, parameters, context, executemany):
            sent.append(re.sub(r"\s+", " ", statement))
        event.listen(env.engine.sync_engine, "before_cursor_execute", seen)

        def at(*parts):
            hit = [i for i, s in enumerate(sent) if all(x in s for x in parts)]
            assert hit, (parts, sent)
            return hit[0]
        ROW = ("FROM tournament_matches", " FOR UPDATE")
        ASK = ("FROM tournament_noshow_asks", " FOR NO KEY UPDATE")
        await _answer(w, dp, "self")
        assert (at("pg_advisory_xact_lock_shared") < at("tournament-match:") < at(*ROW) < at(*ASK)
                < at("UPDATE tournament_noshow_asks"))
        await _set(w, state="organizer", organizer_until=datetime.now(timezone.utc) - MIN)
        await _over(w)
        sent.clear()
        await _call(env, lambda db: noshow.advance_asks(db, w.tid))
        assert at(*ROW) < at(*ASK) < at("UPDATE tournament_signups") < at("player_tournament_penalty")
        await _decided(w, 1, "effort")              # q neither answered nor is there: marked
    _run(monkeypatch, body)


def test_one_broken_step_does_not_stop_the_tick(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await _set(w, state="organizer", organizer_until=datetime.now(timezone.utc) - MIN)
        await _over(w)
        real = tournaments._apply_terminal_transitions

        async def broken(*a, **k):
            raise RuntimeError("planted")
        monkeypatch.setattr(tournaments, "_apply_terminal_transitions", broken)
        printed = await _sweep(w)                   # _sweep itself asserts that each step ended well
        assert "failed; again next tick: RuntimeError: planted" in printed
        assert (await _m(w))["status"] == "noshow_ask" and await _flags(w) == (False, False)
        monkeypatch.setattr(tournaments, "_apply_terminal_transitions", real)
        await _sweep(w)
        await _decided(w, 1, "effort")
    _run(monkeypatch, body)


@pytest.mark.parametrize("form", ["long", "short"])
def test_a_stake_that_cannot_go_back_is_named_once_an_hour_and_without_the_account(monkeypatch, form):
    """The ask stays open with its bet; the line has the sweep's own words, the match and the series. It ends at
    the first look after the balance covers the stake."""
    async def body(env):
        w = await (_opened if form == "long" else _short)(env)
        if form == "long":
            await _set(w, state="organizer", organizer_until=datetime.now(timezone.utc) - MIN)
        await _over(w)
        bettor = await env.player()
        await env.conn.execute("INSERT INTO bets (player_id, series_id, bet_on_player_id, amount, odds_multiplier,"
                               " created_at) VALUES ($1, $2, $3, 10, 2.0, NOW())", bettor.id, w.sid, w.p.id)
        await env.conn.execute("UPDATE players SET gold_spent = 4 WHERE id = $1", bettor.id)
        line = (f"[TOURNAMENT] match {w.mid}: a bet on series {w.sid} could not go back, "
                "the match stays open; needs an operator")
        with open(tournaments.__file__, encoding="utf-8") as fh:
            sweep = fh.read()
        for part in ("a bet on series {series_id} could not go back, ", "the match stays open; needs an operator"):
            assert part in sweep, part

        async def look():
            printed = await _sweep(w)
            for name in (str(bettor.id), bettor.sid, "StakeRefundRefused", "gold"):
                assert name not in printed, printed
            assert (await _m(w))["status"] == "noshow_ask" and await _flags(w) == (False, False)
            assert await env.conn.fetchval("SELECT settled_at FROM bets") is None
            return printed.splitlines().count(line)
        assert [await look() for _ in range(3)] == [1, 0, 0]
        noshow._stake_said[w.mid] -= noshow.STAKE_SAID_SECONDS
        assert [await look() for _ in range(2)] == [1, 0]
        await env.conn.execute("UPDATE players SET gold_spent = 10 WHERE id = $1", bettor.id)
        await _sweep(w)
        assert (await _m(w))["status"] == "forfeit" and w.mid not in noshow._stake_said
        assert await env.conn.fetchval("SELECT settlement_kind FROM bets") == "refunded"
        assert await env.conn.fetchval("SELECT gold_spent FROM players WHERE id = $1", bettor.id) == 0
    _run(monkeypatch, body)


@pytest.mark.parametrize("end", ["decided", "played"])
def test_that_line_comes_once_an_hour_also_behind_a_look_that_did_nothing(monkeypatch, end):
    """A game of the match ends between two refusals. The look behind it decides nothing, and the next refusal is
    not named at once. When it was named is forgotten with the ask: decided, or closed by a played result."""
    async def body(env):
        w = await _opened(env)
        await _set(w, state="organizer", organizer_until=datetime.now(timezone.utc) - MIN)
        await _over(w)
        bettor = await env.player()
        await env.conn.execute("INSERT INTO bets (player_id, series_id, bet_on_player_id, amount, odds_multiplier,"
                               " created_at) VALUES ($1, $2, $3, 10, 2.0, NOW())", bettor.id, w.sid, w.p.id)
        await env.conn.execute("UPDATE players SET gold_spent = 4 WHERE id = $1", bettor.id)

        async def look():
            printed = await _sweep(w)
            assert (await _m(w))["status"] == "noshow_ask"
            return printed.count("could not go back")
        assert await look() == 1
        named = noshow._stake_said[w.mid]
        await _game(w, ago=MIN)
        assert await look() == 0 and noshow._stake_said[w.mid] == named
        await env.conn.execute("UPDATE matches SET ended_at = NOW() - INTERVAL '2 hours'")
        assert await look() == 0                    # refused again, within the hour
        if end == "decided":
            await env.conn.execute("UPDATE players SET gold_spent = 10 WHERE id = $1", bettor.id)
        else:
            await env.conn.execute("UPDATE tournament_matches SET status = 'completed', winner_signup_id = $2,"
                                   " ended_at = NOW() WHERE id = $1", w.mid, w.sp)
        await _sweep(w)
        assert (await _ask(w))["state"] == ("decided" if end == "decided" else "superseded")
        assert w.mid not in noshow._stake_said
    _run(monkeypatch, body)


# -- C: the hold for a casual game of the pair ------------------------------------------

def test_C_a_casual_game_in_the_window_holds_the_automatic_decision(monkeypatch):
    async def body(env):
        boss, dboss = await _admin(env)
        w = await _opened(env)
        await _game(w, series=False, ranked=False, at=w.deadline - H)
        await _to_organizer(w)
        for rev in (3, 4):
            await _over(w)
            printed = await _sweep(w)
            a = await _ask(w)
            assert "HELD: 1 casual game" in printed
            assert (a["state"], a["org_event_rev"]) == ("organizer", rev)
            assert a["due_at"] > datetime.now(timezone.utc) + 23 * H
            assert (await _m(w))["status"] == "noshow_ask" and await _flags(w) == (False, False)
        await _choose(w, dboss, 2)                  # a person ends it
        await _sweep(w)
        await _decided(w, 2, "organizer")
    _run(monkeypatch, body)


@pytest.mark.parametrize("game", ["before", "after", "ranked", "voided"])
def test_C_no_other_game_holds_it(monkeypatch, game):
    async def body(env):
        w = await _opened(env)
        await _game(w, series=False, ranked=game == "ranked", at={
            "before": w.started - H, "after": datetime.now(timezone.utc) + 5 * MIN}.get(game, w.deadline - H))
        if game == "voided":
            await env.conn.execute("UPDATE matches SET invalidated_at = NOW()")
        await _to_organizer(w)
        await _over(w)
        await _sweep(w)
        await _decided(w, 1, "effort")
    _run(monkeypatch, body)


# -- S: the short form for a tournament with a start time ----------------------------------

async def _fight(w, ago="10 seconds", ended=False):
    room = (await _m(w))["photon_room_name"]
    await w.env.conn.execute(
        "INSERT INTO spectate_games (id, mode, source_ref, room_name, room_region, roster, fighter_target,"
        " room_capacity, spectator_cap, protocol_min, phase, started_at, last_attest_at, last_battle_at, ended_at)"
        " VALUES ($1, '1v1', $2, $3, '', '', 2, 4, 5, 1, 'battle', NOW(), NOW(),"
        f" NOW() - INTERVAL '{ago}', CASE WHEN $4 THEN NOW() END)", uuid.uuid4(), str(w.mid), room, ended)


@pytest.mark.parametrize("past,policy,opens", [(9, "tiebreak", False), (11, "tiebreak", True), (11, "ask", True)])
def test_S_the_short_ask_opens_ten_minutes_after_the_deadline(monkeypatch, past, policy, opens):
    async def body(env):
        w = await _world(env, kind="sync", policy=policy, past=past * MIN)
        await F.present(w, "p", "q")
        await _sweep(w)
        m, a = await _m(w), await _ask(w)
        assert (m["winner_signup_id"], await _flags(w)) == (None, (False, False))
        assert m["status"] == ("noshow_ask" if opens else "ready") and (a is not None) == opens
        if opens:
            assert a["ask_minutes"] == 10 and a["ask_until"] - a["entered_at"] == 10 * MIN
    _run(monkeypatch, body)


def test_S_an_unreadable_kind_opens_no_ask(monkeypatch):
    async def body(env):
        w = await _world(env, kind="sync", policy="tiebreak", past=11 * MIN)
        await F.present(w, "p", "q")
        real = tournaments._match_kind

        async def unreadable(*a):
            return None
        monkeypatch.setattr(tournaments, "_match_kind", unreadable)
        await _sweep(w)
        assert (await _m(w))["status"] == "ready" and await _ask(w) is None
        monkeypatch.setattr(tournaments, "_match_kind", real)           # control
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask"
    _run(monkeypatch, body)


@pytest.mark.parametrize("what,opens", [("fight", False), ("old_fight", True), ("ended_fight", True),
                                        ("game 44", False), ("game 46", True), ("nothing", True)])
def test_S_a_running_fight_or_a_recent_game_keeps_it_closed(monkeypatch, what, opens):
    async def body(env):
        w = await _world(env, kind="sync", policy="tiebreak", past=50 * MIN)
        await F.present(w, "p", "q")
        if what.startswith("game"):
            await _game(w, ago=int(what[-2:]) * MIN)
            await _score(w, 0, 1)
        elif what != "nothing":
            await _fight(w, ago="6 minutes" if what == "old_fight" else "10 seconds", ended=what == "ended_fight")
        await _sweep(w)
        assert ((await _m(w))["status"] == "noshow_ask") == opens and await _flags(w) == (False, False)
        if what == "game 46":
            a = await _ask(w)
            assert (a["ask_minutes"], a["games_played"], a["p1_series_wins"], a["p2_series_wins"]) == (10, 1, 0, 1)
    _run(monkeypatch, body)


# minutes since the deadline; p's last sign of life, that long ago; what else -> the ask opens, the match ends
SILENT = {"silent for 121 s": (3, timedelta(seconds=121), None, True, False),
          "silent for 119 s": (3, timedelta(seconds=119), None, False, False),
          "last seen 5 s before the deadline": (3, 3 * MIN + timedelta(seconds=5), None, True, False),
          "last seen 119 s before the deadline": (3, 3 * MIN + timedelta(seconds=119), None, True, False),
          "last seen 125 s before the deadline": (3, 3 * MIN + timedelta(seconds=125), None, False, True),
          "never seen": (3, None, None, False, True),
          "a fight runs": (4, 3 * MIN, "fight", False, False),
          "a fight runs, last seen long before the deadline": (3, 9 * MIN, "fight", False, False),
          "a game 44 minutes ago": (60, 43 * MIN, "game 44", False, False),
          "a game 46 minutes ago": (60, 43 * MIN, "game 46", True, False)}


@pytest.mark.parametrize("name", list(SILENT))
def test_S_a_player_who_was_there_and_falls_silent_is_asked_and_not_put_out(monkeypatch, name):
    """There at the deadline is a last beat no older than two minutes then: who counted as there and restarts his
    game sends the next beat after it."""
    past, ago, what, opens, ends = SILENT[name]

    async def body(env):
        w = await _world(env, kind="sync", policy="tiebreak", past=past * MIN)
        await F.present(w, "q")
        if ago is not None:
            await F.present(w, "p", ago=ago)
        if what == "fight":
            await _fight(w)
        elif what:
            await _game(w, ago=int(what[-2:]) * MIN)
            await _score(w, 1, 0)
        await _sweep(w)
        m, a = await _m(w), await _ask(w)
        assert (a is not None) == opens and m["status"] == ("noshow_ask" if opens else "forfeit" if ends else "ready")
        assert m["winner_signup_id"] == (w.sq if ends else None) and await _flags(w) == (ends, False)
        if opens:
            assert a["ask_minutes"] == 10 and a["state"] == "asking"
    _run(monkeypatch, body)


# p's and q's last sign of life in seconds ago; the kind; what else -> the match's status. The deadline was 180 s ago.
BOTH_SILENT = {"both fell silent": (125, 121, "sync", None, "noshow_ask"),
               "both were last seen just before it": (185, 240, "sync", None, "noshow_ask"),
               "one was not there at it": (125, 305, "sync", None, "double_forfeit"),
               "a fight runs": (125, 121, "sync", "fight", "ready"),
               "a fight runs, last seen long before it": (560, 580, "sync", "fight", "ready"),
               "both are banned": (125, 121, "sync", "ban", "double_forfeit"),
               "no start time": (125, 121, "async", None, "double_forfeit"),
               "the kind cannot be read": (125, 121, "sync", "unreadable", "ready")}


@pytest.mark.parametrize("name", list(BOTH_SILENT))
def test_S_two_players_who_were_there_and_fall_silent_together_are_asked(monkeypatch, name):
    p_ago, q_ago, kind, what, status = BOTH_SILENT[name]

    async def body(env):
        w = await _world(env, kind=kind, policy="tiebreak", past=3 * MIN)
        await F.present(w, "p", ago=timedelta(seconds=p_ago))
        await F.present(w, "q", ago=timedelta(seconds=q_ago))
        if what == "fight":
            await _fight(w)
        elif what == "ban":
            await F.ban(w, "p")
            await F.ban(w, "q")
        elif what == "unreadable":
            async def unreadable(*a):
                return None
            monkeypatch.setattr(tournaments, "_match_kind", unreadable)
        await _sweep(w)
        out = status == "double_forfeit"
        assert (await _m(w))["status"] == status and await _flags(w) == (out, out)
        a = await _ask(w)
        assert (a is not None) == (status == "noshow_ask")
        if a is not None:
            assert (a["ask_minutes"], a["state"]) == (10, "asking")
    _run(monkeypatch, body)


def test_S_a_player_who_closes_the_game_during_the_ask_loses_nothing(monkeypatch):
    async def body(env):
        w = await _world(env, kind="sync", past=11 * MIN)
        await F.present(w, "p", "q")
        await _sweep(w)
        w.ask = (await _ask(w))["id"]
        await env.conn.execute("UPDATE tournament_signups SET ready_at = NOW() - INTERVAL '5 minutes'"
                               " WHERE id = $1", w.sp)
        await F.present(w, "q")
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask" and await _flags(w) == (False, False)
    _run(monkeypatch, body)


async def _short(env):
    w = await _world(env, kind="sync", policy="tiebreak", past=11 * MIN)
    await F.present(w, "p", "q")
    await _sweep(w)
    w.ask = (await _ask(w))["id"]
    assert (await _ask(w))["ask_minutes"] == 10
    return w


@pytest.mark.parametrize("arm", ["nobody", "organizer", "disagree", "fight"])
def test_S_the_short_ask_has_one_stage(monkeypatch, arm):
    async def body(env):
        boss, dboss = await _admin(env)
        w = await _short(env)
        await _set(w, p1_dm_state="sent", p2_dm_state="sent")      # both were asked: only the form keeps the mark away
        if arm == "organizer":
            assert (await _choose(w, dboss, 2))[1]["result"] == "recorded"
            await _sweep(w)
            return await _decided(w, 2, "organizer", marked=False)
        if arm == "disagree":
            for n, x in enumerate((w.p, w.q)):
                got = await _answer(w, await _link(env, x, n), "self")
            assert got[1]["result"] == "to_organizers"
            a = await _ask(w)
            assert (a["state"], a["organizer_until"], a["org_event_rev"]) == ("asking", None, 2)
            assert a["due_at"] == a["ask_until"]
        if arm == "fight":
            await _fight(w)
            await _over(w)
            await _sweep(w)
            assert (await _m(w))["status"] == "noshow_ask"
            await env.conn.execute("UPDATE spectate_games SET ended_at = NOW()")
        await F.present(w, "p", "q", ago=5 * MIN)   # both closed the game since: the short form marks nobody
        await _over(w)
        await _sweep(w)
        await _decided(w, 1, "effort", marked=False)
        n = await _m(w, w.nxt)
        assert n["p1_signup_id"] == w.sp and n["status"] in ("ready", "scheduled")
    _run(monkeypatch, body)


@pytest.mark.parametrize("arm", ["agreed", "organizer", "gave up", "removed"])
def test_S_no_decision_is_written_while_a_fight_runs(monkeypatch, arm):
    async def body(env):
        boss, dboss = await _admin(env)
        w = await _short(env)
        await _fight(w)
        if arm == "agreed":
            await _answer(w, await _link(env, w.p, 1), "opponent")
            assert (await _answer(w, await _link(env, w.q, 2), "self"))[1]["result"] == "agreed"
        elif arm == "organizer":
            assert (await _choose(w, dboss, 2))[1]["result"] == "recorded"
        elif arm == "gave up":
            assert (await _press_forfeit(w, "p"))[0] == "ok"
        else:
            await _remove(env, w.p)
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask" and (await _ask(w))["state"] == "asking"
        await env.conn.execute("UPDATE spectate_games SET ended_at = NOW()")     # over, and no report came
        await _sweep(w)
        how = {"gave up": "conceded", "removed": "ban"}.get(arm, arm)
        await _decided(w, 2, how, marked=arm == "removed")
    _run(monkeypatch, body)


@pytest.mark.parametrize("arm", ["agreed", "organizer", "gave up", "removed", "nobody"])
def test_S_the_45_minutes_after_a_game_hold_only_the_timers(monkeypatch, arm):
    """The last game ended ten minutes ago, q leads, no fight runs. What a person said for p acts at the next tick, a
    removed account too; the end of the ask's own time waits for the 45 minutes, and then the lead decides."""
    async def body(env):
        boss, dboss = await _admin(env)
        w = await _short(env)
        await _game(w, ago=10 * MIN)
        await _score(w, 0, 1)
        if arm == "agreed":
            await _answer(w, await _link(env, w.p, 1), "self")
            assert (await _answer(w, await _link(env, w.q, 2), "opponent"))[1]["result"] == "agreed"
        elif arm == "organizer":
            assert (await _choose(w, dboss, 1))[1]["result"] == "recorded"
        elif arm == "gave up":
            assert (await _press_forfeit(w, "q"))[0] == "ok"
        elif arm == "removed":
            await _remove(env, w.q)
        else:
            await _over(w)
        await _sweep(w)
        if arm != "nobody":
            how = {"gave up": "conceded", "removed": "ban"}.get(arm, arm)
            return await _decided(w, 1, how, marked=arm == "removed")
        assert (await _m(w))["status"] == "noshow_ask" and (await _ask(w))["state"] == "asking"
        await env.conn.execute("UPDATE matches SET ended_at = NOW() - INTERVAL '46 minutes'")
        await _sweep(w)
        await _decided(w, 2, "series_lead", marked=False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("form", ["long", "short"])
def test_a_voided_game_holds_no_timer_of_the_ask(monkeypatch, form):
    async def body(env):
        w = await (_opened if form == "long" else _short)(env)
        if form == "long":
            await _set(w, state="organizer", organizer_until=datetime.now(timezone.utc) - MIN)
        await _over(w)
        await _game(w, ago=10 * MIN)
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask"                 # control: a game that counts
        await env.conn.execute("UPDATE matches SET invalidated_at = NOW()")
        await _sweep(w)
        await _decided(w, 1, "effort", marked=form == "long")
    _run(monkeypatch, body)


@pytest.mark.parametrize("there", ["", "q"])
def test_the_wait_for_a_fight_ends_with_its_last_attest(monkeypatch, there):
    """The fight began before the deadline and neither game sent a beat since; the row is never closed. The match waits
    while the last battle attest is less than five minutes old, and is decided at the first tick behind that."""
    async def body(env):
        w = await _world(env, kind="sync", policy="tiebreak", past=8 * MIN)
        await F.present(w, "p", "q", ago=17 * MIN)
        await _fight(w, ago="280 seconds")
        await F.present(w, *there)
        await _sweep(w)
        assert (await _m(w))["status"] == "ready" and await _flags(w) == (False, False)
        await env.conn.execute("UPDATE spectate_games SET last_battle_at = NOW() - INTERVAL '301 seconds'")
        await _sweep(w)
        m = await _m(w)
        assert (m["status"], await _flags(w)) == (("forfeit", (True, False)) if there
                                                  else ("double_forfeit", (True, True)))
        assert not there or m["winner_signup_id"] == w.sq
    _run(monkeypatch, body)


def test_a_concession_before_any_ask_waits_for_a_running_fight_and_not_for_the_45_minutes(monkeypatch):
    """The match is open past its deadline, a game ended ten minutes ago and the next one runs."""
    async def body(env):
        w = await _world(env, kind="sync", policy="tiebreak", past=5 * MIN)
        await F.present(w, "p", "q")
        await _game(w, ago=10 * MIN)
        await _score(w, 1, 0)
        await _fight(w)
        assert await _press_forfeit(w, "p") == ("ok", {"ok": True, "result": "forfeit_recorded"})
        await _sweep(w)
        assert (await _m(w))["status"] == "ready"
        await env.conn.execute("UPDATE spectate_games SET ended_at = NOW()")
        await _sweep(w)
        m = await _m(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq)
        assert await _flags(w) == (False, False) and await _ask(w) is None
    _run(monkeypatch, body)


def test_S_the_loser_of_a_short_ask_plays_on_in_the_losers_bracket(monkeypatch):
    async def body(env):
        w = await _short(env)
        await env.conn.execute("UPDATE tournaments SET format = 'double_elim_bo3' WHERE id = $1", w.tid)
        other = await env.conn.fetchval("SELECT id FROM tournament_matches WHERE tournament_id = $1 AND slot_idx = 1",
                                        w.tid)
        low = await F.match(env, w.tid, "L", 2, 0, None, None, "pending", kind="sync", prereqs=[w.mid, other],
                            roles=["L", "L"])
        await _over(w)
        await _sweep(w)
        await _decided(w, 1, "effort", marked=False)
        n = await _m(w, low)
        assert (n["p1_signup_id"], n["p2_signup_id"], n["winner_signup_id"]) == (w.sq, w.ss, None), dict(n)
        assert n["status"] in ("ready", "scheduled")
    _run(monkeypatch, body)


@pytest.mark.parametrize("arm", ["lead", "lone answer", "missed share", "signup"])
def test_S_without_agreement_lead_then_answer_then_misses_then_signup(monkeypatch, arm):
    """Each arm names a seat that the keys behind it do not, and the long form's
    first three keys name the other one in every arm."""
    want = {"lead": (2, "series_lead"), "lone answer": (2, "effort"), "missed share": (2, "effort"),
            "signup": (1, "effort")}[arm]

    async def body(env):
        w = await _short(env)
        now = datetime.now(timezone.utc)
        other = "p1" if want[0] == 2 else "p2"
        await _set(w, **{other + "_last_ready_at": now, other + "_checkin_answer": "contacted_no_response",
                         other + "_checkin_at": now, other + "_extension_at": now})
        if arm == "lead":
            await _game(w, ago=46 * MIN)
            await _score(w, 0, 1)
            await F.present(w, "q")                  # the leader gave a sign too: his lead counts
        if arm in ("lead", "lone answer"):
            who, n = (w.p, 1) if arm == "lead" else (w.q, 2)
            assert (await _answer(w, await _link(env, who, n), "self"))[1]["result"] == "recorded"
        if arm in ("lone answer", "missed share"):
            await env.conn.execute("UPDATE tournament_signups SET penalty_at_signup = CASE WHEN id = $1 THEN 0.5 ELSE 0"
                                   " END", w.sq if arm == "lone answer" else w.sp)
        await _over(w)
        await _sweep(w)
        await _decided(w, want[0], want[1], marked=False)
    _run(monkeypatch, body)


# Every key names p: his lead (where there is one), fewer missed tournaments, the earlier signup.
# p's wins; whose game is open as the ask closes; who answered -> who goes on, how
GONE = {"leader gone, the other is there": (1, "q", "", 2, "effort"),
        "both gone, the other answered": (1, "", "q", 1, "series_lead"),
        "gone at 0-0, the other is there": (0, "q", "", 2, "effort"),
        "both there": (1, "pq", "", 1, "series_lead"),
        "both silent": (1, "", "", 1, "series_lead"),
        "leader gone and answered, the other is there": (1, "q", "p", 2, "effort")}


@pytest.mark.parametrize("name", list(GONE))
def test_S_who_is_gone_the_whole_ask_does_not_go_on_over_who_is_there(monkeypatch, name):
    wins, there, answered, seat, how = GONE[name]

    async def body(env):
        w = await _short(env)
        if wins:
            await _game(w, ago=46 * MIN)
            await _score(w, wins, 0)
        await env.conn.execute("UPDATE tournament_signups SET penalty_at_signup = 0.5 WHERE id = $1", w.sq)
        await env.conn.execute("UPDATE tournament_signups SET signed_up_at = (SELECT signed_up_at FROM"
                               " tournament_signups WHERE id = $1) + INTERVAL '1 day' WHERE id = $2", w.sp, w.sq)
        await F.present(w, "p", "q", ago=3 * MIN)
        await F.present(w, *there)
        if answered:
            who = getattr(w, answered)
            assert (await _answer(w, await _link(env, who, 1), "self"))[1]["result"] == "recorded"
        await _over(w)
        await _sweep(w)
        await _decided(w, seat, how, marked=False)
    _run(monkeypatch, body)


# who leads 1-0; p's and q's last beat in seconds before the end of a ten-minute ask -> who goes on, how
AT_THE_END = {"p had one beat early, q waited": ("p", 570, 5, 2, "effort"),
              "q had one beat early, p waited": ("q", 5, 570, 1, "effort"),
              "p gone for more than two minutes": ("p", 125, 5, 2, "effort"),
              "p back in time, both there": ("p", 100, 5, 1, "series_lead"),
              "q back in time, both there": ("q", 5, 100, 2, "series_lead"),
              "both had one beat early": ("q", 560, 570, 2, "series_lead")}


@pytest.mark.parametrize("name", list(AT_THE_END))
def test_S_there_is_a_beat_as_the_ask_closes_and_not_one_early_in_it(monkeypatch, name):
    """The one who waited to the end goes on over the leader who did not; who leads decides as before when both
    are there, or neither. The seat that loses is not marked and has no miss."""
    leader, p_ago, q_ago, seat, how = AT_THE_END[name]

    async def body(env):
        w = await _short(env)
        await _game(w, ago=46 * MIN)
        await _score(w, int(leader == "p"), int(leader == "q"))
        await _set(w, entered_at=datetime.now(timezone.utc) - 10 * MIN)
        await F.present(w, "p", ago=timedelta(seconds=p_ago))
        await F.present(w, "q", ago=timedelta(seconds=q_ago))
        await _over(w)
        await _sweep(w)
        await _decided(w, seat, how, marked=False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("leader,open_too", [("p", False), ("p", True), ("q", True), ("q", False)])
def test_S_nobody_goes_on_against_his_own_word_not_by_his_lead_either(monkeypatch, leader, open_too):
    """q alone answers that p goes on, with his game closed or open, and p is gone: p goes on, whoever leads."""
    async def body(env):
        w = await _short(env)
        await _game(w, ago=46 * MIN)
        await _score(w, int(leader == "p"), int(leader == "q"))
        await F.present(w, "p", "q", ago=3 * MIN)
        if open_too:
            await F.present(w, "q")
        assert (await _answer(w, await _link(env, w.q, 1), "opponent"))[1]["result"] == "recorded"
        await _over(w)
        await _sweep(w)
        await _decided(w, 1, "effort", marked=False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("there,seat,how", [("pq", 2, "series_lead"), ("", 2, "series_lead"), ("q", 2, "effort"),
                                            ("p", 1, "effort")])
def test_S_each_names_the_other_and_the_lead_decides(monkeypatch, there, seat, how):
    """Nobody can be taken at his word then: both answered, and not alike. So the order is the usual one: the one who
    is there when the other is not, though q leads; with both there, or neither, q's lead."""
    async def body(env):
        w = await _short(env)
        await _game(w, ago=46 * MIN)
        await _score(w, 0, 1)
        for n, x in enumerate((w.p, w.q)):
            got = await _answer(w, await _link(env, x, n), "opponent")
        assert got[1]["result"] == "to_organizers"
        await F.present(w, "p", "q", ago=3 * MIN)
        await F.present(w, *there)
        await _over(w)
        await _sweep(w)
        await _decided(w, seat, how, marked=False)
    _run(monkeypatch, body)


def test_11_in_the_long_ask_the_lead_counts_also_for_a_player_who_is_gone(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await _game(w, ago=46 * MIN)
        await _score(w, 1, 0)
        await _to_organizer(w)
        await F.present(w, "q")
        await _over(w)
        await _sweep(w)
        await _decided(w, 1, "series_lead", marked=False)
    _run(monkeypatch, body)


# What stands for p, who alone answers "My opponent goes through": his lead, or one of the first three keys.
AGAINST_HIS_WORD = {"a lead": None, "the later ready-up": {"p1_last_ready_at": T0},
                    "the better check-in": {"p1_checkin_answer": "contacted_no_response", "p1_checkin_at": T0},
                    "more time asked": {"p1_extension_at": T0}}


@pytest.mark.parametrize("name", list(AGAINST_HIS_WORD))
def test_11_in_the_long_ask_a_lone_answer_for_the_opponent_comes_before_everything_on_record(monkeypatch, name):
    """q, away and silent, goes on and is not marked, though p has more on record. Nor is p."""
    async def body(env):
        w = await _opened(env)
        if AGAINST_HIS_WORD[name] is None:
            await _game(w, ago=46 * MIN)
            await _score(w, 1, 0)
        else:
            await _set(w, **AGAINST_HIS_WORD[name])
        assert (await _answer(w, await _link(env, w.p, 1), "opponent"))[1]["result"] == "recorded"
        await _to_organizer(w)
        assert (await _m(w))["winner_signup_id"] is None, "the organizers have their time first"
        await _over(w)
        await _sweep(w)
        await _decided(w, 2, "effort", marked=False)
    _run(monkeypatch, body)


def test_11_the_long_ask_still_asks_for_the_effort_before_a_lone_i_go_through(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await _set(w, p2_last_ready_at=datetime.now(timezone.utc) - H)
        assert (await _answer(w, await _link(env, w.p, 1), "self"))[1]["result"] == "recorded"
        await _to_organizer(w)
        await _over(w)
        await _sweep(w)
        await _decided(w, 2, "effort", marked=False)          # p answered: not marked
    _run(monkeypatch, body)


async def _held(w):
    """The state no code writes for a short ask; its readers stay closed to it."""
    await _set(w, state="organizer", organizer_until=datetime.now(timezone.utc) + H)


def test_S_a_casual_game_does_not_hold_the_short_ask(monkeypatch):
    async def body(env):
        w = await _short(env)
        await _game(w, series=False, ranked=False, ago=2 * MIN)
        (entry,) = await _outbox(env)
        assert entry["casual_games"] == 1, "the organizers read of it while they can choose"
        await _over(w)
        printed = await _sweep(w)
        assert "HELD" not in printed
        await _decided(w, 1, "effort", marked=False)
    _run(monkeypatch, body)


async def _seen(w, p):
    """(the match's status in /current, in /my-active-matches, the seat's label
    in /current) as p reads them; None: not listed."""
    from sqlalchemy import select
    from models import Player
    async with w.env.sm() as db:
        who = None if p is None else (await db.execute(select(Player).where(Player.id == p.id))).scalar_one()
        cur = await tournaments._build_current_response(db, await tournaments._get_tournament(db, w.tid), who)
        mine = [] if p is None else (await tournaments.my_active_matches(steam_id=p.sid, db=db))["matches"]
    (status,) = [m.status for m in cur.matches if m.match_id == w.mid]
    (label,) = [s.progress_label for s in cur.signups if s.signup_id == w.sp]
    return status, next((x["status"] for x in mine if x["match_id"] == str(w.mid)), None), label


def test_S_the_match_reads_ready_to_its_two_players_and_to_nobody_else(monkeypatch):
    """Client v1.41.0 offers the room, and connects to it, only for 'ready'."""
    async def body(env):
        w = await _short(env)
        for p in (w.p, w.q):
            assert await _seen(w, p) == ("ready", "ready", "WB R1")
            async with env.sm() as db:
                (x,) = (await tournaments.my_active_matches(steam_id=p.sid, db=db))["matches"]
            assert x["my_ready"] and x["opp_ready"] and x["photon_room_name"] == (await _m(w))["photon_room_name"]
        for p in (w.r, None):
            assert await _seen(w, p) == ("noshow_ask", None, "WB R1")
        # the other side: what is stored, and what the server decides by, is the ask
        assert (await _m(w))["status"] == "noshow_ask"
        assert await main_series(env, w) == w.sid
        await _held(w)
        for p in (w.p, w.q):
            assert await _seen(w, p) == ("noshow_ask", "noshow_ask", "waiting for an organizer")
        assert await _seen(w, w.r) == ("noshow_ask", None, "waiting for an organizer")
    _run(monkeypatch, body)


async def main_series(env, w):
    """The series a report from the match's own room is taken for."""
    async with env.sm() as db:
        s = await main._find_current_active_series(db, w.p.id, w.q.id, room_id=(await _m(w))["photon_room_name"])
        return None if s is None else s.id


def test_the_long_ask_never_reads_ready(monkeypatch):
    async def body(env):
        w = await _opened(env)
        for p in (w.p, w.q):
            assert await _seen(w, p) == ("noshow_ask", "noshow_ask", "WB R1")
        await _to_organizer(w)
        assert await _seen(w, w.p) == ("noshow_ask", "noshow_ask", "waiting for an organizer")
        await env.conn.execute("UPDATE tournament_matches SET status = 'ready' WHERE id = $1", w.mid)
        assert (await _seen(w, w.p))[:2] == ("ready", "ready")      # control: an ordinary match reads as stored
    _run(monkeypatch, body)


# -- M: main.py's places ---------------------------------------------------------------------

def test_M_a_game_of_the_pair_binds_to_the_match_while_the_ask_is_open(monkeypatch):
    """A match without a start time comes first in any room, also before a newer ordinary series of the pair. A match
    with one comes first in its own room alone: in a private room the newer series does."""
    async def body(env):
        async def found(w, room):
            async with env.sm() as db:
                s = await main._find_current_active_series(db, w.p.id, w.q.id, room_id=room)
                return None if s is None else s.id

        async def newer(w):
            """An ordinary series of the pair, begun just now."""
            sid = uuid.uuid4()
            await env.conn.execute(
                "INSERT INTO ranked_series (id, player1_id, player2_id, status, is_tournament, p1_series_wins,"
                " p2_series_wins, live_p1_points, live_p2_points, is_private, created_at)"
                " VALUES ($1, $2, $3, 'active', FALSE, 0, 0, 0, 0, FALSE, NOW())", sid, w.p.id, w.q.id)
            return sid
        for make, any_room in ((_opened, True), (_short, False)):
            w = await make(env)
            own = (await _m(w))["photon_room_name"]
            assert (await _m(w))["status"] == "noshow_ask" and own
            # has_open_tournament_match and the read behind it: any room of an async pair, else its own alone
            assert await found(w, "private-room") == (w.sid if any_room else None)
            assert await found(w, own) == w.sid
            other = await newer(w)
            assert await found(w, "private-room") == (w.sid if any_room else other)
            # the room's own read comes first: the match's room wins over a newer ordinary series
            assert await found(w, own) == w.sid
            await env.conn.execute("UPDATE tournament_matches SET status = 'forfeit' WHERE id = $1", w.mid)
            for room in ("private-room", own):
                assert await found(w, room) == other                    # control: a decided match takes none
    _run(monkeypatch, body)


def test_M_a_report_is_taken_while_the_ask_is_open_and_not_after(monkeypatch):
    async def body(env):
        w = await _opened(env)
        gate = (lambda db: main._assert_tournament_report_match_open(db, w.mid))
        assert (await _call(env, gate))[0][0] == "ok"
        await env.conn.execute("UPDATE tournament_matches SET status = 'forfeit' WHERE id = $1", w.mid)
        assert (await _call(env, gate))[0] == ("http", 409, "Tournament match is closed")
    _run(monkeypatch, body)


def test_M_the_spectators_test_knows_the_room_during_the_ask(monkeypatch):
    async def body(env):
        w = await _short(env)
        game = {"mode": "1v1", "room_name": (await _m(w))["photon_room_name"], "source_ref": str(w.mid)}

        async def kind():
            async with env.sm() as db:
                return await main._spectate_mandatory_class(db, game)
        assert await kind() == "sync_room"
        await env.conn.execute("UPDATE tournament_matches SET status = 'forfeit' WHERE id = $1", w.mid)
        assert await kind() == ""
    _run(monkeypatch, body)


def test_M_the_queue_is_closed_to_a_player_in_a_short_ask_only(monkeypatch):
    BLOCK = "Your tournament match is up next - play it first (F5 -> Tournaments)"

    async def body(env):
        async def held(env):
            w = await _short(env)
            await _held(w)
            return w
        for make, blocked in ((_short, True), (_opened, False), (held, False)):
            w = await make(env)
            ans = await env.call(lambda db: main.queue_join(
                main.QueueJoinRequest(steam_id=w.p.sid, display_name=w.p.name), Req(w.p.sid), db))
            assert ((ans.status, ans.body) == (409, BLOCK)) == blocked, ans
            if not blocked:
                assert ans.status == 200, ans
    _run(monkeypatch, body)


# -- 16, 19: what is shown and what is owed ---------------------------------------------------

def test_16_the_waiting_player_reads_the_waiting_round():
    def m(round_, status, winner, a=A, b=B):
        return SimpleNamespace(id=round_, round=round_, bracket_side="W", status=status, winner_signup_id=winner,
                               p1_signup_id=a, p2_signup_id=b)
    won = m(1, "completed", A, b=uuid.UUID(int=9))
    assert tournaments._compute_progress_labels(None, [won])[A] == "advanced"          # control
    assert tournaments._compute_progress_labels(None, [won, m(2, "noshow_ask", None)])[A] == "WB R2"
    assert tournaments._compute_progress_labels(None, [won, m(2, "noshow_ask", None)], {2})[A] == (
        "waiting for an organizer")


def test_the_current_answer_shows_the_callers_own_ask_and_not_the_opponents_choice(monkeypatch):
    async def body(env):
        w = await _opened(env)
        await _answer(w, await _link(env, w.p, 1), "opponent")

        async def mine(sig):
            async with env.sm() as db:
                return await noshow.my_ask(db, w.tid, sig)
        p, q = await mine(w.sp), await mine(w.sq)
        assert (p["my_choice"], p["opponent_answered"]) == ("opponent", False)
        assert (q["my_choice"], q["opponent_answered"]) == (None, True)
        assert str(w.sq) not in repr(q) and "opponent_choice" not in q
        assert await mine(w.sr) is None
        await env.conn.execute("UPDATE tournament_matches SET status = 'completed' WHERE id = $1", w.mid)
        assert await mine(w.sp) is None
    _run(monkeypatch, body)


def test_the_tournament_answer_carries_the_ask_the_label_and_the_region_of_the_match(monkeypatch):
    """T:895, T:1119 and the new field, through the route's own builder."""
    from sqlalchemy import select
    from models import Player

    async def body(env):
        w = await _short(env)
        await env.conn.execute("UPDATE tournaments SET photon_region = 'us' WHERE id = $1", w.tid)
        await env.conn.execute("UPDATE tournament_matches SET photon_region = 'eu' WHERE id = $1", w.mid)

        async def current(p):
            async with env.sm() as db:
                who = (await db.execute(select(Player).where(Player.id == p.id))).scalar_one()
                return await tournaments._build_current_response(
                    db, await tournaments._get_tournament(db, w.tid), who)
        mine, other = await current(w.p), await current(w.r)
        assert mine.photon_region == "eu" and other.photon_region == "us"
        assert (mine.my_noshow_ask.state, mine.my_noshow_ask.my_choice) == ("asking", None)
        assert other.my_noshow_ask is None
        assert mine.my_noshow_ask.short is True
        got = (await _call(env, lambda db: tournaments.internal_watch(x_internal_key=KEY, db=db)))[0]
        (t,) = [x for x in got[1]["tournaments"] if x["tournament_id"] == str(w.tid)]
        states = {m["status"]: m["noshow_state"] for m in t["matches"]}
        assert t["noshow_policy"] == "tiebreak" and states["noshow_ask"] == "asking" and states["completed"] is None
    _run(monkeypatch, body)


async def _outbox(env):
    return (await _call(env, lambda db: noshow.noshow_outbox(x_internal_key=KEY, db=db)))[0][1]["asks"]


async def _deliver(w, channel, outcome, rev=None):
    got = (await _call(w.env, lambda db: noshow.noshow_delivery(
        w.ask, noshow.NoshowDeliveryBody(channel=channel, outcome=outcome, rev=rev), x_internal_key=KEY, db=db)))[0]
    return got[1]["result"] if got[0] == "ok" else got[1]


def test_19_each_message_is_owed_until_it_is_reported_once(monkeypatch):
    async def body(env):
        w = await _opened(env, asked=False)
        dp = await _link(env, w.p, 1)
        (a,) = await _outbox(env)
        assert a["ask_id"] == str(w.ask) and a["open"] and [s["dm_state"] for s in a["seats"]] == ["pending"] * 2
        assert (a["seats"][0]["discord_id"], a["seats"][1]["discord_id"]) == (dp, None)
        assert w.p.sid not in repr(a) and w.q.sid not in repr(a)
        assert await _deliver(w, "dm_p1", "sent") == "recorded"
        assert await _deliver(w, "dm_p1", "dm_closed") == "already_recorded"
        assert (await _ask(w))["p1_dm_state"] == "sent"
        assert (await _outbox(env))[0]["seats"][0]["discord_id"] is None
        assert await _deliver(w, "org", "sent", 2) == 422 and (await _ask(w))["org_posted_rev"] == 0   # none such yet
        assert await _deliver(w, "org", "sent", 1) == "recorded"
        assert await _deliver(w, "org", "sent") == 422 and await _deliver(w, "org", "dm_closed", 1) == 422
        assert await _deliver(w, "dm_p2", "no_link") == "recorded"
        assert await _outbox(env) == []
        await _to_organizer(w)
        assert (await _outbox(env))[0]["org_event_rev"] == 2
        assert await _deliver(w, "org", "sent", 2) == "recorded"
        assert await _deliver(w, "org", "sent", 1) == "already_recorded"
        assert (await _ask(w))["org_posted_rev"] == 2
    _run(monkeypatch, body)


def test_a_question_is_on_the_page_whatever_posts_the_staff_channel_owes(monkeypatch):
    """Twenty older asks are decided and their posts are not taken; the page has room for twenty."""
    async def body(env):
        w = await _opened(env, asked=False)
        cols = [r[0] for r in await env.conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema()"
            " AND table_name = 'tournament_noshow_asks'")]
        new = {"id": "$1", "match_id": "$2", "state": "'decided'", "p1_dm_state": "'sent'", "p2_dm_state": "'sent'",
               "entered_at": "entered_at - INTERVAL '1 day'", "org_event_rev": "2", "org_posted_rev": "1",
               "decided_by": "'effort'", "decided_signup_id": "p1_signup_id", "decided_at": "NOW()"}
        assert set(new) <= set(cols)
        for i in range(20):
            mid = await F.match(env, w.tid, "W", 9, i, w.sp, w.sq, "forfeit", winner=w.sp)
            await env.conn.execute("INSERT INTO tournament_noshow_asks (" + ", ".join(cols) + ") SELECT "
                                   + ", ".join(new.get(c, c) for c in cols)
                                   + " FROM tournament_noshow_asks WHERE id = $3", uuid.uuid4(), mid, w.ask)
        page = await _outbox(env)
        assert len(page) == 20 and page[0]["ask_id"] == str(w.ask) and page[0]["open"]
        assert not any(a["open"] for a in page[1:])
        for channel in ("dm_p1", "dm_p2"):
            assert await _deliver(w, channel, "sent") == "recorded"
        assert str(w.ask) not in [a["ask_id"] for a in await _outbox(env)]       # its own post waits its turn
    _run(monkeypatch, body)


@pytest.mark.parametrize("told", ["behind the end", "before it"])
def test_the_stored_rate_and_a_later_count_agree_on_a_message_sent_as_the_ask_was_decided(monkeypatch, told):
    """q was called up, and an organizer chose p. The message goes out behind the moment that ends the match: no miss,
    neither in the rate that is stored with the loss nor in any later count. Sent before it, it is a miss in both."""
    async def body(env):
        import test_tournament_waiting_list_pg as calls
        w = await _opened(env)

        async def tell(db):
            await tournaments._tell_called_up(db, await tournaments._get_tournament(db, w.tid), w.q.id)
        got, _ = await _call(env, tell)
        assert got[0] == "ok", got
        (dm,) = await calls._dms(env, w.q)
        await _to_organizer(w)
        await _set(w, organizer_choice_signup_id=w.sp)
        real, sent = tournaments._evidence, []
        if told == "before it":
            sent.append(await calls._ack(env, dm["id"]))
            await env.conn.execute("UPDATE pending_dms SET delivered_at = delivered_at - INTERVAL '1 minute'"
                                   " WHERE id = $1", dm["id"])

        async def read(db, p1, p2, due):
            got = await real(db, p1, p2, due)
            if not sent:
                sent.append(await calls._ack(env, dm["id"]))
            return got
        monkeypatch.setattr(tournaments, "_evidence", read)
        await _sweep(w)
        m = await _m(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sp) and sent, dict(m)
        stored = await env.conn.fetchval("SELECT missed_90d FROM player_tournament_penalty WHERE player_id = $1", w.q.id)
        assert (stored, await calls._misses(w, "q")) == ((1, (1.0, 1, 1)) if told == "before it" else (0, (0.0, 1, 0)))
    _run(monkeypatch, body)


def test_a_game_played_before_the_first_poll_is_in_the_question(monkeypatch):
    """The ask opened at 0-0 and the bot was away. The pair plays a game, then the bot asks: its words about casual
    games follow this count."""
    async def body(env):
        w = await _opened(env, asked=False)
        assert [a["games_played"] for a in await _outbox(env)] == [0]
        await _game(w, ago=MIN)
        (a,) = await _outbox(env)
        assert a["games_played"] == 1 and [s["dm_state"] for s in a["seats"]] == ["pending"] * 2
        await env.conn.execute("UPDATE matches SET invalidated_at = NOW()")
        assert [a["games_played"] for a in await _outbox(env)] == [0]        # a voided game is none
    _run(monkeypatch, body)


def test_no_question_is_owed_for_a_match_that_no_longer_waits(monkeypatch):
    async def body(env):
        w = await _opened(env, asked=False)
        assert len(await _outbox(env)) == 1
        await env.conn.execute("UPDATE tournament_matches SET status = 'completed' WHERE id = $1", w.mid)
        assert await _outbox(env) == []
    _run(monkeypatch, body)


def test_the_next_async_tournament_keeps_the_rule_of_the_last_one(monkeypatch):
    async def body(env):
        for policy in ("tiebreak", "ask"):
            await env.conn.execute("DELETE FROM tournaments")
            tid = await _tournament(env, "completed")
            await env.conn.execute("UPDATE tournaments SET noshow_policy = $2, created_at = NOW() -"
                                   " INTERVAL '30 days', ended_at = NOW() - INTERVAL '3 days' WHERE id = $1",
                                   tid, policy)
            got, _ = await _call(env, tournaments._ensure_next_tournament)
            assert got[0] == "ok"
            rows = await env.conn.fetch("SELECT kind, noshow_policy FROM tournaments WHERE id <> $1", tid)
            assert {r["kind"]: r["noshow_policy"] for r in rows} == {"async": policy, "sync": "tiebreak"}
    _run(monkeypatch, body)


# -- 18: the migration ----------------------------------------------------------------------------

SQL_DIR = os.path.normpath(os.path.join(HERE, "..", "sql"))


def _sql(prefix):
    names = [n for n in os.listdir(SQL_DIR) if n.startswith(prefix) and n.endswith("_tournament_noshow_ask.sql")]
    assert len(names) == 1, names
    with open(os.path.join(SQL_DIR, names[0]), encoding="utf-8") as fh:
        return fh.read()


def _number():
    (n,) = [x[:-len("_tournament_noshow_ask.sql")] for x in os.listdir(SQL_DIR)
            if x.endswith("_tournament_noshow_ask.sql") and not x.startswith("rollback_")]
    return n


async def _as_the_migration_makes_it(env):
    """The case schema has the table and the policy's column from the model, without the migration's checks and
    defaults: the migration's CREATE and ADD COLUMN find them there. Here both come from the migration."""
    await env.conn.execute("DROP TABLE tournament_noshow_asks")
    await env.conn.execute("ALTER TABLE tournaments DROP COLUMN noshow_policy")
    await env.conn.execute(_sql(_number()))


def test_18_the_table_refuses_what_no_ask_can_be(monkeypatch):
    async def body(env):
        await _as_the_migration_makes_it(env)
        await env.conn.execute(_sql(_number()))      # a second run changes nothing
        w = await _opened(env)
        other = uuid.uuid4()
        for col in ({"state": "decided"}, {"state": "waiting"}, {"state": "organizer"},
                    {"p1_choice_signup_id": other}, {"organizer_choice_signup_id": other},
                    {"decided_by": "effort"}, {"p1_dm_state": "maybe"}, {"p2_signup_id": w.sp}, {"ask_minutes": 0},
                    {"state": "decided", "decided_by": "coin", "decided_signup_id": w.sp,
                     "decided_at": datetime.now(timezone.utc)}):
            with pytest.raises(asyncpg.CheckViolationError):
                await _set(w, **col)
        with pytest.raises(asyncpg.CheckViolationError):
            await env.conn.execute("UPDATE tournaments SET noshow_policy = 'x' WHERE id = $1", w.tid)
        await _set(w, p1_choice_signup_id=w.sq)      # control
        # the rollback refuses while a match waits, and works after it
        with pytest.raises(asyncpg.RaiseError):
            await env.conn.execute(_sql("rollback_" + _number()))
        await env.conn.execute("ROLLBACK")
        assert await env.conn.fetchval("SELECT to_regclass('tournament_noshow_asks') IS NOT NULL")
    _run(monkeypatch, body)


def test_the_data_statement_turns_on_one_waiting_tournament_and_refuses_a_start_time(monkeypatch):
    with open(os.path.join(HERE, "..", "..", "tools", "noshow_ask_turn_on.sql"), encoding="utf-8") as fh:
        text = fh.read()
    NOBODY = "00000000-0000-0000-0000-000000000000"
    assert text.count(NOBODY) == 1

    async def body(env):
        async def turn_on(tid):
            try:
                await env.conn.execute(text.replace(NOBODY, str(tid)))
                said = "done"
            except asyncpg.RaiseError as e:
                await env.conn.execute("ROLLBACK")
                said = str(e)
            return said, await env.conn.fetchval("SELECT noshow_policy FROM tournaments WHERE id = $1", tid)
        a, s = await _tournament(env, "voting"), await _tournament(env, "voting", "sync")
        said, policy = await turn_on(s)
        assert "does not read this rule" in said and policy == "tiebreak"
        assert await turn_on(a) == ("done", "ask")
        said, policy = await turn_on(a)
        assert "already" in said and policy == "ask"
        for status in ("locked", "running"):
            b = await _tournament(env, status)
            assert await turn_on(b) == ("done", "ask"), status
        for status in ("completed", "cancelled"):
            b = await _tournament(env, status)
            said, policy = await turn_on(b)
            assert "is over" in said and policy == "tiebreak", status
        assert (await turn_on(uuid.uuid4()))[0].endswith("no such tournament")
    _run(monkeypatch, body)


def test_18_the_defaults_of_the_migration_and_of_the_model_are_the_same(monkeypatch):
    from models import Tournament, TournamentNoshowAsk

    async def body(env):
        await _as_the_migration_makes_it(env)
        for model, only in ((TournamentNoshowAsk, None), (Tournament, {"noshow_policy"})):
            rows = await env.conn.fetch(
                "SELECT column_name, column_default, is_nullable FROM information_schema.columns"
                " WHERE table_schema = current_schema() AND table_name = $1", model.__tablename__)
            stored = {r["column_name"]: r for r in rows if only is None or r["column_name"] in only}
            cols = {c.name: c for c in model.__table__.columns if only is None or c.name in only}
            assert set(stored) == set(cols)
            for name, c in cols.items():
                assert (stored[name]["is_nullable"] == "YES") == c.nullable, name
                if c.default is not None and not callable(c.default.arg):
                    assert str(c.default.arg) == re.sub(r"::.*|'", "", stored[name]["column_default"]), name
    _run(monkeypatch, body)
