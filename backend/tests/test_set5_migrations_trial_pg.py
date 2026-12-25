"""The eight migrations of set 5 in one go, as the train's schema phase runs
them: 440, 449, 472, 475, 476, 477, 478, 479, each file's bytes on psql's
stdin with ON_ERROR_STOP (scripts/cc-deploy-wrapper.sh, the migrate verb),
stopped at the first file that does not pass the train's own two checks
(release_train.check_migration).

  test 1   the eight; the eight again; the eight again with a lock probe; the
           rollbacks in their order; the eight again with a lock probe. One
           printed line a file: seconds, the read before and after, the locks
  test 2   file five fails in its middle: it leaves nothing, one to four
           stand, six to eight did not run; the whole go again completes

WHAT THIS DOES NOT PROVE.
  - The schema is the clone's, built by the ladder harness (every migration's
    DDL, then the ORM), with the eight taken back by their own rollback files
    and the two rows of 440 and 479 removed. That is main's schema as far as
    the "Before" reads and the rollbacks see it, not a copy of main's.
  - The tables hold a few rows. The seconds include starting psql and say
    nothing about how long a lock is waited for, or held, on the live server.
  - The loop between two files is written here (_go). release_train.py is not
    in the repository, so a seat's clone does not have it.

NOT WRITTEN AGAIN. The whole numbered chain, once: test_r7_catalog_diff_pg.
Each file alone, twice: test_migration_reruns (440, 472, 475, 476, 477, 478),
test_seen_play_pg (449), test_lifetime_other_seat_from_migration_pg (479).

    LADDER_TEST_PG_DSN        a throwaway database the role may make schemas in
    BAN_TEST_PSQL / CF_PSQL   the psql client, else PATH
    run with -s, or the printed lines are lost
"""
import asyncio
import io
import os
import re
import subprocess
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
SQL_DIR = os.path.normpath(os.path.join(HERE, "..", "sql"))
for _p in (os.path.normpath(os.path.join(HERE, "..", "api")), HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker  # noqa: E402

import ladder_pg_harness as harness  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402
from test_ban_cap_pg import _psql_args  # noqa: E402

M440, M449, M472, M475, M476, M477, M478, M479 = FILES = (
    "440_team_evidence.sql", "449_matches_seen_play.sql", "472_cheat_modes.sql",
    "475_team_evidence_games.sql", "476_finding_first_found.sql", "477_movement_evidence.sql",
    "478_flag_unfound.sql", "479_lifetime_other_seat_from.sql")
# 475 before 472, whose columns it reads. 479's file removes nothing on purpose.
ROLLBACKS = tuple("rollback_" + f for f in (M479, M478, M477, M476, M475, M472, M449, M440))

# The reads of table 6a in entry-set5.txt, kept to this case's schema.
_HERE = "to_regnamespace(current_schema())"
READS = {
    M440: ("SELECT pg_is_in_recovery(), key, value FROM runtime_settings WHERE key = 'team_evidence_accept'",
           [], [(False, "team_evidence_accept", "0")]),
    M449: ("SELECT pg_is_in_recovery(), count(*) FROM information_schema.columns"
           " WHERE table_name = 'matches' AND column_name ~ '^p[12]_seen_' AND table_schema = current_schema()",
           [(False, 0)], [(False, 10)]),
    M472: ("SELECT pg_is_in_recovery(), conname FROM pg_constraint"
           " WHERE conname = 'flagged_matches_one_game' AND connamespace = " + _HERE,
           [], [(False, "flagged_matches_one_game")]),
    M475: ("SELECT pg_is_in_recovery(), conname FROM pg_constraint"
           " WHERE conname = 'rule_pair_pk' AND connamespace = " + _HERE,
           [], [(False, "rule_pair_pk")]),
    M476: ("SELECT pg_is_in_recovery(), is_nullable FROM information_schema.columns"
           " WHERE table_name = 'seat_evidence_findings' AND column_name = 'first_found_at'"
           "   AND table_schema = current_schema()",
           [], [(False, "NO")]),
    M477: ("SELECT pg_is_in_recovery(), relname FROM pg_class"
           " WHERE relname = 'movement_evidence' AND relkind = 'r' AND relnamespace = " + _HERE,
           [], [(False, "movement_evidence")]),
    M478: ("SELECT pg_is_in_recovery(), i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid"
           " WHERE c.relname = 'ix_seat_evidence_findings_flag' AND c.relnamespace = " + _HERE,
           [], [(False, True)]),
    M479: ("SELECT pg_is_in_recovery(), epoch_key, rows_reset FROM stats_epoch_resets"
           " WHERE epoch_key = 'lifetime_other_seat_from'",
           [], [(False, "lifetime_other_seat_from", 0)]),
}
BEFORE = {f: r[1] for f, r in READS.items()}
AFTER = {f: r[2] for f, r in READS.items()}
# The two rows that no rollback file takes away.
ROLLED_BACK = {**BEFORE, M440: AFTER[M440], M479: AFTER[M479]}

# The strongest lock at COMMIT on each table that stood before the file, where
# it is one that holds up a write. Read from the files, not from a run.
FULL, WRITES, SHARE = "AccessExclusiveLock", "ShareRowExclusiveLock", "ShareLock"
LOCKS_FIRST = {
    M440: {"players": WRITES},
    M449: {"matches": FULL},
    M472: {"seat_evidence_findings": FULL, "flagged_matches": FULL, "team_matches": WRITES, "ffa_matches": WRITES},
    M475: {"team_evidence": FULL},
    M476: {"seat_evidence_findings": FULL},
    M477: {"players": WRITES},
    M478: {"seat_evidence_findings": FULL},
    M479: {},
}
# CREATE INDEX IF NOT EXISTS takes SHARE on its table before it looks at the name.
LOCKS_AGAIN = {**{f: {} for f in FILES},
               M440: {"team_evidence": SHARE, "team_evidence_others": SHARE},
               M477: {"movement_evidence": SHARE}}
STRENGTH = ["AccessShareLock", "RowShareLock", "RowExclusiveLock", "ShareUpdateExclusiveLock", SHARE, WRITES,
            "ExclusiveLock", FULL]
PROBE = """
SELECT 'LOCK ' || c.relname || ' ' || l.mode
  FROM pg_locks l JOIN pg_class c ON c.oid = l.relation
 WHERE l.pid = pg_backend_pid() AND l.locktype = 'relation' AND l.granted
   AND l.database = (SELECT oid FROM pg_database WHERE datname = current_database())
   AND c.relkind IN ('r', 'p') AND c.relnamespace = to_regnamespace(current_schema());
"""

FAULT_AFTER = "      ADD COLUMN first_found_at TIMESTAMPTZ NOT NULL DEFAULT now();\n"
FAULT = "    RAISE EXCEPTION 'planted fault in the middle of file five';\n"

P1, P2 = "76561190047600001", "76561190047600002"      # below the first individual id: no real account


# -- the case ------------------------------------------------------------------

def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(scope="module")
def case():
    lh._require_live_pg()
    built = {}

    async def build():
        c = harness.CaseSchema(lh.DSN, "set5_trial")
        await c.__aenter__()
        try:
            await lh._build(c)
            await _seed(c.schema)
        except BaseException:
            await c.__aexit__(None, None, None)
            raise
        built.update(schema=c.schema, own=c.own)
        await c.conn.close()

    async def drop():
        conn = await harness.connect_bound(lh.DSN, built["schema"])
        try:
            await harness.drop_case_schema(conn, built["schema"], built["own"])
        finally:
            await conn.close()
    t0 = time.monotonic()
    _run(build())
    print("\n[SET5] the case schema was built in %.0f s" % (time.monotonic() - t0))
    try:
        yield built["schema"]
    finally:
        _run(drop())


async def _seed(schema):
    """Two players, one 1v1, one flag on it, three findings whose two times
    stand in every order: rows that the eight files must keep."""
    engine = harness.bound_engine(lh.DSN, schema)
    try:
        sm = async_sessionmaker(engine, expire_on_commit=False)
        ids = await lh._seed(sm, wear={}, plain=(P1, P2))
        async with sm() as db:
            match = await lh._insert(db, "matches", {
                "player1_id": ids[P1], "player2_id": ids[P2], "photon_room_id": "set5-trial", "is_ranked": True,
                "p1_rounds_won": 5, "p2_rounds_won": 3, "winner_id": ids[P1], "reported_by": ids[P1]})
            flag = await lh._insert(db, "flagged_matches", {
                "id": uuid.uuid4(), "match_id": match["id"], "player_steam_ids": [P1], "flag_reason": "trial"})
            await db.commit()
    finally:
        await engine.dispose()
    conn = await harness.connect_bound(lh.DSN, schema)
    try:
        for n, computed, changed, flag_id in ((1, 1, 3, flag["id"]), (2, 5, 2, None), (3, 4, 4, None)):
            await conn.execute(
                "INSERT INTO seat_evidence_findings"
                " (domain, scope, dedup_key, rule_id, rules_rev, match_id, computed_at, changed_at, flag_id)"
                " VALUES ('seat', 'game', $1, 'TRIAL', 'trial', $2, now() - make_interval(hours => $3),"
                "         now() - make_interval(hours => $4), $5)",
                "trial-%d" % n, match["id"], computed, changed, flag_id)
    finally:
        await conn.close()


def _ask(schema, sql, *args):
    """The rows of one read on a connection of its own, as tuples."""
    async def go():
        conn = await harness.connect_bound(lh.DSN, schema)
        try:
            return [tuple(r) for r in await conn.fetch(sql, *args)]
        finally:
            await conn.close()
    return _run(go())


# -- the wrapper's run and the train's two checks ---------------------------------

REAL_ERROR = re.compile(r"^(psql: error|ERROR|FATAL|PANIC)\b", re.M)      # release_train.REAL_ERROR
SUCCESS = re.compile(r"^(COMMIT|NOTICE:)", re.M)                          # release_train.SUCCESS


def _psql(schema, path):
    """(exit code, both outputs, seconds). As the wrapper: no -q, so that the
    COMMIT is said. -X keeps a seat's own psqlrc out."""
    args, env = _psql_args(schema)
    args = [a for a in args if a != "-q"]
    t0 = time.monotonic()
    with open(path, "rb") as fh:
        p = subprocess.run(args, stdin=fh, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    return p.returncode, p.stdout.decode("utf-8", "replace"), time.monotonic() - t0


def _go(schema, paths, before=None, after=None):
    """The schema phase's loop: every file in order, none after one that the
    checks refuse. [(file name, passed, exit code, output, seconds)]"""
    ran = []
    for path in paths:
        name = os.path.basename(path)
        if before:
            before(name)
        rc, out, secs = _psql(schema, path)
        ok = rc == 0 and not REAL_ERROR.search(out) and bool(SUCCESS.search(out))
        ran.append((name, ok, rc, out, secs))
        if not ok:
            break
        if after:
            after(name, out)
    return ran


def _sql(name):
    return os.path.join(SQL_DIR, name)


def _wrong(ran, names):
    """None when exactly `names` ran and each passed; else what to read."""
    if [r[0] for r in ran] == list(names) and all(r[1] for r in ran):
        return None
    name, _ok, rc, out, _secs = ran[-1]
    return "%d of %d ran; the last, %s: exit %s\n%s" % (len(ran), len(names), name, rc, out[-1500:])


def _back_to_main(schema):
    ran = _go(schema, [_sql(f) for f in ROLLBACKS])
    assert _wrong(ran, ROLLBACKS) is None, _wrong(ran, ROLLBACKS)
    _ask(schema, "DELETE FROM runtime_settings WHERE key = 'team_evidence_accept'")
    _ask(schema, "DELETE FROM stats_epoch_resets WHERE epoch_key = 'lifetime_other_seat_from'")
    assert _reads(schema) == BEFORE


# -- what stands -------------------------------------------------------------------

def _reads(schema):
    return {f: _ask(schema, READS[f][0]) for f in FILES}


def _tables(schema):
    return {r[0] for r in _ask(schema, "SELECT relname FROM pg_class WHERE relkind IN ('r', 'p')"
                                       " AND relnamespace = " + _HERE)}


def _shape(schema):
    """Columns, constraints and indexes by name, without the order of the columns."""
    return _ask(schema, """
        SELECT c.relname || '.' || a.attname, format_type(a.atttypid, a.atttypmod)
               || CASE WHEN a.attnotnull THEN ' not null' ELSE '' END
               || coalesce(' default ' || pg_get_expr(d.adbin, d.adrelid), '')
          FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
          LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
         WHERE c.relnamespace = to_regnamespace(current_schema()) AND c.relkind IN ('r', 'p')
           AND a.attnum > 0 AND NOT a.attisdropped
        UNION ALL
        SELECT 'constraint ' || conname || ' on ' || conrelid::regclass::text, pg_get_constraintdef(oid)
          FROM pg_constraint WHERE connamespace = to_regnamespace(current_schema())
        UNION ALL
        SELECT 'index ' || indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema()
        ORDER BY 1, 2""")


def _all(schema):
    """Every catalog row of the schema's relations, and every table's rows,
    with the transaction that wrote each. Equal twice: nothing was written."""
    out = {
        "relations": _ask(schema, "SELECT c.oid, c.relname, c.relfilenode, c.xmin::text FROM pg_class c"
                                  " WHERE c.relnamespace = %s ORDER BY 1" % _HERE),
        "columns": _ask(schema, "SELECT a.attrelid, a.attnum, a.attname, a.xmin::text FROM pg_attribute a"
                                "  JOIN pg_class c ON c.oid = a.attrelid WHERE c.relnamespace = %s"
                                " ORDER BY 1, 2" % _HERE),
        "constraints": _ask(schema, "SELECT oid, conname, xmin::text FROM pg_constraint"
                                    " WHERE connamespace = %s ORDER BY 1" % _HERE),
        "indexes": _ask(schema, "SELECT i.indexrelid, i.indisvalid, i.xmin::text FROM pg_index i"
                                "  JOIN pg_class c ON c.oid = i.indexrelid WHERE c.relnamespace = %s"
                                " ORDER BY 1" % _HERE),
    }
    tables = _tables(schema)

    async def rows():
        conn = await harness.connect_bound(lh.DSN, schema)
        try:
            return {name: tuple(await conn.fetchrow(
                "SELECT count(*), md5(coalesce(string_agg(zz_r.ctid::text || zz_r.xmin::text || zz_r::text,"
                "       chr(10) ORDER BY zz_r.ctid), '')) FROM \"%s\" zz_r" % name)) for name in sorted(tables)}
        finally:
            await conn.close()
    out["rows"] = _run(rows())
    return out


def _moved(one, two):
    """The parts and names in which two readings of _all differ."""
    out = {}
    for part in one:
        a, b = one[part], two[part]
        if a != b:
            out[part] = (sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k)) if part == "rows"
                         else sorted({str(r[:3]) for r in set(a) ^ set(b)}))[:10]
    return out


