"""ORDER-5 lane B: the record of a cheat read, and the read's snapshot.

Each test is named after the line of the outside review's first report that it
answers (test_r1_<line>_...). The reads are called as the tab's door calls
them, for an admin it has already verified (cheat_page_direct): no route, no
token. What is pinned:

  * step 4 (lines 3, 19): a read that names one game or one player (the game
    read, the player read, the findings read with its player filter) writes
    and COMMITS its admin_actions row, with the actor its caller passed,
    before any row of the target is read; an unknown target still leaves its
    row; a row that cannot be written is 503 audit_unavailable and nothing is
    read.
  * step 5 (lines 9, 31, and the bound for 37 to 43): the open transaction
    ends and the answer is read in one REPEATABLE READ, READ ONLY transaction
    with a 5000 ms statement time limit. Proven on a real PostgreSQL by the
    live case at the end of this file.
  * line 57: an optional parameter sent empty is the same as absent.

No database outside the live case: the session is a recorder (FakeDB) that
answers a few statements by their text. Ids are made up, apart from Sid's own
test accounts; rules here are none."""
import asyncio
import json
import os
import sys
import time
import types
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import DBAPIError
from starlette.requests import Request

import admin_cheat_game as gm
import admin_cheat_page as cp
import cp_active  # noqa: E402
import cheat_page_direct

ACCOUNT = "00000000-0000-4000-8000-0000000000bb"
STEAM = "76561198040410653"          # Sid's own test account
STEAM2 = "76561198720512419"         # Sid's second test account
MATCH = "1b2c3d4e-0000-4000-8000-0000000000f1"   # made up, unknown to every fake
ROOT = "/api/v1/admin/cheat-page/"
HERE = os.path.dirname(os.path.abspath(__file__))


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
    """Answers a few statements by their text and records every call:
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
    players = kw.pop("players", [{"id": ACCOUNT, "steam_id": STEAM}])
    return FakeDB(players=players, admins={STEAM}, **kw)


def _req(path, query=b"", headers=()):
    h = [(k.lower().encode(), v.encode()) for k, v in headers]
    return Request({"type": "http", "method": "GET", "path": path, "headers": h, "query_string": query,
                    "scheme": "http", "server": ("testserver", 80)})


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

    async def with_play(db, body):
        # how a game was played is no part of these tests (test_admin_cheat_game.py)
        return cp.cp_whole(db, body)
    monkeypatch.setattr(cheat_page_direct.gm, "cgp_with_play", with_play)


def _handle(name, req, db, actor=STEAM):
    """The read `name` of `req` as the tab's door runs it for the verified
    admin `actor` (cheat_page_direct.answer_req)."""
    return asyncio.run(cheat_page_direct.answer_req(db, name, actor, req))


def _is_sql(fragment):
    return lambda e: e[0] == "sql" and fragment in e[1]


# -- step 4 (lines 3, 19): the record before the read ------------------------------------------------

def _audit_then_read(db, read_name):
    """Indexes of the audit insert, its commit, and the read's first step."""
    ins = db.index(_is_sql("INSERT INTO admin_actions"))
    com = db.index(lambda e: e[0] == "commit")
    return ins, com


def test_r1_3_findings_filtered_to_one_player_writes_its_row_before_the_read(monkeypatch):
    _stub_builders(monkeypatch)
    db = _admin_db()
    _handle("findings", _req(ROOT + "findings", query=("days=30&player=" + STEAM2).encode()), db)
    assert len(db.audit_rows) == 1
    row = db.audit_rows[0]
    assert row["action"] == "cheat_tab_read" and row["t_steam"] == STEAM2 and row["admin"] == STEAM
    assert json.loads(row["details"])["via"] == "cheat_tab"
    details = json.loads(row["details"])
    # lane DX, D1: the row holds every argument the read used, as parsed, defaults included
    assert details["shape"] == "findings" and details["asked"] == {
        "days": 30, "limit": 50, "before": None, "flags_only": 0, "own_builds": 0, "by_day": 0, "cheat": None,
        "rule": None, "player": STEAM2}
    ins, com = _audit_then_read(db, "findings")
    read = db.index(lambda e: e == ("read", "findings"))
    assert ins is not None and com is not None and read is not None and ins < com < read


@pytest.mark.parametrize("query", [b"days=30", b"days=30&player="])
def test_r1_3_findings_without_a_player_filter_writes_no_row_control(monkeypatch, query):
    _stub_builders(monkeypatch)
    db = _admin_db()
    assert _handle("findings", _req(ROOT + "findings", query=query), db) == {"read": "findings"}
    assert db.audit_rows == [] and db.index(_is_sql("INSERT INTO admin_actions")) is None


def test_r1_19_an_unknown_game_still_leaves_its_row_written_before_any_game_row_is_read():
    db = _admin_db()
    with pytest.raises(HTTPException) as e:
        _handle("game", _req(ROOT + "game", query=("match_id=" + MATCH).encode()), db)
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
        _handle("game", _req(ROOT + "game", query=b"match_id=abcdefabcdef"), db)
    assert len(db.audit_rows) == 1
    assert db.audit_rows[0]["t_match"] is None
    assert json.loads(db.audit_rows[0]["details"])["asked"] == {"match_id": "abcdefabcdef", "full": 0}


