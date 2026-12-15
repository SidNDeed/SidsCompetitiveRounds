"""ZERO-BYTE-1: admin read routes refuse a caller-sent value no text bind can carry before any statement binds it.

A NUL character (PostgreSQL text holds none) or a lone surrogate (no UTF-8 encoding) sent as one of these values
reached a statement that bound it as text, and the route answered 500. Now:
  * the admin bug list (status, severity, kind), the four evidence views (stable_game_key) and the quarantine
    triage cursor (after_mode) refuse such a value with 422 "<field> is not storable text", by
    main._query_text_or_422 (the test of main._pg_text_ok, as the admin-actions action filter uses);
  * each check stands AFTER the route's admin gate, so every non-admin or unsigned caller keeps today's 403, and
    BEFORE the first statement that binds the value. The triage cursor is the exception by its own form: its other
    422s already come before the gate, and the new check joins them there;
  * the chat moderator scope gives no authority to a caller id outside the moderation target's domain
    (main._mod_target_ok) and binds none: (None, None) before any read, which every caller turns into 403.

The routes are called directly with the database scripted (every statement recorded) and the admin gate stubbed,
the pattern of test_chat_mute_target.py. Each check has a negative control: a copy of its function with the check's
line removed, built from main.py's source, under which the same value reaches a statement (or the view) instead.
The live half (A1_TEST_PG_DSN) proves the premise on PostgreSQL itself: a text bind of each such value fails."""
import asyncio
import datetime
import inspect
import os
import types
import uuid

import pytest
from fastapi import HTTPException

import main

DSN = os.environ.get("A1_TEST_PG_DSN")
live = pytest.mark.skipif(not DSN, reason="A1_TEST_PG_DSN unset; live-Postgres check")

ADMIN, MOD = "76561198000000009", "76561198000000007"   # invented ids
# no text bind can carry these: a NUL, alone and inside a value, and lone surrogates
UNBINDABLE = ("\x00", "open\x00", "\ud800", "g\udfff")
CARRIED = ("open", "", "ALL", "photon_1", "ü", "￾")   # a text bind carries each of these


def _detail(field):
    return f"{field} is not storable text"


class _Res:
    def __init__(self, rows=()):
        self._rows = list(rows)

    def mappings(self):
        return self

    def scalars(self):
        return self

    def all(self):
        return list(self._rows)

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar(self):
        return self._rows[0] if self._rows else None

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None


class _Db:
    """Records every statement with its binds; a statement holding a key of `rows` answers those rows."""

    def __init__(self, rows=None):
        self.log, self._rows = [], dict(rows or {})

    async def execute(self, stmt, params=None):
        sql = str(stmt)
        self.log.append((sql, dict(params or {})))
        return _Res(next((v for k, v in self._rows.items() if k in sql), ()))

    async def commit(self):
        self.log.append(("COMMIT", {}))

    async def rollback(self):
        pass

    def binds(self):
        return [v for _sql, p in self.log for v in p.values()]


def _refused(coro):
    with pytest.raises(HTTPException) as ex:
        asyncio.run(coro)
    return ex.value.status_code, ex.value.detail


def _source(fn):
    src = inspect.getsource(fn)
    for head in ("async def %s(" % fn.__name__, "def %s(" % fn.__name__):
        if head in src:
            return src[src.index(head):]             # a route's decorator would register the copy as a route
    raise AssertionError(fn.__name__)


def _without(fn, cut):
    """A copy of fn, built from main.py's source, with the one occurrence of `cut` (a check and its separator on a
    joined line) removed. Built after the test's monkeypatches, so the copy reads the same stand-ins as the real
    function."""
    src = _source(fn)
    assert src.count(cut) == 1, (fn.__name__, cut, src.count(cut))
    ns = dict(vars(main))
    exec(compile(src.replace(cut, ""), "<%s without %r>" % (fn.__name__, cut), "exec"), ns)
    return ns[fn.__name__]


# ---------------------------------------------------------------- the helper

def test_the_helper_refuses_what_a_text_bind_cannot_carry_and_passes_the_rest():
    for bad in UNBINDABLE:
        assert main._pg_text_ok(bad) is False, repr(bad)
        with pytest.raises(HTTPException) as ex:
            main._query_text_or_422(bad, "status")
        assert (ex.value.status_code, ex.value.detail) == (422, _detail("status")), repr(bad)
    assert main._query_text_or_422(None, "status") is None
    for good in CARRIED:
        assert main._query_text_or_422(good, "kind") == good, repr(good)


