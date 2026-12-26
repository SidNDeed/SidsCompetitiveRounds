"""The full game view leaves the api's one loop free (board R-281): the code of
a lane view runs in a thread, its statements on the loop. The cases that need
no server; the real views over real records are in
test_admin_cheat_page_loop_db.py. The views here are made up."""

import asyncio
import gc
import os
import sys
import threading
import warnings

import pytest
from fastapi import HTTPException
from sqlalchemy.engine.result import IteratorResult, SimpleResultMetaData

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
from test_admin_cheat_page_r2_G import (  # noqa: E402,F401  (clock: the fixture)
    HI, LO, MID, NO_KEYS, ROOM, STEAM_A, STEAM_B, _DB, _lane_views, _Res, _run, _views, clock)


class _Noted(_DB):
    """_DB that notes the thread each statement is sent from, raises `fail`
    for the statement "SELECT bad" and answers `rows` for the rest."""

    def __init__(self, clock, rows=(), fail=None):  # noqa: F811
        super().__init__(clock)
        self.idents, self.fail = [], fail
        self.rows = rows if isinstance(rows, IteratorResult) else list(rows)      # a result is left unread

    async def execute(self, clause, params=None):
        await super().execute(clause, params)
        self.idents.append(threading.get_ident())
        if str(clause) == "SELECT bad":
            raise self.fail
        return self.rows if not isinstance(self.rows, list) else _Res(self.rows)


def test_a_views_code_runs_in_a_thread_and_its_statements_on_the_loop(clock, monkeypatch):  # noqa: F811
    code = []

    async def card(db, **kw):
        code.append(threading.get_ident())
        one = (await db.execute("SELECT 1")).all()
        code.append(threading.get_ident())
        two = (await db.execute("SELECT 2")).all()
        code.append(threading.get_ident())
        return {"games": [], "read": [one, two]}
    _views(monkeypatch, card)
    db = _Noted(clock, rows=[7])
    out = _lane_views(db)
    assert out["card"]["read"] == [[7], [7]] and db.sent == ["SELECT 1", "SELECT 2"]
    here = threading.get_ident()                         # the loop runs in the test's own thread
    assert db.idents == [here, here] and len(code) == 3 and here not in code


def test_the_loop_answers_others_while_a_view_works(clock, monkeypatch):  # noqa: F811
    gate, got = threading.Event(), []

    async def card(db, **kw):
        await db.execute("SELECT 1")
        got.append(gate.wait(10))                        # opened by another task of the same loop
        return {"games": []}
    _views(monkeypatch, card)

    async def both():
        async def other():
            gate.set()
        views = asyncio.ensure_future(cp.lane_views(_DB(clock), MID, None, ROOM, {STEAM_A, STEAM_B}, NO_KEYS,
                                                    (LO, HI), frozenset()))
        for _ in range(1000):                            # until the view waits, or 10 s
            if gate.is_set() or got:
                break
            await asyncio.sleep(0.01)
            await other()
        return await views
    assert "error" not in _run(both())["card"] and got == [True]


def test_a_results_rows_are_read_before_the_views_thread_has_it(clock, monkeypatch):  # noqa: F811
    read = []

    def rows():
        read.append(threading.get_ident())
        yield (1,)
        yield (2,)

    async def card(db, **kw):
        seen = [m["n"] for m in (await db.execute("SELECT n")).mappings().all()]
        return {"games": [], "seen": seen}
    _views(monkeypatch, card)
    out = _lane_views(_Noted(clock, rows=IteratorResult(SimpleResultMetaData(["n"]), rows())))
    assert out["card"]["seen"] == [1, 2]
    assert read == [threading.get_ident()]


def test_a_statements_error_is_raised_in_the_view_that_sent_it(clock, monkeypatch):  # noqa: F811
    failed, caught = OSError("made up"), []

    async def card(db, **kw):
        try:
            await db.execute("SELECT bad")
        except OSError as exc:
            caught.append(exc)
        await db.execute("SELECT 2")
        return {"games": [], "went_on": True}
    _views(monkeypatch, card)
    db = _Noted(clock, fail=failed)
    assert _lane_views(db)["card"]["went_on"] is True
    assert caught == [failed] and caught[0] is failed and db.sent == ["SELECT bad", "SELECT 2"]

    async def uncaught(db, **kw):                        # control: not caught, it is the lane's error
        await db.execute("SELECT bad")
    _views(monkeypatch, uncaught)
    out = _lane_views(_Noted(clock, fail=failed))
    assert out["card"] == {"error": "OSError"} and "error" not in out["seat"]


