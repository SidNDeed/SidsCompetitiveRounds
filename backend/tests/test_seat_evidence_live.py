"""Seat evidence and the advisory review worker against a real PostgreSQL 16:
migration 368 applied twice, the route's session rule (M1), the first-record
rule and its conflict marker (M2), evidence before and after its match and
both seats racing (M3), the match path with the worker's statements failing
(M10), the absent state (A3), refused revisions leaving every count alone
(A4), shadow then posting under a SYNTHETIC revision (A8), re-evaluation on a
revision change, and the sitting findings: every sitting of a rule's window
judged by one pass, and the stored findings equal to that answer.

One case schema per module run (the build replays every migration and takes
minutes), on one event loop. Each case uses its own stable keys and accounts.
Every rule value is synthetic (review_testkit). Live cases FAIL rather than
skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1 (seat_evidence_pg)."""

import ast
import asyncio
import json
import os
import subprocess
import sys
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import main  # noqa: E402
import card_evidence as cev  # noqa: E402
import models  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402
import rule_answer as ra  # noqa: E402
import seat_evidence as se  # noqa: E402
import seat_evidence_fixtures as fx  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402
from test_flag_unfound_live import trigger  # noqa: E402,F401  (migration 148's trigger, on this file's `live`)

# Synthetic 16-digit seats per case (no Steam account has 16 digits).
M3_A, M3_B = fx.SEAT_A, fx.SEAT_B
M1_C = fx.SEAT_C
A8_A, A8_B = "1000000000000301", "1000000000000302"
A4_A, A4_B = "1000000000000401", "1000000000000402"
CU = ["1000000000000501", "1000000000000502", "1000000000000503",
      "1000000000000504", "1000000000000505", "1000000000000506",
      "1000000000000507", "1000000000000508"]


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    loop = asyncio.new_event_loop()
    cm = sp.case("sev")
    c, sm, snaps = loop.run_until_complete(cm.__aenter__())
    try:
        yield types.SimpleNamespace(run=loop.run_until_complete, case=c, sm=sm, snaps=snaps)
    finally:
        loop.run_until_complete(cm.__aexit__(None, None, None))
        loop.close()


def _armed_doc(post_since):
    doc = tk.synthetic_doc()
    for r in doc["rules"]:
        if r["id"] == tk.ID_GAP:
            r["post"] = True
            r["post_since"] = post_since
    return doc


def _posting_doc(post_since, *filters, rule=tk.ID_STEP):
    doc = tk.rate_doc()
    for r in doc["rules"]:
        if r["id"] == rule:
            r["post"] = True
            r["post_since"] = post_since
            r["sitting"]["args"]["filters"] += filters
    return doc


@pytest.fixture(scope="module")
def revs(tmp_path_factory):
    """Synthetic revisions in one store: everything in shadow; the same rules
    with the two-seat gap rule armed from one day ago; the rules with a second
    sitting rule (rate_doc); those with the step rule armed, twice, and twice
    more over the games of completed series alone; and those with the rate rule
    armed, twice."""
    tmp = tmp_path_factory.mktemp("review")
    store, shadow = tk.build_revision(tmp, name="shadow")
    since = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _store, armed = tk.build_revision(tmp, _armed_doc(since), name="armed")

    def state(rev):
        rs = rr.load_dir(os.path.join(store, "rules-" + rev))
        return rr.State(rs.rev, rs)
    _store, rate = tk.build_revision(tmp, tk.rate_doc(), name="rate")
    since = (datetime.now(timezone.utc) - timedelta(days=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _store, posting = tk.build_revision(tmp, _posting_doc(since), name="posting")
    _store, posting_next = tk.build_revision(tmp, _posting_doc(since), name="posting-next")
    in_series = [state(tk.build_revision(tmp, _posting_doc(since, "pop.completed_series"), name="in-series-%d" % n)[1])
                 for n in range(2)]
    _store, rate_posting = tk.build_revision(tmp, _posting_doc(since, rule=tk.ID_RATE), name="rate-posting")
    _store, rate_next = tk.build_revision(tmp, _posting_doc(since, rule=tk.ID_RATE), name="rate-posting-next")
    return types.SimpleNamespace(store=store, shadow=state(shadow), armed=state(armed), rate=state(rate),
                                 posting=state(posting), posting_next=state(posting_next), in_series=in_series,
                                 rate_posting=state(rate_posting), rate_next=state(rate_next))


@pytest.fixture
def signing(monkeypatch):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", fx.KEY)


class Req:
    """What the seat-evidence routes read off a request."""

    def __init__(self, body, token=None, version="1.41.0"):
        self._b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = {"X-Mod-Version": version}
        if token:
            self.headers["X-Session-Token"] = token
        self.client = None
        self.url = "http://seat-evidence.test/"
        self.state = types.SimpleNamespace()

    async def body(self):
        return self._b


async def _players(sm, *steams):
    ids = {}
    async with sm() as db:
        for s in steams:
            ids[s] = (await main.get_or_create_player(db, s, "Seat " + s[-3:])).id
        await db.commit()
    return ids


async def _session(sm, steam):
    token = "sev-" + uuid.uuid4().hex
    async with sm() as db:
        await db.execute(text(
            "INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at) "
            "VALUES (:s, encode(sha256(convert_to(:t, 'UTF8')), 'hex'), true, now(), "
            "        now() + interval '1 hour')"), {"s": steam, "t": token})
        await db.commit()
    return token


async def _post(sm, body, token, route=None):
    async with sm() as db:
        r = await (route or main.submit_seat_evidence)(Req(body, token), db)
    if isinstance(r, dict):
        return 200, r
    return r.status_code, json.loads(r.body)


async def _scalar(sm, sql, **p):
    async with sm() as db:
        return (await db.execute(text(sql), p)).scalar()


async def _exec_scalar(sm, sql, **p):
    async with sm() as db:
        got = (await db.execute(text(sql), p)).scalar_one()
        await db.commit()
    return got


async def _rows(sm, sql, **p):
    async with sm() as db:
        return (await db.execute(text(sql), p)).mappings().all()


async def _set(sm, key, value):
    async with sm() as db:
        await db.execute(text(
            "INSERT INTO runtime_settings (key, value) VALUES (:k, :v) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"), {"k": key, "v": value})
        await db.commit()


async def _match(sm, ids, a, b, room, *, minutes_ago=10, a_rounds=5, b_rounds=3, **cols):
    vals = {"player1_id": ids[a], "player2_id": ids[b], "photon_room_id": room,
            "is_ranked": True, "p1_rounds_won": a_rounds, "p2_rounds_won": b_rounds,
            "winner_id": ids[a] if a_rounds > b_rounds else ids[b], "reported_by": ids[a]}
    vals.update(cols)
    async with sm() as db:
        row = await lh._insert(db, "matches", vals)
        await db.execute(text(
            "UPDATE matches SET ended_at = now() - make_interval(mins => CAST(:m AS int)), "
            "  created_at = now() - make_interval(mins => CAST(:m AS int)) "
            "WHERE id = :i"), {"m": minutes_ago, "i": row["id"]})
        await db.commit()
    return row["id"]


def _body(seat, other, stable, suffix=8, **over):
    """A signed envelope; `suffix` is the attach key's round count, `over`
    replaces record fields."""
    return fx.envelope(fx.base_record(**over), seat=seat, other=other, stable=stable,
                       rounds=suffix)


def _findings_sql(where):
    return ("SELECT rule_id, rules_rev, details, flag_id, dedup_key FROM seat_evidence_findings "
            "WHERE " + where + " ORDER BY rule_id")


async def _counts(sm):
    return (await _scalar(sm, "SELECT count(*) FROM flagged_matches"),
            await _scalar(sm, "SELECT count(*) FROM seat_evidence_findings"),
            await _scalar(sm, "SELECT count(*) FROM seat_evidence_findings WHERE flag_id IS NOT NULL"))


def _bot_line():
    """The bot's renderer for a review flag, taken from the bot's own source."""
    src = open(os.path.join(HERE, "..", "discord_bot.py"), encoding="utf-8").read()
    fn = next(n for n in ast.parse(src).body
              if isinstance(n, ast.FunctionDef) and n.name == "_review_flag_line")
    ns = {"json": json}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "bot", "exec"), ns)
    return ns["_review_flag_line"]


# -- the migration ------------------------------------------------------------

def test_migration_368_applies_twice_with_an_identical_result(live):
    first, again = live.snaps
    assert first == again
    keys = {r[0]: r[1] for r in first["runtime_settings"] if r[0].startswith("seat")}
    assert keys == {k: "1" for k in se.SWITCHES}
    names = {r[0] for r in first["constraints"]}
    assert {"seat_evidence_one_per_seat"} <= names
    assert first["review_cursor"] == [] and first["review_sitting_dirty"] == []
    assert first["review_seen"] == []
    # 368 recorded the three switches as its own seeds (the rollback guard)
    assert [r[0] for r in first["seat_evidence_seeded_keys"]] == sorted(se.SWITCHES)


def test_a_third_apply_keeps_a_switch_sid_set(live):
    async def go():
        await _set(live.sm, "seat_evidence_purge", "0")
        await live.case.conn.execute(sp.read_368())
        v = await _scalar(live.sm, "SELECT value FROM runtime_settings WHERE key = 'seat_evidence_purge'")
        await _set(live.sm, "seat_evidence_purge", "1")
        return v
    assert live.run(go()) == "0"


# -- M1 / B2: the session is the first decision --------------------------------

def test_m1_an_unauthenticated_first_arrival_is_refused_before_any_work(live, signing):
    async def go():
        sm = live.sm
        before = await _scalar(sm, "SELECT count(*) FROM players")
        body = _body(M1_C, M3_B, "ranked_sevm1_000001")
        out = [await _post(sm, body, None)]
        other_token = await _session(sm, M3_B)
        out.append(await _post(sm, body, other_token))          # a session for another seat
        await _set(sm, "seat_evidence_accept", "0")
        try:
            out.append(await _post(sm, body, None))              # the switch is read after
            own = await _session(sm, M1_C)
            out.append(await _post(sm, body, own))
        finally:
            await _set(sm, "seat_evidence_accept", "1")
        out.append(await _post(sm, body, own))                    # authenticated, no player row
        compat = {"seat_steam_id": M1_C, "outcome": "not_run", "plugins": [], "sig": "0" * 64}
        out.append(await _post(sm, compat, None, main.submit_compat_outcome))
        after = await _scalar(sm, "SELECT count(*) FROM players")
        rows = await _scalar(sm, "SELECT count(*) FROM seat_evidence WHERE stable_game_key = 'ranked_sevm1_000001'")
        made = await _scalar(sm, "SELECT count(*) FROM players WHERE steam_id = :s", s=M1_C)
        return out, before, after, rows, made
    out, before, after, rows, made = live.run(go())
    assert [o[0] for o in out] == [401, 401, 401, 503, 409, 401], out
    assert out[0][1] == {"detail": "seat_session"} and out[4][1] == {"status": "not_ready"}
    assert (before, rows, made) == (after, 0, 0)


# -- M2 / B3: one record per (stable key, seat); one conflict marker -----------

def test_m2_two_suffixes_on_one_stable_key_keep_the_first_and_mark_once(live, signing):
    async def go():
        sm = live.sm
        await _players(sm, M3_A, M3_B)
        tok = await _session(sm, M3_A)
        key = "ranked_sevm2_000001"
        first = _body(M3_A, M3_B, key, suffix=5)
        second = _body(M3_A, M3_B, key, suffix=6)
        out = [await _post(sm, first, tok), await _post(sm, second, tok)]
        mark1 = await _rows(sm, "SELECT conflict_at, conflict_kind FROM seat_evidence WHERE stable_game_key = :k", k=key)
        await asyncio.sleep(0.05)
        out.append(await _post(sm, second, tok))                 # the same conflicting retry
        out.append(await _post(sm, _body(M3_A, M3_B, key, suffix=6, fire_floor=7), tok))
        out.append(await _post(sm, first, tok))                  # the identical retry
        rows = await _rows(sm, "SELECT attach_key, conflict_at, conflict_kind, payload_sha256 "
                               "FROM seat_evidence WHERE stable_game_key = :k", k=key)
        return out, mark1, rows
    out, mark1, rows = live.run(go())
    assert [o[0] for o in out] == [200, 409, 409, 409, 200], out
    assert out[0][1] == {"status": "recorded", "takes": ["dll_id"]} and out[1][1] == {"status": "conflict"}
    assert out[4][1] == {"status": "already_recorded", "takes": ["dll_id"]}
    assert len(rows) == 1 and rows[0]["attach_key"] == "ranked_sevm2_000001_r5"
    assert rows[0]["conflict_kind"] == "attach_key"
    assert mark1[0]["conflict_at"] is not None
    assert rows[0]["conflict_at"] == mark1[0]["conflict_at"]     # counted once


def test_a_record_that_says_not_observed_is_stored_as_it_came(live, signing):
    """Null for `obs` goes through the route and stands in the row as null; the same record again is
    already there; ten zeros are another record and are stored as ten zeros."""
    async def go():
        sm = live.sm
        await _players(sm, M3_A, M3_B)
        tok = await _session(sm, M3_A)
        await _set(sm, "seat_evidence_accept", "1")
        keys = ("ranked_sevob_000001", "ranked_sevob_000002")
        bodies = [_body(M3_A, M3_B, keys[0], obs=None), _body(M3_A, M3_B, keys[1])]
        out = [await _post(sm, b, tok) for b in (bodies[0], bodies[0], bodies[1])]
        out.append(await _post(sm, _body(M3_A, M3_B, "ranked_sevob_000003", obs=[0] * 9), tok))
        rows = await _rows(sm, "SELECT payload FROM seat_evidence WHERE stable_game_key LIKE 'ranked_sevob_%' "
                               "ORDER BY stable_game_key")
        # no later test's pass is to meet these two games
        async with sm() as db:
            await db.execute(text("DELETE FROM seat_evidence WHERE stable_game_key LIKE 'ranked_sevob_%'"))
            await db.commit()
        return out, bodies, [se._jsonv(r["payload"]) for r in rows]
    out, bodies, stored = live.run(go())
    assert [(code, ans.get("status")) for code, ans in out[:3]] == [
        (200, "recorded"), (200, "already_recorded"), (200, "recorded")], out
    assert out[3][0] == 422, out[3]
    assert [r["obs"] for r in stored] == [None, [0] * 10]
    assert stored == [json.loads(b["record"]) for b in bodies]
    assert [se.record_fault(r) for r in stored] == [None, None]


# -- M3 / B4: evidence before its match, both orders, both seats racing --------

def _errors(stats):
    return {k for k in stats if k.startswith("error")} | (
        {"rule_errors"} if stats.get("rule_errors") else set())


GAME_SQL = "SELECT match_id, finalized_at, evaluated_rev FROM seat_evidence_games WHERE stable_game_key = :k"


def test_m3_evidence_before_the_match_waits_then_attaches_and_absent_evaluates_nothing(live, signing, revs):
    async def go():
        sm = live.sm
        ids = await _players(sm, M3_A, M3_B)
        ta, tb = await _session(sm, M3_A), await _session(sm, M3_B)
        key = "ranked_sevm3a_000001"
        await _post(sm, _body(M3_A, M3_B, key), ta)
        await _post(sm, _body(M3_B, M3_A, key, rounds=[3, 5]), tb)
        s1 = await se.games_pass(sm)
        g1 = await _rows(sm, GAME_SQL, k=key)
        mid = await _match(sm, ids, M3_A, M3_B, key + "_r8", minutes_ago=0)
        s2 = await se.games_pass(sm)                              # ended under READY_LAG_S ago
        g2 = await _rows(sm, GAME_SQL, k=key)
        async with sm() as db:
            await db.execute(text("UPDATE matches SET ended_at = now() - interval '10 minutes' WHERE id = :i"), {"i": mid})
            await db.commit()
        s3 = await se.games_pass(sm, rr.State("absent"))
        g3 = await _rows(sm, GAME_SQL, k=key)
        f3 = await _rows(sm, _findings_sql("dedup_key LIKE :k"), k=key + "|%")
        s4 = await se.games_pass(sm, revs.shadow)
        g4 = await _rows(sm, GAME_SQL, k=key)
        f4 = await _rows(sm, _findings_sql("dedup_key LIKE :k"), k=key + "|%")
        return (s1, s2, s3, s4), (g1, g2, g3, g4), mid, f3, f4
    stats, games, mid, f3, f4 = live.run(go())
    assert not any(_errors(s) for s in stats), stats
    assert [s["evaluated"] for s in stats[:3]] == [0, 0, 0]
    assert games[0][0]["match_id"] is None and games[1][0]["match_id"] is None
    assert games[2][0]["match_id"] == mid and games[2][0]["finalized_at"] is None
    assert f3 == []                                               # absent: attach only
    assert games[3][0]["finalized_at"] is not None
    assert games[3][0]["evaluated_rev"] == revs.shadow.ruleset.rev
    assert [r["rule_id"] for r in f4] == [tk.ID_NOT_GAP]          # the synthetic quiet game
    assert all(r["rules_rev"] == revs.shadow.ruleset.rev and r["flag_id"] is None for r in f4)


