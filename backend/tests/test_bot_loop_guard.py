"""One guard round every tasks.loop of the bot: a tick that raises ends, the
loop goes on.

discord.py 2.7.1 (ext/tasks, Loop._loop) ends a loop for good at the first
exception that is not a connection error. FakeLoop runs a body by that rule, so
each row can show the same loop dead without the guard."""

import ast
import asyncio
import inspect
from types import SimpleNamespace

import pytest

import bot_restart_rig as B
import discord_collection_harness as H

TREE = ast.parse(H.bot_source())


class FakeLoop:
    """tasks.Loop's body rule: `coro` is read at every tick; an exception ends
    the loop."""

    def __init__(self, coro):
        self.coro, self.ticks, self.dead = coro, 0, None

    def run(self, ticks):
        for _ in range(ticks):
            if self.dead is not None:
                return self
            self.ticks += 1
            try:
                H.run(self.coro())
            except Exception as ex:
                self.dead = ex
        return self


def rig(funcs=(), assigns=(), api=None, **extra):
    return B.bot_process(B.Bot([]), api, None, funcs={"_guarded_tick", "_guard_loops", *funcs},
                         assigns={"_loop_failures", *assigns},
                         extra={"tasks": SimpleNamespace(Loop=FakeLoop), **extra})


def failing(times):
    """A body that raises on its first `times` ticks; (body, ticks that ran to
    their end)."""
    state = {"left": times, "done": 0}

    async def poll_something():
        if state["left"]:
            state["left"] -= 1
            raise KeyError("two\nlines " + "x" * 500)
        state["done"] += 1
    return poll_something, state


def test_a_tick_that_raises_ends_and_the_loop_goes_on():
    body, state = failing(3)
    alone = FakeLoop(body).run(5)
    assert isinstance(alone.dead, KeyError) and alone.ticks == 1        # the library's rule
    body, state = failing(3)
    r, loop = rig(), FakeLoop(body)
    assert r.ns["_guard_loops"]({"poll_something": loop, "other": body}) == ["poll_something"]
    loop.run(5)
    assert loop.dead is None and loop.ticks == 5 and state["done"] == 2
    lines = [ln for ln in r.logs if ln.startswith("[LOOP] poll_something: tick ended by KeyError: ")]
    assert len(lines) == 3 and all("\n" not in ln and len(ln) < 400 for ln in lines)
    assert [f"error {n} since the start" in ln for n, ln in enumerate(lines, 1)] == [True] * 3


def test_a_body_that_does_not_raise_is_left_as_it_is():
    r, seen = rig(), []

    async def body(*a, **k):
        seen.append((a, k))
        return "answer"
    guarded = r.ns["_guarded_tick"](body)
    assert inspect.iscoroutinefunction(guarded) and guarded.__name__ == "body"
    assert H.run(guarded(1, b=2)) == "answer" and seen == [((1,), {"b": 2})] and r.logs == []


@pytest.mark.parametrize("stop", [asyncio.CancelledError, B.Killed])
def test_a_cancel_and_a_stop_pass_through(stop):
    async def body():
        raise stop()
    with pytest.raises(stop):
        H.run(rig().ns["_guarded_tick"](body)())


def test_a_loop_is_guarded_once():
    body, _ = failing(1)
    r, loop = rig(), FakeLoop(body)
    for _ in range(2):
        r.ns["_guard_loops"]({"a": loop, "the same loop": loop})
    loop.run(1)
    assert loop.coro.__wrapped__ is body and len([ln for ln in r.logs if "[LOOP]" in ln]) == 1


def test_one_of_the_bots_own_loops_lives_through_an_answer_it_does_not_know():
    """poll_channel_posts reads the rows' ids before its own guards begin."""
    answers = []

    async def api(call):
        assert call.path.startswith("/internal/channel-posts/pending")
        return H.Reply(200, json=answers.pop(0))

    def process():
        answers[:] = [{"posts": [5]}, {"posts": []}, {"posts": []}]
        return rig(funcs={"api_get", "poll_channel_posts"}, api=api)
    alone = FakeLoop(process().ns["poll_channel_posts"]).run(3)
    assert isinstance(alone.dead, AttributeError) and len(answers) == 2
    r = process()
    loop = FakeLoop(r.ns["poll_channel_posts"])
    r.ns["_guard_loops"]({"poll_channel_posts": loop})
    loop.run(3)
    assert loop.dead is None and answers == []


# -- every loop is reached ------------------------------------------------------------

def _is_loop(dec):
    return isinstance(dec, ast.Call) and ast.unparse(dec.func) == "tasks.loop"


def test_every_loop_is_a_name_of_the_module_and_the_guard_goes_on_before_the_bot_runs():
    """_guard_loops looks at the module's names: a loop inside a function or a
    class would be missed, so there is none."""
    every = [n.name for n in ast.walk(TREE) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
             and any(_is_loop(d) for d in n.decorator_list)]
    top = [n.name for n in TREE.body if isinstance(n, ast.AsyncFunctionDef)
           and any(_is_loop(d) for d in n.decorator_list)]
    assert len(top) >= 30 and sorted(every) == sorted(top) and len(set(top)) == len(top)
    assert sum(1 for n in ast.walk(TREE) if _is_loop(n)) == len(top)
    main = TREE.body[-1]
    assert isinstance(main, ast.If) and ast.unparse(main.test) == "__name__ == '__main__'"
    calls = [ast.unparse(c) for stmt in main.body for c in ast.walk(stmt) if isinstance(c, ast.Call)]
    guard = [i for i, c in enumerate(calls) if c == "_guard_loops(globals())"]
    run = [i for i, c in enumerate(calls) if c.startswith("bot.run(")]
    assert len(guard) == 1 and len(run) == 1 and guard[0] < run[0]


def test_what_runs_before_a_loop_only_waits():
    """A before_loop is outside the guard: one that asked the api and raised
    would end the loop before its first tick."""
    before = [n for n in TREE.body if isinstance(n, ast.AsyncFunctionDef)
              and any(ast.unparse(d).endswith(".before_loop") for d in n.decorator_list)]
    assert len(before) >= 10
    assert {n.name: [ast.unparse(s) for s in n.body] for n in before} == {
        n.name: ["await bot.wait_until_ready()"] for n in before}
