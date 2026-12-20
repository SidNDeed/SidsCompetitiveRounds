"""ORDER-R2 lane G (the game view) against a real PostgreSQL 16.

The set-up is lane C's (test_admin_cheat_page_fix_c.py): the combat lane's
case schema (every migration replayed), SEAT_EVIDENCE_TEST_PG_DSN with its
opt-out, requests through `main.app` with the session pointed at the case
engine, a page token from the module's own `mint_token` under a test key,
`X-Forwarded-Proto: https` on every request, `loaded_rules` patched to a
made-up rule set, and a statement recorder on the case engine. Each test
empties the tables it seeds first, so every figure it reads is of its own
rows. Rules, ids and levels are MADE UP; steam ids are synthetic 16-digit
ids. Live cases FAIL rather than skip unless SEAT_EVIDENCE_TEST_PG_OPTOUT=1.

Each test named test_r2_<n>_... is the proof of the review's finding on line
<n> of codex-r2/r2.out (12, 18, 22, 24, 25, 26).
"""

import asyncio
import hashlib
import json
import os
import sys
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import review_measures as rm  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402

KEY = "made-up-test-key-" + uuid.uuid4().hex
ROOT = cp.API_ROOT
S_ADMIN = "1000000000009701"
S_A, S_B, S_C, S_D, S_E = ("1000000000009711", "1000000000009712", "1000000000009713",
                           "1000000000009714", "1000000000009715")
D_ADMIN = "900000000000009701"
REV, OLD_REV = "r0r2g0001", "r0r2g0000"
LANES = ("seat", "card", "combat", "identity_clock")       # written out: the four lanes of the page


class _Rule:
    def __init__(self, **kw):
        self.id = kw["id"]
        self.scope = kw.get("scope", "combat")
        self.effect = kw.get("effect", "flag")
        self.post = kw.get("post", False)
        self.post_since = None
        self.when = kw.get("when")
        self.sitting = kw.get("sitting")
        self.show = kw.get("show", [])
        self.raw = {"line": kw.get("line", "made-up line {x}")}


def _m(name):
    return rm.Entry("measure", name)


def _cmp(measure, rel, level):
    op = rm.Entry("operator", "op.cmp", args=(("a", "expr"), ("rel", "rel"), ("b", "expr")))
    return ("op", op, [("m", _m(measure)), ("v", rel), ("v", level)])


R_ONE, R_TWO = "r0r2g0002", "r0r2g0003"
RULES = [
    _Rule(id=R_ONE, scope="combat", when=_cmp("b2.refill.made_up", "lt", 1),
          show=[("ms", _m("b2.refill.made_up"))]),
    _Rule(id=R_TWO, scope="combat", when=_cmp("b2.refill.made_up", "lt", 2),
          show=[("ms", _m("b2.refill.made_up"))]),
]


class _RS:
    rev = REV
    rules = RULES
    params = {}           # review_rules.Ruleset always sets it; the seat and card views read it

    def render_line(self, rule, items):
        return "made-up line of %s over %d item(s)" % (rule.id, len(items))


def _sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    import combat_evidence_pg as cpg
    import database
    import main
    loop = asyncio.new_event_loop()
    cmgr = cpg.case("cheatr2g")
    c, sm, _snaps = loop.run_until_complete(cmgr.__aenter__())
    mp = pytest.MonkeyPatch()
    stmts = []
    engine = sm.kw["bind"]

    def record(conn, cursor, statement, params, context, executemany):
        stmts.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    state = {"rules": ("loaded", _RS(), None)}

    async def _db():
        async with sm() as s:
            yield s
    try:
        mp.setenv("API_SECRET_KEY", KEY)
        mp.setitem(main.app.dependency_overrides, database.get_db, _db)
        mp.setattr(cp, "loaded_rules", lambda: state["rules"])
        ids = loop.run_until_complete(_make_people(sm))
        token, _exp = cp.mint_token(ids["admin"], S_ADMIN, D_ADMIN, 2)
        yield types.SimpleNamespace(run=loop.run_until_complete, sm=sm, stmts=stmts, token=token,
                                    state=state, ids=ids)
    finally:
        mp.undo()
        event.remove(engine.sync_engine, "before_cursor_execute", record)
        loop.run_until_complete(cmgr.__aexit__(None, None, None))
        loop.close()


