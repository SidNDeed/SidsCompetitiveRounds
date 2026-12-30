"""Card draw evidence against a real PostgreSQL 16: migration 370 applied
twice; the route (session first, switch, envelope, signature, record, both
accounts, first record kept, one conflict marker, the hourly cap) accepting
the client's committed fixtures byte for byte; the census registration; the
card pass with no revision (attach and purge only, no derived row) and under
SYNTHETIC revisions (hand and phase rows, contributions replaced per game and
revision, daily sums unchanged by a second pass, a late second record
reclassifying one seat to paired, an unregistered census read as not run
until it is registered, shadow findings and posting only for an armed rule);
the purge; the admin read.

One case schema per module run, on one event loop; each case uses its own
stable keys and accounts. Every rule value is synthetic (card_revision_kit).
Live cases FAIL rather than skip unless CARD_EVIDENCE_TEST_PG_OPTOUT=1."""

import asyncio
import collections
import copy
import json
import os
import random
import sys
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import card_evidence as ce  # noqa: E402
import card_evidence_pg as cp  # noqa: E402
import card_measures as cm  # noqa: E402
import card_revision_kit as k  # noqa: E402
import main  # noqa: E402
import rule_answer as ra  # noqa: E402
import test_title_ladder_hooks_live as lh  # noqa: E402
from test_flag_unfound_live import trigger  # noqa: E402,F401  (migration 148's trigger, on this file's `live`)


@pytest.fixture(scope="module")
def live():
    cp.require_live_pg()
    loop = asyncio.new_event_loop()
    cmgr = cp.case("card")
    c, sm, snaps = loop.run_until_complete(cmgr.__aenter__())
    try:
        yield types.SimpleNamespace(run=loop.run_until_complete, case=c, sm=sm, snaps=snaps)
    finally:
        loop.run_until_complete(cmgr.__aexit__(None, None, None))
        loop.close()


@pytest.fixture(scope="module")
def revs(tmp_path_factory):
    """Synthetic card revisions in one store: everything in shadow; the same
    rules armed from one day ago; and a second shadow revision (another
    nonce) for re-evaluation under a new revision."""
    tmp = tmp_path_factory.mktemp("card-review")
    store, shadow = k.build_card_revision(tmp, name="shadow")
    since = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _s, armed = k.build_card_revision(tmp, k.card_doc(post=True, post_since=since), name="armed")
    _s, again = k.build_card_revision(tmp, name="again")
    # the armed rules twice, for games of more than one day: what stands before a
    # change of the rule set, and what follows it
    long_since = (datetime.now(timezone.utc) - timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _s, first_armed = k.build_card_revision(tmp, k.card_doc(post=True, post_since=long_since), name="first-armed")
    _s, next_armed = k.build_card_revision(tmp, k.card_doc(post=True, post_since=long_since), name="next-armed")
    # and three times armed with a window check that one game alone does not reach
    several = k.card_doc(post=True, post_since=long_since)
    (wide,) = [r for r in several["rules"] if r["id"] == k.ID_WIN]
    wide["when"] = k.cmp(k.M("b4.rar.games"), "gt", k.V(1.37))
    wides = [k.build_card_revision(tmp, several, name="wide-%d" % n)[1] for n in range(3)]
    # fix pass 1: a flag rule on the conflict marker (M7) and on the report
    # surplus (M8); the dup rule's synthetic value moved past any count, and
    # the dup rule dropped (M5: their quiet cases fire nothing)
    quiet = [k.card_case([("a", "b", k.fixture_record("full_game"))], [])]
    _s, conflict = k.build_card_revision(tmp, k.card_doc(conflict=True), name="conflict")
    _s, picks = k.build_card_revision(tmp, k.card_doc(picks=True), name="picks")
    _s, moved = k.build_card_revision(tmp, k.card_doc(dup_at=7.37), cases=quiet, name="moved")
    _s, dropped = k.build_card_revision(tmp, k.card_doc(drop=(k.ID_DUP,)), cases=quiet, name="dropped")
    # fix pass 2 (M3): a revision with no window, and one whose weight family
    # names only another deal profile (synthetic id)
    _s, nowindow = k.build_card_revision(tmp, k.card_doc(window=False, drop=(k.ID_WIN,)), name="nowindow")
    _s, noprofile = k.build_card_revision(tmp, k.card_doc(weights={"ab" * 32: dict(k.WEIGHTS)}),
                                          name="noprofile")
    # fix pass 3 (M2): every revision shape the loader accepts
    shapes = k.build_shapes(tmp)
    return types.SimpleNamespace(shadow=k.load(store, shadow), armed=k.load(store, armed),
                                 again=k.load(store, again), conflict=k.load(store, conflict),
                                 first_armed=k.load(store, first_armed), next_armed=k.load(store, next_armed),
                                 wide=[k.load(store, rev) for rev in wides],
                                 picks=k.load(store, picks), moved=k.load(store, moved),
                                 dropped=k.load(store, dropped), nowindow=k.load(store, nowindow),
                                 noprofile=k.load(store, noprofile), shapes=shapes)


@pytest.fixture
def signing(monkeypatch):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", k.KEY)


class Req:
    def __init__(self, body, token=None, version="1.41.0"):
        self._b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.headers = {"X-Mod-Version": version}
        if token:
            self.headers["X-Session-Token"] = token
        self.client = None
        self.url = "http://card-evidence.test/"
        self.state = types.SimpleNamespace()

    async def body(self):
        return self._b


async def _players(sm, *steams):
    ids = {}
    async with sm() as db:
        for s in steams:
            ids[s] = (await main.get_or_create_player(db, s, "Card " + s[-3:])).id
        await db.commit()
    return ids


async def _session(sm, steam):
    token = "card-" + uuid.uuid4().hex
    async with sm() as db:
        await db.execute(text(
            "INSERT INTO steam_sessions (steam_id, token_hash, verified, issued_at, expires_at) "
            "VALUES (:s, encode(sha256(convert_to(:t, 'UTF8')), 'hex'), true, now(), "
            "        now() + interval '1 hour')"), {"s": steam, "t": token})
        await db.commit()
    return token


async def _post(sm, body, token):
    async with sm() as db:
        r = await main.submit_card_evidence(Req(body, token), db)
    if isinstance(r, dict):
        return 200, r
    return r.status_code, json.loads(r.body)


async def _scalar(sm, sql, **p):
    async with sm() as db:
        return (await db.execute(text(sql), p)).scalar()


async def _rows(sm, sql, **p):
    async with sm() as db:
        return (await db.execute(text(sql), p)).mappings().all()


async def _exec(sm, sql, **p):
    async with sm() as db:
        await db.execute(text(sql), p)
        await db.commit()


async def _set(sm, key, value):
    await _exec(sm, "INSERT INTO runtime_settings (key, value) VALUES (:k, :v) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", k=key, v=value)


async def _match(sm, ids, a, b, room, *, minutes_ago=10, sc=None):
    async with sm() as db:
        series = None
        if sc is not None:
            series = (await lh._insert(db, "ranked_series", {"player1_id": ids[a], "player2_id": ids[b]}))["id"]
            await db.execute(text("UPDATE ranked_series SET rules = CAST(:r AS jsonb) WHERE id = :i"),
                             {"r": json.dumps({"ff": True, "sc": sc == "on"}), "i": series})
        vals = {"player1_id": ids[a], "player2_id": ids[b], "photon_room_id": room, "is_ranked": True,
                "p1_rounds_won": 5, "p2_rounds_won": 3, "winner_id": ids[a], "reported_by": ids[a]}
        if series is not None:
            vals["series_id"] = series
        row = await lh._insert(db, "matches", vals)
        await db.execute(text(
            "UPDATE matches SET ended_at = now() - make_interval(mins => CAST(:m AS int)), "
            "  created_at = now() - make_interval(mins => CAST(:m AS int)) WHERE id = :i"),
            {"m": minutes_ago, "i": row["id"]})
        await db.commit()
    return row["id"]


async def _store(sm, ids, seat, other, stable, rec, rounds=5):
    env = ce.parse_envelope(k.envelope(rec, seat=seat, other=other, stable=stable, rounds=rounds))
    parsed = ce.parse_record(env)
    async with sm() as db:
        return await ce.store_record(db, env, parsed, ids[seat], ids[other], "1.41.0")


async def _register(sm, census_dump):
    async with sm() as db:
        return await ce.register_census(db, census_dump)


def _errors(stats):
    return {kk for kk in stats if kk.startswith("error")} | ({"rule_errors"} if stats.get("rule_errors") else set())


DERIVED = ("card_hand_outside", "card_phase_outside", "card_contrib", "card_player_daily")


async def _derived(sm, key=None):
    out = {}
    for t in DERIVED:
        if key is None or t == "card_player_daily":
            out[t] = await _scalar(sm, "SELECT count(*) FROM %s" % t)
        else:
            out[t] = await _scalar(sm, "SELECT count(*) FROM %s WHERE stable_game_key = :k" % t, k=key)
    return out


def _findings(where):
    return ("SELECT scope, dedup_key, rule_id, rules_rev, details, flag_id FROM seat_evidence_findings "
            "WHERE " + where + " ORDER BY dedup_key, rule_id")


GAME = "SELECT match_id, series_sc, finalized_at, evaluated_rev, derive_fault FROM card_games WHERE stable_game_key = :k"


# -- the migration --------------------------------------------------------------------

def test_migration_370_applies_twice_with_an_identical_result(live):
    first, again = live.snaps
    assert first == again
    assert {r[0]: r[1] for r in first["runtime_settings"]} == {kk: "1" for kk in ce.SWITCHES}
    assert [r[0] for r in first["card_evidence_seeded_keys"]] == sorted(ce.SWITCHES)
    assert all(first[t] == [] for t in cp.CARD_TABLES if t != "card_evidence_seeded_keys")
    names = {r[0] for r in first["constraints"]}
    assert {"card_evidence_one_per_seat", "card_contrib_pk", "card_player_daily_pk"} <= names
    cols = {r[0]: r for r in first["findings_columns"]}
    assert cols["domain"][2] == "'seat'::character varying" and cols["domain"][3] == "NO"
    assert {"seat_evidence_findings_domain", "seat_evidence_findings_once"} <= {
        r[0] for r in first["findings_constraints"]}
    assert "ux_seat_evidence_findings_domain" in {r[0] for r in first["findings_indexes"]}


# -- the route ------------------------------------------------------------------------

def test_the_route_accepts_the_client_fixtures_byte_for_byte(live, monkeypatch):
    monkeypatch.setattr(main, "MATCH_HMAC_SECRET", k.FIXTURE_KEY)

    async def go():
        sm = live.sm
        await _players(sm, k.FIX_SEAT, k.FIX_OTHER)
        tok = await _session(sm, k.FIX_SEAT)
        out = []
        for name in k.cases():
            body = k.fixture(name, "envelope.json")                    # the committed bytes
            out.append(await _post(sm, body, tok))
            await _exec(sm, "DELETE FROM card_evidence WHERE stable_game_key = :k",
                        k=json.loads(body)["stable_game_key"])
        return out
    out = live.run(go())
    assert out == [(200, {"status": "recorded"})] * len(k.cases()), out


def test_the_session_is_first_then_the_switch_then_the_envelope_and_signature(live, signing):
    async def go():
        sm = live.sm
        a, b, c = "1000000000000711", "1000000000000712", "1000000000000713"
        await _players(sm, a, b)
        rec = k.fixture_record("full_game")
        body = k.envelope(rec, seat=a, other=b, stable="ranked_cardr1_000001")
        out = [await _post(sm, body, None)]
        out.append(await _post(sm, body, await _session(sm, b)))         # another seat's session
        tok = await _session(sm, a)
        await _set(sm, "card_evidence_accept", "0")
        try:
            out.append(await _post(sm, body, tok))
        finally:
            await _set(sm, "card_evidence_accept", "1")
        bad = dict(body, sig="0" * 64)
        out.append(await _post(sm, bad, tok))
        cut = copy.deepcopy(rec)
        del cut["hd"]                                                    # a record missing a key
        out.append(await _post(sm, k.envelope(cut, seat=a, other=b, stable="ranked_cardr1_000001"), tok))
        out.append(await _post(sm, k.envelope(rec, seat=a, other=c, stable="ranked_cardr1_000002"), tok))
        rows = await _scalar(sm, "SELECT count(*) FROM card_evidence WHERE stable_game_key LIKE 'ranked_cardr1%'")
        return out, rows
    out, rows = live.run(go())
    assert [o[0] for o in out] == [401, 401, 503, 403, 422, 409], out
    assert out[2][1] == {"error": "card_evidence_off"} and out[3][1] == {"detail": "signature"}
    assert out[5][1] == {"status": "not_ready"} and rows == 0


def test_the_first_record_is_kept_and_a_different_one_marks_once(live, signing):
    async def go():
        sm = live.sm
        a, b = "1000000000000721", "1000000000000722"
        await _players(sm, a, b)
        tok = await _session(sm, a)
        key = "ranked_cardr2_000001"
        rec = k.fixture_record("full_game")
        other = k.dup_record()
        first = k.envelope(rec, seat=a, other=b, stable=key)
        out = [await _post(sm, first, tok), await _post(sm, first, tok),
               await _post(sm, k.envelope(other, seat=a, other=b, stable=key), tok)]
        m1 = await _rows(sm, "SELECT conflict_at, conflict_kind FROM card_evidence WHERE stable_game_key = :k", k=key)
        await asyncio.sleep(0.05)
        out.append(await _post(sm, k.envelope(rec, seat=a, other=b, stable=key, rounds=6), tok))
        m2 = await _rows(sm, "SELECT conflict_at, conflict_kind, payload_sha256, deal_profile, pool_state "
                             "FROM card_evidence WHERE stable_game_key = :k", k=key)
        return out, m1, m2, rec
    out, m1, m2, rec = live.run(go())
    assert [o[0] for o in out] == [200, 200, 409, 409], out
    assert out[0][1] == {"status": "recorded"} and out[1][1] == {"status": "already_recorded"}
    assert out[2][1] == {"status": "conflict"}
    assert len(m2) == 1 and m2[0]["conflict_kind"] == "payload" and m2[0]["conflict_at"] == m1[0]["conflict_at"]
    assert m2[0]["deal_profile"] == cm.deal_profile(rec) and m2[0]["pool_state"] == "ok"


def test_the_hourly_cap_refuses_past_the_cap(live, signing, monkeypatch):
    monkeypatch.setitem(cm.CARD_WIRE, "hourly_cap", 2)

    async def go():
        sm = live.sm
        a, b = "1000000000000731", "1000000000000732"
        await _players(sm, a, b)
        tok = await _session(sm, a)
        rec = k.fixture_record("full_game")
        return [await _post(sm, k.envelope(rec, seat=a, other=b, stable="ranked_cardr3_00000%d" % i), tok)
                for i in range(3)]
    out = live.run(go())
    assert [o[0] for o in out] == [200, 200, 429], out


# -- the census registration ---------------------------------------------------------

def test_the_census_route_registers_a_whole_dump_and_refuses_a_mismatch(live, monkeypatch):
    async def no_admin_check(*_a, **_k):
        return None
    monkeypatch.setattr(main, "_require_admin", no_admin_check)
    dump = k.census_dump(k.census_cards(7))

    async def call(body, digest):
        async with live.sm() as db:
            r = await main.admin_register_card_census(Req(body), "1", "sig", digest, db)
        return (200, r) if isinstance(r, dict) else (r.status_code, json.loads(r.body))

    async def go():
        out = [await call(dump, dump["digest"]), await call(dump, dump["digest"]),
               await call(dump, "0" * 64)]
        bad = dict(dump, card_count=6)
        out.append(await call(bad, bad["digest"]))
        n = await _scalar(live.sm, "SELECT count(*) FROM card_pool_registry WHERE digest = :d", d=dump["digest"])
        return out, n
    out, n = live.run(go())
    assert out[0] == (200, {"status": "registered", "digest": dump["digest"], "card_count": 7, "slot_count": 5})
    assert out[1][1]["status"] == "already_registered"
    assert out[2] == (422, {"detail": "digest"}) and out[3] == (422, {"detail": "card_count"})
    assert n == 1


# -- the card pass ------------------------------------------------------------------

def _pair(census_dump=None, sc_rule=None):
    c = cm.census_from_dump(census_dump) if census_dump else k.fixture_census("full_game")
    rec = k.on_census(k.fixture_record("full_game"), c)
    if sc_rule is not None:
        rec["sc"] = [sc_rule, 0]
    return rec, k.mirror(rec), c


def test_m9_with_no_revision_the_pass_attaches_and_derives_nothing(live):
    async def go():
        sm = live.sm
        a, b = "1000000000000741", "1000000000000742"
        ids = await _players(sm, a, b)
        key = "ranked_cardm9_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, k.dup_record())
        await _store(sm, ids, b, a, key, rb)
        mid = await _match(sm, ids, a, b, key + "_r5")
        before = await _scalar(sm, "SELECT count(*) FROM seat_evidence_findings WHERE domain = 'card'")
        s = await ce.games_pass(sm, None)
        g = await _rows(sm, GAME, k=key)
        d = await _derived(sm, key)
        after = await _scalar(sm, "SELECT count(*) FROM seat_evidence_findings WHERE domain = 'card'")
        return s, g, d, mid, before, after
    s, g, d, mid, before, after = live.run(go())
    assert not _errors(s) and s["evaluated"] == 0 and "fault" not in s
    assert set(s) <= {"evaluated", "fired", "rule_errors", "attached", "waiting", "parked"}, s
    assert s["parked"] == 0
    assert g[0]["match_id"] == mid and g[0]["evaluated_rev"] is None and g[0]["finalized_at"] is None
    assert g[0]["derive_fault"] is None
    assert d == {"card_hand_outside": 0, "card_phase_outside": 0, "card_contrib": 0, "card_player_daily": 0}
    assert before == after


def test_a_revision_derives_rows_writes_shadow_findings_and_a_second_pass_changes_nothing(live, revs):
    async def go():
        sm = live.sm
        a, b = "1000000000000751", "1000000000000752"
        ids = await _players(sm, a, b)
        key = "ranked_cardd1_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        dup = k.on_census(k.dup_record(), c)
        await _store(sm, ids, a, b, key, dup)
        await _store(sm, ids, b, a, key, rb)
        mid = await _match(sm, ids, a, b, key + "_r5", sc="off")
        s1 = await ce.games_pass(sm, revs.shadow)
        g1 = await _rows(sm, GAME, k=key)
        hand = await _rows(sm, "SELECT measures, dealer_player_id, phase FROM card_hand_outside WHERE stable_game_key = :k", k=key)
        contrib = await _rows(sm, "SELECT source, coverage, hands, slots, rules_rev FROM card_contrib "
                                  "WHERE stable_game_key = :k ORDER BY source, subject_player_id", k=key)
        daily1 = await _rows(sm, "SELECT * FROM card_player_daily WHERE subject_player_id IN (:a, :b) "
                                 "ORDER BY subject_player_id, source", a=ids[a], b=ids[b])
        f1 = await _rows(sm, _findings("domain = 'card' AND (dedup_key LIKE :k OR dedup_key LIKE :w)"),
                         k=ce.game_key(key, "%", "%"), w=ce.window_key(ids[a], "%", "%", "%", "%"))
        s2 = await ce.games_pass(sm, revs.shadow)
        daily2 = await _rows(sm, "SELECT * FROM card_player_daily WHERE subject_player_id IN (:a, :b) "
                                 "ORDER BY subject_player_id, source", a=ids[a], b=ids[b])
        await _exec(sm, "UPDATE card_games SET signature = 'stale', finalized_at = NULL "
                        "WHERE stable_game_key = :k", k=key)
        s3 = await ce.games_pass(sm, revs.shadow)                     # re-derived, same inputs
        daily3 = await _rows(sm, "SELECT * FROM card_player_daily WHERE subject_player_id IN (:a, :b) "
                                 "ORDER BY subject_player_id, source", a=ids[a], b=ids[b])
        flags = await _scalar(sm, "SELECT count(*) FROM flagged_matches WHERE match_id = :m", m=mid)
        return s1, s2, s3, g1, hand, contrib, daily1, daily2, daily3, f1, flags, mid, ids
    s1, s2, s3, g1, hand, contrib, daily1, daily2, daily3, f1, flags, mid, ids = live.run(go())
    # other cases' games share the schema: the counts are of this pass, the rows of this game
    assert not _errors(s1) and s1["evaluated"] >= 1 and s2["evaluated"] == 0 and s3["evaluated"] == 1
    assert not _errors(s2) and not _errors(s3)
    assert g1[0]["evaluated_rev"] == revs.shadow.ruleset.rev and g1[0]["finalized_at"] is not None
    assert g1[0]["series_sc"] == "off" and g1[0]["derive_fault"] is None
    measures = [json.loads(h["measures"]) if isinstance(h["measures"], str) else h["measures"] for h in hand]
    assert any(m.get("b4.hand.dup") == 1 for m in measures)
    assert {(x["source"], x["coverage"]) for x in contrib} == {("self", "paired"), ("meas", "paired")}
    assert all(x["rules_rev"] == revs.shadow.ruleset.rev for x in contrib)
    strip = lambda rows: [{kk: v for kk, v in r.items() if kk != "updated_at"} for r in rows]  # noqa: E731
    assert daily1 and strip(daily1) == strip(daily2) == strip(daily3)      # no double count
    rules = sorted((f["scope"], f["rule_id"]) for f in f1)
    assert ("game", k.ID_DUP) in rules and ("sitting", k.ID_WIN) in rules
    assert all(f["flag_id"] is None and f["rules_rev"] == revs.shadow.ruleset.rev for f in f1)
    assert flags == 0                                                       # shadow posts nothing


def test_a_late_second_record_reclassifies_one_to_paired(live, revs):
    async def go():
        sm = live.sm
        a, b = "1000000000000761", "1000000000000762"
        ids = await _players(sm, a, b)
        key = "ranked_cardl1_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, ra)
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        await ce.games_pass(sm, revs.shadow)
        one = await _rows(sm, "SELECT DISTINCT coverage FROM card_contrib WHERE stable_game_key = :k", k=key)
        d_one = await _scalar(sm, "SELECT count(*) FROM card_player_daily WHERE subject_player_id = :a "
                                  "AND coverage = 'one'", a=ids[a])
        win = _findings("domain = 'card' AND scope = 'sitting' AND dedup_key LIKE :w")
        w_one = await _rows(sm, win, w=ce.window_key(ids[a], "%", "one", "%", "%"))
        await _store(sm, ids, b, a, key, rb)
        await ce.games_pass(sm, revs.shadow)
        two = await _rows(sm, "SELECT DISTINCT coverage FROM card_contrib WHERE stable_game_key = :k", k=key)
        d_after = await _scalar(sm, "SELECT count(*) FROM card_player_daily WHERE subject_player_id = :a "
                                    "AND coverage = 'one'", a=ids[a])
        w_one_after = await _rows(sm, win, w=ce.window_key(ids[a], "%", "one", "%", "%"))
        w_paired = await _rows(sm, win, w=ce.window_key(ids[a], "%", "paired", "%", "%"))
        g = await _rows(sm, GAME, k=key)
        return one, d_one, two, d_after, g, w_one, w_one_after, w_paired
    one, d_one, two, d_after, g, w_one, w_one_after, w_paired = live.run(go())
    assert [r["coverage"] for r in one] == ["one"] and d_one > 0
    assert [r["coverage"] for r in two] == ["paired"] and d_after == 0
    assert g[0]["finalized_at"] is not None
    # M3: the retired one-sided window was evaluated again and its shadow
    # finding removed; the paired window holds the finding now (control)
    assert [f["rule_id"] for f in w_one] and {f["rule_id"] for f in w_one} == {k.ID_WIN}
    assert w_one_after == [] and {f["rule_id"] for f in w_paired} == {k.ID_WIN}


def test_an_unregistered_census_reads_not_run_until_it_is_registered(live, revs):
    async def go():
        sm = live.sm
        a, b = "1000000000000771", "1000000000000772"
        ids = await _players(sm, a, b)
        key = "ranked_cardu1_000001"
        c = k.fixture_census("full_game", cats={6: ["X"]}, black={2: ["X"]})   # phase 3 held refusal
        rec = k.on_census(k.fixture_record("full_game"), c)
        await _store(sm, ids, a, b, key, rec)
        await _store(sm, ids, b, a, key, k.mirror(rec))
        await _match(sm, ids, a, b, key + "_r5")
        await ce.games_pass(sm, revs.shadow)
        f1 = await _rows(sm, _findings("domain = 'card' AND dedup_key LIKE :k"), k=ce.game_key(key, "%", "%"))
        await _register(sm, k.census_dump(c.cards))
        s = await ce.games_pass(sm, revs.shadow)
        f2 = await _rows(sm, _findings("domain = 'card' AND dedup_key LIKE :k"), k=ce.game_key(key, "%", "%"))
        return f1, s, f2
    f1, s, f2 = live.run(go())
    assert k.ID_HELD not in [f["rule_id"] for f in f1]
    assert s["evaluated"] >= 1 and k.ID_HELD in [f["rule_id"] for f in f2]


def test_a_new_revision_re_derives_under_its_own_id_and_an_armed_rule_posts(live, revs):
    async def go():
        sm = live.sm
        a, b = "1000000000000781", "1000000000000782"
        ids = await _players(sm, a, b)
        key = "ranked_carda1_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, k.on_census(k.dup_record(), c))
        await _store(sm, ids, b, a, key, rb)
        mid = await _match(sm, ids, a, b, key + "_r5", sc="off")
        await ce.games_pass(sm, revs.shadow)
        await ce.games_pass(sm, revs.again)
        revs_seen = await _rows(sm, "SELECT DISTINCT rules_rev FROM card_contrib WHERE stable_game_key = :k "
                                    "ORDER BY 1", k=key)
        await ce.games_pass(sm, revs.armed)
        flags = await _rows(sm, "SELECT flag_reason, auto_invalidated, flag_details FROM flagged_matches "
                                "WHERE match_id = :m", m=mid)
        g = await _rows(sm, GAME, k=key)
        return revs_seen, flags, g
    revs_seen, flags, g = live.run(go())
    # fix pass 2 (M3): re-derived under its own id, and nothing the earlier
    # revision derived from the game outlives that
    assert [r["rules_rev"] for r in revs_seen] == [revs.again.ruleset.rev]
    assert flags and all(f["flag_reason"] == "review" and f["auto_invalidated"] is False for f in flags)
    details = [f["flag_details"] if isinstance(f["flag_details"], dict) else json.loads(f["flag_details"])
               for f in flags]
    assert k.ID_DUP in {d["rule_id"] for d in details}
    assert g[0]["evaluated_rev"] == revs.armed.ruleset.rev


def test_the_worker_switch_idles_the_pass(live, revs):
    async def go():
        await _set(live.sm, "card_evidence_worker", "0")
        try:
            return await ce.games_pass(live.sm, revs.shadow)
        finally:
            await _set(live.sm, "card_evidence_worker", "1")
    assert live.run(go()) == {"off": 1}


def test_the_purge_drops_lists_unattached_records_and_old_derived_rows(live, revs):
    async def go():
        sm = live.sm
        a, b = "1000000000000791", "1000000000000792"
        ids = await _players(sm, a, b)
        key, lone = "ranked_cardp1_000001", "ranked_cardp1_000002"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, ra)
        await _store(sm, ids, a, b, lone, ra)
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        await ce.games_pass(sm, revs.shadow)
        await _exec(sm, "UPDATE card_evidence SET received_at = now() - interval '200 days' "
                        "WHERE stable_game_key IN (:k, :l)", k=key, l=lone)
        await _exec(sm, "UPDATE card_contrib SET utc_day = utc_day - 500 WHERE stable_game_key = :k", k=key)
        out = await ce.purge_pass(sm)
        rows = await _rows(sm, "SELECT stable_game_key, payload, lists_purged_at FROM card_evidence "
                               "WHERE stable_game_key IN (:k, :l)", k=key, l=lone)
        left = await _scalar(sm, "SELECT count(*) FROM card_contrib WHERE stable_game_key = :k", k=key)
        return out, rows, left
    out, rows, left = live.run(go())
    assert [r["stable_game_key"] for r in rows] == ["ranked_cardp1_000001"]   # the unattached one is gone
    payload = rows[0]["payload"] if isinstance(rows[0]["payload"], dict) else json.loads(rows[0]["payload"])
    assert rows[0]["lists_purged_at"] is not None and not set(ce.LIST_KEYS) & set(payload)
    assert out["unattached"] >= 1 and out["derived"] >= 1 and left == 0


