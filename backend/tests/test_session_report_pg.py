"""The session report route against a REAL PostgreSQL (board rows 30a, 30d).

One test per selector - series, match, session, sitting (all four anchor
kinds) and lobby - over one seeded world: a ranked 1v1 series and a casual
1v1 sitting of the same pair, a 2v2 series, a 1v2 series and a three-game FFA
lobby, plus the decoys each selector must leave out (a later sitting, another
pair, another lobby, a game the caller sat out). test_session_report.py pins
the statements' predicates on a scripted session; this file proves the
statements RUN against the production schema and return the sets those
predicates promise.

THE SCHEMA is rebuilt from the repository in three steps: the ORM's shape
of the tables 001_schema.sql creates (production's early tables came from the
ORM before 001 documented them - 001's own matches table lacks columns no
later migration adds - and test_the_schema_replay_is_named checks that every
one of them is an ORM table); then every later numbered migration in order, so
a table a migration CREATES carries that migration's SQL defaults and checks
(an ORM-first build gave shop_items a created_at with no default, which failed
216 and silently took ffa_match_players.end_stats with it); then the ORM's
remaining tables, the early tables' foreign keys to tables a migration created
(players references shop_items, which 021 creates - those keys are held back
from the first step and added here, once each), and one retry pass over the
files that failed. An ORM column still missing at the end is reported as a
failure of its own ("orm-columns"). The files
that still fail are data seeds, cosmetic releases and backfills that need rows
this world does not have (36 of them at this lane's base: cosmetic releases,
translation seeds, grants and backfills); the replay test prints each with its
error. Column census against production (sql-readonly, 2026-09-28, the 18
tables the report reads, compared by name, type, nullability and length): 528
columns identical, four production gained after this lane's base
(players.pc_trades_*, team_series.dc_fallback_*) and two this lane's base adds
that production has not applied yet (players.mail_discord_relay,
team_series.first_game_nonce), with varchar/text and double/real differences
on four matches/ranked_series columns the report does not read
(invalidation_reason, p1/p2_freeze_total_sec). The ORM's early tables have no SQL default on a column a
later migration added with one (the ORM already made it), so _ins applies the
ORM's scalar default the way an ORM insert does. A column whose default the
models leave to SQL (FetchedValue: players.mail_discord_relay, 330) is taken
off the early table again, so that its migration makes it with that default.

The lab is the `public` schema of a database of its own, as in production:
migrations post-check information_schema both ways - 167 counts its new
ffa_match_players columns in EVERY schema (a second copy of the table anywhere
in the database fails it), 216 counts its end_stats columns in schema 'public'
only (a lab in any other schema fails it) - so the lab refuses to build while
any other schema holds tables, and every file that does not apply is kept with
its error for the replay test to print. The build costs one btree fsync per
index, which on a busy seat is minutes, so it is done ONCE per migration set:
public.sr_lab_ready records the hash of the migration files, models.py and this
file's own seed, and a build of any other hash (or an interrupted one, which
has no mark) is dropped with the schema and rebuilt.
Every run seeds its own players (fresh steam ids)
and games (fresh uuids), and every report statement is scoped by the caller's
player id and the selector's key, so an earlier run's rows are never in a
later run's sets. Drop the database to clean up.

RUNNING IT
    SESSION_REPORT_TEST_PG_DSN=postgresql+asyncpg://postgres@127.0.0.1:55432/scratch_sr_report
    python -m pytest backend/tests/test_session_report_pg.py -q
The DSN must name a database on this machine called scratch*/test*.
SESSION_REPORT_TESTS_REQUIRED=1 makes "no DSN" a failure instead of a skip.
SESSION_REPORT_ENVELOPE_DUMP=<dir> writes every envelope a test reads to
<dir>/<nnn>_<test>__<selector>.json (nnn = the call's order in the run) in
the wire form FastAPI sends (compact, UTF-8):
the client harness's parse cases (tools/client-rules-harness,
SessionReportRulesSelfTest.cs) are envelopes captured this way, so the client
parser is executed against what this route actually produces.
"""
import asyncio
import hashlib
import itertools
import json
import os
import random
import re
import threading
import urllib.parse as _urlparse
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException

import main
import models

try:
    import asyncpg
except ImportError:                                    # pragma: no cover
    asyncpg = None

DSN_VAR = "SESSION_REPORT_TEST_PG_DSN"
_RAW_DSN = (os.environ.get(DSN_VAR) or "").strip()
REQUIRED = os.environ.get("SESSION_REPORT_TESTS_REQUIRED") == "1"

if REQUIRED and not _RAW_DSN:
    raise RuntimeError(
        "SESSION_REPORT_TESTS_REQUIRED=1 but %s is unset -- refusing to report a "
        "green run for tests that would not run. Check the variable NAME." % DSN_VAR)


def _refuse_unless_throwaway(dsn):
    """These tests create and drop whole schemas: the DSN must name a
    disposable database on this machine before anything runs."""
    parsed = _urlparse.urlsplit(dsn)
    try:
        host = (parsed.hostname or "").lower()
    except ValueError:
        host = "?"
    if host not in ("", "localhost", "127.0.0.1", "::1"):
        raise RuntimeError("%s points at host %r; these tests run against a database "
                           "on this machine only." % (DSN_VAR, host))
    name = (parsed.path or "").lstrip("/").split("?")[0].strip().lower()
    if not (name.startswith("scratch") or name.startswith("test")):
        raise RuntimeError("%s names database %r; these tests run only against a "
                           "database named scratch*/test*." % (DSN_VAR, name))


if _RAW_DSN:
    _refuse_unless_throwaway(_RAW_DSN)

PLAIN_DSN = _RAW_DSN.replace("postgresql+asyncpg://", "postgresql://")
ASYNC_DSN = PLAIN_DSN.replace("postgresql://", "postgresql+asyncpg://", 1)

pytestmark = pytest.mark.skipif(
    not _RAW_DSN or asyncpg is None,
    reason="%s unset (or asyncpg missing): the live session report checks" % DSN_VAR)

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
UTC = timezone.utc
T0 = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)

# -- the world ----------------------------------------------------------------

# fresh identities every run (the lab schema is kept between runs, see above)
STEAM = {k: "7656119%010d" % random.randrange(10 ** 10) for k in ("A", "B", "C", "D", "E", "Z")}
assert len(set(STEAM.values())) == len(STEAM)
NAME = {"A": "Alpha", "B": "Bravo", "C": "Charlie", "D": "Delta", "E": "Echo", "Z": "Zulu"}
PID = {k: str(uuid.uuid4()) for k in STEAM}
ID = {k: str(uuid.uuid4()) for k in (
    "RS1", "R1", "R2", "R3",                  # ranked 1v1 series A-B
    "S1", "K1", "K2", "K3", "KC", "KL",       # casual 1v1: session S1, a third game, A-C, a later sitting
    "TS1", "TM1", "TM2",                      # 2v2 series (A, C) v (B, D)
    "OS1", "OM1", "OM2",                      # 1v2 series: A solo v B + C
    "L1", "L2", "F1", "F2", "F3", "F4", "F5", "F6", "F7")}   # FFA lobbies and games


def _minutes(m):
    return T0 + timedelta(minutes=m)


def _v1_timeline(rounds, step=6.0):
    """[(winner 'a'|'b', loser_scored_first bool), ...] -> (point_timeline,
    point_times, points a, points b): the recorder's cumulative
    `rounds*2 + points` per event (GameStateWatcher.cs), a point at every
    `step` seconds."""
    ra = rb = pa = pb = 0
    tl, times, t = [], [], 0.0
    won = {"a": 0, "b": 0}

    def event(side):
        nonlocal ra, rb, pa, pb, t
        t += step
        won[side] += 1
        if side == "a":
            pa += 1
            if pa == 2:
                ra, pa, pb = ra + 1, 0, 0
        else:
            pb += 1
            if pb == 2:
                rb, pa, pb = rb + 1, 0, 0
        tl.append("%d:%d" % (ra * 2 + pa, rb * 2 + pb))
        times.append("%g" % t)

    for winner, loser_first in rounds:
        loser = "b" if winner == "a" else "a"
        if loser_first:
            event(loser)
        event(winner)
        event(winner)
    return ",".join(tl), ",".join(times), won["a"], won["b"]


# A beats B 5-3, B beats A 5-2, A beats B 5-4 (the ranked series); two casual games.
V1_GAMES = {
    "R1": ("A", "B", 0, [("a", False), ("b", True), ("a", True), ("a", False), ("b", False),
                         ("b", True), ("a", False), ("a", True)], "RS1", None, True),
    "R2": ("B", "A", 12, [("a", False), ("a", True), ("b", False), ("a", False), ("a", True),
                          ("b", True), ("a", False)], "RS1", None, True),
    "R3": ("A", "B", 24, [("b", False), ("a", True), ("b", False), ("a", False), ("b", True),
                          ("a", False), ("b", False), ("a", True), ("a", False)], "RS1", None, True),
    "K1": ("A", "B", 40, [("a", False)] * 5, None, "S1", False),
    "K2": ("B", "A", 50, [("b", False)] * 3 + [("a", False)] * 5, None, "S1", False),
    "K3": ("A", "B", 60, [("a", True)] * 5, None, None, False),
    "KC": ("A", "C", 45, [("a", False)] * 5, None, "S1", False),    # a different pair, same uuid
    "KL": ("A", "B", 60 * 7, [("a", False)] * 5, None, None, False),  # A's NEXT sitting
}

# FFA: lobby L1 (score target 3, recorded settings) hosts F1, F2, F3 inside A's
# sitting; C plays F1 only (an absent row in F2), D joins at F2, E at F3. F4
# is L1 again in A's next sitting, F5 another lobby, F6 an L1 game A sat out
# after the sitting's last game, F7 one A sat out INSIDE the sitting's span -
# only the per-game participant predicate keeps F7 out, never the span.
FFA_GAMES = {
    "F1": ("L1", 100, "0,0R,1,1R,0,2,0R,0,0R",
           [("A", 0, 1, 3), ("B", 1, 2, 1), ("C", 2, 3, 0)], []),
    "F2": ("L1", 110, "1,1R,0,0R,1,1R,3,1,1R",
           [("B", 1, 1, 3), ("A", 0, 2, 1), ("D", 3, 3, 0)], ["C"]),
    "F3": ("L1", 120, "4,0,0R,1,4,1R,0,0R,0,1,0R",
           [("A", 0, 1, 3), ("B", 1, 2, 1), ("D", 3, 3, 0), ("E", 4, 4, 0)], []),
    "F4": ("L1", 60 * 7 + 20, "0,0R,0,0R,0,0R", [("A", 0, 1, 3), ("B", 1, 2, 0)], []),
    "F5": ("L2", 115, "0,0R,0,0R,0,0R", [("A", 0, 1, 3), ("Z", 1, 2, 0)], []),
    "F6": ("L1", 130, "1,1R,1,1R,1,1R", [("B", 1, 1, 3), ("D", 3, 2, 0)], ["A"]),
    "F7": ("L1", 116, "1,1R,1,1R,1,1R", [("B", 1, 1, 3), ("D", 3, 2, 0)], ["A"]),
}
# game numbers inside each lobby (ffa_matches.game_number, 1..999, migration 327)
FFA_GAME_NO = {"F1": 1, "F2": 2, "F3": 3, "F6": 4, "F4": 5, "F7": 6, "F5": 1}
FFA_RATING = {"F1": {"A": (1500.0, 1512.0), "B": (1500.0, 1495.0), "C": (1500.0, 1490.0)},
              "F2": {"A": (1512.0, 1508.0), "B": (1495.0, 1507.0), "D": (1500.0, 1491.0)},
              "F3": {"A": (1508.0, 1519.5), "B": (1507.0, 1503.0), "D": (1491.0, 1486.0),
                     "E": (1500.0, 1492.0)}}

# Ask 9 (migration 403) on the real schema. 1v2: OM1 has a telemetry row for the solo A and for duo_a B,
# none for duo_b C; OM2 has none. Every figure differs from the match row's own damage CSVs, so a seat's
# report tells the two sources apart. The point events of the two-sided modes, the 2v2 row's new columns
# and the FFA rows' recorded deaths are seeded beside them.
OVT_TELE = {
    "A": dict(fps_timeline="57,58", ping_timeline="31,33", hit_timeline="6:3,12:7", block_timeline="v2|2:1,5:3",
              damage_dealt_timeline="0,170", bullets_fired=12, bullets_hit=7, blocks_activated=5,
              blocks_successful=3, keys_pressed=66, active_seconds=201.5, damage_dealt=170, kills=2,
              deaths=1, kill_timeline="1,2", death_times="44.5"),
    "B": dict(fps_timeline="49,50", ping_timeline="41,44", hit_timeline="3:1,9:4", block_timeline="v2|1:0,4:2",
              damage_dealt_timeline="0,95", bullets_fired=9, bullets_hit=4, blocks_activated=4,
              blocks_successful=2, keys_pressed=51, active_seconds=188.0, damage_dealt=95, kills=1,
              deaths=2, kill_timeline="0,1", death_times="60,150.5"),
}
OVT_MATCH_DAMAGE = {"solo_damage_timeline": "0,200,380", "duo_a_damage_timeline": "0,120,210",
                    "duo_b_damage_timeline": "0,60,140"}
OVT_POINTS = {"OM1": ("0:1,1:1,2:1", "30,100,200"), "OM2": ("0:1,0:2,1:2", "40,90,180")}
TEAM_POINTS = {"TM1": ("1:0,1:1,2:1", "40,150,260"), "TM2": ("0:1,1:1,2:1", "50,120,250")}
TEAM_TELE_403 = dict(damage_dealt=300, kills=2, deaths=1, kill_timeline="1,2", death_times="88.5")


def _ffa_death_times(slot, placement):
    """A seat's recorded deaths: placement - 1 of them, at seconds no other seat of the game shares."""
    return ",".join("%g" % (30.5 * (i + 1) + slot) for i in range(placement - 1)) or None


# -- the schema ---------------------------------------------------------------

def _migration_files():
    files = [p for p in SQL_DIR.iterdir() if re.match(r"^\d{3}_.*\.sql$", p.name)]
    return sorted(files, key=lambda p: (int(p.name[:3]), p.name))


_BUILD_VERSION = "public; orm 001-tables (held-back fks), 002+, orm rest, fks, one retry pass, errors kept, v6"
LAB_SCHEMA = "public"

_FK_DEFS_SQL = """
    SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c
      JOIN pg_class r ON r.oid = c.conrelid
     WHERE c.contype = 'f' AND r.relname = $1 AND r.relnamespace = to_regnamespace(current_schema())
"""


def _fk_target(fkc):
    return fkc.elements[0].target_fullname.rsplit(".", 1)[0]


def _fk_signature(fkc):
    return "FOREIGN KEY (%s) REFERENCES %s(" % (
        ", ".join(e.parent.name for e in fkc.elements), _fk_target(fkc))

_STRAY_SQL = """
    SELECT DISTINCT table_schema FROM information_schema.tables
     WHERE table_schema NOT IN ('pg_catalog', 'information_schema') AND table_schema <> $1
"""