async def _make_people(sm):
    import main
    import test_title_ladder_hooks_live as lh
    async with sm() as db:
        admin = await main.get_or_create_player(db, S_ADMIN, "Made-up admin")
        made = {s: (await main.get_or_create_player(db, s, "Made-up " + s[-1])).id
                for s in (S_A, S_B, S_C, S_D, S_E)}
        await db.commit()
        await db.execute(text("UPDATE players SET discord_id = :d WHERE id = :i"), {"d": D_ADMIN, "i": admin.id})
        await lh._insert(db, "admin_users", {"steam_id": S_ADMIN})
        await db.commit()
    # lo is the lower id: pairs are (lo, hi)
    (lo, slo), (hi, shi) = sorted([(made[S_A], S_A), (made[S_B], S_B)], key=lambda t: str(t[0]))
    return {"admin": str(admin.id), "lo": lo, "hi": hi, "slo": slo, "shi": shi,
            "c": made[S_C], "d": made[S_D], "e": made[S_E]}


async def _call(path, token, **params):
    import httpx
    import main
    h = {"X-Forwarded-Proto": "https", cp.TOKEN_HEADER: token}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as client:
        r = await client.get(path, params=params, headers=h)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


def _ask(live, read, **params):
    return live.run(_call(ROOT + "/" + read, live.token, **params))


def _get(live, read, **params):
    st, body = _ask(live, read, **params)
    assert st == 200, (read, params, body)
    return body


# -- seeding ----------------------------------------------------------------------------------------

_TABLES = ("seat_evidence_findings", "flagged_matches", "seat_evidence_games", "card_games", "combat_games",
           "identity_clock_games", "seat_evidence", "card_evidence", "combat_evidence",
           "identity_clock_evidence", "review_seen", "review_cursor", "review_sitting_dirty", "matches")
EVIDENCE = {"seat": "seat_evidence", "card": "card_evidence", "combat": "combat_evidence",
            "identity_clock": "identity_clock_evidence"}
GAMES = {"seat": "seat_evidence_games", "card": "card_games", "combat": "combat_games",
         "identity_clock": "identity_clock_games"}
EXTRA = {"seat": ("header_mod_version", "'1.41.0'"), "identity_clock": ("header_mod_version", "'1.41.0'"),
         "card": ("deal_profile", "'made_up'"), "combat": None}


