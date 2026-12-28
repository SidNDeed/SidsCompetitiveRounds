"""Looking a player card's face up does not hold the event loop (part A 1): the
date stamps its key is made of are read by a walk of the asset and font folders,
the cached file by a read, the first of which walks the cache folder.

The walks run on two threads of their own (pc_portrait.in_lookup). What they
answer is unchanged: the date stamps stay, so art that is put on a running
server moves every key (test_pc_card_art.py). How long the loop's longest pause
is with the real folders: test_pc_face_loop_pause.py.

Each assertion carries a tag as its first element; test_each_mutant_is_seen
runs a case with the product changed and expects exactly that tag.
"""
import ast
import asyncio
import inspect
import threading
import time
import uuid
from pathlib import Path

import pytest

import main
import pc_portrait as P
from pc_pictures_kit import mutant, red

WALK_S = 0.03          # one walk of the folders; a real one is a few milliseconds
FACES = 20


class Session:
    async def rollback(self):
        pass


class Face:
    """The renderer as far as a look-up asks it; each walk says where it ran."""
    ENGLISH = {}

    def __init__(self):
        self.ran = []

    def walk(self, what):
        self.ran.append((what, threading.current_thread().name))
        time.sleep(WALK_S)

    def renderer_fingerprint(self):
        self.walk("stamps")
        return "f" * 16

    def runtime_provenance(self):
        return {"layout_engine": "raqm"}

    def card_art_drawn(self, spec):
        self.walk("art")
        return True

    def render_face(self, spec, labels, portrait, size):
        raise AssertionError("every face of this case is in the cache")


class SlowCache(P.FaceCache):
    face = None

    def read(self, key):
        self.face.walk("file")
        return super().read(key)


async def longest_pause(work):
    """(the longest time between two passes of the loop while `work` ran, its answers)."""
    over, worst = False, 0.0

    async def tick():
        nonlocal worst
        last = time.perf_counter()
        while not over:
            await asyncio.sleep(0)
            now = time.perf_counter()
            worst, last = max(worst, now - last), now
    ticking = asyncio.ensure_future(tick())
    await asyncio.sleep(0)
    try:
        answers = await asyncio.gather(*work)
    finally:
        over = True
        await ticking
    return worst, answers


def _rig(mp, tmp_path):
    face = Face()
    cache = SlowCache(str(tmp_path / "faces"))
    cache.face = face
    ids = [str(uuid.UUID(int=n + 1)) for n in range(FACES)]
    for pid in ids:
        cache._publish(P.face_key(pid, "0" * 16, "en", "card"), b"\x89PNG" + pid.encode())

    async def row(db, print_id):
        return {"print_id": print_id, "discarded_at": None}

    async def none(db, *a):
        return {}
    for name, value in (("_pcf", face), ("_pc_face_cache", cache), ("_pc_face_row", row), ("_pc_bot_face_row", row),
                        ("_pc_labels", none), ("_rank_colors", none), ("_PC_CARD_THEMES", {"Poison": (0, 1, 2)}),
                        ("_pc_face_inputs", lambda r, ctx: ({"name": ""}, "none", None, "0" * 16)),
                        ("_pc_face_still", lambda r: "none"), ("_require_internal_key", lambda k: None)):
        mp.setattr(main, name, value)
    mp.setattr(main._pcp, "coverage_ready", lambda: None)
    return face, ids


ROUTES = {
    "public": lambda pid: main.pc_face_png(pid, "0" * 16, "en", "card", db=Session()),
    "bot": lambda pid: main.internal_pc_face_print(pid, "en", "card", "k", db=Session()),
}


def looked_up(mp, tmp_path, name):
    face, ids = _rig(mp, tmp_path)
    worst, answers = asyncio.run(longest_pause([ROUTES[name](pid) for pid in ids]))
    assert [bytes(a.body) for a in answers] == [b"\x89PNG" + p.encode() for p in ids], "ANSWERS"
    assert {"stamps", "file"} <= {what for what, _t in face.ran}, ("WALKS", face.ran[:3])
    on_loop = sorted({what for what, thread in face.ran if not thread.startswith("pc-face-lookup")})
    assert on_loop == [], ("A1-LOOP", name, on_loop)
    # twenty at once, two or three walks each: a loop that walks stands for over a second
    assert worst < 10 * WALK_S, ("A1-PAUSE", name, round(worst, 3))


@pytest.mark.parametrize("name", sorted(ROUTES))
def test_twenty_faces_at_once_are_looked_up_off_the_loop(monkeypatch, tmp_path, name):
    looked_up(monkeypatch, tmp_path, name)


# -- every caller, by reading ------------------------------------------------------------
# What walks a folder or reads a file for a face, as it is called.
WALKERS = {"_pc_renderer_fp", "_pc_renderer_unavailable", "_pc_require_renderer", "_pc_raqm", "_pc_composite_art",
           "_pcf.renderer_fingerprint", "_pcf.runtime_provenance", "_pcf.card_art_drawn", "_pcf.card_art_selftest",
           "_pc_face_cache.read", "_pc_face_cache.expire", "_pc_face_cache.forget", "_pc_face_cache._scan",
           "self.read", "self._scan", "self.expire", "self.forget", "self._publish"}


