"""ZERO-BYTE-2: one check at the server's edge for text no PostgreSQL text bind can carry.

A NUL character or a lone surrogate in the decoded path, in a query name or value, or in a string of a JSON
body is refused 422 "<field> is not storable text" by storable_text.stx_gate, which main.rate_limit_gate calls
in place of call_next. What this file shows, in order:
  1. the pure parts: the text rule, the cleaning, the field names, and the look at a body's bytes (it answers as
     json.loads and a walk do);
  2. the edge on a small app of its own, against the same app without it (ordinary text of every language,
     emoji included, answers exactly as without the edge; the body reaches the route unchanged), and the
     library facts the design rests on, each marked (lib);
  3. the edge on the real app's route list, with a probe as the innermost layer so no route code runs: every
     route refuses such a path, query and body before the probe, and passes ordinary text to it; the key gate
     and the rate gate answer first; the release probe;
  4. each exemption held against its cleaning line, and each STX_OWN_BODY entry against its own check;
  5. the routes' own checks and their order: the bug report and the automatic log clean (clean, then the
     credential rule, then the cut) and refuse steam_id alone; the chat bridge refuses before its replay
     entry; the chat socket drops such a frame and goes on;
  6. the backstop handler (narrow key, http only) and the build mark;
  7. each check taken out alone: the test that a comment names as its catcher fails, and the same copy of the
     module without the change passes it; each of the gate's three ways on carries the check;
  8. live halves (A1_TEST_PG_DSN; the stored report on the ban-sweep case schema, LADDER_TEST_PG_DSN).
Negative controls rebuild a function from main.py's source without its check (_without), the form of
test_zero_byte_query_text.py."""
import ast
import asyncio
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
from pydantic import BaseModel, Field, ValidationError  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402
from starlette.middleware import Middleware  # noqa: E402
from starlette.requests import ClientDisconnect  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

import auto_logs  # noqa: E402
import main  # noqa: E402
import schemas  # noqa: E402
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
        assert stx.stx_body_holds(body) is True, body
    assert stx.stx_body_holds("[\"\\u0000\"]") is True          # a str, as the chat socket has it


def test_the_look_at_the_bytes_answers_as_the_parse_and_the_walk_do():
    """Nothing stands behind the look, so it has to be right both ways. Held against json.loads and a plain walk:
    ordinary text raw and escaped, the cases where an escaped backslash, an escaped quote or a neighbour decides,
    and 20,000 texts put together at random from such pieces."""
    for good in ORDINARY:
        raw = json.dumps({"k": good, good or "n": 1}, ensure_ascii=False).encode("utf-8")
        assert stx.stx_body_holds(raw) is False, repr(good)      # Korean holds ED 80..9F: no surrogate form
        assert stx.stx_body_holds(json.dumps({"k": good, good or "n": 1})) is False, repr(good)   # an emoji as a pair
        assert stx.stx_body_holds(json.dumps({"k": good}).encode("utf-16")) is False, repr(good)
    for text, want in ((b'["\\\\u0000"]', False), (b'["\\\\\\u0000"]', True),              # \\u0000 and \\ \u0000
                       (b'["\\\\ud83d"]', False), (b'["\\\\ud83d\\ude00"]', True),
                       (b'["\\ud83d\\\\\\ude00"]', True),                                  # a backslash between the halves
                       (b'["\\ud83d\\ud83d\\ude00"]', True), (b'["\\ud83d\\ude00\\ude00"]', True),
                       (b'["\\ud83d\\ude00\\uD83D\\uDE00"]', False), (b'["\\ude00\\ud83d"]', True),
                       (b'["\\ud7ff\\ue000"]', False), (b'["\\u000000"]', True),
                       (b'["\\"\\u0000"]', True), (b'["\\\\","\\u0000"]', True), (b'["\\\\\\"\\\\u0000"]', False),
                       (b'["\\ud83d","\\ude00"]', True)):                                  # halves in two strings
        assert _plain_holds(json.loads(text)) is want, text
        assert stx.stx_body_holds(text) is want, text
    pieces = (b"\\ud83d", b"\\uD83D", b"\\ude00", b"\\uDE00", b"\\ud83d\\ude00", b"\\\\", b'\\"', b"\\n", b"\\/",
              b"\\u0000", b"\\u0001", b"\\u005c", b"\\ud7ff", b"\\ue000", b"u0000", b"ud83d", b"d800", b"a", b" ",
              "é".encode(), "한".encode(), "😀".encode(), b"\xed\xa0\xbd", b"\xed\xb8\x80")
    rng, count = random.Random(1215), {True: 0, False: 0}
    for _ in range(20_000):
        text = b'["' + b"".join(rng.choice(pieces) for _ in range(rng.randint(1, 7))) + b'",1]'
        want = _plain_holds(json.loads(text))
        assert stx.stx_body_holds(text) is want, text
        count[want] += 1
    assert min(count.values()) > 2_000, count


