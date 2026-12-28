"""A dance card's atlas: the parts of the face that stand still are drawn once.

For each frame the derivation drew the whole face, wrote it as a PNG, read it
back and cut the portrait's window out. Only the portrait moves. Now
`pc_face.FaceWindow` draws everything over the portrait once, cut to the
window, and lays it over each frame. The atlases keep their bytes.

The reference is the renderer as it stood before this change: its head and its tail
word for word, and between them the lines that this change only moved. No
database.
"""
import collections
import inspect
import io
import sys
import time
from pathlib import Path

import pytest
from PIL import Image

API = Path(__file__).resolve().parents[1] / "api"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

import pc_face  # noqa: E402
import pc_motion as pcm  # noqa: E402
import pc_motion_fixtures as fx  # noqa: E402
import pc_signature as sig  # noqa: E402
from pc_pictures_kit import mutant, red  # noqa: E402

FRAMES = 3
SIZES = ("card", "tile")
BADGE = {"top_card": "Poison", "top_card_rgb": (120, 200, 60)}
CASES = {
    "plain": ("common", {}, {}),
    "foil": ("legendary", {"foil": True}, {}),
    "signed": ("rare", {"signed": True}, fx.LABELS_XX),
    "all": ("legendary", dict(BADGE, foil=True, signed=True, subtitle="Champion",
                              sign=sig.signature_style(["nametag_neon_pink", "nametag_italic"])), fx.LABELS_XX),
}
STILL = ("_foil", "_draw_stats", "_draw_badge", "_draw_autograph", "_draw_seal")

HEAD = '''
def face_before(spec, labels, portrait_png, size):
    if size not in ("card", "tile"):
        raise ValueError("size")
    if not isinstance(spec, dict) or spec.get("band") not in BANDS:
        raise ValueError("band")
    scale = 1.0 if size == "card" else 0.5
    output_size = (CARD_W, CARD_H) if size == "card" else (TILE_W, TILE_H)
    band = str(spec["band"])
    colour = tuple(int(value) for value in LAYOUT["colours"]["bands"][band])
    effective = _effective_labels(labels)
    raw_name = "" if spec.get("name") is None else str(spec.get("name"))
    display_name = raw_name or effective["pc.unnamed"]

    body = _asset(f"Base_{band}.png", size).convert("RGBA").copy()

    portrait_rect = _scale_rect(LAYOUT["rects"]["portrait"], scale)
    portrait_edge = PORTRAIT_CARD if size == "card" else PORTRAIT_TILE
    portrait = (_portrait_image(portrait_png, portrait_edge) if portrait_png is not None
                else _emblem_plate(colour, portrait_edge))
    portrait_mask = _rounded_mask(portrait_edge, portrait_edge, _scale_value(28, scale))
    body.paste(portrait, portrait_rect[:2], portrait_mask)

    body = Image.alpha_composite(body, _asset(f"Frame_{band}.png", size).convert("RGBA"))
    body = Image.alpha_composite(body, _asset(f"Plates_{band}.png", size).convert("RGBA"))
    if bool(spec.get("foil")):
        body = _foil(body, size)

'''
TAIL = '''
    body = _clip_rounded(body, _scale_value(40, scale))
    if body.size != output_size:
        raise ValueError("asset_size")
    output = _encode_rgba(body)
    ceiling = 4 << 20 if size == "card" else 1 << 20
    if len(output) > ceiling:
        raise ValueError("face_too_large")
    return output
'''


MOVED = getattr(pc_face, "_face_over", None)        # as imported: a mutant put in its place has no file


def face_before():
    moved = inspect.getsource(MOVED)
    middle = moved[moved.index("    _draw_stats(body, "):moved.rindex("    return body\n")]
    scope = dict(vars(pc_face))
    exec(compile(HEAD + middle + TAIL, "<the renderer before this change>", "exec"), scope)
    return scope["face_before"]


def rgba(png):
    with Image.open(io.BytesIO(png)) as source:
        source.load()
        return source.convert("RGBA")


@pytest.fixture
def body(monkeypatch):
    """A container of FRAMES frames whose content reaches the window's edge;
    the dance table's own rows have 80 frames and more."""
    monkeypatch.setitem(pcm.MOTION_TABLE[pcm.MOTION_RECIPE], "dance_stilltest", (50, FRAMES))
    return fx.container("dance_stilltest", [fx.edge_frame(k / float(FRAMES)) for k in range(FRAMES)])


def _spec(case):
    band, extra, labels = CASES[case]
    return fx.spec(band=band, **extra), labels


def _same(case, body):
    """All four atlases of `case`; the seconds (before, now)."""
    spec, labels = _spec(case)
    old, took = face_before(), [0.0, 0.0]
    for group, derive in (("base", pcm.derive_atlases), ("larger", pcm.derive_larger)):
        made = []
        for i, render in enumerate((old, None)):
            start = time.perf_counter()
            made.append(derive(spec, labels, body, render=render))
            took[i] += time.perf_counter() - start
        for name, was, now in zip(pcm.group_names(group), *made):
            assert was is not None and now == was, ("A5-SAME", case, name)
    return took


