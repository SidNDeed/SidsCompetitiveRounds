"""RJ-TRIAGE part 1: the read-only quarantine triage view, EXECUTED.

The three routes (V1 summary, V2 one group, D1 the digest feed), their shared
read-transaction primitive and the post-COMMIT seal, run against a real
PostgreSQL. Every control here pairs with a mutation that turns it RED and an
inert twin at the same site that stays GREEN; the mutation runner
(rj_triage_controls.py beside this file) plants both and records the result.

Live PostgreSQL is REQUIRED, and a missing DSN FAILS, naming the variable:
    RJ_TRIAGE_TEST_PG_DSN=postgresql+asyncpg://user@host:port/<lane database>
    RJ_TRIAGE_TEST_PG_OPTOUT=1   says out loud that this run skips them
(the harness shape of test_ffa_game_number_anchor.py's gate). An unrun K2c
must never read as a pass.

The routes run on database.py's OWN engines -- redirected to the lane
database through a do_connect listener -- so the seal's production listener
attachment is the thing under test (K15, K15b). K2c alone runs on its own
engine: a pool of one connection whose three timeouts are forced to 0, so no
server or role default can stand in for the route's own settings.

Optional: RJ_TRIAGE_PG_LOG names a file the K2c cases append their observer
record to; RJ_TRIAGE_PG_SERVER_LOG names the server's own log, from which
case (ii) quotes the lines of the route's backend.
"""

import ast
import asyncio
import gc
import hashlib
import hmac
import inspect
import json
import math
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import asyncpg.exceptions as apg_exc
import httpx
import pytest
import sqlalchemy.exc as sa_exc
from fastapi import FastAPI, HTTPException
from sqlalchemy import event, text
from sqlalchemy.dialects.postgresql.asyncpg import AsyncAdapt_asyncpg_dbapi as sa_asyncpg_dbapi
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import database
import main
import schemas
from ban_read_tables import ban_read_ddl

MAIN_SRC = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api", "main.py"))
MODELS_SRC = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "api", "models.py"))

# ── live PostgreSQL gate ──────────────────────────────────────────────────

DSN = os.environ.get("RJ_TRIAGE_TEST_PG_DSN")


def _optout(raw) -> bool:
    """Only an affirmative word opts out; "0", "false" or an unknown value do
    not, so the live checks then FAIL and name the DSN (#438)."""
    return str(raw or "").strip().lower() in {"1", "true", "yes", "on"}


OPTOUT = _optout(os.environ.get("RJ_TRIAGE_TEST_PG_OPTOUT"))


def require_pg():
    if DSN:
        return DSN
    if OPTOUT:
        pytest.skip("RJ_TRIAGE_TEST_PG_OPTOUT is set -- live-PostgreSQL checks deliberately "
                    "not run in this invocation")
    pytest.fail(
        "RJ_TRIAGE_TEST_PG_DSN is not set, so the triage routes, their READ ONLY transaction, "
        "the post-COMMIT seal and the lock-holding bound were never executed. Set "
        "RJ_TRIAGE_TEST_PG_DSN=postgresql+asyncpg://... to run them, or "
        "RJ_TRIAGE_TEST_PG_OPTOUT=1 to say out loud that this run skips them.")


@pytest.mark.parametrize("raw,opts_out", [
    ("1", True), ("true", True), ("TRUE", True), (" yes ", True), ("on", True),
    ("0", False), ("false", False), ("no", False), ("off", False),
    ("", False), (None, False), ("maybe", False),
])
def test_only_an_affirmative_opt_out_turns_the_live_checks_into_skips(raw, opts_out):
    assert _optout(raw) is opts_out


def test_the_live_checks_cannot_be_skipped_by_a_missing_dsn_alone():
    src = inspect.getsource(require_pg)
    assert "pytest.fail(" in src
    mod = sys.modules[__name__]
    for name in dir(mod):
        fn = getattr(mod, name)
        if callable(fn) and name.startswith("test_pg_"):
            marks = {m.name for m in getattr(fn, "pytestmark", [])}
            assert "skipif" not in marks and "skip" not in marks, name
    saved_dsn, saved_opt = globals()["DSN"], globals()["OPTOUT"]
    globals()["DSN"], globals()["OPTOUT"] = None, False
    try:
        with pytest.raises(BaseException) as ex:
            require_pg()
        assert "Failed" in type(ex.value).__name__
        assert "RJ_TRIAGE_TEST_PG_DSN" in str(ex.value)
        globals()["OPTOUT"] = True
        with pytest.raises(BaseException) as sk:
            require_pg()
        assert "Skipped" in type(sk.value).__name__
    finally:
        globals()["DSN"], globals()["OPTOUT"] = saved_dsn, saved_opt


def run(coro):
    return asyncio.run(coro)


# ── schema: the columns the routes, the capture and the checksums touch ───
# match_report_quarantine and its three indexes are 169's DDL verbatim plus
# 419's two digest columns (QDIG-1), and ffa_lobbies carries 176's is_ranked,
# 187's kills_tiebreak and 378's readmit_v1, which the digest feed reads;
# ffa_matches carries 154's columns plus 327's game_number (NOT NULL, as 327
# leaves it), its source column and idx_ffa_matches_lobby_game. The ten
# checksum tables of K15 exist so a write to any of them is visible.
# (No colon-prefixed word appears in this DDL: text() would read it as a bind.)
SCHEMA = """
DROP TABLE IF EXISTS match_report_quarantine CASCADE;
DROP TABLE IF EXISTS ffa_match_players CASCADE;
DROP TABLE IF EXISTS ffa_matches CASCADE;
DROP TABLE IF EXISTS ffa_lobbies CASCADE;
DROP TABLE IF EXISTS ffa_bets CASCADE;
DROP TABLE IF EXISTS team_matches CASCADE;
DROP TABLE IF EXISTS team_series CASCADE;
DROP TABLE IF EXISTS glicko_ratings_ffa CASCADE;
DROP TABLE IF EXISTS rating_history CASCADE;
DROP TABLE IF EXISTS gold_transactions CASCADE;
DROP TABLE IF EXISTS pc_packs CASCADE;
DROP TABLE IF EXISTS player_bans CASCADE;
DROP TABLE IF EXISTS admin_users CASCADE;
DROP TABLE IF EXISTS players CASCADE;
CREATE TABLE players (
    id UUID PRIMARY KEY,
    steam_id VARCHAR(20) NOT NULL UNIQUE,
    display_name VARCHAR(64) NOT NULL DEFAULT 'Player',
    gold_earned INTEGER NOT NULL DEFAULT 0,
    total_xp INTEGER NOT NULL DEFAULT 0,
    deleted_at TIMESTAMPTZ,
    last_seen TIMESTAMPTZ
);
CREATE TABLE admin_users (
    steam_id VARCHAR(20) PRIMARY KEY,
    granted_by_steam_id VARCHAR(20),
    granted_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    notes VARCHAR(256)
);
CREATE TABLE ffa_lobbies (
    id UUID PRIMARY KEY,
    status VARCHAR(16) NOT NULL DEFAULT 'active',
    photon_room_id VARCHAR(64),
    region VARCHAR(8),
    player_count SMALLINT NOT NULL DEFAULT 0,
    member_ids UUID[] NOT NULL DEFAULT '{}',
    games_played INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    invalidated_at TIMESTAMPTZ,
    invalidation_reason VARCHAR(64),
    host_player_id UUID REFERENCES players(id),
    is_ranked BOOLEAN NOT NULL DEFAULT TRUE,
    kills_tiebreak BOOLEAN NOT NULL DEFAULT FALSE,
    readmit_v1 BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE ffa_matches (
    id UUID PRIMARY KEY,
    lobby_id UUID REFERENCES ffa_lobbies(id) ON DELETE SET NULL,
    photon_room_id VARCHAR(64) NOT NULL,
    player_count SMALLINT NOT NULL DEFAULT 3,
    winner_id UUID REFERENCES players(id) ON DELETE SET NULL,
    reported_by UUID REFERENCES players(id) ON DELETE SET NULL,
    is_ranked BOOLEAN NOT NULL DEFAULT TRUE,
    ended_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    invalidated_at TIMESTAMPTZ,
    invalidation_reason VARCHAR(64),
    game_number SMALLINT NOT NULL,
    game_number_source VARCHAR(16),
    CONSTRAINT uq_ffa_match_room UNIQUE (photon_room_id)
);
CREATE INDEX idx_ffa_matches_lobby_game ON ffa_matches (lobby_id, game_number);
CREATE TABLE ffa_match_players (
    match_id UUID NOT NULL REFERENCES ffa_matches(id) ON DELETE CASCADE,
    player_id UUID NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    slot SMALLINT,
    rounds_won SMALLINT NOT NULL DEFAULT 0,
    points_total SMALLINT NOT NULL DEFAULT 0,
    placement SMALLINT NOT NULL DEFAULT 1,
    left_early BOOLEAN NOT NULL DEFAULT FALSE,
    kills INTEGER NOT NULL DEFAULT 0,
    absent BOOLEAN NOT NULL DEFAULT FALSE,
    exclusion_reasons TEXT[],
    game_points_at_leave SMALLINT,
    PRIMARY KEY (match_id, player_id)
);
CREATE TABLE team_series (
    id UUID PRIMARY KEY,
    t1a_id UUID, t1b_id UUID, t2a_id UUID, t2b_id UUID,
    t1_series_wins SMALLINT NOT NULL DEFAULT 0,
    t2_series_wins SMALLINT NOT NULL DEFAULT 0,
    status VARCHAR(16) NOT NULL DEFAULT 'active',
    winner_team SMALLINT,
    photon_room_id VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    invalidated_at TIMESTAMPTZ,
    invalidation_reason VARCHAR(64)
);
CREATE TABLE team_matches (
    id UUID PRIMARY KEY,
    series_id UUID,
    t1a_id UUID, t1b_id UUID, t2a_id UUID, t2b_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE glicko_ratings_ffa (
    player_id UUID PRIMARY KEY,
    rating DOUBLE PRECISION NOT NULL DEFAULT 1500,
    rd DOUBLE PRECISION NOT NULL DEFAULT 350,
    games INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE rating_history (
    id BIGSERIAL PRIMARY KEY,
    player_id UUID,
    rating DOUBLE PRECISION,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE gold_transactions (
    id BIGSERIAL PRIMARY KEY,
    player_id UUID,
    amount INTEGER NOT NULL,
    reason VARCHAR(64),
    reference_id TEXT,  -- as 020_economy.sql creates it: the Admin list's verdict reads it (_QAPPLY_SQL_RECEIPT)
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE pc_packs (
    id UUID PRIMARY KEY,
    player_id UUID,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE ffa_bets (
    id UUID PRIMARY KEY,
    lobby_id UUID,
    game_number SMALLINT,
    player_id UUID,
    amount INTEGER NOT NULL DEFAULT 0,
    settled_at TIMESTAMPTZ
);
CREATE TABLE match_report_quarantine (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    mode            VARCHAR(8)  NOT NULL,
    reason          VARCHAR(64) NOT NULL,
    http_status     SMALLINT    NOT NULL,
    group_id        UUID,
    photon_room_id  VARCHAR(64),
    reporter_id     UUID REFERENCES players(id) ON DELETE SET NULL,
    player_ids      UUID[]      NOT NULL DEFAULT '{}',
    payload         JSONB       NOT NULL,
    status          VARCHAR(16) NOT NULL DEFAULT 'pending',
    reviewed_by     UUID REFERENCES players(id) ON DELETE SET NULL,
    reviewed_at     TIMESTAMPTZ,
    review_note     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    digest_posted_at   TIMESTAMPTZ,
    digest_reminded_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_quarantine_room
    ON match_report_quarantine (mode, photon_room_id)
    WHERE photon_room_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_quarantine_pending
    ON match_report_quarantine (created_at DESC) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS idx_quarantine_group
    ON match_report_quarantine (group_id) WHERE group_id IS NOT NULL
"""
# The claims table (QAPPLY-1), whose rows the Admin list's verdict reads
# (_qapply_claim_of): its DDL as migration 426 writes it, read from that file.
_M426_TABLE = re.search(
    r"CREATE TABLE IF NOT EXISTS ffa_game_claims \(.*?\n\);",
    open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sql", "426_ffa_game_claims.sql"),
         encoding="utf-8").read(), re.S).group(0)
SCHEMA += ";\nDROP TABLE IF EXISTS ffa_game_claims CASCADE;\n" + _M426_TABLE[:-1]
# The deletion ledger (018's table) and migration 428's two columns and its
# index (item 43: the held rows' scrub record, which the triage read, the
# digest and the Admin list select, and the ledger they read), each read
# from its own file.
_SQL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sql")
_M018_TABLE = re.search(r"CREATE TABLE IF NOT EXISTS deleted_steam_ids \(.*?\n\);",
                        open(os.path.join(_SQL_DIR, "018_deleted_steam_ids.sql"), encoding="utf-8").read(),
                        re.S).group(0)
_M428_DDL = re.findall(r"^(?:ALTER TABLE|CREATE INDEX) .*?;",
                       open(os.path.join(_SQL_DIR, "428_held_report_scrub_record.sql"), encoding="utf-8").read(),
                       re.S | re.M)
assert len(_M428_DDL) == 3, _M428_DDL
# The walk's place and its hash (the migration of the held walk's marks), from its file as well.
_MARKS_FILE, = [f for f in os.listdir(_SQL_DIR) if re.fullmatch(r"\d+_mail_log_and_held_marks\.sql", f)]
_MARKS_DDL = re.findall(r"^ALTER TABLE (?:deleted_steam_ids|match_report_quarantine)\s.*?;",
                        open(os.path.join(_SQL_DIR, _MARKS_FILE), encoding="utf-8").read(), re.S | re.M)
assert len(_MARKS_DDL) == 2, _MARKS_DDL
SCHEMA += (";\nDROP TABLE IF EXISTS deleted_steam_ids CASCADE;\n" + _M018_TABLE + "\n"
           + "\n".join(_M428_DDL + _MARKS_DDL)[:-1])

WATCHED = ("match_report_quarantine", "ffa_matches", "ffa_match_players", "ffa_lobbies", "team_series")
TEN = WATCHED[:4] + ("players", "glicko_ratings_ffa", "rating_history", "gold_transactions",
                      "pc_packs", "ffa_bets")

T0 = datetime(2026, 9, 1, 12, 0, 0, tzinfo=timezone.utc)
ADMIN = "900000000000000900"
ADMIN_SECRET = "rj-triage-admin-secret"
INTERNAL_KEY = "rj-triage-internal-key"


def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def sig(target: str) -> str:
    return hmac.new(ADMIN_SECRET.encode(), main._admin_canonical(ADMIN, "quarantine", target).encode(),
                    hashlib.sha256).hexdigest()


def steam(n: int) -> str:
    """Synthetic 18-digit ids, outside every real account range."""
    return f"9000000000000{n:05d}"


def room(tag: str, n: int | None) -> str:
    return f"RJT{tag}_120000" + (f"_r{n}" if n is not None else "")


# Seats 1..3 are A, B and C of the walks. An account maps a seat to
# (rounds_won, points_total, kills, left_early, absent).
F, T = False, True
ACC_A = {1: (3, 30, 5, F, F), 2: (1, 20, 2, F, F), 3: (0, 10, 1, F, F)}     # A wins
ACC_B = {1: (1, 15, 2, F, F), 2: (3, 30, 4, F, F), 3: (0, 5, 0, F, F)}      # B wins
ACC_C = {1: (1, 15, 2, F, F), 2: (0, 10, 1, F, F), 3: (3, 30, 4, F, F)}     # C wins
ACC_D = {1: (2, 25, 3, F, F), 2: (1, 20, 2, F, F), 3: (1, 15, 1, F, F)}     # A wins, a fourth account


def vec(ids, acct):
    return {steam(n): (ids[steam(n)],) + tuple(v) for n, v in acct.items()}


def players_of(acct):
    return [(steam(n),) + tuple(v) for n, v in acct.items()]


def pid(ids, n):
    return ids[steam(n)]


def report(lobby, room_id, reporter, winner, players, timeline=None):
    """A report payload as the capture stores it (FfaMatchReport.model_dump()).
    players: [(steam, rounds, points, kills, left_early, absent)]."""
    return schemas.FfaMatchReport(
        lobby_id=str(lobby), photon_room_id=room_id, reported_by_steam_id=reporter,
        winner_steam_id=winner, timeline=timeline,
        players=[{"steam_id": s, "rounds_won": rw, "points_total": pt, "kills": k,
                  "left_early": le, "absent": ab} for (s, rw, pt, k, le, ab) in players]).model_dump()


def cap_of(view, qid):
    return next(c for c in view["captures"] if c["id"] == str(qid))


def keys_of(obj, out=None):
    out = set() if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            keys_of(v, out)
    elif isinstance(obj, list):
        for v in obj:
            keys_of(v, out)
    return out


# ── the environment of one live test ──────────────────────────────────────

def _redirect_for(url):
    """database.py's engines, as the routes get them, pointed at the lane
    database. The listener opens the connection itself, from a copy of the
    engine's connect parameters, and returns it: SQLAlchemy hands every
    do_connect listener the engine's own parameter dict, made once per
    engine, so an edit in place outlives the listener's removal, and every
    later module in the same process that connects through database.py's
    engines reaches this file's lane database (lesson 1240;
    discord_collection_harness._redirect_for has the same form). This
    listener writes nothing to that dict; the test below checks it."""
    def redirect(dialect, conn_rec, cargs, cparams):
        params = dict(cparams, host=url.host, port=url.port, user=url.username, database=url.database)
        if url.password:
            params["password"] = url.password
        else:
            params.pop("password", None)
        return dialect.connect(*cargs, **params)
    return redirect


class _ConnectProbeStop(Exception):
    """Raised by the probe below, so the probe opens no connection."""


def _engine_connect_params(eng):
    """What `eng` would connect with now (the probe of
    test_discord_collection_server.py, in the same form). A do_connect
    listener placed ahead of any other records the parameter dict SQLAlchemy
    hands it and stops the connect before a socket opens; the pool is first
    swapped for an empty one, without closing, so the connect cannot be
    served from a pooled connection. It runs on an event loop of its own and
    leaves the thread's current loop as it was, because it also runs when
    this module is imported (below), before any test body."""
    seen = []

    def probe(dialect, conn_rec, cargs, cparams):
        seen.append({k: (dict(v) if isinstance(v, dict) else v) for k, v in cparams.items()})
        raise _ConnectProbeStop()

    async def attempt():
        await eng.dispose(close=False)
        with pytest.raises(_ConnectProbeStop):
            async with eng.connect():
                pass

    event.listen(eng.sync_engine, "do_connect", probe, insert=True)
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(attempt())
    finally:
        event.remove(eng.sync_engine, "do_connect", probe)
        loop.close()
    assert len(seen) == 1, len(seen)
    return seen[0]


# The baseline of database.py's two engines, captured when this module is
# imported: pytest imports every module before it runs any test body, so no
# test in the process has run yet.
_APP_ENGINE_PARAMS_AT_IMPORT = [_engine_connect_params(e) for e in (database.engine, database.release_engine)]