def _seed_text():
    """This file's text that says what a run puts into the lab: all above the schema's part, then the seed with
    the insert it uses."""
    whole = Path(__file__).read_text(encoding="utf-8")
    return whole[:whole.index("\n# -- the schema -")] + whole[
        whole.index("\nasync def _ins("):whole.index("\n_LAB = {}")]


def _build_hash():
    h = hashlib.sha1(_BUILD_VERSION.encode())
    h.update(_seed_text().encode())
    for p in _migration_files():
        h.update(p.name.encode())
        h.update(p.read_bytes())
    h.update(Path(models.__file__).read_bytes())
    return h.hexdigest()[:12]


def _tables_001_creates():
    text = _migration_files()[0].read_text(encoding="utf-8")
    return sorted(set(m.group(1).lower() for m in re.finditer(
        r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_][A-Za-z0-9_]*)", text, re.I)))


async def _ensure_schema():
    """The kept lab for this migration set, rebuilt when its mark is absent
    (never built, or an interrupted build) or names another hash. Returns
    (schema, {file: error} for the files that did not apply)."""
    schema, build = LAB_SCHEMA, _build_hash()
    conn = await asyncpg.connect(PLAIN_DSN)
    try:
        stray = sorted(r[0] for r in await conn.fetch(_STRAY_SQL, schema))
        assert not stray, (
            "the report lab needs a database of its own: schema(s) %s hold tables, and "
            "migrations that post-check information_schema fail beside a second copy of "
            "their table - drop those schemas' tables first" % stray)
        if await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", schema + ".sr_lab_ready"):
            rows = await conn.fetch('SELECT build, name, error FROM "%s".sr_lab_ready' % schema)
            if rows and all(r["build"] == build for r in rows):
                return schema, {r["name"]: r["error"] for r in rows if r["name"] is not None}
    finally:
        await conn.close()
    failed = await _build_schema(schema)
    conn = await asyncpg.connect(PLAIN_DSN)
    try:
        # the mark: one row naming no file (the build is complete) plus one
        # row per file that did not apply, every row carrying the build hash
        await conn.execute('CREATE TABLE "%s".sr_lab_ready (build text NOT NULL, name text, error text)' % schema)
        await conn.executemany('INSERT INTO "%s".sr_lab_ready (build, name, error) VALUES ($1, $2, $3)' % schema,
                               [(build, None, None)] + [(build, n, e) for n, e in sorted(failed.items())])
    finally:
        await conn.close()
    return schema, failed


async def _build_schema(schema):
    """The ORM's shape of 001's tables, every migration after 001, the
    ORM's remaining tables, one retry pass. Returns {file name: its error}
    for the files that still fail."""
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool
    files = _migration_files()
    conn = await asyncpg.connect(PLAIN_DSN)
    try:
        await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        await conn.execute('CREATE SCHEMA "%s"' % schema)
    finally:
        await conn.close()
    from sqlalchemy.schema import CreateIndex, CreateTable, FetchedValue
    md = models.Base.metadata
    early_names = set(_tables_001_creates()) & set(md.tables)
    early = [t for t in md.sorted_tables if t.name in early_names]
    held_back = []

    def _early_ddl(sc):
        for t in early:
            inline = []
            for fkc in t.foreign_key_constraints:
                (inline if _fk_target(fkc) in early_names else held_back).append(fkc)
            sc.execute(CreateTable(t, include_foreign_key_constraints=inline))
            for ix in t.indexes:
                sc.execute(CreateIndex(ix))
            for c in t.columns:
                if type(c.server_default) is FetchedValue:      # its migration makes it, with the default
                    sc.exec_driver_sql('ALTER TABLE "%s" DROP COLUMN "%s"' % (t.name, c.name))

    async def _orm(fn):
        engine = create_async_engine(ASYNC_DSN, poolclass=NullPool,
                                     connect_args={"server_settings": {"search_path": schema}})
        try:
            async with engine.begin() as c:
                await c.run_sync(fn)
        finally:
            await engine.dispose()

    await _orm(_early_ddl)
    conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": schema})
    try:
        failed = {}
        for path in files[1:]:
            err = await _run_file(conn, path)
            if err is not None:
                failed[path] = err
        await _orm(md.create_all)    # the ORM tables no migration created (checkfirst)
        extra = {}
        for fkc in held_back:
            have = [r[0] for r in await conn.fetch(_FK_DEFS_SQL, fkc.table.name)]
            if any(d.startswith(_fk_signature(fkc)) for d in have):
                continue
            ddl = "ALTER TABLE %s ADD %s" % (fkc.table.name, _fk_signature(fkc)[:-1] + "(%s)" % ", ".join(
                e.column.name if e.column is not None else e.target_fullname.rsplit(".", 1)[1]
                for e in fkc.elements))
            if fkc.ondelete:
                ddl += " ON DELETE " + fkc.ondelete
            try:
                await conn.execute(ddl)
            except Exception as exc:
                extra["orm-fk:%s.%s" % (fkc.table.name, fkc.elements[0].parent.name)] = str(exc).splitlines()[0][:300]
        for path in list(failed):
            err = await _run_file(conn, path)
            if err is None:
                del failed[path]
            else:
                failed[path] = err
        missing = []
        for t in md.sorted_tables:
            got = {r[0] for r in await conn.fetch(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = $1", t.name)}
            missing += ["%s.%s" % (t.name, c.name) for c in t.columns if c.name not in got]
        if missing:
            extra["orm-columns"] = ", ".join(missing)[:300]
        out = {p.name: e for p, e in failed.items()}
        out.update(extra)
        return out
    finally:
        await conn.close()


async def _run_file(conn, path):
    """None when the file applied, else the first line of its error."""
    try:
        await conn.execute(path.read_text(encoding="utf-8"))
        return None
    except Exception as exc:
        try:
            await conn.execute("ROLLBACK")
        except Exception:
            pass
        return ("%s: %s" % (type(exc).__name__, exc)).splitlines()[0][:300]


_REQUIRED_COLS = """
    SELECT c.column_name, c.data_type, c.udt_name, c.character_maximum_length
      FROM information_schema.columns c
     WHERE c.table_schema = current_schema() AND c.table_name = $1
       AND c.is_nullable = 'NO' AND c.column_default IS NULL
       AND c.is_identity = 'NO' AND c.is_generated = 'NEVER'
"""


async def _ins(conn, table, **vals):
    """INSERT one row; every NOT NULL column without a SQL default that the
    seed does not name gets the ORM's scalar default when the model declares
    one (what an ORM insert sends), else a filler of its type (unique text,
    zero, false, T0)."""
    orm = models.Base.metadata.tables.get(table)
    for r in await conn.fetch(_REQUIRED_COLS, table):
        col = r["column_name"]
        if col in vals:
            continue
        ocol = orm.columns.get(col) if orm is not None else None
        odef = getattr(ocol, "default", None)
        if odef is not None and getattr(odef, "is_scalar", False):
            vals[col] = odef.arg
            continue
        dt, udt = r["data_type"], r["udt_name"]
        if dt == "uuid":
            vals[col] = uuid.uuid4()
        elif dt in ("text", "character varying", "character"):
            filler = "f" + uuid.uuid4().hex[:15]
            vals[col] = filler[: r["character_maximum_length"]] if r["character_maximum_length"] else filler
        elif dt in ("integer", "smallint", "bigint", "numeric", "real", "double precision"):
            vals[col] = 0
        elif dt == "boolean":
            vals[col] = False
        elif dt.startswith("timestamp"):
            vals[col] = T0
        elif dt == "date":
            vals[col] = T0.date()
        elif dt in ("json", "jsonb"):
            vals[col] = "{}"
        elif dt == "ARRAY":
            vals[col] = []
        else:
            raise AssertionError("no filler for %s.%s (%s/%s)" % (table, col, dt, udt))
    cols = list(vals)
    types = {r["column_name"]: r["data_type"] for r in await conn.fetch(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = $1", table)}
    missing = [c for c in cols if c not in types]
    assert not missing, "%s has no column(s) %s" % (table, missing)
    args = []
    for c in cols:
        v = vals[c]
        if types[c] == "uuid" and isinstance(v, str):
            v = uuid.UUID(v)
        elif types[c] == "ARRAY" and isinstance(v, list):
            v = [uuid.UUID(x) if isinstance(x, str) and len(x) == 36 else x for x in v]
        args.append(v)
    sql = 'INSERT INTO "%s" (%s) VALUES (%s)' % (
        table, ", ".join('"%s"' % c for c in cols), ", ".join("$%d" % (i + 1) for i in range(len(cols))))
    await conn.execute(sql, *args)


async def _seed(schema):
    """The world, whole or not at all, and once in a run: a file that takes
    this file's lab as its own (test_seen_play_pg.py) asks for it a second
    time, with the same ids, in whichever order the two files run."""
    conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": schema})
    try:
        if await conn.fetchval("SELECT count(*) FROM players WHERE id = ANY($1::uuid[])",
                               [uuid.UUID(p) for p in PID.values()]):
            return
        whole = conn.transaction()
        await whole.start()
        for k in STEAM:
            await _ins(conn, "players", id=PID[k], steam_id=STEAM[k], display_name=NAME[k])
        # ranked 1v1 series A-B (player order B, A: the series row's own order)
        await _ins(conn, "ranked_series", id=ID["RS1"], player1_id=PID["B"], player2_id=PID["A"],
                   status="completed", completed_at=_minutes(36), created_at=_minutes(0),
                   p1_rating_change=-11.5, p2_rating_change=11.5)
        await _ins(conn, "rating_history", player_id=PID["A"], rating=1611.5,
                   series_id=ID["RS1"], period_end=_minutes(36))
        await _ins(conn, "rating_history", player_id=PID["B"], rating=1488.5,
                   series_id=ID["RS1"], period_end=_minutes(36))
        for key, (p1, p2, minute, rounds, series, session, ranked) in V1_GAMES.items():
            tl, times, pa, pb = _v1_timeline(rounds)
            ra = sum(1 for w, _ in rounds if w == "a")
            rb = len(rounds) - ra
            dur = int(float(times.split(",")[-1])) + 4
            start = _minutes(minute)
            await _ins(conn, "matches", id=ID[key], is_ranked=ranked,
                       series_id=ID[series] if series else None,
                       session_uuid=ID[session] if session else None,
                       started_at=start, ended_at=start + timedelta(seconds=dur), created_at=start,
                       duration_seconds=dur, player1_id=PID[p1], player2_id=PID[p2],
                       winner_id=PID[p1] if ra > rb else PID[p2],
                       p1_rounds_won=ra, p2_rounds_won=rb, p1_points_total=pa, p2_points_total=pb,
                       point_timeline=tl, point_times=times,
                       p1_damage_timeline="0,150,300,420", p2_damage_timeline="0,90,200,260",
                       p1_hit_timeline="10:4,20:9,30:15", p2_hit_timeline="12:3,24:8,36:10",
                       p1_block_timeline="2:1,4:3,6:4", p2_block_timeline="1:0,2:1,3:1",
                       p1_bullets_fired=30, p1_bullets_hit=15, p1_blocks_activated=6,
                       p1_blocks_successful=4, p1_damage_dealt=420, p1_deaths=rb * 2,
                       p2_bullets_fired=36, p2_bullets_hit=10, p2_blocks_activated=3,
                       p2_blocks_successful=1, p2_damage_dealt=260, p2_deaths=ra * 2,
                       p1_xp_gained=40 + ra, p2_xp_gained=30 + rb)
            await _ins(conn, "gold_transactions", player_id=PID[p1], amount=2, reason="xp",
                       reference_id=ID[key], created_at=start)
        await _ins(conn, "match_cards", match_id=ID["R1"], player_id=PID["A"], card_name="BombsAway",
                   pick_order=1, round_number=1)
        await _ins(conn, "match_cards", match_id=ID["R1"], player_id=PID["B"], card_name="Leach",
                   pick_order=1, round_number=1)
        await _ins(conn, "gold_transactions", player_id=PID["A"], amount=25, reason="series_win",
                   reference_id=ID["RS1"], created_at=_minutes(36))
        await _ins(conn, "gold_transactions", player_id=PID["B"], amount=5, reason="series_loss",
                   reference_id=ID["RS1"], created_at=_minutes(36))

        # 2v2 series: (A, C) v (B, D)
        await _ins(conn, "team_series", id=ID["TS1"], t1a_id=PID["A"], t1b_id=PID["C"],
                   t2a_id=PID["B"], t2b_id=PID["D"], status="completed", completed_at=_minutes(80),
                   created_at=_minutes(66), t1a_rating_change=9.0, t1b_rating_change=9.0,
                   t2a_rating_change=-9.0, t2b_rating_change=-9.0,
                   t1a_xp_earned=120, t1b_xp_earned=110, t2a_xp_earned=90, t2b_xp_earned=95)
        for key, minute, r1, r2 in (("TM1", 66, 5, 3), ("TM2", 73, 5, 2)):
            start = _minutes(minute)
            await _ins(conn, "team_matches", id=ID[key], series_id=ID["TS1"], started_at=start,
                       ended_at=start + timedelta(seconds=300), duration_seconds=300,
                       t1a_id=PID["A"], t1b_id=PID["C"], t2a_id=PID["B"], t2b_id=PID["D"],
                       t1_rounds_won=r1, t2_rounds_won=r2, t1_points_total=r1 * 2,
                       t2_points_total=r2 * 2, winner_team=1,
                       point_timeline=TEAM_POINTS[key][0], point_times=TEAM_POINTS[key][1])
            await _ins(conn, "team_match_telemetry", match_id=ID[key], player_id=PID["A"],
                       fps_timeline="60,61", hit_timeline="5:2,10:6", damage_dealt_timeline="0,300",
                       bullets_fired=10, bullets_hit=6, keys_pressed=80, active_seconds=200.0,
                       **TEAM_TELE_403)
            await _ins(conn, "gold_transactions", player_id=PID["A"], amount=1, reason="team_xp",
                       reference_id=ID[key], created_at=start)

        # 1v2 series: A solo v B + C
        await _ins(conn, "ovt_series", id=ID["OS1"], solo_id=PID["A"], duo_a_id=PID["B"],
                   duo_b_id=PID["C"], status="completed", completed_at=_minutes(95),
                   created_at=_minutes(82), solo_rating_change=6.0, duo_a_rating_change=-3.0,
                   duo_b_rating_change=-3.0, solo_gold_earned=3, duo_a_gold_earned=1,
                   duo_b_gold_earned=1, solo_xp_earned=70, duo_a_xp_earned=50, duo_b_xp_earned=55)
        for key, minute, rs, rd in (("OM1", 82, 5, 4), ("OM2", 88, 3, 5)):
            start = _minutes(minute)
            await _ins(conn, "ovt_matches", id=ID[key], series_id=ID["OS1"], solo_id=PID["A"],
                       duo_a_id=PID["B"], duo_b_id=PID["C"], solo_rounds_won=rs, duo_rounds_won=rd,
                       solo_points_total=rs * 2, duo_points_total=rd * 2,
                       winner_side=1 if rs > rd else 2, duration_seconds=240, started_at=start,
                       ended_at=start + timedelta(seconds=240), created_at=start,
                       point_timeline=OVT_POINTS[key][0], point_times=OVT_POINTS[key][1],
                       **OVT_MATCH_DAMAGE)
        for who in ("A", "B"):     # OM1's two telemetry rows; none for C, none in OM2
            await _ins(conn, "ovt_match_telemetry", match_id=ID["OM1"], player_id=PID[who], **OVT_TELE[who])

        # FFA lobbies and games
        for lob, target in (("L1", 3), ("L2", 3)):
            await _ins(conn, "ffa_lobbies", id=ID[lob], status="completed",
                       member_ids=[PID[k] for k in ("A", "B", "C", "D", "E")],
                       score_target=target, card_cap=5, initial_picks=1, card_candidates=5,
                       same_card_rule=False, sudden_death=False, settings_known=True,
                       created_at=_minutes(99))
        for key, (lob, minute, timeline, rows, absent) in FFA_GAMES.items():
            start = _minutes(minute)
            await _ins(conn, "ffa_matches", id=ID[key], lobby_id=ID[lob], player_count=len(rows),
                       game_number=FFA_GAME_NO[key],
                       winner_id=PID[[r for r in rows if r[2] == 1][0][0]], duration_seconds=200,
                       started_at=start, ended_at=start + timedelta(seconds=200), created_at=start,
                       timeline=timeline)
            for who, slot, placement, rounds in rows:
                rb_ra = FFA_RATING.get(key, {}).get(who)
                await _ins(conn, "ffa_match_players", match_id=ID[key], player_id=PID[who],
                           slot=slot, placement=placement, rounds_won=rounds, points_total=rounds * 2,
                           rating_before=rb_ra[0] if rb_ra else None,
                           rating_after=rb_ra[1] if rb_ra else None,
                           rating_change=(rb_ra[1] - rb_ra[0]) if rb_ra else None,
                           xp_gained=20 + rounds, gold_gained=3 if placement == 1 else 1,
                           absent=False, kills=rounds, damage_dealt=100 * (rounds + 1),
                           kill_timeline="0,%d" % rounds, deaths=placement - 1,
                           death_times=_ffa_death_times(slot, placement))
                await _ins(conn, "ffa_match_cards", match_id=ID[key], player_id=PID[who],
                           card_name="Card%s%d" % (who, slot), pick_order=1, round_number=1,
                           rolled=False)
                await _ins(conn, "gold_transactions", player_id=PID[who],
                           amount=3 if placement == 1 else 1,
                           reason="ffa_placement" if placement == 1 else "ffa_xp",
                           reference_id=ID[key], created_at=start)
            for who in absent:
                await _ins(conn, "ffa_match_players", match_id=ID[key], player_id=PID[who],
                           slot=9, placement=9, rounds_won=0, points_total=0, absent=True)
        await whole.commit()
    finally:
        await conn.close()


_LAB = {}


@pytest.fixture(scope="module", autouse=True)
def lab():
    if not _RAW_DSN or asyncpg is None:
        yield None
        return

    async def _up():
        schema, failed = await _ensure_schema()
        await _seed(schema)
        return schema, failed

    _LAB["schema"], _LAB["failed"] = asyncio.run(_up())
    yield _LAB


@pytest.fixture(autouse=True)
def session_ok(monkeypatch):
    async def _ok(request, steam_id, db):
        return steam_id in STEAM.values()
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)


_DUMP_SEQ = itertools.count()


def _report(who, **sel):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    async def _go():
        engine = create_async_engine(ASYNC_DSN, poolclass=NullPool,
                                     connect_args={"server_settings": {"search_path": _LAB["schema"]}})
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                return await main.get_set_report(request=None, steam_id=STEAM.get(who, who), db=db, **sel)
        finally:
            await engine.dispose()
    env = asyncio.run(_go())
    dump = os.environ.get("SESSION_REPORT_ENVELOPE_DUMP", "")
    if dump:
        test = os.environ.get("PYTEST_CURRENT_TEST", "unnamed").split("::")[-1].split(" ")[0]
        name = "%03d_%s__%s.json" % (next(_DUMP_SEQ), test, "_".join(sorted(sel)))
        with open(os.path.join(dump, name), "w", encoding="utf-8", newline="") as fh:
            fh.write(json.dumps(env, separators=(",", ":"), ensure_ascii=False, default=str))
    return env


def _refused(who, **sel):
    with pytest.raises(HTTPException) as ei:
        _report(who, **sel)
    return ei.value.status_code, ei.value.detail


def _games(env):
    return [g["match_id"] for g in env["games"]]


def _ids(*keys):
    return [ID[k] for k in keys]


# -- the tests ----------------------------------------------------------------

def test_another_seed_is_another_lab(monkeypatch):
    """Rows an earlier form of the seed left behind are never read by this one."""
    seed = _seed_text()
    for piece in ("\nV1_GAMES = {", "\nasync def _ins(", "\nasync def _seed(", "await whole.commit()"):
        assert piece in seed, piece
    assert "\ndef test_" not in seed
    before = _build_hash()
    assert _build_hash() == before
    monkeypatch.setitem(globals(), "_seed_text", lambda: seed + "# another row\n")
    assert _build_hash() != before, "the lab of another seed was taken for this one's"


def test_the_schema_replay_is_named(lab):
    """Not an assertion about the report: the files the replay could not apply
    to an empty world, printed so a reader of the log sees the schema's
    provenance. The report's own tables are asserted present."""
    print("schema replay: %d file(s) did not apply to an empty world:" % len(_LAB["failed"]))
    for name in sorted(_LAB["failed"]):
        print("  %s -- %s" % (name, _LAB["failed"][name]))
    orm = set(models.Base.metadata.tables)
    made_by_001 = _tables_001_creates()
    assert made_by_001, "the 001 table census found nothing: the census is broken"
    assert set(made_by_001) <= orm, (
        "001_schema.sql creates a table the ORM does not define - the replay builds 001's "
        "tables from the ORM's shape: %s" % sorted(set(made_by_001) - orm))
    for f in ("120_1v2_schema.sql", "142_team_match_telemetry.sql", "154_ffa_schema.sql",
              "156_ffa_recent_panel.sql", "167_ffa_damage_kill_telemetry.sql",
              "176_ffa_lobby_config.sql", "216_end_stats_and_mode_podium_titles.sql",
              "298_matches_session_uuid.sql", "299_rating_history_series_id.sql",
              "306_room_rules.sql", "403_report_mode_parity.sql"):
        assert (SQL_DIR / f).exists(), "a migration the report depends on was renamed: " + f
        assert f not in _LAB["failed"], "a migration the report depends on did not apply: " + f


def test_series_selector(lab):
    env = _report("A", series=ID["RS1"])
    assert env["kind"] == "ranked" and _games(env) == _ids("R1", "R2", "R3")
    assert [p["id"] for p in env["players"]] == [STEAM["B"], STEAM["A"]]
    assert env["set_summary"]["rating"][STEAM["A"]] == {"before": 1600.0, "after": 1611.5, "delta": 11.5}
    assert env["set_summary"]["gold"] == {STEAM["A"]: 25, STEAM["B"]: 5}
    g1 = env["games"][0]
    assert g1["scores"] == {STEAM["A"]: 5, STEAM["B"]: 3}
    assert [p["card"] for p in g1["picks"]] == ["BombsAway", "Leach"]


def test_match_selector(lab):
    env = _report("A", match=ID["R2"])
    assert _games(env) == _ids("R2") and env["kind"] == "ranked"
    env = _report("A", match=ID["F2"])
    assert _games(env) == _ids("F2") and env["kind"] == "ffa"
    assert _refused("A", match=ID["F6"]) == (404, "not_found"), "a game A sat out"


def test_session_selector(lab):
    env = _report("A", session=ID["S1"])
    assert env["kind"] == "casual" and _games(env) == _ids("K1", "K2")
    assert env["games_omitted"] == 1, "the A-C game under the same uuid is left out and counted"


def test_sitting_on_a_1v1_game(lab):
    env = _report("A", sitting=ID["K2"])
    assert _games(env) == _ids("R1", "R2", "R3", "K1", "K2", "K3"), \
        "the pair's games inside A's sitting: not A-C, not the next sitting"
    assert env["kind"] == "casual"
    assert _games(_report("A", sitting=ID["KL"])) == _ids("KL"), "the next sitting is its own set"


def test_sitting_on_a_2v2_game_is_its_series(lab):
    env = _report("A", sitting=ID["TM2"])
    assert env["kind"] == "team" and _games(env) == _ids("TM1", "TM2")
    assert env == _report("A", series=ID["TS1"])
    assert env["set_summary"]["rating"][STEAM["C"]] == {"before": None, "after": None, "delta": 9.0}
    assert _refused("E", sitting=ID["TM1"]) == (404, "not_found")


def test_sitting_on_a_1v2_game_is_its_series(lab):
    env = _report("B", sitting=ID["OM1"])
    assert env["kind"] == "ovt" and _games(env) == _ids("OM1", "OM2")
    assert env == _report("B", series=ID["OS1"])
    assert {p["id"]: p["team"] for p in env["players"]} == {STEAM["A"]: 1, STEAM["B"]: 2, STEAM["C"]: 2}


def test_lobby_selector_is_every_game_of_the_lobby_sitting(lab):
    env = _report("A", lobby=ID["F2"])
    assert env["kind"] == "ffa"
    assert _games(env) == _ids("F1", "F2", "F3"), \
        "L1's games in A's sitting: not F4 (next sitting), F5 (other lobby), F6/F7 (A sat out)"
    assert env["games_omitted"] == 0 and env["truncated"] is False
    # the union roster: the newest game's players in placement order, then the
    # older games' newcomers
    assert [p["id"] for p in env["players"]] == [STEAM[k] for k in ("A", "B", "D", "E", "C")]
    by = {g["match_id"]: g for g in env["games"]}
    assert set(by[ID["F1"]]["scores"]) == {STEAM[k] for k in ("A", "B", "C")}
    assert set(by[ID["F2"]]["scores"]) == {STEAM[k] for k in ("A", "B", "D")}, \
        "C was absent from F2: no key, never a zero"
    assert set(by[ID["F3"]]["scores"]) == {STEAM[k] for k in ("A", "B", "D", "E")}
    assert by[ID["F1"]]["settings"]["score_target"] == 3
    assert sorted(p["card"] for p in by[ID["F3"]]["picks"]) == ["CardA0", "CardB1", "CardD3", "CardE4"]
    rating = env["set_summary"]["rating"]
    assert rating[STEAM["A"]] == {"before": 1500.0, "after": 1519.5, "delta": 19.5}
    assert rating[STEAM["C"]] == {"before": 1500.0, "after": 1490.0, "delta": -10.0}
    assert env["set_summary"]["gold"][STEAM["A"]] == 3 + 1 + 3
    # every game of the set anchors the same set; `sitting` on an FFA game is it
    assert env == _report("A", lobby=ID["F1"]) == _report("A", lobby=ID["F3"])
    assert env == _report("A", sitting=ID["F2"])


def test_lobby_selector_refusals_and_edges(lab):
    assert _games(_report("A", lobby=ID["F4"])) == _ids("F4"), "the next sitting's lobby game alone"
    assert _games(_report("C", lobby=ID["F1"])) == _ids("F1"), "C played F1 only"
    assert _refused("C", lobby=ID["F2"]) == (404, "not_found"), "C's absent row is not a game C played"
    assert _refused("A", lobby=ID["F6"]) == (404, "not_found")
    assert _refused("A", lobby=ID["F7"]) == (404, "not_found"), "sat out inside A's sitting"
    assert _refused("A", sitting=ID["F7"]) == (404, "not_found")
    assert _refused("Z", lobby=ID["F2"]) == (404, "not_found")
    assert _refused("A", lobby=str(uuid.uuid4())) == (404, "not_found")

def test_each_game_and_the_set_carry_what_was_earned(lab):
    """Board row 30d on the real schema: each game's own ledger gold and XP
    record, and the set totals, per mode."""
    env = _report("A", series=ID["RS1"])
    ss = env["set_summary"]
    exp_gold, exp_xp = {STEAM["A"]: 25, STEAM["B"]: 5}, {}
    for g in env["games"]:
        key = next(k for k in V1_GAMES if ID[k] == g["match_id"])
        p1, p2, _minute, rounds = V1_GAMES[key][:4]
        ra = sum(1 for w, _ in rounds if w == "a")
        rb = len(rounds) - ra
        assert g["gold"] == {STEAM[p1]: 2}, key
        assert g["xp"] == {STEAM[p1]: 40 + ra, STEAM[p2]: 30 + rb}, key
        exp_gold[STEAM[p1]] += 2
        for who, v in ((p1, 40 + ra), (p2, 30 + rb)):
            exp_xp[STEAM[who]] = exp_xp.get(STEAM[who], 0) + v
    assert ss["gold"] == {STEAM["A"]: 25, STEAM["B"]: 5}, "the award alone"
    assert ss["gold_total"] == exp_gold and ss["xp_total"] == exp_xp

    env = _report("A", series=ID["TS1"])
    assert [g["gold"] for g in env["games"]] == [{STEAM["A"]: 1}, {STEAM["A"]: 1}]
    assert all(g["xp"] == {} for g in env["games"]), "2v2 keeps no per-game XP record"
    assert env["set_summary"]["xp_total"] == {STEAM["A"]: 120, STEAM["C"]: 110,
                                               STEAM["B"]: 90, STEAM["D"]: 95}

    env = _report("A", series=ID["OS1"])
    assert env["set_summary"]["gold_total"] == {STEAM["A"]: 3, STEAM["B"]: 1, STEAM["C"]: 1}
    assert env["set_summary"]["xp_total"] == {STEAM["A"]: 70, STEAM["B"]: 50, STEAM["C"]: 55}

    env = _report("A", lobby=ID["F2"])
    tot_g, tot_x = {}, {}
    for g in env["games"]:
        key = next(k for k in FFA_GAMES if ID[k] == g["match_id"])
        rows = FFA_GAMES[key][3]
        want_g = {STEAM[w]: (3 if pl == 1 else 1) for w, _s, pl, _r in rows}
        want_x = {STEAM[w]: 20 + r for w, _s, _pl, r in rows}
        assert g["gold"] == want_g and g["xp"] == want_x, key
        for d, src in ((tot_g, want_g), (tot_x, want_x)):
            for k, v in src.items():
                d[k] = d.get(k, 0) + v
    assert env["set_summary"]["gold_total"] == env["set_summary"]["gold"] == tot_g
    assert env["set_summary"]["xp_total"] == tot_x


def _ovt_telemetry_failures(env):
    """Ask 9 (migration 403): what the 1v2 seats' telemetry rows put in the report of OS1, each figure
    named. OM1 is 240 s: two samples stand at 120 and 240 s, three at 80, 160 and 240 s."""
    A, B, C = STEAM["A"], STEAM["B"], STEAM["C"]
    by = {g["match_id"]: g for g in env["games"]}
    out = []

    def want(got, exp, what):
        if got != exp:
            out.append("%s: %r, want %r" % (what, got, exp))

    g = by[ID["OM1"]]
    tele = {A: {"fps": [[120.0, 57], [240.0, 58]], "ping": [[120.0, 31], [240.0, 33]],
                "shots": [[120.0, 6], [240.0, 12]], "hits": [[120.0, 3], [240.0, 7]],
                "blocks": [[120.0, 2], [240.0, 5]], "blocks_ok": [[120.0, 1], [240.0, 3]],
                "damage": [[120.0, 0], [240.0, 170]], "kills": [[120.0, 1], [240.0, 2]]},
            B: {"fps": [[120.0, 49], [240.0, 50]], "ping": [[120.0, 41], [240.0, 44]],
                "shots": [[120.0, 3], [240.0, 9]], "hits": [[120.0, 1], [240.0, 4]],
                "blocks": [[120.0, 1], [240.0, 4]], "blocks_ok": [[120.0, 0], [240.0, 2]],
                "damage": [[120.0, 0], [240.0, 95]], "kills": [[120.0, 0], [240.0, 1]]}}
    for sid, streams in tele.items():
        for name, exp in streams.items():
            want(g["timelines"].get(sid, {}).get(name), exp, "OM1 %s timeline %s" % (sid, name))
    want(g["totals"].get(A), {"shots": 12, "hits": 7, "blocks": 5, "blocks_ok": 3, "keys": 66,
                              "active_s": 201.5, "damage": 170, "kills": 2, "deaths": 1}, "OM1 A totals")
    want(g["totals"].get(B), {"shots": 9, "hits": 4, "blocks": 4, "blocks_ok": 2, "keys": 51,
                              "active_s": 188.0, "damage": 95, "kills": 1, "deaths": 2}, "OM1 B totals")
    want(C in g["totals"], False, "OM1 C has no telemetry row and no counters")
    want(g["timelines"].get(C, {}).get("damage"), [[80.0, 0], [160.0, 60], [240.0, 140]],
         "OM1 C keeps the match row's damage CSV")
    want(sorted(g["timelines"].get(C, {})), ["damage", "score"], "OM1 C carries no telemetry stream")
    want(g["deaths"], [{"t": 44.5, "id": A}, {"t": 60.0, "id": B}, {"t": 150.5, "id": B}], "OM1 deaths")
    want(g["timelines"].get(A, {}).get("score"), [[30.0, 0], [100.0, 1], [200.0, 2]], "OM1 solo score")
    for sid in (B, C):
        want(g["timelines"].get(sid, {}).get("score"), [[30.0, 1], [100.0, 1], [200.0, 1]],
             "OM1 duo score %s" % sid)
    g = by[ID["OM2"]]
    want(g["totals"], {}, "OM2 has no telemetry row")
    for sid, exp in ((A, [[80.0, 0], [160.0, 200], [240.0, 380]]), (B, [[80.0, 0], [160.0, 120], [240.0, 210]]),
                     (C, [[80.0, 0], [160.0, 60], [240.0, 140]])):
        want(g["timelines"].get(sid, {}).get("damage"), exp, "OM2 %s keeps the match row's damage CSV" % sid)
        want(sorted(g["timelines"].get(sid, {})), ["damage", "score"], "OM2 %s carries no telemetry stream" % sid)
    want(g["deaths"], [], "OM2 deaths")
    want(g["timelines"].get(A, {}).get("score"), [[40.0, 0], [90.0, 0], [180.0, 1]], "OM2 solo score")
    return out


def test_a_1v2_seat_carries_its_telemetry_row_and_a_seat_without_one_the_match_row(lab, monkeypatch):
    """Ask 9 (migration 403): the 1v2 loader's telemetry read (main._REPORT_OVT_TELE_SQL) on PostgreSQL.
    The mutant makes that statement return no row: the report must then fail at a telemetry-borne figure;
    without it, every figure holds."""
    assert _ovt_telemetry_failures(_report("A", series=ID["OS1"])) == []
    sql = main._REPORT_OVT_TELE_SQL
    assert sql.count("WHERE ot.match_id") == 1, sql
    monkeypatch.setattr(main, "_REPORT_OVT_TELE_SQL", sql.replace("WHERE ot.match_id", "WHERE FALSE AND ot.match_id"))
    failed = _ovt_telemetry_failures(_report("A", series=ID["OS1"]))
    assert any(f.startswith("OM1 A totals") for f in failed), failed
    assert any(f.startswith("OM1 %s timeline fps" % STEAM["B"]) for f in failed), failed


def test_the_2v2_and_ffa_rows_carry_their_403_columns_into_the_report(lab):
    """Migration 403's other columns the report reads, by class: team_match_telemetry's damage_dealt,
    kills, deaths, kill_timeline and death_times; team_matches' and ovt_matches' point events (the
    1v2 half in _ovt_telemetry_failures); ffa_match_players' deaths and death_times."""
    A, B, C, D = (STEAM[k] for k in "ABCD")
    env = _report("A", series=ID["TS1"])
    g = {x["match_id"]: x for x in env["games"]}[ID["TM1"]]
    assert g["totals"][A] == {"shots": 10, "hits": 6, "keys": 80, "active_s": 200.0,
                              "damage": 300, "kills": 2, "deaths": 1}, g["totals"]
    assert g["timelines"][A]["kills"] == [[150.0, 1], [300.0, 2]], g["timelines"][A]
    assert g["deaths"] == [{"t": 88.5, "id": A}], g["deaths"]
    for sid in (A, C):
        assert g["timelines"][sid]["score"] == [[40.0, 1], [150.0, 1], [260.0, 2]], (sid, g["timelines"][sid])
    for sid in (B, D):
        assert g["timelines"][sid]["score"] == [[40.0, 0], [150.0, 1], [260.0, 1]], (sid, g["timelines"][sid])
    env = _report("A", lobby=ID["F2"])
    for g in env["games"]:
        key = next(k for k in FFA_GAMES if ID[k] == g["match_id"])
        rows = FFA_GAMES[key][3]
        for who, slot, placement, rounds in rows:
            assert g["totals"][STEAM[who]] == {"damage": 100 * (rounds + 1), "kills": rounds,
                                               "deaths": placement - 1}, (key, who, g["totals"])
        want = sorted(({"t": round(float(t), 1), "id": STEAM[who]}
                       for who, slot, placement, _r in rows
                       for t in (_ffa_death_times(slot, placement) or "").split(",") if t),
                      key=lambda e: e["t"])
        assert g["deaths"] == want, (key, g["deaths"])


async def _game_facts(conn, game_key):
    """(mode, end, source) of a lab game: the mode is the table its row lives
    in; the source is what the server records for a spectate game of that
    mode (the team or 1v2 series, the FFA lobby; '' for a 1v1, as queue and
    code rooms record none)."""
    row = await conn.fetchrow("""
        SELECT '1v1' AS mode, ended_at, '' AS src FROM matches WHERE id = $1
        UNION ALL SELECT '2v2', ended_at, CAST(series_id AS text) FROM team_matches WHERE id = $1
        UNION ALL SELECT '1v2', ended_at, CAST(series_id AS text) FROM ovt_matches WHERE id = $1
        UNION ALL SELECT 'ffa', ended_at, CAST(lobby_id AS text) FROM ffa_matches WHERE id = $1""",
                              uuid.UUID(ID[game_key]))
    assert row is not None and row["ended_at"] is not None, game_key
    return row["mode"], row["ended_at"], row["src"]


async def _watch(game_key, holder, roster_keys, mode=None, source=None, span=None):
    """Round 2 M4: a spectate game around `game_key`'s end (from 5 min before
    it to 1 min after, or `span`) whose roster is `roster_keys`' steam ids, and
    a revoked lease of `holder` on it - what the broadcast seat's grant leaves
    behind. Round 3 M4: the spectate game records the game's TRUE mode and
    source (_game_facts) unless `mode` / `source` name others - the round-2
    fixture wrote every row as 1v1, which hid that the binding compared no
    mode. Round 3 N1: the watch also leaves the seat's watched-grant record
    (spectate_watch_grants, the game's tuple), which is what a master
    validation observing the seat writes and what the reads consult;
    test_a_watched_report_outlives_the_lease_cleanup drives that write
    through the validation route itself."""
    conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": _LAB["schema"]})
    try:
        true_mode, end, true_source = await _game_facts(conn, game_key)
        start, stop = span or (end - timedelta(minutes=5), end + timedelta(minutes=1))
        wid = uuid.uuid4()
        tup = {"mode": mode or true_mode, "source_ref": true_source if source is None else source,
               "roster": ",".join(sorted(STEAM[k] for k in roster_keys))}
        await _ins(conn, "spectate_games", id=wid, room_name="w" + wid.hex[:12],
                   started_at=start, ended_at=stop, **tup)
        await _ins(conn, "spectate_leases", game_id=wid, spectator_steam_id=holder,
                   token_hash=uuid.uuid4().hex, join_expires_at=end, heartbeat_expires_at=end,
                   revoked_at=end + timedelta(minutes=1), bound_actor=3)
        # round 7: the grant carries the generation the row had when observed
        gen = await conn.fetchval("SELECT generation FROM spectate_games WHERE id = $1", wid)
        await _ins(conn, "spectate_watch_grants", game_id=wid, generation=gen, spectator_steam_id=holder,
                   game_started_at=start, **tup)
        return wid
    finally:
        await conn.close()


def test_the_broadcast_account_is_served_the_set_as_its_viewer(lab, monkeypatch):
    """Board row 30g, against the real statements: the broadcast account names
    a player and is served exactly that player's envelope for each kind the
    broadcaster reports (a 1v1 sitting, a 2v2 series, an FFA lobby) - for a
    game it WATCHED (round 2 M4: a lease of that account on a spectate game
    whose roster names the viewer and whose span holds the game's end)."""
    bcast = next(iter(main.SPECTATE_BROADCAST_STEAM_IDS))

    async def _ok(request, steam_id, db):
        return steam_id in STEAM.values() or steam_id == bcast
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)
    for key, roster in (("K2", "AB"), ("TM2", "ABCD"), ("F2", "ABD")):
        asyncio.run(_watch(key, bcast, roster))
    for sel in ({"sitting": ID["K2"]}, {"sitting": ID["TM2"]}, {"sitting": ID["F2"]}):
        assert _report(bcast, viewer=STEAM["A"], **sel) == _report("A", **sel), sel
    assert _refused(bcast, sitting=ID["K2"]) == (404, "not_found"), "no viewer: it played nothing"
    assert _refused(bcast, viewer=STEAM["C"], lobby=ID["F2"]) == (404, "not_found"), "C sat F2 out"
    assert _refused("B", viewer=STEAM["A"], sitting=ID["K2"]) == (403, "broadcast_only")


def test_a_viewer_read_is_bound_to_a_game_the_broadcast_seat_watched(lab, monkeypatch):
    """Round 2 M4 on the real statements: outside a watched game the viewer
    read is the ordinary 404; control: the viewer's own request for the same
    set is served, and a watched game makes the same request succeed."""
    bcast = next(iter(main.SPECTATE_BROADCAST_STEAM_IDS))

    async def _ok(request, steam_id, db):
        return steam_id in STEAM.values() or steam_id == bcast
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)
    # KL is A's next sitting (minute 420): nothing the broadcast seat watched
    assert _refused(bcast, viewer=STEAM["A"], sitting=ID["KL"]) == (404, "not_found")
    assert _games(_report("A", sitting=ID["KL"])), "control: A's own request is served"
    # a spectate game over KL whose lease is ANOTHER account's
    asyncio.run(_watch("KL", STEAM["Z"], "AB"))
    assert _refused(bcast, viewer=STEAM["A"], sitting=ID["KL"]) == (404, "not_found")
    # the broadcast seat's lease on a game whose roster does not name the viewer
    asyncio.run(_watch("KL", bcast, "BZ"))
    assert _refused(bcast, viewer=STEAM["A"], sitting=ID["KL"]) == (404, "not_found")
    # a series key is not a game id
    assert _refused(bcast, viewer=STEAM["A"], series=ID["RS1"]) == (404, "not_found")
    # now the seat watched KL with A in the roster: served, the viewer's own envelope
    asyncio.run(_watch("KL", bcast, "AB"))
    assert _report(bcast, viewer=STEAM["A"], sitting=ID["KL"]) == _report("A", sitting=ID["KL"])


# -- round 3 M4: the watched read is bound to the game the lease watched ---------

@pytest.fixture
def seat(monkeypatch):
    """A broadcast seat of this test's own: a fresh steam id as the only entry
    of SPECTATE_BROADCAST_STEAM_IDS, with a valid session. The lab keeps every
    lease the other tests leave behind, so a refusal asserted for the shared
    broadcast account could be answered by another test's watch; for this
    seat only the watches its own test creates exist."""
    s = "7656119%010d" % random.randrange(10 ** 10)
    assert s not in STEAM.values()
    monkeypatch.setattr(main, "SPECTATE_BROADCAST_STEAM_IDS", {s})

    async def _ok(request, steam_id, db):
        return steam_id in STEAM.values() or steam_id == s
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)
    return s


def _facts(*keys):
    async def _go():
        conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": _LAB["schema"]})
        try:
            return [await _game_facts(conn, k) for k in keys]
        finally:
            await conn.close()
    return asyncio.run(_go())


def _lab_sql(sql, *args):
    async def _go():
        conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": _LAB["schema"]})
        try:
            return await conn.fetchval(sql, *args)
        finally:
            await conn.close()
    return asyncio.run(_go())


def _inside(end, watched_end):
    """True when `end` lies inside the window _watch's default span gives a
    watch of a game ending at `watched_end` (5 min before its start, which is
    5 min before that end, to the route's post slack after its stop)."""
    lo = watched_end - timedelta(minutes=5) - timedelta(seconds=main._REPORT_WATCH_PRE_S)
    hi = watched_end + timedelta(minutes=1) + timedelta(seconds=main._REPORT_WATCH_POST_S)
    return lo <= end <= hi


def test_a_game_of_another_mode_inside_a_watched_1v1_is_refused(lab, seat):
    """Round 3 M4: the seat watched a 1v1 of A and B (recorded mode 1v1, no
    source, roster A B) whose span runs from a minute before the end of A's
    2v2 game TM2 to the end of A's FFA game F2, so both end inside it and both
    name the viewer. Neither is the game the lease watched: both are refused
    with the ordinary 404. Controls: A's own requests are served, and the same
    games watched under their own mode and source are served to the seat as
    A's own envelope."""
    (_m, tm2_end, _s), (_m2, f2_end, _s2) = _facts("TM2", "F2")
    asyncio.run(_watch("K1", seat, "AB", span=(tm2_end - timedelta(minutes=1), f2_end)))
    for sel in ({"sitting": ID["TM2"]}, {"sitting": ID["F2"]}, {"lobby": ID["F2"]}):
        assert _refused(seat, viewer=STEAM["A"], **sel) == (404, "not_found"), sel
        assert _games(_report("A", **sel)), ("control: A's own request is served", sel)
    asyncio.run(_watch("TM2", seat, "ABCD"))
    asyncio.run(_watch("F2", seat, "ABD"))
    for sel in ({"sitting": ID["TM2"]}, {"sitting": ID["F2"]}, {"lobby": ID["F2"]}):
        assert _report(seat, viewer=STEAM["A"], **sel) == _report("A", **sel), sel


def test_a_game_of_another_mode_with_the_same_roster_is_refused(lab, seat):
    """Round 3 M4, the mode comparison on its own: A and B played the FFA game
    F4 as its only two players - exactly the roster of a watched 1v1 of A and
    B (recorded 1v1, no source) whose span holds F4's end, so the exact
    roster comparison alone would accept it. F4 is not a 1v1: refused.
    Controls: F4's played roster is exactly A B; A's own request is served;
    F4 watched under its own mode and lobby is served to the seat."""
    (_m, f4_end, _s), = _facts("F4")
    played = _lab_sql("""
        SELECT string_agg(CAST(p.steam_id AS text), ',' ORDER BY p.steam_id)
          FROM ffa_match_players fp JOIN players p ON p.id = fp.player_id
         WHERE fp.match_id = $1 AND NOT fp.absent""", uuid.UUID(ID["F4"]))
    assert played == ",".join(sorted((STEAM["A"], STEAM["B"]))), "control: F4's roster is the watched roster"
    asyncio.run(_watch("KL", seat, "AB", span=(f4_end - timedelta(minutes=1), f4_end)))
    assert _refused(seat, viewer=STEAM["A"], match=ID["F4"]) == (404, "not_found")
    assert _games(_report("A", match=ID["F4"])), "control: A's own request is served"
    asyncio.run(_watch("F4", seat, "AB"))
    assert _report(seat, viewer=STEAM["A"], match=ID["F4"]) == _report("A", match=ID["F4"])


def test_another_opponent_of_the_viewer_inside_a_watched_1v1_is_refused(lab, seat):
    """Round 3 M4: the seat watched A against B (K1: recorded 1v1, no source,
    roster A B). A's game against C (KC) ends inside that watch's window and
    names the viewer, but its played roster is A C, not the watched A B:
    refused. Controls: the window does hold KC's end (so the refusal is the
    roster), A's own request for KC is served, and the watched game itself is
    served as A's own envelope."""
    (_m, k1_end, _s), (_m2, kc_end, _s2) = _facts("K1", "KC")
    assert _inside(kc_end, k1_end), "control: KC ends inside the K1 watch's window"
    asyncio.run(_watch("K1", seat, "AB"))
    for sel in ({"match": ID["KC"]}, {"sitting": ID["KC"]}):
        assert _refused(seat, viewer=STEAM["A"], **sel) == (404, "not_found"), sel
        assert _games(_report("A", **sel)), ("control: A's own request is served", sel)
    assert _report(seat, viewer=STEAM["A"], match=ID["K1"]) == _report("A", match=ID["K1"])


def test_a_watched_series_or_lobby_binds_only_its_own_games(lab, seat):
    """Round 3 M4: a spectate game that records a source binds that source
    only. A 2v2 watch over TM2 recorded under another series refuses TM2; the
    seat's watch of F2 (lobby L1) refuses A's F5 (lobby L2) although F5 ends
    inside it and names the viewer. Controls: the watch recorded under TM2's
    own series serves TM2, and the F2 watch serves F2."""
    (_m, f2_end, l1), (_m2, f5_end, l2) = _facts("F2", "F5")
    assert l1 != l2 and _inside(f5_end, f2_end), "control: another lobby, inside the window"
    asyncio.run(_watch("TM2", seat, "ABCD", source=str(uuid.uuid4())))
    assert _refused(seat, viewer=STEAM["A"], sitting=ID["TM2"]) == (404, "not_found")
    asyncio.run(_watch("F2", seat, "ABD"))
    assert _refused(seat, viewer=STEAM["A"], match=ID["F5"]) == (404, "not_found")
    assert _games(_report("A", match=ID["F5"])), "control: A's own request is served"
    assert _report(seat, viewer=STEAM["A"], match=ID["F2"]) == _report("A", match=ID["F2"])
    asyncio.run(_watch("TM2", seat, "ABCD"))
    assert _report(seat, viewer=STEAM["A"], sitting=ID["TM2"]) == _report("A", sitting=ID["TM2"])


# -- round 3 N1: the entitlement outlives the lease row ---------------------------

def _lab_call(fn):
    """Run `fn(db)` on a session over the lab schema (the routes commit)."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    async def _go():
        engine = create_async_engine(ASYNC_DSN, poolclass=NullPool,
                                     connect_args={"server_settings": {"search_path": _LAB["schema"]}})
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                return await fn(db)
        finally:
            await engine.dispose()
    return asyncio.run(_go())


class _LiveWatch:
    """A live spectate game of A and B (recorded 1v1, no source) from five
    minutes before `game_key`'s end, and a live, unbound lease of `seat` on
    it; validate(...) is A (a fighter of the room) validating the listed
    spectators through POST /api/v1/spectate/validate, status() the seat's
    GET /api/v1/broadcast/report-status for the game.

    Round 5 MEDIUM 1: a validation carries the participant tuple the master
    observed with its snapshot. validate(observed) sends the tuple of the
    live row at the moment of the call (a master whose snapshot is current);
    validate(observed, seen=w.snapshot()) sends a snapshot taken earlier (a
    delayed request); seen=OLD_SHAPE sends the released clients' shape, with
    no tuple at all. attest(key, roster) is fighter `key`'s participant
    attest of the room, the route that rewrites the live row in place."""

    OLD_SHAPE = object()

    def __init__(self, seat, game_key):
        (_m, self.end, _s), = _facts(game_key)
        self.seat, self.wid, self.room = seat, uuid.uuid4(), "w" + uuid.uuid4().hex[:12]

        async def _setup():
            conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": _LAB["schema"]})
            try:
                await _ins(conn, "spectate_games", id=self.wid, mode="1v1", source_ref="", room_name=self.room,
                           roster=",".join(sorted((STEAM["A"], STEAM["B"]))), protocol_min=1,
                           started_at=self.end - timedelta(minutes=5), ended_at=None)
                now = await conn.fetchval("SELECT clock_timestamp()")
                await _ins(conn, "spectate_leases", game_id=self.wid, spectator_steam_id=seat,
                           token_hash=uuid.uuid4().hex, protocol=main.SPECTATE_PROTOCOL,
                           join_expires_at=now + timedelta(hours=1),
                           heartbeat_expires_at=now + timedelta(hours=1))
            finally:
                await conn.close()
        asyncio.run(_setup())

    def snapshot(self):
        """The tuple A's master holds now (round 6: all four values of
        main._SPECTATE_GRANT_OBSERVED_TUPLE): the live row's mode and roster
        (what the room's fighters last attested) and its game id and source
        (what the server answered the last attest); round 7: and its
        generation (from the same answer)."""
        row = _lab_sql("SELECT json_build_object('game_id', CAST(id AS text), 'generation', generation,"
                       " 'mode', mode, 'source_ref', source_ref, 'roster', roster)::text"
                       " FROM spectate_games WHERE room_name = $1 AND ended_at IS NULL", self.room)
        return json.loads(row)

    def validate(self, observed, seen=None):
        """seen: None sends the current snapshot; a dict sends the current
        snapshot with those values replaced (a full earlier snapshot is a
        delayed request); OLD_SHAPE sends no tuple."""
        tup = {}
        if seen is not self.OLD_SHAPE:
            tup = {"observed_" + k: v for k, v in {**self.snapshot(), **(seen or {})}.items()}
        body = main.SpectateValidateBody(steam_id=STEAM["A"], room_name=self.room,
                                         spectators=[{"actor_number": 3, "steam_id": s} for s in observed],
                                         **tup)
        return _lab_call(lambda db: main.spectate_validate(body, request=None, db=db))

    def attest(self, key, roster):
        body = main.SpectateAttestBody(steam_id=STEAM[key], mode="1v1", room_name=self.room, actor_number=2,
                                       fighter_target=2, phase="battle", roster=roster)
        return _lab_call(lambda db: main.spectate_participant_attest(body, request=None, db=db))

    def bound(self):
        return _lab_sql("SELECT bound_actor FROM spectate_leases WHERE game_id = $1", self.wid)

    def status(self):
        return _lab_call(lambda db: main.broadcast_report_status(request=None, steam_id=self.seat,
                                                                 game_ids=str(self.wid), db=db))

    def grants(self):
        return _lab_sql("SELECT count(*) FROM spectate_watch_grants"
                        " WHERE game_id = $1 AND spectator_steam_id = $2", self.wid, self.seat)


def test_a_watched_report_outlives_the_lease_cleanup(lab, seat):
    """Round 3 N1, through the routes themselves. The seat holds a live lease
    on a live spectate game of A and B around K3. A validates the seat as
    observed - twice - which records the watch once; the seat's lease is then
    revoked and the next validation, which no longer observes the seat,
    deletes the lease row (the ordinary cleanup); the game ends. The report
    of K3 is still served to the seat as A's own envelope, and report-status
    still lists the game. Controls: the cleanup did delete the lease row; the
    repeated validation added no second record; the record survived the
    cleanup."""
    w = _LiveWatch(seat, "K3")
    for _ in range(2):
        assert [r["ok"] for r in w.validate([seat])["results"]] == [True]
    assert w.grants() == 1, "one record per observed tuple"
    # the seat leaves: its lease is revoked, and the next sweep deletes it
    _lab_sql("UPDATE spectate_leases SET revoked_at = clock_timestamp() WHERE game_id = $1 RETURNING 1", w.wid)
    assert w.validate([])["results"] == []
    assert _lab_sql("SELECT count(*) FROM spectate_leases WHERE game_id = $1", w.wid) == 0, \
        "control: the ordinary cleanup deleted the lease row"
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))
    assert w.grants() == 1, "control: the record survived the cleanup"
    assert _report(seat, viewer=STEAM["A"], match=ID["K3"]) == _report("A", match=ID["K3"])
    assert [r["game_id"] for r in w.status()] == [str(w.wid)]


def test_a_lease_the_master_never_observed_is_not_a_watch(lab, seat):
    """Round 3 N1: a live lease of the seat on a live spectate game of A and B
    around K2, which no master validation has observed, entitles nothing:
    the report is refused and report-status omits the game, although the
    lease row exists. Control: once A validates the seat as observed, the
    same read is served as A's own envelope and the status lists the game -
    the record, not the lease row, is what the reads consult."""
    w = _LiveWatch(seat, "K2")
    assert _lab_sql("SELECT count(*) FROM spectate_leases WHERE game_id = $1 AND revoked_at IS NULL",
                    w.wid) == 1, "the lease row exists"
    assert _refused(seat, viewer=STEAM["A"], match=ID["K2"]) == (404, "not_found")
    assert w.status() == []
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True]
    assert w.grants() == 1
    assert _report(seat, viewer=STEAM["A"], match=ID["K2"]) == _report("A", match=ID["K2"])
    assert [r["game_id"] for r in w.status()] == [str(w.wid)]
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


# -- round 4 MEDIUM 1: migration 364 grants no tuple the seat never observed ----

def _apply_364():
    """backend/sql/364_spectate_watch_grants.sql applied to the lab as the
    migrate verb applies it (the whole file, its own transaction); the grant
    table's row count before and after."""
    async def _go():
        conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": _LAB["schema"]})
        try:
            before = await conn.fetchval("SELECT count(*) FROM spectate_watch_grants")
            await conn.execute((SQL_DIR / "364_spectate_watch_grants.sql").read_text(encoding="utf-8"))
            return before, await conn.fetchval("SELECT count(*) FROM spectate_watch_grants")
        finally:
            await conn.close()
    return asyncio.run(_go())


def test_migration_364_grants_no_tuple_the_seat_never_observed(lab, seat):
    """Round 4 MEDIUM 1, the reviewer's falsifier. A pre-364 validation bound
    the seat's lease while the live room was A-B (sourceless 1v1 around K1):
    the binding recorded the actor and no tuple. The room's row is then
    rewritten by an attest to A-C, and 364 runs - twice. It writes no grant
    for that binding: not A-C (never observed), and not A-B either (no row
    records it), and the second run adds nothing. A's game against C (KC),
    which ends inside the room's span, is refused to the seat. Controls: KC
    ends inside the window; A's own request for KC is served; once the
    master validates the seat under A-C (going forward), the grant is that
    observed tuple and the same read is served as A's own envelope."""
    (_m, k1_end, _s), (_m2, kc_end, _s2) = _facts("K1", "KC")
    assert _inside(kc_end, k1_end), "control: KC ends inside the room's window"
    w = _LiveWatch(seat, "K1")
    # the pre-364 binding: bound to actor 3, no grant written
    _lab_sql("UPDATE spectate_leases SET bound_actor = 3 WHERE game_id = $1 RETURNING 1", w.wid)
    assert w.grants() == 0
    ac = ",".join(sorted((STEAM["A"], STEAM["C"])))
    _lab_sql("UPDATE spectate_games SET roster = $2 WHERE id = $1 RETURNING 1", w.wid, ac)
    gen_before = w.snapshot()["generation"]
    first, second = _apply_364(), _apply_364()
    assert w.grants() == 0, "no grant for a binding that recorded no tuple (neither A-C nor A-B)"
    assert first[0] == first[1] and second[0] == second[1], ("364 wrote rows", first, second)
    # round 7: a re-run changes no row's generation (IF NOT EXISTS / CREATE OR REPLACE only)
    assert w.snapshot()["generation"] == gen_before, "364's re-run moved a room row's generation"
    assert _refused(seat, viewer=STEAM["A"], match=ID["KC"]) == (404, "not_found")
    assert _games(_report("A", match=ID["KC"])), "control: A's own request is served"
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True]
    assert _lab_sql("SELECT string_agg(roster, '|') FROM spectate_watch_grants"
                    " WHERE game_id = $1 AND spectator_steam_id = $2", w.wid, seat) == ac, \
        "control: the grant going forward is the tuple the validation observed"
    assert _report(seat, viewer=STEAM["A"], match=ID["KC"]) == _report("A", match=ID["KC"])
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


