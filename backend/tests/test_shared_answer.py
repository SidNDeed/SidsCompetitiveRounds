"""One answer kept for every caller (main._shared_answer, CARDS-HELD).

No database here: the session factory is a stand-in that records what is asked
and how many sessions are open, and the clock is a number the test moves. What
the read-only transaction does on a real server is in test_cards_page_pg.py.
"""
import ast
import asyncio
import inspect
import os
import sys
import textwrap

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import database  # noqa: E402
import main  # noqa: E402

MINUTE = 60.0


class _World:
    """The clock, the sessions, and a work that counts its runs, waits at a
    gate and fails when told to."""

    def __init__(self):
        self.now, self.open, self.most_open = 1000.0, 0, 0
        self.said, self.runs, self.fail = [], [], False
        self.gate = None

    def session(self):
        world = self

        class Session:
            async def __aenter__(self):
                world.open += 1
                world.most_open = max(world.most_open, world.open)
                return self

            async def __aexit__(self, *exc):
                world.open -= 1

            async def execute(self, statement, *args):
                world.said.append(str(statement))
        return Session()

    def work(self, key="k"):
        async def run(db):
            self.runs.append(key)
            n = len(self.runs)
            await self.gate.wait()
            if self.fail:
                raise ValueError("planned fault\nsecond line")
            return f"{key} {n}"
        return run

    def ask(self, key="k"):
        return main._shared_answer(key, self.work(key))


@pytest.fixture
def world(monkeypatch):
    w = _World()
    for name in ("_shared_kept", "_shared_failed", "_shared_tasks"):
        monkeypatch.setattr(main, name, {})
    monkeypatch.setattr(main, "_shared_turn", asyncio.Lock())
    monkeypatch.setattr(main, "_shared_clock", lambda: w.now)
    monkeypatch.setattr(database, "async_session", w.session)
    return w


async def _settle():
    for _ in range(30):
        await asyncio.sleep(0)


def _drive(world, body, gate_open=True):
    async def go():
        world.gate = asyncio.Event()
        if gate_open:
            world.gate.set()
        return await asyncio.wait_for(body(), 10)
    return asyncio.run(go())


async def _at_once(coro):
    """The answer of a caller who must not wait: a second is generous."""
    return await asyncio.wait_for(coro, 1)


def test_two_who_ask_with_nothing_kept_share_one_work(world):
    async def body():
        a, b = asyncio.create_task(world.ask()), asyncio.create_task(world.ask())
        await _settle()
        assert not a.done() and not b.done()
        world.gate.set()
        assert await asyncio.gather(a, b) == ["k 1", "k 1"]
        assert world.runs == ["k"], "the work ran once for each caller"
    _drive(world, body, gate_open=False)


def test_a_young_answer_is_given_and_nothing_starts(world):
    async def body():
        assert await world.ask() == "k 1"
        world.now += 10 * MINUTE - 1
        assert await _at_once(world.ask()) == "k 1"
        await _settle()
        assert world.runs == ["k"] and main._shared_tasks == {}
    _drive(world, body)


def test_an_older_answer_is_given_at_once_and_one_renewal_runs_behind_it(world):
    async def body():
        assert await world.ask() == "k 1"
        world.now += 11 * MINUTE
        world.gate.clear()
        assert await _at_once(world.ask()) == "k 1"
        await _settle()
        assert world.runs == ["k", "k"], "no renewal started"
        assert await _at_once(world.ask()) == "k 1"
        await _settle()
        assert world.runs == ["k", "k"], "a second renewal started beside the first"
        world.gate.set()
        await _settle()
        assert await _at_once(world.ask()) == "k 2"
        await _settle()
        assert world.runs == ["k", "k"], "the renewed answer is not young"
    _drive(world, body)


def test_an_answer_of_a_day_is_not_given_any_more(world):
    async def body():
        assert await world.ask() == "k 1"
        world.now += 24 * 60 * MINUTE
        world.gate.clear()
        late = asyncio.create_task(world.ask())
        await _settle()
        assert not late.done(), "an answer of 24 hours was given"
        world.gate.set()
        assert await late == "k 2"
    _drive(world, body)


