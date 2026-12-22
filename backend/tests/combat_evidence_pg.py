"""Live PostgreSQL for the combat-evidence lane (combat contract one, migration 390).

The seat-evidence build (seat_evidence_pg.build: cf_pg's replay, the ORM's
own tables, widen, replay again, 331 and 355 whole, 368 whole twice) with
390 held out of both replays as well, so 390 runs WHOLE as its first apply
on a schema that has never held its tables. It then runs whole a SECOND
time (the re-run rule), is ROLLED BACK (its tables and switches gone, no
other row moved), and is applied a THIRD time from that state, before the
schema is sealed and any case work starts.

The DSN is seat-evidence's (SEAT_EVIDENCE_TEST_PG_DSN), with its opt-out:
the combat lane is a reader of the same throwaway database.
"""

import contextlib
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402

import cf_pg  # noqa: E402
import ladder_pg_harness as harness  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402

M390_NAME = "390_combat_evidence.sql"
M390 = os.path.join(cf_pg.SQL_DIR, M390_NAME)
R390 = os.path.join(cf_pg.SQL_DIR, "rollback_390_combat_evidence.sql")
M401 = os.path.join(cf_pg.SQL_DIR, sp.M401_NAME)
M472 = os.path.join(cf_pg.SQL_DIR, sp.M472_NAME)
CEV_TABLES = ("combat_contrib", "combat_evidence", "combat_games", "combat_player_daily")
CEV_SWITCHES = ("combat_evidence_accept", "combat_evidence_purge", "combat_evidence_worker")

require_live_pg = sp.require_live_pg


def read_390():
    return io.open(M390, encoding="utf-8").read()


def read_rollback():
    return io.open(R390, encoding="utf-8").read()


def read_401():
    """The contribution provenance migration (combat_contrib.match_id and the
    two match_id indexes): held out of the seat build with 370 and 390, run
    whole after the 390 cycle, twice, the order production takes."""
    return io.open(M401, encoding="utf-8").read()


def read_472():
    """The 2v2 and FFA findings' migration: held out of the seat build with
    370, 390 and 401, run whole last, twice."""
    return io.open(M472, encoding="utf-8").read()


def read_473():
    """The Cheats tab's read indexes: held out of the seat build because they
    index 368's tables, run whole at the end of this build, twice, the order
    production takes."""
    return io.open(os.path.join(cf_pg.SQL_DIR, sp.M473_NAME), encoding="utf-8").read()


M370 = os.path.join(cf_pg.SQL_DIR, sp.M370_NAME)


def read_370():
    """The card lane's migration: the findings table's domain column, its index
    and the two-value CHECK that 390 changes; held out of the seat build as 390
    is, applied here before 390, the order production took."""
    return io.open(M370, encoding="utf-8").read()


async def present(conn):
    return await conn.fetchval(
        "SELECT count(*) FROM pg_tables WHERE schemaname = current_schema() "
        "AND tablename = ANY($1::text[])", list(CEV_TABLES))


