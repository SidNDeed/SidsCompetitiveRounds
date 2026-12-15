"""ZERO-BYTE-2: text that no text bind of the database can carry, refused at the server's edge.

Such text is a NUL character (the database's text holds none) or a lone surrogate (it has no UTF-8 form, and the
driver sends a str bind as UTF-8). main.rate_limit_gate calls stx_gate in place of call_next, so the key gate
and the rate gate answer first, and a request they refuse is never read. stx_gate looks at:
  * the decoded path (field "path");
  * the query's names and values, when the raw query string holds %00 or a NUL byte (field: the parameter's
    name; "query" when the name itself is such text);
  * every string of a JSON body, names and values at any depth (field: the dotted way to the leaf with indexes
    in brackets, keys[3].msgctxt; a name that is such text is reported by its parent's way, "body" at the
    root), when the body is one FastAPI parses as JSON (no Content-Type, application/json, application/*+json),
    declares a Content-Length no larger than the ceiling main passes (_RL_MAX_BODY, or STX_NAME_MAX where the
    rate gate counts nothing), and a route takes the request that is no GET or HEAD route (none of those reads
    a body) and is not in STX_OWN_BODY.
It answers 422 {"detail": "<field> is not storable text"}, the field cut to STX_FIELD_MAX characters; the
answer holds no part of the value. Every other request goes on untouched: the body is read whole by
request.body(), which Starlette's http middleware hands on to the route unchanged. stx_body_holds decides, and
walks no member. Only a body that holds such text is parsed, to name the field, and only up to STX_NAME_MAX
bytes: a larger one is refused as "body", an exempt field's text (STX_EXEMPT) in it too.

Every top-level name here carries the module's prefix (stx/_stx/STX): the route manifest gate folds a bare
name into the routes of every api module that spells it. The module imports the standard library only at
import time (schemas.py imports it)."""
import json as _stx_json
import re as _stx_re

STX_FIELD_MAX = 120
STX_BACKSTOP_DETAIL = "a value is not storable text"
# FastAPI 0.115's own answer when the body cannot be read (fastapi/routing.py, get_request_handler).
STX_BODY_ERROR_DETAIL = "There was an error parsing the body"

# The largest body that is parsed to name the field it is refused for. Naming walks every member in Python, on
# the one event loop that serves everyone: about a tenth of a second for a megabyte of small members.
STX_NAME_MAX = 64 * 1024

_STX_UNSTORABLE = _stx_re.compile(r"[\x00\ud800-\udfff]")
_STX_LONE = _stx_re.compile(r"[\ud800-\udfff]")

# Routes whose body the edge leaves alone, each with the place of its own check (lines at 7a33da08). The
# edge still checks their path and query.
STX_OWN_BODY = {
    ("POST", "/api/v1/internal/chat/bridge"):
        "main.py:25917 _storable_body_or_422(payload), before the replay entry (25933) and every bind",
    ("POST", "/api/v1/logs/auto"):
        "auto_logs.py:1069 AutoLogRequest._clamp_short cleans the short texts (stx_clean); steam_id is "
        "compared with the session row's id (auto_logs.py:2212, main.py:18074) before any bind",
    ("POST", "/api/v1/bug-reports"):
        "schemas.py BugReportRequest._clamp_short and _clamp_text clean (stx_clean); steam_id is refused at "
        "main.py:51112 before the first bind; log_text goes to the file with errors=\"replace\" (51213)",
    ("POST", "/api/v1/pc/prints/discard-batch"):
        "main.py:34360 the key by its pattern, 34369 each print id as a UUID, both before any bind",
}

# The fields that clean such text on purpose, by (method, route template, field); each is a name of the root
# object. An exempt field passes; every other field of the same body is still checked. Each entry names where
# its text is cleaned (lines at 7a33da08); test_storable_text_gate.py holds each against that cleaning.
STX_EXEMPT = (
    ("POST", "/api/v1/admin/ban", "reason",
     "main.py:53812 _ban_nul_and_lone_surrogates_out for the ban row; its records by _modlog_text 26540"),
    ("POST", "/api/v1/admin/ban/details", "details",
     "main.py:90661 the model's validator, _ban_nul_and_lone_surrogates_out"),
    ("POST", "/api/v1/admin/ban/details", "name",
     "main.py:90661 the model's validator, _ban_nul_and_lone_surrogates_out"),
    ("POST", "/api/v1/tournaments/{tournament_id}/signup", "region",
     "tournaments.py:4696 _signup_region, which drops both at 5852"),
)
_STX_EXEMPT_INDEX = {
    route: frozenset(f for m, t, f, _why in STX_EXEMPT if (m, t) == route)
    for route in {(m, t) for m, t, _f, _why in STX_EXEMPT}
}