def test_a_shorter_bound_holds_for_the_call_that_names_it_and_for_no_other(world):
    async def body():
        def short():
            return main._shared_answer("b", world.work("b"), 30.0 * MINUTE)
        assert await world.ask("a") == "a 1"
        assert await short() == "b 2"
        world.now += 30 * MINUTE - 1
        world.gate.clear()
        assert await _at_once(short()) == "b 2", "an answer below the bound was not given"
        world.now += 1
        late = asyncio.create_task(short())
        await _settle()
        assert not late.done(), "an answer as old as its bound was given"
        assert await _at_once(world.ask("a")) == "a 1", "the bound reached another key"
        world.gate.set()
        assert await late == "b 3"
        await _settle()
    _drive(world, body)


def test_a_renewal_that_fails_leaves_the_answer_and_is_tried_again_after_a_minute(world, capsys):
    async def body():
        assert await world.ask() == "k 1"
        world.now += 11 * MINUTE
        world.fail = True
        assert await _at_once(world.ask()) == "k 1"
        await _settle()
        assert world.runs == ["k", "k"]
        lines = [ln for ln in capsys.readouterr().out.splitlines() if ln]
        assert lines == ["[SHARED] k: not worked out: ValueError: planned fault"], lines
        world.now += 59
        assert await _at_once(world.ask()) == "k 1"
        await _settle()
        assert world.runs == ["k", "k"], "tried again within the minute"
        world.now += 1
        world.fail = False
        assert await _at_once(world.ask()) == "k 1"
        await _settle()
        assert world.runs == ["k", "k", "k"], "not tried again after the minute"
        assert await _at_once(world.ask()) == "k 3"
        assert main._shared_failed == {}
    _drive(world, body)


def test_an_answer_too_old_is_worked_out_once_a_minute_while_that_fails(world):
    """The renewal fails one second before the answer is too old: no caller of the next minute starts another."""
    async def refused(left):
        with pytest.raises(main.HTTPException) as no:
            await _at_once(world.ask())
        await _settle()
        assert (no.value.status_code, no.value.detail, no.value.headers) == (
            503, {"error": "answer_not_ready", "retry_after": left}, {"Retry-After": str(left)}), no.value

    async def body():
        assert await world.ask() == "k 1"
        world.now += 24 * 60 * MINUTE - 1
        world.fail = True
        assert await _at_once(world.ask()) == "k 1"
        await _settle()
        world.now += 1
        await refused(59)
        world.now += 58
        await refused(1)
        assert world.runs == ["k", "k"], "a caller started the work again within the minute"
        world.now += 1
        with pytest.raises(ValueError):
            await world.ask()
        await _settle()
        await refused(60)
        assert world.runs == ["k", "k", "k"]
        world.now += MINUTE
        world.fail = False
        assert await world.ask() == "k 4"
        assert main._shared_failed == {}
    _drive(world, body)


def test_with_nothing_kept_a_failure_reaches_all_who_wait_and_the_next_one_tries_at_once(world):
    async def body():
        world.fail = True
        a, b = asyncio.create_task(world.ask()), asyncio.create_task(world.ask())
        await _settle()
        world.gate.set()
        got = await asyncio.gather(a, b, return_exceptions=True)
        assert [type(x) for x in got] == [ValueError, ValueError], got
        assert world.runs == ["k"]
        world.fail = False
        assert await world.ask() == "k 2"
    _drive(world, body, gate_open=False)


def test_a_caller_right_behind_the_last_step_of_a_failed_work_finds_its_failure(world):
    """The next caller's turn comes when the work has just ended and before asyncio has
    called anything for a task that has ended. Red before the change: it was given the
    ended task and with it the work's own error, both times."""
    late = []

    async def fails(db):
        world.runs.append("fails")
        late.append(asyncio.create_task(world.ask()))       # stands in the loop before the task's callbacks
        raise ValueError("planned fault")

    async def body():
        with pytest.raises(ValueError):
            await main._shared_answer("k", fails)
        assert await _at_once(late[0]) == "k 2", "nothing is kept: the next one tries at once"
        world.now += 24 * 60 * MINUTE
        with pytest.raises(ValueError):
            await main._shared_answer("k", fails)
        with pytest.raises(main.HTTPException) as no:
            await _at_once(late[1])
        assert (no.value.status_code, no.value.headers) == (503, {"Retry-After": "60"}), no.value
        await _settle()
        assert world.runs == ["fails", "k", "fails"] and main._shared_tasks == {}
    _drive(world, body)