# -- round 4 LOW 1: a validation answered ok carries a durable grant -------------

def test_a_validation_whose_grant_write_fails_is_not_answered_ok(lab, seat):
    """Round 4 LOW 1, the reviewer's falsifier. A trigger makes the grant
    insert fail for this test's seat only (a transient error, or the table
    missing, stands in). The master's validation of the seat is then NOT
    answered ok, the lease is left unbound (the binding rolled back with the
    grant), and no grant exists; the lease is still live, so the next
    validation retries. Controls: the same validation with the trigger gone
    is answered ok, binds the lease and writes exactly one grant, and the
    report is then served to the seat as A's own envelope."""
    w = _LiveWatch(seat, "KL")
    fn, trg = "sr_r4_fail_" + seat, "sr_r4_fail_trg_" + seat

    async def _trigger(on):
        conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": _LAB["schema"]})
        try:
            if on:
                await conn.execute(
                    "CREATE FUNCTION %s() RETURNS trigger LANGUAGE plpgsql AS $f$ BEGIN"
                    " RAISE EXCEPTION 'grant insert failure (injected)'; END $f$" % fn)
                await conn.execute(
                    "CREATE TRIGGER %s BEFORE INSERT ON spectate_watch_grants FOR EACH ROW"
                    " WHEN (NEW.spectator_steam_id = '%s') EXECUTE FUNCTION %s()" % (trg, seat, fn))
            else:
                await conn.execute("DROP TRIGGER IF EXISTS %s ON spectate_watch_grants" % trg)
                await conn.execute("DROP FUNCTION IF EXISTS %s()" % fn)
        finally:
            await conn.close()

    bound = lambda: _lab_sql("SELECT bound_actor FROM spectate_leases WHERE game_id = $1", w.wid)
    asyncio.run(_trigger(True))
    try:
        assert [r["ok"] for r in w.validate([seat])["results"]] == [False], "no grant, no ok"
        assert bound() is None, "the binding rolled back with the grant"
        assert w.grants() == 0
        assert _lab_sql("SELECT count(*) FROM spectate_leases WHERE game_id = $1 AND revoked_at IS NULL"
                        " AND heartbeat_expires_at > clock_timestamp()", w.wid) == 1, \
            "the lease is still live: the next validation retries"
    finally:
        asyncio.run(_trigger(False))
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True], "control: the retry is answered ok"
    assert bound() == 3 and w.grants() == 1, "control: bound, with its grant"
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))
    assert _report(seat, viewer=STEAM["A"], match=ID["KL"]) == _report("A", match=ID["KL"])