def _moved_app_engine_params():
    """(engine index, key) of every connect parameter of database.py's two
    engines that differs now from this module's import-time baseline. Names
    only, never values."""
    after = [_engine_connect_params(e) for e in (database.engine, database.release_engine)]
    return [(i, k) for i, (b, a) in enumerate(zip(_APP_ENGINE_PARAMS_AT_IMPORT, after))
            for k in sorted(set(b) | set(a)) if b.get(k) != a.get(k)]


def test_pg_the_harness_leaves_the_app_engines_connect_parameters_as_it_found_them(monkeypatch):
    """Inside the harness both of database.py's engines reach the lane
    database through the redirect; after it, their connect parameters equal
    the ones this module captured at import, so the redirect stayed inside
    the harness (lesson 1240). Only the labels of engines that missed the
    lane and the names of changed keys are reported, never their values."""
    async def body():
        async with Env(monkeypatch) as env:
            reached = {}
            for label, eng in (("database.engine", database.engine),
                               ("database.release_engine", database.release_engine)):
                async with eng.connect() as conn:
                    reached[label] = (await conn.execute(text("SELECT current_database()"))).scalar()
            return env.url.database, reached

    lane, reached = run(body())
    missed = sorted(label for label, name in reached.items() if name != lane)
    assert len(reached) == 2 and not missed, f"an app engine did not reach the lane database: {missed}"
    moved = _moved_app_engine_params()
    assert not moved, f"connect parameters changed since this module was imported (engine index, key): {moved}"


async def _pg(url):
    import asyncpg
    return await asyncpg.connect(host=url.host, port=url.port, user=url.username,
                                 password=url.password or None, database=url.database)


async def _clean_slate(url):
    """#753: terminate only the current role's client backends on the lane database.
    Another role's session may retain a relation lock; the 5 s DDL timeout
    then fails the fixture with its own error."""
    conn = await _pg(url)
    try:
        # The sweep terminates only the current role's client backends.
        # Another role's session may retain a relation lock; the 5 s DDL timeout
        # then fails the fixture with its own error. The previous unfiltered
        # sweep caused setup failures against superuser-owned processes in
        # 8 of 114 and 16 of 114 cases in the two recorded runs (2026-10-20: a
        # superuser session or an autovacuum worker on the lane database made
        # it raise InsufficientPrivilegeError before any case ran).
        await conn.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                           " WHERE datname = current_database() AND pid <> pg_backend_pid()"
                           " AND backend_type = 'client backend' AND usename = current_user")
    finally:
        await conn.close()


def _app():
    app = FastAPI()
    app.add_api_route("/api/v1/admin/quarantine/triage", main.admin_quarantine_triage, methods=["GET"])
    app.add_api_route("/api/v1/admin/quarantine/triage/{mode}/{group_id}",
                      main.admin_quarantine_triage_group, methods=["GET"])
    app.add_api_route("/api/v1/internal/quarantine/digest", main.internal_quarantine_digest,
                      methods=["GET"])
    return app


# The routes' read budget (main._TRIAGE_READ_BUDGET_S, 1.0 s: no read starts
# once t0 + the budget has passed) as the harness sets it for a test whose
# subject is not the budget. The handle's _admit reads the module value at
# every call, so the monkeypatch reaches every read of the request.
WIDE_READ_BUDGET_S = 30.0


class Env:
    """database.py's own engines redirected to the lane database, a fresh
    schema, and a seeding engine of its own.

    A test whose subject is not the read budget needs its routes to get past
    that wall-clock bound to reach its premise, so Env sets the budget to
    WIDE_READ_BUDGET_S for it. A test whose subject is the budget passes
    product_read_budget=True and keeps the product's value: K2c and K21 (the
    budget is part of how a route releases its locks within 5.5 s, and their
    verdict already reads a case (i) route that did not answer 200 as NO
    VERDICT), K6c and K20 (they label a read the budget stopped). The
    server-side bounds _triage_read_txn sets (statement_timeout 2 s,
    lock_timeout 1 s, idle_in_transaction_session_timeout 1 s) are literals
    of its statement, which no test can widen: a read transaction one of
    them ends makes the route answer 503 "ended early", and a test that
    needs a 200 reports that answer as NO VERDICT (_reached). One case stays
    a plain assertion: a count that V2 or D1 runs in its own savepoint and
    that the 2 s bound cancels leaves the route answering 200 without that
    count, and the test's own assertion on the count reads it."""

    def __init__(self, monkeypatch, product_read_budget=False):
        self.mp = monkeypatch
        self._seats = None
        self.product_read_budget = product_read_budget

    async def __aenter__(self):
        self.url = make_url(require_pg())
        await _clean_slate(self.url)
        if not self.product_read_budget:
            self.mp.setattr(main, "_TRIAGE_READ_BUDGET_S", WIDE_READ_BUDGET_S)
        self.mp.setattr(main, "ADMIN_HMAC_SECRET", ADMIN_SECRET)
        self.mp.setattr(main, "MATCH_HMAC_SECRET", "")
        self.mp.setenv("API_SECRET_KEY", INTERNAL_KEY)
        self._redirect = _redirect_for(self.url)
        for eng in (database.engine, database.release_engine):
            event.listen(eng.sync_engine, "do_connect", self._redirect)
        self.seed = create_async_engine(require_pg(), pool_size=2, max_overflow=8)
        async with self.seed.begin() as conn:
            await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            for stmt in [s for s in SCHEMA.split(";") if s.strip()]:
                await conn.execute(text(stmt))
            # player_bans: the FFA report reads every roster member's ban
            # (bans part 2a); from the model metadata, after admin_users.
            for stmt in ban_read_ddl(include_admin_users=False):
                await conn.execute(text(stmt))
            await conn.execute(text("INSERT INTO admin_users (steam_id) VALUES (:s)"), {"s": ADMIN})
        self.app = _app()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False),
                                        base_url="http://triage.test")
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()
        for eng in (database.engine, database.release_engine):
            await eng.dispose()
            event.remove(eng.sync_engine, "do_connect", self._redirect)
        await self.seed.dispose()
        return False

    # -- seeding (each helper commits) --
    async def ex(self, sql, params=None):
        async with self.seed.begin() as conn:
            return await conn.execute(text(sql), params or {})

    async def exmany(self, sql, rows):
        async with self.seed.begin() as conn:
            await conn.execute(text(sql), rows)

    async def scalar(self, sql, params=None):
        async with self.seed.connect() as conn:
            return (await conn.execute(text(sql), params or {})).scalar()

    async def player(self, n: int) -> uuid.UUID:
        pid_ = uuid.uuid4()
        await self.ex("INSERT INTO players (id, steam_id) VALUES (:i, :s)", {"i": pid_, "s": steam(n)})
        return pid_

    async def players(self, *ns):
        return {steam(n): await self.player(n) for n in ns}

    async def seats(self):
        if self._seats is None:
            self._seats = await self.players(1, 2, 3)
        return self._seats

    async def lobby(self, games_played=0, status="active", player_count=3, created=0.0, lid=None):
        lid = lid or uuid.uuid4()
        await self.ex("INSERT INTO ffa_lobbies (id, status, games_played, player_count, created_at)"
                      " VALUES (:i, :st, :g, :pc, :t)",
                      {"i": lid, "st": status, "g": games_played, "pc": player_count, "t": at(created)})
        return lid

    async def settle(self, lobby, number, room_id, vec_, winner, reported_by, ended, created=None,
                     invalidated=False, source="writer"):
        """vec_: {steam: (player_id, rounds, points, kills, left_early, absent)}."""
        mid = uuid.uuid4()
        await self.ex(
            "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, player_count, winner_id, reported_by,"
            " ended_at, created_at, invalidated_at, game_number, game_number_source)"
            " VALUES (:i, :l, :r, :pc, :w, :rb, :e, :c, :inv, :g, :src)",
            {"i": mid, "l": lobby, "r": room_id, "pc": len(vec_), "w": winner, "rb": reported_by,
             "e": at(ended), "c": at(created if created is not None else ended),
             "inv": at(ended) if invalidated else None, "g": number, "src": source})
        await self.exmany(
            "INSERT INTO ffa_match_players (match_id, player_id, rounds_won, points_total, kills,"
            " left_early, absent) VALUES (:m, :p, :rw, :pt, :k, :le, :ab)",
            [{"m": mid, "p": p_, "rw": rw, "pt": pt, "k": k, "le": le, "ab": ab}
             for (p_, rw, pt, k, le, ab) in vec_.values()])
        return mid

    async def ffa_settle(self, lid, number, tag, acct, winner, reporter, ended, room_id=None, **kw):
        ids = await self.seats()
        return await self.settle(lid, number, room_id or room(tag, number), vec(ids, acct), pid(ids, winner),
                                 pid(ids, reporter), ended, **kw)

    async def capture(self, *, mode="ffa", reason, group, room_id, keyed=True, reporter=None,
                      player_ids=(), payload, created, status="pending", http=409, note=None):
        qid = uuid.uuid4()
        await self.ex(
            "INSERT INTO match_report_quarantine (id, mode, reason, http_status, group_id, photon_room_id,"
            " reporter_id, player_ids, payload, status, created_at, reviewed_at, review_note)"
            " VALUES (:i, :m, :r, :h, :g, :room, :rep, :pids, CAST(:pl AS JSONB), :st, :c, :rv, :note)",
            {"i": qid, "m": mode, "r": reason, "h": http, "g": group,
             "room": room_id if keyed else None, "rep": reporter, "pids": list(player_ids),
             "pl": json.dumps(payload, default=str), "st": status, "c": at(created),
             "rv": at(created + 1) if status != "pending" else None, "note": note})
        return qid

    async def ffa_capture(self, lid, room_id, acct, winner, reporter, created,
                          reason="ffa_game_contradiction", keyed=True, timeline=None, **kw):
        ids = await self.seats()
        pl = report(lid, room_id, steam(reporter), steam(winner), players_of(acct), timeline=timeline)
        return await self.capture(reason=reason, group=lid, room_id=room_id, keyed=keyed,
                                  reporter=pid(ids, reporter), player_ids=list(ids.values()),
                                  payload=pl, created=created, **kw)

    async def real_capture(self, *, session=None, **kw):
        """The production capture; a timed caller may supply its prepared session."""
        if session is not None:
            return await main._quarantine_report(session, **kw)
        async with async_sessionmaker(self.seed, expire_on_commit=False)() as s:
            return await main._quarantine_report(s, **kw)

    async def checksums(self, tables=WATCHED):
        out = {}
        async with self.seed.connect() as conn:
            for t in tables:
                out[t] = (await conn.execute(text(
                    f"SELECT md5(COALESCE(string_agg(x::text, '|' ORDER BY x::text), '')) FROM {t} x"))).scalar()
        return out

    # -- the routes --
    async def v1(self, **cursor):
        params = {"admin_steam_id": ADMIN, "hmac_signature": sig("triage"), **cursor}
        return await self.client.get("/api/v1/admin/quarantine/triage", params=params)

    async def v2(self, mode, group):
        params = {"admin_steam_id": ADMIN, "hmac_signature": sig(f"triage:{mode}:{group}")}
        return await self.client.get(f"/api/v1/admin/quarantine/triage/{mode}/{group}", params=params)

    async def d1(self, **params):
        return await self.client.get("/api/v1/internal/quarantine/digest", params=params,
                                     headers={"X-Internal-Key": INTERNAL_KEY})


TRIAGE_ENDED_EARLY = re.compile(r"the view's read transaction ended early \((\w+)\); reopen the view")


def _reached(resp, premise="the route answers 200"):
    """NO VERDICT (a failure, never a pass) when the route answered 503
    because its read transaction ended early: one of the server-side bounds
    _triage_read_txn sets, or a lost connection, ended it before the test's
    premise was reached. Any other answer is left to the caller's own
    assertions."""
    if resp.status_code == 503:
        try:
            body = resp.json()
        except ValueError:
            body = None
        detail = body.get("detail") if isinstance(body, dict) else None
        if isinstance(detail, str) and TRIAGE_ENDED_EARLY.fullmatch(detail):
            pytest.fail(f"NO VERDICT (not a pass): premise not reached ({premise}): a server-side bound of"
                        f" the read transaction, which this test does not test, or a lost connection ended"
                        f" it early: {detail}")
    return resp


def _plant_reached(n, at, resp):
    """NO VERDICT (a failure, never a pass) when the route stopped before the
    handle read a test plants at: the test's premise was not reached. The
    route's answer, which names why it stopped, is in the message."""
    if n < at:
        pytest.fail(f"NO VERDICT (not a pass): premise not reached (the planted read {at}): the route made"
                    f" {n} handle read(s) and answered {resp.status_code}: {resp.text[:300]}")


def ok(resp):
    _reached(resp)
    assert resp.status_code == 200, (resp.status_code, resp.text[:2000])
    return resp.json()


# ── the walks (RJ-TRIAGE-DESIGN-V5 section 5) ─────────────────────────────

async def walk_w1(env, tag="W1", q_at=50.0):
    """W1, in W18's order: @1, @2 and H@3 settled by A (account a); G@4
    settles at 40 (account b, reported by A); C's differing account c of H,
    keyed on H's room R_r3, is captured as q1 at q_at."""
    lid = await env.lobby(games_played=4)
    r1 = await env.ffa_settle(lid, 1, tag, ACC_A, 1, 1, 10)
    r2 = await env.ffa_settle(lid, 2, tag, ACC_A, 1, 1, 20)
    h3 = await env.ffa_settle(lid, 3, tag, ACC_A, 1, 1, 30)
    g4 = await env.ffa_settle(lid, 4, tag, ACC_B, 2, 1, 40)
    q1 = await env.ffa_capture(lid, room(tag, 3), ACC_C, 3, 2, q_at)
    return {"lid": lid, "r1": r1, "r2": r2, "h3": h3, "g4": g4, "q1": q1}


async def walk_w13(env):
    """W13: L1 (W1's lobby) holds the oldest pending capture; then 60 lobbies
    each receive 3 captures after it (180 rows), and one bet row exists."""
    w = await walk_w1(env, "W13", q_at=50.0)
    groups = [uuid.uuid4() for _ in range(60)]
    rows = []
    for i, g in enumerate(groups):
        for j in range(3):
            n = i * 3 + j
            rows.append({"i": uuid.uuid4(), "g": g, "room": f"RJTW13x{n}_120000_r1", "c": at(100 + n)})
    await env.exmany("INSERT INTO match_report_quarantine (id, mode, reason, http_status, group_id,"
                     " photon_room_id, payload, created_at) VALUES (:i, 'ffa', 'lobby_completed', 409, :g,"
                     " :room, CAST('{}' AS JSONB), :c)", rows)
    await env.ex("INSERT INTO ffa_bets (id, lobby_id, game_number, amount) VALUES (:i, :l, 5, 10)",
                 {"i": uuid.uuid4(), "l": w["lid"]})
    return dict(w, groups=groups)


async def walk_w6(env, tag="W6"):
    """W6 through the production capture: @1, @2, H@3 by A; B and C deliver
    differing accounts under R_r3. B's is kept on the room's key (q6b); C's,
    a different account of a held key, becomes the variant q6c with
    photon_room_id NULL."""
    ids = await env.seats()
    lid = await env.lobby(games_played=3)
    for n in (1, 2, 3):
        await env.ffa_settle(lid, n, tag, ACC_A, 1, 1, 10 * n)
    r3 = room(tag, 3)
    outs = []
    for seat, acct in ((2, ACC_B), (3, ACC_C)):
        outs.append(await env.real_capture(
            mode="ffa", reason="ffa_game_contradiction", status_code=409,
            payload=report(lid, r3, steam(seat), steam(seat), players_of(acct)), group_id=lid,
            photon_room_id=r3, reporter_id=pid(ids, seat), player_ids=list(ids.values())))
    assert outs == ["recorded", "variant"], outs
    q6b = await env.scalar("SELECT id FROM match_report_quarantine WHERE photon_room_id = :r", {"r": r3})
    q6c = await env.scalar("SELECT id FROM match_report_quarantine WHERE group_id = :g"
                           " AND photon_room_id IS NULL", {"g": lid})
    return {"lid": lid, "q6b": q6b, "q6c": q6c, "room": r3}


async def walk_w31(env, tag="W31"):
    """W31: @1, @2, H@3 (account a); B's account of H captured at 35; J@4;
    C's account of J captured at 45."""
    lid = await env.lobby(games_played=4)
    await env.ffa_settle(lid, 1, tag, ACC_A, 1, 1, 10)
    await env.ffa_settle(lid, 2, tag, ACC_A, 1, 1, 20)
    await env.ffa_settle(lid, 3, tag, ACC_A, 1, 1, 30)
    q1 = await env.ffa_capture(lid, room(tag, 3), ACC_B, 2, 2, 35)
    await env.ffa_settle(lid, 4, tag, ACC_A, 1, 1, 40)
    q2 = await env.ffa_capture(lid, room(tag, 4), ACC_C, 3, 3, 45)
    return lid, q1, q2


# ── K1: the view writes nothing ───────────────────────────────────────────