def test_m3_the_match_before_the_evidence_waits_for_the_second_seat(live, signing, revs):
    async def go():
        sm = live.sm
        ids = await _players(sm, M3_A, M3_B)
        ta, tb = await _session(sm, M3_A), await _session(sm, M3_B)
        key = "ranked_sevm3b_000001"
        mid = await _match(sm, ids, M3_A, M3_B, key + "_r8")
        await _post(sm, _body(M3_A, M3_B, key), ta)
        s1 = await se.games_pass(sm, revs.shadow)
        g1 = await _rows(sm, GAME_SQL, k=key)
        await _post(sm, _body(M3_B, M3_A, key, rounds=[3, 5]), tb)
        s2 = await se.games_pass(sm, revs.shadow)
        g2 = await _rows(sm, GAME_SQL, k=key)
        return (s1, s2), (g1, g2), mid
    stats, games, mid = live.run(go())
    assert stats[0]["evaluated"] >= 1 and not _errors(stats[0]), stats
    assert games[0][0]["match_id"] == mid and games[0][0]["finalized_at"] is None
    assert games[1][0]["finalized_at"] is not None


def test_m3_both_seats_and_two_passes_racing_on_separate_connections(live, signing, revs):
    async def go():
        sm = live.sm
        ids = await _players(sm, M3_A, M3_B)
        ta, tb = await _session(sm, M3_A), await _session(sm, M3_B)
        out = []
        for i in range(3):
            key = "ranked_sevm3r_00000%d" % i
            mid = await _match(sm, ids, M3_A, M3_B, key + "_r8")
            res = await asyncio.gather(
                _post(sm, _body(M3_A, M3_B, key), ta),
                _post(sm, _body(M3_B, M3_A, key, rounds=[3, 5]), tb),
                se.games_pass(sm, revs.shadow), se.games_pass(sm, revs.shadow),
                return_exceptions=True)
            settle = await se.games_pass(sm, revs.shadow)
            g = await _rows(sm, GAME_SQL, k=key)
            n = await _scalar(sm, "SELECT count(*) FROM seat_evidence WHERE stable_game_key = :k", k=key)
            f = await _rows(sm, "SELECT rule_id, count(*) n FROM seat_evidence_findings "
                                "WHERE dedup_key LIKE :k GROUP BY rule_id", k=key + "|%")
            out.append((res, settle, g, n, f, mid))
        return out
    for res, settle, g, n, f, mid in live.run(go()):
        assert not any(isinstance(r, BaseException) for r in res), res
        assert res[0] == res[1] == (200, {"status": "recorded", "takes": ["dll_id"]})
        assert not _errors(res[2]) and not _errors(res[3]) and not _errors(settle)
        assert n == 2 and len(g) == 1 and g[0]["match_id"] == mid and g[0]["finalized_at"] is not None
        assert f and all(r["n"] == 1 for r in f), f


# -- a final game is judged again when something new is stored for it -----------

async def final_again(sm, key, table, days, visit, first, late):
    """A game that is final after `first` and its visits, then `late` twice: the
    game's row when it was final, after `late`, after the next visit and after
    the second `late`; and the two answers of `late`. A game with one record is
    final by its age alone, so that is given to it (`days`)."""
    async def row():
        return (await _rows(sm, "SELECT signature, finalized_at FROM %s WHERE stable_game_key = :k" % table,
                            k=key))[0]
    await first()
    await visit()
    if (await row())["finalized_at"] is None:
        async with sm() as db:
            await db.execute(text(
                "UPDATE %s SET first_seen_at = now() - make_interval(days => CAST(:d AS int)) "
                "WHERE stable_game_key = :k" % table), {"d": days + 1, "k": key})
            await db.commit()
        await visit()
    rows = [await row()]
    said = [await late()]
    rows.append(await row())
    await visit()
    rows.append(await row())
    said.append(await late())
    rows.append(await row())
    return rows, said


def check_final_again(out, status, before, after):
    """`before` and `after`: per record of the game's signature, in id order, its
    conflict mark and whether it names the match."""
    rows, said = out
    marks = [[e.split(":")[1:] for e in r["signature"].split("|")[1].split(",")] for r in rows]
    assert [s[0] for s in said] == [status, status], said
    assert [r["finalized_at"] is None for r in rows] == [False, True, False, False], rows
    assert rows[3]["finalized_at"] == rows[2]["finalized_at"]       # the second `late` takes nothing back
    assert (marks[0], marks[2]) == (before, after), rows


