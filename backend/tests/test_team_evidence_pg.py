"""Team-game evidence against a real PostgreSQL 16 (slice A1, migration 440):
the migration whole twice, back and again, and a runner stopped before its
COMMIT; the first-record rule, the retry decided by canon_digest, the
conflict stamp, the hourly cap per seat and kind and its one step under the
seat's lock, the slot rows; and the five routes' answers through main.

One case schema per module run, built as seat_evidence_pg builds its own:
every numbered migration replayed with 440 held out, the ORM, then 440 WHOLE
as its first apply. The stopped-runner case makes a throwaway schema of its
own (one players table) and drops it at its end, as the house's 391 case does.

CF_TEST_PG_DSN names the lane database; CF_TEST_PG_OPTOUT=1 waives the live
cases deliberately (cf_pg.require_live_pg: unset and not waived, they FAIL).
The tally case at the end reads no database."""

import asyncio
import contextlib
import io
import json
import os
import sys
import time
import types
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import cf_pg  # noqa: E402
import ladder_pg_harness as harness  # noqa: E402
import main  # noqa: E402
import models  # noqa: E402
import team_evidence as te  # noqa: E402
import team_evidence_fixtures as fx  # noqa: E402

M440 = os.path.join(cf_pg.SQL_DIR, "440_team_evidence.sql")
R440 = os.path.join(cf_pg.SQL_DIR, "rollback_440_team_evidence.sql")
M475 = os.path.join(cf_pg.SQL_DIR, "475_team_evidence_games.sql")
M522 = os.path.join(cf_pg.SQL_DIR, "522_team_evidence_on.sql")
R522 = os.path.join(cf_pg.SQL_DIR, "rollback_522_team_evidence_on.sql")
TABLES = ("team_evidence", "team_evidence_others")
SWITCH_SQL = "SELECT value FROM runtime_settings WHERE key = 'team_evidence_accept'"


def _read(path):
    return io.open(path, encoding="utf-8").read()


async def _fingerprint(conn):
    out = {}
    out["columns"] = await conn.fetch(
        "SELECT table_name, column_name, data_type, character_maximum_length, is_nullable, "
        "column_default FROM information_schema.columns WHERE table_schema = current_schema() "
        "AND table_name = ANY($1::text[]) ORDER BY 1, 2", list(TABLES))
    out["constraints"] = await conn.fetch(
        "SELECT c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c "
        "JOIN pg_class t ON t.oid = c.conrelid WHERE c.connamespace = current_schema()::regnamespace "
        "AND t.relname = ANY($1::text[]) ORDER BY 1", list(TABLES))
    out["indexes"] = await conn.fetch(
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema() "
        "AND tablename = ANY($1::text[]) ORDER BY 1", list(TABLES))
    return {k: [tuple(r) for r in v] for k, v in out.items()}


async def _build(c):
    saved = cf_pg.HELD_OUT
    cf_pg.HELD_OUT = frozenset(saved | {os.path.basename(M440), os.path.basename(M475)})
    try:
        await cf_pg.build(c)
    finally:
        cf_pg.HELD_OUT = saved
    present = await c.conn.fetchval(
        "SELECT count(*) FROM pg_tables WHERE schemaname = current_schema() "
        "AND tablename = ANY($1::text[])", list(TABLES))
    assert present == 0, "a team-evidence table existed before 440's first apply"
    await c.conn.execute(_read(M440))
    first = await _fingerprint(c.conn)
    seeded = await c.conn.fetchval(SWITCH_SQL)
    # the lane is turned on, as an operator does it: the second apply must
    # keep that, and the cases below run with it
    await c.conn.execute("UPDATE runtime_settings SET value = '1' WHERE key = 'team_evidence_accept'")
    await c.conn.execute(_read(M440))
    kept = await c.conn.fetchval(SWITCH_SQL)
    again = await _fingerprint(c.conn)
    await c.conn.execute(_read(R440))
    gone = await c.conn.fetchval(
        "SELECT count(*) FROM pg_tables WHERE schemaname = current_schema() "
        "AND tablename = ANY($1::text[])", list(TABLES))
    await c.conn.execute(_read(M440))
    back = await _fingerprint(c.conn)
    # 475 stands on 440's table and refuses without it, so it was held out too; the routes meet it here
    await c.conn.execute(_read(M475))
    # whatever the snapshots say, the route cases need the switch on
    await c.conn.execute("INSERT INTO runtime_settings (key, value) VALUES ('team_evidence_accept', '1') "
                         "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value")
    return types.SimpleNamespace(first=first, again=again, gone=gone, back=back, seeded=seeded, kept=kept)


@contextlib.asynccontextmanager
async def _case(prefix="tev"):
    async with harness.CaseSchema(cf_pg.DSN, prefix) as c:
        snaps = await _build(c)
        await c.seal()
        engine = harness.bound_engine(cf_pg.DSN, c.schema)
        try:
            yield c, async_sessionmaker(engine, expire_on_commit=False), snaps
        finally:
            await engine.dispose()