def test_the_look_at_the_bytes_leaves_a_text_that_is_no_json_to_the_route():
    """A text json.loads cannot read (a raw NUL, an escape that is none, bytes that are no text) holds nothing for
    the edge: the route answers it as today."""
    for text in (b'["\x00"]', b'{"k":"a"}\x00', '["\x00"]'.encode("utf-16"), b'["\\ud83"]', b'["\\u0000\\x"]',
                 '["x"]'.encode("utf-16-le") + b"\x00", b'["\\u0000\xff"]'):
        with pytest.raises(ValueError):
            json.loads(text)
        assert stx.stx_body_holds(text) is False, text


# ================================================================ 2. the edge on a small app

class _M(BaseModel):
    name: str = Field("", max_length=64)
    data: dict = {}


def _small(ceiling=1 << 20, gated=True):
    app = FastAPI()
    seen = []
    if gated:
        @app.middleware("http")
        async def edge(request, call_next):
            return await stx.stx_gate(request, call_next, ceiling)

    @app.post("/raw")
    async def raw(request: Request):
        body = await request.body()
        seen.append(body)
        return {"sha": hashlib.sha256(body).hexdigest(), "n": len(body)}

    @app.post("/model")
    async def model(m: _M):
        seen.append(m)
        return {"name": m.name, "data": m.data}

    @app.get("/p/{x}")
    async def p(x: str, q: str = ""):
        seen.append((x, q))
        return {"x": x, "q": q}

    @app.post("/api/v1/admin/ban")
    async def ban(body: dict):
        seen.append(body)
        return {"ok": True}

    @app.post("/api/v1/bug-reports")
    async def bug(request: Request):
        body = await request.body()
        seen.append(body)
        return {"n": len(body)}
    return TestClient(app, raise_server_exceptions=False), seen


def test_small_the_path_is_refused_and_the_transport_carries_the_nul():
    c, seen = _small()
    r = c.get("/p/a%00b")
    assert (r.status_code, r.json(), seen) == (422, _detail("path"), [])
    c, seen = _small(gated=False)                       # control (lib): %00 reaches the route as a NUL
    assert c.get("/p/a%00b").json()["x"] == "a\x00b"
    # mutant: drop the path check in stx_refusal -> 200 here


def test_small_the_query_is_refused_by_name_and_cannot_hold_a_surrogate():
    c, seen = _small()
    assert c.get("/p/a?q=x%00").json() == _detail("q")
    assert c.get("/p/a?x%00=1").json() == _detail("query")
    assert c.get("/p/a?" + "k" * 300 + "=%00").json() == _detail("k" * stx.STX_FIELD_MAX)    # a name is cut
    assert seen == []
    # (lib) Starlette decodes percent escapes as UTF-8 with replacement: a surrogate's UTF-8 form comes out
    # as replacement characters, so no lone surrogate can come out of a query (the reason the edge reads a
    # query only when its raw string holds %00 or a NUL byte).
    c, seen = _small(gated=False)
    assert c.get("/p/a?q=%ED%A0%80").json()["q"] == "���"
    c, seen = _small()
    assert c.get("/p/a?q=%ED%A0%80").status_code == 200
    # mutant: drop the raw-query test's b"%00" literal -> the first two assertions answer 200


def test_small_a_json_body_is_refused_naming_the_leaf_before_the_route():
    c, seen = _small()
    for body, field in ((b'{"name":"a\\u0000"}', "name"),
                        (b'{"data":{"keys":[1,2,3,{"msgctxt":"\\ud800"}]}}', "data.keys[3].msgctxt"),
                        (b'{"name":"\xed\xa0\x80"}', "name"),
                        ('{"name":"\\u0000"}'.encode("utf-16"), "name")):
        r = c.post("/model", content=body, headers=JSON)
        assert (r.status_code, r.json()) == (422, _detail(field)), body
    assert seen == []


def test_small_lib_a_bounded_field_with_a_surrogate_is_a_500_without_the_edge():
    """(lib) pydantic refuses a lone surrogate in a bounded str as string_unicode and FastAPI's 422 echoes
    the input, which cannot be written out (main.py:90655-90658): the edge's own 422 replaces that 500."""
    c, _ = _small(gated=False)
    assert c.post("/model", content=b'{"name":"\\ud800"}', headers=JSON).status_code == 500
    c, _ = _small()
    assert c.post("/model", content=b'{"name":"\\ud800"}', headers=JSON).json() == _detail("name")