async def visited_upload(sm, table, games, key, ids, send):
    """`send`, an upload, while another session holds the game's row as a visit
    does, and again when it is free: the first answer and whether both players'
    rows were free as it waited, what is stored then, the second answer, and
    what is stored after it (records, conflict marks)."""
    async def stored():
        r = (await _rows(sm, "SELECT count(*) n, count(conflict_at) marks FROM %s "
                             "WHERE stable_game_key = :k" % table, k=key))[0]
        return r["n"], r["marks"]
    async with sm() as holder:
        assert (await holder.execute(text(
            "SELECT 1 FROM %s WHERE stable_game_key = :k FOR UPDATE" % games), {"k": key})).scalar() == 1
        sent, free = asyncio.ensure_future(send()), None
        for _ in range(400):
            if sent.done():
                break
            async with sm() as db:
                if free is None and (await db.execute(text(
                        "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                        "AND starts_with(query, :q)"), {"q": "UPDATE %s SET finalized_at" % games})).scalar():
                    try:
                        await db.execute(text("SELECT id FROM players WHERE id = ANY(CAST(:i AS uuid[])) "
                                              "FOR UPDATE NOWAIT"), {"i": list(ids.values())})
                        free = True
                    except DBAPIError:
                        free = False
            await asyncio.sleep(0.02)
        await holder.rollback()
    return (await sent, free), await stored(), await send(), await stored()


def check_visited_upload(out, what):
    held, before, again, after = out
    assert held == ((429, {"error": "rate_limited", "field": "game_in_work"}), True)
    assert before == (1, 0)                                          # nothing of it is stored
    # the status alone: the seat route's accept answer also names what it takes, the clock route's does not
    assert ((again[0], {"status": again[1]["status"]}), after) == {
                              "record": ((200, {"status": "recorded"}), (2, 0)),
                              "conflict": ((409, {"status": "conflict"}), (1, 1))}[what]


async def purged_upload(sm, table, games, key, send):
    """A final game of which one record has lost its lists, then `send`: when the
    game was final before it, its answer, and when the game is final after it."""
    sql = "SELECT finalized_at FROM %s WHERE stable_game_key = :k" % games
    before = await _scalar(sm, sql, k=key)
    async with sm() as db:
        await db.execute(text(
            "UPDATE %s SET lists_purged_at = now() WHERE id = "
            "(SELECT min(id) FROM %s WHERE stable_game_key = :k)" % (table, table)), {"k": key})
        await db.commit()
    return before, await send(), await _scalar(sm, sql, k=key)


@pytest.mark.parametrize("what", ["record", "conflict"])
def test_a_final_game_is_judged_again_for_a_new_record_and_a_first_conflict(live, signing, revs, what):
    a, b = {"record": ("1000000000000665", "1000000000000666"),
            "conflict": ("1000000000000667", "1000000000000668")}[what]
    key = "ranked_sevagain%s_000001" % what

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        ta, tb = await _session(sm, a), await _session(sm, b)
        await _match(sm, ids, a, b, key + "_r8")

        async def other():
            return await _post(sm, _body(b, a, key, rounds=[3, 5]), tb)

        async def first():
            await _post(sm, _body(a, b, key), ta)
            if what == "conflict":
                await other()

        async def conflict():
            return await _post(sm, _body(a, b, key, fire_floor=7), ta)
        return await final_again(sm, key, "seat_evidence_games", se.GAME_EXPIRY_DAYS,
                                 lambda: se.games_pass(sm, revs.shadow), first,
                                 other if what == "record" else conflict)
    plain, marked = ["0", "1"], ["1", "1"]
    check_final_again(live.run(go()), *{
        "record": (200, [plain], [plain, plain]),
        "conflict": (409, [plain, plain], [marked, plain])}[what])


@pytest.mark.parametrize("what", ["record", "conflict"])
def test_an_upload_waits_for_a_visit_no_longer_than_a_judging_does(live, signing, monkeypatch, what):
    """It then stores nothing, says to come again, and has held no player's row."""
    monkeypatch.setattr(se, "JUDGING_LOCK_MS", 1500)
    a, b = {"record": ("1000000000000677", "1000000000000678"),
            "conflict": ("1000000000000679", "1000000000000680")}[what]
    key = "ranked_sevheld%s_000001" % what

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        ta, tb = await _session(sm, a), await _session(sm, b)
        await _post(sm, _body(a, b, key), ta)
        await se.games_pass(sm)                                      # the game has its row

        async def late():
            if what == "record":
                return await _post(sm, _body(b, a, key, rounds=[3, 5]), tb)
            return await _post(sm, _body(a, b, key, fire_floor=7), ta)
        return await visited_upload(sm, "seat_evidence", "seat_evidence_games", key, ids, late)
    check_visited_upload(live.run(go()), what)


def test_a_final_game_that_lost_lists_to_the_purge_stays_final(live, signing, revs):
    a, b = "1000000000000683", "1000000000000684"
    key = "ranked_sevlost_000001"

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        ta, tb = await _session(sm, a), await _session(sm, b)
        await _match(sm, ids, a, b, key + "_r8")
        await _post(sm, _body(a, b, key), ta)
        await _post(sm, _body(b, a, key, rounds=[3, 5]), tb)
        await se.games_pass(sm, revs.shadow)
        return await purged_upload(sm, "seat_evidence", "seat_evidence_games", key,
                                   lambda: _post(sm, _body(a, b, key, fire_floor=7), ta))
    before, said, after = live.run(go())
    assert before is not None and said[0] == 409 and after == before


# -- M10 / B11: the match path never waits on, or fails with, this lane ---------

def _broken_statement(rule, mode="days_back"):
    return "SELECT * FROM sev_no_such_table WHERE 1 = CAST(:days_back AS int)", {}


def test_m10_the_match_commits_while_every_worker_statement_fails(live, monkeypatch, revs):
    from soft_check_standin import SoftCheckStandIn
    no_session_check = SoftCheckStandIn()   # admits every caller; records keywords (M3)

    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_check_steam_session", no_session_check)
    monkeypatch.setattr(revs.shadow.ruleset, "sitting_statement", _broken_statement, raising=False)
    monkeypatch.setattr(se, "_CANDIDATES", text(
        "SELECT * FROM sev_no_such_table WHERE 1 = CAST(:lim AS int) AND CAST(:rev AS varchar) IS NULL "
        "AND CAST(:fk AS text[]) IS NULL AND CAST(:ft AS timestamptz[]) IS NULL"))
    room = "ranked_sevm10_000001_r1"

    async def go():
        sm = live.sm
        await _players(sm, lh.P1, lh.P2)

        async def report():
            async with sm() as db:
                return await main.submit_match(lh._report_1v1(room), lh._FakeRequest(), db)
        res = await asyncio.gather(report(), se.games_pass(sm, revs.shadow),
                                   se.sitting_pass(sm, revs.shadow), return_exceptions=True)
        n = await _scalar(sm, "SELECT count(*) FROM matches WHERE photon_room_id = :r", r=room)
        return res, n
    res, n = live.run(go())
    assert not isinstance(res[0], BaseException), res[0]
    assert n == 1
    assert isinstance(res[1], Exception)                          # the worker's own failures
    assert res[2] == {"evaluated": 0, "fired": 0, "removed": 0, "rule_errors": 1}


# -- A3: the absent state ------------------------------------------------------

def test_a3_absent_reads_absent_passes_evaluate_nothing_and_the_match_body_is_unchanged(
        live, monkeypatch, revs, tmp_path, capsys):
    """The same fixed submission, from the same database state (each run in a
    transaction that is rolled back after), answers the SAME RAW BYTES under
    the absent state and under a loaded revision; the worker's own pass, run
    with nothing staged, prints the absent pass line."""
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    from sqlalchemy.ext.asyncio import AsyncSession

    from soft_check_standin import SoftCheckStandIn
    no_session_check = SoftCheckStandIn()   # admits every caller; records keywords (M3)
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", "")
    monkeypatch.setattr(main, "_check_steam_session", no_session_check)
    from sqlalchemy import event
    fixed = uuid.UUID("00000000-0000-4000-8000-0000000003a3")

    def pin_match_id(_mapper, _connection, target):
        # the one input that differs between two runs from the same state is
        # the new row's generated key; pin it so the bytes can be compared
        if target.id is None:
            target.id = fixed
    a, b, room = "76561190000000611", "76561190000000612", "ranked_seva3_000001_r1"

    async def raw_once():
        engine = live.sm.kw["bind"]
        async with engine.connect() as conn:
            outer = await conn.begin()
            db = AsyncSession(bind=conn, join_transaction_mode="create_savepoint",
                              expire_on_commit=False)
            try:
                r = await main.submit_match(lh._report_1v1(room, a=a, b=b), lh._FakeRequest(), db)
                body = r.body if hasattr(r, "body") else JSONResponse(jsonable_encoder(r)).body
            finally:
                await db.close()
                await outer.rollback()
        return body

    async def go():
        empty = tmp_path / "nothing-staged"
        empty.mkdir()
        monkeypatch.setenv(rr.ROOT_ENV, str(empty))
        monkeypatch.setattr(rr, "_KEY", None)
        monkeypatch.setattr(rr, "_STATE", rr.State("absent"))
        capsys.readouterr()
        out = await main.review_worker_pass(live.sm, purge=False)
        printed = capsys.readouterr().out
        word = rr.health_word()
        absent = await raw_once()
        monkeypatch.setattr(rr, "_STATE", revs.shadow)
        loaded = await raw_once()
        left = await _scalar(live.sm, "SELECT count(*) FROM matches WHERE photon_room_id = :r", r=room)
        return word, out, printed, absent, loaded, left
    event.listen(models.Match, "before_insert", pin_match_id)
    try:
        word, out, printed, absent, loaded, left = live.run(go())
    finally:
        event.remove(models.Match, "before_insert", pin_match_id)
    assert word == "absent" and out[0] == "absent"
    lines = [ln for ln in printed.splitlines() if ln.startswith("[REVIEW] pass ")]
    assert lines == ["[REVIEW] pass rev=absent evaluated=0 fired=0 errors=0"], printed
    assert isinstance(absent, bytes) and absent == loaded, (absent, loaded)
    assert str(fixed).encode() in absent                         # the pinned row identity answered
    assert left == 0                                              # both runs were rolled back


# -- A8: shadow, then one posted flag; re-evaluation on a revision change -------

def test_a8_shadow_then_posting_from_post_since_and_the_bot_prints_the_line(live, signing, revs):
    new, old = "ranked_seva8_000001", "ranked_seva8_000002"

    async def go():
        sm = live.sm
        ids = await _players(sm, A8_A, A8_B)
        ta, tb = await _session(sm, A8_A), await _session(sm, A8_B)
        mid_new = await _match(sm, ids, A8_A, A8_B, new + "_r8")
        mid_old = await _match(sm, ids, A8_A, A8_B, old + "_r8", minutes_ago=3 * 24 * 60)
        for key in (new, old):
            await _post(sm, _body(A8_A, A8_B, key, dec=[40, 2]), ta)
            await _post(sm, _body(A8_B, A8_A, key, rounds=[3, 5]), tb)
        before = await _counts(sm)
        s1 = await se.games_pass(sm, revs.shadow)
        f1 = await _rows(sm, _findings_sql("dedup_key LIKE :k AND rule_id = :r"), k=new + "|%", r=tk.ID_GAP)
        mid1 = await _counts(sm)
        s2 = await se.games_pass(sm, revs.armed)
        f2 = {k: await _rows(sm, _findings_sql("dedup_key LIKE :k AND rule_id = :r"), k=k + "|%", r=tk.ID_GAP)
              for k in (new, old)}
        g2 = {k: await _rows(sm, GAME_SQL, k=k) for k in (new, old)}
        flags = await _rows(sm, "SELECT match_id, flag_reason, auto_invalidated, flag_details "
                                "FROM flagged_matches WHERE flag_reason = 'review'")
        s3 = await se.games_pass(sm, revs.armed)
        after = await _counts(sm)
        return (s1, s2, s3), before, mid1, after, f1, f2, g2, flags, (mid_new, mid_old)
    stats, before, mid1, after, f1, f2, g2, flags, (mid_new, mid_old) = live.run(go())
    assert not any(_errors(s) for s in stats), stats
    # shadow: one row carrying the rule id and revision, no flag
    assert len(f1) == 1 and f1[0]["rules_rev"] == revs.shadow.ruleset.rev and f1[0]["flag_id"] is None
    assert mid1[0] == before[0] and mid1[2] == before[2]
    # the next revision re-evaluates both games (evaluated_rev moves) ...
    for k in g2:
        assert g2[k][0]["evaluated_rev"] == revs.armed.ruleset.rev
        assert f2[k][0]["rules_rev"] == revs.armed.ruleset.rev
    # ... and posts exactly one flag: the game that ended after post_since
    assert len(flags) == 1 and flags[0]["match_id"] == mid_new
    assert f2[old][0]["flag_id"] is None and f2[new][0]["flag_id"] is not None
    assert flags[0]["flag_reason"] == "review" and flags[0]["auto_invalidated"] is False
    det = se._jsonv(flags[0]["flag_details"])
    rule = revs.armed.ruleset.rule(tk.ID_GAP)
    want = revs.armed.ruleset.render_line(rule, se._jsonv(f2[new][0]["details"])["items"])
    assert want.startswith("synthetic gap ")
    # the gap rule sets one player's figure against the other's: about both
    want = "\n".join("(about both players, or not known which) " + said for said in want.split("\n"))
    assert det["line"] == want and det["rule_id"] == tk.ID_GAP
    assert det["about_steam_ids"] == [None] * len(det["items"])
    assert det["rules_rev"] == revs.armed.ruleset.rev
    assert _bot_line()(flags[0]["flag_details"]) == want
    assert after[0] == before[0] + 1                              # a repeat pass adds nothing
    assert stats[2]["evaluated"] == 0


# -- A4: a refused revision changes no count -------------------------------------

def _broken(store, rev, how):
    """A copy of a built revision, broken one way, under a fresh directory."""
    import shutil
    src = os.path.join(store, "rules-" + rev)
    dst = os.path.join(os.path.dirname(store), "broken-" + how, "rules-" + rev)
    shutil.copytree(src, dst)
    if how == "digest":
        with open(os.path.join(dst, "rules.json"), "a", encoding="utf-8") as f:
            f.write(" ")
        return dst
    if how == "malformed":
        with open(os.path.join(dst, "rules.json"), "w", encoding="utf-8") as f:
            f.write("{")
    if how == "selftest":
        p = os.path.join(dst, "selftest.json")
        doc = json.load(open(p, encoding="utf-8"))
        doc["cases"][0]["fire"] = [tk.ID_PUB]
        with open(p, "w", encoding="utf-8") as f:
            json.dump(doc, f)
    if how == "stale":
        p = os.path.join(dst, "rules.json")
        doc = json.load(open(p, encoding="utf-8"))
        doc["closure"]["fp"] = "0" * 64
        with open(p, "w", encoding="utf-8") as f:
            json.dump(doc, f)
    return tk.reseal(dst)[0]


def test_a4_each_refused_revision_changes_no_count_and_a_loaded_one_does(live, signing, revs, monkeypatch):
    shadow = revs.shadow.ruleset.rev
    monkeypatch.setattr(rr, "_STATE", rr.current_rules())

    async def go():
        sm = live.sm
        ids = await _players(sm, A4_A, A4_B)
        ta, tb = await _session(sm, A4_A), await _session(sm, A4_B)
        key = "ranked_seva4_000001"
        await _match(sm, ids, A4_A, A4_B, key + "_r8")
        await _post(sm, _body(A4_A, A4_B, key, dec=[40, 2]), ta)
        await _post(sm, _body(A4_B, A4_A, key, rounds=[3, 5]), tb)
        out = {}
        for how in ("digest", "malformed", "selftest", "stale"):
            rdir = _broken(revs.store, shadow, how)
            root = os.path.dirname(rdir)
            tk.point(root, os.path.basename(rdir))
            monkeypatch.setenv(rr.ROOT_ENV, root)
            monkeypatch.setattr(rr, "_KEY", None)
            st = rr.refresh_rules()
            before = await _counts(sm)
            g = await se.games_pass(sm, st)
            s = await se.sitting_pass(sm, st)
            out[how] = (st.word, st.reason, before, await _counts(sm), g["evaluated"], s["evaluated"])
        before = await _counts(sm)
        await se.games_pass(sm, revs.shadow)
        control = (before, await _counts(sm))
        return out, control
    out, control = live.run(go())
    assert {k: v[1] for k, v in out.items()} == {
        "digest": "digest", "malformed": "malformed", "selftest": "selftest", "stale": "stale"}
    for how, (word, _reason, before, after, ge, sv) in out.items():
        assert word == "refused" and before == after and (ge, sv) == (0, 0), how
    assert control[1][1] > control[0][1]                          # the negative control


def _deny_read(path):
    """Make one file's DATA unreadable to this process, for real, and return
    the undo. On Windows only read-data is denied: denying the whole generic
    read would also deny reading the ACL, and the undo could not remove it."""
    if os.name == "nt":
        user = os.environ.get("USERNAME") or os.getlogin()
        subprocess.run(["icacls", path, "/deny", "%s:(RD)" % user], check=True, capture_output=True)
        return lambda: subprocess.run(["icacls", path, "/remove:d", user], check=True,
                                      capture_output=True)
    os.chmod(path, 0)
    return lambda: os.chmod(path, 0o644)


def test_a4_an_actually_unreadable_revision_is_refused_everywhere_and_changes_nothing(
        live, signing, revs, monkeypatch, capsys):
    shadow = revs.shadow.ruleset.rev

    async def go():
        sm = live.sm
        ids = await _players(sm, A4_A, A4_B)
        ta, tb = await _session(sm, A4_A), await _session(sm, A4_B)
        key = "ranked_seva4_000002"
        await _match(sm, ids, A4_A, A4_B, key + "_r8")
        await _post(sm, _body(A4_A, A4_B, key, dec=[40, 2]), ta)
        await _post(sm, _body(A4_B, A4_A, key, rounds=[3, 5]), tb)
        import shutil
        dst = os.path.join(os.path.dirname(revs.store), "unreadable", "rules-" + shadow)
        shutil.copytree(os.path.join(revs.store, "rules-" + shadow), dst)
        target = os.path.join(dst, "rules.json")
        undo = _deny_read(target)
        try:
            try:
                open(target, "rb").close()
                readable = True
            except OSError:
                readable = False
            root = os.path.dirname(dst)
            tk.point(root, os.path.basename(dst))
            monkeypatch.setenv(rr.ROOT_ENV, root)
            monkeypatch.setattr(rr, "_KEY", None)
            monkeypatch.setattr(rr, "_LOGGED", None)
            capsys.readouterr()
            st = rr.refresh_rules()
            again = rr.refresh_rules()
            word = rr.health_word()
            log = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[REVIEW] rules")]
            before = await _counts(sm)
            g = await se.games_pass(sm, st)
            s = await se.sitting_pass(sm, st)
            after = await _counts(sm)
        finally:
            undo()
        before2 = await _counts(sm)
        await se.games_pass(sm, revs.shadow)
        control = (before2, await _counts(sm))
        return readable, st, again, word, log, before, after, g, s, control
    readable, st, again, word, log, before, after, g, s, control = live.run(go())
    assert readable is False                                      # the file really was unreadable
    said = "unreadable: try 1 of %d, tries again" % rr._BOUNDS["tries_max"]
    assert (st.word, st.reason) == ("refused", said) and again is st
    assert word == "refused"
    assert log == ["[REVIEW] rules: refused (%s)" % said]         # logged once, class and count only
    assert before == after and g["evaluated"] == 0 and s["evaluated"] == 0
    assert control[1][1] > control[0][1]                          # the negative control


# -- M-7: a record is evaluated only against the match its own key names -------

def test_m7_differing_attach_keys_with_both_matches_present_never_cross(live, signing, revs):
    a, b = "1000000000000701", "1000000000000702"

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        ta, tb = await _session(sm, a), await _session(sm, b)
        out = {}
        for tag, b_suffix in (("split", 9), ("same", 8)):
            key = "ranked_sevm7%s_000001" % tag
            m8 = await _match(sm, ids, a, b, key + "_r8", minutes_ago=20)
            m9 = await _match(sm, ids, a, b, key + "_r9", minutes_ago=10)
            await _post(sm, _body(a, b, key, suffix=8, dec=[40, 2]), ta)
            await _post(sm, _body(b, a, key, suffix=b_suffix, rounds=[3, 5]), tb)
            st = await se.games_pass(sm, revs.shadow)
            g = await _rows(sm, GAME_SQL, k=key)
            f = await _rows(sm, _findings_sql("dedup_key LIKE :k"), k=key + "|%")
            async with sm() as db:
                view = await se.admin_view(db, stable_game_key=key, rs=revs.shadow.ruleset)
            out[tag] = (st, g, f, view, m8, m9)
        return out
    out = live.run(go())
    st, g, f, view, m8, _m9 = out["split"]
    assert not _errors(st)
    # the selected match is the earlier-ended one (key _r8); the record naming
    # _r9 is not evaluated against it, so the two-seat rule cannot fire and the
    # game stays incomplete
    assert g[0]["match_id"] == m8 and g[0]["finalized_at"] is None
    assert tk.ID_GAP not in {r["rule_id"] for r in f}
    assert sorted(r["names_the_match"] for r in view["games"][0]["records"]) == [False, True]
    # control: both records name _r8, the same evidence fires the two-seat rule
    st, g, f, _view, m8, _m9 = out["same"]
    assert g[0]["match_id"] == m8 and g[0]["finalized_at"] is not None
    assert tk.ID_GAP in {r["rule_id"] for r in f}


# -- a rule that raised costs the game no earlier finding --------------------------

@pytest.mark.parametrize("later", ["shadow", "armed"], ids=["same-rules", "other-rules"])
def test_a_game_rule_that_raises_keeps_its_earlier_finding(live, signing, revs, monkeypatch, later):
    a, b = {"shadow": ("1000000000000691", "1000000000000692"),
            "armed": ("1000000000000693", "1000000000000694")}[later]
    key = "ranked_sevre%s_000001" % later
    first, rs = revs.shadow.ruleset, getattr(revs, later).ruleset

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        ta, tb = await _session(sm, a), await _session(sm, b)
        await _match(sm, ids, a, b, key + "_r8")
        await _post(sm, _body(a, b, key, dec=[40, 2]), ta)
        await _post(sm, _body(b, a, key, rounds=[3, 5]), tb)
        lo, hi = se._norm_pair(ids[a], ids[b])

        async def visit(db, rules):
            return await se.evaluate_one(db, key, lo, hi, await se._registry(db), rules)
        return await ra.walk(sm, monkeypatch, visit, first, rs, tk.ID_GAP, key,
                             reopen="UPDATE seat_evidence_games SET signature = 'stale', finalized_at = NULL ",
                             like=(key + "|%",))
    ra.check(live.run(go()), first, rs)


# -- design report finding 3: every sitting in the window is judged ---------------

async def _step_sitting(sm, ids, a, b, days_ago, tag, *, created_seconds_ago=None):
    """Four ranked games on one UTC day, reported by `a`, whose observed batch
    rate steps up by a factor the synthetic step rule reads as a step."""
    for g, obs in enumerate((40, 40, 120, 120)):
        mid = await _match(sm, ids, a, b, "ranked_sevcu%s_00000%d_r%d" % (tag, g, g),
                           duration_seconds=40, p1_obs_batches=obs)
        async with sm() as db:
            await db.execute(text(
                "UPDATE matches SET ended_at = date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' "
                "  - make_interval(days => CAST(:d AS int)) + make_interval(hours => 12, mins => CAST(:g AS int)), "
                "  created_at = CASE WHEN CAST(:c AS int) IS NULL "
                "    THEN date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' "
                "      - make_interval(days => CAST(:d AS int)) + make_interval(hours => 12, mins => CAST(:g AS int)) "
                "    ELSE now() - make_interval(secs => CAST(:c AS int)) END "
                "WHERE id = :i"), {"d": days_ago, "g": g, "c": created_seconds_ago, "i": mid})
            await db.commit()


def _pair_prefix(ids, a, b):
    return "%s|%s|" % tuple(sorted([str(ids[a]), str(ids[b])]))


def test_finding3_one_pass_judges_every_sitting_in_the_window_including_after_downtime(live, revs):
    rule = revs.shadow.ruleset.rule(tk.ID_STEP)
    window = rule.sitting[1]["window_days"]
    rdir = os.path.join(revs.store, "rules-" + revs.shadow.ruleset.rev)

    async def keys(sm, ids):
        got = await _rows(sm, "SELECT dedup_key, rules_rev FROM seat_evidence_findings "
                              "WHERE scope = 'sitting' AND rule_id = :r ORDER BY dedup_key", r=tk.ID_STEP)
        mine = {str(i) for i in ids.values()}
        return [(k["dedup_key"], k["rules_rev"]) for k in got if k["dedup_key"].split("|")[0] in mine]

    async def go():
        sm = live.sm
        ids = await _players(sm, *CU)
        await _step_sitting(sm, ids, CU[0], CU[1], 1, "a")
        await _step_sitting(sm, ids, CU[2], CU[3], window - 1, "b")   # the window's oldest whole day
        await _step_sitting(sm, ids, CU[4], CU[5], window + 2, "c")   # outside the rule's window
        p1 = await se.sitting_pass(sm, revs.shadow)
        keys1 = await keys(sm, ids)
        # downtime: a sitting played days ago whose rows were written after
        # the last run (late reports, a stopped worker)
        await _step_sitting(sm, ids, CU[6], CU[7], window - 3, "d", created_seconds_ago=150)
        p2 = await se.sitting_pass(sm, revs.shadow)
        keys2 = await keys(sm, ids)
        # the literal form over the same days, for the same rule
        lit = rr.literal(rdir, tk.ID_STEP, window - 1)
        lit_rows = await live.case.conn.fetch(lit)
        n = await live.case.conn.fetchval(
            "SELECT count(DISTINCT (LEAST(q.subject, q.opponent), GREATEST(q.subject, q.opponent), q.d)) AS findings "
            "FROM (" + lit + ") q WHERE NOT (q IS NULL)")
        # another revision judges its whole window in its first run
        p3 = await se.sitting_pass(sm, revs.armed)
        keys3 = await keys(sm, ids)
        tracked = [await _scalar(sm, "SELECT count(*) FROM " + t)
                   for t in ("review_seen", "review_sitting_dirty", "review_cursor")]
        return ids, (p1, p2, p3), keys1, keys2, lit_rows, n, keys3, tracked
    ids, passes, keys1, keys2, lit_rows, n, keys3, tracked = live.run(go())
    for p in passes:
        assert p["rule_errors"] == 0 and p["evaluated"] == 1, passes
    got1 = {k.rsplit("|", 1)[0] + "|" for k, _r in keys1}
    assert got1 == {_pair_prefix(ids, CU[0], CU[1]), _pair_prefix(ids, CU[2], CU[3])}
    got2 = {k.rsplit("|", 1)[0] + "|" for k, _r in keys2}
    assert got2 == got1 | {_pair_prefix(ids, CU[6], CU[7])}
    lit_keys = {"%s|%s|%s" % (*sorted([str(r["subject"]), str(r["opponent"])]), r["d"]) for r in lit_rows}
    assert {k for k in lit_keys if k.split("|")[0] in {str(i) for i in ids.values()}} == {k for k, _r in keys2}
    assert passes[1]["fired"] == len(lit_keys) == n
    assert [k for k, _r in keys3] == [k for k, _r in keys2]
    assert {r for _k, r in keys3} == {revs.armed.ruleset.rev}
    assert tracked == [0, 0, 0]                                   # nothing records what changed


def test_m3_a_row_committed_behind_rows_already_judged_is_still_read(live, revs):
    """created_at is stamped when a transaction starts, not when it commits:
    match rows stamped EARLIER than rows a run has judged, but committed after
    that run, are judged by the next."""
    a, b, c, d = ("1000000000000801", "1000000000000802", "1000000000000803",
                  "1000000000000804")

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b, c, d)
        await _step_sitting(sm, ids, a, b, 2, "f", created_seconds_ago=150)
        await se.sitting_pass(sm, revs.shadow)                     # judged: the later stamps
        await _step_sitting(sm, ids, c, d, 2, "g", created_seconds_ago=900)   # earlier stamps, later commit
        before = len(await _sitting_found(sm, ids, c, d, tk.ID_STEP))
        await se.sitting_pass(sm, revs.shadow)
        return before, [len(await _sitting_found(sm, ids, x, y, tk.ID_STEP)) for x, y in ((a, b), (c, d))]
    before, found = live.run(go())
    assert before == 0 and found == [1, 1]


# -- the stored sitting findings are what the rules say on today's data ----------

async def _shot_sitting(sm, ids, a, b, days_ago, tag, games, a_shots, b_shots):
    """`games` ranked games of one pair on one UTC day, each seat's shots
    (fired, hit) the same in every one."""
    for g in range(games):
        mid = await _match(sm, ids, a, b, "ranked_sevsh%s_0000%02d_r8" % (tag, g),
                           p1_bullets_fired=a_shots[0], p1_bullets_hit=a_shots[1],
                           p2_bullets_fired=b_shots[0], p2_bullets_hit=b_shots[1])
        async with sm() as db:
            await db.execute(text(
                "UPDATE matches SET ended_at = t.stamp, created_at = t.stamp FROM ("
                "  SELECT date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' "
                "    - make_interval(days => CAST(:d AS int)) + make_interval(hours => 12, mins => CAST(:g AS int)) AS stamp"
                ") t WHERE id = :i"), {"d": days_ago, "g": g, "i": mid})
            await db.commit()


async def _invalidate(sm, ids, a, b, on=True):
    """What an admin's reversal of a series writes on its games, or its undoing."""
    async with sm() as db:
        n = (await db.execute(text(
            "UPDATE matches SET invalidated_at = CASE WHEN :on THEN now() END, "
            "  invalidation_reason = CASE WHEN :on THEN 'admin_reverse' END "
            "WHERE player1_id = :a AND player2_id = :b"), {"on": on, "a": ids[a], "b": ids[b]})).rowcount
        await db.commit()
    assert n > 0


async def _sitting_found(sm, ids, a, b, rule_id):
    lo, hi = sorted([str(ids[a]), str(ids[b])])
    return await _rows(sm, "SELECT id, dedup_key, rules_rev, match_id, details, flag_id FROM seat_evidence_findings "
                           "WHERE scope = 'sitting' AND rule_id = :r AND dedup_key LIKE :k ORDER BY dedup_key",
                       r=rule_id, k="%s|%s|%%" % (lo, hi))


def test_a_reversed_sitting_loses_its_finding_at_the_next_pass(live, revs):
    a, b = "1000000000000611", "1000000000000612"

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        await _step_sitting(sm, ids, a, b, 2, "ra")
        s1 = await se.sitting_pass(sm, revs.shadow)
        fired = await _sitting_found(sm, ids, a, b, tk.ID_STEP)
        await _invalidate(sm, ids, a, b)
        s2 = await se.sitting_pass(sm, revs.shadow)
        return s1, s2, len(fired), await _sitting_found(sm, ids, a, b, tk.ID_STEP)
    s1, s2, fired, left = live.run(go())
    assert not s1.get("rule_errors") and not s2.get("rule_errors"), (s1, s2)
    assert fired == 1                                             # the control: it was there to lose
    assert left == []


def test_a_restored_sitting_has_its_finding_back_at_the_next_pass(live, revs):
    """Restored after a pass saw it reversed, whether an earlier pass had seen
    it whole (the first pair) or not (the second)."""
    a, b, c, d = "1000000000000621", "1000000000000622", "1000000000000623", "1000000000000624"

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b, c, d)
        await _step_sitting(sm, ids, a, b, 2, "rb")
        await se.sitting_pass(sm, revs.shadow)
        await _step_sitting(sm, ids, c, d, 2, "rc")
        await _invalidate(sm, ids, a, b)
        await _invalidate(sm, ids, c, d)
        await se.sitting_pass(sm, revs.shadow)
        gone = [len(await _sitting_found(sm, ids, x, y, tk.ID_STEP)) for x, y in ((a, b), (c, d))]
        await _invalidate(sm, ids, a, b, on=False)
        await _invalidate(sm, ids, c, d, on=False)
        await se.sitting_pass(sm, revs.shadow)
        back = [len(await _sitting_found(sm, ids, x, y, tk.ID_STEP)) for x, y in ((a, b), (c, d))]
        return gone, back
    gone, back = live.run(go())
    assert (gone, back) == ([0, 0], [1, 1])


async def _marks(sm, fid):
    got = await _rows(sm, "SELECT rules_rev, unfound_rev, unfound_at, computed_at, flag_id "
                          "FROM seat_evidence_findings WHERE id = :i", i=fid)
    assert len(got) == 1, fid                                     # a flagged finding is never removed
    return dict(got[0])


async def _raise_flag(sm, fid, mid):
    async with sm() as db:
        flag = (await lh._insert(db, "flagged_matches", {
            "match_id": mid, "player_steam_ids": [], "flag_reason": "review",
            "created_at": datetime.now(timezone.utc)}))["id"]
        await db.execute(text("UPDATE seat_evidence_findings SET flag_id = :f WHERE id = :i"), {"f": flag, "i": fid})
        await db.commit()


def test_a_flagged_sitting_says_what_the_next_run_finds(live, revs):
    """A flagged sitting whose day the rule can judge and does not return is
    marked with the rule set that judged it. With its games made invalid there
    is nothing left to judge, and the mark holds the time alone. Returned
    again, it is cleared. Beside it, three the run does not answer for: one of
    another rule on the same key, one on a day before those the run judges, and
    one whose key is a card window's."""
    a, b = "1000000000000681", "1000000000000682"
    rule = revs.shadow.ruleset.rule(tk.ID_STEP)
    window, rev = rule.sitting[1]["window_days"], revs.shadow.ruleset.rev

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        await _step_sitting(sm, ids, a, b, 2, "uf")
        await se.sitting_pass(sm, revs.shadow)
        f = (await _sitting_found(sm, ids, a, b, tk.ID_STEP))[0]
        old = (datetime.now(timezone.utc) - timedelta(days=window + 1)).date()
        beside = []
        async with sm() as db:
            for key, rid in ((f["dedup_key"], "r0000z001"), (f["dedup_key"].rsplit("|", 1)[0] + "|%s" % old, tk.ID_STEP),
                             ("card win " + f["dedup_key"], tk.ID_STEP)):
                beside.append(await se.upsert_finding(db, "sitting", key, rid, "r0000old", f["match_id"], {"items": []}))
            await db.commit()
        for fid in [f["id"]] + beside:
            await _raise_flag(sm, fid, f["match_id"])
        out = []
        for step, void in ((120, False), (40, False), (40, True), (120, False)):
            await _seen_batches(sm, ids, a, b, step)
            await _invalidate(sm, ids, a, b, on=void)
            s = await se.sitting_pass(sm, revs.shadow)
            assert not s.get("rule_errors") and s["evaluated"] == 1, s
            out.append(await _marks(sm, f["id"]))
        return out, [await _marks(sm, i) for i in beside]
    (found, gone, unknown, back), beside = live.run(go())
    assert (found["rules_rev"], found["unfound_rev"], found["unfound_at"]) == (rev, None, None)
    assert gone["unfound_rev"] == rev and gone["unfound_at"] > gone["computed_at"]
    assert gone["flag_id"] == found["flag_id"] is not None
    assert unknown["unfound_rev"] == "~" and unknown["unfound_at"] > gone["unfound_at"]
    assert unknown["computed_at"] == gone["computed_at"] == found["computed_at"]
    assert (back["unfound_rev"], back["unfound_at"]) == (None, None)
    assert [(m["unfound_rev"], m["unfound_at"]) for m in beside] == [(None, None)] * 3


def test_the_whole_window_is_read_before_a_flag_is_locked(live, revs, monkeypatch):
    """Two posted sittings, of which the next run finds one again. That run
    reads the window twice, the second time with the levels open, and at every
    reading another session can lock the flag of the one it finds: nothing
    waits for a reading. The one it finds has no mark, the other one has the
    mark with the rule set."""
    a, b, c, d = "1000000000000711", "1000000000000712", "1000000000000713", "1000000000000714"

    async def go():
        sm, seen = live.sm, []
        ids = await _players(sm, a, b, c, d)
        await _step_sitting(sm, ids, a, b, 2, "wa")
        await _step_sitting(sm, ids, c, d, 2, "wb")
        await se.sitting_pass(sm, revs.posting)
        (stays,), (goes,) = [await _sitting_found(sm, ids, x, y, tk.ID_STEP) for x, y in ((a, b), (c, d))]
        assert stays["flag_id"] is not None and goes["flag_id"] is not None      # control: both were posted
        await _seen_batches(sm, ids, c, d, 40)                                   # it can be judged, and has no step
        real = se._sitting_rows

        async def read(db, rs, rule, days_back, opened):
            rows = await real(db, rs, rule, days_back, opened)
            if rule.id == tk.ID_STEP:
                async with sm() as other:
                    free = (await other.execute(text("SELECT id FROM flagged_matches WHERE id = :i "
                                                     "FOR UPDATE SKIP LOCKED"), {"i": stays["flag_id"]})).first()
                    await other.rollback()
                seen.append((bool(opened), free is not None))
            return rows
        monkeypatch.setattr(se, "_sitting_rows", read)
        s = await se.sitting_pass(sm, revs.posting)
        monkeypatch.undo()
        return s, seen, await _marks(sm, stays["id"]), await _marks(sm, goes["id"]), stays["flag_id"]
    s, seen, found, gone, flag = live.run(go())
    assert s["rule_errors"] == 0 and s["evaluated"] == 2, s
    assert seen[0] == (False, True) and any(opened for opened, _free in seen)    # control: it was read again
    assert all(free for _opened, free in seen), seen
    assert (found["unfound_rev"], found["unfound_at"], found["flag_id"]) == (None, None, flag)
    assert gone["unfound_rev"] == revs.posting.ruleset.rev and gone["unfound_at"] > gone["computed_at"]


async def _seen_batches(sm, ids, a, b, later):
    """The reporter's counts of a _step_sitting: 40 in the first two games, `later` in the last two."""
    async with sm() as db:
        n = (await db.execute(text(
            "UPDATE matches SET p1_obs_batches = CASE WHEN photon_room_id ~ '_r[23]$' THEN CAST(:n AS int) ELSE 40 END "
            "WHERE player1_id = :a AND player2_id = :b"), {"n": later, "a": ids[a], "b": ids[b]})).rowcount
        await db.commit()
    assert n == 4


async def _shots(sm, ids, a, b, first, second):
    """Each seat's shots (fired, hit) in every game of the pair; None: not reported."""
    f, s = first or (None, None), second or (None, None)
    async with sm() as db:
        n = (await db.execute(text(
            "UPDATE matches SET p1_bullets_fired = CAST(:f1 AS int), p1_bullets_hit = CAST(:h1 AS int), "
            "  p2_bullets_fired = CAST(:f2 AS int), p2_bullets_hit = CAST(:h2 AS int) "
            "WHERE player1_id = :a AND player2_id = :b"),
            {"f1": f[0], "h1": f[1], "f2": s[0], "h2": s[1], "a": ids[a], "b": ids[b]})).rowcount
        await db.commit()
    assert n == 3


LOW, HIGH = (100, 0), (100, 100)


@pytest.mark.parametrize("n,first,second,judged", [
    (0, LOW, LOW, True),                       # both known
    (1, LOW, None, True),                      # the player named is known, the other one is not
    (2, None, LOW, False),                     # the other one is known, the player named is not
    (3, None, None, False)])
def test_a_flagged_sitting_is_answered_for_the_player_it_names(live, revs, n, first, second, judged):
    """The rate rule finds the first player's sitting. Later his counters say
    something else, or nothing at all: only the first is an answer. The times
    of the finding itself stay in every case."""
    a, b, c, d = ("10000000000078%d%d" % (n, i) for i in range(4))
    rev = revs.rate.ruleset.rev

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b, c, d)
        await _shot_sitting(sm, ids, a, b, 2, "na%d" % n, 3, HIGH, LOW)
        await _shot_sitting(sm, ids, c, d, 2, "nb%d" % n, 12, HIGH, HIGH)       # keeps the ladder's quantile high
        await se.sitting_pass(sm, revs.rate)
        (f,) = await _sitting_found(sm, ids, a, b, tk.ID_RATE)
        lo = sorted([str(ids[a]), str(ids[b])])[0]
        assert [it["subject_is_lo"] for it in se._jsonv(f["details"])["items"]] == [str(ids[a]) == lo]
        await _raise_flag(sm, f["id"], f["match_id"])
        one = await _found_times(sm, ids, a, b, tk.ID_RATE)
        await _shots(sm, ids, a, b, first, second)
        s = await se.sitting_pass(sm, revs.rate)
        assert s["rule_errors"] == 0, s
        two, mark = await _found_times(sm, ids, a, b, tk.ID_RATE), await _marks(sm, f["id"])
        for x, y in ((a, b), (c, d)):                       # out of the ladder the other tests read
            await _invalidate(sm, ids, x, y)
        return one, two, mark
    one, two, mark = live.run(go())
    assert one == two
    assert mark["unfound_at"] > mark["computed_at"] and mark["unfound_rev"] == (rev if judged else None)


