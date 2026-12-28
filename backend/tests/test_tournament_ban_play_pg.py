"""TOURNAMENT-SETTLE part 3, the games: a ban of a player with an open bracket
match, through the report route, the preflight and the ban's own writer, against
a PostgreSQL built from the migrations (the harness of test_report_room_kind_pg;
the data invented).

The ban leaves the match's series alone. While it runs no report of the pair is
taken, so nothing moves the series and nothing falls into an ordinary one. After
it the pair plays on at the old score. The bets on the series stand until the
match is decided. The other player's queue seat is freed at once.
"""
import asyncio
import contextlib
import hashlib
import inspect
import io
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

import main
import test_report_room_kind_pg as K
import test_title_ladder_hooks_live as live
import tournaments
from test_match_duplicate_report_pg import _changed, _tables
from test_title_ladder_hooks_live import opened  # noqa: F401  (fixture)

P1, P2, BETTOR = K.P1, K.P2, K.BETTOR
ADMIN = "76561190000000499"
WON = (200, "completed")
SESSION_CHECK = main._check_steam_session        # the product's own; the fixture `opened` takes it out of the way


async def _ban(sm, steam, again=False, runs=False):
    """`again`: the admin of an earlier ban is there. `runs`: a ban of this player still runs."""
    async with sm() as db:
        if not again:
            await live._insert(db, "admin_users", {"steam_id": ADMIN})
        got = await main._apply_ban_core(db, admin_steam_id=ADMIN, target_steam_id=steam, reason="play",
                                         duration_minutes=60)
        await db.commit()
    assert got["status"] == ("already_banned" if runs else "banned"), got


async def _ban_over(sm, how):
    await K._exec(sm, {"lifted": "UPDATE player_bans SET unbanned_at = NOW() WHERE unbanned_at IS NULL",
                       "ran out": "UPDATE player_bans SET banned_at = NOW() - INTERVAL '2 hours',"
                                  " expires_at = NOW() - INTERVAL '1 second'"}[how])


async def _started(sm, kind):
    """An open match of P1 and P2 at 1-0 from a reported game, with a bet on P1."""
    ids = await K._players(sm)
    t = await K._bracket(sm, kind, ids[P1], ids[P2])
    t["play"] = t["room"] if kind == "sync" else "KQZRWA"
    async with sm() as db:
        await live._insert(db, "bets", {"player_id": ids[BETTOR], "series_id": t["series"],
                                        "bet_on_player_id": ids[P1], "amount": 10, "odds_multiplier": 2.0})
        await db.commit()
    await K._exec(sm, "UPDATE players SET gold_spent = 10 WHERE id = :p", p=ids[BETTOR])
    got = K._verdict(await K._report(sm, t["play"] + "_115000_r1", ranked=True))
    assert got == (200, "active"), got
    return ids, t


async def _series(sm):
    return await K._rows(sm, "SELECT CAST(id AS text), status, p1_series_wins, p2_series_wins FROM ranked_series"
                             " ORDER BY created_at")


async def _bet(sm):
    return (await K._rows(sm, "SELECT settled_at IS NOT NULL, settlement_kind FROM bets"))[0]


@pytest.mark.parametrize("kind", ["async", "sync"])
@pytest.mark.parametrize("banned", [P1, P2])
def test_while_the_ban_runs_no_report_moves_the_series_or_makes_another(opened, monkeypatch, banned, kind):
    live._require_live_pg()

    async def _go():
        async with live._case() as (schema, sm):
            _ids, t = await _started(sm, kind)
            await _ban(sm, banned)
            assert await _series(sm) == [(str(t["series"]), "active", 1, 0)]
            assert await _bet(sm) == (False, None)
            before, got = await _tables(schema), []
            for n, (a, b, ranked) in enumerate(((P1, P2, True), (P2, P1, True), (P1, P2, False), (P2, P1, False))):
                got.append(K._verdict(await K._report(sm, t["play"] + "_12000%d_r1" % n, a=a, b=b, ranked=ranked)))
            pre = await K._preflight(sm, monkeypatch, t["play"])
            return got, pre, _changed(before, await _tables(schema)), await K._match_row(sm, t)
    got, pre, changed, row = live._run(_go())
    assert len(got) == 4 and all(c == 409 and d.startswith("Banned: ") for c, d in got), got
    assert pre["status"] == "not_ranked" and changed == {} and row == ("ready", None), (pre, changed, row)


@pytest.mark.parametrize("kind", ["async", "sync"])
@pytest.mark.parametrize("how", ["lifted", "ran out"])
@pytest.mark.parametrize("asked_first", [True, False])
def test_after_the_ban_the_first_report_counts_at_the_old_score(opened, monkeypatch, asked_first, how, kind):
    """With the preflight a client sends before a sitting, and without it."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t = await _started(sm, kind)
            await _ban(sm, P2)
            await _ban_over(sm, how)
            pre = await K._preflight(sm, monkeypatch, t["play"]) if asked_first else None
            got = K._verdict(await K._report(sm, t["play"] + "_120000_r1", ranked=True))
            return ids, t, pre, got, await K._games(sm), await _series(sm), await K._match_row(sm, t), await _bet(sm)
    ids, t, pre, got, games, series, row, bet = live._run(_go())
    sid = str(t["series"])
    assert pre is None or (pre["status"], pre["series_id"], pre["tournament"]) == ("exists", sid, True), pre
    assert got == WON and [(g[1], g[2]) for g in games] == [(True, sid)] * 2, (got, games)
    assert series == [(sid, "completed", 2, 0)] and row == ("completed", t["sig"][ids[P1]]), (series, row)
    assert bet == (True, "won"), bet


async def _beside_an_ordinary_one(sm):
    """The pair also had an ordinary series, which the ban ended; the ban is over."""
    ids, t = await _started(sm, "async")
    other = await K._series(sm, ids[P1], ids[P2])
    await _ban(sm, P2)
    assert sorted(r[:2] for r in await _series(sm)) == sorted([(str(t["series"]), "active"), (str(other), "abandoned")])
    await _ban_over(sm, "lifted")
    return t


def test_a_new_sitting_counts_though_the_ban_ended_an_ordinary_series_of_the_pair(opened, monkeypatch):
    """The preflight sat them down to the match again: this is no game of the ended series."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            t = await _beside_an_ordinary_one(sm)
            pre = await K._preflight(sm, monkeypatch, "KQZRWB")
            return t, pre, K._verdict(await K._report(sm, "KQZRWB_120000_r1", ranked=True)), await K._match_row(sm, t)
    t, pre, got, row = live._run(_go())
    assert pre["series_id"] == str(t["series"]) and got == WON and row[0] == "completed", (pre, got, row)


def test_control_a_late_game_of_the_ended_series_is_refused_as_before(opened):
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            t = await _beside_an_ordinary_one(sm)
            return K._verdict(await K._report(sm, "KQZRWB_120000_r1", ranked=True)), await K._match_row(sm, t)
    got, row = live._run(_go())
    assert got == (409, "series_ended_by_ban") and row == ("ready", None), (got, row)


