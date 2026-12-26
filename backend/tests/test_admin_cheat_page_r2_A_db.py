"""ORDER-R2 lane A on a real PostgreSQL 16: the identity pass itself (identity_clock_evidence.
ice_evaluate_one, the function the worker runs per game) writes the game row and the findings, and the
page's /findings read answers who a finding names (round 2's finding 1); and the driver's own hand-over
of a stored jsonb value decides what the reader sees (finding 6).

The case, its marker and its skip rule are test_admin_cheat_page_db.py's (`live`: the combat evidence
build in a throwaway database of the local test server's second port; live cases FAIL rather than skip
unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1). Rules, players, keys and rooms are MADE UP; Steam ids are
synthetic 16-digit ids (no Steam account has 16 digits)."""
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

import admin_cheat_page as cp
import cp_active
import identity_clock_evidence as ice
import test_admin_cheat_page_db as dbt
from test_admin_cheat_page_db import live  # noqa: F401  (the suite's own case and skip rule)

REV = "r0a2a0001"
R_IX, R_IXP, R_SIT = "r0a2a0011", "r0a2a0012", "r0a2a0013"
S_A, S_B = "1000000000009331", "1000000000009332"


def _ix(rid, post=False):
    return dbt._Rule(id=rid, scope="identity", post=post, when=dbt._cmp("ic.seat.gdig_not_ok", "gt", 0),
                     show=[("seat", dbt._m("ic.seat.index")), ("n", dbt._m("ic.seat.gdig_not_ok"))])


RULES = [_ix(R_IX), _ix(R_IXP, post=True),
         dbt._Rule(id=R_SIT, scope="sitting",
                   sitting=cp_active.sit_spec(),
                   show=[("r", "rate"), ("o", "own_rate")])]


class _PassRS:
    """The loaded revision, as the pass and the page both use it. `fire` is what the next
    evaluation returns: (rule id, details) pairs."""
    rev = REV
    rules = RULES
    params = {}

    def __init__(self):
        self.fire = []

    def rule(self, rid):
        return next((r for r in RULES if r.id == rid), None)

    def evaluate_identity(self, views, regs, budget=None, tally=None):
        if tally is not None:
            tally.update({r.id: {"rows": 1, "answered": 1, "broken": 0} for r in RULES})
        return [(self.rule(rid), det) for rid, det in self.fire], len(self.fire), 0

    def render_line(self, rule, items):
        return "made-up line of %s over %d item(s)" % (rule.id, len(items))


@pytest.fixture(scope="module")
def world(live):  # noqa: F811
    rs = _PassRS()
    saved = live.state["rules"]
    live.state["rules"] = ("loaded", rs, None)

    async def players():
        import main
        async with live.sm() as db:
            a = (await main.get_or_create_player(db, S_A, "Made-up A")).id
            b = (await main.get_or_create_player(db, S_B, "Made-up B")).id
            await db.commit()
        return a, b
    a, b = live.run(players())
    lo, hi = sorted((a, b), key=str)
    try:
        yield type("W", (), {"rs": rs, "lo": lo, "hi": hi, "next_id": [7000000]})
    finally:
        live.state["rules"] = saved


async def _game(sm, lo, hi):
    """A ranked game of (lo, hi) that ended two hours ago, in a room of its own."""
    import test_title_ladder_hooks_live as lh
    room = "r2aroom_" + uuid.uuid4().hex[:10]
    async with sm() as db:
        mid = (await lh._insert(db, "matches", {
            "player1_id": lo, "player2_id": hi, "photon_room_id": room, "is_ranked": True,
            "p1_rounds_won": 5, "p2_rounds_won": 3, "winner_id": lo, "reported_by": lo,
            "ended_at": datetime.now(timezone.utc) - timedelta(hours=2)}))["id"]
        await db.commit()
    return mid, room


async def _record(sm, rid, key, room, seat, other):
    # rw SV5: the identity record's ONE stored shape check reads every key, so an empty object is a faulty
    # record and its game is marked unreadable; these tests need a record the pass reads, so a whole one
    import identity_clock_fixtures as icf
    p = json.dumps(icf.base_record())
    async with sm() as db:
        await db.execute(text(
            "INSERT INTO identity_clock_evidence (id, stable_game_key, attach_key, seat_player_id, "
            "  other_player_id, header_mod_version, payload, payload_sha256, received_at) "
            "VALUES (:id, :k, :r, :s, :o, '1.41.0', CAST(:p AS jsonb), :h, :t)"),
            {"id": rid, "k": key, "r": room, "s": seat, "o": other, "p": p, "h": dbt._sha(p),
             "t": datetime.now(timezone.utc) - timedelta(hours=2)})
        await db.commit()