# -- round 4 LOW 2: status answers the granted tuple, not the live row -----------

def test_report_status_answers_the_granted_tuple_after_the_room_changes(lab, seat):
    """Round 4 LOW 2, the reviewer's falsifier, through the routes. A
    validates the seat on the live room A-B around K1 (the grant records
    A-B); an attest then rewrites the room row to A-C. Status still answers
    the granted A-B with A's and B's names, and the tuple it answers is one
    the report read accepts: K1 (A against B) is served to the seat as A's
    own envelope, while A's game against C (KC, inside the window) is
    refused. Control: once the master validates the seat under A-C, status
    answers that latest grant."""
    (_m, k1_end, _s), (_m2, kc_end, _s2) = _facts("K1", "KC")
    assert _inside(kc_end, k1_end), "control: KC ends inside the room's window"
    w = _LiveWatch(seat, "K1")
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True]
    ab = ",".join(sorted((STEAM["A"], STEAM["B"])))
    ac = ",".join(sorted((STEAM["A"], STEAM["C"])))
    _lab_sql("UPDATE spectate_games SET roster = $2 WHERE id = $1 RETURNING 1", w.wid, ac)
    got = w.status()
    assert [(r["mode"], r["roster"]) for r in got] == [("1v1", ab)], got
    assert got[0]["names"] == [NAME[k] for k in sorted("AB", key=lambda k: STEAM[k])]
    assert _report(seat, viewer=STEAM["A"], match=ID["K1"]) == _report("A", match=ID["K1"])
    assert _refused(seat, viewer=STEAM["A"], match=ID["KC"]) == (404, "not_found")
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True]
    assert [(r["mode"], r["roster"]) for r in w.status()] == [("1v1", ac)], "control: the latest grant"
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


