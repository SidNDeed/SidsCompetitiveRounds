"""1v1 movement evidence against a real PostgreSQL 16 (migration 477): the
migration whole twice, back and again; the first-record rule, the retry, the
conflict stamp, the hourly cap and its one step under the seat's lock; the
retention steps; and the route's answers through main.

One case schema per module run, built as test_team_evidence_pg builds its own:
every numbered migration replayed with 477 held out, the ORM, then 477 WHOLE
as its first apply.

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
from datetime import datetime, timedelta, timezone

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
import movement_evidence as mve  # noqa: E402
import movement_evidence_fixtures as fx  # noqa: E402
import seat_evidence as se  # noqa: E402

M477 = os.path.join(cf_pg.SQL_DIR, "477_movement_evidence.sql")
R477 = os.path.join(cf_pg.SQL_DIR, "rollback_477_movement_evidence.sql")
TABLE = "movement_evidence"


def _read(path):
    return io.open(path, encoding="utf-8").read()


async def _present(conn):
    return await conn.fetchval(
        "SELECT count(*) FROM pg_tables WHERE schemaname = current_schema() AND tablename = $1", TABLE)


async def _fingerprint(conn):
    out = {}
    out["columns"] = await conn.fetch(
        "SELECT column_name, data_type, character_maximum_length, is_nullable, column_default "
        "FROM information_schema.columns WHERE table_schema = current_schema() "
        "AND table_name = $1 ORDER BY 1", TABLE)
    out["constraints"] = await conn.fetch(
        "SELECT c.conname, pg_get_constraintdef(c.oid) FROM pg_constraint c "
        "JOIN pg_class t ON t.oid = c.conrelid WHERE c.connamespace = current_schema()::regnamespace "
        "AND t.relname = $1 ORDER BY 1", TABLE)
    out["indexes"] = await conn.fetch(
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema() "
        "AND tablename = $1 ORDER BY 1", TABLE)
    return {k: [tuple(r) for r in v] for k, v in out.items()}


async def _oids(conn):
    return [tuple(r) for r in await conn.fetch(
        "SELECT conname, oid::text FROM pg_constraint WHERE conrelid = 'movement_evidence'::regclass "
        "UNION ALL SELECT indexrelid::regclass::text, indexrelid::text FROM pg_index "
        " WHERE indrelid = 'movement_evidence'::regclass ORDER BY 1, 2")]


async def _build(c):
    saved = cf_pg.HELD_OUT
    cf_pg.HELD_OUT = frozenset(saved | {os.path.basename(M477)})
    try:
        await cf_pg.build(c)
    finally:
        cf_pg.HELD_OUT = saved
    assert await _present(c.conn) == 0, "movement_evidence existed before 477's first apply"
    # The retention pass of an api that is ahead of the migration.
    engine = harness.bound_engine(cf_pg.DSN, c.schema)
    try:
        early = await mve.mve_retention_pass(async_sessionmaker(engine, expire_on_commit=False), True)
    finally:
        await engine.dispose()
    await c.conn.execute(_read(M477))
    first, first_oids = await _fingerprint(c.conn), await _oids(c.conn)
    await c.conn.execute(_read(M477))
    again, again_oids = await _fingerprint(c.conn), await _oids(c.conn)
    await c.conn.execute(_read(R477))
    gone = await _present(c.conn)
    await c.conn.execute(_read(R477))
    await c.conn.execute(_read(M477))
    back = await _fingerprint(c.conn)
    return types.SimpleNamespace(early=early, first=first, again=again, gone=gone, back=back,
                                 first_oids=first_oids, again_oids=again_oids)


@contextlib.asynccontextmanager
async def _case(prefix="mve"):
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
    return ["10000000002%02d%03d" % (case_no, i) for i in range(n)]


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


async def _write(sm, sql, **p):
    async with sm() as db:
        await db.execute(text(sql), p)
        await db.commit()


def _row(live, stable):
    got = live.run(_rows(live.sm, "SELECT * FROM movement_evidence WHERE stable_game_key = :k", k=stable))
    assert len(got) <= 1, got
    if not got:
        return None
    row = dict(got[0])
    row["payload"] = json.loads(row["payload"]) if isinstance(row["payload"], str) else row["payload"]
    return row


def _env(seat, other, stable, rec=None, attach=None):
    return mve.mve_parse_envelope(fx.body(rec, seat=seat, other=other, stable=stable, attach=attach))


async def _store_in(db, env, ids):
    try:
        return await mve.mve_store_record(db, env, ids[env["seat"]], ids[env["other"]], "1.41.0")
    except se.EvidenceRefused as r:
        return r.status, r.field


async def _store(sm, env, ids):
    async with sm() as db:
        return await _store_in(db, env, ids)


async def _switch(sm, value):
    async with sm() as db:
        if value is None:
            await db.execute(text("DELETE FROM runtime_settings WHERE key = 'movement_evidence_accept'"))
        else:
            await db.execute(text(
                "INSERT INTO runtime_settings (key, value) VALUES ('movement_evidence_accept', :v) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"v": value})
        await db.commit()


@pytest.fixture
def switched_on(live):
    live.run(_switch(live.sm, "1"))
    yield
    live.run(_switch(live.sm, None))


# -- the migration ---------------------------------------------------------------------

def test_migration_477_applies_twice_rolls_back_and_applies_again_identically(live):
    s = live.snaps
    assert s.first["columns"] and s.first["constraints"] and s.first["indexes"]
    assert s.again == s.first and s.again_oids == s.first_oids
    assert s.gone == 0
    assert s.back == s.first
    defs = dict(s.first["constraints"])
    for name in ("movement_evidence_seat_player_id_fkey", "movement_evidence_other_player_id_fkey"):
        assert "REFERENCES" in defs[name] and defs[name].endswith("ON DELETE CASCADE"), defs[name]
    assert defs["movement_evidence_one_per_seat"] == "UNIQUE (stable_game_key, seat_player_id)"


def test_the_retention_pass_without_the_table_does_nothing(live):
    assert live.snaps.early == {"no_table": 1}


def test_477_leaves_the_switch_without_a_row(live):
    live.run(_switch(live.sm, None))
    live.run(live.case.conn.execute(_read(M477)))
    assert live.run(_rows(live.sm, "SELECT 1 FROM runtime_settings "
                                   "WHERE key = 'movement_evidence_accept'")) == []


# -- storage ------------------------------------------------------------------------------

def test_the_first_record_is_stored_and_the_same_one_again_is_already_recorded(live):
    seat, other = _ids(1, 2)
    ids = live.run(_players(live.sm, seat, other))
    env = _env(seat, other, "room_mve_a_000101")
    assert live.run(_store(live.sm, env, ids)) == {"status": "recorded"}
    row = _row(live, "room_mve_a_000101")
    assert row["seat_player_id"] == ids[seat] and row["other_player_id"] == ids[other]
    assert row["attach_key"] == "room_mve_a_000101_r1"
    assert row["header_mod_version"] == "1.41.0"
    assert row["payload"] == fx.record()
    assert row["payload_bytes"] == len(fx.dumps(fx.record()))
    assert (row["match_id"], row["conflict_at"], row["conflict_kind"], row["lists_purged_at"]) == (
        None, None, None, None)
    assert live.run(_store(live.sm, env, ids)) == {"status": "already_recorded"}
    assert _row(live, "room_mve_a_000101") == row


@pytest.mark.parametrize("what", ["payload", "attach_key", "other_seat"])
def test_a_different_record_for_the_same_game_and_seat_is_a_conflict_stamped_once(live, what):
    seat, other, third = _ids({"payload": 2, "attach_key": 3, "other_seat": 4}[what], 3)
    ids = live.run(_players(live.sm, seat, other, third))
    stable = "room_mve_b_%s" % what
    assert live.run(_store(live.sm, _env(seat, other, stable), ids)) == {"status": "recorded"}
    first = _row(live, stable)
    changed = fx.record()
    changed["s"]["n"] += 1
    again = {"payload": _env(seat, other, stable, changed),
             "attach_key": _env(seat, other, stable, attach=stable + "_r2"),
             "other_seat": _env(seat, third, stable)}[what]
    assert live.run(_store(live.sm, again, ids)) == (409, "conflict")
    stamped = _row(live, stable)
    assert stamped["conflict_kind"] == what and stamped["conflict_at"] is not None
    kept = ("attach_key", "other_player_id", "payload", "payload_sha256", "received_at")
    assert [stamped[k] for k in kept] == [first[k] for k in kept]
    # a second conflict, of another kind, leaves the first stamp
    other_kind = (_env(seat, other, stable, attach=stable + "_r3") if what != "attach_key"
                  else _env(seat, third, stable, attach=stable + "_r1"))
    assert live.run(_store(live.sm, other_kind, ids)) == (409, "conflict")
    assert _row(live, stable) == stamped


def test_both_seats_of_one_game_each_have_their_record(live):
    seat, other = _ids(5, 2)
    ids = live.run(_players(live.sm, seat, other))
    stable = "room_mve_c_000101"
    assert live.run(_store(live.sm, _env(seat, other, stable), ids)) == {"status": "recorded"}
    assert live.run(_store(live.sm, _env(other, seat, stable), ids)) == {"status": "recorded"}
    assert len(live.run(_rows(live.sm, "SELECT id FROM movement_evidence WHERE stable_game_key = :k",
                              k=stable))) == 2


def test_40_records_in_an_hour_are_stored_and_the_41st_is_429(live):
    """The number is written here, never read from the module."""
    seat, other = _ids(6, 2)
    ids = live.run(_players(live.sm, seat, other))
    for i in range(40):
        assert live.run(_store(live.sm, _env(seat, other, "room_mve_d_%06d" % i), ids)) == {
            "status": "recorded"}, i
    late = _env(seat, other, "room_mve_d_009999")
    assert live.run(_store(live.sm, late, ids)) == (429, "seat_hourly_cap")
    assert _row(live, "room_mve_d_009999") is None
    # a repeat of a stored one is answered as before, and the other seat has its own count
    assert live.run(_store(live.sm, _env(seat, other, "room_mve_d_000000"), ids)) == {
        "status": "already_recorded"}
    assert live.run(_store(live.sm, _env(other, seat, "room_mve_d_009999"), ids)) == {"status": "recorded"}
    # a record older than the hour is not counted
    live.run(_write(live.sm, "UPDATE movement_evidence SET received_at = now() - interval '61 minutes' "
                             "WHERE stable_game_key = 'room_mve_d_000000'"))
    assert live.run(_store(live.sm, _env(seat, other, "room_mve_d_009998"), ids)) == {"status": "recorded"}


def test_the_count_and_the_store_are_one_step_for_one_seat(live):
    """Session A holds the seat's advisory lock and has inserted the seat's
    40th record, not committed. Session B's store of a 41st game waits on that
    lock (seen in pg_blocking_pids) and, once A commits, answers 429. The lock's
    key is written here."""
    seat, other = _ids(7, 2)
    ids = live.run(_players(live.sm, seat, other))
    for i in range(39):
        assert live.run(_store(live.sm, _env(seat, other, "room_mve_e_%06d" % i), ids)) == {
            "status": "recorded"}, i
    fortyfirst = _env(seat, other, "room_mve_e_000040")

    async def race():
        async with live.sm() as a, live.sm() as b, live.sm() as watch:
            await a.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                            {"k": "movement_evidence:%s" % ids[seat]})
            await a.execute(text(
                "INSERT INTO movement_evidence (stable_game_key, attach_key, seat_player_id, "
                "  other_player_id, payload, payload_sha256) "
                "VALUES ('room_mve_e_000039', 'room_mve_e_000039_r1', :s, :o, CAST('{}' AS jsonb), :d)"),
                {"s": ids[seat], "o": ids[other], "d": "0" * 64})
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
    assert answer == (429, "seat_hourly_cap")
    assert _row(live, "room_mve_e_000040") is None


# -- retention ------------------------------------------------------------------------------

async def _match(sm, p1, p2, attach, *, ranked=True, ended_s=600):
    async with sm() as db:
        m = models.Match(player1_id=p1, player2_id=p2, p1_rounds_won=5, p2_rounds_won=0,
                         winner_id=p1, photon_room_id=attach, is_ranked=ranked,
                         ended_at=datetime.now(timezone.utc) - timedelta(seconds=ended_s))
        db.add(m)
        await db.commit()
        return m.id


def _stored(live, ids, seat, other, stable):
    assert live.run(_store(live.sm, _env(seat, other, stable), ids)) == {"status": "recorded"}


@pytest.mark.parametrize("seat_is_player1", [True, False])
def test_a_record_gets_the_ranked_match_of_its_two_seats_in_either_order(live, seat_is_player1):
    seat, other = _ids(8 if seat_is_player1 else 9, 2)
    ids = live.run(_players(live.sm, seat, other))
    stable = "room_mve_f_%d" % seat_is_player1
    _stored(live, ids, seat, other, stable)
    pair = (ids[seat], ids[other]) if seat_is_player1 else (ids[other], ids[seat])
    mid = live.run(_match(live.sm, *pair, stable + "_r1"))
    out = live.run(mve.mve_retention_pass(live.sm, False))
    assert out == {"attached": 1}
    assert _row(live, stable)["match_id"] == mid
    assert live.run(mve.mve_retention_pass(live.sm, False)) == {"attached": 0}


@pytest.mark.parametrize("case_no,why", [(10, "casual"), (11, "just_ended"), (12, "another_pair"),
                                         (13, "another_attach_key")])
def test_a_match_that_is_not_this_records_leaves_it_without_one(live, case_no, why):
    seat, other, third = _ids(case_no, 3)
    ids = live.run(_players(live.sm, seat, other, third))
    stable = "room_mve_g_%s" % why
    _stored(live, ids, seat, other, stable)
    live.run(_match(live.sm, ids[seat], ids[third if why == "another_pair" else other],
                    stable + ("_r2" if why == "another_attach_key" else "_r1"),
                    ranked=why != "casual", ended_s=30 if why == "just_ended" else 600))
    out = live.run(mve.mve_retention_pass(live.sm, False))
    row = _row(live, stable)
    # out of the later cases' counts: a match that had just ended is ready 90 s from here
    live.run(_write(live.sm, "DELETE FROM movement_evidence WHERE stable_game_key = :k", k=stable))
    assert out == {"attached": 0} and row["match_id"] is None


def _aged(live, stable, days):
    live.run(_write(live.sm, "UPDATE movement_evidence SET received_at = now() - make_interval(days => "
                             "CAST(:d AS int)) - interval '1 minute' WHERE stable_game_key = :k",
                    d=days, k=stable))


def test_a_record_without_a_match_is_removed_after_14_days_and_only_when_purging(live):
    """14 is written here. One record 13 days old, one 14, and one 14 days old
    whose match is there: the pass attaches it first and keeps it."""
    seat, other = _ids(14, 2)
    ids = live.run(_players(live.sm, seat, other))
    for name, days in (("young", 13), ("old", 14), ("matched", 14)):
        _stored(live, ids, seat, other, "room_mve_h_" + name)
        _aged(live, "room_mve_h_" + name, days)
    live.run(mve.mve_retention_pass(live.sm, False))
    assert _row(live, "room_mve_h_old") is not None
    mid = live.run(_match(live.sm, ids[seat], ids[other], "room_mve_h_matched_r1"))
    out = live.run(mve.mve_retention_pass(live.sm, True))
    assert (out["attached"], out["expired"]) == (1, 1), out
    assert _row(live, "room_mve_h_old") is None
    assert _row(live, "room_mve_h_young") is not None
    assert _row(live, "room_mve_h_matched")["match_id"] == mid


def test_the_lists_leave_a_record_after_120_days_and_the_rest_stays(live):
    """120 is written here."""
    seat, other = _ids(15, 2)
    ids = live.run(_players(live.sm, seat, other))
    for name, days in (("young", 119), ("old", 120)):
        stable = "room_mve_i_" + name
        _stored(live, ids, seat, other, stable)
        _aged(live, stable, days)
        live.run(_match(live.sm, ids[seat], ids[other], stable + "_r1"))
    out = live.run(mve.mve_retention_pass(live.sm, True))
    assert (out["attached"], out["lists"], out["expired"]) == (2, 1, 0), out
    young, old = _row(live, "room_mve_i_young"), _row(live, "room_mve_i_old")
    assert young["payload"] == fx.record() and young["lists_purged_at"] is None
    want = fx.record()
    want["s"] = {k: want["s"][k] for k in ("n", "g", "omit")}
    want["o"] = [{k: want["o"][0][k] for k in ("n", "g", "omit")}]
    assert old["payload"] == want and old["lists_purged_at"] is not None
    # the digest and the size are of the record as it was sent
    assert (old["payload_sha256"], old["payload_bytes"]) == (young["payload_sha256"], young["payload_bytes"])
    assert live.run(mve.mve_retention_pass(live.sm, True))["lists"] == 0
    # its writer's retry is still the same record
    assert live.run(_store(live.sm, _env(seat, other, "room_mve_i_old"), ids)) == {
        "status": "already_recorded"}


# -- the route through main ------------------------------------------------------------------

class Req:
    def __init__(self, body=None, token=None, raw=None):
        self._b = raw if raw is not None else json.dumps(body).encode()
        self.headers = {"X-Mod-Version": "1.41.0"}
        if token:
            self.headers["X-Session-Token"] = token
        self.client = None
        self.url = "http://movement-evidence.test/"
        self.state = types.SimpleNamespace()

    async def body(self):
        return self._b

    async def stream(self):
        yield self._b


async def _session(sm, steam):
    token = "mve-" + uuid.uuid4().hex
    await _write(sm, "INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at) "
                     "VALUES (:s, encode(sha256(convert_to(:t, 'UTF8')), 'hex'), true, now(), "
                     "        now() + interval '1 hour')", s=steam, t=token)
    return token


async def _post(sm, body, token, raw=None):
    async with sm() as db:
        r = await main.submit_movement_evidence(Req(body, token, raw), db)
    if isinstance(r, dict):
        return 200, r
    return r.status_code, json.loads(r.body)


def _seats(live, case_no):
    seat, other = _ids(case_no, 2)
    live.run(_players(live.sm, seat, other))
    return seat, other, live.run(_session(live.sm, seat))


def test_the_route_stores_a_record_and_answers_its_repeat(live, signing, switched_on):
    seat, other, token = _seats(live, 20)
    body = fx.body(seat=seat, other=other, stable="room_mve_r_000120")
    assert live.run(_post(live.sm, body, token)) == (200, {"status": "recorded"})
    assert live.run(_post(live.sm, body, token)) == (200, {"status": "already_recorded"})
    assert _row(live, "room_mve_r_000120")["header_mod_version"] == "1.41.0"
    changed = fx.record()
    changed["s"]["n"] += 1
    assert live.run(_post(live.sm, fx.body(changed, seat=seat, other=other, stable="room_mve_r_000120"),
                          token)) == (409, {"status": "conflict"})


def test_without_a_session_for_the_named_seat_the_answer_is_401_before_the_switch(live, signing):
    """The switch is off here, so a 401 also says that the session is asked first."""
    seat, other, token = _seats(live, 21)
    live.run(_switch(live.sm, None))
    body = fx.body(seat=seat, other=other, stable="room_mve_r_000121")
    assert live.run(_post(live.sm, body, None)) == (401, {"detail": "seat_session"})
    assert live.run(_post(live.sm, body, "mve-no-such-session")) == (401, {"detail": "seat_session"})
    # the other seat's session is not this seat's
    swapped = fx.body(seat=other, other=seat, stable="room_mve_r_000121")
    assert live.run(_post(live.sm, swapped, token)) == (401, {"detail": "seat_session"})
    assert live.run(_post(live.sm, body, token)) == (404, {"error": "movement_evidence_off"})


@pytest.mark.parametrize("value", [None, "0"])
def test_while_off_the_answer_is_404_with_its_word_and_nothing_is_stored(live, signing, value):
    """404 is the answer the client queue keeps a record on until its next
    launch. A malformed body is answered the same: the switch is asked first."""
    seat, other, token = _seats(live, 22 if value is None else 23)
    stable = "room_mve_r_off_%s" % value
    body = fx.body(seat=seat, other=other, stable=stable)
    live.run(_switch(live.sm, value))
    try:
        assert live.run(_post(live.sm, body, token)) == (404, {"error": "movement_evidence_off"})
        assert live.run(_post(live.sm, dict(body, extra=1), token)) == (
            404, {"error": "movement_evidence_off"})
        assert _row(live, stable) is None
        live.run(_switch(live.sm, "1"))
        assert live.run(_post(live.sm, body, token)) == (200, {"status": "recorded"})
    finally:
        live.run(_switch(live.sm, None))


@pytest.mark.parametrize("fault,answer", [
    ("contract", (400, {"detail": "contract"})),
    ("size", (413, {"detail": "record_bytes"})),
    ("signature", (403, {"detail": "signature"})),
    ("record", (422, {"detail": "o.pk"})),
    ("repeated_name", (422, {"detail": "record_dup"})),
    ("unknown_key", (422, {"detail": "record"})),
])
def test_each_refusal_stores_nothing_and_its_control_is_stored(live, signing, switched_on, fault, answer):
    names = ("contract", "size", "signature", "record", "repeated_name", "unknown_key")
    seat, other, token = _seats(live, 24 + names.index(fault))
    stable = "room_mve_r_" + fault
    base = {"seat": seat, "other": other, "stable": stable}
    if fault == "contract":
        body = dict(fx.body(**base), contract=2)
    elif fault == "size":
        body = fx.body(text=fx.padded(3073), **base)
    elif fault == "signature":
        body = fx.body(sign_key="another-key", **base)
    elif fault == "repeated_name":
        body = fx.body(text=fx.dumps(fx.record()).replace('"late":0', '"late":0,"late":0'), **base)
    else:
        rec = fx.record()
        if fault == "record":
            rec["o"][0]["pk"] = [1, 2]
        else:
            rec["s"]["a_name_of_its_own"] = 1
        body = fx.body(rec, **base)
    assert live.run(_post(live.sm, body, token)) == answer
    assert _row(live, stable) is None
    assert live.run(_post(live.sm, fx.body(**base), token)) == (200, {"status": "recorded"})


def test_an_envelope_that_names_a_member_twice_is_400_after_the_session_and_the_switch(live, signing):
    seat, other, token = _seats(live, 32)
    stable = "room_mve_r_000132"
    good = json.dumps(fx.body(seat=seat, other=other, stable=stable)).encode()
    twice = b'{"contract":0,' + good[1:]
    live.run(_switch(live.sm, None))
    assert live.run(_post(live.sm, None, None, raw=twice)) == (401, {"detail": "seat_session"})
    assert live.run(_post(live.sm, None, token, raw=twice)) == (404, {"error": "movement_evidence_off"})
    live.run(_switch(live.sm, "1"))
    try:
        assert live.run(_post(live.sm, None, token, raw=twice)) == (400, {"detail": "body_dup"})
        assert _row(live, stable) is None
        assert live.run(_post(live.sm, None, token, raw=good)) == (200, {"status": "recorded"})
    finally:
        live.run(_switch(live.sm, None))


def test_a_seat_or_other_that_names_no_player_is_409_not_ready(live, signing, switched_on):
    seat, other, unknown = _ids(30, 3)
    live.run(_players(live.sm, seat, other))
    token = live.run(_session(live.sm, seat))
    body = fx.body(seat=seat, other=unknown, stable="room_mve_r_000130")
    assert live.run(_post(live.sm, body, token)) == (409, {"status": "not_ready"})
    assert _row(live, "room_mve_r_000130") is None
    assert live.run(_rows(live.sm, "SELECT id FROM players WHERE steam_id = :s", s=unknown)) == []


def test_the_hourly_cap_is_answered_429_with_a_retry_after(live, signing, switched_on, monkeypatch):
    seat, other, token = _seats(live, 31)
    monkeypatch.setattr(mve, "MVE_HOURLY_CAP", 0)

    async def post():
        async with live.sm() as db:
            return await main.submit_movement_evidence(
                Req(fx.body(seat=seat, other=other, stable="room_mve_r_000131"), token), db)
    r = live.run(post())
    assert r.status_code == 429 and r.headers["Retry-After"] == "600"
    assert json.loads(r.body) == {"error": "rate_limited", "field": "seat_hourly_cap"}


# -- the refusal census (no database) -----------------------------------------------------------

def test_the_census_knows_the_route_and_counts_each_word_as_itself():
    mod, path, parsers = main._EVC_KINDS["move"]
    assert mod is mve and path == "/api/v1/matches/movement-evidence"
    assert main._EVC_PATH_KINDS[path] == "move" and main._tev in parsers
    for word in ("movement_evidence_off", "seat_hourly_cap", "conflict", "signature", "contract",
                 "record", "record_bytes", "record_dup", "body_dup", "s.h", "o.pk", "s.key_order", "x"):
        assert main._evc_field(word) == word, word
    assert main._evc_field("s.a_name_of_its_own") == "unlisted"


@pytest.mark.parametrize("lock,statement", (("200ms", "15s"), ("15s", "200ms")),
                         ids=("the lock limit", "the statement limit"))
def test_a_pass_that_is_held_up_ends_and_the_step_behind_it_runs(live, monkeypatch, capsys, lock, statement):
    """Another session holds the table. The pass ends at either limit, its error
    stands in the worker's line, and the 2v2 and FFA step runs. The other steps
    are stand-ins that note their turn."""
    ran = []

    def step(name):
        async def run(*_args, **_kw):
            ran.append(name)
        return run
    for mod, names in ((main._sev, ("games_pass", "sitting_pass", "purge_pass")),
                       (main._ice, ("ice_games_pass", "ice_purge_pass")),
                       (main._cev, ("games_pass", "purge_pass")), (main._cbev, ("games_pass", "purge_pass")),
                       (main._mode, ("worker_step",)), (main._tatt, ("worker_step",)), (main._forget, ("sweep",))):
        for name in names:
            monkeypatch.setattr(mod, name, step(mod.__name__ + "." + name))
    refused = types.SimpleNamespace(word="refused", reason="work: try 1 of 9, tries again")
    monkeypatch.setattr(main._review_rules, "refresh_rules", lambda: refused)
    monkeypatch.setattr(main, "_review_pass_line", lambda word, *_args: "pass line: " + word)
    monkeypatch.setattr(mve, "MVE_PASS_LOCK", lock)
    monkeypatch.setattr(mve, "MVE_PASS_STATEMENT", statement)

    async def go():
        async with live.sm() as holder:
            await holder.execute(text("LOCK TABLE movement_evidence IN ACCESS EXCLUSIVE MODE"))
            try:
                await asyncio.wait_for(main.review_worker_pass(live.sm, True), 10)
            finally:
                await holder.rollback()
    live.run(go())
    assert ran[-3:] == ["mode_evidence.worker_step", "team_attach.worker_step", "evidence_forget.sweep"]
    printed = capsys.readouterr().out
    assert "[MOVEMENT-EVIDENCE] {'error': " in printed
    assert "pass line: refused (work: try 1 of 9, tries again)" in printed    # the pass names a refusal's reason
    assert set(live.run(mve.mve_retention_pass(live.sm, True))) == {"attached", "lists", "expired"}


def test_the_limits_of_a_pass_are_seconds():
    assert (mve.MVE_PASS_LOCK, mve.MVE_PASS_STATEMENT) == ("3s", "15s")


def test_the_review_worker_runs_the_retention_pass_with_its_purge_word():
    """Read in the source of main's worker, as the card and combat lanes read
    theirs; the pass is awaited after the combat pass's two steps and before the
    2v2 and FFA step, which test_cheat_modes_rules keeps after every pass."""
    import inspect
    src = inspect.getsource(main.review_worker_pass)
    call = "await _mev.mve_retention_pass(session_factory, purge)"
    assert src.count(call) == 1
    assert (src.index("_cbev.purge_pass(session_factory)") < src.index(call)
            < src.index("_mode.worker_step(session_factory"))