async def _pass(sm, key, lo, hi, rs):
    """One run of the identity pass's per-game function, in its own transaction (as ice_games_pass)."""
    async with sm() as db:
        regs = await ice.ice_registries(db)
        out = await ice.ice_evaluate_one(db, key, lo, hi, regs, rs)
        await db.commit()
    return out


async def _rows(sm, key, lo, hi):
    async with sm() as db:
        g = (await db.execute(text(
            "SELECT records_n, finalized_at, evaluated_rev, processed_at FROM identity_clock_games "
            "WHERE stable_game_key = :k AND pair_lo = :lo AND pair_hi = :hi"),
            {"k": key, "lo": lo, "hi": hi})).mappings().first()
        f = (await db.execute(text(
            "SELECT id, rules_rev, computed_at, flag_id FROM seat_evidence_findings "
            "WHERE scope = 'game' AND dedup_key = :dk"),
            {"dk": ice.ice_dedup_key(key, lo, hi)})).mappings().all()
    return dict(g), [dict(r) for r in f]


def _ids(w, n):
    base = w.next_id[0]
    w.next_id[0] += 100
    return [base + 10 * (i + 1) for i in range(n)]


def _read(live, fid, rule):  # noqa: F811
    st, body = dbt._get(live, "findings", rule=rule, limit="100")
    assert st == 200, body
    got = [it for it in body["items"] if it["id"] == fid]
    assert len(got) == 1, [it["id"] for it in body["items"]]
    return got[0]


def _marked(it):
    return {p["steam_id"]: p["marked"] for p in it["players"]}


@pytest.fixture(scope="module")
def a_id(live, world):  # noqa: F811
    async def go():
        async with live.sm() as db:
            return str((await db.execute(text("SELECT id FROM players WHERE steam_id = :s"),
                                         {"s": S_A})).scalar())
    return live.run(go())


# -- finding 1 ---------------------------------------------------------------------------------------

def test_r2_1_live_a_final_game_written_by_the_last_evaluation_marks_the_indexed_record(live, world, a_id):  # noqa: F811
    w = world
    key = "r2ak_" + uuid.uuid4().hex[:8]
    mid, room = live.run(_game(live.sm, w.lo, w.hi))
    lo_rid, hi_rid = _ids(w, 2)
    live.run(_record(live.sm, lo_rid, key, room, w.lo, w.hi))          # the lower id: index 0 is lo's record
    live.run(_record(live.sm, hi_rid, key, room, w.hi, w.lo))
    w.rs.fire = [(R_IX, {"items": [{"seat": 0, "n": 1}]})]
    st = live.run(_pass(live.sm, key, w.lo, w.hi, w.rs))
    assert st[0] == "final" and st[1] == 1 and st[3] is True, st
    g, f = live.run(_rows(live.sm, key, w.lo, w.hi))
    # the equality of proof (b) on the rows the pass wrote: one transaction, one now()
    assert g["finalized_at"] is not None and g["evaluated_rev"] == REV and g["records_n"] == 2
    assert len(f) == 1 and f[0]["computed_at"] == g["processed_at"] and f[0]["rules_rev"] == REV
    it = _read(live, f[0]["id"], R_IX)
    lo_steam = S_A if str(w.lo) == a_id else S_B
    hi_steam = S_B if lo_steam == S_A else S_A
    assert it["about_state"] == "named" and _marked(it) == {lo_steam: True, hi_steam: False}
    # the same rows with the game row no longer final (a state no pass writes after an evaluation
    # of both seats): the finding names nobody
    async def unfinal():
        async with live.sm() as db:
            await db.execute(text("UPDATE identity_clock_games SET finalized_at = NULL WHERE stable_game_key = :k"),
                             {"k": key})
            await db.commit()
    live.run(unfinal())
    it = _read(live, f[0]["id"], R_IX)
    assert it["about_state"] == "unknown" and set(_marked(it).values()) == {None}