def test_a_game_of_the_old_queue_room_is_refused_as_before_though_the_pair_sat_down_again(opened, monkeypatch):
    """Played before the ban, reported after it and after the new sitting's preflight."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", ids[P1], ids[P2])
            await K._series(sm, ids[P1], ids[P2])
            await K._issue(sm, "ranked_0a1b2c3d4e5f", ids[P1], ids[P2])
            await _ban(sm, P2)
            await _ban_over(sm, "lifted")
            pre = await K._preflight(sm, monkeypatch, "KQZRWB")
            got = K._verdict(await K._report(sm, "ranked_0a1b2c3d4e5f_114000_r1", ranked=True))
            return t, pre, got, await K._games(sm)
    t, pre, got, games = live._run(_go())
    assert pre["series_id"] == str(t["series"]) and got == (409, "series_ended_by_ban") and games == [], (pre, got)


def test_the_bets_go_back_when_the_deadline_puts_the_player_out(opened):
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t = await _started(sm, "async")
            await _ban(sm, P1)
            spent = "SELECT gold_spent FROM players WHERE id = :p"
            at_ban = (await _bet(sm), await K._rows(sm, spent, p=ids[BETTOR]))
            await K._exec(sm, "UPDATE player_bans SET banned_at = NOW() - INTERVAL '2 hours'")
            await K._exec(sm, "UPDATE tournament_matches SET ready_deadline_at = NOW() - INTERVAL '1 hour',"
                              " deadline_at = NOW() - INTERVAL '1 hour' WHERE id = :m", m=t["match"])
            async with sm() as db:
                tid = (await db.get(tournaments.TournamentMatch, t["match"])).tournament_id
                await tournaments._apply_no_show_forfeits(db, tid)
            return ids, t, at_ban, await _bet(sm), await K._rows(sm, spent, p=ids[BETTOR]), await K._match_row(sm, t)
    ids, t, at_ban, bet, spent, row = live._run(_go())
    assert at_ban == ((False, None), [(10,)]), at_ban
    assert row == ("forfeit", t["sig"][ids[P2]]) and bet[0] is True and bet[1] != "won" and spent == [(0,)], (row, bet, spent)


def test_a_second_ban_beside_the_kept_series_changes_nothing_and_the_stake_goes_back_once(opened):
    """Banned; asked again while the ban runs; lifted and banned anew; then the deadline, looked at twice."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t = await _started(sm, "async")
            await _ban(sm, P1)
            await _ban(sm, P1, again=True, runs=True)
            await _ban_over(sm, "lifted")
            await _ban(sm, P1, again=True)
            kept = (await _series(sm), await _bet(sm), await K._rows(
                sm, "SELECT count(*) FROM player_bans WHERE unbanned_at IS NULL"))
            await K._exec(sm, "UPDATE player_bans SET banned_at = NOW() - INTERVAL '2 hours' WHERE unbanned_at IS NULL")
            await K._exec(sm, "UPDATE tournament_matches SET ready_deadline_at = NOW() - INTERVAL '1 hour',"
                              " deadline_at = NOW() - INTERVAL '1 hour' WHERE id = :m", m=t["match"])
            for _ in range(2):
                async with sm() as db:
                    tid = (await db.get(tournaments.TournamentMatch, t["match"])).tournament_id
                    await tournaments._apply_no_show_forfeits(db, tid)
            back = await K._rows(sm, "SELECT count(*) FROM gold_transactions WHERE player_id = :p"
                                     " AND reference_id = :s", p=ids[BETTOR], s=str(t["series"]))
            return t, kept, back, await K._rows(sm, "SELECT gold_spent FROM players WHERE id = :p", p=ids[BETTOR])
    t, kept, back, spent = live._run(_go())
    assert kept == ([(str(t["series"]), "active", 1, 0)], (False, None), [(1,)]), kept
    assert back == [(1,)] and spent == [(0,)], (back, spent)


