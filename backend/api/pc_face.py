"""Deterministic Player Cards face and back renderer.

This module is deliberately isolated from the API and persistence layers.  Its
inputs are plain mappings and canonical portrait bytes; its outputs are
pixel-only PNGs produced by one pinned encoder configuration.
"""

from __future__ import annotations

import functools
import hashlib
import io
import json
import math
import platform
import struct
import unicodedata
import warnings
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

import PIL
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, features
import regex

from pc_signature import RAINBOW as _SIGN_RAINBOW


CARD_W, CARD_H = 750, 1050
TILE_W, TILE_H = 375, 525
PORTRAIT_SRC, PORTRAIT_CARD, PORTRAIT_TILE = 1180, 590, 295
BANDS = ("common", "uncommon", "rare", "epic", "legendary")

_MODULE_DIR = Path(__file__).resolve().parent
_ASSETS_PATH = _MODULE_DIR / "assets" / "pc"
_FONTS_PATH = _MODULE_DIR / "assets" / "fonts"
ASSETS_DIR = str(_ASSETS_PATH)
FONTS_DIR = str(_FONTS_PATH)

with (_ASSETS_PATH / "face_layout_v1.json").open("r", encoding="utf-8") as _fh:
    LAYOUT = json.load(_fh)
with (_ASSETS_PATH / "catalogue.json").open("r", encoding="utf-8") as _fh:
    ENGLISH: dict[str, str] = json.load(_fh)
LABEL_IDS: tuple[str, ...] = (
    "pc.band.common", "pc.band.uncommon", "pc.band.rare", "pc.band.epic",
    "pc.band.legendary", "pc.band_short.common", "pc.band_short.uncommon",
    "pc.band_short.rare", "pc.band_short.epic", "pc.band_short.legendary",
    "pc.foil", "pc.foil_short", "pc.signed", "pc.stat.rank",
    "pc.stat.rating", "pc.stat.pool", "pc.stat.board", "pc.stat.record",
    "pc.preview_footer", "pc.unnamed", "pc.edition", "pc.unranked",
)
if tuple(ENGLISH) != LABEL_IDS:
    raise ValueError("catalogue_keys")

Image.MAX_IMAGE_PIXELS = 20_000_000

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_PNG_MAX_CHUNKS = 4096
_PNG_OUTPUT_CHUNKS = frozenset({b"IHDR", b"IDAT", b"IEND"})
_PORTRAIT_IHDR = (PORTRAIT_SRC, PORTRAIT_SRC, 8, 6, 0)
_PORTRAIT_MIN_COVERAGE = 0.02
_PORTRAIT_MAX_COVERAGE = 0.60
_PORTRAIT_MAX_BYTES = 1 << 20

_HAS_RAQM = bool(features.check("raqm"))
_LAYOUT_ENGINE = ImageFont.Layout.RAQM if _HAS_RAQM else ImageFont.Layout.BASIC

_FONT_FILES = {
    "bold": "NotoSans-Bold.ttf",
    "black": "NotoSans-Black.ttf",
    "cjk": "NotoSansCJKsc-Bold.otf",
    "symbols": "NotoSansSymbols2-Regular.ttf",
    "emoji": "NotoColorEmoji.ttf",
    "script": "Kalam-Bold.ttf",
    "arabic": "NotoSansArabic-Bold.ttf",
    "hebrew": "NotoSansHebrew-Bold.ttf",
    "thai": "NotoSansThai-Bold.ttf",
    "devanagari": "NotoSansDevanagari-Bold.ttf",
    "bengali": "NotoSansBengali-Bold.ttf",
    "tamil": "NotoSansTamil-Bold.ttf",
    "georgian": "NotoSansGeorgian-Bold.ttf",
    "armenian": "NotoSansArmenian-Bold.ttf",
    "symbols1": "NotoSansSymbols-Bold.ttf",
}

# The order the run splitter tries the script faces in. Which font draws a
# cluster decides which pixels land, so this order is part of the render
# identity: fixed and explicit, never a set or a dict-order accident.
_SCRIPT_ROLES = ("arabic", "hebrew", "thai", "devanagari", "bengali", "tamil", "georgian", "armenian", "symbols1")


# ---------------------------------------------------------------------------
# PNG container and canonicalisation
# ---------------------------------------------------------------------------

def png_chunks(data: bytes) -> list[tuple[bytes, int]]:
    """Walk a complete PNG container and return ``(type, payload_size)``.

    The walk checks every CRC and refuses a missing/duplicate terminal chunk,
    malformed type, implausible chunk count, or any byte after IEND.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("png_invalid")
    raw = bytes(data)
    if len(raw) < 33 or raw[:8] != _PNG_MAGIC:
        raise ValueError("png_invalid")
    out: list[tuple[bytes, int]] = []
    offset = 8
    saw_ihdr = False
    saw_plte = False
    saw_idat = False
    closed_idat = False
    saw_iend = False
    ihdr_colour = None
    while offset < len(raw):
        if len(out) >= _PNG_MAX_CHUNKS or offset + 12 > len(raw):
            raise ValueError("png_invalid")
        length = int.from_bytes(raw[offset:offset + 4], "big")
        chunk_type = raw[offset + 4:offset + 8]
        if not all(65 <= c <= 90 or 97 <= c <= 122 for c in chunk_type):
            raise ValueError("png_invalid")
        if 97 <= chunk_type[2] <= 122:
            raise ValueError("png_invalid")
        if 65 <= chunk_type[0] <= 90 and chunk_type not in {b"IHDR", b"PLTE", b"IDAT", b"IEND"}:
            raise ValueError("png_invalid")
        end = offset + 12 + length
        if end > len(raw):
            raise ValueError("png_invalid")
        payload = raw[offset + 8:offset + 8 + length]
        expected_crc = int.from_bytes(raw[offset + 8 + length:end], "big")
        if zlib.crc32(chunk_type + payload) & 0xFFFFFFFF != expected_crc:
            raise ValueError("png_invalid")
        if not out:
            if chunk_type != b"IHDR" or length != 13:
                raise ValueError("png_invalid")
            saw_ihdr = True
            ihdr_colour = payload[9]
        elif chunk_type == b"IHDR" or saw_iend:
            raise ValueError("png_invalid")
        if chunk_type == b"PLTE":
            if saw_plte or saw_idat or length == 0 or length > 768 or length % 3:
                raise ValueError("png_invalid")
            saw_plte = True
        if chunk_type == b"IDAT":
            if closed_idat:
                raise ValueError("png_invalid")
            saw_idat = True
        elif saw_idat:
            closed_idat = True
        if chunk_type == b"IEND":
            if length != 0:
                raise ValueError("png_invalid")
            saw_iend = True
        out.append((chunk_type, length))
        offset = end
        if saw_iend:
            break
    if (not saw_ihdr or not saw_idat or not saw_iend or offset != len(raw)
            or (ihdr_colour == 3 and not saw_plte)
            or (ihdr_colour in (0, 4) and saw_plte)):
        raise ValueError("png_invalid")
    return out


def png_ihdr(data: bytes) -> tuple[int, int, int, int, int]:
    """Return ``(width, height, depth, colour_type, interlace)`` from IHDR."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ValueError("png_invalid")
    raw = bytes(data)
    if (len(raw) < 33 or raw[:8] != _PNG_MAGIC or raw[8:12] != b"\x00\x00\x00\r"
            or raw[12:16] != b"IHDR"):
        raise ValueError("png_invalid")
    payload = raw[16:29]
    if zlib.crc32(b"IHDR" + payload) & 0xFFFFFFFF != int.from_bytes(raw[29:33], "big"):
        raise ValueError("png_invalid")
    width, height, depth, colour, compression, filtering, interlace = struct.unpack(
        ">IIBBBBB", payload
    )
    legal_depths = {
        0: {1, 2, 4, 8, 16},
        2: {8, 16},
        3: {1, 2, 4, 8},
        4: {8, 16},
        6: {8, 16},
    }
    if (not 0 < width < 2**31 or not 0 < height < 2**31
            or depth not in legal_depths.get(colour, set())
            or compression != 0 or filtering != 0 or interlace not in (0, 1)):
        raise ValueError("png_invalid")
    return width, height, depth, colour, interlace


def _encode_rgba(image: Image.Image) -> bytes:
    rgba = image if image.mode == "RGBA" else image.convert("RGBA")
    fresh = Image.frombytes("RGBA", rgba.size, rgba.tobytes())
    output = io.BytesIO()
    fresh.save(output, format="PNG", compress_level=6, optimize=False)
    data = output.getvalue()
    chunks = png_chunks(data)
    if any(kind not in _PNG_OUTPUT_CHUNKS for kind, _ in chunks):
        raise ValueError("png_encoder")
    return data


def canonical_png(data: bytes, expect_size: tuple[int, int] | None = None) -> bytes:
    """Decode a PNG, rebuild it from RGBA pixels, and apply the pinned encoder."""
    try:
        raw = bytes(data)
        png_chunks(raw)
        png_ihdr(raw)
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as source:
                if (source.format or "").upper() != "PNG":
                    raise ValueError("png_invalid")
                source.load()
                if expect_size is not None and source.size != tuple(expect_size):
                    raise ValueError("png_size")
                pixels = source.convert("RGBA").tobytes()
                size = source.size
        return _encode_rgba(Image.frombytes("RGBA", size, pixels))
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("png_invalid") from exc


def prepare_portrait(data: bytes) -> tuple[bytes, dict]:
    """Validate and canonicalise one 1180-square, straight-alpha portrait."""
    try:
        raw = bytes(data)
    except Exception:
        raise ValueError("portrait_invalid") from None
    if len(raw) > _PORTRAIT_MAX_BYTES:
        raise ValueError("portrait_too_large")
    try:
        png_chunks(raw)
        if png_ihdr(raw) != _PORTRAIT_IHDR:
            raise ValueError("header")
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as source:
                if (source.format or "").upper() != "PNG" or source.size != (PORTRAIT_SRC, PORTRAIT_SRC):
                    raise ValueError("decode")
                if getattr(source, "n_frames", 1) != 1:
                    raise ValueError("animated")
                source.load()
                if source.mode != "RGBA":
                    raise ValueError("mode")
                portrait = Image.frombytes("RGBA", source.size, source.tobytes())
        alpha = portrait.getchannel("A")
        coverage = sum(alpha.histogram()[1:]) / float(PORTRAIT_SRC * PORTRAIT_SRC)
    except Exception:
        raise ValueError("portrait_invalid") from None

    if not _PORTRAIT_MIN_COVERAGE <= coverage <= _PORTRAIT_MAX_COVERAGE:
        raise ValueError("portrait_coverage")

    try:
        hidden = alpha.point(lambda value: 255 if value == 0 else 0)
        portrait.paste((0, 0, 0, 0), (0, 0, PORTRAIT_SRC, PORTRAIT_SRC), hidden)
        canonical = _encode_rgba(portrait)          # what canonical_png makes of these pixels
    except Exception:
        raise ValueError("portrait_invalid") from None
    if len(canonical) > _PORTRAIT_MAX_BYTES:
        raise ValueError("portrait_too_large")
    return canonical, {
        "coverage": coverage,
        "sha256": hashlib.sha256(canonical).hexdigest(),
        "width": PORTRAIT_SRC,
        "height": PORTRAIT_SRC,
    }


# ---------------------------------------------------------------------------
# Font coverage, shaping runs, and CBDT emoji fallback
# ---------------------------------------------------------------------------

def _u8(data: bytes, offset: int) -> int:
    return data[offset]


def _s8(data: bytes, offset: int) -> int:
    return struct.unpack_from(">b", data, offset)[0]


def _u16(data: bytes, offset: int) -> int:
    return struct.unpack_from(">H", data, offset)[0]


def _s16(data: bytes, offset: int) -> int:
    return struct.unpack_from(">h", data, offset)[0]


def _u24(data: bytes, offset: int) -> int:
    return data[offset] << 16 | data[offset + 1] << 8 | data[offset + 2]


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from(">I", data, offset)[0]


def _font_tables(font: bytes) -> dict[str, bytes]:
    offset = _u32(font, 12) if font[:4] == b"ttcf" else 0
    count = _u16(font, offset + 4)
    tables: dict[str, bytes] = {}
    for index in range(count):
        record = offset + 12 + 16 * index
        tag = font[record:record + 4].decode("latin1")
        table_offset = _u32(font, record + 8)
        table_size = _u32(font, record + 12)
        if table_offset + table_size > len(font):
            raise ValueError("font_table")
        tables[tag] = font[table_offset:table_offset + table_size]
    return tables