def walks_on_the_loop(source):
    """The walkers a coroutine of `source` calls itself, not through a thread:
    (coroutine, walker). A plain function inside a coroutine is not the loop's."""
    found = []

    def visit(node, inside):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.AsyncFunctionDef):
                visit(child, child.name)
            elif isinstance(child, (ast.FunctionDef, ast.Lambda)):
                visit(child, None)
            else:
                if inside and isinstance(child, ast.Call) and ast.unparse(child.func) in WALKERS:
                    found.append((inside, ast.unparse(child.func)))
                visit(child, inside)
    visit(ast.parse(source), None)
    return sorted(set(found))


def test_no_coroutine_walks_the_folders_itself():
    main_py, portrait_py = (Path(m.__file__).read_text(encoding="utf-8") for m in (main, P))
    assert walks_on_the_loop(main_py) == [], ("A1-CALLER", walks_on_the_loop(main_py))
    assert walks_on_the_loop(portrait_py) == [], ("A1-CALLER", walks_on_the_loop(portrait_py))
    # the reader finds a planted one, and none in a plain function or in a thread's
    plant = ("async def a():\n    _pc_require_renderer()\n    await in_lookup(_pc_face_cache.read, 1)\n"
             "    f = lambda: _pc_raqm()\ndef b():\n    _pc_renderer_fp()\n")
    assert walks_on_the_loop(plant) == [("a", "_pc_require_renderer")]


# -- one drawing per key stays one -------------------------------------------------------

def flight(cls, tmp_path):
    """Two ask for one face that is not in the cache. The second one's own look-up,
    if it makes one, is answered only after the first one's drawing is over."""
    cache = cls(str(tmp_path / "faces"))
    reads, drawn, over = [], [], threading.Event()
    real = cache.read

    def read(key):
        reads.append(key)
        if len(reads) == 2:
            missed = real(key)
            over.wait(10)
            return missed
        return real(key)
    cache.read = read

    async def go():
        key = P.face_key(str(uuid.UUID(int=1)), "0" * 16, "en", "tile")
        first = asyncio.ensure_future(cache.get_or_render(key, lambda: drawn.append(1) or b"\x89PNG"))
        second = asyncio.ensure_future(cache.get_or_render(key, lambda: drawn.append(2) or b"\x89PNG"))
        await first
        over.set()
        return await second
    assert asyncio.run(go()) == b"\x89PNG"
    assert len(drawn) == 1, ("A1-TWICE", drawn, len(reads))


def test_two_callers_who_both_miss_share_one_drawing(tmp_path):
    flight(P.FaceCache, tmp_path)


MUTANTS = {
    "context": (lambda: main, "_pc_face_ctx", "await _pcp.in_lookup(_pc_renderer_fp)", "_pc_renderer_fp()", "public",
                "A1-LOOP"),
    "gate": (lambda: main, "pc_face_png", "await _pcp.in_lookup(_pc_require_renderer)", "_pc_require_renderer()",
             "public", "A1-LOOP"),
    "file": (lambda: main, "_pc_render_face", "await _pcp.in_lookup(_pc_face_cache.read, key)",
             "_pc_face_cache.read(key)", "public", "A1-LOOP"),
    "art": (lambda: main, "internal_pc_face_print", "await _pcp.in_lookup(_pcf.card_art_drawn, spec)",
            "_pcf.card_art_drawn(spec)", "bot", "A1-LOOP"),
    # asyncio's shared threads: a slow fetch there would be waited for inside a transaction
    "shared": (lambda: P, "in_lookup", "run_in_executor(LOOKUP_POOL, fn, *args)", "run_in_executor(None, fn, *args)",
               "public", "A1-LOOP"),
}


@pytest.mark.parametrize("name", sorted(MUTANTS))
def test_each_mutant_is_seen(monkeypatch, tmp_path, name):
    module, fn, old, new, case, tag = MUTANTS[name]
    monkeypatch.setattr(module(), fn, mutant(getattr(module(), fn), old, new))
    red(tag, lambda: looked_up(monkeypatch, tmp_path, case))


def test_a_look_up_before_the_flight_is_registered_draws_twice(tmp_path):
    """The mutant of the order: ask for the file first and register the flight
    after, as the cache did while it read the file on the loop."""
    class LooksFirst(P.FaceCache):
        async def get_or_render(self, key, render_sync):
            data = await P.in_lookup(self.read, key)
            if data is not None:
                return data
            if key in self._inflight:
                return await self._inflight[key]
            loop = asyncio.get_running_loop()
            fut = self._inflight[key] = loop.create_future()
            data = await P.in_pool(render_sync)
            await loop.run_in_executor(P.POOL, self._publish, key, data)
            fut.set_result(data)
            self._inflight.pop(key)
            return data
    red("A1-TWICE", lambda: flight(LooksFirst, tmp_path))


def test_the_look_up_threads_are_two_and_not_the_drawing_ones():
    assert P.LOOKUP_POOL is not P.POOL and P.LOOKUP_POOL._max_workers == 2
    assert "LOOKUP_POOL" in inspect.getsource(P.in_lookup)
