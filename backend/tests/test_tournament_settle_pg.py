"""TOURNAMENT-SETTLE part 1: who goes on when a tournament match reaches its
deadline undecided, and who is marked as absent, on PostgreSQL (tour_frame_pg,
CF_TEST_PG_DSN; the data invented).

One rule: with a start time the one who is there goes on; else the leader of the
played games, wherever he is now; else the one who has something for himself (an
answer, or being there) when the other has nothing. He wins with `forfeit` and is
never marked; the other seat is marked only when it is away. Each case first
holds the state it starts from: the match ready, nobody marked.
"""
import asyncio
import uuid
from datetime import timedelta

import pytest

import tour_frame_pg as F
import tournaments
from inv_pg import case


def _run(monkeypatch, body):
    case(monkeypatch, body, prefix="tset")


async def _arrange(env, kind, there="", lead=None, answers=""):
    w = await F.world(env, kind=kind)
    if lead:
        await F.leads(w, lead)
    for x in answers:
        await F.answered(w, x)
    await F.present(w, *there)
    assert (await F.row(w))["status"] == "ready" and await F.flags(w) == (False, False)
    return w


async def _penalised(w):
    n = await w.env.conn.fetch("SELECT player_id FROM player_tournament_penalty")
    return {x for x in "pq" for r in n if r["player_id"] == getattr(w, x).id}


# name: (kind, who is there, who leads, who answered) -> (who goes on, who is marked)
ONE_GOES_ON = {
    # red before this part: being there came first, or the leader was marked
    "async_leader_away_other_there": ("async", "q", "p", "", "p", ""),
    "async_second_seat_leads_other_there": ("async", "p", "q", "", "q", ""),
    "async_both_away_one_leads": ("async", "", "p", "", "p", "q"),
    "async_both_away_one_leads_other_answered": ("async", "", "p", "q", "p", "q"),
    "async_both_there_one_leads": ("async", "pq", "p", "", "p", ""),
    "sync_both_away_one_leads": ("sync", "", "q", "", "q", "p"),
    # as before
    "async_one_answered_other_nothing": ("async", "", None, "p", "p", "q"),
    "async_one_there_other_nothing": ("async", "q", None, "", "q", "p"),
    "async_leader_there": ("async", "p", "p", "", "p", "q"),
    "sync_leader_away_other_there": ("sync", "q", "p", "", "q", "p"),
}


@pytest.mark.parametrize("name", ONE_GOES_ON)
def test_one_goes_on(monkeypatch, name):
    kind, there, lead, answers, on, marked = ONE_GOES_ON[name]

    async def body(env):
        w = await _arrange(env, kind, there, lead, answers)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", getattr(w, "s" + on)), dict(m)
        assert m["ended_at"] is not None
        assert await F.flags(w) == ("p" in marked, "q" in marked)
        assert await _penalised(w) == set(marked)
        # the one who goes on is seated in the next match, and it is played, not forfeited
        n = await F.row(w, w.nxt)
        assert (n["p1_signup_id"], n["p2_signup_id"]) == (getattr(w, "s" + on), w.sr)
        assert n["status"] == ("ready" if kind == "async" else "scheduled") and n["series_id"] is not None, dict(n)
    _run(monkeypatch, body)


# (there, answers) -> marked; nobody leads: the tie rule names the carrier
TIES = {
    "one_answered_other_there": ("q", "p", "p"),       # red before: being there won
    "both_there_one_silent": ("pq", "p", ""),          # red before: the silent one was marked
    "both_there_nobody_answered": ("pq", "", ""),
    "both_answered_both_away": ("", "pq", "pq"),
    "nobody_has_anything": ("", "", "pq"),
}


@pytest.mark.parametrize("name", TIES)
def test_the_tie_rule_stays_and_marks_only_who_is_away(monkeypatch, name):
    there, answers, marked = TIES[name]

    async def body(env):
        w = await _arrange(env, "async", there, None, answers)
        await F.tick(w)
        m = await F.row(w)
        carrier = min((w.sp, w.sq), key=str)           # equal penalties: the lower signup id
        assert (m["status"], m["winner_signup_id"]) == ("double_forfeit", carrier), dict(m)
        assert await F.flags(w) == ("p" in marked, "q" in marked)
    _run(monkeypatch, body)


