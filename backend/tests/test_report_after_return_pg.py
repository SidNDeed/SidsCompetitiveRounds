"""A 2v2 or 1v2 game in which a player lost the connection, came back to the
held seat, and played on: the game is recorded once, however long it went on
after the return.

The reports of such a game are taken in a window that runs from the return.
When the game ends later than that, the window is already over when the first
report arrives. That report must not be answered and dropped: the players'
programs send a report once and take any 2xx answer as "the server has it".

The way of one case, all of it through the routes: the game starts, one
player's beats stop, the seat is held, the player claims it, is bound and has
entered. Then the server's clock moves to 31 seconds (or 5 seconds) after the
return, everybody beats, and the reports come in: first two players who never
left, then the player who came back. Each names a start and a length, as the
players' programs do; the player who came back names the return as the start.
At the end the janitor runs once more.

In every case one game is on record and the series counts it once. With 5
seconds the window is still open; those cases are the control.

Runs on the hold suite's case schema (its Env and seeding).
"""

import os
import sys
from datetime import timedelta, timezone

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "api")))
sys.path.insert(0, HERE)

import test_match_hold_pg as hold_test  # noqa: E402
import test_match_hold_reports_pg as R  # noqa: E402
import main  # noqa: E402

BACK = 1          # the seat that is held and entered again
WINS = {"team": "SELECT t1_series_wins AS a, t2_series_wins AS b FROM team_series WHERE id = $1",
        "ovt": "SELECT solo_series_wins AS a, duo_series_wins AS b FROM ovt_series WHERE id = $1"}


async def _dropped_and_returned(env, mode):
    """A running game whose player BACK lost the connection, was held and has
    entered again. Returns the series, the game and the stamp of the return."""
    s, g, hid = await hold_test.held(env, mode, held_seat=BACK)
    stayed = [i for i in range(len(s.seats)) if i != BACK]
    actor = 21
    await hold_test.claim(env, s, BACK, hid)
    for i in (stayed[0], stayed[-1]):
        await hold_test.beat(env, s, i, seen=[(10 + i, s.steam(i)), (actor, s.steam(BACK))])
    bound = await hold_test.bind(env, s, BACK, hid, actor)
    assert bound["status"] == "bound", ("premise: bound", mode, bound)
    entered = await hold_test.entered(env, s, BACK, hid, g, actor)
    assert entered["status"] == "entered", ("premise: entered", mode, entered)
    hold = await hold_test.hold_db(env, hid)
    assert hold["closed_reason"] == "entered" and hold["closed_at"] == hold["entered_at"], \
        ("premise: the return is stamped", mode, dict(hold))
    assert await R.recorded(env, mode, s) == [], ("premise: nothing on record yet", mode)
    return s, g, stayed, hold["entered_at"]


async def _post(mode, s, i, g, began, over):
    """One report as a player's program sends it: the room string carries the
    digits of its start, and it names the length. The 2v2 report also has a
    start field, the 1v2 report has none."""
    began = began.astimezone(timezone.utc)
    body = (R.team_report if mode == "team" else R.ovt_report)(s, i, g, token=began.strftime("%H%M%S"))
    body["match_duration"] = round((over - began).total_seconds())
    if mode == "team":
        body["started_at"] = began.strftime("%Y-%m-%dT%H:%M:%SZ")
    return await R._call("POST", "/api/v1/%s/matches" % mode, s.steam(i), body)


async def _reported(env, monkeypatch, mode, first_in_line, after, length=240):
    """The game lasts `length` seconds and ends `after` seconds behind the return. `first_in_line`: the
    first report is that of the player whose report settles an open window at
    once (the lowest id of those who never left); otherwise that player's is
    the second."""
    s, g, stayed, back_at = await _dropped_and_returned(env, mode)
    began = back_at + timedelta(seconds=after - length)
    await env.conn.execute("UPDATE match_games SET started_at = $2 WHERE id = $1::uuid", str(g), began)
    over = back_at + timedelta(seconds=after)
    clock = {"now": over}

    async def now(db):
        return clock["now"]

    monkeypatch.setattr(main._match_hold, "_ctx_now", now)
    for i in stayed:
        await hold_test.beat(env, s, i)
    await hold_test.beat(env, s, BACK, actor=21)
    order = sorted(stayed, key=lambda i: main._mrw_mod().steam_order(s.steam(i)))
    first, second = (order[0], order[1]) if first_in_line else (order[1], order[0])

    answer = await _post(mode, s, first, g, began, over)
    _, filed = await R.window_state(env, s, g)
    on_record = await R.recorded(env, mode, s)
    assert on_record or filed.get(s.steam(first), (None, None))[1] == "journaled", \
        ("the first report was answered and is stored nowhere", mode, after, answer.status_code,
         answer.text[:200], filed)
    for i in (second, BACK):
        answer = await _post(mode, s, i, g, back_at if i == BACK else began, over)
        assert answer.status_code in (200, 202), ("a later report", mode, after, i, answer.status_code,
                                                  answer.text[:200])
    clock["now"] += timedelta(seconds=31)
    await main._report_window_janitor()

    window, filed = await R.window_state(env, s, g)
    wins = await env.conn.fetchrow(WINS[mode], s.sid)
    assert (len(await R.recorded(env, mode, s)), (wins["a"], wins["b"]), window["settled_at"] is not None) \
        == (1, (1, 0), True), ("one game on record, counted once", mode, after, dict(wins), dict(window), filed)


@pytest.mark.parametrize("first_in_line", [True, False], ids=["first_in_line", "other_first"])
@pytest.mark.parametrize("mode", ["team", "ovt"])
def test_a_game_that_goes_on_after_a_return_is_recorded(monkeypatch, mode, first_in_line):
    """The game ends 31 seconds behind the return: the window is over before
    the first report."""
    async def body(env):
        R._mount(env, monkeypatch)
        await _reported(env, monkeypatch, mode, first_in_line, 31)
    hold_test.run_env(monkeypatch, body, prefix="retlate")


@pytest.mark.parametrize("planted", [False, True], ids=["the_rule", "raised"])
@pytest.mark.parametrize("mode", ["team", "ovt"])
def test_the_shortest_game_on_record_is_recorded_after_a_return(monkeypatch, mode, planted):
    """The shortest whole game on record lasted 145 seconds. One that long ends 31 seconds behind the return and is
    recorded. With the rule's distance raised to 146 seconds its first report is stored nowhere."""
    async def body(env):
        R._mount(env, monkeypatch)
        if not planted:
            await _reported(env, monkeypatch, mode, True, 31, length=145)
            return
        monkeypatch.setattr(main._game_identity, "OVER_APART_S", 146)
        with pytest.raises(AssertionError, match="is stored nowhere"):
            await _reported(env, monkeypatch, mode, True, 31, length=145)
    hold_test.run_env(monkeypatch, body, prefix="retshort")


@pytest.mark.parametrize("first_in_line", [True, False], ids=["first_in_line", "other_first"])
@pytest.mark.parametrize("mode", ["team", "ovt"])
def test_a_game_that_ends_right_after_a_return_is_recorded(monkeypatch, mode, first_in_line):
    """The control: the game ends 5 seconds behind the return, inside the
    window."""
    async def body(env):
        R._mount(env, monkeypatch)
        await _reported(env, monkeypatch, mode, first_in_line, 5)
    hold_test.run_env(monkeypatch, body, prefix="retsoon")