def test_small_lib_what_fastapi_parses_as_json_is_what_the_edge_reads():
    """(lib) FastAPI 0.115 parses a body with no Content-Type, and application/*+json, as JSON."""
    c, _ = _small(gated=False)
    assert c.post("/model", content=b'{"name":"x"}').json()["name"] == "x"
    c, seen = _small()
    assert c.post("/model", content=b'{"name":"\\u0000"}').json() == _detail("name")
    r = c.post("/model", content=b'{"name":"\\u0000"}', headers={"Content-Type": "application/vnd.x+json"})
    assert r.json() == _detail("name")
    r = c.post("/raw", content=b'"\\u0000"', headers={"Content-Type": "text/plain"})   # not JSON: untouched
    assert r.status_code == 200 and seen == [b'"\\u0000"']


def test_small_ordinary_text_answers_as_without_the_edge_and_the_body_is_unchanged():
    gated, seen_g = _small()
    plain, seen_p = _small(gated=False)
    bodies = [json.dumps({"name": g[:60], "data": {g or "k": [g, {"v": g}]}}, ensure_ascii=False).encode()
              for g in ORDINARY]
    bodies.append(b'{"name":"\\ud83d\\ude00","data":{"k":"\\u00e9"}}')      # escapes: an emoji as a pair
    for body in bodies:
        for path in ("/raw", "/model"):
            a = gated.post(path, content=body, headers=JSON)
            b = plain.post(path, content=body, headers=JSON)
            assert (a.status_code, a.content) == (b.status_code, b.content), (path, body)
    for g in ORDINARY:
        a, b = gated.get("/p/x", params={"q": g}), plain.get("/p/x", params={"q": g})
        assert (a.status_code, a.content) == (b.status_code, b.content), repr(g)
    raws_g = [s for s in seen_g if isinstance(s, bytes)]
    assert raws_g == [s for s in seen_p if isinstance(s, bytes)] and raws_g   # (lib) body() is handed on
    # mutant: stx_refusal reading request.stream() instead of request.body() -> the route reads b"" here


def test_small_a_body_that_json_refuses_keeps_todays_answer():
    """The parse that would name the field fails on it, so the route answers it: the 422 or the 400 of today."""
    gated, seen_g = _small()
    plain, seen_p = _small(gated=False)
    broken = [b'{"name":"\\u0000"', b'["\\ud83d" 1]', b'{"name":"\x00"}', b'{"name":"\\u0000\xff"}']
    deep = b'{"data":{"k":' + b"[" * 30_000 + b'"\\u0000"' + b"]" * 30_000 + b"}}"
    try:
        json.loads(deep)
    except RecursionError:
        broken.append(deep)
    for body in broken:
        assert len(body) < stx.STX_NAME_MAX
        a, b = (c.post("/model", content=body, headers=JSON) for c in (gated, plain))
        assert (a.status_code, a.content) == (b.status_code, b.content) and a.status_code in (400, 422), body[:40]
    assert seen_g == [] and seen_p == []
    # mutant: the naming parse without its except -> a 500 for a text that is no JSON


def test_small_a_body_past_the_ceiling_or_without_a_length_is_not_read():
    c, seen = _small(ceiling=32)
    body = b'{"name":"\\u0000","pad":"' + b"x" * 64 + b'"}'
    assert c.post("/raw", content=body, headers=JSON).json()["n"] == len(body)
    c, seen = _small()
    r = c.post("/raw", content=iter([b'{"name":"\\u0000"}']), headers=JSON)   # chunked: no Content-Length
    assert r.status_code == 200 and seen == [b'{"name":"\\u0000"}']


def test_small_a_large_body_is_refused_as_a_whole_and_nothing_walks_it():
    """Past STX_NAME_MAX bytes the refusal names the body alone: nothing makes its members or walks them, on the
    one event loop that serves everyone. Nothing does for a body that holds no such text, whatever its size."""
    c, seen = _small()
    named = b'{"pad":"' + b"x" * 1000 + b'","name":"\\u0000"}'
    assert c.post("/model", content=named, headers=JSON).json() == _detail("name")
    pad = b'"' + b"x" * stx.STX_NAME_MAX + b'"'

    def one_string(text, strict=True):
        if strict:
            raise AssertionError("parsed")
        got = json.loads(text, strict=False)
        assert isinstance(got, str)                      # the look: the whole text as one string, no member made
        return got
    whole, stx._stx_json = stx._stx_json, types.SimpleNamespace(loads=one_string, detect_encoding=json.detect_encoding)
    try:
        r = c.post("/model", content=b'{"pad":' + pad + b',"name":"\\u0000"}', headers=JSON)
        assert r.status_code == 422 and r.json() == _detail("body") and seen == [], r.text
        for body in (b'{"name":"\\ud83d\\ude00"}', b'{"data":{"pad":' + pad + b'},"name":"\\ud83d\\ude00"}'):
            r = c.post("/model", content=body, headers=JSON)
            assert r.status_code == 200 and r.json()["name"] == "😀", r.text
        assert c.post("/model", content=named, headers=JSON).status_code == 500     # control: this one is parsed
    finally:
        stx._stx_json = whole