def test_the_other_players_queue_seat_is_free_at_once(opened):
    """The pair had matched in the queue and got its room for the bracket series."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t = await _started(sm, "async")
            async with sm() as db:
                for a, b in ((P1, P2), (P2, P1)):
                    await live._insert(db, "ranked_queue", {"player_id": ids[a], "steam_id": a, "status": "matched",
                                                            "matched_with": ids[b]})
                    await live._insert(db, "queue_leases", {"player_id": ids[a], "mode": "ranked",
                                                            "group_id": t["series"], "generation": uuid.uuid4(),
                                                            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=2)})
                await db.commit()
            await _ban(sm, P1)
            return (await K._rows(sm, "SELECT count(*) FROM ranked_queue"),
                    await K._rows(sm, "SELECT count(*) FROM queue_leases"), await _series(sm), str(t["series"]))
    queue, leases, series, sid = live._run(_go())
    assert (queue, leases) == ([(0,)], [(0,)]) and series == [(sid, "active", 1, 0)], (queue, leases, series)


# -- a ban that begins after the deadline, and the ready beat it takes away -------------

async def _beat(sm, monkeypatch, tid, steam):
    """The game of `steam` sends its ready beat, through the route and the real session
    check -> (the refusal's code or None, was the beat written)."""
    token = "beat-" + steam
    request = types.SimpleNamespace(headers={"X-Session-Token": token}, client=None, url="http://beat.test/",
                                    state=types.SimpleNamespace())

    async def last():
        return (await K._rows(sm, "SELECT s.ready_at FROM tournament_signups s JOIN players p ON p.id = s.player_id"
                                  " WHERE s.tournament_id = :t AND p.steam_id = :s", t=tid, s=steam))[0][0]
    before = await last()
    with monkeypatch.context() as mp:
        mp.setattr(main, "_check_steam_session", SESSION_CHECK)
        async with sm() as db:
            _answer, exc, _lines = await live._call(tournaments.ready, tid, tournaments.TournamentReadyRequest(
                steam_id=steam), request, db)
    return getattr(exc, "status_code", None), await last() != before


async def _signed_in(sm, *steams):
    for s in steams:
        await K._exec(sm, "INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at)"
                          " VALUES (:s, :h, TRUE, NOW(), NOW() + INTERVAL '1 day')",
                      s=s, h=hashlib.sha256(("beat-" + s).encode()).hexdigest())


async def _later(sm, minutes):
    """So many minutes pass: every stamp the deadline looks at moves back by them, for both players alike."""
    for table, cols in (("tournament_signups", ("ready_at",)), ("matches", ("ended_at",)),
                        ("player_bans", ("banned_at", "expires_at")),
                        ("tournament_matches", ("started_at", "ready_deadline_at", "deadline_at"))):
        await K._exec(sm, "UPDATE %s SET %s" % (table, ", ".join(
            "%s = %s - make_interval(mins => CAST(:n AS int))" % (c, c) for c in cols)), n=minutes)


# what the pair has by the deadline; minutes from the ban to the look; is P there then -> the match's end without
# the ban. With it P goes on every time; with a ban of each of the two the lead decides, or nobody goes on.
AFTER = {"no start time, the other one leads": ("async", True, 50, False, "forfeit"),
         "a start time, the other one is there": ("sync", False, 3, True, "noshow_ask"),
         "a start time, the other one leads and is there": ("sync", True, 50, True, "noshow_ask"),
         "nobody is there and nobody leads": ("async", False, 3, False, "double_forfeit")}


@pytest.mark.parametrize("banned", ["Q", "Q and P", ""])
@pytest.mark.parametrize("name", list(AFTER))
def test_a_ban_after_the_deadline_costs_the_banned_player_this_match_and_no_more(opened, monkeypatch, name, banned):
    """Q's game is open until the deadline and is closed by the ban right behind it: the ban's own writer deletes
    his session, and his next beat is refused. Without the ban (the control) he closed it himself: marked, a miss.
    With a start time he was there as the deadline went off: the two are asked, and nobody is marked. When both are
    banned behind the deadline neither is marked."""
    live._require_live_pg()
    kind, played, minutes, p_there, status = AFTER[name]
    if banned:
        status = "forfeit" if banned == "Q" or played else "double_forfeit"
        p_there = p_there and banned == "Q"

    async def _go():
        async with live._case() as (_schema, sm):
            if played:
                ids, t = await _started(sm, kind)
            else:
                ids = await K._players(sm)
                t = await K._bracket(sm, kind, ids[P1], ids[P2])
            tid = (await K._rows(sm, "SELECT tournament_id FROM tournament_matches WHERE id = :m", m=t["match"]))[0][0]
            await _signed_in(sm, P1, P2)
            beats = [(await _beat(sm, monkeypatch, tid, P2))[1]]
            due = "ready_deadline_at = clock_timestamp()" + (", deadline_at = clock_timestamp()" if kind == "async" else "")
            await K._exec(sm, "UPDATE tournament_matches SET " + due + " WHERE id = :m", m=t["match"])
            if banned:
                await _ban(sm, P2)
                beats.append(await _beat(sm, monkeypatch, tid, P2))
            if banned == "Q and P":
                await _ban(sm, P1, again=True)
            await _later(sm, minutes)
            if p_there:
                beats.append((await _beat(sm, monkeypatch, tid, P1))[1])
            async with sm() as db:
                await tournaments._apply_no_show_forfeits(db, tid)
                await db.commit()
            marks = {r[0]: tuple(r[1:]) for r in await K._rows(
                sm, "SELECT player_id, forfeited, disqualified_at IS NOT NULL FROM tournament_signups")}
            misses = {r[0]: r[1] for r in await K._rows(sm, "SELECT player_id, missed_90d FROM player_tournament_penalty")}
            return ids, t, beats, marks, misses, await K._match_row(sm, t)
    ids, t, beats, marks, misses, row = live._run(_go())
    want = [True] + ([beats[1]] if banned else []) + ([True] if p_there else [])
    assert beats == want and (not banned or (beats[1][0] in (401, 403, 409) and beats[1][1] is False)), beats
    assert row[0] == status and (status != "forfeit" or row[1] == t["sig"][ids[P1]]), row
    p, q = ids[P1], ids[P2]
    q_away = not banned and status != "noshow_ask"
    assert marks[q] == (q_away, False) and misses.get(q, 0) == int(q_away), (marks, misses)
    p_away = not banned and status == "double_forfeit"       # nobody was there: both are marked
    assert marks[p] == (p_away, False) and misses.get(p, 0) == int(p_away), (marks, misses)


# -- which room a game after the ban belongs to ---------------------------------------

LATE = (409, "series_ended_by_ban")


def test_a_late_game_of_the_ended_series_does_not_count_in_the_match_the_pair_sat_down_to_since(opened, monkeypatch):
    """The first game of the ordinary series, played in a private room before the ban, is reported after the
    pair sat down to the match in another room. The game of that other room counts."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            t = await _beside_an_ordinary_one(sm)
            pre = await K._preflight(sm, monkeypatch, "KQZRWB")
            late = K._verdict(await K._report(sm, "KQZRWC_115500_r1", ranked=True))
            between = (await K._match_row(sm, t), len(await K._games(sm)))
            return t, pre, late, between, K._verdict(await K._report(sm, "KQZRWB_120000_r1", ranked=True))
    t, pre, late, between, new = live._run(_go())
    assert pre["series_id"] == str(t["series"]) and late == LATE and between == (("ready", None), 1), (pre, late, between)
    assert new == WON, new


@pytest.mark.parametrize("how", ["live points", "opened after the ban"])
def test_only_sitting_down_makes_a_game_one_of_the_match(opened, monkeypatch, how):
    """Live points move last_activity_at, and a match can open after the ban: neither is a sitting."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            if how == "live points":
                t = await _beside_an_ordinary_one(sm)
                await K._exec(sm, "UPDATE ranked_series SET last_activity_at = clock_timestamp() WHERE id = :s", s=t["series"])
            else:
                ids = await K._players(sm)
                await K._series(sm, ids[P1], ids[P2])
                await _ban(sm, P2)
                await _ban_over(sm, "lifted")
                t = await K._bracket(sm, "async", ids[P1], ids[P2])
            before = K._verdict(await K._report(sm, "KQZRWB_120000_r1", ranked=True))
            await K._preflight(sm, monkeypatch, "KQZRWB")
            return before, K._verdict(await K._report(sm, "KQZRWB_120500_r1", ranked=True))
    before, after = live._run(_go())
    assert before == LATE and after[0] == 200, (before, after)


@pytest.mark.parametrize("state", ["ready", "noshow_ask"])
def test_a_late_game_said_to_be_casual_is_judged_as_the_ranked_game_the_match_makes_it(opened, state):
    """The pair's open match makes a casual report from a private room a ranked game of the match. Its room is then
    asked about once more, as a ranked game's: a room of before the void is refused, and nothing is written."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (schema, sm):
            t = await _beside_an_ordinary_one(sm)
            await K._exec(sm, "UPDATE tournament_matches SET status = :w WHERE id = :m", w=state, m=t["match"])
            before = await _tables(schema)
            got = K._verdict(await K._report(sm, "KQZRWB_115500_r1", ranked=False))
            return got, _changed(before, await _tables(schema))
    assert live._run(_go()) == (LATE, {})


def test_a_preflight_that_began_before_the_ban_and_sat_the_pair_down_after_it_counts(opened, monkeypatch):
    """Its transaction is older than the void; the moment of the sitting is the clock's, not the transaction's."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            async with sm() as old:
                await old.execute(text("SELECT NOW()"))
                t = await _beside_an_ordinary_one(sm)
                await K._exec(sm, "UPDATE player_bans SET banned_at = NOW() - INTERVAL '2 hours',"
                                  " unbanned_at = NOW() - INTERVAL '1 hour'")

                @contextlib.asynccontextmanager
                async def same():
                    yield old
                pre = await K._preflight(same, monkeypatch, "KQZRWB")
            return t, pre, K._verdict(await K._report(sm, "KQZRWB_120000_r1", ranked=True))
    t, pre, got = live._run(_go())
    assert pre["series_id"] == str(t["series"]) and got == WON, (pre, got)


def test_a_sitting_from_before_the_void_is_none_after_it(opened, monkeypatch):
    """The ban's transaction began, waited for the pair, and the preflight sat the pair down on the match meanwhile.
    The void of their older ordinary series came after that sitting, whatever the transaction's own time says, so the
    room's game is one from before it."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t = await _started(sm, "async")
            # Their ordinary series is the older one: the preflight takes the match's, and only the void can be late.
            await K._series(sm, ids[P1], ids[P2], created_at=datetime.now(timezone.utc) - timedelta(minutes=5))
            async with sm() as old:
                await old.execute(text("SELECT NOW()"))
                pre = await K._preflight(sm, monkeypatch, "KQZRWB")

                @contextlib.asynccontextmanager
                async def same():
                    yield old
                await _ban(same, P2)
            await _ban_over(sm, "lifted")
            return t, pre, K._verdict(await K._report(sm, "KQZRWB_120000_r1", ranked=True))
    t, pre, got = live._run(_go())
    assert pre["series_id"] == str(t["series"]) and got == LATE, (pre, got)


async def _queue_room(sm, t, room, named=True):
    """What the arm that issues a 1v1 queue room writes, in one transaction: the room's record, then the
    sitting of the series the queue found for the pair. A client in such a room sends no preflight."""
    a, b = t["sig"]
    async with sm() as db:
        found = await main._find_current_active_series(db, a, b, room_id=room)
        assert found is not None and found.id == t["series"], found
        await db.execute(text("INSERT INTO issued_room_regions (room_name, region, player1_id, player2_id)"
                              " VALUES (:r, 'eu', :a, :b)"), {"r": room, "a": a, "b": b})
        await main._publish_pair_sitting(db, found, room if named else None)
        await db.commit()


@pytest.mark.parametrize("ranked", [True, False])
def test_a_game_of_a_queue_room_issued_after_the_ban_counts_in_the_match(opened, ranked):
    """The ban ended an ordinary series of the pair and left the match's. The queue then puts the two together
    on the match's series, so no series is made: the room's issue is the sitting. A late game of the ended
    series from another room stays refused."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            t = await _beside_an_ordinary_one(sm)
            await _queue_room(sm, t, "ranked_0a1b2c3d4e5f")
            late = K._verdict(await K._report(sm, "KQZRWC_115500_r1", ranked=True))
            return late, K._verdict(await K._report(sm, "ranked_0a1b2c3d4e5f_120000_r1", ranked=ranked)), await K._match_row(sm, t)
    late, got, row = live._run(_go())
    assert late == LATE and got == WON and row[0] == "completed", (late, got, row)


def test_control_a_queue_room_that_is_not_written_on_the_series_is_refused(opened):
    """What the sitting's stamp is for: the same room, its record alone."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            t = await _beside_an_ordinary_one(sm)
            await _queue_room(sm, t, "ranked_0a1b2c3d4e5f", named=False)
            return K._verdict(await K._report(sm, "ranked_0a1b2c3d4e5f_120000_r1", ranked=True))
    assert live._run(_go()) == LATE


def test_both_places_that_issue_a_queue_room_write_the_sitting_once():
    """Each names the room it has just made; a poll that shows the room again names none."""
    poll, ready = (inspect.getsource(f) for f in (main.queue_poll, main.queue_ready))
    assert poll.count("_publish_pair_sitting(") == ready.count("_publish_pair_sitting(") == 1
    assert "_publish_pair_sitting(db, series, room_name if room_just_generated else None)" in poll
    assert "_publish_pair_sitting(db, existing_series, room_name if room_generated else None)" in ready


# the same through the routes, in the order in which two clients call them

async def _ended_ordinary(sm):
    """An open match of P1 and P2 at 0-0; beside it an ordinary series of the pair at 1-1 with a stake on it,
    which a ban ended. The ban is over."""
    ids = await K._players(sm)
    t = await K._bracket(sm, "async", ids[P1], ids[P2])
    other = await K._series(sm, ids[P1], ids[P2], p1_series_wins=1, p2_series_wins=1)
    await _stake(sm, ids, other, 10)
    await _ban(sm, P2)
    await _ban_over(sm, "lifted")
    assert (str(other), "abandoned", 1, 1) in await _series(sm)
    return ids, t, other


async def _of_the_queue(sm, fn, steam, **args):
    """One call of a queue route by the game of `steam`, with that game's own session."""
    request = types.SimpleNamespace(headers={"X-Session-Token": "beat-" + steam}, client=None,
                                    url="http://queue.test/", state=types.SimpleNamespace())
    async with sm() as db:
        answer, exc, lines = await live._call(fn, request=request, db=db, **args)
    assert exc is None, (fn.__name__, steam, exc, lines)
    return answer


async def _queued_together(sm, t, last=None):
    """Both join the ranked search, a poll pairs them, each readies up, and the first one reads the room on his
    next poll. The room's issue is written on the match's series, and that poll does not write it again. The
    client sends no preflight here: the queue's answer names the series. `last`: the session of the call that
    issues the room. -> the room"""
    async def sitting():
        return await K._rows(sm, "SELECT e.key, e.value FROM ranked_series, jsonb_each_text(sat_down_rooms) e WHERE id = :s", s=t["series"])
    await _signed_in(sm, P1, P2)
    for s in (P1, P2):
        await _of_the_queue(sm, main.queue_join, s, req=live.schemas.QueueJoinRequest(steam_id=s, region="eu"))
    paired = await _of_the_queue(sm, main.queue_poll, P1, steam_id=P1)
    first = await _of_the_queue(sm, main.queue_ready, P1, steam_id=P1)
    both = await _of_the_queue(last or sm, main.queue_ready, P2, steam_id=P2)
    issued = await sitting()
    shown = await _of_the_queue(sm, main.queue_poll, P1, steam_id=P1)
    assert (paired.status, first["status"], both["status"], shown.status) == ("matched", "waiting", "both_ready",
                                                                              "ready_join")
    assert both["series_id"] == shown.series_id == str(t["series"]) and shown.room_name == both["room_name"]
    assert issued[0][0] == both["room_name"] and issued[0][1] is not None and await sitting() == issued, issued
    return both["room_name"]


async def _game(sm, name, reporter):
    """A game of the pair, won by P1, as the client of `reporter` sends it: both clients name the two players in
    the same order (the sides in the room) and the game by the same id."""
    rep = live._report_1v1(name, a=P1, b=P2, ranked=True)
    rep.reported_by_steam_id = reporter
    return await live._submit(sm, main.submit_match, rep)


GAMES = ("_120000_r7", "_120500_r7")


def test_a_game_of_the_queue_room_counts_once(opened):
    """Each game of the series is sent again by its reporter and by the other player's client: both are told that
    it is recorded, and nothing is written; also behind the game that ends the match."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (schema, sm):
            ids, t, _other = await _ended_ordinary(sm)
            room, out = await _queued_together(sm, t), []
            for game in GAMES:
                first = await _game(sm, room + game, P1)
                before = await _tables(schema)
                again = [await _game(sm, room + game, s) for s in (P1, P2)]
                out.append((K._verdict(first), [K._verdict(r) for r in again],
                            [getattr(r[0], "message", None) for r in again],
                            [getattr(r[0], "match_id", None) == first[0].match_id for r in again],
                            _changed(before, await _tables(schema)),
                            [r[1:] for r in await _series(sm) if r[0] == str(t["series"])]))
            return ids, t, room, out, await K._games(sm), await K._match_row(sm, t)
    ids, t, room, out, games, row = live._run(_go())
    twice = ([(200, "duplicate")] * 2, ["already recorded (duplicate)"] * 2, [True, True], {})
    assert out == [((200, "active"), *twice, [("active", 1, 0)]), (WON, *twice, [("completed", 2, 0)])], out
    assert games == [(room + g, True, str(t["series"])) for g in GAMES], games
    assert row == ("completed", t["sig"][ids[P1]]), row


def test_a_room_issued_by_a_call_that_began_before_the_void_is_a_new_one(opened):
    """The call's transaction is older than the ban of the pair's ordinary series; the ban is over, the two queue
    again, and that call issues their room. The room is as old as its issue, not as the transaction."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            async with sm() as old:
                began = (await old.execute(text("SELECT NOW()"))).scalar_one()
                ids, t, other = await _ended_ordinary(sm)

                @contextlib.asynccontextmanager
                async def same():
                    yield old
                room = await _queued_together(sm, t, last=same)
            (void,), = await K._rows(sm, "SELECT invalidated_at FROM ranked_series WHERE id = :o", o=other)
            (issued,), = await K._rows(sm, "SELECT issued_at FROM issued_room_regions WHERE room_name = :r", r=room)
            return began, void, issued, K._verdict(await _game(sm, room + GAMES[0], P1))
    began, void, issued, got = live._run(_go())
    assert began < void < issued and got == (200, "active"), (began, void, issued, got)


def test_a_late_game_of_an_earlier_room_of_the_match_counts(opened, monkeypatch):
    """Behind a real void the pair sits down to its match, plays, and goes to another room. The game of the first
    room is reported only then: both rooms are the match's. A room it never sat down in is not."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            _ids, t, _other = await _ended_ordinary(sm)
            sat = [await K._preflight(sm, monkeypatch, room) for room in ("KQZRWB", "KQZRWC")]
            return t, sat, [K._verdict(await K._report(sm, room + "_12%d000_r1" % n, ranked=True))
                            for n, room in enumerate(("KQZRWD", "KQZRWB", "KQZRWC"))]
    t, sat, got = live._run(_go())
    assert {a["series_id"] for a in sat} == {str(t["series"])}, sat
    assert got[0] == (409, "series_ended_by_ban") and got[1:] == [(200, "active"), WON], got


async def _many_rooms(sm, t, n):
    """`n` more rooms on the match's series, R1 to Rn, each a second older than the one before it."""
    await K._exec(sm, "UPDATE ranked_series SET sat_down_rooms = COALESCE(sat_down_rooms, '{}') || (SELECT"
                      " jsonb_object_agg('R' || CAST(n AS text) || '_' || md5(CAST(n AS text)) || md5(CAST(-n AS text)),"
                      " clock_timestamp() - make_interval(secs => n)) FROM generate_series(1, CAST(:n AS int)) n)"
                      " WHERE id = :s", n=n, s=t["series"])


@pytest.mark.parametrize("who", ["the preflight", "the queue"])
def test_an_earlier_room_stays_a_room_of_the_match_beside_hundreds_of_others(opened, monkeypatch, who):
    """Behind a real void the pair sits down to its match; four hundred rooms more stand beside that one. Then it
    sits down once again, by a preflight or in a room of the queue. All of them stay, and a game of the first room,
    reported only then, counts."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            _ids, t, _other = await _ended_ordinary(sm)
            await K._preflight(sm, monkeypatch, "KQZRWB")
            await _many_rooms(sm, t, 400)
            (size,), = await K._rows(sm, "SELECT pg_column_size(sat_down_rooms) FROM ranked_series WHERE id = :s",
                                     s=t["series"])
            if who == "the queue":
                await _queue_room(sm, t, "ranked_0a1b2c3d4e5f")
            else:
                await K._preflight(sm, monkeypatch, "KQZRWC")
            (kept,), = await K._rows(sm, "SELECT count(*) FROM ranked_series, jsonb_each_text(sat_down_rooms) e"
                                         " WHERE id = :s", s=t["series"])
            return size, kept, K._verdict(await K._report(sm, "KQZRWB_120000_r1", ranked=True))
    size, kept, got = live._run(_go())
    assert size > 8000 and kept == 402 and got == (200, "active"), (size, kept, got)


def test_of_more_than_five_hundred_rooms_the_oldest_go(opened, monkeypatch):
    """The list has an end, and what goes is the oldest of it, never the room of the sitting that is written."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            _ids, t, _other = await _ended_ordinary(sm)
            await _many_rooms(sm, t, 600)
            await K._preflight(sm, monkeypatch, "KQZRWB")
            return [r[0] for r in await K._rows(
                sm, "SELECT split_part(e.key, '_', 1) FROM ranked_series, jsonb_each_text(sat_down_rooms) e"
                    " WHERE id = :s ORDER BY CAST(e.value AS timestamptz) DESC", s=t["series"])]
    assert live._run(_go()) == ["KQZRWB"] + ["R%d" % n for n in range(1, 500)]


def test_a_reversal_by_staff_is_no_void_of_a_ban_whatever_reason_was_typed(opened, monkeypatch):
    """Behind a real void the pair sits down to its match. Then staff reverse an older series of the two that was
    played to its end, and type the ban's own word: it keeps 'completed', and the game of the new sitting counts."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t, _other = await _ended_ordinary(sm)
            done = await K._series(sm, ids[P1], ids[P2], status="completed", p1_series_wins=2, p2_series_wins=0,
                                   created_at=datetime.now(timezone.utc) - timedelta(days=2))
            pre = await K._preflight(sm, monkeypatch, "KQZRWB")
            async with sm() as db:
                await db.execute(text("UPDATE ranked_series SET invalidated_at = clock_timestamp(),"
                                      " invalidation_reason = 'member_banned' WHERE id = :d"), {"d": done})
                await db.commit()
            return t, pre, K._verdict(await K._report(sm, "KQZRWB_120000_r1", ranked=True))
    t, pre, got = live._run(_go())
    assert pre["series_id"] == str(t["series"]) and got == (200, "active"), (pre, got)


def test_the_deciding_game_sent_again_once_the_reset_has_its_room_is_a_repeat(opened):
    """A reset is a series of its own, and its room is no other room of the match before it: the game that decided
    the final, sent again from the old room, is recorded already, and nothing is written."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (schema, sm):
            ids, t, _other = await _ended_ordinary(sm)
            room = await _queued_together(sm, t)
            done = [K._verdict(await _game(sm, room + game, P1)) for game in GAMES]
            reset = {"id": uuid.uuid4(), "round": 2, "bracket_side": "GF_RESET", "slot_idx": 0, "status": "ready",
                     "p1_signup_id": t["sig"][ids[P1]], "p2_signup_id": t["sig"][ids[P2]]}
            async with sm() as db:
                tid = (await db.execute(text("SELECT tournament_id FROM tournament_matches WHERE id = :m"),
                                        {"m": t["match"]})).scalar_one()
            sid = await K._series(sm, ids[P1], ids[P2], is_tournament=True, tournament_id=tid)
            async with sm() as db:
                await live._insert(db, "tournament_matches", dict(reset, tournament_id=tid, series_id=sid,
                                                                  photon_room_name="sct-" + reset["id"].hex[:12]))
                await db.commit()
            await _queue_room(sm, dict(t, series=sid), "ranked_aaaabbbbcccc")
            before = await _tables(schema)
            again = await _game(sm, room + GAMES[-1], P1)
            return done, K._verdict(again), getattr(again[0], "message", None), _changed(before, await _tables(schema))
    assert live._run(_go()) == ([(200, "active"), WON], (200, "duplicate"), "already recorded (duplicate)", {})


def test_the_ended_ordinary_series_stays_as_the_ban_left_it(opened):
    """The queue puts the pair together again and they play the match to its end: the ordinary series keeps its
    status, its score and its stamps, its stake stays given back, and the ratings move once, by the match."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (schema, sm):
            ids, t, other = await _ended_ordinary(sm)

            async def look():
                return (await K._rows(sm, "SELECT CAST(to_jsonb(s) AS text) FROM ranked_series s WHERE id = :o", o=other),
                        await K._rows(sm, "SELECT CAST(to_jsonb(b) AS text) FROM bets b"
                                          " WHERE CAST(series_id AS text) = :o", o=str(other)),
                        await K._rows(sm, "SELECT gold_spent FROM players WHERE id = :p", p=ids[BETTOR]))
            left, money, rated = await look(), await _money(sm, ids), await K._ratings(schema)
            room = await _queued_together(sm, t)
            seen = [(await look() == left, await K._ratings(schema) == rated)]
            for game in GAMES:
                got = K._verdict(await _game(sm, room + game, P1))
                seen.append((got, await look() == left, await K._ratings(schema) == rated))
            return str(other), left, money, rated, seen, await K._ratings(schema)
    other, left, money, rated, seen, after = live._run(_go())
    assert money == (0, {other: True}) and len(left[0]) == len(left[1]) == 1, (money, left)
    assert seen == [(True, True), ((200, "active"), True, True), (WON, True, False)], seen
    assert rated[1] == 0 and after[1] == 2 and after[0][P1] > rated[0][P1] and after[0][P2] < rated[0][P2], (rated, after)


def test_a_ban_at_the_deadline_puts_out_a_player_who_leads_by_a_game_of_the_queue_room(opened):
    """His lead does not help him (Sid, 22 Dec 2026: any ban does it). While the ban runs a further game of that
    room is refused, whoever sends it; at the deadline he is out and the other one goes on."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids, t, _other = await _ended_ordinary(sm)
            room = await _queued_together(sm, t)
            led = K._verdict(await _game(sm, room + GAMES[0], P1))
            await _ban(sm, P1, again=True)
            refused = [K._verdict(await _game(sm, room + GAMES[1], s)) for s in (P1, P2)]
            between = [r[1:] for r in await _series(sm) if r[0] == str(t["series"])], await K._match_row(sm, t)
            await K._exec(sm, "UPDATE player_bans SET banned_at = NOW() - INTERVAL '2 hours' WHERE unbanned_at IS NULL")
            await K._exec(sm, "UPDATE tournament_matches SET ready_deadline_at = NOW() - INTERVAL '1 hour',"
                              " deadline_at = NOW() - INTERVAL '1 hour' WHERE id = :m", m=t["match"])
            async with sm() as db:
                tid = (await db.get(tournaments.TournamentMatch, t["match"])).tournament_id
                await tournaments._apply_no_show_forfeits(db, tid)
            marks = {r[0]: tuple(r[1:]) for r in await K._rows(
                sm, "SELECT player_id, forfeited, disqualified_at IS NOT NULL FROM tournament_signups")}
            return ids, t, led, refused, between, marks, await K._match_row(sm, t), len(await K._games(sm))
    ids, t, led, refused, between, marks, row, games = live._run(_go())
    assert led == (200, "active") and between == ([("active", 1, 0)], ("ready", None)), (led, between)
    assert all(c == 409 and d.startswith("Banned: ") for c, d in refused) and games == 1, (refused, games)
    assert row == ("forfeit", t["sig"][ids[P2]]), row
    assert marks == {ids[P1]: (True, True), ids[P2]: (False, False)}, marks


# -- the stakes, and a series no match names ------------------------------------------

async def _stake(sm, ids, series, spent, amount=10):
    async with sm() as db:
        await live._insert(db, "bets", {"player_id": ids[BETTOR], "series_id": series,
                                        "bet_on_player_id": ids[P1], "amount": amount, "odds_multiplier": 2.0})
        await db.commit()
    await K._exec(sm, "UPDATE players SET gold_spent = :g WHERE id = :p", g=spent, p=ids[BETTOR])


async def _money(sm, ids):
    """(gold_spent of the bettor, {series: its bet is settled})"""
    spent = (await K._rows(sm, "SELECT gold_spent FROM players WHERE id = :p", p=ids[BETTOR]))[0][0]
    return spent, dict(tuple(r) for r in await K._rows(
        sm, "SELECT CAST(series_id AS text), settled_at IS NOT NULL FROM bets"))


def test_a_tournament_series_no_match_names_is_ended_by_the_ban(opened):
    """No deadline would ever end it. The match's own series stays."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", ids[P1], ids[P2])
            tid = (await K._rows(sm, "SELECT tournament_id FROM ranked_series WHERE id = :s", s=t["series"]))[0][0]
            lone = await K._series(sm, ids[P1], ids[P2], is_tournament=True, tournament_id=tid)
            await _stake(sm, ids, lone, 10)
            await _ban(sm, P1)
            return str(t["series"]), str(lone), {r[0]: r[1] for r in await _series(sm)}, await _money(sm, ids)
    named, lone, series, money = live._run(_go())
    assert series == {named: "active", lone: "abandoned"} and money == (0, {lone: True}), (series, money)


@pytest.mark.parametrize("beside,spent,banned", [(False, 4, False), (False, 10, True), (True, 10, False), (True, 20, True)])
def test_a_stake_on_the_matchs_series_that_cannot_go_back_refuses_the_ban(opened, beside, spent, banned):
    """beside: the same bettor has a stake on an ordinary series of the pair, which the ban gives back."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", ids[P1], ids[P2])
            await _stake(sm, ids, t["series"], spent)
            if beside:
                await _stake(sm, ids, await K._series(sm, ids[P1], ids[P2]), spent)
            before = (sorted(await _series(sm)), await _money(sm, ids))
            refused = None
            try:
                await _ban(sm, P1)
            except main.HTTPException as ex:
                refused = (ex.status_code, ex.detail)
            bans = (await K._rows(sm, "SELECT count(*) FROM player_bans"))[0][0]
            return ids, str(t["series"]), before, refused, bans, sorted(await _series(sm)), await _money(sm, ids)
    ids, sid, before, refused, bans, series, money = live._run(_go())
    assert (refused is None, bans) == (banned, int(banned)), (refused, bans)
    if banned:
        assert money[0] == 10 and money[1].pop(sid) is False and all(money[1].values()), money
    else:
        total = 20 if beside else 10          # the ordinary stake counts: it would go back first
        assert (series, money) == before and refused[0] == 409 and sid in refused[1], (series, money, refused)
        assert f" Open stakes: {total} gold, missing: {total - spent}. " in refused[1], refused


