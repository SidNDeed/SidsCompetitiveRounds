"""ZERO-BYTE-2: one check at the server's edge for text no PostgreSQL text bind can carry.

A NUL character or a lone surrogate in the decoded path, in a query name or value, or in a string of a JSON
body is refused 422 "<field> is not storable text" by storable_text.stx_gate, which main.rate_limit_gate calls
in place of call_next; the report of a finished game goes on to its route with U+FFFD in its place. What this
file shows, in order:
  1. the pure parts: the text rule, the cleaning, the field names, the look at a body's bytes (it answers as
     json.loads and a walk do) and the mending of a body (its parse is the body's own, with each such character
     replaced);
  2. the edge on a small app of its own, against the same app without it (ordinary text of every language,
     emoji included, answers exactly as without the edge, headers too; the body reaches the route unchanged; a
     request whose body nothing reads is answered while its upload is outstanding), and the library facts the
     design rests on, each marked (lib);
  3. the edge on the real app's route list, with a probe as the innermost layer so no route code runs: every
     route refuses such a path and query before the probe, every route with a body model such a body, and
     ordinary text passes to it; the mended routes are the reports the client keeps and sends again; the key
     gate, the rate gate and the read gate answer first; the release probe;
  4. each exemption held against its cleaning line, and each STX_OWN_BODY entry against its own check;
  5. the routes' own checks and their order: the bug report and the automatic log clean (clean, then the
     credential rule, then the cut) and refuse steam_id alone; the evidence routes refuse such text in an
     envelope and inside its record; the card census asks for the admin first; the chat bridge refuses before
     its replay entry; the chat socket drops such a frame and goes on;
  6. the backstop handler (narrow key, http only, not on a mended route) and the build mark;
  7. each check taken out alone: the test that a comment names as its catcher fails by an assertion, and the
     same copy of the module without the change passes it; each of the gate's three ways on carries the check;
  8. live halves (A1_TEST_PG_DSN; the stored report on the ban-sweep case schema, LADDER_TEST_PG_DSN).
Through the whole app, on a database: the evidence routes in test_evidence_refusal_census_pg.py, the card
census in test_card_census_register_pg.py, a match report in test_match_duplicate_report_pg.py.
Negative controls rebuild a function from main.py's source without its check (_without), the form of
test_zero_byte_query_text.py."""
import ast
import asyncio
import contextlib
import hashlib
import inspect
import json
import os
import random
import re
import sys
import types
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
API_DIR = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API_DIR, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import Depends, FastAPI, HTTPException, Request  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402
from starlette.middleware import Middleware  # noqa: E402
from starlette.routing import Match  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

import auto_logs  # noqa: E402
import card_evidence  # noqa: E402
import card_revision_kit  # noqa: E402
import combat_evidence  # noqa: E402
import combat_evidence_fixtures  # noqa: E402
import identity_clock_evidence  # noqa: E402
import identity_clock_fixtures  # noqa: E402
import main  # noqa: E402
import schemas  # noqa: E402
import seat_evidence  # noqa: E402
import seat_evidence_fixtures  # noqa: E402
import storable_text as stx  # noqa: E402
import tournaments  # noqa: E402

DSN = os.environ.get("A1_TEST_PG_DSN")
live = pytest.mark.skipif(not DSN, reason="A1_TEST_PG_DSN unset; live-Postgres check")

KEY = "storable-text-test-key"
SID = "76561198000000009"          # invented
UNSTORABLE = ("\x00", "open\x00", "\ud800", "g\udfff", "\udbff\x00")
ORDINARY = ("open", "", "ü", "日本語", "한국어", "Ελληνικά", "עברית", "عربى", "हिन्दी", "😀", "a😀b", "￾", "�")
JSON = {"Content-Type": "application/json"}


def _detail(field):
    return {"detail": f"{field} is not storable text"}


def _said(r):
    """(status, the JSON answer, or its text when it is none)."""
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


def _total(fn, *args, **kw):
    """fn's answer. An exception is a failed assertion of the test that asks: section 7 counts a check as caught
    by an AssertionError alone."""
    try:
        return fn(*args, **kw)
    except Exception as ex:
        raise AssertionError("%s raised %r" % (getattr(fn, "__name__", fn), ex)) from ex


@contextlib.contextmanager
def _sliced(size):
    """The module reads a text in slices of about `size` bytes."""
    mod = stx
    whole, mod._STX_SLICE = mod._STX_SLICE, size
    try:
        yield
    finally:
        mod._STX_SLICE = whole


def _both(fn, text):
    """fn's answer for text, which has to be the same when the module reads the text in slices of a few bytes."""
    got = _total(fn, text)
    with _sliced(1 + len(text) % 24):
        cut = _total(fn, text)
    assert cut == got, (fn.__name__, text, got, cut)
    return got


def _source(fn):
    src = inspect.getsource(fn)
    for head in ("async def %s(" % fn.__name__, "def %s(" % fn.__name__):
        if head in src:
            return src[src.index(head):]             # a route's decorator would register the copy as a route
    raise AssertionError(fn.__name__)


def _without(fn, cut):
    """A copy of fn, built from main.py's source, with the one occurrence of `cut` removed. Built after the
    test's monkeypatches, so the copy reads the same stand-ins as the real function."""
    src = _source(fn)
    assert src.count(cut) == 1, (fn.__name__, cut, src.count(cut))
    ns = dict(vars(main))
    exec(compile(src.replace(cut, ""), "<%s without %r>" % (fn.__name__, cut), "exec"), ns)
    return ns[fn.__name__]


# ================================================================ 1. the pure parts

def test_the_text_rule_is_mains():
    for bad in UNSTORABLE:
        assert stx.stx_text_ok(bad) is False and main._pg_text_ok(bad) is False, repr(bad)
    for good in ORDINARY:
        assert stx.stx_text_ok(good) is True and main._pg_text_ok(good) is True, repr(good)
    assert stx.stx_text_ok(None) is False and stx.stx_text_ok(5) is False


def test_clean_takes_out_exactly_the_two_and_held_makes_surrogates_nul():
    assert stx.stx_clean("a\x00b\ud800c\udfffd") == "abcd"
    for good in ORDINARY:
        assert stx.stx_clean(good) == good, repr(good)      # an astral character is one code point, kept
    assert stx.stx_clean(None) is None and stx.stx_clean(5) == 5
    assert stx.stx_held("7656\ud800\x00") == "7656\x00\x00" and stx.stx_held("7656") == "7656"
    assert stx.stx_held(None) is None
    # mutant: stx_clean's class without \x00 -> the first assertion fails


def test_field_names_are_the_dotted_way_with_indexes():
    first = stx.stx_first_unstorable
    assert first({"keys": [{}, {}, {}, {"msgctxt": "\x00"}]}) == "keys[3].msgctxt"
    assert first(["ok", {"a": "\ud800"}]) == "[1].a"
    assert first({"a": {"b": ["x", "y\x00"]}}) == "a.b[1]"
    assert first({"a": {"\x00": 1}}) == "a"                  # a bad NAME: its parent's way
    assert first({"\ud800": 1}) == "body" and first("\x00") == "body"
    assert first({"a": "\x00", "b": "\x00"}) == "a"          # document order
    assert first({"a": 1, "b": None, "c": True, "d": [1.5]}) is None
    for good in ORDINARY:
        assert first({good or "k": [good, {"v": good}]}) is None, repr(good)
    long_key = "k" * 300
    assert stx.stx_detail(first({long_key: "\x00"})) == "k" * stx.STX_FIELD_MAX + " is not storable text"
    # mutant: drop the key check in the dict arm -> the bad-NAME cases return None


def test_an_exempt_way_passes_and_nothing_else_does():
    first = stx.stx_first_unstorable
    assert first({"reason": "\x00", "x": "ok"}, frozenset({"reason"})) is None
    assert first({"reason": "\x00", "x": "\x00"}, frozenset({"reason"})) == "x"
    assert first({"reason": {"deep": "\x00"}}, frozenset({"reason"})) == "reason.deep"   # a leaf only
    assert first({"a": {"reason": "\x00"}}, frozenset({"reason"})) == "a.reason"         # the root's field alone
    assert first({"": {"reason": "\x00"}}, frozenset({"reason"})) == "reason"            # also below an empty name
    # mutant: drop `way or` from the value test -> the last two cases return None


def test_the_walk_is_the_same_as_a_plain_recursive_one():
    """The walk holds an iterator for each level it is in. Held against a walk written the plain way, over
    documents that put the string before, inside and after nested members."""
    def plain(node, where=()):
        if isinstance(node, str):
            return None if stx.stx_text_ok(node) else where
        members = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
        for key, value in members:
            if isinstance(key, str) and not stx.stx_text_ok(key):
                return where
            got = plain(value, where + (key,))
            if got is not None:
                return got
        return None

    def shapes(leaf):
        yield from ([leaf], {"k": leaf}, {leaf or "k": 1}, [[], {}, leaf], {"a": [], "b": {}, "c": leaf},
                    [[1, [2, "x"]], {"y": {"z": []}}, leaf], {"a": {"b": {"c": [0, {"d": leaf}]}}, "e": "\x00"},
                    [{"a": leaf}, leaf], [None, True, 1.5, leaf, "\x00"], {"a": ["x", ["y", leaf]], "b": leaf})
    n = 0
    for leaf in UNSTORABLE + ORDINARY:
        for doc in shapes(leaf):
            want = plain(doc)
            got = stx.stx_first_unstorable(doc)
            assert got == (None if want is None else stx._stx_way(want)), (doc, want, got)
            n += 1
    assert n == 10 * (len(UNSTORABLE) + len(ORDINARY))
    # mutant: the level's pop without the way's pop -> a member after a nested one is named below it


def test_the_walk_needs_memory_for_the_depth_and_not_for_the_size():
    """The walk may not copy a document's members or write their names: it keeps the way it is on, no more."""
    import tracemalloc
    doc = {"k": [0] * 200_000 + ["\x00"]}
    tracemalloc.start()
    try:
        assert stx.stx_first_unstorable(doc) == "k[200000]"
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 100_000, peak                      # a list of the members with their names: over 20 MB
    deep = "\x00"
    for _ in range(900):
        deep = {"k": deep}
    assert stx.stx_first_unstorable(deep) == ("k." * 60)[:stx.STX_FIELD_MAX]
    # mutant: the members as a list of (value, name) pairs -> the peak's bound fails


def _bodies_that_hold_such_text():
    """Bodies json.loads turns into a NUL or a lone surrogate, in every form it decodes."""
    out = []
    for value in ("\x00", "a\x00", "\ud800", "x\udfff", "\udbff"):
        doc = {"k": value}
        out.append(json.dumps(doc).encode())                                   # \u0000, \ud800 escapes
        out.append(json.dumps({value: 1}).encode())                            # in a NAME
        out.append(json.dumps(doc, ensure_ascii=False).encode("utf-8", "surrogatepass"))  # raw ED A0..BF
        for enc in ("utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be"):
            out.append(json.dumps(doc, ensure_ascii=False).encode(enc, "surrogatepass"))
        out.append(b"\xef\xbb\xbf" + json.dumps(doc).encode())                 # a UTF-8 BOM
        out.append(json.dumps(doc, indent=1).encode())                         # line ends between the members
    out.append(b'{"k":"\\uD800"}')                                             # upper-case hex
    out.append(b'{"k":"\\uDfFf"}')
    out.append(b'{"k":["ok",{"z":"\\u0000"}]}')
    return out


def _plain_holds(node):
    """Whether a parsed JSON value holds such text, by a plain recursive walk over names and values."""
    if isinstance(node, str):
        return not stx.stx_text_ok(node)
    if isinstance(node, dict):
        return any(_plain_holds(k) or _plain_holds(v) for k, v in node.items())
    return isinstance(node, list) and any(_plain_holds(v) for v in node)


def test_the_look_at_the_bytes_finds_such_text_in_every_form():
    for body in _bodies_that_hold_such_text():
        assert _plain_holds(json.loads(body)) is True, body
        assert _total(stx.stx_body_holds, body) is True, body
    assert _total(stx.stx_body_holds, "[\"\\u0000\"]") is True          # a str, as the chat socket has it
    # A value that a repeated name overwrites is in the text and not in the parse: it counts (a jsonb cast of the
    # text meets it).
    for body in (b'{"k":"\\u0000","k":"x"}', b'{"k":{"a":["\\ud800"]},"k":1}'):
        assert _plain_holds(json.loads(body)) is False and _total(stx.stx_body_holds, body) is True, body


# Pieces a string of a JSON text can be put together from, and pieces no JSON text holds where they stand here.
_PIECES = (b"\\ud83d", b"\\uD83D", b"\\ude00", b"\\uDE00", b"\\ud83d\\ude00", b"\\\\", b'\\"', b"\\n", b"\\/",
           b"\\u0000", b"\\u0001", b"\\u005c", b"\\ud7ff", b"\\ue000", b"u0000", b"ud83d", b"d800", b"a", b" ",
           "é".encode(), "한".encode(), "😀".encode(), b"\xed\xa0\xbd", b"\xed\xb8\x80")
_BROKEN = (b"\x00", b"\x00\x00", b"\\", b"\\x", b"\\u00", b"\\ud8", b"\xff", b"\xed", b"\xed\xa0", b'"', b"\n")


def _random_texts(seed, pieces):
    """20,000 texts ["...",1] with one to seven pieces in the string."""
    rng = random.Random(seed)
    for _ in range(20_000):
        yield b'["' + b"".join(rng.choice(pieces) for _ in range(rng.randint(1, 7))) + b'",1]'


# One letter, one escape or one pair of escaped halves of a JSON text that holds no escaped backslash.
_TOKEN = re.compile(rb"\\u[dD][89abAB]..\\u[dD][c-fC-F]..|\\u....|\\[^u]|[\xc2-\xf4][\x80-\xbf]+|[^\\]", re.S)


