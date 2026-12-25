"""A 2v2 or 1v2 leave frees the place of ITS OWN mode, and no other.

A player holds one place (one lease row, whatever its mode). The leave routes
free it first, in a transaction of their own (main._lease_release_by_steam).
A leave that names no series used to delete the row in whatever mode it stood,
so a late or retried 2v2 or 1v2 leave took the place the player had since taken
in another mode. Now each route names its mode to the release. Every database
case runs the real routes of main.py on a case schema (inv_pg, through
test_leave_free_1_pg's case).

  1  OWN MODE: a series' place and a hosted lobby's place go, by a leave that
     names the series and by one that names none; another player's stays.
  2  ANOTHER MODE: a 1v1 place (with and without a group), an FFA lobby and a
     lobby of the other team mode are kept whole, row for row: by a leave that
     names nothing, one that names an old series, and one that names the very id
     the place carries; with and without a leftover search row of the leave's mode.
  3  THE SERIES FENCE as before: a place of the same mode in another series is
     kept when the leave names the old one.
  4  A ROW WITHOUT A PLACE: 200, the row goes, nothing else moves.
  5  A PLACE WITHOUT A ROW: the route's early answer keeps the release.
  6  TWICE: the repeat answers 200 and moves nothing, also when the player has
     taken a place in another mode in between.
  7  ITS OWN COMMIT: the route's next step fails, the place stays free.
  8  STATIC: one statement, one commit, no lock; the mode each caller names.
  9  MUTANTS: each rule taken out, red at its named assertion; the control green.

CF_TEST_PG_DSN names the lane database; unset and not waived, every database
case FAILS (cf_pg.require_live_pg). Steam ids are inv_pg's invented ones.
"""

import ast
import inspect
import os
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import test_leave_free_1_pg as lf  # noqa: E402
import test_match_hold_pg as hold_test  # noqa: E402
import main  # noqa: E402
from inv_pg import Req  # noqa: E402

MAIN_PY = os.path.join(HERE, "..", "api", "main.py")
QUEUE = {"team": "team_queue", "ovt": "ovt_queue", "ffa": "ffa_queue", "ranked": "ranked_queue"}

GONE = "his place in the leave's own mode stayed"
STRANGER = "another player's place went"
KEPT = "the place he took in another mode went"
SAME_ID = "the place in another mode went by the id it carries"
FENCE = "the place in a newer series went with a leave that names the old one"
ROW_STAYED = "the queue row without a place stayed"
NO_ROW = "the place without a queue row stayed"
REPEAT = "the repeat of a leave"
COMMIT = "the release went back with the route's next step"


# == the calls and the places (all four modes: test_leave_own_mode_more_pg.py runs
# the 1v1 and the FFA leave through the same scenarios) ========================

def leave(mode, p, named=None):
    """One leave of `mode` by `p`; `named` is the series (or lobby) it names."""
    named = None if named is None else str(named)
    if mode == "team":
        return lambda db: main.team_queue_leave(Req(p.sid), steam_id=p.sid,
                                                expected_series_id=named, db=db)
    if mode == "ovt":
        return lambda db: main.ovt_queue_leave(Req(p.sid), steam_id=p.sid, cause="",
                                               expected_series_id=named, db=db)
    if mode == "ffa":
        return lambda db: main.ffa_queue_leave(Req(p.sid), steam_id=p.sid, expected_lobby_id=named,
                                               cause="", label="", db=db)
    assert mode == "ranked" and named is None, (mode, named)
    return lambda db: main.queue_leave(Req(p.sid), steam_id=p.sid, db=db)


async def place(env, p):
    """`p`'s place, the whole row as text; None when he holds none."""
    return await env.conn.fetchval(
        "SELECT CAST(l AS text) FROM queue_leases l WHERE player_id = $1", p.id)


async def search_row(env, mode, p):
    """A search row of `mode`: a row, and no place (searching takes none)."""
    if mode in ("team", "ovt"):
        await hold_test.queue_row(env.conn, mode, p.id, p.sid, "rjs1")
    elif mode == "ffa":
        await env.conn.execute(
            "INSERT INTO ffa_queue (player_id, steam_id, display_name, status, joined_at, last_polled)"
            " VALUES ($1, $2, 'q', 'searching', NOW(), NOW())", p.id, p.sid)
    else:
        await env.conn.execute(
            "INSERT INTO ranked_queue (player_id, steam_id, display_name, rating, rating_deviation,"
            " ranked_only, status, ready, joined_at, last_polled)"
            " VALUES ($1, $2, 'q', 1500, 350, false, 'searching', false, NOW(), NOW())", p.id, p.sid)


