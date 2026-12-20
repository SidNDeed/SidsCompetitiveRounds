"""ORDER-5 lane B: who may read the cheat page, and the record of it.

Each test is named after the line of the outside review's first report that it
answers (test_r1_<line>_...). What is pinned:

  * step 3 (line 1): a token names the Discord id it was minted for; the read
    door, the login and the operator command all call ONE account check
    (account_admits): live, on the admin roster, AND linked to that Discord
    id. The operator command refuses an account with no link.
  * step 4 (lines 3, 19): a read that names one game or one player (the game
    read, the player read, the findings read with its player filter) writes
    and COMMITS its admin_actions row before any row of the target is read;
    an unknown target still leaves its row; a row that cannot be written is
    503 audit_unavailable and nothing is read. The read gate lists the
    findings read as a writing read.
  * step 5 (lines 9, 31, and the bound for 37 to 43): after steps 1 to 4 the
    open transaction ends and the answer is read in one REPEATABLE READ, READ
    ONLY transaction with a 5000 ms statement time limit; a statement cut by
    it is 503 cheat_page_slow. Proven on a real PostgreSQL by the live case at
    the end of this file.
  * step 6 (line 2): every answer of the six reads and of the login, success
    or refusal, carries Cache-Control: no-store and Vary: X-Cheat-Page-Token.
  * line 18: the login's audit row records what was verified (the internal
    key) and what was stated (the Discord id).
  * lines 48 and 56: the internal-path guard answers the login without the
    key, before the page; its body is pinned as it is.
  * line 57: an optional parameter sent empty is the same as absent.
  * K12: the bot prints one line after its command tree sync.

No database outside the live case: the session is a recorder (FakeDB) that
answers the few statements of the door by their text. Ids are made up, apart
from Sid's own test accounts; rules here are none."""
import ast
import asyncio
import json
import os
import sys
import time
import types
import uuid

import pytest
from fastapi import FastAPI, HTTPException
from sqlalchemy.exc import DBAPIError
from starlette.requests import Request

import admin_cheat_page as cp
import read_gate

SECRET = "made-up-internal-key-for-tests"
ACCOUNT = "00000000-0000-4000-8000-0000000000bb"
STEAM = "76561198040410653"          # Sid's own test account
STEAM2 = "76561198720512419"         # Sid's second test account
DISCORD = "100000000000000001"       # made up
OTHER_DISCORD = "100000000000000002"  # made up
MATCH = "1b2c3d4e-0000-4000-8000-0000000000f1"   # made up, unknown to every fake
ROOT = "/api/v1/admin/cheat-page/"
HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("API_SECRET_KEY", SECRET)
    monkeypatch.setenv("CHEAT_PAGE_BASE_URL", "https://page.example.invalid")


# -- a recording session -------------------------------------------------------------------

class _Res:
    def __init__(self, rows, sql):
        self._rows = [dict(r) for r in rows]
        self._sql = sql

    def first(self):
        return self._rows[0] if self._rows else None

    def scalar(self):
        if not self._rows:
            return None
        head = self._sql.split("FROM")[0].replace("SELECT", "").split(",")[0].strip()
        return self._rows[0].get(head, 1)

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)


class FakeDB:
    """Answers the door's statements by their text and records every call:
    ("sql", text, params), ("commit",), ("rollback",), ("read", name). An
    INSERT is kept pending until commit and dropped by rollback."""

    def __init__(self, players=(), admins=(), fail_insert=False):
        self.log = []
        self.players = [dict(p) for p in players]
        self.admins = set(admins)
        self.fail_insert = fail_insert
        self.pending, self.audit_rows = [], []

    async def execute(self, stmt, params=None):
        sql = " ".join(str(stmt).split())
        params = dict(params or {})
        self.log.append(("sql", sql, params))
        if sql.startswith("INSERT INTO admin_actions"):
            if self.fail_insert:
                raise RuntimeError("made-up insert failure")
            self.pending.append(params)
            return _Res([], sql)
        if "FROM admin_users" in sql and "FROM players" in sql:
            # the door's one account statement (round 2, finding 13): the link and the roster at once
            live = [p for p in self.players if not p.get("deleted") and p["id"] == params["a"]
                    and p["steam_id"] == params["s"] and p.get("discord_id") is not None
                    and p["discord_id"] == params["d"]]
            return _Res([{"live": bool(live), "admin": params.get("s") in self.admins}], sql)
        if "FROM admin_users" in sql:
            return _Res([{"one": 1}] if params.get("s") in self.admins else [], sql)
        if "FROM players" in sql:
            rows = [p for p in self.players if not p.get("deleted")]
            if "id = CAST(:a" in sql:
                rows = [p for p in rows if p["id"] == params["a"]]
            if "steam_id = " in sql:
                rows = [p for p in rows if p["steam_id"] == params["s"]]
            if "discord_id = " in sql:
                rows = [p for p in rows if p.get("discord_id") is not None and p["discord_id"] == params["d"]]
            return _Res(rows, sql)
        return _Res([], sql)

    async def commit(self):
        self.log.append(("commit",))
        self.audit_rows += self.pending
        self.pending = []

    async def rollback(self):
        self.log.append(("rollback",))
        self.pending = []

    async def close(self):
        pass

    def index(self, pred):
        for i, e in enumerate(self.log):
            if pred(e):
                return i
        return None


