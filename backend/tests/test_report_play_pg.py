"""R-008's seats and band statements against a REAL PostgreSQL
(backend/api/report_play.py; the band's is aim_normal.py's), and the order of the
combat loader's rows. What the usual ranges' statements select is held by
test_admin_cheat_play_db.py; the route's test here holds that they run beside
the report's own in one transaction.

test_report_play.py holds the rules over planted rows; this file proves what
the statements select: a seat record belongs to a game only by the game's room
key and its two players, of two records of one seat the newest comes first, and
the band reads one measurement version, one source and the last days only. Each filter has a decoy row that only it leaves out,
and a mutant of the statement without the filter, which the same check refuses.

The lab, its DSN (SESSION_REPORT_TEST_PG_DSN) and the rule that the database
must be a throwaway one on this machine are test_session_report_pg.py's. This
file seeds players and games of its own, and empties combat_player_daily in
that lab first: the band has no key of its own, so rows of an earlier run
would count.
"""
import asyncio
import json
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

import aim_normal
import combat_evidence
import combat_evidence_fixtures as cfx
import combat_player_events
import main
import report_play
import seat_evidence_fixtures as sfx
import test_report_play as trp
import test_session_report_pg as pg

pytestmark = pg.pytestmark

RUN = uuid.uuid4().hex[:10]
P, Q, X = (str(uuid.uuid4()) for _ in range(3))
STEAM = {k: "7656119%010d" % (uuid.uuid4().int % 10 ** 10) for k in (P, Q, X)}
G1, G2, G3, G4 = (str(uuid.uuid4()) for _ in range(4))
ROOM = {G1: "r008a_%s_r1" % RUN, G2: "r008b_%s_r1" % RUN, G3: None, G4: "r008d_%s_r1" % RUN}
TODAY = datetime.now(timezone.utc).date()


def _bins(**kw):
    return trp.hist_of(**kw)