def test_who_is_there_is_asked_behind_the_wait_for_the_match(monkeypatch):
    """Another transaction holds the match while p's last beat grows too old: at the decision both are away, so
    the lead decides. Nothing here measures time but the beat itself, so a slow machine cannot turn it red."""
    async def body(env):
        w = await _arrange(env, "sync", "", "q")
        async with env.conn.transaction():
            await env.conn.execute("SELECT 1 FROM tournament_matches WHERE id = $1 FOR UPDATE", w.mid)
            await F.present(w, "p", ago=timedelta(seconds=tournaments.READY_STALE_SECONDS - 4))
            step = asyncio.create_task(F.tick(w, ["_apply_no_show_forfeits"]))
            while not step.done() and not await env.conn.fetchval(
                    "SELECT count(*) FROM pg_locks WHERE NOT granted AND pg_backend_pid() = ANY(pg_blocking_pids(pid))"):
                await asyncio.sleep(0.05)
            assert not step.done()
            await asyncio.sleep(4.5)
        await step
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq), dict(m)
        assert await F.flags(w) == (True, False)
    _run(monkeypatch, body)


def test_every_one_of_the_three_answers_counts(monkeypatch):
    async def body(env):
        for answer in ("yes_playing", "contacted_no_response", "not_yet"):
            w = await _arrange(env, "async")
            await F.answered(w, "q", answer)
            await F.tick(w)
            m = await F.row(w)
            assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq), answer
            assert await F.flags(w) == (True, False)
    _run(monkeypatch, body)


def test_a_voided_series_score_leads_nobody(monkeypatch):
    async def body(env):
        w = await _arrange(env, "async", "q", "p")
        await env.conn.execute("UPDATE ranked_series SET invalidated_at = NOW() WHERE id = $1", w.sid)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq) and await F.flags(w) == (True, False)
    _run(monkeypatch, body)


def test_two_banned_seats_stay_a_double_forfeit_with_the_leader_as_carrier(monkeypatch):
    async def body(env):
        w = await _arrange(env, "async", "", "q")
        for x in "pq":
            await F.ban(w, x, void=False)
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("double_forfeit", w.sq)
        assert await F.flags(w) == (True, True)
    _run(monkeypatch, body)


def test_what_stands_above_the_rule_stays_above_it(monkeypatch):
    async def body(env):
        # a game in the last 45 minutes: nothing
        w = await _arrange(env, "async", "q", "p")
        await F.game(w, ago=20 * F.MIN)
        await F.tick(w)
        assert (await F.row(w))["status"] == "ready" and await F.flags(w) == (False, False)
        # a concession of the leader
        w = await _arrange(env, "async", "", "p")
        await F.answered(w, "p", "self_forfeit")
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == ("forfeit", w.sq) and await F.flags(w) == (False, False)
        # a start time and both there: the clients start it, or the two are asked
        w = await _arrange(env, "sync", "pq", "p")
        await F.tick(w)
        assert (await F.row(w))["status"] == "noshow_ask" and await F.flags(w) == (False, False)
    _run(monkeypatch, body)


@pytest.mark.parametrize("kind", ["async", "sync"])
@pytest.mark.parametrize("what", ["nothing", "the leader gives up", "both give up", "the game is voided"])
def test_a_game_that_ended_just_now_holds_the_timers_and_no_concession(monkeypatch, what, kind):
    """p leads and is away, q is there; a game ended ten minutes ago."""
    async def body(env):
        w = await _arrange(env, kind, "q", "p")
        await F.game(w, ago=10 * F.MIN)
        if what == "the game is voided":
            await env.conn.execute("UPDATE matches SET invalidated_at = NOW() WHERE ended_at > NOW()"
                                   " - INTERVAL '1 hour'")
        elif what != "nothing":
            for x in "p" if what == "the leader gives up" else "pq":
                await F.conceded(w, x)
        await F.tick(w)
        m = await F.row(w)
        away = kind == "sync" and what == "the game is voided"      # decided as ever: q was there, p was not
        assert await F.flags(w) == (away, False)
        assert (m["status"], m["winner_signup_id"]) == {
            "nothing": ("ready", None), "the leader gives up": ("forfeit", w.sq),
            "both give up": ("double_forfeit", w.sp),
            "the game is voided": ("forfeit", w.sq if away else w.sp)}[what]
    _run(monkeypatch, body)


@pytest.mark.parametrize("kind,voided,status", [("async", False, "ready"), ("async", True, "forfeit"),
                                                ("sync", True, "ready")])
