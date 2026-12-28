"""
Database connection management for Competitive ROUNDS API.
Uses SQLAlchemy async with asyncpg for PostgreSQL.
"""

import os
from contextlib import contextmanager
from contextvars import ContextVar

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.ext.asyncio import create_async_engine as _sqlalchemy_create_async_engine

import db_slow

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://comp_rounds:changeme@localhost:5432/competitive_rounds",
)


# Every engine this module builds comes from the create_async_engine below:
# SQLAlchemy's, with hide_parameters=True added (fence round 2, M1). A
# statement that fails while it executes -- cancelled, past its
# statement_timeout, its connection lost -- raises a DBAPIError, and that
# exception's text is what reaches a log: uvicorn writes it, traceback and
# all, under "Exception in ASGI application" when a route does not catch it,
# and a print of the exception shows the same text. SQLAlchemy's default text
# includes the statement's bound values ("[parameters: (...)]"), so a failed
# lookup by Discord id put the id in the error log. With the flag that part
# reads "[SQL parameters hidden due to hide_parameters=True]" for every
# statement any engine here runs, whichever route runs it; the statement text
# itself, placeholders and all, still appears. Not covered: a value
# PostgreSQL writes into its own message or DETAIL line (asyncpg puts DETAIL
# into the exception's text, and a key violation's DETAIL names the key's
# value), a value formatted into the SQL text instead of bound, and code that
# formats exc.params itself.
def create_async_engine(url, **options):
    return _sqlalchemy_create_async_engine(url, hide_parameters=True, **options)


# Pool sizing: under load (queue polls every 2s × 60 active testers + the
# match-submit / live-bets / leaderboard routes overlapping) the prior
# 10 + 5 ceiling was getting brushed during peak Saturday playtests. Bumped
# 10 -> 20 / overflow 5 -> 10 (total 30 concurrent connections), and added
# a 30s pool_timeout so a request that can't get a connection in time
# raises 503 cleanly instead of hanging the worker. pool_pre_ping=True
# silently drops dead conns from the postgres side (idle timeouts /
# restarts) before they get handed out.
engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    pool_size=20,
    max_overflow=10,
    pool_timeout=30,
    pool_pre_ping=True,
    pool_recycle=1800,
)

async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

# A RESERVED pool for the two bot requests that END a writer's wait for the
# Discord lines in flight naming a player -- the delivery-lease release and the
# events ack (main.py, review r10): whatever the main pool's state (every
# connection held by requests queued behind a draining identity lock in the
# rare overlap), an ADMITTED release never waits behind another checkout of
# this pool and never reaches its timeout: main.py's _pc_release_slot admits
# exactly RELEASE_POOL_SIZE + RELEASE_POOL_OVERFLOW of these requests at once
# (review r12), the rest wait at the slot holding nothing. What admission
# does not remove (review r13): a connection's own validation -- pool_pre_ping,
# a pool_recycle, a reconnection after an invalidation -- can still delay an
# admitted request or fail it. The writer's wait ends within the lease's
# own life plus 5 s (65 s from its start), plus the one reading or sleep in
# flight then and the event loop's scheduling delay (main.py's
# _pc_lease_drain, r14); a release that lands earlier ends the wait
# earlier. Sized for the bot's concurrency: one events poller and a few
# commands at once.
RELEASE_POOL_SIZE = 3
RELEASE_POOL_OVERFLOW = 2
release_engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    pool_size=RELEASE_POOL_SIZE,
    max_overflow=RELEASE_POOL_OVERFLOW,
    pool_timeout=30,
    pool_pre_ping=True,
    pool_recycle=1800,
)

release_session = async_sessionmaker(release_engine, class_=AsyncSession, expire_on_commit=False)

# The FFA assembly routes' own pool (connect-failure design V11, the
# pre-COMMIT-work deadline): POST /api/v1/ffa/lobby/{id}/connect, .../assembly
# and .../release run under ASM_TXN_DEADLINE_S (3 s, main.py), so a checkout
# must fail fast instead of waiting the main pool's 30 s. pool_timeout=3 turns
# a checkout that cannot complete in time into the pool's TimeoutError, which
# those routes answer as 503 asm_deadline with no write; connect_args timeout=2
# is asyncpg's connect timeout for a NEW connection (the dialect passes it to
# asyncpg.connect; the lane's test confirms it against a listener that never
# answers). What it does not bound: a checked-out connection's own validation
# (the pre-ping, a recycle, a reconnection after an invalidation) can still
# delay a request; the routes' elapsed-time check after checkout turns such a
# delay into a 503, but not its wall time. At most ASM_POOL_SIZE +
# ASM_POOL_OVERFLOW (8) connections per api process, beside engine's 30 and
# release_engine's 5.
#
# Not added to the post-COMMIT seal listener below: only the quarantine triage
# read primitive arms the seal, and it never calls these routes; the
# listener's engine tuple is also pinned by the triage controls.
ASM_POOL_SIZE = 4
ASM_POOL_OVERFLOW = 4
ASM_POOL_TIMEOUT_S = 3
ASM_CONNECT_TIMEOUT_S = 2


