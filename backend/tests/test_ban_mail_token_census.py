"""BAN-MAIL-1 (BAN-R1, RULING-BAN-MAIL-T0 section 5 M2): a ban token is read by three routes and minted by a fourth.

Source census, over every module of backend/api (AST; docstrings and comments are not code):
- the header literal X-Ban-Token stands in main._ban_caller and in read_gate's presence count alone;
- the table literal ban_sessions stands in the mint (main._ban_mint and its spacing read
  main._BAN_MINT_WAIT_SQL), the reader (main._ban_caller), the account deletion (main.delete_player_data) and
  the model (models.BanSession) alone;
- _ban_caller is called by exactly the three ban routes, and names no steam_sessions.
Plants (a fifth route calling _ban_caller; a second reader of the header; _ban_caller reading steam_sessions)
each turn the census red; the census of the tree as it stands is the control.

Live sweep, on the read gate's production-shaped schema (read_gate_pg_harness): every route of app.routes but
the three readers, called with a VALID request (every required path, query and header parameter and the body
built from the route's own schema; no answer is a validation 422) carrying a valid ban token as X-Ban-Token, and
again with it as X-Session-Token, answers as it does with a never-minted token of the same shape in that same
header (status and body), with STEAM_AUTH_ENFORCE on and off, the Steam key set (so with the switch on the soft
session is enforced; Steam's check and the one outbound GET are stand-ins) and the read gate in off, log and
enforce. Each ask starts from empty rate buckets. A route whose two decoy answers differ (its own clock or
counter) is held to its status. The three readers, swept the same way, are the positive control: each answers
otherwise with the token. MUTANT: another route's handler calling _ban_caller first (the sign-in, a mail read)
turns the sweep red under both switch values.
Identities are synthetic.
"""
from __future__ import annotations

import ast
import glob
import hashlib
import inspect
import json
import os
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.routing import APIRoute

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
sys.path.insert(0, API)
sys.path.insert(0, HERE)

import read_gate_pg_harness as PG  # noqa: E402
import read_gate_testkit as K  # noqa: E402
import main  # noqa: E402

READERS = {("GET", "/api/v1/ban/me"), ("GET", "/api/v1/ban/appeal"), ("POST", "/api/v1/ban/appeal")}
READER_FUNCS = {"ban_me", "ban_appeal_thread", "ban_appeal_send"}
HEADER_OWNERS = {("main", "_ban_caller"), ("read_gate", "_presence_class")}
TABLE_OWNERS = {("main", "_ban_mint"), ("main", "_BAN_MINT_WAIT_SQL"), ("main", "_ban_caller"),
                ("main", "delete_player_data"), ("models", "BanSession")}
_HEADER = re.compile(r"x-ban-token", re.I)
_TABLE = re.compile(r"\bban_sessions\b")


def _sources():
    return {os.path.splitext(os.path.basename(p))[0]: open(p, encoding="utf-8").read()
            for p in sorted(glob.glob(os.path.join(API, "*.py")))}


def _docstrings(tree):
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                out.add(id(first.value))
    return out


def _owner_of(stmt):
    if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return stmt.name
    if isinstance(stmt, ast.Assign) and stmt.targets and isinstance(stmt.targets[0], ast.Name):
        return stmt.targets[0].id
    if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
        return stmt.target.id
    return "<module line %d>" % stmt.lineno


def census(sources):
    """(header owners, table owners, callers of _ban_caller, whether _ban_caller names steam_sessions), over
    the modules of `sources` (backend/api/*.py: the census's scope; no other module serves a route). Any other
    reference to _ban_caller -- an alias import, or its name as a string (getattr) -- and either word split
    across a concatenation or an f-string fails, naming it (FIX2 section 4)."""
    header, table, callers, steam = set(), set(), set(), False
    odd = []
    for mod, src in sources.items():
        tree = ast.parse(src)
        docs = _docstrings(tree)
        for stmt in tree.body:
            owner = _owner_of(stmt)
            for node in ast.walk(stmt):
                if isinstance(node, ast.alias) and node.name.split(".")[-1] == "_ban_caller":
                    odd.append("%s %s: an import of _ban_caller" % (mod, owner))
                if isinstance(node, ast.Constant) and node.value == "_ban_caller":
                    odd.append("%s %s: the string '_ban_caller'" % (mod, owner))
                parts = None
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                    parts = [x.value for x in (node.left, node.right) if isinstance(x, ast.Constant)
                             and isinstance(x.value, str)]
                elif isinstance(node, ast.JoinedStr):
                    parts = [x.value for x in node.values if isinstance(x, ast.Constant) and isinstance(x.value, str)]
                if parts and len(parts) > 1:
                    joined = "".join(parts)
                    if (_HEADER.search(joined) or _TABLE.search(joined)) and not any(
                            _HEADER.search(p) or _TABLE.search(p) for p in parts):
                        odd.append("%s %s: a word split across %s" % (mod, owner, type(node).__name__))
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                    if _HEADER.search(node.value):
                        header.add((mod, owner))
                    if _TABLE.search(node.value):
                        table.add((mod, owner))
                    if mod == "main" and owner == "_ban_caller" and "steam_sessions" in node.value:
                        steam = True
                if isinstance(node, ast.Name) and node.id == "_ban_caller" and owner != "_ban_caller":
                    callers.add((mod, owner))
                if isinstance(node, ast.Attribute) and node.attr == "_ban_caller":
                    callers.add((mod, owner))
    assert not odd, ("the census meets a form it does not read", odd)
    return header, table, callers, steam


