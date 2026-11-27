"""COSMETIC-ANIM-1: the atlas size table (the dancing cards' larger cells).

The two released size names (card, tile) answer byte for byte as they did
before the table: golden atlases of two fixtures, made at the base tree
a07b60b5 by the lane's own script, are compared here. Two larger names (card
at a cell of 384, tile at 144) are derived from the same stored frames by the
same steps. A name the table does not know answers as an unknown size always
did (404 "Not found", before any read). The released names' fingerprint input
(encoder_params) is today's string, so a change of a larger row moves that
name's cache key alone. A sharpness measure that can fail: for a fixture frame
with fine detail, the larger cell resized to the size it is drawn at on the
1920 x 1080 reference is nearer to the face's own window at that size than the
released cell is. And /health's motion_size_build on both arms.

Fix 1 (the ruling of round 1): every bounded thing is counted by GROUP. The
released group is card, tile and the preview GIF; the larger group is card384
and tile144. Each group has its own two admission counters, its own store
budget with its own order of deletion and its own refusal memo; the pump
serves a waiting released job before any waiting larger job, and with no
larger job the order of work is the base's, job for job (compared with the
base scheduler's own code, kept below as the reference). The route is driven
through main.py's own handler with its database, renderer gate and worker
process stood in for (RouteEnv): no database is read.

Fix 2 (the ruling of round 2): a case checks the whole of what it names.
The derivation's two dimensions are moved one at a time; the order of work,
a join's admission, a store read's recency and the deadline's checks are run
for EACH group; a memo key added again is renewed in each group; and through
main's route, a job that fails by its deadline or at its publication, and a
request that goes away while its job runs, leave every count of its group as
the rule says.
"""
import ast
import asyncio
import collections
import contextlib
import hashlib
import io
import os
import random
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pydantic  # noqa: E402
import pytest  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

import pc_face  # noqa: E402
import pc_motion as pcm  # noqa: E402
import pc_motion_fixtures as fx  # noqa: E402

RFP = "0123456789abcdef"
PID = "00000000-0000-4000-8000-000000000000"
REV = "0123456789abcdef"

# Made at the base tree a07b60b5 (before the table) by the lane's golden
# script: (PNG sha256, PNG bytes, pixel size, decoded RGBA sha256).
GOLDEN = {
    ("smooth80_fake", "card"): ("55a6f0779c7bfdfe63fd54de101029373a6e5dde70c720aa32685d8bccbfca39", 383832, (2048, 2560),
                                "3c0f100de7de75096de001c9da2872d2bf9e9248be576318f503b9a27c6160d4"),
    ("smooth80_fake", "tile"): ("c20e328bd0dbc7349840b69eb502a3fba4c842dd899a47c8a182d8030c1dde26", 121225, (768, 960),
                                "968847ccd3afb88f42fc76844ed9efaafbc84ec5ae1ba491fe1581e434457fb8"),
    ("detail80_real", "card"): ("b01cd2bb9b8b6d42a7ff9e26ad308eeda225a16941b9838461f52eb1961bd3b0", 224607, (2048, 2560),
                                "abb3de8ec4d3c98e7de78221faec16cc1c749c963ff7799ac7905834e7c4c006"),
    ("detail80_real", "tile"): ("43c9d685bec17245ae40c16f2f45405502ff109819196be6d2460ad98c1b55e2", 61454, (768, 960),
                                "34cd62a0fe1676dcd9cba73a75ca4afd0357ca3c871cca4322bc4d1ed126143d"),
}

# The encoder parameters string as it stood at the base: the released rows'
# fingerprint input, unchanged by the table.
BASE_PARAMS = ("upscale=nearest-x2;atlas-cols=8;card=256@80,150,670,740;tile=96@40,75,335,370;resample=lanczos;"
               "png=pc_face-encoder;atlas-max=12582912,6291456;gif-colours=255;gif-quantize=median-cut;"
               "gif-dither=none;gif-table=global;gif-alpha=128;gif-disposal=1;gif-loop=0;gif-delay=period;"
               "gif-max=4194304,3145728")

# The avatar window as drawn on the 1920 x 1080 reference (the client's
# layout, measured in COSMETIC-ANIM-1's M1): the full card 567.6 px, a binder
# tile 164.6 px.
DRAWN = {"card": 568, "tile": 165}