# ---------------------------------------------------------------- Z2: the admin bug list

BUG_FIELDS = ("status", "severity", "kind")


def _bug_gate(monkeypatch, admin=True, signed=True):
    async def _is_admin(db, steam_id):
        return admin
    monkeypatch.setattr(main, "_is_admin", _is_admin)
    monkeypatch.setattr(main, "_verify_admin_hmac", lambda *a, **k: signed)


def _bug_list(route, db, field, value):
    args = {f: None for f in BUG_FIELDS}
    args[field] = value
    return route(admin_steam_id=ADMIN, hmac_signature="sig", limit=50, offset=0, db=db, **args)


@pytest.mark.parametrize("field", BUG_FIELDS)
def test_z2_the_bug_list_refuses_each_filter_no_text_bind_can_carry_before_any_statement(monkeypatch, field):
    _bug_gate(monkeypatch)
    for bad in UNBINDABLE:
        db = _Db()
        assert _refused(_bug_list(main.list_bug_reports, db, field, bad)) == (422, _detail(field)), repr(bad)
        assert db.log == [], (field, repr(bad), db.log)
    db = _Db()                                       # control: the same value without the NUL is bound, as today
    assert asyncio.run(_bug_list(main.list_bug_reports, db, field, "open")) == {"reports": []}
    assert len(db.log) == 1 and "open" in db.binds(), db.log


@pytest.mark.parametrize("admin,signed,detail", [(False, True, "Not an admin"),
                                                 (True, False, "Invalid admin signature")])
def test_z2_the_admin_gate_answers_first(monkeypatch, admin, signed, detail):
    _bug_gate(monkeypatch, admin=admin, signed=signed)
    for field in BUG_FIELDS:
        db = _Db()
        assert _refused(_bug_list(main.list_bug_reports, db, field, "open\x00")) == (403, detail), field


BUG_CUTS = {"status": '_query_text_or_422(status, "status"); ',
            "severity": '_query_text_or_422(severity, "severity"); ',
            "kind": '; _query_text_or_422(kind, "kind")'}


@pytest.mark.parametrize("field", BUG_FIELDS)
def test_z2_negative_control_without_its_check_the_value_reaches_the_statement(monkeypatch, field):
    _bug_gate(monkeypatch)
    route = _without(main.list_bug_reports, BUG_CUTS[field])
    db = _Db()
    assert asyncio.run(_bug_list(route, db, field, "open\x00")) == {"reports": []}
    assert "open\x00" in db.binds(), db.log          # bound as text: PostgreSQL refuses it, and the route said 500


# ---------------------------------------------------------------- Z3 to Z6: the four evidence views

VIEWS = [("admin_seat_evidence", "_sev", "admin_view"),
         ("admin_card_evidence", "_cev", "admin_view"),
         ("admin_combat_evidence", "_cbev", "admin_view"),
         ("admin_identity_clock_evidence", "_ice", "ice_admin_view")]
VIEW_IDS = [v[0] for v in VIEWS]


def _view_stubs(monkeypatch, module, attr, admin=True):
    seen = {"gate": [], "view": []}

    async def _require_admin(db, admin_steam_id, kind, target, sig):
        seen["gate"].append((kind, target))
        if not admin:
            raise HTTPException(403, "Invalid admin signature")

    async def _view(db, **kw):
        seen["view"].append(kw)
        return {"view": kw.get("stable_game_key")}
    monkeypatch.setattr(main, "_require_admin", _require_admin)
    monkeypatch.setattr(getattr(main, module), attr, _view)
    monkeypatch.setattr(main._review_rules, "current_rules", lambda: types.SimpleNamespace(ruleset="rs"))
    return seen


def _view_call(route, db, key):
    return route(admin_steam_id=ADMIN, hmac_signature="sig", match_id=None, stable_game_key=key, db=db)


