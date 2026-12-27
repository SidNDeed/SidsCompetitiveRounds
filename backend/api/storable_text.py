"""ZERO-BYTE-2: text that no text bind of the database can carry, stopped at the server's edge.

Such text is a NUL character (the database's text holds none) or a lone surrogate (it has no UTF-8 form, and the
driver sends a str bind as UTF-8). main.rate_limit_gate calls stx_gate in place of call_next, so the key gate
and the rate gate answer first, and a request they refuse is never read. stx_gate looks at:
  * the values of the path and of the query that the request's route declares as parameters, its dependencies'
    parameters too (field "path", or the query parameter's name). A value that no parameter takes goes on, as
    today: nothing reads it but a route's own code, which checks what it reads (test_storable_text_gate.py holds
    the closed list of those places);
  * every string of a JSON body, names and values at any depth (field: the dotted way to the leaf with indexes
    in brackets, keys[3].msgctxt; a name that is such text is reported by its parent's way, "body" at the
    root), where FastAPI reads that body next: the request goes to a route with a body model, and FastAPI
    parses its Content-Type as JSON. A request that no route takes goes on, and one whose route has no body
    model goes on with its body unread.
It answers 422 {"detail": "<field> is not storable text"}, the field cut to STX_FIELD_MAX characters; the
answer holds no part of the value. For the path and the query that answer stands where FastAPI's own bounds on
a declared parameter stand: behind the read gate of a GET route, whose refusal is today's
(_stx_behind_read_gate), and before a sign-in check that the route's own code makes. Every other request goes
on untouched: the body is read whole by request.body(), which Starlette's http middleware hands on to the route
unchanged.

Three tables set a route's body apart:
  * STX_MENDED, the reports of a finished game: never refused for their body. Each such character, a NUL that
    is no escape too, goes on to the route as U+FFFD, the rest of the text as it was sent (stx_mended); a body
    that is no JSON after that either goes on as it was sent (_stx_report).
  * STX_OWN_BODY: the route checks the body itself, where its own order of checks wants it.
  * STX_EXEMPT: single fields that their route cleans on purpose.

stx_body_holds decides, by C loops over the text, and makes no member of it. Only a body that holds such text
is parsed into its members here. One that is no JSON goes on to the route, which answers it as it does today; of
the others, one of up to STX_NAME_MAX bytes is walked to name the field, and a larger one is refused as "body",
an exempt field's text in it too. A string that is itself a JSON text (an evidence record) is one string here: its route looks
into it (seat_evidence.record_storable).

Every top-level name here carries the module's prefix (stx/_stx/STX): the route manifest gate folds a bare
name into the routes of every api module that spells it. The module imports the standard library only at
import time (schemas.py imports it)."""
import json as _stx_json
import re as _stx_re
from email.message import Message as _stx_Message
from io import BytesIO as _stx_BytesIO

STX_FIELD_MAX = 120
STX_BACKSTOP_DETAIL = "a value is not storable text"
# What stands for a text of which the cleaning leaves nothing (stx_clean_kept).
STX_NOTHING_LEFT = "(the text held no readable character)"
# FastAPI 0.115's own answer when the body cannot be read (fastapi/routing.py, get_request_handler).
STX_BODY_ERROR_DETAIL = "There was an error parsing the body"

# The largest body whose members are walked to name the field it is refused for. The walk is Python, on the one
# event loop that serves everyone: about a tenth of a second for a megabyte of small members.
STX_NAME_MAX = 64 * 1024

_STX_UNSTORABLE = _stx_re.compile(r"[\x00\ud800-\udfff]+")
_STX_LONE = _stx_re.compile(r"[\ud800-\udfff]")
# The three bytes that a lone surrogate's UTF-8 form would have; no letter of a UTF-8 text holds them.
_STX_RAW_HALF = _stx_re.compile(rb"\xed[\xa0-\xbf][\x80-\xbf]")

