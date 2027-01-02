"""The code that comments point at stands where they say: in the calibrate
tool, in one sections test, and at the cites of this form in two other files.

A cite is `<module>.py::<function> ` followed by a short piece of one line of
that function in backticks. A line number goes stale when any line above it is
added or taken away, and nothing reads it. A function and a piece of its text
stay right until the named code itself moves or changes, and then the cite is
red here.

`<function>` is a top-level function or class of a module in backend/api,
`Class.method` for a method, or `__doc__` for the module's docstring. The piece
stands there exactly once; runs of blanks and line ends count as one blank.

Text and syntax only: no database, no import of the api.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
API = TESTS.parent / "api"
TOOL = API / "review_calibrate.py"
SECTIONS = TESTS / "test_admin_evidence_sections_r2.py"
BOT = TESTS.parent / "discord_bot.py"
CALIBRATE_TEST = TESTS / "test_review_calibrate.py"
# the fewest cites each file holds: a cite that lost its form is not read, so
# without a floor it would go unheld in silence
FEWEST = {TOOL: 25, SECTIONS: 2, BOT: 3, CALIBRATE_TEST: 1}

CITE = re.compile(r"\b([a-z][a-z0-9_]*\.py)::([A-Za-z_][A-Za-z0-9_.]*) `([^`]+)`")
CITE_MARK = re.compile(r"\.py::")
NUMBERED = re.compile(r"\.py:\d|\.py,? \(?lines? \d|\blines? \d{2,}|[( ]:\d{2,}")
DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _prose(text: str) -> str:
    """The text as one line, a comment's leading marks gone, so that a cite may
    wrap from one line to the next."""
    return " ".join(re.sub(r"^#+ ?", "", line.strip()) for line in text.splitlines())


def _body(source: str, name: str):
    """The text of `name` in a module, decorators included; None when the module
    does not hold exactly one definition of that name."""
    node = ast.parse(source)
    if name == "__doc__":
        return ast.get_docstring(node)
    for part in name.split("."):
        found = [n for n in node.body if isinstance(n, DEFS) and n.name == part]
        if len(found) != 1:
            return None
        node = found[0]
    first = min([node.lineno] + [d.lineno for d in node.decorator_list])
    return "\n".join(source.splitlines()[first - 1:node.end_lineno])


def _read(module: str) -> str:
    return (API / module).read_text(encoding="utf-8")


def _wrong(text: str, read) -> list:
    """(module, function, piece, times) of each cite in `text` whose piece does
    not stand exactly once in its function. `read` gives a module's source."""
    out = []
    for module, function, piece in CITE.findall(_prose(text)):
        body = _body(read(module), function)
        times = 0 if body is None else _flat(body).count(_flat(piece))
        if times != 1:
            out.append((module, function, piece, times))
    return out


@pytest.mark.parametrize("path", [TOOL, SECTIONS], ids=lambda p: p.name)
def test_no_line_number_is_named(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    assert [(n, line.strip()) for n, line in enumerate(lines, 1) if NUMBERED.search(line)] == []


@pytest.mark.parametrize("path", list(FEWEST), ids=lambda p: p.name)
def test_every_cite_is_read(path):
    prose = _prose(path.read_text(encoding="utf-8"))
    cites = CITE.findall(prose)
    assert len(cites) == len(CITE_MARK.findall(prose)), "a `.py::` that is not of the cite form"
    assert len(cites) >= FEWEST[path]


@pytest.mark.parametrize("path", list(FEWEST), ids=lambda p: p.name)
def test_each_cite_finds_its_piece_once_in_its_function(path):
    assert _wrong(path.read_text(encoding="utf-8"), _read) == []


MODULE = '''"""Read me first."""
import os


class Box:
    @property
    def lid(self):
        return os.sep


def one():
    value = 1
    other = 2
    return value
'''


@pytest.mark.parametrize("cite,times", [
    ("m.py::one `other = 2`", None),
    ("m.py::Box.lid `@property def lid(self):`", None),
    ("m.py::Box `return os.sep`", None),
    ("m.py::__doc__ `Read me`", None),
    ("m.py::one `value`", 2),             # twice in the function
    ("m.py::one `return os.sep`", 0),     # in the module, not in the function
    ("m.py::two `other = 2`", 0),         # no such function
])
def test_the_reader_of_cites(cite, times):
    """The control: what the three tests above call wrong and right."""
    module, function, piece = CITE.findall(cite)[0]
    expected = [] if times is None else [(module, function, piece, times)]
    assert _wrong(cite, lambda _module: MODULE) == expected


def test_a_cite_holds_through_added_lines_and_a_wrap():
    wrapped = "    # the second value (m.py::one\n    # `other = 2`) stands\n"
    assert CITE.findall(_prose(wrapped)) == [("m.py", "one", "other = 2")]
    assert _wrong(wrapped, lambda _module: "\n\n\n" + MODULE) == []


@pytest.mark.parametrize("text", ["(m.py:12)", "m.py:12-20", "m.py, line 7", "m.py (lines 7-9)",
                                  "see line 684", "there (:684)"])
def test_each_form_of_a_line_number_is_seen(text):
    assert NUMBERED.search(text)
    assert not NUMBERED.search("m.py::one `rows[:20]`")