@pytest.mark.parametrize("spent", [10, 15, 20])
def test_two_bans_at_once_leave_what_one_after_the_other_leaves(opened, monkeypatch, spent):
    """One bettor has 10 gold on the match's series of P1 and 10 on an ordinary series of P3 and P4. P1 and P3 are
    banned, by two admins: in both orders, and side by side, each having read the balance before the other writes.
    The end is one that an order gives, and what stays open on the bracket is covered by the balance."""
    live._require_live_pg()

    async def _go(how):
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", ids[P1], ids[P2])
            other = await K._series(sm, ids[K.P3], ids[K.P4])
            await _stake(sm, ids, t["series"], spent)
            await _stake(sm, ids, other, spent)
            admins = {P1: ADMIN, K.P3: ADMIN[:-1] + "8"}
            async with sm() as db:
                for a in admins.values():
                    await live._insert(db, "admin_users", {"steam_id": a})
                await db.commit()

            async def ban(steam):
                async with sm() as db:
                    try:
                        await main._apply_ban_core(db, admin_steam_id=admins[steam], target_steam_id=steam,
                                                   reason="play", duration_minutes=60)
                    except main.HTTPException as ex:
                        await db.rollback()
                        return ex.status_code
                    await db.commit()
                    return "banned"
            if how == "side by side":
                has_read = [asyncio.Event(), asyncio.Event()]
                void, back = main._ban_void_apply, main._refund_series_bets_each

                async def meet(mine):
                    has_read[mine].set()
                    await asyncio.wait_for(has_read[1 - mine].wait(), 20)

                async def _void(db, pid, found):
                    left = await void(db, pid, found)
                    if pid == ids[P1]:
                        await meet(0)
                    return left

                async def _back(db, sid, *a, **k):
                    await meet(1)
                    return await back(db, sid, *a, **k)
                with monkeypatch.context() as mp:
                    mp.setattr(main, "_ban_void_apply", _void)
                    mp.setattr(main, "_refund_series_bets_each", _back)
                    said = dict(zip(admins, await asyncio.gather(*(ban(s) for s in admins))))
            else:
                said = {s: await ban(s) for s in how}
            left, settled = await _money(sm, ids)
            return (said[P1], said[K.P3]), left, settled[str(t["series"])], settled[str(other)]
    ab, ba, side = [live._run(_go(how)) for how in ((P1, K.P3), (K.P3, P1), "side by side")]
    assert side in (ab, ba), (ab, ba, side)
    for _said, left, on_the_bracket, _ordinary in (ab, ba, side):
        assert on_the_bracket or left >= 10, (ab, ba, side)
    # with 20 both stakes are covered; with less the ordinary one stays open for an operator, and both are banned all the same
    assert ab == ba == ((("banned", "banned"), 10, False, True) if spent == 20 else (("banned", "banned"), spent, False, False)), (ab, ba)


