"""Shared by the tests of the player cards' pictures: a function of the product
with one text changed, and the check that a named assertion goes red with it.
Not a test module."""
import inspect
import re
import textwrap

import pytest


def mutant(fn, old, new):
    """`fn` with `old` (which must stand exactly once in its source) replaced.
    It reads its module's globals as `fn` does, so what a test patches in the
    module is seen by both. Decorators are left out: a route is not registered
    a second time."""
    src = textwrap.dedent(inspect.getsource(fn))
    src = src[re.search(r"^(?:async )?def ", src, re.M).start():]
    assert src.count(old) == 1, ("MUTANT-TEXT", fn.__qualname__, src.count(old), old[:80])
    out = {}
    exec(compile(src.replace(old, new), "<mutant of %s>" % fn.__name__, "exec"), fn.__globals__, out)
    return out[fn.__name__]


def red(tag, call):
    """`call()` fails, and by the assertion whose first element is `tag`."""
    with pytest.raises(AssertionError) as ex:
        call()
    said = ex.value.args[0] if ex.value.args else ""
    said = said[0] if isinstance(said, tuple) else said
    assert str(said).split("\n")[0].strip("(',\" ").startswith(tag), ("WRONG-RED", tag, str(ex.value)[:300])