def test_pg_k1_the_three_routes_write_nothing(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w13(env)
            before = await env.checksums(WATCHED)
            rs = [await env.v1(), await env.v2("ffa", w["lid"]), await env.d1()]
            return rs, before, await env.checksums(WATCHED)
    rs, before, after = run(body())
    for r in rs:
        ok(r)
    assert before == after


async def _warm_route(env, route, lid):
    """One untimed call of the route a timed test is about to hold, made
    before any timing starts and through database.py's engine (never the
    case's own); only its status and duration are kept, as a detail line.
    Measured over the control campaigns: the first route call of a pytest
    process spent 0.375-0.484 s between t0 and its first lock on a watched
    relation, where every later call, each on a new engine, spent
    0.000-0.063 s; a statement-timing probe put the gap just before the
    process's first ORM statement, the admin check's SELECT of admin_users.
    The process pays it once; inside a hold it is spent from the route's 1 s
    read budget. Case (i) holds the route 0.55 s after its second read, and
    a cold V1 answered 503 there."""
    started = time.monotonic()
    if route == "V1":
        status = (await env.v1()).status_code
    elif route == "V2":
        status = (await env.v2("ffa", lid)).status_code
    elif route == "D1":
        status = (await env.d1()).status_code
    else:
        status = await _k2c_primitive(async_sessionmaker(database.engine, expire_on_commit=False))
    return (f"warm-up (untimed, database.py's engine): {route} answered {status}"
            f" in {time.monotonic() - started:.3f} s")


# ── K2: no lock of the view delays a capture, on every route ──────────────

@pytest.mark.parametrize("route", ["V1", "V2", "D1"])
def test_pg_k2_a_capture_commits_while_the_route_is_open(route, monkeypatch, capsys):
    """A prepared capture is at its first production statement before the
    route takes its hold. Observe both backends while the capture has 0.7 s
    to commit inside that hold, preserving the route's own one-second idle
    bound and the capture's two-second requirement."""
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w1(env, "K2")
            ids = await env.seats()
            await _warm_route(env, route, w["lid"])
            state = {"route": route, "n": 0, "held": None, "samples": [],
                     "operation_ready": None, "operation_started": None, "committed": None}
            ready, go = asyncio.Event(), asyncio.Event()
            observer = await _pg(env.url)
            task = None
            try:
                # Binding to an externally owned connection retains this
                # backend across _quarantine_report's initial rollback.
                async with env.seed.connect() as connection:
                    state["capture_pid"] = (await connection.execute(text("SELECT pg_backend_pid()"))).scalar()
                    await connection.rollback()
                    async with async_sessionmaker(bind=connection, expire_on_commit=False)() as session:
                        try:
                            original_execute = session.execute

                            async def execute(statement, *args, **kw):
                                if state["operation_ready"] is None:
                                    state["operation_ready"] = time.monotonic()
                                    ready.set()
                                    await go.wait()
                                    state["operation_started"] = time.monotonic()
                                return await original_execute(statement, *args, **kw)

                            monkeypatch.setattr(session, "execute", execute)

                            async def capture():
                                result = await env.real_capture(
                                    session=session, mode="ffa", reason="ffa_game_contradiction", status_code=409,
                                    payload=report(w["lid"], room("K2", 9), steam(3), steam(3), players_of(ACC_C)),
                                    group_id=w["lid"], photon_room_id=room("K2", 9), reporter_id=pid(ids, 3),
                                    player_ids=list(ids.values()))
                                state["committed"] = time.monotonic()
                                return result

                            task = asyncio.create_task(capture())
                            await asyncio.wait_for(ready.wait(), 5.0)
                            orig_read, orig_run = main._TriageReadHandle.read, main._TriageReadHandle.run

                            async def sample():
                                tick = time.monotonic()
                                rows = await observer.fetch(
                                    "SELECT pid, state, wait_event_type, wait_event, pg_blocking_pids(pid) AS blockers"
                                    " FROM pg_stat_activity WHERE pid = ANY($1::int[])",
                                    [state["capture_pid"], state["route_pid"]])
                                state["samples"].append({
                                    "tick": tick, "at": time.monotonic(),
                                    "backends": [dict(row) for row in rows]})

                            async def hold(handle):
                                state["n"] += 1
                                if state["n"] != 2:
                                    return
                                route_connection = await handle._db.connection()
                                raw = await route_connection.get_raw_connection()
                                state["route_pid"] = raw.driver_connection.get_server_pid()
                                # This query is prepared too; neither backend's
                                # connection setup is charged to the capture.
                                await sample()
                                state["hold_started"] = time.monotonic()
                                go.set()
                                deadline = state["hold_started"] + 0.7
                                while not task.done():
                                    await sample()
                                    left = deadline - time.monotonic()
                                    if left <= 0:
                                        break
                                    try:
                                        await asyncio.wait_for(asyncio.shield(task), min(0.025, left))
                                    except asyncio.TimeoutError:
                                        pass
                                state["hold_finished"] = time.monotonic()
                                state["held"] = (
                                    "committed" if task.done() else "waiting",
                                    (state["committed"] or state["hold_finished"]) - state["hold_started"])
                                await sample()

                            async def read(self, statement, params=None):
                                result = await orig_read(self, statement, params)
                                await hold(self)
                                return result

                            async def run_(self, helper, *args, savepoint=False):
                                result = await orig_run(self, helper, *args, savepoint=savepoint)
                                await hold(self)
                                return result

                            monkeypatch.setattr(main._TriageReadHandle, "read", read)
                            monkeypatch.setattr(main._TriageReadHandle, "run", run_)
                            if route == "V1":
                                response = await env.v1()
                            elif route == "V2":
                                response = await env.v2("ffa", w["lid"])
                            else:
                                response = await env.d1()
                            state["route_status"] = response.status_code
                            go.set()  # also releases the task if the route never reached its hold
                            outcome = await asyncio.wait_for(task, 5.0)
                            return response, state, outcome
                        finally:
                            # Stop the producer while its session and connection
                            # still exist, before either async context closes.
                            go.set()
                            if task is not None:
                                if not task.done():
                                    task.cancel()
                                await asyncio.gather(task, return_exceptions=True)
            finally:
                await observer.close()

    response, state, outcome = run(body())
    capture_blockers = sorted({pid for sample in state["samples"] for backend in sample["backends"]
                               if backend["pid"] == state["capture_pid"] for pid in backend["blockers"]})
    state["capture_blockers"] = capture_blockers
    state["route_blocked_capture"] = state.get("route_pid") in capture_blockers
    state["dispatch_delay"] = (None if state["operation_started"] is None else
                               state["operation_started"] - state.get("hold_started", state["operation_started"]))
    state["timing_attribution"] = ("route blocker observed" if state["route_blocked_capture"] else
                                   "other database blocker observed" if capture_blockers else
                                   "no database blocker observed; dispatch delay recorded")
    _k2c_record("K2-RECORD " + json.dumps(state, sort_keys=True), [], capsys)
    held = state["held"]
    if held is None:
        _reached(response, "the route reaches its quarantine read")
    assert held is not None, ("FIX2 M5 capture premise", "the route never reached its quarantine read", state)
    assert held[0] == "committed", ("FIX2 M5 capture during route", state)
    assert held[1] <= 2.0, ("FIX2 M5 capture two-second bound", state)
    _reached(response)
    assert response.status_code == 200, (response.status_code, response.text[:500], state)
    assert outcome == "recorded", (outcome, state)


# ── K2c: relation-lock holding of at most 5.5 s from t0, on every route ──

K2C_TIMEOUTS = ("statement_timeout", "lock_timeout", "idle_in_transaction_session_timeout")
K2C_BOUND_S = 5.5
K2C_WATCH_S = 12.0
K2C_CASES = [("i", "V1"), ("i", "V2"), ("i", "D1"),
             ("ii", "V1"), ("ii", "V2"), ("ii", "D1"),
             ("iii", "V1"), ("iii", "V2"), ("iii", "D1"),
             ("iv", "V2"), ("iv", "primitive")]


class _Thread(threading.Thread):
    """One coroutine on its own event loop, in its own OS thread, so a stall
    of the route's loop cannot stop it."""

    def __init__(self, name, factory):
        super().__init__(name=name, daemon=True)
        self.factory, self.result, self.error, self.done_at = factory, None, None, None
        self.loop, self.task = None, None

    def run(self):
        try:
            async def owned():
                self.loop, self.task = asyncio.get_running_loop(), asyncio.current_task()
                return await self.factory()
            self.result = asyncio.run(owned())
        except BaseException as e:   # recorded, never swallowed: the verdict reads it
            self.error = e
        finally:
            self.done_at = time.monotonic()


def _k2c_wait_ready(event, thread, cap_s=30.0):
    """Wait at most cap_s for a worker's ready signal; False when it did not
    come (the worker ended first, or the cap passed)."""
    deadline = time.monotonic() + cap_s
    while not event.wait(0.05):
        if not thread.is_alive() or time.monotonic() >= deadline:
            return event.is_set()
    return True


async def _observe(url, pid_box, t0_box, cap_s=45.0, timing=None, ready=None):
    """The lock observer: samples pg_locks every 50 ms on its own connection,
    each sample stamped with time.monotonic() -- the clock t0 is taken on --
    both when its query starts (tick) and when it returns (at). It stops
    only after a sample that STARTED at or past t0 + 12 s (or at its cap).
    It sets `ready` once its first sample is taken: the case calls the route
    only after that, so the observer's connection setup and its first query
    are never inside the window the verdict reads."""
    conn = await _pg(url)
    samples = []
    if timing is not None:
        timing["samples"] = samples
    try:
        oid = await conn.fetchrow("SELECT 'match_report_quarantine'::regclass::oid AS q,"
                                  " 'ffa_matches'::regclass::oid AS m, 'ffa_lobbies'::regclass::oid AS l")
        names = {oid["q"]: "match_report_quarantine", oid["m"]: "ffa_matches", oid["l"]: "ffa_lobbies"}
        start = time.monotonic()
        while True:
            tick = time.monotonic()
            p = pid_box.get("pid")
            rows = await conn.fetch("SELECT pid, relation, mode, granted FROM pg_locks"
                                    " WHERE locktype = 'relation' AND relation = ANY($1::oid[])", list(names))
            act = await conn.fetchrow("SELECT state FROM pg_stat_activity WHERE pid = $1", p) if p else None
            capture_pid = timing.get("capture_pid") if timing is not None else None
            capture_activity = await conn.fetchrow(
                "SELECT state, wait_event_type, wait_event, pg_blocking_pids(pid) AS blockers"
                " FROM pg_stat_activity WHERE pid = $1", capture_pid) if capture_pid else None
            samples.append({
                "tick": tick, "at": time.monotonic(), "pid": p,
                "capture_activity": dict(capture_activity) if capture_activity is not None else None,
                "route": sorted({names[r["relation"]] for r in rows if r["pid"] == p and r["granted"]}),
                "state": act["state"] if act else None,
                "waiting": sorted({(r["pid"], names[r["relation"]], r["mode"]) for r in rows if not r["granted"]}),
            })
            if ready is not None and not ready.is_set():
                ready.set()   # the first sample is taken
            t0 = t0_box.get("t0")
            if (t0 is not None and tick >= t0 + K2C_WATCH_S) or tick - start > cap_s:
                break
            await asyncio.sleep(max(0.0, 0.05 - (time.monotonic() - tick)))
    finally:
        await conn.close()
    return samples


async def _hold_staggered(url, base_box, ready, n=10, step=0.9, wait_cap=20.0):
    """Case (iv)'s holder: ten connections each hold one rj_stagger table in
    ACCESS EXCLUSIVE mode and release them 0.9 s apart from the trigger, so
    each of the route's staggered reads waits under lock_timeout and only
    their sum is over the bound (#689)."""
    conns, released = [], []
    try:
        for k in range(1, n + 1):
            c = await _pg(url)
            conns.append(c)
            await c.execute("BEGIN")
            await c.execute(f"LOCK TABLE rj_stagger_{k} IN ACCESS EXCLUSIVE MODE")
        ready.set()
        start = time.monotonic()
        while "base" not in base_box and time.monotonic() - start < wait_cap:
            await asyncio.sleep(0.005)
        base = base_box.get("base", time.monotonic())
        for k, c in enumerate(conns, 1):
            delay = base + step * k - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            await c.execute("COMMIT")
            released.append(time.monotonic())
    finally:
        close_errors = []
        for c in conns:
            try:
                await c.close()
            except Exception as error:
                close_errors.append(error)
        if close_errors:
            raise AssertionError(("NO VERDICT: staggered holder connections did not close",
                                  [type(error).__name__ for error in close_errors])) from close_errors[0]
    return released


def _k2c_alter_timing(samples, alter_done):
    samples = tuple(samples or ())
    last_lock = max((sample["at"] for sample in samples if sample["route"]), default=None)
    release = next((sample["at"] for sample in samples
                    if last_lock is not None and sample["tick"] > last_lock and not sample["route"]), None)
    alter_run = (max(0.0, alter_done - release)
                 if alter_done is not None and release is not None else None)
    return release, alter_run



async def _hold_capture_key(url, group, t0_box, ready, release_s, timing, wait_cap=20.0):
    """Target the calibrated commit using the verdict's observed ALTER run."""
    connection = await _pg(url)
    try:
        timing["key_pid"] = connection.get_server_pid()
        await connection.execute("BEGIN")
        timing["holder_key_started"] = time.monotonic()
        await connection.execute("SELECT pg_advisory_xact_lock(hashtext('mrq:' || CAST($1 AS text)))", str(group))
        timing["holder_key_acquired"] = time.monotonic()
        ready.set()
        start = time.monotonic()
        while True:
            t0 = t0_box.get("t0")
            release, alter_run = _k2c_alter_timing(timing.get("samples"), timing.get("alter_done"))
            if t0 is not None and alter_run is not None:
                break
            if time.monotonic() - start >= wait_cap:
                raise AssertionError("K21 premise: no observed route release and ALTER completion")
            await asyncio.sleep(0.005)
        tail = timing.get("calibration_tail_s")
        assert tail is not None and math.isfinite(tail) and tail >= 0, "K21 premise: no measured post-key tail"
        target_commit = t0 + release_s + alter_run
        target = target_commit - tail
        timing["key_plan"] = {"target": target, "target_commit": target_commit, "calibration_tail_s": tail,
                              "alter_run": alter_run, "release_seen": release}
        delay = target - time.monotonic()
        if delay > 0:
            await asyncio.sleep(delay)
        timing["holder_commit_started"] = time.monotonic()
        holder_commit_started_perf = time.perf_counter()
        await connection.execute("COMMIT")
        timing["holder_commit_done"] = time.monotonic()
        timing["holder_commit_s"] = time.perf_counter() - holder_commit_started_perf
        return timing["holder_commit_done"]
    finally:
        await connection.close()


K2C_ALTER_GO_CAP_S = 60.0    # the ALTER thread's wait for the trigger's go, from its connection


async def _alter(url, timing, ready, go, cancel):
    """The ALTER: its connection is opened and `ready` set before the case
    calls the route; the statement is issued when the trigger sets `go`. It
    returns None, issuing nothing, when `cancel` is set first (the route
    ended without reaching the trigger) or when no go came within
    K2C_ALTER_GO_CAP_S of its connection."""
    connection = await _pg(url)
    timing["alter_connected"] = time.monotonic()
    try:
        ready.set()
        while not go.is_set():
            if cancel.is_set() or time.monotonic() - timing["alter_connected"] >= K2C_ALTER_GO_CAP_S:
                return None
            await asyncio.sleep(0.002)
        await connection.execute("ALTER TABLE match_report_quarantine ADD COLUMN k2c_probe integer")
        completed = timing["alter_done"] = time.monotonic()
        return completed
    finally:
        await connection.close()



async def _capture_elsewhere(dsn, kw, timing, ready, go, cancel, *, calibrate=False):
    """Prepare one retained backend; observe production calls without replacing SQL."""
    eng = create_async_engine(dsn, pool_size=1, max_overflow=0)
    phases = timing["capture_phases"] = {}
    phase = None
    timing["capture_prepare_started"] = time.monotonic()
    try:
        async with eng.connect() as connection:
            timing["capture_pid"] = (await connection.execute(text("SELECT pg_backend_pid()"))).scalar()
            await connection.rollback()
            async with async_sessionmaker(bind=connection, expire_on_commit=False)() as session:
                execute_original, commit_original = session.execute, session.commit

                async def execute(statement, *args, **kwargs):
                    sql = " ".join(str(statement).lower().split())
                    label = ("advisory_key" if "pg_advisory_xact_lock" in sql else
                             "pending_count" if "select count(*)" in sql else
                             "variant_read" if "select payload" in sql and "photon_room_id is null" in sql else
                             "on_file_read" if "select payload" in sql else
                             "insert" if sql.startswith("insert into match_report_quarantine") else "other_sql")
                    stage = {"stage": label, "ordinal": len(phase["stages"]), "started": time.monotonic()}
                    phase["stages"].append(stage)
                    started_perf = time.perf_counter()
                    try:
                        result = await execute_original(statement, *args, **kwargs)
                        stage["ok"] = True
                        return result
                    except BaseException as error:
                        stage["error"] = type(error).__name__
                        raise
                    finally:
                        stage["done"] = time.monotonic()
                        done_perf = time.perf_counter()
                        stage["seconds"] = done_perf - started_perf
                        if label == "advisory_key" and stage.get("ok"):
                            phase["key_started"], phase["key_acquired"] = stage["started"], stage["done"]
                            phase["key_started_perf"], phase["key_acquired_perf"] = started_perf, done_perf

                async def commit():
                    stage = {"stage": "commit", "ordinal": len(phase["stages"]), "started": time.monotonic()}
                    phase["stages"].append(stage)
                    phase["commit_started"] = stage["started"]
                    phase["commit_started_perf"] = started_perf = time.perf_counter()
                    try:
                        await commit_original()
                        stage["ok"] = True
                        phase["commit_done"] = time.monotonic()
                        phase["commit_done_perf"] = time.perf_counter()
                    except BaseException as error:
                        stage["error"] = type(error).__name__
                        raise
                    finally:
                        stage["done"] = phase.get("commit_done", time.monotonic())
                        done_perf = phase.get("commit_done_perf", time.perf_counter())
                        stage["seconds"] = done_perf - started_perf

                session.execute, session.commit = execute, commit

                async def capture(label, values):
                    nonlocal phase
                    phase = {"stages": [], "started": time.monotonic()}
                    phases[label] = phase
                    outcome = await main._quarantine_report(session, **values)
                    phase["returned"] = time.monotonic()
                    phase["outcome"] = outcome
                    return outcome

                # Serialization, connection setup and statement preparation precede t0.
                prepared_kw = dict(kw, payload=json.dumps(kw["payload"], default=str))
                if calibrate:
                    rooms = []
                    for label in ("warmup", "calibration"):
                        room_id = "RJTK21_" + label + "_" + uuid.uuid4().hex[:12]
                        rooms.append(room_id)
                        payload = dict(kw["payload"], photon_room_id=room_id)
                        values = dict(kw, photon_room_id=room_id, payload=json.dumps(payload, default=str))
                        outcome = await capture(label, values)
                        assert outcome == "recorded", ("K21 calibration capture", label, outcome)
                    measured = phases["calibration"]
                    assert ("key_acquired" in measured and "commit_done" in measured
                            and "key_acquired_perf" in measured and "commit_done_perf" in measured), "K21 calibration stages missing"
                    timing["calibration_tail_s"] = measured["commit_done_perf"] - measured["key_acquired_perf"]
                    timing["calibration_commit_s"] = measured["commit_done_perf"] - measured["commit_started_perf"]
                    # Remove precisely the two calibration rows before the measured route.
                    await execute_original(text("DELETE FROM match_report_quarantine"
                                                " WHERE group_id = :g AND photon_room_id IN (:a, :b)"),
                                           {"g": kw["group_id"], "a": rooms[0], "b": rooms[1]})
                    await commit_original()
                timing["capture_prepared"] = time.monotonic()
                ready.set()
                waiting = time.monotonic()
                while not go.is_set():
                    if cancel.is_set():
                        return "cancelled", None
                    if time.monotonic() - waiting >= 30.0:
                        raise AssertionError("K21 premise: capture dispatch was never released")
                    await asyncio.sleep(0.005)
                if cancel.is_set():
                    return "cancelled", None
                outcome = await capture("capture", prepared_kw)
                # The production commit acknowledgement is authoritative; closing
                # a session, printing and disposing the engine are recorded separately.
                return outcome, phase.get("commit_done")
    except BaseException as error:
        timing["capture_error"] = type(error).__name__
        raise
    finally:
        ready.set()
        await eng.dispose()
        timing["capture_disposed"] = time.monotonic()


async def _k2c_show(maker):
    async with maker() as s:
        vals = tuple([str((await s.execute(text(f"SHOW {n}"))).scalar()) for n in K2C_TIMEOUTS])
        await s.commit()
    return vals


async def _k2c_primitive(maker):
    """Case (iv) on the primitive itself: a caller issuing its reads through
    the handle -- two plain ones, then ten the holder staggers."""
    async def read(h):
        out = [await h.read("SELECT COUNT(*) AS n FROM match_report_quarantine WHERE status = 'pending'"),
               await h.read("SELECT COUNT(*) AS n FROM ffa_lobbies")]
        for _ in range(10):
            out.append(await h.read("SELECT COUNT(*) AS n FROM match_report_quarantine"))
        return out

    async def build(rows):
        return len(rows)

    async with maker() as s:
        try:
            await main._triage_read_txn(s, read, build)
            return 200
        except HTTPException as e:
            return e.status_code


def _k2c_verdict(case, route, box):
    t0 = box.get("t0")
    samples = box.get("samples") or []
    rel = (lambda v: None if v is None or t0 is None else round(v - t0, 3))
    lock_samples = [s for s in samples if s["route"]]
    seen_before = [s for s in lock_samples if t0 is not None and s["at"] < t0 + K2C_BOUND_S]
    held_after = [s for s in lock_samples if t0 is not None and s["tick"] > t0 + K2C_BOUND_S]
    last_lock = max((s["at"] for s in lock_samples), default=None)
    release, alter_run = _k2c_alter_timing(samples, box.get("alter_done"))
    gone = next((s["at"] for s in samples if s["pid"] and s["state"] is None and t0 is not None
                 and s["tick"] > t0), None)
    alter_waited = any(w[1] == "match_report_quarantine" and w[2] == "AccessExclusiveLock"
                       for s in samples for w in s["waiting"])
    capture_waited = any(w[1] == "match_report_quarantine" and w[2] in ("AccessShareLock", "RowExclusiveLock")
                         for s in samples for w in s["waiting"])
    alter_done = box.get("alter_done")
    cap = box.get("capture") or (None, None)
    cover = samples[-1]["tick"] if samples else None
    fields = {
        "case": case, "route": route, "status": box.get("status"),
        "first_lock": rel(min((s["at"] for s in lock_samples), default=None)), "last_lock": rel(last_lock),
        "release_seen": rel(release), "held_after_bound": len(held_after), "samples": len(samples),
        "cover_to": rel(cover), "alter_waited": alter_waited, "alter_done": rel(alter_done),
        "alter_run": None if alter_run is None else round(alter_run, 3), "capture": cap[0],
        "capture_done": rel(cap[1]), "capture_waited": capture_waited, "pid_gone": rel(gone),
        "show_before": "/".join(box.get("show_before") or ()), "show_after": "/".join(box.get("show_after") or ()),
    }
    why = []
    if t0 is None:
        verdict, why = "NO_VERDICT", ["the route never started a read (no t0)"]
    elif not seen_before:
        verdict, why = "NO_VERDICT", ["no sample saw the route's backend hold a relation lock before t0+5.5"]
    elif cover is None or cover < t0 + K2C_WATCH_S:
        verdict, why = "NO_VERDICT", [f"the observer stopped at {rel(cover)}, before t0+{K2C_WATCH_S}"]
    elif not alter_waited:
        verdict, why = "NO_VERDICT", ["the ALTER was never seen queued behind the route"]
    elif case == "i" and box.get("status") != 200:
        verdict, why = "NO_VERDICT", [f"case (i) is the normal path and the route answered {box.get('status')},"
                                       " so it never reached the COMMIT after which SHOW is read"]
    else:
        if held_after:
            why.append(f"route held {held_after[0]['route']} at {rel(held_after[0]['tick'])}")
        if cap[0] != "recorded" or cap[1] is None:
            why.append(f"capture outcome {cap[0]!r}")
        # K2c's bar: the capture commits within 5.5 s of t0 plus the ALTER's
        # own run, with no slack past that (round 2, L2); K21 is its control.
        elif cap[1] - t0 > K2C_BOUND_S + (alter_run or 0.0):
            why.append(f"capture committed at {rel(cap[1])}, past 5.5 s + the ALTER's run")
        want = ("0", "0", "0")
        if tuple(box.get("show_before") or ()) != want or tuple(box.get("show_after") or ()) != want:
            why.append(f"SHOW before {fields['show_before']} after {fields['show_after']}")
        verdict = "FAIL" if why else "PASS"
    line = "K2C-VERDICT " + " ".join(f"{k}={v}" for k, v in fields.items()) + f" verdict={verdict}"
    if why:
        line += " why=" + "; ".join(why)
    return verdict, line


def _k2c_record(line, detail, capsys):
    with capsys.disabled():
        print("\n" + line)
    path = os.environ.get("RJ_TRIAGE_PG_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            for d in detail:
                fh.write("    " + d + "\n")


async def _k2c_fixture(env):
    """W22: L1 with 50 pending captures and four settled rows; L2 holds one
    pending row, so the queued capture (into L2) is below quota and INSERTs.
    Ten rj_stagger tables exist for case (iv)'s holder."""
    ids = await env.seats()
    l1 = await env.lobby(games_played=4)
    for n in (1, 2, 3, 4):
        await env.ffa_settle(l1, n, "K2cL1", ACC_A, 1, 1, 10 * n)
    rows = []
    for n in range(50):
        r_ = room(f"K2cQ{n}", 5)
        rows.append({"i": uuid.uuid4(), "g": l1, "room": r_, "rep": pid(ids, 2), "pids": list(ids.values()),
                     "pl": json.dumps(report(l1, r_, steam(2), steam(3), players_of(ACC_C)), default=str),
                     "c": at(100 + n)})
    await env.exmany("INSERT INTO match_report_quarantine (id, mode, reason, http_status, group_id,"
                     " photon_room_id, reporter_id, player_ids, payload, created_at) VALUES (:i, 'ffa',"
                     " 'ffa_game_number_mismatch', 409, :g, :room, :rep, :pids, CAST(:pl AS JSONB), :c)", rows)
    l2 = await env.lobby(games_played=1)
    await env.ffa_capture(l2, room("K2cL2", 1), ACC_C, 3, 2, 200)
    for k in range(1, 11):
        await env.ex(f"DROP TABLE IF EXISTS rj_stagger_{k}")
        await env.ex(f"CREATE TABLE rj_stagger_{k} (x integer)")
    r_c = room("K2cC", 1)
    return {"l1": l1, "l2": l2, "capture_kw": dict(
        mode="ffa", reason="ffa_game_contradiction", status_code=409,
        payload=report(l2, r_c, steam(3), steam(3), players_of(ACC_C)), group_id=l2, photon_room_id=r_c,
        reporter_id=pid(ids, 3), player_ids=list(ids.values()))}


def _server_log_lines(pid_):
    path = os.environ.get("RJ_TRIAGE_PG_SERVER_LOG")
    if not path or not pid_:
        return ["server log: not read (RJ_TRIAGE_PG_SERVER_LOG unset)"]
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 1_048_576))
            tail = fh.read().decode("utf-8", "replace")
    except OSError as e:
        return [f"server log: unreadable ({e})"]
    # A backend pid is reused across the log's life: keep only this backend's
    # lines stamped within the last 300 s (the log's prefix is '%m [%p] ', in
    # the seat's local time).
    now, hits = datetime.now(), []
    for ln in tail.splitlines():
        if f"[{pid_}]" not in ln:
            continue
        try:
            stamp = datetime.strptime(ln[:23], "%Y-%m-%d %H:%M:%S.%f")
        except ValueError:
            continue
        if abs((now - stamp).total_seconds()) <= 300:
            hits.append(ln)
    return ["server log: " + ln for ln in hits[-6:]] or [f"server log: no line for backend {pid_} in the last 300 s"]