def _kept(schema):
    """The rows a player or a moderator would miss, by id."""
    return {t: _ask(schema, "SELECT id FROM %s ORDER BY 1" % t)
            for t in ("players", "matches", "flagged_matches", "seat_evidence_findings")}


def _fill(schema):
    """(findings, those whose first time is not the earlier of their two)."""
    return _ask(schema, "SELECT count(*), count(*) FILTER (WHERE first_found_at IS DISTINCT FROM"
                        " LEAST(computed_at, changed_at)) FROM seat_evidence_findings")[0]


def _moment(schema):
    return _ask(schema, "SELECT applied_at FROM stats_epoch_resets WHERE epoch_key = 'lifetime_other_seat_from'")


def _probed(folder, name):
    """A copy of the file that lists its own locks right before its COMMIT."""
    src = io.open(_sql(name), encoding="utf-8").read()
    assert src.count("\nCOMMIT;") == 1, name
    path = os.path.join(str(folder), name)
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(src.replace("\nCOMMIT;", PROBE + "\nCOMMIT;"))
    return path


def _strongest(out, stood):
    """{table that stood before: its strongest lock}, those above ROW EXCLUSIVE."""
    got = {}
    for table, mode in re.findall(r"^\s*LOCK (\S+) (\S+)\s*$", out, re.M):
        if table in stood and STRENGTH.index(mode) > STRENGTH.index(got.get(table, STRENGTH[0])):
            got[table] = mode
    return {t: m for t, m in got.items() if STRENGTH.index(m) > STRENGTH.index("RowExclusiveLock")}