async def _seed(conn):
    ins = pg._ins
    await ins(conn, "players", id=P, steam_id=STEAM[P], display_name="Pia", mod_version="1.41.2",
              mod_seen_at=pg.T0)
    await ins(conn, "players", id=Q, steam_id=STEAM[Q], display_name="Quinn")     # never signed in
    await ins(conn, "players", id=X, steam_id=STEAM[X], display_name="Xeno", steam_auth_seen_at=pg.T0)
    for i, g in enumerate((G1, G2, G3, G4)):
        start = pg.T0 + timedelta(minutes=10 * i)
        await ins(conn, "matches", id=g, is_ranked=True, started_at=start, created_at=start,
                  ended_at=start + timedelta(minutes=5), duration_seconds=300, player1_id=P, player2_id=Q,
                  winner_id=P, p1_rounds_won=5, p2_rounds_won=2, p1_points_total=10, p2_points_total=5,
                  photon_room_id=ROOM[g], reported_by=P, reporter_mod_version="1.41.2",
                  p1_blocks_activated=5, p1_blocks_successful=0)

    async def seat(key, attach, imp, *, other=Q, purged=False, sent=(), at=pg.T0):
        rec = sfx.base_record(imp=imp, blk_sent=[list(e) for e in sent], other_build="1.41.0|STANDALONE|abc")
        if purged:
            del rec["blk_sent"]
        await ins(conn, "seat_evidence", stable_game_key="%s_%s" % (RUN, key), attach_key=attach,
                  seat_player_id=P, other_player_id=other, payload=json.dumps(rec),
                  received_at=at, lists_purged_at=pg.T0 if purged else None)
    # The newest received, so a statement that let them in would read them first:
    # the same room with another player, then another room with this pair.
    late, early = pg.T0 + timedelta(hours=1), pg.T0 - timedelta(hours=1)
    await seat("d1", ROOM[G1], [50, 49, 1], other=X, at=late)
    await seat("d2", "r008z_%s_r1" % RUN, [90, 89, 1], at=late)
    # G1's record, between two older ones: neither the first stored nor the last.
    await seat("o1", ROOM[G1], [70, 0, 70], at=early)
    await seat("g1", ROOM[G1], [11, 4, 7], sent=[(1, 0, 0, 0), (2, 3, 1, 200)])
    await seat("o2", ROOM[G1], [80, 0, 80], at=early)
    await seat("g4", ROOM[G4], [6, 2, 4], purged=True)

    lo, hi = sorted((P, Q))

    async def fight(key, refused, at, *, game=G1, seat=P, other=Q, attached=True):
        rec = cfx.empty_record()
        rec["a1s"], rec["a1sum"][0] = _bins(b3=4, b4=5, b10=1), [10, 1, 1, 3]
        rec["b5_tot"] = cfx.named_row("b5_tot", own_refused=refused)
        key = "%s_%s" % (RUN, key)
        await ins(conn, "combat_evidence", stable_game_key=key, attach_key=ROOM[game], seat_player_id=seat,
                  other_player_id=other, consts_version=1, payload=json.dumps(rec), received_at=at)
        if attached:
            await ins(conn, "combat_games", stable_game_key=key, pair_lo=lo, pair_hi=hi, match_id=game)
    await fight("co1", 70, early)
    await fight("c1", 3, pg.T0)
    await fight("co2", 80, early)
    # G2's record is stored and no pass of the worker has attached it. Each of the next four names somebody who did
    # not play the game of its room; the last is Quinn's own record of G4.
    await fight("c2", 6, pg.T0, game=G2, attached=False)
    await fight("x1", 1, pg.T0, game=G4, other=X, attached=False)
    await fight("x2", 1, pg.T0, game=G4, seat=X, attached=False)
    await fight("y1", 1, pg.T0, seat=Q, other=X, attached=False)
    await fight("y2", 1, pg.T0, seat=X, other=P, attached=False)
    await fight("c4", 1, pg.T0, game=G4, seat=Q, other=P, attached=False)

    await conn.execute("DELETE FROM combat_player_daily")

    async def day(who, back, hist, *, source="self", coverage="one", version=1):
        await ins(conn, "combat_player_daily", subject_player_id=who, utc_day=TODAY - timedelta(days=back),
                  source=source, coverage=coverage, consts_version=version, games=1,
                  sums=json.dumps({} if hist is None else {"a1s": hist, "a1p": [7] * 16}))
    await day(P, 1, _bins(b0=1, b3=2))
    await day(P, 1, _bins(b3=5), coverage="paired")
    await day(P, 9, _bins(b15=4))
    await day(P, 1, _bins(b7=1000), version=2)
    await day(P, 1, _bins(b8=2000), source="meas")
    await day(P, 100, _bins(b9=3000))
    await day(Q, 2, _bins(b1=6))
    await day(X, 2, None)              # a day whose aim set was left out as incomplete


@pytest.fixture(scope="module", autouse=True)
def seeded():
    if not pg._RAW_DSN or pg.asyncpg is None:
        yield
        return

    async def go():
        schema, failed = await pg._ensure_schema()
        conn = await pg.asyncpg.connect(pg.PLAIN_DSN, server_settings={"search_path": schema})
        try:
            await _seed(conn)
        finally:
            await conn.close()
        return schema, failed
    pg._LAB["schema"], pg._LAB["failed"] = asyncio.run(go())
    yield


def _with_db(fn):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool

    async def go():
        engine = create_async_engine(pg.ASYNC_DSN, poolclass=NullPool,
                                     connect_args={"server_settings": {"search_path": pg._LAB["schema"]}})
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                return await fn(db)
        finally:
            await engine.dispose()
    return asyncio.run(go())


def _facts(rp):
    rows = _with_db(lambda db: rp.rplay_rows(db, rp.RPLAY_SEATS_SQL, {"rp_ids": [G1, G2, G3, G4], "rp_n": 96}))
    assert rows is not None, "the seats statement failed"
    return rp.rplay_facts(rows)


def check_room(rp):
    f = _facts(rp)
    assert set(f) == {G1, G2, G3, G4}
    assert f[G2]["seat"] == {} and f[G3]["seat"] == {}, "a record of another room was read for this game"