def test_a_slice_ends_where_a_letter_or_an_escape_begins_and_never_inside_a_pair():
    """The look and the mending read a text slice by slice, so a cut may part nothing that belongs together. Held
    against a plain split into letters, escapes and pairs, for slices of 1 to 24 bytes: each cut falls between two
    of them, the slices together are the text, and none is more than 15 bytes longer than it was asked to be. The
    texts hold one unit thirty times, or are put together at random."""
    units = (b"\\ud800", b"\\udc00", b"\\ud83d\\ude00", b"\\u0000", b"\\n", b"x", b"d8", "é".encode(), "한".encode(),
             "😀".encode(), b"\xed\xa0\x80")
    dense = [b'["' + unit * 30 + b'"]' for unit in units for _ in range(24)]
    for i, text in enumerate((*dense, *_random_texts(1218, _PIECES))):
        text, size, at = text.replace(b"\\\\", b"  "), 1 + i % 24, 0
        starts = {m.start() for m in _TOKEN.finditer(text)} | {len(text)}
        with _sliced(size):
            parts = _total(lambda t: list(stx._stx_slices(t)), text)
        assert b"".join(parts) == text, (size, text)
        for part in parts:
            at += len(part)
            assert at in starts and len(part) <= size + 15, (size, text, at, part)


def test_the_look_at_the_bytes_answers_as_the_parse_and_the_walk_do():
    """Nothing stands behind the look, so it has to be right both ways. Held against json.loads and a plain walk:
    ordinary text raw and escaped, the cases where an escaped backslash, an escaped quote or a neighbour decides,
    and 20,000 texts put together at random from such pieces; each read whole and in slices of a few bytes."""
    for good in ORDINARY:
        raw = json.dumps({"k": good, good or "n": 1}, ensure_ascii=False).encode("utf-8")
        assert _both(stx.stx_body_holds, raw) is False, repr(good)      # Korean holds ED 80..9F: no surrogate form
        assert _both(stx.stx_body_holds, json.dumps({"k": good, good or "n": 1})) is False, repr(good)   # an emoji as a pair
        assert _both(stx.stx_body_holds, json.dumps({"k": good}).encode("utf-16")) is False, repr(good)
    for text, want in ((b'["\\\\u0000"]', False), (b'["\\\\\\u0000"]', True),              # \\u0000 and \\ \u0000
                       (b'["\\\\ud83d"]', False), (b'["\\\\ud83d\\ude00"]', True),
                       (b'["\\ud83d\\\\\\ude00"]', True), (b'["\\ud83d\\"\\ude00"]', True),  # a backslash, a quote between
                       (b'["\\ud83d\\ud83d\\ude00"]', True), (b'["\\ud83d\\ude00\\ude00"]', True),
                       (b'["\\ud83d\\ude00\\uD83D\\uDE00"]', False), (b'["\\ude00\\ud83d"]', True),
                       (b'["\\ud7ff\\ue000"]', False), (b'["\\u000000"]', True),
                       (b'["\\"\\u0000"]', True), (b'["\\\\","\\u0000"]', True), (b'["\\\\\\"\\\\u0000"]', False),
                       (b'["\\ud83d","\\ude00"]', True)):                                  # halves in two strings
        assert _plain_holds(json.loads(text)) is want, text
        assert _both(stx.stx_body_holds, text) is want, text
    count = {True: 0, False: 0}
    for text in _random_texts(1215, _PIECES):
        want = _plain_holds(json.loads(text))
        assert _both(stx.stx_body_holds, text) is want, text
        count[want] += 1
    assert min(count.values()) > 2_000, count


def _plain_mended(node):
    """A parsed JSON value with each such character made U+FFFD, by a plain recursive walk."""
    if isinstance(node, str):
        return re.sub("[\x00\ud800-\udfff]", "\ufffd", node)
    if isinstance(node, dict):
        return {_plain_mended(k): _plain_mended(v) for k, v in node.items()}
    return [_plain_mended(v) for v in node] if isinstance(node, list) else node


def test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced():
    count = {True: 0, False: 0}
    for body in (*_bodies_that_hold_such_text(), b'{"k":"\\u0000","k":"x"}', *_random_texts(1216, _PIECES)):
        doc, out = json.loads(body), _both(stx.stx_mended, body)
        assert _total(json.loads, out) == _plain_mended(doc), (body, out)
        holds = _plain_holds(doc)
        assert holds or b'"k":"x"' in body or out is body, (body, out)      # nothing held: the same bytes object
        count[holds] += 1
    assert min(count.values()) > 2_000, count
    for body, want in ((b'{ "a\\\\u0000" : "\\u0000" ,"b":"\\/ \\u00e9 \\\\"}\n',
                        b'{ "a\\\\u0000" : "\xef\xbf\xbd" ,"b":"\\/ \\u00e9 \\\\"}\n'),   # the rest byte for byte
                       (b'["\xed\xa0\x80\xed\x9f\xbf"]', b'["\xef\xbf\xbd\xed\x9f\xbf"]')):
        assert _both(stx.stx_mended, body) == want, body


def _characters(text):
    """The characters of text as json.loads decodes it, or None when its bytes are no text."""
    try:
        return text.decode(json.detect_encoding(text), "surrogatepass")
    except UnicodeDecodeError:
        return None


def test_a_text_that_is_no_json_raises_nothing_and_is_not_mended_into_one():
    """For a text json.loads refuses (an escape that is none, bytes that are no text, a second byte order mark)
    the look promises no answer but for one with a raw NUL, which is False: it raises nothing, and what stx_mended
    makes of the text is refused too. So the route answers such a body as it does today. A raw NUL in a string is
    the one exception, because the game's client writes one so: a text that is JSON but for its raw NULs is JSON
    after the mending, U+FFFD in the place of each."""
    def refused(text):
        try:
            json.loads(text)
        except ValueError:
            return True
        return False
    texts = [b'["\x00"]', b'{"k":"a"}\x00', '["\x00"]'.encode("utf-16"), b'["\\ud83"]', b'["\\u0000\\x"]', b"",
             '["x"]'.encode("utf-16-le") + b"\x00", b'["\\u0000\xff"]', b'["\x00\x00\\u0000"]', b"[\\u0000]",
             b"[\xed\xa0\x80]", b'["\xed\xa0"]',
             b'["\\\xed\xb8\x80"]', b'["\\u0000\\\xed\xa0\x80"]',       # a backslash, then a raw half: no escape
             b'["\\u0000\xff\xff"]',                                   # two FF bytes stand for one escaped backslash
             b'["\\\x00"]', b'["a",\x00"\\u0000"]']                    # a backslash, then a raw NUL; one outside a string
    texts += [(chr(0xFEFF) + '["\\u0000"]').encode(enc) for enc in ("utf-8-sig", "utf-16", "utf-32")]    # two marks
    assert all(refused(text) for text in texts)
    count = {True: 0, False: 0}
    for text in (*texts, *_random_texts(1217, _PIECES + _BROKEN)):
        if refused(text):
            chars = _characters(text)
            read = None if chars is None else chars.replace("\x00", chr(0xFFFD))
            readable = read is not None and not refused(read)
            count[readable] += 1
            for size in (stx._STX_SLICE, 1 + len(text) % 24):
                with _sliced(size):
                    holds, out = _total(stx.stx_body_holds, text), _total(stx.stx_mended, text)
                assert holds in ((False,) if "\x00" in (chars or "") else (True, False)), text
                assert refused(out) == (not readable), (text, out)
                assert not readable or json.loads(out) == _plain_mended(json.loads(read)), (text, out)
    assert count[False] > 5_000 and count[True] > 500, count


