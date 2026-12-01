"""ROSTER-OWNER-1 against a real PostgreSQL: owner-only changes to the admin
list (POST /api/v1/admin/admins/add and /remove), the roster read's
viewer_is_owner flag, and an account deletion's removal of its admin row.

T1 the owner adds then removes: 200, one log row each.
T2 a non-owner admin: 403 owner_only, nothing written.        mutant: step 4 dropped (add).
T3 a non-admin: 403 "Not an admin", nothing written.
T4 the owner without a verified session: 401, the flag false. mutant: the flag without the session (roster read).
T5 removing the owner: 409 owner_row_kept, the row stays.     mutant: step 5 dropped (remove).
T6 each route twice: one change, one log row.
T7 the log's write raising: the route raises (the app answers 500), the list unchanged.
T8 deleting an admin who granted another and wrote a ban: the row gone, the
   grant's author the anonymised steam_id, one admin_remove row without the
   raw id.                                                    mutant: the deletion's DELETE dropped.
T9 a census: the statements that write admin_users in main.py stand only in
   the two routes and in the deletion's helper, which only delete_player_data
   calls.                                                     mutant: a planted writer.
   And (ruling Q3) the mappers configure with player_bans declaring no key
   to admin_users.                                            mutant: the key declared.
Control (green at the base too): a non-owner admin's roster read answers the
same list as the owner's, each entry with the six keys of 1.41.0's parser.

One case schema for the module, built by the ladder harness's procedure
(test_title_ladder_hooks_live._build), dropped at the end:

    LADDER_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<lane database>
    LADDER_TEST_PG_OPTOUT=1   waives the live cases deliberately (else they FAIL)

The routes commit, so each check makes its own accounts with fresh synthetic
ids (below the first individual-account SteamID64) and reads only its own
rows; the owner constant is set to the check's own owner. Every name is
invented.

A mutant replaces one module attribute of main (a helper or a statement's
text, never a file): its check must fail by an assertion, which prints its
red line, with the unchanged check green before and after it (MUTANTS).
"""
import ast
import asyncio
import collections
import hashlib
import hmac
import inspect
import itertools
import os
import re
import sys
import types
import uuid
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.path.normpath(os.path.join(HERE, "..", "api"))
for _p in (API, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

import main  # noqa: E402
import cf_asm  # noqa: E402
import ladder_pg_harness as harness  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402

ADMIN_SECRET = "roster-owner-admin-secret"
DELETE_SECRET = "roster-owner-delete-secret"
BOUNDS = {"lock_timeout": "10s", "statement_timeout": "120s"}
MAIN_PY = os.path.join(API, "main.py")
_IDS = itertools.count(1)
ENTRY_KEYS = ["steam_id", "display_name", "granted_by_steam_id", "granted_by_name", "granted_at", "notes"]


def _sid():
    """A fresh synthetic 17-digit id below 76561197960265728."""
    return "76561190436%06d" % next(_IDS)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(scope="module")
def case():
    lh._require_live_pg()
    built = {}

    async def build():
        c = harness.CaseSchema(lh.DSN, "roster_owner")
        await c.__aenter__()
        try:
            await lh._build(c)
        except BaseException:
            await c.__aexit__(None, None, None)
            raise
        built.update(schema=c.schema, own=c.own)
        await c.conn.close()
    _run(build())
    try:
        yield built["schema"]
    finally:
        async def drop():
            conn = await harness.connect_bound(lh.DSN, built["schema"])
            try:
                await harness.drop_case_schema(conn, built["schema"], built["own"])
            finally:
                await conn.close()
        _run(drop())


@pytest.fixture
def secrets(monkeypatch):
    monkeypatch.setattr(main, "ADMIN_HMAC_SECRET", ADMIN_SECRET)
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", DELETE_SECRET)
    monkeypatch.delenv("STEAM_WEB_API_KEY", raising=False)
    return monkeypatch


def _with(schema, body):
    async def go():
        engine = create_async_engine(
            harness.async_dsn(lh.DSN), poolclass=NullPool,
            connect_args={"server_settings": {"search_path": harness.quoted(schema), **BOUNDS}})
        try:
            return await body(async_sessionmaker(engine, expire_on_commit=False))
        finally:
            await engine.dispose()
    return _run(go())


def _go(schema, check, mp):
    return _with(schema, lambda sm: check(sm, mp))


# -- requests and rows ------------------------------------------------------------

class _Req:
    """What the routes read off a request: the session header."""

    def __init__(self, token=None):
        self.headers = {"X-Session-Token": token} if token else {}
        self.client = None
        self.url = "http://roster.test/"
        self.state = types.SimpleNamespace()


def _sig(who, word, target=""):
    return hmac.new(ADMIN_SECRET.encode(), ("admin:%s:%s:%s" % (who, word, target)).encode(),
                    hashlib.sha256).hexdigest()


Acct = collections.namedtuple("Acct", "pid sid token")


async def _account(sm, *, admin=False, granted_by=None, session=True, verified=True):
    """A live players row; with admin, its admin_users row; with session, a
    session row of its own (verified or not) whose token the account sends."""
    pid, sid, token = uuid.uuid4(), _sid(), "roster-token-" + uuid.uuid4().hex
    async with sm() as db:
        await lh._insert(db, "players", {"id": pid, "steam_id": sid, "display_name": "Roster " + sid[-4:]})
        if admin:
            await db.execute(text("INSERT INTO admin_users (steam_id, granted_by_steam_id) VALUES (:s, :g)"),
                             {"s": sid, "g": granted_by})
        if session:
            await lh._insert(db, "steam_sessions", {
                "steam_id": sid, "token_hash": hashlib.sha256(token.encode()).hexdigest(),
                "verified": verified, "expires_at": datetime.now(timezone.utc) + timedelta(hours=1)})
        await db.commit()
    return Acct(pid, sid, token)


async def _owner(sm, mp, **kw):
    acct = await _account(sm, admin=True, **kw)
    mp.setattr(main, "ADMIN_ROSTER_OWNER_STEAM_ID", acct.sid)
    return acct


async def _change(sm, word, who, target, token=None, signature=None):
    """One call of the route of `word` (admin_add or admin_remove) as `who`:
    (200, answer), (status, detail) of its refusal, or ("raised", the
    exception's type name) for any other exception (the app answers 500)."""
    name = {"admin_add": "admin_roster_add", "admin_remove": "admin_roster_remove"}[word]
    fn = getattr(main, name, None)
    assert fn is not None, "main has no route function %s" % name
    body = types.SimpleNamespace(admin_steam_id=who, target_steam_id=target,
                                 hmac_signature=signature or _sig(who, word, target))
    async with sm() as db:
        try:
            return 200, await fn(body, _Req(token), _slot=None, db=db)
        except HTTPException as e:
            return e.status_code, e.detail
        except Exception as e:  # noqa: BLE001 -- the answer the app turns into 500
            return "raised", type(e).__name__
        finally:
            await db.rollback()


async def _roster_read(sm, who, token=None):
    """The roster read's whole answer, as `who` with `token`."""
    kw = {}
    if "request" in inspect.signature(main.admin_list_admins).parameters:
        kw["request"] = _Req(token)
    async with sm() as db:
        try:
            return await main.admin_list_admins(admin_steam_id=who, hmac_signature=_sig(who, "admins_list", ""),
                                                db=db, **kw)
        finally:
            await db.rollback()


async def _roster(sm):
    """admin_users as {steam_id: granted_by_steam_id}."""
    async with sm() as db:
        rows = (await db.execute(text("SELECT steam_id, granted_by_steam_id FROM admin_users"))).all()
        await db.rollback()
    return {r[0]: r[1] for r in rows}


async def _log(sm, target):
    """The roster records naming `target`: (actor, action, target, affected, cause)."""
    async with sm() as db:
        rows = (await db.execute(text(
            "SELECT admin_steam_id, action, target_steam_id, affected_steam_ids, details->>'cause'"
            "  FROM admin_actions WHERE action IN ('admin_add', 'admin_remove') AND target_steam_id = :t"
            " ORDER BY created_at, id"), {"t": target})).all()
        await db.rollback()
    return [(r[0], r[1], r[2], list(r[3] or []), r[4]) for r in rows]


async def _log_count(sm):
    async with sm() as db:
        n = (await db.execute(text("SELECT count(*) FROM admin_actions"))).scalar()
        await db.rollback()
    return n


async def _snapshot(sm):
    return await _roster(sm), await _log_count(sm)


# -- the checks -------------------------------------------------------------------

async def check_t1_owner_adds_then_removes(sm, mp):
    owner = await _owner(sm, mp)
    t = await _account(sm)
    got = await _change(sm, "admin_add", owner.sid, t.sid, owner.token)
    assert got == (200, {"status": "added", "steam_id": t.sid}), got
    assert (await _roster(sm)).get(t.sid, "absent") == owner.sid
    assert await _log(sm, t.sid) == [(owner.sid, "admin_add", t.sid, [t.sid], None)]
    read = await _roster_read(sm, owner.sid, owner.token)
    assert read.get("viewer_is_owner") is True, read.get("viewer_is_owner")
    got = await _change(sm, "admin_remove", owner.sid, t.sid, owner.token)
    assert got == (200, {"status": "removed", "steam_id": t.sid}), got
    assert t.sid not in await _roster(sm)
    assert await _log(sm, t.sid) == [(owner.sid, "admin_add", t.sid, [t.sid], None),
                                     (owner.sid, "admin_remove", t.sid, [t.sid], None)]


async def check_t2_a_non_owner_admin_is_refused(sm, mp):
    await _owner(sm, mp)
    m = await _account(sm, admin=True)
    other = await _account(sm, admin=True)
    t = await _account(sm)
    before = await _snapshot(sm)
    got = await _change(sm, "admin_add", m.sid, t.sid, m.token)
    assert got == (403, "owner_only"), got
    got = await _change(sm, "admin_remove", m.sid, other.sid, m.token)
    assert got == (403, "owner_only"), got
    assert await _snapshot(sm) == before
    read = await _roster_read(sm, m.sid, m.token)
    assert read.get("viewer_is_owner") is False, read.get("viewer_is_owner")


async def check_t3_a_non_admin_is_refused(sm, mp):
    await _owner(sm, mp)
    p = await _account(sm)
    other = await _account(sm, admin=True)
    t = await _account(sm)
    before = await _snapshot(sm)
    assert await _change(sm, "admin_add", p.sid, t.sid, p.token) == (403, "Not an admin")
    assert await _change(sm, "admin_remove", p.sid, other.sid, p.token) == (403, "Not an admin")
    assert await _snapshot(sm) == before


async def check_t4_the_owner_without_a_verified_session(sm, mp):
    owner = await _owner(sm, mp, verified=False)
    other = await _account(sm, admin=True)
    t = await _account(sm)
    for token in (owner.token, None):          # an unverified session row; no session token at all
        read = await _roster_read(sm, owner.sid, token)
        assert list(read) == ["admins", "count", "viewer_is_owner"], list(read)
        assert read["viewer_is_owner"] is False, (token is None, read["viewer_is_owner"])
    before = await _snapshot(sm)
    for token in (owner.token, None):
        assert await _change(sm, "admin_add", owner.sid, t.sid, token) == (401, "session_required")
        assert await _change(sm, "admin_remove", owner.sid, other.sid, token) == (401, "session_required")
    assert await _snapshot(sm) == before


async def check_t5_the_owner_row_is_kept(sm, mp):
    owner = await _owner(sm, mp)
    before = await _snapshot(sm)
    got = await _change(sm, "admin_remove", owner.sid, owner.sid, owner.token)
    assert got == (409, "owner_row_kept"), got
    assert owner.sid in await _roster(sm)
    assert await _snapshot(sm) == before


async def check_t6_each_route_twice(sm, mp):
    owner = await _owner(sm, mp)
    t = await _account(sm)
    assert await _change(sm, "admin_add", owner.sid, t.sid, owner.token) == (
        200, {"status": "added", "steam_id": t.sid})
    after_one = await _snapshot(sm)
    assert await _change(sm, "admin_add", owner.sid, t.sid, owner.token) == (
        200, {"status": "already_admin", "steam_id": t.sid})
    assert await _snapshot(sm) == after_one
    assert await _change(sm, "admin_remove", owner.sid, t.sid, owner.token) == (
        200, {"status": "removed", "steam_id": t.sid})
    after_two = await _snapshot(sm)
    assert await _change(sm, "admin_remove", owner.sid, t.sid, owner.token) == (
        200, {"status": "not_admin", "steam_id": t.sid})
    assert await _snapshot(sm) == after_two
    assert [r[1] for r in await _log(sm, t.sid)] == ["admin_add", "admin_remove"]


async def check_t7_a_failing_log_write_changes_nothing(sm, mp):
    owner = await _owner(sm, mp)
    t = await _account(sm)
    m = await _account(sm, admin=True)

    async def planted(*a, **k):
        raise RuntimeError("planted log failure")
    mp.setattr(main, "_modlog_write", planted)
    before = await _snapshot(sm)
    assert await _change(sm, "admin_add", owner.sid, t.sid, owner.token) == ("raised", "RuntimeError")
    assert await _change(sm, "admin_remove", owner.sid, m.sid, owner.token) == ("raised", "RuntimeError")
    assert await _snapshot(sm) == before
    assert m.sid in before[0] and t.sid not in before[0]


async def _rate_count(sm, admin_sid):
    """The rate gate's own count for `admin_sid` (_ban_rate_gate_or_raise's
    statement: its bans of the last five minutes)."""
    async with sm() as db:
        n = (await db.execute(text(
            "SELECT COUNT(*) FROM player_bans "
            "WHERE banned_by_steam_id = :adm AND banned_at > NOW() - INTERVAL '5 minutes'"),
            {"adm": admin_sid})).scalar()
        await db.rollback()
    return n


async def _ban_authors(sm, ban_id):
    async with sm() as db:
        r = (await db.execute(text("SELECT banned_by_steam_id, unbanned_by_steam_id FROM player_bans WHERE id = :i"),
                              {"i": ban_id})).one()
        await db.rollback()
    return tuple(r)


async def _active_list_entry(sm, owner, target_sid):
    """The active bans list's whole answer for a search of `target_sid`, and its one entry."""
    async with sm() as db:
        try:
            got = await main.admin_list_bans(admin_steam_id=owner.sid, hmac_signature=_sig(owner.sid, "list_bans"),
                                             search=target_sid, limit=None, offset=0, db=db)
        finally:
            await db.rollback()
    entries = [e for e in got["bans"] if e["steam_id"] == target_sid]
    assert len(entries) == 1, entries
    return got, entries[0]


async def _ended_entry(sm, owner, target_sid):
    async with sm() as db:
        try:
            got = await main.admin_bans_ended(admin_steam_id=owner.sid, hmac_signature=_sig(owner.sid, "bans_ended"),
                                              limit=20, offset=0, search=target_sid, db=db)
        finally:
            await db.rollback()
    entries = [e for e in got["bans"] if e["steam_id"] == target_sid]
    assert len(entries) == 1, entries
    return entries[0]


async def check_t8_a_deleted_admin_leaves_the_list(sm, mp):
    owner = await _owner(sm, mp)
    a = await _account(sm, admin=True, granted_by=owner.sid)
    b = await _account(sm, admin=True, granted_by=a.sid)
    c = await _account(sm)          # under an active ban that a wrote
    d = await _account(sm)          # its ended ban was lifted by a
    e = await _account(sm)          # under an active ban that the owner wrote (the rate gate's control)
    now = datetime.now(timezone.utc)
    async with sm() as db:
        c_ban = (await db.execute(text(
            "INSERT INTO player_bans (steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
            " VALUES (:s, 'griefing', :by, NOW(), :end) RETURNING id"),
            {"s": c.sid, "by": a.sid, "end": now + timedelta(days=1)})).scalar()
        d_ban = (await db.execute(text(
            "INSERT INTO player_bans (steam_id, reason, banned_by_steam_id, banned_at, expires_at,"
            "                         unbanned_at, unbanned_by_steam_id)"
            " VALUES (:s, 'griefing', :by, :start, :end, :lift, :lifter) RETURNING id"),
            {"s": d.sid, "by": owner.sid, "start": now - timedelta(hours=2), "end": now + timedelta(days=1),
             "lift": now - timedelta(hours=1), "lifter": a.sid})).scalar()
        await db.execute(text(
            "INSERT INTO player_bans (steam_id, reason, banned_by_steam_id, banned_at, expires_at)"
            " VALUES (:s, 'griefing', :by, NOW(), :end)"), {"s": e.sid, "by": owner.sid, "end": now + timedelta(days=1)})
        await db.commit()
    owner_count = await _rate_count(sm, owner.sid)
    assert owner_count >= 1, owner_count
    ended_before = await _ended_entry(sm, owner, d.sid)
    assert ended_before["how"] == "lifted", ended_before
    _, listed_before = await _active_list_entry(sm, owner, c.sid)
    assert listed_before["banned_by_steam_id"] == a.sid, listed_before
    sig = hmac.new(DELETE_SECRET.encode(), ("delete:%s" % a.sid).encode(), hashlib.sha256).hexdigest()
    async with sm() as db:
        try:
            answer = await main.delete_player_data(a.sid, cf_asm.FakeRequest(), sig=sig, _slot=None, db=db)
        except Exception as err:  # noqa: BLE001 -- a refusal is a red line here, with its words
            raise AssertionError("the deletion did not complete: %s %s" % (type(err).__name__, err))
        finally:
            await db.rollback()
    assert isinstance(answer, dict) and answer.get("status") not in ("not_found", "already_deleted"), answer
    async with sm() as db:
        tomb = (await db.execute(text("SELECT steam_id FROM players WHERE id = :p"), {"p": a.pid})).scalar()
        raw_rows = (await db.execute(text(
            "SELECT count(*) FROM admin_actions aa WHERE aa.action = 'admin_remove'"
            "   AND CAST(aa.* AS text) LIKE '%' || :raw || '%'"), {"raw": a.sid})).scalar()
        await db.rollback()
    assert tomb and tomb.startswith("deleted_"), tomb
    roster = await _roster(sm)
    assert a.sid not in roster, "the deleted account's admin row stayed"
    assert roster.get(b.sid) == tomb, (roster.get(b.sid), tomb)
    assert await _log(sm, tomb) == [("system", "admin_remove", tomb, [], "account_deleted")]
    assert raw_rows == 0, raw_rows
    read = await _roster_read(sm, owner.sid, owner.token)
    entry = [e for e in read["admins"] if e["steam_id"] == b.sid]
    assert len(entry) == 1 and entry[0]["granted_by_steam_id"] == tomb, entry
    assert entry[0]["granted_by_name"] == "[Deleted User]", entry
    assert a.sid not in [x["steam_id"] for x in read["admins"]]
    # Ruling (a), Q1: the active ban's author is the tombstone; the gate's count of every live admin stands.
    assert (await _ban_authors(sm, c_ban))[0] == tomb, await _ban_authors(sm, c_ban)
    assert await _rate_count(sm, owner.sid) == owner_count
    assert await _rate_count(sm, a.sid) == 0
    # Q2: the ended ban's lifter is the tombstone; its word stands.
    assert (await _ban_authors(sm, d_ban))[1] == tomb, await _ban_authors(sm, d_ban)
    ended_after = await _ended_entry(sm, owner, d.sid)
    assert ended_after["how"] == ended_before["how"] == "lifted", (ended_before, ended_after)
    assert ended_after["ended_by_name"] == "[Deleted User]", ended_after
    # Reader 3: the bans list names a tombstoned author "[Deleted User]", and its answer holds no raw id of a.
    whole, listed_after = await _active_list_entry(sm, owner, c.sid)
    assert listed_after["banned_by_steam_id"] == tomb, listed_after
    assert listed_after["banned_by_name"] == "[Deleted User]", listed_after
    assert a.sid not in repr(whole), "the bans list's answer holds the deleted account's raw id"


async def check_control_a_non_owner_reads_the_same_list(sm, mp):
    owner = await _account(sm, admin=True)
    m1 = await _account(sm, admin=True, granted_by=owner.sid)
    m2 = await _account(sm, admin=True, granted_by=m1.sid)
    by_owner = await _roster_read(sm, owner.sid, owner.token)
    by_m1 = await _roster_read(sm, m1.sid, m1.token)
    assert by_owner["admins"] == by_m1["admins"] and by_owner["count"] == by_m1["count"]
    assert by_m1["count"] == len(by_m1["admins"])
    mine = [e for e in by_m1["admins"] if e["steam_id"] in (owner.sid, m1.sid, m2.sid)]
    assert len(mine) == 3, mine
    for e in by_m1["admins"]:
        assert list(e) == ENTRY_KEYS, list(e)
    assert list(by_m1)[:2] == ["admins", "count"], list(by_m1)


# -- T9: the census of admin_users writers in main.py -------------------------------

_WRITE_RX = re.compile(r"\b(?:INSERT\s+INTO|DELETE\s+FROM|UPDATE)\s+admin_users\b", re.I)
# Where each statement that writes admin_users stands: a module-level function,
# or a module-level constant that one function alone names.
WRITERS = {"admin_roster_add": 1, "admin_roster_remove": 1, "_admin_roster_forget": 1,
           "_ADMIN_ROSTER_FORGET_DELETE_SQL": 1}


def admin_users_writers(source):
    """{function or constant name: the writes of admin_users it holds}: string
    constants whose text writes the table, ORM AdminUser(...) constructions,
    and update(AdminUser) / delete(AdminUser) forms, by the module-level
    definition that holds them."""
    tree = ast.parse(source)
    out = collections.Counter()
    for top in tree.body:
        if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            owner = top.name
        elif isinstance(top, (ast.Assign, ast.AnnAssign)):
            targets = top.targets if isinstance(top, ast.Assign) else [top.target]
            owner = ",".join(t.id for t in targets if isinstance(t, ast.Name)) or "<module>"
        else:
            owner = "<module>"
        for n in ast.walk(top):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and _WRITE_RX.search(n.value):
                out[owner] += len(_WRITE_RX.findall(n.value))
            elif isinstance(n, ast.Call):
                f = n.func
                fname = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
                if fname == "AdminUser":
                    out[owner] += 1
                elif fname in ("update", "delete") and any(
                        isinstance(a, ast.Name) and a.id == "AdminUser" for a in n.args):
                    out[owner] += 1
    return dict(out)


def _namers(source, name):
    """The module-level functions whose body names `name` (a load or a call)."""
    tree = ast.parse(source)
    return sorted({top.name for top in tree.body if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef))
                   for n in ast.walk(top) if isinstance(n, ast.Name) and n.id == name
                   and isinstance(n.ctx, ast.Load)})