async def _k2c_case(case, route, monkeypatch, capsys, capture_key_until=None, out=None):
    dsn = require_pg()
    url = make_url(dsn)
    box = {"show_before": None, "show_after": None}
    detail = []
    ended = []
    sent = []
    async with Env(monkeypatch, product_read_budget=True) as env:
        fx = await _k2c_fixture(env)
        detail.append(await _warm_route(env, route, fx["l1"]))
        capsys.readouterr()      # what the untimed call printed is not this case's
        eng = create_async_engine(dsn, pool_size=1, max_overflow=0, pool_pre_ping=True,
                                  connect_args={"server_settings": dict.fromkeys(K2C_TIMEOUTS, "0")})
        pid_box, t0_box, base_box = {}, {}, {}

        def on_checkout(dbapi_conn, rec, proxy):
            pid_box["pid"] = dbapi_conn._connection.get_server_pid()

        def on_execute(conn, cursor, statement, parameters, context, executemany):
            sent.append(statement)

        event.listen(eng.sync_engine, "checkout", on_checkout)
        event.listen(eng.sync_engine, "before_cursor_execute", on_execute)
        maker = async_sessionmaker(eng, expire_on_commit=False)
        threads = {}
        capture_ready, capture_go, capture_cancel = threading.Event(), threading.Event(), threading.Event()
        try:
            box["show_before"] = await _k2c_show(maker)
            threads["capture"] = _Thread("k2c-capture", lambda: _capture_elsewhere(
                dsn, fx["capture_kw"], box, capture_ready, capture_go, capture_cancel,
                calibrate=capture_key_until is not None))
            threads["capture"].start()
            assert capture_ready.wait(30), "NO VERDICT: capture preparation did not complete"
            assert box.get("capture_prepared") is not None, (
                "NO VERDICT: capture preparation failed", box.get("capture_error"), box.get("capture_phases"))
            # Every connection a thread of this case uses is open before the
            # route is called, so no connection setup falls inside the timed
            # window: the capture's (prepared above), the observer's (its
            # first sample taken), case (iv)'s holder's and K21's key holder's
            # (their locks taken), the ALTER's (open, waiting for the
            # trigger's go). The route's own connection is the case engine's
            # one pooled connection, opened by the SHOW above. A signal that
            # does not come is NO VERDICT, never a pass.
            observer_ready = threading.Event()
            threads["observer"] = _Thread("k2c-observer", lambda: _observe(url, pid_box, t0_box, timing=box,
                                                                           ready=observer_ready))
            threads["observer"].start()
            assert _k2c_wait_ready(observer_ready, threads["observer"]), (
                "NO VERDICT: the lock observer took no first sample before the request",
                repr(threads["observer"].error))
            if case == "iv":
                ready = threading.Event()
                threads["holder"] = _Thread("k2c-holder", lambda: _hold_staggered(url, base_box, ready))
                threads["holder"].start()
                assert ready.wait(15), "the staggered holder never took its ten locks"
            if capture_key_until is not None:
                key_ready = threading.Event()
                threads["key"] = _Thread("k21-key", lambda: _hold_capture_key(
                    url, fx["capture_kw"]["group_id"], t0_box, key_ready, capture_key_until, box))
                threads["key"].start()
                assert key_ready.wait(15), "the K21 holder never took the capture's advisory key"
            alter_ready, alter_go, alter_cancel = threading.Event(), threading.Event(), threading.Event()
            threads["alter"] = _Thread("k2c-alter", lambda: _alter(url, box, alter_ready, alter_go, alter_cancel))
            threads["alter"].start()
            assert _k2c_wait_ready(alter_ready, threads["alter"]), (
                "NO VERDICT: the ALTER's connection was not open before the request",
                repr(threads["alter"].error))
            orig_ended = main._triage_ended_early

            def ended_early(exc):
                chain, cur, seen = [], exc, set()
                while cur is not None and id(cur) not in seen:
                    seen.add(id(cur))
                    chain.append(f"{type(cur).__module__}.{type(cur).__name__}"
                                 f"[sqlstate={getattr(cur, 'sqlstate', None)}]: {str(cur)[:140]}")
                    cur = getattr(cur, "orig", None) or cur.__cause__
                ended.append(chain)
                return orig_ended(exc)

            monkeypatch.setattr(main, "_triage_ended_early", ended_early)
            ops = {"n": 0}
            orig_read, orig_run = main._TriageReadHandle.read, main._TriageReadHandle.run

            def op_index(h):
                ops["n"] += 1
                if ops["n"] == 1:
                    t0_box["t0"] = h.t0
                return ops["n"]

            async def trigger(h):
                box["trigger"] = time.monotonic()
                box["route_pid"] = pid_box.get("pid")
                base_box["base"] = box["trigger"]
                box["alter_standing_at_trigger"] = alter_ready.is_set() and threads["alter"].is_alive()
                alter_go.set()
                time.sleep(0.15)
                box["capture_dispatch"] = time.monotonic()
                capture_go.set()
                time.sleep(0.10)
                if case == "i":
                    await asyncio.sleep(0.3)
                elif case == "ii":
                    time.sleep(10.0)       # the event loop itself stalls: nothing of this process runs
                elif case == "iii":
                    await orig_read(h, "SELECT pg_sleep(10)")

            async def read(self, statement, params=None):
                k = op_index(self)
                if case == "iv" and 3 <= k <= 12:
                    statement = f"WITH _stagger AS (SELECT 1 FROM rj_stagger_{k - 2} LIMIT 0) {statement}"
                out = await orig_read(self, statement, params)
                if k == 2:
                    await trigger(self)
                return out

            async def run_(self, helper, *args, savepoint=False):
                k = op_index(self)
                if case == "iv" and 3 <= k <= 12:
                    inner, tab = helper, f"rj_stagger_{k - 2}"

                    async def helper(db, *a):
                        await db.execute(text(f"SELECT 1 FROM {tab} LIMIT 0"))
                        return await inner(db, *a)
                out = await orig_run(self, helper, *args, savepoint=savepoint)
                if k == 2:
                    await trigger(self)
                return out

            monkeypatch.setattr(main._TriageReadHandle, "read", read)
            monkeypatch.setattr(main._TriageReadHandle, "run", run_)
            if route == "primitive":
                box["status"] = await _k2c_primitive(maker)
            else:
                app = _app()

                async def k2c_get_db():
                    async with maker() as s:
                        try:
                            yield s
                        finally:
                            await s.close()

                app.dependency_overrides[main.get_db] = k2c_get_db
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                                             base_url="http://triage.test") as client:
                    if route == "V1":
                        resp = await client.get("/api/v1/admin/quarantine/triage",
                                                params={"admin_steam_id": ADMIN, "hmac_signature": sig("triage")})
                    elif route == "V2":
                        target = f"triage:ffa:{fx['l1']}"
                        resp = await client.get(f"/api/v1/admin/quarantine/triage/ffa/{fx['l1']}",
                                                params={"admin_steam_id": ADMIN, "hmac_signature": sig(target)})
                    else:
                        resp = await client.get("/api/v1/internal/quarantine/digest",
                                                headers={"X-Internal-Key": INTERNAL_KEY})
                box["status"] = resp.status_code
                detail.append(f"response {resp.status_code}: {resp.text[:160]}")
            box["route_end"] = time.monotonic()
            alter_cancel.set()     # an ALTER the trigger never released issues nothing
            for name in ("alter", "capture", "holder", "key", "observer"):
                th = threads.get(name)
                if th is not None and th.ident is not None:
                    th.join(45)
            if "holder" in threads and threads["holder"].error is not None:
                raise AssertionError("NO VERDICT: staggered holder did not complete cleanly") from threads["holder"].error
            box["t0"] = t0_box.get("t0")
            obs = threads["observer"]
            box["samples"] = obs.result or []
            if obs.error is not None:
                detail.append(f"observer error: {obs.error!r}")
            if threads["alter"].ident is not None:
                box["alter_done"] = threads["alter"].result
                if threads["alter"].error is not None:
                    detail.append(f"ALTER error: {threads['alter'].error!r}")
            if threads["capture"].ident is not None:
                box["capture"] = threads["capture"].result
                if threads["capture"].error is not None:
                    detail.append(f"capture error: {threads['capture'].error!r}")
            if "key" in threads:
                box["key_released"] = threads["key"].result
                if threads["key"].error is not None:
                    detail.append(f"K21 holder error: {threads['key'].error!r}")
            box["show_after"] = await _k2c_show(maker)
        finally:
            capture_cancel.set()
            capture_go.set()
            active_workers = [worker for worker in threads.values()
                              if worker.ident is not None and worker.is_alive()]
            cleanup_errors = []
            try:
                # Cancel all owned workers first, so one blocked cleanup cannot
                # delay releasing another worker's advisory or relation lock.
                for worker in active_workers:
                    loop, task = worker.loop, worker.task
                    if loop is None or task is None:
                        worker.join(1)
                        loop, task = worker.loop, worker.task
                    if worker.is_alive() and loop is not None and task is not None:
                        try:
                            loop.call_soon_threadsafe(task.cancel)
                        except RuntimeError:
                            if not loop.is_closed():
                                cleanup_errors.append(worker.name + ": cancellation refused")
                for worker in active_workers:
                    worker.join(15)
                    if worker.is_alive():
                        cleanup_errors.append(worker.name + ": thread remains alive")
                assert not cleanup_errors, ("NO VERDICT: owned workers did not quiesce", cleanup_errors)
            finally:
                await eng.dispose()
    printed = capsys.readouterr().out
    detail.extend("route printed: " + ln for ln in printed.splitlines() if ln.startswith("[TRIAGE]"))
    for s in sent:
        if "SET TRANSACTION" in s or "set_config" in s:
            detail.append("sent: " + " ".join(s.split()))
            if len([d for d in detail if d.startswith("sent: ")]) >= 2:
                break
    t0 = box.get("t0")
    if t0 is not None:
        states, last = [], object()
        for s in box["samples"]:
            key = (s["state"], tuple(s["route"]), tuple((w[1], w[2]) for w in s["waiting"]))
            if key != last:
                states.append(f"+{s['at'] - t0:7.3f} state={s['state']} holds={s['route']} "
                              f"waiting={[(w[1], w[2]) for w in s['waiting']]}")
                last = key
        detail.append("observer transitions (seconds from t0):")
        detail.extend("  " + x for x in states)
    for chain in ended:
        detail.append("the failed read, as the route saw it: " + " <- ".join(chain))
    if case == "ii":
        detail.extend(_server_log_lines(box.get("route_pid")))
    capture_phases = {}
    for name, phase in box.get("capture_phases", {}).items():
        capture_phases[name] = {
            "outcome": phase.get("outcome"),
            "stages": [{key: (round(value - t0, 6) if key in ("started", "done") and t0 is not None
                             else round(value, 6) if isinstance(value, float) else value)
                        for key, value in stage.items()} for stage in phase["stages"]]}
    capture_phase = box.get("capture_phases", {}).get("capture", {})
    key_wait = (capture_phase["key_acquired_perf"] - capture_phase["key_started_perf"]
                if "key_acquired_perf" in capture_phase else None)
    commit_seconds = (capture_phase["commit_done_perf"] - capture_phase["commit_started_perf"]
                      if "commit_done_perf" in capture_phase else None)
    key_observed = any(box.get("key_pid") in (sample.get("capture_activity") or {}).get("blockers", [])
                       for sample in box.get("samples", []))
    stage_record = {
        "case": case, "route": route, "phases": capture_phases,
        "capture_key_wait_s": key_wait, "capture_commit_s": commit_seconds,
        "capture_key_blocker_observed": key_observed,
        "calibration_tail_s": box.get("calibration_tail_s"),
        "calibration_commit_s": box.get("calibration_commit_s"),
        "holder_commit_s": box.get("holder_commit_s"),
        "timestamp_clock": "monotonic", "duration_clock": "perf_counter",
        "clock_resolution_s": {name: time.get_clock_info(name).resolution
                               for name in ("monotonic", "perf_counter")}}
    detail.append("K2C-STAGES " + json.dumps(stage_record, sort_keys=True))
    if capture_key_until is not None:
        kr = box.get("key_released")
        kr_rel = None if kr is None or t0 is None else round(kr - t0, 3)
        plan = box.get("key_plan") or {}
        target = plan.get("target")
        planned = None if target is None or t0 is None else target - t0
        detail.append(f"K21: the capture's advisory key (mrq:<its group>) was held from before t0; released at "
                      f"{kr_rel} s from t0, planned {planned}, observed ALTER compensation {plan.get('alter_run')}")
        if out is not None:
            _, alter_run = _k2c_alter_timing(box.get("samples"), box.get("alter_done"))
            capture_done = (box.get("capture") or (None, None))[1]
            out.update(key_released=None if kr is None or t0 is None else kr - t0,
                       planned_release=planned, planned_alter_run=plan.get("alter_run"),
                       alter_run=alter_run,
                       capture_done=None if capture_done is None or t0 is None else capture_done - t0,
                       calibration_tail_s=box.get("calibration_tail_s"),
                       calibration_commit_s=box.get("calibration_commit_s"),
                       target_commit=None if plan.get("target_commit") is None or t0 is None else plan["target_commit"] - t0,
                       capture_key_wait_s=key_wait, capture_commit_s=commit_seconds,
                       capture_key_blocker_observed=key_observed, stage_record=stage_record,
                       holder_commit_s=stage_record["holder_commit_s"])
    verdict, line = _k2c_verdict(case, route, box)
    _k2c_record(line, detail, capsys)
    if box.get("alter_standing_at_trigger") is False:
        return "NO_VERDICT", "the ALTER's connection was not standing at the trigger; " + line
    return verdict, line