@pytest.fixture(scope="module")
def live():
    cf_pg.require_live_pg()
    loop = asyncio.new_event_loop()
    cm = _case()
    c, sm, snaps = loop.run_until_complete(cm.__aenter__())
    try:
        yield types.SimpleNamespace(run=loop.run_until_complete, case=c, sm=sm, snaps=snaps)
    finally:
        loop.run_until_complete(cm.__aexit__(None, None, None))
        loop.close()


@pytest.fixture
def signing(monkeypatch):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", fx.KEY)


# Synthetic 16-digit ids per case (no Steam account has 16 digits).
def _ids(case_no, n):
    return ["10000000000%02d%03d" % (case_no, i) for i in range(n)]


async def _players(sm, *steams):
    ids = {}
    async with sm() as db:
        for s in steams:
            ids[s] = (await main.get_or_create_player(db, s, "Seat " + s[-3:])).id
        await db.commit()
    return ids


async def _rows(sm, sql, **p):
    async with sm() as db:
        return (await db.execute(text(sql), p)).mappings().all()


async def _scalar(sm, sql, **p):
    async with sm() as db:
        return (await db.execute(text(sql), p)).scalar()


def _env(kind, mode, rec, seat, others, key):
    b = fx.body(kind, mode, rec, seat=seat, others_=others, key=key)
    return te.parse_team_envelope(b, kind)


async def _store_in(db, env, ids):
    try:
        return 200, await te.store_team_record(db, env, te.parse_team_record(env), ids[env["seat"]],
                                          [ids.get(o) for o in env["others"]])
    except te.TeamRefused as r:
        return r.status, te.answer_body(r)


async def _store(sm, env, ids):
    async with sm() as db:
        return await _store_in(db, env, ids)


def _count_key(key):
    return "SELECT count(*) FROM team_evidence WHERE evidence_key = '%s'" % key


# -- the migration ---------------------------------------------------------------------

def test_migration_440_applies_twice_rolls_back_and_applies_again_identically(live):
    s = live.snaps
    assert s.first["columns"] and s.first["constraints"] and s.first["indexes"]
    assert s.again == s.first
    assert s.gone == 0
    assert s.back == s.first
    names = {c[0] for c in s.first["constraints"]}
    assert {"team_evidence_seat_player_id_fkey", "team_evidence_others_other_player_id_fkey"} <= names


def test_440_lands_the_switch_off_and_keeps_the_value_an_operator_set(live):
    """After the first apply the row reads '0'; set to '1', it still reads
    '1' after the second apply."""
    assert te.SWITCH == "team_evidence_accept"
    assert (live.snaps.seeded, live.snaps.kept) == ("0", "1")


async def _440_stopped_before_commit():
    """Run 440 up to (not including) COMMIT in a throwaway schema with one
    players row and an empty runtime_settings, then leave the runner idle as a stopped runner would. The
    runner's session defaults are unbounded first, so only the file's own
    SET LOCAL lines can end it. Returns the settings inside the runner's
    transaction, whether players was held right after the stop, the seconds
    until another session's UPDATE of players went through (None when it
    did not within 30 s), what the runner's next statement met, the
    team-evidence tables left, and the row's counter."""
    import asyncpg
    sql = _read(M440)
    head = sql[:sql.rindex("\nCOMMIT;")]
    schema = "m440i_%s" % uuid.uuid4().hex[:10]
    pid = str(uuid.uuid4())
    other = await asyncpg.connect(cf_pg.DSN)
    runner = await asyncpg.connect(cf_pg.DSN)
    try:
        await other.execute('CREATE SCHEMA "%s"' % schema)
        await other.execute('SET search_path TO "%s"' % schema)
        await runner.execute('SET search_path TO "%s"' % schema)
        await other.execute("CREATE TABLE players (id uuid PRIMARY KEY, n int NOT NULL DEFAULT 0)")
        await other.execute("INSERT INTO players (id) VALUES ('%s')" % pid)
        await other.execute("CREATE TABLE runtime_settings (key varchar(64) PRIMARY KEY, value text NOT NULL)")
        for name in ("lock_timeout", "statement_timeout", "idle_in_transaction_session_timeout"):
            await runner.execute("SET %s = 0" % name)
        await runner.execute("SET synchronous_commit = on")
        await runner.execute(head)
        settings = {name: await runner.fetchval("SHOW %s" % name)
                    for name in ("lock_timeout", "idle_in_transaction_session_timeout",
                                 "statement_timeout", "synchronous_commit")}
        stopped = time.monotonic()
        update = "UPDATE players SET n = n + 1 WHERE id = '%s'" % pid
        try:
            await other.execute("BEGIN; SET LOCAL lock_timeout = '1s'; %s; ROLLBACK;" % update)
            held = False
        except asyncpg.exceptions.LockNotAvailableError:
            held = True
            await other.execute("ROLLBACK")
        try:
            await other.execute("BEGIN; SET LOCAL lock_timeout = '30s'; %s; COMMIT;" % update)
            through = time.monotonic() - stopped
        except asyncpg.exceptions.LockNotAvailableError:
            through = None
            await other.execute("ROLLBACK")
        try:
            await runner.fetchval("SELECT 1")
            runner_next = "answered"
        except Exception as ex:   # noqa: BLE001 -- its kind is the result
            runner_next = type(ex).__name__
        tables = await other.fetchval(
            "SELECT count(*) FROM pg_tables WHERE schemaname = $1 AND tablename LIKE 'team_evidence%'",
            schema)
        n = await other.fetchval("SELECT n FROM players WHERE id = $1", uuid.UUID(pid))
        return settings, held, through, runner_next, tables, n
    finally:
        try:
            await runner.close()
        except Exception:   # noqa: BLE001
            pass
        try:
            await other.execute('DROP SCHEMA IF EXISTS "%s" CASCADE' % schema)
        finally:
            await other.close()