# -- the two tests -------------------------------------------------------------------

def test_the_eight_go_on_go_on_again_come_off_and_go_on(case, tmp_path):
    seen = {f: {} for f in FILES}
    whole = [_sql(f) for f in FILES]
    probed = [_probed(tmp_path, f) for f in FILES]
    _back_to_main(case)
    main_shape, kept, main_all = _shape(case), _kept(case), _all(case)

    def read(key):
        return lambda name, _out=None: seen[name].__setitem__(key, _ask(case, READS[name][0]))

    def stood(name):
        seen[name]["stood"] = _tables(case)

    def locks(key):
        return lambda name, out: seen[name].__setitem__(key, _strongest(out, seen[name]["stood"]))

    # on, then on again: the files' own bytes, then the same with the lock probe
    first = _go(case, whole, before=read("before"), after=read("after"))
    first_reads, first_shape, first_all = _reads(case), _shape(case), _all(case)
    fill, moment = _fill(case) if _wrong(first, FILES) is None else None, _moment(case)
    again = _go(case, whole)
    again_all = _all(case)
    third = _go(case, probed, before=stood, after=locks("again"))
    third_all = _all(case)
    # off in the noted order, and on once more, from main's shape
    off = _go(case, [_sql(f) for f in ROLLBACKS])
    off_reads, off_shape, off_kept = _reads(case), _shape(case), _kept(case)
    last = _go(case, probed, before=stood, after=locks("first"))
    last_reads, last_shape = _reads(case), _shape(case)

    secs = {f: [("%.2f" % r[4]) for run in (first, again, last) for r in run if r[0] == f] for f in FILES}
    print()
    for f in FILES:
        print("[SET5] %s: seconds first/again/after the rollback %s; before %s; after %s; locks first %s; again %s" % (
            f, "/".join(secs[f]), seen[f].get("before"), seen[f].get("after"), seen[f].get("first"),
            seen[f].get("again")))
    print("[SET5] rollbacks: %s" % "; ".join("%s %.2f s" % (r[0], r[4]) for r in off))
    print("[SET5] all eight: %.2f s; again %.2f s" % (sum(r[4] for r in first), sum(r[4] for r in again)))

    assert _wrong(first, FILES) is None, _wrong(first, FILES)
    assert {f: seen[f]["before"] for f in FILES} == BEFORE       # each read is still "Before" when its own turn comes
    assert {f: seen[f]["after"] for f in FILES} == AFTER == first_reads
    assert fill == (3, 0), "findings, and those with a wrong first time"
    assert _wrong(again, FILES) is None, _wrong(again, FILES)
    assert _wrong(third, FILES) is None, _wrong(third, FILES)
    assert _moved(first_all, again_all) == {} and _moved(first_all, third_all) == {}, "a second run wrote something"
    assert set(_moved(main_all, first_all)) == set(main_all), "the control: the first run must show in every part"

    # main_shape is read after a rollback: what every rollback forgets would stand in both shapes. So the eight's
    # columns on the tables that stood before are counted: main_shape must lack all 17
    was = {name for name, _text in main_shape}
    stood_before = {name.split(".")[0] for name in was if "." in name}
    new = [name.split(".")[0] for name, _text in first_shape if name not in was and name.split(".")[0] in stood_before]
    assert {t: new.count(t) for t in set(new)} == {"matches": 10, "seat_evidence_findings": 5, "flagged_matches": 2}, new

    assert _wrong(off, ROLLBACKS) is None, _wrong(off, ROLLBACKS)
    assert off_reads == ROLLED_BACK
    assert off_shape == main_shape, sorted(set(off_shape) ^ set(main_shape))[:10]
    assert off_kept == kept == _kept(case), "a row was lost"
    assert _wrong(last, FILES) is None, _wrong(last, FILES)
    assert last_reads == AFTER and last_shape == first_shape
    assert _fill(case) == (3, 0) and _moment(case) == moment, "479's first moment must stand"

    assert {f: seen[f]["first"] for f in FILES} == LOCKS_FIRST
    assert {f: seen[f]["again"] for f in FILES} == LOCKS_AGAIN