class _Cmap:
    def __init__(self, table: bytes):
        self.groups: list[tuple[int, int, int]] = []
        self.format4: tuple[bytes, int, int] | None = None
        self.uvs_nondefault: dict[tuple[int, int], int] = {}
        self.uvs_default: dict[int, list[tuple[int, int]]] = {}
        best12 = best4 = format14 = None
        for index in range(_u16(table, 2)):
            record = 4 + 8 * index
            platform_id = _u16(table, record)
            encoding_id = _u16(table, record + 2)
            offset = _u32(table, record + 4)
            fmt = _u16(table, offset)
            if fmt == 12 and (best12 is None or (platform_id, encoding_id) == (3, 10)):
                best12 = offset
            elif fmt == 4 and (best4 is None or (platform_id, encoding_id) == (3, 1)):
                best4 = offset
            elif fmt == 14 and (platform_id, encoding_id) == (0, 5):
                format14 = offset
        if best12 is not None:
            for index in range(_u32(table, best12 + 12)):
                pos = best12 + 16 + 12 * index
                self.groups.append((_u32(table, pos), _u32(table, pos + 4), _u32(table, pos + 8)))
        if best4 is not None:
            self.format4 = (table, best4, _u16(table, best4 + 6) // 2)
        if format14 is not None:
            self._parse_format14(table, format14)

    def _parse_format14(self, table: bytes, offset: int) -> None:
        for index in range(_u32(table, offset + 6)):
            record = offset + 10 + 11 * index
            selector = _u24(table, record)
            default_offset = _u32(table, record + 3)
            nondefault_offset = _u32(table, record + 7)
            if default_offset:
                base = offset + default_offset
                ranges = []
                for range_index in range(_u32(table, base)):
                    pos = base + 4 + 4 * range_index
                    start = _u24(table, pos)
                    ranges.append((start, start + _u8(table, pos + 3)))
                self.uvs_default[selector] = ranges
            if nondefault_offset:
                base = offset + nondefault_offset
                for map_index in range(_u32(table, base)):
                    pos = base + 4 + 5 * map_index
                    self.uvs_nondefault[(_u24(table, pos), selector)] = _u16(table, pos + 3)

    def covered(self) -> set[int]:
        """Every code point this cmap maps to a glyph.

        Enumerated from the tables rather than probed one code point at a
        time, and from the SAME parser the renderer draws through — the
        coverage manifest and the renderer must not be able to disagree about
        what this font can draw (#341)."""
        out: set[int] = set()
        for start, end, first_gid in self.groups:
            # A group whose startGlyphID is 0 still maps every code point AFTER
            # the first to a real glyph (glyph = first_gid + offset), so
            # skipping the group whole removed characters this same parser
            # renders. Only the one code point that would map to glyph 0 is
            # excluded -- `lookup()` answers 0 there and 0 is .notdef.
            for codepoint in range(start, min(end, 0x10FFFF) + 1):
                if first_gid + (codepoint - start):
                    out.add(codepoint)
        if self.format4 is not None:
            table, offset, segments = self.format4
            ends = offset + 14
            starts = ends + segments * 2 + 2
            for index in range(segments):
                end = _u16(table, ends + 2 * index)
                start = _u16(table, starts + 2 * index)
                if start > end or start == 0xFFFF:
                    continue
                for codepoint in range(start, end + 1):
                    if self.lookup(codepoint):
                        out.add(codepoint)
        return out

    def lookup(self, codepoint: int) -> int:
        for start, end, first_gid in self.groups:
            if start <= codepoint <= end:
                return first_gid + codepoint - start
        if self.format4 is not None and codepoint <= 0xFFFF:
            table, offset, segments = self.format4
            ends = offset + 14
            starts = ends + segments * 2 + 2
            deltas = starts + segments * 2
            ranges = deltas + segments * 2
            for index in range(segments):
                end = _u16(table, ends + 2 * index)
                if codepoint > end:
                    continue
                start = _u16(table, starts + 2 * index)
                if codepoint < start:
                    return 0
                delta = _s16(table, deltas + 2 * index)
                range_offset = _u16(table, ranges + 2 * index)
                if range_offset == 0:
                    return (codepoint + delta) & 0xFFFF
                address = ranges + 2 * index + range_offset + 2 * (codepoint - start)
                gid = _u16(table, address)
                return (gid + delta) & 0xFFFF if gid else 0
        return 0

    def variation(self, base: int, selector: int) -> int | None:
        gid = self.uvs_nondefault.get((base, selector))
        if gid is not None:
            return gid
        for start, end in self.uvs_default.get(selector, ()):
            if start <= base <= end:
                return self.lookup(base)
        return None


def _coverage(table: bytes, offset: int) -> dict[int, int]:
    fmt = _u16(table, offset)
    result: dict[int, int] = {}
    if fmt == 1:
        for index in range(_u16(table, offset + 2)):
            result[_u16(table, offset + 4 + 2 * index)] = index
    elif fmt == 2:
        for index in range(_u16(table, offset + 2)):
            pos = offset + 4 + 6 * index
            start, end, first = _u16(table, pos), _u16(table, pos + 2), _u16(table, pos + 4)
            for gid in range(start, end + 1):
                result[gid] = first + gid - start
    return result


@dataclass
class _Gsub:
    order: list[tuple[str, dict]] = field(default_factory=list)


def _parse_ligatures(table: bytes, offset: int, output: dict[int, list[tuple[tuple[int, ...], int]]]) -> None:
    if _u16(table, offset) != 1:
        return
    covered = _coverage(table, offset + _u16(table, offset + 2))
    by_index = {coverage_index: gid for gid, coverage_index in covered.items()}
    for set_index in range(_u16(table, offset + 4)):
        first = by_index.get(set_index)
        if first is None:
            continue
        set_offset = offset + _u16(table, offset + 6 + 2 * set_index)
        for ligature_index in range(_u16(table, set_offset)):
            pos = set_offset + _u16(table, set_offset + 2 + 2 * ligature_index)
            ligature = _u16(table, pos)
            count = _u16(table, pos + 2)
            components = tuple(_u16(table, pos + 4 + 2 * i) for i in range(max(count - 1, 0)))
            output.setdefault(first, []).append((components, ligature))
    for first in output:
        output[first].sort(key=lambda item: -len(item[0]))


def _parse_singles(table: bytes, offset: int, output: dict[int, int]) -> None:
    fmt = _u16(table, offset)
    covered = _coverage(table, offset + _u16(table, offset + 2))
    if fmt == 1:
        delta = _s16(table, offset + 4)
        for gid in covered:
            output[gid] = (gid + delta) & 0xFFFF
    elif fmt == 2:
        count = _u16(table, offset + 4)
        for gid, coverage_index in covered.items():
            if coverage_index < count:
                output[gid] = _u16(table, offset + 6 + 2 * coverage_index)


def _parse_gsub(table: bytes) -> _Gsub:
    result = _Gsub()
    feature_list = _u16(table, 6)
    lookup_list = _u16(table, 8)
    wanted: list[int] = []
    for feature_index in range(_u16(table, feature_list)):
        record = feature_list + 2 + 6 * feature_index
        feature = feature_list + _u16(table, record + 4)
        for index in range(_u16(table, feature + 2)):
            lookup_index = _u16(table, feature + 4 + 2 * index)
            if lookup_index not in wanted:
                wanted.append(lookup_index)
    lookup_count = _u16(table, lookup_list)
    for lookup_index in sorted(wanted):
        if lookup_index >= lookup_count:
            continue
        lookup = lookup_list + _u16(table, lookup_list + 2 + 2 * lookup_index)
        lookup_type = _u16(table, lookup)
        ligatures: dict[int, list[tuple[tuple[int, ...], int]]] = {}
        singles: dict[int, int] = {}
        for sub_index in range(_u16(table, lookup + 4)):
            subtable = lookup + _u16(table, lookup + 6 + 2 * sub_index)
            sub_type = lookup_type
            if sub_type == 7:
                sub_type = _u16(table, subtable + 2)
                subtable += _u32(table, subtable + 4)
            if sub_type == 4:
                _parse_ligatures(table, subtable, ligatures)
            elif sub_type == 1:
                _parse_singles(table, subtable, singles)
        if ligatures:
            result.order.append(("ligature", ligatures))
        if singles:
            result.order.append(("single", singles))
    return result


def _apply_gsub(glyphs: list[int], gsub: _Gsub) -> list[int]:
    current = list(glyphs)
    for kind, table in gsub.order:
        if kind == "single":
            current = [table.get(gid, gid) for gid in current]
            continue
        index = 0
        replaced: list[int] = []
        while index < len(current):
            matched = False
            for components, ligature in table.get(current[index], ()):
                count = len(components)
                if tuple(current[index + 1:index + count + 1]) == components:
                    replaced.append(ligature)
                    index += count + 1
                    matched = True
                    break
            if not matched:
                replaced.append(current[index])
                index += 1
        current = replaced
    return current


@dataclass
class _BitmapGlyph:
    png: bytes
    width: int
    height: int
    bearing_x: int
    bearing_y: int
    advance: int


class _CbdtStrike:
    def __init__(self, cblc: bytes, cbdt: bytes):
        self.cblc = cblc
        self.cbdt = cbdt
        best: tuple[int, int] | None = None
        for index in range(_u32(cblc, 4)):
            record = 8 + 48 * index
            ppem = _u8(cblc, record + 45)
            if best is None or ppem > best[1]:
                best = (record, ppem)
        if best is None:
            raise ValueError("emoji_strike")
        record, self.ppem = best
        self.ascender = _s8(cblc, record + 16)
        self.descender = _s8(cblc, record + 17)
        array_offset = _u32(cblc, record)
        self.subtables: list[tuple[int, int, int]] = []
        for index in range(_u32(cblc, record + 8)):
            pos = array_offset + 8 * index
            self.subtables.append((
                _u16(cblc, pos),
                _u16(cblc, pos + 2),
                array_offset + _u32(cblc, pos + 4),
            ))

    @staticmethod
    def _big_metrics(table: bytes, offset: int) -> tuple[int, int, int, int, int]:
        return (_u8(table, offset), _u8(table, offset + 1), _s8(table, offset + 2),
                _s8(table, offset + 3), _u8(table, offset + 4))

    def glyph(self, gid: int) -> _BitmapGlyph | None:
        table = self.cblc
        for first, last, subtable in self.subtables:
            if not first <= gid <= last:
                continue
            index_format = _u16(table, subtable)
            image_format = _u16(table, subtable + 2)
            data_offset = _u32(table, subtable + 4)
            big = None
            if index_format == 1:
                pos = subtable + 8 + 4 * (gid - first)
                start, end = _u32(table, pos), _u32(table, pos + 4)
            elif index_format == 3:
                pos = subtable + 8 + 2 * (gid - first)
                start, end = _u16(table, pos), _u16(table, pos + 2)
            elif index_format == 2:
                size = _u32(table, subtable + 8)
                big = self._big_metrics(table, subtable + 12)
                start, end = size * (gid - first), size * (gid - first + 1)
            elif index_format == 4:
                count = _u32(table, subtable + 8)
                start = end = None
                for index in range(count):
                    pos = subtable + 12 + 4 * index
                    if _u16(table, pos) == gid:
                        start = _u16(table, pos + 2)
                        end = _u16(table, pos + 6)
                        break
                if start is None or end is None:
                    return None
            elif index_format == 5:
                size = _u32(table, subtable + 8)
                big = self._big_metrics(table, subtable + 12)
                count = _u32(table, subtable + 20)
                found = None
                for index in range(count):
                    if _u16(table, subtable + 24 + 2 * index) == gid:
                        found = index
                        break
                if found is None:
                    return None
                start, end = size * found, size * (found + 1)
            else:
                return None
            if end <= start:
                return None
            data = self.cbdt[data_offset + start:data_offset + end]
            if image_format == 17:
                height, width = _u8(data, 0), _u8(data, 1)
                bearing_x, bearing_y, advance = _s8(data, 2), _s8(data, 3), _u8(data, 4)
                size = _u32(data, 5)
                return _BitmapGlyph(bytes(data[9:9 + size]), width, height, bearing_x, bearing_y, advance)
            if image_format == 18:
                height, width = _u8(data, 0), _u8(data, 1)
                bearing_x, bearing_y, advance = _s8(data, 2), _s8(data, 3), _u8(data, 4)
                size = _u32(data, 8)
                return _BitmapGlyph(bytes(data[12:12 + size]), width, height, bearing_x, bearing_y, advance)
            if image_format == 19:
                size = _u32(data, 0)
                height, width, bearing_x, bearing_y, advance = big or (0, 0, 0, 0, 0)
                return _BitmapGlyph(bytes(data[4:4 + size]), width, height, bearing_x, bearing_y, advance)
            return None
        return None


class _EmojiFont:
    def __init__(self, data: bytes):
        tables = _font_tables(data)
        self.cmap = _Cmap(tables["cmap"])
        self.gsub = _parse_gsub(tables["GSUB"]) if "GSUB" in tables else _Gsub()
        self.strike = _CbdtStrike(tables["CBLC"], tables["CBDT"])
        self.ascent = self.strike.ascender
        self.descent = -self.strike.descender

    def resolve(self, codepoints: Sequence[int]) -> int | None:
        points = list(codepoints)
        if len(points) == 2 and points[1] == 0xFE0F:
            varied = self.cmap.variation(points[0], points[1])
            if varied:
                return varied
        glyphs: list[int] = []
        for codepoint in points:
            gid = self.cmap.lookup(codepoint)
            if not gid:
                if codepoint == 0xFE0F:
                    continue
                return None
            glyphs.append(gid)
        shaped = _apply_gsub(glyphs, self.gsub)
        if len(shaped) == 1:
            return shaped[0]
        selector_gid = self.cmap.lookup(0xFE0F)
        if selector_gid:
            shaped = [gid for gid in shaped if gid != selector_gid]
        if len(shaped) == 1:
            return shaped[0]
        if 0xFE0F in points:
            return self.resolve([point for point in points if point != 0xFE0F])
        return None

    def render(self, text: str) -> Image.Image | None:
        gid = self.resolve([ord(char) for char in text])
        bitmap = self.strike.glyph(gid) if gid is not None else None
        if bitmap is None:
            return None
        with Image.open(io.BytesIO(bitmap.png)) as source:
            glyph = source.convert("RGBA")
        height = max(1, self.ascent + self.descent)
        canvas = Image.new("RGBA", (max(glyph.width, 1), height), (0, 0, 0, 0))
        canvas.alpha_composite(glyph, (max(0, bitmap.bearing_x), self.ascent - bitmap.bearing_y))
        return canvas


# The font directory is part of every font-derived cache KEY below; none of
# these cached bodies reads `_FONTS_PATH` itself. It is a module global, and a
# cache that reads it at CALL time while keying only on (role, size) keeps
# whatever it loaded while the global pointed somewhere else -- for the rest
# of the process. Restoring the global does not evict the entry; most of
# these caches are unbounded, so nothing else evicts it either, and where one
# IS bounded an eviction is luck rather than correctness. Either way a later
# measurement answers from a font the renderer never declared. Keying on the
# directory means pointing `_FONTS_PATH` elsewhere can only ADD entries
# beside the real ones, never shadow them.
def _fonts_dir() -> str:
    return str(_FONTS_PATH)


@functools.lru_cache(maxsize=None)
def _font_at(fonts_dir: str, role: str, size: int) -> ImageFont.FreeTypeFont:
    actual_size = 109 if role == "emoji" else max(1, int(size))
    return ImageFont.truetype(
        str(Path(fonts_dir) / _FONT_FILES[role]),
        actual_size,
        layout_engine=_LAYOUT_ENGINE,
    )


def _font(role: str, size: int) -> ImageFont.FreeTypeFont:
    return _font_at(_fonts_dir(), role, size)


@functools.lru_cache(maxsize=None)
def _cmap_at(fonts_dir: str, role: str) -> _Cmap:
    tables = _font_tables((Path(fonts_dir) / _FONT_FILES[role]).read_bytes())
    return _Cmap(tables["cmap"])


def _cmap(role: str) -> _Cmap:
    return _cmap_at(_fonts_dir(), role)


# Bounded, unlike its siblings: each entry holds the parsed CBDT tables of a
# ~10.6 MB font. Production has exactly one directory; a test adds at most one
# stand-in beside it, and two is enough that neither evicts the other.
@functools.lru_cache(maxsize=2)
def _emoji_font_at(fonts_dir: str) -> _EmojiFont:
    return _EmojiFont((Path(fonts_dir) / _FONT_FILES["emoji"]).read_bytes())


def _emoji_font() -> _EmojiFont:
    return _emoji_font_at(_fonts_dir())


# Code points every role is treated as covering: none of them is a glyph and
# each one holds a sequence together, so a font that does not list it must not
# be the reason a cluster is refused. ONE definition — it was written here and
# again, differently, in the coverage generator, and the generator's copy is
# what the manifest was built from (#341).
_ALWAYS_GLYPH = frozenset({0x20, 0x200C, 0x200D, 0xFE0E, 0xFE0F}
                          | set(range(0xFE00, 0xFE10))
                          | set(range(0xE0100, 0xE01F0)))


@functools.lru_cache(maxsize=None)
def _has_glyph_at(fonts_dir: str, role: str, codepoint: int) -> bool:
    if codepoint in _ALWAYS_GLYPH:
        return True
    return bool(_cmap_at(fonts_dir, role).lookup(codepoint))


def _has_glyph(role: str, codepoint: int) -> bool:
    # Keyed on the directory for the reason `_font_at` is: this answer decides
    # which role draws a code point, so one cached against a stand-in font
    # changes which font every later name is measured with.
    return _has_glyph_at(_fonts_dir(), role, codepoint)


_EMOJI_RE = regex.compile(
    r"\p{Extended_Pictographic}|\p{Emoji_Presentation}|\p{Emoji_Modifier}"
    r"|\p{Regional_Indicator}|\u20E3"
)


def graphemes(s: str) -> list[str]:
    """Return UAX #29 extended grapheme clusters."""
    return regex.findall(r"\X", str(s))


def _is_emoji_cluster(cluster: str) -> bool:
    return bool(_EMOJI_RE.search(cluster))


# The base roles the renderer draws text with: the name and the labels at
# "black"/"bold", the autograph at "script". A cluster only SOME of them can
# draw is still a box on the others, which is why the coverage projection takes
# every one of them into account.
BASE_ROLES = ("black", "bold", "script")


def candidate_roles(base_role: str) -> tuple[str, ...]:
    """The fonts the run splitter tries, in order, for a non-emoji cluster.

    ONE definition: the splitter picks the font that draws the pixels and the
    coverage manifest decides which clusters may reach it, so a candidate list
    written twice is a manifest that promises what the renderer will not do."""
    candidates = [base_role]
    if base_role == "script":
        candidates.append("bold")
    candidates.extend(("cjk", "symbols"))
    candidates.extend(_SCRIPT_ROLES)
    return tuple(dict.fromkeys(candidates))


def _cluster_role(cluster: str, base_role: str) -> tuple[str, str]:
    if _is_emoji_cluster(cluster):
        return "emoji", cluster
    for role in candidate_roles(base_role):
        if all(_has_glyph(role, ord(char)) for char in cluster):
            return role, cluster
    return "symbols", "▯"


# --------------------------------------------------------------- bidi order
#
# UAX#9, the implicit half.  A level per character, so `_runs` can order whole
# runs by rule L2.  Explicit embeddings and isolates are NOT implemented: the
# name projection removes those controls before a name reaches this module, and
# what is left is exactly strong types, weak types and neutrals.  Paired
# brackets (N0, Unicode 6.3) are not implemented either -- a bracket resolves
# through N1/N2 as it did before that rule existed.
#
# The one thing this must not do is repeat the shaper's work.  The shaper
# reorders and joins characters WITHIN the text it is handed, deciding the
# direction from that text; this decides where each handed-over fragment goes.

_BIDI_STRONG = ("L", "R", "AL")
_BIDI_REMOVED = frozenset({"RLE", "LRE", "RLO", "LRO", "PDF", "BN"})
_BIDI_ISOLATE = frozenset({"LRI", "RLI", "FSI", "PDI"})
_BIDI_NI = frozenset({"B", "S", "WS", "ON"}) | _BIDI_ISOLATE

# UAX#9 L4.  Only the pairs a display name plausibly carries; the table is here
# rather than derived from `unicodedata` because that module reports THAT a
# character mirrors and never what it mirrors to.
_BIDI_MIRROR = str.maketrans({
    "(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{",
    "<": ">", ">": "<", "\u00ab": "\u00bb", "\u00bb": "\u00ab",
    "\u2039": "\u203a", "\u203a": "\u2039",
})


def _bidi_class(char: str) -> str:
    # An unassigned code point reports "" here.  The coverage projection only
    # keeps what a font draws, so this is a guard rather than a path.
    return unicodedata.bidirectional(char) or "L"


def _bidi_levels(text: str) -> list[int]:
    """One embedding level per character of `text` (UAX#9, implicit rules)."""
    kinds = [_bidi_class(char) for char in text]

    base = 0                                                    # P2, P3
    for kind in kinds:
        if kind == "L":
            break
        if kind in ("R", "AL"):
            base = 1
            break

    # X9: the explicit controls take no part; they are given a level at the end.
    live = [i for i, kind in enumerate(kinds) if kind not in _BIDI_REMOVED]
    seq = [kinds[i] for i in live]
    edge = "R" if base else "L"                                 # X10 sos == eos

    for n, kind in enumerate(seq):                              # W1
        if kind == "NSM":
            prior = seq[n - 1] if n else edge
            seq[n] = "ON" if prior in _BIDI_ISOLATE else prior

    strong = edge                                               # W2
    for n, kind in enumerate(seq):
        if kind in _BIDI_STRONG:
            strong = kind
        elif kind == "EN" and strong == "AL":
            seq[n] = "AN"

    seq = ["R" if kind == "AL" else kind for kind in seq]       # W3

    for n in range(1, len(seq) - 1):                            # W4
        if seq[n] in ("ES", "CS") and seq[n - 1] == "EN" == seq[n + 1]:
            seq[n] = "EN"
        elif seq[n] == "CS" and seq[n - 1] == "AN" == seq[n + 1]:
            seq[n] = "AN"

    n = 0                                                       # W5
    while n < len(seq):
        if seq[n] != "ET":
            n += 1
            continue
        end = n
        while end < len(seq) and seq[end] == "ET":
            end += 1
        before = seq[n - 1] if n else edge
        after = seq[end] if end < len(seq) else edge
        if before == "EN" or after == "EN":
            seq[n:end] = ["EN"] * (end - n)
        n = end

    seq = ["ON" if kind in ("ET", "ES", "CS") else kind for kind in seq]   # W6

    strong = edge                                               # W7
    for n, kind in enumerate(seq):
        if kind in ("L", "R"):
            strong = kind
        elif kind == "EN" and strong == "L":
            seq[n] = "L"

    n = 0                                                       # N1, N2
    while n < len(seq):
        if seq[n] not in _BIDI_NI:
            n += 1
            continue
        end = n
        while end < len(seq) and seq[end] in _BIDI_NI:
            end += 1
        # a number counts as R for the purpose of the text around it
        before = seq[n - 1] if n else edge
        after = seq[end] if end < len(seq) else edge
        before = "R" if before in ("EN", "AN") else before
        after = "R" if after in ("EN", "AN") else after
        seq[n:end] = [before if before == after else edge] * (end - n)
        n = end

    resolved = [base] * len(seq)                                # I1, I2
    for n, kind in enumerate(seq):
        if base % 2 == 0:
            resolved[n] = base + (1 if kind == "R" else 2 if kind in ("EN", "AN") else 0)
        else:
            resolved[n] = base + (1 if kind in ("L", "EN", "AN") else 0)

    levels = [base] * len(text)
    for n, i in enumerate(live):
        levels[i] = resolved[n]
    for i in range(len(text)):                                  # a removed
        if kinds[i] in _BIDI_REMOVED:                           # control sits
            levels[i] = levels[i - 1] if i else base            # with its text

    trailing = True                                             # L1
    for i in range(len(text) - 1, -1, -1):
        if kinds[i] in ("S", "B"):
            levels[i] = base
            trailing = True
        elif trailing and (kinds[i] == "WS" or kinds[i] in _BIDI_ISOLATE
                           or kinds[i] in _BIDI_REMOVED):
            levels[i] = base
        else:
            trailing = False
    return levels


def _rtl_by_hand(value: str, level: int) -> str:
    """The half of a right-to-left run the shaper will not do for us.

    Laying runs out by L2 is only equivalent to L2 over characters while
    SOMEBODY reverses the characters inside each run, and mirrors the paired
    punctuation among them (L4).  For a run carrying strong right-to-left text
    the shaper does both, deciding from that run's own characters.  A run that
    is nothing but neutrals -- the ` (` between two Hebrew words, drawn from
    the Latin face because that is the face covering it -- gives the shaper
    nothing strong to read, so it lays the run out left-to-right and does
    neither.  This is the complement of the shaper, never a repeat of it: a run
    holding a strong right-to-left character is handed over untouched.
    """
    if level % 2 == 0 or any(_bidi_class(char) in ("R", "AL") for char in value):
        return value
    return "".join(reversed(graphemes(value.translate(_BIDI_MIRROR))))


def _visual(runs: list[tuple[str, str, int]]) -> list[tuple[str, str, int]]:
    """UAX#9 L2, applied to whole runs instead of characters.

    Equivalent, because a run is a maximal stretch at ONE level: reversing the
    run sequence at each level from the highest down is the same permutation,
    and the reversals at or above a run's own level are what the shaper already
    performs inside it.
    """
    order = list(runs)
    if not order:
        return order
    levels = [level for _, _, level in order]
    # "including intermediate levels not actually present" -- an even-level
    # island still gets reversed twice and lands back where it started.
    lowest_odd = min(level if level % 2 else level + 1 for level in levels)
    for level in range(max(levels), lowest_odd - 1, -1):
        n = 0
        while n < len(order):
            if order[n][2] < level:
                n += 1
                continue
            end = n
            while end < len(order) and order[end][2] >= level:
                end += 1
            order[n:end] = order[n:end][::-1]
            n = end
    return order


def _runs(text: str, base_role: str) -> list[tuple[str, str, int]]:
    levels = _bidi_levels(text)
    result: list[list] = []
    at = 0
    for cluster in graphemes(text):
        role, visible = _cluster_role(cluster, base_role)
        level = levels[at]
        at += len(cluster)
        # A run is one face at one level: a level change splits it even when
        # the face does not, because `_visual` reorders whole runs.
        if role != "emoji" and result and result[-1][0] == role and result[-1][2] == level:
            result[-1][1] += visible
        else:
            result.append([role, visible, level])
    return [(role, _rtl_by_hand(value, level), level) for role, value, level in result]


@functools.lru_cache(maxsize=1024)
def _emoji_image_at(fonts_dir: str, text: str, size: int) -> Image.Image | None:
    source = None
    try:
        # This is the specified Pillow path.  Stock Windows Pillow has no RAQM
        # and returns a blank canvas for this CBDT font, so the table reader
        # below supplies the same embedded strike (including GSUB sequences).
        font = _font_at(fonts_dir, "emoji", 109)
        ascent, descent = font.getmetrics()
        width = max(1, int(math.ceil(font.getlength(text))))
        scratch = Image.new("RGBA", (width + 4, ascent + descent), (0, 0, 0, 0))
        ImageDraw.Draw(scratch).text((2, ascent), text, font=font, anchor="ls", embedded_color=True)
        source = scratch if scratch.getbbox() else None
    except Exception:
        source = None
    if source is None:
        source = _emoji_font_at(fonts_dir).render(text)
    if source is None:
        return None
    target_height = max(1, int(size))
    target_width = max(1, int(round(source.width * target_height / source.height)))
    return source.resize((target_width, target_height), Image.Resampling.LANCZOS)


def _emoji_image(text: str, size: int) -> Image.Image | None:
    # Its result is built FROM the fonts, so it carries the directory in its
    # key too. Keying only the leaf font caches is not enough: those would be
    # correct and this one would go on handing back a picture drawn with a
    # stand-in.
    return _emoji_image_at(_fonts_dir(), text, size)


def _run_metrics(role: str, text: str, size: int) -> tuple[float, int, int, Image.Image | None]:
    if role == "emoji":
        image = _emoji_image(text, size)
        if image is None:
            return _run_metrics("symbols", "▯", size)
        return float(image.width), image.height, 0, image
    font = _font(role, size)
    ascent, descent = font.getmetrics()
    return float(font.getlength(text)), ascent, descent, None


def _measure_text(text: str, size: int, base_role: str = "black") -> float:
    # Order-independent: the line is as wide as its runs however they sit.
    return sum(_run_metrics(role, value, size)[0]
               for role, value, _level in _runs(text, base_role))


def _render_text_line(text: str, size: int, fill: tuple[int, int, int, int],
                      base_role: str = "black") -> tuple[Image.Image, float]:
    runs = _visual(_runs(text, base_role))
    metrics = [(role, value, *_run_metrics(role, value, size)) for role, value, _lv in runs]
    width = sum(item[2] for item in metrics)
    ascent = max((item[3] for item in metrics), default=max(1, size))
    descent = max((item[4] for item in metrics), default=0)
    canvas = Image.new("RGBA", (max(1, int(math.ceil(width)) + 2), max(1, ascent + descent)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    x = 0.0
    for role, value, advance, run_ascent, _run_descent, run_image in metrics:
        if run_image is not None:
            canvas.alpha_composite(run_image, (int(round(x)), ascent - run_image.height))
        else:
            draw.text((x, ascent), value, font=_font(role, size), fill=fill, anchor="ls")
        x += advance
    return canvas, width


def _draw_text(image: Image.Image, xy: tuple[float, float], text: str, size: int,
               fill: tuple[int, int, int, int], anchor: str = "lm",
               base_role: str = "black") -> None:
    if not text:
        return
    line, width = _render_text_line(text, size, fill, base_role)
    x, y = xy
    if anchor.startswith("m"):
        x -= width / 2
    elif anchor.startswith("r"):
        x -= width
    if anchor.endswith("m"):
        y -= line.height / 2
    image.alpha_composite(line, (int(round(x)), int(round(y))))


def _fit_text(text: str, box_width: float, sizes: Iterable[int], base_role: str,
              *, normalize: bool = False) -> tuple[str, int]:
    value = " ".join(str(text).split()) if normalize else str(text)
    offered = tuple(max(1, int(size)) for size in sizes)
    if not offered:
        raise ValueError("font_sizes")
    for size in offered:
        if _measure_text(value, size, base_role) <= box_width:
            return value, size
    floor = offered[-1]
    clusters = graphemes(value)
    while clusters and _measure_text("".join(clusters) + "...", floor, base_role) > box_width:
        clusters.pop()
    return "".join(clusters) + "...", floor


# The name shrinks before it is cut: from 58 px down to the floor in steps of
# two. The tile used to stop at 56 (28 px drawn) and cut nearly every real
# name to eleven characters ("Twenty Char..."); the budget is now whatever
# the chips actually leave free rather than the layout rect's constant
# (2026-09-13, bug #361 feedback), and the tile has no floor of its own: its
# fit is the card's fit at half size, so a name whole on the card is whole on
# the tile by construction (r5 L11).
NAME_SIZE_MAX = 58
NAME_SIZE_MIN_CARD = 34
NAME_LEFT = 54               # anchors.name x in face_layout_v1
NAME_RIGHT_DEFAULT = 490     # the layout's name rect right edge: the budget when no chip edge is known
NAME_CHIP_GAP = 24           # card px kept clear between the name and the nearest chip


def _name_fit(name: str, size: str, right_edge: float | None = None,
              card_edge: float | None = None) -> tuple[str, int]:
    """(fitted text, font px) for the name at `size`. `right_edge`, when
    given, is the x the name may not cross (the nearest chip's left edge less
    the gap, in that size's pixels); without it the layout rect applies."""
    if size not in ("card", "tile"):
        raise ValueError("size")
    if size == "tile":
        # Parity by construction (r5 L11, r6 L9): the text is decided ONCE,
        # at card scale, against the CARD's own chip edge -- the renderer
        # passes it, since the tile's short chip leaves more room than the
        # card's full one; without it the tile's edge doubled stands in --
        # and the chosen size is halved. Halving keeps the text inside the
        # tile's budget to within the font's rounding.
        at = card_edge if card_edge is not None else (None if right_edge is None else float(right_edge) * 2.0)
        text, px = _name_fit(name, "card", at)
        budget = max(1.0, (NAME_RIGHT_DEFAULT * 0.5 if right_edge is None else float(right_edge)) - NAME_LEFT * 0.5)
        px = max(1, int(round(px * 0.5)))
        # hinting rounds advances up at small sizes: step down a pixel at a
        # time until the SAME text fits the tile's own budget (measured, not
        # assumed; three steps at most in practice)
        while px > 8 and _measure_text(text, px, "black") > budget:
            px -= 1
        return text, px
    sizes = list(range(NAME_SIZE_MAX, NAME_SIZE_MIN_CARD - 1, -2))
    right = NAME_RIGHT_DEFAULT if right_edge is None else float(right_edge)
    return _fit_text(str(name), max(1.0, right - NAME_LEFT), sizes, "black")


def fit_name(name: str, size: str) -> str:
    """Apply the pass-specific, end-only grapheme ellipsis transform F."""
    return _name_fit(name, size)[0]


# ---------------------------------------------------------------------------
# Drawing helpers and face composition
# ---------------------------------------------------------------------------

def _rgba(colour: Sequence[int], alpha: int = 255) -> tuple[int, int, int, int]:
    return int(colour[0]), int(colour[1]), int(colour[2]), int(alpha)


def _mix(left: Sequence[int], right: Sequence[int], amount: float) -> tuple[int, int, int]:
    return tuple(int(round(left[i] + (right[i] - left[i]) * amount)) for i in range(3))


def _luminance(colour: Sequence[int]) -> float:
    return 0.299 * colour[0] + 0.587 * colour[1] + 0.114 * colour[2]


def _vertical_gradient(size: tuple[int, int], top: Sequence[int], bottom: Sequence[int]) -> Image.Image:
    width, height = size
    image = Image.new("RGBA", size)
    pixels = image.load()
    for y in range(height):
        colour = _mix(top, bottom, y / max(1, height - 1))
        for x in range(width):
            pixels[x, y] = _rgba(colour)
    return image


def _noise_bytes(width: int, height: int, seed: int) -> bytes:
    # xorshift32 is specified here rather than delegating to a process-global
    # generator; its output is identical across Python and Pillow releases.
    state = (int(seed) & 0xFFFFFFFF) or 0x6D2B79F5
    output = bytearray(width * height)
    for index in range(len(output)):
        state ^= state << 13 & 0xFFFFFFFF
        state ^= state >> 17
        state ^= state << 5 & 0xFFFFFFFF
        state &= 0xFFFFFFFF
        output[index] = state & 0xFF
    return bytes(output)


def _grain_layer(width: int, height: int, alpha: int, seed: int) -> Image.Image:
    noise = Image.frombytes("L", (width, height), _noise_bytes(width, height, seed))
    opacity = noise.point([int(alpha * value / 255) for value in range(256)])
    layer = Image.new("RGBA", (width, height), (255, 255, 255, 0))
    layer.putalpha(opacity)
    return layer


def _rounded_mask(width: int, height: int, radius: int) -> Image.Image:
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width - 1, height - 1), radius=radius, fill=255)
    return mask


def _clip_rounded(image: Image.Image, radius: int) -> Image.Image:
    output = Image.new("RGBA", image.size, (0, 0, 0, 0))
    output.paste(image.convert("RGBA"), (0, 0), _rounded_mask(*image.size, radius))
    return output


def _fill_rounded(image, box, radius: int, fill: tuple[int, int, int, int]) -> None:
    """An OPAQUE rounded box drawn into the body. For a window it is drawn into
    an empty layer: at full alpha the layer laid over gives the same pixels."""
    if not isinstance(image, FaceWindow):
        ImageDraw.Draw(image).rounded_rectangle(box, radius=radius, fill=fill)
        return
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, radius=radius, fill=fill)
    image.alpha_composite(layer)