def test_440_stopped_before_commit_lets_a_write_of_players_through_within_30_s(live):
    """The stated holding bound, statement 25 s + idle 5 s = 30 s: a runner
    stopped after the DO block (its keys to players added) holds players at
    first (a 1 s wait for the row fails), and another session's UPDATE of a
    players row then goes through within 30 s of the stop, because the
    server ends the idle runner and its transaction rolls back (no table
    left). Without the idle line the runner keeps players and the UPDATE
    waits its 30 s out."""
    settings, held, through, runner_next, tables, n = live.run(_440_stopped_before_commit())
    assert settings == {"lock_timeout": "5s", "idle_in_transaction_session_timeout": "5s",
                        "statement_timeout": "25s", "synchronous_commit": "local"}, settings
    assert held is True, "the stopped runner did not hold players: the case proves nothing"
    assert through is not None and through <= 30.0, through
    assert runner_next != "answered", runner_next
    assert tables == 0 and n == 1, (tables, n)


# -- storage ---------------------------------------------------------------------------

def test_a_record_is_stored_once_with_one_row_per_slot_and_a_retry_is_already_recorded(live):
    seat, *others = _ids(1, 4)
    ids = live.run(_players(live.sm, seat, *others))
    env = _env("seat", "2v2", fx.record_for("seat", "2v2", 3), seat, others, "room_tev_a_000101")
    assert live.run(_store(live.sm, env, ids)) == (200, {"status": "stored"})
    assert live.run(_store(live.sm, env, ids)) == (200, {"status": "already_recorded"})
    rows = live.run(_rows(live.sm, "SELECT id, n_others, mode, canon_digest, conflict_at, payload::text AS p "
                                   "FROM team_evidence WHERE evidence_key = 'room_tev_a_000101'"))
    assert len(rows) == 1 and rows[0]["n_others"] == 3 and rows[0]["mode"] == "2v2"
    assert rows[0]["canon_digest"] == te.canon_digest(env) and rows[0]["conflict_at"] is None
    assert json.loads(rows[0]["p"]) == json.loads(env["record_text"])
    slots = live.run(_rows(live.sm, "SELECT slot, other_player_id FROM team_evidence_others "
                                    "WHERE evidence_id = :e ORDER BY slot", e=rows[0]["id"]))
    assert [(r["slot"], r["other_player_id"]) for r in slots] == [
        (i + 1, ids[o]) for i, o in enumerate(others)]


def test_a_changed_record_for_the_same_kind_key_and_seat_is_a_payload_conflict(live):
    seat, *others = _ids(2, 3)
    ids = live.run(_players(live.sm, seat, *others))
    first = _env("movement", "ffa", fx.movement_record(2), seat, others, "room_tev_b_000101")
    changed = fx.movement_record(2)
    changed["s"]["n"] = 161
    second = _env("movement", "ffa", changed, seat, others, "room_tev_b_000101")
    assert live.run(_store(live.sm, first, ids))[0] == 200
    status, body = live.run(_store(live.sm, second, ids))
    assert (status, body["detail"], body["at"]) == (409, "team.conflict", "payload")
    rows = live.run(_rows(live.sm, "SELECT digest, conflict_kind, conflict_at FROM team_evidence "
                                   "WHERE evidence_key = 'room_tev_b_000101'"))
    assert len(rows) == 1 and rows[0]["conflict_kind"] == "payload" and rows[0]["conflict_at"]
    assert rows[0]["digest"] == te._team_sha(first["record_bytes"])


def test_k25_equal_bytes_with_another_unknown_other_is_an_others_conflict_never_a_retry(live):
    """Both others' Steam ids name no player, so both store NULL; the stored
    canon_digest still tells the two records apart."""
    seat, o1, o2, u1, u2 = _ids(3, 5)
    ids = live.run(_players(live.sm, seat, o1, o2))
    rec = fx.movement_record(3)
    a = _env("movement", "2v2", rec, seat, [o1, o2, u1], "room_tev_c_000101")
    b = _env("movement", "2v2", rec, seat, [o1, o2, u2], "room_tev_c_000101")
    assert live.run(_store(live.sm, a, ids)) == (200, {"status": "stored"})
    status, body = live.run(_store(live.sm, b, ids))
    assert (status, body["at"]) == (409, "others")
    nulls = live.run(_scalar(live.sm, "SELECT count(*) FROM team_evidence_others x JOIN team_evidence e "
                                      "ON e.id = x.evidence_id WHERE e.evidence_key = 'room_tev_c_000101' "
                                      "AND x.other_player_id IS NULL"))
    assert nulls == 1


