"""Migration 472 (findings and flags of 2v2 and FFA games).

The four rerun cases and the lock cases of 472 stand in
test_migration_reruns.py. Here: what the file lets in and what it refuses,
the ORM beside it, and its rollback. The first group reads text alone; the
second needs a database (the harness's DSN and its rule: missing means a
failure, never a silent skip).
"""
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "api"))

import test_migration_reruns as reruns  # noqa: E402

FILES = {"migration": "472_cheat_modes.sql", "rollback": "rollback_472_cheat_modes.sql"}
DOMAIN = "seat_evidence_findings_domain"


def _sql(which):
    return (reruns.SQL_DIR / FILES[which]).read_text(encoding="utf-8")


def _flat(s):
    return " ".join(s.split())


# -- the text -------------------------------------------------------------------

@pytest.mark.parametrize("which", sorted(FILES))
def test_the_transaction_is_explicit_and_bounded(which):
    stmts = [_flat(s) for s in reruns._top_level_statements(_sql(which))]
    n = len(reruns._391_TIMEOUTS)
    assert stmts[0] == "BEGIN" and stmts[-1] == "COMMIT"
    assert tuple(stmts[1:1 + n]) == reruns._391_TIMEOUTS
    assert reruns._391_hold_bound(stmts) <= reruns._391_HOLD_BOUND_S
    assert reruns._391_commit_waits_locally(stmts)
    # one statement holds every lock, right before COMMIT
    (block,) = stmts[1 + n:-1]
    assert block.startswith("DO $") and "CREATE TABLE" not in block


def test_the_domain_check_is_judged_by_what_it_says():
    """390 run again puts back a check of the same name without 'mode'; a guard
    on the name alone would leave it there."""
    body = _flat(_sql("migration"))
    at = body.index("conname = '%s'" % DOMAIN)
    assert "position('''mode''' IN pg_get_constraintdef(oid)) > 0" in body[at:at + 160]


def _check_text(sql, name):
    """One check's expression in the migration, parentheses balanced."""
    at = sql.index("ADD CONSTRAINT %s" % name)
    i = sql.index("CHECK", at) + len("CHECK")
    i = sql.index("(", i)
    depth, j = 0, i
    while True:
        depth += {"(": 1, ")": -1}.get(sql[j], 0)
        j += 1
        if not depth:
            return re.sub(r"\s+", "", sql[i + 1:j - 1])


def test_the_orm_says_what_the_migration_says():
    import models
    sql = "\n".join(ln for ln in _sql("migration").splitlines() if not ln.lstrip().startswith("--"))
    for cls, names in ((models.SeatEvidenceFinding, (DOMAIN, "seat_evidence_findings_mode")),
                       (models.FlaggedMatch, ("flagged_matches_one_game",))):
        have = {c.name: re.sub(r"\s+", "", str(c.sqltext)) for c in cls.__table__.constraints
                if getattr(c, "sqltext", None) is not None}
        for name in names:
            assert have[name] == _check_text(sql, name), name
    f = models.SeatEvidenceFinding.__table__.c
    assert (f.mode.nullable, f.mode.default.arg, str(f.mode.server_default.arg), f.mode.type.length) == \
        (False, "1v1", "1v1", 8)
    assert "ADD COLUMN mode VARCHAR(8) NOT NULL DEFAULT '1v1'" in _flat(sql)
    assert (f.domain.default.arg, str(f.domain.server_default.arg)) == ("seat", "seat")
    assert f.game_id.nullable and not f.game_id.foreign_keys
    g = models.FlaggedMatch.__table__.c
    assert g.match_id.nullable and g.team_match_id.nullable and g.ffa_match_id.nullable
    assert [fk.ondelete for fk in g.team_match_id.foreign_keys] == ["CASCADE"]


# -- over a database ------------------------------------------------------------

@pytest.fixture
def pg():
    """Fail, not skip, without a cluster (the harness's own rule)."""
    if reruns.DSN and reruns.asyncpg is not None:
        return
    if reruns.OPTOUT:
        pytest.skip("migration coverage deliberately waived for this run")
    pytest.fail("%s is unset or asyncpg is missing: 472 was not applied" % reruns.DSN_VAR)