def census_failures(sources):
    header, table, callers, steam = census(sources)
    bad = []
    if header != HEADER_OWNERS:
        bad.append("X-Ban-Token stands in %s" % sorted(header))
    if table != TABLE_OWNERS:
        bad.append("ban_sessions stands in %s" % sorted(table))
    if callers != {("main", f) for f in READER_FUNCS}:
        bad.append("_ban_caller is named by %s" % sorted(callers))
    if steam:
        bad.append("_ban_caller names steam_sessions")
    return bad


def test_the_source_census_holds():
    assert census_failures(_sources()) == []


_PLANT_ROUTE = '''

@app.get("/api/v1/zz-plant")
async def zz_plant(request: Request, db: AsyncSession = Depends(get_db)):
    return await _ban_caller(request, db)
'''
_PLANT_HEADER = '''

async def zz_plant_header(request):
    return request.headers.get("x-ban-token")
'''


@pytest.mark.parametrize("plant", ["fifth_route", "second_header_reader", "caller_reads_steam_sessions"])
def test_each_plant_turns_the_census_red(plant):
    src = _sources()
    assert census_failures(src) == []                     # control: the tree as it stands
    if plant == "fifth_route":
        src["main"] += _PLANT_ROUTE
    elif plant == "second_header_reader":
        src["auto_logs"] = src.get("auto_logs", "") + _PLANT_HEADER
    else:
        old = '"SELECT steam_id, ban_id FROM ban_sessions WHERE token_hash = :th AND expires_at > clock_timestamp()"'
        assert src["main"].count(old) == 1
        src["main"] = src["main"].replace(old, old[:-1] + ' AND EXISTS (SELECT 1 FROM steam_sessions)"')
    assert census_failures(src), plant


_UNREAD = {"an alias import": "\nfrom main import _ban_caller as _bc\n",
           "the reader's name as a string": "\n_X = getattr(object, '_ban_caller', None)\n",
           "the table's word split": "\n_Y = 'ban_' + 'sessions'\n",
           "the header's word in an f-string": "\n_Z = f'X-Ban{_e}-Token'\n"}


@pytest.mark.parametrize("plant", [None] + sorted(_UNREAD))
def test_a_reference_the_census_does_not_read_fails_naming_it(plant):
    """FIX2 section 4: each plant is a form the census does not read; it fails naming the form. Control: none."""
    src = _sources()
    if plant is None:
        assert census(src)
        return
    src["auto_logs"] = src.get("auto_logs", "") + _UNREAD[plant]
    with pytest.raises(AssertionError, match="a form it does not read"):
        census(src)


# -- the live sweep ---------------------------------------------------------------------------------------------

BANNED_ID = "76561190000004391"      # synthetic
ADMIN_ID = "76561190000004392"       # synthetic
TOKEN = "bmail-census-ban-token-" + "c" * 24
# the same shape, never minted: each arm sets the live token against this one in the SAME header, so the
# sweep measures what the token's being a live ban token changes, not what any token in that header changes
# (an unknown session token is 401 with its own detail on every session route, whatever its value)
DECOY = "bmail-census-ban-token-" + "d" * 24
_FILL_STEAM = "76561190000004393"    # synthetic
_FILL_UUID = "00000000-0000-4000-8000-0000000004aa"
# the appeal's body passes validation, so the token decides its answer (an empty body is 422 either way)
_BODY = {"/api/v1/ban/appeal": {"subject": "census", "body": "census", "idempotency_key": "%032x" % 7}}


