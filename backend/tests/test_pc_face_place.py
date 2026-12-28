"""A place at the pictures' gate belongs to the drawing, not to who asked.

Four portraits' bytes may be held at one time (part A 6). A drawing goes on when
its caller gives up (part A 2) and holds its portrait while it waits for one of
the two drawing threads: the place was given back with the caller, so callers
who gave up one after another could leave any number of portraits behind.

What is counted are the bytes themselves: each portrait here says when it is
made and when nothing holds it any more. Each assertion carries a tag as its
first element; test_each_mutant_is_seen expects exactly that tag. No database.
"""
import asyncio
import gc

import pytest

import main
import pc_portrait as P
from pc_pictures_kit import mutant, red
from test_pc_face_flight import _until
from test_pc_pictures_connection import Rig, Session, _face, _preview

PLACES = main._PC_FACE_PLACES


class Room(Rig):
    """The rig with portraits that are counted while anything holds them."""

    def __init__(self, mp, tmp_path):
        self.born, self.gone, self.fails = [], [], False
        super().__init__(mp, tmp_path)
        mp.setattr(main, "_pc_portrait_bytes", self.blob)

    def held(self):
        return len(self.born) - len(self.gone)

    async def blob(self, db, phash):
        gone = self.gone

        class Portrait(bytes):
            def __del__(self):
                gone.append(1)
        db.open = True
        await asyncio.sleep(0)
        self.born.append(1)
        return Portrait(b"picture")

    def draw(self, spec, labels, portrait, size):
        self.drawing.append(size)
        assert self.go.wait(20), "the drawing was never let go"
        if self.fails:
            raise ValueError("no such band")
        return b"\x89PNG" + size.encode()


async def _over():
    """Every flight has ended and what was to be told has been told."""
    await _until(lambda: not main._pc_face_cache._inflight)
    await asyncio.sleep(0.05)


def abandoned(mp, tmp_path):
    room = Room(mp, tmp_path)

    async def go():
        most, gate = 0, main._pc_face_gate()
        for n in range(8):
            asker = asyncio.ensure_future(_face(Session(), n))
            if n < PLACES:
                await _until(lambda: room.held() > n)
            else:
                await asyncio.sleep(0.3)            # time enough to read a portrait, if it may
            most = max(most, room.held())
            asker.cancel()
            await asyncio.wait({asker})
            assert asker.cancelled(), "GAVE-UP"
            await asyncio.sleep(0.05)
            most = max(most, room.held())
        drawing, free = len(room.drawing), gate._value
        room.go.set()
        await _over()
        after = room.held(), gate._value
        return most, drawing, free, after, (await asyncio.wait_for(_face(Session(), 20), 10))[1]
    most, drawing, free, after, last = asyncio.run(go())
    assert drawing == 2, ("DRAWING", drawing)
    assert most == PLACES, ("A6-ABANDONED", most, "portraits held after eight callers gave up one by one")
    assert free == 0, ("A6-ABANDONED", free, "places free while four drawings nobody waits for are under way")
    assert after == (0, PLACES), ("A6-LEFT", after)
    assert last == b"\x89PNGcard", "NEXT"


def test_callers_who_give_up_leave_no_more_than_four_portraits_behind(monkeypatch, tmp_path):
    abandoned(monkeypatch, tmp_path)


def joined(mp, tmp_path):
    room = Room(mp, tmp_path)

    async def go():
        asked = [asyncio.ensure_future(_face(Session(), 1)) for _ in range(6)]
        await _until(lambda: room.drawing)
        await asyncio.sleep(0.3)
        seen = main._pc_face_gate()._value, room.held()
        room.go.set()
        got = await asyncio.gather(*asked)
        await _over()
        return seen, [data for _rev, data in got], (main._pc_face_gate()._value, room.held())
    seen, got, after = asyncio.run(go())
    assert seen == (PLACES - 1, 1), ("A6-JOINED", seen, "places free and portraits held under one drawing for six")
    assert got == [b"\x89PNGcard"] * 6 and room.drawing == ["card"], ("ONE-DRAWING", room.drawing)
    assert after == (PLACES, 0), ("A6-LEFT", after)


def test_who_joins_a_drawing_gives_place_and_portrait_back_at_once(monkeypatch, tmp_path):
    joined(monkeypatch, tmp_path)


@pytest.mark.parametrize("ask", [_face, _preview], ids=["face", "preview"])
def test_a_portrait_that_cannot_be_read_gives_its_place_back(monkeypatch, tmp_path, ask):
    room = Room(monkeypatch, tmp_path)

    async def broken(db, phash):
        raise OSError("the connection is gone")
    monkeypatch.setattr(main, "_pc_portrait_bytes", broken)

    async def go():
        for n in range(PLACES + 1):
            with pytest.raises(OSError):
                await asyncio.wait_for(ask(Session(), n), 5)
        return main._pc_face_gate()._value
    assert asyncio.run(go()) == PLACES and room.drawing == [], "A6-LEFT"


def failed(mp, tmp_path, capsys, stays):
    """A drawing that fails, with its callers gone or with one who stayed:
    what asyncio complains about, what is printed, what the one was told."""
    room = Room(mp, tmp_path)
    room.fails = True

    async def go():
        noise = []
        asyncio.get_running_loop().set_exception_handler(lambda _loop, ctx: noise.append(ctx["message"]))
        asked = [asyncio.ensure_future(_face(Session(), 1)) for _ in range(2)]
        await _until(lambda: room.drawing)
        await asyncio.sleep(0.05)
        for one in asked[1 if stays else 0:]:
            one.cancel()
        await asyncio.sleep(0.05)
        room.go.set()
        await _over()
        told = [str(e) for e in await asyncio.gather(*asked, return_exceptions=True)][0]
        asked.clear()
        gc.collect()                    # asyncio complains when the task is thrown away
        await asyncio.sleep(0)
        return noise, told
    capsys.readouterr()
    noise, told = asyncio.run(go())
    said = [line for line in capsys.readouterr().out.splitlines() if "[PC-FACE]" in line]
    assert noise == [], ("A2-NOISE", noise)
    if stays:
        assert told == "no such band" and said == [], ("A2-TOLD", told, said)
    else:
        assert len(said) == 1 and said[0].endswith("nobody waits for it: ValueError: no such band"), ("A2-LINE", said)


@pytest.mark.parametrize("stays", [False, True], ids=["nobody", "one_stays"])
def test_a_drawing_that_fails_for_nobody_is_one_plain_line(monkeypatch, tmp_path, capsys, stays):
    failed(monkeypatch, tmp_path, capsys, stays)


MUTANTS = {
    # the place goes back with the caller, as it did
    "with_the_caller": ("fly", "if place is not None:", "if False:", "A6-ABANDONED",
                        lambda mp, tmp, cap: abandoned(mp, tmp)),
    "a_joiner_keeps_it": ("fly", "    return self._wait(flight)",
                          "    elif place is not None:\n        place.carry(flight.task)\n    return self._wait(flight)",
                          "A6-JOINED", lambda mp, tmp, cap: joined(mp, tmp)),
    "not_asked_for": ("_ended", "error = None if task.cancelled() else task.exception()", "error = None", "A2-NOISE",
                      lambda mp, tmp, cap: failed(mp, tmp, cap, False)),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_is_seen(monkeypatch, tmp_path, capsys, name):
    method, old, new, tag, case = MUTANTS[name]
    monkeypatch.setattr(P.FaceCache, method, mutant(getattr(P.FaceCache, method), old, new))
    red(tag, lambda: case(monkeypatch, tmp_path, capsys))
