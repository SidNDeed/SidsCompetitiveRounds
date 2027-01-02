"""SHOP-AND-ARTIST 5: cosmetic pictures are worked on beside the event loop.

Four routes re-encode a PNG or split a GIF: submit-cosmetic, -frame, -gif and
catalog-cosmetic-placement. The work runs on one thread of its own now
(main._picture_work), so
  - the event loop answers everybody else meanwhile;
  - the request holds no database connection while it waits or works;
  - one DECODED picture at a time stands in memory, also when a request is
    given up while its picture is still worked on (the uploads that wait keep
    their own bodies);
  - a frame is stored only if its submission still takes frames after the work.
What an upload stores and what it refuses with is as before (`the_real_work`).

Each scene puts a stand-in in place of the work itself, which stops until the
event loop lets it go on. On the event loop nobody could: the stand-in then
waits HOLD seconds, says so, and the scene fails by its tag. shop_pg.py says
what a mutant is.
"""

import asyncio
import base64
import concurrent.futures
import hashlib
import io
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from sqlalchemy import text  # noqa: E402

from shop_pg import (BOUND, Req, artist, audits, behind, item, main, red, remade, said, scene,  # noqa: E402
                     sig)

HOLD = 5          # seconds a stand-in waits to be let go
FACE = "face_eyes_thread"


# -- pictures ------------------------------------------------------------------------------------

def picture(clear=True, shade=40):
    """A 512x512 picture: a square on nothing, or all of it covered."""
    from PIL import Image
    im = Image.new("RGBA", (512, 512), (0, 0, 0, 0) if clear else (9, 9, 9, 255))
    im.paste((200, shade, 40, 255), (100, 100, 300, 300))
    return im


def png(**kw):
    buf = io.BytesIO()
    picture(**kw).save(buf, format="PNG")
    return buf.getvalue()


def gif(frames=3, ms=200, clear=True):
    """Twice as wide as high; the covered one is square, or the bars above and below it would be clear."""
    from PIL import Image
    ims = []
    for n in range(frames):
        im = Image.new("RGBA", (256, 128) if clear else (128, 128), (0, 0, 0, 0) if clear else (9, 9, 9, 255))
        im.paste((200, 40 * n, 40, 255), (10 + 20 * n, 10, 90 + 20 * n, 90))
        ims.append(im)
    buf = io.BytesIO()
    ims[0].save(buf, format="GIF", save_all=True, append_images=ims[1:], duration=ms, loop=0, disposal=2)
    return buf.getvalue()


def b64(raw):
    return base64.b64encode(raw).decode("ascii")


def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


# -- the four calls ---------------------------------------------------------------------------------

def submit(a, raw, name="Thread eyes"):
    body = {"steam_id": a.sid, "name": name, "slot": "eyes", "png_base64": b64(raw), "signature_version": 1}
    body["sig"] = sig("artist:%s:submit:eyes:%d" % (a.sid, len(body["png_base64"])))
    return lambda db: main.artist_submit_cosmetic(request=Req(a.sid), payload=body, db=db)


def frame(a, sub, n, raw):
    p = b64(raw)
    body = {"steam_id": a.sid, "submission_id": sub, "frame_no": n, "png_base64": p,
            "sig": sig("artist:%s:submit-frame:%d:%d:%d:%s" % (a.sid, sub, n, len(p), sha(p)))}
    return lambda db: main.artist_submit_cosmetic_frame(request=Req(a.sid), payload=body, db=db)


def submit_gif(a, raw, rid="0" * 32, name="Thread gif"):
    p = b64(raw)
    body = {"steam_id": a.sid, "name": name, "slot": "eyes", "gif_base64": p, "scale_centi": 100,
            "offset_x_milli": 0, "offset_y_milli": 0, "upload_request_id": rid}
    body["sig"] = sig("artist:%s:submit-gif:%s:eyes:%d:100:0:0:%s:%s" % (a.sid, rid, len(p), sha(name), sha(p)))
    return lambda db: main.artist_submit_cosmetic_gif(request=Req(a.sid), payload=body, db=db)