M = "00000000-0000-4000-8000-000000000472"
T = "00000000-0000-4000-8000-0000000472a2"
F = "00000000-0000-4000-8000-0000000472af"

_FLAG = ("INSERT INTO flagged_matches (match_id, team_match_id, ffa_match_id, player_steam_ids, flag_reason) "
         "VALUES (%s, %s, %s, ARRAY['76561199000000472'], 'review')")
_FIND = ("INSERT INTO seat_evidence_findings (scope, domain, mode, game_id, match_id, dedup_key, rule_id, rules_rev) "
         "VALUES ('%s', '%s', '%s', %s, %s, '%s' || gen_random_uuid(), 'R9', 'r')")


def _q(v):
    return "NULL" if v is None else "'%s'" % v


def _find(scope, domain, mode, game, match, key=None):
    """An INSERT of a finding; a mode's row has a day's key unless `key` says another."""
    return _FIND % (scope, domain, mode, game, match, key or ("mode " if domain == "mode" else "k"))


# statement -> the check that refuses it, or None when it stands
CASES = {
    "a flag of a 1v1 match": (_FLAG % (_q(M), "NULL", "NULL"), None),
    "a flag of a 2v2 match": (_FLAG % ("NULL", _q(T), "NULL"), None),
    "a flag of an FFA match": (_FLAG % ("NULL", "NULL", _q(F)), None),
    "a flag of no game": (_FLAG % ("NULL", "NULL", "NULL"), "flagged_matches_one_game"),
    "a flag of two games": (_FLAG % (_q(M), _q(T), "NULL"), "flagged_matches_one_game"),
    "a flag of a 2v2 match that is not there": (_FLAG % ("NULL", _q(F), "NULL"),
                                               "flagged_matches_team_match_id_fkey"),
    "a flag of an FFA match that is not there": (_FLAG % ("NULL", "NULL", _q(T)),
                                                "flagged_matches_ffa_match_id_fkey"),
    "a 1v1 finding": (_find("sitting", "seat", "1v1", "NULL", _q(M)), None),
    "a combat finding": (_find("game", "combat", "1v1", "NULL", "NULL"), None),
    "a 2v2 finding": (_find("sitting", "mode", "2v2", _q(T), "NULL"), None),
    "an FFA finding": (_find("sitting", "mode", "ffa", _q(F), "NULL"), None),
    "a mode finding with a match id": (_find("sitting", "mode", "2v2", _q(T), _q(M)),
                                       "seat_evidence_findings_mode"),
    "a mode finding of no game": (_find("sitting", "mode", "2v2", "NULL", "NULL"),
                                  "seat_evidence_findings_mode"),
    "a mode finding in the seat domain": (_find("sitting", "seat", "2v2", _q(T), "NULL"),
                                          "seat_evidence_findings_mode"),
    "a 1v1 finding in the mode domain": (_find("sitting", "mode", "1v1", "NULL", "NULL"),
                                         "seat_evidence_findings_mode"),
    "a 1v1 finding with a game id": (_find("sitting", "seat", "1v1", _q(T), "NULL"),
                                     "seat_evidence_findings_mode"),
    "a finding of a mode not judged": (_find("sitting", "mode", "1v2", _q(T), "NULL"),
                                       "seat_evidence_findings_mode"),
    "a pair of a 2v2 game": (_find("game", "mode", "2v2", _q(T), "NULL", "pair "), None),
    "a pair of an FFA game": (_find("game", "mode", "ffa", _q(F), "NULL", "pair "), None),
    "a day's key on a game's finding": (_find("game", "mode", "2v2", _q(T), "NULL", "mode "),
                                        "seat_evidence_findings_mode"),
    "a pair's key on a day's finding": (_find("sitting", "mode", "2v2", _q(T), "NULL", "pair "),
                                        "seat_evidence_findings_mode"),
    "a mode finding with a key of neither kind": (_find("sitting", "mode", "2v2", _q(T), "NULL", "k"),
                                                  "seat_evidence_findings_mode"),
}