def _admin_db(**kw):
    players = kw.pop("players", [{"id": ACCOUNT, "steam_id": STEAM, "discord_id": DISCORD}])
    return FakeDB(players=players, admins={STEAM}, **kw)


def _token(d=DISCORD):
    return cp.mint_token(ACCOUNT, STEAM, d, 1)[0]


def _req(path, query=b"", token=None, proto="https", headers=()):
    h = [(b"x-forwarded-proto", proto.encode())] if proto else []
    if token is not None:
        h.append((b"x-cheat-page-token", token.encode()))
    h += [(k.lower().encode(), v.encode()) for k, v in headers]
    return Request({"type": "http", "method": "GET", "path": path, "headers": h, "query_string": query,
                    "scheme": "http", "server": ("testserver", 80)})


HANDLERS = {"overview": "cheat_page_overview", "cheats": "cheat_page_cheats",
            "findings": "cheat_page_findings", "game": "cheat_page_game",
            "player": "cheat_page_player", "players": "cheat_page_players"}
BUILDERS = {"overview": "build_overview", "cheats": "build_cheats", "findings": "build_findings",
            "game": "build_game", "player": "build_player", "players": "build_players"}


def _stub_builders(monkeypatch, behave=None):
    """Each read's builder becomes a recorder that logs ("read", name) on the
    session; `behave(name, db, args)` may raise instead."""
    for name, b in BUILDERS.items():
        def make(name):
            async def build(db, *args, **kw):
                if behave is not None:
                    await behave(name, db, args)
                db.log.append(("read", name))
                return {"read": name}
            return build
        monkeypatch.setattr(cp, b, make(name))


def _handle(name, req, db):
    return asyncio.run(getattr(cp, HANDLERS[name])(req, db=db))


def _is_sql(fragment):
    return lambda e: e[0] == "sql" and fragment in e[1]


# -- step 3 (line 1): the token's Discord id and the one account check ---------------------------

def test_r1_1_a_token_cannot_be_minted_without_a_discord_id():
    for d in ("", None, "12a", 123):
        with pytest.raises(ValueError):
            cp.mint_token(ACCOUNT, STEAM, d, 1)
    assert cp.verify_token(_token())["d"] == DISCORD                  # control


def test_r1_1_a_token_whose_discord_id_is_empty_is_refused():
    import base64, hashlib, hmac
    key = hmac.new(SECRET.encode(), b"scr-cheat-page-token-v1", hashlib.sha256).digest()
    now = int(time.time())

    def forge(d):
        body = base64.urlsafe_b64encode(json.dumps(
            {"v": 1, "a": ACCOUNT, "s": STEAM, "d": d, "iat": now, "exp": now + 600, "n": "00aa"},
            separators=(",", ":"), sort_keys=True).encode()).rstrip(b"=").decode()
        sig = base64.urlsafe_b64encode(hmac.new(key, ("cp1." + body).encode(), hashlib.sha256).digest())
        return "cp1.%s.%s" % (body, sig.rstrip(b"=").decode())
    assert cp.verify_token(forge(DISCORD))["d"] == DISCORD            # control: the forge is right
    for d in ("", 7, None):
        with pytest.raises(cp.TokenRefused) as e:
            cp.verify_token(forge(d))
        assert e.value.cls == "malformed", d