def check_t9_census(source):
    got = admin_users_writers(source)
    assert got == WRITERS, {"extra": {k: v for k, v in got.items() if WRITERS.get(k) != v},
                            "missing": sorted(set(WRITERS) - set(got))}
    assert _namers(source, "_admin_roster_forget") == ["delete_player_data"], _namers(source, "_admin_roster_forget")
    assert _namers(source, "_ADMIN_ROSTER_FORGET_DELETE_SQL") == ["_admin_roster_forget"]


def _main_source():
    with open(MAIN_PY, encoding="utf-8") as fh:
        return fh.read()


# -- tests ---------------------------------------------------------------------------

def test_t1_the_owner_adds_then_removes(case, secrets):
    _go(case, check_t1_owner_adds_then_removes, secrets)


def test_t2_a_non_owner_admin_is_refused(case, secrets):
    _go(case, check_t2_a_non_owner_admin_is_refused, secrets)


def test_t3_a_non_admin_is_refused(case, secrets):
    _go(case, check_t3_a_non_admin_is_refused, secrets)


def test_t4_the_owner_without_a_verified_session(case, secrets):
    _go(case, check_t4_the_owner_without_a_verified_session, secrets)


def test_t5_the_owner_row_is_kept(case, secrets):
    _go(case, check_t5_the_owner_row_is_kept, secrets)


