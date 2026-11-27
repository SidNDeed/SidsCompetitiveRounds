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
"""
import ast
import asyncio
import hashlib
import io
import os
import sys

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
    """The dimensions a client checks, for the frame counts the capture
    makes (80 to 120): eight columns, ceil(frames / 8) rows of cells."""
    want = {("card", 80): (2048, 2560), ("tile", 80): (768, 960), ("card384", 80): (3072, 3840),
            ("tile144", 80): (1152, 1440), ("card", 120): (2048, 3840), ("tile", 120): (768, 1440),
            ("card384", 120): (3072, 5760), ("tile144", 120): (1152, 2160), ("card384", 81): (3072, 4224),
            ("tile144", 1): (1152, 144)}
    for (name, frames), dims in want.items():
        assert pcm.atlas_dims(name, frames) == dims, (name, frames)
    assert pcm.atlas_dims("card512", 80) is None and pcm.atlas_dims(None, 80) is None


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
    """A larger atlas above its own cap is None (its key answers 404
    motion_too_large) while the other larger size is still published, and the
    released pair is not touched by a larger row's cap."""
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


def test_route_answers_an_unknown_name_as_before():
    """The atlas route: a name the table does not know is 404 "Not found"
    before any read (the base's answer to card384, measured); a larger name
    passes the shape check (it reaches the next gate, which this run cannot
    pass without a database)."""
    import main
    from fastapi import HTTPException

    def answer(name):
        try:
            asyncio.run(main.pc_face_motion_atlas(None, PID, REV, "en", name, db=None))
        except HTTPException as exc:
            return exc.status_code, exc.detail
        except Exception as exc:  # past the shape check: a gate this run does not set up
            return "past", type(exc).__name__
        return "past", None

    for name in ("nosuch", "card512", "tile96"):
        assert answer(name) == (404, "Not found"), name
    for name in ("card384", "tile144", "card"):
        assert answer(name) != (404, "Not found"), name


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
    """motion_size_build: main._MOTION_SIZE_BUILD (1), bound once at the
    module's end, on both health_check arms, required by the schema."""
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
    assert up == ["_MOTION_SIZE_BUILD"] and down == ["_MOTION_SIZE_BUILD"]
    stores = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "_MOTION_SIZE_BUILD"
              and isinstance(n.ctx, ast.Store)]
    assert len(stores) == 1 and tree.body[-1].targets[0].id == "_MOTION_SIZE_BUILD"
    assert ast.unparse(tree.body[-1].value) == "1"
    field = schemas.HealthResponse.model_fields.get("motion_size_build")
    assert field is not None and field.annotation is int and field.is_required()
    answer = asyncio.run(main.health_check(db=_DownSession())).model_dump()
    assert answer["status"] == "degraded" and answer["motion_size_build"] == 1, answer
    answer.pop("motion_size_build")
    with pytest.raises(pydantic.ValidationError):
        schemas.HealthResponse(**answer)