def test_two_keys_or_two_kinds_are_two_rows(live):
    seat, *others = _ids(4, 2)
    ids = live.run(_players(live.sm, seat, *others))
    for key, kind, rec in (("room_tev_d_000101", "movement", fx.movement_record(1)),
                           ("room_tev_d_010101", "movement", fx.movement_record(1)),
                           ("room_tev_d_000101", "seat", fx.seat_record(1))):
        assert live.run(_store(live.sm, _env(kind, "ffa", rec, seat, others, key), ids))[0] == 200
    rows = live.run(_rows(live.sm, "SELECT e.evidence_key, e.kind FROM team_evidence e JOIN players p "
                                   "ON p.id = e.seat_player_id WHERE p.steam_id = :s", s=seat))
    # three rows, and the three different (key, kind) pairs stored above
    assert sorted((r["evidence_key"], r["kind"]) for r in rows) == [
        ("room_tev_d_000101", "movement"), ("room_tev_d_000101", "seat"), ("room_tev_d_010101", "movement")]


def test_exactly_40_fresh_keys_are_stored_and_the_41st_is_429_with_40_rows(live):
    """The numbers are written here (contract 4.6: 40 per seat per kind and
    hour), never read from the module."""
    seat, *others = _ids(5, 2)
    ids = live.run(_players(live.sm, seat, *others))
    for i in range(40):
        env = _env("movement", "ffa", fx.movement_record(1), seat, others, "room_tev_e_%06d" % i)
        assert live.run(_store(live.sm, env, ids)) == (200, {"status": "stored"}), i
    over = _env("movement", "ffa", fx.movement_record(1), seat, others, "room_tev_e_009999")
    assert live.run(_store(live.sm, over, ids)) == (429, {"detail": "team.rate"})
    n = live.run(_scalar(live.sm, "SELECT count(*) FROM team_evidence WHERE seat_player_id = :s "
                                  "AND kind = 'movement'", s=ids[seat]))
    assert n == 40
    other_kind = _env("seat", "ffa", fx.seat_record(1), seat, others, "room_tev_e_009999")
    assert live.run(_store(live.sm, other_kind, ids))[0] == 200


def test_the_count_and_the_store_are_one_step_for_one_seat(live):
    """Two sessions, ordered by the seat's lock itself. Session A holds the
    seat's advisory lock and has inserted the seat's 40th movement record,
    not committed. Session B's store of a 41st fresh key must WAIT on that
    lock (seen in pg_blocking_pids, not timed by a sleep) and, once A
    commits, count A's row and answer 429, leaving 40 rows. With the lock
    taken out of store_team_record, B never waits, counts 39 and stores a 41st."""
    seat, *others = _ids(11, 2)
    ids = live.run(_players(live.sm, seat, *others))
    sid = ids[seat]
    for i in range(39):
        env = _env("movement", "ffa", fx.movement_record(1), seat, others, "room_tev_n_%06d" % i)
        assert live.run(_store(live.sm, env, ids))[0] == 200, i
    fortyfirst = _env("movement", "ffa", fx.movement_record(1), seat, others, "room_tev_n_000040")

    async def race():
        async with live.sm() as a, live.sm() as b, live.sm() as watch:
            await a.execute(text(te.SEAT_LOCK_SQL), {"k": "team_evidence:" + str(sid)})
            await a.execute(text(
                "INSERT INTO team_evidence (kind, mode, evidence_key, seat_player_id, n_others, "
                "  payload, digest, canon_digest, n_bytes) "
                "VALUES ('movement', 'ffa', 'room_tev_n_000039', :s, 1, CAST('{}' AS jsonb), :d, :d, 2)"),
                {"s": sid, "d": "0" * 64})
            bpid = (await b.execute(text("SELECT pg_backend_pid()"))).scalar()
            task = asyncio.ensure_future(_store_in(b, fortyfirst, ids))
            waited = False
            for _ in range(200):
                await asyncio.sleep(0.05)
                blocked = (await watch.execute(text("SELECT cardinality(pg_blocking_pids(:p))"),
                                               {"p": bpid})).scalar()
                await watch.rollback()
                if blocked:
                    waited = True
                    break
                if task.done():
                    break
            done_early = task.done()
            await a.commit()
            return waited, done_early, await task

    waited, done_early, answer = live.run(race())
    assert waited and not done_early, (waited, done_early, answer)
    assert answer == (429, {"detail": "team.rate"}), answer
    n = live.run(_scalar(live.sm, "SELECT count(*) FROM team_evidence WHERE seat_player_id = :s "
                                  "AND kind = 'movement'", s=sid))
    assert n == 40