@pytest.mark.parametrize("name,module,attr", VIEWS, ids=VIEW_IDS)
def test_z3_to_z6_each_view_refuses_a_key_no_text_bind_can_carry_after_the_gate(monkeypatch, name, module, attr):
    seen = _view_stubs(monkeypatch, module, attr)
    route = getattr(main, name)
    for bad in UNBINDABLE:
        seen["gate"].clear()
        db = _Db()
        assert _refused(_view_call(route, db, bad)) == (422, _detail("stable_game_key")), repr(bad)
        assert seen["gate"] == [(name.replace("admin_", ""), bad)] and seen["view"] == [] and db.log == [], seen
    db = _Db()                                       # control: a key a text bind carries reaches the view as sent
    assert asyncio.run(_view_call(route, db, "g1")) == {"view": "g1"}
    assert [kw["stable_game_key"] for kw in seen["view"]] == ["g1"], seen
    # today's other answers stand: neither or both of the ids (400), an unsigned caller (403) before either
    assert _refused(route(admin_steam_id=ADMIN, hmac_signature="sig", match_id=None, stable_game_key=None,
                          db=_Db())) == (400, "Give exactly one of match_id or stable_game_key")
    _view_stubs(monkeypatch, module, attr, admin=False)
    assert _refused(_view_call(route, _Db(), "g\x00")) == (403, "Invalid admin signature")


@pytest.mark.parametrize("name,module,attr", VIEWS, ids=VIEW_IDS)
def test_z3_to_z6_negative_control_without_its_check_the_key_reaches_the_view(monkeypatch, name, module, attr):
    seen = _view_stubs(monkeypatch, module, attr)
    route = _without(getattr(main, name), '_query_text_or_422(stable_game_key, "stable_game_key"); ')
    assert asyncio.run(_view_call(route, _Db(), "g\x00")) == {"view": "g\x00"}
    assert [kw["stable_game_key"] for kw in seen["view"]] == ["g\x00"], seen


# ---------------------------------------------------------------- Z7: the quarantine triage cursor

AT = datetime.datetime(2026, 12, 1, tzinfo=datetime.timezone.utc)
GROUP = uuid.UUID("00000000-0000-4000-8000-000000000001")


def test_z7_the_cursor_refuses_a_mode_no_text_bind_can_carry_and_keeps_the_rest():
    for bad in UNBINDABLE:
        with pytest.raises(HTTPException) as ex:
            main._triage_v1_cursor(AT, bad, GROUP)
        assert (ex.value.status_code, ex.value.detail) == (422, _detail("after_mode")), repr(bad)
    assert main._triage_v1_cursor(AT, "ranked", GROUP) == (AT, "ranked", GROUP)
    assert main._triage_v1_cursor(None, None, None) is None
    with pytest.raises(HTTPException) as ex:          # the cursor's own order: a partial cursor is refused first
        main._triage_v1_cursor(AT, "\x00", None)
    assert ex.value.detail == "a cursor needs after_oldest, after_mode and after_group together"


def _triage(db, mode):
    return main.admin_quarantine_triage(admin_steam_id=ADMIN, hmac_signature="sig", after_oldest=AT,
                                        after_mode=mode, after_group=GROUP, db=db)


def test_z7_the_triage_route_refuses_before_its_gate_and_any_statement(monkeypatch):
    gate = []

    async def _require_admin(*a, **k):
        gate.append(a)
    monkeypatch.setattr(main, "_require_admin", _require_admin)
    db = _Db()
    assert _refused(_triage(db, "ra\x00")) == (422, _detail("after_mode"))
    assert db.log == [] and gate == [], (db.log, gate)


def test_z7_negative_control_without_its_check_the_cursor_carries_the_mode(monkeypatch):
    cursor = _without(main._triage_v1_cursor, '_query_text_or_422(after_mode, "after_mode"); ')
    assert cursor(AT, "ra\x00", GROUP) == (AT, "ra\x00", GROUP)   # the keyset would bind it as varchar


# ---------------------------------------------------------------- Z8: the chat moderator scope

OUTSIDE = ("7656\x00", "\x00", "76561198000000008\udfff", "photon_1", "7" * 21, "76561198000000008\n")