def test_the_admin_read_shows_records_measures_rows_and_unregistered_days(live, revs):
    async def go():
        sm = live.sm
        a, b = "1000000000000801", "1000000000000802"
        ids = await _players(sm, a, b)
        key = "ranked_cardv1_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, k.on_census(k.dup_record(), c))
        await _store(sm, ids, b, a, key, rb)
        never = k.fixture_census("full_game", names={0: "NeverRegistered"})   # another digest
        await _store(sm, ids, a, b, "ranked_cardv1_000002", k.on_census(k.fixture_record("full_game"), never))
        mid = await _match(sm, ids, a, b, key + "_r5")
        await ce.games_pass(sm, revs.shadow)
        async with sm() as db:
            v = await ce.admin_view(db, match_id=str(mid), rs=revs.shadow.ruleset)
        return v
    v = live.run(go())
    assert v["review_rules"] == revs.shadow.ruleset.rev and len(v["games"]) == 1
    g = v["games"][0]
    assert len(g["records"]) == 2 and all(r["pool_registered"] for r in g["records"])
    assert g["measures"]["game"]["b4.game.paired"] == 1
    assert any(h["measures"].get("b4.hand.dup") == 1 for h in g["hand_rows"])
    assert any(f["rule_id"] == k.ID_DUP for f in g["findings"])
    assert v["unregistered_by_day"] and v["unregistered_by_day"][-1]["records"] >= 1
    assert g["measures"]["not_run_because"] and all(x["not_whole"] == [] for x in g["measures"]["not_run_because"])
    json.dumps(v)                                                     # serialisable as the route answers it


def test_a_match_read_of_the_cards_holds_its_pair_however_many_the_key_has(live, revs, monkeypatch):
    """Two pairs under one key, and a limit of two records: the read by match
    holds the match's pair, though the other pair's records came first; the read
    by key holds the first two records and says that there are more."""
    a, b, c, d = "1000000000000981", "1000000000000982", "1000000000000983", "1000000000000984"
    key = "ranked_cardmany_000001"

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b, c, d)
        ra, rb, census = _pair()
        await _register(sm, k.census_dump(census.cards))
        for x, y in ((c, d), (a, b)):
            await _store(sm, ids, x, y, key, ra)
            await _store(sm, ids, y, x, key, rb)
        mid = await _match(sm, ids, a, b, key + "_r5")
        await ce.games_pass(sm, revs.shadow)
        out = []
        for most in (2, 4):
            monkeypatch.setitem(ce.CARD_LIMITS, "admin_rows", most)
            async with sm() as db:
                out.append((await ce.admin_view(db, match_id=str(mid), rs=revs.shadow.ruleset),
                            await ce.admin_view(db, stable_game_key=key, rs=revs.shadow.ruleset)))
        return out
    seen = [[[(sorted(r["seat_steam_id"] for r in g["records"]), g.get("records_cut")) for g in v["games"]]
             for v in both] for both in live.run(go())]
    ours, others = ([a, b], None), ([c, d], None)
    assert seen[0] == [[ours], [([c, d], True)]]
    assert seen[1] == [[ours], [others, ours]]                       # control: room for all four


# == fix pass 1 ======================================================================

async def _game_findings(sm, key):
    return await _rows(sm, _findings("domain = 'card' AND scope = 'game' AND dedup_key LIKE :k"),
                       k=ce.game_key(key, "%", "%"))


def test_m5_a_finding_a_newer_revision_no_longer_produces_is_removed_whatever_stamped_it(live, revs):
    async def go():
        sm = live.sm
        a, b = "1000000000000811", "1000000000000812"
        ids = await _players(sm, a, b)
        key = "ranked_cardf5_000001"
        _ra, _rb, c = _pair()
        dup = k.on_census(k.dup_record(), c)
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, dup)
        await _store(sm, ids, b, a, key, k.mirror(dup))
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        out = {}
        for name in ("shadow", "moved", "shadow", "dropped"):
            await ce.games_pass(sm, getattr(revs, name))
            out.setdefault(name, []).append(
                sorted((f["rule_id"], f["rules_rev"]) for f in await _game_findings(sm, key)))
        return out
    out = live.run(go())
    shadow, moved, dropped = revs.shadow.ruleset.rev, revs.moved.ruleset.rev, revs.dropped.ruleset.rev
    assert len({shadow, moved, dropped}) == 3
    for seen in out["shadow"]:
        assert (k.ID_DUP, shadow) in seen                                      # control: the rule fires
    for name, rev in (("moved", moved), ("dropped", dropped)):
        seen = out[name][0]
        # its deciding value moved / the rule removed: the row the earlier
        # revision stamped is gone, and nothing stamped by another revision stays
        assert k.ID_DUP not in {r for r, _v in seen} and all(v == rev for _r, v in seen), (name, seen)


