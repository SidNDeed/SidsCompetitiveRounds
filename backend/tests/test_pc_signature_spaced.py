"""A signature in the spaced font: the line is ordered first and spaced after.

The spaced font draws every letter alone. It took the letters in the order they
are stored, so a Hebrew name came out from left to right, that is reversed, and
an Arabic one reversed and in the letters' separate forms. No database.
"""
import sys
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[1] / "api"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

import pc_face  # noqa: E402
import pc_signature as sig  # noqa: E402
from pc_pictures_kit import mutant, red  # noqa: E402
from test_pc_signature import _spec  # noqa: E402

SPACED = sig.signature_style(["nametag_font_spaced"])
SHALOM = "שלום"            # shin lamed vav final-mem
MOHAMMED = "محمد"          # meem hah meem dal
ALI = "علي"
HINDI = "नमस्ते"
PX = 40


def _drawn(text):
    """The values on the line, left to right by the x they are drawn at."""
    runs = pc_face._sign_layout(text, PX, SPACED)[0]
    return [value for _x, _role, value, *_rest in sorted(runs, key=lambda run: run[0])]


def _hebrew():
    got = _drawn(SHALOM)
    assert got == list(reversed(SHALOM)), ("A7-ORDER", got)


def test_a_spaced_hebrew_name_reads_from_the_right():
    """The first letter is the rightmost; a Latin word and a number beside it
    keep their own direction and stand where the unspaced line puts them."""
    _hebrew()
    assert _drawn(SHALOM + " Sid") == ["S", "i", "d", " "] + list(reversed(SHALOM))
    assert _drawn("Sid " + SHALOM) == ["S", "i", "d", " "] + list(reversed(SHALOM))
    assert _drawn(SHALOM + " 42") == ["4", "2", " "] + list(reversed(SHALOM))
    assert "".join(_drawn(SHALOM + " (" + SHALOM + ")")) == \
        "(" + SHALOM[::-1] + ") " + SHALOM[::-1]


def _joined():
    got = _drawn(MOHAMMED + " " + ALI)
    assert got == [ALI, " ", MOHAMMED], ("A7-JOINED", got)


def test_a_word_whose_letters_join_is_drawn_whole():
    """The shaper joins the letters of a word it is given whole. The words
    still stand in the order they are read, with the spacing between them."""
    _joined()
    plain = pc_face._sign_width(MOHAMMED, PX, None)
    assert pc_face._sign_width(MOHAMMED, PX, SPACED) == plain
    assert _drawn(HINDI) == [HINDI]
    gap = PX * pc_face._SIGN_SPACING_EM
    line = sum(pc_face._sign_width(part, PX, None) for part in (ALI, " ", MOHAMMED))
    assert pc_face._sign_width(MOHAMMED + " " + ALI, PX, SPACED) == pytest.approx(line + 2 * gap)


def _by_letter(text, size, style):
    """The pieces as they were: every letter alone, in the stored order."""
    return [(cluster, size) for cluster in pc_face.graphemes(text)], size * pc_face._SIGN_SPACING_EM


@pytest.mark.parametrize("name", ["Sid", "Сід 42", "ttv/x_long (y)", "競技", "ab🔥c", "Éva é"])
@pytest.mark.parametrize("size", ["card", "tile"])
def test_every_other_spaced_signature_keeps_its_bytes(name, size, monkeypatch):
    """A line without a right-to-left letter and without a joining script is
    drawn as before, byte for byte."""
    spec = _spec(name=name, sign=SPACED)
    now = pc_face.render_face(spec, {}, None, size)
    with monkeypatch.context() as mp:
        mp.setattr(pc_face, "_sign_pieces", _by_letter)
        assert pc_face.render_face(spec, {}, None, size) == now


def test_control_a_hebrew_signature_did_change(monkeypatch):
    """What the case above compares is not blind: for a Hebrew name the letters
    in their stored order are another picture."""
    spec = _spec(name=SHALOM, sign=SPACED)
    now = pc_face.render_face(spec, {}, None, "card")
    monkeypatch.setattr(pc_face, "_sign_pieces", _by_letter)
    assert pc_face.render_face(spec, {}, None, "card") != now
    red("A7-ORDER", _hebrew)


@pytest.mark.parametrize("old, new, tag, case", [
    ("in reversed(pieces)]", "in pieces]", "A7-ORDER", _hebrew),
    ("_SIGN_PIECE_RE.findall(value)", "graphemes(value)", "A7-JOINED", _joined),
    ('_visual(_runs(text, "script"))', '_runs(text, "script")', "A7-JOINED", _joined),
], ids=["not_reversed", "joined_spaced", "runs_not_ordered"])
def test_mutants(old, new, tag, case, monkeypatch):
    monkeypatch.setattr(pc_face, "_sign_spaced", mutant(pc_face._sign_spaced, old, new))
    red(tag, case)


def test_mutant_a_bracket_is_not_mirrored(monkeypatch):
    """A bracket inside a run that holds a Hebrew letter, drawn from one face:
    each piece is drawn alone, so the bracket is turned by hand."""
    monkeypatch.setattr(pc_face, "_runs", lambda text, role: [("hebrew", text, 1)])
    assert pc_face._sign_spaced("(" + SHALOM[0] + ")") == ["(", SHALOM[0], ")"]
    wrong = mutant(pc_face._sign_spaced, "piece.translate(_BIDI_MIRROR) for piece", "piece for piece")
    assert wrong("(" + SHALOM[0] + ")") == [")", SHALOM[0], "("]
