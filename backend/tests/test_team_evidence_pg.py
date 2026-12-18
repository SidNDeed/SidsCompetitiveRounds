"""Team-game evidence against a real PostgreSQL 16 (slice A1, migration 440):
the migration whole twice, back and again; the first-record rule, the retry
decided by canon_digest, the conflict stamp, the hourly cap per seat and
kind, the slot rows; fill_key's statements on the game row; and the five
routes' answers through main.

One case schema per module run, built as seat_evidence_pg builds its own:
every numbered migration replayed with 440 held out, the ORM, then 440 WHOLE
as its first apply. The game tables' `evidence_key` columns and indexes are
the wave-0 slice's migration; until it is in the tree, `_key_columns` runs
CONTRACT 3.2's six statements here, in the case schema only.

CF_TEST_PG_DSN names the lane database; CF_TEST_PG_OPTOUT=1 waives the live
cases deliberately (cf_pg.require_live_pg: unset and not waived, they FAIL)."""

import asyncio
import contextlib
import io
import json
import os
import sys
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
import test_title_ladder_hooks_live as lh  # noqa: E402

M440 = os.path.join(cf_pg.SQL_DIR, "440_team_evidence.sql")
R440 = os.path.join(cf_pg.SQL_DIR, "rollback_440_team_evidence.sql")
TABLES = ("team_evidence", "team_evidence_others")
# CONTRACT 3.2's first six statements (the wave-0 slice's migration).
KEY_DDL = (
    "ALTER TABLE team_matches ADD COLUMN IF NOT EXISTS evidence_key VARCHAR(60) NULL",
    "ALTER TABLE ovt_matches ADD COLUMN IF NOT EXISTS evidence_key VARCHAR(60) NULL",
    "ALTER TABLE ffa_matches ADD COLUMN IF NOT EXISTS evidence_key VARCHAR(60) NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_team_matches_evidence_key ON team_matches (evidence_key) "
    "WHERE evidence_key IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_ovt_matches_evidence_key ON ovt_matches (evidence_key) "
    "WHERE evidence_key IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_ffa_matches_evidence_key ON ffa_matches (evidence_key) "
    "WHERE evidence_key IS NOT NULL",
)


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
    cf_pg.HELD_OUT = frozenset(saved | {os.path.basename(M440)})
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
    await c.conn.execute(_read(M440))
    again = await _fingerprint(c.conn)
    await c.conn.execute(_read(R440))
    gone = await c.conn.fetchval(
        "SELECT count(*) FROM pg_tables WHERE schemaname = current_schema() "
        "AND tablename = ANY($1::text[])", list(TABLES))
    await c.conn.execute(_read(M440))
    back = await _fingerprint(c.conn)
    for s in KEY_DDL:
        await c.conn.execute(s)
    # fill_key's cases need bare game rows: every NOT NULL column of the three
    # game tables without a default, other than id, made nullable in this
    # case schema only (a NULL passes its foreign keys and checks).
    for table in ("team_matches", "ovt_matches", "ffa_matches"):
        cols = await c.conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
            "AND table_name = $1 AND is_nullable = 'NO' AND column_default IS NULL "
            "AND column_name <> 'id'", table)
        for r in cols:
            await c.conn.execute('ALTER TABLE %s ALTER COLUMN "%s" DROP NOT NULL'
                                 % (table, r["column_name"]))
    return types.SimpleNamespace(first=first, again=again, gone=gone, back=back)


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
    return te.parse_envelope(b, kind)


async def _store(sm, env, ids):
    async with sm() as db:
        try:
            return 200, await te.store_record(db, env, ids[env["seat"]],
                                              [ids.get(o) for o in env["others"]])
        except te.TeamRefused as r:
            return r.status, te.answer_body(r)


# -- the migration ---------------------------------------------------------------------

def test_migration_440_applies_twice_rolls_back_and_applies_again_identically(live):
    s = live.snaps
    assert s.first["columns"] and s.first["constraints"] and s.first["indexes"]
    assert s.again == s.first
    assert s.gone == 0
    assert s.back == s.first


# -- storage ---------------------------------------------------------------------------