def test_a_fault_in_the_middle_of_file_five_stops_the_go_there(case, tmp_path):
    src = io.open(_sql(M476), encoding="utf-8").read()
    assert src.count(FAULT_AFTER) == 1
    bad = os.path.join(str(tmp_path), M476)
    with io.open(bad, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(src.replace(FAULT_AFTER, FAULT_AFTER + FAULT))
    _back_to_main(case)
    four = {}

    def before(name):
        if name == M476:
            four.update(_all(case))
    ran = _go(case, [bad if f == M476 else _sql(f) for f in FILES], before=before)
    left, reads = _all(case), _reads(case)
    print("\n[SET5] planted fault: %s" % "; ".join("%s exit %s" % (r[0], r[2]) for r in ran))
    assert [r[0] for r in ran] == list(FILES[:5]) and [r[1] for r in ran] == [True] * 4 + [False]
    _name, _ok, rc, out, _secs = ran[-1]
    assert rc == 3 and "planted fault in the middle of file five" in out and not re.search(r"^COMMIT", out, re.M), out
    assert _moved(four, left) == {}, "the failed file left something"
    assert reads == {f: (AFTER if f in FILES[:4] else BEFORE)[f] for f in FILES}

    # the way on: the whole go again, with the file as it is
    ran = _go(case, [_sql(f) for f in FILES])
    assert _wrong(ran, FILES) is None, _wrong(ran, FILES)
    assert _reads(case) == AFTER and _fill(case) == (3, 0)
