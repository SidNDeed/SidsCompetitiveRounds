"""A free-for-all report that waited in its game's window and was then refused does not keep the
true report of that game from its own time.

In a lobby that can let a player back in, a report that is not the elected seat's waits in a
journal, and its game has a window of 30 seconds in which the elected seat can still settle it.
When the window's chosen report is refused, its window goes with it. The next report that can
settle the game opens a new one as of its own receipt, and the seat whose report was refused can
tell the game again, also while another seat's report waits. A report without a class (of a seat
that was let back in and has not entered yet) opens no window and gives its place up likewise.

The refusal here is that of a closed lobby (409, kept for the staff); the lobby is open again
afterwards. Against a local PostgreSQL, as the other journal tests.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import main  # noqa: E402
import test_ffa_report_journal_pg as J  # noqa: E402


def _other(lob):
    """A result of the game that is not the true one (J._results is)."""
    return {lob.sids[1]: (5, 10), lob.sids[0]: (3, 7), lob.sids[2]: (2, 5), lob.sids[3]: (1, 2)}


async def _settle_due(env, lob):
    async with env.sm() as db:
        await main._ffa_settle_due_windows(db, lob.lid)


async def _windows(env, lob):
    """(seconds until each unsettled window of game 1 is due), by the database's clock."""
    return [float(r["s"]) for r in await env.conn.fetch(
        "SELECT EXTRACT(EPOCH FROM settle_after - clock_timestamp()) AS s FROM ffa_report_windows"
        " WHERE lobby_id = $1 AND game = 1 AND settled_at IS NULL", lob.lid)]


async def _waiting(env):
    """A lobby 60 seconds old. Seat 0 is the elected one; seat 1's report of game 1 waits."""
    lob = await J._lobby(env)
    await J._fresh(env, lob, 0)
    a = await J._file(env, lob, 1, results=_other(lob))
    assert a.status == 202 and a["status"] == "journaled", a.body
    assert await J._journal(env, lob) == {lob.sids[1]: ("c", "held")}
    assert len(await _windows(env, lob)) == 1
    await env.set_seat(lob, 2, lag_games=[1])      # seat 2 lags: alone it settles the game unrated
    return lob


async def _refuse(env, lob, t):
    """The window is due `t` seconds after the lobby was made, and its chosen report is refused."""
    await env.at(lob, t)
    await env.set_lobby(lob, status="completed")
    await _settle_due(env, lob)
    await env.set_lobby(lob, status="active")
    assert (await J._journal(env, lob))[lob.sids[1]] == ("c", "superseded")
    assert await J._matches(env, lob) == []


async def _the_elected_seat_settles_it(env, lob):
    await J._fresh(env, lob, 0)
    a = await J._file(env, lob, 0)
    assert a.status == 200, a.body
    assert [(r["rep_sid"], r["fallback_cls"]) for r in await J._matches(env, lob)] == [(lob.sids[0], None)]


def test_the_true_report_behind_a_refused_one_has_a_window_of_its_own(monkeypatch):
    """The refused report's window is long over when the game's true reports come. The lagged seat's
    comes first and waits all the same, so the elected seat's settles the game, rated."""
    async def body(env):
        lob = await _waiting(env)
        await _refuse(env, lob, 95.0)
        assert await _windows(env, lob) == []
        await env.at(lob, 400.0)
        a = await J._file(env, lob, 2)
        assert a.status == 202, a.body
        due = await _windows(env, lob)
        assert len(due) == 1 and 0 < due[0] <= main.RDM_REPORT_WINDOW_S, due
        await _settle_due(env, lob)
        assert await J._matches(env, lob) == []
        await _the_elected_seat_settles_it(env, lob)
    J.run_env(monkeypatch, body)


async def _one_beside(env):
    """Seat 2's true report came 20 seconds after seat 1's, into its window; seat 1's is refused."""
    lob = await _waiting(env)
    await env.at(lob, 80.0)
    a = await J._file(env, lob, 2)
    assert a.status == 202, a.body
    await _refuse(env, lob, 95.0)
    assert (await J._journal(env, lob))[lob.sids[2]] == ("g", "held")
    return lob


def test_a_report_that_waited_beside_a_refused_one_keeps_its_own_time(monkeypatch):
    """It waits until 30 seconds after its own receipt, not until the refused one's window was over."""
    async def body(env):
        lob = await _one_beside(env)
        due = await _windows(env, lob)
        assert len(due) == 1 and 0 < due[0] < main.RDM_REPORT_WINDOW_S - 10, due
        await _settle_due(env, lob)
        assert await J._matches(env, lob) == []
        await _the_elected_seat_settles_it(env, lob)
    J.run_env(monkeypatch, body)