def test_the_look_and_the_mending_need_memory_for_copies_of_the_text_and_for_no_member():
    """The look copies nothing of a body in UTF-8 unless an escape in it may be such a character: then it holds two
    copies of the text at most at a time. The mending holds three (the text, its mended slices, the two joined), or
    four of a body of nothing but raw NULs, each of which becomes three bytes. A body in UTF-16 is turned into UTF-8
    first, where a letter of two bytes can have three. What the decoder and the pattern need beside the copies is
    bounded by the slice, however wide one emoji makes the decoded text and however many characters are replaced.
    The look keeps nothing of it and never needs more than the parse of the same body; the mending needs less than
    the parse of a body of that size can. Neither makes a member of the document."""
    import tracemalloc

    def peak(fn, body):
        fn(body)                                    # what a first call alone imports is not counted
        tracemalloc.start()
        try:
            out = fn(body)
            kept, top = tracemalloc.get_traced_memory()
            return out, top, kept
        finally:
            tracemalloc.stop()
    plain = b'{"k":[' + b'"\\u00e9\\\\",' * 100_000 + b"0]}"
    pairs = b'{"k":[' + b'"\\ud83d\\ude00\\\\",' * 100_000 + b"0]}"
    held = b'{"k":["\\u0000",' + pairs[6:]
    korean = ('{"k":[' + '"한글",' * 100_000 + "0]}").encode()
    wide = b'{"k":"' + b"x" * 1_000_000 + b'\\ud83d\\ude00"}'
    utf16 = ('{"k":[' + '"한글\\\\\\\\",' * 100_000 + '"\\ud83d\\ude00"]}').encode("utf-16")
    slice_ = 4096
    with _sliced(slice_):
        for body, want, copies in ((plain, False, 0), (korean, False, 0), (wide, False, 1), (pairs, False, 2),
                                   (held, True, 2), (utf16, False, 4.5)):
            got, top, kept = peak(stx.stx_body_holds, body)
            assert got is want and top < copies * len(body) + 20 * slice_, (body[:30], got, top, len(body))
            assert top < peak(json.loads, body)[1] and kept < slice_, (body[:30], top, kept)
        out, top, _ = peak(stx.stx_mended, held)
        assert out == held.replace(b"\\u0000", b"\xef\xbf\xbd") and top < 3 * len(held) + 20 * slice_, (top, len(held))
        assert peak(json.loads, plain)[1] > 2 * len(plain)               # control: a parse makes every member
        half = b"\xed\xa0\x80"
        for unit, copies in ((b"\x00", 4), (b"ab\\u0000", 3), (b"ab" + half, 3), (b"\xc3\xa9" + half, 3),
                             (b"\\\\" + half, 3), ("한\ud800".encode("utf-16-le", "surrogatepass"), 4.5)):
            ends = ('{"k":["', '"]}') if copies == 4.5 else (b'{"k":["', b'"]}')
            first, last = (e.encode("utf-16-le") if isinstance(e, str) else e for e in ends)
            full = first + unit * (600_000 // len(unit)) + last
            need = peak(stx.stx_mended, full)[1]
            assert need < copies * len(full) + 64 * slice_, (unit, need / len(full))
            assert need < peak(json.loads, b"[" + b"[]," * (len(full) // 3) + b"0]")[1], (unit, need / len(full))
    # mutants: the look by json.loads and a walk -> the first bound fails; a text read whole and not in slices ->
    # the bounds for korean and wide, and the last but one


# ================================================================ 2. the edge on a small app

class _M(BaseModel):
    name: str = Field("", max_length=64)
    data: dict = {}


def _small(gated=True):
    """A small app of its own, with the edge in front of it or without. `seen` holds what each route was given: a
    route that reads a body appends its bytes as the route gets them."""
    app = FastAPI()
    seen = []
    if gated:
        @app.middleware("http")
        async def edge(request, call_next):
            return await stx.stx_gate(request, call_next)

    @app.post("/raw")                                    # no body model: the route reads its body by hand
    async def raw(request: Request):
        body = await request.body()
        seen.append(body)
        return {"sha": hashlib.sha256(body).hexdigest(), "n": len(body)}

    @app.post("/free")                                   # no body model, and nothing reads the body
    async def free():
        return {"ok": True}

    @app.get("/model")                                   # the path of the next route with another method, before it
    async def page():
        return {"page": True}

    @app.post("/model")
    async def model(m: _M, request: Request):
        seen.append(await request.body())
        return {"name": m.name, "data": m.data}

    @app.get("/p/{x}")
    async def p(x: str, q: str = ""):
        seen.append((x, q))
        return {"x": x, "q": q}

    @app.post("/api/v1/matches")                         # in STX_MENDED
    async def match(m: _M, request: Request):
        seen.append(await request.body())
        return {"name": m.name, "data": m.data}

    @app.post("/api/v1/admin/ban")                       # in STX_EXEMPT
    async def ban(body: dict):
        seen.append(body)
        return {"ok": True}

    @app.post("/api/v1/bug-reports")                     # in STX_OWN_BODY
    async def bug(body: dict):
        seen.append(body)
        return {"ok": True}
    return TestClient(app, raise_server_exceptions=False), seen


def _whole(r):
    """Everything an answer says: its status, its headers and its bytes."""
    return r.status_code, sorted(r.headers.items()), r.content


def test_small_the_path_is_refused_and_the_transport_carries_the_nul():
    c, seen = _small()
    assert (_said(c.get("/p/a%00b")), seen) == ((422, _detail("path")), [])
    c, seen = _small(gated=False)                       # control (lib): %00 reaches the route as a NUL
    assert c.get("/p/a%00b").json()["x"] == "a\x00b"
    # mutant: drop the path check in stx_refusal -> 200 here


def test_small_the_query_is_refused_by_name_and_cannot_hold_a_surrogate():
    c, seen = _small()
    assert _said(c.get("/p/a?q=x%00")) == (422, _detail("q"))
    assert _said(c.get("/p/a?x%00=1")) == (422, _detail("query"))
    assert _said(c.get("/p/a?" + "k" * 300 + "=%00")) == (422, _detail("k" * stx.STX_FIELD_MAX))    # a name is cut
    assert seen == []
    # (lib) Starlette decodes percent escapes as UTF-8 with replacement: a surrogate's UTF-8 form comes out
    # as replacement characters, so no lone surrogate can come out of a query (the reason the edge reads a
    # query only when its raw string holds %00 or a NUL byte).
    c, seen = _small(gated=False)
    assert c.get("/p/a?q=%ED%A0%80").json()["q"] == "���"
    c, seen = _small()
    assert c.get("/p/a?q=%ED%A0%80").status_code == 200
    # mutant: drop the raw-query test's b"%00" literal -> the first two assertions answer 200


def test_small_the_read_gate_of_a_get_route_answers_first():
    """A GET route made as the real app makes them, with the read gate as its first dependency: what the gate
    refuses gets the answer of the same app without the edge; what it passes gets the 422, which carries the
    no-store header where the gate marks the read. The route is one that the gate knows by its template."""
    rg = main.read_gate
    template = min(t for t in rg.PLAYER if "{" in t and ":" not in t)
    path, bad = (re.sub(r"\{[^}]*\}", put, template) for put in ("1", "a%00b"))

    async def page():
        return {"page": True}

    def app(gated):
        a = FastAPI()
        if gated:
            @a.middleware("http")
            async def edge(request, call_next):
                return await stx.stx_gate(request, call_next)
        a.router.add_api_route(template, page, methods=["GET"], route_class_override=rg.ReadGateRoute)
        a.add_api_route("/page", page, methods=["GET"])                  # no read gate
        return TestClient(a, raise_server_exceptions=False)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("API_SECRET_KEY", KEY)
        _stage(mp, "enforce")
        gated, plain = app(True), app(False)
        for p, field in ((path + "?x=%00", "x"), (bad, "path")):
            a, b = gated.get(p), plain.get(p)
            assert _said(b) == (401, {"detail": "player_session_required"}), (p, b.text)
            assert _whole(a) == _whole(b), (p, a.status_code, a.text)
            r = gated.get(p, headers={"X-Internal-Key": KEY})
            assert (_said(r), r.headers.get("cache-control")) == ((422, _detail(field)), rg.NO_STORE), p
        r = gated.get("/page?x=%00")
        assert (_said(r), r.headers.get("cache-control")) == ((422, _detail("x")), None)
        _stage(mp, "off")
        r = gated.get(path + "?x=%00")
        assert (_said(r), r.headers.get("cache-control")) == ((422, _detail("x")), None)
    # mutants: the gate not asked -> the 422 in place of its 401; the route not put in the scope -> the gate takes
    # it for a public read; the mark not looked at -> no header


def test_small_a_json_body_is_refused_naming_the_leaf_before_the_route():
    c, seen = _small()
    for body, field in ((b'{"name":"a\\u0000"}', "name"),
                        (b'{"data":{"keys":[1,2,3,{"msgctxt":"\\ud800"}]}}', "data.keys[3].msgctxt"),
                        (b'{"name":"\xed\xa0\x80"}', "name"),
                        ('{"name":"\\u0000"}'.encode("utf-16"), "name")):
        assert _said(c.post("/model", content=body, headers=JSON)) == (422, _detail(field)), body
    # a body that declares no length (chunked) is read like any other
    r = c.post("/model", content=iter([b'{"name":', b'"\\u0000"}']), headers=JSON)
    assert _said(r) == (422, _detail("name"))
    assert seen == []
    # mutants: the route found by its path alone (/model takes GET too, and that route has no body model), or a
    # body read only where a length is declared -> 200 here


def test_small_lib_a_bounded_field_with_a_surrogate_is_a_500_without_the_edge():
    """(lib) pydantic refuses a lone surrogate in a bounded str as string_unicode and FastAPI's 422 echoes
    the input, which cannot be written out (main.py:90655-90658): the edge's own 422 replaces that 500."""
    c, _ = _small(gated=False)
    assert c.post("/model", content=b'{"name":"\\ud800"}', headers=JSON).status_code == 500
    c, _ = _small()
    assert _said(c.post("/model", content=b'{"name":"\\ud800"}', headers=JSON)) == (422, _detail("name"))


CONTENT_TYPES = (None, "", "application/json", "APPLICATION/JSON", "application/json; charset=utf-8",
                 "application/vnd.x+json", "application/problem+json;a=b",
                 "application/x/y+json", "application/jsonx", "application/", "application/json, text/plain",
                 "text/json", "text/plain", "application/xml", "json", ";")


def test_small_lib_what_fastapi_parses_as_json_is_what_the_edge_reads():
    """(lib) For each Content-Type the route itself shows whether FastAPI 0.115 parsed the body (200) or gave the
    model its bytes (422). The edge refuses such text exactly where FastAPI parses it."""
    plain, _ = _small(gated=False)
    gated, _ = _small()
    parsed = []
    for kind in CONTENT_TYPES:
        headers = {} if kind is None else {"Content-Type": kind}
        as_json = plain.post("/model", content=b'{"name":"x"}', headers=headers).status_code == 200
        if as_json:
            parsed.append(kind)
        assert _total(stx._stx_json_type, kind) is as_json, kind
        r = gated.post("/model", content=b'{"name":"\\u0000"}', headers=headers)
        assert (_said(r) == (422, _detail("name"))) is as_json, (kind, r.text)
    assert tuple(parsed) == CONTENT_TYPES[:7], parsed


def test_small_ordinary_text_answers_as_without_the_edge_and_the_body_is_unchanged():
    gated, seen_g = _small()
    plain, seen_p = _small(gated=False)
    bodies = [json.dumps({"name": g[:60], "data": {g or "k": [g, {"v": g}]}}, ensure_ascii=False).encode()
              for g in ORDINARY]
    bodies.append(b'{"name":"\\ud83d\\ude00","data":{"k":"\\u00e9"}}')      # escapes: an emoji as a pair
    for body in bodies:
        for path in ("/raw", "/model", "/api/v1/matches"):
            a = gated.post(path, content=body, headers=JSON)
            b = plain.post(path, content=body, headers=JSON)
            assert _whole(a) == _whole(b) and a.status_code == 200, (path, body, _whole(a), _whole(b))
    for g in ORDINARY:
        a, b = gated.get("/p/x", params={"q": g}), plain.get("/p/x", params={"q": g})
        assert _whole(a) == _whole(b) and a.status_code == 200, repr(g)
    raws_g = [s for s in seen_g if isinstance(s, bytes)]
    assert raws_g == [s for s in seen_p if isinstance(s, bytes)]             # (lib) body() is handed on
    assert raws_g == [body for body in bodies for _ in range(3)]
    # mutant: stx_refusal reading request.stream() instead of request.body() -> the route reads b"" here


def test_small_a_body_that_json_refuses_keeps_todays_answer():
    """The parse that would name the field fails on it, so the route answers it: the 422 or the 400 of today,
    whatever the body's size. A raw NUL in a string is such a body to every route but a mended one."""
    gated, seen_g = _small()
    plain, seen_p = _small(gated=False)
    broken = [b'{"name":"\\u0000"', b'["\\ud83d" 1]', b'{"name":"\\u0000\xff"}',
              b'{"pad":"' + b"x" * stx.STX_NAME_MAX + b'","name":"\\u0000"']
    deep = b'{"data":{"k":' + b"[" * 30_000 + b'"\\u0000"' + b"]" * 30_000 + b"}}"
    try:
        json.loads(deep)
    except RecursionError:
        broken.append(deep)
    assert max(len(body) for body in broken) > stx.STX_NAME_MAX > min(len(body) for body in broken)
    for path, bodies in (("/model", broken + [b'{"name":"\x00"}']), ("/api/v1/matches", broken)):
        for body in bodies:
            a, b = (c.post(path, content=body, headers=JSON) for c in (gated, plain))
            assert a.status_code == b.status_code and a.status_code in (400, 422), (path, body[:40], a.text)
            assert path != "/model" or _whole(a) == _whole(b), (path, body[:40])     # a mended body: its own offsets
    assert seen_g == [] and seen_p == []
    # mutants: the naming parse without its except -> a 500 for a text that is no JSON; the size looked at before
    # the parse -> the large one is refused as "body"


def test_small_a_large_body_is_refused_as_a_whole_and_nothing_walks_it():
    """Past STX_NAME_MAX bytes the refusal names the body alone: nothing walks its members, on the one event loop
    that serves everyone. A body that holds no such text is not even parsed here, whatever its size."""
    c, seen = _small()
    named = b'{"pad":"' + b"x" * 1000 + b'","name":"\\u0000"}'
    assert _said(c.post("/model", content=named, headers=JSON)) == (422, _detail("name"))
    pad = b'"' + b"x" * stx.STX_NAME_MAX + b'"'

    def used(*_a):
        raise AssertionError("used")
    walk, stx.stx_first_unstorable = stx.stx_first_unstorable, used
    try:
        r = c.post("/model", content=b'{"pad":' + pad + b',"name":"\\u0000"}', headers=JSON)
        assert (_said(r), seen) == ((422, _detail("body")), [])
        assert c.post("/model", content=named, headers=JSON).status_code == 500     # control: this one is walked
    finally:
        stx.stx_first_unstorable = walk
    whole, stx._stx_json = stx._stx_json, types.SimpleNamespace(loads=used, detect_encoding=json.detect_encoding)
    try:
        for body in (b'{"name":"\\ud83d\\ude00"}', b'{"data":{"pad":' + pad + b'},"name":"\\ud83d\\ude00"}'):
            r = c.post("/model", content=body, headers=JSON)
            assert r.status_code == 200 and r.json()["name"] == "😀", r.text
        assert c.post("/model", content=named, headers=JSON).status_code == 500     # control: this one is parsed
    finally:
        stx._stx_json = whole


def test_small_a_body_that_no_route_takes_keeps_todays_answer():
    """With no route for the path, or another method, the answer is the 404 or the 405 of today, and a GET
    answers as it does today: no GET route has a body model."""
    c, seen = _small()
    body = b'{"a":"\\u0000"}'
    assert c.post("/none", content=body, headers=JSON).status_code == 404
    assert c.post("/p/x", content=body, headers=JSON).status_code == 405       # /p/{x} takes GET alone
    assert _said(c.post("/none?x=%00", content=body, headers=JSON)) == (422, _detail("x"))    # path and query: always
    assert seen == []
    found, stx._stx_route = stx._stx_route, None         # a GET's route is not looked for: the router does that
    try:
        r = c.request("GET", "/p/x", content=body, headers=JSON)
    finally:
        stx._stx_route = found
    assert (r.status_code, seen) == (200, [("x", "")])
    # mutants: drop the body_field test -> the 404 and the 405 are 422; drop the method test -> the GET is a 500


def test_small_an_own_body_route_is_not_read_but_its_query_is():
    c, seen = _small()
    assert c.post("/api/v1/bug-reports", content=b'{"steam_id":"\\u0000"}', headers=JSON).status_code == 200
    assert _said(c.post("/api/v1/bug-reports?x=%00", content=b"{}", headers=JSON)) == (422, _detail("x"))
    # mutant: drop the STX_OWN_BODY test -> the first request is refused


def test_small_an_exempt_field_passes_and_its_siblings_do_not():
    c, seen = _small()
    assert c.post("/api/v1/admin/ban", content=b'{"reason":"\\u0000"}', headers=JSON).status_code == 200
    r = c.post("/api/v1/admin/ban", content=b'{"reason":"\\u0000","target_steam_id":"\\ud800"}', headers=JSON)
    assert _said(r) == (422, _detail("target_steam_id"))
    r = c.post("/model", content=b'{"reason":"\\u0000"}', headers=JSON)        # another route: no exemption
    assert _said(r) == (422, _detail("reason"))
    large = b'{"reason":"\\u0000","pad":"' + b"x" * stx.STX_NAME_MAX + b'"}'   # nothing parses it: no exemption
    assert _said(c.post("/api/v1/admin/ban", content=large, headers=JSON)) == (422, _detail("body"))


def test_small_the_report_of_a_finished_game_goes_on_with_such_text_replaced():
    """A route in STX_MENDED is never refused for its body, whatever its size and whether or not it declares its
    length: FastAPI and the route read U+FFFD where such a character stood, and the rest as it was sent."""
    c, seen = _small()
    body = (b'{"name":"Jo\\u0000e\\ud800","data":{"\\udfff":["\xed\xa0\x80 \\\\u0000"],"t":"\\ud83d\\ude00"},'
            b'"x":"\\u0000"}')
    want = {"name": "Jo�e�", "data": {"�": ["� \\u0000"], "t": "😀"}}
    assert _said(c.post("/api/v1/matches", content=body, headers=JSON)) == (200, want)
    assert seen == [body.replace(b"\\u0000", b"\xef\xbf\xbd", 1).replace(b"\\ud800", b"\xef\xbf\xbd")
                    .replace(b"\\udfff", b"\xef\xbf\xbd").replace(b"\xed\xa0\x80", b"\xef\xbf\xbd")
                    .replace(b'"x":"\\u0000"', b'"x":"\xef\xbf\xbd"')]
    parts = [b'{"pad":"' + b"x" * stx.STX_NAME_MAX, b'","name":"\\u0000"}']
    for content in (b"".join(parts), iter(parts)):
        assert _said(c.post("/api/v1/matches", content=content, headers=JSON)) == (200, {"name": "�", "data": {}})
    assert _said(c.post("/api/v1/matches?x=%00", content=b"{}", headers=JSON)) == (422, _detail("x"))
    assert _said(c.post("/model", content=body, headers=JSON)) == (422, _detail("name"))     # control: another route
    # mutants: the route not looked up in STX_MENDED -> the first request is a 422; the mended body not handed on
    # -> the route reads the NUL


def test_small_a_report_as_the_games_client_writes_it_goes_on_with_its_raw_nul_replaced():
    """The client writes the names of a report with ApiClient.cs, Escape: it escapes a backslash, a quote and the
    two line ends and nothing else, so a NUL stands raw in the body. json.loads refuses that, and the client
    deletes a report that is answered with a 4xx."""
    name = 'Jo\x00e "\\\n'
    written = name.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    report = ('{"name":"%s","data":{"n":"\\\\\x00"}}' % written).encode()
    c, seen = _small()
    want = name.replace("\x00", chr(0xFFFD))
    assert _said(c.post("/api/v1/matches", content=report, headers=JSON)) == (
        200, {"name": want, "data": {"n": "\\" + chr(0xFFFD)}})
    assert seen == [report.replace(b"\x00", b"\xef\xbf\xbd")]
    plain, _ = _small(gated=False)                       # controls: without the edge, and on another route
    assert plain.post("/api/v1/matches", content=report, headers=JSON).status_code == 422
    assert c.post("/model", content=report, headers=JSON).status_code == 422 and len(seen) == 1
    # mutants: the raw NUL not replaced, or not among the marks that are looked for first, or replaced and the
    # text not handed on when nothing else was -> a 422


def _asgi(app, parts, path="/model", method="POST", then="leaves", limit=5):
    """Drive app with a request that announces 100 bytes and brings `parts`; the client then "leaves" or "waits"
    (it neither sends more nor goes). (status, body), or the reason there is none: an exception's name, or
    "no answer" after `limit` seconds."""
    msgs = [{"type": "http.request", "body": p, "more_body": True} for p in parts]
    sent = []
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
             "path": path, "raw_path": path.encode(), "root_path": "", "query_string": b"", "scheme": "http",
             "server": ("testserver", 80), "client": ("testclient", 1),
             "headers": [(b"content-type", b"application/json"), (b"content-length", b"100")]}

    async def receive():
        if not msgs and then == "waits":
            await asyncio.Event().wait()
        return msgs.pop(0) if msgs else {"type": "http.disconnect"}

    async def send(m):
        sent.append(m)
    try:
        asyncio.run(asyncio.wait_for(app(scope, receive, send), limit))
    except asyncio.TimeoutError:
        return "no answer", b""
    except Exception as ex:
        return type(ex).__name__, b""
    start = [m for m in sent if m["type"] == "http.response.start"]
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return (start[0]["status"] if start else None), body


def test_small_a_client_that_goes_away_mid_body_gets_fastapis_own_400():
    gated, _ = _small()
    plain, _ = _small(gated=False)
    for path in ("/model", "/api/v1/matches"):
        want = _asgi(plain.app, [b'{"name":'], path)
        assert want == (400, b'{"detail":"There was an error parsing the body"}'), want    # (lib) today's answer
        assert _asgi(gated.app, [b'{"name":'], path) == want, path
    # mutant: drop the ClientDisconnect arm in stx_refusal -> the gated app raises (a 500 and a traceback)


def test_small_a_request_whose_body_nothing_reads_is_answered_while_its_upload_is_outstanding():
    """No route for the path (404), another method (405), a GET, and a route that has no body model: the answer
    waits for nothing the request only announced, as without the edge. A route with a body model waits for its
    body, with the edge and without it."""
    gated, _ = _small()
    plain, _ = _small(gated=False)
    for path, method, status in (("/none", "POST", 404), ("/p/x", "POST", 405), ("/p/x", "GET", 200),
                                 ("/free", "POST", 200)):
        want = _asgi(plain.app, [], path, method, then="waits")
        assert want[0] == status and _asgi(gated.app, [], path, method, then="waits") == want, (path, method, want)
    for c in (gated, plain):
        assert _asgi(c.app, [b'{"name":'], then="waits", limit=0.5) == ("no answer", b"")
    # mutant: the edge reads the body before it knows the route -> "no answer" for the first one


# ================================================================ 3. the edge on the real app

class _Probe:
    """The innermost layer: records what reached it and answers 299, so no route code runs."""

    def __init__(self, app, seen):
        self.app, self.seen = app, seen

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        body = b""
        while True:
            m = await receive()
            body += m.get("body", b"")
            if not m.get("more_body"):
                break
        self.seen.append((scope["method"], scope["path"], body))
        await send({"type": "http.response.start", "status": 299, "headers": [(b"content-length", b"0")]})
        await send({"type": "http.response.body", "body": b""})


def _stage(monkeypatch, word):
    """The read gate's stage, which it reads from the database."""
    async def current_mode(db=None):
        return word
    monkeypatch.setattr(main.read_gate, "current_mode", current_mode)


@pytest.fixture
def real(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    monkeypatch.setattr(main, "IS_REPLICA", False)
    monkeypatch.setattr(main, "_in_maintenance", False)
    _stage(monkeypatch, "off")
    seen = []
    monkeypatch.setattr(main.app, "user_middleware", list(main.app.user_middleware) + [Middleware(_Probe, seen=seen)])
    monkeypatch.setattr(main.app, "middleware_stack", None)
    return TestClient(main.app, raise_server_exceptions=False), seen


def _routes():
    out = []
    for r in main.app.routes:
        if isinstance(r, APIRoute):
            out.extend((m, r.path) for m in sorted(r.methods - {"HEAD", "OPTIONS"}))
    return out


ROUTES = _routes()
BODY_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
WITH_MODEL = {(m, r.path) for r in main.app.routes if isinstance(r, APIRoute) and r.body_field is not None
              for m in r.methods}


def _taken_by(method, path):
    """The (method, template) that Starlette's router sends this request to."""
    scope = {"type": "http", "method": method, "path": path, "root_path": "", "headers": []}
    return next((method, r.path) for r in main.app.router.routes if r.matches(scope)[0] is Match.FULL)


def _send(client, method, path, body=None, key=True):
    headers = {"X-Internal-Key": KEY} if key else {}
    if body is not None:
        headers.update(JSON)
        return client.request(method, path, headers=headers, content=body)
    return client.request(method, path, headers=headers)


def test_real_every_route_refuses_such_text_before_any_route_code(real):
    """For every route of the real app: such text in the path and the query, and for a route with a body model
    in a JSON body's name and value, is refused 422 naming the field, and nothing reaches the probe; ordinary
    text in the same places reaches the probe with the body unchanged. Such a body reaches a mended route with
    U+FFFD in it, and every other route (one without a body model, one in STX_OWN_BODY) as it was sent."""
    client, seen = real
    assert len(ROUTES) > 300 and len(WITH_MODEL) > 50, (len(ROUTES), len(WITH_MODEL))
    wrong, passed = [], set()
    for method, template in ROUTES:
        concrete = re.sub(r"\{[^}]*\}", "1", template)
        key = _taken_by(method, concrete)
        mended = key in stx.STX_MENDED
        refused = key in WITH_MODEL and not mended and key not in stx.STX_OWN_BODY
        cases = [(concrete + "?zz=a%00", None, _detail("zz"))]
        if "{" in template:
            cases.append((re.sub(r"\{[^}]*\}", "a%00b", template), None, _detail("path")))
        if refused:
            cases.append((concrete, b'{"ok":"\\u00fc","zz":"\\u0000"}', _detail("zz")))
            cases.append((concrete, b'{"zz":["x",{"y":"\\ud800"}]}', _detail("zz[1].y")))
            cases.append((concrete, b'{"\\udfff":1}', _detail("body")))
        for path, body, want in cases:
            before = len(seen)
            r = _send(client, method, path, body)
            if _said(r) != (422, want) or len(seen) != before:
                wrong.append((method, template, path, body, r.status_code, r.text[:120]))
        ordinary = json.dumps({"zz": "日本語 😀 ü", "n": 1}, ensure_ascii=False).encode()
        before = len(seen)
        r = _send(client, method, concrete + "?zz=%C3%BC%F0%9F%98%80",
                  ordinary if method in BODY_METHODS else None)
        if r.status_code != 299 or len(seen) != before + 1 or (
                method in BODY_METHODS and seen[-1][2] != ordinary):
            wrong.append((method, template, "ordinary", r.status_code, r.text[:120]))
        if method in BODY_METHODS and not refused:
            before, body = len(seen), b'{"ok":"\\u00fc","zz":"\\u0000\\ud83d\\ude00"}'
            r = _send(client, method, concrete, body)
            want = body.replace(b"\\u0000", b"\xef\xbf\xbd") if mended else body
            if r.status_code != 299 or len(seen) != before + 1 or seen[-1][2] != want:
                wrong.append((method, template, "goes on", r.status_code, r.text[:120]))
            passed.add(key)
    assert wrong == [], wrong[:20]
    assert passed >= stx.STX_MENDED | set(stx.STX_OWN_BODY), passed
    # mutant: rate_limit_gate's first or second call_next left as it was -> internal or bypass routes reach
    # the probe with such text, and this test names them


def test_real_every_exempt_field_passes_and_its_siblings_are_refused(real):
    client, seen = real
    for method, template, field, _why in stx.STX_EXEMPT:
        concrete = re.sub(r"\{[^}]*\}", "1", template)
        before = len(seen)
        r = _send(client, method, concrete, json.dumps({field: "a\x00\ud800"}).encode())
        assert r.status_code == 299 and len(seen) == before + 1, (template, field, r.status_code, r.text)
        r = _send(client, method, concrete, json.dumps({field: "\x00", "zz": "\x00"}).encode())
        assert _said(r) == (422, _detail("zz")), (template, field)
    # mutant: stx_refusal's walk without the route's exempt names -> the first assertion fails for every entry


# Every function of the api that reads a request's body by hand. The edge reads a body only for a route that has
# a body model, so each of these stands in front of its own check: its routes are in STX_OWN_BODY, unless the
# body is no JSON.
HAND_READERS = {
    ("auto_logs.py", "_read_capped_body"): "STX_OWN_BODY",
    ("main.py", "_pc_batch_body"): "STX_OWN_BODY",
    ("main.py", "bridge_stream_chat"): "STX_OWN_BODY",
    ("main.py", "_sev_claimed_seat"): "STX_OWN_BODY",
    ("main.py", "admin_register_card_census"): "STX_OWN_BODY",
    ("main.py", "pc_motion_upload"): "no JSON: its own type alone, a body of bytes",
    ("main.py", "pc_portrait_upload"): "no JSON: image/png alone, a body of bytes",
}


def test_real_no_get_route_takes_a_body_and_the_hand_readers_are_known():
    """The edge reads no body of a GET or a HEAD, so no such route may take one: none has a body model, and
    none spells a function that reads a body by hand. A new hand reader fails here until it is named above, and
    a route that reads a JSON body by hand until it is in STX_OWN_BODY."""
    readers = set()
    for name in sorted(os.listdir(API_DIR)):
        if name.endswith(".py") and name != "storable_text.py":
            with open(os.path.join(API_DIR, name), encoding="utf-8") as fh:
                src = fh.read()
            for hit in re.finditer(r"await request\.(?:body|json|form)\(|in request\.stream\(", src):
                readers.add((name, re.findall(r"^(?:async )?def (\w+)", src[:hit.start()], re.M)[-1]))
    assert readers == set(HAND_READERS)
    gets = [r for r in main.app.routes if isinstance(r, APIRoute) and r.methods & {"GET", "HEAD"}]
    assert len(gets) > 100, len(gets)
    assert [r.path for r in gets if r.body_field is not None] == []
    hand = re.compile(r"\b(?:%s)\b" % "|".join(sorted(fn for _, fn in HAND_READERS)))
    assert [r.path for r in gets if hand.search(inspect.getsource(r.endpoint))] == []
    by_hand = {(m, r.path): r for r in main.app.routes if isinstance(r, APIRoute)
               and hand.search(inspect.getsource(r.endpoint)) for m in r.methods}
    no_json = {fn for (_, fn), how in HAND_READERS.items() if how != "STX_OWN_BODY"}
    assert [key for key, r in by_hand.items() if r.body_field is not None] == []
    assert {key for key, r in by_hand.items() if r.endpoint.__name__ not in no_json} == set(stx.STX_OWN_BODY) - {
        ("POST", "/api/v1/bug-reports")}                 # the one own body that a model reads: it cleans
    # mutant: a GET route with a body model, or one more `await request.body()` -> named here


def test_real_the_mended_routes_are_the_reports_the_client_keeps_and_sends_again():
    """STX_MENDED against the game client's outbox (plugin/ApiClient.cs): every call of EnqueueFailedReport, by
    the route its address names. The client deletes such a report when it is answered with a 4xx. The mended
    routes are those of them that have a body model; the one other takes its arguments in the query."""
    with open(os.path.join(HERE, "..", "..", "plugin", "ApiClient.cs"), encoding="utf-8-sig") as fh:
        src = fh.read()
    calls = list(re.finditer(r'(?<!void )\bEnqueueFailedReport\((?:\$"\{baseUrl\}([^"?{]+)"|url),', src))
    assert len(calls) == len(re.findall(r"\bEnqueueFailedReport\(", src)) - 1 == 7, len(calls)     # less its declaration
    kept = set()
    for call in calls:                                   # a local `url`: its last value before the call
        kept.add(call.group(1) or re.findall(r'string url = \$"\{baseUrl\}([^"?{]+)', src[:call.start()])[-1])
    assert {("POST", path) for path in kept} == stx.STX_MENDED | {("POST", "/api/v1/report-disconnect")}, kept
    assert ("POST", "/api/v1/report-disconnect") not in WITH_MODEL and stx.STX_MENDED <= WITH_MODEL
    # mutant: a new durable report whose route is not in STX_MENDED -> named here


def test_real_the_key_gate_and_the_rate_gate_answer_first(real, monkeypatch):
    client, seen = real
    r = _send(client, "POST", "/api/v1/internal/chat/post-zz?x=%00", b'{"a":"\\u0000"}', key=False)
    assert (_said(r), seen) == ((403, {"error": "forbidden"}), [])
    monkeypatch.setattr(main, "_RL_BUCKETS", main._rl_defaultdict(main._rl_deque))
    now = main._rl_time.monotonic()
    main._RL_BUCKETS["testclient|g"].extend([now] * main._RL_GLOBAL[0])
    r = client.post("/api/v1/zz-no-route?x=%00", content=b'{"a":"\\u0000"}',
                    headers={**JSON, "X-Mod-Version": "99.0.0"})
    assert r.status_code == 429 and seen == [], (r.status_code, r.text)
    # mutant: stx_gate called before the key check or before _rl_charge -> 422 here


def test_real_the_read_gate_of_a_get_route_answers_first(real, monkeypatch):
    """The read gate is the first dependency of every GET route, and FastAPI holds a declared parameter to its
    bounds behind it. So, with the gate in force and no credential, such text in the path or the query of every
    route that the gate holds gets the gate's own refusal, the one that the app gives without the edge; with the
    internal key it gets the 422 that names the field, with the header of a gated read."""
    client, seen = real
    rg, key = main.read_gate, {"X-Internal-Key": KEY}
    _stage(monkeypatch, "enforce")
    monkeypatch.setattr(main, "_rl_charge", lambda request, force=False: None)       # more requests than it admits
    held = {}
    for method, template in ROUTES:
        path = re.sub(r"\{[^}]*\}", "1", template)
        if method == "GET" and rg.route_class(_taken_by("GET", path)[1]) not in rg.UNGATED_CLASSES:
            held[path + "?zz=a%00"] = "zz"
            if template.endswith("}") and ":" not in template:           # a convertor would take no such text
                held[path[:-1] + "a%00b"] = "path"

    async def no_edge(request, call_next):
        return await call_next(request)
    version = {"X-Mod-Version": "99.0.0"}
    with monkeypatch.context() as mp:
        mp.setattr(main.app, "user_middleware", [m for m in main.app.user_middleware if m.cls is not _Probe])
        mp.setattr(main.app, "middleware_stack", None)
        mp.setattr(stx, "stx_gate", no_edge)
        today = {path: _whole(client.get(path, headers=version)) for path in held}
    assert len(held) > 100 and {"zz", "path"} == set(held.values()), len(held)
    assert {answer[0] for answer in today.values()} == {401, 403}, {answer[0] for answer in today.values()}
    assert [path for path in held if _whole(client.get(path, headers=version)) != today[path]] == []
    for path, field in held.items():
        r = client.get(path, headers=key)
        assert (_said(r), r.headers.get("cache-control")) == ((422, _detail(field)), rg.NO_STORE), path
    assert seen == []
    # mutants: the gate not asked here -> a 422 in place of its refusal; its mark not looked at -> no header


def test_real_a_body_of_any_size_is_looked_at_declared_or_not(real):
    """The chat relay stands on rate_limit_gate's bypass list, the other route on a counted path. On both a body
    past STX_NAME_MAX bytes is looked at, and one that declares no length: the look costs less than the parse
    FastAPI makes of the body right after it."""
    client, seen = real
    assert "/api/v1/chat/post" in main._RATE_LIMIT_BYPASS
    set_apart = stx.STX_MENDED | set(stx.STX_OWN_BODY)
    counted = min(p for m, p in WITH_MODEL - set_apart if m == "POST" and p.startswith("/api/v1/") and "{" not in p
                  and "/internal/" not in p and p not in main._RATE_LIMIT_BYPASS)
    large = b'{"pad":"' + b"x" * stx.STX_NAME_MAX + b'","zz":"\\u0000"}'
    for path in ("/api/v1/chat/post", counted):
        for body, field in ((b'{"zz":"\\u0000"}', "zz"), (large, "body")):
            for content in (body, iter([body[:9], body[9:]])):
                assert (_said(_send(client, "POST", path, content)), seen) == ((422, _detail(field)), []), path
        ordinary = large.replace(b"\\u0000", b"\\u00fc")
        assert _send(client, "POST", path, ordinary).status_code == 299 and seen.pop()[2] == ordinary, path
    # mutant: a body read only where its declared length is small -> the large one reaches the probe


def test_real_the_release_probe(real, monkeypatch):
    """The live signal beside storable_text_build: unsigned GET /api/v1/mod-version?x=%00 is 422 on this
    build (on the build before, the route answers 200), in every stage of the read gate: the route is open."""
    client, seen = real
    for word in ("off", "log", "enforce", main.read_gate.UNKNOWN):
        _stage(monkeypatch, word)
        r = client.get("/api/v1/mod-version?x=%00")
        assert (r.status_code, r.json(), seen) == (422, _detail("x"), []), word
    assert client.get("/api/v1/mod-version").status_code == 299 and len(seen) == 1


# ================================================================ 4. exemptions and own bodies, held

def _route(method, template):
    found = [r for r in main.app.routes if isinstance(r, APIRoute) and r.path == template and method in r.methods]
    assert len(found) == 1, (method, template, found)
    return found[0]


def test_every_table_entry_is_a_route_and_names_its_line():
    for method, template, field, why in stx.STX_EXEMPT:
        _route(method, template)
        assert re.search(r"\.py:\d+", why), why
        assert (method, template) not in stx.STX_OWN_BODY, template
    for (method, template), why in stx.STX_OWN_BODY.items():
        _route(method, template)
        assert re.search(r"\.py:\d+", why), why
    for method, template in stx.STX_MENDED:
        _route(method, template)
        assert (method, template) not in stx.STX_OWN_BODY, template
        assert (method, template) not in {(m, t) for m, t, _field, _why in stx.STX_EXEMPT}, template


def test_exempt_ban_reason_is_cleaned_where_the_entry_says():
    assert _source(main.admin_ban).count("reason=_ban_nul_and_lone_surrogates_out(req.reason)") == 1
    assert main._ban_nul_and_lone_surrogates_out("a\x00\ud800b") == "ab"
    assert "_modlog_text(reason)" in _source(main._modlog_write)                   # its records
    assert main._modlog_text("a\x00\ud800") == "a��"
    assert _route("POST", "/api/v1/admin/ban").endpoint is main.admin_ban


def test_exempt_ban_details_and_name_are_cleaned_by_the_model():
    m = main._AdminBanDetailsReq(admin_steam_id="1", target_steam_id="2", details="a\x00\ud800b", name="n\x00")
    assert (m.details, m.name) == ("ab", "n")
    assert _route("POST", "/api/v1/admin/ban/details").endpoint is main.admin_ban_details


def test_exempt_signup_region_is_cleaned_by_signup_region():
    assert tournaments._signup_region("e\x00u\ud800") == "eu"
    assert _source(tournaments.signup).count("region_at_signup=_signup_region(req.region)") == 1


def test_own_body_discard_batch_checks_its_key_and_ids_before_any_bind():
    src = _source(main.pc_discard_batch)
    first_bind = min(i for i in (src.find("await db."), src.find("_pc_verified_actor(")) if i >= 0)
    assert src.index("_PC_BATCH_KEY_RE.fullmatch(key)") < first_bind
    assert src.index("uuid.UUID(raw)") < first_bind
    for bad in ("abcdefgh\x00", "abcdefgh\ud800"):
        assert main._PC_BATCH_KEY_RE.fullmatch(bad) is None
        with pytest.raises(ValueError):
            uuid.UUID("0b7d2f8e-3c4a-4c2a-9b1e-2f3a4b5c6d7" + bad[-1])


def _refusal(fn, body):
    """None, or the (status, field) of the EvidenceRefused that fn raises for body."""
    try:
        fn(body)
    except Exception as ex:
        if type(ex).__name__ == "EvidenceRefused":       # by name: section 7 runs copies of the modules
            return ex.status, ex.field
        raise AssertionError(repr(ex)) from ex
    return None


def _evidence_kinds():
    """(kind, its check of a whole body: the envelope, then the record; a signed body that check accepts)."""
    def whole(mod, envelope, record):
        return lambda body: getattr(mod, record)(getattr(mod, envelope)(body))
    sfx, ckit, cfx, ifx = (seat_evidence_fixtures, card_revision_kit, combat_evidence_fixtures,
                           identity_clock_fixtures)
    return (("seat", whole(seat_evidence, "parse_envelope", "parse_record"), sfx.envelope(sfx.base_record())),
            ("card", whole(card_evidence, "parse_envelope", "parse_record"),
             ckit.envelope(ckit.fixture_record("full_game"))),
            ("combat", whole(combat_evidence, "parse_envelope", "parse_record"), cfx.envelope(cfx.a24_pair()[0])),
            ("clock", whole(identity_clock_evidence, "ice_parse_envelope", "ice_parse_record"),
             ifx.envelope(ifx.base_record())))


def _written_twice(record, value):
    """The record text with its first member written once more before it, holding the JSON text `value`: the parse
    keeps the later one, and a jsonb cast reads both."""
    name = next(iter(json.loads(record)))
    return "{%s:%s,%s" % (json.dumps(name), value, record[1:])


def test_own_body_evidence_refuses_such_text_in_the_envelope_and_inside_the_record():
    """A record travels as a string that is a JSON text itself, so a walk over the envelope sees one string of
    plain letters. Each of the four records is checked for such text in its own escapes, a member that a repeated
    name overwrites included; each text of each envelope is held to a pattern that takes no such character."""
    for kind, check, body in _evidence_kinds():
        assert _refusal(check, body) is None, kind                         # control: the body as it is
        for value, want in (('"x"', None), ('"\\u0000"', (422, "record_json")), ('"\\ud800"', (422, "record_json")),
                            ('{"a":["\\udfff"]}', (422, "record_json")), ('{"\\u0000":1}', (422, "record_json")),
                            ('"\\\\u0000 \\ud83d\\ude00"', None)):
            got = _refusal(check, dict(body, record=_written_twice(body["record"], value)))
            assert got == want, (kind, value, got)
        for name in [k for k, v in body.items() if isinstance(v, str)]:
            for bad in ("\x00", "\ud800"):
                got = _refusal(check, {**body, name: body[name][:-1] + bad})
                assert got is not None and got[0] in (400, 422), (kind, name, bad, got)
    # mutants: record_storable's look, or the call of it in any of the four -> the second value is accepted


def test_own_body_compat_holds_each_text_to_its_pattern():
    body = {"seat_steam_id": SID, "outcome": "finding", "plugins": ["a.b.c"], "sig": "0" * 64}
    assert _refusal(seat_evidence.check_compat, body) is None
    for bad in ("\x00", "\ud800"):
        for name, value in (("seat_steam_id", SID[:-1] + bad), ("outcome", "finding" + bad),
                            ("plugins", ["a.b.c" + bad]), ("sig", "0" * 63 + bad)):
            got = _refusal(seat_evidence.check_compat, {**body, name: value})
            assert got is not None and got[0] in (400, 422), (name, bad, got)


def _census(monkeypatch, cut=None):
    """The card census route (without `cut`, when given) with stand-ins for its admin check and its store:
    call(signature), and what the store was given."""
    stored = []

    async def admin(db, admin_steam_id, action, target, signature):
        if signature != "good":
            raise HTTPException(status_code=403, detail="Bad admin signature")

    async def register(db, doc):
        stored.append(doc)
        return {"status": "registered"}

    class Req:
        async def body(self):
            return b'{"digest":"d","census":{"cards":[["Card","a\\u0000"]]}}'
    monkeypatch.setattr(main, "_require_admin", admin)
    monkeypatch.setattr(main._cev, "register_census", register)
    route = main.admin_register_card_census
    route = _without(route, cut) if cut else route

    def call(signature):
        try:
            return asyncio.run(route(request=Req(), admin_steam_id=SID, hmac_signature=signature, digest="d", db=None))
        except HTTPException as ex:
            return ex.status_code, ex.detail
    return call, stored


def test_own_body_the_card_census_asks_for_the_admin_first_and_stores_no_such_text(monkeypatch):
    call, stored = _census(monkeypatch)
    assert call("other") == (403, "Bad admin signature")
    assert call("good") == (422, "census.cards[0][1] is not storable text") and stored == []
    call, stored = _census(monkeypatch, "_storable_body_or_422(doc); ")
    assert call("good") == {"status": "registered"} and len(stored) == 1      # control: without its check


# ================================================================ 5. the routes' own checks and their order

NO_WORDS = "(the text held no readable character)"


def test_bug_report_cleans_every_text_but_steam_id():
    r = _total(schemas.BugReportRequest, steam_id=SID, display_name="Si\x00d\ud800", mod_version="1.\x00",
               game_version="g\ud800", severity="high\x00", category="ui\ud800",
               description="d\x00e\ud800", repro_steps="r\x00", log_text="l\x00o\ud800g")
    assert (r.display_name, r.mod_version, r.game_version, r.severity, r.category, r.description,
            r.repro_steps, r.log_text) == ("Sid", "1.", "g", "high", "ui", "de", "r", "log")
    assert _total(schemas.BugReportRequest, steam_id="7656\x00", description="d").steam_id == "7656\x00"
    assert _total(schemas.BugReportRequest, steam_id="7656\ud800", description="d").steam_id == "7656\x00"   # stx_held
    # mutant: stx_clean on steam_id too -> the NUL case reads "7656"


def test_bug_report_whose_words_are_all_such_text_is_still_taken():
    """description has a lower bound of one character: cleaned to nothing it would be refused, and the attached
    log with it. A field that was sent empty stays empty, so that bound answers it as before."""
    r = _total(schemas.BugReportRequest, steam_id=SID, description="\x00\ud800", repro_steps="\x00", log_text="log")
    assert (r.description, r.repro_steps, r.log_text) == (NO_WORDS, NO_WORDS, "log")
    assert _total(schemas.BugReportRequest, steam_id=SID, description="d", repro_steps="").repro_steps == ""
    with pytest.raises(ValueError):
        schemas.BugReportRequest(steam_id=SID, description="")


def test_bug_report_cleans_first_then_the_rule_then_the_cut():
    ticket = "Session Ticket: " + "a" * 20 + "\x00" + "b" * 20      # a credential split by a NUL
    r = _total(schemas.BugReportRequest, steam_id=SID, description=ticket, repro_steps=ticket, log_text=ticket)
    for text in (r.description, r.repro_steps, r.log_text):
        assert "a" * 20 + "b" * 20 not in text and "[redacted len=40" in text, text
    full, schemas.BUG_REPORT_LOG_MAX_CHARS = schemas.BUG_REPORT_LOG_MAX_CHARS, 60
    try:
        r = _total(schemas.BugReportRequest, steam_id=SID, description="\x00" * 8001 + "words",
                   display_name="\x00" * 70 + "Sid", log_text="words" + "\x00" * 60)
    finally:
        schemas.BUG_REPORT_LOG_MAX_CHARS = full
    assert (r.description, r.display_name, r.log_text) == ("words", "Sid", "words")
    # mutants: the rule before the clean -> the joined 40 hex digits stand unredacted; the cut before the
    # clean -> nothing in place of "words" and "Sid"


def test_auto_log_cleans_first_then_the_rule_then_the_cut_and_leaves_steam_id():
    r = _total(auto_logs.AutoLogRequest, steam_id="7656\x00", display_name="a\x00", mod_version="\x00" * 40 + "abc",
               game_version="g\ud800", mode="m\ud800", room_name="r\x00",
               opponent_steam_id="o\x00", series_id="s\ud800", log_text="l\x00o\ud800g")
    assert (r.display_name, r.mod_version, r.game_version, r.mode, r.room_name, r.opponent_steam_id,
            r.series_id, r.log_text) == ("a", "abc", "g", "m", "r", "o", "s", "log")
    assert r.steam_id == "7656\x00"
    ticket = "Session Ticket: " + "a" * 20 + "\x00" + "b" * 20
    text = _total(auto_logs.AutoLogRequest, steam_id=SID, log_text=ticket).log_text
    assert "a" * 20 + "b" * 20 not in text and "[redacted len=40" in text, text
    full, auto_logs.BUG_REPORT_LOG_MAX_CHARS = auto_logs.BUG_REPORT_LOG_MAX_CHARS, 60
    try:
        text = _total(auto_logs.AutoLogRequest, steam_id=SID, log_text="words" + "\x00" * 60).log_text
    finally:
        auto_logs.BUG_REPORT_LOG_MAX_CHARS = full
    assert text == "words"
    # mutants: the join at auto_logs.py:1069 removed -> every field keeps its character; the clean of the log
    # removed, or after the rule, or after the cut -> one of the log's three assertions fails


def test_auto_log_refuses_a_claimed_id_that_holds_such_text_before_any_bind(monkeypatch, capsys):
    """The claimed steam_id is compared with the session row's id and never cleaned: a NUL in it fails that
    comparison, and the refusal prints it as its repr. A lone surrogate already fails the model's length bound
    (pydantic refuses such a str), so the route answers its own 422 for the model."""
    class Db:                                            # it answers the token look-up and takes nothing else
        calls = 0

        async def execute(self, stmt, params=None):
            self.calls += 1
            bound = types.SimpleNamespace(first=lambda: {"steam_id": SID})
            return types.SimpleNamespace(mappings=lambda: bound)

    async def session_ok(request, steam_id, db):
        return steam_id == SID

    async def nothing(*a, **k):
        return None
    monkeypatch.setattr(main, "_strict_steam_session_ok", session_ok)
    monkeypatch.setattr(auto_logs, "_end_transaction", nothing)
    for claimed, status, line in (("7656\x00", 401, "session check failed for '7656\\x00'"),
                                  ("7656\ud800", 422, "refused 422: 1 invalid field(s)")):
        async def body(request, cap, raw=json.dumps({"steam_id": claimed, "log_text": "l"}).encode()):
            return raw
        monkeypatch.setattr(auto_logs, "_read_capped_body", body)
        request, db = types.SimpleNamespace(headers={"X-Session-Token": "t"}), Db()
        with pytest.raises(HTTPException) as ex:
            asyncio.run(auto_logs.upload_auto_log(request=request, db=db))
        assert (ex.value.status_code, db.calls) == (status, 1), repr(claimed)
        assert line in capsys.readouterr().out, repr(claimed)


class _Db:
    def __init__(self):
        self.log = []

    async def execute(self, stmt, params=None):
        self.log.append((str(stmt), dict(params or {})))
        raise AssertionError("no statement may run")

    async def commit(self):
        self.log.append(("COMMIT", {}))

    async def rollback(self):
        pass


class _Stop(Exception):
    pass


def _bug_gate(monkeypatch):
    calls = []

    async def gate(db, steam_ids, request=None):
        calls.append(list(steam_ids))
        raise _Stop()
    monkeypatch.setattr(main, "_ban_lock_and_gate", gate)
    return calls


def test_bug_report_refuses_steam_id_before_its_first_bind_and_the_attachment(monkeypatch):
    calls = _bug_gate(monkeypatch)
    hops = []
    monkeypatch.setattr(main._auto_logs, "_hop", lambda *a, **k: hops.append(a))
    for bad in ("7656\x00", "7656\ud800"):
        req = schemas.BugReportRequest(steam_id=bad, description="d", log_text="log")
        db = _Db()
        with pytest.raises(HTTPException) as ex:
            asyncio.run(main.submit_bug_report(req=req, request=None, db=db))
        assert (ex.value.status_code, ex.value.detail) == (422, "steam_id is not storable text")
        assert calls == [] and hops == [] and db.log == [], (calls, hops, db.log)
    req = schemas.BugReportRequest(steam_id=SID, description="d\x00", log_text="l\x00")   # cleaned: goes on
    with pytest.raises(_Stop):
        asyncio.run(main.submit_bug_report(req=req, request=None, db=_Db()))
    assert calls == [[SID]]


def test_bug_report_negative_control_without_its_check_the_id_reaches_the_ban_lock(monkeypatch):
    calls = _bug_gate(monkeypatch)
    route = _without(main.submit_bug_report, '_query_text_or_422(req.steam_id, "steam_id"); ')
    with pytest.raises(_Stop):
        asyncio.run(route(req=schemas.BugReportRequest(steam_id="7656\x00", description="d"), request=None, db=_Db()))
    assert calls == [["7656\x00"]]                  # bound by the lock: the route said 500


class _StreamReq:
    def __init__(self, raw):
        self._raw = raw

    async def stream(self):
        yield self._raw


def _bridge(route, payload):
    return asyncio.run(route(request=_StreamReq(json.dumps(payload).encode()), x_internal_key=KEY))


def _bridge_stubs(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", KEY)

    async def locked():
        return True                                  # answers "locked" right after the replay entry
    monkeypatch.setattr(main, "_chat_lockdown_active", locked)


def test_bridge_refuses_before_its_replay_entry_so_the_retry_is_not_a_duplicate(monkeypatch):
    _bridge_stubs(monkeypatch)
    nid = uuid.uuid4().hex
    for bad in ({"message": "hi\x00"}, {"author_id": "\ud800"}, {"author": ["x", "\x00"]}):
        with pytest.raises(HTTPException) as ex:
            _bridge(main.bridge_stream_chat, {"source": "twitch", "message": "hi", "native_id": nid, **bad})
        assert ex.value.status_code == 422 and ex.value.detail.endswith(" is not storable text"), ex.value.detail
        assert f"twitch|{nid}" not in main._bridge_native_set
    assert _bridge(main.bridge_stream_chat, {"source": "twitch", "message": "hi", "native_id": nid}) == {"status": "locked"}


def test_bridge_negative_control_without_its_check_the_retry_is_lost(monkeypatch):
    _bridge_stubs(monkeypatch)
    route = _without(main.bridge_stream_chat, "_storable_body_or_422(payload); ")
    nid = uuid.uuid4().hex
    assert _bridge(route, {"source": "twitch", "message": "hi\x00", "native_id": nid}) == {"status": "locked"}
    assert _bridge(route, {"source": "twitch", "message": "hi", "native_id": nid}) == {"status": "duplicate"}


class _WS:
    def __init__(self, frames):
        self.frames, self.closed, self.sent = list(frames), [], []
        self.headers = {"x-internal-key": KEY}
        self.state = types.SimpleNamespace()

    async def receive_text(self):
        if self.frames:
            return self.frames.pop(0)
        raise WebSocketDisconnect()

    async def send_text(self, t):
        self.sent.append(t)

    async def accept(self):
        pass

    async def close(self, code=1000, reason=None):
        self.closed.append(code)


class _Mgr:
    count = 0

    async def connect(self, ws):
        pass

    def disconnect(self, ws):
        pass


def _socket_stubs(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    charges = []

    def charge(ws):
        charges.append(len(charges))
        return len(charges) == 1                     # the connect is charged; every frame's read is refused

    async def noop(*a, **k):
        return False
    monkeypatch.setattr(main, "_ws_chat_charge", charge)
    monkeypatch.setattr(main, "chat_manager", _Mgr())
    monkeypatch.setattr(main.read_gate, "count_socket", noop)
    monkeypatch.setattr(main, "_chat_lockdown_active", noop)
    return charges


BAD_FRAMES = (json.dumps({"type": "auth", "steam_id": "7656\x00", "token": "t"}),
              json.dumps({"type": "auth", "steam_id": "7656", "token": "t\ud800"}))
GOOD_FRAME = json.dumps({"type": "auth", "steam_id": SID, "token": "t"})


def test_socket_drops_such_a_frame_stays_open_and_takes_the_next(monkeypatch):
    charges = _socket_stubs(monkeypatch)
    ws = _WS(list(BAD_FRAMES) + [GOOD_FRAME])
    asyncio.run(main.ws_chat(ws))
    assert len(charges) == 2 and ws.closed == [], (charges, ws.closed)   # connect + the good frame only


def test_socket_negative_control_without_the_condition_the_frame_is_read(monkeypatch):
    charges = _socket_stubs(monkeypatch)
    route = _without(main.ws_chat, " or _storable_text.stx_body_holds(raw)")
    asyncio.run(route(_WS(list(BAD_FRAMES) + [GOOD_FRAME])))
    assert len(charges) == 4, charges                # each bad frame reached its charge and its read


# ================================================================ 6. the backstop and the build mark

def _fake(name, module, **attrs):
    return type(name, (Exception,), {"__module__": module, **attrs})


def _wrapped(inner):
    adapted = _fake("Error", "sqlalchemy.dialects.postgresql.asyncpg")("adapted")
    adapted.__cause__ = inner
    return DBAPIError("SELECT 1", {}, adapted)


def test_backstop_key_is_narrow():
    nul = _fake("CharacterNotInRepertoireError", "asyncpg.exceptions", sqlstate="22021")("x")
    enc = _fake("DataError", "asyncpg.exceptions", sqlstate="22000")("invalid input for query argument $1")
    enc.__cause__ = UnicodeEncodeError("utf-8", "\ud800", 0, 1, "surrogates not allowed")
    cast = _fake("UntranslatableCharacterError", "asyncpg.exceptions", sqlstate="22P05")("x")     # a jsonb cast's NUL
    for such in (nul, enc, cast):
        assert stx.stx_backstop_key(_wrapped(such)), repr(such)
    plain = _fake("DataError", "asyncpg.exceptions", sqlstate="22000")("no cause")
    for other in (plain, _fake("DivisionByZeroError", "asyncpg.exceptions", sqlstate="22012")("x"),
                  _fake("InvalidTextRepresentationError", "asyncpg.exceptions", sqlstate="22P02")("x"),
                  _fake("UniqueViolationError", "asyncpg.exceptions", sqlstate="23505")("x"),
                  _fake("Other", "elsewhere", sqlstate="22021")("x")):
        assert not stx.stx_backstop_key(_wrapped(other)), type(other).__name__


def _handler_app(with_handler=True, flags=None):
    app = FastAPI()
    if with_handler:
        app.add_exception_handler(DBAPIError, main._storable_text_refusal_handler)

    async def dep():
        try:
            yield None
        finally:
            if flags is not None:
                flags.append("dependency exited")

    nul = _fake("CharacterNotInRepertoireError", "asyncpg.exceptions", sqlstate="22021")("x")

    @app.get("/nul")
    async def r_nul(_d=Depends(dep)):
        raise _wrapped(nul)

    @app.get("/zero")
    async def r_zero():
        raise _wrapped(_fake("DivisionByZeroError", "asyncpg.exceptions", sqlstate="22012")("x"))

    @app.post("/api/v1/matches")                                # in STX_MENDED
    async def r_match():
        raise _wrapped(nul)
    return TestClient(app, raise_server_exceptions=False)


def test_backstop_answers_422_and_every_other_database_error_as_today():
    c, plain = _handler_app(), _handler_app(with_handler=False)
    assert _said(c.get("/nul")) == (422, {"detail": "a value is not storable text"})
    a, b = c.get("/zero"), plain.get("/zero")
    assert _whole(a) == _whole(b) and _said(a) == (500, "Internal Server Error")
    assert plain.get("/nul").status_code == 500                 # mutant: no handler -> 500
    # mutant: the handler without its key -> /zero answers 422


def test_backstop_leaves_the_report_of_a_finished_game_a_500():
    """The game's client deletes a report that is answered with a 4xx and sends one again that is answered with a
    5xx: on a mended route the driver's refusal stays what it is today."""
    c, plain = _handler_app(), _handler_app(with_handler=False)
    a, b = c.post("/api/v1/matches"), plain.post("/api/v1/matches")
    assert _whole(a) == _whole(b) and _said(a) == (500, "Internal Server Error")
    assert _said(c.get("/nul"))[0] == 422                       # control: the same error on another route
    # mutant: the handler without its STX_MENDED condition -> the report answers 422


def test_backstop_lib_the_yield_dependency_has_exited_before_the_handler(monkeypatch):
    """(lib) FastAPI 0.115 closes a yield dependency (get_db's session.close(), a rollback) as the error
    leaves the endpoint, before an app exception handler runs."""
    flags = []
    real = main._storable_text_refusal_handler

    async def spy(request, exc):
        flags.append("handler")
        return await real(request, exc)
    monkeypatch.setattr(main, "_storable_text_refusal_handler", spy)
    c = _handler_app(flags=flags)
    assert c.get("/nul").status_code == 422 and flags == ["dependency exited", "handler"], flags


def test_backstop_raises_again_outside_an_http_request():
    nul = _fake("CharacterNotInRepertoireError", "asyncpg.exceptions", sqlstate="22021")("x")
    exc = _wrapped(nul)
    ws = types.SimpleNamespace(scope={"type": "websocket"})
    try:
        answer = asyncio.run(main._storable_text_refusal_handler(ws, exc))
    except DBAPIError as raised:
        answer = raised
    assert answer is exc, answer
    # mutant: drop the scope test -> a 422 the websocket drops


def test_the_backstop_is_registered_once():
    assert main.app.exception_handlers.get(DBAPIError) is main._storable_text_refusal_handler


MARK, CONST = "storable_text_build", "_STORABLE_TEXT_BUILD"


class _DownSession:
    async def execute(self, *a, **k):
        raise OSError("storable_text_build: the database is down")

    async def rollback(self):
        pass


def test_both_health_arms_carry_the_build_mark_and_the_schema_requires_it():
    with open(main.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    (health,) = [n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "health_check"]
    (tried,) = [n for n in ast.walk(health) if isinstance(n, ast.Try)]
    connected = [ast.unparse(k.value) for s in tried.body for k in ast.walk(s) if isinstance(k, ast.keyword) and k.arg == MARK]
    degraded = [ast.unparse(k.value) for h in tried.handlers for k in ast.walk(h) if isinstance(k, ast.keyword) and k.arg == MARK]
    assert (connected, degraded) == ([CONST], [CONST])
    (binding,) = [n for n in tree.body if isinstance(n, ast.Assign) and [ast.unparse(t) for t in n.targets] == [CONST]]
    assert ast.unparse(binding.value) == "1"
    field = schemas.HealthResponse.model_fields.get(MARK)
    assert field is not None and field.annotation is int and field.is_required(), field
    answer = asyncio.run(main.health_check(db=_DownSession())).model_dump()
    assert answer["status"] == "degraded" and answer[MARK] == 1


def _module_level_names(source):
    names = set()
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target]):
                names.update(n.id for n in ast.walk(target) if isinstance(n, ast.Name))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
    return names


def _spelled_names(source):
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.alias):
            names.add((node.asname or node.name).split(".")[0])
        elif isinstance(node, ast.arg):
            names.add(node.arg)
    return names


def test_no_other_api_module_spells_a_top_level_name_of_the_module():
    """The route manifest gate folds a bare name into every route of a module that spells it."""
    with open(os.path.join(API_DIR, "storable_text.py"), encoding="utf-8") as fh:
        own = _module_level_names(fh.read())
    assert {"stx_gate", "_stx_json", "STX_EXEMPT", "stx_mended"} <= own, own          # control: the walk sees the module
    clash = {}
    for name in sorted(os.listdir(API_DIR)):
        if name.endswith(".py") and name != "storable_text.py":
            with open(os.path.join(API_DIR, name), encoding="utf-8") as fh:
                hit = own & _spelled_names(fh.read())
            if hit:
                clash[name] = sorted(hit)
    assert clash == {}, clash
    assert _spelled_names("import json\nx = json") & {"json"}           # control: a plain import is found


# ================================================================ 7. each check taken out alone

def _copy_of(monkeypatch, name, cut=(), put=()):
    """The api module `name`, run from its source as a module of its own; the one occurrence of each text of
    `cut` is replaced by the text of `put` in the same place."""
    path = os.path.join(API_DIR, name + ".py")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    for old, new in zip(cut, put, strict=True):
        assert src.count(old) == 1, (name, old, src.count(old))
        src = src.replace(old, new)
    mod = types.ModuleType(name + "_copy")
    mod.__file__ = path
    monkeypatch.setitem(sys.modules, mod.__name__, mod)      # pydantic reads a model's module by its name
    exec(compile(src, "<%s.py, a copy>" % name, "exec"), mod.__dict__)
    return mod


_TEXT_CLEAN = "            sent, v = v, _schema_stx.stx_clean(v)       # NUL characters and lone surrogates out first (ZERO-BYTE-2)\n"
_TEXT_EMPTY = ("            if sent and not v:\n"
               '                v = "(the text held no readable character)"     # an empty description would be refused, log and all\n')
_TEXT_RULE = "            v = _schema_logred.redact_credentials(v)    # the rule, over the text as sent\n"
_LOG_CLEAN = "            v = _schema_stx.stx_clean(v)                # NUL characters and lone surrogates out first (ZERO-BYTE-2)\n"
_LOG_RULE = "            v = _schema_logred.redact_credentials(v)    # the rule, over the log as sent\n"
_LOG_CUT = ("            if len(v) > BUG_REPORT_LOG_MAX_CHARS:\n"
            "                v = v[-BUG_REPORT_LOG_MAX_CHARS:]       # then the tail is kept\n")
_AUTO_CLEAN = "        v = _al_stx.stx_clean(v)  # ZERO-BYTE-2"
_AUTO_RULE = "            v = log_redaction.redact_credentials(v)     # the rule, over the log as sent\n"
_HELD_NUL = '0000"\n    rb"|'
_HELD_AHEAD = r"(?!\\u[dD][c-fC-F])"
_HELD_HIGH = "[89abAB][0-9a-fA-F][0-9a-fA-F]" + _HELD_AHEAD + '"\n    rb"|'
_HELD_BEHIND = r"(?<!\\u[dD][89abAB][0-9a-fA-F][0-9a-fA-F]\\u[dD][c-fC-F])"
_HELD_LOW = '    rb"|[c-fC-F]' + _HELD_BEHIND + "[0-9a-fA-F][0-9a-fA-F]))"
_CUT_BEHIND = r"(?<!\\u[dD][89abAB][0-9a-fA-F][0-9a-fA-F])"
_LOOK_PART = """            if not stx_text_ok(_STX_STRING.decode('"%s"' % part.decode("latin-1"))):\n                return True\n"""

# (the module, the text taken out, the text in its place, the test that fails then); two texts as two pairs
CHECKS = (
    ("storable_text", r' or "\x00" in value', "", test_the_text_rule_is_mains),
    ("storable_text", r'r"[\x00\ud800-\udfff]+"', r'r"[\ud800-\udfff]+"',
     test_clean_takes_out_exactly_the_two_and_held_makes_surrogates_nul),
    ("storable_text", r'_STX_LONE.sub("\x00", value)', '_STX_LONE.sub("", value)',
     test_clean_takes_out_exactly_the_two_and_held_makes_surrogates_nul),
    # the walk
    ("storable_text", "            if isinstance(key, str) and not stx_text_ok(key):\n                return _stx_way(way)\n",
     "", test_field_names_are_the_dotted_way_with_indexes),
    ("storable_text", "(way or key not in exempt)", "key not in exempt", test_an_exempt_way_passes_and_nothing_else_does),
    ("storable_text", "            if way:\n                way.pop()\n", "",
     test_the_walk_is_the_same_as_a_plain_recursive_one),
    ("storable_text", "        return iter(node.items())\n    return enumerate(node) if",
     "        return iter(list(node.items()))\n    return iter([(i, v) for i, v in enumerate(node)]) if",
     test_the_walk_needs_memory_for_the_depth_and_not_for_the_size),
    ("storable_text", 'return way[:STX_FIELD_MAX] or "body"', 'return way or "body"',
     test_the_walk_needs_memory_for_the_depth_and_not_for_the_size),
    # the text as UTF-8
    ("storable_text", "    if isinstance(body, str):\n        return body.encode", "    if isinstance(body, str):\n        return None\n        return body.encode",
     test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", '    if not encoding.startswith("utf-8"):\n', "    if False:\n",
     test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", "        except UnicodeDecodeError:\n", "        except ZeroDivisionError:\n",
     test_a_text_that_is_no_json_raises_nothing_and_is_not_mended_into_one),
    ("storable_text", "        if text.startswith(chr(0xFEFF)):\n", "        if False:\n",
     test_a_text_that_is_no_json_raises_nothing_and_is_not_mended_into_one),
    ("storable_text", r'    return None if b"\xff" in body else body', "    return body",
     test_a_text_that_is_no_json_raises_nothing_and_is_not_mended_into_one),
    # where a slice of it ends
    ("storable_text", r"(?![\x80-\xbf])(?:", "(?:", test_a_slice_ends_where_a_letter_or_an_escape_begins_and_never_inside_a_pair),
    ("storable_text", r"(?<=[^\\]{6})", r"(?<=[^\\]{5})",
     test_a_slice_ends_where_a_letter_or_an_escape_begins_and_never_inside_a_pair),
    ("storable_text", r'(?<=[^\\]{6})"' + '\n    rb"|', '"\n    rb"',
     test_a_slice_ends_where_a_letter_or_an_escape_begins_and_never_inside_a_pair),
    ("storable_text", r"|\\(?!u[dD][c-fC-F])", "", test_a_slice_ends_where_a_letter_or_an_escape_begins_and_never_inside_a_pair),
    ("storable_text", "(?!u[dD][c-fC-F])", "", test_a_slice_ends_where_a_letter_or_an_escape_begins_and_never_inside_a_pair),
    ("storable_text", "|" + _CUT_BEHIND + r"\\", "", test_a_slice_ends_where_a_letter_or_an_escape_begins_and_never_inside_a_pair),
    ("storable_text", _CUT_BEHIND, "", test_a_slice_ends_where_a_letter_or_an_escape_begins_and_never_inside_a_pair),
    # the look
    ("storable_text", r'b"\\u0000" in text or ', "", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", r'b"\\ud" in text or ', "", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", r' or b"\\uD" in text)', ")", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", "(_stx_raw_half(text) or _stx_escape_holds(text))", "_stx_escape_holds(text)",
     test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", "    except UnicodeDecodeError:\n        return True\n", "    except UnicodeDecodeError:\n        return False\n",
     test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", r'.replace(b"\\\\", b"  ")', "", test_the_look_at_the_bytes_answers_as_the_parse_and_the_walk_do),
    ("storable_text", r'.replace(b"\\\\", b"  ")', r'.replace(b"\\\\", b"")',
     test_the_look_at_the_bytes_answers_as_the_parse_and_the_walk_do),
    ("storable_text", r""".replace(b'\\"', b"  ")""", "", test_the_look_at_the_bytes_answers_as_the_parse_and_the_walk_do),
    ("storable_text", r""".replace(b'\\"', b"  ")""", r""".replace(b'\\"', b"")""",
     test_the_look_at_the_bytes_answers_as_the_parse_and_the_walk_do),
    ("storable_text", """.replace(b'"', b" ")""", "", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", "_stx_json.JSONDecoder(strict=False)", "_stx_json.JSONDecoder()",
     test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", _LOOK_PART, _LOOK_PART.replace("if not", "return not").replace(":\n                return True\n", "\n"),
     test_the_look_at_the_bytes_answers_as_the_parse_and_the_walk_do),
    ("storable_text", "    except ValueError:\n", "    except ZeroDivisionError:\n",
     test_a_text_that_is_no_json_raises_nothing_and_is_not_mended_into_one),
    ("storable_text", r'b"\x00" not in text and ', "",
     test_a_text_that_is_no_json_raises_nothing_and_is_not_mended_into_one),
    ("storable_text", '    text = _stx_utf8(body)\n    return text is not None and b"\\x00" not in text and (_stx_raw_half(text) or _stx_escape_holds(text))\n',
     "    return stx_first_unstorable(_stx_json.loads(body)) is not None\n",
     test_the_look_and_the_mending_need_memory_for_copies_of_the_text_and_for_no_member),
    ("storable_text", '        for part in _stx_slices(text):\n            part.decode("utf-8")\n',
     '        for part in (text,):\n            part.decode("utf-8")\n',
     test_the_look_and_the_mending_need_memory_for_copies_of_the_text_and_for_no_member),
    ("storable_text", "        for part in _stx_slices(text):\n" + _LOOK_PART, "        for part in (text,):\n" + _LOOK_PART,
     test_the_look_and_the_mending_need_memory_for_copies_of_the_text_and_for_no_member),
    # the mending
    ("storable_text", _HELD_NUL, "", test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", _HELD_HIGH, "", test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", _HELD_LOW, '    rb"))', test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", r'    rb"|\xed[\xa0-\xbf][\x80-\xbf]")', '    rb"")',
     test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", _HELD_AHEAD, "", test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", _HELD_BEHIND, "", test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", r'text.replace(b"\\\\", b"\xff\xff")', "text",
     test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", r'_STX_HELD.sub(b"\xef\xbf\xbd", ', '_STX_HELD.sub(b"", ',
     test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", r'_STX_HELD.sub(b"\xef\xbf\xbd", ', r'_STX_HELD.sub(rb"\\ufffd", ',
     test_a_text_that_is_no_json_raises_nothing_and_is_not_mended_into_one),
    ("storable_text", "part) for part in _stx_slices(text)])", "part) for part in (text,)])",
     test_the_look_and_the_mending_need_memory_for_copies_of_the_text_and_for_no_member),
    ("storable_text", r'.replace(b"\xff\xff", b"\\\\")', "",
     test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", r' or not (b"\x00" in text or _stx_raw_half(text) or _stx_escape_holds(text)):', ":",
     test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", r'(b"\x00" in text or _stx_raw_half(text) or ', r'(b"\x00" in text or ',
     test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", r'(b"\x00" in text or _stx_raw_half(text) or _stx_escape_holds(text))', r'(b"\x00" in text or _stx_raw_half(text))',
     test_a_mended_body_parses_to_the_same_value_with_each_such_character_replaced),
    ("storable_text", r'(b"\x00" in text or ', "(",
     test_small_a_report_as_the_games_client_writes_it_goes_on_with_its_raw_nul_replaced),
    ("storable_text", r'.replace(b"\x00", b"\xef\xbf\xbd")', "",
     test_small_a_report_as_the_games_client_writes_it_goes_on_with_its_raw_nul_replaced),
    # the edge
    ("storable_text", "    if any(getattr(d,", "    if not any(getattr(d,",
     test_small_the_read_gate_of_a_get_route_answers_first),
    ("storable_text", '        request.scope["route"] = route ', "        pass ",
     test_small_the_read_gate_of_a_get_route_answers_first),
    ("storable_text", '        if getattr(request.state, "read_gate_no_store", False):\n', "        if False:\n",
     test_small_the_read_gate_of_a_get_route_answers_first),
    ("storable_text", "    try:\n        doc = _stx_json.loads(body)\n",
     '    if len(body) > 64 * 1024:\n        return _stx_answer(422, stx_detail("body"))\n    try:\n        doc = _stx_json.loads(body)\n',
     test_small_a_body_that_json_refuses_keeps_todays_answer),
    ("storable_text", "    if len(body) > STX_NAME_MAX:\n", "    if False:\n",
     test_small_a_large_body_is_refused_as_a_whole_and_nothing_walks_it),
    ("storable_text", "    if not stx_body_holds(body):\n        return None\n", "",
     test_small_a_large_body_is_refused_as_a_whole_and_nothing_walks_it),
    ("storable_text", '    if not stx_text_ok(request.scope.get("path", "")):\n        return "path"\n', "",
     test_small_the_path_is_refused_and_the_transport_carries_the_nul),
    ("storable_text", r'if b"%00" in raw_query or b"\x00" in raw_query:', r'if b"\x00" in raw_query:',
     test_small_the_query_is_refused_by_name_and_cannot_hold_a_surrogate),
    ("storable_text", '            if not stx_text_ok(name):\n                return "query"\n',
     "", test_small_the_query_is_refused_by_name_and_cannot_hold_a_surrogate),
    ("storable_text", "{field[:STX_FIELD_MAX]}", "{field}",
     test_small_the_query_is_refused_by_name_and_cannot_hold_a_surrogate),
    ("storable_text", 'request.method in ("GET", "HEAD") or ', "", test_small_a_body_that_no_route_takes_keeps_todays_answer),
    ("storable_text", "    route = _stx_route(request.scope)\n", "    await request.body()\n    route = _stx_route(request.scope)\n",
     test_small_a_request_whose_body_nothing_reads_is_answered_while_its_upload_is_outstanding),
    ("storable_text", 'if getattr(route, "body_field", None) is None:', "if route is None:",
     test_small_a_request_whose_body_nothing_reads_is_answered_while_its_upload_is_outstanding),
    ("storable_text", ('if methods and scope.get("method") not in methods:', "if match == _stx_Match.FULL:"),
     ("if False:", "if match != _stx_Match.NONE:"),
     test_small_a_json_body_is_refused_naming_the_leaf_before_the_route),
    ("storable_text", 'if methods and scope.get("method") not in methods:', 'if methods and scope.get("method") in methods:',
     test_small_a_json_body_is_refused_naming_the_leaf_before_the_route),
    ("storable_text", "    if key in STX_OWN_BODY:\n", "    if False:\n",
     test_small_an_own_body_route_is_not_read_but_its_query_is),
    ("storable_text", "    if key in STX_MENDED:\n", "    if False:\n",
     test_small_the_report_of_a_finished_game_goes_on_with_such_text_replaced),
    ("storable_text", "        request._body = stx_mended(body)", "        stx_mended(body)",
     test_small_the_report_of_a_finished_game_goes_on_with_such_text_replaced),
    ("storable_text", ", _STX_EXEMPT_INDEX.get(key, frozenset())", "",
     test_small_an_exempt_field_passes_and_its_siblings_do_not),
    ("storable_text", "    if not content_type:\n        return True\n", "    if not content_type:\n        return False\n",
     test_small_lib_what_fastapi_parses_as_json_is_what_the_edge_reads),
    ("storable_text", ' or minor.endswith("+json")', "", test_small_lib_what_fastapi_parses_as_json_is_what_the_edge_reads),
    ("storable_text", 'message.get_content_maintype() == "application" and ', "",
     test_small_lib_what_fastapi_parses_as_json_is_what_the_edge_reads),
    ("storable_text", "    message = _stx_Message()\n", '    if content_type.lower().endswith("+json"):\n        return True\n    message = _stx_Message()\n',
     test_small_lib_what_fastapi_parses_as_json_is_what_the_edge_reads),
    ("storable_text", "body = await request.body()", 'body = b"".join([c async for c in request.stream()])',
     test_small_ordinary_text_answers_as_without_the_edge_and_the_body_is_unchanged),
    ("storable_text", "    except (ValueError, RecursionError):\n", "    except ZeroDivisionError:\n",
     test_small_a_body_that_json_refuses_keeps_todays_answer),
    ("storable_text", "    except _stx_ClientDisconnect:\n", "    except ZeroDivisionError:\n",
     test_small_a_client_that_goes_away_mid_body_gets_fastapis_own_400),
    # the backstop's key
    ("storable_text", 'getattr(link, "sqlstate", None) in ("22021", "22P05")', 'getattr(link, "sqlstate", None) is not None',
     test_backstop_key_is_narrow),
    ("storable_text", '("22021", "22P05")', '("22021",)', test_backstop_key_is_narrow),
    ("storable_text", 'if type(link).__module__.split(".")[0] == "asyncpg":', "if True:", test_backstop_key_is_narrow),
    ("storable_text", "            if isinstance(link.__cause__, UnicodeEncodeError):\n                return True\n", "",
     test_backstop_key_is_narrow),
    # the two models that clean
    ("schemas", _TEXT_CLEAN, "            sent = v\n", test_bug_report_cleans_every_text_but_steam_id),
    ("schemas", _TEXT_CLEAN + _TEXT_EMPTY + _TEXT_RULE, _TEXT_RULE + _TEXT_CLEAN + _TEXT_EMPTY,
     test_bug_report_cleans_first_then_the_rule_then_the_cut),
    ("schemas", _TEXT_EMPTY, "", test_bug_report_whose_words_are_all_such_text_is_still_taken),
    ("schemas", "            if sent and not v:\n", "            if not v:\n",
     test_bug_report_whose_words_are_all_such_text_is_still_taken),
    ("schemas", _LOG_CLEAN, "", test_bug_report_cleans_every_text_but_steam_id),
    ("schemas", _LOG_CLEAN + _LOG_RULE, _LOG_RULE + _LOG_CLEAN, test_bug_report_cleans_first_then_the_rule_then_the_cut),
    ("schemas", _LOG_CLEAN + _LOG_RULE + _LOG_CUT, _LOG_CUT + _LOG_CLEAN + _LOG_RULE,
     test_bug_report_cleans_first_then_the_rule_then_the_cut),
    ("schemas", '_schema_stx.stx_held(v) if info.field_name == "steam_id" else _schema_stx.stx_clean(v)',
     "_schema_stx.stx_clean(v)", test_bug_report_cleans_every_text_but_steam_id),
    ("auto_logs", 'v = v if info.field_name == "steam_id" else _al_stx.stx_clean(v); ', "",
     test_auto_log_cleans_first_then_the_rule_then_the_cut_and_leaves_steam_id),
    ("auto_logs", _AUTO_CLEAN, "        # ZERO-BYTE-2",
     test_auto_log_cleans_first_then_the_rule_then_the_cut_and_leaves_steam_id),
    ("auto_logs", (_AUTO_CLEAN, _AUTO_RULE), ("        # ZERO-BYTE-2", _AUTO_RULE + "            v = _al_stx.stx_clean(v)\n"),
     test_auto_log_cleans_first_then_the_rule_then_the_cut_and_leaves_steam_id),
    ("auto_logs", _AUTO_CLEAN, "        v = _al_stx.stx_clean(v[-BUG_REPORT_LOG_MAX_CHARS:])  # ZERO-BYTE-2",
     test_auto_log_cleans_first_then_the_rule_then_the_cut_and_leaves_steam_id),
    # the record inside an evidence envelope
    ("seat_evidence", "    if _sev_stx.stx_body_holds(record_text):\n", "    if False:\n",
     test_own_body_evidence_refuses_such_text_in_the_envelope_and_inside_the_record),
    ("seat_evidence", '    record_storable(env["record_text"])\n', "",
     test_own_body_evidence_refuses_such_text_in_the_envelope_and_inside_the_record),
    ("card_evidence", '    se.record_storable(env["record_text"])\n', "",
     test_own_body_evidence_refuses_such_text_in_the_envelope_and_inside_the_record),
    ("combat_evidence", '    _sev.record_storable(env["record_text"])\n', "",
     test_own_body_evidence_refuses_such_text_in_the_envelope_and_inside_the_record),
    ("identity_clock_evidence", '    se.record_storable(env["record_text"])\n', "",
     test_own_body_evidence_refuses_such_text_in_the_envelope_and_inside_the_record),
)


@pytest.mark.parametrize("name, cut, put, caught_by", CHECKS,
                         ids=["%02d-%s" % (i, c[3].__name__[5:45]) for i, c in enumerate(CHECKS)])
def test_each_check_taken_out_alone_is_caught(monkeypatch, name, cut, put, caught_by):
    """The test beside a check passes on a copy of its module and fails on the copy without that check, by an
    assertion of its own: any other exception is an error here too."""
    here, handle = sys.modules[__name__], {"storable_text": "stx"}.get(name, name)
    cut, put = ((cut,), (put,)) if isinstance(cut, str) else (cut, put)
    monkeypatch.setattr(here, handle, _copy_of(monkeypatch, name))
    caught_by()
    monkeypatch.setattr(here, handle, _copy_of(monkeypatch, name, cut, put))
    with pytest.raises(AssertionError):
        caught_by()


def test_the_backstop_handler_without_one_of_its_conditions_is_caught(monkeypatch):
    real_handler = main._storable_text_refusal_handler
    for cut, caught_by in (("\n            or not _storable_text.stx_backstop_key(exc)",
                            test_backstop_answers_422_and_every_other_database_error_as_today),
                           ("\n            or _storable_text.stx_is_mended(request.scope)",
                            test_backstop_leaves_the_report_of_a_finished_game_a_500),
                           ('request.scope.get("type") != "http"\n            or ',
                            test_backstop_raises_again_outside_an_http_request)):
        monkeypatch.setattr(main, "_storable_text_refusal_handler", _without(real_handler, cut))
        with pytest.raises(AssertionError):
            caught_by()


_EDGE = "return await _storable_text.stx_gate(request, call_next)"
_PLAIN = "return await call_next(request)"
_NOT_COUNTED = '    if (not path.startswith("/api/v1/")) or path in _RATE_LIMIT_BYPASS:\n        '


@pytest.mark.parametrize("line, before, path", (
    (_EDGE + "   # authorized bot", _PLAIN + "   # authorized bot", "/api/v1/internal/zz"),
    (_NOT_COUNTED + _EDGE, _NOT_COUNTED + _PLAIN, "/api/v1/mod-version"),
    ("    " + _EDGE + "  # ZERO-BYTE-2", "    " + _PLAIN + "  # ZERO-BYTE-2", "/api/v1/leaderboard"),
), ids=["internal", "not-counted", "counted"])
def test_each_way_on_from_the_gate_carries_the_check(real, monkeypatch, line, before, path):
    """rate_limit_gate has three ways on. Each request here takes one of them: refused as the gate stands, and
    it reaches the probe when that one line is as it was before."""
    client, seen = real
    r = _send(client, "GET", path + "?x=%00")
    assert (r.status_code, r.json(), seen) == (422, _detail("x"), []), r.text
    src = _source(main.rate_limit_gate)
    assert src.count(line) == 1, (line, src.count(line))
    ns = dict(vars(main))
    exec(compile(src.replace(line, before), "<rate_limit_gate, one line as before>", "exec"), ns)
    stack = [Middleware(m.cls, dispatch=ns["rate_limit_gate"])
             if m.kwargs.get("dispatch") is main.rate_limit_gate else m for m in main.app.user_middleware]
    assert sum(a is not b for a, b in zip(stack, main.app.user_middleware)) == 1
    monkeypatch.setattr(main.app, "user_middleware", stack)
    monkeypatch.setattr(main.app, "middleware_stack", None)
    assert _send(client, "GET", path + "?x=%00").status_code == 299 and len(seen) == 1


# ================================================================ 8. live halves

def _pg_url():
    return DSN if "+asyncpg" in DSN else DSN.replace("postgresql://", "postgresql+asyncpg://", 1)


@live
def test_live_the_driver_refusals_are_keyed_and_class_22_faults_are_not():
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    async def run():
        eng = create_async_engine(_pg_url())
        try:
            for value in ("\x00", "a\x00", "\ud800"):
                async with eng.connect() as c:
                    with pytest.raises(DBAPIError) as ex:
                        await c.execute(text("SELECT CAST(:v AS text)"), {"v": value})
                    assert stx.stx_backstop_key(ex.value), repr(ex.value)
                    links, link = [], ex.value
                    while link is not None:
                        links.append(link)
                        link = getattr(link, "orig", None) or link.__cause__
                    if "\x00" in value:     # (lib) the server's 22021 on an asyncpg error
                        assert any(getattr(x, "sqlstate", None) == "22021" and type(x).__module__.startswith("asyncpg") for x in links)
                    else:                   # (lib) asyncpg's DataError caused by the encoder
                        assert any(isinstance(x, UnicodeEncodeError) for x in links)
            # (lib) a jsonb cast refuses an escaped NUL as 22P05, which is keyed; an escaped lone surrogate as
            # 22P02, the state of every malformed JSON text, which is not
            for sql, value, state, keyed in (
                    ("SELECT 1/0", None, "22012", False), ("SELECT CAST(:v AS int)", "x", None, False),
                    ("SELECT CAST(:v AS jsonb)", '"\\u0000"', "22P05", True),
                    ("SELECT CAST(:v AS jsonb)", '"\\ud800"', "22P02", False),
                    ("SELECT CAST(:v AS jsonb)", '{"a":"\\u0000","a":1}', "22P05", True)):     # an overwritten value too
                async with eng.connect() as c:
                    with pytest.raises(DBAPIError) as ex:
                        await c.execute(text(sql), {} if value is None else {"v": value})
                    assert stx.stx_backstop_key(ex.value) is keyed, (sql, value, repr(ex.value))
                    if state:
                        assert getattr(ex.value.orig, "sqlstate", None) == state, (sql, value, repr(ex.value))
        finally:
            await eng.dispose()
    asyncio.run(run())


async def _binds(values):
    """Each value bound as text on PostgreSQL: the values read back, or the exception of the first that fails."""
    import asyncpg
    conn = await asyncpg.connect(DSN.replace("+asyncpg", ""))
    try:
        return [await conn.fetchval("SELECT CAST($1 AS text)", v) for v in values]
    finally:
        await conn.close()


@live
def test_live_own_body_auto_log_cleaned_texts_bind_and_read_back():
    r = auto_logs.AutoLogRequest(steam_id=SID, display_name="a\x00", mode="m\ud800", room_name="r\x00")
    vals = [r.display_name, r.mode, r.room_name, auto_logs._context_block(r)]
    assert asyncio.run(_binds(vals)) == vals and not any("\x00" in v for v in vals)


@live
def test_live_own_body_bridge_what_its_walk_refuses_fails_a_text_bind():
    payload = {"source": "twitch", "message": "hi\x00"}
    assert stx.stx_first_unstorable(payload) == "message"
    with pytest.raises(Exception):
        asyncio.run(_binds([payload["message"]]))
    assert asyncio.run(_binds(["hi"])) == ["hi"]                     # control


@live
def test_live_own_body_discard_batch_what_its_checks_admit_binds():
    key, pid = "abcdefgh-1234", str(uuid.uuid4())
    assert main._PC_BATCH_KEY_RE.fullmatch(key) and str(uuid.UUID(pid)) == pid
    assert asyncio.run(_binds([key, pid])) == [key, pid]
    with pytest.raises(Exception):
        asyncio.run(_binds(["abcdefgh\x00"]))                         # what the pattern refuses first


try:                                                                 # the ban-sweep case schema (neighbour form)
    import test_ban_sweep_live as L  # noqa: E402
    from test_ban_sweep_live import case, soft  # noqa: E402,F401  (fixtures)
except Exception:                                                    # pragma: no cover - no live harness here
    L = None


@pytest.mark.skipif(L is None, reason="the ban-sweep live harness is not importable")
def test_live_own_body_bug_report_cleaned_is_stored_and_reads_back(case, soft, monkeypatch):
    """The form of test_ban_sweep_interleave_pg.py:150-165: the report is filed through the route on a case
    schema, and its row reads back without the characters."""
    from sqlalchemy import text

    async def body(sm):
        sid = L._sid()
        async with sm() as db:
            await L._player(db, sid)
            await db.commit()
        req = schemas.BugReportRequest(steam_id=sid, display_name="Si\x00d", description="d\x00e\ud800",
                                       repro_steps="r\ud800s", mod_version="1.\x00")
        async with sm() as db:
            out = await L._call(main.submit_bug_report, req=req, request=L._req("/api/v1/bug-reports"), db=db)
        async with sm() as db:
            row = (await db.execute(text(
                "SELECT display_name, description, repro_steps, mod_version FROM bug_reports WHERE steam_id = :s"),
                {"s": sid})).one()
        return out, tuple(row)
    out, row = L._with_sm(case, body, "soft")
    assert row == ("Sid", "de", "rs", "1."), (out, row)