# What stands for such a character in a JSON text as UTF-8 whose escaped backslashes are out of the way, so that
# every backslash left begins an escape: an escaped NUL; an escaped high half with no escaped low half behind it; an
# escaped low half with no escaped high half before it; either half as the three raw bytes of its UTF-8 form (two of
# those never pair). stx_mended replaces these; a raw NUL stands apart, it takes that out in one step.
_STX_HELD = _stx_re.compile(
    rb"\\u(?:0000"
    rb"|[dD](?:[89abAB][0-9a-fA-F][0-9a-fA-F](?!\\u[dD][c-fC-F])"
    rb"|[c-fC-F](?<!\\u[dD][89abAB][0-9a-fA-F][0-9a-fA-F]\\u[dD][c-fC-F])[0-9a-fA-F][0-9a-fA-F]))"
    rb"|\xed[\xa0-\xbf][\x80-\xbf]")
# Where _stx_slices may cut such a text: at the first byte of a letter, with no backslash among the six bytes before
# it (no escape goes on there, and none ends there whose other half could follow), or at a backslash that does not
# begin the second half of a pair. One of the two is never more than 15 bytes away.
_STX_CUT = _stx_re.compile(
    rb"(?![\x80-\xbf])(?:(?<=[^\\]{6})"
    rb"|\\(?!u[dD][c-fC-F])"
    rb"|(?<!\\u[dD][89abAB][0-9a-fA-F][0-9a-fA-F])\\)")
# The look and the mending read a text in slices of about this many bytes and replace what they replace in each of
# them: what they need beside the text in UTF-8, its one copy without escaped backslashes and the mended text does not
# grow with the body.
_STX_SLICE = 64 * 1024
# json's own decoder for one string of a JSON text, with the line ends between its members allowed in it.
_STX_STRING = _stx_json.JSONDecoder(strict=False)

# The routes that take the report of a finished game and have a body model. The game's client keeps a report it
# could not deliver and sends it again, but deletes one that is answered with a 422 (ApiClient.cs, the outbox): a
# refusal here would lose a game's result over one character of a name. main's handler for the driver's own
# refusal raises it again on these routes for the same reason: the client sends a report that is answered with a
# 5xx again, up to its own limit of tries.
STX_MENDED = frozenset({
    ("POST", "/api/v1/matches"),
    ("POST", "/api/v1/team/matches"),
    ("POST", "/api/v1/ovt/matches"),
    ("POST", "/api/v1/ffa/matches"),
    ("POST", "/api/v1/matches/macro-evidence"),
})