@pytest.mark.parametrize("case", tuple(CASES))
def test_an_atlas_keeps_its_bytes(case, body):
    """Plain, foil, signed, and all of it at once: badge, foil, a leaning
    signature with a glow, and another locale's labels."""
    before, now = _same(case, body)
    print("ATLAS-TIME case=%s frames=%d before=%.2fs now=%.2fs" % (case, FRAMES, before, now))


def _once(body, monkeypatch):
    spec, labels = _spec("all")
    seen, encoded = collections.Counter(), pc_face._encode_rgba

    def counted(name):
        real = getattr(pc_face, name)

        def call(*args, **kwargs):
            seen[name] += 1
            return real(*args, **kwargs)
        return call

    def encode(image):
        seen["whole face"] += image.size in ((pc_face.CARD_W, pc_face.CARD_H), (pc_face.TILE_W, pc_face.TILE_H))
        return encoded(image)

    with monkeypatch.context() as patch:
        for name in STILL:
            patch.setattr(pc_face, name, counted(name))
        patch.setattr(pc_face, "_encode_rgba", encode)
        pcm.derive_atlases(spec, labels, body)
    # once for the card and once for the tile, whatever the number of frames
    assert dict(seen) == dict.fromkeys(STILL, 2) | {"whole face": 0}, ("A5-ONCE", dict(seen))


def test_the_parts_that_stand_still_are_drawn_once(body, monkeypatch):
    _once(body, monkeypatch)


def _any_window(size):
    spec, labels = _spec("all")
    old, portrait = face_before(), pcm.frame_portrait(fx.edge_frame(0.25))
    whole = rgba(old(spec, labels, portrait, size))
    square = pc_face._portrait_image(portrait, pc_face.PORTRAIT_CARD if size == "card" else pc_face.PORTRAIT_TILE)
    w, h = whole.size
    for window in ((0, 0, w, h), (0, 0, w // 3, h // 3), (w // 2, h // 2, w, h)):
        got = pc_face.FaceWindow(spec, labels, size, window).draw(square)
        assert got.size == (window[2] - window[0], window[3] - window[1])
        assert got.tobytes() == whole.crop(window).tobytes(), ("A5-WINDOW", size, window)


@pytest.mark.parametrize("size", SIZES)
def test_any_window_is_that_window_of_the_face(size):
    """Not the atlas's window alone: the whole face as one window, so every
    text, chip and the card's own rounded corners are among the steps kept."""
    _any_window(size)


@pytest.mark.parametrize("size", SIZES)
def test_the_face_itself_keeps_its_bytes(size):
    """And what one costs: FACE-TIME is what a landing that moves every card's
    address is reckoned with (each face is drawn anew when it is asked for)."""
    old, portrait = face_before(), pcm.frame_portrait(fx.edge_frame(0.25))
    for case in CASES:
        spec, labels = _spec(case)
        for png in (portrait, None):
            start = time.perf_counter()
            now = pc_face.render_face(spec, labels, png, size)
            took = time.perf_counter() - start
            print("FACE-TIME case=%s size=%s picture=%s %.3fs %d KiB" % (case, size, png is not None, took, len(now) >> 10))
            assert now == old(spec, labels, png, size), ("A5-FACE", case, size, png is None)


# -- the mutants ------------------------------------------------------------------------

def test_a_signature_lost_over_the_window_is_seen(body, monkeypatch):
    monkeypatch.setattr(pc_face, "_face_over", mutant(
        pc_face._face_over, "        _draw_autograph(body, ",
        "        isinstance(body, FaceWindow) or _draw_autograph(body, "))
    red("A5-SAME", lambda: _same("signed", body))


def test_a_foil_lost_over_the_window_is_seen(body, monkeypatch):
    monkeypatch.setattr(pc_face, "_foil", mutant(
        pc_face._foil, "return body.foil(overlay, mask)", "return body"))
    red("A5-SAME", lambda: _same("foil", body))


def test_a_face_drawn_for_each_frame_is_seen(body, monkeypatch):
    monkeypatch.setattr(pcm, "_window_over", mutant(
        pcm._window_over, "    if render is not None:",
        "    render = render or _face.render_face\n    if render is not None:"))
    _same("plain", body)
    red("A5-ONCE", lambda: _once(body, monkeypatch))


def test_corners_left_square_are_seen(monkeypatch):
    monkeypatch.setattr(pc_face.FaceWindow, "__init__", mutant(
        pc_face.FaceWindow.__init__, "if clip.getextrema() != (255, 255):", "if False:"))
    red("A5-WINDOW", lambda: _any_window("card"))