def test_r2_1_live_a_kept_posted_finding_after_a_lower_id_record_and_a_second_evaluation_names_nobody(
        live, world, a_id):  # noqa: F811
    w = world
    key = "r2ak_" + uuid.uuid4().hex[:8]
    mid, room = live.run(_game(live.sm, w.lo, w.hi))
    early_rid, late_rid = _ids(w, 2)
    # hi's record is stored first with the HIGHER id; the first evaluation sees it alone and posts a
    # `seat: 0` finding (naming hi's record)
    live.run(_record(live.sm, late_rid, key, room, w.hi, w.lo))
    w.rs.fire = [(R_IXP, {"items": [{"seat": 0, "n": 1}]})]
    st1 = live.run(_pass(live.sm, key, w.lo, w.hi, w.rs))
    assert st1[0] == "evaluated" and st1[1] == 1, st1
    g1, f1 = live.run(_rows(live.sm, key, w.lo, w.hi))
    assert g1["records_n"] == 1 and g1["finalized_at"] is None and f1[0]["flag_id"] is not None
    hi_steam = S_A if str(w.hi) == a_id else S_B
    lo_steam = S_B if hi_steam == S_A else S_A
    it = _read(live, f1[0]["id"], R_IXP)
    assert it["about_state"] == "named" and _marked(it) == {lo_steam: False, hi_steam: True}   # proof (a)
    # lo's record commits later with a LOWER id; the second evaluation no longer produces the finding,
    # which is kept because it was posted; the game is final now and counts two records
    live.run(_record(live.sm, early_rid, key, room, w.lo, w.hi))
    w.rs.fire = []
    st2 = live.run(_pass(live.sm, key, w.lo, w.hi, w.rs))
    assert st2[0] == "final" and st2[1] == 0, st2
    g2, f2 = live.run(_rows(live.sm, key, w.lo, w.hi))
    assert g2["records_n"] == 2 and g2["finalized_at"] is not None and g2["evaluated_rev"] == REV
    assert [r["id"] for r in f2] == [f1[0]["id"]] and f2[0]["computed_at"] != g2["processed_at"]
    it = _read(live, f2[0]["id"], R_IXP)
    assert it["about_state"] == "unknown" and _marked(it) == {lo_steam: None, hi_steam: None}
    assert it["recorded_by"] == []


def test_r2_1_live_a_not_final_game_with_one_record_marks_by_proof_a(live, world, a_id):  # noqa: F811
    w = world
    key = "r2ak_" + uuid.uuid4().hex[:8]
    mid, room = live.run(_game(live.sm, w.lo, w.hi))
    (rid,) = _ids(w, 1)
    live.run(_record(live.sm, rid, key, room, w.hi, w.lo))
    w.rs.fire = [(R_IX, {"items": [{"seat": 0, "n": 1}]})]
    st = live.run(_pass(live.sm, key, w.lo, w.hi, w.rs))
    assert st[0] == "evaluated", st
    g, f = live.run(_rows(live.sm, key, w.lo, w.hi))
    assert g["finalized_at"] is None and g["records_n"] == 1
    hi_steam = S_A if str(w.hi) == a_id else S_B
    lo_steam = S_B if hi_steam == S_A else S_A
    it = _read(live, f[0]["id"], R_IX)
    assert it["about_state"] == "named" and _marked(it) == {lo_steam: False, hi_steam: True}


def test_r2_1_live_the_no_rule_set_branch_raising_the_count_marks_nobody(live, world, a_id):  # noqa: F811
    w = world
    key = "r2ak_" + uuid.uuid4().hex[:8]
    mid, room = live.run(_game(live.sm, w.lo, w.hi))
    early_rid, late_rid = _ids(w, 2)
    live.run(_record(live.sm, late_rid, key, room, w.hi, w.lo))
    w.rs.fire = [(R_IX, {"items": [{"seat": 0, "n": 1}]})]
    assert live.run(_pass(live.sm, key, w.lo, w.hi, w.rs))[0] == "evaluated"
    live.run(_record(live.sm, early_rid, key, room, w.lo, w.hi))
    # a pass with no rule set loaded: it attaches and counts (records_n 2) and evaluates nothing
    st = live.run(_pass(live.sm, key, w.lo, w.hi, None))
    assert st[0] == "attached", st
    g, f = live.run(_rows(live.sm, key, w.lo, w.hi))
    assert g["records_n"] == 2 and g["evaluated_rev"] == REV and len(f) == 1
    it = _read(live, f[0]["id"], R_IX)
    assert it["about_state"] == "unknown" and set(_marked(it).values()) == {None}


# -- first_found_at: the page's found and last-fired times, and the naming proof beside them ----------

async def _set_first(sm, fid, at):
    async with sm() as db:
        await db.execute(text("UPDATE seat_evidence_findings SET first_found_at = :t WHERE id = :i"),
                         {"t": at, "i": fid})
        await db.commit()