# -- round 5 MEDIUM 1: the inventory and the granted tuple are one observation ---

def test_a_delayed_validation_grants_no_tuple_the_master_never_observed(lab, seat):
    """Round 5 MEDIUM 1, the reviewer's falsifier, through the routes. Master
    A snapshots its room while it is A-B (sourceless 1v1 around K1): the seat
    is in the inventory, and A-B is the tuple the snapshot carries. Before
    that request reaches the server, a same-room participant attest (C, the
    replacement fighter) rewrites the live row to A-C. The delayed validation
    then arrives: it is answered with the typed retry result and writes
    nothing - no grant of any tuple for the seat (so no A-C grant), and the
    lease is not bound - and A's game against C (KC, inside the window) is
    refused to the seat. Controls: the attest did rewrite the row; KC ends
    inside the window; A's own request for KC is served."""
    (_m, k1_end, _s), (_m2, kc_end, _s2) = _facts("K1", "KC")
    assert _inside(kc_end, k1_end), "control: KC ends inside the room's window"
    w = _LiveWatch(seat, "K1")
    ab = ",".join(sorted((STEAM["A"], STEAM["B"])))
    ac = ",".join(sorted((STEAM["A"], STEAM["C"])))
    snap = w.snapshot()
    assert (snap["mode"], snap["roster"]) == ("1v1", ab)
    assert w.attest("C", ac)["status"] == "ok"
    now = w.snapshot()
    assert now == {**snap, "roster": ac, "generation": now["generation"]}, \
        "control: the attest rewrote the live row in place"
    assert now["generation"] > snap["generation"], "control: the roster change advanced the generation"
    got = w.validate([seat], seen=snap)
    assert got == {"status": "retry", "reason": "participants_changed", "results": []}, got
    assert w.grants() == 0, "no grant of any tuple for the seat"
    assert _lab_sql("SELECT count(*) FROM spectate_watch_grants WHERE game_id = $1 AND spectator_steam_id = $2"
                    " AND roster = $3", w.wid, seat, ac) == 0, "no A-C grant"
    assert w.bound() is None, "the mismatched request bound nothing"
    assert w.status() == []
    assert _refused(seat, viewer=STEAM["A"], match=ID["KC"]) == (404, "not_found")
    assert _games(_report("A", match=ID["KC"])), "control: A's own request is served"
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