@pytest.mark.parametrize("case,route", K2C_CASES)
def test_pg_k2c_relation_locks_released_within_5_5s_of_t0(case, route, monkeypatch, capsys):
    verdict, line = run(_k2c_case(case, route, monkeypatch, capsys))
    if verdict == "NO_VERDICT":
        pytest.fail("NO VERDICT (not a pass): " + line)
    assert verdict == "PASS", line


# -- K21: a capture committing past K2c's bound is a FAIL (round 2, L2) -----
# K2c's verdict fails a capture that commits later than 5.5 s from t0 plus
# the ALTER's own run, with no slack past that. Case (i) on each route, with
# the capture's advisory key held until the target commit time less the
# measured warmed post-key tail. K21_PAST_S is the target commit offset,
# not verdict slack; the actual production commit must land inside the 0.5 s
# that 6702efd's verdict still passed. A case is evidence only when that
# premise held; otherwise it is NO VERDICT, never a pass.

K21_PAST_S = 0.25


@pytest.mark.parametrize("route", ["V1", "V2", "D1"])
def test_pg_k21_a_capture_committing_past_the_bound_is_a_fail(route, monkeypatch, capsys):
    seen = {}
    verdict, line = run(_k2c_case("i", route, monkeypatch, capsys,
                                  capture_key_until=K2C_BOUND_S + K21_PAST_S, out=seen))
    head, _, why = line.partition(" why=")
    f = dict(re.findall(r"(\w+)=(\S*)", head))
    done, alter_run, released = seen.get("capture_done"), seen.get("alter_run"), seen.get("key_released")
    past = None if done is None or alter_run is None else done - K2C_BOUND_S - alter_run
    _k2c_record(f"K21-RECORD route={route} planned_release={seen.get('planned_release')}"
                f" key_released={released} capture_done={done} alter_run={alter_run}"
                f" planned_alter_run={seen.get('planned_alter_run')} past_bound={past} verdict={verdict}"
                f" calibration_tail_s={seen.get('calibration_tail_s')}"
                f" calibration_commit_s={seen.get('calibration_commit_s')}"
                f" target_commit={seen.get('target_commit')}"
                f" prediction_error={None if done is None or seen.get('target_commit') is None else done - seen['target_commit']}"
                f" capture_key_wait_s={seen.get('capture_key_wait_s')}"
                f" capture_commit_s={seen.get('capture_commit_s')}"
                f" holder_commit_s={seen.get('holder_commit_s')}"
                f" key_blocker_observed={seen.get('capture_key_blocker_observed')}"
                f" stages={json.dumps(seen.get('stage_record'), sort_keys=True)}", [], capsys)
    premise = []
    if not seen.get("capture_key_blocker_observed"):
        premise.append("the capture was never observed waiting on the holder's advisory key")
    if seen.get("capture_commit_s") is None or seen.get("capture_key_wait_s") is None:
        premise.append("the actual key wait or successful commit completion was not measured")
    if alter_run is None or seen.get("planned_alter_run") != alter_run:
        premise.append("the holder and verdict did not share the observed ALTER compensation")
    if f.get("status") != "200":
        premise.append(f"the route answered {f.get('status')}")
    if f.get("held_after_bound") != "0":
        premise.append("the route held a relation lock past the bound")
    if f.get("capture") != "recorded" or done is None:
        premise.append(f"capture outcome {f.get('capture')}")
    elif released is None or done < released:
        premise.append(f"the capture committed at {done}, not after the key's release at {released}")
    elif past is None or not 0.0 < past < 0.5:
        premise.append(f"the capture committed {past} s past the bound, outside (0, 0.5)")
    if verdict == "NO_VERDICT" or premise:
        pytest.fail("NO VERDICT (not a pass): " + "; ".join(premise or ["K2c gave no verdict"]) + ": " + line)
    assert verdict == "FAIL", ("FIX2 M5 strict capture bound", line)
    assert why == f"capture committed at {f['capture_done']}, past 5.5 s + the ALTER's run", line


# ── K2d: one primitive per route (static, per function span, #432) ─────────

TREE = ast.parse(open(MAIN_SRC, encoding="utf-8").read())
ROUTES = ("admin_quarantine_triage", "admin_quarantine_triage_group", "internal_quarantine_digest")
CONTROL = re.compile(r"set_config|set\s+transaction|lock\s+table|pg_advisory", re.I)
WRITE = re.compile(r"\b(insert\s+into|update\s+\w+\s+set|delete\s+from|merge\s+into)\b", re.I)


def _fn(name):
    hits = [n for n in ast.walk(TREE) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    assert len(hits) == 1, (name, len(hits))
    return hits[0]


def _strings(node):
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _triage_sql_constants():
    return {k: v for k, v in vars(main).items()
            if isinstance(v, str) and (k.startswith("_TRIAGE_SQL") or k.startswith("_TRIAGE_ROOM"))}


def test_k2d_each_route_enters_the_primitive_once_and_issues_no_control_statement():
    for name in ROUTES:
        fn = _fn(name)
        calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)]
        entries = [c for c in calls if isinstance(c.func, ast.Name) and c.func.id == "_triage_read_txn"]
        assert len(entries) == 1, (name, len(entries))
        own = [ast.unparse(c.func) for c in calls if isinstance(c.func, ast.Attribute) and (
            c.func.attr in ("commit", "rollback")
            or (c.func.attr == "execute" and isinstance(c.func.value, ast.Name) and c.func.value.id == "db"))]
        assert own == [], (name, own)
        bad = [s for s in _strings(fn) if CONTROL.search(s)]
        assert bad == [], (name, bad)
    prim = _strings(_fn("_triage_read_txn"))
    assert len([s for s in prim if re.search(r"set\s+transaction", s, re.I)]) == 1
    assert len([s for s in prim if "set_config" in s]) == 1
    consts = _triage_sql_constants()
    assert len(consts) >= 15, sorted(consts)
    assert [k for k, v in consts.items() if CONTROL.search(v)] == []


# ── K3: the oldest group first (B2), on the first screen and in the digest ─