def test_a_record_is_stored_once_with_one_row_per_slot_and_a_retry_is_already_recorded(live):
    seat, *others = _ids(1, 4)
    ids = live.run(_players(live.sm, seat, *others))
    env = _env("seat", "2v2", fx.seat_record(3), seat, others, "room_tev_a_000101")
    assert live.run(_store(live.sm, env, ids)) == (200, {"status": "stored"})
    assert live.run(_store(live.sm, env, ids)) == (200, {"status": "already_recorded"})
    rows = live.run(_rows(live.sm, "SELECT id, n_others, mode, canon_digest, conflict_at "
                                   "FROM team_evidence WHERE evidence_key = 'room_tev_a_000101'"))
    assert len(rows) == 1 and rows[0]["n_others"] == 3 and rows[0]["mode"] == "2v2"
    assert rows[0]["canon_digest"] == te.canon_digest(env) and rows[0]["conflict_at"] is None
    slots = live.run(_rows(live.sm, "SELECT slot, other_player_id FROM team_evidence_others "
                                    "WHERE evidence_id = :e ORDER BY slot", e=rows[0]["id"]))
    assert [(r["slot"], r["other_player_id"]) for r in slots] == [
        (i + 1, ids[o]) for i, o in enumerate(others)]


def test_a_changed_record_for_the_same_kind_key_and_seat_is_a_payload_conflict(live):
    seat, *others = _ids(2, 3)
    ids = live.run(_players(live.sm, seat, *others))
    first = _env("movement", "1v2", fx.movement_record(2), seat, others, "room_tev_b_000101")
    changed = fx.movement_record(2)
    changed["s"]["n"] = 161
    second = _env("movement", "1v2", changed, seat, others, "room_tev_b_000101")
    assert live.run(_store(live.sm, first, ids))[0] == 200
    status, body = live.run(_store(live.sm, second, ids))
    assert (status, body["detail"], body["at"]) == (409, "team.conflict", "payload")
    rows = live.run(_rows(live.sm, "SELECT digest, conflict_kind, conflict_at FROM team_evidence "
                                   "WHERE evidence_key = 'room_tev_b_000101'"))
    assert len(rows) == 1 and rows[0]["conflict_kind"] == "payload" and rows[0]["conflict_at"]
    assert rows[0]["digest"] == te._sha(first["record_bytes"])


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
    n = live.run(_scalar(live.sm, "SELECT count(*) FROM team_evidence e JOIN players p "
                                  "ON p.id = e.seat_player_id WHERE p.steam_id = :s", s=seat))
    assert n == 3


def test_the_hourly_cap_is_40_per_seat_and_kind(live):
    seat, *others = _ids(5, 2)
    ids = live.run(_players(live.sm, seat, *others))
    for i in range(te.HOURLY_CAP):
        env = _env("movement", "ffa", fx.movement_record(1), seat, others, "room_tev_e_%06d" % i)
        assert live.run(_store(live.sm, env, ids))[0] == 200, i
    over = _env("movement", "ffa", fx.movement_record(1), seat, others, "room_tev_e_009999")
    assert live.run(_store(live.sm, over, ids)) == (429, {"detail": "team.rate"})
    other_kind = _env("seat", "ffa", fx.seat_record(1), seat, others, "room_tev_e_009999")
    assert live.run(_store(live.sm, other_kind, ids))[0] == 200


def test_the_seat_must_be_a_player_and_an_unknown_other_stores_null(live):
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


# -- fill_key on the game row ------------------------------------------------------------

async def _game_row(sm, table):
    """A bare game row: only its id (the case schema's game tables were
    loosened for this in _build; fill_key reads and writes one column)."""
    gid = uuid.uuid4()
    async with sm() as db:
        await db.execute(text("INSERT INTO %s (id) VALUES (:i)" % table), {"i": gid})
        await db.commit()
    return gid


async def _fill(sm, word, gid, value):
    async with sm() as db:
        out = await te.fill_key(db, word, gid, value)
        ok = (await db.execute(text("SELECT 1"))).scalar()      # the session is usable after
    return out, ok