def test_a_validation_whose_observed_tuple_is_live_records_that_tuple(lab, seat):
    """Round 5 MEDIUM 1, the negative control on the verifying comparison: a
    validation whose snapshot tuple IS the live row's is answered ok and
    records exactly that tuple. The room is A-B; the master's current
    snapshot validates the seat (ok, bound, one A-B grant); C's attest makes
    the room A-C and the master's fresh snapshot (the client's retry) is
    answered ok and records A-C. The comparison is of the fighters as a set
    (an unsorted observed roster of the same ids matches); a tuple of the
    wrong mode, or an empty roster, does not."""
    w = _LiveWatch(seat, "K1")
    ab = ",".join(sorted((STEAM["A"], STEAM["B"])))
    ac = ",".join(sorted((STEAM["A"], STEAM["C"])))
    assert w.validate([seat], seen={"mode": "2v2"})["status"] == "retry", "wrong mode"
    assert w.validate([seat], seen={"roster": ""})["status"] == "retry", "empty roster"
    assert w.grants() == 0 and w.bound() is None
    got = w.validate([seat], seen={"roster": ",".join(sorted((STEAM["A"], STEAM["B"]), reverse=True))})
    assert [r["ok"] for r in got["results"]] == [True] and "status" not in got, got
    assert w.bound() == 3
    assert _lab_sql("SELECT string_agg(roster, '|') FROM spectate_watch_grants"
                    " WHERE game_id = $1 AND spectator_steam_id = $2", w.wid, seat) == ab
    assert w.attest("C", ac)["status"] == "ok"
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True], "the fresh snapshot is answered ok"
    assert _lab_sql("SELECT string_agg(roster, '|' ORDER BY roster) FROM spectate_watch_grants"
                    " WHERE game_id = $1 AND spectator_steam_id = $2", w.wid, seat) == "|".join(sorted((ab, ac)))
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


def test_the_released_request_shape_keeps_its_answer_and_records_no_watch(lab, seat):
    """Round 5 MEDIUM 1: every released client (1.40.3 and earlier) sends the
    validation without a tuple. That request keeps its answer - the seat is
    validated ok with its display name field, and its lease is bound, as
    before - and records no watch (no grant: the request carries no
    observation to record), so the report is refused to the seat. A request
    carrying only half of a tuple is refused 422. Control: the same seat
    validated with the current tuple is granted and served."""
    w = _LiveWatch(seat, "K2")
    got = w.validate([seat], seen=_LiveWatch.OLD_SHAPE)
    assert list(got) == ["results"] and [(r["actor_number"], r["ok"]) for r in got["results"]] == [(3, True)]
    assert "display_name" in got["results"][0]
    assert w.bound() == 3 and w.grants() == 0
    assert _refused(seat, viewer=STEAM["A"], match=ID["K2"]) == (404, "not_found")
    half = main.SpectateValidateBody(steam_id=STEAM["A"], room_name=w.room, observed_mode="1v1",
                                     spectators=[{"actor_number": 3, "steam_id": seat}])
    with pytest.raises(HTTPException) as ei:
        _lab_call(lambda db: main.spectate_validate(half, request=None, db=db))
    assert ei.value.status_code == 422 and ei.value.detail == "observed_tuple_incomplete"
    # round 6: the round-5 shape (mode and roster without game id and source)
    # is a partial tuple too; it was never released
    r5 = main.SpectateValidateBody(steam_id=STEAM["A"], room_name=w.room, observed_mode="1v1",
                                   observed_roster=w.snapshot()["roster"],
                                   spectators=[{"actor_number": 3, "steam_id": seat}])
    with pytest.raises(HTTPException) as ei:
        _lab_call(lambda db: main.spectate_validate(r5, request=None, db=db))
    assert ei.value.status_code == 422 and ei.value.detail == "observed_tuple_incomplete"
    # round 7: round 6's four values without the generation are a partial
    # tuple as well (never released either)
    snap = w.snapshot()
    r6 = main.SpectateValidateBody(steam_id=STEAM["A"], room_name=w.room, observed_game_id=snap["game_id"],
                                   observed_mode=snap["mode"], observed_source_ref=snap["source_ref"],
                                   observed_roster=snap["roster"],
                                   spectators=[{"actor_number": 3, "steam_id": seat}])
    with pytest.raises(HTTPException) as ei:
        _lab_call(lambda db: main.spectate_validate(r6, request=None, db=db))
    assert ei.value.status_code == 422 and ei.value.detail == "observed_tuple_incomplete"
    assert w.grants() == 0 and w.bound() == 3
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True]
    assert w.grants() == 1
    assert _report(seat, viewer=STEAM["A"], match=ID["K2"]) == _report("A", match=ID["K2"])
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


# -- round 6 MEDIUM 1: every value a grant records was observed and compared -----

SOURCE_X, SOURCE_Y = "r6-series-x", "r6-series-y"
# one value per spectate_games column of main._SPECTATE_GRANT_OBSERVED_TUPLE that
# differs from _LiveWatch's row (a column added to the definition without one
# here fails the parametrized test below with a KeyError)
OTHER_ROW_VALUE = {"id": "00000000-0000-4000-8000-000000000006", "generation": 999999999999, "mode": "2v2",
                   "source_ref": "r6-other-source", "roster": None}


def _grant_rows(w, **where):
    cond = "".join(" AND %s = $%d" % (k, i + 3) for i, k in enumerate(where))
    return _lab_sql("SELECT count(*) FROM spectate_watch_grants WHERE game_id = $1 AND spectator_steam_id = $2"
                    + cond, w.wid, w.seat, *where.values())


def test_a_delayed_validation_grants_no_source_the_master_never_observed(lab, seat, monkeypatch):
    """Round 6 MEDIUM 1, the reviewer's falsifier. Master A's snapshot is
    taken while the room row holds source X; before the request reaches the
    server the row's source becomes Y - and ONLY the source: mode, roster and
    game id are unchanged (a same-four-player continuation creates series Y
    in the same room, and the next attest records it). The delayed
    validation carrying X is answered the typed retry and writes nothing: no
    Y grant, no grant of any tuple, the lease not bound, status empty.
    Controls: only the source changed between the two snapshots; the
    master's fresh snapshot (Y) is then granted, and records exactly Y.
    Round 8: the room's authoritative source follows the row here (the
    validation resolves it again; _source_resolver answers what the row was
    set to), so this case isolates the request-versus-row comparison."""
    w = _LiveWatch(seat, "K1")
    truth = {"ref": SOURCE_X}
    _source_resolver(monkeypatch, w.room, truth)
    _lab_sql("UPDATE spectate_games SET source_ref = $2 WHERE id = $1 RETURNING 1", w.wid, SOURCE_X)
    snap = w.snapshot()
    assert snap["source_ref"] == SOURCE_X
    truth["ref"] = SOURCE_Y
    _lab_sql("UPDATE spectate_games SET source_ref = $2 WHERE id = $1 RETURNING 1", w.wid, SOURCE_Y)
    now = w.snapshot()
    assert now == {**snap, "source_ref": SOURCE_Y, "generation": now["generation"]}, \
        "control: only the source changed (and with it the generation, round 7)"
    got = w.validate([seat], seen=snap)
    assert got == {"status": "retry", "reason": "participants_changed", "results": []}, got
    assert _grant_rows(w, source_ref=SOURCE_Y) == 0, "no Y grant"
    assert w.grants() == 0 and w.bound() is None and w.status() == []
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True], "control: the fresh snapshot"
    assert w.grants() == 1 and _grant_rows(w, source_ref=SOURCE_Y, mode="1v1", roster=snap["roster"]) == 1
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


@pytest.mark.parametrize("field,row_column,grant_column", main._SPECTATE_GRANT_OBSERVED_TUPLE,
                         ids=[e[0] for e in main._SPECTATE_GRANT_OBSERVED_TUPLE])
def test_a_validation_differing_in_one_observed_value_grants_nothing(lab, seat, field, row_column, grant_column):
    """Round 6 MEDIUM 1, per compared value, straight from the one
    definition: a request whose tuple differs from the live row in exactly
    this value is answered retry and writes nothing (no grant, no binding).
    The negative control, in the same case: the request carrying the row's
    own values is answered ok and records exactly them."""
    w = _LiveWatch(seat, "K1")
    snap = w.snapshot()
    other = OTHER_ROW_VALUE[row_column]
    if row_column == "roster":
        other = ",".join(sorted((STEAM["A"], STEAM["C"])))
    assert other != snap[grant_column]
    got = w.validate([seat], seen={grant_column: other})
    assert got == {"status": "retry", "reason": "participants_changed", "results": []}, (field, got)
    assert w.grants() == 0 and w.bound() is None
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True], "control: the row's own values"
    assert w.grants() == 1 and _grant_rows(w, mode=snap["mode"], source_ref=snap["source_ref"],
                                           roster=snap["roster"]) == 1
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


def test_a_validation_from_before_the_room_row_turned_over_grants_nothing(lab, seat):
    """Round 6 MEDIUM 1, the game id: the room's row ends and the same
    fighters' next attest opens a new row for the same room with the same
    mode, source and roster; the seat's lease on the old row was revoked
    with it and it holds a live lease on the new row. A
    validation carrying the old row's game id is answered retry and grants
    nothing on either row, and binds nothing. Controls: the new row's tuple
    differs from the old only in its id; the fresh snapshot (the new id) is
    granted on the new row."""
    w = _LiveWatch(seat, "K1")
    snap = w.snapshot()
    _lab_sql("UPDATE spectate_games SET ended_at = clock_timestamp() WHERE id = $1 RETURNING 1", w.wid)
    _lab_sql("UPDATE spectate_leases SET revoked_at = clock_timestamp() WHERE game_id = $1 RETURNING 1", w.wid)
    answer = w.attest("A", snap["roster"])
    new = w.snapshot()
    assert answer == {"status": "ok", "game_id": new["game_id"], "source_ref": "", "generation": new["generation"]}
    assert new["game_id"] != snap["game_id"] and new == {**snap, "game_id": new["game_id"],
                                                          "generation": new["generation"]}

    async def _lease():
        conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": _LAB["schema"]})
        try:
            now = await conn.fetchval("SELECT clock_timestamp()")
            await _ins(conn, "spectate_leases", game_id=uuid.UUID(new["game_id"]), spectator_steam_id=seat,
                       token_hash=uuid.uuid4().hex, protocol=main.SPECTATE_PROTOCOL,
                       join_expires_at=now + timedelta(hours=1), heartbeat_expires_at=now + timedelta(hours=1))
        finally:
            await conn.close()
    asyncio.run(_lease())
    count = ("SELECT count(*) FROM spectate_watch_grants WHERE spectator_steam_id = $1"
             " AND game_id = ANY(CAST($2 AS uuid[]))")
    both = [snap["game_id"], new["game_id"]]
    got = w.validate([seat], seen=snap)
    assert got == {"status": "retry", "reason": "participants_changed", "results": []}, got
    assert _lab_sql(count, seat, both) == 0
    assert _lab_sql("SELECT count(*) FROM spectate_leases WHERE game_id = $1 AND bound_actor IS NOT NULL",
                    uuid.UUID(new["game_id"])) == 0
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True], "control: the new row's id"
    assert _lab_sql(count, seat, [new["game_id"]]) == 1 and _lab_sql(count, seat, both) == 1
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", uuid.UUID(new["game_id"]),
             w.end + timedelta(minutes=1))