def test_t6_each_route_twice(case, secrets):
    _go(case, check_t6_each_route_twice, secrets)


def test_t7_a_failing_log_write_changes_nothing(case, secrets):
    _go(case, check_t7_a_failing_log_write_changes_nothing, secrets)


def test_t8_a_deleted_admin_leaves_the_list(case, secrets):
    _go(case, check_t8_a_deleted_admin_leaves_the_list, secrets)


def test_control_a_non_owner_reads_the_same_list(case, secrets):
    _go(case, check_control_a_non_owner_reads_the_same_list, secrets)


def test_t9_the_admin_users_writers_are_the_listed_ones():
    check_t9_census(_main_source())


def test_t9_mutant_a_planted_writer_is_red(capsys):
    src = _main_source()
    check_t9_census(src)                                                     # control before
    planted = src + ('\n\nasync def _roster_planted(db):\n'
                     '    await db.execute(text("UPDATE admin_users SET notes = NULL"))\n')
    with pytest.raises(AssertionError) as e:
        check_t9_census(planted)
    with capsys.disabled():
        print("\nRED check_t9_census [a planted writer]: %s" % " ".join(str(e.value).split())[:110])
    check_t9_census(src)                                                     # control after


def check_t9_models(table):
    """The integrator's ruling on Q3: the model says what the database is after
    436. The mappers configure, and `table` (player_bans) declares no foreign
    key to admin_users, on banned_by_steam_id or any column."""
    from sqlalchemy.orm import configure_mappers
    configure_mappers()
    to_admin = sorted(fk.parent.name for fk in table.foreign_keys
                      if fk.target_fullname.split(".")[0] == "admin_users")
    assert to_admin == [], "player_bans declares a key to admin_users on %s" % to_admin
    assert not table.c.banned_by_steam_id.foreign_keys, "banned_by_steam_id declares a key"


