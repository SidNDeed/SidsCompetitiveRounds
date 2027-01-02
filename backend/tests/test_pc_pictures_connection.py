"""A picture of a player's card is waited for and drawn without a database
connection (part A 6): the face, the preview and the pack or binder picture.

Ten pictures that are not in the cache are asked for at once and the drawing is
held. What is read then: how many of the ten sessions still have a transaction
open (0), and how many hold a portrait's bytes (_PC_FACE_PLACES, not ten). The
same over the real routes and a real pool: test_pc_pictures_connection_pg.py.

Each assertion carries a tag as its first element; test_each_mutant_is_seen
runs a case with the product changed and expects exactly that tag.
"""
import asyncio
import threading
import uuid
from types import SimpleNamespace

import pytest

import main
from pc_pictures_kit import mutant, red

CTX = {"locale": "en", "labels": {}}


class Session:
    """A request's session as far as the rule goes: a statement opens a
    transaction and with it takes a connection; rollback gives it back. The
    route's own reads have run, so it starts open."""

    def __init__(self):
        self.open = True
        self.reads = 0

    async def rollback(self):
        self.open = False


async def _blob(db, phash):
    db.open = True
    db.reads += 1
    await asyncio.sleep(0)
    return b"picture"


class Rig:
    def __init__(self, mp, tmp_path):
        self.go, self.drawing = threading.Event(), []
        mp.setattr(main, "_pcf", SimpleNamespace(render_face=self.draw))
        mp.setattr(main, "_pc_face_cache", main._pcp.FaceCache(str(tmp_path / "faces")))
        mp.setattr(main, "_pc_portrait_bytes", _blob)
        mp.setattr(main, "_pc_face_inputs", lambda row, ctx: ({"name": ""}, "game", "ab" * 32, "0" * 16))
        mp.setattr(main, "_pc_composite_gate",
                   main._PcCompositeGate(main._PC_COMPOSITE_SLOTS, main._PC_COMPOSITE_QUEUE_DEPTH))
        mp.setattr(main, "_pcstrip", SimpleNamespace(compose_composite=lambda *a: b"\x89PNGstrip",
                                                     StripCompositeTooLarge=main._pcstrip.StripCompositeTooLarge))

        async def prime(ids, deadline=None):
            return None

        async def read(db, player_ref, loc, snapshot_id, *, motion=False):
            return {}, CTX, {"name": ""}, "game", "ab" * 32, "0" * 16
        mp.setattr(main, "_pc_steam_prime", prime)
        mp.setattr(main, "_pc_preview_read", read)

    def draw(self, spec, labels, portrait, size):
        self.drawing.append(portrait)
        assert self.go.wait(20), "the drawing was never let go"
        return b"\x89PNG" + size.encode()


def _face(db, n):
    return main._pc_render_face(db, {"print_id": uuid.UUID(int=n + 1)}, CTX, "card")


def _preview(db, n):
    return main._pc_preview_face(db, str(uuid.UUID(int=n + 1)), "en")


def _composite(db, n):
    key = main._pcp.composite_strip_key(str(uuid.UUID(int=n + 1)), "0" * 16, "en")
    return main._pc_composite_bytes(db, key, [("face", {"print_id": uuid.UUID(int=n + 1)}, False)], CTX, 5, 1)


# what is asked for; how many portraits may be in hand while two are drawn
CASES = {"face": (_face, lambda: main._PC_FACE_PLACES), "preview": (_preview, lambda: main._PC_FACE_PLACES),
         "composite": (_composite, lambda: main._PC_COMPOSITE_SLOTS)}


def held(mp, tmp_path, name):
    ask, places = CASES[name]
    rig = Rig(mp, tmp_path)

    async def go():
        sessions = [Session() for _ in range(10)]
        asked = [asyncio.ensure_future(ask(s, n)) for n, s in enumerate(sessions)]
        try:
            for _ in range(500):                       # both threads of the pool draw ...
                await asyncio.sleep(0.01)
                if len(rig.drawing) == 2:
                    break
            await asyncio.sleep(0.25)                  # ... and nobody moves any more
            seen = [s.open for s in sessions].count(True), sum(s.reads for s in sessions), len(rig.drawing)
        finally:
            rig.go.set()
        return seen, await asyncio.gather(*asked), sessions
    (open_, in_hand, drawing), answers, sessions = asyncio.run(go())
    assert drawing == 2, ("DRAWING", drawing)
    assert open_ == 0, ("A6-OPEN", name, open_, "of 10 sessions hold a connection while two pictures are drawn")
    assert in_hand == places(), ("A6-BYTES", name, in_hand, "portraits in hand")
    data = [a[1] if isinstance(a, tuple) else a for a in answers]
    assert all(d.startswith(b"\x89PNG") for d in data), ("ANSWERS", data)
    assert all(d == b"picture" for d in rig.drawing) and len(rig.drawing) == 10, ("PICTURES", len(rig.drawing))
    assert not any(s.open for s in sessions), ("A6-LEFT-OPEN", name)