@pytest.mark.parametrize("rule", [k.ID_DUP, k.ID_WIN], ids=["game", "window"])
@pytest.mark.parametrize("later", ["shadow", "armed"], ids=["same-rules", "other-rules"])
def test_a_card_rule_that_raises_keeps_its_earlier_finding(live, revs, monkeypatch, later, rule):
    """Of the game, and of the windows its day lies in."""
    n = 2 * (2 * ["shadow", "armed"].index(later) + [k.ID_DUP, k.ID_WIN].index(rule))
    a, b = "10000000000009%02d" % (71 + n), "10000000000009%02d" % (72 + n)
    key = "ranked_cardre%d_000001" % n
    first, rs = revs.shadow.ruleset, getattr(revs, later).ruleset

    async def go():
        sm = live.sm
        ids = await _players(sm, a, b)
        _ra, _rb, c = _pair()
        dup = k.on_census(k.dup_record(), c)
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, dup)
        await _store(sm, ids, b, a, key, k.mirror(dup))
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        lo, hi = ce.se._norm_pair(ids[a], ids[b])

        async def visit(db, rules):
            return await ce.evaluate_card_game(db, key, lo, hi, rules)
        like = ((ce.game_key(key, "%", "%"),) if rule == k.ID_DUP else
                tuple(ce.window_key(ids[s], "%", "%", "%", "%") for s in (a, b)))
        return await ra.walk(sm, monkeypatch, visit, first, rs, rule, key,
                             reopen="UPDATE card_games SET signature = 'stale', finalized_at = NULL ", like=like)
    ra.check(live.run(go()), first, rs)


def test_m6_card_cleanup_never_touches_a_seat_domain_row(live, revs):
    async def go():
        sm = live.sm
        a, b = "1000000000000821", "1000000000000822"
        ids = await _players(sm, a, b)
        key = "ranked_cardf6_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, ra)
        await _store(sm, ids, b, a, key, rb)
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        lo, hi = sorted([str(ids[a]), str(ids[b])])
        seat_rows = [("game", "%s|%s|%s" % (key, lo, hi)),                 # the seat lane's key of this game
                     ("game", "card|%s|%s|%s" % (key, lo, hi)),            # the old card form, as a seat key
                     ("game", ce.game_key(key, lo, hi))]                   # the card key itself, seat domain
        for scope, dk in seat_rows:
            await _exec(sm, "INSERT INTO seat_evidence_findings (scope, dedup_key, rule_id, rules_rev) "
                            "VALUES (:s, :k, 'r0000fff1', 'seat')", s=scope, k=dk)
        await _exec(sm, "INSERT INTO seat_evidence_findings (domain, scope, dedup_key, rule_id, rules_rev) "
                        "VALUES ('card', 'game', :k, 'r0000fff2', 'old')", k=ce.game_key(key, lo, hi))
        await ce.games_pass(sm, revs.shadow)
        left = await _rows(sm, "SELECT domain, dedup_key, rule_id FROM seat_evidence_findings "
                               "WHERE rule_id IN ('r0000fff1', 'r0000fff2') AND dedup_key LIKE :p ORDER BY 2, 1",
                           p="%" + key + "%")
        return left, seat_rows
    left, seat_rows = live.run(go())
    assert sorted((r["domain"], r["dedup_key"]) for r in left) == sorted(("seat", dk) for _s, dk in seat_rows)
    # control: the card row the evaluation did not produce was removed in the same pass


def test_m7_a_conflict_first_recorded_after_the_game_was_final_wakes_it(live, revs):
    async def go():
        sm = live.sm
        a, b = "1000000000000831", "1000000000000832"
        ids = await _players(sm, a, b)
        key = "ranked_cardf7_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, ra)
        await _store(sm, ids, b, a, key, rb)
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        await ce.games_pass(sm, revs.conflict)
        sel = "SELECT finalized_at, processed_at, signature FROM card_games WHERE stable_game_key = :k"
        g1 = (await _rows(sm, sel, k=key))[0]
        await ce.games_pass(sm, revs.conflict)                         # control: nothing new, not visited
        g2 = (await _rows(sm, sel, k=key))[0]
        f_before = await _game_findings(sm, key)
        try:
            await _store(sm, ids, a, b, key, k.on_census(k.dup_record(), c))
            status = 200
        except ce.EvidenceRefused as r:
            status = r.status
        await ce.games_pass(sm, revs.conflict)
        g3 = (await _rows(sm, sel, k=key))[0]
        f_after = await _game_findings(sm, key)
        return g1, g2, g3, status, f_before, f_after
    g1, g2, g3, status, f_before, f_after = live.run(go())
    assert g1["finalized_at"] is not None and g2["processed_at"] == g1["processed_at"]
    assert status == 409
    assert g3["processed_at"] > g1["processed_at"] and g3["signature"] != g1["signature"]
    assert k.ID_CONFLICT not in {f["rule_id"] for f in f_before}
    assert k.ID_CONFLICT in {f["rule_id"] for f in f_after}


async def _picks_rows(sm, mid, player, names):
    for i, name in enumerate(names):
        await _exec(sm, "INSERT INTO match_cards (id, match_id, player_id, card_name, pick_order, round_number) "
                        "VALUES (gen_random_uuid(), :m, :p, :n, :o, :o)", m=mid, p=player, n=name, o=i + 1)


def test_m8_the_report_projection_reads_match_cards_and_writes_no_match_data(live, revs):
    rec = k.default_record()
    names = {x[0]: x[1] for x in rec["cards"]}
    mine = [names[e[6][e[9]]] for e in rec["hd"] if e[2] == 0 and e[9] >= 0]
    theirs = [names[e[6][e[9]]] for e in rec["hd"] if e[2] == 1 and e[9] >= 0]

    async def game(tag, a, b, report_a):
        sm = live.sm
        ids = await _players(sm, a, b)
        key = "ranked_cardf8_%s" % tag
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, ra)
        await _store(sm, ids, b, a, key, rb)
        mid = await _match(sm, ids, a, b, key + "_r5", sc="off")
        await _picks_rows(sm, mid, ids[a], report_a)
        await _picks_rows(sm, mid, ids[b], theirs)
        snap = "SELECT player_id, card_name, pick_order, round_number FROM match_cards WHERE match_id = :m ORDER BY 1, 3"
        before = await _rows(sm, snap, m=mid)
        await ce.games_pass(sm, revs.picks)
        after = await _rows(sm, snap, m=mid)
        async with sm() as db:
            v = await ce.admin_view(db, match_id=str(mid), rs=revs.picks.ruleset)
        rows = {r["b4.rec.index"]: r for r in v["games"][0]["measures"]["records"]}
        return [dict(x) for x in before], [dict(x) for x in after], await _game_findings(sm, key), rows

    async def go():
        return (await game("000001", "1000000000000841", "1000000000000842", mine + ["NotInTheRecord"]),
                await game("000002", "1000000000000843", "1000000000000844", mine))
    (b1, a1, f1, rows1), (b2, a2, f2, rows2) = live.run(go())
    assert b1 == a1 and b2 == a2                                         # match data unchanged
    assert k.ID_PICKS in {f["rule_id"] for f in f1}                      # the report lists a pick the record lacks
    assert k.ID_PICKS not in {f["rule_id"] for f in f2}                  # control: the report agrees
    assert all(rows2[i]["b4.report.picks.self.rep"] == 0 for i in rows2)
    assert any(rows1[i]["b4.report.picks.self.rep"] == 1 for i in rows1)


def test_m7_a_conflict_whose_transaction_began_before_the_evaluation_still_wakes_the_game(live, revs):
    """The conflicting submission's transaction begins, an evaluation then runs
    and finalizes the game without seeing it, and only then is the conflict
    written and committed (the order a wait on the evaluation's FOR SHARE lock
    produces). Its marker must still be later than that evaluation."""
    async def go():
        sm = live.sm
        a, b = "1000000000000851", "1000000000000852"
        ids = await _players(sm, a, b)
        key = "ranked_cardf9_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, ra)
        await _store(sm, ids, b, a, key, rb)
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        env = ce.parse_envelope(k.envelope(k.on_census(k.dup_record(), c), seat=a, other=b, stable=key, rounds=5))
        parsed = ce.parse_record(env)
        sel = "SELECT finalized_at, processed_at FROM card_games WHERE stable_game_key = :k"
        async with sm() as db:
            began = (await db.execute(text("SELECT now()"))).scalar()   # the conflict's transaction begins
            await ce.games_pass(sm, revs.conflict)                         # an evaluation that cannot see it
            g1 = (await _rows(sm, sel, k=key))[0]
            try:
                await ce.store_record(db, env, parsed, ids[a], ids[b], "1.41.0")
                status = 200
            except ce.EvidenceRefused as r:
                status = r.status
        marker = await _scalar(sm, "SELECT max(conflict_at) FROM card_evidence WHERE stable_game_key = :k", k=key)
        await ce.games_pass(sm, revs.conflict)
        g2 = (await _rows(sm, sel, k=key))[0]
        return began, g1, status, marker, g2, await _game_findings(sm, key)
    began, g1, status, marker, g2, found = live.run(go())
    assert status == 409 and g1["finalized_at"] is not None
    assert began < g1["processed_at"]                     # control: the conflict's transaction began first
    assert marker > g1["processed_at"]
    assert g2["processed_at"] > g1["processed_at"] and k.ID_CONFLICT in {f["rule_id"] for f in found}


def test_m6_each_purge_keeps_to_its_own_domain(live):
    """The seat purge removes only seat findings; the card purge removes only
    card findings (on the card lane's derived retention); neither removes a
    posted finding or a recent one."""
    age = ce.CARD_LIMITS["derived_retention_days"] + ce.se.FINDING_RETENTION_DAYS   # past both
    tag = "ranked_cardpd_000001|lo|hi"
    ins = ("INSERT INTO seat_evidence_findings (domain, scope, dedup_key, rule_id, rules_rev, flag_id, changed_at) "
           "VALUES (:dom, 'game', :k, :r, 'old', CAST(:f AS uuid), now() - make_interval(days => CAST(:age AS int)))")
    left = "SELECT rule_id FROM seat_evidence_findings WHERE dedup_key IN (:s, :c) ORDER BY rule_id"

    async def go():
        sm = live.sm
        seat_key, card_key = tag, "card " + tag
        for dom, kk, rid, flag, days in (("seat", seat_key, "r0000ff01", None, age),
                                         ("card", card_key, "r0000ff02", None, age),
                                         ("card", card_key, "r0000ff03", None, 0),
                                         ("card", card_key, "r0000ff04", str(uuid.uuid4()), age)):
            await _exec(sm, ins, dom=dom, k=kk, r=rid, f=flag, age=days)
        await ce.se.purge_pass(sm)
        after_seat = [r["rule_id"] for r in await _rows(sm, left, s=seat_key, c=card_key)]
        await _exec(sm, ins, dom="seat", k=seat_key, r="r0000ff05", f=None, age=age)
        await ce.purge_pass(sm)
        after_card = [r["rule_id"] for r in await _rows(sm, left, s=seat_key, c=card_key)]
        return after_seat, after_card
    after_seat, after_card = live.run(go())
    assert "r0000ff01" not in after_seat                  # control: the seat purge ran on its own row
    assert after_seat == ["r0000ff02", "r0000ff03", "r0000ff04"]
    assert "r0000ff02" not in after_card                  # control: the card purge ran on its own row
    assert after_card == ["r0000ff03", "r0000ff04", "r0000ff05"]


# == fix pass 2 ======================================================================
#
# The oracle: what a from-scratch evaluation under one revision holds for some
# games and some dealers. Windows are summed straight from card_contrib (never
# the daily rows the incremental path maintains), one per endpoint a game of
# the class was played on; game findings come from a fresh view of each game.
# The stored unposted card findings of those games and dealers must equal it
# wherever incremental maintenance is asserted.

_CONTRIB_SUMS = ("hands", "slots", "notrun_hands") + tuple(
    part + "_" + name for part in ("obs", "exp", "var") for name in cm.RARITIES)


def _details(v):
    return v if isinstance(v, dict) else json.loads(v)


def _dealer_prefix(dealer):
    return "card win %s|" % dealer


async def _stored(sm, games, dealers):
    rows = await _rows(sm, "SELECT scope, dedup_key, rule_id, details FROM seat_evidence_findings "
                           "WHERE domain = 'card' AND flag_id IS NULL")
    keys = {ce.game_key(kk, lo, hi) for kk, lo, hi in games}
    out = {}
    for r in rows:
        if ((r["scope"] == "game" and r["dedup_key"] in keys)
                or (r["scope"] == "sitting" and any(r["dedup_key"].startswith(_dealer_prefix(d))
                                                    for d in dealers))):
            out[(r["scope"], r["dedup_key"], r["rule_id"])] = _details(r["details"])
    return out


async def _from_scratch(sm, state, games, dealers):
    rs = state.ruleset
    want = {}

    def put(scope, key, rule, items, whom):
        det = want.setdefault((scope, key, rule), {"items": [], "subject_is_lo": []})
        det["items"].extend(items)
        det["subject_is_lo"].extend(whom)
    win = rs.params.get(cm.WINDOW)
    windows = []
    if win:
        w = int(win[cm.WINDOW_KEY])
        rows = await _rows(sm, "SELECT subject_player_id::text AS s, source, coverage, deal_profile AS p, "
                               "utc_day AS d, stable_game_key, pair_lo, pair_hi, " + ", ".join(_CONTRIB_SUMS)
                           + " FROM card_contrib WHERE rules_rev = :rev "
                             "AND subject_player_id::text = ANY(CAST(:ds AS text[]))",
                           rev=rs.rev, ds=[str(d) for d in dealers])
        classes = {}
        for r in rows:
            classes.setdefault((r["s"], r["source"], r["coverage"], r["p"]), []).append(r)
        for cls in sorted(classes):
            for e in sorted({r["d"] for r in classes[cls]}):
                inside = [r for r in classes[cls] if e - timedelta(days=w) < r["d"] <= e]
                agg = {"games": len({(r["stable_game_key"], r["pair_lo"], r["pair_hi"]) for r in inside}),
                       "source": cls[1], "coverage": cls[2]}
                for c in ("hands", "slots", "notrun_hands"):
                    agg[c] = sum(int(r[c]) for r in inside)
                for part in ("obs", "exp", "var"):
                    agg[part] = [sum(int(r[part + "_" + n]) for r in inside) for n in cm.RARITIES]
                windows.append(((cls, e), agg))
    found, _notes, _f, errors = rs.evaluate_card(cm.card_subjects({}, [cm.window_row(a) for _k, a in windows]))
    assert not errors
    for rule, items in found:
        for kk, item in items:
            (s, src, cov, p), e = windows[kk[1]][0]
            put("sitting", ce.window_key(s, src, cov, p, e), rule.id, [item], [None])
    async with sm() as db:
        for key, lo, hi in games:
            rows = (await db.execute(text(
                "SELECT id, seat_player_id, other_player_id, attach_key, payload, pool_digest, conflict_at, "
                "       received_at FROM card_evidence WHERE stable_game_key = :k "
                "  AND LEAST(seat_player_id, other_player_id) = :lo "
                "  AND GREATEST(seat_player_id, other_player_id) = :hi ORDER BY id"),
                {"k": key, "lo": lo, "hi": hi})).mappings().all()
            match = (await db.execute(ce._MATCH, {"keys": sorted({r["attach_key"] for r in rows}),
                                                  "lo": lo, "hi": hi, "lag": ce.se.READY_LAG_S})).mappings().first()
            if match is None:
                continue
            named, _other = ce.se.attached_records(rows, match)
            records = ce._records(named)
            if not records or any(not ce._has_lists(r["rec"]) for r in records):
                continue
            registry = await ce._registry(db, {r["pool_digest"] for r in rows if r["pool_digest"]})
            report = await ce._report(db, match["id"])
            view = cm.card_view(records, registry, match["sc"], rs.params.get(cm.WEIGHTS), report)
            found, notes, _f, errors = rs.evaluate_card(cm.card_subjects(view, []))
            assert not errors
            for rule, items in found:
                its = [dict(it, notes=[ln for _r, ln in notes]) if notes else it for _k, it in items]
                # the two rules on a hand are about whose hand it is where it is the recorder's own and nobody
                # else sent any of it; no other rule here names a player
                whom = [None] * len(items)
                if rule.id in (k.ID_DUP, k.ID_HELD):
                    hands = [view["hands"][kk[1]] for kk, _it in items]
                    whom = [str(m["dealer"]) == str(lo) if m["w"] == 0 and row["b4.hand.ds0"] == 0 else None
                            for row, m in hands]
                put("game", ce.game_key(key, lo, hi), rule.id, its, whom)
                want[("game", ce.game_key(key, lo, hi), rule.id)][ce.se.JUDGED_WITH] = [r["id"] for r in named]
    return {kk: json.loads(ce.se._dumps(ce.se.bounded_details(v))) for kk, v in want.items()}


async def _pair_of(sm, key):
    r = (await _rows(sm, "SELECT LEAST(seat_player_id, other_player_id) AS lo, "
                         "GREATEST(seat_player_id, other_player_id) AS hi FROM card_evidence "
                         "WHERE stable_game_key = :k LIMIT 1", k=key))[0]
    return key, r["lo"], r["hi"]


_SEQ = iter(range(900, 1000))


def _steams():
    n = next(_SEQ)
    return "1000000000000%03d" % n, "1000000000001%03d" % n


