"""The four indexes behind the Cheats tab's reads (cheat_read_indexes.sql).

The first group reads text alone. The second needs a database (the migration
harness's DSN and its rule: missing means a failure, never a silent skip) and
works in a private schema: the tables as the migrations write them, the
migration and its rollback applied to them, and the plans of the reads' own
statements over seeded, analysed tables. No planner setting is changed: a plan
that is forced shows nothing.
"""
import json
import os
import re
import sys
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "api"))

import admin_cheat_page as cp  # noqa: E402
import finding_first_found as fff  # noqa: E402
import seat_evidence as se  # noqa: E402
import test_migration_reruns as reruns  # noqa: E402

NUMBER = "473"          # the one place of this file that holds the migration's number
FILES = {"migration": NUMBER + "_cheat_read_indexes.sql",
         "rollback": "rollback_" + NUMBER + "_cheat_read_indexes.sql"}

GAMES_SEAT = "ix_seat_evidence_games_match"
GAMES_IDENTITY = "ix_identity_clock_games_match"
FIND_MATCH = "ix_seat_evidence_findings_match"
FIND_RULE = "ix_seat_evidence_findings_rule"
# name -> (table, definition), in the order in which the file takes its locks
WANT = {
    GAMES_SEAT: ("seat_evidence_games", "btree (match_id)"),
    GAMES_IDENTITY: ("identity_clock_games", "btree (match_id)"),
    FIND_MATCH: ("seat_evidence_findings", "btree (match_id)"),
    FIND_RULE: ("seat_evidence_findings", "btree (rule_id)"),
}
TABLES = ("seat_evidence_games", "identity_clock_games", "seat_evidence_findings")


def _sql(which):
    return (reruns.SQL_DIR / FILES[which]).read_text(encoding="utf-8")


def _flat(s):
    return " ".join(s.split())


def _without(name):
    """The mutant: the migration with the block that makes `name` taken out."""
    text, n = re.subn(r"  IF NOT '%s' = ANY \(made\) THEN\n.*?\n  END IF;\n" % name, "", _sql("migration"),
                      flags=re.S)
    assert n == 1 and "CREATE INDEX %s " % name not in text
    return text


# -- the text -------------------------------------------------------------------

@pytest.mark.parametrize("which", sorted(FILES))
def test_the_transaction_is_explicit_and_bounded(which):
    stmts = [_flat(s) for s in reruns._top_level_statements(_sql(which))]
    n = len(reruns._391_TIMEOUTS)
    assert stmts[0] == "BEGIN" and stmts[-1] == "COMMIT" and len(stmts) == n + 3, stmts
    assert tuple(stmts[1:1 + n]) == reruns._391_TIMEOUTS
    assert reruns._391_hold_bound(stmts) <= 30.0
    assert reruns._391_commit_waits_locally(stmts)
    assert stmts[-2].startswith({"migration": "DO $", "rollback": "DROP INDEX IF EXISTS "}[which])


@pytest.mark.parametrize("which", sorted(FILES))
def test_the_games_tables_are_locked_before_the_findings_table(which):
    """A worker writes a game's row and then its findings in one transaction;
    a file that takes the tables the other way round can wait for a worker that
    waits for it."""
    (body,) = [s for s in reruns._top_level_statements(_sql(which)) if s.startswith(("DO $", "DROP INDEX"))]
    if which == "migration":
        got = re.findall(r"CREATE INDEX (\w+) ON (\w+) ", body)
    else:
        got = [(n, WANT[n][0]) for n in re.findall(r"\bix_\w+", body)]
    assert got == [(name, table) for name, (table, _d) in WANT.items()]


# -- over a database ------------------------------------------------------------

@pytest.fixture
def pg():
    """Fail, not skip, without a cluster (the harness's own rule)."""
    if reruns.DSN and reruns.asyncpg is not None:
        return
    if reruns.OPTOUT:
        pytest.skip("migration coverage deliberately waived for this run")
    pytest.fail("%s is unset or asyncpg is missing: the indexes were not built" % reruns.DSN_VAR)