def test_fill_key_fills_once_keeps_the_first_and_refuses_a_taken_key(live):
    a = live.run(_game_row(live.sm, "team_matches"))
    b = live.run(_game_row(live.sm, "team_matches"))
    assert live.run(_fill(live.sm, "team", a, None)) == ("absent", 1)
    assert live.run(_fill(live.sm, "team", a, "room_tev_g_000101")) == ("filled", 1)
    assert live.run(_fill(live.sm, "team", a, "room_tev_g_000101")) == ("same", 1)
    assert live.run(_fill(live.sm, "team", a, "room_tev_g_000202")) == ("key_differs", 1)
    assert live.run(_fill(live.sm, "team", b, "room_tev_g_000101")) == ("key_taken", 1)
    held = live.run(_rows(live.sm, "SELECT id, evidence_key FROM team_matches WHERE id = ANY(:i)",
                          i=[a, b]))
    assert {r["id"]: r["evidence_key"] for r in held} == {a: "room_tev_g_000101", b: None}


def test_fill_key_by_a_later_filer_fills_a_row_an_earlier_filer_left_empty(live):
    g = live.run(_game_row(live.sm, "ffa_matches"))
    assert live.run(_fill(live.sm, "ffa", g, 17)) == ("key_form", 1)
    assert live.run(_fill(live.sm, "ffa", g, "room_tev_h_000101")) == ("filled", 1)


def test_fill_key_failing_never_raises_and_leaves_the_session_usable(live, monkeypatch):
    g = live.run(_game_row(live.sm, "ovt_matches"))
    monkeypatch.setitem(te._FILL_SQL, "ovt", text(
        "UPDATE ovt_matches SET no_such_column = :v WHERE id = :id RETURNING id"))
    assert live.run(_fill(live.sm, "ovt", g, "room_tev_i_000101")) == ("fill_failed", 1)


# -- the five routes through main ---------------------------------------------------------

class Req:
    def __init__(self, body, token=None, version="1.41.0"):
        self._b = json.dumps(body).encode()
        self.headers = {"X-Mod-Version": version}
        if token:
            self.headers["X-Session-Token"] = token
        self.client = None
        self.url = "http://team-evidence.test/"
        self.state = types.SimpleNamespace()

    async def body(self):
        return self._b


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


async def _post(sm, kind, body, token):
    async with sm() as db:
        r = await getattr(main, ROUTE[kind])(Req(body, token), db)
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
    combat = fx.body("combat", "2v2", fx.combat_record(3), seat=seat, others_=others,
                     key="room_tev_j_000101")
    status, ans = live.run(_post(live.sm, "combat", combat, token))
    assert (status, ans["detail"]) == (404, "team.kind")
    n = live.run(_scalar(live.sm, "SELECT count(*) FROM team_evidence WHERE evidence_key = 'room_tev_j_000101'"))
    assert n == len(te.ACCEPTED_KINDS)


def test_the_switch_off_answers_503_and_stores_nothing(live, signing):
    seat, *others = _ids(8, 2)
    live.run(_players(live.sm, seat, *others))
    token = live.run(_session(live.sm, seat))

    async def _set(v):
        async with live.sm() as db:
            await db.execute(text(
                "INSERT INTO runtime_settings (key, value) VALUES (:k, :v) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"k": te.SWITCH, "v": v})
            await db.commit()
    body = fx.body("movement", "ffa", fx.movement_record(1), seat=seat, others_=others,
                   key="room_tev_k_000101")
    live.run(_set("0"))
    try:
        assert live.run(_post(live.sm, "movement", body, token))[0] == 503
    finally:
        live.run(_set("1"))
    assert live.run(_post(live.sm, "movement", body, token)) == (200, {"status": "stored"})


def test_a_bad_signature_is_403_and_a_seat_in_others_is_422(live, signing):
    seat, *others = _ids(9, 2)
    live.run(_players(live.sm, seat, *others))
    token = live.run(_session(live.sm, seat))
    body = fx.body("movement", "ffa", fx.movement_record(1), seat=seat, others_=others,
                   key="room_tev_l_000101", sign_key="another-key")
    assert live.run(_post(live.sm, "movement", body, token))[0] == 403
    body = fx.body("movement", "ffa", fx.movement_record(2), seat=seat, others_=[others[0], seat],
                   key="room_tev_l_000101")
    status, ans = live.run(_post(live.sm, "movement", body, token))
    assert (status, ans["detail"]) == (422, "team.others")