async def snapshot(conn):
    """Every row and object 390 can write, as text, for the run comparisons.
    Tables 390 has not made (yet, or any more) read as None."""
    out = {"runtime_settings": await conn.fetch(
        "SELECT key, value, updated_at::text FROM runtime_settings ORDER BY key")}
    have = {r["tablename"] for r in await conn.fetch(
        "SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")}
    for t in CEV_TABLES:
        out[t] = await conn.fetch("SELECT * FROM %s ORDER BY 1" % t) if t in have else None
    out["findings"] = await conn.fetch(
        "SELECT id, dedup_key FROM seat_evidence_findings ORDER BY id")
    out["constraints"] = await conn.fetch(
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE connamespace = current_schema()::regnamespace ORDER BY conname")
    out["indexes"] = await conn.fetch(
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema() "
        "ORDER BY indexname")
    return {k: (None if v is None else [tuple(r) for r in v]) for k, v in out.items()}


async def build(case, dsn):
    """The seat-evidence build with 390 held out, then 370 whole (the domain
    column, index and CHECK that 390 changes), then 390 whole twice, the
    rollback, and 390 whole once more. Returns the four snapshots
    (before 390, first apply, second apply, after rollback, third apply)."""
    saved = cf_pg.HELD_OUT
    cf_pg.HELD_OUT = frozenset(saved | {M390_NAME})
    try:
        await sp.build(case, dsn)
    finally:
        cf_pg.HELD_OUT = saved
    conn = case.conn
    assert await present(conn) == 0, "a combat-evidence table existed before 390's first apply"
    await conn.execute(read_370())
    before = await snapshot(conn)
    await conn.execute(read_390())
    first = await snapshot(conn)
    await conn.execute(read_390())
    again = await snapshot(conn)
    await conn.execute(read_rollback())
    rolled = await snapshot(conn)
    await conn.execute(read_390())
    third = await snapshot(conn)
    # The namespace cycle: seat evidence findings in every legal key form that
    # comes nearest the combat namespace (a seat stable key spelled
    # `combat|...`, `combat...`, `combat_...`; scope game and sitting) beside
    # combat findings, then the rollback and 390 once more. The rollback must
    # remove exactly the combat rows and keep every seat row unchanged.
    for scope, dedup, rule in PLANTED:
        await conn.execute(
            "INSERT INTO seat_evidence_findings (scope, dedup_key, rule_id, rules_rev) "
            "VALUES ($1, $2, $3, 'r0000plant')", scope, dedup, rule)
    planted = await snapshot(conn)
    await conn.execute(read_rollback())
    planted_rolled = await snapshot(conn)
    await conn.execute(read_390())
    fourth = await snapshot(conn)
    await conn.execute("DELETE FROM seat_evidence_findings WHERE rules_rev = 'r0000plant'")
    await conn.execute(read_401())
    m401 = await snapshot(conn)
    await conn.execute(read_401())
    m401_again = await snapshot(conn)
    await conn.execute(read_472())
    m472 = await snapshot(conn)
    await conn.execute(read_472())
    m472_again = await snapshot(conn)
    await conn.execute(read_473())
    await conn.execute(read_473())
    return {"before": before, "first": first, "again": again, "rolled": rolled, "third": third,
            "planted": planted, "planted_rolled": planted_rolled, "fourth": fourth,
            "m401": m401, "m401_again": m401_again, "m472": m472, "m472_again": m472_again}


# (scope, dedup key, rule id) planted around the namespace cycle. Seat keys
# are legal seat_evidence stable keys (seat_evidence._KEY_CHARS) followed by
# the two pair ids; combat keys are built by combat_evidence.dedup_key.
_LO, _HI = "00000000-0000-0000-0000-00000000000a", "00000000-0000-0000-0000-00000000000b"
PLANTED_SEAT = (
    ("game", "combat|X|%s|%s" % (_LO, _HI), "r0000s001"),
    ("game", "combat|ranked_k|%s|%s" % (_LO, _HI), "r0000s001"),
    ("game", "combatX|%s|%s" % (_LO, _HI), "r0000s001"),
    ("game", "combat_|%s|%s" % (_LO, _HI), "r0000s001"),
    ("sitting", "combat|X|%s|%s" % (_LO, _HI), "r0000s001"),
)
PLANTED_COMBAT = (
    ("game", "combat X|%s|%s" % (_LO, _HI), "r0000s001"),
    ("game", "combat ranked_k|%s|%s" % (_LO, _HI), "r0000c001"),
)
PLANTED = PLANTED_SEAT + PLANTED_COMBAT


@contextlib.asynccontextmanager
async def case(prefix="cev"):
    """A built, sealed case schema; yields (case, sessionmaker, snapshots)."""
    async with harness.CaseSchema(sp.DSN, prefix) as c:
        snaps = await build(c, sp.DSN)
        await c.seal()
        engine = harness.bound_engine(sp.DSN, c.schema)
        try:
            yield c, async_sessionmaker(engine, expire_on_commit=False), snaps
        finally:
            await engine.dispose()