def _table(name, table):
    return reruns._one_statement(name, r"CREATE TABLE IF NOT EXISTS %s \(.*?\n\);" % table)


def _prereq():
    """The three tables and what the reads join to them. The lanes' tables and
    flagged_matches are the migrations' own statements; players, matches and
    ranked_series hold only the columns that the statements below name."""
    return "\n".join([
        "CREATE TABLE players (id UUID PRIMARY KEY, steam_id TEXT, display_name TEXT);",
        "CREATE TABLE ranked_series (id UUID PRIMARY KEY);",
        "CREATE TABLE matches (id UUID PRIMARY KEY, player1_id UUID, player2_id UUID, photon_room_id TEXT, "
        "  series_id UUID, is_ranked BOOLEAN, invalidated_at TIMESTAMPTZ, ended_at TIMESTAMPTZ);",
        "CREATE INDEX idx_matches_ended ON matches (ended_at DESC);",
        _table("027_anticheat.sql", "flagged_matches"),
        _table("368_seat_evidence.sql", "seat_evidence"),
        _table("368_seat_evidence.sql", "seat_evidence_games"),
        _table("368_seat_evidence.sql", "seat_evidence_findings"),
        reruns._one_statement("370_card_evidence.sql",
                              r"ALTER TABLE seat_evidence_findings\s+ADD COLUMN IF NOT EXISTS domain [^;]*;"),
        reruns._one_statement("370_card_evidence.sql",
                              r"CREATE UNIQUE INDEX IF NOT EXISTS ux_seat_evidence_findings_domain[^;]*;"),
        _table("372_identity_clock_evidence.sql", "identity_clock_evidence"),
        _table("372_identity_clock_evidence.sql", "identity_clock_games"),
        # the findings reads name 476's column: the whole file, which adds that column and no index
        fff.read()])


REV = "rix000001"
RARE, SITTING = "rixrare", "rixs03"          # made-up rule ids
GAMES = 6000
# Every game has a row in both lanes and two findings of twenty common checks;
# one check has eight findings over all the games; ten sitting checks share two
# thousand. The games end ten minutes apart, so about 41 days of them stand.
SEED = """
INSERT INTO players SELECT md5('p' || i)::uuid, 's' || i, 'made up ' || i FROM generate_series(0, 199) i;
INSERT INTO matches (id, player1_id, player2_id, photon_room_id, is_ranked, ended_at)
SELECT md5('m' || i)::uuid, md5('p' || i %% 200)::uuid, md5('p' || (i * 7 + 1) %% 200)::uuid, 'room' || i, true,
       now() - make_interval(mins => 10 * i)
  FROM generate_series(1, %(games)d) i;
INSERT INTO seat_evidence_games (stable_game_key, pair_lo, pair_hi, match_id, processed_at, evaluated_rev)
SELECT 'k' || photon_room_id, LEAST(player1_id, player2_id), GREATEST(player1_id, player2_id), id, now(), '%(rev)s'
  FROM matches;
INSERT INTO identity_clock_games (stable_game_key, pair_lo, pair_hi, match_id, processed_at, evaluated_rev)
SELECT 'k' || photon_room_id, LEAST(player1_id, player2_id), GREATEST(player1_id, player2_id), id, now(), '%(rev)s'
  FROM matches;
INSERT INTO seat_evidence_findings (scope, dedup_key, rule_id, rules_rev, match_id, details)
SELECT 'game', 'k' || i || '|made|up', 'rixg' || (i + 7 * n) %% 20, '%(rev)s', md5('m' || i)::uuid,
       jsonb_build_object('items', jsonb_build_array(jsonb_build_object('n', i, 'pad', repeat('x', 200))))
  FROM generate_series(1, %(games)d) i, generate_series(0, 1) n;
INSERT INTO seat_evidence_findings (scope, dedup_key, rule_id, rules_rev, match_id)
SELECT 'game', 'k' || 700 * i || '|made|up', '%(rare)s', '%(rev)s', md5('m' || 700 * i)::uuid
  FROM generate_series(1, 8) i;
INSERT INTO seat_evidence_findings (scope, dedup_key, rule_id, rules_rev, match_id)
SELECT 'sitting', 'a' || i || '|b|' || to_char(now() - make_interval(days => i %% 20), 'YYYY-MM-DD'),
       'rixs' || lpad((i %% 10)::text, 2, '0'), '%(rev)s', md5('m' || i)::uuid
  FROM generate_series(1, 2000) i;
ANALYZE players; ANALYZE matches; ANALYZE seat_evidence_games; ANALYZE identity_clock_games;
ANALYZE seat_evidence_findings;
""" % {"games": GAMES, "rev": REV, "rare": RARE}


