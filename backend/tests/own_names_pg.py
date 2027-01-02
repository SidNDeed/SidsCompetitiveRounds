"""What the two OWN-NAMES suites of match reports share. No test in here.

They run on test_title_ladder_hooks_live's case (the schema built from the
migrations, the real handlers, no HMAC secret, the session check stood in for)
and take their mutants from shop_pg's `remade`. All ids are invented.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from sqlalchemy import text  # noqa: E402

import main  # noqa: E402,F401
import test_title_ladder_hooks_live as live  # noqa: E402


async def do(sm, sql, **binds):
    async with sm() as db:
        await db.execute(text(sql), binds)
        await db.commit()


async def row(sm, sid):
    """(display_name, last_seen) as another connection reads it, or None."""
    async with sm() as db:
        r = (await db.execute(text("SELECT display_name, last_seen FROM players WHERE steam_id = :s"),
                              {"s": sid})).first()
    return None if r is None else tuple(r)


async def long_ago(sm):
    """Nobody was here for nine days."""
    await do(sm, "UPDATE players SET last_seen = now() - interval '9 days'")


async def unnamed(sm, sid):
    """A row whose first contact carried no name: it holds the id."""
    await do(sm, "UPDATE players SET display_name = steam_id WHERE steam_id = :s", s=sid)


async def recorded(sm, fn, report):
    """The report's answer; it must have been recorded."""
    answer, exc, lines = await live._submit(sm, fn, report)
    assert exc is None, ("the report is recorded", repr(exc), lines[-3:])
    return answer


def played(body):
    """Runs `body(sm)` in a case of its own with the ladder suite's four players."""
    live._require_live_pg()

    async def go():
        async with live._case() as (_schema, sm):
            ids = await live._seed(sm, wear={}, plain=(live.P1, live.P2, live.P3, live.P4))
            await long_ago(sm)
            await body(sm, ids)
    live._run(go())


def red_at(body, tag):
    """`body` fails, and first at the assertion that carries `tag`."""
    try:
        played(body)
    except AssertionError as e:
        assert repr(tag) in str(e)[:300], ("another assertion", str(e)[:600])
        return
    raise AssertionError(("the mutant is green", tag))