@pytest.mark.parametrize("linked", [None, OTHER_DISCORD])
def test_r1_1_a_read_refuses_an_account_no_longer_linked_to_the_tokens_discord_id(monkeypatch, linked):
    _stub_builders(monkeypatch)
    db = _admin_db(players=[{"id": ACCOUNT, "steam_id": STEAM, "discord_id": linked}])
    with pytest.raises(HTTPException) as e:
        _handle("overview", _req(ROOT + "overview", token=_token()), db)
    assert e.value.status_code == 401 and e.value.detail == "cheat_page_token"
    assert db.index(lambda x: x[0] == "read") is None                  # the read was never reached
    assert db.index(_is_sql("discord_id = ")) is not None              # the link was what was asked


def test_r1_1_a_read_by_a_linked_admin_is_answered_control(monkeypatch):
    _stub_builders(monkeypatch)
    db = _admin_db()
    assert _handle("overview", _req(ROOT + "overview", token=_token()), db) == {"read": "overview"}


def _fake_session_factory(db):
    class _Ctx:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *a):
            return False
    return lambda: _Ctx()


def test_r1_1_the_operator_command_refuses_an_account_without_a_discord_link(monkeypatch, capsys):
    import database
    db = _admin_db(players=[{"id": ACCOUNT, "steam_id": STEAM, "discord_id": None}])
    monkeypatch.setattr(database, "async_session", _fake_session_factory(db))
    assert asyncio.run(cp._mint_cli(STEAM, 12)) == 1
    out = capsys.readouterr()
    assert out.out == ""                                               # no page address printed
    assert "no linked Discord id" in out.err
    assert db.audit_rows == []


def test_r1_1_the_operator_command_mints_with_the_linked_discord_id_control(monkeypatch, capsys):
    import database
    db = _admin_db()
    monkeypatch.setattr(database, "async_session", _fake_session_factory(db))
    assert asyncio.run(cp._mint_cli(STEAM, 12)) == 0
    url = capsys.readouterr().out.strip()
    assert url.startswith("https://page.example.invalid/admin/cheats#t=cp1.")
    assert cp.verify_token(url.split("#t=", 1)[1])["d"] == DISCORD
    assert len(db.audit_rows) == 1 and json.loads(db.audit_rows[0]["details"])["discord_id"] == DISCORD


def test_r1_1_the_door_the_login_and_the_operator_command_call_one_account_check(monkeypatch, capsys):
    import database
    calls = []

    async def admits(db, account_id, steam, discord_id):
        calls.append((str(account_id), steam, discord_id))
        return "not_admin"
    monkeypatch.setattr(cp, "account_admits", admits, raising=False)
    _stub_builders(monkeypatch)
    db = _admin_db()
    with pytest.raises(HTTPException) as e:
        _handle("overview", _req(ROOT + "overview", token=_token()), db)
    assert e.value.status_code == 401
    r = asyncio.run(cp.cheat_page_session(_req(cp.SESSION_PATH, headers=(
        ("X-Internal-Key", SECRET), ("X-Actor-Discord-Id", DISCORD))), db=_admin_db()))
    assert r.status_code == 403
    monkeypatch.setattr(database, "async_session", _fake_session_factory(_admin_db()))
    assert asyncio.run(cp._mint_cli(STEAM, 12)) == 1
    capsys.readouterr()
    assert calls == [(ACCOUNT, STEAM, DISCORD)] * 3


# -- step 4 (lines 3, 19): the record before the read ------------------------------------------------

def _audit_then_read(db, read_name):
    """Indexes of the audit insert, its commit, and the read's first step."""
    ins = db.index(_is_sql("INSERT INTO admin_actions"))
    com = db.index(lambda e: e[0] == "commit")
    return ins, com


def test_r1_3_findings_filtered_to_one_player_writes_its_row_before_the_read(monkeypatch):
    _stub_builders(monkeypatch)
    db = _admin_db()
    _handle("findings", _req(ROOT + "findings", query=("days=30&player=" + STEAM2).encode(), token=_token()), db)
    assert len(db.audit_rows) == 1
    row = db.audit_rows[0]
    assert row["action"] == "cheat_page_read" and row["t_steam"] == STEAM2 and row["admin"] == STEAM
    details = json.loads(row["details"])
    # lane DX, D1: the row holds every argument the read used, as parsed, defaults included
    assert details["shape"] == "findings" and details["asked"] == {
        "days": 30, "limit": 50, "before": 4611686018427387904, "flags_only": 0, "cheat": None, "rule": None,
        "player": STEAM2}
    ins, com = _audit_then_read(db, "findings")
    read = db.index(lambda e: e == ("read", "findings"))
    assert ins is not None and com is not None and read is not None and ins < com < read