def _scale_value(value: float, scale: float) -> int:
    return int(math.floor(value * scale + 0.5))


def _scale_rect(rect: Sequence[int], scale: float) -> tuple[int, int, int, int]:
    return tuple(_scale_value(value, scale) for value in rect)  # type: ignore[return-value]


def _assets_dir() -> str:
    return str(_ASSETS_PATH)


# `_ASSETS_PATH` is redirectable exactly as `_FONTS_PATH` is, and an artwork
# cached while it pointed elsewhere would survive the restore and composite
# into every later face. No test redirects it today; that is a fact about
# today's tests, not about the cache, and it is the same defect either way.
@functools.lru_cache(maxsize=64)
def _asset_at(assets_dir: str, name: str, size: str) -> Image.Image:
    with Image.open(Path(assets_dir) / name) as source:
        source.load()
        image = source.copy()
    if size == "tile":
        image = image.reduce(2)
    return image


def _asset(name: str, size: str) -> Image.Image:
    return _asset_at(_assets_dir(), name, size)


def _effective_labels(labels: dict) -> dict[str, str]:
    supplied = labels if isinstance(labels, dict) else {}
    return {identifier: str(supplied.get(identifier, english)) for identifier, english in ENGLISH.items()}


STEAM_PICTURE_MIN_EDGE, STEAM_PICTURE_MAX_EDGE = 32, 1024