class Seed:
    def __init__(self, live):
        self.live = live
        self.lo, self.hi = live.ids["lo"], live.ids["hi"]
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.ended = self.now - timedelta(hours=2)
        self.n = 0
        live.run(self._clean())

    async def _clean(self):
        async with self.live.sm() as db:
            for t in _TABLES:
                await db.execute(text("DELETE FROM %s" % t))
            await db.commit()

    def _do(self, sql, binds):
        async def go():
            async with self.live.sm() as db:
                r = await db.execute(text(sql), binds)
                out = r.scalar() if r.returns_rows else None
                await db.commit()
                return out
        return self.live.run(go())

    def room(self):
        self.n += 1
        return "r2groom_%d_%s" % (self.n, uuid.uuid4().hex[:6])

    def match(self, room=None, p1=None, p2=None, ended=None):
        return str(self._do(
            "INSERT INTO matches (player1_id, player2_id, photon_room_id, is_ranked, p1_rounds_won, "
            " p2_rounds_won, winner_id, reported_by, ended_at) "
            "VALUES (:a, :b, :r, true, 5, 3, :a, :a, :e) RETURNING id",
            {"a": p1 or self.lo, "b": p2 or self.hi, "r": room or self.room(), "e": ended or self.ended}))

    def rec(self, lane, key, room, seat, other, received=None):
        p = json.dumps({"made_up": key})
        extra = EXTRA[lane]
        col, val = ((", " + extra[0], ", " + extra[1]) if extra else ("", ""))
        self._do("INSERT INTO %s (stable_game_key, attach_key, seat_player_id, other_player_id%s, payload, "
                 " payload_sha256, received_at) VALUES (:k, :r, :s, :o%s, CAST(:p AS jsonb), :h, :t)"
                 % (EVIDENCE[lane], col, val),
                 {"k": key, "r": room, "s": seat, "o": other, "p": p, "h": _sha(p), "t": received or self.ended})

    def game(self, lane, key, mid, rev=REV, lo=None, hi=None):
        self._do("INSERT INTO %s (stable_game_key, pair_lo, pair_hi, match_id, processed_at, finalized_at, "
                 " evaluated_rev) VALUES (:k, :lo, :hi, :m, :t, :t, :rev)" % GAMES[lane],
                 {"k": key, "lo": lo or self.lo, "hi": hi or self.hi, "m": mid, "t": self.now, "rev": rev})

    def finding(self, rule, mid, dedup, rev=REV, flag=None):
        return int(self._do(
            "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, "
            " details, computed_at, changed_at, flag_id) "
            "VALUES ('game', 'seat', :dk, :r, :rev, :m, CAST(:d AS jsonb), :t, :t, :f) RETURNING id",
            {"dk": dedup, "r": rule, "rev": rev, "m": mid, "d": json.dumps({"items": [{"ms": 0}]}),
             "t": self.now, "f": flag}))

    def flag(self, mid):
        import test_title_ladder_hooks_live as lh

        async def go():
            async with self.live.sm() as db:
                row = await lh._insert(db, "flagged_matches", {
                    "match_id": mid, "player_steam_ids": [self.live.ids["slo"], self.live.ids["shi"]],
                    "flag_reason": "made_up_reason", "created_at": self.now})
                await db.commit()
                return str(row["id"])
        return self.live.run(go())


def _lane_records(col):
    return {lane: col["lanes"][lane]["record"] for lane in LANES}


def _col(body, steam):
    return next(c for c in body["columns"] if c["player"]["steam_id"] == steam)


def _view_rules(node, out):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "findings" and isinstance(v, list):
                out += [x.get("rule_id") for x in v if isinstance(x, dict)]
            else:
                _view_rules(v, out)
    elif isinstance(node, list):
        for x in node:
            _view_rules(x, out)
    return out


# -- 24: a record counts for the game its lane attaches it to ---------------------------------------

def test_r2_24_a_record_counts_only_for_the_game_its_lane_attaches_it_to(live):
    # two games share room R, player order A/B and B/A; every lane's records of the pair in room R
    # are attached by their game rows to the FIRST game (the lane's rule: the earliest ranked game
    # of the records' attach keys and pair). The second game holds none of them, in the columns and
    # in the overview coverage.
    s = Seed(live)
    room = s.room()
    first = s.match(room=room, p1=s.lo, p2=s.hi, ended=s.now - timedelta(hours=3))
    second = s.match(room=room, p1=s.hi, p2=s.lo, ended=s.now - timedelta(hours=2))
    for lane in LANES:
        key = "r2g24_%s" % lane
        s.rec(lane, key, room, s.lo, s.hi)
        s.rec(lane, key, room, s.hi, s.lo)
        s.game(lane, key, first)
    g2 = _get(live, "game", match_id=second)
    for col in g2["columns"]:
        assert _lane_records(col) == {lane: False for lane in LANES}, col["player"]
    g1 = _get(live, "game", match_id=first)                               # control: the attached game
    for col in g1["columns"]:
        assert _lane_records(col) == {lane: True for lane in LANES}, col["player"]
    cov = _get(live, "overview")["coverage"]["30"]
    assert cov["games"] == 2
    for lane in LANES:
        assert (cov["lanes"][lane]["one"], cov["lanes"][lane]["both"]) == (1, 1), (lane, cov["lanes"][lane])