@pytest.mark.parametrize("query", [b"days=30", b"days=30&player="])
def test_r1_3_findings_without_a_player_filter_writes_no_row_control(monkeypatch, query):
    _stub_builders(monkeypatch)
    db = _admin_db()
    assert _handle("findings", _req(ROOT + "findings", query=query, token=_token()), db) == {"read": "findings"}
    assert db.audit_rows == [] and db.index(_is_sql("INSERT INTO admin_actions")) is None


def test_r1_3_the_read_gate_lists_the_findings_read_as_a_writing_read():
    w = read_gate.WRITE_REVIEWED
    f = "/api/v1/admin/cheat-page/findings"
    assert f in w
    # audit_write holds the INSERT's execute and the commit (audit only calls it
    # and turns a failure into 503), so the inventory's walker names it.
    assert w[f][0] == frozenset({"CP_AUDIT_SQL", "audit_write"})
    assert w[f] == w["/api/v1/admin/cheat-page/game"] == w["/api/v1/admin/cheat-page/player"]
    assert read_gate.route_class(f) == read_gate.C_CHEAT_PAGE          # its class is unchanged


def test_r1_19_an_unknown_game_still_leaves_its_row_written_before_any_game_row_is_read():
    db = _admin_db()
    with pytest.raises(HTTPException) as e:
        _handle("game", _req(ROOT + "game", query=("match_id=" + MATCH).encode(), token=_token()), db)
    assert e.value.status_code == 404 and e.value.detail == "not_found"
    assert len(db.audit_rows) == 1
    row = db.audit_rows[0]
    # round 2, finding 16: the row holds the game argument as the read parses it (dashes removed)
    assert row["t_match"] == MATCH and json.loads(row["details"])["asked"] == {"match_id": MATCH.replace("-", ""),
                                                                              "full": 0}
    com = db.index(lambda e: e[0] == "commit")
    first_match_read = db.index(_is_sql("FROM matches"))
    assert com is not None and first_match_read is not None and com < first_match_read


def test_r1_19_an_unknown_game_code_leaves_its_row_as_text():
    db = _admin_db()
    with pytest.raises(HTTPException):
        _handle("game", _req(ROOT + "game", query=b"match_id=abcdefabcdef", token=_token()), db)
    assert len(db.audit_rows) == 1
    assert db.audit_rows[0]["t_match"] is None
    assert json.loads(db.audit_rows[0]["details"])["asked"] == {"match_id": "abcdefabcdef", "full": 0}


def test_r1_19_an_unknown_player_still_leaves_its_row_written_before_any_player_row_is_read():
    db = _admin_db()
    with pytest.raises(HTTPException) as e:
        _handle("player", _req(ROOT + "player", query=("id=" + STEAM2).encode(), token=_token()), db)
    assert e.value.status_code == 404
    assert len(db.audit_rows) == 1 and db.audit_rows[0]["t_steam"] == STEAM2
    com = db.index(lambda e: e[0] == "commit")
    target = db.index(lambda e: e[0] == "sql" and "FROM players" in e[1] and e[2].get("s") == STEAM2)
    assert com is not None and target is not None and com < target


@pytest.mark.parametrize("name,query", [("game", "match_id=" + MATCH), ("player", "id=" + STEAM2),
                                        ("findings", "player=" + STEAM2)])
def test_r1_19_a_row_that_cannot_be_written_is_503_and_nothing_is_read(monkeypatch, name, query):
    db = _admin_db(fail_insert=True)
    reached = []

    async def build_findings(db, request, now=None, args=None):
        reached.append("findings")
    monkeypatch.setattr(cp, "build_findings", build_findings)
    with pytest.raises(HTTPException) as e:
        _handle(name, _req(ROOT + name, query=query.encode(), token=_token()), db)
    assert e.value.status_code == 503 and e.value.detail == "audit_unavailable"
    assert reached == []
    assert db.index(_is_sql("FROM matches")) is None
    assert db.index(lambda e: e[0] == "sql" and "FROM players" in e[1] and e[2].get("s") == STEAM2) is None
    assert db.audit_rows == []


# -- step 5 (lines 9, 31; the bound for 37 to 43): one snapshot with a time limit -------------------

SNAP = ["SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY",
        "SET LOCAL statement_timeout = 5000"]