def test_a_pass_with_an_older_list_does_not_settle_a_window_that_was_opened_anew(monkeypatch):
    """Two passes found the first window due. The second comes to it when it has been opened anew
    for the report beside it, and leaves it until that one's own 30 seconds are over."""
    async def body(env):
        lob = await _one_beside(env)
        async with env.sm() as db:
            assert await main._ffa_settle_window(db, lob.lid, 1) is False
        assert await J._journal(env, lob) == {lob.sids[1]: ("c", "superseded"), lob.sids[2]: ("g", "held")}
        assert await J._matches(env, lob) == []
        await _the_elected_seat_settles_it(env, lob)
    J.run_env(monkeypatch, body)


def test_a_seat_whose_report_was_refused_can_tell_the_game_again(monkeypatch):
    """It is the only seat that reports the game: its refused report does not hold the true one's place."""
    async def body(env):
        lob = await _waiting(env)
        await _refuse(env, lob, 95.0)
        await J._fresh(env, lob, 0)
        a = await J._file(env, lob, 1)
        assert a.status == 202 and a["status"] == "journaled", a.body
        assert await J._journal(env, lob) == {lob.sids[1]: ("c", "held")}
        await env.at(lob, 160.0)
        await _settle_due(env, lob)
        m = await J._matches(env, lob)
        assert [r["rep_sid"] for r in m] == [lob.sids[1]], m
        assert await env.conn.fetchval(
            "SELECT p.steam_id FROM ffa_match_players f JOIN players p ON p.id = f.player_id"
            " WHERE f.match_id = $1 ORDER BY f.placement LIMIT 1", m[0]["id"]) == lob.sids[0], "the true result"
    J.run_env(monkeypatch, body)


def test_a_report_without_a_class_opens_no_window_and_gives_its_place_up(monkeypatch):
    """A seat that was let back in and has not entered yet reports: it waits without a window, for
    nothing would ever settle it. Its report from after it entered takes that place, opens the
    window, and settles the game 30 seconds later."""
    async def body(env):
        lob = await J._lobby(env)
        await J._fresh(env, lob, 0)
        await J._entered_row(env, lob, 3)
        await env.conn.execute("UPDATE ffa_seat_readmissions SET entered_at = NULL WHERE lobby_id = $1", lob.lid)
        a = await J._file(env, lob, 3, results=_other(lob))
        assert a.status == 202 and await J._journal(env, lob) == {lob.sids[3]: ("u", "held")}, a.body
        assert await _windows(env, lob) == []
        await env.conn.execute("UPDATE ffa_seat_readmissions SET entered_at = now() WHERE lobby_id = $1", lob.lid)
        await env.at(lob, 120.0)
        a = await J._file(env, lob, 3)
        assert a.status == 202 and await J._journal(env, lob) == {lob.sids[3]: ("r", "held")}, a.body
        due = await _windows(env, lob)
        assert len(due) == 1 and 0 < due[0] <= main.RDM_REPORT_WINDOW_S, due
        await env.at(lob, 180.0)
        await _settle_due(env, lob)
        assert [(r["rep_sid"], r["fallback_cls"]) for r in await J._matches(env, lob)] == [(lob.sids[3], "r")]
    J.run_env(monkeypatch, body)


@pytest.mark.parametrize("first", ["refused", "without a class"])
def test_a_true_report_takes_the_seats_place_beside_a_waiting_one_too(monkeypatch, first):
    """Another seat's report waits, so the game has a window. The first report of this seat can settle
    nothing (it was refused, or it has no class): the seat's next one takes its place, and settles the
    game when the window is due, for its class stands in front of the other's."""
    async def body(env):
        if first == "refused":
            lob, seat = await _one_beside(env), 1
        else:
            lob, seat = await J._lobby(env), 3
            await J._fresh(env, lob, 0)
            await J._entered_row(env, lob, 3)
            await env.conn.execute("UPDATE ffa_seat_readmissions SET entered_at = NULL WHERE lobby_id = $1", lob.lid)
            await env.set_seat(lob, 2, lag_games=[1])
            for slot, results in ((3, _other(lob)), (2, None)):
                assert (await J._file(env, lob, slot, results=results)).status == 202
            assert await J._journal(env, lob) == {lob.sids[3]: ("u", "held"), lob.sids[2]: ("g", "held")}
            await env.conn.execute("UPDATE ffa_seat_readmissions SET entered_at = now() WHERE lobby_id = $1", lob.lid)
        await J._fresh(env, lob, 0)
        assert len(await _windows(env, lob)) == 1
        a = await J._file(env, lob, seat)
        assert a.status == 202 and a["status"] == "journaled", a.body
        cls = "c" if seat == 1 else "r"
        assert await J._journal(env, lob) == {lob.sids[seat]: (cls, "held"), lob.sids[2]: ("g", "held")}
        await env.at(lob, 300.0)
        await _settle_due(env, lob)
        m = await J._matches(env, lob)
        assert [(r["rep_sid"], r["fallback_cls"]) for r in m] == [(lob.sids[seat], None if cls == "c" else "r")], m
    J.run_env(monkeypatch, body)