def steam_picture_ihdr(ihdr: tuple[int, int, int, int, int]) -> bool:
    """A stored Steam profile picture: square straight-alpha RGBA, 32–1024 px
    (design v2 §2/§5). The rig's 1180 lies outside the range by construction."""
    width, height, depth, colour_type, interlace = ihdr
    return (width == height and STEAM_PICTURE_MIN_EDGE <= width <= STEAM_PICTURE_MAX_EDGE
            and (depth, colour_type, interlace) == (8, 6, 0))


def _portrait_bg() -> tuple[int, int, int, int]:
    return tuple(int(LAYOUT["portrait_bg"][i:i + 2], 16) for i in (1, 3, 5)) + (255,)


def _portrait_image(portrait_png: bytes, output_edge: int) -> Image.Image:
    """The portrait square from a stored blob of either shape: the rig
    (1180×1180, composited over portrait_bg and reduced) or a Steam profile
    picture (square 32–1024, composited the same way and LANCZOS-resized to
    the edge — no upscale filter beyond that; a 184 px picture at 590 is soft,
    and that is what the account offers). Any other header is invalid."""
    ihdr = png_ihdr(portrait_png)
    rig = ihdr == _PORTRAIT_IHDR
    if not rig and not steam_picture_ihdr(ihdr):
        raise ValueError("portrait_invalid")
    try:
        with Image.open(io.BytesIO(portrait_png)) as source:
            source.load()
            if source.mode != "RGBA" or source.size != (ihdr[0], ihdr[1]):
                raise ValueError("portrait_invalid")
            foreground = Image.frombytes("RGBA", source.size, source.tobytes())
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("portrait_invalid") from exc
    composed = Image.alpha_composite(Image.new("RGBA", foreground.size, _portrait_bg()), foreground)
    if rig:
        return composed.reduce(PORTRAIT_SRC // output_edge)
    return composed.resize((output_edge, output_edge), Image.Resampling.LANCZOS)


def _emblem_plate(colour: Sequence[int], edge: int) -> Image.Image:
    """The no-picture portrait (design v2 §5): the band-tinted plate carrying
    the card back's motif — no letter, no figure. It is what opt-out, None,
    deletion, a ban and a picture that could not be fetched show, and it is
    deliberately not a person. Drawn once at the card edge; the tile is its
    exact reduction, so both sizes agree."""
    base = _rgba(_mix(colour, LAYOUT["colours"]["card"], 0.78))
    ink = _rgba(_mix(colour, LAYOUT["colours"]["card"], 0.55))
    plate = Image.new("RGBA", (PORTRAIT_CARD, PORTRAIT_CARD), base)
    for angle, dx in ((-18, -70), (18, 70), (0, 0)):
        card = Image.new("RGBA", (170, 238), (0, 0, 0, 0))
        mini = ImageDraw.Draw(card)
        mini.rounded_rectangle((0, 0, 169, 237), radius=18, fill=ink)
        mini.rounded_rectangle((19, 19, 150, 150), radius=12, fill=base)
        mini.ellipse((56, 56, 113, 113), fill=ink)
        mini.rounded_rectangle((19, 166, 150, 182), radius=5, fill=base)
        mini.rounded_rectangle((19, 194, 100, 210), radius=5, fill=base)
        rotated = card.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
        plate.alpha_composite(rotated, (PORTRAIT_CARD // 2 - rotated.width // 2 + dx,
                                        PORTRAIT_CARD // 2 - rotated.height // 2 - (0 if angle else 14)))
    return plate if edge == PORTRAIT_CARD else plate.reduce(PORTRAIT_CARD // edge)


def _foil(body: Image.Image, size: str) -> Image.Image:
    overlay = _asset("FoilOverlay.png", size).convert("RGBA")
    mask = _asset("FoilMask.png", size).convert("L")
    if isinstance(body, FaceWindow):
        return body.foil(overlay, mask)
    return _foil_over(body, overlay, mask)


def _foil_over(body: Image.Image, overlay: Image.Image, mask: Image.Image) -> Image.Image:
    screened = ImageChops.screen(body.convert("RGB"), overlay.convert("RGB"))
    strength = ImageChops.multiply(overlay.getchannel("A"), mask)
    opacity = float(LAYOUT["materials"]["foil_global_opacity"])
    strength = strength.point([max(0, min(255, int(value * opacity))) for value in range(256)])
    output = Image.composite(screened, body.convert("RGB"), strength).convert("RGBA")
    output.putalpha(body.getchannel("A"))
    return output


def _fit_range(maximum: int, minimum: int, scale: float, step: int = 1) -> list[int]:
    values = []
    for value in range(maximum, minimum - 1, -step):
        scaled = max(1, _scale_value(value, scale))
        if not values or values[-1] != scaled:
            values.append(scaled)
    return values


def _draw_fitted(image: Image.Image, xy: tuple[int, int], text: str, box_width: int,
                 maximum: int, minimum: int, scale: float, fill: tuple[int, int, int, int],
                 anchor: str, base_role: str, step: int = 1) -> tuple[str, int]:
    fitted, font_size = _fit_text(
        text,
        box_width,
        _fit_range(maximum, minimum, scale, step),
        base_role,
        normalize=True,
    )
    _draw_text(image, xy, fitted, font_size, fill, anchor, base_role)
    return fitted, font_size


def _chip_label(full: str, short: str, scale: float, tile: bool) -> tuple[str, int, int]:
    """(label, font size, width) of the chip `_draw_chip` draws for these
    texts at this scale: the tile shows the short form at one size, the card
    the full form stepping down before it falls back to the short one. Kept
    apart from the drawing so the TILE can ask what the CARD's chip is (r6
    L9): a name is decided against the card's chip and shown on both."""
    padding = _scale_value(20, scale)
    max_width = _scale_value(194, scale)
    size_values = [_scale_value(26, scale)] if tile else [_scale_value(value, scale) for value in (26, 24, 22)]
    candidates = [short] if tile else [full] + ([short] if short != full else [])
    chosen: tuple[str, int] | None = None
    for candidate in candidates:
        for font_size in size_values:
            if _measure_text(candidate, font_size, "bold") + 2 * padding <= max_width:
                chosen = candidate, font_size
                break
        if chosen is not None:
            break
    if chosen is None:
        candidate = candidates[-1]
        font_size = size_values[-1]
        available = max_width - 2 * padding
        candidate, _ = _fit_text(candidate, available, (font_size,), "bold", normalize=True)
        chosen = candidate, font_size
    label, font_size = chosen
    width = min(max_width, int(math.ceil(_measure_text(label, font_size, "bold"))) + 2 * padding)
    return label, font_size, width


def _chip_width(full: str, short: str, scale: float, tile: bool) -> int:
    return _chip_label(full, short, scale, tile)[2]


def _draw_chip(image: Image.Image, x_right: int, y: int, full: str, short: str,
               colour: tuple[int, int, int], text_colour: tuple[int, int, int],
               scale: float, tile: bool) -> int:
    """Draw one right-anchored chip; returns its LEFT edge x, which is what
    the name's budget is measured against."""
    height = _scale_value(44, scale)
    label, font_size, width = _chip_label(full, short, scale, tile)
    _fill_rounded(image, (x_right - width, y, x_right, y + height), _scale_value(22, scale), _rgba(colour))
    _draw_text(image, (x_right - width / 2, y + height / 2 + _scale_value(1, scale)),
               label, font_size, _rgba(text_colour), "mm", "bold")
    return x_right - width


# The name column is sized against BadgeFrame.png's own INK, not against the
# badge rect: the frame's rails and corner arcs own the box edges, so a run
# measured off the 112 px rect puts the first and last glyphs on the frame.
# At x 64..96 the frame is clear from y 654 to y 742, which is where
# rects.badge_name comes from -- [64, 654, 96, 742], a 32 px column, ending
# four pixels before the artwork region at x=100. (An earlier version of this
# comment said x 64..84 and called it a 20 px column, and the same 20 recurred
# further down the file. The 20 predates a widening and survived in prose on
# both sides of it, while the numbers below -- and the rect itself -- are the
# 32.) The column's WIDTH caps the line height and its HEIGHT caps the advance.
# ONE size, and a long name is CUT rather than shrunk (Sid, 2026-09-19:
# "truncating is preferable to smaller text here"). The earlier rule stepped
# down a ladder until the whole name fitted, which kept every name complete but
# put the longest ones at 9 px -- so the cards that had the most to say said it
# most quietly, and the type size varied card to card with nothing a reader
# could attribute it to. At 19 px Kalam-Bold's line box is exactly 32 px, which
# is the column width: the largest type this column can hold.
BADGE_NAME_SIZE = 19
BADGE_NAME_MARGIN = 2        # _fit_text bounds the pen ADVANCE; Kalam's ink overruns it by ~1 px


def _badge_name_fit(name: str, size: str) -> tuple[str, int]:
    """(text, px) for the name column. Parity by construction, the same rule
    `_name_fit`'s tile branch applies: the text is decided ONCE at card scale
    and the size halved, so the card and the tile always say the SAME thing --
    including the same truncation. Deciding each independently is what let one
    of them cut a name the other showed whole."""
    if size not in ("card", "tile"):
        raise ValueError("size")
    rect = LAYOUT["rects"]["badge_name"]
    run = (rect[3] - rect[1]) - BADGE_NAME_MARGIN
    width = (rect[2] - rect[0])
    if size == "tile":
        text, px = _badge_name_fit(name, "card")
        px = max(1, int(round(px * 0.5)))
        budget = max(1.0, run * 0.5)
        # TWO bounds, not one. The length budget is the obvious one; the
        # column WIDTH is the one the card scale never hits, because the card
        # size is chosen to match it exactly. Halved, the line box does not
        # halve with it -- 19 px gives a 32 px line, but 10 px gives 17, which
        # is a pixel wider than the 16 px tile column -- so without this the
        # clip would shave the edge off 56 of the 67 names, on the tile only.
        while px > 3 and (_measure_text(text, px, "script") > budget
                          or _render_text_line(text, px, (0, 0, 0, 0), "script")[0].height
                          > width * 0.5):
            px -= 1
        return text, px
    return _fit_text(name, run, (BADGE_NAME_SIZE,), "script", normalize=True)


def _draw_badge_name(image: Image.Image, name: str, rgb: tuple[int, int, int],
                     scale: float) -> None:
    box = _scale_rect(LAYOUT["rects"]["badge_name"], scale)
    fitted, font_size = _badge_name_fit(name, "card" if scale == 1.0 else "tile")
    if not fitted:
        return
    line, _width = _render_text_line(fitted, font_size, _rgba(rgb), "script")
    # ROTATE_90 is an exact pixel permutation: no resampling, and no
    # premultiply fringe against the transparent background. `.rotate()` is
    # for angles that are not multiples of 90 (_draw_autograph's 6 degrees) --
    # it allocates and resamples the whole 750x1050 canvas, which measured
    # 41.7 ms against this transpose's 0.006 ms. Source column 0 becomes the
    # bottom row, so the first glyph sits lowest and the name reads UPWARD.
    rotated = line.transpose(Image.Transpose.ROTATE_90)
    ink = rotated.getchannel("A").getbbox()
    if ink is None:
        return
    # Centre on the INK, not on the metric box. `_draw_text`'s "m" anchor
    # subtracts line.height / 2, and that height carries the font's descent
    # whether or not this name has a descender -- rotated, that asymmetry
    # becomes a sideways wander of about 2 px across the 32 px column,
    # correlated with nothing a reader can see. (32, not the 20 an earlier
    # version of this line said: rects.badge_name is [64, 654, 96, 742].)
    centre_x = (box[0] + box[2]) / 2.0
    centre_y = (box[1] + box[3]) / 2.0
    left = int(round(centre_x - (ink[0] + ink[2]) / 2.0))
    top = int(round(centre_y - (ink[1] + ink[3]) / 2.0))
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    layer.alpha_composite(rotated, (left, top))
    clip = Image.new("L", image.size, 0)
    ImageDraw.Draw(clip).rectangle(box, fill=255)
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), clip))
    image.alpha_composite(layer)


# ── the top card's art (board row 33): one optional, private bundle ──────────
# The game draws the top card's own picture beside its name: the client
# overlays CardSnapshot's thumbnail (the live-rendered ROUNDS card cropped to
# its corner band) fitted, aspect kept, into a box over an opaque backing of
# the same rect (plugin/PlayerCardsUI.cs, PlaceTopCard, on the 1.41.0 client).
# The layout's rects.badge_art_back and rects.badge_art ARE that client's
# rects, and they are the only statement of the geometry on the server: the
# patch size, the fitted box, the draw position, the bundle's admission and
# the /health word pc_art_rect are all derived from them (card_art_rect).
# The client must cover the server's patch exactly (bug 408: a patch larger
# than the client's overlay showed around it as a second copy). The server
# cannot run Unity, so the bundle carries that overlay pre-composed: one
# opaque patch per vanilla card, harvested once from the shipped client on
# the seat and fitted offline, so a render only pastes.
#
# The bundle is NOT in the repository (it is game-derived art). The api
# container gets it as a READ-ONLY bind mount at assets/pc/cards, staged per
# box outside the build context; a clone, a test process and a box without
# the mount simply have no bundle. A bundle is a directory holding exactly
# index.json (format, the certifying tool version, the harvest provenance,
# the geometry it was cut for, and canonical card name -> file, sha256,
# width, height, source thumbnail
# sha256 and rect, in the one canonical serialization), BUNDLE-DIGEST (the
# sha256 of those index bytes) and one PNG per name. It is ONE optional
# renderer input: accepted only when the provenance is present and English
# with the measured backing, the tool version is current, the geometry it was
# cut for is exactly the loaded layout's (card_art_geometry: a bundle cut for
# another rect, or one that names no geometry, is refused whole, so a box
# whose code and bundle disagree draws NO art rather than a misplaced patch),
# and EVERY expected
# name, slug binding, hash, chunk set, header, mode, opacity, backing and
# content floor checks out, and otherwise not used at all -- never partly. An absent or
# invalid bundle keeps the fingerprint valid and every face rendering, with
# the name-only badge for every card; it is never a reason to refuse a face or
# a pack (the pack writer asks _pc_require_renderer BEFORE it takes payment).
_CARD_ART_DIRNAME = "cards"        # the mount point under assets/pc, fixed by the compose file
_CARD_ART_PATH = _ASSETS_PATH / _CARD_ART_DIRNAME
CARD_ART_INDEX = "index.json"
CARD_ART_DIGEST_FILE = "BUNDLE-DIGEST"
CARD_ART_FORMAT = 2
# The bundle tool's checks marker. A bundle records the tool version that
# certified it; the renderer accepts none older than CARD_ART_MIN_TOOL_VERSION,
# the first tool that required the harvest's provenance (English, complete,
# the game and mod build, the raw thumbnail hash bound to its name, the
# MEASURED backing colour) and the content floors below. Format 1 bundles
# (sitting 1) carry neither and are refused whole.
CARD_ART_TOOL_VERSION = 2
CARD_ART_MIN_TOOL_VERSION = 2
# Content floors over the fitted art box of each patch (the #139 class: a
# capture that is blank or flat is not art). Lit = a pixel with any channel
# above the client's PROBE_CHANNEL_FLOOR (CardSnapshot.cs, 12 of 255), the
# same 8 percent floor the client applies to its own captures. The luma
# standard-deviation floor is far under every real thumbnail (the lowest of
# the 67 in each 2026-10-01 harvest was 16.6) and far over a flat fill (0).
CARD_ART_CHANNEL_FLOOR = 12
CARD_ART_LIT_FLOOR = 0.08
CARD_ART_LUMA_SD_FLOOR = 6.0
_CARD_ART_PROVENANCE_KEYS = frozenset(
    {"language", "rounds_locale", "game_build", "mod_build", "harvest", "backing_rgb", "backing_method"})
_CARD_ART_ENTRY_KEYS = frozenset({"file", "sha256", "width", "height", "source_sha256", "source_rect"})
_CARD_ART_MAX_FILE = 64 << 10
_CARD_ART_MAX_INDEX = 256 << 10
_CARD_ART_FILE_RE = regex.compile(r"\A[a-z0-9]{1,64}\.png\Z")
_CARD_ART_SHA_RE = regex.compile(r"\A[0-9a-f]{64}\Z")
# The one fingerprint record an absent or invalid bundle contributes. Both
# draw the same pixels (no art anywhere), so they share it: a bundle going
# from absent to invalid re-keys no face.
CARD_ART_NONE_IDENTITY = b"card-art:none"


def card_art_slug(name: str) -> str:
    """The bundle file stem of a canonical card name: lower-cased, every
    character outside a-z and 0-9 removed (the client's own art-key rule,
    CardImageLoader.NormalizeKey)."""
    return "".join(ch for ch in str(name).lower() if ("a" <= ch <= "z") or ("0" <= ch <= "9"))


def card_art_index_bytes(index: dict) -> bytes:
    """The one canonical serialization of a bundle index: sorted keys, no
    whitespace, UTF-8, one trailing newline. A bundle's index.json must be
    exactly these bytes, and BUNDLE-DIGEST is their sha256."""
    return (json.dumps(index, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            + "\n").encode("utf-8")


def card_art_backing_rgb() -> tuple[int, int, int]:
    """The art backing colour the layout pins (colours.badge_art_back): the
    value MEASURED in game at harvest, which every bundle's provenance must
    carry exactly. The client asks for (0.08, 0.08, 0.10), i.e. Color32
    20,20,26; the game, in its Linear colour space, puts 22,22,28 on screen
    (read back from the framebuffer by the 2026-10-01 harvest), and the
    layout carries what the screen shows."""
    return tuple(int(v) for v in LAYOUT["colours"]["badge_art_back"])


def card_art_rect() -> tuple[int, int, int, int]:
    """The art patch's rect on the 750x1050 face: rects.badge_art_back of the
    layout this process loaded, read at every call (never copied into a
    constant, so nothing on the server can state the geometry a second way)."""
    return tuple(int(v) for v in LAYOUT["rects"]["badge_art_back"])


def card_art_size() -> tuple[int, int]:
    """(width, height) of one patch at card scale: the art rect's size."""
    x0, y0, x1, y1 = card_art_rect()
    return x1 - x0, y1 - y0


def card_art_geometry() -> tuple[tuple[str, tuple[int, ...]], ...]:
    """The geometry a bundle is cut for, as the loaded layout states it: the
    patch rect and the art box the thumbnail is fitted into. Hashable, so
    the bundle reader can be keyed on it (#744). A bundle's index carries the
    same two rects under "geometry" (card_art_geometry_record) and is
    accepted only when they are these."""
    return (("badge_art", tuple(int(v) for v in LAYOUT["rects"]["badge_art"])),
            ("badge_art_back", card_art_rect()))


def card_art_geometry_record(geometry=None) -> dict:
    """The index.json form of a geometry: {rect name: [x0, y0, x1, y1]}."""
    return {name: list(rect) for name, rect in (geometry or card_art_geometry())}


def card_art_rect_word() -> str:
    """The /health word pc_art_rect: the art rect of the layout this process
    loaded, as "x0,y0,x1,y1". Release-train plumbing (#306): it tells a box
    on this geometry from a box on another one even when both draw their own
    bundle healthily, and nothing else reads it."""
    return ",".join(str(v) for v in card_art_rect())


def card_art_fit_box(src_w: int, src_h: int) -> tuple[int, int, int, int]:
    """Where a src_w x src_h thumbnail lands inside the patch: fitted into the
    art box (rects.badge_art relative to rects.badge_art_back, the client's
    preserveAspect box), aspect kept, centred. The bundle tool composes with
    this box and the content check measures inside it, so both read one
    rule."""
    back = card_art_rect()
    art = LAYOUT["rects"]["badge_art"]
    x0, y0, x1, y1 = art[0] - back[0], art[1] - back[1], art[2] - back[0], art[3] - back[1]
    bw, bh = x1 - x0, y1 - y0
    if src_w <= 0 or src_h <= 0:
        raise ValueError("card_art_source_rect")
    scale = min(bw / src_w, bh / src_h)
    w, h = max(1, round(src_w * scale)), max(1, round(src_h * scale))
    left, top = x0 + (bw - w) // 2, y0 + (bh - h) // 2
    return left, top, left + w, top + h


def card_art_content(image: Image.Image) -> tuple[float, float]:
    """(luma standard deviation, lit fraction) of an image, lit as the client
    counts it (alpha and any channel above CARD_ART_CHANNEL_FLOOR)."""
    rgba = image.convert("RGBA")
    floor = CARD_ART_CHANNEL_FLOOR
    lut = [255 if v > floor else 0 for v in range(256)]
    r, g, b, a = (band.point(lut) for band in rgba.split())
    lit_mask = ImageChops.multiply(ImageChops.lighter(ImageChops.lighter(r, g), b), a)
    pixels = rgba.width * rgba.height
    lit = (lit_mask.histogram()[255] / pixels) if pixels else 0.0
    hist = rgba.convert("RGB").convert("L").histogram()
    count = sum(hist)
    mean = sum(v * n for v, n in enumerate(hist)) / count if count else 0.0
    var = sum(n * (v - mean) ** 2 for v, n in enumerate(hist)) / count if count else 0.0
    return float(math.sqrt(var)), float(lit)


def card_art_content_check(image: Image.Image) -> tuple[float, float]:
    """The content floors, or ValueError naming the one that failed."""
    sd, lit = card_art_content(image)
    if sd < CARD_ART_LUMA_SD_FLOOR:
        raise ValueError(f"card_art_flat (luma sd {sd:.2f} < {CARD_ART_LUMA_SD_FLOOR})")
    if lit < CARD_ART_LIT_FLOOR:
        raise ValueError(f"card_art_unlit (lit {lit:.4f} < {CARD_ART_LIT_FLOOR})")
    return sd, lit


def card_art_check_provenance(index: dict) -> None:
    """The bundle-level admission: the tool version that certified it is not
    older than CARD_ART_MIN_TOOL_VERSION, and the harvest provenance is
    present and complete -- English (the mod and ROUNDS), the game and mod
    build, the harvest stamp, and the measured backing colour equal to the
    layout's. ValueError naming the first failure."""
    tool = index.get("tool_version")
    if not isinstance(tool, int) or isinstance(tool, bool) or tool < CARD_ART_MIN_TOOL_VERSION:
        raise ValueError(f"tool_version {tool!r} predates the provenance checks "
                         f"(minimum {CARD_ART_MIN_TOOL_VERSION})")
    prov = index.get("provenance")
    if not isinstance(prov, dict):
        raise ValueError("no provenance block")
    if set(prov) != _CARD_ART_PROVENANCE_KEYS:
        raise ValueError(f"provenance keys {sorted(prov)}")
    for key in ("language", "rounds_locale"):
        code = prov[key]
        if not isinstance(code, str) or not (code == "en" or code.startswith("en-")):
            raise ValueError(f"provenance {key} {code!r} is not English")
    for key in ("game_build", "mod_build", "harvest", "backing_method"):
        if not isinstance(prov[key], str) or not prov[key].strip() or prov[key].strip() == "unknown":
            raise ValueError(f"provenance {key} missing")
    rgb = prov["backing_rgb"]
    if (not isinstance(rgb, list) or len(rgb) != 3
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in rgb)
            or tuple(rgb) != card_art_backing_rgb()):
        raise ValueError(f"provenance backing_rgb {rgb!r} is not the layout's {card_art_backing_rgb()}")


def card_art_write_bundle(dest_dir, patches: dict, sources: dict, provenance: dict,
                          tool_version: int = CARD_ART_TOOL_VERSION) -> str:
    """Write a bundle directory from {canonical name: RGBA image of
    card_art_size()}: one
    canonically encoded PNG per name (IHDR/IDAT/IEND only, so no text chunk,
    path or time can ride in), index.json in its canonical serialization
    (with the geometry the patches were cut for), and
    BUNDLE-DIGEST last. `sources` maps each name to its harvest record
    ({"source_sha256", "source_rect": [x, y, w, h]}); `provenance` is the
    harvest's block (card_art_check_provenance's keys). The directory must
    not exist yet. Returns the digest. The bundle-building tool and the
    tests' synthetic bundles both write through this, so the format has one
    writer as it has one reader."""
    root = Path(dest_dir)
    width, height = card_art_size()
    root.mkdir(parents=True, exist_ok=False)
    cards = {}
    for name in sorted(patches):
        image = patches[name]
        if image.size != (width, height):
            raise ValueError("card_art_size")
        data = _encode_rgba(image)
        stem = card_art_slug(name)
        if not stem or (root / f"{stem}.png").exists():
            raise ValueError("card_art_slug")
        (root / f"{stem}.png").write_bytes(data)
        src = sources[name]
        cards[name] = {"file": f"{stem}.png", "sha256": hashlib.sha256(data).hexdigest(),
                       "width": width, "height": height,
                       "source_sha256": str(src["source_sha256"]),
                       "source_rect": [int(v) for v in src["source_rect"]]}
    index_bytes = card_art_index_bytes({"format": CARD_ART_FORMAT, "tool_version": int(tool_version),
                                        "geometry": card_art_geometry_record(),
                                        "provenance": dict(provenance), "cards": cards})
    (root / CARD_ART_INDEX).write_bytes(index_bytes)
    digest = hashlib.sha256(index_bytes).hexdigest()
    (root / CARD_ART_DIGEST_FILE).write_bytes((digest + "\n").encode("ascii"))
    return digest


@functools.lru_cache(maxsize=4)
def _card_art_names_at(assets_dir: str) -> tuple[str, ...]:
    with (Path(assets_dir) / "card_art_names.json").open("r", encoding="utf-8") as fh:
        names = json.load(fh)["names"]
    if (not isinstance(names, list) or not names or len(set(names)) != len(names)
            or not all(isinstance(name, str) and name for name in names)):
        raise ValueError("card_art_names")
    return tuple(sorted(names))


def card_art_names() -> tuple[str, ...]:
    """The canonical card names a bundle must carry, exactly: the tracked
    assets/pc/card_art_names.json (migration 333's names; a test holds the
    two equal)."""
    return _card_art_names_at(_assets_dir())


def _card_art_stamps(assets_dir: Path) -> tuple:
    """(name, size, mtime_ns) of every entry in the bundle directory, sorted;
    ("<absent>",) when it is not a readable directory. A cache key and a
    fingerprint stamp, so it never raises.

    The directory parameters of the bundle readers are named `assets_dir` on
    purpose: the renderer's read rule (test_discord_collection_server's
    _face_source_findings) admits a read through such a parameter only when
    every call in this module hands it a path under the assets tree, and the
    renderer's bundle is assets/pc/cards (_CARD_ART_PATH). The bundle tool
    calls the same readers on a candidate directory; that is its own job."""
    try:
        if not assets_dir.is_dir():
            return ("<absent>",)
        out = []
        for entry in sorted(assets_dir.iterdir(), key=lambda item: item.name):
            st = entry.stat()
            out.append((entry.name, int(st.st_size), int(st.st_mtime_ns), entry.is_file()))
        return tuple(out)
    except OSError:
        return ("<unreadable>",)


@dataclass(frozen=True)
class CardArtBundle:
    """One reading of the bundle directory. `status` is accepted, absent or
    invalid; `patches` maps a canonical name to its (card, tile) images and is
    empty unless accepted; `identity` is the renderer-fingerprint payload."""
    status: str
    reason: str
    digest: str
    identity: bytes
    patches: dict = field(default_factory=dict, compare=False, repr=False)


def _card_art_refuse(reason: str) -> CardArtBundle:
    return CardArtBundle("invalid", reason, "", CARD_ART_NONE_IDENTITY, {})


def _card_art_decode(data: bytes) -> Image.Image:
    """One patch's pixels: the container walked (every CRC), the chunk set
    exactly IHDR/IDAT/IEND, the header card_art_size() 8-bit RGBA
    non-interlaced, a PNG that decodes in full to RGBA at that size, and every
    pixel opaque."""
    width, height = card_art_size()
    chunks = png_chunks(data)
    if any(kind not in _PNG_OUTPUT_CHUNKS for kind, _ in chunks):
        raise ValueError("card_art_chunks")
    if png_ihdr(data) != (width, height, 8, 6, 0):
        raise ValueError("card_art_header")
    with Image.open(io.BytesIO(data)) as source:
        if (source.format or "").upper() != "PNG":
            raise ValueError("card_art_format")
        source.load()
        if source.mode != "RGBA" or source.size != (width, height):
            raise ValueError("card_art_mode")
        image = Image.frombytes("RGBA", source.size, source.tobytes())
    if image.getchannel("A").getextrema() != (255, 255):
        raise ValueError("card_art_opacity")
    return image


def card_art_check_entry_shape(name: str, entry) -> None:
    """One index entry's shape, or ValueError: exactly the entry keys, the
    file bound to its name by the slug rule (so two names cannot trade files
    in the index), a sha256, the card_art_size() size, and the harvest record
    (the raw thumbnail's sha256 and its source rect)."""
    width, height = card_art_size()
    if not isinstance(entry, dict) or set(entry) != _CARD_ART_ENTRY_KEYS:
        raise ValueError("entry keys")
    if (not isinstance(entry["file"], str) or not _CARD_ART_FILE_RE.match(entry["file"])
            or not isinstance(entry["sha256"], str) or not _CARD_ART_SHA_RE.match(entry["sha256"])
            or entry["width"] != width or entry["height"] != height):
        raise ValueError("entry shape")
    if entry["file"] != card_art_slug(name) + ".png":
        raise ValueError(f"file {entry['file']!r} is not the name's slug {card_art_slug(name)!r}")
    if not isinstance(entry["source_sha256"], str) or not _CARD_ART_SHA_RE.match(entry["source_sha256"]):
        raise ValueError("source_sha256")
    rect = entry["source_rect"]
    if (not isinstance(rect, list) or len(rect) != 4
            or not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in rect)
            or rect[2] <= 0 or rect[3] <= 0):
        raise ValueError("source_rect")


