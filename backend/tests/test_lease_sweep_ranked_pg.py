"""The minute sweep ends the 1v1 holds of a series that is over
(main.queue_cleanup_loop's statement on queue_leases), on PostgreSQL through
inv_pg (one case schema per case). The statement, and what the loop sends before
it in the same transaction, are read out of the loop's own source.

A 1v1 hold names its series. The report of the last game ends it; a series that
is swept, voided by an admin or invalidated later ends without one, and the
last of these leaves the series' status as it was.
  goes    the series is completed, abandoned, or invalidated with its status
          still active; both seats' holds, and no other player's;
  stays   the series is active; the hold is younger than 30 seconds; it names
          the pair's NEXT series while the last one is over; it names no series
          (the pair before its room); a series of another mode has the id;
  waits   for nobody: a hold that another transaction has locked is left for a
          later minute, however many pass, and the others go;
  kept    a hold that was taken anew while the sweep looked at the series it
          still saw as over: that sweep ends with a serialization error and
          deletes nothing, the next one sees the series run.
Six mutants."""
import ast
import asyncio
import inspect
import os
import sys
import textwrap

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from sqlalchemy import text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402

import inv_pg  # noqa: E402
import main  # noqa: E402
import test_leave_free_1_pg as lf  # noqa: E402

ENDS = {
    "completed": "status = 'completed', completed_at = NOW()",
    "abandoned": "status = 'abandoned', invalidated_at = NOW()",
    "invalidated": "invalidated_at = NOW()",
}


THE_ONE = "SELECT l.player_id FROM queue_leases l"


def _texts():
    """Every statement text of the sweep's own transaction, in order."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(main.queue_cleanup_loop)))
    found = []
    for block in ast.walk(tree):
        if isinstance(block, ast.AsyncWith):
            texts = [getattr(n.args[0], "value", None) for n in sorted(
                (n for n in ast.walk(block) if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "text"),
                key=lambda n: (n.lineno, n.col_offset))]
            if any(isinstance(t, str) and THE_ONE in t for t in texts):
                found.append(texts)
    assert len(found) == 1, len(found)
    assert THE_ONE in found[0][-1], "the DELETE is the last statement of its transaction"
    return found[0]


def statement():
    return _texts()[-1]


def before():
    """What the loop sends in front of the DELETE."""
    return _texts()[:-1]


async def sweep(env, sql, first=None):
    async with env.sm() as db:
        for one in before() if first is None else first:
            await db.execute(text(one))
        await db.execute(text(sql))
        await db.commit()


async def series(env, a, b, end=None):
    async with env.sm() as db:
        s = main.RankedSeries(player1_id=a.id, player2_id=b.id, status="active")
        db.add(s)
        await db.flush()
        sid = s.id
        await db.commit()
    if end:
        await env.conn.execute("UPDATE ranked_series SET %s WHERE id = $1" % ENDS[end], sid)
    return sid


async def hold(env, p, gid, age=31, mode="ranked"):
    await lf.lease(env, p, mode, gid)
    await env.conn.execute(
        "UPDATE queue_leases SET acquired_at = acquired_at - make_interval(secs => $2)"
        " WHERE player_id = $1", p.id, float(age))


async def group(env, p):
    r = await lf.lease_of(env, p)
    return None if r is None else (r["group_id"],)


async def sc_ends(env, sql):
    for end in ENDS:
        a, b, other = await env.players(3)
        sid = await series(env, a, b, end)
        going = await series(env, other, a)
        await hold(env, a, sid)
        await hold(env, b, sid)
        await hold(env, other, going)
        await sweep(env, sql)
        assert (await group(env, a), await group(env, b)) == (None, None), ("the hold goes", end)
        assert await group(env, other) == (going,), "a running series' hold stays"


async def sc_stays(env, sql):
    a, b, c = await env.players(3)
    over = await series(env, a, b, "completed")
    await hold(env, a, over, age=5)
    await hold(env, b, None, age=600)
    await sweep(env, sql)
    assert await group(env, a) == (over,), "a hold written just now stays"
    assert await group(env, b) == (None,), "a pair before its room stays"
    following = await series(env, a, b)
    for p in (a, b):
        await hold(env, p, following)
    # only the series table of the hold's own mode is asked
    await hold(env, c, over, mode="ffa")
    await sweep(env, sql)
    assert (await group(env, a), await group(env, b)) == ((following,),) * 2, "the next series' hold stays"
    assert await group(env, c) == (over,), "another mode's hold stays"


async def sc_waits_for_nobody(env, sql):
    a, b, _ = await env.players(3)
    over = await series(env, a, b, "completed")
    for p in (a, b):
        await hold(env, p, over)
    other = await env.side()
    busy = other.transaction()
    await busy.start()
    await other.execute("SELECT 1 FROM queue_leases WHERE player_id = $1 FOR UPDATE", a.id)
    try:
        for _minute in range(3):
            await sweep(env, sql, [*before(), "SET LOCAL lock_timeout = '2s'"])  # so that a sweep that waits ends here
    except DBAPIError as ex:
        raise AssertionError("the sweep waits for a hold in use: %s" % type(ex.orig).__name__) from ex
    finally:
        await busy.rollback()
    assert (await group(env, a), await group(env, b)) == ((over,), None), "the hold in use alone is left"
    await sweep(env, sql)
    assert await group(env, a) is None, "it goes with the first sweep that finds it free"


OVER = "x.id = l.group_id AND x.status <> 'active'"
GATE = 1225


async def sc_taken_anew(env, sql, first=None):
    """The sweep stops between its look at the series and its row lock: the
    series' condition gets an advisory lock that this case holds. Meanwhile the
    series runs again and its player's hold is taken anew."""
    a, b, c, d = await env.players(4)
    async with env.sm() as db:
        s = main.TeamSeries(t1a_id=a.id, t1b_id=b.id, t2a_id=c.id, t2b_id=d.id, status="abandoned")
        db.add(s)
        await db.flush()
        sid = s.id
        await db.commit()
    await hold(env, a, sid, mode="team")
    old = await env.conn.fetchval("SELECT generation FROM queue_leases WHERE player_id = $1", a.id)
    slow = sql.replace("FROM team_series x WHERE " + OVER, "FROM team_series x WHERE " + OVER
                       + " AND CAST(pg_advisory_xact_lock_shared(%d) AS text) IS NOT NULL" % GATE)
    assert slow != sql, "premise: the arm of the 2v2 series is there"
    gate = await env.side()
    await gate.execute("SELECT pg_advisory_lock($1)", GATE)
    running = asyncio.ensure_future(sweep(env, slow, first))
    try:
        assert await inv_pg.waiting_on(env, gate.get_server_pid()), "premise: the sweep has looked and waits"
        await env.conn.execute("UPDATE team_series SET status = 'active' WHERE id = $1", sid)
        async with env.sm() as db:
            assert await main._lease_acquire(db, a.id, "team", sid, main.LEASE_TTL_INGAME, _gate_held=True)
            await db.commit()
        new = await env.conn.fetchval("SELECT generation FROM queue_leases WHERE player_id = $1", a.id)
        assert new != old, "premise: the hold was taken anew"
    finally:
        await gate.execute("SELECT pg_advisory_unlock($1)", GATE)
        ended = (await asyncio.gather(running, return_exceptions=True))[0]
    assert ended is None or getattr(getattr(ended, "orig", None), "sqlstate", None) == "40001", repr(ended)
    left = await env.conn.fetchval("SELECT generation FROM queue_leases WHERE player_id = $1", a.id)
    assert left == new, "a hold taken anew stays"
    await sweep(env, sql, first)
    assert await group(env, a) == (sid,), "the next sweep sees the series run"
    await env.conn.execute("UPDATE team_series SET status = 'completed' WHERE id = $1", sid)
    await sweep(env, sql, first)
    assert await group(env, a) is None, "and ends the hold with the series"


