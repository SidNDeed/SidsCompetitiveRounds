"""Migration 524 and its way back: the rule 'ask' for the one tournament without a
start time that is running, on PostgreSQL (a case schema of inv_pg,
CF_TEST_PG_DSN; the data invented).

524 finds the tournament by itself and refuses everything but exactly one right
row. Each refusal has a case of its own here, and each case reads every row of
tournaments before and after: a refusal wrote nothing, and the good run wrote one
column of one row. What the api does with the rule is asked through the tick's own
steps: in front of the file, with the rule and behind the way back.
"""
import asyncio
import os
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import asyncpg  # noqa: E402
import pytest  # noqa: E402

import tour_frame_pg as F  # noqa: E402
from inv_pg import case, waiting_on  # noqa: E402
from test_ban_record_tournament_rows_pg import _tournament  # noqa: E402
from test_tournament_noshow_ask_pg import KEY, _ask, _m, _over, _set, _sweep, _world  # noqa: E402
from test_tournament_settle_pg import _series_won  # noqa: E402

SQL = os.path.normpath(os.path.join(HERE, "..", "sql"))
ON, BACK = "524_noshow_ask_on.sql", "rollback_524_noshow_ask_on.sql"
ONE_PER_KIND = "uniq_tournaments_active_per_kind"


def _run(monkeypatch, body):
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    case(monkeypatch, body, prefix="nso")


async def _file(conn, name):
    """The file as it lies, run whole: (its error or None, what it printed)."""
    with open(os.path.join(SQL, name), encoding="utf-8") as fh:
        text = fh.read()
    said = []

    def hear(_conn, message):
        said.append(message.message)

    conn.add_log_listener(hear)
    try:
        try:
            await conn.execute(text)
            error = None
        except (asyncpg.RaiseError, asyncpg.LockNotAvailableError) as ex:
            await conn.execute("ROLLBACK")
            error = str(ex)
        await asyncio.sleep(0.05)      # the listener is called behind the statement
    finally:
        conn.remove_log_listener(hear)
    return error, said


async def _rows(env):
    """Every tournament: {id: (its rule, all its other columns)}."""
    return {r["id"]: (r["noshow_policy"], r["rest"]) for r in await env.conn.fetch(
        "SELECT id, noshow_policy, CAST(to_jsonb(t) - 'noshow_policy' AS text) AS rest FROM tournaments t")}


async def _refused(env, words):
    """524 ends with this error, prints nothing, and no row of tournaments is another."""
    before = await _rows(env)
    error, said = await _file(env.conn, ON)
    assert error is not None and error.startswith("524: ") and words in error, (error, said)
    assert error.endswith("nothing written") and said == [], (error, said)
    assert await _rows(env) == before


async def _second(w):
    """A second match of w's tournament, of two others, its deadline still to come."""
    (a, b), (sa, sb) = await F._seats(w.env, w.tid, 2)
    return await F.match(w.env, w.tid, "W", 1, 2, sa, sb, "ready", sid=await F.series(w.env, w.tid, a, b),
                         due=F._now() + F.H)


def test_the_one_running_tournament_gets_the_rule_and_nothing_else_moves(monkeypatch):
    """Beside it stand an older one that is over and one with a start time that runs too.
    The file names the row and the two rules. The api then asks at the next deadline."""
    async def body(env):
        over, timed = await _tournament(env, "completed"), await _tournament(env, "running", "sync")
        w = await _world(env, policy="tiebreak")
        before = await _rows(env)
        assert {before[t][0] for t in (over, timed, w.tid)} == {"tiebreak"} and len(before) == 3
        error, said = await _file(env.conn, ON)
        assert error is None, error
        assert said == [f"524: tournament {w.tid} (no start time, running): the rule goes from tiebreak to ask"]
        after = await _rows(env)
        assert after == {**before, w.tid: ("ask", before[w.tid][1])}
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask" and (await _ask(w))["state"] == "asking"
    _run(monkeypatch, body)


def test_a_second_run_is_refused_and_says_that_it_is_on(monkeypatch):
    async def body(env):
        w = await _world(env, policy="tiebreak")
        assert (await _file(env.conn, ON))[0] is None
        await _refused(env, f"tournament {w.tid} has the rule ask already")
        assert (await _rows(env))[w.tid][0] == "ask"
    _run(monkeypatch, body)


@pytest.mark.parametrize("status", (None, "voting", "locked"))
def test_no_tournament_that_runs_is_refused(monkeypatch, status):
    """None: the only one that runs has a start time. Else: one without a start time that has not begun."""
    async def body(env):
        await _tournament(env, "running", "sync")
        if status:
            await _tournament(env, status)
        await _refused(env, "no tournament without a start time is running (%s)"
                       % ("the last one: " + status if status else "there is none"))
    _run(monkeypatch, body)