async def _over(steps):
    """`steps(conn)` over a private schema holding 472's prerequisites, a 2v2
    match and an FFA match."""
    import uuid
    schema = "m472x_%s" % uuid.uuid4().hex[:10]
    conn = await reruns.asyncpg.connect(reruns.DSN)
    try:
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        await conn.execute('SET search_path TO "%s"' % schema)
        await conn.execute(reruns.PREREQ["472"])
        await conn.execute("INSERT INTO team_matches (id) VALUES ('%s'); "
                           "INSERT INTO ffa_matches (id) VALUES ('%s')" % (T, F))
        return await steps(conn)
    finally:
        try:
            await conn.execute("ROLLBACK")
        except Exception:                 # no transaction was open
            pass
        try:
            await conn.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await conn.close()


async def _refused_by(conn, statement):
    try:
        await conn.execute(statement)
        return None
    except reruns.asyncpg.PostgresError as ex:
        return ex.constraint_name or type(ex).__name__


def test_what_472_lets_in_and_what_it_refuses(pg):
    async def go(conn):
        await conn.execute(_sql("migration"))
        return {name: await _refused_by(conn, sql) for name, (sql, _want) in CASES.items()}
    got = reruns._run(_over(go))
    assert got == {name: want for name, (_sql_text, want) in CASES.items()}


def test_with_a_check_of_472_dropped_the_table_above_is_wrong(pg):
    """The control: each of the two checks is what refuses its rows, and nothing else is."""
    async def go(conn):
        await conn.execute(_sql("migration"))
        out = {}
        for table, check in (("flagged_matches", "flagged_matches_one_game"),
                             ("seat_evidence_findings", "seat_evidence_findings_mode")):
            await conn.execute("BEGIN; ALTER TABLE %s DROP CONSTRAINT %s" % (table, check))
            out[check] = []
            for name, (sql, want) in CASES.items():
                if want == check:
                    await conn.execute("SAVEPOINT c")
                    out[check].append((name, await _refused_by(conn, sql)))
                    await conn.execute("ROLLBACK TO c")
            await conn.execute("ROLLBACK")
        return out
    got = reruns._run(_over(go))
    assert {k: len(v) for k, v in got.items()} == {"flagged_matches_one_game": 2, "seat_evidence_findings_mode": 9}
    assert all(refused is None for rows in got.values() for _name, refused in rows), got


# the check with one part of its key and scope pair bent -> the cases it then answers otherwise
BENT = {
    "a day alone, as it first stood": (" OR (scope = 'game' AND dedup_key LIKE 'pair %')", "",
                                       {"a pair of a 2v2 game", "a pair of an FFA game"}),
    "a game's finding with any key": ("(scope = 'game' AND dedup_key LIKE 'pair %')", "(scope = 'game')",
                                      {"a day's key on a game's finding"}),
    "a day's finding with any key": ("(scope = 'sitting' AND dedup_key LIKE 'mode %')", "(scope = 'sitting')",
                                     {"a pair's key on a day's finding", "a mode finding with a key of neither kind"}),
}


@pytest.mark.parametrize("name", list(BENT))
def test_a_check_that_reads_scope_and_key_apart_is_seen(pg, name):
    old, new, wrong = BENT[name]
    assert _sql("migration").count(old) == 1

    async def go(conn):
        await conn.execute(_sql("migration").replace(old, new))
        return {case for case, (sql, want) in CASES.items() if await _refused_by(conn, sql) != want}
    assert reruns._run(_over(go)) == wrong


def test_the_rows_that_stood_read_as_1v1(pg):
    async def go(conn):
        await conn.execute(_sql("migration"))
        return await conn.fetch("SELECT mode, game_id, domain FROM seat_evidence_findings ORDER BY domain")
    rows = reruns._run(_over(go))
    assert [tuple(r) for r in rows] == [("1v1", None, "card"), ("1v1", None, "seat")]