def test_an_unknown_other_stores_null_in_its_slot(live):
    """store_team_record alone: an other whose Steam id names no player stores
    NULL in its slot and is counted. The seat that names no player is the
    route's case (test_a_seat_that_names_no_player_is_409_not_ready_with_zero_rows)."""
    seat, o1, unknown = _ids(6, 3)
    ids = live.run(_players(live.sm, seat, o1))
    env = _env("identity_clock", "ffa", fx.identity_clock_record(2), seat, [o1, unknown],
               "room_tev_f_000101")
    before = te.COUNTS["others_unknown"]
    assert live.run(_store(live.sm, env, ids))[0] == 200
    assert te.COUNTS["others_unknown"] == before + 1
    got = live.run(_rows(live.sm, "SELECT x.slot, x.other_player_id FROM team_evidence_others x "
                                  "JOIN team_evidence e ON e.id = x.evidence_id "
                                  "WHERE e.evidence_key = 'room_tev_f_000101' ORDER BY x.slot"))
    assert [(r["slot"], r["other_player_id"]) for r in got] == [(1, ids[o1]), (2, None)]


# -- the five routes through main ---------------------------------------------------------

class Req:
    def __init__(self, body=None, token=None, version="1.41.0", raw=None):
        self._b = raw if raw is not None else json.dumps(body).encode()
        self.headers = {"X-Mod-Version": version}
        if token:
            self.headers["X-Session-Token"] = token
        self.client = None
        self.url = "http://team-evidence.test/"
        self.state = types.SimpleNamespace()

    async def body(self):
        return self._b

    async def stream(self):
        yield self._b


async def _session(sm, steam):
    token = "tev-" + uuid.uuid4().hex
    async with sm() as db:
        await db.execute(text(
            "INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at) "
            "VALUES (:s, encode(sha256(convert_to(:t, 'UTF8')), 'hex'), true, now(), "
            "        now() + interval '1 hour')"), {"s": steam, "t": token})
        await db.commit()
    return token


ROUTE = {"seat": "submit_team_seat_evidence", "card": "submit_team_card_evidence",
         "combat": "submit_team_combat_evidence",
         "identity_clock": "submit_team_identity_clock_evidence",
         "movement": "submit_team_movement_evidence"}


async def _post(sm, kind, body, token, raw=None):
    async with sm() as db:
        r = await getattr(main, ROUTE[kind])(Req(body, token, raw=raw), db)
    if isinstance(r, dict):
        return 200, r
    return r.status_code, json.loads(r.body)


def test_each_route_stores_its_kind_and_refuses_before_any_work_without_a_session(live, signing):
    seat, *others = _ids(7, 4)
    live.run(_players(live.sm, seat, *others))
    token = live.run(_session(live.sm, seat))
    for kind in te.ACCEPTED_KINDS:
        rec = fx.record_for(kind, "2v2", 3)
        body = fx.body(kind, "2v2", rec, seat=seat, others_=others, key="room_tev_j_000101")
        assert live.run(_post(live.sm, kind, body, None))[0] == 401, kind
        assert live.run(_post(live.sm, kind, body, token)) == (200, {"status": "stored"}), kind
    rows = live.run(_rows(live.sm, "SELECT kind FROM team_evidence WHERE evidence_key = 'room_tev_j_000101'"))
    # one row per kind, each kind once
    assert sorted(r["kind"] for r in rows) == ["card", "combat", "identity_clock", "movement", "seat"]


def test_a_combat_record_of_another_form_and_a_1v2_envelope_store_nothing(live, signing):
    """Through the combat route: a signed record whose caps carry the second
    wire amendment's bit while its death rows lack that amendment's values is
    422 `team.record`, and a signed 1v2 envelope is 400 `team.mode`. Neither
    stores a row, and the refusal census has both words in its closed
    vocabulary. Control: the record with those values, in 2v2, is stored."""
    seat, *others = _ids(23, 4)
    live.run(_players(live.sm, seat, *others))
    token = live.run(_session(live.sm, seat))
    key = "room_tev_w_000101"
    rec = fx.combat_record(3)
    rec["s"]["caps"] = 127
    body = fx.body("combat", "2v2", rec, seat=seat, others_=others, key=key)
    assert live.run(_post(live.sm, "combat", body, token)) == (
        422, {"detail": "team.record", "at": "s.bd_s"})
    body = fx.body("combat", "1v2", fx.combat_record(2), seat=seat, others_=others[:2], key=key)
    assert live.run(_post(live.sm, "combat", body, token)) == (400, {"detail": "team.mode"})
    assert live.run(_scalar(live.sm, _count_key(key))) == 0
    assert live.run(_scalar(live.sm, "SELECT count(*) FROM team_evidence WHERE mode NOT IN ('2v2', 'ffa')")) == 0
    assert main._evc_field("team.record") == "team.record" and main._evc_field("team.mode") == "team.mode"
    for part, name in [(rec["s"], "bd_s")] + [(o, "bd_o") for o in rec["o"]]:
        part[name] = [row + [0, 0, 0, 0] for row in part[name]]
    body = fx.body("combat", "2v2", rec, seat=seat, others_=others, key=key)
    assert live.run(_post(live.sm, "combat", body, token)) == (200, {"status": "stored"})