def test_a_fight_in_a_room_of_the_pairs_own_holds_no_match(monkeypatch, kind, voided, status):
    """q leads and both are there. A game ended ten minutes ago, and a fight runs. Without a start time the pair fights
    in a room of its own: what holds the match is a game of its series that ended just now, and a voided
    game holds nothing, so it is decided at the next tick. With a start time the fight is in the match's room."""
    async def body(env):
        w = await _arrange(env, kind, "pq", "q")
        await F.game(w, ago=10 * F.MIN)
        if voided:
            await env.conn.execute("UPDATE matches SET invalidated_at = NOW() WHERE ended_at > NOW()"
                                   " - INTERVAL '1 hour'")
        await env.conn.execute(
            "INSERT INTO spectate_games (id, mode, source_ref, room_name, room_region, roster, fighter_target,"
            " room_capacity, spectator_cap, protocol_min, phase, started_at, last_attest_at, last_battle_at)"
            " VALUES ($1, '1v1', $2, $3, '', '', 2, 4, 5, 1, 'battle', NOW(), NOW(), NOW())",
            uuid.uuid4(), str(w.mid), (await F.row(w))["photon_room_name"] if kind == "sync" else "a-room-of-their-own")
        await F.tick(w)
        m = await F.row(w)
        assert (m["status"], m["winner_signup_id"]) == (status, w.sq if status == "forfeit" else None)
        assert await F.flags(w) == (False, False)
    _run(monkeypatch, body)


def test_an_unreadable_kind_leaves_the_match_for_the_next_tick(monkeypatch):
    async def body(env):
        w = await _arrange(env, "async", "q", "p")
        with env.rewriting("SELECT kind FROM tournaments", "SELECT no_such_column FROM tournaments") as hits:
            printed = await F.tick(w)
        assert hits, "the read was not reached"
        assert (await F.row(w))["status"] == "ready" and await F.flags(w) == (False, False)
        assert f"SWEEP SKIP match {w.mid}: tournament kind unreadable" in printed
        await F.tick(w)                                 # control: the next tick decides
        assert (await F.row(w))["winner_signup_id"] == w.sp
    _run(monkeypatch, body)


def test_a_leader_away_at_the_final_gets_the_first_place_once(monkeypatch):
    async def body(env):
        w = await F.finals(env)
        await F.leads(w, "p")
        await F.present(w, "q")
        assert await F.podium(w) == ("running", None, None, "r")
        await F.tick(w)
        assert await F.podium(w) == ("completed", "p", "q", "r")   # q was there: not marked, second place
        want = ([("p", "tournament_rank_1", 1000), ("q", "tournament_rank_2", 600),
                 ("r", "tournament_rank_3", 120)], {"p": 5000, "q": 3000, "r": 150})
        assert await F.paid(w) == want
        await F.tick(w)
        assert await F.paid(w) == want
    _run(monkeypatch, body)


# -- when the bracket is over ------------------------------------------------------

async def _series_won(w, sid, who):
    """The series is decided for `who`, and the report's hook has moved the bracket."""
    await w.env.conn.execute("UPDATE ranked_series SET status = 'completed', winner_id = $2, p1_series_wins = 2,"
                             " p2_series_wins = 1, completed_at = NOW() WHERE id = $1", sid, getattr(w, who).id)
    got, _ = await F._call(w.env, lambda db: F.tournaments.advance_tournament_match(db, sid))
    assert got[0] == "ok", got


FIRST_THREE = [("p", "tournament_rank_1", 1000), ("q", "tournament_rank_2", 600), ("r", "tournament_rank_3", 120)]