def test_a_work_ended_before_its_first_step_leaves_no_place_taken(world):
    """control: such a work runs nothing of its own, so the callback frees its place."""
    async def body():
        asker = asyncio.create_task(world.ask())
        await asyncio.sleep(0)
        assert world.runs == []
        main._shared_tasks["k"].cancel()
        await _settle()
        assert main._shared_tasks == {} and main._shared_failed == {}
        assert [type(x) for x in await asyncio.gather(asker, return_exceptions=True)] == [asyncio.CancelledError]
        assert await _at_once(world.ask()) == "k 1"
    _drive(world, body)


def test_the_first_caller_goes_away_and_the_next_still_gets_the_answer(world):
    async def body():
        first = asyncio.create_task(world.ask())
        await _settle()
        second = asyncio.create_task(world.ask())
        await _settle()
        first.cancel()
        await _settle()
        assert first.cancelled()
        world.gate.set()
        assert (await asyncio.gather(second, return_exceptions=True)) == ["k 1"]
        assert world.runs == ["k"]
    _drive(world, body, gate_open=False)


def test_one_work_at_a_time_over_all_keys_and_who_waits_holds_no_session(world):
    async def body():
        a, b = asyncio.create_task(world.ask("a")), asyncio.create_task(world.ask("b"))
        await _settle()
        assert world.runs == ["a"] and world.open == 1
        world.gate.set()
        assert await asyncio.gather(a, b) == ["a 1", "b 2"]
        assert world.most_open == 1 and world.open == 0
    _drive(world, body, gate_open=False)


def test_the_age_counts_from_the_begin_of_the_work(world):
    async def body():
        a = asyncio.create_task(world.ask())
        await _settle()
        world.now += 5 * MINUTE          # the work takes five minutes
        world.gate.set()
        assert await a == "k 1"
        world.now += 6 * MINUTE          # six since it ended, eleven since it began
        await _at_once(world.ask())
        await _settle()
        assert world.runs == ["k", "k"]
    _drive(world, body, gate_open=False)


def test_the_transaction_is_read_only_and_limited_before_the_work_asks_anything(world):
    async def body():
        await world.ask()
        assert world.said == ["SET TRANSACTION READ ONLY", "SET LOCAL statement_timeout = '30s'"]
    _drive(world, body)


def test_the_end_of_the_process_ends_the_work_under_way(world):
    """lifespan's own `finally`, run as it stands with no other task."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(main.lifespan)))
    ends = [n for n in tree.body[0].body if isinstance(n, ast.Try)]
    assert len(ends) == 1 and ends[0].finalbody
    args = ast.arguments(posonlyargs=[], args=[ast.arg(arg="tasks")], kwonlyargs=[], kw_defaults=[], defaults=[])
    probe = ast.Module(body=[ast.AsyncFunctionDef(
        name="_probe", args=args, body=ends[0].finalbody, decorator_list=[], returns=None, type_params=[])],
        type_ignores=[])
    ns = {"asyncio": asyncio, "_shared_tasks": main._shared_tasks}
    exec(compile(ast.fix_missing_locations(probe), "<lifespan end>", "exec"), ns)

    async def body():
        asker = asyncio.create_task(world.ask())
        await _settle()
        work = main._shared_tasks["k"]
        assert world.open == 1
        await ns["_probe"]([])
        assert work.cancelled(), "the work outlives the process's end"
        assert world.open == 0, "its session was not closed"
        await asyncio.gather(asker, return_exceptions=True)
    _drive(world, body, gate_open=False)