@pytest.mark.parametrize("column,bad,good", [("mode", "1v2", "ffa"),
                                             ("match_table", "ovt_matches", "ffa_matches")])
def test_440s_own_checks_refuse_the_1v2_words(live, column, bad, good):
    """The table's CHECKs, reached without the api: an UPDATE of a stored row
    to the 1v2 mode, or to its game table, is refused by the constraint of
    that column. Control: the FFA word is taken. Each statement is rolled
    back."""
    from sqlalchemy.exc import IntegrityError
    case = {"mode": 24, "match_table": 25}[column]
    seat, *others = _ids(case, 2)
    ids = live.run(_players(live.sm, seat, *others))
    key = "room_tev_x%d_000101" % case
    env = _env("movement", "ffa", fx.movement_record(1), seat, others, key)
    assert live.run(_store(live.sm, env, ids)) == (200, {"status": "stored"})

    async def _set(value):
        async with live.sm() as db:
            try:
                r = await db.execute(text("UPDATE team_evidence SET %s = :v WHERE evidence_key = :k" % column),
                                     {"v": value, "k": key})
                return r.rowcount
            except IntegrityError as ex:
                return str(ex.orig)
            finally:
                await db.rollback()
    assert live.run(_set(good)) == 1
    refused = live.run(_set(bad))
    assert isinstance(refused, str) and "team_evidence_%s_check" % column in refused, refused


@pytest.mark.parametrize("value,stores", [(None, False), ("0", False), ("1", True), ("on", False)],
                         ids=["absent", "0", "1", "another-word"])
def test_the_routes_store_only_while_the_switch_reads_1(live, signing, value, stores):
    """The accept switch absent, '0' (as 440 lands it), '1', and a word that
    is neither. Off, a verified seat's record gets 503 with the word
    `team_evidence_off` under `error`, a key no refusal of a record uses, and
    no row is written."""
    seat, *others = _ids(8, 2)
    live.run(_players(live.sm, seat, *others))
    token = live.run(_session(live.sm, seat))

    async def _set(v):
        async with live.sm() as db:
            await db.execute(text("DELETE FROM runtime_settings WHERE key = :k"), {"k": te.SWITCH})
            if v is not None:
                await db.execute(text("INSERT INTO runtime_settings (key, value) VALUES (:k, :v)"),
                                 {"k": te.SWITCH, "v": v})
            await db.commit()
    key = "room_tev_k%s_000101" % value
    body = fx.body("movement", "ffa", fx.movement_record(1), seat=seat, others_=others, key=key)
    live.run(_set(value))
    try:
        got = live.run(_post(live.sm, "movement", body, token))
    finally:
        live.run(_set("1"))
    assert got == ((200, {"status": "stored"}) if stores else (503, {"error": "team_evidence_off"}))
    assert live.run(_scalar(live.sm, _count_key(key))) == (1 if stores else 0)


def test_522_opens_the_store_and_its_rollback_closes_it_and_keeps_the_record(live, signing):
    """Migration 522 and its rollback, each run whole over the row as 440 lands
    it. A signed 2v2 record gets 503 and no row before 522, and the same record
    is stored behind it. Behind the rollback another one gets 503 and no row
    again, and the stored one stays."""
    seat, *others = _ids(27, 4)
    live.run(_players(live.sm, seat, *others))
    token = live.run(_session(live.sm, seat))
    first, later = "room_tev_y_000101", "room_tev_y_010101"

    async def _set(v):
        async with live.sm() as db:
            await db.execute(text("UPDATE runtime_settings SET value = :v WHERE key = :k"),
                             {"k": te.SWITCH, "v": v})
            await db.commit()

    def send(key):
        body = fx.body("movement", "2v2", fx.record_for("movement", "2v2", 3), seat=seat,
                       others_=others, key=key)
        return (*live.run(_post(live.sm, "movement", body, token)),
                live.run(_scalar(live.sm, _count_key(key))))
    live.run(_set("0"))
    try:
        got = [send(first)]
        live.run(live.case.conn.execute(_read(M522)))
        got.append(send(first))
        live.run(live.case.conn.execute(_read(R522)))
        got.append(send(later))
        kept = live.run(_scalar(live.sm, _count_key(first)))
    finally:
        live.run(_set("1"))
    off = (503, {"error": "team_evidence_off"}, 0)
    assert got == [off, (200, {"status": "stored"}, 1), off]
    assert kept == 1