@pytest.mark.parametrize("name,query", [("overview", b""), ("cheats", b"days=7"), ("findings", b""),
                                        ("game", ("match_id=" + MATCH).encode()),
                                        ("player", ("id=" + STEAM2).encode()), ("players", b"")])
def test_r1_9_31_each_read_is_answered_inside_one_repeatable_read_read_only_snapshot(monkeypatch, name, query):
    _stub_builders(monkeypatch)
    db = _admin_db()
    assert _handle(name, _req(ROOT + name, query=query, token=_token()), db) == {"read": name}
    read = db.index(lambda e: e == ("read", name))
    # the snapshot opens right before the read: the transaction is ended, then
    # the two SET statements are the new transaction's first statements
    assert db.log[read - 3:read] == [("rollback",), ("sql", SNAP[0], {}), ("sql", SNAP[1], {})], db.log
    # nothing after the snapshot opens commits or rolls back
    assert not any(e[0] in ("commit", "rollback") for e in db.log[read:])
    if name in ("game", "player"):
        assert db.index(lambda e: e[0] == "commit") < read - 3       # the audit was committed first


class _PgCancel(Exception):
    sqlstate = "57014"


class _PgSerial(Exception):
    sqlstate = "40001"


def _app(db):
    import database
    read_gate.mode_cache_set("off")
    app = FastAPI()
    app.include_router(cp.cheat_page_router)

    async def _db():
        yield db
    app.dependency_overrides[database.get_db] = _db
    return app


def _get(app, path, query=None, token=None, proto="https", method="GET", headers=None):
    import httpx
    h = {}
    if proto:
        h["X-Forwarded-Proto"] = proto
    if token is not None:
        h[cp.TOKEN_HEADER] = token
    h.update(headers or {})

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            return await c.request(method, path, params=query or {}, headers=h)
    return asyncio.run(go())


@pytest.mark.parametrize("name", sorted(HANDLERS))
def test_r1_37_a_statement_cut_by_the_time_limit_is_503_cheat_page_slow(monkeypatch, name):
    async def slow(n, db, args):
        raise DBAPIError("SELECT pg_sleep(9)", {}, _PgCancel("canceling statement due to statement timeout"))
    _stub_builders(monkeypatch, slow)
    # lane DX, D1: a read of one game or one player parses its arguments before its builder (a missing
    # target is its 400 there), so those two reads are sent their target
    query = {"game": {"match_id": MATCH}, "player": {"id": STEAM2}}.get(name)
    r = _get(_app(_admin_db()), ROOT + name, query=query, token=_token())
    assert r.status_code == 503 and r.json() == {"detail": "cheat_page_slow"}


def test_r1_37_another_database_error_is_not_called_slow_control(monkeypatch):
    async def other(n, db, args):
        raise DBAPIError("SELECT 1", {}, _PgSerial("could not serialize access"))
    _stub_builders(monkeypatch, other)
    # round 2, finding 42: another failure is answered (500 cheat_page_failed, with the private headers), not
    # left to the framework; it is still not called slow
    r = _get(_app(_admin_db()), ROOT + "overview", token=_token())
    assert r.status_code == 500 and r.json() == {"detail": "cheat_page_failed"}, r.text
    _private(r)


# -- step 6 (line 2): no-store and Vary on every answer -----------------------------------------------

def _private(r):
    assert r.headers.get("cache-control") == "no-store", (r.status_code, dict(r.headers))
    assert r.headers.get("vary") == "X-Cheat-Page-Token", (r.status_code, dict(r.headers))


def _cases():
    out = []
    for name in sorted(HANDLERS):
        out += [(name, "200"), (name, "400_https"), (name, "401"), (name, "503_slow")]
        if name != "overview":
            out.append((name, "400_argument"))
        if name in ("findings", "game", "player"):
            out += [(name, "404"), (name, "503_audit")]
    return out


@pytest.mark.parametrize("name,status", _cases())
def test_r1_2_every_answer_of_the_six_reads_is_no_store_and_varies_on_the_token(monkeypatch, name, status):
    async def behave(n, db, args):
        if status == "400_argument":
            request = args[0] if args and isinstance(args[0], Request) else None
            if request is not None:
                cp._days(request, 30)
        if status == "404":
            raise HTTPException(404, "not_found")
        if status == "503_slow":
            raise DBAPIError("SELECT 1", {}, _PgCancel("cut"))
    _stub_builders(monkeypatch, behave)
    target = {"findings": {"player": STEAM2}, "game": {"match_id": MATCH}, "player": {"id": STEAM2}}
    query = dict(target.get(name, {}))
    if status == "400_argument":
        query["days"] = "0"
    db = _admin_db(fail_insert=(status == "503_audit"))
    r = _get(_app(db), ROOT + name, query=query,
             token=("cp1.bad.token" if status == "401" else _token()),
             proto=(None if status == "400_https" else "https"))
    want = {"200": 200, "400_https": 400, "400_argument": 400, "401": 401, "404": 404,
            "503_slow": 503, "503_audit": 503}[status]
    assert r.status_code == want, (r.status_code, r.text)
    _private(r)