def test_time_spent_in_a_views_code_counts_for_the_deadline(clock, monkeypatch):  # noqa: F811
    spend = [0.0]

    async def card(db, **kw):
        await db.execute("SELECT 1")
        clock[0] += spend[0]
        await db.execute("SELECT late")
        return {"games": []}
    _views(monkeypatch, card)
    for spend[0], sent in ((14.9, True), (15.0, False)):
        db = _DB(clock)
        cp.cp_deadline_start(db)
        if sent:
            assert "error" not in _lane_views(db)["card"]
        else:
            with pytest.raises(HTTPException) as e:
                _lane_views(db)
            assert (e.value.status_code, e.value.detail) == (503, "cheat_page_slow")
        assert ("SELECT late" in db.sent) is sent, db.sent


def test_a_view_that_awaits_anything_else_is_that_views_error(clock, monkeypatch):  # noqa: F811
    async def card(db, **kw):
        await asyncio.sleep(0)
        return {"games": []}
    _views(monkeypatch, card)
    out = _lane_views(_DB(clock))
    assert out["card"] == {"error": "RuntimeError"}
    assert [("error" in out[lane]) for lane in cp.LANES if lane != "card"] == [False] * 3


def test_a_read_given_up_sends_no_further_statement(clock, monkeypatch):  # noqa: F811
    at_work, gate, asked = threading.Event(), threading.Event(), threading.Event()

    async def card(db, **kw):
        await db.execute("SELECT 1")
        at_work.set()
        gate.wait(10)
        asked.set()
        await db.execute("SELECT late")
        return {"games": []}
    _views(monkeypatch, card)

    async def until(e):
        for _ in range(1000):
            if e.is_set():
                return
            await asyncio.sleep(0.01)
        raise AssertionError("the view never came there")

    async def go(give_up):
        for e in (at_work, gate, asked):
            e.clear()
        db = _DB(clock)
        read = asyncio.ensure_future(cp.lane_views(db, MID, None, ROOM, {STEAM_A, STEAM_B}, NO_KEYS, (LO, HI),
                                                   frozenset()))
        await until(at_work)
        if give_up:
            read.cancel()
            with pytest.raises(asyncio.CancelledError):
                await read
            assert db.log[-1] == "ROLLBACK TO SAVEPOINT"
        gate.set()
        await until(asked)
        if not give_up:
            await read
        await asyncio.sleep(0.05)
        return db.sent
    assert _run(go(False)) == ["SELECT 1", "SELECT late"]     # control
    assert _run(go(True)) == ["SELECT 1"]


def test_a_read_given_up_while_its_view_works_leaves_no_error_behind(clock, monkeypatch):  # noqa: F811
    """The view's coroutine runs in its thread when the read is given up. It
    is left to end there (closing it at that moment is an error: "coroutine
    already executing"), and is closed when nothing holds it any more."""
    at_work, gate, closed = threading.Event(), threading.Event(), threading.Event()
    errors = []

    async def card(db, **kw):
        try:
            at_work.set()
            gate.wait(10)
            await db.execute("SELECT late")
        finally:
            closed.set()
        return {"games": []}
    _views(monkeypatch, card)
    monkeypatch.setattr(sys, "unraisablehook", lambda u: errors.append(u.exc_value))

    async def until(e):
        for _ in range(1000):
            gc.collect()
            if e.is_set():
                return True
            await asyncio.sleep(0.01)
        return False

    async def go():
        asyncio.get_running_loop().set_exception_handler(lambda _loop, context: errors.append(context))
        db = _DB(clock)
        read = asyncio.ensure_future(cp.lane_views(db, MID, None, ROOM, {STEAM_A, STEAM_B}, NO_KEYS, (LO, HI),
                                                   frozenset()))
        assert await until(at_work)
        read.cancel()
        try:
            await read
        except asyncio.CancelledError as exc:            # the read's own end, and no other error in its place
            ended = type(exc)
        assert not closed.is_set()                       # the view was still at work when the read ended
        del read
        gate.set()
        return ended, await until(closed), db.sent
    with warnings.catch_warnings(record=True) as warned:
        warnings.simplefilter("always")
        assert _run(go()) == (asyncio.CancelledError, True, [])
        gc.collect()
    assert errors == [] and [str(w.message) for w in warned if "coroutine" in str(w.message)] == []