def place(a, raw, sku=FACE):
    p = b64(raw)
    body = {"steam_id": a.sid, "sku": sku, "slot": "eyes", "png_base64": p, "png_hash": sha(p),
            "published_scale_centi": 100, "proposed_scale_centi": 120}
    body["sig"] = sig("artist:%s:catalog-placement:%s:eyes:%d:100:0:0:120:0:0:%s" % (a.sid, sku, len(p), sha(p)))
    return lambda db: main.artist_catalog_cosmetic_placement(request=Req(a.sid), payload=body, db=db)


async def uploading(env, a, frames=3):
    """An animated upload whose first picture is there."""
    return await env.conn.fetchval(
        "INSERT INTO cosmetic_submissions (artist_steam_id, name, slot, png_data, png_bytes, status, frame_count,"
        " anim_fps) VALUES ($1, 'Anim', 'eyes', $2, $3, 'uploading', $4, 5) RETURNING id",
        a.sid, b"x", 1, frames)


async def routes(env):
    """(name, call) of the four routes that work on a picture."""
    a = await artist(env)
    await item(env, FACE, by=a, kind="face")
    sub = await uploading(env, a)
    return a, (("submit-cosmetic", submit(a, png())), ("submit-cosmetic-frame", frame(a, sub, 2, png())),
               ("submit-cosmetic-gif", submit_gif(a, gif())), ("catalog-cosmetic-placement", place(a, png())))


# -- the stand-in -------------------------------------------------------------------------------------

class Bench:
    """In place of the re-encoder and the splitter: each piece of work counts itself, stops until
    `go` is set, and then does the real thing."""

    def __init__(self, mp):
        self.go = threading.Event()
        self.lock = threading.Lock()
        self.entered = self.inside = self.peak = self.alone = 0
        self.threads = set()
        for name in ("_sanitize_cosmetic_png", "_split_cosmetic_gif"):
            mp.setattr(main, name, self._held(getattr(main, name, None)), raising=False)

    def _held(self, real):
        def work(*args, **kw):
            with self.lock:
                self.entered += 1
                self.inside += 1
                self.peak = max(self.peak, self.inside)
                self.threads.add(threading.current_thread())
            try:
                if not self.go.wait(HOLD):
                    self.alone += 1        # nobody could let it go: it stood on the event loop
                return real(*args, **kw)
            finally:
                with self.lock:
                    self.inside -= 1
        return work


async def until(cond, what, bound=BOUND):
    for _ in range(int(bound / 0.02)):
        if cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(("not in time", what))


# -- beside the event loop, without a connection ---------------------------------------------------------

async def beside_the_loop(env):
    a, calls = await routes(env)
    for name, call in calls:
        with env.mp.context() as mp:
            bench = Bench(mp)
            seat = {}

            async def with_pid(db, call=call):
                seat["pid"] = (await db.execute(text("SELECT pg_backend_pid()"))).scalar()
                return await call(db)

            task = asyncio.create_task(env.call(with_pid))
            try:
                await until(lambda: bench.entered or task.done(), "the work of " + name)
                assert (bench.entered, bench.alone) == (1, 0), (
                    "beside the event loop", name, bench.entered, bench.alone)
                # the picture is still worked on: another call is answered, and nothing of the
                # request's stands open in the database
                other = await env.ok(lambda db: main.artist_status(a.sid, db=db))
                assert other.body == {"is_artist": True} and not task.done(), ("others are answered", name)
                state = await env.conn.fetchval("SELECT state FROM pg_stat_activity WHERE pid = $1", seat["pid"])
                assert state in (None, "idle"), ("no connection held", name, state)
            finally:
                bench.go.set()
                (x,) = await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), BOUND)
            assert said(x)[0] == 200, ("the upload goes on", name, said(x))
            assert threading.main_thread() not in bench.threads, ("a thread of its own", name)