async def _late_pairing(sm, revs, offset, tag):
    """G1 one-sided on day D, G2 one-sided on D + offset, both evaluated; then
    G1's second record, and another pass. Returns the dealers' and games'
    stored findings before and after the pairing, the oracle after it, and
    the key of the one-sided window ending on G2's day."""
    a, b = _steams()
    ids = await _players(sm, a, b)
    ra, rb, c = _pair()
    await _register(sm, k.census_dump(c.cards))
    g1, g2 = "ranked_cardw%s_000001" % tag, "ranked_cardw%s_000002" % tag
    await _store(sm, ids, a, b, g1, ra)
    m1 = await _match(sm, ids, a, b, g1 + "_r5", minutes_ago=10 + offset * 1440, sc="off")
    await _store(sm, ids, a, b, g2, ra)
    m2 = await _match(sm, ids, a, b, g2 + "_r5", minutes_ago=10, sc="off")
    await ce.games_pass(sm, revs.shadow)
    games = [await _pair_of(sm, g1), await _pair_of(sm, g2)]
    dealers = [ids[a], ids[b]]
    before = await _stored(sm, games, dealers)
    await _store(sm, ids, b, a, g1, rb)
    await ce.games_pass(sm, revs.shadow)
    after = await _stored(sm, games, dealers)
    want = await _from_scratch(sm, revs.shadow, games, dealers)
    day2 = await _scalar(sm, "SELECT (ended_at AT TIME ZONE 'UTC')::date FROM matches WHERE id = :m", m=m2)
    day1 = await _scalar(sm, "SELECT (ended_at AT TIME ZONE 'UTC')::date FROM matches WHERE id = :m", m=m1)
    one = {kk for kk in before if kk[0] == "sitting" and "|one|" in kk[1] and kk[1].endswith(str(day2))}
    return before, after, want, one, (day2 - day1).days


def test_m2_a_late_pairing_refreshes_every_window_its_day_lies_in(live, revs):
    """The two-day witness: G1 one-sided on D, G2 one-sided on D + 1, then
    G1's late pairing. The one-sided window ending on D + 1 summed G1 and
    must be evaluated again."""
    before, after, want, one, gap = live.run(_late_pairing(live.sm, revs, 1, "a"))
    assert gap == 1 and one                                     # control: the window ending on D + 1 existed
    assert after == want
    assert all(before[kk] != after.get(kk) for kk in one)       # control: and it changed


def test_m2_the_late_pairing_property_over_day_offsets_matches_a_from_scratch_evaluation(live, revs):
    """Generated: offsets within the window (1, a random one, w - 1) and just
    outside it (w, w + 1). Within, the later window changes; outside, it
    cannot; everywhere the stored findings equal the from-scratch oracle."""
    w = k.WINDOW["window_days"]
    seed = int.from_bytes(os.urandom(4), "big")
    rnd = random.Random(seed)
    offsets = [1, rnd.randint(2, w - 2), w - 1, w, w + 1]
    compared = changed = 0
    for i, off in enumerate(offsets):
        before, after, want, one, gap = live.run(_late_pairing(live.sm, revs, off, "p%d" % i))
        assert gap == off and one, (seed, off)
        assert after == want, (seed, off)
        moved = any(before[kk] != after.get(kk) for kk in one)
        assert moved == (off < w), (seed, off)
        compared += len(want)
        changed += moved
    print("m2 property: seed %d offsets %s windows-and-games compared %d later windows changed %d"
          % (seed, offsets, compared, changed))
    assert changed == 3


async def _two_revisions(sm, first, second, tag, purge=False):
    a, b = _steams()
    ids = await _players(sm, a, b)
    key = "ranked_cardr%s_000001" % tag
    _ra, _rb, c = _pair()
    dup = k.on_census(k.dup_record(), c)
    await _register(sm, k.census_dump(c.cards))
    await _store(sm, ids, a, b, key, dup)
    await _store(sm, ids, b, a, key, k.mirror(dup))
    await _match(sm, ids, a, b, key + "_r5", sc="off")
    await ce.games_pass(sm, first)
    games, dealers = [await _pair_of(sm, key)], [ids[a], ids[b]]
    before = await _stored(sm, games, dealers)
    if purge:
        await _exec(sm, "UPDATE card_evidence SET received_at = now() - interval '200 days' "
                        "WHERE stable_game_key = :k", k=key)
        await ce.purge_pass(sm)
        assert await _scalar(sm, "SELECT count(*) FROM card_evidence WHERE stable_game_key = :k "
                                 "AND lists_purged_at IS NULL", k=key) == 0
    await ce.games_pass(sm, second)
    after = await _stored(sm, games, dealers)
    want = await _from_scratch(sm, second, games, dealers)
    stamped = await _rows(sm, "SELECT DISTINCT rules_rev FROM seat_evidence_findings WHERE domain = 'card' "
                              "AND flag_id IS NULL AND (dedup_key = :g OR dedup_key LIKE :w1 OR dedup_key LIKE :w2)",
                          g=ce.game_key(*games[0]), w1=_dealer_prefix(ids[a]) + "%", w2=_dealer_prefix(ids[b]) + "%")
    contrib = await _rows(sm, "SELECT DISTINCT rules_rev FROM card_contrib WHERE stable_game_key = :k", k=key)
    sel = "SELECT processed_at, evaluated_rev FROM card_games WHERE stable_game_key = :k"
    g1 = (await _rows(sm, sel, k=key))[0]
    await ce.games_pass(sm, second)                       # nothing left to do: not visited again
    g2 = (await _rows(sm, sel, k=key))[0]
    return (before, after, want, {r["rules_rev"] for r in stamped}, {r["rules_rev"] for r in contrib},
            (g1["processed_at"], g1["evaluated_rev"], g2["processed_at"]))


@pytest.mark.parametrize("second,purge", [("nowindow", False), ("noprofile", False), ("again", True)],
                         ids=["no-window", "no-profile-family", "lists-purged"])
def test_m3_what_another_revision_wrote_is_retired_when_the_current_one_produces_nothing_there(
        live, revs, second, purge):
    """R1 writes window (and game) findings; R2 has no window, or no weight
    set for the game's exact profile, or the game's lists are purged before
    R2 visits it. Afterwards the stored unposted findings of the game and its
    dealers equal a fresh evaluation under R2, and none another revision
    stamped remains. A game whose lists are purged is not judged: it keeps the
    revision that judged it last, and one visit is enough."""
    tag = {"nowindow": "nw", "noprofile": "np", "again": "pg"}[second]
    before, after, want, stamped, contrib, (p1, ev, p2) = live.run(
        _two_revisions(live.sm, revs.shadow, getattr(revs, second), tag, purge=purge))
    r1, r2 = revs.shadow.ruleset.rev, getattr(revs, second).ruleset.rev
    assert any(kk[0] == "sitting" for kk in before) and any(kk[0] == "game" for kk in before)  # control
    assert after == want
    assert stamped <= {r2} and r1 not in contrib
    assert ev == (r1 if purge else r2) and p2 == p1


def test_a_purged_games_own_finding_goes_while_a_window_rule_raises(live, revs, monkeypatch):
    """Two games of one pair, judged under the first rule set. The lists of one
    are purged; the other is judged under the second rule set, so that windows
    stand there. The purged game is visited while the window rule raises: what
    the first rule set wrote of the game goes, every window's finding stays the
    row it was, and the next pass has nothing to do for the game."""
    first, second = revs.shadow.ruleset, revs.again.ruleset

    async def go():
        sm, games = live.sm, []
        a, b = _steams()
        ids = await _players(sm, a, b)
        _ra, _rb, c = _pair()
        dup = k.on_census(k.dup_record(), c)
        await _register(sm, k.census_dump(c.cards))
        for key in ("ranked_cardpw_000001", "ranked_cardpw_000002"):
            await _store(sm, ids, a, b, key, dup)
            await _store(sm, ids, b, a, key, k.mirror(dup))
            await _match(sm, ids, a, b, key + "_r5", sc="off")
            games.append(await _pair_of(sm, key))

        async def visit(game, rules):
            async with sm() as db:
                st = await ce.evaluate_card_game(db, *game, rules)
                await db.commit()
            return st

        async def stored():
            rows = await _rows(sm, "SELECT scope, id, dedup_key, rule_id, rules_rev, computed_at, "
                                   "       CAST(details AS text) AS details FROM seat_evidence_findings "
                                   "WHERE domain = 'card' AND (dedup_key = :g OR dedup_key LIKE :p OR "
                                   "      dedup_key LIKE :q) ORDER BY id", g=ce.game_key(*games[0]),
                               p=_dealer_prefix(ids[a]) + "%", q=_dealer_prefix(ids[b]) + "%")
            return [[dict(r) for r in rows if r["scope"] == scope] for scope in ("game", "sitting")]
        for game in games:
            await visit(game, first)
        await _exec(sm, "UPDATE card_evidence SET received_at = now() - interval '200 days' "
                        "WHERE stable_game_key = :k", k=games[0][0])
        await ce.purge_pass(sm)
        await visit(games[1], second)
        before, waits = await stored(), games[0][0] in await _candidates(sm, revs.again)
        try:
            ra.answer(monkeypatch, second, k.ID_WIN, "raises")
            st = await visit(games[0], second)
        finally:
            ra.answer(monkeypatch, second, k.ID_WIN, "real")
        return before, waits, st, await stored(), games[0][0] in await _candidates(sm, revs.again)
    (game, windows), waits, st, (game_after, windows_after), waits_after = live.run(go())
    assert game and {r["rules_rev"] for r in game} == {first.rev} and waits       # control: it was there, and waited
    assert windows and {r["rules_rev"] for r in windows} == {second.rev}
    assert st[0] == "final" and st[2] >= 1, st                                    # control: the window rule raised
    assert game_after == []
    assert windows_after == windows
    assert waits_after is False


async def _flagged(sm, ids, rule_id):
    """The flagged card findings of one rule about these players, with the marks."""
    return await _rows(sm, "SELECT f.scope, f.dedup_key, f.rules_rev, f.unfound_rev, f.unfound_at, f.computed_at, "
                           "       f.flag_id, g.reviewed_at FROM seat_evidence_findings f "
                           "  JOIN flagged_matches g ON g.id = f.flag_id JOIN matches m ON m.id = f.match_id "
                           " WHERE f.domain = 'card' AND f.rule_id = :r AND m.player1_id = ANY(CAST(:p AS uuid[])) "
                           " ORDER BY f.dedup_key", r=rule_id, p=[str(i) for i in ids.values()])


def test_a_flagged_card_finding_says_what_a_later_rule_set_finds(live, revs):
    """Armed: the game's repeated slot and the dealers' windows raise flags.
    Under a rule set whose dup check no longer fires on this game, the game's
    finding is marked with that rule set; armed again, it is cleared. Under a
    rule set with no weights for the game's profile no window is produced, and
    a window is never answered for: its mark holds the time alone."""
    async def go():
        sm = live.sm
        a, b = _steams()
        ids = await _players(sm, a, b)
        key = "ranked_cardun_000001"
        _ra, _rb, c = _pair()
        dup = k.on_census(k.dup_record(), c)
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, dup)
        await _store(sm, ids, b, a, key, k.mirror(dup))
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        _key, lo, hi = await _pair_of(sm, key)
        out = {}
        for name in ("armed", "moved", "armed", "noprofile"):
            async with sm() as db:                        # this game alone: no other test's game is flagged
                st = await ce.evaluate_card_game(db, key, lo, hi, getattr(revs, name).ruleset)
                await db.commit()
            assert st[2] == 0 and st[3] is True, (name, st)
            out.setdefault(name, []).append((await _flagged(sm, ids, k.ID_DUP), await _flagged(sm, ids, k.ID_WIN)))
        # the key of a window is `card win `, nine letters, then the player's id
        windows = await _rows(sm, "SELECT p.steam_id, g.flag_details FROM seat_evidence_findings f "
                                  "JOIN flagged_matches g ON g.id = f.flag_id JOIN players p "
                                  "  ON CAST(p.id AS text) = split_part(substr(f.dedup_key, 10), '|', 1) "
                                  "WHERE f.domain = 'card' AND f.rule_id = :r AND p.steam_id IN (:a, :b)",
                              r=k.ID_WIN, a=a, b=b)
        return out, windows
    out, windows = live.run(go())
    assert windows                                       # a window's flag says whose hands, and names nobody
    for w in windows:
        said = _details(w["flag_details"])
        assert said["about_steam_ids"] == [None] * len(said["items"])
        assert said["line"].startswith("(the hands of player %s were counted) " % w["steam_id"])
    armed, moved = revs.armed.ruleset.rev, revs.moved.ruleset.rev
    (dup0, win0), (dup2, win2) = out["armed"]
    (dup1, _win1), (_dup3, win3) = out["moved"][0], out["noprofile"][0]
    assert len(dup0) == 1 and win0                                               # control: both raised flags
    assert (dup0[0]["rules_rev"], dup0[0]["unfound_rev"], dup0[0]["unfound_at"]) == (armed, None, None)
    assert (dup1[0]["rules_rev"], dup1[0]["unfound_rev"]) == (armed, moved)       # judged again, not found
    assert dup1[0]["unfound_at"] > dup1[0]["computed_at"]
    assert (dup1[0]["flag_id"], dup1[0]["reviewed_at"]) == (dup0[0]["flag_id"], None)   # the flag stands
    assert (dup2[0]["unfound_rev"], dup2[0]["unfound_at"]) == (None, None)       # found again: cleared
    assert [r["unfound_at"] for r in win2] == [None] * len(win0)
    assert len(win3) == len(win0) and all(r["unfound_at"] is not None for r in win3)
    assert [r["unfound_rev"] for r in win3] == [None] * len(win3)


def test_a_held_card_finding_ends_the_visit_in_its_own_time_and_the_game_is_judged_later(live, revs, monkeypatch):
    """Another session holds the row of a game's flagged finding, which the
    later rule set no longer finds. The visit ends after the judging's own lock
    limit with nothing of it stored; the failure is the database's, so the game
    waits (retry_at) and nothing counts toward the park. Once the row is free
    the next visit judges it."""
    monkeypatch.setattr(ce.se, "JUDGING_LOCK_MS", 300)
    key = "ranked_cardhr_000001"
    monkeypatch.setattr(ce, "_CANDIDATES", text(         # this game alone, whether it waits or not
        "SELECT stable_game_key, pair_lo, pair_hi, seen_inputs FROM card_games WHERE stable_game_key = '%s' "
        "AND CAST(:rev AS varchar) IS NOT NULL AND CAST(:cap AS int) > 0 AND CAST(:reprobe AS int) > 0 "
        "AND CAST(:fk AS text[]) IS NOT NULL AND CAST(:ft AS timestamptz[]) IS NOT NULL "
        "LIMIT CAST(:lim AS int)" % key))

    async def go():
        sm = live.sm
        a, b = "1000000000000881", "1000000000000882"
        ids = await _players(sm, a, b)
        _ra, _rb, c = _pair()
        dup = k.on_census(k.dup_record(), c)
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, dup)
        await _store(sm, ids, b, a, key, k.mirror(dup))
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        _key, lo, hi = await _pair_of(sm, key)
        async with sm() as db:
            st = await ce.evaluate_card_game(db, key, lo, hi, revs.armed.ruleset)
            await db.commit()
        assert st[2] == 0 and st[3] is True, st

        async def now():
            (found,) = await _flagged(sm, ids, k.ID_DUP)
            return dict(found), dict((await _rows(sm, WROW, k=key))[0])
        out = [await now()]
        async with sm() as holder:
            assert (await holder.execute(text(
                "SELECT 1 FROM seat_evidence_findings WHERE flag_id = :f FOR UPDATE"),
                {"f": out[0][0]["flag_id"]})).scalar() == 1
            try:
                held = await asyncio.wait_for(ce.games_pass(sm, revs.moved), 20)
            except asyncio.TimeoutError:
                held = "waits"
            finally:
                await holder.rollback()
        out.append(await now())
        free = await ce.games_pass(sm, revs.moved)
        return out + [await now()], held, free
    ((f0, _g0), (f1, g1), (f2, g2)), held, free = live.run(go())
    armed, moved = revs.armed.ruleset.rev, revs.moved.ruleset.rev
    assert held != "waits", "a held finding is waited for without an end"
    assert (held["evaluated"], held.get("operational"), held.get("deterministic")) == (0, 1, None), held
    assert f1 == f0 and f0["unfound_at"] is None and g1["evaluated_rev"] == armed    # nothing of the visit is stored
    assert (g1["op_attempts"], g1["fault_attempts"], g1["parked_at"]) == (1, 0, None) and g1["retry_at"] is not None
    assert free["evaluated"] == 1 and not _errors(free), free
    assert (f2["rules_rev"], f2["unfound_rev"], f2["flag_id"]) == (armed, moved, f0["flag_id"])
    assert (g2["evaluated_rev"], g2["op_attempts"], g2["retry_at"], g2["derive_fault"]) == (moved, 0, None, None)


