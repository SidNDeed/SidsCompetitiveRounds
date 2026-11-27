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
the three readers, called with a valid ban token as X-Ban-Token, and again with it as X-Session-Token, answers
as it does with a never-minted token of the same shape in that same header (status and body), with
STEAM_AUTH_ENFORCE on and off and the read gate in off, log and enforce. Each ask starts from empty rate
buckets. A route whose two decoy answers differ (its own clock or counter) is held to its status. The three
readers, swept the same way, are the positive control: each answers otherwise with the token.
Identities are synthetic.
"""
from __future__ import annotations

import ast
import glob
import hashlib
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
    """(header owners, table owners, callers of _ban_caller, whether _ban_caller names steam_sessions)."""
    header, table, callers, steam = set(), set(), set(), False
    for mod, src in sources.items():
        tree = ast.parse(src)
        docs = _docstrings(tree)
        for stmt in tree.body:
            owner = _owner_of(stmt)
            for node in ast.walk(stmt):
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
        old = '"SELECT steam_id, ban_id FROM ban_sessions WHERE token_hash = :th AND expires_at > NOW()"'
        assert src["main"].count(old) == 1
        src["main"] = src["main"].replace(old, old[:-1] + ' AND EXISTS (SELECT 1 FROM steam_sessions)"')
    assert census_failures(src), plant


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


def _url(path):
    def one(m):
        name = m.group(1).split(":")[0]
        if "steam" in name:
            return _FILL_STEAM
        if name.endswith("id") or "uuid" in name:
            return _FILL_UUID
        return "x"
    return re.sub(r"\{([^}]+)\}", one, path)


def _calls(routes):
    out = []
    for r in routes:
        if not isinstance(r, APIRoute) or not r.path.startswith("/api/"):
            continue
        for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
            out.append((m, r.path))
    return sorted(set(out))


def _fresh_buckets():
    # each ask starts from empty rate buckets and motion latches: a bucket spent by an earlier ask (the sweep
    # sends four per route, a parametrised run six times over) answers 429 or 503 for a reason of its own
    main._RL_BUCKETS.clear()
    main._RL_MOTION_LATCH.clear()


def sweep(client, calls):
    """The calls whose answer with the ban token (as X-Ban-Token, or as X-Session-Token) is not the answer with
    a never-minted token of the same shape in the same header."""
    moved = []
    for method, path in calls:
        url = _url(path)
        js = _BODY.get(path, {}) if method in ("POST", "PUT", "PATCH") else None

        def ask(extra):
            _fresh_buckets()
            r = client.request(method, url, json=js, headers=K.headers(**extra))
            return r.status_code, r.content
        for label, header in (("ban", "X-Ban-Token"), ("session", "X-Session-Token")):
            before = ask({header: DECOY})
            got = ask({header: TOKEN})
            after = ask({header: DECOY})
            if before == after:
                if got != before:
                    moved.append((method, path, label, before[0], got[0]))
            elif got[0] not in (before[0], after[0]):
                moved.append((method, path, label, before[0], got[0]))
    return moved


@pytest.fixture(scope="module")
def lane():
    PG.require_live_pg()
    return PG.shared_lane()


@pytest.fixture
def client(lane, monkeypatch):
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", K.ADMIN_SECRET)
    monkeypatch.setenv("API_SECRET_KEY", K.INTERNAL_KEY)
    monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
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


@pytest.mark.parametrize("enforce", ["1", "0"])
@pytest.mark.parametrize("mode", ["off", "log", "enforce"])
def test_no_other_route_answers_otherwise_with_a_ban_token(lane, client, monkeypatch, mode, enforce):
    monkeypatch.setenv("STEAM_AUTH_ENFORCE", enforce)
    _mode(lane, mode)
    calls = _calls(main.app.routes)
    readers = [c for c in calls if c in READERS]
    assert sorted(readers) == sorted(READERS)
    moved = sweep(client, [c for c in calls if c not in READERS])
    assert moved == [], moved
    # positive control: the three readers answer otherwise with the ban token as X-Ban-Token
    control = {(m, p) for m, p, label, _b, _g in sweep(client, readers) if label == "ban"}
    assert control == READERS, sorted(control)