def check_pair(rp):
    f = _facts(rp)
    assert f[G1]["seat"] == {P: {"imp": (11, 4), "echo": 1, "purged": False}}, \
        "a record about another player was read for this game"


def check_newest_seat(rp):
    assert _facts(rp)[G1]["seat"][P]["imp"] == (11, 4), "an older record of the same seat was read for this game"


def check_one_row_per_seat(rp):
    """G1's room holds three records of P: they take one place in the limit, never three."""
    rows = _with_db(lambda db: rp.rplay_rows(db, rp.RPLAY_SEATS_SQL, {"rp_ids": [G1, G2, G3, G4], "rp_n": 96}))
    assert rows is not None and len(rows) == 4, "older records of a seat take places in the limit"


def check_facts(rp):
    f = _facts(rp)
    assert f[G4]["seat"] == {P: {"imp": (6, 2), "echo": None, "purged": True}}
    assert f[G2]["never"] == {P: False, Q: True}
    assert f[G2]["build"] == {P: (1, 41, 2)} and f[G1]["build"] == {P: (1, 41, 2), Q: (1, 41, 0)}


def check_combat_stored(rp):
    f = _facts(rp)
    assert f[G3]["combat"] == {P: False, Q: False}, "a combat record of another room was counted for this game"
    assert f[G4]["combat"] == {P: False, Q: True} and f[G1]["combat"] == {P: True, Q: False}, \
        "a combat record about another player was counted for this game"
    assert f[G2]["combat"] == {P: True, Q: False}, "a combat record that is not attached yet was not seen"


def _band_rows(rp):
    rows = _with_db(lambda db: rp.rplay_rows(db, rp._rplay_an.AN_SQL, {
        "an_cv": 1, "an_today": TODAY, "an_days": 60, "an_least": 0, "an_lim": 5000}))
    assert rows is not None, "the band statement failed"
    return sorted([int(n or 0) for n in r["h"]] for r in rows)


BAND_WANT = sorted([_bins(b0=1, b3=7, b15=4), _bins(b1=6), [0] * 16])


def check_band_version(rp):
    assert not any(h[7] for h in _band_rows(rp)), "another measurement version is in the band"


def check_band_source(rp):
    assert not any(h[8] for h in _band_rows(rp)), "what the other player measured is in the band"


def check_band_days(rp):
    assert not any(h[9] for h in _band_rows(rp)), "a day past the window is in the band"


def check_band_sums(rp):
    assert _band_rows(rp) == BAND_WANT, "the days and coverages are not summed per player"


MUTANTS = [
    (check_room, "rpe.attach_key = rpm.photon_room_id", "TRUE", "a record of another room was read for this game"),
    (check_pair, "rpe.other_player_id = rpm.player2_id)", "TRUE)",
     "a record about another player was read for this game"),
    (check_newest_seat, "rpe.received_at DESC, rpe.id DESC", "rpe.id",
     "an older record of the same seat was read for this game"),
    (check_one_row_per_seat, "SELECT DISTINCT ON (rpm.id, rpe.seat_player_id) ", "SELECT ",
     "older records of a seat take places in the limit"),
    (check_combat_stored, "rpc1.attach_key = rpm.photon_room_id", "TRUE",
     "a combat record of another room was counted for this game"),
    (check_combat_stored, "rpc2.attach_key = rpm.photon_room_id", "TRUE",
     "a combat record of another room was counted for this game"),
    (check_combat_stored, "rpc1.other_player_id = rpm.player2_id", "TRUE",
     "a combat record about another player was counted for this game"),
    (check_combat_stored, "rpc2.other_player_id = rpm.player1_id", "TRUE",
     "a combat record about another player was counted for this game"),
    (check_combat_stored, "rpc1.seat_player_id = rpm.player1_id", "TRUE",
     "a combat record about another player was counted for this game"),
    (check_combat_stored, "rpc2.seat_player_id = rpm.player2_id", "TRUE",
     "a combat record about another player was counted for this game"),
    (check_band_version, "d.consts_version = CAST(:an_cv AS smallint)", "CAST(:an_cv AS smallint) IS NOT NULL",
     "another measurement version is in the band"),
    (check_band_source, "d.source = 'self'", "TRUE", "what the other player measured is in the band"),
    (check_band_days, "d.utc_day > CAST(", "d.utc_day <> CAST(", "a day past the window is in the band"),
    (check_band_sums, "GROUP BY d.subject_player_id", "GROUP BY d.subject_player_id, d.utc_day",
     "the days and coverages are not summed per player"),
]
CHECKS = [check_room, check_pair, check_newest_seat, check_one_row_per_seat, check_facts, check_combat_stored,
          check_band_version, check_band_source, check_band_days, check_band_sums]


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__)
def test_statement(check):
    check(report_play)