def test_the_page_shows_a_findings_first_time_and_a_new_rule_set_still_names_its_player(
        live, world, a_id, monkeypatch):  # noqa: F811
    w = world
    key = "r2ak_" + uuid.uuid4().hex[:8]
    mid, room = live.run(_game(live.sm, w.lo, w.hi))
    lo_rid, hi_rid = _ids(w, 2)
    live.run(_record(live.sm, lo_rid, key, room, w.lo, w.hi))
    live.run(_record(live.sm, hi_rid, key, room, w.hi, w.lo))
    w.rs.fire = [(R_IX, {"items": [{"seat": 0, "n": 1}]})]
    assert live.run(_pass(live.sm, key, w.lo, w.hi, w.rs))[0] == "final"
    _g1, f1 = live.run(_rows(live.sm, key, w.lo, w.hi))
    # the row was first written three days ago; then another revision judges the final game again
    first = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=3)
    live.run(_set_first(live.sm, f1[0]["id"], first))
    monkeypatch.setattr(w.rs, "rev", "r0a2a0002", raising=False)
    assert live.run(_pass(live.sm, key, w.lo, w.hi, w.rs))[0] == "final"
    g2, f2 = live.run(_rows(live.sm, key, w.lo, w.hi))
    assert f2[0]["id"] == f1[0]["id"] and f2[0]["rules_rev"] == g2["evaluated_rev"] == "r0a2a0002"
    assert f2[0]["computed_at"] == g2["processed_at"] > f1[0]["computed_at"]
    # the item's found_at; its player is named still, by the proof that reads computed_at
    it = _read(live, f2[0]["id"], R_IX)
    lo_steam = S_A if str(w.lo) == a_id else S_B
    hi_steam = S_B if lo_steam == S_A else S_A
    assert datetime.fromisoformat(it["found_at"]) == first
    assert it["about_state"] == "named" and _marked(it) == {lo_steam: True, hi_steam: False}
    # the only finding of this revision: the check's last_fired, and the overview's first finding
    st, ch = dbt._get(live, "cheats")
    assert st == 200, ch
    docs = {d["rule_id"]: d for c in ch["cheats"] for d in c["checks"]}
    assert docs[R_IX]["times_fired"] == 1 and datetime.fromisoformat(docs[R_IX]["last_fired"]) == first
    st, ov = dbt._get(live, "overview")
    assert st == 200, ov
    assert datetime.fromisoformat(ov["judging"]["rules"]["first_finding_at"]) == first


# -- finding 6 ---------------------------------------------------------------------------------------

def test_r2_6_live_a_jsonb_string_holding_object_text_is_unreadable(live, world, a_id):  # noqa: F811
    w = world
    mid, room = live.run(_game(live.sm, w.lo, w.hi))
    day0 = datetime.now(timezone.utc) - timedelta(hours=2)
    inner = json.dumps({"items": [{"subject_is_lo": True, "r": 0.61, "o": 0.32}]})

    async def put():
        out = {}
        async with live.sm() as db:
            for name, expr, back in (("scalar", "to_jsonb(CAST(:d AS text))", 0),
                                     ("object", "CAST(:d AS jsonb)", 1)):
                day = (day0 - timedelta(days=back)).date().isoformat()
                out[name] = (await db.execute(text(
                    "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, "
                    "  details, computed_at, changed_at) VALUES ('sitting', 'seat', :dk, :r, :rev, :m, " + expr
                    + ", now(), now()) RETURNING id"),
                    {"dk": "%s|%s|%s" % (w.lo, w.hi, day), "r": R_SIT, "rev": REV, "m": mid,
                     "d": inner})).scalar()
            await db.commit()
            # how the driver hands the column over: the stored object as a dict, the stored string as a str
            got = dict((await db.execute(text(
                "SELECT id, details FROM seat_evidence_findings WHERE id = ANY(CAST(:ids AS bigint[]))"),
                {"ids": list(out.values())})).all())
            kinds = (await db.execute(text(
                "SELECT jsonb_typeof(details) FROM seat_evidence_findings WHERE id = :i"),
                {"i": out["scalar"]})).scalar()
        return out, got, kinds
    ids, got, kind = live.run(put())
    assert kind == "string"
    assert isinstance(got[ids["object"]], dict) and isinstance(got[ids["scalar"]], str)
    assert json.loads(got[ids["scalar"]]) == json.loads(inner)        # it holds the object's text
    it = _read(live, ids["scalar"], R_SIT)
    assert it["unreadable"] is True and it["about_state"] == "unknown" and set(_marked(it).values()) == {None}
    assert it["sentence"] == cp.UNREADABLE_SENTENCE and it["numbers"] == []
    ok = _read(live, ids["object"], R_SIT)                                                # control
    assert ok["unreadable"] is False and ok["about_state"] == "named"