def test_the_record_of_a_failed_card_visit_ends_in_its_own_time_and_the_next_game_is_visited(live, revs, monkeypatch):
    """The visits of two games fail, and another session holds the first one's
    game row. Its failure cannot be recorded: counted, and the second game's is.
    Once the row is free the first one's is recorded too."""
    monkeypatch.setattr(ce.se, "JUDGING_LOCK_MS", 300)
    keys = ("ranked_cardrec_000001", "ranked_cardrec_000002")
    monkeypatch.setattr(ce, "_CANDIDATES", text(         # these two games, the held one first
        "SELECT stable_game_key, pair_lo, pair_hi, seen_inputs FROM card_games WHERE stable_game_key IN ('%s', '%s') "
        "AND CAST(:rev AS varchar) IS NOT NULL AND CAST(:cap AS int) > 0 AND CAST(:reprobe AS int) > 0 "
        "AND CAST(:fk AS text[]) IS NOT NULL AND CAST(:ft AS timestamptz[]) IS NOT NULL "
        "ORDER BY stable_game_key LIMIT CAST(:lim AS int)" % keys))

    def fails(_key):
        raise ConnectionError("made up")
    monkeypatch.setattr(ce, "_VISIT_HOOK", fails)

    async def go():
        sm = live.sm
        ids = await _players(sm, "1000000000000893", "1000000000000894")
        lo, hi = sorted(ids.values())
        for key in keys:
            await _exec(sm, "INSERT INTO card_games (stable_game_key, pair_lo, pair_hi) VALUES (:k, :lo, :hi)",
                        k=key, lo=lo, hi=hi)

        async def tries():
            return [(await _rows(sm, WROW, k=key))[0]["op_attempts"] for key in keys]
        async with sm() as holder:
            assert (await holder.execute(text(
                "SELECT 1 FROM card_games WHERE stable_game_key = :k FOR UPDATE"), {"k": keys[0]})).scalar() == 1
            try:
                held = await asyncio.wait_for(ce.games_pass(sm, revs.shadow), 20)
            except asyncio.TimeoutError:
                held = "waits"
            finally:
                await holder.rollback()
        during = await tries()
        free = await ce.games_pass(sm, revs.shadow)
        return held, during, free, await tries()
    held, during, free, after = live.run(go())
    assert held != "waits", "a held game row is waited for without an end"
    assert (held["operational"], held.get("fault_unrecorded"), during) == (2, 1, [0, 1]), held
    assert free["operational"] == 2 and not free.get("fault_unrecorded"), free
    assert after == [1, 2]


@pytest.mark.parametrize("n,record,unnamed,known", ((0, "own", 3, False), (1, "other", 2, True), (2, "own", 2, False),
                                                    (3, "own", None, True)), ids=(
    "an unnamed slot in their own other hand", "one in the other player's own record",
    "one in the other player's hand as they recorded it", "every slot named"))
def test_a_flagged_card_finding_the_check_cannot_test_whole_has_no_answer(live, revs, n, record, unnamed, known):
    """The dup check finds nothing on the hands it can read under the later
    rule set. The finding is about the player of the first hand, whose own
    record alone shows the repeated slot. With a slot of their other hand not
    named there is no answer about them, and the mark names no rule set. A slot
    of the other player's own record changes nothing about them; one in the
    other player's hand as THEY recorded it names nobody, so it may be about
    them. The last case is the control."""
    async def go():
        sm = live.sm
        a, b = _steams()
        ids = await _players(sm, a, b)
        key = "ranked_cardna_00000%d" % n
        _ra, _rb, c = _pair()
        dup, theirs = k.on_census(k.dup_record(), c), k.mirror(k.on_census(k.fixture_record("full_game"), c))
        assert [e[2] for e in dup["hd"]] == [0, 1, 1, 0]                  # control: whose hands they are
        assert {e[11] for e in dup["hd"] + theirs["hd"]} == {1}           # and nobody else sent any of them
        if unnamed is not None:
            (dup if record == "own" else theirs)["hd"][unnamed][6][4] = -1
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, dup)
        await _store(sm, ids, b, a, key, theirs)
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        _key, lo, hi = await _pair_of(sm, key)
        out = []
        for name in ("armed", "moved"):
            async with sm() as db:
                st = await ce.evaluate_card_game(db, key, lo, hi, getattr(revs, name).ruleset)
                await db.commit()
            assert st[2] == 0 and st[3] is True, (name, st)
            out.append(await _flagged(sm, ids, k.ID_DUP))
        return out
    (first,), (later,) = live.run(go())
    assert first["unfound_at"] is None and first["flag_id"] is not None          # control: the first hand raised it
    assert later["unfound_rev"] == (revs.moved.ruleset.rev if known else None)
    assert later["unfound_at"] > later["computed_at"] == first["computed_at"]


@pytest.mark.parametrize("n,known,seen_by_both,later_set", (
    (0, False, False, "armed"), (1, True, False, "armed"), (2, False, True, "again"), (3, False, True, "armed"),
    (4, False, False, "again")), ids=(
    "no answer about the first player", "an answer", "an item that names nobody, another rule set",
    "an item that names nobody, the same rule set", "no answer, another rule set"))
def test_a_card_finding_about_one_player_keeps_the_other_ones_item(live, revs, n, known, seen_by_both, later_set):
    """The first player's hand repeats a slot in their own record; at the next
    judging the second player's does in theirs. The first player's item stays
    where a slot of their other hand is not named, and goes where the check
    answered for them. It stays only under the rule set it was written under,
    also where the first player's record shows the second one's repeated slot
    too, so that this item names nobody."""
    def record(c, slots, unnamed=False):
        rec = k.on_census(k.fixture_record("full_game"), c)
        for j, sl in slots.items():
            rec["hd"][j][6] = list(sl)
        if unnamed:
            rec["hd"][3][6][4] = -1
        return rec

    async def go():
        sm, out = live.sm, []
        a, b = _steams()
        ids = await _players(sm, a, b)
        key = "ranked_cardkp_00000%d" % n
        _ra, _rb, c = _pair()
        theirs = {1: (5, 6, 7, 5, 9)}
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, record(c, {0: (0, 1, 2, 3, 0)}))
        await _store(sm, ids, b, a, key, k.mirror(record(c, {})))
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        _key, lo, hi = await _pair_of(sm, key)
        later = ((a, record(c, theirs if seen_by_both else {}, not known)), (b, k.mirror(record(c, theirs))))
        for name, recs in (("armed", None), (later_set, later)):
            if recs:                                        # one rule set judges a game again only where its inputs moved
                await _exec(sm, "UPDATE card_games SET signature = NULL WHERE stable_game_key = :k", k=key)
            for s, rec in recs or ():
                await _exec(sm, "UPDATE card_evidence SET payload = CAST(:p AS jsonb) "
                                "WHERE stable_game_key = :k AND seat_player_id = :s", p=json.dumps(rec), k=key, s=ids[s])
            async with sm() as db:
                st = await ce.evaluate_card_game(db, key, lo, hi, getattr(revs, name).ruleset)
                await db.commit()
            assert st[2] == 0 and st[3] is True, (name, st)
            (f,) = await _rows(sm, "SELECT details FROM seat_evidence_findings WHERE domain = 'card' "
                                   "AND scope = 'game' AND dedup_key = :k AND rule_id = :r",
                               k=ce.game_key(key, lo, hi), r=k.ID_DUP)
            out.append(_details(f["details"]))
        return out, str(ids[a]) == str(lo)
    (one, two), side = live.run(go())
    kept, new = not known and later_set == "armed", 1 + seen_by_both
    assert one["subject_is_lo"] == [side]
    assert set(two["subject_is_lo"][:new]) == ({None, not side} if seen_by_both else {not side})
    assert two["subject_is_lo"][new:] == ([side] if kept else [])
    assert two["items"][new:] == (one["items"] if kept else []) and ("notes" in two) is kept


@pytest.mark.parametrize("failed", (False, True), ids=("every check answered", "the window check failed"))
def test_a_card_answer_about_one_of_two_players_stands_for_that_one(live, revs, monkeypatch, failed):
    """One rule set. Each player's own record shows a slot repeated in their own hand. Then neither does, and a slot
    of the second player's other hand is not named: the check answers for the first one alone, and the mark holds
    that. Then the second one's hand repeats a slot again while one of the first one's is not named: the finding
    names the second player alone, and no line says that an item was kept. Where another check failed in the
    judging between (`failed`), it says nothing of either player, and the first one's item is kept."""
    def record(c, slots, unnamed=None):
        rec = k.on_census(k.fixture_record("full_game"), c)
        for j, sl in slots.items():
            rec["hd"][j][6] = list(sl)
        if unnamed is not None:
            rec["hd"][unnamed][6][4] = -1
        return rec

    async def go():
        sm, out = live.sm, []
        a, b = _steams()
        ids = await _players(sm, a, b)
        key, rules = "ranked_cardbo_00000%d" % failed, revs.armed.ruleset
        _ra, _rb, c = _pair()
        mine, theirs = {0: (0, 1, 2, 3, 0)}, {1: (5, 6, 7, 5, 9)}
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, record(c, mine))
        await _store(sm, ids, b, a, key, k.mirror(record(c, theirs)))
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        _key, lo, hi = await _pair_of(sm, key)
        for recs in (None, (record(c, {}), k.mirror(record(c, {}, 2))),
                     (record(c, {}, 3), k.mirror(record(c, theirs)))):
            if recs:                                # one rule set judges a game again only where its inputs moved
                await _exec(sm, "UPDATE card_games SET signature = NULL WHERE stable_game_key = :k", k=key)
            for s, rec in zip((a, b), recs or ()):
                await _exec(sm, "UPDATE card_evidence SET payload = CAST(:p AS jsonb) "
                                "WHERE stable_game_key = :k AND seat_player_id = :s",
                            p=json.dumps(rec), k=key, s=ids[s])
            fails = failed and len(out) == 1
            ra.answer(monkeypatch, rules, k.ID_WIN, "raises" if fails else "real")
            try:
                async with sm() as db:
                    st = await ce.evaluate_card_game(db, key, lo, hi, rules)
                    await db.commit()
            finally:
                ra.answer(monkeypatch, rules, k.ID_WIN, "real")
            assert (st[2] > 0) is fails and st[3] is True, st
            (f,) = await _rows(sm, "SELECT details, unfound_rev, flag_id FROM seat_evidence_findings "
                                   "WHERE domain = 'card' AND scope = 'game' AND dedup_key = :k AND rule_id = :r",
                               k=ce.game_key(key, lo, hi), r=k.ID_DUP)
            assert f["flag_id"] is not None                 # control: only a flagged finding has a mark
            out.append((_details(f["details"]), f["unfound_rev"]))
        return out, str(ids[a]) == str(lo)
    ((d1, m1), (d2, m2), (d3, m3)), side = live.run(go())
    assert set(d1["subject_is_lo"]) == {True, False} and d2 == d1               # control: both were found
    assert (m1, m2, m3) == (None, None if failed else ce.se.UNFOUND_SIDE[side], None)
    assert d3["subject_is_lo"] == [not side] + [side] * failed and ("notes" in d3) is ("kept" in d3) is failed


def test_m3_the_oracle_differs_from_a_stale_store(live, revs):
    """Control on the oracle itself: before R2 visits, the store holds what
    R1 wrote, which the R2 oracle does not."""
    async def go():
        a, b = _steams()
        sm = live.sm
        ids = await _players(sm, a, b)
        key = "ranked_cardro_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, ra)
        await _store(sm, ids, b, a, key, rb)
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        await ce.games_pass(sm, revs.shadow)
        games, dealers = [await _pair_of(sm, key)], [ids[a], ids[b]]
        return (await _stored(sm, games, dealers), await _from_scratch(sm, revs.shadow, games, dealers),
                await _from_scratch(sm, revs.nowindow, games, dealers))
    stored, same, other = live.run(go())
    assert stored == same and stored and stored != other


async def _wait_lock(sm, pattern):
    """Bounded: until a backend of this database waits on a lock in a
    statement matching `pattern` (True), or about ten seconds (False)."""
    for _ in range(200):
        n = await _scalar(sm, "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                              "AND wait_event_type = 'Lock' AND query LIKE :q", q=pattern)
        if n:
            return True
        await asyncio.sleep(0.05)
    return False


def test_m7_a_conflict_that_waits_on_the_evaluations_row_lock_is_later_than_it_and_wakes_the_game(live, revs):
    """Two real transactions on the record rows. The conflicting submission's
    transaction begins first and waits (its seat lock held by a third
    session); an evaluation then reads the game's records FOR SHARE and
    stamps the game processed; the submission, released, blocks on those
    rows until the evaluation commits, and only then takes the time of its
    marker. The marker is later than the evaluation, and the next pass wakes
    the game."""
    async def go():
        sm = live.sm
        a, b = _steams()
        ids = await _players(sm, a, b)
        key = "ranked_cardlw_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, ra)
        await _store(sm, ids, b, a, key, rb)
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        await ce.games_pass(sm, revs.conflict)
        _k, lo, hi = await _pair_of(sm, key)
        env = ce.parse_envelope(k.envelope(k.on_census(k.dup_record(), c), seat=a, other=b, stable=key, rounds=5))
        parsed = ce.parse_record(env)

        async def submit():
            async with sm() as db:
                try:
                    await ce.store_record(db, env, parsed, ids[a], ids[b], "1.41.0")
                    return 200
                except ce.EvidenceRefused as r:
                    return r.status
        async with sm() as hold:
            await hold.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                               {"k": "card_evidence:" + str(ids[a])})
            task = asyncio.ensure_future(submit())
            seat_wait = await _wait_lock(sm, "%pg_advisory_xact_lock%")
            began = await _scalar(sm, "SELECT min(xact_start) FROM pg_stat_activity "
                                      "WHERE datname = current_database() AND wait_event_type = 'Lock'")
            async with sm() as ev:
                state = await ce.evaluate_card_game(ev, key, lo, hi, revs.conflict.ruleset)
                await hold.commit()
                row_wait = await _wait_lock(sm, "%FOR UPDATE%")
                await ev.commit()
            status = await asyncio.wait_for(task, 30)
        sel = "SELECT processed_at FROM card_games WHERE stable_game_key = :k"
        processed = await _scalar(sm, sel, k=key)
        marker = await _scalar(sm, "SELECT max(conflict_at) FROM card_evidence WHERE stable_game_key = :k", k=key)
        await ce.games_pass(sm, revs.conflict)
        return (seat_wait, row_wait, began, state, status, processed, marker,
                await _scalar(sm, sel, k=key), await _game_findings(sm, key))
    seat_wait, row_wait, began, state, status, processed, marker, woken, found = live.run(go())
    assert seat_wait and row_wait                         # control: both waits really happened
    assert state[0] == "unchanged" and began < processed  # control: the submission began first
    assert status == 409
    assert marker > processed
    assert woken > processed and k.ID_CONFLICT in {f["rule_id"] for f in found}


# == fix pass 3 ===========================================================================

# -- M2: every revision shape through the review pass (the worker cells of the table) ------

async def _fresh_game(sm, tag, dup=False):
    """A fresh paired game; with dup, one side's record carries the
    duplicate the card game rule fires on."""
    a, b = _steams()
    ids = await _players(sm, a, b)
    key = "ranked_cards%s_000001" % tag
    ra, rb, c = _pair()
    await _register(sm, k.census_dump(c.cards))
    await _store(sm, ids, a, b, key, k.dup_record() if dup else ra)
    await _store(sm, ids, b, a, key, rb)
    await _match(sm, ids, a, b, key + "_r5", sc="off")
    return key, [await _pair_of(sm, key)], [ids[a], ids[b]]


SHAPES = sorted(k.revision_shapes())


@pytest.mark.parametrize("shape", SHAPES)
def test_m2_every_revision_shape_runs_the_review_pass_derives_and_matches_the_oracle(live, revs, shape,
                                                                                   monkeypatch):
    """A fresh game through main.review_worker_pass (the seat pass, then the
    card pass, on one published state) under each revision shape: no visit
    raises, the game is derived, stamped with the revision and final, its
    stored findings equal the from-scratch oracle (empty for a shape with no
    card rules), and the admin read answers under the revision."""
    state = revs.shapes[shape]
    doc, _cases, has_card = k.revision_shapes()[shape]
    weighed = cm.WEIGHTS in doc["measure_params"]
    monkeypatch.setattr(main._review_rules, "refresh_rules", lambda: state)
    cards = {}
    orig = ce.games_pass

    async def spy(sm, st=None, limit=None):
        cards["stats"] = await orig(sm, st, limit)
        return cards["stats"]
    monkeypatch.setattr(main._cev, "games_pass", spy)

    async def go():
        sm = live.sm
        key, games, dealers = await _fresh_game(sm, "h%d" % SHAPES.index(shape), dup=True)
        word, seat_games, sittings, _p = await main.review_worker_pass(sm, False)
        g = (await _rows(sm, GAME, k=key))[0]
        derived = await _derived(sm, key)
        async with sm() as db:
            adm = await ce.admin_view(db, stable_game_key=key, rs=state.ruleset)
        return (word, seat_games, sittings, g, derived, await _stored(sm, games, dealers),
                await _from_scratch(sm, state, games, dealers), adm)
    word, seat_games, sittings, g, derived, stored, want, adm = live.run(go())
    assert word == state.word
    for stats in (seat_games, sittings, cards["stats"]):
        assert not _errors(stats) and not stats.get("fault_unrecorded"), (shape, stats)
    assert cards["stats"]["parked"] == 0
    assert g["derive_fault"] is None and g["evaluated_rev"] == state.ruleset.rev and g["finalized_at"]
    # derivation proceeded: the hand rows always (the duplicate is outside),
    # the contributions exactly when the revision has a weight family (no
    # expectation without weights)
    assert derived["card_hand_outside"] > 0
    assert (derived["card_contrib"] > 0) == weighed
    assert stored == want
    assert bool(want) == has_card                               # control: a card shape fires here
    assert adm["review_rules"] == state.ruleset.rev and adm["games"]