def test_every_picture_is_worked_on_beside_the_event_loop(monkeypatch):
    scene(monkeypatch, beside_the_loop, prefix="pics")


def test_mutant_the_work_on_the_event_loop(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "_picture_work", remade("_picture_work", (
            "return await asyncio.get_running_loop().run_in_executor(_PICTURE_THREAD, work)", "return work()")))
        await beside_the_loop(env)
    red(monkeypatch, body, "beside the event loop", prefix="pics")


def test_mutant_the_connection_is_kept(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "_picture_work", remade("_picture_work", ("    await db.rollback()\n", "")))
        await beside_the_loop(env)
    red(monkeypatch, body, "no connection held", prefix="pics")


# -- one at a time ------------------------------------------------------------------------------------------

async def one_at_a_time(env):
    """Three uploads at once; the first is given up while its picture is worked on."""
    a = await artist(env)
    bench = Bench(env.mp)
    asked = []
    real = main._picture_work

    async def counted(db, work):
        asked.append(work)
        return await real(db, work)
    env.mp.setattr(main, "_picture_work", counted)
    first = asyncio.create_task(env.call(submit(a, png(shade=1), name="First eyes")))
    rest = []
    try:
        await until(lambda: bench.entered == 1, "the first picture")
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        assert first.cancelled(), "the first request is given up"
        rest = [asyncio.create_task(env.call(submit(a, png(shade=2 + n), name="Later eyes"))) for n in (0, 1)]
        await until(lambda: len(asked) == 3, "the later uploads ask")
        await asyncio.sleep(0.3)          # as long as a second thread would need to start
        assert (bench.entered, bench.peak) == (1, 1), ("one picture at a time", bench.entered, bench.peak)
    finally:
        bench.go.set()
        got = await asyncio.wait_for(asyncio.gather(*rest, return_exceptions=True), BOUND)
    assert [said(x) for x in got] == [(200, "submitted")] * 2, ("the later uploads", [said(x) for x in got])
    assert (bench.entered, bench.peak) == (3, 1), ("one picture at a time", bench.entered, bench.peak)
    assert await env.conn.fetchval("SELECT count(*) FROM cosmetic_submissions WHERE name = 'First eyes'") == 0, (
        "the given up upload stores nothing")


def test_one_picture_at_a_time_also_after_a_request_is_given_up(monkeypatch):
    scene(monkeypatch, one_at_a_time, prefix="pics")


def test_mutant_two_threads(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "_PICTURE_THREAD", concurrent.futures.ThreadPoolExecutor(max_workers=2))
        await one_at_a_time(env)
    red(monkeypatch, body, "one picture at a time", prefix="pics")


def test_mutant_a_semaphore_around_to_thread(monkeypatch):
    """The other way to write it: the request that is given up frees the place while its thread runs."""
    async def body(env):
        gate = asyncio.Semaphore(1)

        async def work_of(db, work):
            await db.rollback()
            async with gate:
                return await asyncio.to_thread(work)
        env.mp.setattr(main, "_picture_work", work_of)
        await one_at_a_time(env)
    red(monkeypatch, body, "one picture at a time", prefix="pics")


# -- what happened to the submission meanwhile --------------------------------------------------------------------

def finalize(a, sub):
    body = {"steam_id": a.sid, "submission_id": sub, "sig": sig("artist:%s:submit-finalize:%d" % (a.sid, sub))}
    return lambda db: main.artist_submit_cosmetic_finalize(request=Req(a.sid), payload=body, db=db)