@pytest.mark.parametrize("name", sorted(CASES))
def test_ten_cold_pictures_wait_and_are_drawn_without_a_connection(monkeypatch, tmp_path, name):
    held(monkeypatch, tmp_path, name)


def test_a_picture_in_the_cache_waits_at_no_gate(monkeypatch, tmp_path):
    """The gate is for a drawing: with all its places taken, a face and a
    preview that are in the cache are answered, and no portrait is read."""
    rig = Rig(monkeypatch, tmp_path)
    rig.go.set()

    async def go():
        first = Session()
        cold = [await _face(first, 1), await _preview(first, 1)]
        gate = main._pc_face_gate()
        for _ in range(main._PC_FACE_PLACES):
            await gate.acquire()
        warm = Session()
        again = [await asyncio.wait_for(_face(warm, 1), 5), await asyncio.wait_for(_preview(warm, 1), 5)]
        return cold, again, warm
    monkeypatch.setattr(main.time, "time", lambda: 1_700_000_000.0)      # one minute's bucket for both previews
    cold, again, warm = asyncio.run(go())
    assert again == cold and warm.reads == 0 and warm.open is False, ("WARM", again, warm.reads, warm.open)


def test_a_released_picture_is_refused_and_leaves_nothing_open(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, tmp_path)
    rig.go.set()

    async def gone(db, phash):
        db.open = True
        return None
    monkeypatch.setattr(main, "_pc_portrait_bytes", gone)
    for ask in (_face, _preview):
        db = Session()
        with pytest.raises(main._PcPortraitMissing):
            asyncio.run(ask(db, 3))
        assert db.open is False and rig.drawing == [], ("GONE", ask.__name__)


def test_the_gate_is_one_per_event_loop_and_not_the_composites():
    async def one():
        gate = main._pc_face_gate()
        assert gate is main._pc_face_gate()
        assert gate is not main._pc_composite_gate._sem
        return gate
    first, second = asyncio.run(one()), asyncio.run(one())
    assert first is not second and first._value == second._value == main._PC_FACE_PLACES == 4


END = "        await db.rollback()\n        if phash and pbytes is None:"
PLACE = "    async with _pcp.FacePlace(_pc_face_gate()) as place:"
NO_PLACE = "    place = None\n    if True:"
MUTANTS = {
    # the route's reads stay open: whoever waits at the gate holds a connection
    "face_first": ("face", "_pc_render_face", "    await db.rollback()\n    # The cached file", "    # The cached file",
                   "A6-OPEN"),
    # the read of the bytes opens a new transaction and the drawing holds it
    "face_bytes": ("face", "_pc_render_face", END, "        if phash and pbytes is None:", "A6-OPEN"),
    "face_gate": ("face", "_pc_render_face", PLACE, NO_PLACE, "A6-BYTES"),
    "preview_first": ("preview", "_pc_preview_face", "    await db.rollback()   # from here", "    # from here",
                      "A6-OPEN"),
    "preview_bytes": ("preview", "_pc_preview_face", END, "        if phash and pbytes is None:", "A6-OPEN"),
    "preview_gate": ("preview", "_pc_preview_face", PLACE, NO_PLACE, "A6-BYTES"),
    # eight composites wait at their gate with their route's reads open
    "composite": ("composite", "_pc_composite_bytes", "    await db.rollback()   # the caller", "    # the caller",
                  "A6-OPEN"),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_is_seen(monkeypatch, tmp_path, name):
    case, fn, old, new, tag = MUTANTS[name]
    monkeypatch.setattr(main, fn, mutant(getattr(main, fn), old, new))
    red(tag, lambda: held(monkeypatch, tmp_path, case))