def test_t9_the_models_configure_without_the_ban_author_key():
    import models
    check_t9_models(models.PlayerBan.__table__)


def test_t9_mutant_the_ban_author_key_declared_is_red(capsys):
    import models
    import sqlalchemy as sa
    check_t9_models(models.PlayerBan.__table__)                              # control before
    planted = sa.Table("player_bans", sa.MetaData(),
                       sa.Column("id", sa.Integer, primary_key=True),
                       sa.Column("banned_by_steam_id", sa.String(20), sa.ForeignKey("admin_users.steam_id")))
    with pytest.raises(AssertionError) as e:
        check_t9_models(planted)
    with capsys.disabled():
        print("\nRED check_t9_models [the key declared]: %s" % " ".join(str(e.value).split())[:110])
    check_t9_models(models.PlayerBan.__table__)                              # control after


async def _always_verified(request, steam_id, db):
    return True


def _const(value):
    return lambda old: value


def _author_join_live_only(old):
    """_BAN_LIST_SQL with its author join kept to live rows (the base's form)."""
    was = "LEFT JOIN players ab ON ab.steam_id = pr.banned_by_steam_id"
    assert old.count(was) == 1 and "ab.deleted_at" not in old, "the author join is not where the mutant expects it"
    return old.replace(was, was + " AND ab.deleted_at IS NULL")