@pytest.mark.parametrize("first", (0, 1), ids=("first player", "second player"))
def test_a_day_found_for_one_player_keeps_the_item_of_one_it_could_not_judge(live, revs, first):
    """Found for both players of a day. Then one of them has no counters: the
    day is found for the other alone, and both items stay, at a second run too,
    with one line that says so. With counters again that are not high, the item
    goes, and the line with it."""
    a, b, c, d = ("10000000000079%d%d" % (first, i) for i in range(4))

    async def go():
        sm, out = live.sm, []
        ids = await _players(sm, a, b, c, d)
        await _shot_sitting(sm, ids, a, b, 2, "ka%d" % first, 3, HIGH, HIGH)
        await _shot_sitting(sm, ids, c, d, 2, "kb%d" % first, 12, HIGH, HIGH)       # keeps the ladder's quantile high
        for mine in (HIGH, None, None, LOW):
            await _shots(sm, ids, a, b, *((mine, HIGH) if first == 0 else (HIGH, mine)))
            s = await se.sitting_pass(sm, revs.rate)
            assert s["rule_errors"] == 0, s
            (f,) = await _sitting_found(sm, ids, a, b, tk.ID_RATE)
            out.append(se._jsonv(f["details"]))
        for x, y in ((a, b), (c, d)):                       # out of the ladder the other tests read
            await _invalidate(sm, ids, x, y)
        return out, str(ids[(a, b)[first]]) < str(ids[(b, a)[first]])
    (both, kept, again, gone), side = live.run(go())
    sides = [[it["subject_is_lo"] for it in det["items"]] for det in (both, kept, again, gone)]
    assert sides == [[True, False], [not side, side], [not side, side], [not side]]
    assert kept["items"][1] in both["items"] and again == kept
    assert len(kept["notes"]) == 1 and "notes" not in both and "notes" not in gone