def card_art_check_entry(assets_dir: Path, entry: dict) -> tuple[bytes, Image.Image]:
    """(bytes, decoded patch) of one index entry, or ValueError naming why
    not: the file present and within the cap, its sha256 the index's,
    _card_art_decode's checks, every pixel outside the fitted art box the
    layout's backing colour, and the content floors inside it. The bundle
    loader and the validation tool both call this (after
    card_art_check_entry_shape), so a tool PASS is exactly what the renderer
    accepts."""
    path = Path(assets_dir) / entry["file"]
    if not path.is_file():
        raise ValueError("file missing")
    if path.stat().st_size > _CARD_ART_MAX_FILE:
        raise ValueError("file too large")
    data = path.read_bytes()
    if len(data) > _CARD_ART_MAX_FILE:
        raise ValueError("file too large")
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("hash mismatch")
    try:
        image = _card_art_decode(data)
    except ValueError as exc:
        raise ValueError(f"patch refused ({exc})") from exc
    except Exception as exc:                         # noqa: BLE001 -- a decode failure of any kind
        raise ValueError(f"patch refused (decode: {type(exc).__name__})") from exc
    box = card_art_fit_box(entry["source_rect"][2], entry["source_rect"][3])
    backing = Image.new("RGBA", image.size, card_art_backing_rgb() + (255,))
    backing.paste(image.crop(box), box[:2])
    if backing.tobytes() != image.tobytes():
        raise ValueError("patch refused (card_art_backing: a pixel outside the fitted art is not the backing)")
    try:
        card_art_content_check(image.crop(box))
    except ValueError as exc:
        raise ValueError(f"patch refused ({exc})") from exc
    return data, image