def test_r2_24_a_record_under_another_attach_key_is_not_the_games_control(live):
    # the lane's game row names this game, but the record's own attach key is another room: the lane
    # never evaluates it against this game (seat_evidence.attached_records), so it is not this game's
    s = Seed(live)
    room = s.room()
    mid = s.match(room=room)
    for lane in LANES:
        key = "r2g24b_%s" % lane
        s.rec(lane, key, room, s.lo, s.hi)
        s.rec(lane, key, "r2g_other_room", s.hi, s.lo)
        s.game(lane, key, mid)
    g = _get(live, "game", match_id=mid)
    assert _lane_records(_col(g, live.ids["slo"])) == {lane: True for lane in LANES}
    assert _lane_records(_col(g, live.ids["shi"])) == {lane: False for lane in LANES}
    cov = _get(live, "overview")["coverage"]["30"]
    for lane in LANES:
        assert (cov["lanes"][lane]["one"], cov["lanes"][lane]["both"]) == (1, 0), lane


# -- 25: the row limit of a game's records is per participant ---------------------------------------

def test_r2_25_many_records_of_one_player_hide_no_record_of_the_other(live):
    s = Seed(live)
    room = s.room()
    mid = s.match(room=room)
    # ten newer identity records of lo under ten keys, one older record of hi under its own key
    for i in range(10):
        key = "r2g25_%02d" % i
        s.rec("identity_clock", key, room, s.lo, s.hi, received=s.now - timedelta(minutes=10 + i))
        s.game("identity_clock", key, mid)
    s.rec("identity_clock", "r2g25_hi", room, s.hi, s.lo, received=s.now - timedelta(hours=1))
    s.game("identity_clock", "r2g25_hi", mid)
    g = _get(live, "game", match_id=mid)
    hi_lane = _col(g, live.ids["shi"])["lanes"]["identity_clock"]
    lo_lane = _col(g, live.ids["slo"])["lanes"]["identity_clock"]
    assert hi_lane["record"] is True, hi_lane
    assert (hi_lane.get("records_total"), len(hi_lane.get("records") or []), hi_lane.get("records_not_shown")) \
        == (1, 1, 0), hi_lane
    assert (lo_lane.get("records_total"), len(lo_lane.get("records") or []), lo_lane.get("records_not_shown")) \
        == (10, 8, 2), lo_lane
    # the newest first, and the single fields are the newest record's
    times = [r["received_at"] for r in lo_lane["records"]]
    assert times == sorted(times, reverse=True) and lo_lane["received_at"] == times[0]
    # a lane with no record: nothing arrived, total zero
    seat = _col(g, live.ids["shi"])["lanes"]["seat"]
    assert seat["record"] is False and seat.get("records_total") == 0 and seat.get("records") == []


# -- 26: judged under the loaded rule set -----------------------------------------------------------

def test_r2_26_progress_of_an_older_rule_set_is_not_judged_under_the_loaded_one(live):
    s = Seed(live)
    mid = s.match()
    s.game("seat", "r2g26_seat", mid, rev=REV)
    s.game("card", "r2g26_card", mid, rev=OLD_REV)
    s.game("combat", "r2g26_combat", mid, rev=None)
    g = _get(live, "game", match_id=mid)
    assert g.get("judged_lanes") == {
        "seat": {"judged_this_rule_set": True, "judged_rev": REV},
        "card": {"judged_this_rule_set": False, "judged_rev": OLD_REV},
        "combat": {"judged_this_rule_set": False, "judged_rev": None},
        "identity_clock": {"judged_this_rule_set": False, "judged_rev": None}}, g.get("judged_lanes")
    assert g["judged"]["card"]["rev"] == OLD_REV and g["judged"]["combat"] is None   # existing keys as before
    saved = live.state["rules"]
    live.state["rules"] = ("absent", None, "no rule set")
    try:
        g = _get(live, "game", match_id=mid)
    finally:
        live.state["rules"] = saved
    assert {l: v["judged_this_rule_set"] for l, v in g["judged_lanes"].items()} == {l: False for l in LANES}
    assert g["judged_lanes"]["seat"]["judged_rev"] == REV and g["judged_lanes"]["card"]["judged_rev"] == OLD_REV