async def _found_times(sm, ids, a, b, rule_id=tk.ID_STEP):
    """The pair's one finding of the rule: its id, its revision and its three times."""
    lo, hi = sorted([str(ids[a]), str(ids[b])])
    got = await _rows(sm, "SELECT id, rules_rev, first_found_at, computed_at, changed_at FROM seat_evidence_findings "
                          "WHERE scope = 'sitting' AND rule_id = :r AND dedup_key LIKE :k",
                      r=rule_id, k="%s|%s|%%" % (lo, hi))
    assert len(got) == 1, got
    return dict(got[0])


def test_a_later_pass_leaves_a_findings_first_time_alone(live, revs):
    """Two passes of one revision, then the same finding with other details:
    computed_at moves each time and changed_at with the details (the controls);
    first_found_at stays where the first pass put it."""
    a, b = "1000000000000671", "1000000000000672"

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        await _step_sitting(sm, ids, a, b, 2, "ft")
        await se.sitting_pass(sm, revs.shadow)
        one = await _found_times(sm, ids, a, b)
        await se.sitting_pass(sm, revs.shadow)
        two = await _found_times(sm, ids, a, b)
        key = (await _sitting_found(sm, ids, a, b, tk.ID_STEP))[0]["dedup_key"]
        async with sm() as db:
            await se.upsert_finding(db, "sitting", key, tk.ID_STEP, revs.shadow.ruleset.rev, None, {"items": []})
            await db.commit()
        return one, two, await _found_times(sm, ids, a, b)
    one, two, three = live.run(go())
    assert one["first_found_at"] == one["computed_at"] == one["changed_at"]
    assert one["id"] == two["id"] == three["id"] and one["rules_rev"] == two["rules_rev"]
    assert one["computed_at"] < two["computed_at"] < three["computed_at"]
    assert two["changed_at"] == one["changed_at"] < three["changed_at"]
    assert two["first_found_at"] == three["first_found_at"] == one["first_found_at"]


def test_a_new_rule_set_leaves_a_findings_first_time_alone(live, revs):
    a, b = "1000000000000673", "1000000000000674"

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        await _step_sitting(sm, ids, a, b, 2, "fr")
        await se.sitting_pass(sm, revs.shadow)
        one = await _found_times(sm, ids, a, b)
        await se.sitting_pass(sm, revs.armed)
        return one, await _found_times(sm, ids, a, b)
    one, two = live.run(go())
    assert (one["rules_rev"], two["rules_rev"]) == (revs.shadow.ruleset.rev, revs.armed.ruleset.rev)
    assert one["rules_rev"] != two["rules_rev"] and one["id"] == two["id"]
    assert one["computed_at"] < two["computed_at"]
    assert two["first_found_at"] == one["first_found_at"]


def test_a_finding_that_vanished_and_came_back_has_a_new_first_time(live, revs):
    a, b = "1000000000000675", "1000000000000676"

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        await _step_sitting(sm, ids, a, b, 2, "fv")
        await se.sitting_pass(sm, revs.shadow)
        one = await _found_times(sm, ids, a, b)
        await _invalidate(sm, ids, a, b)
        await se.sitting_pass(sm, revs.shadow)
        await _invalidate(sm, ids, a, b, on=False)
        await se.sitting_pass(sm, revs.shadow)
        return one, await _found_times(sm, ids, a, b)
    one, two = live.run(go())
    assert two["id"] > one["id"]
    assert two["first_found_at"] == two["computed_at"] > one["first_found_at"]


def test_a_finding_follows_the_ladder_when_only_other_pairs_play(live, revs):
    """C's games against D reach the ladder's quantile; then A and B alone
    play, the quantile passes C's rate, and C's finding is gone with no game
    of C or D changed."""
    a, b, c, d = "1000000000000631", "1000000000000632", "1000000000000633", "1000000000000634"

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b, c, d)
        await _shot_sitting(sm, ids, c, d, 1, "cd", 3, (100, 30), (100, 5))
        s1 = await se.sitting_pass(sm, revs.rate)
        before = await _sitting_found(sm, ids, c, d, tk.ID_RATE)
        await _shot_sitting(sm, ids, a, b, 1, "ab", 12, (100, 80), (100, 70))
        s2 = await se.sitting_pass(sm, revs.rate)
        after, other = [await _sitting_found(sm, ids, x, y, tk.ID_RATE) for x, y in ((c, d), (a, b))]
        for x, y in ((a, b), (c, d)):                       # out of the ladder the other tests read
            await _invalidate(sm, ids, x, y)
        return s1, s2, before, after, other
    s1, s2, before, after, other = live.run(go())
    assert not s1.get("rule_errors") and not s2.get("rule_errors"), (s1, s2)
    assert len(before) == 1 and se._jsonv(before[0]["details"])["items"][0]["rate"] == 0.3  # it fired on C's rate
    assert len(other) == 1                                         # the ladder's new head fires in its place
    assert after == []


async def _plant(sm, key, rule_id, days_ago, *, scope="sitting"):
    """An unposted finding with no game behind it; `key` with {day} filled by
    the UTC day `days_ago` days back."""
    async with sm() as db:
        day = (await db.execute(text("SELECT CAST((now() AT TIME ZONE 'UTC')::date - CAST(:d AS int) AS text)"),
                                {"d": days_ago})).scalar()
        fid = await se.upsert_finding(db, scope, key.format(day=day), rule_id, "planted", None, {"items": []})
        await db.commit()
    return fid


async def _left(sm, fids):
    got = {r["id"] for r in await _rows(sm, "SELECT id FROM seat_evidence_findings "
                                            "WHERE id = ANY(CAST(:i AS bigint[]))", i=list(fids.values()))}
    return {name for name, fid in fids.items() if fid in got}


PLANT_PAIR = "00000000-0000-4000-8000-0000000000a1|00000000-0000-4000-8000-0000000000a2|{day}"


def test_a_rule_removes_only_inside_its_own_window(live, revs):
    """Two rules with windows of different length: on a day that only the
    longer window covers, the shorter rule's finding stays."""
    step = revs.rate.ruleset.rule(tk.ID_STEP).sitting[1]["window_days"]
    rate = revs.rate.ruleset.rule(tk.ID_RATE).sitting[1]["window_days"]
    assert rate + 1 < step - 1

    async def go():
        sm = live.sm
        fids = {"rate, past its window": await _plant(sm, PLANT_PAIR, tk.ID_RATE, rate + 1),
                "rate, inside": await _plant(sm, PLANT_PAIR, tk.ID_RATE, rate - 2),
                "step, inside": await _plant(sm, PLANT_PAIR, tk.ID_STEP, rate + 1)}
        s = await se.sitting_pass(sm, revs.rate)
        return s, await _left(sm, fids)
    s, left = live.run(go())
    assert s["rule_errors"] == 0 and s["evaluated"] == 2, s
    assert left == {"rate, past its window"}                      # the controls are gone


def test_the_windows_partly_cut_day_is_neither_judged_nor_removed(live, revs):
    window = revs.shadow.ruleset.rule(tk.ID_STEP).sitting[1]["window_days"]

    async def go():
        sm = live.sm
        fids = {"cut day": await _plant(sm, PLANT_PAIR, tk.ID_STEP, window),
                "oldest whole day": await _plant(sm, PLANT_PAIR, tk.ID_STEP, window - 1)}
        s = await se.sitting_pass(sm, revs.shadow)
        return s, await _left(sm, fids)
    s, left = live.run(go())
    assert s["rule_errors"] == 0 and left == {"cut day"}, s


def test_a_posted_finding_and_its_flag_stay_when_the_rule_no_longer_fires(live, revs):
    a, b = "1000000000000641", "1000000000000642"

    async def flags(sm, fid):
        return await _rows(sm, "SELECT id, match_id, flag_reason, auto_invalidated, CAST(flag_details AS text) d "
                               "FROM flagged_matches WHERE id = :i", i=fid)

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        await _step_sitting(sm, ids, a, b, 2, "po")
        await se.sitting_pass(sm, revs.posting)
        before = await _sitting_found(sm, ids, a, b, tk.ID_STEP)
        flag = await flags(sm, before[0]["flag_id"])
        await _invalidate(sm, ids, a, b)
        s = await se.sitting_pass(sm, revs.posting)
        after = await _sitting_found(sm, ids, a, b, tk.ID_STEP)
        return before, flag, s, after, await flags(sm, before[0]["flag_id"]), ids
    before, flag, s, after, flag_after, ids = live.run(go())
    assert len(before) == 1 and before[0]["flag_id"] is not None and len(flag) == 1
    # the finding keeps the player whose games were counted; the flag names
    # nobody: the connection of either player moves what the step rule reads
    det = json.loads(flag[0]["d"])
    counted = [it["subject_is_lo"] for it in se._jsonv(before[0]["details"])["items"]]
    assert counted and [it["subject_is_lo"] for it in det["items"]] == counted
    assert det["about_steam_ids"] == [None] * len(counted) and "about player" not in det["line"]
    assert det["line"].startswith("(this can come from either player's connection) ")
    assert s["rule_errors"] == 0
    assert [dict(r) for r in after] == [dict(r) for r in before]
    assert [dict(r) for r in flag_after] == [dict(r) for r in flag]


def test_the_flag_of_a_sitting_that_went_on_names_the_same_game_as_the_finding(live, revs):
    """The game a posted finding names is made invalid and a newer one joins the
    sitting: the rule says the same and names the next game, and the open flag
    names it too, with its series, one revision on and due to be posted again. So
    it is where an earlier rule set wrote its details. Once reviewed, the flag
    stays on the game its verdict was given on."""
    a, b = "1000000000000645", "1000000000000646"
    before = {4: "discord_posted_at = now()",
              5: "discord_posted_at = now(), flag_details = jsonb_set(flag_details, '{rules_rev}', '\"earlier\"')",
              6: "reviewed_at = now()"}

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        await _step_sitting(sm, ids, a, b, 2, "mv")
        await se.sitting_pass(sm, revs.posting)

        async def named():
            (f,) = await _sitting_found(sm, ids, a, b, tk.ID_STEP)
            (g,) = await _rows(sm, "SELECT match_id, series_id, discord_posted_at, discord_evidence_revision "
                                   "FROM flagged_matches WHERE id = :i", i=f["flag_id"])
            return (f["flag_id"], f["match_id"], *dict(g).values())
        out = [await named()]
        # the two games after the step: it stands at the first, which the finding names
        mids = [r["id"] for r in await _rows(sm, "SELECT id FROM matches WHERE player1_id = :a "
                                                 "ORDER BY ended_at", a=ids[a])][2:]
        async with sm() as db:
            series = (await lh._insert(db, "ranked_series", {
                "player1_id": ids[a], "player2_id": ids[b], "status": "active"}))["id"]
            await db.commit()
        for g in sorted(before):
            mids.append(await _match(sm, ids, a, b, "ranked_sevcumv_00000%d_r%d" % (g, g), duration_seconds=40,
                                     p1_obs_batches=120, series_id=series))
            async with sm() as db:
                await db.execute(text(
                    "UPDATE matches SET ended_at = t.stamp, created_at = t.stamp FROM ("
                    "  SELECT max(ended_at) + interval '1 minute' AS stamp FROM matches "
                    "  WHERE player1_id = :a AND player2_id = :b AND id <> :i) t WHERE id = :i"),
                    {"a": ids[a], "b": ids[b], "i": mids[-1]})
                await db.execute(text("UPDATE matches SET invalidated_at = now() WHERE id = :i"), {"i": mids[-3]})
                await db.execute(text("UPDATE flagged_matches SET " + before[g] + " WHERE id = :i"), {"i": out[0][0]})
                await db.commit()
            await se.sitting_pass(sm, revs.posting)
            out.append(await named())
        return series, mids, out
    series, mids, (first, newer, other_rules, reviewed) = live.run(go())
    flag = first[0]
    assert flag is not None and first == (flag, mids[0], mids[0], None, None, 1)
    assert newer == (flag, mids[1], mids[1], None, None, 2)                # named anew, and due again
    assert other_rules[:-1] == (flag, mids[2], mids[2], series, None)      # the first game of that series
    assert reviewed == (flag, mids[3], *other_rules[2:])


@pytest.mark.parametrize("n,ran,ended,wrote_row,completed,due", [
    (0, None, None, None, None, False),
    (1, None, 60, 60, None, True),
    (2, None, -20, 10, None, True),
    (3, None, -1, -1, None, True),
    (4, -40, -20, -20, None, True),
    (5, None, -20, -20, None, False),
    (6, None, -20, -20, 10, True),
    (7, None, -20, -20, -10, False)],
    ids=["same-games", "played-on", "row-came-later", "lag-was-over-later", "between-the-last-run-and-the-post",
         "in-the-post-already", "series-completed-later", "series-completed-before"])
def test_a_new_rule_set_posts_a_posted_day_again_only_for_a_game_the_post_did_not_hold(
        live, revs, trigger, n, ran, ended, wrote_row, completed, due):  # noqa: F811
    """A pair's day, flagged and posted. The first pass of another rule set
    rewrites the flag, and it stays posted; with a game of the day that no run
    before the post could count it is due again. The post is dated an hour behind
    the day's last game. Two games more, the first of them a step: when they
    ended, when their rows were written and when their series was completed, in
    minutes from the post; `ran`: when the last run before the post was. The last
    two cases are of a rule that counts the games of completed series alone."""
    a, b = "10000000000065%d1" % n, "10000000000065%d2" % n
    first_set, next_set = revs.in_series if completed is not None else (revs.posting, revs.posting_next)

    async def series(sm, ids, done, minutes, room):
        """A completed series around the pair's games whose rooms begin with `room`."""
        async with sm() as db:
            sid = (await lh._insert(db, "ranked_series", {
                "player1_id": ids[a], "player2_id": ids[b], "status": "completed",
                "created_at": datetime.now(timezone.utc)}))["id"]
            await db.execute(text("UPDATE ranked_series SET completed_at = CAST(:t AS timestamptz) + "
                                  "make_interval(mins => CAST(:m AS int)) WHERE id = :i"),
                             {"t": done, "m": minutes, "i": sid})
            await db.execute(text("UPDATE matches SET series_id = :s WHERE player1_id = :a AND player2_id = :b "
                                  "AND starts_with(photon_room_id, :r)"),
                             {"s": sid, "a": ids[a], "b": ids[b], "r": room})
            await db.commit()

    async def flag(sm, fid):
        (f,) = await _rows(sm, "SELECT flag_details ->> 'rules_rev' AS wrote, discord_posted_at AS at "
                               "FROM flagged_matches WHERE id = :i", i=fid)
        return f["wrote"], f["at"]

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        await _step_sitting(sm, ids, a, b, 2, "pd%d" % n)
        day = await _scalar(sm, "SELECT max(ended_at) FROM matches WHERE player1_id = :a AND player2_id = :b",
                            a=ids[a], b=ids[b])
        await series(sm, ids, day, 5, "ranked_sevcupd")
        await se.sitting_pass(sm, first_set)
        (f,) = await _sitting_found(sm, ids, a, b, tk.ID_STEP)
        async with sm() as db:
            posted = (await db.execute(text(
                "UPDATE flagged_matches SET discord_posted_at = CAST(:t AS timestamptz) + make_interval(hours => 1) "
                "WHERE id = :i RETURNING discord_posted_at"), {"t": day, "i": f["flag_id"]})).scalar_one()
            if ran is not None:
                await db.execute(text(
                    "UPDATE seat_evidence_findings SET computed_at = CAST(:t AS timestamptz) + "
                    "make_interval(mins => CAST(:m AS int)) WHERE id = :i"), {"t": posted, "m": ran, "i": f["id"]})
            await db.commit()
        if ended is not None:
            for g in range(2):
                mid = await _match(sm, ids, a, b, "ranked_sevpd_00000%d_r8" % g, duration_seconds=40,
                                   p1_obs_batches=400)
                async with sm() as db:
                    await db.execute(text(
                        "UPDATE matches SET ended_at = t.at + make_interval(mins => CAST(:e AS int)), "
                        "  created_at = t.at + make_interval(mins => CAST(:c AS int)) "
                        "FROM (SELECT CAST(:t AS timestamptz) + make_interval(secs => CAST(:g AS int)) AS at) t "
                        "WHERE id = :i"), {"t": posted, "e": ended, "c": wrote_row, "g": g, "i": mid})
                    await db.commit()
            if completed is not None:
                await series(sm, ids, posted, completed, "ranked_sevpd")
        out = []
        for state in (next_set, first_set):
            s = await se.sitting_pass(sm, state)
            assert s["rule_errors"] == 0, s
            out.append(await flag(sm, f["flag_id"]))
            async with sm() as db:
                await db.execute(text("UPDATE flagged_matches SET discord_posted_at = now() "
                                      "WHERE id = :i AND discord_posted_at IS NULL"), {"i": f["flag_id"]})
                await db.commit()
        return posted, out
    posted, ((wrote, at), (wrote_next, at_next)) = live.run(go())
    assert (wrote, wrote_next) == (next_set.ruleset.rev, first_set.ruleset.rev)   # control: rewritten by the other one
    assert at == (None if due else posted)
    # once: a further rule set finds the same games in the second post
    assert at_next is not None and (due or at_next == posted)