def test_a_bad_signature_is_403_and_a_seat_in_others_is_422(live, signing):
    seat, *others = _ids(9, 2)
    live.run(_players(live.sm, seat, *others))
    token = live.run(_session(live.sm, seat))
    body = fx.body("movement", "ffa", fx.movement_record(1), seat=seat, others_=others,
                   key="room_tev_l_000101", sign_key="another-key")
    assert live.run(_post(live.sm, "movement", body, token))[0] == 403
    # the seat among the others in ASCENDING order, so only the seat rule can refuse it
    assert int(seat) < int(others[0])
    body = fx.body("movement", "ffa", fx.movement_record(2), seat=seat, others_=[seat, others[0]],
                   key="room_tev_l_000101")
    assert live.run(_post(live.sm, "movement", body, token)) == (
        422, {"detail": "team.others", "at": "seat_in_others"})
    assert live.run(_scalar(live.sm, _count_key("room_tev_l_000101"))) == 0


def test_a_sig_in_uppercase_hex_is_403_team_sig_with_zero_rows(live, signing):
    seat, *others = _ids(12, 2)
    live.run(_players(live.sm, seat, *others))
    token = live.run(_session(live.sm, seat))
    body = fx.body("movement", "ffa", fx.movement_record(1), seat=seat, others_=others,
                   key="room_tev_o_000101")
    upper = dict(body, sig=body["sig"].upper())
    assert upper["sig"] != body["sig"]
    assert live.run(_post(live.sm, "movement", upper, token)) == (403, {"detail": "team.sig"})
    # a sig that is not ASCII: without the form check the comparison itself
    # raises (a 500); with it, the same 403 as a signature that does not hold
    nonascii = dict(body, sig=body["sig"][:63] + "\u00e9")
    assert live.run(_post(live.sm, "movement", nonascii, token)) == (403, {"detail": "team.sig"})
    assert live.run(_scalar(live.sm, _count_key("room_tev_o_000101"))) == 0
    assert live.run(_post(live.sm, "movement", body, token)) == (200, {"status": "stored"})


def test_a_seat_that_names_no_player_is_409_not_ready_with_zero_rows(live, signing):
    """The route's not_ready branch: a seat with a verified session but no
    players row is answered 409 `not_ready` (kept by today's client queue)
    and stores nothing. Control: once the player exists the same body is
    stored."""
    seat, *others = _ids(22, 2)
    token = live.run(_session(live.sm, seat))
    n = live.run(_scalar(live.sm, "SELECT count(*) FROM players WHERE steam_id = :s", s=seat))
    assert n == 0
    body = fx.body("movement", "ffa", fx.movement_record(1), seat=seat, others_=others,
                   key="room_tev_u_000101")
    assert live.run(_post(live.sm, "movement", body, token)) == (409, {"status": "not_ready"})
    assert live.run(_scalar(live.sm, _count_key("room_tev_u_000101"))) == 0
    live.run(_players(live.sm, seat))
    assert live.run(_post(live.sm, "movement", body, token)) == (200, {"status": "stored"})


def test_a_signed_body_whose_record_breaks_a_record_rule_is_422_with_zero_rows(live, signing):
    """The route itself runs the record's checks: a signed body with
    x.late = 10 (the bound is 0..9) is answered 422 `team.record` at `x` and
    stores nothing; the same body with x.late = 9 is stored."""
    seat, *others = _ids(13, 2)
    live.run(_players(live.sm, seat, *others))
    token = live.run(_session(live.sm, seat))
    rec = fx.movement_record(len(others))     # one part per named other, so only x can refuse
    rec["x"]["late"] = 10
    body = fx.body("movement", "ffa", rec, seat=seat, others_=others, key="room_tev_p_000101")
    assert live.run(_post(live.sm, "movement", body, token)) == (
        422, {"detail": "team.record", "at": "x"})
    assert live.run(_scalar(live.sm, _count_key("room_tev_p_000101"))) == 0
    rec["x"]["late"] = 9
    body = fx.body("movement", "ffa", rec, seat=seat, others_=others, key="room_tev_p_000101")
    assert live.run(_post(live.sm, "movement", body, token)) == (200, {"status": "stored"})


def test_a_repeated_member_name_is_422_with_zero_rows_in_either_layer(live, signing):
    seat, *others = _ids(14, 2)
    live.run(_players(live.sm, seat, *others))
    token = live.run(_session(live.sm, seat))
    rec = fx.movement_record(len(others))     # one part per named other: the control is storable
    text_ = fx.dumps(rec).replace('"x":{"late":0}', '"x":{"late":"unchecked","late":0}', 1)
    body = fx.body("movement", "ffa", rec, seat=seat, others_=others, key="room_tev_q_000101",
                   text=text_)
    assert live.run(_post(live.sm, "movement", body, token)) == (
        422, {"detail": "team.record", "at": "record_dup"})
    good = fx.body("movement", "ffa", rec, seat=seat, others_=others, key="room_tev_q_000101")
    raw = fx.body_bytes(good).replace(b'"mode":"ffa"', b'"mode":"ffa","mode":"ffa"', 1)
    assert live.run(_post(live.sm, "movement", None, token, raw=raw)) == (
        422, {"detail": "team.record", "at": "body_dup"})
    assert live.run(_scalar(live.sm, _count_key("room_tev_q_000101"))) == 0
    assert live.run(_post(live.sm, "movement", good, token)) == (200, {"status": "stored"})