def test_a_grand_final_that_ends_while_the_tick_reads_the_bracket_does_not_close_the_tournament(monkeypatch):
    """q, from the losers' bracket, wins the grand final: a reset is due. Its commit
    falls right behind the tick's first read of the matches."""
    async def body(env):
        w = await F.finals(env)
        seen = []

        async def complete(db):
            real = db.execute

            async def execute(stmt, *a, **kw):
                got = await real(stmt, *a, **kw)
                if "FROM tournament_matches" in str(stmt):
                    seen.append(str(stmt))               # every read of the bracket, not the first alone
                    if len(seen) == 1:
                        await _series_won(w, w.sid, "q")
                return got
            t = await F.tournaments._get_tournament(db, w.tid)
            db.execute = execute
            await F.tournaments._maybe_complete_tournament(db, t)
        got, _ = await F._call(env, complete)
        assert got[0] == "ok" and len(seen) == 1, got
        reset = await env.conn.fetchrow("SELECT id, status, series_id FROM tournament_matches WHERE tournament_id = $1"
                                        " AND bracket_side = 'GF_RESET'", w.tid)
        assert reset["status"] == "ready" and (await F.row(w))["status"] == "completed"
        assert await F.podium(w) == ("running", None, None, "r")
        assert (await F.paid(w))[0] == []
        await F.tick(w, [F._complete])                       # the whole picture: the reset is still to be played
        assert await F.podium(w) == ("running", None, None, "r")
        await _series_won(w, reset["series_id"], "p")
        assert await F.podium(w) == ("completed", "p", "q", "r")
        assert (await F.paid(w))[0] == FIRST_THREE
        await F.tick(w)
        assert (await F.paid(w))[0] == FIRST_THREE
    _run(monkeypatch, body)


def test_a_grand_final_without_a_reset_still_closes_the_tournament(monkeypatch):
    async def body(env):
        w = await F.finals(env)
        await F.tick(w, [F._complete])
        assert await F.podium(w) == ("running", None, None, "r")
        await _series_won(w, w.sid, "p")
        assert await F.podium(w) == ("completed", "p", "q", "r") and (await F.paid(w))[0] == FIRST_THREE
    _run(monkeypatch, body)


def test_a_final_waits_for_the_match_for_the_third_place_and_closes_after_it(monkeypatch):
    async def body(env):
        w = await F.world(env, kind="sync")
        await env.conn.execute("UPDATE tournaments SET max_players = 4 WHERE id = $1", w.tid)
        await env.conn.execute("UPDATE tournament_matches SET status = 'completed', winner_signup_id = $2"
                               " WHERE id = $1", w.mid, w.sp)
        third = await F.match(env, w.tid, "TP", 2, 0, w.sq, w.ss, "ready", kind="sync", due=w.deadline)

        async def closed():
            await F.tick(w, [F._complete])
            return (await F.podium(w))[0] == "completed"
        assert not await closed()                            # neither is over
        await env.conn.execute("UPDATE tournament_matches SET status = 'completed', p1_signup_id = $2,"
                               " p2_signup_id = $3, winner_signup_id = $2 WHERE id = $1", w.nxt, w.sp, w.sr)
        assert not await closed()                            # the final is, the other is not
        await env.conn.execute("UPDATE tournament_matches SET status = 'completed', winner_signup_id = $2"
                               " WHERE id = $1", third, w.sq)
        assert await closed()
    _run(monkeypatch, body)


def test_a_stake_the_series_sweep_cannot_give_back_is_named_by_its_series_only(monkeypatch):
    """A bet that stayed open on a match that ended by forfeit, and whose bettor's balance does not cover it: the
    line of main._prune_stale_series names the series, and nothing of the account. The line for the staff behind
    the pass names the wager and its amount, and no account either."""
    async def body(env):
        w = await F.world(env)
        await env.conn.execute("UPDATE tournament_matches SET status = 'forfeit', winner_signup_id = $2, ended_at = NOW()"
                               " WHERE id = $1", w.mid, w.sp)
        bettor = await env.player()
        await env.conn.execute("INSERT INTO bets (player_id, series_id, bet_on_player_id, amount, odds_multiplier,"
                               " created_at) VALUES ($1, $2, $3, 10, 2.0, NOW())", bettor.id, w.sid, w.p.id)
        await env.conn.execute("UPDATE players SET gold_spent = 4 WHERE id = $1", bettor.id)
        got, printed = await F._call(env, F.main._prune_stale_series)
        assert got[0] == "ok", got
        (line,) = [x for x in printed.splitlines() if "stale-series sweep could not refund" in x]
        assert str(w.sid) in line and "the sweep continues" in line
        for word in (str(bettor.id), bettor.sid, "gold", "balance"):
            assert word not in line, line
        (told,) = [x for x in printed.splitlines() if x.startswith("[STAKE-OPEN] ")]
        assert told.startswith("[STAKE-OPEN] 1v1 wager ") and " stays open, 10 gold: " in told, told
        for word in (str(bettor.id), bettor.sid):
            assert word not in printed, printed
        assert await env.conn.fetchval("SELECT settled_at FROM bets") is None
    _run(monkeypatch, body)