def test_one_rule_set_posts_a_posted_day_again_for_a_game_of_that_day_alone(live, revs, trigger):  # noqa: F811
    """A's day against B is flagged with the ladder's value beside it, and posted. Every pass is of ONE rule set.
    Games of A against C on another day move the ladder: the flag is written again and stays posted. A game of the
    day itself: due, and still due when the flag is written once more before the bot posts it. After that post the
    same games move the ladder again: written, and posted still."""
    a, b, c, d, e = ("10000000000066%d1" % i for i in range(5))

    async def go():
        sm, out = live.sm, []
        ids = await _players(sm, a, b, c, d, e)

        async def judged():
            s = await se.sitting_pass(sm, revs.rate_posting)
            assert s["rule_errors"] == 0, s
            (f,) = await _sitting_found(sm, ids, a, b, tk.ID_RATE)
            (g,) = await _rows(sm, "SELECT flag_details AS det, discord_posted_at AS at FROM flagged_matches "
                                   "WHERE id = :i", i=f["flag_id"])
            (item,) = se._jsonv(g["det"])["items"]
            out.append((item["n"], item["ladder"], g["at"]))
            return f["flag_id"]

        async def post(flag_id):
            return await _exec_scalar(sm, "UPDATE flagged_matches SET discord_posted_at = now() "
                                          "WHERE id = :i RETURNING discord_posted_at", i=flag_id)
        await _shot_sitting(sm, ids, a, b, 2, "oa", 3, HIGH, LOW)
        await _shot_sitting(sm, ids, d, e, 1, "ob", 12, (100, 50), (100, 40))     # the ladder's low part
        first = await post(await judged())
        await _shot_sitting(sm, ids, a, c, 1, "oc", 5, HIGH, (100, 95))
        await judged()
        mid = await _match(sm, ids, a, b, "ranked_sevoa_000009_r8", p1_bullets_fired=100, p1_bullets_hit=100,
                           p2_bullets_fired=100, p2_bullets_hit=0)
        await _exec_scalar(sm, "UPDATE matches SET created_at = now(), ended_at = (SELECT max(ended_at) + "
                               "make_interval(mins => 1) FROM matches WHERE player1_id = :a AND player2_id = :b "
                               "AND id <> :i) WHERE id = :i RETURNING 1", a=ids[a], b=ids[b], i=mid)
        await judged()
        await _invalidate(sm, ids, a, c)
        second = await post(await judged())
        await _invalidate(sm, ids, a, c, on=False)
        await judged()
        for x, y in ((a, b), (a, c), (d, e)):               # out of the ladder the other tests read
            await _invalidate(sm, ids, x, y)
        return out, first, second
    out, first, second = live.run(go())
    games, ladder, posted = zip(*out)
    assert games == (3, 3, 4, 4, 4)
    assert all(x != y for x, y in zip(ladder[:1] + ladder[2:], ladder[1:2] + ladder[3:]))   # control: the number moved
    assert posted == (None, first, None, None, second)


@pytest.mark.parametrize("n,due", [(0, True), (1, False), (2, False)],
                         ids=["one-rule-set", "another-rule-set", "stored-names-not-readable"])
def test_a_posted_day_that_names_one_player_more_is_posted_again_under_one_rule_set(
        live, revs, trigger, n, due):  # noqa: F811
    """A's day against B is flagged for A and posted. Then the same games name B too: under one rule set the flag is
    due, and after that post silent, though the ladder moves its numbers once more. Under another rule set, and where
    the stored finding does not say whom it names, the flag is written and stays posted, in the later pass as well."""
    a, b, d, e = ("10000000000067%d%d" % (n, i) for i in range(4))
    later = revs.rate_next if n == 1 else revs.rate_posting

    async def go():
        sm, out = live.sm, []
        ids = await _players(sm, a, b, d, e)

        async def judged(state):
            s = await se.sitting_pass(sm, state)
            assert s["rule_errors"] == 0, s
            (f,) = await _sitting_found(sm, ids, a, b, tk.ID_RATE)
            (g,) = await _rows(sm, "SELECT flag_details AS det, discord_posted_at AS at FROM flagged_matches "
                                   "WHERE id = :i", i=f["flag_id"])
            items = se._jsonv(g["det"])["items"]
            out.append((se.whom_named(f["details"]), len(items), items[0]["ladder"], g["at"], f["rules_rev"]))
            return f

        async def post(flag_id):
            return await _exec_scalar(sm, "UPDATE flagged_matches SET discord_posted_at = now() "
                                          "WHERE id = :i RETURNING discord_posted_at", i=flag_id)
        await _shot_sitting(sm, ids, a, b, 2, "ma%d" % n, 3, HIGH, LOW)
        await _shot_sitting(sm, ids, d, e, 1, "mb%d" % n, 12, (100, 50), (100, 40))     # the ladder's low part
        f = await judged(revs.rate_posting)
        posts = [await post(f["flag_id"])]
        if n == 2:
            await _exec_scalar(sm, "UPDATE seat_evidence_findings SET details = jsonb_set(details, "
                                   "'{items,0,subject_is_lo}', 'null') WHERE id = :i RETURNING 1", i=f["id"])
        await _shots(sm, ids, a, b, HIGH, HIGH)
        await judged(later)
        posts.append(await post(f["flag_id"]) if due else posts[0])
        await _shot_sitting(sm, ids, d, e, 1, "mc%d" % n, 12, (100, 50), (100, 40))     # the ladder moves
        await judged(later)
        for x, y in ((a, b), (d, e)):                       # out of the ladder the other tests read
            await _invalidate(sm, ids, x, y)
        return out, posts, str(ids[a]) < str(ids[b])
    out, posts, side = live.run(go())
    named, items, ladder, at, wrote = zip(*out)
    assert named == ({side}, {True, False}, {True, False}) and items == (1, 2, 2)
    assert ladder[0] != ladder[1] != ladder[2]              # control: the numbers moved in every pass
    assert wrote == (revs.rate_posting.ruleset.rev, later.ruleset.rev, later.ruleset.rev)
    assert at == (None, None if due else posts[0], posts[1])


class _Day:
    """One day of A against B under the rate rule, whose flag a stand-in for the bot posts, and the games of two
    others (D, E) the day before today, whose rates are the ladder it is held against. `run` is one run and says
    whom the finding names, what it holds of named_so_far, its mark, whether the flag is due, and the flag's details."""

    def __init__(self, sm, *steams):
        self.sm, self.steams, self.n = sm, steams, 0

    async def begin(self):
        self.ids = await _players(self.sm, *self.steams)
        await _shot_sitting(self.sm, self.ids, *self.steams[:2], 2, "u" + self.steams[0][-3:], 3, HIGH, LOW)
        await self.ladder(50, 40)
        return self

    async def ladder(self, one, two):
        """Twelve games more of the others, with rates that move the numbers beside A's day."""
        self.n += 1
        await _shot_sitting(self.sm, self.ids, *self.steams[2:], 1, "u%s%d" % (self.steams[2][-3:], self.n), 12,
                            (100, one), (100, two))

    async def run(self, state, *shots):
        """One run, with A's and B's shots in every game of their day as given."""
        a, b = self.steams[:2]
        assert await _exec_scalar(
            self.sm, "WITH u AS (UPDATE matches SET p1_bullets_hit = CAST(:one AS int), "
                     " p2_bullets_hit = CAST(:two AS int) WHERE player1_id = :a AND player2_id = :b "
                     "RETURNING 1) SELECT count(*) FROM u",
            one=shots[0][1], two=shots[1][1], a=self.ids[a], b=self.ids[b]) >= 3
        s = await se.sitting_pass(self.sm, state)
        assert s["rule_errors"] == 0, s
        (f,) = await _sitting_found(self.sm, self.ids, a, b, tk.ID_RATE)
        (g,) = await _rows(self.sm, "SELECT flag_details AS det, discord_posted_at AS at FROM flagged_matches "
                                    "WHERE id = :i", i=f["flag_id"])
        det, flag = se._jsonv(f["details"]), se._jsonv(g["det"])
        assert "named_so_far" not in json.dumps(flag)               # staff are told what holds now
        lo = {True: "A", False: "B"} if str(self.ids[a]) < str(self.ids[b]) else {True: "B", False: "A"}
        words = [("".join(sorted(lo[x] for x in sides)) if sides is not None else None)
                 for sides in (se.whom_named(det), det.get("named_so_far"))]
        if g["at"] is None:
            await _exec_scalar(self.sm, "UPDATE flagged_matches SET discord_posted_at = now() WHERE id = :i "
                                        "RETURNING 1", i=f["flag_id"])
        return (*words, (await _marks(self.sm, f["id"]))["unfound_rev"], g["at"] is None), flag

    async def game(self):
        """One game more of A against B on their day."""
        a, b = self.steams[:2]
        mid = await _match(self.sm, self.ids, a, b, "ranked_sevu%s_000009_r8" % a[-3:], p1_bullets_fired=100,
                           p1_bullets_hit=100, p2_bullets_fired=100, p2_bullets_hit=0)
        await _exec_scalar(self.sm, "UPDATE matches SET created_at = now(), ended_at = (SELECT max(ended_at) + "
                                    "make_interval(mins => 1) FROM matches WHERE player1_id = :a AND player2_id = :b "
                                    "AND id <> :i) WHERE id = :i RETURNING 1", a=self.ids[a], b=self.ids[b], i=mid)

    async def end(self):
        for pair in (self.steams[:2], self.steams[2:]):     # out of the ladder the other tests read
            await _invalidate(self.sm, self.ids, *pair)


@pytest.mark.parametrize("n", [0, 1], ids=["one-rule-set", "not-found-by-another-rule-set"])
def test_a_posted_day_that_comes_and_goes_is_not_posted_again_for_the_same_player(
        live, revs, trigger, n):  # noqa: F811
    """A's day against B is flagged and posted. A run does not find it, the next one finds it again, in the same games
    and with other numbers, twice over: written into the flag, and not posted. A game more of the day: posted once."""
    a, b, d, e = ("10000000000057%d%d" % (n, i) for i in range(4))
    here, away = revs.rate_posting, revs.rate_next if n else revs.rate_posting

    async def go():
        day = await _Day(live.sm, a, b, d, e).begin()
        out = [await day.run(here, HIGH, LOW)]
        for rate in (60, 70):
            out.append(await day.run(away, LOW, LOW))
            await day.ladder(rate, 45)
            out.append(await day.run(here, HIGH, LOW))
        await day.game()
        out += [await day.run(here, HIGH, LOW), await day.run(here, HIGH, LOW)]
        await day.end()
        return out
    said, flags = zip(*live.run(go()))
    gone = away.ruleset.rev
    assert said == (("A", None, None, True), ("A", None, gone, False), ("A", None, None, False),
                    ("A", None, gone, False), ("A", None, None, False), ("A", None, None, True),
                    ("A", None, None, False))
    assert flags[0] == flags[1] != flags[2] == flags[3] != flags[4]         # control: other numbers each time


def test_each_player_of_a_day_is_posted_once_under_one_rule_set(live, revs, trigger):  # noqa: F811
    """A's day is posted, and once more when the rule names B too. Then B goes and comes back, both go and come back,
    and B comes back alone: nothing is posted, and the flag names each time whom the run named. Under another rule
    set the names alone post nothing at first; one that this set has not named so far is posted, once."""
    a, b, d, e = ("100000000000582%d" % i for i in range(4))

    async def go():
        day = await _Day(live.sm, a, b, d, e).begin()
        out = []
        for shots in ((HIGH, LOW), (HIGH, HIGH), (HIGH, LOW), (HIGH, HIGH), (LOW, LOW), (HIGH, HIGH), (LOW, HIGH)):
            out.append((await day.run(revs.rate_posting, *shots))[0])
        for shots in ((HIGH, LOW), (HIGH, HIGH), (HIGH, LOW), (HIGH, HIGH)):
            out.append((await day.run(revs.rate_next, *shots))[0])
        await day.end()
        return out
    rev = revs.rate_posting.ruleset.rev
    assert live.run(go()) == [
        ("A", None, None, True), ("AB", None, None, True), ("A", "AB", None, False), ("AB", None, None, False),
        ("AB", None, rev, False), ("AB", None, None, False), ("B", "AB", None, False),
        ("A", None, None, False), ("AB", None, None, True), ("A", "AB", None, False), ("AB", None, None, False)]


def test_who_is_new_on_a_day_is_the_same_on_a_table_without_the_mark(live, revs, trigger):  # noqa: F811
    """A's posted day was not found by the last run. What the next run knows of it, for A and for both: asked with the
    columns of the mark and in a transaction that has dropped them."""
    a, b, d, e = ("100000000000583%d" % i for i in range(4))
    rs = revs.rate_posting.ruleset

    async def go():
        sm, out = live.sm, []
        day = await _Day(sm, a, b, d, e).begin()
        await day.run(revs.rate_posting, HIGH, LOW)
        (_who, _so_far, mark, _due), _flag = await day.run(revs.rate_posting, LOW, LOW)
        rule = rs.rule(tk.ID_RATE)
        back = rule.sitting[1]["window_days"] - 1
        for shots in ((HIGH, LOW), (HIGH, HIGH)):
            await _shots(sm, day.ids, a, b, *shots)
            async with sm() as db:
                for _ in range(2):
                    found = [x for x in rs.sitting_items(rule, await se._sitting_rows(db, rs, rule, back, {}))
                             if str(day.ids[a]) in x[0]]
                    details = await se._sitting_details(db, rs, rule, back, found, [])
                    same = await se._sitting_same(db, rs, rule, details)
                    out.append((await se.unfound_ready(db), list(same.values())))
                    await db.execute(text("ALTER TABLE seat_evidence_findings DROP COLUMN IF EXISTS unfound_rev, "
                                          "DROP COLUMN IF EXISTS unfound_at"))
                await db.rollback()                         # the columns stand again
        await day.end()
        return mark, out
    mark, out = live.run(go())
    assert mark == rs.rev                                   # control: not found, and answered for
    assert out == [(True, [True]), (False, [True]), (True, [False]), (False, [False])]