# -- 12: every finding shown has this game's id ---------------------------------------------------

def test_r2_12_a_view_shows_no_finding_whose_stored_match_is_another_game(live):
    # key K and the pair were attached to game A, which posted a finding (flagged, so it survives);
    # K and the pair now attach to game B. B's answer counts B's findings only; its seat view lists
    # the findings under K's finding key, and must show only those whose stored match id is B.
    s = Seed(live)
    room_a, room_b = s.room(), s.room()
    a = s.match(room=room_a, ended=s.now - timedelta(hours=3))
    b = s.match(room=room_b, ended=s.now - timedelta(hours=2))
    key = "r2g12key"
    s.rec("seat", key, room_b, s.lo, s.hi)        # one record: the seat view renders it with a made-up payload
    s.game("seat", key, b)
    dedup = "%s|%s|%s" % (key, s.lo, s.hi)
    s.finding(R_ONE, a, dedup, flag=s.flag(a))
    body = _get(live, "game", match_id=b, full="1")
    assert body["findings_total"] == 0
    seat = body["views"]["seat"]["games"]
    assert [x["match_id"] for x in seat] == [b], seat
    assert _view_rules(body["views"], []) == [], _view_rules(body["views"], [])
    # control: a finding stored with B's id under the same key is counted and shown
    s.finding(R_TWO, b, dedup)
    body = _get(live, "game", match_id=b, full="1")
    assert body["findings_total"] == 1
    assert _view_rules(body["views"], []) == [R_TWO]


# -- 18: a time-out inside a full view is 503 ------------------------------------------------------

def test_r2_18_a_statement_cut_inside_a_full_view_is_503_cheat_page_slow(live, monkeypatch):
    import card_evidence

    async def slow(db, **kw):
        await db.execute(text("SELECT pg_sleep(2)"))
        return {"games": []}
    monkeypatch.setattr(cp, "CP_STATEMENT_TIMEOUT_MS", 300)
    monkeypatch.setattr(card_evidence, "admin_view", slow)
    s = Seed(live)
    mid = s.match()
    st, body = _ask(live, "game", match_id=mid, full="1")
    assert (st, body) == (503, {"detail": "cheat_page_slow"}), (st, body)


def test_r2_18_another_error_inside_a_view_is_still_that_views_error_control(live, monkeypatch):
    import card_evidence

    async def broken(db, **kw):
        raise RuntimeError("made-up failure")
    monkeypatch.setattr(card_evidence, "admin_view", broken)
    s = Seed(live)
    mid = s.match()
    body = _get(live, "game", match_id=mid, full="1")
    assert body["views"]["card"] == {"error": "RuntimeError"}
    assert "error" not in body["views"]["seat"]


# -- 22: one request deadline; a bounded full view -------------------------------------------------

def test_r2_22_a_full_view_whose_statements_pass_the_request_deadline_is_503(live, monkeypatch):
    import seat_evidence

    async def many(db, **kw):
        for _ in range(6):                      # each well inside the statement limit
            await db.execute(text("SELECT pg_sleep(0.15)"))
        return {"games": []}
    monkeypatch.setattr(cp, "CP_REQUEST_MS", 400, raising=False)
    monkeypatch.setattr(seat_evidence, "admin_view", many)
    s = Seed(live)
    mid = s.match()
    st, body = _ask(live, "game", match_id=mid, full="1")
    assert (st, body) == (503, {"detail": "cheat_page_slow"}), (st, body)


