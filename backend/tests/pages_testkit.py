"""What the test_pages_*_pg.py files share: a case of inv_pg, the statements a
call sends, the answer as its JSON text, and rows put into a table.

A page's old function is compared, not remembered: each test file keeps the
code of the function as it stood before the page asked one question for all
its rows (comments and docstrings left out), and `old` runs it with main's own
names of this moment, so a seam a test replaces in main holds for both.
"""
import asyncio
import contextlib
import json

from fastapi.encoders import jsonable_encoder
from sqlalchemy import event

import inv_pg
import main
import test_title_ladder_hooks_live as lh

# Both sides of every comparison open the same savepoints; they are not counted.
SAVEPOINT_WORDS = ("SAVEPOINT ", "RELEASE SAVEPOINT ", "ROLLBACK TO SAVEPOINT ")


# What main keeps by time and reads again inside the call that finds it old: the
# rank colours (300 s) and the podiums (60 s, asked only where a row of the
# answer wears such a title).
TIMED = ("_rank_colors_cache", "_podium_cache", "_podium_2v2_cache", "_podium_ffa_cache", "_ovt_podium_cache")


def case(monkeypatch, body):
    """`body(env)` on an empty case of inv_pg, the rank colours read before it:
    that cache asks its one question at most every five minutes, so whether a
    counted call held it would depend on the case before."""
    async def warmed(env):
        for name in TIMED:
            monkeypatch.setattr(main, name, dict(getattr(main, name)))
        main._rank_colors_invalidate()
        async with env.sm() as db:
            await main._rank_colors(db)
        assert main._rank_colors_cache["ok"], "the colour read of the case failed"
        await body(env)
    inv_pg.case(monkeypatch, warmed, prefix="pages")


def all_due():
    """Each state of TIMED counts as never read."""
    for name in TIMED:
        getattr(main, name)["ok"] = False
    main._rank_colors_invalidate()


async def held(env, fn, *args, **kwargs):
    """The hold before a counted call, lesson 1395: every known state is made
    due, then one whole call of the same shape that nobody counts reads it. It
    walks the route's own path, so a state a later change adds there is fresh
    too. What is left open: more than a minute (podiums) or five (colours)
    between this call and the end of the counted one."""
    all_due()
    async with env.sm() as db:
        await fn(*args, db=db, **kwargs)


async def only_the_colours_fall_due(env, fn, *args, **kwargs):
    """The control of `held`: without it the same call sends the colour read
    besides, and nothing else (savepoint words are in no count)."""
    await held(env, fn, *args, **kwargs)
    _, fresh = await ask(env, fn, *args, **kwargs)
    all_due()
    _, due = await ask(env, fn, *args, **kwargs)
    colours = [s for s in due if "FROM rank_role_colors" in s]
    assert len(colours) == 1 and [s for s in due if s not in colours] == fresh, (fresh, due)


def old(source):
    """The names of `source` run in a copy of main's own: {name: object}."""
    names = dict(vars(main))
    exec(compile(source, "<old>", "exec"), names)
    return names


@contextlib.contextmanager
def statements(env):
    """The statements the block sends through the case's engine, in order,
    savepoint words left out."""
    seen = []

    def note(conn, cursor, statement, parameters, context, executemany):
        if not statement.lstrip().upper().startswith(SAVEPOINT_WORDS):
            seen.append(" ".join(statement.split()))
    event.listen(env.engine.sync_engine, "before_cursor_execute", note)
    try:
        yield seen
    finally:
        event.remove(env.engine.sync_engine, "before_cursor_execute", note)


async def ask(env, fn, *args, **kwargs):
    """`fn(*args, **kwargs, db=)` in a session of its own: (answer, statements).
    The answer is what a client reads: through JSON and back."""
    with statements(env) as seen:
        async with env.sm() as db:
            out = await fn(*args, db=db, **kwargs)
    return json.loads(json.dumps(jsonable_encoder(out))), seen


async def stretches(env, name, call):
    """The calls of main's `name` while `call()` ran, counted from the end of
    the last statement before the last of them, and cut where another task of
    the loop had a turn: [0, 2, 1] is a turn before the first call, two calls,
    a turn, one call; [2, 1] is the same without the first turn."""
    seen, real = [], getattr(main, name)

    def counted(*args, **kwargs):
        seen.append("call")
        return real(*args, **kwargs)

    def answered(*_args):
        seen.append("statement")

    async def other():
        while True:
            if seen[-1:] != ["turn"]:
                seen.append("turn")
            await asyncio.sleep(0)
    event.listen(env.engine.sync_engine, "after_cursor_execute", answered)
    try:
        with env.mp.context() as patch:
            patch.setattr(main, name, counted)
            task = asyncio.create_task(other())
            try:
                await call()
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
    finally:
        event.remove(env.engine.sync_engine, "after_cursor_execute", answered)
    counts = [0]
    while seen and seen[-1] != "call":
        seen.pop()
    for what in seen:
        if what == "statement":
            counts = [0]
        elif what == "turn":
            counts.append(0)
        else:
            counts[-1] += 1
    return counts


def runs(rows, tie):
    """`rows` cut where `tie(row)` changes: [(tie, the rows' texts, sorted)].
    Two pages with equal runs have the same rows in the same order, rows with
    equal times compared as a set. The texts keep the order of the keys."""
    out = []
    for row in rows:
        k = tie(row)
        if not out or out[-1][0] != k:
            out.append((k, []))
        out[-1][1].append(json.dumps(row))
    return [(k, sorted(v)) for k, v in out]


async def put(env, table, *rows):
    """The rows (dicts) into `table`, a plain value for each other NOT NULL
    column without a default (lh._insert: a None in a dict becomes NOW(), so
    leave a column out for NULL); the stored rows."""
    async with env.sm() as db:
        got = [await lh._insert(db, table, row) for row in rows]
        await db.commit()
    return got


async def delete_player(env, p):
    """The player's row as an account deletion leaves it for a list to show."""
    await env.conn.execute(
        "UPDATE players SET deleted_at = NOW(), display_name = '[Deleted User]' WHERE id = $1", p.id)
