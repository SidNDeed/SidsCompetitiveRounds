"""One caller who gives up does not take a face away from the others (part A 2).

A drawing is shared by everybody who asks for that face while it runs. It ran
inside the FIRST caller: when that one was cancelled -- a composite at its
ceiling of thirty seconds does that -- the cancellation was handed to all who
waited, and the drawing was not published. The drawing is a task of its own
now and everybody only waits for it. What it holds while nobody waits for it any
more: test_pc_face_place.py.

Each assertion carries a tag as its first element; test_each_mutant_is_seen
runs a case with the product changed and expects exactly that tag.
"""
import asyncio
import threading
import uuid
from types import SimpleNamespace

import pytest

import main
import pc_portrait as P
from pc_pictures_kit import mutant, red

KEY = P.face_key(str(uuid.UUID(int=7)), "0" * 16, "en", "tile")
PNG = b"\x89PNGone"


class Drawing:
    """A drawing that is held until it is let go, and counted."""

    def __init__(self):
        self.go, self.started = threading.Event(), []

    def __call__(self, *a):
        self.started.append(a)
        assert self.go.wait(20), "the drawing was never let go"
        return PNG


async def _until(what):
    for _ in range(500):
        if what():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("NEVER")


def give_up(tmp_path, who):
    """Three ask for one face; those of `who` are cancelled while it is drawn."""
    cache, drawing = P.FaceCache(str(tmp_path / "faces")), Drawing()
    starts = []
    cache.on_render_start = starts.append

    async def go():
        asked = []
        for _ in range(3):
            asked.append(asyncio.ensure_future(cache.get_or_render(KEY, drawing)))
            await asyncio.sleep(0)
        await _until(lambda: drawing.started)
        for n in who:
            asked[n].cancel()
        await asyncio.sleep(0.05)
        drawing.go.set()
        got = await asyncio.gather(*asked, return_exceptions=True)
        await _until(lambda: not cache._inflight)
        return got
    got = asyncio.run(go())
    stayed = [g for n, g in enumerate(got) if n not in who]
    assert stayed == [PNG] * len(stayed), ("A2-TAKEN", who, [repr(g) for g in got])
    assert all(isinstance(got[n], asyncio.CancelledError) for n in who), ("CANCELLED", [repr(g) for g in got])
    assert len(drawing.started) == 1 and starts == [KEY], ("ONE-DRAWING", len(drawing.started), starts)
    assert cache.read(KEY) == PNG, ("A2-LOST", who, "what was drawn is not in the cache")


@pytest.mark.parametrize("who", [(0,), (1,), (0, 1), (0, 1, 2)], ids=["first", "joiner", "first_and_joiner", "all"])
def test_who_gives_up_takes_the_face_from_nobody(tmp_path, who):
    give_up(tmp_path, who)


def test_a_drawing_that_fails_fails_for_all_and_is_drawn_again_for_the_next(tmp_path):
    cache, calls = P.FaceCache(str(tmp_path / "faces")), []

    def bad():
        calls.append(1)
        raise ValueError("no such band")

    async def go():
        got = await asyncio.gather(*(cache.get_or_render(KEY, bad) for _ in range(3)), return_exceptions=True)
        assert [str(g) for g in got] == ["no such band"] * 3 and calls == [1], ("FAILS", got, calls)
        await asyncio.sleep(0)
        assert not cache._inflight, "LEFT"
        assert await cache.get_or_render(KEY, lambda: PNG) == PNG
    asyncio.run(go())


def ceiling(mp, tmp_path):
    """The case it was found by: a pack picture reaches its ceiling while one of
    its tiles is drawn, and somebody else waits for that same tile."""
    drawing = Drawing()

    async def blob(db, phash):
        return None

    class Session:
        async def rollback(self):
            pass
    for name, value in (("_pcf", SimpleNamespace(render_face=drawing)), ("_pc_portrait_bytes", blob),
                        ("_pc_face_cache", P.FaceCache(str(tmp_path / "faces"))), ("_PC_COMPOSITE_CEILING_S", 0.3),
                        ("_pc_face_inputs", lambda row, ctx: ({"name": ""}, "none", None, "0" * 16)),
                        ("_pc_composite_gate", main._PcCompositeGate(2, 8))):
        mp.setattr(main, name, value)
    row, ctx = {"print_id": str(uuid.UUID(int=7))}, {"locale": "en", "labels": {}}
    strip = main._pcp.composite_strip_key(str(uuid.UUID(int=8)), "0" * 16, "en")

    async def go():
        pack = asyncio.ensure_future(main._pc_composite_bytes(Session(), strip, [("face", row, False)], ctx, 5, 1))
        await _until(lambda: drawing.started)
        other = asyncio.ensure_future(main._pc_render_face(Session(), row, ctx, "tile"))
        timed_out = (await asyncio.gather(pack, return_exceptions=True))[0]
        drawing.go.set()
        return timed_out, (await asyncio.gather(other, return_exceptions=True))[0]
    timed_out, got = asyncio.run(go())
    assert getattr(timed_out, "detail", None) == {"error": "composite_timeout", "retry_after": 5}, ("CEILING", timed_out)
    assert got == ("0" * 16, PNG), ("A2-CEILING", repr(got))
    assert len(drawing.started) == 1, ("ONE-DRAWING", len(drawing.started))


def test_a_pack_picture_at_its_ceiling_takes_no_tile_from_another_request(monkeypatch, tmp_path):
    ceiling(monkeypatch, tmp_path)


async def _inside_the_first(self, key, place, render_sync):
    """The cache as it was: the first caller draws, the others wait for his future."""
    fut = self._inflight.get(key)
    if fut is not None:
        return await fut
    loop = asyncio.get_running_loop()
    fut = self._inflight[key] = loop.create_future()
    try:
        self.on_render_start and self.on_render_start(key)
        data = await P.in_pool(render_sync)
        await loop.run_in_executor(P.POOL, self._publish, key, data)
        fut.set_result(data)
        return data
    except BaseException as ex:
        if not fut.done():
            fut.set_exception(ex)
        raise
    finally:
        self._inflight.pop(key, None)


MUTANTS = {
    "waits_with_the_task": ("_wait", lambda: mutant(P.FaceCache._wait, "await asyncio.wait((flight.task,))",
                                                    "await flight.task")),
    "inside_the_first": ("fly", lambda: _inside_the_first),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_is_seen(monkeypatch, tmp_path, name):
    method, changed = MUTANTS[name]
    monkeypatch.setattr(P.FaceCache, method, changed())
    red("A2-TAKEN", lambda: give_up(tmp_path, (0,)))
    red("A2-CEILING", lambda: ceiling(monkeypatch, tmp_path / "ceiling"))