def detail_frame(k):
    """A 590 frame with fine detail: a one-pixel checker disc, thin lines in
    three colours, moved k px (the golden script's own fixture)."""
    image = Image.new("RGBA", (590, 590), (0, 0, 0, 0))
    px = image.load()
    for y in range(150, 450):
        for x in range(150, 450):
            if (x - 300) ** 2 + (y - 300) ** 2 < 140 ** 2:
                on = ((x + k) + y) % 2 == 0
                px[x, y] = (230, 230, 230, 255) if on else (20, 30, 60, 255)
    draw = ImageDraw.Draw(image)
    for i in range(0, 120, 4):
        draw.line((100 + i + k, 470, 100 + i + k, 540), fill=(240, 60, 40, 255), width=1)
        draw.line((330, 470 + i // 2, 500, 470 + i // 2), fill=(60, 220, 90, 255), width=1)
    return fx.png_bytes(image)


def detail_container():
    cells = [detail_frame(k) for k in range(8)]
    return fx.container("dance_bounce", [cells[k % 8] for k in range(80)])


def rgba(png):
    with Image.open(io.BytesIO(png)) as source:
        source.load()
        return source.convert("RGBA")


def _check_golden(name, size, png):
    want_sha, want_len, want_size, want_rgba = GOLDEN[(name, size)]
    image = rgba(png)
    assert image.size == want_size, (name, size, image.size)
    assert hashlib.sha256(image.tobytes()).hexdigest() == want_rgba, (name, size, "pixels")
    assert pc_face._encode_rgba(image) == png, (name, size, "the encoder of the pixels")
    assert (hashlib.sha256(png).hexdigest(), len(png)) == (want_sha, want_len), (name, size, "bytes")


# -- C1: the released sizes, byte for byte ------------------------------------------

def test_released_sizes_golden_fake_render():
    """The released pair from 80 smooth fixture frames (the fast stand-in
    renderer): equal to the base's atlases, byte for byte. Mutations: the
    released card cell moved; the released rows' LANCZOS changed."""
    card, tile = pcm.derive_atlases(fx.spec(), {}, fx.container("dance_bounce", fx.smooth_frames(80)),
                                    render=fx.fake_render)
    _check_golden("smooth80_fake", "card", card)
    _check_golden("smooth80_fake", "tile", tile)


def test_released_sizes_golden_real_render():
    """The released pair from 80 fixture frames with fine detail through the
    real renderer: equal to the base's atlases, byte for byte."""
    card, tile = pcm.derive_atlases(fx.spec(), {}, detail_container())
    _check_golden("detail80_real", "card", card)
    _check_golden("detail80_real", "tile", tile)


# -- the table ----------------------------------------------------------------------

def test_size_table_rows():
    """The table: the released pair first as S4.4 has it, then card384 and
    tile144; every row ATLAS_COLUMNS columns; a larger name is its face size
    and its cell; a larger row takes its face's released window."""
    table = pcm.atlas_table()
    assert list(table) == ["card", "tile", "card384", "tile144"]
    assert tuple(table["card"]) == ("card", "card", pcm.CARD_WINDOW, 256, 8, 12 << 20, "base")
    assert tuple(table["tile"]) == ("tile", "tile", pcm.TILE_WINDOW, 96, 8, 6 << 20, "base")
    assert tuple(table["card384"]) == ("card384", "card", pcm.CARD_WINDOW, 384, 8, 27 << 20, "larger")
    assert tuple(table["tile144"]) == ("tile144", "tile", pcm.TILE_WINDOW, 144, 8, 27 << 19, "larger")
    for row in table.values():
        assert row.columns == pcm.ATLAS_COLUMNS, row
        if row.group == "larger":
            assert row.name == row.face + str(row.cell), row
            assert row.window == (pcm.CARD_WINDOW if row.face == "card" else pcm.TILE_WINDOW), row
    assert pcm.group_names("base") == ("card", "tile") and pcm.group_names("larger") == ("card384", "tile144")


def test_atlas_dimensions_by_frame_count():
    """atlas_dims, the rule's own examples, for the frame counts the capture
    makes (80 to 120): eight columns, ceil(frames / 8) rows of cells. That
    the derivation allocates by this rule is
    test_derivation_allocates_by_atlas_dims's."""
    want = {("card", 80): (2048, 2560), ("tile", 80): (768, 960), ("card384", 80): (3072, 3840),
            ("tile144", 80): (1152, 1440), ("card", 120): (2048, 3840), ("tile", 120): (768, 1440),
            ("card384", 120): (3072, 5760), ("tile144", 120): (1152, 2160), ("card384", 81): (3072, 4224),
            ("tile144", 1): (1152, 144)}
    for (name, frames), dims in want.items():
        assert pcm.atlas_dims(name, frames) == dims, (name, frames)
    assert pcm.atlas_dims("card512", 80) is None and pcm.atlas_dims(None, 80) is None


def body_of(count, monkeypatch):
    """A container of `count` smooth fixture frames. The dance table's own
    rows are 80 to 120 frames (dance_robot is 120); another count gets a test
    row of its own for this test only."""
    for dance, (_ms, frames) in pcm.MOTION_TABLE[pcm.MOTION_RECIPE].items():
        if frames == count:
            return fx.container(dance, fx.smooth_frames(count))
    monkeypatch.setitem(pcm.MOTION_TABLE[pcm.MOTION_RECIPE], "dance_sizestest", (50, count))
    return fx.container("dance_sizestest", fx.smooth_frames(count))


def derive_all(body, render=fx.fake_render):
    out = dict(zip(pcm.group_names("base"), pcm.derive_atlases(fx.spec(), {}, body, render=render)))
    out.update(zip(pcm.group_names("larger"), pcm.derive_larger(fx.spec(), {}, body, render=render)))
    return out


def test_derivation_allocates_by_atlas_dims(monkeypatch):
    """C2 through the derivation itself: for 1, 9 and 120 frames (120 is the
    largest count of the dance table) every name's derived PNG has exactly
    atlas_dims's size, which is 8 x cell by ceil(frames / 8) x cell. And the
    derivation takes EACH of its two dimensions from atlas_dims, the one rule:
    with atlas_dims made one cell column wider (its height as it was), every
    derived atlas is one cell wider and no taller; with atlas_dims made one
    cell row taller (its width as it was), every derived atlas is one cell
    taller and no wider. Mutations: the derivation's own formula again; an
    allocation that differs at 120 frames; the width alone from r.columns *
    r.cell; the height alone from the row formula (fix 2, M1)."""
    for count in (1, 9, 120):
        for name, png in derive_all(body_of(count, monkeypatch)).items():
            row = pcm.atlas_size(name)
            want = (8 * row.cell, -(-count // 8) * row.cell)
            assert png is not None and pcm.atlas_dims(name, count) == want, (name, count)
            assert rgba(png).size == want, (name, count, rgba(png).size)
    real = pcm.atlas_dims

    def moved(w, t):                               # atlas_dims with one dimension moved by one cell
        return lambda name, frames: (real(name, frames)[0] + w * pcm.atlas_size(name).cell,
                                     real(name, frames)[1] + t * pcm.atlas_size(name).cell)

    for wider, taller in ((1, 0), (0, 1)):
        monkeypatch.setattr(pcm, "atlas_dims", moved(wider, taller))
        for name, png in derive_all(body_of(9, monkeypatch)).items():
            cell = pcm.atlas_size(name).cell
            assert rgba(png).size == ((8 + wider) * cell, (2 + taller) * cell), (name, "width" if wider else "height")


def test_larger_atlases_layout():
    """The larger pair from 80 frames: their dimensions, and cell k is the
    LANCZOS resize of R_k's window at the row's cell, row-major."""
    frames = fx.smooth_frames(80)
    body = fx.container("dance_bounce", frames)
    s = fx.spec()
    card, tile = pcm.derive_larger(s, {}, body, render=fx.fake_render)
    c, t = rgba(card), rgba(tile)
    assert c.size == (3072, 3840) and t.size == (1152, 1440)
    for k in (0, 7, 8, 79):
        col, row = k % 8, k // 8
        for atlas, face, window, cell in ((c, "card", pcm.CARD_WINDOW, 384), (t, "tile", pcm.TILE_WINDOW, 144)):
            want = rgba(fx.fake_render(s, {}, pcm.frame_portrait(frames[k]), face)).crop(window).resize(
                (cell, cell), Image.Resampling.LANCZOS)
            got = atlas.crop((col * cell, row * cell, (col + 1) * cell, (row + 1) * cell))
            assert got.tobytes() == want.tobytes(), (k, face)


def test_larger_caps(monkeypatch):
    """The derivation's half of C4: a larger atlas above its own row's cap is
    None while the other larger size is still returned. What is published,
    what the route answers and the released pair's state are
    test_larger_over_cap_changes_nothing_released's."""
    body = fx.container("dance_bounce", fx.smooth_frames(80))
    card, tile = pcm.derive_larger(fx.spec(), {}, body, render=fx.fake_render)
    rows = list(pcm.LARGER_ATLAS_SIZES)
    monkeypatch.setattr(pcm, "LARGER_ATLAS_SIZES", ((rows[0][:4] + (len(card) - 1,)), rows[1]))
    assert pcm.derive_larger(fx.spec(), {}, body, render=fx.fake_render) == (None, tile)
    monkeypatch.setattr(pcm, "LARGER_ATLAS_SIZES", (rows[0], rows[1][:4] + (len(tile) - 1,)))
    assert pcm.derive_larger(fx.spec(), {}, body, render=fx.fake_render) == (card, None)


# -- the fingerprint and the keys -------------------------------------------------------

def test_fingerprint_input_is_todays(monkeypatch):
    """encoder_params() is the base's string; a change of a larger row's
    values moves that name's cache key alone: motion_fp and the released
    names' keys stay. A change of a released row moves motion_fp (T20)."""
    assert pcm.encoder_params() == BASE_PARAMS
    fp = pcm.motion_fingerprint(RFP)
    keys = {n: pcm.atlas_key(PID, REV, "en", n) for n in ("card", "tile", "card384", "tile144")}
    assert keys["card"] == "atlas/%s/%s/en/card.png" % (PID, REV)
    assert keys["tile"] == "atlas/%s/%s/en/tile.png" % (PID, REV)
    assert keys["card384"].startswith("atlas/%s/%s/en/card384-" % (PID, REV)) and keys["card384"].endswith(".png")
    rows = list(pcm.LARGER_ATLAS_SIZES)
    for i, change in ((0, (rows[0][:4] + (rows[0][4] + 1,))), (1, (rows[1][:3] + (rows[1][3], rows[1][4] - 1)))):
        moved = list(rows)
        moved[i] = change
        monkeypatch.setattr(pcm, "LARGER_ATLAS_SIZES", tuple(moved))
        assert pcm.encoder_params() == BASE_PARAMS and pcm.motion_fingerprint(RFP) == fp
        now = {n: pcm.atlas_key(PID, REV, "en", n) for n in keys}
        name = rows[i][0]
        assert now[name] != keys[name], name
        assert {n: k for n, k in now.items() if n != name} == {n: k for n, k in keys.items() if n != name}
    monkeypatch.setattr(pcm, "LARGER_ATLAS_SIZES", tuple(rows))
    assert {n: pcm.atlas_key(PID, REV, "en", n) for n in keys} == keys


DIGEST_FIELDS = {
    "name": ("name", "card385"),
    "face": ("face", "tile"),
    "window": ("window", (81, 150, 670, 740)),
    "cell": ("cell", 385),
    "columns": ("columns", 7),
    "cap": ("cap", (27 << 20) + 1),
}


@pytest.mark.parametrize("field", sorted(DIGEST_FIELDS) + ["encoder"])
def test_size_digest_moves_with(field, monkeypatch):
    """C6, one case a field: the digest of the card384 row moves when that one
    field moves -- name, face, window, cell, columns, cap -- and when the
    encoder parameters it hashes move; the released names' keys stay. For
    every field but the name (which is in the key's text as well) the
    card384 key moves through the digest alone. Mutations: the digest without
    each field, one at a time."""
    row = pcm.atlas_size("card384")
    before = pcm.size_digest(row)
    released = {n: pcm.atlas_key(PID, REV, "en", n) for n in ("card", "tile")}
    if field == "encoder":
        real = pcm.encoder_params
        monkeypatch.setattr(pcm, "encoder_params", lambda: real() + ";moved")
        moved = row
    else:
        attr, value = DIGEST_FIELDS[field]
        moved = row._replace(**{attr: value})
    assert pcm.size_digest(moved) != before, field
    if field != "name":
        monkeypatch.setattr(pcm, "atlas_size", lambda name: moved if name == "card384" else pcm.atlas_table().get(name))
        key = pcm.atlas_key(PID, REV, "en", "card384")
        assert key == "atlas/%s/%s/en/card384-%s.png" % (PID, REV, pcm.size_digest(moved)), field
        assert key != "atlas/%s/%s/en/card384-%s.png" % (PID, REV, before), field
    assert {n: pcm.atlas_key(PID, REV, "en", n) for n in ("card", "tile")} == released, field


def test_unknown_names_and_job_keys():
    """A name the table does not know has no key (the route's 404 before any
    read); the released pair's job key and call are today's, a larger name's
    job is its own group."""
    for name in ("nosuch", "card383", "card512", "", None, "CARD", "card384 "):
        assert pcm.atlas_key(PID, REV, "en", name) is None, name
    assert pcm.atlas_key("not-a-print", REV, "en", "card384") is None
    assert pcm.job_key(PID, REV, "en") == pcm.job_key(PID, REV, "en", "card") == "atlas/%s/%s/en" % (PID, REV)
    assert pcm.job_key(PID, REV, "en", "tile144") == "atlas/%s/%s/en/larger" % (PID, REV)
    assert pcm.job_args("card") == () and pcm.job_args("tile") == () and pcm.job_args("card384") == ("larger",)


# -- the route, driven through main.py's handler -------------------------------------------

F = 16                                   # frames of the route's print


def pid(i):
    return "%08d-0000-4000-8000-000000000000" % i


class _Rows:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class _Db:
    """A session whose every statement is the print row read, recorded."""

    def __init__(self, row, log):
        self.row, self.log = row, log

    async def execute(self, *_a, **_k):
        self.log.append("db")
        return _Rows(self.row)

    async def rollback(self):
        pass


class RouteEnv:
    """main.pc_face_motion_atlas and its job, main._pc_motion_atlas_job, with
    what this run cannot reach stood in for: the print row (its motion is F
    smooth fixture frames, its revision REV), the renderer gate and context,
    the fixture renderer in place of the real one, and the worker process run
    in this process. The store, the scheduler and the refusal memo are fresh
    and real. Every row read ("db"), store read ("read") and job submission
    ("submit") is recorded in order. The derivation's renderer and clock are
    the attributes render and clock, so a case can stand in a slow render."""

    def __init__(self, monkeypatch, root, cap_bytes=pcm.MOTION_CACHE_CAP_BYTES,
                 larger_cap_bytes=pcm.MOTION_LARGER_CACHE_CAP_BYTES):
        import main
        self.main = main
        self.log = []
        self.row = {"m_bytes": fx.container("dance_sizesroute", fx.smooth_frames(F))}
        monkeypatch.setitem(pcm.MOTION_TABLE[pcm.MOTION_RECIPE], "dance_sizesroute", (50, F))
        self.cache = pcm.MotionCache(root, cap_bytes=cap_bytes, larger_cap_bytes=larger_cap_bytes)
        self.sched = pcm.MotionScheduler()
        self.memo = pcm.GroupMemo()
        read, submit = self.cache.read, self.sched.submit

        def recorded_read(key):
            self.log.append("read")
            return read(key)

        def recorded_submit(key, address, run):
            self.log.append("submit")
            return submit(key, address, run)

        self.cache.read, self.sched.submit = recorded_read, recorded_submit
        base, larger = pcm.derive_atlases, pcm.derive_larger
        self.render, self.clock = fx.fake_render, time.monotonic

        async def in_process(fn, *args):
            return fn(*args)

        async def face_ctx(_db, _locale):
            return {"labels": {}, "renderer_fp": RFP}

        @contextlib.asynccontextmanager
        async def session():
            yield _Db(self.row, self.log)

        monkeypatch.setattr(main, "_pc_motion_cache", self.cache)
        monkeypatch.setattr(main, "_pc_motion_jobs", self.sched)
        monkeypatch.setattr(pcm, "TOO_LARGE", self.memo)
        monkeypatch.setattr(pcm, "in_motion_pool", in_process)
        monkeypatch.setattr(pcm, "derive_atlases", lambda s, lb, c, deadline=None: base(
            s, lb, c, deadline=deadline, clock=self.clock, render=self.render))
        monkeypatch.setattr(pcm, "derive_larger", lambda s, lb, c, deadline=None: larger(
            s, lb, c, deadline=deadline, clock=self.clock, render=self.render))
        monkeypatch.setattr(main, "_pc_require_renderer", lambda: None)
        monkeypatch.setattr(main, "_pc_face_ctx", face_ctx)
        monkeypatch.setattr(main, "_pc_motion_rev_of", lambda _row, _ctx: (fx.spec(), REV, REV))
        monkeypatch.setattr(main, "_pc_motion_expect", lambda _row: ("expect",))
        monkeypatch.setattr(main, "_pc_motion_sessions", lambda: session)

    def handler(self, name, address="10.0.0.1", print_id=PID):
        """The atlas handler's coroutine for one request."""
        request = types.SimpleNamespace(client=types.SimpleNamespace(host=address))
        return self.main.pc_face_motion_atlas(request, print_id, REV, "en", name, db=_Db(self.row, self.log))

    def call(self, name, address="10.0.0.1", print_id=PID):
        """(status, body) of one atlas request, in an event loop of its own:
        a 200's PNG bytes, or a refusal's status and detail."""
        from fastapi import HTTPException
        try:
            resp = asyncio.run(self.handler(name, address, print_id))
        except HTTPException as exc:
            return exc.status_code, exc.detail
        return resp.status_code, resp.body


def test_route_answers_an_unknown_name_as_before(monkeypatch, tmp_path):
    """C3: a name the table does not know -- other sizes, case and space
    variants, a larger name with a digest -- is 404 "Not found" with NO row
    read, NO store read and NO job before it (the base's answer to card384,
    measured). The four known names take the intended path: the row read
    first, then the store, then their job, and a 200 PNG of their own
    dimensions -- an exception is no pass. Mutation: a store read before the
    shape check."""
    env = RouteEnv(monkeypatch, str(tmp_path / "motion"))
    for name in ("nosuch", "card512", "tile96", "CARD", "card384 ", "Tile144", "card384-0123456789abcdef"):
        del env.log[:]
        assert env.call(name) == (404, "Not found"), name
        assert env.log == [], (name, env.log)
    for name in ("card", "tile", "card384", "tile144"):
        del env.log[:]
        status, body = env.call(name)
        assert status == 200, (name, status, body)
        assert rgba(body).size == pcm.atlas_dims(name, F), name
        assert env.log[:2] == ["db", "read"], (name, env.log)
    assert [k for k, _a in env.sched.started] == [pcm.job_key(PID, REV, "en", "card"),
                                                 pcm.job_key(PID, REV, "en", "card384")]


def test_larger_over_cap_changes_nothing_released(monkeypatch, tmp_path):
    """C4 and 3f through the route: with the released group's store full (its
    files the oldest) and its refusal memo full (4096 keys), card384 over its
    cap answers 404 motion_too_large -- at once and from memory the second
    time -- its sibling tile144 is published and answers 200 with the derived
    bytes, both in the LARGER group's budget and memo; every released file and
    every released memo key is still there, and card and tile then answer 200
    by their own job. Mutations: one store budget again; one memo again."""
    monkeypatch.setitem(pcm.MOTION_TABLE[pcm.MOTION_RECIPE], "dance_sizesroute", (50, F))
    body = fx.container("dance_sizesroute", fx.smooth_frames(F))
    card, tile = pcm.derive_atlases(fx.spec(), {}, body, render=fx.fake_render)
    card384, tile144 = pcm.derive_larger(fx.spec(), {}, body, render=fx.fake_render)
    half = (len(card) + len(tile) + 1) // 2
    # the released budget is exactly full; the larger budget holds tile144 and no byte more
    env = RouteEnv(monkeypatch, str(tmp_path / "motion"), cap_bytes=2 * half, larger_cap_bytes=len(tile144))
    rows = list(pcm.LARGER_ATLAS_SIZES)
    monkeypatch.setattr(pcm, "LARGER_ATLAS_SIZES", (rows[0][:4] + (len(card384) - 1,), rows[1]))
    stored = [pcm.atlas_key(pid(i), REV, "en", "card") for i in (1, 2)]
    for key in stored:
        env.cache.publish(key, b"r" * half)
    refused = [pcm.atlas_key(pid(i), REV, "en", "tile") for i in range(10, 10 + 4096)]
    for key in refused:
        env.memo.add(key)
    k384, k144 = (pcm.atlas_key(PID, REV, "en", n) for n in ("card384", "tile144"))

    assert env.call("card384") == (404, {"error": "motion_too_large"})
    assert k384 in env.memo.memos["larger"] and k384 not in env.memo.memos["base"]
    assert env.cache.keys() == set(stored) | {k144}
    assert env.cache.bytes_held("base") == 2 * half and env.cache.bytes_held("larger") == len(tile144)
    assert all(key in env.memo for key in refused)
    started = len(env.sched.started)
    assert env.call("card384") == (404, {"error": "motion_too_large"}) and len(env.sched.started) == started
    assert env.call("tile144") == (200, tile144) and len(env.sched.started) == started
    assert env.cache.keys() == set(stored) | {k144} and all(key in env.memo for key in refused)
    for name in ("card", "tile"):
        status, body = env.call(name)
        assert status == 200 and rgba(body).size == pcm.atlas_dims(name, F), name


# -- the sharpness measure -----------------------------------------------------------------

def _mean_abs(a, b):
    da, db = a.tobytes(), b.tobytes()
    assert len(da) == len(db)
    return sum(abs(x - y) for x, y in zip(da, db)) / float(len(da))


def test_larger_cells_are_sharper_where_drawn():
    """For a fixture frame with fine detail through the real renderer: the
    face's own window resized (LANCZOS) to the size it is drawn at on the
    reference is the still's picture there; the larger cell and the released
    cell, each resized there by a bilinear stretch (the overlay's filter),
    are compared with it by the mean absolute difference of the RGBA bytes.
    The larger cell is nearer, for the card and for the tile. Mutation: the
    larger card cell made smaller than the released one."""
    body = fx.container("dance_bounce", [detail_frame(0)] * 80)
    old = pcm.derive_atlases(fx.spec(), {}, body)
    new = pcm.derive_larger(fx.spec(), {}, body)
    portrait = pcm.frame_portrait(detail_frame(0))
    for i, (face, window) in enumerate((("card", pcm.CARD_WINDOW), ("tile", pcm.TILE_WINDOW))):
        drawn = DRAWN[face]
        ref = rgba(pc_face.render_face(fx.spec(), {}, portrait, face)).crop(window).resize(
            (drawn, drawn), Image.Resampling.LANCZOS)
        old_cell, new_cell = pcm.atlas_size(face).cell, pcm.atlas_size(pcm.group_names("larger")[i]).cell
        old_img = rgba(old[i]).crop((0, 0, old_cell, old_cell)).resize((drawn, drawn), Image.Resampling.BILINEAR)
        new_img = rgba(new[i]).crop((0, 0, new_cell, new_cell)).resize((drawn, drawn), Image.Resampling.BILINEAR)
        e_old, e_new = _mean_abs(old_img, ref), _mean_abs(new_img, ref)
        print("sharpness %s drawn %d: released cell %d MAE %.3f, larger cell %d MAE %.3f"
              % (face, drawn, old_cell, e_old, new_cell, e_new))
        assert e_new < e_old, (face, e_old, e_new)


# -- /health's motion_size_build ---------------------------------------------------------------

class _DownSession:
    async def execute(self, *a, **k):
        raise OSError("motion_size_build: the database is down")

    async def rollback(self):
        pass


def test_health_carries_the_build_marker_on_both_arms():
    """motion_size_build: the literal 1 on both health_check arms (a literal,
    so the health route's closure gains no binding), required by the schema."""
    import main
    import schemas
    with open(main.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    (health,) = [n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "health_check"]
    (tried,) = [n for n in ast.walk(health) if isinstance(n, ast.Try)]
    up = [ast.unparse(k.value) for s in tried.body for k in ast.walk(s)
          if isinstance(k, ast.keyword) and k.arg == "motion_size_build"]
    down = [ast.unparse(k.value) for h in tried.handlers for k in ast.walk(h)
            if isinstance(k, ast.keyword) and k.arg == "motion_size_build"]
    assert up == ["1"] and down == ["1"]
    field = schemas.HealthResponse.model_fields.get("motion_size_build")
    assert field is not None and field.annotation is int and field.is_required()
    answer = asyncio.run(main.health_check(db=_DownSession())).model_dump()
    assert answer["status"] == "degraded" and answer["motion_size_build"] == 1, answer
    answer.pop("motion_size_build")
    with pytest.raises(pydantic.ValidationError):
        schemas.HealthResponse(**answer)


# -- fix 1: every bounded thing counted by group -----------------------------------------------

def L(i):
    return pcm.job_key(pid(i), REV, "en", "card384")


def R(i):
    return pcm.job_key(pid(i), REV, "en")


async def settle(turns=20):
    for _ in range(turns):
        await asyncio.sleep(0)


def gated(order, name, gate):
    async def go():
        order.append(name)
        await gate.wait()
        return name
    return go


def test_groups_of_keys():
    """The group each key counts in: a larger name's job key and stored file
    are "larger"; the released pair's, the preview GIF's and any other key
    are "base". Every name of the table maps to its row's group."""
    for name, row in pcm.atlas_table().items():
        assert pcm.job_group(pcm.job_key(PID, REV, "en", name)) == row.group, name
        assert pcm.cache_group(pcm.atlas_key(PID, REV, "en", name)) == row.group, name
    preview = pcm.preview_key(PID, REV, "en")
    assert pcm.job_group(preview) == "base" and pcm.cache_group(preview) == "base"
    for key in ("gif/a/r/en/card.gif", "atlas/a/r/en/card.png", "k1", "", None):
        assert pcm.job_group(key) == "base" and pcm.cache_group(key) == "base", key
    assert pcm.ATLAS_GROUPS == ("base", "larger")


def test_admission_counts_by_group():
    """3a: the larger group has its own two counters. One address with two
    larger jobs in flight still gets its two released jobs (the round's case
    that answered 503 motion_busy), and the reverse; sixteen larger jobs in
    all leave the released group its own sixteen, and the reverse. Each
    group's seventeenth, and each group's third from one address, is refused.
    A join of a key in flight takes no permit in EITHER group, from the
    address at its bound and from another address. Mutations: the permits
    shared again (admission counts both groups); a permit charged when a
    larger key is joined (fix 2, (a))."""
    async def scenario(first, second):
        sched = pcm.MotionScheduler()
        gate = asyncio.Event()
        order, futs = [], []
        for make in (first, second):                 # one address, two of each group
            futs += [sched.submit(make(0 + n), "A", gated(order, make(0 + n), gate)) for n in (0, 1)]
            with pytest.raises(pcm.MotionBusy):
                sched.submit(make(2), "A", gated(order, make(2), gate))
            group = pcm.job_group(make(0))           # joins: the same future, no permit taken
            assert sched.submit(make(0), "A", gated(order, "join", gate)) is futs[-2]
            assert sched.submit(make(1), "J", gated(order, "join", gate)) is futs[-1]
            assert sched.held("A", group) == 2 and sched.held("J", group) == 0 and sched.total(group) == 2, group
        assert sched.held("A", "base") == 2 and sched.held("A", "larger") == 2
        for make in (first, second):                 # every address: sixteen of each group
            futs += [sched.submit(make(100 + i), "B%d" % (i // 2), gated(order, make(100 + i), gate))
                     for i in range(14)]
            with pytest.raises(pcm.MotionBusy):
                sched.submit(make(200), "Z", gated(order, make(200), gate))
        assert sched.total("base") == 16 and sched.total("larger") == 16 and sched.total() == 32
        gate.set()
        assert len(await asyncio.gather(*futs)) == 32
        assert sched.total() == 0 and not sched._inflight
    asyncio.run(scenario(L, R))
    asyncio.run(scenario(R, L))


def test_released_first_and_the_one_running_bound():
    """3b and 3c: the one larger job that runs is never interrupted; when it
    ends, a waiting released job starts before every waiting larger job, and
    a released job that arrives while released work runs goes before them
    too (E7: a larger job can wait while released jobs keep arriving). So a
    released job waits for the one running larger job at most, never behind a
    larger job that only waits. Mutation: released-first removed."""
    async def scenario():
        sched = pcm.MotionScheduler()
        order, gates = [], {}

        def job(name):
            gate = gates[name] = asyncio.Event()

            async def go():
                order.append(name)
                await gate.wait()
                return name
            return go

        sched.submit(L(0), "A", job("L0"))
        await settle()
        sched.submit(L(1), "B", job("L1"))
        sched.submit(L(2), "C", job("L2"))
        sched.submit(R(0), "D", job("R0"))
        await settle()
        assert order == ["L0"]
        gates["L0"].set()
        await settle()
        assert order == ["L0", "R0"]
        sched.submit(R(1), "B", job("R1"))
        gates["R0"].set()
        await settle()
        assert order == ["L0", "R0", "R1"]
        for name in ("R1", "L1", "L2"):
            gates[name].set()
            await settle()
        assert order == ["L0", "R0", "R1", "L1", "L2"] and sched.total() == 0
    asyncio.run(scenario())


@pytest.mark.parametrize("group", pcm.ATLAS_GROUPS)
def test_larger_job_stops_at_its_deadline(group, monkeypatch):
    """3c's bound, run for EACH group's job: the larger job is the released
    job's derivation over the larger rows, with the same deadline checked
    after every frame render AND after every encode step. A slow render stops
    the job one step past JOB_DEADLINE_S at most; an atlas encode that moves
    the clock past the deadline stops the job at that encode's check, before
    the next atlas is encoded (each frame's own portrait encode, in
    frame_portrait, keeps its speed: the check after it is the render loop's).
    That the route's job passes its deadline in is
    test_route_failed_job_gives_its_group_permit_back's. Mutation: the encode
    step's check removed (fix 2, (c))."""
    derive = pcm.derive_atlases if group == "base" else pcm.derive_larger
    clock = [1000.0]
    renders = []

    def slow(spec, labels, png, size):
        renders.append(size)
        clock[0] += 70.0
        return fx.fake_render(spec, labels, png, size)

    body = fx.container("dance_bounce", fx.smooth_frames(80))
    with pytest.raises(pcm.MotionDeadline):
        derive(fx.spec(), {}, body, deadline=clock[0] + pcm.JOB_DEADLINE_S, clock=lambda: clock[0], render=slow)
    assert renders == ["card", "tile"], renders

    encode, encoded = pc_face._encode_rgba, []
    atlases = {pcm.atlas_dims(name, 1) for name in pcm.group_names(group)}

    def slow_encode(image):                       # an atlas encode alone moves the clock past the deadline
        if image.size in atlases:
            encoded.append(image.size)
            clock[0] += pcm.JOB_DEADLINE_S + 1.0
        return encode(image)

    monkeypatch.setattr(pc_face, "_encode_rgba", slow_encode)
    clock[0] = 1000.0
    with pytest.raises(pcm.MotionDeadline):
        derive(fx.spec(), {}, body_of(1, monkeypatch), deadline=clock[0] + pcm.JOB_DEADLINE_S,
               clock=lambda: clock[0], render=fx.fake_render)
    assert encoded == [pcm.atlas_dims(pcm.group_names(group)[0], 1)], encoded


class _BaseScheduler:
    """The REFERENCE: MotionScheduler's admission and order of work as they
    stood at the base a07b60b5 (submit, _drain and _finish, word for word but
    for the failure memo and the cancel branch, which no case here reaches)."""

    def __init__(self, jobs_max=16, per_address=2):
        self.jobs_max, self.per_address = jobs_max, per_address
        self._inflight, self._held, self._queues = {}, {}, {}
        self._ring = collections.deque()
        self._total = 0
        self._pump = None

    def total(self):
        return self._total

    def submit(self, key, address, run):
        fut = self._inflight.get(key)
        if fut is not None:
            return fut
        if self._total >= self.jobs_max or self._held.get(address, 0) >= self.per_address:
            raise pcm.MotionBusy()
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._inflight[key] = fut
        self._held[address] = self._held.get(address, 0) + 1
        self._total += 1
        queue = self._queues.get(address)
        if queue is None:
            queue = self._queues[address] = collections.deque()
            self._ring.append(address)
        queue.append((key, run, fut))
        if self._pump is None or self._pump.done():
            self._pump = loop.create_task(self._drain())
        return fut

    async def _drain(self):
        while self._ring:
            address = self._ring.popleft()
            queue = self._queues[address]
            key, run, fut = queue.popleft()
            if queue:
                self._ring.append(address)
            else:
                del self._queues[address]
            try:
                outcome = await run()
            except Exception as ex:
                outcome = ("failed", type(ex).__name__)
            self._inflight.pop(key, None)
            self._total -= 1
            left = self._held.get(address, 0) - 1
            if left > 0:
                self._held[address] = left
            else:
                self._held.pop(address, None)
            if not fut.done():
                fut.set_result(outcome)


async def _drive(sched, ops):
    """Apply `ops` -- ("submit", key, address) or ("end",), which lets the
    running job finish -- then let every job finish. Returns (answers, the
    order the jobs started in)."""
    order, running, answers = [], [], []

    def job(name):
        gate = asyncio.Event()

        async def go():
            order.append(name)
            running.append(gate)
            await gate.wait()
            return name
        return go

    for n, op in enumerate(ops):
        if op[0] == "submit":
            _, key, address = op
            before = sched._inflight.get(key)
            try:
                fut = sched.submit(key, address, job("%s#%d" % (key, n)))
                answers.append("join" if fut is before else "new")
            except pcm.MotionBusy:
                answers.append("busy")
        elif running:
            running.pop(0).set()
        await settle()
    for _ in range(len(ops) + 1):
        if sched.total() == 0:
            break
        if running:
            running.pop(0).set()
        await settle()
    assert sched.total() == 0
    return answers, order


@pytest.mark.parametrize("group", pcm.ATLAS_GROUPS)
def test_base_order_without_larger_jobs(group):
    """3b's control, run for EACH group alone: with no job of the other group
    waiting or running, the group's order of work is the base's, job for job.
    Seeded runs of the group's submissions (joins, refusals at both bounds,
    refills, several addresses) and job ends go to the scheduler and to the
    base's own scheduler code (_BaseScheduler; the larger group's two limits
    are the base's 16 and 2): the answers (new, join, busy) and the order the
    jobs start in are equal. Then the same after a job of the other group has
    come and gone. Mutations: an address with more work served first (the
    ring's order); and, red for the larger group alone, a larger address put
    back at the front of its ring and a permit charged when a larger key is
    joined (fix 2, (b) and (a))."""
    make, other = (R, L) if group == "base" else (L, R)
    for seed in range(6):
        rnd = random.Random(seed)
        ops = []
        for _ in range(240):
            if rnd.random() < 0.65:
                ops.append(("submit", make(rnd.randrange(40)), "10.0.0.%d" % rnd.randrange(12)))
            else:
                ops.append(("end",))
        want = asyncio.run(_drive(_BaseScheduler(), ops))
        got = asyncio.run(_drive(pcm.MotionScheduler(), ops))
        assert got == want, (group, seed)
        assert want[0].count("busy") > 0 and want[0].count("join") > 0, (group, seed)

    async def after_other(ops):
        sched = pcm.MotionScheduler()
        gate = asyncio.Event()
        gate.set()
        assert await sched.submit(other(0), "10.0.0.1", gated([], "O0", gate)) == "O0"
        assert sched.total() == 0
        return await _drive(sched, ops)

    ops = [("submit", make(i % 7), "10.0.0.%d" % (i % 3)) if i % 3 else ("end",) for i in range(60)]
    assert asyncio.run(after_other(ops)) == asyncio.run(_drive(_BaseScheduler(), ops)), group


@pytest.mark.parametrize("group", pcm.ATLAS_GROUPS)
def test_store_budgets_by_group(group, tmp_path):
    """3d: two budgets and two orders of deletion. Larger files over their own
    budget delete the oldest LARGER files, never the released ones though
    those are older; a publish deletes files of its own group alone, least
    recently published or read first, as at the base. Run for EACH group: a
    read renews that group's oldest file, so the group's next publish (a
    preview GIF for the released group, a larger atlas for the larger group)
    deletes the file after it, never the file read and never a file of the
    other group; a restart finds each file's group again. The defaults: 1 GiB
    each, 2 GiB in all (E8). Mutations: one budget again (one order of
    deletion over every file); the recency update left out for larger reads
    (fix 2, (d): red for the larger group alone)."""
    root = str(tmp_path / "motion")
    cache = pcm.MotionCache(root, cap_bytes=3000, larger_cap_bytes=2000)
    released = [pcm.atlas_key(pid(i), REV, "en", "card") for i in range(3)]
    larger = [pcm.atlas_key(pid(i), REV, "en", "card384") for i in range(5)]
    for key in released:
        cache.publish(key, b"r" * 1000)
    for key in larger[:4]:
        cache.publish(key, b"l" * 1000)
    assert cache.keys() == set(released) | set(larger[2:4])
    assert cache.bytes_held("base") == 3000 and cache.bytes_held("larger") == 2000 and cache.bytes_held() == 5000
    if group == "base":
        cache.read(released[0])                            # released[0] is now the newest released file
        cache.publish(pcm.preview_key(PID, REV, "en"), b"p" * 1000)
        assert cache.keys() == {released[0], released[2], pcm.preview_key(PID, REV, "en")} | set(larger[2:4])
        assert not os.path.exists(cache.path(released[1])) and os.path.exists(cache.path(larger[2]))
    else:
        cache.read(larger[2])                              # larger[2] is now the newest larger file
        cache.publish(larger[4], b"l" * 1000)
        assert cache.keys() == set(released) | {larger[2], larger[4]}
        assert not os.path.exists(cache.path(larger[3])) and os.path.exists(cache.path(released[0]))
    again = pcm.MotionCache(root, cap_bytes=3000, larger_cap_bytes=2000)
    assert again.bytes_held("base") == 3000 and again.bytes_held("larger") == 2000
    assert pcm.MotionCache(root).caps == {"base": 1 << 30, "larger": 1 << 30}
    assert pcm.MOTION_CACHE_CAP_BYTES + pcm.MOTION_LARGER_CACHE_CAP_BYTES == 2 << 30


def test_a_failed_row_read_gives_its_group_permit_back(monkeypatch, tmp_path):
    """Q2's case, for each group: a job whose row read raises (as the pool's
    30 s wait for a connection ends in an exception) gives its group's permit
    back, leaves the other group's counts as they were, and the next job of
    each group runs; its key answers failed from memory. Through the route: a
    larger request whose job's row read raises answers 503 motion_failed with
    every count back at zero, and the released pair then answers 200.
    Mutation: the permit kept on the failure path."""
    async def scenario(fail, other, group, other_group):
        sched = pcm.MotionScheduler()
        order, gates = [], {}

        def job(name, raises=False):
            gate = gates[name] = asyncio.Event()

            async def go():
                order.append(name)
                await gate.wait()
                if raises:
                    raise OSError("the row read: no pooled connection")
                return name
            return go

        sched.submit(fail(0), "A", job("F", raises=True))
        await settle()
        assert order == ["F"] and sched.held("A", group) == 1
        others = [sched.submit(other(i), "A", job("O%d" % i)) for i in (0, 1)]
        assert sched.held("A", other_group) == 2 and sched.total(other_group) == 2
        gates["F"].set()
        await settle()
        assert sched.held("A", group) == 0 and sched.total(group) == 0, "the failed job's permit"
        assert sched.held("A", other_group) == 2 and sched.total(other_group) == 2, "the other group's counts"
        assert sched.failed_for(fail(0)) > 0 and order == ["F", "O0"]
        nxt = sched.submit(fail(1), "A", job("N"))              # the failed group's permits are free again
        for name in ("O0", "O1", "N"):
            gates[name].set()
            await settle()
        # the released group's next job goes first, as the order rule says
        want = ["F", "O0", "N", "O1"] if group == "base" else ["F", "O0", "O1", "N"]
        assert order == want and await nxt == "N" and len(await asyncio.gather(*others)) == 2
        assert sched.total() == 0
    asyncio.run(scenario(L, R, "larger", "base"))
    asyncio.run(scenario(R, L, "base", "larger"))

    env = RouteEnv(monkeypatch, str(tmp_path / "motion"))
    good = env.main._pc_motion_sessions

    def no_connection():
        raise OSError("the row read: no pooled connection")
    monkeypatch.setattr(env.main, "_pc_motion_sessions", lambda: no_connection)
    status, detail = env.call("card384")
    assert status == 503 and detail["error"] == "motion_failed", (status, detail)
    assert env.sched.total() == 0 and env.sched.held("10.0.0.1", "larger") == 0
    monkeypatch.setattr(env.main, "_pc_motion_sessions", good)
    assert env.call("card")[0] == 200 and env.call("tile")[0] == 200


def test_memo_by_group():
    """3e: one refusal memo a group, each with the base's capacity (4096) and
    rule (the oldest added goes first; adding a key again renews it; a lookup
    does not renew), the rule checked in EACH group's memo. Larger keys added
    past the larger memo's capacity remove larger keys alone: every one of
    4096 released keys stays. Mutations: one memo again; the renewal on a
    repeated addition suppressed (fix 2, (e))."""
    memo = pcm.GroupMemo()
    assert sorted(memo.memos) == ["base", "larger"] and all(m.cap == 4096 for m in memo.memos.values())
    released = [pcm.atlas_key(pid(i), REV, "en", "tile") for i in range(4096)]
    for key in released:
        memo.add(key)
    larger = [pcm.atlas_key(pid(i), REV, "en", "tile144") for i in range(4100)]
    for key in larger:
        memo.add(key)
    assert all(key in memo for key in released)
    assert [key in memo for key in larger[:5]] == [False, False, False, False, True]
    for keys, new in ((released, (pcm.preview_key(PID, REV, "en"), pcm.atlas_key(pid(5000), REV, "en", "tile"))),
                      (larger[4:], tuple(pcm.atlas_key(pid(i), REV, "en", "tile144") for i in (5000, 5001)))):
        assert keys[0] in memo                             # a lookup does not renew it ...
        memo.add(new[0])
        assert keys[0] not in memo and keys[1] in memo     # ... the oldest added goes first
        memo.add(keys[1])                                  # adding a key again renews it
        memo.add(new[1])
        assert keys[1] in memo and keys[2] not in memo and keys[3] in memo, "the key added again"


# -- fix 2: each exit and each departure through main's route, by its group's counts ----------------------------

@pytest.mark.parametrize("exit,name", [("deadline", "card"), ("deadline", "card384"),
                                       ("publish", "card"), ("publish", "card384")])
def test_route_failed_job_gives_its_group_permit_back(exit, name, monkeypatch, tmp_path):
    """(c) and (f) through main's route, for each group: a job that fails by
    its deadline (a render that moves the derivation's clock 70 s, so the
    job's own JOB_DEADLINE_S passes at its second render) or at its
    publication (the store's rename is refused: a directory stands at the
    file's path) answers 503 motion_failed, publishes nothing and gives its
    group's permit back: every count of both groups is zero. Its key then
    answers motion_failed from memory with no new job, and the next job of its
    group (another print) and the other group's job answer 200. The deadline
    exit shows that the route's job passes its deadline into the derivation
    in both groups. Mutations: deadline=None passed for larger jobs; the
    permit kept for a larger job that fails by its deadline; the permit kept
    for a failure at publication."""
    env = RouteEnv(monkeypatch, str(tmp_path / "motion"))
    other = "card384" if pcm.atlas_size(name).group == "base" else "card"
    renders = []
    if exit == "deadline":
        skew = [0.0]

        def slow(spec, labels, png, size):
            renders.append(size)
            skew[0] += 70.0
            return fx.fake_render(spec, labels, png, size)
        env.render, env.clock = slow, lambda: time.monotonic() + skew[0]
    else:
        blocker = env.cache.path(pcm.atlas_key(PID, REV, "en", name))
        os.makedirs(blocker)
        open(os.path.join(blocker, "blocker.txt"), "w").close()   # a directory that is not empty
    status, detail = env.call(name)
    assert (status, detail) == (503, {"error": "motion_failed", "retry_after": int(pcm.FAILED_HOLD_S)}), (exit, name)
    assert renders == (["card", "tile"] if exit == "deadline" else []), renders
    assert env.sched.total() == 0 and env.sched._held == {}, (exit, name, env.sched._held)
    assert env.cache.keys() == set(), env.cache.keys()
    started = len(env.sched.started)
    assert env.call(name)[0] == 503 and len(env.sched.started) == started
    env.render, env.clock = fx.fake_render, time.monotonic
    for n, print_id in ((name, pid(7)), (other, PID)):
        status, body = env.call(n, print_id=print_id)
        assert status == 200 and rgba(body).size == pcm.atlas_dims(n, F), (exit, n, status)
    assert env.sched.total() == 0 and env.sched._held == {}


@pytest.mark.parametrize("name", ["card", "card384"])
def test_route_waiter_that_goes_away_leaves_its_job(name, monkeypatch, tmp_path):
    """(f) through main's route, for each group, in one event loop: a request
    that goes away while its job runs -- the client leaves (its task is
    cancelled), or a joined request's wait ends (503 motion_pending) -- neither
    ends the shared job nor changes a count: the job holds its group's one
    permit while it runs and gives it back when it exits, its atlases are
    published, and the next request answers 200 from the store with no new
    job. Mutations: the permit kept when a larger request is cancelled; the
    permit kept when a larger request's wait ends."""
    from fastapi import HTTPException
    env = RouteEnv(monkeypatch, str(tmp_path / "motion"))
    group = pcm.atlas_size(name).group

    def counts():
        return (env.sched.total(group), env.sched.held("10.0.0.1", group), env.sched.held("10.0.0.2", group),
                env.sched.total() - env.sched.total(group))

    async def until(done):
        for _ in range(500):
            if done():
                return
            await asyncio.sleep(0.01)
        raise AssertionError("not reached within 5 s")

    async def scenario():
        gate = asyncio.Event()

        async def gated_pool(fn, *args):
            await gate.wait()
            return fn(*args)
        monkeypatch.setattr(pcm, "in_motion_pool", gated_pool)
        first = asyncio.ensure_future(env.handler(name, "10.0.0.1"))
        await until(lambda: len(env.sched.started) == 1)
        assert counts() == (1, 1, 0, 0)
        first.cancel()                                     # the client leaves
        with pytest.raises(asyncio.CancelledError):
            await first
        await settle()
        assert counts() == (1, 1, 0, 0), counts()          # the job runs on and keeps its one permit
        monkeypatch.setattr(env.main, "_PC_MOTION_WAIT_S", 0.05)
        with pytest.raises(HTTPException) as refused:      # a joined request's wait ends
            await env.handler(name, "10.0.0.2")
        assert (refused.value.status_code, refused.value.detail["error"]) == (503, "motion_pending")
        assert counts() == (1, 1, 0, 0), counts()          # the join took no permit and gave none back
        gate.set()
        await until(lambda: env.sched.total() == 0)
        assert counts() == (0, 0, 0, 0) and env.sched._held == {}
        assert env.cache.keys() == {pcm.atlas_key(PID, REV, "en", n) for n in pcm.group_names(group)}
        resp = await env.handler(name, "10.0.0.2")
        assert resp.status_code == 200 and rgba(resp.body).size == pcm.atlas_dims(name, F)
        assert len(env.sched.started) == 1                 # from the store: no new job
    asyncio.run(scenario())