async def own_place(env, mode, kind):
    """A player with a place of `mode`: (the player, the id it carries)."""
    if kind == "a hosted lobby" or mode == "ffa":
        p = await env.player()
        return p, await env.create(mode, p)
    if mode == "ranked":
        p = await env.player()
        gid = uuid.uuid4() if kind == "a series" else None
        await lf.lease(env, p, "ranked", gid)
        return p, gid
    g = await (lf.team_series(env) if mode == "team" else lf.ovt_series(env))
    for p in g.ps:
        await lf.lease(env, p, mode, g.sid)
    return g.ps[0], g.sid


async def other_place(env, p, other):
    """`p` takes a place in another mode; the id it carries. The lobbies are
    made by their real routes, so the row holds the mode word they write."""
    if other == "a 1v1 before its series":
        await lf.lease(env, p, "ranked", None)
        return None
    if other == "a 1v1 series":
        gid = uuid.uuid4()
        await lf.lease(env, p, "ranked", gid)
        return gid
    return await env.create(other, p)


def others_of(mode):
    ranked = () if mode == "ranked" else ("a 1v1 before its series", "a 1v1 series")
    return ranked + tuple(m for m in ("ffa", "team", "ovt") if m != mode)


# == the scenarios =============================================================

async def sc_own_freed(env, mode, kind, named):
    p, gid = await own_place(env, mode, kind)
    stranger, _ = await own_place(env, mode, kind)
    before = await place(env, stranger)
    assert before is not None and await place(env, p) is not None, "the case holds no places"
    await env.ok(leave(mode, p, gid if named else None))
    assert await place(env, p) is None, (GONE, mode, kind, named)
    assert await place(env, stranger) == before, (STRANGER, mode, kind, named)


async def sc_other_kept(env, mode, other, named, row):
    """`named`: None, 'an old series' of the leave's mode, or 'its own id', the
    id the other mode's place carries (made up: it shows that the mode is asked
    for itself, beside the series)."""
    p = await env.player()
    gid = await other_place(env, p, other)
    before = await place(env, p)
    queue = QUEUE.get(other)
    row_before = await lf.queue_of(env, p, queue) if queue else None
    assert before is not None and (queue is None or row_before is not None), "the case holds no place"
    if row:
        await search_row(env, mode, p)
    name = {None: None, "an old series": uuid.uuid4(), "its own id": gid}[named]
    await env.ok(leave(mode, p, name))
    said = SAME_ID if named == "its own id" else KEPT
    assert await place(env, p) == before, (said, mode, other, named, row)
    if queue:
        assert await lf.queue_of(env, p, queue) == row_before, ("its queue row moved", mode, other)
    if row and name is None:
        assert await lf.queue_of(env, p, QUEUE[mode]) is None, (ROW_STAYED, mode, other)


async def sc_fence(env, mode):
    old = await (lf.team_series(env, queue=False) if mode == "team" else lf.ovt_series(env, queue=False))
    me = old.ps[0]
    new = await (lf.team_series(env, [me] + await env.players(3)) if mode == "team"
                 else lf.ovt_series(env, [me] + await env.players(2)))
    await lf.lease(env, me, mode, new.sid)
    before = await place(env, me)
    await env.ok(leave(mode, me, old.sid))
    assert await place(env, me) == before, (FENCE, mode)
    await env.ok(leave(mode, me, new.sid))
    assert await place(env, me) is None, (GONE, mode, "the newer series, named")


async def sc_row_without_place(env, mode):
    p, stranger = await env.players(2)
    await search_row(env, mode, p)
    await search_row(env, mode, stranger)
    kept = await lf.queue_of(env, stranger, QUEUE[mode])
    world = await lf.state(env)
    await env.ok(leave(mode, p))
    assert await lf.queue_of(env, p, QUEUE[mode]) is None, (ROW_STAYED, mode)
    assert await lf.queue_of(env, stranger, QUEUE[mode]) == kept, ("another player's row moved", mode)
    after = await lf.state(env)
    world.pop(QUEUE[mode], None)
    after.pop(QUEUE[mode], None)
    assert after == world, ("a leave without a place moved something else", mode)