def test_z8_an_id_outside_the_domain_has_no_authority_and_is_never_bound():
    for sid in OUTSIDE:
        db = _Db({"FROM language_grants": ["ru"]})   # a grant row would answer, were the id bound
        assert asyncio.run(main._chat_moderator_scope(db, sid)) == (None, None), repr(sid)
        assert db.log == [], (repr(sid), db.log)
    db = _Db({"FROM language_grants": ["ru"]})       # control: a moderator inside the domain still has its channel
    assert asyncio.run(main._chat_moderator_scope(db, MOD)) == ("moderator", {"ru"})
    assert MOD in db.binds() and any("FROM language_grants" in s for s, _p in db.log), db.log


def test_z8_the_mutes_list_answers_403_with_no_statement():
    for sid in OUTSIDE:
        db = _Db({"FROM language_grants": ["ru"]})
        assert _refused(main.chat_moderate_list_mutes(steam_id=sid, hmac_signature=None, request=None,
                                                      db=db)) == (403, "Not a chat moderator"), repr(sid)
        assert db.log == [], (repr(sid), db.log)


def test_z8_negative_control_without_its_check_the_id_is_bound():
    scope = _without(main._chat_moderator_scope, " or not _mod_target_ok(steam_id)")
    db = _Db({"FROM language_grants": ["ru"]})
    # _is_admin_roster already refuses the id without a statement, so the grants read is the one that binds it
    assert asyncio.run(scope(db, "7656\x00")) == ("moderator", {"ru"})
    assert "7656\x00" in db.binds() and all("admin_users" not in s for s, _p in db.log), db.log


# ---------------------------------------------------------------- headers: the parser refuses a NUL

def _serve_once(http, raw):
    """One raw request to a uvicorn server on a free local port, the app a recorder. Answers the status line
    and the app's calls. The api runs uvicorn[standard] 0.30.6 (requirements.txt), whose automatic choice of
    HTTP implementation is httptools; h11 is its other one. The case skips where uvicorn or that implementation
    is not installed: the api image installs both, an environment built without the api's requirements may not."""
    import socket
    import threading
    import time
    uvicorn = pytest.importorskip("uvicorn")
    pytest.importorskip(http)

    calls = []

    async def app(scope, receive, send):
        if scope["type"] != "http":
            return
        calls.append([k for k, _v in scope["headers"]])
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"2")]})
        await send({"type": "http.response.body", "body": b"ok"})

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, http=http, lifespan="off", log_level="warning",
                                           access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(250):
            if server.started:
                break
            time.sleep(0.02)
        assert server.started, "the test server did not start"
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            conn.sendall(raw)
            got = b""
            while b"\r\n" not in got:
                part = conn.recv(4096)
                if not part:
                    break
                got += part
        return got.split(b"\r\n", 1)[0], calls
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        sock.close()


@pytest.mark.parametrize("http", ["httptools", "h11"])
@pytest.mark.parametrize("header", ["X-Internal-Key", "X-Actor-Discord-Id"])
def test_a_header_holding_a_nul_never_reaches_the_app(http, header):
    """The internal routes read these two headers, and no route checks them for a NUL: a NUL in a header value is
    refused by the server's HTTP parser, before any app code runs. A header value is read as bytes and decoded
    one byte to one character, so it can carry no lone surrogate."""
    line, calls = _serve_once(http, b"GET /x HTTP/1.1\r\nHost: t\r\n" + header.encode()
                              + b": 12\x0034\r\nConnection: close\r\n\r\n")
    assert line.startswith(b"HTTP/1.1 400"), line
    assert calls == [], calls
    line, calls = _serve_once(http, b"GET /x HTTP/1.1\r\nHost: t\r\n" + header.encode()   # control
                              + b": 1234\r\nConnection: close\r\n\r\n")
    assert line == b"HTTP/1.1 200 OK" and calls == [[b"host", header.lower().encode(), b"connection"]], (line, calls)


# ---------------------------------------------------------------- live: the premise

@live
@pytest.mark.parametrize("value", UNBINDABLE, ids=["nul", "nul-inside", "surrogate", "surrogate-inside"])
def test_the_premise_a_text_bind_of_each_value_fails_on_postgresql(value):
    import asyncpg

    async def run():
        conn = await asyncpg.connect(DSN.replace("+asyncpg", ""))
        try:
            with pytest.raises(Exception):
                await conn.fetchval("SELECT CAST($1 AS text)", value)
            assert await conn.fetchval("SELECT CAST($1 AS text)", "open") == "open"   # control
        finally:
            await conn.close()
    asyncio.run(run())