# Routes whose body the edge leaves alone, each with the place of its own check: a file and a function of it, never
# a line, because lines move with every change. test_storable_text_gate.py holds that each function named as
# `file.py function` or `module.function` stands there, and that no name with a leading underscore stands without
# its file. What they declare of their path and query is checked as everywhere.
STX_OWN_BODY = {
    ("POST", "/api/v1/internal/chat/bridge"):
        "main.py bridge_stream_chat by main.py _storable_body_or_422(payload), before the replay entry and every bind",
    ("POST", "/api/v1/logs/auto"):
        "auto_logs.py AutoLogRequest._clamp_short and auto_logs.py AutoLogRequest._clamp_log clean (stx_clean, "
        "stx_clean_kept); steam_id is compared with the session row's id (auto_logs.py upload_auto_log, by "
        "main.py _seat_attestation_verdict) before any bind",
    ("POST", "/api/v1/bug-reports"):
        "schemas.py BugReportRequest._clamp_short, schemas.py BugReportRequest._clamp_text and "
        "schemas.py BugReportRequest._clamp_log clean (stx_clean, stx_clean_kept); steam_id is refused in "
        "main.py submit_bug_report before the first bind",
    ("POST", "/api/v1/pc/prints/discard-batch"):
        "main.py pc_discard_batch: the key by its pattern, then each print id as a UUID, both before any bind",
    ("POST", "/api/v1/admin/card-pool-census"):
        "main.py admin_register_card_census by main.py _storable_body_or_422(doc), after the admin check and before "
        "the insert",
    ("POST", "/api/v1/client/compat-outcome"):
        "main.py submit_compat_outcome: the session check compares the seat with the session row's id, then "
        "seat_evidence.check_compat holds each text to its pattern, before any bind",
    ("POST", "/api/v1/matches/seat-evidence"):
        "main.py submit_seat_evidence: the session check as above, then seat_evidence.parse_envelope holds each text "
        "to its pattern and seat_evidence.parse_record the record (seat_evidence.record_storable), before any bind",
    ("POST", "/api/v1/matches/card-evidence"):
        "main.py submit_card_evidence as seat-evidence, by card_evidence.parse_envelope and card_evidence.parse_record",
    ("POST", "/api/v1/matches/combat-evidence"):
        "main.py submit_combat_evidence as seat-evidence, by combat_evidence.parse_envelope and "
        "combat_evidence.parse_record",
    ("POST", "/api/v1/matches/identity-clock-evidence"):
        "main.py submit_identity_clock_evidence as seat-evidence, by identity_clock_evidence.ice_parse_envelope and "
        "identity_clock_evidence.ice_parse_record",
    # the body's one reader. The route's own file is not named here: its name is the table's, and
    # test_player_report_rules.py lists every module that spells that one
    ("POST", "/api/v1/player-reports"):
        "player_report_rules.py parse_submit: each name from a closed list, as a UUID, or compared with the "
        "reporter's own listed games; the two free texts cleaned there and by player_report_rules.prepare_log "
        "(stx_clean, stx_clean_kept); each before its first bind",
    # The five team kinds (slice A1): one reader and one intake.
    ("POST", "/api/v1/matches/team-evidence/seat"):
        "main.py _tev_claimed_seat (team_evidence.read_body: the byte cap, one strict decode, the "
        "seat's spelling), then main.py _team_evidence_intake: the session check, "
        "team_evidence.parse_team_envelope and team_evidence.parse_team_record, before any bind",
    ("POST", "/api/v1/matches/team-evidence/card"): "main.py _tev_claimed_seat as team-evidence/seat",
    ("POST", "/api/v1/matches/team-evidence/combat"): "main.py _tev_claimed_seat as team-evidence/seat",
    ("POST", "/api/v1/matches/team-evidence/identity-clock"): "main.py _tev_claimed_seat as team-evidence/seat",
    ("POST", "/api/v1/matches/team-evidence/movement"): "main.py _tev_claimed_seat as team-evidence/seat",
    ("POST", "/api/v1/matches/movement-evidence"):
        "main.py submit_movement_evidence as seat-evidence, by movement_evidence.mve_parse_envelope and "
        "team_evidence.parse_team_record",
}