def test_two_bans_at_once_on_two_ordinary_series_keep_the_brackets_stake_covered(opened, monkeypatch):
    """One bettor has 20 gold spent and three stakes of 10: on the match's series of P1 and P2 and on two ordinary series, of P3 and
    P2 and of P4 and P1. P3 and P4 are banned at once, each having read the balance before the other writes: one ordinary stake goes
    back, the other stays open, as when one ban follows the other."""
    live._require_live_pg()

    async def _go(at_once):
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", ids[P1], ids[P2])
            await _stake(sm, ids, t["series"], 20)
            for a, b in ((K.P3, P2), (K.P4, P1)):
                await _stake(sm, ids, await K._series(sm, ids[a], ids[b]), 20)
            admins = {K.P3: ADMIN, K.P4: ADMIN[:-1] + "8"}
            async with sm() as db:
                for a in admins.values():
                    await live._insert(db, "admin_users", {"steam_id": a})
                await db.commit()

            async def ban(steam):
                async with sm() as db:
                    await main._apply_ban_core(db, admin_steam_id=admins[steam], target_steam_id=steam, reason="play", duration_minutes=60)
                    await db.commit()
            if at_once:
                has_read, back = [], main._refund_series_bets_each

                async def _back(db, sid, *a, **k):
                    has_read.append(sid)
                    for _ in range(400):
                        if len(has_read) == 2:
                            break
                        await asyncio.sleep(0.05)
                    assert len(has_read) == 2, "the other ban did not come as far as its refund"
                    return await back(db, sid, *a, **k)
                with monkeypatch.context() as mp:
                    mp.setattr(main, "_refund_series_bets_each", _back)
                    await asyncio.gather(*(ban(s) for s in admins))
            else:
                for s in admins:
                    await ban(s)
            left, settled = await _money(sm, ids)
            return left, settled.pop(str(t["series"])), sorted(settled.values())
    assert live._run(_go(False)) == live._run(_go(True)) == (10, False, [False, True])