def stx_text_ok(value) -> bool:
    """True when a text bind can carry value: a str with no NUL that has a UTF-8 form (main._pg_text_ok's
    rule)."""
    if not isinstance(value, str) or "\x00" in value:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def stx_clean(value):
    """value without its NUL characters and lone surrogates when it is a str; anything else as it is."""
    return _STX_UNSTORABLE.sub("", value) if isinstance(value, str) else value


def stx_held(value):
    """value with each lone surrogate made a NUL when it is a str: no more storable than before, and a
    pydantic length bound can measure it (pydantic refuses a str holding a lone surrogate as string_unicode,
    and FastAPI's 422 for that echoes the input, which cannot be written out). For a field the route refuses
    by its own check rather than cleans."""
    return _STX_LONE.sub("\x00", value) if isinstance(value, str) else value


def stx_detail(field: str) -> str:
    return f"{field[:STX_FIELD_MAX]} is not storable text"


def _stx_answer(status: int, detail: str):
    from fastapi.responses import JSONResponse as _stx_JSONResponse
    return _stx_JSONResponse(status_code=status, content={"detail": detail})


def _stx_members(node):
    """An iterator over node's members: (name, value) for an object, (index, value) for a list, none for any
    other value."""
    if isinstance(node, dict):
        return iter(node.items())
    return enumerate(node) if isinstance(node, list) else iter(())


def _stx_way(parts) -> str:
    """The names and indexes in parts as one dotted way, cut to STX_FIELD_MAX characters; "body" when that
    is empty."""
    way = ""
    for part in parts:
        if isinstance(part, int):
            way += f"[{part}]"
        else:
            way += ("." if way else "") + part[:STX_FIELD_MAX]
        if len(way) >= STX_FIELD_MAX:
            break
    return way[:STX_FIELD_MAX] or "body"


def stx_first_unstorable(doc, exempt=frozenset()):
    """The way to the first string of doc, in document order, that stx_text_ok refuses, or None. A name is
    checked before its value; a name it refuses is reported by its parent's way ("body" at the root). exempt
    holds names of the root object whose string value is not checked; the strings under such a name that
    holds a list or an object are. The walk keeps one iterator for each level it is in and writes a way only
    for the string it reports, so its memory grows with doc's depth and not with its size."""
    if isinstance(doc, str):
        return None if stx_text_ok(doc) else "body"
    levels, way = [_stx_members(doc)], []       # way: the member each level below the root was entered by
    while levels:
        for key, value in levels[-1]:
            if isinstance(key, str) and not stx_text_ok(key):
                return _stx_way(way)
            if isinstance(value, str):
                if not stx_text_ok(value) and (way or key not in exempt):
                    return _stx_way(way + [key])
            elif isinstance(value, (dict, list)):
                way.append(key)
                levels.append(_stx_members(value))
                break                            # into value; this level goes on where it stopped
        else:
            levels.pop()
            if way:
                way.pop()
    return None


def stx_body_holds(body) -> bool:
    """Whether a string of this JSON text (bytes, or a str) holds a NUL or a lone surrogate, by C loops alone:
    with every quote made a slash (an escaped quote is then the escape \\/) the text is ONE string, which json's
    own scanner decodes. For a text json.loads accepts the answer is that of the parse and the walk, but for
    one thing: a value that a repeated name overwrites counts too."""
    if isinstance(body, str):
        text = body
    elif b"\\u" in body or b"\xed" in body or b"\x00" in body:     # an escape, a UTF-8-form surrogate, UTF-16 or UTF-32
        try:
            text = body.decode(_stx_json.detect_encoding(body), "surrogatepass")      # as json.loads decodes it
        except UnicodeDecodeError:
            return False                 # json.loads refuses it too
    else:
        return False
    if "\x00" in text:
        return False                     # a raw NUL: json.loads refuses the text
    if not stx_text_ok(text):
        return True                      # a raw lone surrogate
    if not ("\\u0000" in text or "\\ud" in text or "\\uD" in text):
        return False
    try:
        return not stx_text_ok(_stx_json.loads('"' + text.replace('"', "/") + '"', strict=False))
    except ValueError:
        return False                     # no such escape: json.loads refuses the text