async def _over(steps, seed=False):
    """`steps(conn)` in a private schema holding _prereq()'s tables."""
    schema = "mcri_%s" % uuid.uuid4().hex[:10]
    conn = await reruns.asyncpg.connect(reruns.DSN)
    try:
        await conn.execute('CREATE SCHEMA "%s"' % schema)
        await conn.execute('SET search_path TO "%s"' % schema)
        await conn.execute(_prereq())
        if seed:
            await conn.execute(SEED)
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


async def _indexes(conn):
    """{name: (table, definition from its method on, valid, unique, oid)} of the schema."""
    rows = await conn.fetch("""
        SELECT c.relname, t.relname AS on_table, pg_get_indexdef(i.indexrelid) AS def, i.indisvalid, i.indisunique,
               c.oid::text AS oid
          FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid JOIN pg_class t ON t.oid = i.indrelid
          JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = current_schema()""")
    return {r["relname"]: (r["on_table"], r["def"].split(" USING ", 1)[1], r["indisvalid"], r["indisunique"],
                           r["oid"]) for r in rows}


def _made(before, after):
    """The indexes `after` has and `before` had not, as WANT writes them."""
    assert all(valid and not unique for n, (_t, _d, valid, unique, _o) in after.items() if n not in before)
    return {n: v[:2] for n, v in after.items() if n not in before}


def test_the_file_makes_exactly_the_four_and_a_second_run_makes_nothing(pg):
    async def go(conn):
        before = await _indexes(conn)
        await conn.execute(_sql("migration"))
        once = await _indexes(conn)
        await conn.execute(_sql("migration"))
        return before, once, await _indexes(conn)
    before, once, twice = reruns._run(_over(go))
    assert _made(before, once) == WANT
    assert {n: once[n] for n in before} == before
    assert twice == once                  # the oids too: nothing was made again


def test_the_rollback_removes_exactly_the_four_and_runs_twice(pg):
    async def go(conn):
        await conn.execute("CREATE INDEX ix_neighbour ON seat_evidence_findings (computed_at)")
        before = await _indexes(conn)
        await conn.execute(_sql("migration"))
        made = _made(before, await _indexes(conn))
        await conn.execute(_sql("rollback"))
        once = await _indexes(conn)
        await conn.execute(_sql("rollback"))
        return before, made, once, await _indexes(conn)
    before, made, once, twice = reruns._run(_over(go))
    assert made == WANT and "ix_neighbour" in before
    assert once == before and twice == before


@pytest.mark.parametrize("name", list(WANT))
def test_a_standing_index_without_the_mark_stops_the_file(pg, name):
    """The same table and columns, so only the missing mark can refuse it."""
    table, definition = WANT[name]

    async def go(conn):
        await conn.execute("CREATE INDEX %s ON %s USING %s" % (name, table, definition))
        before = await _indexes(conn)
        try:
            await conn.execute(_sql("migration"))
            said = None
        except reruns.asyncpg.PostgresError as ex:
            said = str(ex)
            await conn.execute("ROLLBACK")
        return said, before, await _indexes(conn)
    said, before, after = reruns._run(_over(go))
    assert said == "cheat read indexes: a name this file creates already stands without its mark: " + name
    assert after == before