ZERO = [s for s in SHAPES if not k.revision_shapes()[s][2]]


@pytest.mark.parametrize("shape", ZERO)
def test_m2_a_card_aware_revision_then_one_without_card_rules_retires_every_prior_finding(live, revs, shape):
    """R1 (card rules) writes game and window findings; R2 has no card rules.
    After R2's pass the stored unposted findings equal R2's from-scratch
    oracle -- none -- and the game is stamped with R2."""
    second = revs.shapes[shape]
    tag = "z%d" % ZERO.index(shape)
    before, after, want, stamped, contrib, (p1, ev, p2) = live.run(
        _two_revisions(live.sm, revs.shadow, second, tag))
    r1, r2 = revs.shadow.ruleset.rev, second.ruleset.rev
    assert any(kk[0] == "sitting" for kk in before) and any(kk[0] == "game" for kk in before)  # control
    assert want == {} and after == want
    assert stamped <= {r2} and r1 not in contrib
    assert ev == r2 and p2 == p1


# -- M2: a visit that raises does not hold the queue head --------------------------------------

def test_m2_a_raising_evaluator_is_recorded_and_the_queue_advances_then_heals(live, revs, monkeypatch):
    """Two fresh games whose card evaluation raises (the evaluator, under a
    test hook that names the game being visited). With one game per pass the
    second pass visits the second game, not the first again. Each faulted
    visit is recorded (error class, count, revision) and nothing is
    finalized or stamped; at the bound both are parked: the next pass skips
    them and the health count shows them. New input wakes one for one more
    visit; another revision restarts the count; a revision whose evaluator
    does not raise evaluates both and clears the count."""
    cap = ce.CARD_FAULT_LIMITS["attempts"]
    faulty, other_faulty, healed = revs.again, revs.moved, revs.shadow
    targets = set()
    current = {}

    def hook(key):
        current["k"] = key

    def raising(rs_obj):
        orig = rs_obj.evaluate_card

        def evaluate_card(subjects, budget=None, tally=None):
            if current.get("k") in targets:
                raise RuntimeError("synthetic evaluator fault")
            return orig(subjects, budget, tally)
        return evaluate_card
    monkeypatch.setattr(ce, "_VISIT_HOOK", hook)
    monkeypatch.setattr(faulty.ruleset, "evaluate_card", raising(faulty.ruleset))
    monkeypatch.setattr(other_faulty.ruleset, "evaluate_card", raising(other_faulty.ruleset))
    sel = ("SELECT stable_game_key k, fault_attempts n, fault_rev r, derive_fault f, finalized_at fin, "
           "evaluated_rev ev, processed_at p FROM card_games WHERE stable_game_key = ANY(CAST(:ks AS varchar[]))")

    async def rows(keys):
        return {r["k"]: r for r in await _rows(live.sm, sel, ks=keys)}

    async def go():
        sm = live.sm
        await ce.games_pass(sm, faulty)        # every earlier game visited under this revision first
        ka, _ga, _da = await _fresh_game(sm, "fa")
        kb, _gb, _db = await _fresh_game(sm, "fb")
        targets.update({ka, kb})
        keys = [ka, kb]
        out = {}
        s1 = await ce.games_pass(sm, faulty, limit=1)
        out["after1"] = await rows(keys)
        s2 = await ce.games_pass(sm, faulty, limit=1)
        out["after2"] = await rows(keys)
        out["stats12"] = (s1, s2)
        passes = 0
        while passes < cap + 3:
            r = await rows(keys)
            if all(r[x]["n"] >= cap for x in keys):
                break
            await ce.games_pass(sm, faulty)
            passes += 1
        out["parked"] = await rows(keys)
        out["parked_count"] = ce.parked()
        s_skip = await ce.games_pass(sm, faulty)
        out["skipped"] = await rows(keys)
        out["skip_stats"] = s_skip
        # new input on game a: the conflict marker as store_record sets it
        # (a new input generation)
        await _exec(sm, "UPDATE card_evidence SET conflict_at = now(), gen = nextval('card_input_gen') "
                        "WHERE stable_game_key = :k", k=ka)
        await ce.games_pass(sm, faulty)
        out["woken"] = await rows(keys)
        await ce.games_pass(sm, other_faulty)
        out["other_rev"] = await rows(keys)
        targets.clear()
        heal = await ce.games_pass(sm, healed)
        out["healed"] = await rows(keys)
        out["heal_stats"] = heal
        out["heal_count"] = ce.parked()
        return keys, out
    (ka, kb), out = live.run(go())
    a1 = out["after1"].get(ka)
    first = ka if a1 is not None and a1["n"] == 1 else kb
    second = kb if first == ka else ka
    assert out["after1"][first]["n"] == 1 and (out["after1"].get(second) is None
                                                or out["after1"][second]["n"] == 0)
    assert out["after2"][second]["n"] == 1 and out["after2"][first]["n"] == 1     # the queue advanced
    s1, s2 = out["stats12"]
    assert s1.get("error:RuntimeError") == 1 and s2.get("error:RuntimeError") == 1
    for x in (ka, kb):
        r = out["after2"][x]
        assert r["f"] == "error:RuntimeError" and r["r"] == faulty.ruleset.rev
        assert r["fin"] is None and r["ev"] is None                               # nothing finalized
    p = out["parked"]
    assert all(p[x]["n"] == cap for x in (ka, kb))
    assert out["parked_count"] == 2
    sk = out["skipped"]
    assert all(sk[x]["p"] == p[x]["p"] and sk[x]["n"] == cap for x in (ka, kb))   # not visited
    assert out["skip_stats"]["parked"] == 2
    w = out["woken"]
    assert w[ka]["n"] == cap + 1 and w[kb]["n"] == cap                             # new input: one visit
    o = out["other_rev"]
    assert all(o[x]["n"] == 1 and o[x]["r"] == other_faulty.ruleset.rev for x in (ka, kb))
    h = out["healed"]
    assert all(h[x]["n"] == 0 and h[x]["r"] is None and h[x]["f"] is None for x in (ka, kb))
    assert all(h[x]["ev"] == healed.ruleset.rev and h[x]["fin"] for x in (ka, kb))
    assert not _errors(out["heal_stats"]) and out["heal_count"] == 0


# == fix pass 4 ===========================================================================

# -- M3: an input committed after a visit always schedules another ------------------------------

class _Gated:
    """A session whose commit waits at a gate: the input's statements have
    run and its transaction stays open (ready is set) until the gate opens,
    then it commits. Everything else is the session's own."""

    def __init__(self, db):
        self._db = db
        self.ready = asyncio.Event()
        self.gate = asyncio.Event()

    def __getattr__(self, name):
        return getattr(self._db, name)

    async def commit(self):
        self.ready.set()
        await self.gate.wait()
        await self._db.commit()


async def _candidates(sm, state):
    rev = state.ruleset.rev if state is not None else None
    async with sm() as db:
        return [r[0] for r in (await db.execute(ce._CANDIDATES, {
            **ce.se.failed_games("card"), "lim": 100000, "rev": rev, "cap": ce.CARD_FAULT_LIMITS["attempts"],
            "reprobe": ce.CARD_RETRY_LIMITS["reprobe_s"]})).all()]


WROW = ("SELECT processed_at, seen_inputs, finalized_at, evaluated_rev, derive_fault, fault_attempts, "
        "fault_inputs, parked_at, op_attempts, retry_at, fault_rev FROM card_games WHERE stable_game_key = :k")