def _string(name, s):
    """A string the field's own constraints admit: by its name first (a Steam id, a uuid), else the first
    candidate that meets its pattern, its format and its lengths."""
    low = name.lower()
    lo, hi = s.get("minLength", 0), s.get("maxLength", 10 ** 6)
    if s.get("format") == "uuid":
        return _FILL_UUID
    if s.get("format") == "date-time":
        return "2026-01-01T00:00:00Z"
    if s.get("format") == "date":
        return "2026-01-01"
    named = []
    if "steam" in low:
        named.append(_FILL_STEAM)
    if low.endswith("id") or "uuid" in low:
        named += [_FILL_UUID, _FILL_STEAM]
    if "hex" in low or "sig" in low or "hash" in low:
        named.append("ab" * 32)
    if "version" in low:
        named.append(K.LIVE_VERSION)
    if "key" in low:
        named.append("%032x" % 7)
    for c in named + ["census", "x", "1", "ab", _FILL_STEAM, _FILL_UUID, "a" * max(lo, 1)]:
        if lo <= len(c) <= hi and (not s.get("pattern") or re.search(s["pattern"], c)):
            return c
    return "a" * max(lo, 1)


def _example(s, defs, name=""):
    """A value the JSON schema `s` admits, with only the required members of an object."""
    if "$ref" in s:
        return _example(defs[s["$ref"].split("/")[-1]], defs, name)
    for many in ("anyOf", "oneOf", "allOf"):
        if many in s:
            options = [o for o in s[many] if o.get("type") != "null"] or s[many]
            return _example(options[0], defs, name)
    if "const" in s:
        return s["const"]
    if "enum" in s:
        return s["enum"][0]
    t = s.get("type")
    if t == "object":
        props = s.get("properties", {})
        return {k: _example(v, defs, k) for k, v in props.items() if k in s.get("required", [])}
    if t == "array":
        return [_example(s.get("items", {}), defs, name) for _ in range(s.get("minItems", 0))]
    if t in ("integer", "number"):
        v = s.get("minimum", s["exclusiveMinimum"] + 1 if "exclusiveMinimum" in s else 1)
        v = min(v, s.get("maximum", v), s["exclusiveMaximum"] - 1 if "exclusiveMaximum" in s else v)
        return int(v) if t == "integer" else float(v)
    if t == "boolean":
        return False
    if t == "string":
        return _string(name, s)
    return "x" if t is None and not s else None


def _field_value(field):
    """A value of one request parameter (path, query or header), its Query/Path/Header constraints applied."""
    from typing import Annotated
    from pydantic import TypeAdapter
    schema = TypeAdapter(Annotated[field.field_info.annotation, field.field_info]).json_schema()
    return _example(schema, schema.get("$defs", {}), field.alias or field.name)


def _request(route, method):
    """(url, params, headers, json) of a VALID request to the route: every required path, query and header
    parameter filled from its own constraints, the body from its model's schema (only its required members)."""
    d = route.dependant
    url = route.path
    for p in d.path_params:
        url = url.replace("{%s}" % p.name, str(_field_value(p)))
    url = re.sub(r"\{([^}]+)\}", "x", url)
    params = {q.alias: _field_value(q) for q in d.query_params if q.required}
    heads = {h.alias.replace("_", "-"): str(_field_value(h)) for h in d.header_params if h.required}
    body = None
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        if route.path in _BODY:
            body = _BODY[route.path]
        elif route.body_field is not None:
            from pydantic import TypeAdapter
            schema = TypeAdapter(route.body_field.field_info.annotation).json_schema()
            body = _example(schema, schema.get("$defs", {}))
        elif method != "DELETE":
            body = {}
    return url, params, heads, body


def _calls(routes):
    out = []
    for r in routes:
        if not isinstance(r, APIRoute) or not r.path.startswith("/api/"):
            continue
        for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
            out.append((m, r.path))
    return sorted(set(out))


def _route(method, path):
    found = [r for r in main.app.routes if isinstance(r, APIRoute) and r.path == path and method in r.methods]
    assert len(found) == 1, (method, path)
    return found[0]


def _fresh_buckets():
    # each ask starts from empty rate buckets and motion latches: a bucket spent by an earlier ask (the sweep
    # sends six per route, a parametrised run four times over) answers 429 or 503 for a reason of its own
    main._RL_BUCKETS.clear()
    main._RL_MOTION_LATCH.clear()