def test_the_attest_answer_names_the_row_it_wrote(lab, seat):
    """Round 6 MEDIUM 1: the participant attest answers the game id of the
    room row it wrote and the source that row now holds - the server-derived
    one, never the caller's (a row carrying another source is rewritten, and
    the answer is the rewritten value)."""
    w = _LiveWatch(seat, "K1")
    ab = ",".join(sorted((STEAM["A"], STEAM["B"])))
    _lab_sql("UPDATE spectate_games SET source_ref = $2 WHERE id = $1 RETURNING 1", w.wid, SOURCE_X)
    before = w.snapshot()["generation"]
    got = w.attest("B", ab)
    now = w.snapshot()
    assert got == {"status": "ok", "game_id": str(w.wid), "source_ref": "", "generation": now["generation"]}, got
    assert now == {"game_id": str(w.wid), "generation": now["generation"], "mode": "1v1", "source_ref": "",
                   "roster": ab}
    assert now["generation"] > before, "round 7: the attest changed the source, so the generation advanced"
    # an attest that changes no grant-carried value keeps the generation, and answers it
    again = w.attest("A", ab)
    assert again == got and w.snapshot() == now, again
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


# -- round 7 MEDIUM 1: a monotonic room generation, the source resolved under the lock --

def _answer_seen(answer):
    """The tuple a master sends after `answer` (a participant attest's answer):
    the answer's game id, source and generation; mode and roster as the room
    shows them (unchanged in these cases)."""
    return {"game_id": answer["game_id"], "source_ref": answer["source_ref"], "generation": answer["generation"]}


def _source_resolver(monkeypatch, room, truth, pause_first=None):
    """Replace the attest's source resolution for `room` by `truth["ref"]`,
    read at the moment of the call (a 1v1 room: no server roster). With
    pause_first=(resolved, release), the first call signals `resolved` after
    reading its value and then waits for `release` before returning it (the
    delayed attest). Returns the list of values resolved, in call order."""
    real = main._spectate_authoritative_roster
    calls = []

    async def _resolve(db, mode, room_name):
        if room_name != room:
            return await real(db, mode, room_name)
        ref = truth["ref"]
        calls.append(ref)
        if pause_first is not None and len(calls) == 1:
            resolved, release = pause_first
            resolved.set()
            assert await asyncio.to_thread(release.wait, 60), "the delayed attest was never released"
        return None, ref
    monkeypatch.setattr(main, "_spectate_authoritative_roster", _resolve)
    return calls


def test_a_stale_attest_cannot_rewrite_the_room_or_authorize_its_source(lab, seat, monkeypatch):
    """Round 7 MEDIUM 1 (a), the reviewer's falsifier. Fighter A's attest
    resolves the room's source X and is then delayed; the room's source
    becomes Y (a same-room continuation) and fighter B's attest records it;
    only then is A's attest released. X does not rewrite the row: the row
    ends on Y, and B's attest waited for the room lock A's attest held while
    it resolved (the resolution is inside the serialization, so B resolved Y
    after A committed). A master holding an observation of X then validates
    the seat: retry, no X grant, no grant, nothing bound. Controls: the
    master holding B's answer is granted exactly Y.
    Round 8 MEDIUM 1: A's attest resolves the source a second time, under
    the lock, before it reads back its answer; that resolution sees Y, so A
    rewrites the row to Y and answers Y - an attest never answers the X it
    resolved before the change (the resolver calls are X, Y for A, then Y, Y
    for B, which changes nothing and answers A's generation)."""
    w = _LiveWatch(seat, "K1")
    ab = ",".join(sorted((STEAM["A"], STEAM["B"])))
    truth = {"ref": SOURCE_X}
    resolved, release = threading.Event(), threading.Event()
    calls = _source_resolver(monkeypatch, w.room, truth, pause_first=(resolved, release))
    answers, errors = {}, []

    def _attest(tag, key):
        try:
            answers[tag] = w.attest(key, ab)
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append((tag, repr(exc)))

    tx = threading.Thread(target=_attest, args=("x", "A"))
    tx.start()
    try:
        assert resolved.wait(60), "control: the delayed attest resolved its source"
        truth["ref"] = SOURCE_Y
        ty = threading.Thread(target=_attest, args=("y", "B"))
        ty.start()
        ty.join(3)
        y_waited = ty.is_alive()
    finally:
        release.set()
    tx.join(120)
    ty.join(120)
    assert not tx.is_alive() and not ty.is_alive() and not errors, errors
    assert calls == [SOURCE_X, SOURCE_Y, SOURCE_Y, SOURCE_Y], calls
    assert y_waited, "B's attest committed while A's attest held a source it resolved before B's change"
    assert w.snapshot()["source_ref"] == SOURCE_Y, "the stale X rewrote the room row"
    assert answers["x"]["source_ref"] == SOURCE_Y and answers["y"]["source_ref"] == SOURCE_Y, \
        ("round 8: the delayed attest answered the source it resolved before the change", answers)
    assert answers["y"] == answers["x"] and answers["x"]["generation"] == w.snapshot()["generation"], answers
    got = w.validate([seat], seen={**_answer_seen(answers["x"]), "source_ref": SOURCE_X})
    assert got == {"status": "retry", "reason": "participants_changed", "results": []}, got
    assert _grant_rows(w, source_ref=SOURCE_X) == 0, "an X grant exists"
    assert w.grants() == 0 and w.bound() is None and w.status() == []
    assert [r["ok"] for r in w.validate([seat], seen=_answer_seen(answers["y"]))["results"]] == [True]
    assert w.grants() == 1 and _grant_rows(w, source_ref=SOURCE_Y, generation=answers["y"]["generation"]) == 1
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


def test_a_room_back_on_an_observed_tuple_grants_nothing_to_the_old_observation(lab, seat, monkeypatch):
    """Round 7 MEDIUM 1 (b), X -> Y -> X. The master's snapshot is taken
    while the row holds source X; the row then goes to Y and back to X, so
    every compared value but the generation is the snapshot's again. The
    delayed validation is answered the typed retry and writes nothing (no
    grant, no X grant, nothing bound). The same through the attest route:
    the attest answers for X, Y and X again carry three different
    generations, and a validation under the first answer is answered retry.
    Controls: the values are the snapshot's and the generation is later;
    the fresh snapshot is granted, with the row's current generation.
    Round 8: the room's authoritative source follows the row throughout
    (_source_resolver answers the value the row was set to), so the retry
    here is the generation comparison's, not the resolution's."""
    w = _LiveWatch(seat, "K1")
    truth = {"ref": SOURCE_X}
    _source_resolver(monkeypatch, w.room, truth)
    _lab_sql("UPDATE spectate_games SET source_ref = $2 WHERE id = $1 RETURNING 1", w.wid, SOURCE_X)
    snap = w.snapshot()
    for ref in (SOURCE_Y, SOURCE_X):
        truth["ref"] = ref
        _lab_sql("UPDATE spectate_games SET source_ref = $2 WHERE id = $1 RETURNING 1", w.wid, ref)
    now = w.snapshot()
    assert now == {**snap, "generation": now["generation"]} and now["generation"] > snap["generation"], (snap, now)
    got = w.validate([seat], seen=snap)
    assert got == {"status": "retry", "reason": "participants_changed", "results": []}, got
    assert w.grants() == 0 and _grant_rows(w, source_ref=SOURCE_X) == 0 and w.bound() is None
    assert w.status() == []
    # through the attest route: X, Y, X
    ab = ",".join(sorted((STEAM["A"], STEAM["B"])))
    seen = []
    for ref in (SOURCE_X, SOURCE_Y, SOURCE_X):
        truth["ref"] = ref
        answer = w.attest("A", ab)
        assert answer["source_ref"] == ref, answer
        seen.append(answer)
    assert len({a["generation"] for a in seen}) == 3 and seen[0]["generation"] < seen[2]["generation"], seen
    got = w.validate([seat], seen=_answer_seen(seen[0]))
    assert got == {"status": "retry", "reason": "participants_changed", "results": []}, got
    assert w.grants() == 0 and w.bound() is None
    assert [r["ok"] for r in w.validate([seat], seen=_answer_seen(seen[2]))["results"]] == [True], "control"
    assert w.grants() == 1 and _grant_rows(w, source_ref=SOURCE_X, generation=seen[2]["generation"]) == 1
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


_GENERATION_CHANGE = {"id": None, "mode": "2v2", "source_ref": "r7-other-source", "roster": None}


@pytest.mark.parametrize("column", [r for _f, r, _g in main._SPECTATE_GRANT_OBSERVED_TUPLE if r != "generation"])
def test_the_room_generation_advances_on_every_change_of_a_grant_carried_value(lab, column):
    """Round 7 MEDIUM 1 (b), per room value of the one definition: an UPDATE
    that changes it draws a later generation; the same UPDATE writing the
    value the row already holds keeps it. Negative controls in the same case:
    updates of columns a grant does not carry (phase, last_attest_at,
    protocol_min, room_region) keep the generation; a statement that
    supplies a generation (lower, or far higher) does not set it - with no
    grant-carried change the row keeps its own, with one it draws the next;
    an INSERT that supplies one is given a drawn value instead."""
    wid, room = uuid.uuid4(), "g" + uuid.uuid4().hex[:12]
    ab = ",".join(sorted((STEAM["A"], STEAM["B"])))

    async def _go():
        conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": _LAB["schema"]})
        try:
            await _ins(conn, "spectate_games", id=wid, mode="1v1", source_ref="", room_name=room, roster=ab,
                       generation=0, started_at=T0, ended_at=None)
            gen = lambda: conn.fetchval("SELECT generation FROM spectate_games WHERE room_name = $1", room)
            g0 = await gen()
            assert g0 >= 1, "the INSERT's supplied generation was kept"
            for stmt in ("phase = 'battle'", "last_attest_at = clock_timestamp()", "protocol_min = 3",
                         "room_region = 'eu'", "generation = 1", "generation = 9000000000000000"):
                await conn.execute("UPDATE spectate_games SET %s WHERE room_name = $1" % stmt, room)
                assert await gen() == g0, ("a change of no grant-carried value moved the generation", stmt)
            await conn.execute("UPDATE spectate_games SET %s = %s WHERE room_name = $1" % (column, column), room)
            assert await gen() == g0, "the same value written again moved the generation"
            new = _GENERATION_CHANGE[column]
            if column == "id":
                new = uuid.uuid4()
            elif column == "roster":
                new = ",".join(sorted((STEAM["A"], STEAM["C"])))
            await conn.execute("UPDATE spectate_games SET %s = $2, generation = 1 WHERE room_name = $1" % column,
                               room, new)
            g1 = await gen()
            assert g1 > g0 and g1 != 1, ("the change did not draw a later generation", column)
            await conn.execute("UPDATE spectate_games SET ended_at = clock_timestamp() WHERE room_name = $1", room)
            assert await gen() == g1
        finally:
            await conn.close()
    asyncio.run(_go())


# -- round 8 MEDIUM 1: the validation resolves the room's authoritative source ----

RETRY_SOURCE = {"status": "retry", "reason": "source_changed", "results": []}


class _TeamSitting:
    """A 2v2 sitting in a team_ room, of four players of this test's own
    (fresh steam ids, never printed; the lab's seeded players keep their own
    series). Its live series X names the room; attest(i) is fighter i's
    participant attest (the route), which writes the live spectate row; join()
    gives `seat` a live, unbound lease on that row (a spectator that joins
    now); cont() is the same-room continuation through its own route
    (team_series_continuation: identity and quartet locks, INSERT of series
    Y, commit - no room lock, no room row); validate(answer) is fighter 0,
    the master, validating the seat with the tuple of an attest answer (its
    game id, source and generation; the room's mode and the four ids)."""

    OLD_SHAPE = object()

    def __init__(self, seat, monkeypatch):
        taken = set(STEAM.values()) | {seat}
        sids = set()
        while len(sids) < 4:
            s = "7656119%010d" % random.randrange(10 ** 10)
            if s not in taken:
                sids.add(s)
        self.seat, self.sids = seat, sorted(sids)
        self.room, self.roster = "team_" + uuid.uuid4().hex[:12], ",".join(self.sids)
        self.pids, self.x = [uuid.uuid4() for _ in self.sids], uuid.uuid4()
        known = taken | sids

        async def _ok(request, steam_id, db):
            return steam_id in known
        monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)
        # the continuation's signature is the mod's shared secret; the route's
        # own checks after it (players, partition, room, prior, leases) run
        monkeypatch.setattr(main, "_verify_action_sig", lambda canonical, signature: True)

        async def _setup():
            conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": _LAB["schema"]})
            try:
                for i, (sid, pid) in enumerate(zip(self.sids, self.pids)):
                    await _ins(conn, "players", id=pid, steam_id=sid, display_name="R8 fighter %d" % i)
                started = await conn.fetchval("SELECT clock_timestamp() - interval '10 minutes'")
                await _ins(conn, "team_series", id=self.x, t1a_id=self.pids[0], t1b_id=self.pids[1],
                           t2a_id=self.pids[2], t2b_id=self.pids[3], status="active",
                           photon_room_id=self.room, created_at=started)
            finally:
                await conn.close()
        asyncio.run(_setup())

    def attest(self, i):
        body = main.SpectateAttestBody(steam_id=self.sids[i], mode="2v2", room_name=self.room, actor_number=i + 1,
                                       fighter_target=4, phase="battle", roster=self.roster)
        return _lab_call(lambda db: main.spectate_participant_attest(body, request=None, db=db))

    def row(self):
        return json.loads(_lab_sql(
            "SELECT json_build_object('game_id', CAST(id AS text), 'generation', generation, 'mode', mode,"
            " 'source_ref', source_ref, 'roster', roster)::text"
            " FROM spectate_games WHERE room_name = $1 AND ended_at IS NULL", self.room))

    def complete_x(self):
        _lab_sql("UPDATE team_series SET status = 'completed', completed_at = clock_timestamp()"
                 " WHERE id = $1 RETURNING 1", self.x)

    def cont(self):
        body = main._TeamContinuationReq(reporter_steam_id=self.sids[0], room_id=self.room,
                                         t1a_steam=self.sids[0], t1b_steam=self.sids[1],
                                         t2a_steam=self.sids[2], t2b_steam=self.sids[3], hmac_signature="r8")
        return _lab_call(lambda db: main.team_series_continuation(body, db=db))

    def join(self):
        gid = uuid.UUID(self.row()["game_id"])

        async def _go():
            conn = await asyncpg.connect(PLAIN_DSN, server_settings={"search_path": _LAB["schema"]})
            try:
                now = await conn.fetchval("SELECT clock_timestamp()")
                await _ins(conn, "spectate_leases", game_id=gid, spectator_steam_id=self.seat,
                           token_hash=uuid.uuid4().hex, protocol=main.SPECTATE_PROTOCOL,
                           join_expires_at=now + timedelta(hours=1), heartbeat_expires_at=now + timedelta(hours=1))
            finally:
                await conn.close()
        asyncio.run(_go())

    def validate(self, answer, roster=None):
        tup = {}
        if answer is not self.OLD_SHAPE:
            tup = {"observed_game_id": answer["game_id"], "observed_generation": answer["generation"],
                   "observed_mode": "2v2", "observed_source_ref": answer["source_ref"],
                   "observed_roster": roster or self.roster}
        body = main.SpectateValidateBody(steam_id=self.sids[0], room_name=self.room,
                                         spectators=[{"actor_number": 7, "steam_id": self.seat}], **tup)
        return _lab_call(lambda db: main.spectate_validate(body, request=None, db=db))

    def grants(self, **where):
        cond = "".join(" AND %s = $%d" % (k, i + 2) for i, k in enumerate(where))
        return _lab_sql("SELECT count(*) FROM spectate_watch_grants WHERE spectator_steam_id = $1" + cond,
                        self.seat, *where.values())

    def bound(self):
        return _lab_sql("SELECT bound_actor FROM spectate_leases WHERE spectator_steam_id = $1", self.seat)

    def end(self):
        _lab_sql("UPDATE spectate_games SET ended_at = clock_timestamp() WHERE room_name = $1"
                 " AND ended_at IS NULL RETURNING 1", self.room)