@pytest.mark.parametrize("check, old, new, reason", MUTANTS, ids=[m[0].__name__ for m in MUTANTS])
def test_statement_mutant_reds(check, old, new, reason):
    with pytest.raises(AssertionError, match=reason):
        check(trp.mutated(old, new))


def test_a_slow_band_is_cut_at_its_own_time_and_the_limit_goes_no_further(monkeypatch):
    """The band's statement ends at the report's time for it and only its own value is missing; the statement after a
    band, read or cut, has another limit."""
    monkeypatch.setattr(report_play, "RPLAY_USUAL_MS", 700)
    whole = aim_normal.AN_SQL

    async def limit(db):
        return (await db.execute(text("SELECT current_setting('statement_timeout')"))).scalar()

    async def ask(db):
        before = await limit(db)
        band = await report_play.rplay_band(db)
        return band["reason"], before, await limit(db), dict(db.info)
    try:
        for sql, want in ((whole, "few_players"), ("SELECT pg_sleep(9) AS h", "not_read")):
            aim_normal._AN_CACHE.clear()
            monkeypatch.setattr(aim_normal, "AN_SQL", sql)
            reason, before, after, info = _with_db(ask)
            assert (reason, info) == (want, {})
            assert after == ("5s" if sql is whole else before), (before, after)
    finally:
        aim_normal._AN_CACHE.clear()


# -- the limits of the seats statement -------------------------------------------------------

SEATS = {"rp_ids": [G1, G2, G3, G4], "rp_n": 96}
BEFORE = ("4s", "9s")                     # the lock and statement limits of the transaction the statement runs in


async def _limits(db):
    return tuple((await db.execute(text(
        "SELECT current_setting('lock_timeout'), current_setting('statement_timeout')"))).one())


async def _timed(db, rp, sql, params):
    """The rows of one statement of rplay_rows and the seconds it took, in a transaction with limits of its own."""
    await db.execute(text("SELECT set_config('lock_timeout', :lt, true), set_config('statement_timeout', :st, true)"),
                     dict(zip(("lt", "st"), BEFORE)))
    began = time.monotonic()
    rows = await rp.rplay_rows(db, sql, params)
    return rows, time.monotonic() - began


HOLD = ("BEGIN", "SET LOCAL idle_in_transaction_session_timeout = '8s'",       # let go even if nobody asks it to
        "LOCK TABLE seat_evidence IN ACCESS EXCLUSIVE MODE")


async def _hold():
    """Another session that holds the seat records' table."""
    holder = await pg.asyncpg.connect(pg.PLAIN_DSN, server_settings={"search_path": pg._LAB["schema"]})
    for sql in HOLD:
        await holder.execute(sql)
    return holder


def check_held_table(rp):
    """The statement gives a held table up after its own lock limit, and the transaction goes on."""
    async def ask(db):
        holder = await _hold()
        try:
            rows, took = await _timed(db, rp, rp.RPLAY_SEATS_SQL, SEATS)
        finally:
            await holder.close()
        return rows, took, (await db.execute(text("SELECT 1"))).scalar()
    rows, took, goes_on = _with_db(ask)
    assert rows is None and goes_on == 1
    assert took < 1.5, "a report waits longer than its lock limit for a held table"