@pytest.mark.parametrize("case", ["200", "403_actor", "403_unlinked", "503_audit"])
def test_r1_2_every_answer_of_the_login_is_no_store_and_varies_on_the_token(case):
    players = [{"id": ACCOUNT, "steam_id": STEAM, "discord_id": DISCORD}]
    db = FakeDB(players=players, admins={STEAM}, fail_insert=(case == "503_audit"))
    actor = {"403_actor": "x1", "403_unlinked": OTHER_DISCORD}.get(case, DISCORD)
    r = _get(_app(db), cp.SESSION_PATH, method="POST", proto=None,
             headers={"X-Internal-Key": SECRET, "X-Actor-Discord-Id": actor})
    assert r.status_code == {"200": 200, "403_actor": 403, "403_unlinked": 403, "503_audit": 503}[case], r.text
    _private(r)


def test_r1_2_the_page_shell_keeps_its_own_headers_control():
    import admin_cheat_page_html as html
    r = _get(_app(FakeDB()), cp.PAGE_PATH)
    assert r.status_code == 200
    # lane DX, D3: the shell is answered through the same wrapper as the reads, so it carries the private
    # headers too; its own headers stand beside them
    _private(r)
    assert r.headers.get("cache-control") == dict(html.CHEAT_PAGE_HEADERS).get("Cache-Control")
    for k, v in html.CHEAT_PAGE_HEADERS.items():
        if k.lower() not in ("cache-control", "vary"):
            assert r.headers.get(k) == v, k


# -- line 18: the login's audit row ------------------------------------------------------------------

def test_r1_18_the_login_records_the_verified_key_and_the_stated_discord_id():
    db = _admin_db()
    r = asyncio.run(cp.cheat_page_session(_req(cp.SESSION_PATH, headers=(
        ("X-Internal-Key", SECRET), ("X-Actor-Discord-Id", DISCORD))), db=db))
    assert isinstance(r, dict) and cp.verify_token(r["token"])["d"] == DISCORD
    assert len(db.audit_rows) == 1
    row = db.audit_rows[0]
    details = json.loads(row["details"])
    assert row["action"] == "cheat_page_mint" and row["admin"] == STEAM
    assert details == {"verified": "internal_key", "stated_via": "discord", "stated_discord_id": DISCORD,
                       "hours": 12, "exp": cp.verify_token(r["token"])["exp"]}


# -- lines 48 and 56: the api's own order answers first ------------------------------------------------

def _main_internal_guard():
    """main.rate_limit_gate, compiled from main.py's own text (main is not
    imported here); its helpers past the internal branch are recorders."""
    import re
    path = os.path.join(os.path.dirname(os.path.abspath(cp.__file__)), "main.py")
    with open(path, encoding="utf-8") as fh:
        src = fh.read()
    m = re.search(r"^async def rate_limit_gate\(request: Request, call_next\):\n(?:[ \t]+[^\n]*\n|\n)+",
                  src, re.M)
    assert m and src.count("async def rate_limit_gate(") == 1
    from fastapi.responses import JSONResponse
    passed = []

    async def stx_gate(request, call_next):
        passed.append(request.url.path)
        return await call_next(request)
    ns = {"Request": Request, "JSONResponse": JSONResponse, "os": os,
          "_storable_text": types.SimpleNamespace(stx_gate=stx_gate),
          "_RATE_LIMIT_BYPASS": frozenset(), "_rl_charge": lambda request: None}
    exec(compile(m.group(0), path, "exec"), ns)
    return ns["rate_limit_gate"], passed