def test_a_second_run_waits_for_no_writer(pg):
    async def go(conn):
        await conn.execute(_sql("migration"))
        schema = await conn.fetchval("SELECT current_schema()")
        holder = await reruns.asyncpg.connect(reruns.DSN)
        waited = {}
        try:
            await holder.execute('SET search_path TO "%s"' % schema)
            await holder.execute("BEGIN; LOCK TABLE %s IN ROW EXCLUSIVE MODE" % ", ".join(TABLES))
            for table in TABLES:          # the control: a CREATE INDEX does wait for this holder
                try:
                    await conn.execute("BEGIN; SET LOCAL lock_timeout = '300ms'; "
                                       "CREATE INDEX ix_control ON %s (match_id); ROLLBACK" % table)
                    waited[table] = None
                except reruns.asyncpg.PostgresError as ex:
                    waited[table] = type(ex).__name__
                    await conn.execute("ROLLBACK")
            await conn.execute(_sql("migration"))
        finally:
            await holder.close()
        return waited
    assert reruns._run(_over(go)) == {t: "LockNotAvailableError" for t in TABLES}


# -- the plans --------------------------------------------------------------------

_BIND = re.compile(r"(?<![:\w]):([A-Za-z_]\w*)")
_MATCH = "'%s'" % uuid.UUID("00000000-0000-0000-0000-000000000000")      # replaced by a seeded match's id
_WINDOW = {"since": "now() - interval '30 days'", "now": "now()", "rev": "'%s'" % REV}
_ONE_GAME = {"mid": _MATCH, "id": _MATCH, "rev": "'%s'" % REV, "lim": "200"}
_ONE_RULE = dict(_WINDOW, rules="'{%s}'" % RARE, not_rules="NULL", before="NULL", pid="NULL", flags_only="false",
                 own="'{}'", lim="51")

# read -> (the index it is made for, the statement the read sends, its binds as literals)
PLANS = {
    "a game's findings": (FIND_MATCH, cp.GAME_FINDINGS_SQL, _ONE_GAME),
    "the count of a game's findings": (FIND_MATCH, cp.GAME_FINDINGS_TOTAL_SQL, _ONE_GAME),
    "the findings of one check": (FIND_RULE, cp.FINDINGS_SQL, _ONE_RULE),
    "the findings that can name a player": (FIND_RULE, cp.CHEATS_NAMED_SQL, _ONE_RULE),
    "a game's seat row": (GAMES_SEAT, cp._judged_game_sql("seat"), _ONE_GAME),
    "a game's identity row": (GAMES_IDENTITY, cp._judged_game_sql("identity_clock"), _ONE_GAME),
}
# The sitting pass that judges its whole window on every run takes away what a
# rule no longer names, rule by rule; the case is here once that statement is.
SITTING_OWN = "one sitting rule's own findings"
if hasattr(se, "_SITTING_NOT_PRODUCED"):
    PLANS[SITTING_OWN] = (
        FIND_RULE, se._SITTING_NOT_PRODUCED.text, {"rid": "'%s'" % SITTING, "days_back": "6", "produced": "'{}'"})
# That statement is no read of the page. It names the scope and the rule, so the
# table's unique key (scope, dedup_key, rule_id) serves it too, over the entries
# of all sitting rules; which of the two is cheaper hangs on the rows. Either is
# good for it, a walk of the whole table is not. Every other read has its own
# index alone.
ONCE = "seat_evidence_findings_once"
ALSO_GOOD = {SITTING_OWN: {ONCE}}