async def sc_place_without_row(env, mode):
    p = await env.player()
    await lf.lease(env, p, mode, uuid.uuid4())
    assert await lf.queue_of(env, p, QUEUE[mode]) is None, "the case has a queue row"
    await env.ok(leave(mode, p))
    assert await place(env, p) is None, (NO_ROW, mode)


async def sc_twice(env, mode):
    p, gid = await own_place(env, mode, "a series")
    await env.ok(leave(mode, p, gid if mode != "ranked" else None))
    assert await place(env, p) is None, (GONE, mode, "the first leave")
    world = await lf.state(env)
    for named in (None,) if mode == "ranked" else (None, gid):
        ans = await env.call(leave(mode, p, named))
        assert ans.status == 200, (REPEAT, "was refused", mode, ans)
        assert await lf.state(env) == world, (REPEAT, "moved something", mode, named)
    other = "ovt" if mode == "team" else "team"
    await env.create(other, p)
    before = await place(env, p)
    assert before is not None, "the case holds no new place"
    await env.ok(leave(mode, p))
    assert await place(env, p) == before, (KEPT, "by the repeat", mode, other)


async def sc_own_commit(env, mode):
    """The step after the release fails: what it did is rolled back, the
    release is not."""
    p = await env.player()
    await lf.lease(env, p, mode, uuid.uuid4())
    await search_row(env, mode, p)
    row = await lf.queue_of(env, p, QUEUE[mode])

    async def fails(*_a, **_k):
        raise RuntimeError("the group lock fails")
    with pytest.MonkeyPatch.context() as m:
        m.setattr(main, "_lock_queue_group_for_player", fails)
        with pytest.raises(RuntimeError, match="the group lock fails"):
            await env.call(leave(mode, p))
    assert await place(env, p) is None, (COMMIT, mode)
    assert await lf.queue_of(env, p, QUEUE[mode]) == row, ("the queue row moved", mode)


# == the nodes =================================================================

MODES = ("team", "ovt")


@pytest.mark.parametrize("mode", MODES)
def test_a_leave_frees_the_place_of_its_own_mode(monkeypatch, mode):
    async def body(env):
        for kind in ("a series", "a hosted lobby"):
            for named in (True, False):
                await sc_own_freed(env, mode, kind, named)
    lf.lf_case(monkeypatch, body, "lom1%s" % mode[0])


@pytest.mark.parametrize("mode", MODES)
def test_a_leave_keeps_the_place_of_another_mode(monkeypatch, mode):
    async def body(env):
        for other in others_of(mode):
            for row in (False, True):
                for named in (None, "an old series"):
                    await sc_other_kept(env, mode, other, named, row)
            if other != "a 1v1 before its series":          # it carries no id
                await sc_other_kept(env, mode, other, "its own id", False)
    lf.lf_case(monkeypatch, body, "lom2%s" % mode[0])


@pytest.mark.parametrize("mode", MODES)
def test_a_named_leave_keeps_the_place_of_a_newer_series(monkeypatch, mode):
    async def body(env):
        await sc_fence(env, mode)
    lf.lf_case(monkeypatch, body, "lom3%s" % mode[0])


@pytest.mark.parametrize("mode", MODES)
def test_a_row_without_a_place_and_a_place_without_a_row(monkeypatch, mode):
    async def body(env):
        await sc_row_without_place(env, mode)
        await sc_place_without_row(env, mode)
    lf.lf_case(monkeypatch, body, "lom4%s" % mode[0])


@pytest.mark.parametrize("mode", MODES)
def test_a_repeated_leave_moves_nothing(monkeypatch, mode):
    async def body(env):
        await sc_twice(env, mode)
    lf.lf_case(monkeypatch, body, "lom5%s" % mode[0])


@pytest.mark.parametrize("mode", MODES)
def test_the_release_stands_when_the_next_step_fails(monkeypatch, mode):
    async def body(env):
        await sc_own_commit(env, mode)
    lf.lf_case(monkeypatch, body, "lom6%s" % mode[0])