@pytest.mark.parametrize("key", [None, "wrong-made-up-key"])
def test_r1_48_56_the_login_without_the_internal_key_is_refused_by_the_internal_path_guard_as_it_is(key):
    gate, passed = _main_internal_guard()
    headers = (("X-Internal-Key", key),) if key else ()
    req = Request({"type": "http", "method": "POST", "path": cp.SESSION_PATH, "query_string": b"",
                   "headers": [(k.lower().encode(), v.encode()) for k, v in headers],
                   "scheme": "https", "server": ("testserver", 443)})
    reached = []

    async def call_next(request):
        reached.append("route")
    r = asyncio.run(gate(req, call_next))
    assert r.status_code == 403 and r.body == b'{"error":"forbidden"}'
    assert reached == [] and passed == []


def test_r1_48_56_the_login_with_the_key_passes_the_guard_control():
    gate, passed = _main_internal_guard()
    req = Request({"type": "http", "method": "POST", "path": cp.SESSION_PATH, "query_string": b"",
                   "headers": [(b"x-internal-key", SECRET.encode())],
                   "scheme": "https", "server": ("testserver", 443)})

    async def call_next(request):
        return "route"
    assert asyncio.run(gate(req, call_next)) == "route" and passed == [cp.SESSION_PATH]


# -- line 57: an empty optional parameter is absent ------------------------------------------------------

def test_r1_57_the_documented_findings_address_with_empty_filters_answers_the_first_page(monkeypatch):
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("absent", None, None))
    db = FakeDB()
    req = _req(ROOT + "findings", query=b"days=30&cheat=&rule=&player=&flags_only=&before=&limit=")
    out = asyncio.run(cp.build_findings(db, req))
    assert out["items"] == [] and out["limit"] == 50 and out["next_before"] is None
    sel = [e for e in db.log if e[0] == "sql" and "seat_evidence_findings" in e[1]]
    assert sel, db.log
    p = sel[0][2]
    # R2 44 (lane W): an absent `before` sends no bound (it was 2**62, which hid larger ids)
    assert p["before"] is None and p["lim"] == 51 and p["pid"] is None
    assert p["rules"] is None and p["flags_only"] is False


@pytest.mark.parametrize("name", ["days", "limit", "before", "flags_only", "full"])
def test_r1_57_an_empty_integer_parameter_is_its_default(name):
    req = _req("/x", query=(name + "=").encode())
    assert cp._int_arg(req, name, 7, 0, 9) == 7


@pytest.mark.parametrize("name", ["player", "id"])
def test_r1_57_an_empty_steam_parameter_is_absent(name):
    assert cp._steam_arg(_req("/x", query=(name + "=").encode()), name) is None


@pytest.mark.parametrize("query,name", [(b"before=x", "before"), (b"days=0", "days"), (b"player=12", "player")])
def test_r1_57_a_non_empty_bad_value_is_still_refused_control(query, name):
    req = _req("/x", query=query)
    with pytest.raises(HTTPException) as e:
        if name == "player":
            cp._steam_arg(req, name)
        else:
            cp._int_arg(req, name, 1, 1, 9)
    assert e.value.status_code == 400 and e.value.detail == "bad_argument (%s)" % name


# -- K12: the bot's line after the command tree sync -------------------------------------------------------

def _bot_source():
    with open(os.path.join(HERE, "..", "discord_bot.py"), encoding="utf-8") as fh:
        return fh.read()


def _sync_line_fn():
    text = _bot_source()
    nodes = [n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name == "_tree_sync_line"]
    assert len(nodes) == 1, "discord_bot._tree_sync_line not found"
    ns = {}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "discord_bot.py", "exec"), ns)
    return ns["_tree_sync_line"]


def test_k12_the_sync_line_counts_the_commands_and_names_cheatpage():
    f = _sync_line_fn()
    cmd = types.SimpleNamespace
    assert f([cmd(name="evidence"), cmd(name="cheatpage")]) == "Tree sync: 2 commands synced; cheatpage present"
    assert f([cmd(name="evidence")]) == "Tree sync: 1 commands synced; cheatpage MISSING"
    assert f(None) == "Tree sync: 0 commands synced; cheatpage MISSING"


def test_k12_on_ready_prints_the_line_and_keeps_the_error_line():
    text = _bot_source()
    assert text.count("print(_tree_sync_line(await bot.tree.sync()))") == 1
    assert text.count('except Exception as e: print(f"Tree sync error: {e}")') == 1


# -- step 5 on a real PostgreSQL ------------------------------------------------------------------------------
# The live case: a schema built as the other live cases build it (combat_evidence_pg.case), the page's
# router on its own app with the session dependency pointed at that schema. It FAILS rather than skips
# without its server unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1 (seat_evidence_pg.require_live_pg).