def test_small_a_body_that_no_route_takes_keeps_todays_answer():
    """With no route for the path, or another method, the answer is the 404 or the 405 of today, and a GET
    answers as it does today: no GET route takes a body, so the edge reads none."""
    c, seen = _small()
    body = b'{"a":"\\u0000"}'
    assert c.post("/none", content=body, headers=JSON).status_code == 404
    assert c.post("/p/x", content=body, headers=JSON).status_code == 405       # /p/{x} takes GET alone
    assert c.post("/none?x=%00", content=body, headers=JSON).json() == _detail("x")    # path and query: always
    assert seen == []
    r = c.request("GET", "/p/x", content=body, headers=JSON)
    assert (r.status_code, seen) == (200, [("x", "")])
    # mutants: drop the `template is None` return -> the 404 and the 405 are 422; drop the method test -> the
    # GET is 422


def test_small_an_own_body_route_is_not_read_but_its_query_is():
    c, seen = _small()
    assert c.post("/api/v1/bug-reports", content=b'{"steam_id":"\\u0000"}', headers=JSON).status_code == 200
    assert c.post("/api/v1/bug-reports?x=%00", content=b"{}", headers=JSON).json() == _detail("x")
    # mutant: drop the STX_OWN_BODY test -> the first request is refused


def test_small_an_exempt_field_passes_and_its_siblings_do_not():
    c, seen = _small()
    assert c.post("/api/v1/admin/ban", content=b'{"reason":"\\u0000"}', headers=JSON).status_code == 200
    r = c.post("/api/v1/admin/ban", content=b'{"reason":"\\u0000","target_steam_id":"\\ud800"}', headers=JSON)
    assert r.json() == _detail("target_steam_id")
    r = c.post("/model", content=b'{"reason":"\\u0000"}', headers=JSON)        # another route: no exemption
    assert r.json() == _detail("reason")


def _asgi(app, parts):
    """Drive app with a body that stops after `parts` and then a disconnect: (status, body)."""
    msgs = [{"type": "http.request", "body": p, "more_body": True} for p in parts]
    sent = []
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "path": "/model", "raw_path": b"/model", "root_path": "", "query_string": b"", "scheme": "http",
             "server": ("testserver", 80), "client": ("testclient", 1),
             "headers": [(b"content-type", b"application/json"), (b"content-length", b"100")]}

    async def receive():
        return msgs.pop(0) if msgs else {"type": "http.disconnect"}

    async def send(m):
        sent.append(m)
    asyncio.run(app(scope, receive, send))
    start = [m for m in sent if m["type"] == "http.response.start"]
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return (start[0]["status"] if start else None), body


def test_small_a_client_that_goes_away_mid_body_gets_fastapis_own_400():
    gated, _ = _small()
    plain, _ = _small(gated=False)
    want = _asgi(plain.app, [b'{"name":'])
    assert want == (400, b'{"detail":"There was an error parsing the body"}'), want    # (lib) today's answer
    assert _asgi(gated.app, [b'{"name":']) == want
    # mutant: drop the ClientDisconnect arm in stx_refusal -> the gated app raises (a 500 and a traceback)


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