def test_pg_k3_the_oldest_group_is_first_on_the_summary_and_in_the_digest(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w13(env)
            return w, ok(await env.v1()), ok(await env.v2("ffa", w["lid"])), ok(await env.d1())
    w, v1, v2, d1 = run(body())
    h = v1["header"]
    assert h["pending_total"] == 181 and h["groups_with_pending"] == 61
    assert h["oldest_pending"]["id"] == str(w["q1"]) and h["oldest_pending"]["group_id"] == str(w["lid"])
    groups = v1["page"]["groups"]
    assert len(groups) == 50 and v1["page"]["next"] is not None
    assert groups[0]["group_id"] == str(w["lid"])
    assert [g["oldest"] for g in groups] == sorted(g["oldest"] for g in groups)
    assert d1["rows"][0]["id"] == str(w["q1"]) and d1["totals"]["pending"] == 181
    q = cap_of(v2, w["q1"])
    assert q["pt3"]["read"] == "4 of 4 read"
    assert q["pt3"]["label"].startswith("differs from every settled account of this lobby (4 of 4 read)")


# ── K3b: equal-time predecessors across a page boundary (W32) ─────────────

def test_pg_k3b_equal_time_groups_both_appear_across_pages_of_one(monkeypatch):
    l1 = uuid.UUID("10000000-0000-4000-8000-000000000001")
    l2 = uuid.UUID("10000000-0000-4000-8000-000000000002")

    async def body():
        async with Env(monkeypatch) as env:
            for lid, tag in ((l2, "K3bB"), (l1, "K3bA")):
                await env.lobby(lid=lid)
                await env.ffa_capture(lid, room(tag, 1), ACC_C, 3, 2, 30, reason="lobby_completed")
            monkeypatch.setattr(main, "_TRIAGE_V1_PAGE", 1)
            pages, cursor = [], {}
            for _ in range(4):
                page = ok(await env.v1(**cursor))["page"]
                pages.append([g["group_id"] for g in page["groups"]])
                if page["next"] is None:
                    break
                cursor = page["next"]
            return pages
    pages = run(body())
    union = [g for p in pages for g in p]
    assert union == [str(l1), str(l2)], pages
    assert all(len(p) <= 1 for p in pages)


# ── K4: per-group completeness at quota ───────────────────────────────────

def test_pg_k4_a_group_at_quota_shows_all_fifty(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            ids = await env.seats()
            lid = await env.lobby(games_played=2)
            rows = []
            for n in range(50):
                r_ = room(f"K4q{n}", 3)
                rows.append({"i": uuid.uuid4(), "g": lid, "room": r_, "rep": pid(ids, 2),
                             "pl": json.dumps(report(lid, r_, steam(2), steam(2), players_of(ACC_B)), default=str),
                             "c": at(10 + n)})
            await env.exmany("INSERT INTO match_report_quarantine (id, mode, reason, http_status, group_id,"
                             " photon_room_id, reporter_id, payload, created_at) VALUES (:i, 'ffa',"
                             " 'ffa_game_number_mismatch', 409, :g, :room, :rep, CAST(:pl AS JSONB), :c)", rows)
            return lid, ok(await env.v2("ffa", lid)), ok(await env.v1())
    lid, v2, v1 = run(body())
    pt2 = v2["pt2"]
    assert (pt2["pending"], pt2["quota"], pt2["at_quota"], pt2["quota_bound_exceeded"]) == (50, 50, True, False)
    assert len(v2["captures"]) == 50
    assert v1["header"]["groups_at_quota"] == [{"mode": "ffa", "group_id": str(lid), "pending": 50}]


# ── K5 / K10 / K14: W6's two seats, the variant and the claimed reporter ──

def test_pg_k5_pt1_counts_per_seat(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w6(env)
            return w, await env.seats(), ok(await env.v2("ffa", w["lid"])), ok(await env.v1())
    w, ids, v2, v1 = run(body())
    want = sorted([{"reporter_id": str(pid(ids, s)), "reporter_label": "reporter as claimed by the report",
                    "pending": 1, "families": {"F3a": 1}} for s in (2, 3)], key=lambda s: s["reporter_id"])
    assert v2["pt1_seats"] == want
    assert v1["page"]["groups"][0]["pt1_seats"] == want


def test_pg_k10_a_variant_names_its_keyed_twin(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w6(env)
            return w, ok(await env.v2("ffa", w["lid"]))
    w, v2 = run(body())
    assert cap_of(v2, w["q6b"])["pt4"] == {"kind": "keyed"}
    assert cap_of(v2, w["q6c"])["pt4"] == {
        "kind": "variant", "variant_of": {"id": str(w["q6b"]), "group_id": str(w["lid"]), "status": "pending"},
        "recapture_of": None}


def test_pg_k14_pt1_lists_a_capture_under_its_claimed_reporter_only(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w6(env)
            return w, await env.seats(), ok(await env.v2("ffa", w["lid"]))
    w, ids, v2 = run(body())
    seats = v2["pt1_seats"]
    assert {s["reporter_id"] for s in seats} == {str(pid(ids, 2)), str(pid(ids, 3))}
    assert str(pid(ids, 1)) not in {s["reporter_id"] for s in seats}
    assert sum(s["pending"] for s in seats) == 2
    assert all(s["reporter_label"] == "reporter as claimed by the report" for s in seats)
    for c in v2["captures"]:
        assert c["reporter_label"] == "reporter as claimed by the report"


# ── K6: PT3 reads the whole lobby, nearest first ──────────────────────────

def test_pg_k6_pt3_lists_every_row_of_the_lobby_nearest_first(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            out = {}
            # W15: @1, @2, K@3; B delivers its full account of K under R_r5 (F9)
            l15 = await env.lobby(games_played=3)
            a1 = await env.ffa_settle(l15, 1, "W15", ACC_B, 2, 1, 10)
            a2 = await env.ffa_settle(l15, 2, "W15", ACC_B, 2, 1, 20)
            k3 = await env.ffa_settle(l15, 3, "W15", ACC_A, 1, 1, 30)
            q15 = await env.ffa_capture(l15, room("W15", 5), ACC_A, 1, 2, 40, reason="ffa_game_number_mismatch")
            out["W15"] = (ok(await env.v2("ffa", l15)), q15, [k3, a2, a1])
            # W16: closed after K@3; a seat one ahead delivers K under R_r4 (F5)
            l16 = await env.lobby(games_played=3, status="completed")
            b1 = await env.ffa_settle(l16, 1, "W16", ACC_B, 2, 1, 10)
            b2 = await env.ffa_settle(l16, 2, "W16", ACC_B, 2, 1, 20)
            k3b = await env.ffa_settle(l16, 3, "W16", ACC_A, 1, 1, 30)
            q16 = await env.ffa_capture(l16, room("W16", 4), ACC_A, 1, 3, 40, reason="lobby_completed")
            out["W16"] = (ok(await env.v2("ffa", l16)), q16, [k3b, b2, b1])
            # W17: @1, @2, H@3, J@4, G@5; B, two behind, delivers G under R_r3 (F3a)
            l17 = await env.lobby(games_played=5)
            c1 = await env.ffa_settle(l17, 1, "W17", ACC_A, 1, 1, 10)
            c2 = await env.ffa_settle(l17, 2, "W17", ACC_A, 1, 1, 20)
            h3 = await env.ffa_settle(l17, 3, "W17", ACC_B, 2, 1, 30)
            j4 = await env.ffa_settle(l17, 4, "W17", ACC_A, 1, 1, 40)
            g5 = await env.ffa_settle(l17, 5, "W17", ACC_C, 3, 1, 50)
            q17 = await env.ffa_capture(l17, room("W17", 3), ACC_D, 1, 2, 60)
            out["W17"] = (ok(await env.v2("ffa", l17)), q17, [h3, c2, j4, c1, g5], g5)
            # the legacy pair: two rows at one number (327:55-58)
            lp = await env.lobby(games_played=2)
            p1 = await env.ffa_settle(lp, 1, "LP", ACC_A, 1, 1, 10, source="room_tail")
            p2a = await env.ffa_settle(lp, 2, "LPa", ACC_A, 1, 1, 20, source="room_tail")
            p2b = await env.ffa_settle(lp, 2, "LPb", ACC_B, 2, 1, 21, source="room_tail")
            qp = await env.ffa_capture(lp, room("LPq", 2), ACC_C, 3, 2, 30)
            out["LP"] = (ok(await env.v2("ffa", lp)), qp, {p2a, p2b}, p1)
            return out
    out = run(body())
    v, q, want = out["W15"]
    pt3 = cap_of(v, q)["pt3"]
    assert [r["row_id"] for r in pt3["rows"]] == [str(x) for x in want]
    assert [r["distance"] for r in pt3["rows"]] == [2, 3, 4]
    assert pt3["rows"][0]["verdict"] == "AGREES" and pt3["read"] == "3 of 3 read"
    assert pt3["label"].startswith("agrees with the settled account at 3")
    v, q, want = out["W16"]
    pt3 = cap_of(v, q)["pt3"]
    assert [r["row_id"] for r in pt3["rows"]] == [str(x) for x in want]
    assert [r["distance"] for r in pt3["rows"]] == [1, 2, 3]
    v, q, want, g5 = out["W17"]
    pt3 = cap_of(v, q)["pt3"]
    assert [r["row_id"] for r in pt3["rows"]] == [str(x) for x in want]
    assert [r["distance"] for r in pt3["rows"]] == [0, 1, 1, 2, 2]
    g5_row = next(r for r in pt3["rows"] if r["row_id"] == str(g5))
    assert g5_row["verdict"] == f"winner {steam(1)} vs recorded {steam(3)}"
    assert pt3["label"].startswith("differs from every settled account of this lobby (5 of 5 read)")
    v, q, pair, p1 = out["LP"]
    rows = cap_of(v, q)["pt3"]["rows"]
    assert {r["row_id"] for r in rows if r["game_number"] == 2} == {str(x) for x in pair}
    assert len(rows) == 3 and rows[-1]["row_id"] == str(p1)


# ── K6b: the null-number rule (W23) ───────────────────────────────────────

def test_pg_k6b_a_tailless_key_leaves_d_distance_and_c2_undefined(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            lid = await env.lobby(games_played=2, status="completed")
            r1 = await env.ffa_settle(lid, 1, "W23", ACC_A, 1, 1, 10)
            r2 = await env.ffa_settle(lid, 2, "W23", ACC_A, 1, 1, 20)
            q = await env.ffa_capture(lid, room("W23", None), ACC_A, 1, 2, 30, reason="lobby_completed")
            return ok(await env.v2("ffa", lid)), q, r1, r2
    v, q, r1, r2 = run(body())
    undef = main._TRIAGE_UNDEFINED
    assert undef == "undefined: this report's key names no game"
    c = cap_of(v, q)
    assert c["family"] == "F5" and c["named_game"] == undef
    assert (c["pt1"]["r"], c["pt1"]["t"], c["pt1"]["d"]) == (2, undef, undef)
    assert c["pt1"]["line"] == (f"rows received before this capture: 2; this report's own game number: "
                                f"{undef}; r + 1 - t = {undef}")
    assert c["pt3"]["order"] == "game number, then id (the key names no game)"
    assert [r["row_id"] for r in c["pt3"]["rows"]] == [str(r1), str(r2)]
    assert all(r["distance"] == undef for r in c["pt3"]["rows"])
    assert c["pt5"]["c2"] == undef


# ── K6c: complete paging (W25) ────────────────────────────────────────────

def test_pg_k6c_a_201_row_lobby_is_read_whole_or_labelled_partial(monkeypatch):
    async def body():
        async with Env(monkeypatch, product_read_budget=True) as env:
            ids = await env.seats()
            lid = await env.lobby(games_played=45)
            mids = [uuid.uuid4() for _ in range(201)]
            await env.exmany(
                "INSERT INTO ffa_matches (id, lobby_id, photon_room_id, winner_id, reported_by, ended_at,"
                " created_at, game_number, game_number_source) VALUES (:i, :l, :r, :w, :w, :e, :e, :g, 'room_tail')",
                [{"i": m, "l": lid, "r": room("W25", n), "w": pid(ids, 1), "e": at(n), "g": n}
                 for n, m in enumerate(mids, 1)])
            await env.exmany(
                "INSERT INTO ffa_match_players (match_id, player_id, rounds_won, points_total, kills)"
                " VALUES (:m, :p, :rw, :pt, :k)",
                [{"m": m, "p": pid(ids, s), "rw": ACC_A[s][0], "pt": ACC_A[s][1], "k": ACC_A[s][2]}
                 for m in mids for s in (1, 2, 3)])
            q = await env.ffa_capture(lid, room("W25q", 202), ACC_C, 3, 2, 500, reason="lobby_game_limit")
            whole = ok(await env.v2("ffa", lid))
            orig = main._TriageReadHandle.read
            fired = {"n": 0}

            async def read(self, statement, params=None):
                out = await orig(self, statement, params)
                if statement == main._TRIAGE_SQL_V2_VECTORS and fired["n"] == 0:
                    fired["n"] = 1
                    self.t0 -= 100.0          # the read deadline is reached right after page 1
                return out

            monkeypatch.setattr(main._TriageReadHandle, "read", read)
            part = ok(await env.v2("ffa", lid))
            return q, whole, part
    q, whole, part = run(body())
    page = main._TRIAGE_PT3_PAGE
    assert page < 201
    c = cap_of(whole, q)
    assert c["family"] == "F7"
    assert whole["accounts"]["read"] == "201 of 201 read" and whole["accounts"]["complete"] is True
    assert len(c["pt3"]["rows"]) == 201 and c["pt3"]["read"] == "201 of 201 read"
    assert c["pt3"]["label"].startswith("differs from every settled account of this lobby (201 of 201 read)")
    c = cap_of(part, q)
    assert part["reads"]["budget_spent"] is True and part["accounts"]["complete"] is False
    assert len(c["pt3"]["rows"]) == page and c["pt3"]["read"] == f"{page} of 201 read"
    assert c["pt3"]["label"] == (f"{page} of 201 rows read before the read budget ran out; "
                                 "no lobby-wide statement is made; reopen the view")
    assert c["pt5"]["c2"] == main._TRIAGE_INCOMPLETE and c["pt1"]["r"] == main._TRIAGE_INCOMPLETE


# ── K20: PT3's lobby-wide label needs every comparison to have run ────────
# A lobby-wide label (agrees / no settled account / differs) concludes over
# every row's comparison. Each case reads every row of the lobby (the
# accounts are complete) with one comparison input missing: the steam-id map,
# because the read budget runs out at that statement (K6c's technique, aimed
# at the steam-map read), or the capture's payload, which does not validate
# as a report. Every row then reads "not compared", and the label must name
# the cause and make no lobby-wide statement -- over one settled row, and
# over none. The two budget cases first read the same lobby whole, where the
# comparison runs and the label is lobby-wide.

K20_CASES = ["steam-map-unread", "payload-invalid", "no-rows-payload-invalid", "no-rows-steam-map-unread"]


def _k20_record(line, capsys):
    with capsys.disabled():
        print("\n" + line)
    path = os.environ.get("RJ_TRIAGE_PG_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


@pytest.mark.parametrize("case", K20_CASES)
def test_pg_k20_pt3_makes_no_lobby_wide_statement_unless_every_comparison_ran(case, monkeypatch, capsys):
    n = 0 if case.startswith("no-rows") else 1
    unread = case.endswith("steam-map-unread")

    async def body():
        async with Env(monkeypatch, product_read_budget=True) as env:
            ids = await env.seats()
            lid = await env.lobby(games_played=n)
            if n:
                await env.ffa_settle(lid, 1, "K20", ACC_A, 1, 1, 10)
            if unread:
                q = await env.ffa_capture(lid, room("K20q", 1), ACC_B, 2, 2, 20)
            else:
                pl = report(lid, room("K20q", 1), steam(2), steam(2), players_of(ACC_B))
                del pl["winner_steam_id"]          # the stored payload no longer validates as a report
                q = await env.capture(reason="ffa_game_contradiction", group=lid, room_id=room("K20q", 1),
                                      reporter=pid(ids, 2), player_ids=list(ids.values()), payload=pl,
                                      created=20)
            whole = ok(await env.v2("ffa", lid))
            if not unread:
                return q, whole, whole
            orig = main._TriageReadHandle.read

            async def read(self, statement, params=None):
                if statement == main._TRIAGE_SQL_V2_STEAM_MAP:
                    self.t0 -= 100.0          # the read deadline is reached at the steam-map read
                return await orig(self, statement, params)

            monkeypatch.setattr(main._TriageReadHandle, "read", read)
            return q, whole, ok(await env.v2("ffa", lid))
    q, whole, view = run(body())
    c = cap_of(view, q)["pt3"]
    cause = ("not compared: the steam-id map was not read within the read budget" if unread
             else "not compared: the payload does not validate")
    line = (f"K20-RECORD case={case} rows={n} complete={view['accounts']['complete']}"
            f" steam_map_read={view['reads']['steam_map_read']} budget_spent={view['reads']['budget_spent']}"
            f" verdicts={[r['verdict'] for r in c['rows']]} label={c['label']!r}")
    if unread:
        line += f" whole_label={cap_of(whole, q)['pt3']['label']!r}"
    _k20_record(line, capsys)
    # every row was read, and exactly the one comparison input is missing
    assert view["accounts"]["complete"] is True and c["read"] == f"{n} of {n} read"
    assert view["reads"]["steam_map_read"] is (not unread)
    assert view["reads"]["budget_spent"] is unread
    assert len(c["rows"]) == n and all(r["verdict"] == cause for r in c["rows"])
    # no lobby-wide label: the cause is named instead
    for lobby_wide in ("agrees with the settled account", "no settled account of this lobby exists",
                       "differs from every settled account"):
        assert not c["label"].startswith(lobby_wide), c["label"]
    assert c["label"] == f"{cause}, so no lobby-wide statement is made ({n} of {n} rows read)"
    if unread:
        w = cap_of(whole, q)["pt3"]
        assert whole["reads"]["steam_map_read"] is True and whole["reads"]["budget_spent"] is False
        assert w["label"].startswith("differs from every settled account of this lobby (1 of 1 read)" if n
                                     else "no settled account of this lobby exists (0 of 0 read)"), w["label"]


# ── K6d: the expected game in the migration gap (W24) ─────────────────────

def test_pg_k6d_the_migration_gap_shows_expected_six(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            lid = await env.lobby(games_played=4)
            for n in range(1, 6):
                await env.ffa_settle(lid, n, "W24", ACC_A, 1, 1, 10 * n, source="room_tail")
            await env.ffa_capture(lid, room("W24", 7), ACC_A, 1, 2, 80, reason="ffa_game_number_mismatch")
            before = await env.scalar("SELECT games_played FROM ffa_lobbies WHERE id = :i", {"i": lid})
            v = ok(await env.v2("ffa", lid))
            after = await env.scalar("SELECT games_played FROM ffa_lobbies WHERE id = :i", {"i": lid})
            return v, before, after
    v, before, after = run(body())
    lob = v["pt2"]["lobby"]
    assert (lob["games_played"], lob["highest_held_game"], lob["expected_game"]) == (4, 5, 6)
    assert lob["migration_gap"] == ("games_played 4; highest held game 5; a report would be expected at 6 "
                                    "(the endpoint's catch-up moves the counter; this view does not)")
    assert before == after == 4


# ── K7: PT3's vector parity with the arm (W1) ─────────────────────────────

def test_pg_k7_pt3_compares_with_the_arms_vector_absent_included(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w1(env, "K7")
            la = await env.lobby(games_played=1)
            absent_row = {1: (3, 30, 5, F, F), 2: (1, 20, 2, F, F), 3: (0, 0, 0, T, T)}
            present = {1: (3, 30, 5, F, F), 2: (1, 20, 2, F, F), 3: (0, 0, 0, F, F)}
            r1 = await env.ffa_settle(la, 1, "K7a", absent_row, 1, 1, 10)
            qa = await env.ffa_capture(la, room("K7a", 1), present, 1, 2, 20)
            return w, ok(await env.v2("ffa", w["lid"])), ok(await env.v2("ffa", la)), qa, r1
    w, v1, va, qa, r1 = run(body())
    rows = {r["row_id"]: r["verdict"] for r in cap_of(v1, w["q1"])["pt3"]["rows"]}
    assert rows[str(w["h3"])] == f"winner {steam(3)} vs recorded {steam(1)}"
    assert rows[str(w["g4"])] == f"winner {steam(3)} vs recorded {steam(2)}"
    row = cap_of(va, qa)["pt3"]["rows"]
    assert [r["row_id"] for r in row] == [str(r1)]
    assert row[0]["verdict"] == f"{steam(3)} did-not-play=False vs recorded True"


# ── K8: PT3b, the same claimed reporter (W10's Y; W15 with K@3 by B) ──────

def test_pg_k8_rows_reported_by_the_captures_reporter_are_flagged(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            ly = await env.lobby(games_played=4)
            for n in (1, 2, 3):
                await env.ffa_settle(ly, n, "W10", ACC_A, 1, 1, 10 * n)
            await env.ffa_settle(ly, 4, "W10", ACC_C, 3, 2, 40)          # B reports N+1, C's win
            qy = await env.ffa_capture(ly, room("W10", 3), ACC_B, 2, 2, 50)
            l15 = await env.lobby(games_played=3)
            for n in (1, 2):
                await env.ffa_settle(l15, n, "K8", ACC_B, 2, 1, 10 * n)
            await env.ffa_settle(l15, 3, "K8", ACC_A, 1, 2, 30)          # K@3 reported by B, A's win
            q15 = await env.ffa_capture(l15, room("K8", 5), ACC_A, 1, 2, 40, reason="ffa_game_number_mismatch")
            return ok(await env.v2("ffa", ly)), qy, ok(await env.v2("ffa", l15)), q15
    vy, qy, v15, q15 = run(body())
    sy = cap_of(vy, qy)["pt3"]["same_reporter"]
    assert sy["rows_at"] == [4]
    assert sy["text"].startswith("the capture's claimed reporter also reported the settled rows at 4:")
    s15 = cap_of(v15, q15)["pt3"]["same_reporter"]
    assert s15["rows_at"] == [3]


# ── K9 / K9b: PT4, a re-capture after review ──────────────────────────────

def test_pg_k9_a_redelivered_variant_is_labelled_a_recapture(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            ids = await env.seats()
            lid = await env.lobby(games_played=3)
            for n in (1, 2, 3):
                await env.ffa_settle(lid, n, "K9", ACC_A, 1, 1, 10 * n)
            r3 = room("K9", 3)
            kw = dict(mode="ffa", reason="ffa_game_contradiction", status_code=409, group_id=lid,
                      photon_room_id=r3, player_ids=list(ids.values()))
            keyed = await env.real_capture(payload=report(lid, r3, steam(2), steam(2), players_of(ACC_B)),
                                           reporter_id=pid(ids, 2), **kw)
            var_pl = report(lid, r3, steam(3), steam(3), players_of(ACC_C))
            first = await env.real_capture(payload=var_pl, reporter_id=pid(ids, 3), **kw)
            v_old = await env.scalar("SELECT id FROM match_report_quarantine WHERE photon_room_id IS NULL")
            await env.ex("UPDATE match_report_quarantine SET status = 'discarded', reviewed_at = now(),"
                         " review_note = 'k9 discard' WHERE id = :i", {"i": v_old})
            again = await env.real_capture(payload=var_pl, reporter_id=pid(ids, 3), **kw)
            v_new = await env.scalar("SELECT id FROM match_report_quarantine WHERE photon_room_id IS NULL"
                                     " AND status = 'pending'")
            q_k = await env.scalar("SELECT id FROM match_report_quarantine WHERE photon_room_id = :r", {"r": r3})
            return (keyed, first, again), v_old, v_new, q_k, ok(await env.v2("ffa", lid))
    outs, v_old, v_new, q_k, v = run(body())
    assert outs == ("recorded", "variant", "variant")
    pt4 = cap_of(v, v_new)["pt4"]
    assert pt4["kind"] == "variant" and pt4["variant_of"]["id"] == str(q_k)
    rc = pt4["recapture_of"]
    assert isinstance(rc, dict) and rc["id"] == str(v_old)
    assert rc["status"] == "discarded" and rc["review_note"] == "k9 discard"


def test_pg_k9b_a_reviewed_twin_at_position_230_is_found(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            ids = await env.seats()
            lid = await env.lobby(games_played=3)
            r3 = room("K9b", 3)
            q_k = await env.ffa_capture(lid, r3, ACC_B, 2, 2, 1)
            rows, twin_pl, twin_id = [], None, None
            for n in range(250):
                # a scoring timeline of its own for each row: the report model empties a text that is none
                pl = report(lid, r3, steam(3), steam(3), players_of(ACC_C), timeline=f"{n}R")
                qid = uuid.uuid4()
                if n == 229:
                    twin_pl, twin_id = pl, qid
                rows.append({"i": qid, "g": lid, "rep": pid(ids, 3), "pl": json.dumps(pl, default=str),
                             "c": at(10 + n), "rv": at(10 + n + 0.5)})
            await env.exmany("INSERT INTO match_report_quarantine (id, mode, reason, http_status, group_id,"
                             " photon_room_id, reporter_id, payload, status, created_at, reviewed_at, review_note)"
                             " VALUES (:i, 'ffa', 'ffa_game_contradiction', 409, :g, NULL, :rep,"
                             " CAST(:pl AS JSONB), 'discarded', :c, :rv, 'k9b')", rows)
            new = await env.capture(reason="ffa_game_contradiction", group=lid, room_id=r3, keyed=False,
                                    reporter=pid(ids, 3), payload=twin_pl, created=400)
            return q_k, twin_id, new, ok(await env.v2("ffa", lid))
    q_k, twin_id, new, v = run(body())
    assert v["reads"]["reviewed_read_complete"] is True
    pt4 = cap_of(v, new)["pt4"]
    assert pt4["variant_of"]["id"] == str(q_k)
    assert isinstance(pt4["recapture_of"], dict) and pt4["recapture_of"]["id"] == str(twin_id)


# ── K10b: a cross-group keyed twin (W26) ──────────────────────────────────

def test_pg_k10b_a_variant_finds_its_keyed_twin_in_another_group(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            ids = await env.seats()
            l1 = await env.lobby(games_played=3)
            l2 = await env.lobby(games_played=3)
            r3 = room("W26", 3)
            o1 = await env.real_capture(mode="ffa", reason="ffa_game_contradiction", status_code=409,
                                        payload=report(l1, r3, steam(2), steam(2), players_of(ACC_B)),
                                        group_id=l1, photon_room_id=r3, reporter_id=pid(ids, 2),
                                        player_ids=list(ids.values()))
            o2 = await env.real_capture(mode="ffa", reason="lobby_completed", status_code=409,
                                        payload=report(l2, r3, steam(3), steam(3), players_of(ACC_C)),
                                        group_id=l2, photon_room_id=r3, reporter_id=pid(ids, 3),
                                        player_ids=list(ids.values()))
            q1 = await env.scalar("SELECT id FROM match_report_quarantine WHERE photon_room_id = :r", {"r": r3})
            var = await env.scalar("SELECT id FROM match_report_quarantine WHERE group_id = :g", {"g": l2})
            return (o1, o2), l1, q1, var, ok(await env.v2("ffa", l2))
    outs, l1, q1, var, v = run(body())
    assert outs == ("recorded", "variant")
    assert cap_of(v, var)["pt4"]["variant_of"] == {"id": str(q1), "group_id": str(l1), "status": "pending"}


# ── K11: PT5, age and the two counts (a; W18) ─────────────────────────────

def test_pg_k11_age_and_the_counts_beside_pt3(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w1(env, "W18")
            lid = await env.lobby()
            p = uuid.uuid4()
            await env.ex("INSERT INTO match_report_quarantine (id, mode, reason, http_status, group_id,"
                         " photon_room_id, payload, created_at) VALUES (:i, 'ffa', 'lobby_completed', 409, :g,"
                         " :r, CAST('{}' AS JSONB), now() - make_interval(hours => 2))",
                         {"i": p, "g": lid, "r": room("K11p", 1)})
            await env.ex("INSERT INTO match_report_quarantine (mode, reason, http_status, group_id, photon_room_id,"
                         " payload, status, created_at, reviewed_at) VALUES ('ffa', 'lobby_completed', 409, :g,"
                         " :r, CAST('{}' AS JSONB), 'discarded', now() - make_interval(hours => 3),"
                         " now() - make_interval(secs => 60))", {"g": lid, "r": room("K11r", 1)})
            return w, p, ok(await env.v2("ffa", lid)), ok(await env.v2("ffa", w["lid"]))
    w, p, va, v18 = run(body())
    age = cap_of(va, p)["pt5"]["age_s"]
    assert 7200 - 120 <= age <= 7200 + 120, age
    assert 7200 - 120 <= va["oldest_age_s"] <= 7200 + 120
    q = cap_of(v18, w["q1"])
    assert q["pt5"]["c1"] == 0
    assert q["pt5"]["c1_label"].startswith("Rated results for these players RECEIVED after this capture: 0.")
    assert "zero is not a safety signal" in q["pt5"]["c1_label"]
    assert q["pt5"]["c2"] == 1
    assert len(q["pt3"]["rows"]) == 4 and q["pt3"]["read"] == "4 of 4 read"


# ── K12: no automatic acceptance (static, per function span) ──────────────

def _enclosing(lineno):
    best = None
    for node in TREE.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and node.lineno <= lineno <= node.end_lineno:
            best = node.name
    return best


def _writes_to(pattern):
    out = []
    for n in ast.walk(TREE):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            for _ in re.finditer(pattern, n.value, re.I):
                out.append(_enclosing(n.lineno))
    return sorted(out, key=str)


def _module_writer_constants(pattern):
    """{name: sql} of module-level string constants matching `pattern`."""
    out = {}
    for node in TREE.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, str) and re.search(pattern, node.value.value, re.I):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    out[t.id] = node.value.value
    return out


def _users_of(name):
    return sorted({_enclosing(n.lineno) for n in ast.walk(TREE) if isinstance(n, ast.Name) and n.id == name
                   and isinstance(n.ctx, ast.Load)}, key=str)


def test_k12_the_quarantine_table_is_written_only_by_the_capture_and_the_two_admin_routes():
    """Still no automatic acceptance. QDIG-1 adds three module-level UPDATEs,
    none of which can write 'accepted' or apply a result: the janitor's
    (status 'filed' and the review columns, nothing else; only from
    _qdig_janitor_pass) and the posted route's two (digest_posted_at or
    digest_reminded_at alone; only from internal_quarantine_digest_posted).
    QAPPLY-1 moves the Accept's UPDATE into a module constant and adds the
    Credit's: _QAPPLY_SQL_ACCEPTED (status 'accepted' and the review
    columns; only from _qapply_finish, which the report route's body calls
    only under the held-report replay an admin's Accept sets) and
    _QAPPLY_SQL_CREDITED (status 'credited' and the review columns; only
    from _qapply_credit). Both key on the row's id alone: their status test
    is _qapply_held's, made under that row's FOR UPDATE lock, and both
    callers run only after it. The points total adds the capture's two fills
    (_quarantine_on_file): they write the payload alone, of a row whose
    payload is still the one that was read."""
    upd = r"update\s+match_report_quarantine"
    assert [w for w in _writes_to(upd) if w is not None] == ["_quarantine_on_file"] * 2 + ["admin_discard_quarantine"]
    fills = [" ".join(n.value.split()) for f in TREE.body if getattr(f, "name", None) == "_quarantine_on_file"
             for n in ast.walk(f) if isinstance(n, ast.Constant) and isinstance(n.value, str)
             and n.value.startswith("UPDATE match_report_quarantine")]
    assert len(fills) == 2 and all(
        f.startswith("UPDATE match_report_quarantine SET payload = CAST(:pl AS JSONB) WHERE id = ANY(ARRAY(SELECT id ")
        and "AND payload = CAST(:old AS JSONB)" in f for f in fills), fills
    consts = _module_writer_constants(upd)
    assert sorted(consts) == ["_QAPPLY_SQL_ACCEPTED", "_QAPPLY_SQL_CREDITED", "_QDIG_SQL_JANITOR_FILE",
                              "_QDIG_SQL_POSTED_NEW", "_QDIG_SQL_POSTED_REMINDER", "_QSCRUB_SQL_SEEN", "_QSCRUB_SQL_WRITE"]
    assert _writes_to(upd).count(None) == len(consts)
    sets = {k: " ".join(v.split()).split(" SET ", 1)[1].rsplit(" WHERE ", 1)[0] for k, v in consts.items()}
    review = ("reviewed_at = NOW(), review_note = CAST(:note AS text), reviewed_by = (SELECT id FROM players "
              "WHERE steam_id = CAST(:sid AS varchar))")
    assert sets == {
        "_QAPPLY_SQL_ACCEPTED": "status = 'accepted', " + review,
        "_QAPPLY_SQL_CREDITED": "status = 'credited', " + review,
        "_QDIG_SQL_JANITOR_FILE": "status = 'filed', reviewed_at = NOW(), reviewed_by = NULL, "
                                  "review_note = CAST(:note AS text)",
        "_QDIG_SQL_POSTED_NEW": "digest_posted_at = NOW()",
        "_QDIG_SQL_POSTED_REMINDER": "digest_reminded_at = NOW()",
        # Item 43: the walk's mark of the rows it left as they were (a hash, no other column), and its rewrite of a
        # deleted participant's text, which writes review_note and leaves status, reviewed_at and reviewed_by.
        "_QSCRUB_SQL_SEEN": "scrub_seen = v.mark FROM unnest(CAST(:ids AS uuid[]), CAST(:marks AS text[])) AS v(id, mark)",
        "_QSCRUB_SQL_WRITE": "payload = CAST(:pl AS jsonb), review_note = CAST(:note AS text), "
                             "scrub_record = CAST(:rec AS jsonb)"}
    assert " ".join(consts["_QSCRUB_SQL_WRITE"].split()).rsplit(" WHERE ", 1)[1] == "id = CAST(:id AS uuid)"
    assert _users_of("_QSCRUB_SQL_WRITE") == ["_qscrub_rewrite_row"]
    assert _users_of("_QSCRUB_SQL_SEEN") == ["_quarantine_scrub_pass"]
    assert all("status = 'pending'" in " ".join(v.split()) for k, v in consts.items() if k.startswith("_QDIG_"))
    assert all(" ".join(v.split()).rsplit(" WHERE ", 1)[1] == "id = CAST(:qid AS uuid) RETURNING id"
               for k, v in consts.items() if k.startswith("_QAPPLY_"))
    assert _users_of("_QAPPLY_SQL_ACCEPTED") == ["_qapply_finish"]
    assert _users_of("_QAPPLY_SQL_CREDITED") == ["_qapply_credit"]
    assert _users_of("_qapply_finish") == ["submit_ffa_match"]
    assert _users_of("_QDIG_SQL_JANITOR_FILE") == ["_qdig_janitor_pass"]
    assert _users_of("_QDIG_SQL_POSTED_NEW") == _users_of("_QDIG_SQL_POSTED_REMINDER") == \
        ["internal_quarantine_digest_posted"]
    assert _writes_to(r"insert\s+into\s+match_report_quarantine") == ["_quarantine_report"] * 3
    assert _writes_to(r"delete\s+from\s+match_report_quarantine") == []
    assert "match_report_quarantine" not in open(MODELS_SRC, encoding="utf-8").read()
    spans = set(ROUTES) | {"_triage_read_txn", "_triage_group_view"}
    spans |= {n.name for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
              and n.name.lower().startswith("_triage")}
    for name in sorted(spans):
        node = next(n for n in TREE.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                    and n.name == name)
        assert [s for s in _strings(node) if WRITE.search(s)] == [], name
    assert [k for k, v in _triage_sql_constants().items() if WRITE.search(v)] == []


# ── K13e (server half): the D1 pass is finite over a moving tail (W28) ────

def test_pg_k13e_a_d1_pass_ends_within_its_page_bound(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            lid = await env.lobby()
            await env.exmany("INSERT INTO match_report_quarantine (mode, reason, http_status, group_id,"
                             " photon_room_id, payload, created_at) VALUES ('ffa', 'lobby_completed', 409, :g, :r,"
                             " CAST('{}' AS JSONB), :c)",
                             [{"g": lid, "r": room(f"W28c{n}", 1), "c": at(n)} for n in range(900)])
            added = {"n": 0}

            async def tail():
                base = added["n"]
                added["n"] += 500
                await env.exmany("INSERT INTO match_report_quarantine (mode, reason, http_status, group_id,"
                                 " photon_room_id, payload) VALUES ('ffa', 'lobby_completed', 409, :g, :r,"
                                 " CAST('{}' AS JSONB))",
                                 [{"g": lid, "r": room(f"W28t{base + n}", 1)} for n in range(500)])

            first = ok(await env.d1())
            hw, size, pages, seen = first["hw"], first["page_size"], 1, [r["id"] for r in first["rows"]]
            page = first["rows"]
            while len(page) >= size and pages < 20:
                await tail()                         # 500 new captures commit between page requests
                last = page[-1]
                page = ok(await env.d1(hw=hw, after_at=last["created_at"], after_id=last["id"]))["rows"]
                seen.extend(r["id"] for r in page)
                pages += 1
            cohort = await env.scalar("SELECT COUNT(*) FROM match_report_quarantine WHERE created_at <= :h",
                                      {"h": datetime.fromisoformat(hw)})
            return first, pages, seen, cohort
    first, pages, seen, cohort = run(body())
    assert first["totals"]["pending"] == 900 and first["page_size"] == 500
    assert pages <= math.ceil((900 + 30) / 500) + 1, pages     # ceil((P + 30) / 500) + 1, W28
    assert len(seen) == len(set(seen)) == cohort == 900


# ── K15 / K15b: no SQL after the COMMIT; the seal itself ──────────────────

def test_pg_k15_no_statement_runs_after_the_commit(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w13(env)
            before = await env.checksums(TEN)
            database.post_commit_seal_stats["refused"] = 0
            rs = [await env.v1(), await env.v2("ffa", w["lid"]), await env.d1()]
            return rs, before, await env.checksums(TEN), database.post_commit_seal_stats["refused"]
    rs, before, after, refused = run(body())
    for r in rs:
        _reached(r)
    assert [r.status_code for r in rs] == [200, 200, 200], [r.text[:300] for r in rs]
    assert refused == 0
    assert before == after


def test_pg_k15b_the_seal_refuses_each_path_before_the_statement_is_sent(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            await walk_w1(env, "K15b")
            await env.ex("INSERT INTO ffa_bets (id, amount) VALUES (:i, 5)", {"i": uuid.uuid4()})
            for maker in (database.async_session, database.release_session):
                async with maker() as s:              # warm both pools before the seal is armed
                    await s.execute(text("SELECT 1"))
                    await s.commit()
            before = await env.checksums(TEN)
            database.post_commit_seal_stats["refused"] = 0
            seen = {}
            write = "UPDATE players SET gold_earned = gold_earned + 1"
            async with database.async_session() as db:
                async def read(h):
                    return await h.read("SELECT COUNT(*) AS n FROM players")

                async def build(rows):
                    for path in ("request session", "own async_session", "release_engine"):
                        try:
                            if path == "request session":
                                await db.execute(text(write))
                                await db.commit()
                            else:
                                maker = database.async_session if path == "own async_session" else database.release_session
                                async with maker() as s2:
                                    await s2.execute(text(write))
                                    await s2.commit()
                            seen[path] = "SENT"
                        except database.PostCommitSealed:
                            seen[path] = "refused"
                        except Exception as e:
                            seen[path] = f"other: {type(e).__name__}: {e}"
                    return rows

                await main._triage_read_txn(db, read, build)
            return seen, before, await env.checksums(TEN), database.post_commit_seal_stats["refused"]
    seen, before, after, refused = run(body())
    assert seen == {"request session": "refused", "own async_session": "refused", "release_engine": "refused"}
    assert refused >= 3
    assert before == after


# ── K16 / K16b: PT1's wording, and receipt order (W31, W34) ──────────────

def test_pg_k16_pt1_is_raw_arithmetic_with_the_fixed_statement(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            lid, q1, q2 = await walk_w31(env)
            return ok(await env.v2("ffa", lid)), q1, q2, ok(await env.v1())
    v, q1, q2, v1 = run(body())
    statement = ("Receipt order and the report's own number. The same values arise when this capture is a "
                 "distinct later game and when it is a second account of a settled game (section 0.5, "
                 "histories X and Y). Never acceptance or override permission.")
    for q, n in ((q1, 3), (q2, 4)):
        pt1 = cap_of(v, q)["pt1"]
        assert set(pt1) == {"r", "t", "d", "line", "statement"}
        assert (pt1["r"], pt1["t"], pt1["d"]) == (n, n, 1)
        assert pt1["line"] == f"rows received before this capture: {n}; this report's own game number: {n}; r + 1 - t = 1"
        assert pt1["statement"] == statement
        for value in pt1.values():
            assert not re.search(r"counter|drift|behind|ahead|one side", str(value), re.I), value
    for resp in (v, v1):
        assert [k for k in keys_of(resp) if re.search(r"accept|discard|override|action|suggest", k, re.I)] == []


def test_pg_k16b_pt1_counts_settlements_by_their_receipt_time(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            lid = await env.lobby(games_played=3)
            await env.ffa_settle(lid, 1, "W34", ACC_A, 1, 1, 10)
            await env.ffa_settle(lid, 2, "W34", ACC_A, 1, 1, 20)
            await env.ffa_settle(lid, 3, "W34", ACC_A, 1, 1, 50, created=30)   # begun at 30, received at 50
            q = await env.ffa_capture(lid, room("W34", 5), ACC_A, 1, 2, 40, reason="ffa_game_number_mismatch")
            l31, q1, q2 = await walk_w31(env)
            return ok(await env.v2("ffa", lid)), q, ok(await env.v2("ffa", l31)), q1, q2
    v, q, v31, q1, q2 = run(body())
    pt1 = cap_of(v, q)["pt1"]
    assert (pt1["r"], pt1["t"], pt1["d"]) == (2, 5, -2)
    assert pt1["line"] == "rows received before this capture: 2; this report's own game number: 5; r + 1 - t = -2"
    assert [(cap_of(v31, x)["pt1"]["r"], cap_of(v31, x)["pt1"]["d"]) for x in (q1, q2)] == [(3, 1), (4, 1)]


# ── K18: the team quota (W27) ─────────────────────────────────────────────

def test_pg_k18_a_team_group_at_quota_is_listed_and_the_51st_keeps_no_row(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            s = uuid.uuid4()
            await env.ex("INSERT INTO team_series (id, status, t1_series_wins, t2_series_wins, completed_at)"
                         " VALUES (:i, 'completed', 2, 1, now())", {"i": s})
            await env.exmany("INSERT INTO match_report_quarantine (mode, reason, http_status, group_id,"
                             " photon_room_id, payload, created_at) VALUES ('team', 'series_completed', 400, :g,"
                             " :r, CAST('{}' AS JSONB), :c)",
                             [{"g": s, "r": room(f"W27q{n}", 1), "c": at(n)} for n in range(50)])
            out = await env.real_capture(mode="team", reason="series_completed", status_code=400,
                                         payload={"photon_room_id": room("W27x", 1)}, group_id=s,
                                         photon_room_id=room("W27x", 1))
            n = await env.scalar("SELECT COUNT(*) FROM match_report_quarantine WHERE group_id = :g", {"g": s})
            return s, out, n, ok(await env.v1()), ok(await env.d1())
    s, out, n, v1, d1 = run(body())
    assert out == "quota" and n == 50
    assert v1["header"]["groups_at_quota"] == [{"mode": "team", "group_id": str(s), "pending": 50}]
    assert d1["totals"]["at_quota"] == [{"mode": "team", "group": str(s), "pending": 50}]
    g = v1["page"]["groups"][0]
    assert (g["mode"], g["pending"], g["at_quota"]) == ("team", 50, True)


def test_k18_the_team_caller_answers_400_whatever_the_capture_returns():
    raises = [n for n in ast.walk(TREE) if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call)
              and re.match(r"HTTPException\(400, f['\"]team_series is ", ast.unparse(n.exc))]
    assert len(raises) == 1
    raise_node = raises[0]
    parents = [n for n in ast.walk(TREE) if isinstance(getattr(n, "body", None), list) and raise_node in n.body]
    assert len(parents) == 1
    body = parents[0].body
    before = body[:body.index(raise_node)]
    calls = [c for stmt in before for c in ast.walk(stmt)
             if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and c.func.id == "_quarantine_report"]
    assert len(calls) == 1
    holder = [s for stmt in before for s in ast.walk(stmt) if isinstance(s, ast.Expr)
              and isinstance(s.value, ast.Await) and s.value.value is calls[0]]
    assert len(holder) == 1, "the capture's outcome is bound to something: the 400 would no longer be unconditional"


# ── K19: team PT2 comes from team_series ──────────────────────────────────

def test_pg_k19_a_team_group_reads_its_series_and_no_lobby(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            s = uuid.uuid4()
            await env.ex("INSERT INTO team_series (id, status, t1_series_wins, t2_series_wins, created_at,"
                         " completed_at) VALUES (:i, 'completed', 2, 1, :c, :d)", {"i": s, "c": at(0), "d": at(900)})
            await env.capture(mode="team", reason="series_completed", group=s, room_id=room("K19", 1),
                              payload={"photon_room_id": room("K19", 1)}, created=1000, http=400)
            stmts = []

            def rec(conn, cursor, statement, parameters, context, executemany):
                stmts.append(statement)

            event.listen(database.engine.sync_engine, "before_cursor_execute", rec)
            try:
                v = ok(await env.v2("team", s))
            finally:
                event.remove(database.engine.sync_engine, "before_cursor_execute", rec)
            return v, stmts
    v, stmts = run(body())
    assert v["pt2"]["series"] == {"status": "completed", "score": "2-1", "created_at": at(0).isoformat(),
                                  "completed_at": at(900).isoformat(), "invalidated_at": None}
    assert "lobby" not in v["pt2"]
    assert stmts and not [s for s in stmts if "ffa_lobbies" in s]
    assert [s for s in stmts if "team_series" in s]


# ── pins: the quota the view reports is the capture's; the routes exist ──

def test_the_view_reports_the_captures_own_quota():
    assert main._TRIAGE_QUOTA == 50
    assert re.findall(r"int\(_pending\)\s*>=\s*(\d+)", inspect.getsource(main._quarantine_report)) == ["50"]


def test_the_three_routes_are_registered_on_the_app():
    want = {"/api/v1/admin/quarantine/triage": main.admin_quarantine_triage,
            "/api/v1/admin/quarantine/triage/{mode}/{group_id}": main.admin_quarantine_triage_group,
            "/api/v1/internal/quarantine/digest": main.internal_quarantine_digest}
    got = {r.path: r for r in main.app.routes if getattr(r, "path", None) in want}
    assert set(got) == set(want)
    for path, fn in want.items():
        assert got[path].endpoint is fn and got[path].methods == {"GET"}


# ── K22: a gap the idle bound ends answers 503, never 500 (round 2) ─────────
# A 1.5 s gap planted inside the handle -- after the read budget admitted a
# statement, before the statement is sent -- outlasts the transaction's own
# 1 s idle-in-transaction bound: the server ends the session and the
# statement finds the connection gone. BLOCKING stalls the event loop
# (time.sleep, as a collection pass does), so asyncpg notices the loss during
# the statement; YIELDING lets the loop run on (asyncio.sleep, as when the
# loop runs other tasks first), so asyncpg notices the loss before the
# statement and refuses it on a closed connection. Either way the route
# answers 503 and asks the operator to reopen the view. The same gap at the
# start of build, after the COMMIT, changes nothing: 200 (the inert twin).

K22_GAP_S = 1.5
K22_AT = {"V1": 3, "V2": 2, "D1": 2}     # the handle read the gap precedes (never the first)
K22_ROUTES = ("V1", "V2", "D1")
K22_CASES = [(kind, route) for route in K22_ROUTES for kind in ("blocking", "yielding")]
K22_DETAIL = r"the view's read transaction ended early \((08\w{3}|25P03)\); reopen the view"


async def _k22_gap(kind):
    if kind == "blocking":
        time.sleep(K22_GAP_S)
    else:
        await asyncio.sleep(K22_GAP_S)


async def _k22_call(env, route, w):
    if route == "V1":
        return await env.v1()
    if route == "V2":
        return await env.v2("ffa", w["lid"])
    return await env.d1()


def _k22_plant_in_transaction(monkeypatch, kind, at):
    """The handle's read with the gap between its budget check and its
    statement, at the at-th read of the request."""
    orig = main._TriageReadHandle.read
    ops = {"n": 0}

    async def read(self, statement, params=None):
        ops["n"] += 1
        if ops["n"] != at:
            return await orig(self, statement, params)
        self._admit()
        await _k22_gap(kind)
        res = await self._db.execute(text(statement), params or {})
        return [dict(r) for r in res.mappings().all()]

    monkeypatch.setattr(main._TriageReadHandle, "read", read)
    return ops


def _k22_plant_after_commit(monkeypatch, kind):
    """The same gap at the start of build, which the primitive calls after the
    COMMIT returned."""
    orig = main._triage_read_txn
    ops = {"n": 0}

    async def txn(db, read, build):
        async def build_after_gap(rows):
            ops["n"] += 1
            await _k22_gap(kind)
            return await build(rows)
        return await orig(db, read, build_after_gap)

    monkeypatch.setattr(main, "_triage_read_txn", txn)
    return ops


def _k22_run(monkeypatch, kind, route, where):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w6(env)
            whole = await _k22_call(env, route, w)
            ops = (_k22_plant_in_transaction(monkeypatch, kind, K22_AT[route]) if where == "in"
                   else _k22_plant_after_commit(monkeypatch, kind))
            return whole, await _k22_call(env, route, w), ops["n"]
    return run(body())


@pytest.mark.parametrize("kind,route", K22_CASES)
def test_pg_k22_a_gap_the_idle_bound_ends_answers_503_never_500(kind, route, monkeypatch):
    whole, resp, n = _k22_run(monkeypatch, kind, route, "in")
    _reached(whole, "the unplanted call answers 200")
    assert whole.status_code == 200, whole.text[:500]
    _plant_reached(n, K22_AT[route], resp)
    assert resp.status_code != 500, resp.text[:500]
    assert resp.status_code == 503, (resp.status_code, resp.text[:500])
    detail = resp.json()["detail"]
    assert re.fullmatch(K22_DETAIL, detail), detail


@pytest.mark.parametrize("kind,route", K22_CASES)
def test_pg_k22_twin_the_same_gap_after_the_commit_answers_200(kind, route, monkeypatch):
    whole, resp, n = _k22_run(monkeypatch, kind, route, "after")
    _reached(whole, "the unplanted call answers 200")
    assert whole.status_code == 200, whole.text[:500]
    _reached(resp, "the route reaches its COMMIT, after which the gap runs")
    assert n == 1, f"the gap ran {n} time(s)"
    assert resp.status_code == 200, (resp.status_code, resp.text[:500])


# ── K23: every captured way a read ends early answers 503 (round 2) ─────────
# The captured shapes are the exception chains a server-ended session and a
# cancelled statement produced when a 1.5 s gap was planted at each statement
# boundary of V1, V2 and D1, the COMMIT included, rebuilt from the same
# classes with the same links (SQLAlchemy's wrapper, whose .orig and
# __cause__ are its asyncpg adapter's error, whose __cause__ is asyncpg's)
# and raised from one handle read:
#   * a loss asyncpg noticed during a call: ConnectionDoesNotExistError 08003
#     under a wrapper marked connection_invalidated;
#   * a loss asyncpg noticed before a statement, or before the COMMIT: its
#     InterfaceError for a closed connection, no SQLSTATE anywhere, under a
#     wrapper marked connection_invalidated;
#   * SQLAlchemy's PendingRollbackError 8s2b, raised when the view went on
#     with a connection it had invalidated (the later-rated count's handler
#     used to swallow the closed-connection error);
#   * a statement cancelled at statement_timeout: 57014.
# Each classifier branch then has a chain it alone recognises, so reverting
# that branch turns the case 500 (the order between a lost connection and a
# cancelled count is the one exception: reverting it lets the count's handler
# go on, and the view answers 200). The inert twins: a ValueError raised
# inside read and a unique violation the server raises (23505) leave the
# route as before -- 500, with that same exception leaving the primitive.

K23_WRAP = "SELECT 1"      # the statement text a wrapper names; none is sent


def _k23_raised(make, cause=None):
    """make() raised, from `cause` while `cause` is being handled when one is
    given: the way SQLAlchemy and its asyncpg adapter chain what they
    re-raise (__cause__ and a suppressed __context__, both `cause`)."""
    try:
        if cause is None:
            raise make()
        try:
            raise cause
        except BaseException as c:
            raise make() from c
    except BaseException as e:
        return e


def _k23_wrapped(root, adapted_cls, wrapper_cls, invalidated):
    """What SQLAlchemy raises for a driver error `root`: its asyncpg adapter's
    error (carrying root's SQLSTATE, raised from root), wrapped in
    wrapper_cls (whose .orig is the adapter's error, raised from it)."""
    def adapted():
        a = adapted_cls(f"{type(root)}: {root}")
        a.pgcode = a.sqlstate = getattr(root, "sqlstate", None)
        return a
    mid = _k23_raised(adapted, root)
    return _k23_raised(lambda: wrapper_cls(K23_WRAP, {}, mid, connection_invalidated=invalidated), mid)


def _k23_lost_during_a_call():
    return _k23_raised(lambda: apg_exc.ConnectionDoesNotExistError("connection was closed in the middle of operation"),
                       ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host"))


def _k23_08003():
    return apg_exc.ConnectionDoesNotExistError("connection was closed in the middle of operation")


def _k23_pending_rollback():
    return sa_exc.PendingRollbackError("Can't reconnect until invalid transaction is rolled back.  "
                                       "Please rollback() fully before proceeding", code="8s2b")


K23_SHAPES = {
    "lost-during-a-call": (lambda: _k23_wrapped(_k23_lost_during_a_call(), sa_asyncpg_dbapi.Error,
                                                sa_exc.DBAPIError, True), "08003"),
    "closed-before-a-statement": (lambda: _k23_wrapped(apg_exc.InterfaceError("connection is closed"),
                                                       sa_asyncpg_dbapi.InterfaceError, sa_exc.InterfaceError,
                                                       True), "08003"),
    "closed-before-the-commit": (lambda: _k23_wrapped(apg_exc.InterfaceError(
        "cannot call Transaction.commit(): the underlying connection is closed"),
        sa_asyncpg_dbapi.InterfaceError, sa_exc.InterfaceError, True), "08003"),
    "pending-rollback": (_k23_pending_rollback, "08003"),
    "statement-timeout": (lambda: _k23_wrapped(apg_exc.QueryCanceledError(
        "canceling statement due to statement timeout"), sa_asyncpg_dbapi.Error, sa_exc.DBAPIError, False),
        "57014"),
}


def _k23_orig_only():
    return sa_exc.DBAPIError(K23_WRAP, {}, _k23_08003(), connection_invalidated=False)


def _k23_cause_only():
    e = RuntimeError("the read failed")
    e.__cause__ = _k23_08003()
    return e


def _k23_context_only():
    e = RuntimeError("the read failed")
    e.__context__ = _k23_08003()
    return e


def _k23_behind_a_foreign_state():
    """A unique violation raised while a lost connection was being handled:
    the first SQLSTATE met (23505) is no bound's; the one behind it is."""
    try:
        raise _k23_08003()
    except BaseException:
        try:
            raise apg_exc.UniqueViolationError("duplicate key value violates unique constraint")
        except BaseException as e:
            return e


def _k23_orig_not_an_exception():
    e = sa_exc.DBAPIError(K23_WRAP, {}, "not an exception", connection_invalidated=False)
    e.__cause__ = _k23_08003()
    return e


K23_BRANCHES = {
    "orig": (_k23_orig_only, "08003"),
    "cause": (_k23_cause_only, "08003"),
    "context": (_k23_context_only, "08003"),
    "25P03": (lambda: _k23_wrapped(apg_exc.IdleInTransactionSessionTimeoutError(
        "terminating connection due to idle-in-transaction timeout"), sa_asyncpg_dbapi.Error,
        sa_exc.DBAPIError, False), "25P03"),
    "class-08": (lambda: _k23_wrapped(_k23_lost_during_a_call(), sa_asyncpg_dbapi.Error, sa_exc.DBAPIError,
                                      False), "08003"),
    "57014": (lambda: _k23_wrapped(apg_exc.QueryCanceledError("canceling statement due to statement timeout"),
                                   sa_asyncpg_dbapi.Error, sa_exc.DBAPIError, False), "57014"),
    "55P03": (lambda: _k23_wrapped(apg_exc.LockNotAvailableError("canceling statement due to lock timeout"),
                                   sa_asyncpg_dbapi.Error, sa_exc.DBAPIError, False), "55P03"),
    "connection-invalidated": (lambda: _k23_wrapped(apg_exc.InterfaceError(
        "cannot perform operation: another operation is in progress"), sa_asyncpg_dbapi.InterfaceError,
        sa_exc.InterfaceError, True), "08003"),
    "asyncpg-closed": (lambda: _k23_wrapped(apg_exc.InterfaceError("connection is closed"),
                                            sa_asyncpg_dbapi.InterfaceError, sa_exc.InterfaceError, False),
                       "08003"),
    "8s2b": (_k23_pending_rollback, "08003"),
    "any-link": (_k23_behind_a_foreign_state, "08003"),
    "not-an-exception": (_k23_orig_not_an_exception, "08003"),
}


def _k23_plant_raise(monkeypatch, make, at):
    """The at-th handle read raises make() in place of its statement."""
    orig = main._TriageReadHandle.read
    ops = {"n": 0, "raised": 0}

    async def read(self, statement, params=None):
        ops["n"] += 1
        if ops["n"] == at:
            ops["raised"] += 1
            raise make()
        return await orig(self, statement, params)

    monkeypatch.setattr(main._TriageReadHandle, "read", read)
    return ops


def _k23_route(monkeypatch, route, make):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w6(env)
            ops = _k23_plant_raise(monkeypatch, make, K22_AT[route])
            return await _k22_call(env, route, w), ops
    return run(body())


def _k23_503(resp, ops, state, at):
    _plant_reached(ops["n"], at, resp)
    assert ops["raised"] == 1, ops
    assert resp.status_code != 500, resp.text[:500]
    assert resp.status_code == 503, (resp.status_code, resp.text[:500])
    assert resp.json()["detail"] == f"the view's read transaction ended early ({state}); reopen the view"


@pytest.mark.parametrize("shape,route", [(s, r) for s in K23_SHAPES for r in K22_ROUTES])
def test_pg_k23_every_captured_shape_answers_503(shape, route, monkeypatch):
    make, state = K23_SHAPES[shape]
    resp, ops = _k23_route(monkeypatch, route, make)
    _k23_503(resp, ops, state, K22_AT[route])


@pytest.mark.parametrize("branch", list(K23_BRANCHES))
def test_pg_k23_each_classifier_branch_alone_answers_503(branch, monkeypatch):
    make, state = K23_BRANCHES[branch]
    resp, ops = _k23_route(monkeypatch, "V1", make)
    _k23_503(resp, ops, state, K22_AT["V1"])


def test_pg_k23_a_lost_connection_outranks_a_cancelled_count(monkeypatch):
    """V2's first later-rated count raises a statement cancellation raised
    while a closed connection was being handled. The count's handler goes on
    after 57014 alone; with the connection gone it must fail the view."""
    def chain():
        try:
            raise apg_exc.InterfaceError("connection is closed")
        except BaseException:
            try:
                raise apg_exc.QueryCanceledError("canceling statement due to statement timeout")
            except BaseException as e:
                return e

    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w6(env)
            orig = main._quarantine_later_rated_count
            calls = {"n": 0}

            async def count(db, *args):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise chain()
                return await orig(db, *args)

            monkeypatch.setattr(main, "_quarantine_later_rated_count", count)
            return await env.v2("ffa", w["lid"]), calls
    resp, calls = run(body())
    if calls["n"] == 0:
        pytest.fail(f"NO VERDICT (not a pass): premise not reached (V2's first later-rated count): the route"
                    f" answered {resp.status_code} before it: {resp.text[:300]}")
    assert calls["n"] >= 1, calls
    assert resp.status_code == 503, (resp.status_code, resp.text[:500])
    assert resp.json()["detail"] == "the view's read transaction ended early (08003); reopen the view"


@pytest.mark.parametrize("error,route", [(e, r) for e in ("ValueError", "23505") for r in K22_ROUTES])
def test_pg_k23_twin_an_unrelated_error_leaves_the_route_as_before(error, route, monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w6(env)
            orig_read, orig_txn = main._TriageReadHandle.read, main._triage_read_txn
            ops, left = {"n": 0}, []

            async def read(self, statement, params=None):
                ops["n"] += 1
                if ops["n"] == K22_AT[route]:
                    if error == "ValueError":
                        raise ValueError("raised inside read")
                    statement, params = ("DO $$ BEGIN RAISE EXCEPTION 'raised inside read'"
                                         " USING ERRCODE = 'unique_violation'; END $$"), {}
                return await orig_read(self, statement, params)

            async def txn(db, read_, build):
                try:
                    return await orig_txn(db, read_, build)
                except BaseException as e:
                    left.append(e)
                    raise

            monkeypatch.setattr(main._TriageReadHandle, "read", read)
            monkeypatch.setattr(main, "_triage_read_txn", txn)
            return await _k22_call(env, route, w), ops, left
    resp, ops, left = run(body())
    _plant_reached(ops["n"], K22_AT[route], resp)
    assert ops["n"] >= K22_AT[route], ops
    assert resp.status_code == 500, (resp.status_code, resp.text[:500])
    want = ValueError if error == "ValueError" else sa_exc.IntegrityError
    assert [type(e) for e in left] == [want], [type(e) for e in left]


# ── C1 controls: no collection pass inside the read transaction (round 2) ───
# The primitive holds automatic collection off from before statement 1 until
# the COMMIT returns, restoring the state it found; a hold still taken at its
# bound is released by its own timer.

@pytest.mark.parametrize("route", K22_ROUTES)
def test_pg_c1_collection_is_off_from_statement_1_to_the_commit_and_restored_after(route, monkeypatch):
    seen = {"reads": [], "build": []}
    # The hold's own timer (_TRIAGE_GC_HOLD_MAX_S, 10 s; acquire reads the
    # module value when it takes the hold) is the next test's subject, not
    # this one's: set wide, so a slow request cannot end the hold before its
    # COMMIT. The read budget is wide through Env.
    monkeypatch.setattr(main, "_TRIAGE_GC_HOLD_MAX_S", 60.0)

    async def body():
        async with Env(monkeypatch) as env:
            w = await walk_w6(env)
            orig_read, orig_txn = main._TriageReadHandle.read, main._triage_read_txn

            async def read(self, statement, params=None):
                seen["reads"].append(gc.isenabled())
                return await orig_read(self, statement, params)

            async def txn(db, read_, build):
                async def build_(rows):
                    seen["build"].append(gc.isenabled())
                    return await build(rows)
                return await orig_txn(db, read_, build_)

            monkeypatch.setattr(main._TriageReadHandle, "read", read)
            monkeypatch.setattr(main, "_triage_read_txn", txn)
            first = await _k22_call(env, route, w)
            after_first = gc.isenabled()
            gc.disable()
            try:
                second = await _k22_call(env, route, w)
                after_second = gc.isenabled()
            finally:
                gc.enable()
            return first, after_first, second, after_second

    assert gc.isenabled()
    first, after_first, second, after_second = run(body())
    _reached(first)
    _reached(second)
    assert first.status_code == 200 and second.status_code == 200, (first.text[:300], second.text[:300])
    assert seen["reads"] and not any(seen["reads"]), seen
    assert seen["build"] == [True, False], seen
    assert (after_first, after_second) == (True, False)


def test_c1_a_hold_still_taken_at_its_bound_is_released_by_its_timer(monkeypatch):
    monkeypatch.setattr(main, "_TRIAGE_GC_HOLD_MAX_S", 0.05)
    assert gc.isenabled() and main._triage_gc_state["depth"] == 0

    async def body():
        a, b = main._TriageGcHold(), main._TriageGcHold()
        a.acquire()
        b.acquire()
        both = (gc.isenabled(), main._triage_gc_state["depth"])
        b.release()
        one = (gc.isenabled(), main._triage_gc_state["depth"])
        await asyncio.sleep(0.3)          # a's timer fires
        timed_out = (gc.isenabled(), main._triage_gc_state["depth"])
        a.release()                        # released already: a no-op
        return both, one, timed_out, (gc.isenabled(), main._triage_gc_state["depth"])

    try:
        both, one, timed_out, again = run(body())
    finally:
        main._triage_gc_state["depth"] = 0
        gc.enable()
    assert both == (False, 2)
    assert one == (False, 1)
    assert timed_out == (True, 0)
    assert again == (True, 0)


# ── M1: the round-2 build marker on /health (round 2, LAND) ────────────────
# Round 2 adds no route: the three triage routes answer on the build before
# it. So the release train tells the two builds apart by the VALUE of a
# /health key -- `rj_triage`, absent before round 2 and 2 on this build --
# and the route carries it on both of its arms, the one whose database
# answered and the one whose database did not. Read through the K-tests'
# harness: the api's own health route and response model mounted on the test
# app, database.py's own engine redirected to the lane database for the
# connected arm, a session whose first statement fails for the other.

RJ_TRIAGE_HEALTH = "/api/v1/health"


class _RjTriageUnreachable:
    """A session whose first statement fails, as an unreachable database's does."""

    async def execute(self, *a, **k):
        raise OSError("database unreachable")


def test_pg_rj_triage_health_carries_the_round_2_marker_on_both_arms(monkeypatch):
    async def body():
        async with Env(monkeypatch) as env:
            api = [r for r in main.app.routes if getattr(r, "path", None) == RJ_TRIAGE_HEALTH]
            assert len(api) == 1 and api[0].endpoint is main.health_check, api
            env.app.add_api_route(RJ_TRIAGE_HEALTH, api[0].endpoint, methods=["GET"],
                                  response_model=api[0].response_model)
            up = await env.client.get(RJ_TRIAGE_HEALTH)
            env.app.dependency_overrides[main.get_db] = lambda: _RjTriageUnreachable()
            down = await env.client.get(RJ_TRIAGE_HEALTH)
            return up, down

    up, down = run(body())
    assert (up.status_code, down.status_code) == (200, 200), (up.text[:500], down.text[:500])
    up, down = up.json(), down.json()
    assert (up["status"], up["database"]) == ("ok", "connected"), up
    assert (down["status"], down["database"]) == ("degraded", "disconnected"), down
    assert up.get("rj_triage") == 2, up
    assert down.get("rj_triage") == 2, down




def test_pg_fix2_stored_assembly_reason_agrees_without_triage_writes(monkeypatch):
    """T1: the settled assembly snapshot survives an identical capture."""
    async def body():
        async with Env(monkeypatch) as env:
            ids = await env.seats()
            lid = await env.lobby(games_played=1)
            incoming = {1: (5, 10, 0, F, F), 2: (2, 4, 0, F, F),
                        3: (3, 7, 0, F, F)}
            settled = dict(incoming)
            settled[3] = (3, 7, 0, F, T)
            mid = await env.ffa_settle(lid, 1, "Fix2T1", settled, 1, 1, 10)
            # The same control runs before migration 389: then no snapshot
            # can be seeded and the final verdict exposes the missing arm.
            has_snapshot = await env.scalar(
                "SELECT EXISTS (SELECT 1 FROM information_schema.columns"
                " WHERE table_schema = current_schema()"
                " AND table_name = 'ffa_match_players'"
                " AND column_name = 'exclusion_reasons')")
            if has_snapshot:
                await env.ex(
                    "UPDATE ffa_match_players SET exclusion_reasons = CAST(:er AS text[])"
                    " WHERE match_id = :m", {"er": [], "m": mid})
                await env.ex(
                    "UPDATE ffa_match_players SET exclusion_reasons = CAST(:er AS text[])"
                    " WHERE match_id = :m AND player_id = :p",
                    {"er": ["asm_a"], "m": mid, "p": pid(ids, 3)})
            qid = await env.ffa_capture(lid, room("Fix2T1", 1), incoming, 1, 1, 20)
            before = await env.checksums(WATCHED)
            response = await env.v2("ffa", lid)
            after = await env.checksums(WATCHED)
            return mid, qid, response, before, after

    mid, qid, response, before, after = run(body())
    assert before == after, "the triage route changed a watched table"
    rows = cap_of(ok(response), qid)["pt3"]["rows"]
    assert [row["row_id"] for row in rows] == [str(mid)]
    assert rows[0]["verdict"] == "AGREES", rows




def test_clean_slate_comment_states_current_role_sweep_and_limits():
    """M2: the cleanup describes its actual reach and remaining blocker."""
    source = inspect.getsource(_clean_slate)
    definition = ast.parse(source).body[0]
    doc = " ".join(ast.get_docstring(definition).lower().split())
    comments = " ".join(line.strip()[1:].strip().lower()
                        for line in source.splitlines() if line.lstrip().startswith("#"))
    comments = " ".join(comments.split())
    for prose in (doc, comments):
        for phrase in ("current role", "client backends", "another role",
                       "relation lock", "5 s", "ddl timeout", "fails the fixture"):
            assert phrase in prose, (phrase, prose)
        for promise in ("every other backend", "cannot hold", "every case"):
            assert promise not in prose, (promise, prose)
    for phrase in ("setup failures", "superuser-owned", "8 of 114", "16 of 114"):
        assert phrase in comments, (phrase, comments)
