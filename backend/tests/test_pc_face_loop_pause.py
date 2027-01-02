"""How long the event loop stands with twenty faces asked for at once, with the
real folders: the assets, the fonts and an art bundle (part A 1's measurement).

Both ways in one start: BEFORE calls every look-up on the loop, as the routes
did, NOW is the product. The numbers are printed (run with -s, or read the
captured output); what is asserted is only that NOW is less than half of
BEFORE. On a tree without pc_portrait.in_lookup it prints the product's number
as BEFORE and fails: there is no other way yet.

The faces are in the cache, so nothing is drawn: this is looking up alone. The
loop is measured by its own passes (a task that always is ready), not by a
sleep, whose grain on Windows is 15 ms.
"""
import asyncio
import statistics
import time
import uuid
from pathlib import Path

import card_art_fixture as fx
import main
import pc_portrait as P

FACES, OLD_FILES = 20, 2000


class Session:
    async def rollback(self):
        pass


async def longest_pause(work):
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
    began = time.perf_counter()
    try:
        answers = await asyncio.gather(*work)
    finally:
        took = time.perf_counter() - began
        over = True
        await ticking
    assert [a.status_code for a in answers] == [200] * len(answers)
    return worst * 1000, took * 1000


async def on_the_loop(fn, *args):
    return fn(*args)


def _box(mp, tmp_path):
    """The real renderer's inputs; a font file this machine lacks is replaced by
    a stand-in (the stamps read its date, and nothing is drawn here)."""
    pcf = main._pcf
    assert pcf is not None, "the renderer did not import"
    real, wanted = Path(pcf._FONTS_PATH), sorted(set(pcf._FONT_FILES.values()))
    if not all((real / n).is_file() for n in wanted):
        fonts = tmp_path / "fonts"
        fonts.mkdir()
        for n in wanted:
            (fonts / n).write_bytes((real / n).read_bytes() if (real / n).is_file() else b"stand-in " + n.encode())
        mp.setattr(pcf, "_FONTS_PATH", fonts)
    art = tmp_path / "pc-cards-synthetic"
    fx.write_bundle(art)
    mp.setattr(pcf, "_CARD_ART_PATH", art)
    mp.setattr(main, "_pc_raqm", lambda: True)
    if not main._PC_CARD_THEMES:
        mp.setattr(main, "_PC_CARD_THEMES", {"Poison": (0, 147, 76)})
    assert main._pc_renderer_unavailable() is None, main._pc_renderer_unavailable()     # and the first, long proof is over

    async def row(db, print_id):
        return {"print_id": print_id, "discarded_at": None}

    async def none(db, *a):
        return {}
    mp.setattr(main, "_pc_face_row", row)
    mp.setattr(main, "_pc_labels", none)
    mp.setattr(main, "_rank_colors", none)
    mp.setattr(main, "_pc_face_inputs", lambda r, ctx: ({"name": ""}, "none", None, "0" * 16))
    return pcf


def _fill(root, ids):
    writer = P.FaceCache(str(root))
    for pid in ids:
        writer._publish(P.face_key(pid, "0" * 16, "en", "card"), b"\x89PNG" + bytes(300_000))
    old = root / "old"
    old.mkdir()
    for n in range(OLD_FILES):
        (old / ("%05d.png" % n)).write_bytes(b"\x89PNG")


def test_the_longest_pause_with_twenty_faces_at_once(monkeypatch, tmp_path):
    pcf = _box(monkeypatch, tmp_path)
    ids = [str(uuid.UUID(int=n + 1)) for n in range(FACES)]
    root = tmp_path / "faces"
    root.mkdir()
    _fill(root, ids)
    walks = []
    for _ in range(7):
        began = time.perf_counter()
        pcf.renderer_fingerprint()
        walks.append((time.perf_counter() - began) * 1000)
    has = hasattr(P, "in_lookup")

    def ask():
        """Three goes with a cache object of its own (the first look-up walks the
        folder), three with a walked one: the middle of each three."""
        out = {}
        for what in ("first", "later"):
            seen = []
            for _ in range(3):
                cache = P.FaceCache(str(root))
                if what == "later":
                    cache.read("nothing")
                monkeypatch.setattr(main, "_pc_face_cache", cache)
                seen.append(asyncio.run(longest_pause(
                    [main.pc_face_png(pid, "0" * 16, "en", "card", db=Session()) for pid in ids])))
            out[what] = tuple(round(statistics.median(s[i] for s in seen), 1) for i in (0, 1))
        return out
    now = ask()
    if has:
        with monkeypatch.context() as mp:
            mp.setattr(P, "in_lookup", on_the_loop)
            before = ask()
    else:
        before, now = now, None
    print("\nLOOP-PAUSE one walk of the folders: %.1f ms" % statistics.median(walks))
    for name, got in (("BEFORE", before), ("NOW", now)):
        if got:
            print("LOOP-PAUSE %s: %d faces at once, longest pause %.1f ms (all answered in %.1f ms); with the cache"
                  " folder's first walk (%d files) %.1f ms" % (name, FACES, got["later"][0], got["later"][1],
                                                               OLD_FILES + FACES, got["first"][0]))
    assert has, ("A1-BEFORE", "every look-up runs on the loop", before)
    assert now["later"][0] * 2 < before["later"][0], ("A1-PAUSE", before, now)
    assert now["first"][0] * 2 < before["first"][0], ("A1-PAUSE", before, now)