async def _witness(sm, key, publish, during_state, visited, during_hook=None):
    """Two connections. The input's transaction begins and runs its
    statements (publish, on a gated session) and stays open; the worker runs
    a whole pass (during_state) that visits the game; the input commits;
    then the candidate query, a pass, and one more pass (the quiet control)."""
    out = {}
    async with sm() as raw:
        g = _Gated(raw)
        task = asyncio.ensure_future(publish(g))
        await asyncio.wait_for(g.ready.wait(), 30)
        out["open"] = await _scalar(sm, "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                                        "AND state = 'idle in transaction'")
        out["began"] = await _scalar(sm, "SELECT min(xact_start) FROM pg_stat_activity "
                                         "WHERE datname = current_database() AND state = 'idle in transaction'")
        visited.clear()
        out["during_stats"] = await ce.games_pass(sm, during_state)
        out["during"] = key in visited
        out["g1"] = dict((await _rows(sm, WROW, k=key))[0])
        if during_hook is not None:
            out["held"] = await during_hook()
        g.gate.set()
        out["result"] = await asyncio.wait_for(task, 30)
    out["scheduled"] = key in await _candidates(sm, during_state)
    return out


async def _after(sm, key, state, visited):
    visited.clear()
    stats = await ce.games_pass(sm, state)
    woken = key in visited
    g2 = dict((await _rows(sm, WROW, k=key))[0])
    visited.clear()
    await ce.games_pass(sm, state)
    return woken, g2, key not in visited, stats


def _spy(monkeypatch, raising=None):
    visited = []

    def hook(key):
        visited.append(key)
        if raising is not None and key in raising:
            raise RuntimeError("synthetic evaluator fault")
    monkeypatch.setattr(ce, "_VISIT_HOOK", hook)
    return visited


def _gated_record(ids, seat, other, key, rec):
    env = ce.parse_envelope(k.envelope(rec, seat=seat, other=other, stable=key, rounds=5))
    parsed = ce.parse_record(env)

    async def publish(db):
        return await ce.store_record(db, env, parsed, ids[seat], ids[other], "1.41.0")
    return publish


def _gated_census(cards):
    async def publish(db):
        return await ce.register_census(db, k.census_dump(cards))
    return publish


def test_m3_fix4_a_record_published_across_a_visit_schedules_the_game_again(live, revs, monkeypatch):
    """Record publication. A game final by expiry with one record; the other
    seat's record is inserted in a transaction that stays open while a whole
    pass visits the game (under another revision) and then commits. The
    record's time is earlier than the visit, so no clock comparison could
    see it; the game is scheduled and visited again, with both records'
    generations in what that visit read, and then left alone."""
    visited = _spy(monkeypatch)

    async def go():
        sm = live.sm
        a, b = _steams()
        ids = await _players(sm, a, b)
        key = "ranked_cardw1_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, ra)
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        await ce.games_pass(sm, revs.shadow)
        await _exec(sm, "UPDATE card_games SET first_seen_at = now() - make_interval(days => CAST(:d AS int)) "
                        "WHERE stable_game_key = :k", d=ce.CARD_LIMITS["expiry_days"] + 1, k=key)
        await ce.games_pass(sm, revs.shadow)
        g0 = dict((await _rows(sm, WROW, k=key))[0])
        w = await _witness(sm, key, _gated_record(ids, b, a, key, rb), revs.again, visited)
        w["input_at"] = await _scalar(sm, "SELECT received_at FROM card_evidence WHERE stable_game_key = :k "
                                          "AND seat_player_id = :s", k=key, s=ids[b])
        w["after"] = await _after(sm, key, revs.again, visited)
        return g0, w
    g0, w = live.run(go())
    assert g0["finalized_at"] is not None and len(g0["seen_inputs"].split(",")) == 1     # final with one record
    assert w["open"] >= 1 and w["began"] is not None                                      # the input was open
    assert w["during"] and w["g1"]["evaluated_rev"] == revs.again.ruleset.rev             # the visit ran then
    assert w["g1"]["seen_inputs"] == g0["seen_inputs"]                                    # without the record
    assert w["result"] == {"status": "recorded"}
    assert w["input_at"] < w["g1"]["processed_at"]           # control: earlier than the visit by the clock
    woken, g2, quiet, _s = w["after"]
    assert w["scheduled"] and woken
    assert g2["processed_at"] > w["g1"]["processed_at"] and len(g2["seen_inputs"].split(",")) == 2
    assert quiet                                                                          # then left alone


def test_m3_fix4_a_census_published_across_a_faulted_visit_wakes_the_parked_game(live, revs, monkeypatch):
    """Census publication. A game whose visits raise a deterministic fault
    is one fault short of parked; a census its records name is registered in
    a transaction that stays open while a pass visits the game, faults it
    and parks it; a further pass leaves the parked game alone (control);
    the census commits. The parked game is scheduled again at once (inside
    the re-probe interval), visited, evaluated, and every fault field
    cleared."""
    raising = set()
    visited = _spy(monkeypatch, raising)
    cap = ce.CARD_FAULT_LIMITS["attempts"]

    async def go():
        sm = live.sm
        a, b = _steams()
        ids = await _players(sm, a, b)
        key = "ranked_cardw2_000001"
        c = k.fixture_census("full_game", cats={6: ["W2"]})
        rec = k.on_census(k.fixture_record("full_game"), c)
        await _store(sm, ids, a, b, key, rec)
        await _store(sm, ids, b, a, key, k.mirror(rec))
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        raising.add(key)
        for _i in range(cap + 2):
            n = await _scalar(sm, "SELECT fault_attempts FROM card_games WHERE stable_game_key = :k", k=key)
            if n is not None and n >= cap - 1:
                break
            await ce.games_pass(sm, revs.again)
        g0 = dict((await _rows(sm, WROW, k=key))[0])

        async def held():
            visited.clear()
            await ce.games_pass(sm, revs.again)
            return key not in visited
        w = await _witness(sm, key, _gated_census(c.cards), revs.again, visited, during_hook=held)
        w["input_at"] = await _scalar(sm, "SELECT registered_at FROM card_pool_registry WHERE digest = :d",
                                      d=c.digest)
        raising.clear()
        w["after"] = await _after(sm, key, revs.again, visited)
        return g0, w
    g0, w = live.run(go())
    assert g0["fault_attempts"] == cap - 1 and g0["parked_at"] is None
    assert w["open"] >= 1 and w["during"]
    g1 = w["g1"]
    assert g1["fault_attempts"] == cap and g1["parked_at"] is not None                   # parked by that visit
    assert g1["fault_inputs"].endswith(":0") and g1["fault_rev"] == revs.again.ruleset.rev
    assert w["held"]                                         # control: parked, no new input, not visited
    assert w["result"]["status"] == "registered"
    assert w["input_at"] < g1["processed_at"]
    woken, g2, quiet, _s = w["after"]
    assert w["scheduled"] and woken
    assert g2["derive_fault"] is None and g2["fault_attempts"] == 0 and g2["parked_at"] is None
    assert g2["fault_inputs"] is None and g2["finalized_at"] is not None
    assert g2["evaluated_rev"] == revs.again.ruleset.rev
    assert not any(p.endswith(":0") for p in g2["seen_inputs"].split(","))              # the census read
    assert quiet


def test_m3_fix4_a_census_published_across_a_visit_to_a_normally_final_game_schedules_it(live, revs,
                                                                                         monkeypatch):
    """A normally finalized game (both records name the attached match).
    The census its records name is registered in a transaction that stays
    open while a pass re-visits the game under another revision, and
    commits after it. The game is scheduled and visited again, reading the
    census, and then left alone."""
    visited = _spy(monkeypatch)

    async def go():
        sm = live.sm
        a, b = _steams()
        ids = await _players(sm, a, b)
        key = "ranked_cardw3_000001"
        c = k.fixture_census("full_game", cats={6: ["W3"]})
        rec = k.on_census(k.fixture_record("full_game"), c)
        await _store(sm, ids, a, b, key, rec)
        await _store(sm, ids, b, a, key, k.mirror(rec))
        await _match(sm, ids, a, b, key + "_r5", sc="off")
        await ce.games_pass(sm, revs.shadow)
        g0 = dict((await _rows(sm, WROW, k=key))[0])
        w = await _witness(sm, key, _gated_census(c.cards), revs.again, visited)
        w["input_at"] = await _scalar(sm, "SELECT registered_at FROM card_pool_registry WHERE digest = :d",
                                      d=c.digest)
        w["after"] = await _after(sm, key, revs.again, visited)
        return g0, w
    g0, w = live.run(go())
    assert g0["finalized_at"] is not None and g0["evaluated_rev"] == revs.shadow.ruleset.rev
    assert all(p.endswith(":0") for p in g0["seen_inputs"].split(","))                  # census unregistered
    assert w["open"] >= 1 and w["during"] and w["g1"]["evaluated_rev"] == revs.again.ruleset.rev
    assert w["g1"]["seen_inputs"] == g0["seen_inputs"] and w["g1"]["finalized_at"] is not None
    assert w["result"]["status"] == "registered"
    assert w["input_at"] < w["g1"]["processed_at"]
    woken, g2, quiet, _s = w["after"]
    assert w["scheduled"] and woken
    assert g2["processed_at"] > w["g1"]["processed_at"]
    assert not any(p.endswith(":0") for p in g2["seen_inputs"].split(","))
    assert quiet


# -- M4: bounded backoff, recovery, re-probe ---------------------------------------------------

def test_m4_fix4_five_pool_failures_back_off_never_park_and_the_next_probe_evaluates(live, revs, monkeypatch):
    """Five induced pool failures (the visit raises the pool's own timeout
    error): each is operational, counted on op_attempts only, the game waits
    retry_delay(failures before) and a pass inside that wait leaves it
    alone; time is moved past each wait. Then the pool recovers and the
    next probe evaluates the game: final, under the same revision, every
    fault field clear, no new evidence."""
    import sqlalchemy.exc as sx
    failing = {"on": True}
    visited = []
    target = {}

    def hook(key):
        visited.append(key)
        if failing["on"] and key == target.get("k"):
            raise sx.TimeoutError("QueuePool limit reached, connection timed out")
    monkeypatch.setattr(ce, "_VISIT_HOOK", hook)

    async def go():
        sm = live.sm
        key, _g, _d = await _fresh_game(sm, "op")
        target["k"] = key
        ev_before = await _scalar(sm, "SELECT count(*) FROM card_evidence WHERE stable_game_key = :k", k=key)
        gens_before = await _scalar(sm, "SELECT string_agg(gen::text, ',' ORDER BY gen) FROM card_evidence "
                                        "WHERE stable_game_key = :k", k=key)
        steps = []
        for i in range(5):
            visited.clear()
            s = await ce.games_pass(sm, revs.shadow)
            hit = key in visited
            r = dict((await _rows(sm, WROW, k=key))[0])
            gap = await _scalar(sm, "SELECT EXTRACT(EPOCH FROM retry_at - processed_at) FROM card_games "
                                    "WHERE stable_game_key = :k", k=key)
            visited.clear()
            await ce.games_pass(sm, revs.shadow)                       # inside the wait
            held = key not in visited
            steps.append((hit, s.get("operational", 0), s.get("deterministic", 0), r, float(gap), held))
            await _exec(sm, "UPDATE card_games SET retry_at = retry_at - make_interval(secs => CAST(:d AS int)), "
                            "processed_at = processed_at - make_interval(secs => CAST(:d AS int)) "
                            "WHERE stable_game_key = :k", d=ce.retry_delay(i), k=key)
        failing["on"] = False
        visited.clear()
        s = await ce.games_pass(sm, revs.shadow)
        healed = dict((await _rows(sm, WROW, k=key))[0])
        ev_after = await _scalar(sm, "SELECT count(*) FROM card_evidence WHERE stable_game_key = :k", k=key)
        gens_after = await _scalar(sm, "SELECT string_agg(gen::text, ',' ORDER BY gen) FROM card_evidence "
                                       "WHERE stable_game_key = :k", k=key)
        return steps, key in visited, s, healed, (ev_before, gens_before), (ev_after, gens_after)
    steps, probed, s, healed, before, after = live.run(go())
    cap = ce.CARD_FAULT_LIMITS["attempts"]
    assert len(steps) == 5 >= cap                     # control: as many failures as the park bound
    for i, (hit, op, det, r, gap, held) in enumerate(steps):
        assert hit and op >= 1 and det == 0
        assert r["op_attempts"] == i + 1 and r["fault_attempts"] == 0 and r["parked_at"] is None
        assert r["derive_fault"] == "error:TimeoutError" and r["finalized_at"] is None
        assert gap == ce.retry_delay(i)
        assert held
    assert [st[4] for st in steps] == [30, 60, 120, 240, 480]
    assert probed and not _errors(s)
    assert healed["finalized_at"] is not None and healed["evaluated_rev"] == revs.shadow.ruleset.rev
    for col in ("derive_fault", "fault_rev", "fault_inputs", "parked_at", "retry_at"):
        assert healed[col] is None, col
    assert healed["op_attempts"] == 0 and healed["fault_attempts"] == 0
    assert before == after                                       # no new evidence, no new generation


def test_m4_fix4_a_parked_game_is_re_probed_at_the_interval_and_heals(live, revs, monkeypatch):
    """Deterministic faults park a game; inside the re-probe interval passes
    leave it alone; past the interval the next pass re-probes it (still
    faulting: still parked, the park time kept, alone again for another
    interval); the health age reads the oldest park; past the interval
    again with the fault gone, the game is evaluated and cleared."""
    raising = set()
    visited = _spy(monkeypatch, raising)
    cap = ce.CARD_FAULT_LIMITS["attempts"]
    rp = ce.CARD_RETRY_LIMITS["reprobe_s"]
    back = ("UPDATE card_games SET processed_at = processed_at - make_interval(secs => CAST(:d AS int)) "
            "WHERE stable_game_key = :k")

    async def go():
        sm = live.sm
        key, _g, _d = await _fresh_game(sm, "rp")
        raising.add(key)
        for _i in range(cap + 2):
            n = await _scalar(sm, "SELECT fault_attempts FROM card_games WHERE stable_game_key = :k", k=key)
            if n is not None and n >= cap:
                break
            await ce.games_pass(sm, revs.shadow)
        out = {"parked": dict((await _rows(sm, WROW, k=key))[0])}
        await _exec(sm, "UPDATE card_games SET parked_at = parked_at - make_interval(secs => CAST(:d AS int)) "
                        "WHERE stable_game_key = :k", d=2 * rp, k=key)
        visited.clear()
        out["inside"] = await ce.games_pass(sm, revs.shadow)
        out["inside_hit"] = key in visited
        out["health"] = (ce.parked(), ce.parked_oldest_s())
        await _exec(sm, back, d=rp + 1, k=key)
        visited.clear()
        await ce.games_pass(sm, revs.shadow)
        out["probe1_hit"] = key in visited
        out["probe1"] = dict((await _rows(sm, WROW, k=key))[0])
        visited.clear()
        await ce.games_pass(sm, revs.shadow)
        out["after1_hit"] = key in visited
        raising.clear()
        await _exec(sm, back, d=rp + 1, k=key)
        visited.clear()
        out["probe2_stats"] = await ce.games_pass(sm, revs.shadow)
        out["probe2_hit"] = key in visited
        out["healed"] = dict((await _rows(sm, WROW, k=key))[0])
        out["health_after"] = (ce.parked(), ce.parked_oldest_s())
        return out
    o = live.run(go())
    p = o["parked"]
    assert p["fault_attempts"] == cap and p["parked_at"] is not None and p["op_attempts"] == 0
    assert not o["inside_hit"] and o["inside"]["parked"] >= 1
    n, oldest = o["health"]
    assert n >= 1 and oldest >= 2 * rp
    assert o["probe1_hit"]
    p1 = o["probe1"]
    assert p1["fault_attempts"] == cap + 1 and p1["parked_at"] == p["parked_at"] - timedelta(seconds=2 * rp)
    assert not o["after1_hit"]                                           # alone for another interval
    assert o["probe2_hit"] and not _errors(o["probe2_stats"])
    h = o["healed"]
    assert h["finalized_at"] is not None and h["evaluated_rev"] == revs.shadow.ruleset.rev
    assert h["parked_at"] is None and h["fault_attempts"] == 0 and h["derive_fault"] is None
    assert o["health_after"] == (0, 0)


def test_m4_fix5_a_parked_game_whose_re_probe_fails_operationally_is_retried_on_time_and_recovers(
        live, revs, monkeypatch):
    """Deterministic faults park a game; past the re-probe interval its
    re-probe fails operationally (the pool's own timeout error). The game
    then waits out only the bounded retry: a pass inside retry_delay(0)
    leaves it alone, and the first pass once that wait has passed visits it
    (the park clock adds nothing). That visit fails operationally again and
    waits retry_delay(1), again visited on time; the pool recovers and that
    visit evaluates the game and clears every fault field."""
    import sqlalchemy.exc as sx
    mode = {"det": True, "op": False}
    visited = []
    target = {}

    def hook(key):
        visited.append(key)
        if key == target.get("k"):
            if mode["det"]:
                raise RuntimeError("synthetic evaluator fault")
            if mode["op"]:
                raise sx.TimeoutError("QueuePool limit reached, connection timed out")
    monkeypatch.setattr(ce, "_VISIT_HOOK", hook)
    cap = ce.CARD_FAULT_LIMITS["attempts"]
    rp = ce.CARD_RETRY_LIMITS["reprobe_s"]
    back = ("UPDATE card_games SET processed_at = processed_at - make_interval(secs => CAST(:d AS int)), "
            "retry_at = retry_at - make_interval(secs => CAST(:d AS int)) WHERE stable_game_key = :k")
    gap_sql = ("SELECT EXTRACT(EPOCH FROM retry_at - processed_at) FROM card_games "
               "WHERE stable_game_key = :k")

    async def visit(sm, key):
        visited.clear()
        s = await ce.games_pass(sm, revs.shadow)
        return key in visited, s, dict((await _rows(sm, WROW, k=key))[0])

    async def go():
        sm = live.sm
        key, _g, _d = await _fresh_game(sm, "po")
        target["k"] = key
        for _i in range(cap + 2):
            n = await _scalar(sm, "SELECT fault_attempts FROM card_games WHERE stable_game_key = :k", k=key)
            if n is not None and n >= cap:
                break
            await ce.games_pass(sm, revs.shadow)
        out = {"parked": dict((await _rows(sm, WROW, k=key))[0])}
        out["inside_park"] = await visit(sm, key)                 # parked, inside the interval
        await _exec(sm, back, d=rp + 1, k=key)                    # the re-probe is due
        mode["det"], mode["op"] = False, True
        out["reprobe"] = await visit(sm, key)                     # it fails operationally
        out["steps"] = []
        for i in range(2):
            gap = await _scalar(sm, gap_sql, k=key)
            inside = await visit(sm, key)                         # inside the bounded wait
            await _exec(sm, back, d=ce.retry_delay(i), k=key)    # exactly that wait has passed
            if i == 1:
                mode["op"] = False                                # the pool recovers
            out["steps"].append((float(gap), inside, await visit(sm, key)))
        out["after"] = await visit(sm, key)
        return out
    o = live.run(go())
    p = o["parked"]
    assert p["fault_attempts"] == cap and p["parked_at"] is not None and p["retry_at"] is None
    assert not o["inside_park"][0]                                # control: the park holds
    hit, s, r = o["reprobe"]
    assert hit and s.get("operational", 0) >= 1
    assert r["op_attempts"] == 1 and r["retry_at"] is not None and r["derive_fault"] == "error:TimeoutError"
    assert r["fault_attempts"] == cap and r["parked_at"] == p["parked_at"]   # still parked
    (g0, in0, t0), (g1, in1, t1) = o["steps"]
    assert (g0, g1) == (ce.retry_delay(0), ce.retry_delay(1))
    assert not in0[0] and not in1[0]                              # the bounded wait holds
    assert t0[0], "the bounded retry did not fire when its wait had passed"
    assert t0[1].get("operational", 0) >= 1 and t0[2]["op_attempts"] == 2
    assert t1[0] and not _errors(t1[1])                           # on time again, and recovered
    h = t1[2]
    assert h["finalized_at"] is not None and h["evaluated_rev"] == revs.shadow.ruleset.rev
    for col in ("derive_fault", "fault_rev", "fault_inputs", "parked_at", "retry_at"):
        assert h[col] is None, col
    assert h["op_attempts"] == 0 and h["fault_attempts"] == 0
    assert not o["after"][0]                                      # final: left alone


# -- LOW 3: every completed visit clears derive_fault -------------------------------------------

PRESET = ("UPDATE card_games SET derive_fault = 'error:Preset', fault_attempts = 2, fault_rev = NULL, "
          "fault_inputs = 'preset', op_attempts = 3, retry_at = NULL, parked_at = NULL")


def test_low3_fix4_the_no_revision_arm_clears_every_fault_field(live, monkeypatch):
    visited = _spy(monkeypatch)

    async def go():
        sm = live.sm
        a, b = _steams()
        ids = await _players(sm, a, b)
        key = "ranked_cardn3_000001"
        ra, rb, c = _pair()
        await _register(sm, k.census_dump(c.cards))
        await _store(sm, ids, a, b, key, ra)                     # no match yet: waiting
        await ce.games_pass(sm, None)
        await _exec(sm, PRESET + " WHERE stable_game_key = :k", k=key)
        preset = dict((await _rows(sm, WROW, k=key))[0])
        visited.clear()
        s = await ce.games_pass(sm, None)
        return preset, key in visited, s, dict((await _rows(sm, WROW, k=key))[0])
    preset, hit, s, g = live.run(go())
    assert preset["derive_fault"] == "error:Preset" and preset["op_attempts"] == 3      # control
    assert hit and s.get("waiting", 0) >= 1 and not _errors(s)
    assert g["derive_fault"] is None and g["fault_attempts"] == 0 and g["fault_inputs"] is None
    assert g["op_attempts"] == 0 and g["seen_inputs"]


def test_low3_fix4_the_unchanged_arm_clears_every_fault_field(live, revs, monkeypatch):
    visited = _spy(monkeypatch)

    async def go():
        sm = live.sm
        key, _g, _d = await _fresh_game(sm, "u3")
        await ce.games_pass(sm, revs.shadow)
        g0 = dict((await _rows(sm, WROW, k=key))[0])
        await _exec(sm, PRESET + ", seen_inputs = 'stale' WHERE stable_game_key = :k", k=key)
        preset = dict((await _rows(sm, WROW, k=key))[0])
        visited.clear()
        s = await ce.games_pass(sm, revs.shadow)
        return g0, preset, key in visited, s, dict((await _rows(sm, WROW, k=key))[0])
    g0, preset, hit, s, g = live.run(go())
    assert g0["finalized_at"] is not None and preset["derive_fault"] == "error:Preset"   # control
    assert hit and s.get("unchanged", 0) >= 1 and not _errors(s)
    assert g["derive_fault"] is None and g["fault_attempts"] == 0 and g["fault_inputs"] is None
    assert g["op_attempts"] == 0 and g["seen_inputs"] == g0["seen_inputs"]
    assert g["processed_at"] > g0["processed_at"]


# -- what a change of the rule set does to the Discord posts of the flags ---------------------

class _Feed:
    """Games of made-up players, visited one at a time as the pass visits them,
    and a stand-in for the bot: `posted` takes every flag of these players that
    has no posting time, gives it one, and says which flags those were."""

    def __init__(self, sm, *steams):
        self.sm, self.steams, self.n = sm, steams, 0

    async def begin(self):
        self.ids = await _players(self.sm, *self.steams)
        census = _pair()[2]
        self.dup = k.on_census(k.dup_record(), census)
        await _register(self.sm, k.census_dump(census.cards))
        return self

    async def game(self, one, two, days_ago=0, both=True):
        self.n += 1
        key = "ranked_cardfd%s_%06d" % (self.steams[0][-6:], self.n)
        await _store(self.sm, self.ids, one, two, key, self.dup)
        if both:
            await _store(self.sm, self.ids, two, one, key, k.mirror(self.dup))
        await _match(self.sm, self.ids, one, two, key + "_r5", minutes_ago=10 + days_ago * 1440, sc="off")
        return await _pair_of(self.sm, key)

    async def visit(self, game, state):
        async with self.sm() as db:
            st = await ce.evaluate_card_game(db, *game, state.ruleset)
            await db.commit()
        assert st[2] == 0 and st[3] is True, st                 # control: judged, and no rule raised

    async def seen(self, game):
        """The visit of a pass without a rule set: attached to its match, not judged."""
        async with self.sm() as db:
            st = await ce.evaluate_card_game(db, *game, None)
            await db.commit()
        assert st[0] == "attached" and st[3] is False, st

    async def flags(self):
        """(rule, finding key) -> the flag: its id, posting time and revision."""
        rows = await _rows(self.sm, "SELECT f.rule_id, f.dedup_key, g.id, g.match_id, g.discord_posted_at AS at, "
                                    "       g.discord_evidence_revision AS rev FROM seat_evidence_findings f "
                                    "  JOIN flagged_matches g ON g.id = f.flag_id JOIN matches m ON m.id = f.match_id "
                                    " WHERE f.domain = 'card' AND m.player1_id = ANY(CAST(:p AS uuid[]))",
                           p=[str(i) for i in self.ids.values()])
        return {(r["rule_id"], r["dedup_key"]): r for r in rows}

    async def posted(self):
        due = {name: r["id"] for name, r in (await self.flags()).items() if r["at"] is None}
        for fid in due.values():
            await _exec(self.sm, "UPDATE flagged_matches SET discord_posted_at = now() WHERE id = :i", i=fid)
        return sorted(due)

    def windows(self, names, *dealers):
        """The window flags among `names`, of these dealers."""
        return {n for n in names if n[0] == k.ID_WIN
                and any(n[1].startswith(_dealer_prefix(self.ids[d])) for d in dealers)}


def test_a_window_flag_is_posted_once_across_a_change_of_the_rule_set(live, revs, trigger):  # noqa: F811
    """Three windows and one change of the rule set, the bot at the feed after
    every visit. Wholly before it: two games, flagged and posted; judged again,
    one after the other, both rewrite the flag and it is not posted again.
    Spanning it: the same two games and a third of today, first judged behind the
    change: posted for that game and not for the two that follow. Wholly behind
    it: other players' first game, posted like any new flag."""
    async def go():
        (a, b), (c, d) = _steams(), _steams()
        feed = await _Feed(live.sm, a, b, c, d).begin()
        old = [await feed.game(a, b, days_ago=3), await feed.game(a, b, days_ago=3)]
        for game in old:
            await feed.visit(game, revs.first_armed)
        before = await feed.posted()
        names = {n: r["match_id"] for n, r in (await feed.flags()).items() if n in before}
        new = [await feed.game(a, b), await feed.game(c, d)]
        after = collections.Counter()
        for game in new + old:                                  # a game never judged goes first, as in the pass
            await feed.visit(game, revs.next_armed)
            after.update(await feed.posted())
        flags = await feed.flags()
        first = feed.windows(before, a, b)
        assert {n: flags[n]["match_id"] for n in first} == {n: names[n] for n in first}      # the game the post names
        return (first, feed.windows(after, a, b), feed.windows(after, c, d), after,
                {n: r["rev"] for n, r in flags.items()})
    before, spanning, behind, after, revisions = live.run(go())
    assert before and spanning and behind                       # control: each of the three raised flags
    assert not before & spanning                                # the one that lies before it: not posted again
    assert {after[n] for n in spanning} == {1}
    assert {after[n] for n in behind} == {1}
    # control: a flag of the first kind was written by both games before the change
    # and by both behind it, one of the second by its three games
    assert {revisions[n] for n in before} == {4}
    assert {revisions[n] for n in spanning} == {3}


@pytest.mark.parametrize("new_first", [True, False], ids=["new-game-first", "old-game-first"])
def test_a_new_game_in_a_posted_window_posts_it_again_under_a_new_rule_set(  # noqa: F811
        live, revs, trigger, new_first):
    """A window of today with one game, flagged and posted. A second game of
    the day is first judged behind the change of the rule set: the window's flag
    is posted again at that visit, and the first game's own visit posts nothing."""
    async def go():
        a, b = _steams()
        feed = await _Feed(live.sm, a, b).begin()
        old = await feed.game(a, b)
        await feed.visit(old, revs.first_armed)
        before = feed.windows(await feed.posted(), a, b)
        new = await feed.game(a, b)
        seen = {}
        for name, game in (("new", new), ("old", old)) if new_first else (("old", old), ("new", new)):
            await feed.visit(game, revs.next_armed)
            seen[name] = await feed.posted()
        return before, feed.windows(seen["new"], a, b), seen["old"]
    before, at_new, at_old = live.run(go())
    assert before
    assert at_new == before
    assert at_old == []


@pytest.mark.parametrize("came,both", [("after", True), ("before", False), ("seen", True), ("seen", False),
                                       ("aged", False)],
                         ids=["record-after-the-post", "record-before-it", "record-before-it-and-seen",
                              "one-record-before-it-and-seen", "one-record-final-by-age-at-its-first-judging"])
def test_a_new_game_posts_its_window_again_when_the_check_fires_at_an_old_games_visit(  # noqa: F811
        live, revs, trigger, came, both):
    """Three games in a posted window of today, whose check one game alone does
    not reach, and a fourth that is first judged behind the change of the rule
    set. It goes first, the check does not fire; at the next visit, of an old
    game, it does. The flag is posted there, once, and not at a third rule set.
    The fourth game's record came after the post; or before it, not yet seen by
    the pass (one record a game: such a game is not whole); or before it and seen
    by a pass that had no rule set, with both records or with one; or so long ago
    that its first judging is also the one that makes it final."""
    async def go():
        a, b = _steams()
        feed = await _Feed(live.sm, a, b).begin()
        old = [await feed.game(a, b, both=both) for _ in range(3)]
        for game in old:
            await feed.visit(game, revs.wide[0])
        new = None if came == "after" else await feed.game(a, b, both=both)
        if came in ("seen", "aged"):
            await feed.seen(new)
        if came == "aged":
            await _exec(live.sm, "UPDATE card_games SET first_seen_at = first_seen_at - make_interval(days => 15) "
                                 "WHERE stable_game_key = :k", k=new[0])
        before = feed.windows(await feed.posted(), a, b)
        new = new or await feed.game(a, b, both=both)
        out = []
        for state in revs.wide[1:]:
            for game in [new] + old:
                await feed.visit(game, state)
                out.append(feed.windows(await feed.posted(), a, b))
        return before, out, {r["rev"] for n, r in (await feed.flags()).items() if n in before}
    before, out, revisions = live.run(go())
    assert before
    assert out == [set(), before, set(), set()] + [set()] * 4
    # control: posted by the second game of the first rule set, rewritten by its
    # third, and by three of the four visits under each of the two that follow
    assert revisions == {8}


@pytest.mark.parametrize("hands", [True, False], ids=["counted-before", "no-hand-before"])
def test_a_game_that_was_in_the_window_is_new_to_it_only_with_its_first_hand(live, revs, trigger, hands):  # noqa: F811
    """Four games judged and posted. Behind the change of the rule set the
    contributions of the fourth, which goes first, are written again: with the time
    they had, and nothing is posted; or, where none of its hands could be counted
    before (made so here), as new ones, and the window is posted once."""
    async def go():
        a, b = _steams()
        feed = await _Feed(live.sm, a, b).begin()
        games = [await feed.game(a, b) for _ in range(4)]
        for game in games:
            await feed.visit(game, revs.wide[0])
        before = feed.windows(await feed.posted(), a, b)
        if not hands:
            await _exec(live.sm, "UPDATE card_contrib SET hands = 0 WHERE stable_game_key = :k", k=games[3][0])
        since = "SELECT max(computed_at) FROM card_contrib WHERE stable_game_key = :k"
        first = [await _scalar(live.sm, since, k=g[0]) for g in games]
        out = []
        for game in games[3:] + games[:3]:
            await feed.visit(game, revs.wide[1])
            out.append(feed.windows(await feed.posted(), a, b))
        return before, out, [await _scalar(live.sm, since, k=g[0]) == at for g, at in zip(games, first)]
    before, out, same_time = live.run(go())
    assert before
    assert out == ([set()] * 4 if hands else [set(), before, set(), set()])
    assert same_time == [True] * 3 + [hands]


@pytest.mark.parametrize("earlier_api", [False, True], ids=["this-api", "judged-by-an-earlier-api"])
def test_a_game_that_is_final_by_its_age_alone_is_not_new_to_its_window(  # noqa: F811
        live, revs, trigger, earlier_api):
    """Two games of one record each, judged and posted. They become final when
    no second record came for so long: nothing in their window is new, and a new
    rule set does not post it again. An api before this one gave their
    contributions the time of that judging: behind it the window is posted once
    more, and under the rule set after that no more."""
    async def go():
        a, b = _steams()
        feed = await _Feed(live.sm, a, b).begin()
        old = [await feed.game(a, b, both=False) for _ in range(2)]
        for game in old:
            await feed.visit(game, revs.wide[0])
        before = feed.windows(await feed.posted(), a, b)
        final = 0
        for key, lo, hi in old:
            await _exec(live.sm, "UPDATE card_games SET first_seen_at = first_seen_at - make_interval(days => 15) "
                                 "WHERE stable_game_key = :k", k=key)
            await feed.visit((key, lo, hi), revs.wide[0])
            final += await _scalar(live.sm, "SELECT count(*) FROM card_games WHERE stable_game_key = :k "
                                            "AND finalized_at IS NOT NULL", k=key)
        at_age = feed.windows(await feed.posted(), a, b)
        for key, _lo, _hi in old if earlier_api else ():
            await _exec(live.sm, "UPDATE card_contrib c SET computed_at = g.finalized_at FROM card_games g "
                                 "WHERE g.stable_game_key = c.stable_game_key AND c.stable_game_key = :k", k=key)
        after = []
        for state in revs.wide[1:]:
            for game in old:
                await feed.visit(game, state)
                after.append(feed.windows(await feed.posted(), a, b))
        return before, final, at_age, after
    before, final, at_age, after = live.run(go())
    assert before and final == 2                                # control: posted, and final since
    assert at_age == set()
    assert after == [set(), before if earlier_api else set(), set(), set()]


@pytest.mark.parametrize("what", ["nothing", "earlier-api", "record", "record-begun-before-the-post"])
def test_a_judging_that_posts_nothing_between_two_that_do(live, revs, trigger, what):  # noqa: F811
    """A window of two games, or of three, posted; then every game is judged under
    a rule set that posts nothing, then under two that do. Where nothing came, the
    window is not posted again. Where an api before this one did the judging
    between, which gave the contributions its own time, it is posted once more, and
    not twice. Where the second record of the third game was not there at the post
    it is posted once for that game: also where the record's transaction had begun
    before the post, so that its own time lies before it."""
    async def go():
        a, b = _steams()
        feed = await _Feed(live.sm, a, b).begin()
        games = [await feed.game(a, b) for _ in range(2)]
        if what.startswith("record"):
            games.append(await feed.game(a, b, both=False))
        for game in games:
            await feed.visit(game, revs.wide[0])
        begun, second = None, k.mirror(feed.dup)
        if what == "record-begun-before-the-post":
            async with live.sm() as raw:                    # the record's transaction stays open over the post
                db = _Gated(raw)
                task = asyncio.ensure_future(_gated_record(feed.ids, b, a, games[2][0], second)(db))
                await asyncio.wait_for(db.ready.wait(), 30)
                before = feed.windows(await feed.posted(), a, b)
                db.gate.set()
                assert await asyncio.wait_for(task, 30) == {"status": "recorded"}
            begun = await _scalar(live.sm, "SELECT e.received_at < (SELECT min(discord_posted_at) FROM flagged_matches "
                                           "  WHERE id = ANY(CAST(:f AS uuid[]))) FROM card_evidence e "
                                           "WHERE e.stable_game_key = :k AND e.seat_player_id = :s",
                                  f=[str(r["id"]) for r in (await feed.flags()).values()], k=games[2][0], s=feed.ids[b])
        else:
            before = feed.windows(await feed.posted(), a, b)
            if what == "record":
                await _store(live.sm, feed.ids, b, a, games[2][0], second)
        for game in games:
            await feed.visit(game, revs.again)
            if what == "earlier-api":
                await _exec(live.sm, "UPDATE card_contrib SET computed_at = now() "
                                     "WHERE stable_game_key = :k", k=game[0])
        silent = feed.windows(await feed.posted(), a, b)
        out = []
        for state in revs.wide[1:]:
            for game in games:
                await feed.visit(game, state)
                out.append(feed.windows(await feed.posted(), a, b))
        return before, begun, silent, out
    before, begun, silent, out = live.run(go())
    assert before and silent == set()                           # control: posted, and not by the judging between
    assert begun is (True if what == "record-begun-before-the-post" else None)                      # control
    if what in ("nothing", "earlier-api"):
        assert out == [set(), before if what == "earlier-api" else set(), set(), set()]
    else:
        assert out == [set(), set(), before] + [set()] * 3


def test_a_game_judged_twice_under_one_rule_set_counts_from_its_first_judging(live, revs, trigger):  # noqa: F811
    """A game that was there before the window's post and first judged behind it,
    under the next rule set, whose check does not fire yet. It is judged once more
    under that set; then another game's visit makes the check fire: posted."""
    async def go():
        a, b = _steams()
        feed = await _Feed(live.sm, a, b).begin()
        old = [await feed.game(a, b) for _ in range(2)]
        for game in old:
            await feed.visit(game, revs.wide[0])
        new = await feed.game(a, b)
        await feed.seen(new)
        before, out = feed.windows(await feed.posted(), a, b), []
        for game in (new, new, old[0]):
            await _exec(live.sm, "UPDATE card_games SET signature = '' WHERE stable_game_key = :k", k=new[0])
            await feed.visit(game, revs.wide[1])
            out.append(feed.windows(await feed.posted(), a, b))
        return before, out
    before, out = live.run(go())
    assert before and out == [set(), set(), before]


def test_a_record_read_behind_the_start_of_its_judging_is_not_new_to_the_games_flag(live, revs, trigger):  # noqa: F811
    """The card lane's form of test_flag_repost_live.py's test of this: the judging's transaction has begun when the
    second record comes, and it reads both. The next rule sets read the same two: the game's own flag keeps its time."""
    async def go():
        a, b = _steams()
        feed = await _Feed(live.sm, a, b).begin()

        async def own():
            (one,) = [r for (rule, _key), r in (await feed.flags()).items() if rule == k.ID_DUP]
            return one["at"]
        game = await feed.game(a, b, both=False)
        async with live.sm() as db:
            await db.execute(text("SELECT now()"))
            assert await _store(live.sm, feed.ids, b, a, game[0], k.mirror(feed.dup)) == {"status": "recorded"}
            st = await ce.evaluate_card_game(db, *game, revs.first_armed.ruleset)
            await db.commit()
        assert st[2] == 0 and st[3] is True, st
        due = await own()
        await feed.posted()
        out = [await own()]
        behind = await _scalar(live.sm, "SELECT max(e.received_at) > (SELECT f.computed_at FROM seat_evidence_findings f "
                                        " WHERE f.domain = 'card' AND f.scope = 'game' AND f.rule_id = :r "
                                        "   AND f.dedup_key = :d) FROM card_evidence e WHERE e.stable_game_key = :k",
                               r=k.ID_DUP, d=ce.game_key(*game), k=game[0])
        for state in (revs.next_armed, revs.wide[0]):
            await feed.visit(game, state)
            out.append(await own())
        return due, behind, out
    due, behind, out = live.run(go())
    assert due is None and behind is True                       # control: raised, from a record behind the start
    assert out[0] is not None and out == [out[0]] * 3


@pytest.mark.parametrize("came", ["second-record", "no-new-record", "record-of-another-report"])
@pytest.mark.parametrize("between", ["check-raises", "not-found", "derivation-raises"])
def test_a_record_a_games_own_check_did_not_find_it_with_posts_the_flag_once(  # noqa: F811
        live, revs, trigger, monkeypatch, between, came):
    """The card lane's form of test_flag_repost_live.py's test of this: a game's
    own flag, raised from one record and posted; a visit with the second record
    (or without it) at which its check raises or finds nothing, or the view cannot
    be made; the rule set after it finds the flag again. Due once with the record,
    never without it, nor for one that names another report than the match's."""
    news = came == "second-record"
    between_set = revs.next_armed.ruleset
    judge, view_of = between_set.evaluate_card, cm.card_view

    def without_it(subjects, budget=None, tally=None):
        findings, notes, fired, errors = judge(subjects, budget, tally)
        return [f for f in findings if f[0].id != k.ID_DUP], notes, fired, errors + (between == "check-raises")

    def no_view(*_a, **_k):
        raise ValueError("made up")

    async def go():
        a, b = _steams()
        feed = await _Feed(live.sm, a, b).begin()

        async def own():
            (one,) = [r for (rule, _key), r in (await feed.flags()).items() if rule == k.ID_DUP]
            return one["rev"], one["at"]
        game = await feed.game(a, b, both=False)
        await feed.visit(game, revs.first_armed)
        out = [await own()]
        await feed.posted()
        out.append(await own())
        if came != "no-new-record":
            got = await _store(live.sm, feed.ids, b, a, game[0], k.mirror(feed.dup), rounds=5 if news else 6)
            assert got == {"status": "recorded"}
        with monkeypatch.context() as m:
            if between == "derivation-raises":
                m.setattr(cm, "card_view", no_view)
            else:
                m.setattr(between_set, "evaluate_card", without_it)
            async with live.sm() as db:
                st = await ce.evaluate_card_game(db, *game, between_set)
                await db.commit()
        out.append(await own())
        assert cm.card_view is view_of                      # control: the next visits make their view
        for state in (revs.wide[0], revs.wide[1]):
            await feed.visit(game, state)
            out.append(await own())
            await feed.posted()
        return st, out
    st, ((rev0, due), (rev1, at), between_it, (rev2, again), (rev3, last)) = live.run(go())
    assert (st[2], st[3]) == (int(between == "check-raises"), between != "derivation-raises")
    assert (rev0, due) == (1, None) and rev1 == 1 and at is not None            # control: raised, posted
    assert between_it == (1, at)                                                # the visit between wrote nothing to it
    assert rev2 == 2 and again == (None if news else at)
    assert rev3 == 3 and last is not None and (news or last == at)