async def held_frame(env, a, sub, meanwhile):
    """The answer to frame 2 of `sub` when `meanwhile()` ran while its picture was worked on."""
    with env.mp.context() as mp:
        bench = Bench(mp)
        task = asyncio.create_task(env.call(frame(a, sub, 2, png(shade=77))))
        try:
            await until(lambda: bench.entered or task.done(), "the work of the frame")
            assert (bench.entered, bench.alone) == (1, 0), ("beside the event loop", bench.entered, bench.alone)
            await meanwhile()
        finally:
            bench.go.set()
            (x,) = await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), BOUND)
    return said(x)


async def frames_of(env, sub):
    return [(r["frame_no"], bytes(r["png_data"])) for r in await env.conn.fetch(
        "SELECT frame_no, png_data FROM cosmetic_submission_frames WHERE submission_id = $1 ORDER BY frame_no", sub)]


async def the_submission_moved(env):
    a, b = await artist(env), await artist(env)
    gone, closed, whole, given = [await uploading(env, a, frames=2) for _ in range(4)]

    async def run(sql, *args):
        await env.conn.execute(sql, *args)

    # deleted, as an upload of the artist deletes half-uploads older than a day
    heard = await held_frame(env, a, gone, lambda: run("DELETE FROM cosmetic_submissions WHERE id = $1", gone))
    assert heard == (404, "submission not found"), ("a deleted submission", heard)
    # it takes no frames now, and this frame is not there: it gets none
    heard = await held_frame(env, a, closed, lambda: run(
        "UPDATE cosmetic_submissions SET status = 'pending' WHERE id = $1", closed))
    assert heard == (409, "submission is not accepting frames"), ("a closed submission", heard)
    assert await frames_of(env, closed) == [], ("a closed submission", "a frame came in")

    # finalized: the same frame came in by another request, and the set was complete
    async def finished():
        await run("INSERT INTO cosmetic_submission_frames (submission_id, frame_no, png_data, png_bytes)"
                  " VALUES ($1, 2, $2, 5)", whole, b"first")
        assert said(await env.call(finalize(a, whole))) == (200, "submitted"), "the set is complete"
    heard = await held_frame(env, a, whole, finished)
    assert heard == (200, "ok"), ("a finalized submission has the frame", heard)
    assert await frames_of(env, whole) == [(2, b"first")], "the frame that was reviewed stays"
    assert await env.conn.fetchval("SELECT status FROM cosmetic_submissions WHERE id = $1", whole) == "pending"

    heard = await held_frame(env, a, given, lambda: run(
        "UPDATE cosmetic_submissions SET artist_steam_id = $2 WHERE id = $1", given, b.sid))
    assert heard == (404, "submission not found"), ("another artist's submission", heard)
    assert await frames_of(env, given) == [], "no frame for another artist"


def test_a_frame_is_judged_by_the_submission_as_it_stands_after_the_work(monkeypatch):
    scene(monkeypatch, the_submission_moved, prefix="pics")


async def the_insert_waits(env):
    """A removal that is not committed yet: the insert waits for it, then hears 404 and no error."""
    a = await artist(env)
    sub = await uploading(env, a, frames=2)
    heard, how, _ = await behind(env, frame(a, sub, 2, png()), "DELETE FROM cosmetic_submissions WHERE id = $1", sub)
    assert how == "waits", ("the insert waits for the removal", heard)
    assert heard == (404, "submission not found"), ("a removal in the same moment", heard)


def test_a_frame_beside_an_uncommitted_removal(monkeypatch):
    scene(monkeypatch, the_insert_waits, prefix="pics")


STANDS = "WHERE cs.id = :i AND cs.artist_steam_id = :s AND cs.status = 'uploading' FOR SHARE "


def test_mutant_the_insert_does_not_ask_for_the_status(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "artist_submit_cosmetic_frame", remade("artist_submit_cosmetic_frame", (
            STANDS, "WHERE cs.id = :i AND cs.artist_steam_id = :s FOR SHARE ")))
        await the_submission_moved(env)
    red(monkeypatch, body, "a closed submission", prefix="pics")