@pytest.mark.parametrize("status", ("completed", "cancelled"))
def test_a_tournament_that_is_over_is_refused(monkeypatch, status):
    async def body(env):
        w = await _world(env, policy="tiebreak")
        await env.conn.execute("UPDATE tournaments SET status = $2, ended_at = NOW() WHERE id = $1", w.tid, status)
        await _refused(env, "the last tournament without a start time is over (%s)" % status)
    _run(monkeypatch, body)


def test_a_tournament_that_ends_while_the_file_waits_for_its_row_is_refused(monkeypatch):
    """The api ends it in a transaction of its own; the file waits for the row and reads it as it was left."""
    async def body(env):
        w = await _world(env, policy="tiebreak")
        api, box = await env.side(), await env.side()
        await api.execute("BEGIN")
        await api.execute("UPDATE tournaments SET status = 'completed', ended_at = NOW() WHERE id = $1", w.tid)
        job = asyncio.create_task(_file(box, ON))
        waits = await waiting_on(env, await api.fetchval("SELECT pg_backend_pid()"))
        await api.execute("COMMIT")
        error, said = await job
        assert waits, "the file did not wait for the row"
        assert error and "is over (completed)" in error and said == [], (error, said)
        assert (await _rows(env))[w.tid][0] == "tiebreak"
    _run(monkeypatch, body)


def test_the_wait_for_the_row_ends_after_five_seconds_and_the_file_can_run_again(monkeypatch):
    async def body(env):
        w = await _world(env, policy="tiebreak")
        before = await _rows(env)
        api = await env.side()
        await api.execute("BEGIN")
        await api.execute("SELECT 1 FROM tournaments WHERE id = $1 FOR NO KEY UPDATE", w.tid)
        assert await _file(env.conn, ON) == ("canceling statement due to lock timeout", [])
        await api.execute("ROLLBACK")
        assert await _rows(env) == before
        assert (await _file(env.conn, ON))[0] is None and (await _rows(env))[w.tid][0] == "ask"
    _run(monkeypatch, body)


def test_the_file_waits_for_no_match_and_no_player(monkeypatch):
    """A report holds the rows of a match and of its two players: the file does not need them."""
    async def body(env):
        w = await _world(env, policy="tiebreak")
        report = await env.side()
        await report.execute("BEGIN")
        await report.execute("SELECT 1 FROM tournament_matches WHERE tournament_id = $1 FOR UPDATE", w.tid)
        await report.execute("SELECT 1 FROM players WHERE id = ANY($1::uuid[]) FOR UPDATE", [w.p.id, w.q.id])
        error, said = await _file(env.conn, ON)
        await report.execute("ROLLBACK")
        assert error is None and "goes from tiebreak to ask" in said[0], (error, said)
    _run(monkeypatch, body)


def test_a_match_decided_before_stays_decided_and_the_next_one_is_asked(monkeypatch):
    """The api read the old rule in a tick in front of the file; it reads the new one afresh."""
    async def body(env):
        w = await _world(env, policy="tiebreak")
        second = await _second(w)
        await _sweep(w)
        cols = ("status", "winner_signup_id", "ended_at")
        first = [(await _m(w))[c] for c in cols]
        assert first[0] == "double_forfeit" and (await _m(w, second))["status"] == "ready"
        assert (await _file(env.conn, ON))[0] is None
        await F.overdue(w, second, F.H)
        await _sweep(w)
        assert (await _m(w, second))["status"] == "noshow_ask"
        assert [(await _m(w))[c] for c in cols] == first and await _ask(w) is None
    _run(monkeypatch, body)


def test_two_that_run_are_refused(monkeypatch):
    """089's index allows one of a kind; it is taken out for this case and put back."""
    async def body(env):
        a, b = await _tournament(env, "running"), uuid.uuid4()
        made = await env.conn.fetchval("SELECT pg_get_indexdef(to_regclass($1))", ONE_PER_KIND)
        assert made and "UNIQUE" in made, made
        await env.conn.execute("DROP INDEX " + ONE_PER_KIND)
        try:
            await env.conn.execute(
                "INSERT INTO tournaments (id, kind, status, default_start_ts, lock_at)"
                " VALUES ($1, 'async', 'running', NOW(), NOW() + INTERVAL '1 day')", b)
            await _refused(env, "2 tournaments without a start time are running, not one")
            rows = await _rows(env)
            assert (rows[a][0], rows[b][0]) == ("tiebreak", "tiebreak")
        finally:
            await env.conn.execute("DELETE FROM tournaments WHERE id = $1", b)
            await env.conn.execute(made)
    _run(monkeypatch, body)