@pytest.mark.parametrize("status,kept", [("running", True), ("completed", False)])
def test_only_a_stake_in_a_running_tournament_is_kept_covered(opened, status, kept):
    """One bettor has 10 gold spent, 10 on the match's series of P1 and P2 and 10 on an ordinary series of P3 and P4, and P3 is
    banned. The ordinary stake stays open for the other one only while that tournament runs."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", ids[P1], ids[P2])
            other = await K._series(sm, ids[K.P3], ids[K.P4])
            await _stake(sm, ids, t["series"], 10)
            await _stake(sm, ids, other, 10)
            await K._exec(sm, "UPDATE tournaments SET status = :s", s=status)
            await _ban(sm, K.P3)
            return str(t["series"]), str(other), await _money(sm, ids)
    sid, other, money = live._run(_go())
    assert money == ((10, {sid: False, other: False}) if kept else (0, {sid: False, other: True})), money


def test_the_sweep_of_void_series_leaves_the_stake_that_a_ban_left_open(opened):
    """The pass of GET /series/active that gives back the open stakes of void series goes by the ban's own rule. One bettor
    has 10 on a running tournament's series and 10 on the ordinary series that the ban of P3 ended, and 10 gold spent: the
    ordinary stake stays open at the ban and at the pass. With 20 spent it goes back, once."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", ids[P1], ids[P2])
            other = await K._series(sm, ids[K.P3], ids[K.P4])
            await _stake(sm, ids, t["series"], 10)
            await _stake(sm, ids, other, 10)
            await K._exec(sm, "UPDATE tournaments SET status = 'running'")
            await _ban(sm, K.P3)
            seen = [await _money(sm, ids)]
            for booked in (10, 20, None):
                if booked is not None:
                    await K._exec(sm, "UPDATE players SET gold_spent = :g WHERE id = :p", g=booked, p=ids[BETTOR])
                async with sm() as db:
                    changed = await main._prune_stale_series(db)
                seen.append((changed, await _money(sm, ids)))
            return str(t["series"]), str(other), seen
    sid, other, seen = live._run(_go())
    kept, back = (10, {sid: False, other: False}), (10, {sid: False, other: True})
    assert seen == [kept, (0, kept), (1, back), (0, back)], seen