def _refused_by_validation(answer):
    """FastAPI's own refusal of a request its schema does not admit: 422 with a LIST of errors as detail. A
    handler's own 422 (a string or object detail) means the handler ran."""
    if answer[0] != 422:
        return False
    try:
        return isinstance(json.loads(answer[1]).get("detail"), list)
    except Exception:
        return False


def sweep(client, calls):
    """(moved, invalid): the calls whose answer with the ban token (as X-Ban-Token, or as X-Session-Token) is
    not the answer with a never-minted token of the same shape in the same header, and the calls FastAPI's
    validation refused with the decoy."""
    moved, invalid = [], []
    for method, path in calls:
        url, params, heads, js = _request(_route(method, path), method)

        def ask(extra):
            _fresh_buckets()
            r = client.request(method, url, params=params, json=js, headers=K.headers(**dict(heads, **extra)))
            return r.status_code, r.content
        for label, header in (("ban", "X-Ban-Token"), ("session", "X-Session-Token")):
            before = ask({header: DECOY})
            got = ask({header: TOKEN})
            after = ask({header: DECOY})
            if label == "ban" and _refused_by_validation(before):
                invalid.append((method, path, before[1][:160]))
            if before == after:
                if got != before:
                    moved.append((method, path, label, before[0], got[0]))
            elif got[0] not in (before[0], after[0]):
                moved.append((method, path, label, before[0], got[0]))
    return moved, invalid


def _record_entry(monkeypatch):
    """Every route's handler, wrapped to note (method set, path) when it runs; the coroutine-ness kept, since
    FastAPI chose how to call it when the route was built."""
    import functools
    seen = set()
    for r in main.app.routes:
        if not isinstance(r, APIRoute):
            continue
        orig = r.dependant.call
        if inspect.iscoroutinefunction(orig):
            async def wrapper(*a, __o=orig, __k=r.path, **kw):
                seen.add(__k)
                return await __o(*a, **kw)
        else:
            def wrapper(*a, __o=orig, __k=r.path, **kw):
                seen.add(__k)
                return __o(*a, **kw)
        monkeypatch.setattr(r.dependant, "call", functools.wraps(orig)(wrapper))
    return seen


def _calls_ban_caller(monkeypatch, method, path):
    """The MUTANT: the route's handler, its first statement (after the docstring) `await _ban_caller(request,
    db)`, compiled with main's globals and set as the callable the route calls."""
    import textwrap
    route = _route(method, path)
    fn = inspect.unwrap(route.dependant.call)
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    f = tree.body[0]
    f.decorator_list = []
    assert {"request", "db"} <= {a.arg for a in f.args.args + f.args.kwonlyargs}, (method, path)
    doc = isinstance(f.body[0], ast.Expr) and isinstance(f.body[0].value, ast.Constant)
    f.body.insert(1 if doc else 0,
                  ast.parse("async def _f():\n    await _ban_caller(request, db)\n").body[0].body[0])
    ast.fix_missing_locations(tree)
    ns = {}
    exec(compile(tree, "<census mutant of %s>" % f.name, "exec", dont_inherit=True), main.__dict__, ns)
    monkeypatch.setattr(route.dependant, "call", ns[f.name])


@pytest.fixture(scope="module")
def lane():
    PG.require_live_pg()
    return PG.shared_lane()


async def _no_steam(*a, **k):
    return None, "census_no_steam"


def _no_network(*a, **k):
    raise RuntimeError("the census makes no outbound request")