def make_asm_engine(url=DATABASE_URL, **connect_args):
    """An engine with the assembly pool's arguments. The api builds exactly
    one (asm_engine); a test builds its own with the same arguments against
    its database (extra connect_args, such as server_settings, merge in)."""
    args = {"timeout": ASM_CONNECT_TIMEOUT_S}
    args.update(connect_args)
    return create_async_engine(
        url,
        echo=False,
        pool_size=ASM_POOL_SIZE,
        max_overflow=ASM_POOL_OVERFLOW,
        pool_timeout=ASM_POOL_TIMEOUT_S,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args=args,
    )


asm_engine = make_asm_engine()

asm_session = async_sessionmaker(asm_engine, class_=AsyncSession, expire_on_commit=False)


def make_snapshot_reader_engine(url, async_creator):
    """An engine for a program that reads one snapshot: no pool (NullPool: a
    connection is opened for a checkout and closed after it), transactions
    REPEATABLE READ and read only, connections opened by the caller's
    `async_creator`. Built for the review counting program
    (review_calibrate.py), which runs beside the api, so that its engine too
    comes from the create_async_engine above."""
    from sqlalchemy.pool import NullPool
    return create_async_engine(
        url, poolclass=NullPool, isolation_level="REPEATABLE READ",
        execution_options={"postgresql_readonly": True},
        async_creator=async_creator)


# ── The post-COMMIT seal (quarantine triage, RJ-TRIAGE C9) ─────────────────
# The quarantine triage routes (main.py, _triage_read_txn) read in ONE
# READ ONLY transaction and then build their response from values copied out
# of it. While this variable is set -- armed by that primitive once its COMMIT,
# or its ROLLBACK attempt, is over, until the response is built -- the listener
# below refuses every statement executed through EITHER engine before it is
# sent. That covers the request's own session (its next execute would begin a
# new transaction, outside READ ONLY), a helper that opens its own session
# with async_session, and the reserved pool. It sees only statements executed
# through an engine (before_cursor_execute): the pool's pre-ping on checkout
# is not one of them and is still sent. The variable is context-local, so it
# seals the task that armed it. Only post_commit_seal sets the variable and
# only the triage primitive calls it, so no other caller's behaviour changes.
_post_commit_seal: ContextVar = ContextVar("scr_post_commit_seal", default=None)

# How many statements the seal has refused in this process; the triage
# controls assert it stays 0 on every route they run.
post_commit_seal_stats = {"refused": 0}


class PostCommitSealed(RuntimeError):
    """A statement was issued after a triage read transaction had ended."""


@contextmanager
def post_commit_seal(owner: str):
    """Seal both engines for the body of the with-block, then unseal through
    the token, whether the body returns or raises."""
    token = _post_commit_seal.set(owner)
    try:
        yield
    finally:
        _post_commit_seal.reset(token)


def _refuse_sealed_statement(conn, cursor, statement, parameters, context, executemany):
    owner = _post_commit_seal.get()
    if owner is not None:
        post_commit_seal_stats["refused"] += 1
        first = (statement or "").split(None, 1)[:1]
        raise PostCommitSealed(
            f"{owner}: a statement ({first[0] if first else 'empty'}) was issued after "
            "the read transaction ended; it was not sent")


for _sealed_engine in (engine, release_engine):
    event.listen(_sealed_engine.sync_engine, "before_cursor_execute", _refuse_sealed_statement)

# Slow statements are named in the log, the MAIN engine's only (db_slow.py:
# measure only, no limit). Armed behind the seal's listener: a statement the
# seal refuses was never sent, and must not be noted as under way.
db_slow.arm_slow_log(engine.sync_engine)


async def get_release_db():
    """FastAPI dependency: a session on the reserved pool (the lease release, the ack)."""
    async with release_session() as session:
        try:
            yield session
        finally:
            await session.close()


async def get_asm_db():
    """FastAPI dependency: a session on the assembly pool. A session checks a
    connection out lazily, at its first statement; the assembly routes force
    the checkout themselves (main.py, _asm_begin) so that a pool timeout is
    attributed to stage=pool."""
    async with asm_session() as session:
        try:
            yield session
        finally:
            await session.close()


async def get_db():
    """FastAPI dependency that yields a database session."""
    async with async_session() as session:
        try:
            yield session
        finally:
            await session.close()