def test_a_deleted_game_takes_its_flag_with_it(pg):
    async def go(conn):
        await conn.execute(_sql("migration"))
        await conn.execute(CASES["a flag of a 2v2 match"][0])
        await conn.execute(CASES["a flag of an FFA match"][0])
        before = await conn.fetchval("SELECT count(*) FROM flagged_matches")
        await conn.execute("DELETE FROM team_matches; DELETE FROM ffa_matches")
        return before, await conn.fetchval("SELECT count(*) FROM flagged_matches")
    assert reruns._run(_over(go)) == (3, 1)


def test_472_puts_the_domain_check_right_after_390_ran_again(pg):
    again = reruns._one_statement(
        "390_combat_evidence.sql",
        r"ALTER TABLE seat_evidence_findings DROP CONSTRAINT IF EXISTS seat_evidence_findings_domain;.*?"
        r"ADD CONSTRAINT seat_evidence_findings_domain [^;]*;")

    async def go(conn):
        await conn.execute(_sql("migration"))
        await conn.execute(again)
        between = await _refused_by(conn, CASES["a 2v2 finding"][0])
        await conn.execute(_sql("migration"))
        return between, await _refused_by(conn, CASES["a 2v2 finding"][0])
    assert reruns._run(_over(go)) == (DOMAIN, None)


async def _shape(conn):
    return [tuple(r) for r in await conn.fetch("""
        SELECT c.relname || '.' || a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull
          FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
         WHERE c.relnamespace = to_regnamespace(current_schema()) AND c.relkind = 'r'
           AND a.attnum > 0 AND NOT a.attisdropped
        UNION ALL
        SELECT 'constraint ' || conname, pg_get_constraintdef(oid), false FROM pg_constraint
         WHERE connamespace = to_regnamespace(current_schema())
        UNION ALL
        SELECT 'index ' || indexname, replace(indexdef, current_schema(), ''), false FROM pg_indexes
         WHERE schemaname = current_schema()
        ORDER BY 1, 2""")]


def test_the_rollback_restores_the_shape_and_keeps_every_1v1_row(pg):
    async def go(conn):
        before = await _shape(conn)
        await conn.execute(_sql("migration"))
        assert await _shape(conn) != before
        await conn.execute(CASES["a 2v2 finding"][0])
        await conn.execute(CASES["a pair of an FFA game"][0])
        await conn.execute(_sql("rollback"))
        once = await _shape(conn)
        await conn.execute(_sql("rollback"))
        return (before, once, await _shape(conn),
                await conn.fetchval("SELECT count(*) FROM seat_evidence_findings"),
                await conn.fetchval("SELECT count(*) FROM flagged_matches"))
    before, once, twice, findings, flags = reruns._run(_over(go))
    assert once == before and twice == before
    assert (findings, flags) == (2, 1)


def test_the_rollback_stops_while_a_flag_of_a_mode_stands(pg):
    async def go(conn):
        await conn.execute(_sql("migration"))
        await conn.execute(CASES["a flag of an FFA match"][0])
        await conn.execute(CASES["an FFA finding"][0])
        try:
            await conn.execute(_sql("rollback"))
            said = None
        except reruns.asyncpg.PostgresError as ex:
            said = str(ex)
            await conn.execute("ROLLBACK")
        return (said, await conn.fetchval("SELECT count(*) FROM flagged_matches"),
                await conn.fetchval("SELECT count(*) FROM seat_evidence_findings WHERE mode = 'ffa'"))
    said, flags, findings = reruns._run(_over(go))
    assert said and "1 flag(s) name a game of a mode" in said
    assert (flags, findings) == (2, 1)


def test_the_rollback_runs_after_the_older_rollbacks_dropped_the_findings_table(pg):
    async def go(conn):
        await conn.execute(_sql("migration"))
        await conn.execute("DROP TABLE seat_evidence_findings")
        await conn.execute(_sql("rollback"))
        return await conn.fetchval("SELECT count(*) FROM pg_attribute WHERE attrelid = 'flagged_matches'::regclass "
                                   "AND attname IN ('team_match_id', 'ffa_match_id') AND NOT attisdropped")
    assert reruns._run(_over(go)) == 0