@functools.lru_cache(maxsize=4)
def _card_art_bundle_at(assets_dir: str, names: tuple[str, ...], geometry: tuple,
                        _stamps: tuple) -> CardArtBundle:
    """Read and validate the whole bundle, or refuse the whole bundle. Keyed
    on the directory, the expected names, the layout's art geometry
    (card_art_geometry) and the directory's stamps, never on a module global
    read inside (#744). Every size and box check below reads the layout, and
    the geometry gate has just required the bundle's geometry to equal the
    `geometry` key, so the key covers them."""
    root = Path(assets_dir)
    try:
        if not root.is_dir():
            return CardArtBundle("absent", "no bundle directory", "", CARD_ART_NONE_IDENTITY, {})
        listed = sorted(entry.name for entry in root.iterdir())
        if not listed:
            return CardArtBundle("absent", "empty bundle directory", "", CARD_ART_NONE_IDENTITY, {})
        if CARD_ART_INDEX not in listed:
            return _card_art_refuse("no index.json")
        index_bytes = (root / CARD_ART_INDEX).read_bytes()
        if len(index_bytes) > _CARD_ART_MAX_INDEX:
            return _card_art_refuse("index.json too large")
        try:
            index = json.loads(index_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return _card_art_refuse("index.json is not JSON")
        if not isinstance(index, dict) or index.get("format") != CARD_ART_FORMAT:
            return _card_art_refuse(f"index.json format {index.get('format') if isinstance(index, dict) else None!r}"
                                    f" is not {CARD_ART_FORMAT} (a bundle older than the provenance checks)")
        # The geometry gate (bug 408). A bundle is cut for one patch rect and
        # one art box; drawn under any other layout it would be pasted at the
        # wrong size or place, so a bundle whose recorded geometry is not the
        # loaded layout's -- or that records none, as every bundle before this
        # gate did -- is refused whole and the face draws NO art.
        if index.get("geometry") != card_art_geometry_record(geometry):
            return _card_art_refuse(f"geometry: the bundle was cut for {index.get('geometry')!r}, "
                                    f"the layout is {card_art_geometry_record(geometry)!r}")
        if not isinstance(index.get("provenance"), dict):
            return _card_art_refuse("provenance: no provenance block")
        if (set(index) != {"format", "tool_version", "geometry", "provenance", "cards"}
                or not isinstance(index.get("cards"), dict)):
            return _card_art_refuse("index.json shape")
        if card_art_index_bytes(index) != index_bytes:
            return _card_art_refuse("index.json is not in its canonical serialization")
        try:
            card_art_check_provenance(index)
        except ValueError as exc:
            return _card_art_refuse(f"provenance: {exc}")
        cards = index["cards"]
        if tuple(sorted(cards)) != names:
            missing = sorted(set(names) - set(cards))
            extra = sorted(set(cards) - set(names))
            return _card_art_refuse(f"name set differs: {len(missing)} missing, {len(extra)} extra")
        digest = hashlib.sha256(index_bytes).hexdigest()
        if CARD_ART_DIGEST_FILE not in listed:
            return _card_art_refuse("no BUNDLE-DIGEST")
        if (root / CARD_ART_DIGEST_FILE).read_bytes() != (digest + "\n").encode("ascii"):
            return _card_art_refuse("BUNDLE-DIGEST does not match index.json")
        files = []
        for name in names:
            entry = cards[name]
            try:
                card_art_check_entry_shape(name, entry)
            except ValueError as exc:
                return _card_art_refuse(f"entry shape ({exc}): {name!r}")
            files.append(entry["file"])
        if len(set(files)) != len(files):
            return _card_art_refuse("two names share one file")
        if len({cards[name]["source_sha256"] for name in names}) != len(names):
            return _card_art_refuse("two names share one source thumbnail")
        if listed != sorted(files + [CARD_ART_INDEX, CARD_ART_DIGEST_FILE]):
            return _card_art_refuse("the directory holds files the index does not name, or lacks some")
        patches: dict[str, tuple[Image.Image, Image.Image]] = {}
        identity = hashlib.sha256()
        _frame_hash_record(identity, CARD_ART_INDEX, index_bytes)
        for name in names:
            try:
                data, card = card_art_check_entry(root, cards[name])
            except ValueError as exc:
                return _card_art_refuse(f"{exc}: {name!r}")
            patches[name] = (card, card.reduce(2))
            _frame_hash_record(identity, cards[name]["file"], data)
        return CardArtBundle("accepted", "", digest,
                             b"card-art:accepted:" + identity.hexdigest().encode("ascii"), patches)
    except OSError as exc:
        return _card_art_refuse(f"unreadable: {type(exc).__name__}")


_CARD_ART_LOGGED: set = set()


def card_art_bundle() -> CardArtBundle:
    """The bundle as the renderer uses it right now (one validated reading per
    distinct directory state). The first reading of each state logs one line."""
    bundle = _card_art_bundle_at(str(_CARD_ART_PATH), card_art_names(), card_art_geometry(),
                                 _card_art_stamps(_CARD_ART_PATH))
    note = (bundle.status, bundle.digest, bundle.reason)
    if note not in _CARD_ART_LOGGED:
        _CARD_ART_LOGGED.add(note)
        if bundle.status == "accepted":
            print(f"[PC-ART] card art bundle accepted: {len(bundle.patches)} cards, digest {bundle.digest[:16]}")
        else:
            print(f"[PC-ART] card art bundle {bundle.status} ({bundle.reason}): every top card draws the "
                  f"name-only badge")
    return bundle


def card_art_patch(top_name: str, size: str) -> Image.Image | None:
    """The accepted patch for a canonical top-card name at one size, or None.
    THE resolver: drawing and every art header ask this and nothing else."""
    entry = card_art_bundle().patches.get(top_name)
    if entry is None:
        return None
    return entry[0] if size == "card" else entry[1]


def top_card_name(spec: dict) -> str:
    """The spec's top card as render_face reads it. Normalised, not merely
    truthy: the spec builders project the name through `coverage_strip`, which
    collapses to "" -- so a value that is only whitespace means the same "no
    top card" that "" does, and must not draw the badge chrome around an
    empty column."""
    return " ".join(str(spec.get("top_card") or "").split())


def card_art_drawn(spec: dict) -> bool:
    """Whether render_face(spec, ...) pastes a top-card art patch: the same
    resolver, the same name. The X-Face-Art and composite art headers."""
    name = top_card_name(spec)
    patch = card_art_patch(name, "card") if name else None
    return patch is not None and patch.size == card_art_size()


_CARD_ART_MISSING_LOGGED: set = set()


def _draw_badge_art(image: Image.Image, top_name: str, scale: float, size: str) -> bool:
    """Layers 13-14 of the in-game card: the art backing and the top card's
    art, one opaque patch over rects.badge_art_back. Drawn after the badge
    name, as the client's overlay sits above the whole face: the patch is
    opaque, so it covers whatever the earlier layers drew inside its rect,
    the name rect's overlap included, exactly as the in-game overlay does.
    Nothing is drawn when the accepted bundle has no patch for the name: the
    badge then stands as before (fill, frame, name). A patch whose size is
    not the scaled rect's is not drawn either -- never an exception out of a
    render; the self-test then reads 0. (A bundle cut for another layout
    never gets here: the reader's geometry gate refuses it whole.)
    Returns whether a patch was pasted."""
    patch = card_art_patch(top_name, size)
    if patch is None:
        if (top_name != CARD_ART_SENTINEL and top_name not in _CARD_ART_MISSING_LOGGED
                and card_art_bundle().status == "accepted"):
            _CARD_ART_MISSING_LOGGED.add(top_name)
            print(f"[PC-ART] no art for top card {top_name!r} - badge drawn without art")
        return False
    box = _scale_rect(card_art_rect(), scale)
    if patch.size != (box[2] - box[0], box[3] - box[1]):
        if ("<size>", size) not in _CARD_ART_MISSING_LOGGED:
            _CARD_ART_MISSING_LOGGED.add(("<size>", size))
            print(f"[PC-ART] art patch {patch.size} does not fit the {size} rect {box} - not drawn")
        return False
    image.alpha_composite(patch, (box[0], box[1]))
    return True


def _draw_badge(image: Image.Image, band_colour: tuple[int, int, int], name: str,
                theme_rgb: tuple[int, int, int] | None, scale: float, size: str) -> None:
    """The top-card badge: the band frame over the card fill, the ROUNDS card's
    own name reading upward in that card's theme colour, and the card's own
    art beside it when the accepted bundle carries it (_draw_badge_art). The
    client still lays its live thumbnail over the same rect in game.

    The card fill stays. The portrait rect overlaps this box and is pasted
    before it, so without the fill a Discord or bot face would show the
    subject's portrait through the frame; and an un-updated client still
    paints an opaque panel matched to `colours.card` over part of the area.
    """
    badge = _scale_rect(LAYOUT["rects"]["badge"], scale)
    _fill_rounded(image, badge, _scale_value(20, scale), _rgba(LAYOUT["colours"]["card"]))
    neutral = _asset("BadgeFrame.png", size).convert("RGBA")
    tint = Image.new("RGBA", neutral.size, _rgba(band_colour))
    tinted = ImageChops.multiply(neutral, tint)
    tinted.putalpha(neutral.getchannel("A"))
    image.alpha_composite(tinted)
    _draw_badge_name(image, name, theme_rgb or band_colour, scale)
    _draw_badge_art(image, name, scale, size)


# ── the autograph of a signed print, in the subject's shop name styling ──────
# The style is the spec's `sign` (pc_signature.signature_style: fill solid /
# gradient / rainbow with its hex codes, a neon glow, the case, the size band
# and the four flags); None is the plain autograph, drawn exactly as before
# the Sept 14 batch. The line is built as an alpha MASK (white ink, the bold
# stroke, underline and strike drawn in) and the colour is laid through it,
# which is what lets one shaped line carry a gradient or rainbow bands.
_SIGN_SMALLCAP_RATIO = 0.78     # lower-case letters as capitals at this share of the size
_SIGN_SPACING_EM = 0.16         # the "spaced" font: the extra advance after each grapheme, in em
_SIGN_ITALIC_SHEAR = 0.20       # x shift per px of height above the baseline
_SIGN_GLOW_ALPHA = 150          # the neon halo's peak alpha under the letters
_SIGN_SIZE_MAX = 96             # the plain fit's start; a size band scales it (pc_signature.SIZES)
_SIGN_SIZE_MIN = 40
_SIGN_MARGIN = 10               # card px kept between the line and the autograph rect's left edge
_SIGN_SEAL_GAP = 12             # card px kept between the line's end and the SIGNED seal


def _sign_style(style) -> dict | None:
    return style if isinstance(style, dict) else None


def _hex_rgb(code: str) -> tuple[int, int, int]:
    value = str(code).lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _sign_case(name: str, style) -> str:
    style = _sign_style(style)
    if style and style.get("case") == "caps":
        return name.upper()
    return name


# A piece of a spaced line: a word of a script whose letters hold together
# along the line (Arabic's joined forms, the headline of Devanagari and
# Bengali: a gap inside such a word tears it), or one grapheme. By the letters
# and not by the font: the script face draws Devanagari itself.
_SIGN_PIECE_RE = regex.compile(
    r"(?:(?=[\p{Script=Arabic}\u0640\p{Script=Devanagari}\p{Script=Bengali}])\X)+|\X")


def _sign_spaced(text: str) -> list[str]:
    """The pieces of a spaced line from left to right. The LINE is ordered
    first and spaced after: each piece is drawn alone, so nobody else reverses
    the pieces of a right-to-left run or mirrors a bracket among them
    (`_runs` has done both for a run without a strong letter)."""
    line: list[str] = []
    for _role, value, level in _visual(_runs(text, "script")):
        pieces = _SIGN_PIECE_RE.findall(value)
        if level % 2 and any(_bidi_class(char) in ("R", "AL") for char in value):
            pieces = [piece.translate(_BIDI_MIRROR) for piece in reversed(pieces)]
        line.extend(pieces)
    return line


def _sign_pieces(text: str, size: int, style) -> tuple[list[tuple[str, int]], float]:
    """The line as (text, font px) pieces on one baseline, and the gap laid
    after each piece but the last: one piece for a plain line; for small
    caps, stretches of lower-case letters upper-cased at the small size; for
    the spaced font, `_sign_spaced`'s pieces with the spacing between."""
    style = _sign_style(style)
    case = style.get("case") if style else None
    if case == "smallcaps":
        small = max(1, int(round(size * _SIGN_SMALLCAP_RATIO)))
        pieces: list[tuple[str, int]] = []
        for cluster in graphemes(text):
            lower = cluster.islower()
            piece = (cluster.upper() if lower else cluster, small if lower else size)
            if pieces and pieces[-1][1] == piece[1]:
                pieces[-1] = (pieces[-1][0] + piece[0], piece[1])
            else:
                pieces.append(piece)
        return pieces, 0.0
    if case == "spaced":
        return [(piece, size) for piece in _sign_spaced(text)], size * _SIGN_SPACING_EM
    return [(text, size)], 0.0


def _sign_layout(text: str, size: int, style):
    """Every visual run of the line as (x, role, value, px, advance, ascent,
    descent, emoji image), with the line's ink width, ascent and descent.
    A plain style lays out exactly what _render_text_line draws."""
    pieces, gap = _sign_pieces(text, size, style)
    runs = []
    x = 0.0
    ascent = descent = 0
    for index, (piece, px) in enumerate(pieces):
        for role, value, _level in _visual(_runs(piece, "script")):
            advance, run_ascent, run_descent, image = _run_metrics(role, value, px)
            runs.append((x, role, value, px, advance, run_ascent, run_descent, image))
            x += advance
            ascent = max(ascent, run_ascent)
            descent = max(descent, run_descent)
        if index + 1 < len(pieces):
            x += gap
    return runs, x, max(1, ascent), descent


def _sign_width(text: str, size: int, style) -> float:
    return _sign_layout(text, size, style)[1]


def _sign_ink_height(text: str, size: int, style) -> int:
    """The line's ink height: the glyphs' own boxes, not the font's nominal
    ascent and descent (Kalam sets those far outside its letters), plus an
    underline's depth."""
    runs = _sign_layout(text, size, style)[0]
    top = bottom = None
    for _x, role, value, px, _advance, _asc, _desc, image in runs:
        if image is not None:
            run_top, run_bottom = -image.height, 0
        else:
            bbox = _font(role, px).getbbox(value, anchor="ls")
            run_top, run_bottom = bbox[1], bbox[3]
        top = run_top if top is None else min(top, run_top)
        bottom = run_bottom if bottom is None else max(bottom, run_bottom)
    if top is None:
        return 0
    style = _sign_style(style)
    if style and style.get("underline"):
        bottom = max(bottom, int(round(size * 0.12)) + max(2, int(round(size * 0.055))))
    return bottom - top


def _autograph_box(scale: float) -> tuple[int, int]:
    """(max width, max height) of the autograph line at this scale. The line
    is centred on its anchor and has to end before the SIGNED seal, whose
    rect overlaps the autograph rect's right end (a name that filled the
    old 380 px measure ran under the seal), and its ink has to fit the
    rect's height; the 6-degree tilt's corners are the clip's business."""
    rect, seal = LAYOUT["rects"]["autograph"], LAYOUT["rects"]["seal"]
    anchor_x = LAYOUT["anchors"]["autograph"][0]
    half = min(anchor_x - rect[0] - _SIGN_MARGIN, seal[0] - _SIGN_SEAL_GAP - anchor_x)
    return _scale_value(2 * half, scale), _scale_value(rect[3] - rect[1], scale)


def _autograph_fit(name: str, scale: float, style=None) -> tuple[str, int]:
    """(fitted text, font px): the largest size, from the top of the style's
    band down, at which the styled line fits the autograph's width and the
    rect's height; else the floor with the name cut and an ellipsis — the
    shrink-then-cut rule of _fit_text, on the styled measure. A band above
    1 only raises where the fit STARTS, so a long or tall name is bounded by
    the card exactly as a plain one is (product owner: never too big); the
    band below 1 shrinks the fitted size itself, so it always shows, and
    never under the floor (never too small)."""
    style = _sign_style(style)
    mult = float(style.get("size") or 1.0) if style else 1.0
    max_width, max_height = _autograph_box(scale)
    text = _sign_case(name, style)
    top = max(1, _scale_value(int(round(_SIGN_SIZE_MAX * max(1.0, mult))), scale))
    floor = max(1, _scale_value(_SIGN_SIZE_MIN, scale))

    def fits(size: int) -> bool:
        return (_sign_width(text, size, style) <= max_width
                and _sign_ink_height(text, size, style) <= max_height)

    # The largest size in [floor, top] that fits, by bisection: both measures
    # grow with the size, and every size is a candidate (a coarser ladder
    # from a band's own top landed a long name BELOW its plain size).
    if fits(top):
        size = top
    elif fits(floor):
        low, high = floor, top
        while high - low > 1:
            middle = (low + high) // 2
            if fits(middle):
                low = middle
            else:
                high = middle
        size = low
    else:
        size = None
    if size is None:
        clusters = graphemes(text)
        while clusters and _sign_width("".join(clusters) + "...", floor, style) > max_width:
            clusters.pop()
        fitted = ("".join(clusters) + "...", floor)
    else:
        fitted = (text, size)
    if mult < 1.0:
        fitted = (fitted[0], max(floor, int(round(fitted[1] * mult))))
    return fitted


def _sign_mask(fitted: str, size: int, style, stroke: int):
    """The line as an RGBA mask (white ink; the stroke, underline and strike
    drawn in), the emoji runs to lay over it in colour, the ink width and the
    baseline's y inside the mask."""
    runs, width, ascent, descent = _sign_layout(fitted, size, style)
    pad = stroke + 2
    mask = Image.new("RGBA", (int(math.ceil(width)) + 2 * pad + 2, ascent + descent + 2 * pad), (0, 0, 0, 0))
    draw = ImageDraw.Draw(mask)
    baseline = pad + ascent
    white = (255, 255, 255, 255)
    emoji = []
    for x, role, value, px, _advance, _asc, _desc, image in runs:
        if image is not None:
            emoji.append((int(round(pad + x)), max(0, baseline - image.height), image))
            continue
        draw.text((pad + x, baseline), value, font=_font(role, px), fill=white, anchor="ls",
                  stroke_width=stroke, stroke_fill=white)
    style = _sign_style(style)
    if style and width > 0:
        thickness = max(2, int(round(size * 0.055)))
        left, right = pad, pad + int(math.ceil(width))
        if style.get("underline"):
            top = baseline + int(round(size * 0.12))
            draw.rectangle((left, top, right, top + thickness), fill=white)
        if style.get("strike"):
            top = baseline - int(round(size * 0.30))
            draw.rectangle((left, top, right, top + thickness), fill=white)
    return mask, emoji, width, baseline


def _sign_fill(style, size_wh: tuple[int, int], alpha: Image.Image, characters: int,
               default_rgb: tuple[int, int, int]) -> Image.Image:
    """The colour under the mask: solid, a left-to-right gradient across the
    ink, or rainbow bands, one per non-space character of the line."""
    style = _sign_style(style)
    width, height = size_wh
    fill = style.get("fill") if style else "solid"
    bbox = alpha.getbbox()
    if fill == "gradient" and bbox and style.get("rgb") and style.get("rgb2"):
        start, end = _hex_rgb(style["rgb"]), _hex_rgb(style["rgb2"])
        left, right = bbox[0], max(bbox[0] + 1, bbox[2])
        ramp = Image.new("L", (width, height), 0)
        ramp.paste(255, (right, 0, width, height))
        ramp.paste(Image.linear_gradient("L").rotate(90, expand=True).resize((right - left, height)), (left, 0))
        return Image.composite(Image.new("RGBA", (width, height), end + (255,)),
                               Image.new("RGBA", (width, height), start + (255,)), ramp)
    if fill == "rainbow" and bbox:
        bands = Image.new("RGBA", (width, height), _SIGN_RAINBOW[0] + (255,))
        draw = ImageDraw.Draw(bands)
        count = max(1, characters)
        left, right = bbox[0], max(bbox[0] + 1, bbox[2])
        band = (right - left) / count
        for index in range(count):
            x0 = left + int(round(index * band))
            x1 = right if index + 1 == count else left + int(round((index + 1) * band))
            draw.rectangle((x0, 0, max(x0, x1 - 1), height), fill=_SIGN_RAINBOW[index % len(_SIGN_RAINBOW)] + (255,))
        draw.rectangle((right, 0, width, height), fill=_SIGN_RAINBOW[(count - 1) % len(_SIGN_RAINBOW)] + (255,))
        return bands
    rgb = _hex_rgb(style["rgb"]) if style and style.get("rgb") else tuple(int(v) for v in default_rgb)
    return Image.new("RGBA", (width, height), rgb + (255,))


def _draw_autograph(image: Image.Image, name: str, scale: float, style=None) -> None:
    style = _sign_style(style)
    box = _scale_rect(LAYOUT["rects"]["autograph"], scale)
    center = tuple(_scale_value(value, scale) for value in LAYOUT["anchors"]["autograph"])
    fitted, font_size = _autograph_fit(name, scale, style)
    stroke = max(1, int(round(font_size * 0.03))) if style and style.get("bold") else 0
    mask, emoji, _width, baseline = _sign_mask(fitted, font_size, style, stroke)
    alpha = mask.getchannel("A")
    characters = sum(1 for cluster in graphemes(fitted) if not cluster.isspace())
    ink = _sign_fill(style, mask.size, alpha, characters, LAYOUT["colours"]["sign"])
    ink.putalpha(alpha)
    for x, y, run_image in emoji:
        ink.alpha_composite(run_image, (x, y))
    extra = 0
    if style and style.get("italic"):
        # Lean right: widen, then map every row's x back by its height above
        # the baseline (x_src = x_dst + shear * (y - baseline)).
        extra = int(math.ceil(_SIGN_ITALIC_SHEAR * ink.height))
        wide = Image.new("RGBA", (ink.width + extra, ink.height), (0, 0, 0, 0))
        wide.alpha_composite(ink, (0, 0))
        ink = wide.transform(wide.size, Image.Transform.AFFINE,
                             (1, _SIGN_ITALIC_SHEAR, -_SIGN_ITALIC_SHEAR * baseline, 0, 1, 0),
                             resample=Image.Resampling.BICUBIC)
    alpha = ink.getchannel("A")
    # The line's box centred on the anchor, as the plain "mm" draw centred it.
    left = int(round(center[0] - (ink.width - extra) / 2))
    top = int(round(center[1] - ink.height / 2))
    layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
    shadow = _scale_value(4, scale)
    shade = Image.new("RGBA", ink.size, (0, 0, 0, 255))
    shade.putalpha(ImageChops.multiply(alpha, Image.new("L", ink.size, 200)))
    layer.alpha_composite(shade, (left + shadow, top + shadow))
    if style and style.get("glow"):
        # The halo in the glow's own colour (a neon's, or a plain glow's),
        # under the shadow-free ink: blurred alpha, capped, then coloured.
        halo = Image.new("L", image.size, 0)
        halo.paste(alpha, (left, top))
        halo = halo.filter(ImageFilter.GaussianBlur(max(2.0, font_size * 0.10)))
        halo = halo.point(lambda value: value * _SIGN_GLOW_ALPHA // 255)
        glow = Image.new("RGBA", image.size, _hex_rgb(style["glow"]) + (255,))
        glow.putalpha(halo)
        layer.alpha_composite(glow)
    layer.alpha_composite(ink, (left, top))
    layer = layer.rotate(6, resample=Image.Resampling.BICUBIC, center=center)
    clipped = Image.new("RGBA", image.size, (0, 0, 0, 0))
    clipped.alpha_composite(layer)
    clip = Image.new("L", image.size, 0)
    ImageDraw.Draw(clip).rectangle(box, fill=255)
    clipped.putalpha(ImageChops.multiply(clipped.getchannel("A"), clip))
    image.alpha_composite(clipped)


def _draw_seal(image: Image.Image, labels: dict[str, str], scale: float, size: str) -> None:
    image.alpha_composite(_asset("SignedSeal.png", size).convert("RGBA"))
    anchor = tuple(_scale_value(value, scale) for value in LAYOUT["anchors"]["seal_label"])
    _draw_fitted(image, anchor, labels["pc.signed"], _scale_value(88, scale),
                 22, 14, scale, (60, 40, 10, 255), "mm", "bold")


def _draw_stats(image: Image.Image, spec: dict, labels: dict[str, str], scale: float) -> None:
    label_colour = _rgba(LAYOUT["colours"]["label"])
    white = _rgba(LAYOUT["colours"]["white"])
    anchors = LAYOUT["anchors"]
    entries = (
        ("pc.stat.rank", "stat_rank_label", 224, 22, "lm"),
        ("pc.stat.rating", "stat_rating_label", 224, 22, "rm"),
        ("pc.stat.pool", "stat_pool_label", 160, 20, "lm"),
        ("pc.stat.board", "stat_board_label", 160, 20, "mm"),
        ("pc.stat.record", "stat_record_label", 160, 20, "rm"),
    )
    for identifier, anchor_name, width, maximum, anchor in entries:
        xy = tuple(_scale_value(value, scale) for value in anchors[anchor_name])
        _draw_fitted(image, xy, labels[identifier], _scale_value(width, scale), maximum, 14,
                     scale, label_colour, anchor, "bold")

    title = "" if spec.get("title") is None else str(spec["title"])
    title_colour = spec.get("title_rgb")
    if title_colour is None:
        title_colour = LAYOUT["colours"]["label"]
    xy = tuple(_scale_value(value, scale) for value in anchors["stat_title_value"])
    _draw_fitted(image, xy, title, _scale_value(380, scale), 40, 28, scale,
                 _rgba(title_colour), "lm", "black")

    rating = labels["pc.unranked"] if spec.get("rating") is None else str(int(spec["rating"]))
    xy = tuple(_scale_value(value, scale) for value in anchors["stat_rating_value"])
    _draw_fitted(image, xy, rating, _scale_value(198, scale), 66, 28, scale,
                 white, "rm", "black")

    board_rank = "—" if spec.get("board_rank") is None else f"#{int(spec['board_rank'])}"
    values = (
        (f"#{int(spec['pool_rank'])}", "stat_pool_value", "lm"),
        (board_rank, "stat_board_value", "mm"),
        (f"{int(spec['wins'])}W  {int(spec['losses'])}L", "stat_record_value", "rm"),
    )
    for value, anchor_name, anchor in values:
        xy = tuple(_scale_value(component, scale) for component in anchors[anchor_name])
        _draw_fitted(image, xy, value, _scale_value(160, scale), 32, 20, scale,
                     white, anchor, "black")


def _face_ground(spec: dict, size: str):
    """(the band's empty body, the portrait's rect in it, the portrait's
    rounded mask): what `_face_over` is drawn over, but for the portrait."""
    if size not in ("card", "tile"):
        raise ValueError("size")
    if not isinstance(spec, dict) or spec.get("band") not in BANDS:
        raise ValueError("band")
    scale = 1.0 if size == "card" else 0.5
    edge = PORTRAIT_CARD if size == "card" else PORTRAIT_TILE
    body = _asset(f"Base_{spec['band']}.png", size).convert("RGBA").copy()
    if body.size != ((CARD_W, CARD_H) if size == "card" else (TILE_W, TILE_H)):
        raise ValueError("asset_size")
    return body, _scale_rect(LAYOUT["rects"]["portrait"], scale), _rounded_mask(edge, edge, _scale_value(28, scale))


def _layer_over(body, layer: Image.Image):
    """One of the kit's whole layers over the body; its size is the body's."""
    if isinstance(body, FaceWindow):
        return body.whole(layer)
    return Image.alpha_composite(body, layer)


def _face_over(body, spec: dict, labels: dict, size: str):
    """Everything of a face that lies over its portrait, in its order. The
    ONE statement of it: `render_face` runs it on the whole body, FaceWindow
    keeps its steps for a window. A step reads the body only through
    `_layer_over`, `_foil`, `_fill_rounded` and `alpha_composite`."""
    scale = 1.0 if size == "card" else 0.5
    band = str(spec["band"])
    colour = tuple(int(value) for value in LAYOUT["colours"]["bands"][band])
    effective = _effective_labels(labels)
    raw_name = "" if spec.get("name") is None else str(spec.get("name"))
    display_name = raw_name or effective["pc.unnamed"]

    body = _layer_over(body, _asset(f"Frame_{band}.png", size).convert("RGBA"))
    body = _layer_over(body, _asset(f"Plates_{band}.png", size).convert("RGBA"))
    if bool(spec.get("foil")):
        body = _foil(body, size)

    _draw_stats(body, spec, effective, scale)
    top_name = top_card_name(spec)
    if top_name:
        _draw_badge(body, colour, top_name, spec.get("top_card_rgb"), scale, size)
    if bool(spec.get("signed")):
        _draw_autograph(body, display_name, scale, spec.get("sign"))
        _draw_seal(body, effective, scale, size)

    chip_text = (0, 0, 0) if _luminance(colour) > 150 else (255, 255, 255)
    right = _scale_value(696, scale)
    chip_left = _draw_chip(body, right, _scale_value(38, scale), effective[f"pc.band.{band}"],
                           effective[f"pc.band_short.{band}"], colour, chip_text, scale, size == "tile")
    if bool(spec.get("foil")):
        # The foil chip sits in the name's row too (88..132 against a name
        # centred on 85), so the nearer of the two edges bounds the name.
        chip_left = min(chip_left, _draw_chip(body, right, _scale_value(88, scale), effective["pc.foil"],
                                              effective["pc.foil_short"], (255, 255, 255), (20, 20, 24),
                                              scale, size == "tile"))

    # The tile decides its name against the CARD's chip (r6 L9): the same full
    # chip at card scale, the foil chip narrowing it the same way.
    card_chip_left = _scale_value(696, 1.0) - _chip_width(effective[f"pc.band.{band}"], effective[f"pc.band_short.{band}"], 1.0, False)
    if bool(spec.get("foil")):
        card_chip_left = min(card_chip_left, _scale_value(696, 1.0) - _chip_width(effective["pc.foil"], effective["pc.foil_short"], 1.0, False))
    fitted_name, name_size = _name_fit(display_name, size, chip_left - _scale_value(NAME_CHIP_GAP, scale),
                                       card_edge=(card_chip_left - NAME_CHIP_GAP) if size == "tile" else None)
    subtitle = "" if spec.get("subtitle") is None else str(spec["subtitle"]).strip()
    # A shop title the player wears sits under the name as a subtitle; the
    # name moves up to make the room (the RANK slot below draws the tier and
    # only the tier — 2026-09-12). No subtitle: the name keeps its anchor.
    name_key = "name_subtitled" if subtitle else "name"
    name_anchor = tuple(_scale_value(value, scale) for value in LAYOUT["anchors"][name_key])
    _draw_text(body, name_anchor, fitted_name, name_size, _rgba(LAYOUT["colours"]["white"]),
               "lm", "black")
    if subtitle:
        sub_anchor = tuple(_scale_value(value, scale) for value in LAYOUT["anchors"]["subtitle"])
        _draw_fitted(body, sub_anchor, subtitle, _scale_value(436, scale), 22, 14, scale,
                     _rgba(LAYOUT["colours"]["label"]), "lm", "bold")

    if size == "card":
        # The separator belongs BETWEEN two parts. The /card preview has no
        # minted date, and drawing it anyway left the footer ending in a
        # dangling "·" under the preview label.
        footer_left = "  ·  ".join(part for part in (str(spec.get("edition_label") or "").strip(),
                                                     str(spec.get("minted_on") or "").strip()) if part)
        footer_right = str(spec.get("print_short", ""))
        left_xy = tuple(LAYOUT["anchors"]["footer_left"])
        right_xy = tuple(LAYOUT["anchors"]["footer_right"])
        footer_fill = _rgba(LAYOUT["colours"]["dim"])
        _draw_fitted(body, left_xy, footer_left, 500, 22, 14, 1.0,
                     footer_fill, "lm", "bold")
        _draw_fitted(body, right_xy, footer_right, 150, 22, 14, 1.0,
                     footer_fill, "rm", "bold")
    return body


class FaceWindow:
    """One window of a face, drawn over one portrait after another.

    A dance card's atlas shows the portrait's window of the face in 80 to 120
    frames, and only the portrait moves. `_face_over` runs ONCE here, on this
    object in the body's place, and each of its steps is kept, cut to the
    window; `draw` runs them over a portrait. The steps stay apart and in their
    order: compositing in eight bits is not associative, and layers merged
    beforehand would move pixels by one. What it draws is the window of
    `render_face`, byte for byte."""

    def __init__(self, spec: dict, labels: dict, size: str, window: tuple[int, int, int, int]):
        ground, rect, self._mask = _face_ground(spec, size)
        self.size, self._window, self._steps = ground.size, tuple(window), []
        self._ground = ground.crop(self._window)
        self._at = (rect[0] - self._window[0], rect[1] - self._window[1])
        _face_over(self, spec, labels, size)
        clip = _rounded_mask(*self.size, _scale_value(40, 1.0 if size == "card" else 0.5)).crop(self._window)
        if clip.getextrema() != (255, 255):
            self._steps.append(lambda body: Image.composite(body, Image.new("RGBA", body.size, (0, 0, 0, 0)), clip))

    def alpha_composite(self, layer: Image.Image, dest: tuple[int, int] = (0, 0)) -> None:
        if min(dest) < 0:                           # as Image.alpha_composite refuses it on the whole body
            raise ValueError("Destination must be non-negative")
        x0, y0, x1, y1 = self._window
        piece = layer.crop((x0 - dest[0], y0 - dest[1], x1 - dest[0], y1 - dest[1]))
        drawn = piece.getchannel("A").getbbox()
        if drawn is None:                           # nothing of it in the window: nothing to lay
            return
        piece = piece.crop(drawn)

        def lay(body: Image.Image) -> Image.Image:
            body.alpha_composite(piece, drawn[:2])
            return body
        self._steps.append(lay)

    def whole(self, layer: Image.Image) -> "FaceWindow":
        if layer.size != self.size:
            raise ValueError("asset_size")
        self.alpha_composite(layer)
        return self

    def foil(self, overlay: Image.Image, mask: Image.Image) -> "FaceWindow":
        if overlay.size != self.size or mask.size != self.size:
            raise ValueError("asset_size")
        overlay, mask = overlay.crop(self._window), mask.crop(self._window)
        self._steps.append(lambda body: _foil_over(body, overlay, mask))
        return self

    def draw(self, portrait: Image.Image) -> Image.Image:
        """The window over `portrait`, the opaque square `_portrait_image`
        gives for this size."""
        body = self._ground.copy()
        body.paste(portrait, self._at, self._mask)
        for step in self._steps:
            body = step(body)
        return body


def render_face(spec: dict, labels: dict, portrait_png: bytes | None, size: str) -> bytes:
    """Render one Player Card face as canonical RGBA PNG bytes."""
    body, portrait_rect, portrait_mask = _face_ground(spec, size)
    scale, portrait_edge = (1.0 if size == "card" else 0.5), portrait_mask.width
    # No picture = the emblem plate, never a letter or a figure (2026-09-12).
    portrait = (_portrait_image(portrait_png, portrait_edge) if portrait_png is not None
                else _emblem_plate(tuple(int(value) for value in LAYOUT["colours"]["bands"][spec["band"]]),
                                   portrait_edge))
    body.paste(portrait, portrait_rect[:2], portrait_mask)
    body = _clip_rounded(_face_over(body, spec, labels, size), _scale_value(40, scale))
    output = _encode_rgba(body)
    ceiling = 4 << 20 if size == "card" else 1 << 20
    if len(output) > ceiling:
        raise ValueError("face_too_large")
    return output


# The card-art self-test (the /health word `pc_card_art`, read by the release
# train and by nothing else). Its proof is a RENDERED BYTE, not a loaded file
# (#637 d): every accepted patch is pasted through _draw_badge_art and read
# back out of its rect at both sizes, then one whole face per size is drawn
# through render_face and its art rect compared with the patch, and the same
# face with a name the bundle lacks must NOT carry it (so a paste that does
# nothing, or a patch that happens to equal the badge fill, cannot prove 3).
CARD_ART_SENTINEL = "~no-art~"


def _card_art_selftest_spec(top_name: str) -> dict:
    return {"band": "common", "name": "Self Test", "title": None, "title_rgb": None,
            "subtitle": None, "rating": None, "pool_rank": 1, "board_rank": None,
            "wins": 0, "losses": 0, "foil": False, "signed": False, "sign": None,
            "edition_label": "Edition 1", "minted_on": "", "print_short": "#000000",
            "top_card": top_name, "top_card_rgb": None}


@functools.lru_cache(maxsize=4)
def _card_art_selftest_at(_identity: bytes, _geometry: tuple) -> dict:
    bundle = card_art_bundle()
    if bundle.status != "accepted":
        return {"word": 1, "status": bundle.status, "reason": bundle.reason, "checked": 0}
    sizes = (("card", 1.0, (CARD_W, CARD_H)), ("tile", 0.5, (TILE_W, TILE_H)))
    for name in sorted(bundle.patches):
        for size, scale, edge in sizes:
            box = _scale_rect(card_art_rect(), scale)
            canvas = Image.new("RGBA", edge, (0, 0, 0, 0))
            want = card_art_patch(name, size)
            if want is None or not _draw_badge_art(canvas, name, scale, size):
                return {"word": 0, "status": "proof_failed", "reason": f"not drawn: {name!r} {size}",
                        "checked": 0}
            if canvas.crop(box).tobytes() != want.tobytes():
                return {"word": 0, "status": "proof_failed", "reason": f"rect differs: {name!r} {size}",
                        "checked": 0}
    first = sorted(bundle.patches)[0]
    for size, scale, _edge in sizes:
        box = _scale_rect(card_art_rect(), scale)
        want = card_art_patch(first, size).tobytes()
        with Image.open(io.BytesIO(render_face(_card_art_selftest_spec(first), {}, None, size))) as drawn:
            got = drawn.convert("RGBA").crop(box).tobytes()
        with Image.open(io.BytesIO(render_face(_card_art_selftest_spec(CARD_ART_SENTINEL), {}, None,
                                               size))) as bare:
            negative = bare.convert("RGBA").crop(box).tobytes()
        if got != want:
            return {"word": 0, "status": "proof_failed", "reason": f"face rect differs: {size}",
                    "checked": 0}
        if negative == want:
            return {"word": 0, "status": "proof_failed", "reason": f"negative carries the art: {size}",
                    "checked": 0}
    return {"word": 3, "status": "accepted", "reason": "", "checked": len(bundle.patches),
            "digest": bundle.digest}


def card_art_selftest() -> dict:
    """{"word": 3|1|0, ...} for the bundle as it stands: 3 = accepted and every
    entry proved drawn, 1 = no usable bundle (absent or invalid; the base face
    serves), 0 = an accepted bundle the renderer did not draw as it accepted
    it. Cached per bundle identity and layout geometry (#744); the api warms
    it at boot."""
    return _card_art_selftest_at(card_art_bundle().identity, card_art_geometry())


def render_back() -> bytes:
    """Render the canonical 750x1050 card back."""
    body = _vertical_gradient((CARD_W, CARD_H), (34, 37, 48), (14, 15, 20))
    body = Image.alpha_composite(body, _grain_layer(CARD_W, CARD_H, 26, 3))
    draw = ImageDraw.Draw(body)
    draw.rounded_rectangle((0, 0, CARD_W - 1, CARD_H - 1), radius=40,
                           outline=(70, 74, 90, 255), width=14)
    draw.rounded_rectangle((30, 30, CARD_W - 31, CARD_H - 31), radius=28,
                           outline=(120, 126, 150, 255), width=3)
    draw.rounded_rectangle((44, 44, CARD_W - 45, CARD_H - 45), radius=24,
                           outline=(50, 53, 66, 255), width=2)
    for angle, dx, colour in ((-18, -82, (150, 156, 178)),
                              (18, 82, (150, 156, 178)),
                              (0, 0, (235, 236, 240))):
        card = Image.new("RGBA", (200, 280), (0, 0, 0, 0))
        mini = ImageDraw.Draw(card)
        mini.rounded_rectangle((0, 0, 199, 279), radius=22, fill=_rgba(colour),
                               outline=(20, 22, 28, 255), width=6)
        mini.rounded_rectangle((22, 22, 177, 177), radius=14, fill=(40, 43, 54, 255))
        mini.ellipse((66, 66, 133, 133), fill=(96, 101, 124, 255))
        mini.rounded_rectangle((22, 196, 177, 214), radius=6, fill=(40, 43, 54, 255))
        mini.rounded_rectangle((22, 228, 118, 246), radius=6, fill=(40, 43, 54, 255))
        rotated = card.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
        body.alpha_composite(rotated, (375 - rotated.width // 2 + dx,
                                       470 - rotated.height // 2 - (0 if angle else 16)))
    _draw_text(body, (375, 700), "PLAYER CARDS", 46, (200, 204, 220, 255), "mm", "black")
    _draw_text(body, (375, 748), "COMPETITIVE ROUNDS", 22,
               (120, 126, 150, 255), "mm", "bold")
    return _encode_rgba(_clip_rounded(body, 40))


# ---------------------------------------------------------------------------
# Reproducibility identity
# ---------------------------------------------------------------------------

def _feature_record(name: str) -> dict[str, object]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        available = bool(features.check(name))
        try:
            version = features.version(name) if available else None
        except Exception:
            version = None
    return {"available": available, "version": None if version is None else str(version)}


def _frame_hash_record(digest, label: str, payload: bytes) -> None:
    label_bytes = label.encode("utf-8")
    digest.update(len(label_bytes).to_bytes(4, "big"))
    digest.update(label_bytes)
    digest.update(len(payload).to_bytes(8, "big"))
    digest.update(payload)


def _frame_package_field(digest, payload: bytes) -> None:
    digest.update(len(payload).to_bytes(4, "big"))
    digest.update(payload)


@functools.lru_cache(maxsize=1)
def _package_digest() -> str:
    roots = [("PIL", Path(PIL.__file__).resolve().parent)]
    sibling = roots[0][1].parent / "pillow.libs"
    if sibling.is_dir():
        roots.append(("pillow.libs", sibling))
    records: list[tuple[str, str, Path]] = []
    for root_name, root in roots:
        for path in root.rglob("*"):
            relative = path.relative_to(root)
            if (not path.is_file() or "__pycache__" in relative.parts
                    or path.suffix.lower() in (".pyc", ".pyo")):
                continue
            records.append((root_name, relative.as_posix(), path))
    digest = hashlib.sha256()
    for root_name, relative, path in sorted(records, key=lambda item: (item[1], item[0])):
        _frame_package_field(digest, root_name.encode("utf-8"))
        _frame_package_field(digest, relative.encode("utf-8"))
        _frame_package_field(digest, path.read_bytes())
    return digest.hexdigest()


def runtime_provenance() -> dict:
    """Return the path-free interpreter, Pillow, shaping, and package identity."""
    return {
        "python": platform.python_version(),
        "PIL": PIL.__version__,
        # The grapheme splitter is the third-party `regex` module (`\X`), not
        # the stdlib, so its behaviour moves with its own releases: a bump that
        # changes cluster boundaries changes where text wraps and which pixels
        # land, under an unchanged Python.
        "regex": regex.__version__,
        "features": {name: _feature_record(name) for name in
                     ("zlib", "freetype2", "harfbuzz", "fribidi", "raqm")},
        "layout_engine": "raqm" if _HAS_RAQM else "basic",
        "package_digest": _package_digest(),
    }


def _require_every_font() -> None:
    """Raise unless every font the renderer draws with is present.

    The fingerprint is built by walking the font directory, so a missing font
    simply made a smaller walk: `renderer_fingerprint()` answered, health
    reported a non-null `pc_renderer_fp`, the deploy assertion passed, and the
    FIRST face request was what discovered the file was not there — a 500 on a
    player's card instead of a refusal at boot. The set the renderer needs is
    declared, so it is required rather than discovered."""
    missing = sorted(name for name in _FONT_FILES.values()
                     if not (_FONTS_PATH / name).is_file())
    if missing:
        raise FileNotFoundError("fonts missing: " + ", ".join(missing))


def _kit_pngs() -> list[Path]:
    """Every tracked face-kit PNG under assets/pc, sorted by relative path --
    and never the card-art bundle's directory, whatever it holds. The bundle
    is an OPTIONAL input framed as one record of its own (card_art_bundle);
    walking it here would make its files required stamps and its absence a
    refusal, which is the opposite of what an absent bundle must do."""
    return sorted((path for path in _ASSETS_PATH.rglob("*")
                   if path.is_file() and path.suffix.lower() == ".png"
                   and path.relative_to(_ASSETS_PATH).parts[0] != _CARD_ART_DIRNAME),
                  key=lambda path: path.relative_to(_ASSETS_PATH).as_posix())


def _fingerprint_inputs() -> tuple[str, tuple]:
    _require_every_font()
    semantic_layout = json.dumps(LAYOUT, ensure_ascii=False, sort_keys=True,
                                 separators=(",", ":"))
    paths = [Path(__file__), _ASSETS_PATH / "face_layout_v1.json", _ASSETS_PATH / "catalogue.json",
             _ASSETS_PATH / "name_coverage.json", _ASSETS_PATH / "card_art_names.json"]
    paths.extend(_kit_pngs())
    paths.extend(sorted((path for path in _FONTS_PATH.iterdir()
                         if path.is_file() and path.suffix.lower() in (".ttf", ".otf")),
                        key=lambda path: path.name))
    stamps = tuple((str(path), path.stat().st_size, path.stat().st_mtime_ns) for path in paths)
    # The card-art bundle's stamps ride beside the required ones but are read
    # by _card_art_stamps, which never raises: a missing bundle is a stamp,
    # not an exception.
    return semantic_layout, stamps + (("card-art", str(_CARD_ART_PATH), _card_art_stamps(_CARD_ART_PATH)),)


@functools.lru_cache(maxsize=8)
def _renderer_fingerprint_cached(semantic_layout: str, _stamps: tuple) -> str:
    provenance = runtime_provenance()
    records: list[tuple[str, bytes]] = [
        ("source/pc_face.py", Path(__file__).read_bytes()),
        ("manifest/face_layout_v1.json", (_ASSETS_PATH / "face_layout_v1.json").read_bytes()),
        ("manifest/catalogue.json", (_ASSETS_PATH / "catalogue.json").read_bytes()),
        # The coverage manifest decides which code points survive into a name,
        # so a change to it draws different pixels and must re-key every face.
        ("manifest/name_coverage.json", (_ASSETS_PATH / "name_coverage.json").read_bytes()),
        ("manifest/card_art_names.json", (_ASSETS_PATH / "card_art_names.json").read_bytes()),
        ("manifest/layout_runtime.json", semantic_layout.encode("utf-8")),
    ]
    for path in _kit_pngs():
        relative = path.relative_to(_ASSETS_PATH).as_posix()
        records.append((f"assets/{relative}", path.read_bytes()))
    # ONE optional record for the whole card-art bundle: the accepted bundle's
    # identity (its index and every patch's bytes, framed) when it validated in
    # full, the shared none-sentinel otherwise. It moves every face_rev when the
    # art a face draws moves, and only then.
    records.append(("assets/cards/bundle", card_art_bundle().identity))
    for path in sorted((item for item in _FONTS_PATH.iterdir()
                        if item.is_file() and item.suffix.lower() in (".ttf", ".otf")),
                       key=lambda item: item.name):
        records.append((f"fonts/{path.name}", path.read_bytes()))
    provenance_identity = {key: value for key, value in provenance.items()
                           if key != "package_digest"}
    provenance_bytes = json.dumps(provenance_identity, ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":")).encode("utf-8")
    records.append(("runtime/provenance.json", provenance_bytes))
    records.append(("runtime/package_digest", provenance["package_digest"].encode("ascii")))
    digest = hashlib.sha256()
    for label, payload in records:
        _frame_hash_record(digest, label, payload)
    return digest.hexdigest()[:16]


def renderer_fingerprint() -> str:
    """Return the cached 16-hex identity of every rendering dependency."""
    semantic_layout, stamps = _fingerprint_inputs()
    return _renderer_fingerprint_cached(semantic_layout, stamps)


# No `renderer_fingerprint.cache_clear` alias here. Nothing called it -- the
# lru_cache sits on _renderer_fingerprint_cached and is keyed on the layout and
# the stamps, so a changed input already returns a new value without anyone
# clearing anything. It also made this module-level name disagree with itself:
# the reviewed-surface index reads every module-level statement that binds
# `renderer_fingerprint`, so the alias landed inside its segment while
# inspect.getsource returned the def alone.