@pytest.fixture(scope="module")
def live():
    sys.path.insert(0, HERE)
    import seat_evidence_pg as sp
    sp.require_live_pg()
    import combat_evidence_pg as cpg
    import database
    loop = asyncio.new_event_loop()
    cmgr = cpg.case("cheatfixb")
    c, sm, _snaps = loop.run_until_complete(cmgr.__aenter__())
    mp = pytest.MonkeyPatch()

    async def _db():
        async with sm() as s:
            yield s
    try:
        mp.setenv("API_SECRET_KEY", SECRET)
        read_gate.mode_cache_set("off")
        app = FastAPI()
        app.include_router(cp.cheat_page_router)
        app.dependency_overrides[database.get_db] = _db

        async def admits(db, a, s, d):
            return None                     # the account check is pinned by the FakeDB tests above
        mp.setattr(cp, "account_admits", admits)
        yield types.SimpleNamespace(run=loop.run_until_complete, sm=sm, app=app, mp=mp)
    finally:
        mp.undo()
        loop.run_until_complete(cmgr.__aexit__(None, None, None))
        loop.close()


def _live_get(live, read, **query):
    import httpx

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=live.app), base_url="http://t") as cl:
            return await cl.get(ROOT + read, params=query,
                                headers={"X-Forwarded-Proto": "https", cp.TOKEN_HEADER: _token()})
    return live.run(go())


def test_r1_9_live_inside_a_read_the_transaction_is_repeatable_read_read_only_with_the_limit(live):
    from sqlalchemy import text

    async def build_overview(db, now=None):
        out = {}
        for k in ("transaction_isolation", "transaction_read_only", "statement_timeout"):
            out[k] = (await db.execute(text("SHOW " + k))).scalar()
        return out
    live.mp.setattr(cp, "build_overview", build_overview)
    r = _live_get(live, "overview")
    assert r.status_code == 200, r.text
    assert r.json() == {"transaction_isolation": "repeatable read", "transaction_read_only": "on",
                        "statement_timeout": "5s"}
    _private(r)


def test_r1_37_live_a_statement_that_sleeps_past_the_limit_is_503_cheat_page_slow(live):
    from sqlalchemy import text

    async def build_players(db, request, now=None):
        await db.execute(text("SELECT pg_sleep(9)"))
        return {"slept": True}
    live.mp.setattr(cp, "build_players", build_players)
    t0 = time.monotonic()
    r = _live_get(live, "players")
    took = time.monotonic() - t0
    assert r.status_code == 503 and r.json() == {"detail": "cheat_page_slow"}, r.text
    assert 4.5 <= took < 8.0, took                                     # cut at the 5 s limit, not after the sleep
    _private(r)


def test_r1_9_live_a_write_inside_a_read_is_refused_by_read_only(live):
    from sqlalchemy import text

    seen = []

    async def build_cheats(db, days, now=None):
        try:
            await db.execute(text("INSERT INTO admin_actions (id, admin_steam_id, action, details, created_at) "
                                  "VALUES (CAST(:i AS uuid), 'x', 'made_up', CAST('{}' AS jsonb), now())"),
                             {"i": str(uuid.uuid4())})
        except DBAPIError as exc:
            seen.append(getattr(exc.orig, "sqlstate", None))
            raise
        return {"wrote": True}
    live.mp.setattr(cp, "build_cheats", build_cheats)
    r = _live_get(live, "cheats")
    assert seen == ["25006"], seen                                   # read_only_sql_transaction
    # round 2, finding 42: the failure is answered (500 cheat_page_failed, private headers), not left escaping
    assert r.status_code == 500 and r.json() == {"detail": "cheat_page_failed"}, r.text


def test_r1_19_live_an_unknown_game_leaves_its_committed_row(live):
    from sqlalchemy import text
    mid = str(uuid.uuid4())
    r = _live_get(live, "game", match_id=mid)
    assert r.status_code == 404 and r.json() == {"detail": "not_found"}, r.text
    _private(r)

    async def rows():
        async with live.sm() as s:
            return (await s.execute(text(
                "SELECT action, admin_steam_id, details->>'shape' shape FROM admin_actions "
                "WHERE target_match_id = CAST(:m AS uuid)"), {"m": mid})).mappings().all()
    got = [dict(x) for x in live.run(rows())]
    assert got == [{"action": "cheat_page_read", "admin_steam_id": STEAM, "shape": "game"}]