def caller_modes():
    """The functions of main.py that call the release: the mode word each hands
    it, None when it hands none."""
    with open(MAIN_PY, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    out = {}
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.AsyncFunctionDef, ast.FunctionDef)):
            continue
        for call in ast.walk(fn):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                    and call.func.id == "_lease_release_by_steam"):
                args = list(call.args[3:4]) + [k.value for k in call.keywords if k.arg == "mode"]
                assert fn.name not in out, ("two releases in one function", fn.name)
                out[fn.name] = args[0].value if args else None
    return out


def test_each_leave_names_its_mode_static():
    got = caller_modes()
    assert (got.get("team_queue_leave"), got.get("ovt_queue_leave")) == ("team", "ovt"), got


def test_the_release_is_one_statement_with_its_own_commit_and_no_lock_static():
    src = inspect.getsource(main._lease_release_by_steam)
    code = src[src.index("    try:\n"):]
    assert (code.count("db.execute("), code.count("await db.commit()")) == (1, 1), code
    assert "lock" not in code.lower() and "for update" not in code.lower(), code


# == the mutants ===============================================================

HELPER, ROUTE = "_lease_release_by_steam", {"team": "team_queue_leave", "ovt": "ovt_queue_leave"}
CALL = "await _lease_release_by_steam("
ONLY_WITH_ROW = 'if await db.scalar(text("SELECT 1 FROM %s WHERE steam_id = :s"), {"s": steam_id}): ' + CALL
SEARCH_LEFT = {"team": ("if r is None:", 'if r is None or r["status"] == "searching":'),
               "ovt": ("if me is None:", 'if me is None or me["status"] == "searching":')}
NOT_THERE = {   # the early answer of a leave without a row, as a refusal
    "team": ('if r is None:\n            return {"status": "left"}',
             'if r is None:\n            raise HTTPException(404, "not in the queue")'),
    "ovt": ('if me is None:\n        await db.commit()\n        return {"status": "ok"}',
            'if me is None:\n        raise HTTPException(404, "not in the queue")'),
}


def mutants(mode):
    """(the rule taken out, function, old, new, marker, scenario, its arguments)"""
    route, swapped = ROUTE[mode], {"team": "ovt", "ovt": "team"}[mode]
    word = '_exp_sid, "%s")' % mode
    return (
        ("the statement asks the mode", HELPER, "mode = CAST(:mode AS varchar)", "mode IS NOT NULL",
         KEPT, sc_other_kept, ("ffa", None, False)),
        ("also of a leave that names a series", HELPER, '"mode": mode}',
         '"mode": None if expected_group else mode}', SAME_ID, sc_other_kept, ("ffa", "its own id", False)),
        ("the route names its mode", route, word, "_exp_sid)", KEPT, sc_other_kept, ("ffa", None, False)),
        ("its own one", route, word, '_exp_sid, "%s")' % swapped, GONE, sc_own_freed, ("a series", False)),
        ("the series fence", HELPER, "OR group_id = CAST(:gid AS uuid)", "OR group_id IS NOT NULL",
         FENCE, sc_fence, ()),
        ("its own commit", HELPER, "await db.commit()", "await db.flush()", COMMIT, sc_own_commit, ()),
        ("the release before the row is read", route, CALL, ONLY_WITH_ROW % QUEUE[mode],
         NO_ROW, sc_place_without_row, ()),
        ("the row goes without a place", route) + SEARCH_LEFT[mode] + (
            ROW_STAYED, sc_row_without_place, ()),
        ("a repeat is no error", route) + NOT_THERE[mode] + (REPEAT, sc_twice, ()),
    )


@pytest.mark.parametrize("mode", MODES)
def test_mutants_each_red_with_control_green(monkeypatch, mode):
    async def body(env):
        for rule, fn, old, new, marker, sc, args in mutants(mode):
            build = lf._mutant_fn if fn == HELPER else lf._mutant_route
            mutant = build(main, fn, old, new)
            with pytest.MonkeyPatch.context() as m:
                m.setattr(main, fn, mutant)
                assert await lf.red_at(marker, sc, env, mode, *args), ("not red", mode, rule)
            await sc(env, mode, *args)                                  # control
    lf.lf_case(monkeypatch, body, "lom7%s" % mode[0])