def test_r1_19_an_unknown_player_still_leaves_its_row_written_before_any_player_row_is_read():
    db = _admin_db()
    with pytest.raises(HTTPException) as e:
        _handle("player", _req(ROOT + "player", query=("id=" + STEAM2).encode()), db)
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
        _handle(name, _req(ROOT + name, query=query.encode()), db)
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

    async def with_play(d, body):                        # how the game was played: the game read's own second step
        d.log.append(("play", body["read"]))
        return dict(body, play="made up")
    monkeypatch.setattr(gm, "cgp_with_play", with_play)
    db = _admin_db()
    game = name == "game"
    assert _handle(name, _req(ROOT + name, query=query), db) == dict(
        {"read": name}, **({"play": "made up"} if game else {}))
    read = db.index(lambda e: e == ("read", name))
    assert [i for i, e in enumerate(db.log) if e[0] == "play"] == ([read + 1] if game else []), db.log
    # the snapshot opens right before the read: the transaction is ended, then
    # the two SET statements are the new transaction's first statements
    assert db.log[read - 3:read] == [("rollback",), ("sql", SNAP[0], {}), ("sql", SNAP[1], {})], db.log
    # nothing after the snapshot opens commits or rolls back
    assert not any(e[0] in ("commit", "rollback") for e in db.log[read:])
    if name in ("game", "player"):
        assert db.index(lambda e: e[0] == "commit") < read - 3       # the audit was committed first


# -- line 57: an empty optional parameter is absent ------------------------------------------------------

def test_r1_57_the_documented_findings_address_with_empty_filters_answers_the_first_page(monkeypatch):
    cp_active.use(monkeypatch, lambda: ("absent", None, None))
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


# -- step 5 on a real PostgreSQL ------------------------------------------------------------------------------
# The live case: a schema built as the other live cases build it (combat_evidence_pg.case), each read
# called as the tab's door calls it (cheat_page_direct.call) in a session of that schema. It FAILS rather than skips
# without its server unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1 (seat_evidence_pg.require_live_pg).

@pytest.fixture(scope="module")
def live():
    sys.path.insert(0, HERE)
    import seat_evidence_pg as sp
    sp.require_live_pg()
    import combat_evidence_pg as cpg
    loop = asyncio.new_event_loop()
    cmgr = cpg.case("cheatfixb")
    c, sm, _snaps = loop.run_until_complete(cmgr.__aenter__())
    mp = pytest.MonkeyPatch()

    try:
        yield types.SimpleNamespace(run=loop.run_until_complete, sm=sm, mp=mp)
    finally:
        mp.undo()
        loop.run_until_complete(cmgr.__aexit__(None, None, None))
        loop.close()


def _live_get(live, read, **query):
    """(status, body) of `read` for the admin STEAM (cheat_page_direct.call)."""
    return live.run(cheat_page_direct.call(live.sm, read, STEAM, **query))


def test_r1_9_live_inside_a_read_the_transaction_is_repeatable_read_read_only_with_the_limit(live):
    from sqlalchemy import text

    async def build_overview(db, now=None):
        out = {}
        for k in ("transaction_isolation", "transaction_read_only", "statement_timeout"):
            out[k] = (await db.execute(text("SHOW " + k))).scalar()
        return out
    live.mp.setattr(cp, "build_overview", build_overview)
    status, body = _live_get(live, "overview")
    assert status == 200, body
    assert body == {"transaction_isolation": "repeatable read", "transaction_read_only": "on",
                    "statement_timeout": "5s"}


async def _live_answer(live, read, **query):
    """The build's own result or exception, unmapped."""
    async with live.sm() as db:
        return await cheat_page_direct.answer(db, read, STEAM, query)


def test_r1_37_live_a_statement_that_sleeps_past_the_limit_is_cut_by_the_statement_limit(live):
    from sqlalchemy import text

    async def build_players(db, request, now=None):
        await db.execute(text("SELECT pg_sleep(9)"))
        return {"slept": True}
    live.mp.setattr(cp, "build_players", build_players)
    t0 = time.monotonic()
    with pytest.raises(DBAPIError) as e:
        live.run(_live_answer(live, "players"))
    took = time.monotonic() - t0
    assert cp.cp_query_cancelled(e.value), e.value                     # PostgreSQL's query_canceled
    assert 4.5 <= took < 8.0, took                                     # cut at the 5 s limit, not after the sleep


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
    with pytest.raises(DBAPIError):
        live.run(_live_answer(live, "cheats"))
    assert seen == ["25006"], seen                                   # read_only_sql_transaction


def test_r1_19_live_an_unknown_game_leaves_its_committed_row(live):
    from sqlalchemy import text
    mid = str(uuid.uuid4())
    status, body = _live_get(live, "game", match_id=mid)
    assert (status, body) == (404, {"detail": "not_found"}), body

    async def rows():
        async with live.sm() as s:
            return (await s.execute(text(
                "SELECT action, admin_steam_id, details->>'shape' shape FROM admin_actions "
                "WHERE target_match_id = CAST(:m AS uuid)"), {"m": mid})).mappings().all()
    got = [dict(x) for x in live.run(rows())]
    assert got == [{"action": "cheat_tab_read", "admin_steam_id": STEAM, "shape": "game"}]