def test_a_stake_on_a_series_that_ended_while_the_ban_waited_is_not_counted(opened):
    """The ban listed an ordinary series that another ban ended before the lock was given, its stake left open:
    this ban gives nothing back on it, so it asks for no cover."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", ids[P1], ids[P2])
            other = await K._series(sm, ids[P1], ids[P2])
            await _stake(sm, ids, t["series"], 10)
            await _stake(sm, ids, other, 10, amount=20)
            async with sm() as db:
                found = await main._ban_void_lock(db, ids[P1])
                await db.rollback()
            await K._exec(sm, "UPDATE ranked_series SET status = 'abandoned', invalidated_at = NOW(),"
                              " invalidation_reason = 'member_banned' WHERE id = :s", s=other)
            async with sm() as db:
                left = await main._ban_void_apply(db, ids[P1], found)
                await db.commit()
            return str(t["series"]), str(other), len(found["ranked"]), left, await _money(sm, ids)
    sid, other, listed, left, money = live._run(_go())
    assert (listed, left) == (2, 0) and money == (10, {sid: False, other: False}), (listed, left, money)


@pytest.mark.parametrize("overtaken,stays", [(False, False), (True, False), (False, True), (True, True)],
                         ids=["one after the other", "overtaken", "one after the other beside a stake that stays",
                              "overtaken beside a stake that stays"])
def test_a_ban_that_another_one_overtakes_is_refused_as_if_it_came_second(opened, monkeypatch, overtaken, stays):
    """One bettor has 10 gold spent and a stake of 10 on each of two series of a tournament that no match names, of P1 and P2 and of
    P3 and P4. The ban of P1 gives the first stake back: before P3's ban begins, or behind the moment in which P3's ban found its own
    stake covered. Both ways P3's ban is refused with the bet's name, in one line, and nothing of it stays.
    stays: 20 spent and a third stake of 10, on the series of P3's match, which the ban leaves alone. Then the refund itself
    goes through, and what it would leave is an open stake without cover."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", *([ids[K.P3], ids[K.P4]] if stays else [ids[P1], ids[P2]]))
            tid = (await K._rows(sm, "SELECT tournament_id FROM ranked_series WHERE id = :s", s=t["series"]))[0][0]
            lone = {}
            for a, b in ((P1, P2), (K.P3, K.P4)):
                lone[a] = await K._series(sm, ids[a], ids[b], is_tournament=True, tournament_id=tid)
                await _stake(sm, ids, lone[a], 10)
            if stays:
                await _stake(sm, ids, t["series"], 20)
            admins = {P1: ADMIN, K.P3: ADMIN[:-1] + "8"}
            async with sm() as db:
                for a in admins.values():
                    await live._insert(db, "admin_users", {"steam_id": a})
                await db.commit()

            async def ban(steam):
                async with sm() as db:
                    await main._apply_ban_core(db, admin_steam_id=admins[steam], target_steam_id=steam, reason="play", duration_minutes=60)
                    await db.commit()
            back, first = main._refund_series_bets, []

            async def _back(db, sid, *a, **k):
                if str(sid) == str(lone[K.P3]) and not first:
                    first.append(sid)
                    await ban(P1)
                return await back(db, sid, *a, **k)
            out, refused = io.StringIO(), None
            with monkeypatch.context() as mp, contextlib.redirect_stdout(out):
                if overtaken:
                    mp.setattr(main, "_refund_series_bets", _back)
                else:
                    await ban(P1)
                try:
                    await ban(K.P3)
                except main.HTTPException as ex:
                    refused = (ex.status_code, ex.detail)
            assert len(first) == int(overtaken)
            bet, on = (await K._rows(sm, "SELECT CAST(id AS text), CAST(series_id AS text) FROM bets"
                                         " WHERE settled_at IS NULL ORDER BY id"))[0]
            return ([str(x) for x in (lone[P1], lone[K.P3], t["series"])], bet, on, refused, out.getvalue().splitlines(),
                    [r[0] for r in await K._rows(sm, "SELECT steam_id FROM player_bans")],
                    {r[0]: r[1] for r in await _series(sm)}, await _money(sm, ids))
    (one, three, match), bet, on, refused, printed, bans, series, money = live._run(_go())
    said = (f"Ban refused, nothing changed: bet {bet} on tournament series {on} is not covered. "
            + ("Open stakes: 20 gold, missing: 10. Such bets: 2." if stays else "Open stakes: 10 gold, missing: 10. Such bets: 1."))
    assert refused == (409, said) and [ln for ln in printed if "refused" in ln] == [f"[BAN] {said}"], (refused, printed)
    assert bans == [P1] and (series[one], series[three]) == ("abandoned", "active"), (bans, series)
    assert money == ((10, {one: True, three: False, match: False}) if stays else (0, {one: True, three: False})), money