def _over_a_good_index(read, names, made):
    """Is the plan with the index names `names` a good one, when the indexes `made` stand?"""
    own = PLANS[read][0]
    if read in ALSO_GOOD:                 # one table: no other index beside a good one, and no plan without any
        return bool(names) and names <= ALSO_GOOD[read] | ({own} & set(made))
    return (own in names) is (own in made)


def _index_names(node):
    out = {node["Index Name"]} if "Index Name" in node else set()
    for child in node.get("Plans", ()):
        out |= _index_names(child)
    return out


async def _plan(conn, read):
    """(the names of the indexes the plan of `read` uses, the plan as text)."""
    _index, sql, binds = PLANS[read]
    match = await conn.fetchval("SELECT id FROM matches WHERE photon_room_id = 'room3000'")
    sql = _BIND.sub(lambda m: binds[m.group(1)], sql).replace(_MATCH, "'%s'" % match)
    raw = await conn.fetchval("EXPLAIN (FORMAT JSON) " + sql)
    plan = json.loads(raw) if isinstance(raw, str) else raw
    return _index_names(plan[0]["Plan"]), json.dumps(plan, indent=1)


def test_every_index_has_a_read_it_is_made_for():
    assert {index for index, _s, _b in PLANS.values()} == set(WANT)


def test_each_read_is_planned_over_its_index(pg):
    async def go(conn):
        bare = {read: await _plan(conn, read) for read in PLANS}
        await conn.execute(_sql("migration"))
        return bare, {read: await _plan(conn, read) for read in PLANS}
    bare, got = reruns._run(_over(go, seed=True))
    for read in PLANS:
        assert not bare[read][0] & set(WANT), read
        assert _over_a_good_index(read, got[read][0], WANT), "%s: %s" % (read, got[read][1])


@pytest.mark.parametrize("name", list(WANT))
def test_the_file_without_one_index_is_seen_by_the_catalog_and_by_its_plans(pg, name):
    """The mutant of each index, run: its block is taken out of the file."""
    async def go(conn):
        before = await _indexes(conn)
        await conn.execute(_without(name))
        return _made(before, await _indexes(conn)), {read: await _plan(conn, read) for read in PLANS}
    made, plans = reruns._run(_over(go, seed=True))
    assert made == {n: v for n, v in WANT.items() if n != name}
    for read in PLANS:
        assert _over_a_good_index(read, plans[read][0], made), "%s: %s" % (read, plans[read][1])


def test_the_sitting_statement_costs_no_more_than_over_the_rule_index(pg, capsys):
    """The plan the server takes with every index standing, against the one it
    takes when the unique key is out of its reach: the constraint is dropped in
    a transaction that plans the statement and is rolled back. Both costs are
    printed; the server calls two plans equal within one part in a hundred."""
    async def go(conn):
        await conn.execute(_sql("migration"))
        before = await _indexes(conn)
        free = await _plan(conn, SITTING_OWN)
        await conn.execute("BEGIN")
        await conn.execute("ALTER TABLE seat_evidence_findings DROP CONSTRAINT " + ONCE)
        held = await _plan(conn, SITTING_OWN)
        await conn.execute("ROLLBACK")
        return before, free, held, await _indexes(conn)
    before, free, held, after = reruns._run(_over(go, seed=True))
    assert after == before and ONCE in after          # the oids too: the constraint stands as it stood
    assert _over_a_good_index(SITTING_OWN, free[0], WANT), free[1]
    assert held[0] == {FIND_RULE}, held[1]
    cost, rows = zip(*[(top["Total Cost"], top["Plans"][0]["Plan Rows"])
                       for top in (json.loads(text)[0]["Plan"] for _names, text in (free, held))])
    with capsys.disabled():
        print("\nPLAN COSTS of the sitting statement: free choice %s cost %s rows %s; without %s %s cost %s rows %s"
              % (sorted(free[0]), cost[0], rows[0], ONCE, sorted(held[0]), cost[1], rows[1]))
    assert cost[0] <= cost[1] * 1.01 and rows[0] == rows[1]