def test_r2_22_every_read_statement_is_held_to_the_request_deadline(live, monkeypatch):
    Seed(live)
    assert _ask(live, "overview")[0] == 200                              # control: the module's deadline
    monkeypatch.setattr(cp, "CP_REQUEST_MS", 0, raising=False)
    for read in ("overview", "cheats", "findings", "players"):
        st, body = _ask(live, read)
        assert (st, body) == (503, {"detail": "cheat_page_slow"}), (read, st, body)


def _statements(live, **params):
    n = len(live.stmts)
    body = _get(live, "game", **params)
    return len(live.stmts) - n, body


def test_r2_22_a_full_view_sends_the_same_number_of_statements_for_any_number_of_keys(live):
    # the review's case: N combat keys of one pair each, all attached to the game
    s = Seed(live)
    counts, views = {}, {}
    for n in (6, 12):
        room = s.room()
        mid = s.match(room=room)
        for i in range(n):
            key = "r2g22_%d_%02d" % (n, i)
            s.rec("combat", key, room, s.lo, s.hi)
            s.game("combat", key, mid)
        counts[n], body = _statements(live, match_id=mid, full="1")
        views[n] = body["views"]["combat"]
    print("STATEMENTS OF A FULL GAME READ:", counts)
    assert counts[6] == counts[12], counts
    for n, combat in views.items():
        assert (combat.get("keys_total"), combat.get("keys_cut")) == (n, True), (n, combat.get("keys_total"))
        assert len(combat["games"]) == 4                  # CP_FULL_KEYS keys followed, written out


def test_r2_22_a_key_shared_with_more_pairs_than_the_bound_is_cut(live):
    s = Seed(live)
    room = s.room()
    mid = s.match(room=room)
    key = "r2g22shared"
    s.rec("seat", key, room, s.lo, s.hi)
    c, d, e = live.ids["c"], live.ids["d"], live.ids["e"]
    for seat, other in ((c, d), (d, e), (e, c)):          # three more pairs under the same key
        s.rec("seat", key, "r2g_elsewhere", seat, other)
    s.game("seat", key, mid)
    body = _get(live, "game", match_id=mid, full="1")
    seat_view = body["views"]["seat"]
    assert (seat_view.get("keys_total"), seat_view.get("keys_cut")) == (1, True), seat_view
    assert seat_view["games"] == []
    # control: a key of this pair alone is followed and not cut
    room2 = s.room()
    mid2 = s.match(room=room2)
    s.rec("seat", "r2g22alone", room2, s.lo, s.hi)
    s.game("seat", "r2g22alone", mid2)
    seat2 = _get(live, "game", match_id=mid2, full="1")["views"]["seat"]
    assert (seat2.get("keys_total"), seat2.get("keys_cut")) == (1, False), seat2
    assert [x["match_id"] for x in seat2["games"]] == [mid2]


# -- 22 (i), lane G2: the overview's first-finding read is held to the deadline --------------------

def test_r2_22_g2_an_overview_past_the_deadline_before_its_first_finding_read_sends_it_not(live, monkeypatch):
    last_pass = "max(processed_at) at FROM"                       # written out: LAST_PASS_SQL's text
    first_finding = "SELECT min(computed_at) FROM seat_evidence_findings"
    Seed(live)
    n = len(live.stmts)
    _get(live, "overview")                                        # control: the statement is sent at all
    assert sum(first_finding in s for s in live.stmts[n:]) == 1, live.stmts[n:]
    start = [len(live.stmts)]

    def clock():                                                  # 16 s pass once LAST_PASS has been sent
        return 1000.0 + (16.0 if any(last_pass in s for s in live.stmts[start[0]:]) else 0.0)
    monkeypatch.setattr(cp, "_cp_clock", clock)
    st, body = _ask(live, "overview")
    sent = live.stmts[start[0]:]
    assert (st, body) == (503, {"detail": "cheat_page_slow"}), (st, body)
    at = [i for i, s in enumerate(sent) if last_pass in s]
    assert len(at) == 1, sent
    assert not any(first_finding in s for s in sent), sent
    assert sent[at[0] + 1:] == [], sent[at[0] + 1:]               # no statement after the deadline passed