def test_the_hold_of_a_series_that_is_over_goes(monkeypatch):
    inv_pg.case(monkeypatch, lambda env: sc_ends(env, statement()), prefix="lsr_goes")


def test_every_other_1v1_hold_stays(monkeypatch):
    inv_pg.case(monkeypatch, lambda env: sc_stays(env, statement()), prefix="lsr_stays")


def test_the_sweep_waits_for_no_other_transaction(monkeypatch):
    inv_pg.case(monkeypatch, lambda env: sc_waits_for_nobody(env, statement()), prefix="lsr_waits")


def test_a_hold_taken_anew_during_the_sweep_stays(monkeypatch):
    inv_pg.case(monkeypatch, lambda env: sc_taken_anew(env, statement()), prefix="lsr_anew")


def test_without_the_one_snapshot_the_new_hold_is_deleted(monkeypatch):
    """The sixth mutant: the DELETE alone, at the database's own isolation level."""
    async def body(env):
        with pytest.raises(AssertionError, match="a hold taken anew stays"):
            await sc_taken_anew(env, statement(), first=[])
        await sc_taken_anew(env, statement())                  # the control
    assert before() == ["SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"]
    inv_pg.case(monkeypatch, body, prefix="lsrm_snap")


# name: (scenario, the text of the statement, its replacement, the words of the failure)
MUTANTS = {
    "no arm": (sc_ends, "l.mode = 'ranked' AND", "FALSE AND", "the hold goes"),
    "status only": (sc_ends, " OR x.invalidated_at IS NOT NULL", "", "the hold goes"),
    "no grace": (sc_stays, "l.acquired_at < NOW() - INTERVAL '30 seconds'", "TRUE", "written just now stays"),
    "any series": (sc_ends, "FROM ranked_series x WHERE x.id = l.group_id AND (x.status",
                   "FROM ranked_series x WHERE (x.status", "a running series' hold stays"),
    "waits": (sc_waits_for_nobody, " FOR UPDATE SKIP LOCKED", "", "waits for a hold in use"),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_mutant_is_red(monkeypatch, name):
    scenario, old, new, words = MUTANTS[name]
    sql = statement()
    assert sql.count(old) == 1, ("the mutant's place", name)

    async def body(env):
        with pytest.raises(AssertionError, match=words):
            await scenario(env, sql.replace(old, new))
        await scenario(env, sql)                              # the control
    inv_pg.case(monkeypatch, body, prefix="lsrm_" + name[:5].replace(" ", "_"))