def test_a_database_without_any_tournament_ends_well_and_says_so(monkeypatch):
    """A database that is built new from the files runs this one too, some suites twice."""
    async def body(env):
        assert await _rows(env) == {}
        for _ in range(2):
            assert await _file(env.conn, ON) == (
                None, ["524: this database holds no tournament at all; nothing written"])
        assert await _rows(env) == {}
    _run(monkeypatch, body)


def test_the_way_back_leaves_an_open_question_to_its_own_times(monkeypatch):
    async def body(env):
        w = await _world(env, policy="tiebreak")
        assert (await _file(env.conn, ON))[0] is None
        await _sweep(w)
        w.ask = (await _ask(w))["id"]
        await _set(w, p1_dm_state="sent", p2_dm_state="sent")
        before = await _rows(env)
        assert await _file(env.conn, BACK) == (
            None, ["rollback_524: 1 tournament(s) back to tiebreak, 1 question(s) open"])
        assert await _rows(env) == {w.tid: ("tiebreak", before[w.tid][1])}
        # its 24 hours are over and nobody answered: the organizers are asked, as if the rule still stood
        await _over(w)
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask" and (await _ask(w))["state"] == "organizer"
        assert await _file(env.conn, BACK) == (
            None, ["rollback_524: 0 tournament(s) back to tiebreak, 1 question(s) open"])
        # and behind it the file turns the rule on again
        assert (await _file(env.conn, ON))[0] is None and (await _rows(env))[w.tid][0] == "ask"
    _run(monkeypatch, body)


def test_behind_the_way_back_a_new_unplayed_match_goes_by_the_tie_rule(monkeypatch):
    async def body(env):
        w = await _world(env, policy="tiebreak")
        second = await _second(w)
        assert (await _file(env.conn, ON))[0] is None
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask"
        assert (await _file(env.conn, BACK))[0] is None
        await F.overdue(w, second, F.H)
        await _sweep(w)
        assert (await _m(w, second))["status"] == "double_forfeit"
        assert (await _m(w))["status"] == "noshow_ask" and (await _ask(w))["state"] == "asking"
    _run(monkeypatch, body)


def test_a_final_that_was_played_with_its_question_open_is_not_counted(monkeypatch):
    """The result ends the tournament. The tick reads running ones alone, so the question's own
    row stays 'asking' for good; no match waits, and rollback_483 does not refuse."""
    async def body(env):
        w = await F.finals(env)
        assert (await _file(env.conn, ON))[0] is None
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask"
        await _series_won(w, w.sid, "p")
        assert (await _m(w))["status"] == "completed" and (await _ask(w))["state"] == "asking"
        assert await env.conn.fetchval("SELECT status FROM tournaments WHERE id = $1", w.tid) == "completed"
        assert await _file(env.conn, BACK) == (
            None, ["rollback_524: 1 tournament(s) back to tiebreak, 0 question(s) open"])
    _run(monkeypatch, body)


def test_the_ten_minute_question_of_a_tournament_with_a_start_time_is_counted(monkeypatch):
    """rollback_483 refuses for it too."""
    async def body(env):
        w = await _world(env, kind="sync", policy="tiebreak", past=11 * F.MIN)
        await F.present(w, "p", "q")
        await _sweep(w)
        assert (await _m(w))["status"] == "noshow_ask"
        assert await _file(env.conn, BACK) == (
            None, ["rollback_524: 0 tournament(s) back to tiebreak, 1 question(s) open"])
    _run(monkeypatch, body)


def test_the_way_back_takes_the_last_one_too_when_it_is_over(monkeypatch):
    """The next tournament takes the rule of the last one over (tournaments.py); an older one's is nobody's."""
    async def body(env):
        old, last = await _tournament(env, "completed"), await _tournament(env, "completed")
        await env.conn.execute("UPDATE tournaments SET noshow_policy = 'ask'")
        await env.conn.execute("UPDATE tournaments SET created_at = NOW() - INTERVAL '40 days' WHERE id = $1", old)
        assert await _file(env.conn, BACK) == (
            None, ["rollback_524: 1 tournament(s) back to tiebreak, 0 question(s) open"])
        rows = await _rows(env)
        assert (rows[old][0], rows[last][0]) == ("ask", "tiebreak")
    _run(monkeypatch, body)