# The fields that clean such text on purpose, by (method, route template, field); each is a name of the root
# object. An exempt field passes; every other field of the same body is still checked. Each entry names where
# its text is cleaned, as above; test_storable_text_gate.py holds each against that cleaning.
STX_EXEMPT = (
    ("POST", "/api/v1/admin/ban", "reason",
     "main.py admin_ban by main.py _ban_nul_and_lone_surrogates_out for the ban row; its records in "
     "main.py _modlog_write by main.py _modlog_text"),
    ("POST", "/api/v1/admin/ban/details", "details",
     "main.py _AdminBanDetailsReq, the model's validator, by main.py _ban_nul_and_lone_surrogates_out"),
    ("POST", "/api/v1/admin/ban/details", "name",
     "main.py _AdminBanDetailsReq, the model's validator, by main.py _ban_nul_and_lone_surrogates_out"),
    ("POST", "/api/v1/tournaments/{tournament_id}/signup", "region",
     "tournaments.py signup, by tournaments.py _signup_region, which drops both"),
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
    if not isinstance(value, str) or stx_text_ok(value):
        return value                    # nothing to take out: over a long log this look is quicker than the pattern
    return _STX_UNSTORABLE.sub("", value)


def stx_clean_kept(value):
    """stx_clean(value), but STX_NOTHING_LEFT when that takes something out and leaves no more than white space. For
    the two texts without which more is lost than the text: an empty description refuses the whole bug report, and
    an empty log is no log."""
    clean = stx_clean(value)
    return STX_NOTHING_LEFT if clean is not value and (not clean or clean.isspace()) else clean


def stx_decoded(raw: bytes) -> str:
    """raw.decode("utf-8", "replace"), but each raw half (_STX_RAW_HALF) as one lone surrogate and not as three
    U+FFFD, so that what cleans or refuses such text finds it."""
    return "\ud800".join([part.decode("utf-8", errors="replace") for part in _STX_RAW_HALF.split(raw)])


def stx_held(value):
    """value with each lone surrogate made a NUL when it is a str: no more storable than before, and a
    pydantic length bound can measure it (pydantic refuses a str holding a lone surrogate as string_unicode,
    and FastAPI's 422 for that echoes the input, which cannot be written out). For a field the route refuses
    by its own check rather than cleans."""
    return _STX_LONE.sub("\x00", value) if isinstance(value, str) else value


def stx_detail(field: str) -> str:
    return f"{field[:STX_FIELD_MAX]} is not storable text"


def _stx_answer(status: int, detail: str, headers=None):
    from fastapi.responses import JSONResponse as _stx_JSONResponse
    return _stx_JSONResponse(status_code=status, content={"detail": detail}, headers=headers)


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


def _stx_utf8(body):
    """The JSON text body (bytes, or a str) as UTF-8 bytes; None for one that json.loads refuses whatever its
    strings hold: bytes that are no UTF-16 or UTF-32 text, an FF byte (UTF-8 has none, and stx_mended counts on
    that), a second byte order mark."""
    if isinstance(body, str):
        return body.encode("utf-8", "surrogatepass")
    encoding = _stx_json.detect_encoding(body)                       # as json.loads decodes it
    if not encoding.startswith("utf-8"):
        try:
            text = body.decode(encoding, "surrogatepass")
        except UnicodeDecodeError:
            return None
        if text.startswith(chr(0xFEFF)):
            return None                 # the decoder took the first mark; in UTF-8 this one would pass for it
        body = text.encode("utf-8", "surrogatepass")
    return None if b"\xff" in body else body


def _stx_slices(text: bytes):
    """text in slices of about _STX_SLICE bytes (_STX_CUT). No letter of a UTF-8 text stands across two of them; and
    when no escaped backslash is in the text, no escape does, and no pair of escaped halves."""
    start = 0
    while start < len(text):
        cut = _STX_CUT.search(text, start + _STX_SLICE)
        end = cut.start() if cut else len(text)
        yield text[start:end]
        start = end


def _stx_raw_half(text: bytes) -> bool:
    """Whether this JSON text in UTF-8 holds the raw bytes of a half: it has an ED byte, as many letters of Korean
    do too, and the strict decoder refuses it. In a text that json.loads accepts it refuses nothing else."""
    if b"\xed" not in text:
        return False
    try:
        for part in _stx_slices(text):
            part.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _stx_escape_holds(text: bytes) -> bool:
    """Whether an escape in this JSON text in UTF-8 makes a NUL or a half that stands alone. json's own scanner
    decodes the escapes and joins the pairs, in a C loop: it gets each slice as one string, with spaces for the
    text's quotes and for its escaped quotes and backslashes. So no member is made. Spaces, and not nothing: what
    stood between two halves still parts them. The escaped backslashes go before the cut, which counts on that, and
    the quotes in each slice."""
    if not (b"\\u0000" in text or b"\\ud" in text or b"\\uD" in text):
        return False
    text = text.replace(b"\\\\", b"  ")
    try:
        for part in _stx_slices(text):
            part = part.replace(b'\\"', b"  ").replace(b'"', b" ")
            if not stx_text_ok(_STX_STRING.decode('"%s"' % part.decode("latin-1"))):
                return True
    except ValueError:
        return False                    # an escape that is none: json.loads refuses the text itself too
    return False


def stx_body_holds(body) -> bool:
    """Whether a string of this JSON text (bytes, or a str), a name or a value at any depth, holds a NUL or a
    lone surrogate. For a text json.loads accepts the answer is that of the parse and a walk, but for one
    thing: a value that a repeated name overwrites counts too. A text with a raw NUL is no JSON: False, so it
    keeps the answer of whoever parses it."""
    text = _stx_utf8(body)
    return text is not None and b"\x00" not in text and (_stx_raw_half(text) or _stx_escape_holds(text))


def stx_mended(body: bytes) -> bytes:
    """body with U+FFFD in place of each NUL and each lone surrogate that json.loads would make of it,
    everything else byte for byte as it was (a UTF-16 or UTF-32 text comes back as UTF-8); body itself when it
    holds neither. So the parse of the two differs in those characters alone; two names that such a character
    alone told apart are one name after it, and the later value counts, as for every name that stands twice. A raw
    NUL is replaced too: the game's client writes one so (ApiClient.cs, Escape leaves it as it is), and json.loads
    refuses it in a string. Any other text that json.loads refuses is refused after this as well: U+FFFD is
    written as its three bytes and not as an escape, which behind a stray backslash would make JSON of a text that
    is none."""
    text = _stx_utf8(body)
    if text is None or not (b"\x00" in text or _stx_raw_half(text) or _stx_escape_holds(text)):
        return body
    text, out = text.replace(b"\\\\", b"\xff\xff"), _stx_BytesIO()
    for part in _stx_slices(text):
        part = _STX_HELD.sub(b"\xef\xbf\xbd", part).replace(b"\x00", b"\xef\xbf\xbd")
        out.write(part.replace(b"\xff", b"\\"))         # byte by byte: a cut may stand between the two
    return out.getvalue()


def _stx_report(body: bytes) -> bytes:
    """What the route of a finished game's report reads in place of body: stx_mended(body), or body itself when
    json.loads refuses that too. So the answer to a report that is no JSON names the place of its fault in the
    text that was sent."""
    mended = stx_mended(body)
    if mended is not body:
        try:
            _stx_json.loads(mended)
        except (ValueError, RecursionError):
            return body
    return mended


def _stx_json_type(content_type) -> bool:
    """True when FastAPI 0.115 parses a body with this Content-Type as JSON: none, or what the same calls as
    its get_request_handler makes of it are "application" and "json" or "<anything>+json"."""
    if not content_type:
        return True
    message = _stx_Message()
    message["content-type"] = content_type
    minor = message.get_content_subtype()
    return message.get_content_maintype() == "application" and (minor == "json" or minor.endswith("+json"))


def _stx_route(scope):
    """The route this request goes to, as the router finds it (the first whose path and method match), or
    None."""
    from starlette.routing import Match as _stx_Match
    for route in getattr(getattr(scope.get("app"), "router", None), "routes", ()):
        methods = getattr(route, "methods", None)
        if methods and scope.get("method") not in methods:
            continue                    # Route.matches' own condition for a partial match, without its pattern
        try:
            match, _child = route.matches(scope)
        except Exception:
            continue
        if match == _stx_Match.FULL:
            return route
    return None


def _stx_address_holds(scope) -> bool:
    """Whether the decoded path or the query of this request holds such text. No lone surrogate can come out of a
    query, which Starlette decodes with replacement, so its raw bytes answer."""
    raw_query = scope.get("query_string", b"")
    return b"%00" in raw_query or b"\x00" in raw_query or not stx_text_ok(scope.get("path", ""))


def _stx_address_field(request, route):
    """The first parameter of this route, its dependencies' included, for which the request's path or query sends
    such text: "path", or the query parameter's name. None when there is none: what no parameter takes is read by
    the route's own code or by nothing."""
    from fastapi.dependencies.utils import get_flat_dependant as _stx_get_flat_dependant
    if getattr(route, "dependant", None) is None:
        return None                     # no route takes the request, or one that is not FastAPI's
    declared = _stx_get_flat_dependant(route.dependant)
    _match, child = route.matches(request.scope)
    for parameter in declared.path_params:
        value = child["path_params"].get(parameter.alias)
        if isinstance(value, str) and not stx_text_ok(value):
            return "path"
    names = {parameter.alias for parameter in declared.query_params}
    for name, value in request.query_params.multi_items():
        if name in names and not stx_text_ok(value):
            return name
    return None


async def _stx_behind_read_gate(request, route, field):
    """The 422 that names this field of the path or the query, unless the read gate of the route refuses the
    request: then that refusal, as today. The gate (read_gate.read_gate) is the first dependency of every GET
    route, and FastAPI holds a declared parameter to its bounds only after a route's dependencies have run. The
    answer to a read that the gate marks no-store says so too."""
    import read_gate as _stx_read_gate
    from fastapi import HTTPException as _stx_HTTPException
    headers = None
    # ru U37: a route that states the headers of its own refusals (the cheat tab's: no-store on every answer)
    # has them on each answer made here for it, the gate's refusal and the 422, whatever the gate's mode
    own = getattr(route, "stx_refusal_headers", None)
    own = dict(own) if isinstance(own, dict) else {}
    gate = _stx_read_gate.read_gate
    if any(getattr(d, "dependency", None) is gate for d in getattr(route, "dependencies", None) or ()):
        request.scope["route"] = route          # where the router puts it, and where the gate looks for it
        try:
            await gate(request)
        except _stx_HTTPException as refused:
            return _stx_answer(refused.status_code, refused.detail, dict(refused.headers or {}, **own) or None)
        if getattr(request.state, "read_gate_no_store", False):
            headers = {"Cache-Control": _stx_read_gate.NO_STORE}
    return _stx_answer(422, stx_detail(field), dict(headers or {}, **own) or None)


async def stx_refusal(request):
    """The edge's answer for this request, or None when it goes on (see the module's docstring). A client
    that goes away while its body is read gets FastAPI's own 400 for that."""
    from starlette.requests import ClientDisconnect as _stx_ClientDisconnect
    # No GET or HEAD route has a body model (test_storable_text_gate.py).
    by_json = request.method not in ("GET", "HEAD") and _stx_json_type(request.headers.get("content-type"))
    held = _stx_address_holds(request.scope)
    if not (by_json or held):
        return None
    route = _stx_route(request.scope)
    field = _stx_address_field(request, route) if held else None
    if field is not None:
        return await _stx_behind_read_gate(request, route, field)
    if not by_json or getattr(route, "body_field", None) is None:
        return None                     # no route takes it (a 404 or a 405), or FastAPI does not read its body
    key = (request.method, route.path)
    if key in STX_OWN_BODY:
        return None
    try:
        body = await request.body()
    except _stx_ClientDisconnect:
        return _stx_answer(400, STX_BODY_ERROR_DETAIL)
    if key in STX_MENDED:
        request._body = _stx_report(body)       # what Starlette's http middleware hands on to the route
        return None
    if not stx_body_holds(body):
        return None
    try:
        doc = _stx_json.loads(body)
    except (ValueError, RecursionError):
        return None                     # the route answers a body it cannot parse as it does today
    if len(body) > STX_NAME_MAX:
        return _stx_answer(422, stx_detail("body"))
    field = stx_first_unstorable(doc, _STX_EXEMPT_INDEX.get(key, frozenset()))
    return None if field is None else _stx_answer(422, stx_detail(field))


async def stx_gate(request, call_next):
    """call_next(request), unless stx_refusal answers first."""
    refusal = await stx_refusal(request)
    if refusal is not None:
        return refusal
    return await call_next(request)


def stx_is_mended(scope) -> bool:
    """True when the router sent the request of this scope to a route in STX_MENDED."""
    return (scope.get("method"), getattr(scope.get("route"), "path", None)) in STX_MENDED


def stx_backstop_key(exc) -> bool:
    """True when exc (a sqlalchemy DBAPIError) carries, through its .orig and __cause__ links (at most 8), an
    asyncpg error that is SQLSTATE 22021 (the server's refusal of a NUL), SQLSTATE 22P05 (its refusal of a NUL
    that a jsonb cast finds escaped in the text) or whose own cause is a UnicodeEncodeError (the bind encoder's
    refusal of a lone surrogate). Every other error: False."""
    todo, seen = [exc], 0
    while todo and seen < 8:
        link = todo.pop()
        seen += 1
        if type(link).__module__.split(".")[0] == "asyncpg":
            if getattr(link, "sqlstate", None) in ("22021", "22P05"):
                return True
            if isinstance(link.__cause__, UnicodeEncodeError):
                return True
        for nxt in (getattr(link, "orig", None), link.__cause__):
            if nxt is not None:
                todo.append(nxt)
    return False