def test_a_continuation_the_room_row_never_saw_grants_nothing(lab, seat, monkeypatch):
    """Round 8 MEDIUM 1, the reviewer's falsifier through the routes. The
    master holds the answer to its attest while series X is the room's live
    series (X at generation g). X completes; the continuation route then
    creates series Y in the same room and commits, taking neither the room
    lock nor the room row, and no fighter attests Y. A spectator joins now,
    and the master validates it at once with its cached X/g. Required: the
    typed retry, zero grants of X (of anything) for the seat, the lease not
    bound, and the room row now on Y at a later generation (the validation
    resolved the source again under the room lock and wrote it back).
    Also, between the two series (X completed, Y not yet created) nothing is
    authoritative: a validation is answered the retry and writes nothing. The
    released request shape, in the stale window, keeps its answer (ok) and
    records no watch. Controls: the attest did answer X at g; the
    continuation left the row untouched; the next attest answers Y at the
    row's generation, and the master's validation with it is granted, the
    grant recording exactly the compared (resolved) source and roster."""
    s = _TeamSitting(seat, monkeypatch)
    x_answer = s.attest(0)
    before = s.row()
    assert x_answer == {"status": "ok", "game_id": before["game_id"], "source_ref": str(s.x),
                        "generation": before["generation"]}, "control: the attest answered X at g"
    assert (before["mode"], before["roster"], before["source_ref"]) == ("2v2", s.roster, str(s.x))
    s.complete_x()
    assert s.validate(x_answer) == RETRY_SOURCE, "X completed and nothing is live: no grant"
    assert s.row() == before, "nothing authoritative: nothing written back"
    y = s.cont()
    assert y["status"] == "created" and y["series_id"] != str(s.x), y
    assert s.row() == before, "control: the continuation took neither the room lock nor the row"
    s.join()
    got = s.validate(x_answer)
    assert got == RETRY_SOURCE, got
    assert s.grants() == 0 and s.grants(source_ref=str(s.x)) == 0, "a grant of X for a seat that joined Y"
    assert s.bound() is None, "the refused validation bound nothing"
    after = s.row()
    assert after == {**before, "source_ref": y["series_id"], "generation": after["generation"]}, after
    assert after["generation"] > before["generation"], "the write-back drew a later generation"
    old = s.validate(_TeamSitting.OLD_SHAPE)
    assert list(old) == ["results"] and [(r["actor_number"], r["ok"]) for r in old["results"]] == [(7, True)], old
    assert s.grants() == 0 and s.row() == after, "the released shape records no watch and is not resolved"
    y_answer = s.attest(1)
    assert y_answer == {"status": "ok", "game_id": after["game_id"], "source_ref": y["series_id"],
                        "generation": after["generation"]}, "control: the next attest observes Y"
    assert [r["ok"] for r in s.validate(y_answer)["results"]] == [True], "control: the Y observation"
    assert s.grants() == 1 and s.grants(source_ref=y["series_id"], roster=s.roster, mode="2v2",
                                        generation=after["generation"]) == 1
    assert s.grants(source_ref=str(s.x)) == 0
    s.end()


def test_a_room_row_behind_the_resolution_is_refused_even_to_its_own_values(lab, seat, monkeypatch):
    """Round 8 MEDIUM 1, the agreement check: a validation grants only when
    the resolution, the room row and the request agree. The request here
    carries the row's own current values (a master whose snapshot is
    current), and the row is behind the resolution in one value: (a) its
    roster names a fighter the live series does not - refused, and nothing
    is written back (the roster is the fighters' attest to make; the row and
    its generation stay); (b) its source names a series that is not the live
    one - refused, and the row is written back to the live series. Negative
    controls: with the row equal to the resolution the same request shape is
    granted, and the resolution's own values are what the grant records."""
    s = _TeamSitting(seat, monkeypatch)
    s.attest(0)
    s.join()
    set_row = ("UPDATE spectate_games SET %s = $2 WHERE room_name = $1 AND ended_at IS NULL RETURNING 1")
    # (a) the roster: fighter 3 replaced by a player of no live series here
    other = ",".join(sorted(s.sids[:3] + [STEAM["E"]]))
    assert other != s.roster
    _lab_sql(set_row % "roster", s.room, other)
    behind = s.row()
    assert s.validate(behind, roster=other) == RETRY_SOURCE
    assert s.row() == behind, "the roster is not written back and the generation stays"
    assert s.grants() == 0 and s.bound() is None
    _lab_sql(set_row % "roster", s.room, s.roster)
    # (b) the source: a series that is not the live one
    _lab_sql(set_row % "source_ref", s.room, "r8-not-the-live-series")
    behind = s.row()
    assert s.validate(behind) == RETRY_SOURCE
    now = s.row()
    assert now == {**behind, "source_ref": str(s.x), "generation": now["generation"]}, now
    assert now["generation"] > behind["generation"]
    assert s.grants() == 0 and s.bound() is None
    # negative control: the row equal to the resolution, the same request shape
    assert [r["ok"] for r in s.validate(now)["results"]] == [True]
    assert s.grants() == 1 and s.grants(source_ref=str(s.x), roster=s.roster, generation=now["generation"]) == 1
    s.end()

def test_status_answers_the_room_back_on_a_tuple_it_had_before(lab, seat):
    """Round 5 LOW 1, the reviewer's A-B -> A-C -> A-B, through the routes.
    The master validates the seat on A-B, C's attest makes the room A-C and
    the master validates it there, B's attest makes the room A-B again and
    the master validates it once more. Status answers A-B - the most recent
    successful validation - although an A-B grant already existed before
    A-C's. Controls: after the second validation status answered A-C; round
    7: the room back on A-B is a later generation, so its observation is a
    third row whose order is the latest (the first A-B row keeps its own);
    a repeat within that generation added no row and refreshed its order
    (observed_seq). The two overlapping transactions below discriminate
    observed_seq from granted_at."""
    w = _LiveWatch(seat, "K1")
    ab = ",".join(sorted((STEAM["A"], STEAM["B"])))
    ac = ",".join(sorted((STEAM["A"], STEAM["C"])))
    # round 7: a roster (the tuple) of one generation; the latest row of it
    seq = lambda r: _lab_sql("SELECT max(observed_seq) FROM spectate_watch_grants WHERE game_id = $1"
                             " AND spectator_steam_id = $2 AND roster = $3", w.wid, seat, r)
    first_seq = lambda r: _lab_sql("SELECT min(observed_seq) FROM spectate_watch_grants WHERE game_id = $1"
                                   " AND spectator_steam_id = $2 AND roster = $3", w.wid, seat, r)
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True]
    assert w.attest("C", ac)["status"] == "ok"
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True]
    assert [r["roster"] for r in w.status()] == [ac], "control: A-C after the second validation"
    first_ab = seq(ab)
    assert w.attest("B", ab)["status"] == "ok"
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True]
    # round 7: the room back on A-B is a later generation, so the seat's
    # observation there is a row of its own (the first A-B row keeps its
    # generation and its order); a repeat within one generation adds no row
    # and draws a later order for that row (round 5 LOW 1's refresh)
    assert w.grants() == 3, "control: the return to A-B is a new generation and a new row"
    assert _lab_sql("SELECT count(DISTINCT generation) FROM spectate_watch_grants WHERE game_id = $1"
                    " AND spectator_steam_id = $2 AND roster = $3", w.wid, seat, ab) == 2
    assert first_seq(ab) == first_ab and seq(ab) > seq(ac) > first_ab, "control: the new row's order is the latest"
    before_repeat = seq(ab)
    assert [r["ok"] for r in w.validate([seat])["results"]] == [True]
    assert w.grants() == 3 and seq(ab) > before_repeat, "control: the repeat refreshed its row, it added none"
    got = w.status()
    assert [(r["mode"], r["roster"]) for r in got] == [("1v1", ab)], got
    assert got[0]["names"] == [NAME[k] for k in sorted("AB", key=lambda k: STEAM[k])]
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


def test_status_orders_overlapping_validations_by_the_room_lock(lab, seat):
    """Round 5 LOW 1, two overlapping transactions. Validation T1 opens its
    transaction first (its NOW() is fixed there) and waits; meanwhile
    validation T2 observes the seat under A-C and commits, and B's attest
    makes the room A-B. T1 then takes the room lock, observes the seat under
    A-B and commits. The most recent observation is T1's, so status answers
    A-B, although T1's grant carries the EARLIER granted_at (transaction
    start). Controls: the two grants' granted_at are in the opposite order to
    their observed_seq (the case discriminates the two orders), and T1 was
    answered ok."""
    from sqlalchemy import text as _text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    w = _LiveWatch(seat, "K1")
    ab = ",".join(sorted((STEAM["A"], STEAM["B"])))
    ac = ",".join(sorted((STEAM["A"], STEAM["C"])))
    assert w.attest("C", ac)["status"] == "ok"

    def _t2_then_attest():
        assert [r["ok"] for r in w.validate([seat], seen={"roster": ac})["results"]] == [True]
        answer = w.attest("B", ab)
        assert answer["status"] == "ok"
        return answer

    async def _t1():
        engine = create_async_engine(ASYNC_DSN, poolclass=NullPool,
                                     connect_args={"server_settings": {"search_path": _LAB["schema"]}})
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                t1_start = (await db.execute(_text("SELECT now()"))).scalar_one()   # T1 is open from here
                answer = await asyncio.to_thread(_t2_then_attest)                    # T2 commits meanwhile
                # T1's master observed A-B under the generation B's attest answered (round 7)
                body = main.SpectateValidateBody(steam_id=STEAM["A"], room_name=w.room, observed_mode="1v1",
                                                 observed_roster=ab, observed_game_id=str(w.wid),
                                                 observed_source_ref="", observed_generation=answer["generation"],
                                                 spectators=[{"actor_number": 3, "steam_id": seat}])
                return t1_start, await main.spectate_validate(body, request=None, db=db)
        finally:
            await engine.dispose()

    t1_start, got = asyncio.run(_t1())
    assert [r["ok"] for r in got["results"]] == [True], got
    rows = _lab_sql("SELECT string_agg(roster || '@' || (granted_at = $3)::text, '|' ORDER BY observed_seq)"
                    " FROM spectate_watch_grants WHERE game_id = $1 AND spectator_steam_id = $2",
                    w.wid, seat, t1_start)
    assert rows == ac + "@false|" + ab + "@true", ("observed order A-C then A-B; A-B stamped at T1's start", rows)
    assert _lab_sql("SELECT (SELECT granted_at FROM spectate_watch_grants WHERE game_id = $1 AND"
                    " spectator_steam_id = $2 AND roster = $3) < (SELECT granted_at FROM spectate_watch_grants"
                    " WHERE game_id = $1 AND spectator_steam_id = $2 AND roster = $4)",
                    w.wid, seat, ab, ac), "control: granted_at orders the two the other way"
    assert [(r["mode"], r["roster"]) for r in w.status()] == [("1v1", ab)]
    _lab_sql("UPDATE spectate_games SET ended_at = $2 WHERE id = $1 RETURNING 1", w.wid,
             w.end + timedelta(minutes=1))


# -- /health `session_report` against the lab database ---------------------------

def test_the_health_word_reads_what_the_labs_database_has(lab):
    """/health `session_report` on the lab database: 1 with every column the
    report's statements name; 0 with one of them renamed (the ledger's
    `reason`, which only the gold statement names), after which the session
    still answers and the rename is gone; and 1 with a column no statement
    names renamed instead (the control: the ledger's `created_at`)."""
    from sqlalchemy import text as _text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    for s in main._SESSION_REPORT_STATEMENTS:
        assert "gt.created_at" not in s, "the control column must be one no statement names"
    assert any("gt.reason" in s for s in main._SESSION_REPORT_STATEMENTS)
    has_column = ("SELECT count(*) FROM information_schema.columns"
                  " WHERE table_schema = current_schema() AND table_name = 'gold_transactions'"
                  " AND column_name = :c")

    async def _go():
        engine = create_async_engine(ASYNC_DSN, poolclass=NullPool,
                                     connect_args={"server_settings": {"search_path": _LAB["schema"]}})
        out = {}
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                out["intact"] = await main._session_report_probe(db)
                for column in ("reason", "created_at"):
                    await db.execute(_text("ALTER TABLE gold_transactions RENAME COLUMN %s TO %s_gone"
                                           % (column, column)))
                    out[column + "_renamed"] = (await db.execute(_text(has_column),
                                                                 {"c": column + "_gone"})).scalar()
                    out[column] = await main._session_report_probe(db)
                    await db.rollback()   # undoes the control's rename; the probe undid the other
                    out[column + "_back"] = (await db.execute(_text(has_column), {"c": column})).scalar()
                    await db.rollback()
        finally:
            await engine.dispose()
        return out

    got = asyncio.run(_go())
    assert got == {"intact": 1,
                   "reason_renamed": 1, "reason": 0, "reason_back": 1,
                   "created_at_renamed": 1, "created_at": 1, "created_at_back": 1}, got
