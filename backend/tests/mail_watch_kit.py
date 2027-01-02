"""Shared pieces of the mail, bug-report and watching tests (no test of its own).

`mutant` compiles one function again with exactly one rule taken out and sets it on its module for the rest of the case, so
the mutant runs in the module's own globals and every stand-in still applies. Each old text must stand once.
`red` runs a scene that must fail with one named tag, so a mutant that breaks something else is not counted as seen.
`loop_turns_during` says whether the event loop had a turn while a reader ran."""
import asyncio
import inspect
import textwrap
import threading

import pytest


def mutated_source(fn, pairs):
    src = textwrap.dedent(inspect.getsource(fn))
    lines = src.splitlines(True)
    while lines and not lines[0].startswith(("def ", "async def ", "class ")):
        lines.pop(0)
    src = "".join(lines)
    for old, new in pairs:
        assert src.count(old) == 1, (fn.__name__, src.count(old), old)
        src = src.replace(old, new)
    return src


def mutant(mp, module, name, pairs):
    """`module.name` with each (old, new) applied, set on the module until `mp` is undone."""
    fn = getattr(module, name)
    ns = {}
    exec(compile(mutated_source(fn, pairs), "<mutant of %s>" % name, "exec"), module.__dict__, ns)
    mp.setattr(module, name, ns[name])
    return ns[name]


def red(tag):
    """The scene inside must fail on the assertion whose first element is `tag`."""
    return pytest.raises(AssertionError, match=r"^\(?['\"]%s\b" % tag)


LOOP_WAIT_S = 2.0


async def loop_turns_during(mp, module, name, start):
    """`await start()` while `module.name` waits, once it is called, for another task of the same event loop: (the answer, [did
    that task get its turn, per call]). A reader that runs on the loop itself waits in vain for LOOP_WAIT_S and says False."""
    entered, turn, seen, real = threading.Event(), threading.Event(), [], getattr(module, name)

    def held(*a, **kw):
        entered.set()
        seen.append(turn.wait(LOOP_WAIT_S))
        return real(*a, **kw)

    async def another_request():
        while not entered.is_set():
            await asyncio.sleep(0.005)
        turn.set()
    mp.setattr(module, name, held)
    task = asyncio.ensure_future(another_request())
    try:
        return await start(), seen
    finally:
        task.cancel()
        mp.setattr(module, name, real)