def check_slow_statement(rp):
    rows, took = _with_db(lambda db: _timed(db, rp, "SELECT pg_sleep(4) AS seat_player_id", {}))
    assert rows is None and took < 3.5, "a slow statement is not cut at its own limit"


def check_limits_back(rp):
    async def ask(db):
        failed, _took = await _timed(db, rp, "SELECT 1 / 0 AS seat_player_id", {})
        after_failure = await _limits(db)
        rows, _took = await _timed(db, rp, rp.RPLAY_SEATS_SQL, SEATS)
        return failed, after_failure, rows, await _limits(db)
    failed, after_failure, rows, after_answer = _with_db(ask)
    assert failed is None and len(rows) == 4
    assert after_failure == BEFORE, "after a failure the limits stay on the report's transaction"
    assert after_answer == BEFORE, "after an answer the limits stay on the report's transaction"


LIMIT_MUTANTS = [
    (check_held_table, '"lt": str(RPLAY_SEATS_LOCK_MS)', '"lt": "0"',
     "a report waits longer than its lock limit for a held table"),
    (check_slow_statement, '"st": str(RPLAY_SEATS_MS)', '"st": "0"', "a slow statement is not cut at its own limit"),
    (check_limits_back, "await savepoint.rollback()", "pass",
     "after an answer the limits stay on the report's transaction"),
]


@pytest.mark.parametrize("check", (check_held_table, check_slow_statement, check_limits_back),
                         ids=lambda c: c.__name__)
def test_the_seats_statement_has_limits_of_its_own(check):
    check(report_play)


@pytest.mark.parametrize("check, old, new, reason", LIMIT_MUTANTS, ids=[m[0].__name__ for m in LIMIT_MUTANTS])
def test_a_mutant_of_those_limits_reds(check, old, new, reason):
    with pytest.raises(AssertionError, match=reason):
        check(trp.mutated(old, new))


def test_the_route_answers_while_the_seat_records_are_held(monkeypatch, capsys):
    """Another session holds the table: the report comes, with its counters and the combat record's values, and says
    of the seat record's values that they are missing, without a word why. Were the statement to wait, the holder
    would be ended first and the values would be there."""
    async def _ok(request, steam_id, db):
        return steam_id == STEAM[P]
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)
    aim_normal._AN_CACHE.clear()
    loop = asyncio.new_event_loop()                    # the holder's own: _report runs one for itself
    try:
        holder = loop.run_until_complete(_hold())
        try:
            env = pg._report(STEAM[P], match=G1, stats="1")
        finally:
            loop.run_until_complete(holder.close())
    finally:
        loop.close()
        aim_normal._AN_CACHE.clear()
    assert "[RPLAY-UNREAD] seats: " in capsys.readouterr().out
    mine = env["games"][0]["blk"][0]
    assert (mine["state"], mine["used"], mine["ref_state"], mine["refused"]) == ("ok", 5, "ok", 3)
    assert (mine["hit_state"], mine["echo_state"]) == ("missing", "missing")
    assert "hit_why" not in mine and "faced" not in mine


def check_newest_fight():
    """The combat loader's first row of a seat, the one `pstats`, `blk` and `aim2` take, is the newest."""
    got = _with_db(lambda db: combat_player_events.combat_records_for_matches(db, [G1]))[G1]
    at = cfx.cm.IX["b5_tot"]["own_refused"]
    assert [r["rec"]["b5_tot"][at] for r in got][0] == 3, "an older combat record of the same seat comes first"


def test_the_combat_loader_gives_the_newest_record_of_a_seat_first(monkeypatch):
    check_newest_fight()
    sql = combat_player_events.COMBAT_RECORDS_FOR_MATCHES_SQL
    assert sql.count(", e.received_at DESC, e.id DESC") == 1
    monkeypatch.setattr(combat_player_events, "COMBAT_RECORDS_FOR_MATCHES_SQL",
                        sql.replace(", e.received_at DESC, e.id DESC", ", e.id"))
    with pytest.raises(AssertionError, match="an older combat record of the same seat comes first"):
        check_newest_fight()