def test_mutant_the_insert_without_the_lock(monkeypatch):
    async def body(env):
        env.mp.setattr(main, "artist_submit_cosmetic_frame", remade("artist_submit_cosmetic_frame", (
            STANDS, STANDS.replace("FOR SHARE ", ""))))
        await the_insert_waits(env)
    red(monkeypatch, body, "a removal in the same moment", prefix="pics")


# -- the real work -----------------------------------------------------------------------------------------------

def _is_picture(raw):
    from PIL import Image
    im = Image.open(io.BytesIO(raw))
    return im.format == "PNG" and im.size == (512, 512)


async def the_real_work(env):
    a, calls = await routes(env)
    assert main._PIL_AVAILABLE, "Pillow is part of the image and of the seat"
    want = {"submit-cosmetic": "submitted", "submit-cosmetic-frame": "ok", "submit-cosmetic-gif": "submitted",
            "catalog-cosmetic-placement": "pending_review"}
    got = {name: await env.call(call) for name, call in calls}
    assert {n: said(x) for n, x in got.items()} == {n: (200, w) for n, w in want.items()}, (
        "every upload", {n: said(x) for n, x in got.items()})
    assert (got["submit-cosmetic-gif"]["frame_count"], got["submit-cosmetic-gif"]["anim_fps"]) == (3, 5.0), (
        "the GIF's own rate", got["submit-cosmetic-gif"].body)
    rows = await env.conn.fetch("SELECT name, png_data, png_bytes, frame_count FROM cosmetic_submissions"
                                " WHERE name IN ('Thread eyes', 'Thread gif', $1) ORDER BY name COLLATE \"C\"", FACE)
    assert [(r["name"], r["frame_count"]) for r in rows] == [
        ("Thread eyes", 1), ("Thread gif", 3), (FACE, 1)], ("the rows", [tuple(r)[:1] for r in rows])
    frames = await env.conn.fetch("SELECT frame_no, png_data, png_bytes FROM cosmetic_submission_frames"
                                  " ORDER BY submission_id, frame_no")
    assert [r["frame_no"] for r in frames] == [2, 2, 3], ("the frames", [r["frame_no"] for r in frames])
    for r in list(rows) + list(frames):
        assert _is_picture(r["png_data"]) and len(r["png_data"]) == r["png_bytes"], "a 512x512 PNG"
    again = await env.call(submit_gif(a, gif()))
    assert (said(again), again["id"]) == ((200, "already_submitted"), got["submit-cosmetic-gif"]["id"]), (
        "the same upload again", again.body)
    # what the work refuses reaches the artist in the same words
    for call, code, words in (
            (submit(a, png(clear=False)), 400, "PNG has no transparent background"),
            (submit(a, b"no picture"), 400, "PNG"),
            (submit_gif(a, gif(clear=False), rid="1" * 32), 400, "GIF has no transparent background"),
            (submit_gif(a, png(), rid="2" * 32), 400, "not a GIF file"),
            (submit_gif(a, gif(frames=1), rid="3" * 32), 400, "GIF has 1 frame(s)"),
            (submit_gif(a, gif(ms=20), rid="4" * 32), 400, "GIF frame rate is 30.00 fps"),
            (submit_gif(a, b"no picture", rid="5" * 32), 400, "could not process GIF"),
            (place(a, png(clear=False)), 400, "Published cosmetic source must be a transparent 512x512 PNG")):
        ans = await env.call(call)
        assert ans.status == code and words in str(ans.body), ("a refusal of the work", words, ans)
    env.mp.setattr(main, "_PIL_AVAILABLE", False)
    ans = await env.call(submit(a, png()))
    assert said(ans) == (503, "image_processing_unavailable"), ("no Pillow", ans)
    assert len([1 for act, _t in await audits(env, a) if act.startswith("submit-cosmetic")]) == 2, "two uploads logged"


def test_control_what_is_stored_and_refused_is_as_before(monkeypatch):
    scene(monkeypatch, the_real_work, prefix="pics")