@pytest.mark.parametrize("fault", ["sig", "record"])
def test_a_later_fault_without_a_session_is_401_with_zero_rows(live, signing, fault):
    """B7: before the session the route gives only the reader's four refusals.
    A body that decodes, names a well-spelled seat, carries no valid session
    and has a later fault (a signature that does not hold; a record that
    breaks a record rule) is answered 401 `seat_session`, never the later
    fault's answer, and stores nothing. Control: the same body with the
    seat's session gets the later fault's own answer."""
    seat, *others = _ids(20 if fault == "sig" else 21, 2)
    live.run(_players(live.sm, seat, *others))
    key = "room_tev_t_%06d" % (101 if fault == "sig" else 202)
    if fault == "sig":
        body = fx.body("movement", "ffa", fx.movement_record(1), seat=seat, others_=others,
                       key=key, sign_key="another-key")
        later = (403, {"detail": "team.sig"})
    else:
        rec = fx.movement_record(1)
        rec["x"]["late"] = 10
        body = fx.body("movement", "ffa", rec, seat=seat, others_=others, key=key)
        later = (422, {"detail": "team.record", "at": "x"})
    assert live.run(_post(live.sm, "movement", body, None)) == (401, {"detail": "seat_session"})
    assert live.run(_post(live.sm, "movement", body, "tev-no-such-session")) == (
        401, {"detail": "seat_session"})
    assert live.run(_scalar(live.sm, _count_key(key))) == 0
    token = live.run(_session(live.sm, seat))
    assert live.run(_post(live.sm, "movement", body, token)) == later
    assert live.run(_scalar(live.sm, _count_key(key))) == 0


def test_a_seat_id_with_a_leading_zero_is_400_before_the_session_with_zero_rows(live, signing):
    seat, *others = _ids(15, 2)
    live.run(_players(live.sm, seat, *others))
    body = fx.body("movement", "ffa", fx.movement_record(len(others)), seat="0" + seat, others_=others,
                   key="room_tev_r_000101")
    assert live.run(_post(live.sm, "movement", body, None)) == (400, {"detail": "team.steam_ids"})
    assert live.run(_scalar(live.sm, _count_key("room_tev_r_000101"))) == 0


@pytest.mark.parametrize("kind", te.ACCEPTED_KINDS)
def test_the_largest_request_of_each_kind_is_stored_and_one_byte_more_is_413(live, signing, kind,
                                                                             monkeypatch):
    """BODY_CAPS of the pure test, written here again: at exactly the cap the
    request is stored through the route; one byte more of padding outside the
    record is 413 `team.cap`, with zero rows and no decode."""
    cap = {"seat": 229854, "card": 156126, "combat": 328160, "identity_clock": 180712,
           "movement": 31202}[kind]
    case = {"seat": 16, "card": 17, "combat": 26, "identity_clock": 18, "movement": 19}[kind]
    seat, *others = _ids(case, 10)
    live.run(_players(live.sm, seat))
    token = live.run(_session(live.sm, seat))
    key_ok, key_over = "room_tev_s%d_000101" % case, "room_tev_s%d_000202" % case
    over = fx.body_bytes(fx.largest_body(kind, seat=seat, others_=others, key=key_over), cap + 1)
    calls = []
    real = te.strict_loads
    monkeypatch.setattr(te, "strict_loads", lambda *a: calls.append(a) or real(*a))
    assert live.run(_post(live.sm, kind, None, token, raw=over)) == (
        413, {"detail": "team.cap", "at": "body_bytes"})
    assert calls == []
    assert live.run(_scalar(live.sm, _count_key(key_over))) == 0
    raw = fx.body_bytes(fx.largest_body(kind, seat=seat, others_=others, key=key_ok), cap)
    assert len(raw) == cap
    assert live.run(_post(live.sm, kind, None, token, raw=raw)) == (200, {"status": "stored"})
    assert live.run(_scalar(live.sm, _count_key(key_ok))) == 1


# -- the census tally's bound (M3; no database) ------------------------------------------

def test_a_note_under_a_new_key_with_the_tally_full_is_counted_in_memory_only(monkeypatch):
    """_team_evidence_intake's docstring: with the tally at its 512 keys, a
    refusal's note under a NEW key adds one to the in-memory dropped count and
    nothing to the tally (so nothing reaches evidence_refusal_daily); with one
    key free, the same note takes a key."""
    full = {("held", i): [1, None] for i in range(512)}
    monkeypatch.setattr(main, "_EVC_TALLY", full)
    monkeypatch.setattr(main, "_EVC_DROPPED", [0])
    main._evc_note("teammove", 422, "team.record", "1.41.0")
    assert main._EVC_DROPPED == [1] and len(full) == 512
    assert not any("teammove" in key for key in full)
    del full[("held", 0)]
    main._evc_note("teammove", 422, "team.record", "1.41.0")
    assert main._EVC_DROPPED == [1] and len(full) == 512
    assert sum(1 for key in full if "teammove" in key) == 1