@pytest.mark.parametrize("n", [0, 1, 2], ids=["still-of-the-day", "made-invalid", "of-another-day"])
def test_a_posted_day_that_names_another_game_is_posted_again_where_the_one_before_counts_no_more(
        live, revs, trigger, n):  # noqa: F811
    """Eight games of one day, four reported by A, then four by B. The step rule takes each reporter's games for
    themselves: A's step is the third game, B's the seventh. The day is posted with A's, and with B's when that one is
    there instead. Then A's comes back in its place, a player and a game that the day has named: the flag goes to
    that game and stays posted, and so once more at B's. But where the seventh game was made invalid, or put on
    another day, before A's came back, the flag names a game that is none of the day: posted again, and once."""
    a, b = "100000000000584%d" % n, "100000000000585%d" % n

    async def go():
        sm, mids, out = live.sm, [], []
        ids = await _players(sm, a, b)
        for g in range(8):
            mids.append(await _match(sm, ids, a, b, "ranked_sevog%d_00000%d_r8" % (n, g), duration_seconds=40,
                                     reported_by=ids[a if g < 4 else b], p1_obs_batches=40, p2_obs_batches=40))
            await _exec_scalar(sm, "UPDATE matches SET ended_at = t.at, created_at = t.at FROM ("
                                   "  SELECT (date_trunc('day', now() AT TIME ZONE 'UTC') - interval '2 days' "
                                   "    + make_interval(hours => 12, mins => CAST(:g AS int))) AT TIME ZONE 'UTC' AS at"
                                   ") t WHERE id = :i RETURNING 1", g=g, i=mids[-1])

        async def run(seat):
            """One run with a step in the games `seat` reported, and none in the other's."""
            for g in (2, 3, 6, 7):
                obs = 120 if (g < 4) == (seat == a) else 40
                await _exec_scalar(sm, "UPDATE matches SET p1_obs_batches = CAST(:o AS int), "
                                       "  p2_obs_batches = CAST(:o AS int) WHERE id = :i RETURNING 1", o=obs, i=mids[g])
            s = await se.sitting_pass(sm, revs.posting)
            assert s["rule_errors"] == 0, s
            (f,) = await _sitting_found(sm, ids, a, b, tk.ID_STEP)
            (flag,) = await _rows(sm, "SELECT match_id, discord_posted_at AS at FROM flagged_matches WHERE id = :i",
                                  i=f["flag_id"])
            assert flag["match_id"] == f["match_id"]                # the flag names the finding's game each time
            out.append((mids.index(flag["match_id"]), flag["at"] is None))
            if flag["at"] is None:
                await _exec_scalar(sm, "UPDATE flagged_matches SET discord_posted_at = now() WHERE id = :i "
                                       "RETURNING 1", i=f["flag_id"])
        await run(a)
        await run(b)
        if n:
            await _exec_scalar(sm, "UPDATE matches SET " + (
                "invalidated_at = now()" if n == 1 else "ended_at = ended_at - interval '1 day'") +
                " WHERE id = :i RETURNING 1", i=mids[6])
        await run(a)
        await run(a if n else b)
        return out
    assert live.run(go()) == [(2, True), (6, True)] + ([(2, True), (2, False)] if n else [(2, False), (6, False)])


def test_a_day_that_was_not_found_keeps_no_item_when_the_other_player_is_found(live, revs, trigger):  # noqa: F811
    """A's day against B is flagged for A. The next run answers for both and finds neither; in the one behind it A
    cannot be judged and B is found: the finding names B alone, and no line says that an item was kept."""
    a, b, d, e = ("100000000000565%d" % i for i in range(4))

    async def go():
        sm, out = live.sm, []
        ids = await _players(sm, a, b, d, e)
        await _shot_sitting(sm, ids, a, b, 2, "va", 3, HIGH, LOW)
        await _shot_sitting(sm, ids, d, e, 1, "vb", 12, (100, 50), (100, 40))           # the ladder's low part
        for shots in ((HIGH, LOW), (LOW, LOW), (None, HIGH)):
            await _shots(sm, ids, a, b, *shots)
            s = await se.sitting_pass(sm, revs.rate_posting)
            assert s["rule_errors"] == 0, s
            (f,) = await _sitting_found(sm, ids, a, b, tk.ID_RATE)
            det = se._jsonv(f["details"])
            out.append((se.whom_named(det), det.get("notes"), (await _marks(sm, f["id"]))["unfound_rev"]))
        for x, y in ((a, b), (d, e)):                       # out of the ladder the other tests read
            await _invalidate(sm, ids, x, y)
        return out, str(ids[a]) < str(ids[b])
    (first, gone, back), side = live.run(go())
    assert first == ({side}, None, None) and gone == ({side}, None, revs.rate_posting.ruleset.rev)     # control
    assert back == ({not side}, None, None)


@pytest.mark.parametrize("n,own,next_set,shots,mark,kept", [
    (0, True, False, "a-unknown", "~", False),
    (1, True, True, "neither", "next~", False),
    (2, True, True, "a-unknown", "~", False),
    (3, False, False, "a-unknown", None, True),
    (4, False, True, "neither", "next", True)],
    ids=["then-no-answer", "then-another-rule-set", "then-another-one-without-an-answer",
         "no-answer-alone", "another-rule-set-alone"])
def test_a_day_that_names_one_player_keeps_no_item_its_rule_set_did_not_find_again(
        live, revs, trigger, n, own, next_set, shots, mark, kept):  # noqa: F811
    """A's day against B is flagged for A alone. Its rule set answers for both and finds neither (`own`), then one run
    more
    finds nothing: without an answer for A, or under another rule set. Behind it the first rule set cannot judge A
    and finds B. A's item is not kept, for that set has said that it does not find A; where it had not said so
    (the last two), it is kept beside B's."""
    a, b, d, e = ("10000000000086%d%d" % (n, i) for i in range(4))
    here, away = revs.rate_posting, revs.rate_next

    async def go():
        sm, marks = live.sm, []
        ids = await _players(sm, a, b, d, e)
        await _shot_sitting(sm, ids, a, b, 2, "w%da" % n, 3, HIGH, LOW)
        await _shot_sitting(sm, ids, d, e, 1, "w%db" % n, 12, (100, 50), (100, 40))     # the ladder's low part
        runs = [(here, (HIGH, LOW))] + ([(here, (LOW, LOW))] if own else [])
        runs += [(away if next_set else here, (None, LOW) if shots == "a-unknown" else (LOW, LOW)),
                 (here, (None, HIGH))]
        for state, given in runs:
            await _shots(sm, ids, a, b, *given)
            s = await se.sitting_pass(sm, state)
            assert s["rule_errors"] == 0, s
            (f,) = await _sitting_found(sm, ids, a, b, tk.ID_RATE)
            marks.append((await _marks(sm, f["id"]))["unfound_rev"])
        det = se._jsonv(f["details"])
        for x, y in ((a, b), (d, e)):                       # out of the ladder the other tests read
            await _invalidate(sm, ids, x, y)
        return marks, se.whom_named(det), bool(det.get("notes")), str(ids[a]) < str(ids[b])
    marks, named, notes, side = live.run(go())
    said = None if mark is None else mark.replace("next", away.ruleset.rev)
    assert marks == [None] + ([here.ruleset.rev] if own else []) + [said, None]
    assert (named, notes) == (({side, not side}, True) if kept else ({not side}, False))


@pytest.mark.parametrize("n,runs,marks,named,kept", [
    (0, ("low-none", "none-high"), ("A", None), "B", False),
    (1, ("low-none", "none-none", "none-high"), ("A", "A", None), "B", False),
    (2, ("low-none", "none-low", "none-high"), ("A", "~", None), "B", False),
    (3, ("low-none", "next:low-low", "none-high"), ("A", "next~A", None), "B", False),
    (4, ("low-none", "next:none-low", "none-high"), ("A", "A", None), "B", False),
    (5, ("low-none", "high-none"), ("A", None), "AB", True),
    (6, ("next:none-high",), (None,), "B", False),
    (7, ("low-none", "low-low", "none-high"), ("A", "here", None), "B", False)],
    ids=["then-the-other-is-found", "a-run-without-an-answer-between", "each-answered-in-a-run-of-its-own",
         "another-rule-set-between", "another-rule-set-answers-for-the-other", "nothing-was-said-of-the-other",
         "found-by-another-rule-set", "then-answered-for-both"])
def test_what_was_answered_for_one_player_of_a_day_that_names_both_stands_for_that_one(
        live, revs, trigger, n, runs, marks, named, kept):  # noqa: F811
    """A's day against B is flagged for both. Its rule set judges A and does not find them, while B cannot be judged:
    the mark holds that for A alone. While no run finds A again, a later one that finds B and cannot judge A names
    B alone, and no line says that an item was kept. Where A is found again and B cannot be judged, B's item is kept,
    for no run has answered for B (the control). Where another rule set finds B and nobody was missed, it keeps no
    item that is not its own. In the last case the rule set answers for both in one run: the mark is its name
    alone."""
    a, b, d, e = ("10000000000088%d%d" % (n, i) for i in range(4))
    here, away = revs.rate_posting, revs.rate_next
    shots = {"low": LOW, "high": HIGH, "none": None}

    async def go():
        sm, out = live.sm, []
        ids = await _players(sm, a, b, d, e)
        await _shot_sitting(sm, ids, a, b, 2, "x%da" % n, 3, HIGH, HIGH)
        await _shot_sitting(sm, ids, d, e, 1, "x%db" % n, 12, (100, 50), (100, 40))     # the ladder's low part
        for run in ("high-high",) + runs:
            state = away if run.startswith("next:") else here
            await _shots(sm, ids, a, b, *(shots[w] for w in run.split(":")[-1].split("-")))
            s = await se.sitting_pass(sm, state)
            assert s["rule_errors"] == 0, s
            (f,) = await _sitting_found(sm, ids, a, b, tk.ID_RATE)
            det = se._jsonv(f["details"])
            out.append((se.whom_named(det), bool(det.get("notes")), (await _marks(sm, f["id"]))["unfound_rev"]))
        for x, y in ((a, b), (d, e)):                       # out of the ladder the other tests read
            await _invalidate(sm, ids, x, y)
        return out, str(ids[a]) < str(ids[b])
    (first, *later), side = live.run(go())
    assert first == ({True, False}, False, None)            # control: flagged for both
    word = {None: None, "A": se.UNFOUND_SIDE[side], "~": "~", "next~A": away.ruleset.rev + se.UNFOUND_SIDE[side],
            "here": here.ruleset.rev}
    assert [m for _who, _notes, m in later] == [word[m] for m in marks]
    assert later[-1][:2] == ({"A": {side}, "B": {not side}, "AB": {True, False}}[named], kept)


def test_a_stored_finding_of_a_game_that_its_rule_set_did_not_find_again_has_no_rule_set(live):
    """What a game's judging is told of the stored finding: the rule set that wrote it, unless that one has
    answered since for everybody it names and did not find it, whatever judging came behind (the closing ~); and
    the players it has judged since and not found, both or the one that the mark names.
    A finding that was found since, one judged under another rule set,
    one the last judging gave no answer for, and a table without the columns: as it was written.
    The time it was last found is told in every case."""
    key = "ranked_sevstored_000001|a|b"

    async def go():
        async with live.sm() as db:
            await se.upsert_finding(db, "game", key, "r0000q001", "r0000one", None, {"items": []})
            out = []
            for rev, after in ((None, None), ("r0000one", 1), ("r0000one", -1), ("r0000two", 1), (None, 1),
                               ("~", 1), ("r0000two~", 1), ("~", -1),
                               ("~lo", 1), ("r0000two~hi", 1), ("~lo", -1)):
                await db.execute(text(
                    "UPDATE seat_evidence_findings SET unfound_rev = CAST(:r AS varchar), unfound_at = computed_at "
                    "  + make_interval(secs => CAST(:s AS int)) WHERE dedup_key = :k"),
                    {"r": rev, "s": after, "k": key})
                out.append((await se.stored_findings(db, key))["r0000q001"][2:])
            await db.execute(text("UPDATE seat_evidence_findings SET unfound_rev = 'r0000one', "
                                  "  unfound_at = computed_at WHERE dedup_key = :k"), {"k": key})
            out.append((await se.stored_findings(db, key))["r0000q001"][2:])
            await db.execute(text("ALTER TABLE seat_evidence_findings DROP COLUMN unfound_rev, DROP COLUMN unfound_at"))
            out.append((await se.stored_findings(db, key))["r0000q001"][2:])
            at = (await db.execute(text("SELECT computed_at FROM seat_evidence_findings WHERE dedup_key = :k"),
                                   {"k": key})).scalar_one()
            await db.rollback()                             # the columns and the row with it
        return out, at
    whole, both = ("r0000one", frozenset()), (None, frozenset({True, False}))
    out, at = live.run(go())
    assert [one[:2] for one in out] == [whole, both, whole, whole, whole, both, both, whole,
                                        ("r0000one", frozenset({True})), ("r0000one", frozenset({False})), whole,
                                        both, whole]
    assert at is not None and [one[2:] for one in out] == [(at,)] * len(out)


def test_other_domains_scopes_and_rules_are_not_removed(live, revs):
    """Beside a finding the run removes, on the same day and under the same
    rule id where one is named: a card window's finding, which shares the
    scope word; a game's finding; and a finding of a rule this revision does
    not have."""
    async def go():
        sm = live.sm
        card = cev.window_key("1000000000000651", "source", "coverage", "profile", "{day}")
        fids = {"sitting": await _plant(sm, PLANT_PAIR, tk.ID_STEP, 3),
                "card window": await _plant(sm, card, tk.ID_STEP, 3),
                "game": await _plant(sm, PLANT_PAIR, tk.ID_STEP, 3, scope="game"),
                "another rule": await _plant(sm, PLANT_PAIR, "r0000a0ff", 3)}
        s = await se.sitting_pass(sm, revs.shadow)
        return s, await _left(sm, fids)
    s, left = live.run(go())
    assert s["rule_errors"] == 0 and s["removed"] >= 1, s
    assert left == {"card window", "game", "another rule"}


def test_a_failing_rule_loses_nothing_and_the_other_rules_finish(live, revs, monkeypatch):
    """The step rule comes first and its statement raises: its stale finding
    stays, and the rate rule's is still removed. Then the statement answers
    again and the stale finding goes."""
    async def go():
        sm = live.sm
        rs = revs.rate.ruleset
        assert [r.id for r in rs.sitting_rules] == [tk.ID_STEP, tk.ID_RATE]
        fids = {"step": await _plant(sm, PLANT_PAIR, tk.ID_STEP, 1),
                "rate": await _plant(sm, PLANT_PAIR, tk.ID_RATE, 1)}
        whole = rs.sitting_statement
        monkeypatch.setattr(rs, "sitting_statement",
                            lambda rule, mode="days_back": (_broken_statement if rule.id == tk.ID_STEP else whole)(
                                rule, mode), raising=False)
        failed = await se.sitting_pass(sm, revs.rate)
        left = await _left(sm, fids)
        monkeypatch.undo()
        again = await se.sitting_pass(sm, revs.rate)
        return failed, left, again, await _left(sm, fids)
    failed, left, again, after = live.run(go())
    assert (failed["rule_errors"], failed["evaluated"]) == (1, 1), failed
    assert left == {"step"}
    assert again["rule_errors"] == 0 and after == set()


def test_a_rules_findings_and_its_removal_are_one_transaction(live, revs, monkeypatch):
    """The removal raises: the findings the same run stored are not kept."""
    a, b = "1000000000000661", "1000000000000662"

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        await _step_sitting(sm, ids, a, b, 2, "tx")
        monkeypatch.setattr(se, "_SITTING_NOT_PRODUCED", text(
            "DELETE FROM sev_no_such_table WHERE :rid = '' AND CAST(:days_back AS int) = 0 "
            "AND CAST(:produced AS varchar[]) IS NULL"))
        failed = await se.sitting_pass(sm, revs.shadow)
        during = len(await _sitting_found(sm, ids, a, b, tk.ID_STEP))
        monkeypatch.undo()
        await se.sitting_pass(sm, revs.shadow)
        return failed, during, len(await _sitting_found(sm, ids, a, b, tk.ID_STEP))
    failed, during, after = live.run(go())
    assert failed == {"evaluated": 0, "fired": 0, "removed": 0, "rule_errors": 1}
    assert (during, after) == (0, 1)