# (check, main's attribute, the replacement made from its value, what the replacement drops)
MUTANTS = [
    (check_t2_a_non_owner_admin_is_refused, "_is_roster_owner", _const(lambda steam_id: True), "step 4 (add)"),
    (check_t4_the_owner_without_a_verified_session, "_strict_steam_session_ok", _const(_always_verified),
     "the flag's session requirement (roster read)"),
    (check_t5_the_owner_row_is_kept, "_roster_row_kept_or_409", _const(lambda target: None), "step 5 (remove)"),
    (check_t8_a_deleted_admin_leaves_the_list, "_ADMIN_ROSTER_FORGET_DELETE_SQL",
     _const("SELECT CAST(NULL AS text) AS steam_id WHERE FALSE"), "the deletion's DELETE"),
    (check_t8_a_deleted_admin_leaves_the_list, "_ADMIN_ROSTER_FORGET_BANNED_BY_SQL",
     _const("SELECT 1 WHERE FALSE"), "the deletion's ban author statement"),
    (check_t8_a_deleted_admin_leaves_the_list, "_ADMIN_ROSTER_FORGET_UNBANNED_BY_SQL",
     _const("SELECT 1 WHERE FALSE"), "the deletion's ban lifter statement"),
    (check_t8_a_deleted_admin_leaves_the_list, "_BAN_LIST_SQL", _author_join_live_only,
     "the bans list's deleted-user name"),
]


@pytest.mark.parametrize("check,attr,make,what", MUTANTS, ids=["%s-%s" % (m[0].__name__[6:8], m[1]) for m in MUTANTS])
def test_mutant(case, secrets, check, attr, make, what, capsys):
    _go(case, check, secrets)                                               # control before
    assert hasattr(main, attr), "main has no %s to replace" % attr
    new = make(getattr(main, attr))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(main, attr, new)
        with pytest.raises(AssertionError) as e:
            _go(case, check, mp)
    with capsys.disabled():
        print("\nRED %s %s [%s]: %s" % (check.__name__, attr, what, " ".join(str(e.value).split())[:110]))
    _go(case, check, secrets)                                               # control after