def test_the_refusal_of_a_ban_names_the_series_the_bet_and_what_is_missing_and_no_player(opened):
    """Two stakes on the match's series, neither covered: the first bet's id, what its bettor has open and what
    is missing of it, and how many. The answer and the one log line say the same, in the 180 characters the bot
    shows."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", ids[P1], ids[P2])
            await _stake(sm, ids, t["series"], 4)
            async with sm() as db:
                await live._insert(db, "bets", {"player_id": ids[P2], "series_id": t["series"], "bet_on_player_id": ids[P2],
                                                "amount": 7, "odds_multiplier": 2.0})
                await db.commit()
            await K._exec(sm, "UPDATE players SET gold_spent = 0 WHERE id = :p", p=ids[P2])
            bets = [r[0] for r in await K._rows(sm, "SELECT id FROM bets ORDER BY id")]
            out, refused = io.StringIO(), None
            with contextlib.redirect_stdout(out):
                try:
                    await _ban(sm, P1)
                except main.HTTPException as ex:
                    refused = (ex.status_code, ex.detail)
            return ids, str(t["series"]), bets, refused, out.getvalue().splitlines()
    ids, sid, bets, (code, said), printed = live._run(_go())
    assert code == 409 and len(bets) == 2 and len(said) <= 180, (code, bets, said)
    assert f"bet {bets[0]} on tournament series {sid} " in said and said.endswith(" is not covered. Open stakes: 10 gold, missing: 6. Such bets: 2."), said
    assert [ln for ln in printed if ln.startswith("[BAN]")] == [f"[BAN] {said}"], printed
    for who in (P1, P2, BETTOR):
        assert who not in said and str(ids[who]) not in said, said


def test_a_match_whose_stake_cannot_go_back_does_not_stop_the_next_one(opened):
    """It stays open with its bet, and ends at the first look after the balance covers it."""
    live._require_live_pg()

    async def _go():
        async with live._case() as (_schema, sm):
            ids = await K._players(sm)
            t = await K._bracket(sm, "async", ids[P1], ids[P2])
            async with sm() as db:
                tid = (await db.get(tournaments.TournamentMatch, t["match"])).tournament_id
                other, seats = uuid.uuid4(), []
                for x in (K.P3, K.P4):
                    seats.append(uuid.uuid4())
                    await live._insert(db, "tournament_signups", {"id": seats[-1], "tournament_id": tid, "player_id": ids[x]})
                await live._insert(db, "tournament_matches", {
                    "id": other, "tournament_id": tid, "round": 1, "bracket_side": "W", "slot_idx": 1,
                    "p1_signup_id": seats[0], "p2_signup_id": seats[1], "status": "ready"})
                await db.commit()
            await K._exec(sm, "UPDATE tournament_matches SET ready_deadline_at = NOW() - INTERVAL '1 hour',"
                              " deadline_at = NOW() - INTERVAL '1 hour'")
            await _stake(sm, ids, t["series"], 4)
            seen = []
            for spent in (4, 10):
                await K._exec(sm, "UPDATE players SET gold_spent = :g WHERE id = :p", g=spent, p=ids[BETTOR])
                async with sm() as db:
                    await tournaments._apply_no_show_forfeits(db, tid)
                    await db.commit()
                seen.append(((await K._match_row(sm, t))[0], (await K._match_row(sm, {"match": other}))[0],
                             await _money(sm, ids)))
            return str(t["series"]), seen
    sid, seen = live._run(_go())
    ended = ("forfeit", "double_forfeit")
    assert seen[0][0] == "ready" and seen[0][1] in ended and seen[0][2] == (4, {sid: False}), seen
    assert seen[1][0] in ended and seen[1][2] == (0, {sid: True}), seen