def test_the_lookup_of_the_stored_combat_records_has_its_index():
    async def ask(db):
        return (await db.execute(text(
            "SELECT indexdef FROM pg_indexes WHERE schemaname = current_schema() "
            "AND indexname = 'ix_combat_evidence_attach'"))).scalar()
    assert "(attach_key)" in (_with_db(ask) or "")


def test_a_report_before_the_workers_pass_calls_no_record_lost(monkeypatch):
    """The same report twice, the worker's visit of the game between them: first the stored combat record's values
    are missing without a word, then they are there."""
    async def _ok(request, steam_id, db):
        return steam_id == STEAM[P]
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)

    def read():
        aim_normal._AN_CACHE.clear()
        try:
            env = pg._report(STEAM[P], match=G2, stats="1")
        finally:
            aim_normal._AN_CACHE.clear()
        (game,) = [g for g in env["games"] if g["match_id"] == G2]
        return game["blk"], game["aim2"]

    async def visit(db):
        lo, hi = sorted((P, Q))
        got = await combat_evidence.evaluate_game(db, "%s_c2" % RUN, uuid.UUID(lo), uuid.UUID(hi), None)
        await db.commit()
        return got[0]
    (mine, theirs), (aim, _other) = read()
    assert (mine["ref_state"], aim["state"], aim["spr_state"]) == ("missing",) * 3
    assert "ref_why" not in mine and not {"why", "spr_why", "reason", "spr_reason"} & set(aim), \
        "a record that waits for the worker was called lost"
    # controls: of what is not stored the words are said, before the visit and after it
    assert (mine["hit_why"], theirs["ref_why"]) == ("lost", "nomod")
    assert _with_db(visit) == "attached"
    (mine, theirs), (aim, _other) = read()
    assert (mine["ref_state"], mine["refused"], aim["state"], aim["n"]) == ("ok", 6, "ok", 10)
    assert (mine["hit_why"], theirs["ref_why"]) == ("lost", "nomod")


def test_the_route_answers_from_the_stored_rows(monkeypatch, capsys):
    """One ranked game through the route: every number is the planted record's,
    no statement failed, and the room key is in no byte of the answer."""
    async def _ok(request, steam_id, db):
        return steam_id == STEAM[P]
    monkeypatch.setattr(main, "_strict_steam_session_ok", _ok)
    aim_normal._AN_CACHE.clear()
    env = pg._report(STEAM[P], match=G1, stats="1")
    aim_normal._AN_CACHE.clear()
    assert "[RPLAY-UNREAD]" not in capsys.readouterr().out
    # the lab may hold other files' games: what the ranges say is not asserted, only that they were read
    ranges = [env["usual"][k] for k in trp.RANGES] + [env["blk_normal"]]
    assert "not_read" not in [r["reason"] for r in ranges], "a usual range was not read"
    mine, theirs = env["games"][0]["blk"]
    assert mine == {"id": STEAM[P], "state": "ok", "used": 5, "ok": 0, "hit_state": "ok", "faced": 11,
                    "absorbed": 4, "ref_state": "ok", "refused": 3, "echo_state": "ok", "echo": 1,
                    "card_state": "missing", "card_why": "card_blocks_not_recorded"}
    # Quinn's build stands in Pia's record, so "never signed in" is not what is said of the records.
    assert theirs == {"id": STEAM[Q], "state": "missing", "hit_state": "missing", "hit_why": "lost",
                      "ref_state": "missing", "ref_why": "lost", "echo_state": "missing", "echo_why": "lost",
                      "card_state": "missing", "card_why": "card_blocks_not_recorded"}
    aim = env["games"][0]["aim2"][0]
    assert (aim["consts_version"], aim["n"], aim["no_sight"], aim["mid"], aim["p80"]) == (1, 10, 3, 38.0, 47.0)
    # three players have rows, and none of them a hundred volleys in the window
    assert env["aim_normal"] == trp.no_band("few_players", 0)
    assert RUN not in json.dumps(env, default=str)