def _stx_json_type(content_type) -> bool:
    """True when FastAPI 0.115 parses a body with this Content-Type as JSON: none or empty, application/json,
    or application/<anything>+json."""
    if not content_type:
        return True
    main_type = content_type.split(";", 1)[0].strip().lower()
    if "/" not in main_type:
        return False
    major, minor = main_type.split("/", 1)
    return major == "application" and (minor == "json" or minor.endswith("+json"))


def _stx_template(scope):
    """The template of the route this request is routed to (method included), or None."""
    from starlette.routing import Match as _stx_Match
    for route in getattr(getattr(scope.get("app"), "router", None), "routes", ()):
        try:
            match, _child = route.matches(scope)
        except Exception:
            continue
        if match == _stx_Match.FULL:
            return getattr(route, "path", None)
    return None


async def stx_refusal(request, ceiling: int):
    """The edge's answer for this request, or None when it goes on (see the module's docstring). A client
    that goes away while its body is read gets FastAPI's own 400 for that."""
    from starlette.requests import ClientDisconnect as _stx_ClientDisconnect
    path = request.scope.get("path", "")
    if not stx_text_ok(path):
        return _stx_answer(422, stx_detail("path"))
    raw_query = request.scope.get("query_string", b"")
    if b"%00" in raw_query or b"\x00" in raw_query:
        for name, value in request.query_params.multi_items():
            if not stx_text_ok(name):
                return _stx_answer(422, stx_detail("query"))
            if not stx_text_ok(value):
                return _stx_answer(422, stx_detail(name))
    if request.method in ("GET", "HEAD") or (request.method, path) in STX_OWN_BODY:
        return None
    if not _stx_json_type(request.headers.get("content-type")):
        return None
    try:
        declared = int(request.headers.get("content-length") or "")
    except ValueError:
        return None
    if declared <= 0 or declared > ceiling:
        return None
    try:
        body = await request.body()
    except _stx_ClientDisconnect:
        return _stx_answer(400, STX_BODY_ERROR_DETAIL)
    if not stx_body_holds(body):
        return None
    template = _stx_template(request.scope)
    if template is None:
        return None                     # no route takes it: its answer is a 404 or a 405, as before
    if len(body) > STX_NAME_MAX:
        return _stx_answer(422, stx_detail("body"))
    try:
        doc = _stx_json.loads(body)
    except (ValueError, RecursionError):
        return None                     # the route answers a body it cannot parse as it does today
    field = stx_first_unstorable(doc, _STX_EXEMPT_INDEX.get((request.method, template), frozenset()))
    return None if field is None else _stx_answer(422, stx_detail(field))


async def stx_gate(request, call_next, ceiling: int):
    """call_next(request), unless stx_refusal answers first."""
    refusal = await stx_refusal(request, ceiling)
    if refusal is not None:
        return refusal
    return await call_next(request)


def stx_backstop_key(exc) -> bool:
    """True when exc (a sqlalchemy DBAPIError) carries, through its .orig and __cause__ links (at most 8), an
    asyncpg error that is SQLSTATE 22021 (the server's refusal of a NUL) or whose own cause is a
    UnicodeEncodeError (the bind encoder's refusal of a lone surrogate). Every other error: False."""
    todo, seen = [exc], 0
    while todo and seen < 8:
        link = todo.pop()
        seen += 1
        if type(link).__module__.split(".")[0] == "asyncpg":
            if getattr(link, "sqlstate", None) == "22021":
                return True
            if isinstance(link.__cause__, UnicodeEncodeError):
                return True
        for nxt in (getattr(link, "orig", None), link.__cause__):
            if nxt is not None:
                todo.append(nxt)
    return False