def test_the_interval_skips_a_run_and_the_next_due_run_judges(live, revs, monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(se, "time", types.SimpleNamespace(monotonic=lambda: clock["t"]))
    monkeypatch.setattr(se, "_SITTINGS_RAN", {"at": None})
    monkeypatch.setattr(se, "SITTING_PASS_EVERY_S", 3600)

    async def go():
        sm = live.sm
        out = [await se.sitting_pass(sm)]                          # nothing loaded: no run is counted
        out.append(await se.sitting_pass(sm, revs.shadow))
        fids = {"stale": await _plant(sm, PLANT_PAIR, tk.ID_STEP, 1)}
        clock["t"] += 3599
        out.append(await se.sitting_pass(sm, revs.shadow))
        kept = await _left(sm, fids)
        clock["t"] += 1
        out.append(await se.sitting_pass(sm, revs.shadow))
        return out, kept, await _left(sm, fids)
    out, kept, after = live.run(go())
    assert [o.get("evaluated") for o in out] == [0, 1, None, 1] and out[2] == {"skipped": 1}
    assert kept == {"stale"} and after == set()


# -- retention and the compat outcome ------------------------------------------

def test_purge_drops_old_lists_and_old_unattached_records_only(live, signing):
    async def go():
        sm = live.sm
        ids = await _players(sm, M3_A, M3_B)
        tok = await _session(sm, M3_A)
        kept, gone = "ranked_sevpurge_000001", "ranked_sevpurge_000002"
        await _match(sm, ids, M3_A, M3_B, kept + "_r8")
        await _post(sm, _body(M3_A, M3_B, kept, blk_sent=[[1, 0, 0, 0]]), tok)
        await _post(sm, _body(M3_A, M3_B, gone), tok)
        await se.games_pass(sm)                                   # attaches `kept` only
        async with sm() as db:
            await db.execute(text("UPDATE seat_evidence SET received_at = now() - interval '121 days' "
                                  "WHERE stable_game_key = ANY(CAST(:k AS varchar[]))"),
                             {"k": [kept, gone]})
            await db.commit()
        out = await se.purge_pass(sm)
        rows = await _rows(sm, "SELECT stable_game_key k, (payload ? 'blk_sent') has_list, "
                               "(payload ? 'rtt') has_rtt, lists_purged_at FROM seat_evidence "
                               "WHERE stable_game_key = ANY(CAST(:k AS varchar[]))", k=[kept, gone])
        return out, rows
    out, rows = live.run(go())
    assert out["lists"] >= 2 and out["unattached"] >= 1, out
    assert [r["k"] for r in rows] == ["ranked_sevpurge_000001"]
    assert rows[0]["has_list"] is False and rows[0]["has_rtt"] is True
    assert rows[0]["lists_purged_at"] is not None


def test_l7_the_compat_route_answers_503_with_the_switch_off_before_any_work(live, signing):
    a = "1000000000000901"

    async def go():
        sm = live.sm
        await _players(sm, a)
        tok = await _session(sm, a)
        route = main.submit_compat_outcome
        malformed = {"seat_steam_id": a, "outcome": "pass", "plugins": ["has space"], "sig": "x"}
        await _set(sm, "seat_evidence_accept", "0")
        try:
            off = [await _post(sm, malformed, tok, route),
                   await _post(sm, {"seat_steam_id": a, "outcome": "not_run", "plugins": [],
                                    "sig": "f" * 64}, tok, route),
                   await _post(sm, malformed, None, route)]
        finally:
            await _set(sm, "seat_evidence_accept", "1")
        on = await _post(sm, malformed, tok, route)
        rows = await _scalar(sm, "SELECT count(*) FROM client_compat_events c JOIN players p "
                                 "ON p.id = c.player_id WHERE p.steam_id = :s", s=a)
        return off, on, rows
    off, on, rows = live.run(go())
    # with the switch off: a malformed body and a bad signature both answer
    # 503 (no validation, no signature work); no session is still 401 first
    assert off == [(503, {"error": "seat_evidence_off"}), (503, {"error": "seat_evidence_off"}),
                   (401, {"detail": "seat_session"})]
    assert on[0] == 422 and rows == 0                             # control: the switch on validates


def test_the_compat_outcome_is_one_row_per_account_per_hour(live, signing):
    async def go():
        sm = live.sm
        await _players(sm, M3_A)
        tok = await _session(sm, M3_A)

        def body(outcome, plugins):
            want = se.compat_canonical(M3_A, outcome, plugins)
            import hashlib as _h
            import hmac as _m
            sig = _m.new(fx.KEY.encode(), want.encode(), _h.sha256).hexdigest()
            return {"seat_steam_id": M3_A, "outcome": outcome, "plugins": plugins, "sig": sig}
        route = main.submit_compat_outcome
        out = [await _post(sm, body("finding", ["a.plugin", "b"]), tok, route),
               await _post(sm, body("not_run", []), tok, route),
               await _post(sm, dict(body("not_run", []), sig="f" * 64), tok, route)]
        rows = await _rows(sm, "SELECT c.outcome, c.other_plugin_count, c.other_plugins FROM "
                               "client_compat_events c JOIN players p ON p.id = c.player_id "
                               "WHERE p.steam_id = :s", s=M3_A)
        return out, rows
    out, rows = live.run(go())
    assert out == [(200, {"status": "recorded"}), (200, {"status": "already_recorded"}),
                   (403, {"detail": "signature"})]
    assert [tuple(r.values()) for r in rows] == [("finding", 2, "a.plugin,b")]


# -- pass 2b: the amended B7, stored and read back -------------------------------

B7_A, B7_B = "1000000000000601", "1000000000000602"
B7_TB = 300000
CLIENT_FIX = os.path.join(HERE, "fixtures", "seat_evidence_client_b7")
CLIENT_KEY = "fixture-key-not-a-secret"        # the client harness's public fixture key


def _b7_pair(window_ms):
    """Seat A raised five window-opening blocks and took one unhonoured hit
    100 ms into each; seat B's copy received each block and ran its reset
    before the hit, and sent the hits with the five readings the case table
    distinguishes (each hit_sent entry is ten elements)."""
    sents = [(50, "same", 1, "c"), (window_ms, "same", 1, "expired"),
             (50, "other", 1, "other_window"), (50, None, 2, "unkeyed_reset"),
             (-1, None, 0, "no_reset")]
    blk_sent, hit_recv, blk_recv, hit_sent, want = [], [], [], [], {}
    for i, (since, key, reset, cls) in enumerate(sents):
        tb = B7_TB + i * 10000
        blk_sent.append([tb, 0, 0, 0])
        hit_recv.append([0, tb + 100, 0, 0, tb + 101, 0, 1, -1])
        blk_recv.append([tb, 0, 0, tb + 10, 1])
        last = [tb, 0, 0] if key == "same" else [tb + 5, 0, 0] if key == "other" else [0, -1, 0]
        hit_sent.append([0, tb + 100, 0, 0, since, 0] + last + [reset])
        want[cls] = 1
    return (dict(blk_sent=blk_sent, hit_recv=hit_recv),
            dict(blk_recv=blk_recv, hit_sent=hit_sent), want)


def test_b7_every_state_is_stored_read_back_evaluated_and_read_by_the_case_table(live, signing, revs):
    window = revs.shadow.ruleset.params["params.case_table"]["window_ms"]
    victim, shooter, want = _b7_pair(window)
    key = "ranked_sevb7_000001"

    async def go():
        sm = live.sm
        ids = await _players(sm, B7_A, B7_B)
        ta, tb = await _session(sm, B7_A), await _session(sm, B7_B)
        await _match(sm, ids, B7_A, B7_B, key + "_r8", minutes_ago=10)
        posted = [await _post(sm, _body(B7_A, B7_B, key, **victim), ta),
                  await _post(sm, _body(B7_B, B7_A, key, rounds=[3, 5], **shooter), tb)]
        rows = await _rows(sm, "SELECT p.steam_id, e.payload FROM seat_evidence e "
                               "JOIN players p ON p.id = e.seat_player_id "
                               "WHERE e.stable_game_key = :k ORDER BY e.id", k=key)
        st = await se.games_pass(sm, revs.shadow)
        async with sm() as db:
            view = await se.admin_view(db, stable_game_key=key, rs=revs.shadow.ruleset)
        return posted, rows, st, view
    posted, rows, st, view = live.run(go())
    assert [p[0] for p in posted] == [200, 200], posted
    stored = {r["steam_id"]: se._jsonv(r["payload"]) for r in rows}
    assert stored[B7_B]["hit_sent"] == shooter["hit_sent"]            # ten elements, read back as sent
    assert sorted(e[9] for e in stored[B7_B]["hit_sent"]) == [0, 1, 1, 1, 2]
    assert not _errors(st)                                              # the worker read them without a rule error
    game = view["games"][0]
    assert game["attached"] is True
    assert [r["record"]["hit_sent"] for r in game["records"]] == [[], shooter["hit_sent"]]
    counts = game["comparison"]["case_table"][0]["counts"]              # seat A as the victim
    assert {k: v for k, v in counts.items() if k in want} == want
    assert counts["unhonoured"] == 5


def test_b7_the_client_envelopes_go_through_the_route_and_all_eight_are_stored_byte_for_byte(live,
                                                                                                monkeypatch):
    """The eight complete client records (the regenerated set at client
    commit be00e3a8) through the route: each is accepted and stored byte for
    byte. At the earlier set seven carried path-1 hit_recv entries and were
    refused as hit_recv.path; that refusal keeps its own negative test in
    test_seat_evidence_b7.py."""
    import hashlib
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", CLIENT_KEY)

    def read(name):
        with open(os.path.join(CLIENT_FIX, name), "rb") as f:
            return f.read()
    cases = read("cases.txt").decode("ascii").split()

    async def go():
        sm = live.sm
        first = json.loads(read(cases[0] + ".envelope.json"))
        seat, other = first["seat_steam_id"], first["other_steam_id"]
        await _players(sm, seat, other)
        tok = await _session(sm, seat)
        out = {}
        for case in cases:
            body = read(case + ".envelope.json")
            code, ans = await _post(sm, body, tok)
            row = (await _rows(sm, "SELECT payload, payload_sha256, payload_bytes FROM seat_evidence "
                                   "WHERE stable_game_key = :k",
                               k=json.loads(body)["stable_game_key"]))
            out[case] = (code, ans, row)
        return out
    out = live.run(go())
    assert len(out) == 8
    for case, (code, ans, row) in out.items():
        mine = read(case + ".record.txt")
        assert (code, ans) == (200, {"status": "recorded", "takes": ["dll_id"]}), (case, code, ans)
        assert len(row) == 1
        assert row[0]["payload_sha256"] == hashlib.sha256(mine).hexdigest(), case
        assert row[0]["payload_bytes"] == len(mine)
        assert se._jsonv(row[0]["payload"]) == json.loads(mine)
        assert all(len(e) == 10 for e in se._jsonv(row[0]["payload"])["hit_sent"])


# -- own_open as the shipped client writes it (lane server-fix-1114, part C) -----

OO_A, OO_B = "1000000000000701", "1000000000000702"


def _own_open_post(live, key, revs=None):
    """Seat A's record carrying an echo entry (kind 3, own_open 203) and a
    jitter entry on its own block (kind 0, own_open -1), seat B's plain one,
    through the route; then the worker's pass over the game when `revs`."""
    import hashlib
    blk = [[5000, 0, 0, -1], [5000, 3, 0, 203]]

    async def go():
        sm = live.sm
        ids = await _players(sm, OO_A, OO_B)
        ta, tb = await _session(sm, OO_A), await _session(sm, OO_B)
        mid = await _match(sm, ids, OO_A, OO_B, key + "_r8", minutes_ago=10)
        mine = _body(OO_A, OO_B, key, blk_sent=blk)
        posted = [await _post(sm, mine, ta),
                  await _post(sm, _body(OO_B, OO_A, key, rounds=[3, 5]), tb)]
        rows = await _rows(sm, "SELECT p.steam_id, e.payload, e.payload_sha256 FROM seat_evidence e "
                               "JOIN players p ON p.id = e.seat_player_id "
                               "WHERE e.stable_game_key = :k ORDER BY e.id", k=key)
        st = await se.games_pass(sm, revs.shadow) if revs is not None else None
        game = await _rows(sm, GAME_SQL, k=key)
        found = await _rows(sm, _findings_sql("dedup_key LIKE :k"), k=key + "|%")
        return {"posted": posted, "rows": rows, "stats": st, "mid": mid, "game": game,
                "findings": found, "blk": blk,
                "sha": hashlib.sha256(mine["record"].encode("ascii")).hexdigest()}
    return live.run(go())


def test_own_open_raw_ms_is_stored_as_sent_and_the_worker_evaluates_it(live, signing, revs):
    out = _own_open_post(live, "ranked_sevoo_000001", revs)
    assert [p[0] for p in out["posted"]] == [200, 200], out["posted"]
    mine = [r for r in out["rows"] if r["steam_id"] == OO_A]
    assert len(mine) == 1 and mine[0]["payload_sha256"] == out["sha"]   # byte for byte as received
    assert se._jsonv(mine[0]["payload"])["blk_sent"] == out["blk"]      # not rewritten, rounded or mapped
    # the worker did the work, read as positive facts: the pass evaluated at
    # least this game, the game attached to its match, it was finalized under
    # the loaded revision, and every finding of it carries that revision
    st, game, found = out["stats"], out["game"], out["findings"]
    assert "off" not in st and st["evaluated"] >= 1 and not _errors(st), st
    assert len(game) == 1 and game[0]["match_id"] == out["mid"], game
    assert game[0]["finalized_at"] is not None, game
    assert game[0]["evaluated_rev"] == revs.shadow.ruleset.rev, game
    assert found and all(r["rules_rev"] == revs.shadow.ruleset.rev for r in found), found


def test_control_the_worker_switched_off_evaluates_nothing(live, signing, revs):
    """Mutant: the worker's switch off. The same post then shows the pass
    answering {"off": 1}, no game row (evaluate_one creates it) and no
    finding: the facts the test above asserts are the ones that move."""
    async def off(value):
        await _set(live.sm, "seat_evidence_worker", value)
    live.run(off("0"))
    try:
        out = _own_open_post(live, "ranked_sevoo_000003", revs)
    finally:
        live.run(off("1"))
    assert [p[0] for p in out["posted"]] == [200, 200], out["posted"]
    assert out["stats"] == {"off": 1}, out["stats"]
    assert out["game"] == [] and out["findings"] == [], out


def test_control_the_two_state_rule_restored_refuses_it_as_own_open(live, signing, monkeypatch):
    """Mutant: the removed rule put back in front of the real check_events.
    The same record is then refused 422 blk_sent.own_open."""
    real = se.check_events

    def two_state(rec):
        for e in rec["blk_sent"]:
            if e[3] not in (0, -200):
                raise se.EvidenceRefused(422, "blk_sent.own_open")
        real(rec)
    monkeypatch.setattr(se, "check_events", two_state)
    out = _own_open_post(live, "ranked_sevoo_000002")
    assert out["posted"][0] == (422, {"detail": "blk_sent.own_open"}), out["posted"]
    assert not [r for r in out["rows"] if r["steam_id"] == OO_A], out["rows"]


# -- last in this module: it drops the lane's tables and puts them back ---------

def test_the_rollback_removes_exactly_what_368_added_and_368_reapplies(live):
    rollback = os.path.join(os.path.dirname(sp.M368), "rollback_368_seat_evidence.sql")

    async def tables(conn):
        return await conn.fetchval(
            "SELECT count(*) FROM pg_tables WHERE schemaname = current_schema() "
            "AND tablename = ANY($1::text[])", sorted(sp.SEV_TABLES))

    async def go():
        conn = live.case.conn
        others = await conn.fetchval("SELECT count(*) FROM pg_tables WHERE schemaname = current_schema()")
        flags = await conn.fetchval("SELECT count(*) FROM flagged_matches")
        # one switch key is treated as pre-existing (not recorded as 368's own
        # seed): the rollback must leave its row in place
        await conn.execute("DELETE FROM seat_evidence_seeded_keys WHERE key = 'seat_evidence_purge'")
        await conn.execute(open(rollback, encoding="utf-8").read())
        kept = await conn.fetch("SELECT key, value FROM runtime_settings WHERE key LIKE 'seat%'")
        await conn.execute(open(rollback, encoding="utf-8").read())      # re-runnable
        await conn.execute("DELETE FROM runtime_settings WHERE key = 'seat_evidence_purge'")
        gone = (await tables(conn),
                await conn.fetchval("SELECT count(*) FROM runtime_settings WHERE key LIKE 'seat%'"),
                await conn.fetchval("SELECT count(*) FROM pg_tables WHERE schemaname = current_schema()"),
                await conn.fetchval("SELECT count(*) FROM flagged_matches"))
        await conn.execute(sp.read_368())
        back = await sp.snapshot(conn)
        return others, flags, gone, back, kept
    others, flags, gone, back, kept = live.run(go())
    assert [tuple(r) for r in kept] == [("seat_evidence_purge", "1")]
    assert gone == (0, 0, others - len(sp.SEV_TABLES), flags)
    assert [r[0] for r in back["seat_evidence_seeded_keys"]] == sorted(se.SWITCHES)
    first = live.snaps[0]

    def seat_keys(snap):
        return [r[:2] for r in snap["runtime_settings"] if r[0].startswith("seat")]
    assert len(seat_keys(back)) == len(se.SWITCHES) == 3
    assert seat_keys(back) == seat_keys(first)
    assert back["constraints"] == first["constraints"] and back["indexes"] == first["indexes"]
