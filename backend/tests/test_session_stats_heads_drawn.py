"""SESSION-STATS-1, T12 client part, RULING-11 (iii): a tile's head wraps
inside its tile, two rows at most, in every locale.

ONE test DRAWS each locale's longest tile head (the English source and each
bundled catalogue of plugin/I18nCatalogues.cs; a key without a row there shows
its English, as I18n.Tr does) into a tile of the narrowest width the page is
drawn at, with the size the view draws heads in, and holds that it takes at
most two rows and that no row crosses the tile's inner edge. The rows are the
fewest a split at the spaces allows (the greedy fill; SessionReportRules.HeadRows
lays the head the same way and the client harness executes it: its "head (iii)"
cases). The font is the renderer's NotoSans Bold (backend/api/assets/fonts,
placed by the font tool, lesson 637): the game's own label font is measured
only in the game. A drawing test: it runs on the VM under the capped runner.
"""
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from _cs_structure import method_spans, strip_comments_only

REPO = Path(__file__).resolve().parents[2]
PLUGIN = REPO / "plugin"
MODEL = PLUGIN / "SessionReportModel.cs"
VIEW = PLUGIN / "SessionReportView.cs"
CATALOGUES = PLUGIN / "I18nCatalogues.cs"
FONT = REPO / "backend" / "api" / "assets" / "fonts" / "NotoSans-Bold.ttf"

NARROWEST_SCREEN_W = 1280   # the narrowest screen the page is judged at (the stream is 1920)
TILES = 5
ROWS = 2


def _cs_body(path, signature):
    spans = list(method_spans(path, signature))
    assert spans, f"signature not found: {signature}"
    open_brace, end = spans[0]
    return strip_comments_only(path.read_text(encoding="utf-8")[open_brace:end])


def _tile_heads():
    """The five tile heads as BuildSide writes them (catalogue keys)."""
    side = _cs_body(MODEL, "private static MineSide BuildSide(Model m, Envelope env, string id, List<PlayStats> parts)")
    heads = re.findall(r'Label = I18n\.Tr\("([^"]+)"\)', side) + re.findall(r'MsTile\(I18n\.Tr\("([^"]+)"\)', side)
    heads = sorted(set(heads))
    assert len(heads) == TILES, heads
    return heads


def _catalogues():
    """{locale: {English: translation}} for each bundled catalogue."""
    text = CATALOGUES.read_text(encoding="utf-8")
    starts = [(m.start(), m.group(1)) for m in
              re.finditer(r"private static readonly Dictionary<string, string> ([A-Z]{2}) = new", text)]
    assert [n for _, n in starts] == ["ES", "RU", "UK", "SV"], starts
    out = {}
    for i, (at, name) in enumerate(starts):
        part = text[at:starts[i + 1][0] if i + 1 < len(starts) else len(text)]
        rows = re.findall(r'\["((?:[^"\\]|\\.)*)"\] = "((?:[^"\\]|\\.)*)"', part)
        out[name.lower()] = {k: v for k, v in rows}
    return out


def _view_geometry():
    """The head's size (stSmall), the tiles' gap and the head row's inner
    width at the narrowest screen, read from the view's own constants."""
    view = strip_comments_only(VIEW.read_text(encoding="utf-8"))
    size = int(re.search(r"stSmall = Mk\((\d+), TextAnchor\.MiddleLeft, FontStyle\.Bold\);", view).group(1))
    gap = float(re.search(r"MINE_GAP = (\d+)f", view).group(1))
    assert "float W = Screen.width, H = Screen.height, side = Mathf.Min(40f, W * 0.03f);" in view
    tiles = _cs_body(VIEW, "private static void DrawMineTiles(Rect r, SessionReportModel.Mine y)")
    assert "TileHeadRows(y.Sides[0].Tiles[i].Label, t.width - 20f)" in tiles

    def tile_width(screen_w, scale):
        content_w = (screen_w - 2.0 * min(40.0, screen_w * 0.03)) / scale
        return (content_w - gap * (TILES - 1)) / TILES

    # F5 at the narrowest screen, and the stream's page, laid at 1920 divided by
    # its own scale (QUESTION-8 (B)): the narrower of the two is the one judged.
    core = strip_comments_only((PLUGIN / "SessionReportRules.cs").read_text(encoding="utf-8"))
    scale = float(re.search(r"STREAM_MINE_SCALE = ([0-9.]+)f;", core).group(1))
    tile_w = min(tile_width(NARROWEST_SCREEN_W, 1.0), tile_width(1920.0, scale))
    return size, tile_w, tile_w - 20.0


def _fewest_rows(head, width, max_w):
    rows, cur = [], ""
    for w in head.split():
        trial = w if not cur else cur + " " + w
        if width(trial) <= max_w:
            cur = trial
            continue
        if cur:
            rows.append(cur)
        cur = w
    if cur:
        rows.append(cur)
    return rows


def test_every_locales_longest_tile_head_is_drawn_inside_its_tile_in_two_rows(tmp_path):
    assert FONT.is_file(), "place the renderer's fonts in this tree first (lesson 637)"
    size, tile_w, inner_w = _view_geometry()
    font = ImageFont.truetype(str(FONT), size)

    def width(s):
        return font.getlength(s)

    heads = _tile_heads()
    locales = {"en": {}}
    locales.update(_catalogues())
    row_h = size + 6
    pad = 10
    img = Image.new("RGB", (int(tile_w) * len(locales) + 8 * (len(locales) - 1), pad * 2 + row_h * ROWS + 24),
                    (23, 26, 33))
    draw = ImageDraw.Draw(img)
    report = []
    for li, (loc, rows_of) in enumerate(sorted(locales.items())):
        shown = [rows_of.get(h, h) for h in heads]
        longest = max(shown, key=width)
        rows = _fewest_rows(longest, width, inner_w)
        x0 = li * (int(tile_w) + 8)
        draw.rectangle([x0, 0, x0 + int(tile_w) - 1, img.height - 1], outline=(143, 163, 184))
        for k, row in enumerate(rows):
            draw.text((x0 + pad, pad + k * row_h), row, font=font, fill=(205, 211, 219))
        draw.text((x0 + pad, pad + ROWS * row_h + 4), loc, font=font, fill=(143, 163, 184))
        report.append((loc, longest, rows, [round(width(r), 1) for r in rows]))
        assert 1 <= len(rows) <= ROWS, (loc, longest, rows)
        for r in rows:
            assert width(r) <= inner_w, (loc, r, width(r), inner_w)
            bbox = draw.textbbox((x0 + pad, 0), r, font=font)
            assert bbox[2] <= x0 + pad + inner_w, (loc, r, bbox, inner_w)
    out = tmp_path / "tile-heads.png"
    img.save(out)
    assert out.stat().st_size > 0
    assert sorted(loc for loc, *_ in report) == ["en", "es", "ru", "sv", "uk"], report
    # The English longest head is the one the ruling named; it takes two rows
    # only if the tile is too narrow for one, never more.
    en = [r for r in report if r[0] == "en"][0]
    assert en[1] == "Aim back on the other player", en
    # MUTANT (a tile a third as wide): the same head needs more than two rows,
    # so the two-row claim above is not green by construction.
    assert len(_fewest_rows(en[1], width, inner_w / 3)) > ROWS