@pytest.fixture
def real(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", KEY)
    monkeypatch.setattr(main, "IS_REPLICA", False)
    monkeypatch.setattr(main, "_in_maintenance", False)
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


def _send(client, method, path, body=None, key=True):
    headers = {"X-Internal-Key": KEY} if key else {}
    if body is not None:
        headers.update(JSON)
        return client.request(method, path, headers=headers, content=body)
    return client.request(method, path, headers=headers)


def test_real_every_route_refuses_such_text_before_any_route_code(real):
    """For every route of the real app: such text in the path, the query, and a JSON body's name and value
    is refused 422 naming the field, and nothing reaches the probe; ordinary text in the same places
    reaches the probe with the body unchanged. STX_OWN_BODY routes pass the body on; exempt fields pass."""
    client, seen = real
    assert len(ROUTES) > 300, len(ROUTES)
    wrong = []
    for method, template in ROUTES:
        concrete = re.sub(r"\{[^}]*\}", "1", template)
        cases = [(concrete + "?zz=a%00", None, _detail("zz"))]
        if "{" in template:
            cases.append((re.sub(r"\{[^}]*\}", "a%00b", template), None, _detail("path")))
        if method in BODY_METHODS and (method, template) not in stx.STX_OWN_BODY:
            cases.append((concrete, b'{"ok":"\\u00fc","zz":"\\u0000"}', _detail("zz")))
            cases.append((concrete, b'{"zz":["x",{"y":"\\ud800"}]}', _detail("zz[1].y")))
            cases.append((concrete, b'{"\\udfff":1}', _detail("body")))
        for path, body, want in cases:
            before = len(seen)
            r = _send(client, method, path, body)
            if r.status_code != 422 or r.json() != want or len(seen) != before:
                wrong.append((method, template, path, body, r.status_code, r.text[:120]))
        ordinary = json.dumps({"zz": "日本語 😀 ü", "n": 1}, ensure_ascii=False).encode()
        before = len(seen)
        r = _send(client, method, concrete + "?zz=%C3%BC%F0%9F%98%80",
                  ordinary if method in BODY_METHODS else None)
        if r.status_code != 299 or len(seen) != before + 1 or (
                method in BODY_METHODS and seen[-1][2] != ordinary):
            wrong.append((method, template, "ordinary", r.status_code, r.text[:120]))
        if method in BODY_METHODS and (method, template) in stx.STX_OWN_BODY:
            before = len(seen)
            r = _send(client, method, concrete, b'{"zz":"\\u0000"}')
            if r.status_code != 299 or len(seen) != before + 1:
                wrong.append((method, template, "own body", r.status_code))
    assert wrong == [], wrong[:20]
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
        assert r.json() == _detail("zz"), (template, field)
    # mutant: stx_refusal's walk without the route's exempt names -> the first assertion fails for every entry


# Every function of the api that reads a request's body by hand, with what checks its text. A route that has a
# body model is read by FastAPI; the edge reads both kinds, unless the route is in STX_OWN_BODY.
HAND_READERS = {
    ("auto_logs.py", "_read_capped_body"): "STX_OWN_BODY (POST /api/v1/logs/auto)",
    ("main.py", "_pc_batch_body"): "STX_OWN_BODY (POST /api/v1/pc/prints/discard-batch)",
    ("main.py", "bridge_stream_chat"): "STX_OWN_BODY (POST /api/v1/internal/chat/bridge)",
    ("main.py", "_sev_claimed_seat"): "the edge: a JSON body",
    ("main.py", "admin_register_card_census"): "the edge: a JSON body",
    ("main.py", "pc_motion_upload"): "no JSON: its own type alone, a body of bytes",
    ("main.py", "pc_portrait_upload"): "no JSON: image/png alone, a body of bytes",
}


def test_real_no_get_route_takes_a_body_and_the_hand_readers_are_known():
    """The edge reads no body of a GET or a HEAD, so no such route may take one: none has a body model, and
    none spells a function that reads a body by hand. A new hand reader fails here until it is named above."""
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
    # mutant: a GET route with a body model, or one more `await request.body()` -> named here


def test_real_the_key_gate_and_the_rate_gate_answer_first(real, monkeypatch):
    client, seen = real
    r = _send(client, "POST", "/api/v1/internal/chat/post-zz?x=%00", b'{"a":"\\u0000"}', key=False)
    assert (r.status_code, r.json(), seen) == (403, {"error": "forbidden"}, [])
    monkeypatch.setattr(main, "_RL_BUCKETS", main._rl_defaultdict(main._rl_deque))
    now = main._rl_time.monotonic()
    main._RL_BUCKETS["testclient|g"].extend([now] * main._RL_GLOBAL[0])
    r = client.post("/api/v1/zz-no-route?x=%00", content=b'{"a":"\\u0000"}',
                    headers={**JSON, "X-Mod-Version": "99.0.0"})
    assert r.status_code == 429 and seen == [], (r.status_code, r.text)
    # mutant: stx_gate called before the key check or before _rl_charge -> 422 here


def test_real_a_path_that_nothing_counts_has_only_a_small_body_read(real):
    """rate_limit_gate counts no request on its bypass list or beside /api/v1/. There the edge reads a body of at
    most STX_NAME_MAX bytes, and one POST route stands there; on a counted path it reads up to _RL_MAX_BODY."""
    client, seen = real
    assert [(m, p) for m, p in ROUTES if m in BODY_METHODS
            and (p in main._RATE_LIMIT_BYPASS or not p.startswith("/api/v1/"))] == [("POST", "/api/v1/chat/post")]
    large = b'{"pad":"' + b"x" * stx.STX_NAME_MAX + b'","zz":"\\u0000"}'
    r = _send(client, "POST", "/api/v1/chat/post", b'{"zz":"\\u0000"}')
    assert r.status_code == 422 and r.json() == _detail("zz") and seen == [], r.text
    r = _send(client, "POST", "/api/v1/chat/post", large)
    assert r.status_code == 299 and seen[0][2] == large, r.text
    r = _send(client, "POST", "/api/v1/shop/purchase", large)
    assert r.status_code == 422 and r.json() == _detail("body") and len(seen) == 1, r.text
    # mutants: _RL_MAX_BODY at the way on that nothing counts -> the second request is a 422; STX_NAME_MAX at
    # the counted one -> the third reaches the probe


def test_real_the_release_probe(real):
    """The live signal beside storable_text_build: unsigned GET /api/v1/mod-version?x=%00 is 422 on this
    build (on the build before, the route answers 200)."""
    client, seen = real
    r = client.get("/api/v1/mod-version?x=%00")
    assert (r.status_code, r.json(), seen) == (422, _detail("x"), [])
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


# ================================================================ 5. the routes' own checks and their order

def test_bug_report_cleans_every_text_but_steam_id():
    r = schemas.BugReportRequest(steam_id=SID, display_name="Si\x00d\ud800", mod_version="1.\x00",
                                 game_version="g\ud800", severity="high\x00", category="ui\ud800",
                                 description="d\x00e\ud800", repro_steps="r\x00", log_text="l\x00")
    assert (r.display_name, r.mod_version, r.game_version, r.severity, r.category, r.description,
            r.repro_steps) == ("Sid", "1.", "g", "high", "ui", "de", "r")
    assert r.log_text == "l\x00"                    # the log: errors="replace" to the file, no bind
    assert schemas.BugReportRequest(steam_id="7656\x00", description="d").steam_id == "7656\x00"
    assert schemas.BugReportRequest(steam_id="7656\ud800", description="d").steam_id == "7656\x00"   # stx_held
    # mutant: stx_clean on steam_id too -> the NUL case reads "7656"


def test_bug_report_cleans_first_then_the_rule_then_the_cut():
    ticket = "Session Ticket: " + "a" * 20 + "\x00" + "b" * 20      # a credential split by a NUL
    r = schemas.BugReportRequest(steam_id=SID, description=ticket, repro_steps=ticket)
    for text in (r.description, r.repro_steps):
        assert "a" * 20 + "b" * 20 not in text and "[redacted len=40" in text, text
    r = schemas.BugReportRequest(steam_id=SID, description="\x00" * 8001 + "words", display_name="\x00" * 70 + "Sid")
    assert (r.description, r.display_name) == ("words", "Sid")
    # mutants: the rule before the clean -> the joined 40 hex digits stand unredacted; the cut before the
    # clean -> "" in place of "words" and "Sid"


def test_auto_log_cleans_first_then_the_cut_and_leaves_steam_id():
    r = auto_logs.AutoLogRequest(steam_id="7656\x00", display_name="a\x00", mod_version="\x00" * 40 + "abc",
                                 game_version="g\ud800", mode="m\ud800", room_name="r\x00",
                                 opponent_steam_id="o\x00", series_id="s\ud800", log_text="l\x00")
    assert (r.display_name, r.mod_version, r.game_version, r.mode, r.room_name, r.opponent_steam_id,
            r.series_id) == ("a", "abc", "g", "m", "r", "o", "s")
    assert r.steam_id == "7656\x00" and r.log_text == "l\x00"
    # mutant: the join at auto_logs.py:1069 removed -> every field keeps its character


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
    assert stx.stx_backstop_key(_wrapped(nul)) and stx.stx_backstop_key(_wrapped(enc))
    plain = _fake("DataError", "asyncpg.exceptions", sqlstate="22000")("no cause")
    for other in (plain, _fake("DivisionByZeroError", "asyncpg.exceptions", sqlstate="22012")("x"),
                  _fake("UntranslatableCharacterError", "asyncpg.exceptions", sqlstate="22P05")("x"),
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
    return TestClient(app, raise_server_exceptions=False)


def test_backstop_answers_422_and_every_other_database_error_as_today():
    c, plain = _handler_app(), _handler_app(with_handler=False)
    r = c.get("/nul")
    assert (r.status_code, r.json()) == (422, {"detail": "a value is not storable text"})
    a, b = c.get("/zero"), plain.get("/zero")
    assert (a.status_code, a.content) == (b.status_code, b.content) == (500, b"Internal Server Error")
    assert plain.get("/nul").status_code == 500                 # mutant: no handler -> 500
    # mutant: the handler without its key -> /zero answers 422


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
    with pytest.raises(DBAPIError):
        asyncio.run(main._storable_text_refusal_handler(ws, exc))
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
    assert {"stx_gate", "_stx_json", "STX_EXEMPT"} <= own, own          # control: the walk sees the module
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

def _copy_of(monkeypatch, name, cut=None, put=None):
    """The api module `name`, run from its source as a module of its own; with `cut`, the one occurrence of it
    is replaced by `put`."""
    path = os.path.join(API_DIR, name + ".py")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    if cut is not None:
        assert src.count(cut) == 1, (name, cut, src.count(cut))
        src = src.replace(cut, put)
    mod = types.ModuleType(name + "_copy")
    mod.__file__ = path
    monkeypatch.setitem(sys.modules, mod.__name__, mod)      # pydantic reads a model's module by its name
    exec(compile(src, "<%s.py, a copy>" % name, "exec"), mod.__dict__)
    return mod


_FIRST_CLEAN = "            v = _schema_stx.stx_clean(v)    # NUL characters and lone surrogates out first (ZERO-BYTE-2)\n"
_THE_RULE = "            v = _schema_logred.redact_credentials(v)    # the rule, over the text as sent\n"

# (the module, the text taken out, the text in its place, the test that fails then)
CHECKS = (
    ("storable_text", r' or "\x00" in value', "", test_the_text_rule_is_mains),
    ("storable_text", r'r"[\x00\ud800-\udfff]"', r'r"[\ud800-\udfff]"',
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
    # the look at the bytes
    ("storable_text", "    if isinstance(body, str):\n        text = body\n    elif ", "    if ",
     test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", r'b"\\u" in body or ', "", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", r'b"\xed" in body or ', "", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", r' or b"\x00" in body:', ":", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", "    if not stx_text_ok(text):\n", "    if False:\n",
     test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", r'"\\u0000" in text or ', "", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", r'"\\ud" in text or ', "", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", r' or "\\uD" in text', "", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", """text.replace('"', "/")""", "text", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", ", strict=False", "", test_the_look_at_the_bytes_finds_such_text_in_every_form),
    ("storable_text", """text.replace('"', "/")""", """text.replace('"', " ")""",
     test_the_look_at_the_bytes_answers_as_the_parse_and_the_walk_do),
    ("storable_text", "return False                 # json.loads refuses it too", "return True",
     test_the_look_at_the_bytes_leaves_a_text_that_is_no_json_to_the_route),
    ("storable_text", r'    if "\x00" in text:' + "\n", "    if False:\n",
     test_the_look_at_the_bytes_leaves_a_text_that_is_no_json_to_the_route),
    ("storable_text", "return False                     # no such escape: json.loads refuses the text", "return True",
     test_the_look_at_the_bytes_leaves_a_text_that_is_no_json_to_the_route),
    ("storable_text", "    if len(body) > STX_NAME_MAX:\n", "    if False:\n",
     test_small_a_large_body_is_refused_as_a_whole_and_nothing_walks_it),
    ("storable_text", "    if not stx_body_holds(body):\n        return None\n", "",
     test_small_a_large_body_is_refused_as_a_whole_and_nothing_walks_it),
    # the edge
    ("storable_text", '    if not stx_text_ok(path):\n        return _stx_answer(422, stx_detail("path"))\n', "",
     test_small_the_path_is_refused_and_the_transport_carries_the_nul),
    ("storable_text", r'if b"%00" in raw_query or b"\x00" in raw_query:', r'if b"\x00" in raw_query:',
     test_small_the_query_is_refused_by_name_and_cannot_hold_a_surrogate),
    ("storable_text", '            if not stx_text_ok(name):\n                return _stx_answer(422, stx_detail("query"))\n',
     "", test_small_the_query_is_refused_by_name_and_cannot_hold_a_surrogate),
    ("storable_text", "{field[:STX_FIELD_MAX]}", "{field}",
     test_small_the_query_is_refused_by_name_and_cannot_hold_a_surrogate),
    ("storable_text", 'request.method in ("GET", "HEAD") or ', "", test_small_a_body_that_no_route_takes_keeps_todays_answer),
    ("storable_text", "    if template is None:\n", "    if False:\n", test_small_a_body_that_no_route_takes_keeps_todays_answer),
    ("storable_text", "if match == _stx_Match.FULL:", "if match != _stx_Match.NONE:",
     test_small_a_body_that_no_route_takes_keeps_todays_answer),
    ("storable_text", " or (request.method, path) in STX_OWN_BODY", "",
     test_small_an_own_body_route_is_not_read_but_its_query_is),
    ("storable_text", ", _STX_EXEMPT_INDEX.get((request.method, template), frozenset())", "",
     test_small_an_exempt_field_passes_and_its_siblings_do_not),
    ("storable_text", "    if not content_type:\n        return True\n", "    if not content_type:\n        return False\n",
     test_small_lib_what_fastapi_parses_as_json_is_what_the_edge_reads),
    ("storable_text", ' or minor.endswith("+json")', "", test_small_lib_what_fastapi_parses_as_json_is_what_the_edge_reads),
    ("storable_text", " or declared > ceiling", "", test_small_a_body_past_the_ceiling_or_without_a_length_is_not_read),
    ("storable_text", "body = await request.body()", 'body = b"".join([c async for c in request.stream()])',
     test_small_ordinary_text_answers_as_without_the_edge_and_the_body_is_unchanged),
    ("storable_text", "    except (ValueError, RecursionError):\n", "    except ZeroDivisionError:\n",
     test_small_a_body_that_json_refuses_keeps_todays_answer),
    ("storable_text", "    except _stx_ClientDisconnect:\n", "    except ZeroDivisionError:\n",
     test_small_a_client_that_goes_away_mid_body_gets_fastapis_own_400),
    # the backstop's key
    ("storable_text", 'getattr(link, "sqlstate", None) == "22021"', 'getattr(link, "sqlstate", None) is not None',
     test_backstop_key_is_narrow),
    ("storable_text", 'if type(link).__module__.split(".")[0] == "asyncpg":', "if True:", test_backstop_key_is_narrow),
    ("storable_text", "            if isinstance(link.__cause__, UnicodeEncodeError):\n                return True\n", "",
     test_backstop_key_is_narrow),
    # the two models that clean
    ("schemas", _FIRST_CLEAN, "", test_bug_report_cleans_every_text_but_steam_id),
    ("schemas", _FIRST_CLEAN + _THE_RULE, _THE_RULE + _FIRST_CLEAN,
     test_bug_report_cleans_first_then_the_rule_then_the_cut),
    ("schemas", '_schema_stx.stx_held(v) if info.field_name == "steam_id" else _schema_stx.stx_clean(v)',
     "_schema_stx.stx_clean(v)", test_bug_report_cleans_every_text_but_steam_id),
    ("auto_logs", 'v = v if info.field_name == "steam_id" else _al_stx.stx_clean(v); ', "",
     test_auto_log_cleans_first_then_the_cut_and_leaves_steam_id),
)


@pytest.mark.parametrize("name, cut, put, caught_by", CHECKS,
                         ids=["%02d-%s" % (i, c[3].__name__[5:45]) for i, c in enumerate(CHECKS)])
def test_each_check_taken_out_alone_is_caught(monkeypatch, name, cut, put, caught_by):
    """The test beside a check passes on a copy of its module and fails on the copy without that check."""
    here, handle = sys.modules[__name__], {"storable_text": "stx"}.get(name, name)
    monkeypatch.setattr(here, handle, _copy_of(monkeypatch, name))
    caught_by()
    monkeypatch.setattr(here, handle, _copy_of(monkeypatch, name, cut, put))
    with pytest.raises((AssertionError, KeyError, TypeError, ValidationError, ClientDisconnect)):
        caught_by()


def test_the_backstop_handler_without_either_of_its_conditions_is_caught(monkeypatch):
    real_handler = main._storable_text_refusal_handler
    for cut, caught_by in ((" or not _storable_text.stx_backstop_key(exc)",
                            test_backstop_answers_422_and_every_other_database_error_as_today),
                           ('request.scope.get("type") != "http" or ',
                            test_backstop_raises_again_outside_an_http_request)):
        monkeypatch.setattr(main, "_storable_text_refusal_handler", _without(real_handler, cut))
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            caught_by()


_EDGE = "return await _storable_text.stx_gate(request, call_next, _RL_MAX_BODY)"
_EDGE_SMALL = "return await _storable_text.stx_gate(request, call_next, _storable_text.STX_NAME_MAX)"
_PLAIN = "return await call_next(request)"
_NOT_COUNTED = '    if (not path.startswith("/api/v1/")) or path in _RATE_LIMIT_BYPASS:\n        '


@pytest.mark.parametrize("line, before, path", (
    (_EDGE + "   # authorized bot", _PLAIN + "   # authorized bot", "/api/v1/internal/zz"),
    (_NOT_COUNTED + _EDGE_SMALL, _NOT_COUNTED + _PLAIN, "/api/v1/mod-version"),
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
            for sql, params in (("SELECT 1/0", {}), ("SELECT CAST(:v AS int)", {"v": "x"}),
                                ("SELECT CAST(:v AS jsonb)", {"v": '"\\u0000"'})):
                async with eng.connect() as c:
                    with pytest.raises(DBAPIError) as ex:
                        await c.execute(text(sql), params)
                    assert not stx.stx_backstop_key(ex.value), sql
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