@pytest.fixture
def client(lane, monkeypatch):
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", K.ADMIN_SECRET)
    monkeypatch.setenv("API_SECRET_KEY", K.INTERNAL_KEY)
    # the Steam key SET (synthetic), as production: with STEAM_AUTH_ENFORCE on, the soft session binds (an
    # unknown session token is refused). Nothing leaves the process: Steam's ticket check answers "not
    # verified", and the one outbound GET raises.
    monkeypatch.setenv("STEAM_WEB_API_KEY", "bmail-census-steam-key")
    monkeypatch.setattr(main, "_steam_ticket_check", _no_steam)
    monkeypatch.setattr(main, "_steam_http_get_json", _no_network)
    now = datetime.now(timezone.utc)
    lane.execute("INSERT INTO admin_users (steam_id, notes) VALUES ($1, 'ban mail census admin') "
                 "ON CONFLICT DO NOTHING", ADMIN_ID)
    lane.execute("INSERT INTO players (id, steam_id, display_name) VALUES ($1, $2, 'bmail-census') "
                 "ON CONFLICT DO NOTHING", uuid.uuid4(), BANNED_ID)
    lane.execute("DELETE FROM ban_sessions WHERE steam_id = $1", BANNED_ID)
    lane.execute("DELETE FROM player_bans WHERE steam_id = $1", BANNED_ID)
    ban = uuid.uuid4()
    lane.execute("INSERT INTO player_bans (id, steam_id, reason, banned_by_steam_id, banned_at, expires_at) "
                 "VALUES ($1, $2, 'census', $3, $4, $5)", ban, BANNED_ID, ADMIN_ID, now, now + timedelta(days=2))
    lane.execute("INSERT INTO ban_sessions (steam_id, token_hash, ban_id, issued_at, expires_at) "
                 "VALUES ($1, $2, $3, $4, $5)", BANNED_ID, hashlib.sha256(TOKEN.encode()).hexdigest(), ban,
                 now, now + timedelta(hours=20))
    K.reset_gate()
    yield lane.client(monkeypatch)
    lane.execute("DELETE FROM runtime_settings WHERE key = 'read_gate_mode'")
    lane.execute("DELETE FROM ban_sessions WHERE steam_id = $1", BANNED_ID)
    lane.execute("DELETE FROM player_bans WHERE steam_id = $1", BANNED_ID)
    K.reset_gate()


def _mode(lane, mode):
    lane.execute("INSERT INTO runtime_settings (key, value) VALUES ('read_gate_mode', $1) "
                 "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", mode)
    K.reset_gate()


def _enforcing():
    """Whether the soft session is enforced for this request shape, by main's own reading."""
    armed = os.getenv("STEAM_AUTH_ENFORCE", "").strip().lower() in ("1", "true", "yes", "on")
    return armed and bool(os.getenv("STEAM_WEB_API_KEY")) and \
        main._parse_version(K.LIVE_VERSION) >= main._parse_version(main.STEAM_AUTH_MIN_VERSION)


@pytest.mark.parametrize("enforce", ["1", "0"])
@pytest.mark.parametrize("mode", ["off", "log", "enforce"])
def test_no_other_route_answers_otherwise_with_a_ban_token(lane, client, monkeypatch, mode, enforce):
    monkeypatch.setenv("STEAM_AUTH_ENFORCE", enforce)
    assert _enforcing() is (enforce == "1")
    _mode(lane, mode)
    entered = _record_entry(monkeypatch)
    calls = _calls(main.app.routes)
    readers = [c for c in calls if c in READERS]
    assert sorted(readers) == sorted(READERS)
    moved, invalid = sweep(client, [c for c in calls if c not in READERS])
    assert moved == [], moved
    # every request is VALID: none is refused by validation, so each reaches the dependencies and, unless one
    # of them refuses it, its handler
    assert invalid == [], invalid
    # the mutant routes' handlers run; a mail read only outside enforce, where the read gate refuses a request
    # without a player credential before routing
    reached = {p for _m, p in MUTANT_ROUTES if mode != "enforce" or not p.startswith("/api/v1/mail/")}
    assert reached <= entered, sorted(reached - entered)
    # positive control: the three readers answer otherwise with the ban token as X-Ban-Token
    control = {(m, p) for m, p, label, _b, _g in sweep(client, readers)[0] if label == "ban"}
    assert control == READERS, sorted(control)


# routes whose handlers take `request` and `db` and run in the sweep: the sign-in Codex named, a mail read
MUTANT_ROUTES = [("POST", "/api/v1/auth/steam"), ("GET", "/api/v1/mail/status")]


@pytest.mark.parametrize("enforce", ["1", "0"])
@pytest.mark.parametrize("route", MUTANT_ROUTES, ids=lambda r: "%s %s" % r)
def test_another_handler_calling_the_ban_reader_turns_the_sweep_red(lane, client, monkeypatch, route, enforce):
    """MUTANT: the handler of a route outside the three readers calls _ban_caller first; the sweep (valid
    requests, the soft session enforced or not) finds that route answering otherwise with the ban token.
    Control: the same route swept without the mutant does not move."""
    monkeypatch.setenv("STEAM_AUTH_ENFORCE", enforce)
    _mode(lane, "log")
    assert sweep(client, [route])[0] == []                   # control
    _calls_ban_caller(monkeypatch, *route)
    moved = {(m, p) for m, p, label, _b, _g in sweep(client, [route])[0] if label == "ban"}
    assert moved == {route}, moved
