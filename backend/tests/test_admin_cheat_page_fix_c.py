"""ORDER-5 lane C: every number of the cheat page names its own base (law 3,
C1-C8 and law 4 in SQL), against a real PostgreSQL 16.

The set-up is builder P's (test_admin_cheat_page_db.py): the combat lane's
case schema (every migration replayed), SEAT_EVIDENCE_TEST_PG_DSN with its
opt-out, each read called as the tab's door calls it, for an admin it has
already verified (cheat_page_direct), in a session of the case engine,
`loaded_rules` patched to a made-up rule set. Each test empties the tables it seeds first, so every
figure it reads is of its own rows. Rules, ids and levels are MADE UP; steam
ids are synthetic 16-digit ids. Live cases FAIL rather than skip unless
SEAT_EVIDENCE_TEST_PG_OPTOUT=1.

Each test named test_r1_<n>_... is the proof of the review's finding on line
<n> of codex-r1/r1.out; test_c8_... is the integrator's C8.
"""

import asyncio
import hashlib
import json
import os
import re
import sys
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, text

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp
import cp_active  # noqa: E402
import rule_cheat_fixture  # noqa: E402
import cheat_page_direct  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import seat_evidence_pg as sp  # noqa: E402

S_ADMIN, S_A, S_B, S_C = "1000000000009401", "1000000000009411", "1000000000009412", "1000000000009413"
D_ADMIN = "900000000000009401"
REV, OLD_REV = "r0cfc0001", "r0cfc0000"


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


R_COMBAT, R_SEAT, R_SIT, R_NOTE, R_PLUG = "r0cfc0002", "r0cfc0003", "r0cfc0006", "r0cfc0007", "r0cfc0005"
R_GONE = "r0cfcffff"          # stored under the loaded revision, not in the loaded set

RULES = [
    _Rule(id=R_COMBAT, scope="combat", when=_cmp("b2.refill.made_up", "lt", 1),
          show=[("ms", _m("b2.refill.made_up"))]),
    _Rule(id=R_SEAT, scope="identity", when=_cmp("ic.seat.gdig_not_ok", "gt", 0),
          show=[("seat", _m("ic.seat.index")), ("n", _m("ic.seat.gdig_not_ok"))]),
    _Rule(id=R_PLUG, scope="identity", when=_cmp("ic.seat.plug_names", "ne", 0),
          show=[("plugins", _m("ic.seat.plug_names"))]),
    _Rule(id=R_SIT, scope="sitting",
          sitting=cp_active.sit_spec(["pop.reporter_is_player"]),
          show=[("r", "rate"), ("o", "own_rate")]),
    _Rule(id=R_NOTE, scope="combat", effect="note", when=_cmp("b5.contact.since_ms", "lt", 1)),
]


# round rx: each check is filed under the cheat its author declared (rule_cheat, migration 447)
DECLARED = [(REV, R_COMBAT, "instant_reload"), (REV, R_SEAT, "modified_client"), (REV, R_PLUG, "modified_client"),
            (REV, R_SIT, "aimbot"), (REV, R_NOTE, "auto_block")]

class _RS:
    rev = REV
    rules = RULES

    def render_line(self, rule, items):
        return "made-up line of %s over %d item(s)" % (rule.id, len(items))


def _sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


@pytest.fixture(scope="module")
def live():
    sp.require_live_pg()
    import combat_evidence_pg as cpg
    loop = asyncio.new_event_loop()
    cmgr = cpg.case("cheatfixc")
    c, sm, _snaps = loop.run_until_complete(cmgr.__aenter__())
    mp = pytest.MonkeyPatch()
    stmts = []
    engine = sm.kw["bind"]

    def record(conn, cursor, statement, params, context, executemany):
        stmts.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record)
    state = {"rules": ("loaded", _RS(), None)}
    try:
        cp_active.use(mp, lambda: state["rules"])
        ids = loop.run_until_complete(_make_people(sm))
        loop.run_until_complete(rule_cheat_fixture.declare(sm, DECLARED))
        yield types.SimpleNamespace(run=loop.run_until_complete, sm=sm, stmts=stmts,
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
        made = [(await main.get_or_create_player(db, s, "Made-up " + n)).id
                for s, n in ((S_A, "A"), (S_B, "B"), (S_C, "C"))]
        await db.commit()
        await db.execute(text("UPDATE players SET discord_id = :d WHERE id = :i"), {"d": D_ADMIN, "i": admin.id})
        await lh._insert(db, "admin_users", {"steam_id": S_ADMIN})
        await db.commit()
    by_steam = dict(zip((S_A, S_B, S_C), made))
    # lo is the lower id: sitting keys and pairs are (lo, hi)
    (lo, slo), (hi, shi) = sorted([(by_steam[S_A], S_A), (by_steam[S_B], S_B)], key=lambda t: str(t[0]))
    return {"admin": str(admin.id), "lo": lo, "hi": hi, "slo": slo, "shi": shi, "c": by_steam[S_C]}


def _get(live, read, **params):
    st, body = live.run(cheat_page_direct.call(live.sm, read, S_ADMIN, **params))
    assert st == 200, (read, params, body)
    return body


# -- seeding ----------------------------------------------------------------------------------------

_TABLES = ("seat_evidence_findings", "flagged_matches", "seat_evidence_games", "card_games", "combat_games",
           "identity_clock_games", "seat_evidence", "card_evidence", "combat_evidence",
           "identity_clock_evidence", "review_seen", "review_cursor", "review_sitting_dirty", "matches")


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

    def match(self, ranked=True, invalid=False, ended=None, p1=None, p2=None, room=None):
        self.n += 1
        return str(self._do(
            "INSERT INTO matches (player1_id, player2_id, photon_room_id, is_ranked, p1_rounds_won, "
            " p2_rounds_won, winner_id, reported_by, ended_at, invalidated_at) "
            "VALUES (:a, :b, :r, :k, 5, 3, :a, :a, :e, :i) RETURNING id",
            {"a": p1 or self.lo, "b": p2 or self.hi, "r": room or "cfcroom_%d_%s" % (self.n, uuid.uuid4().hex[:6]),
             "k": ranked, "e": ended or self.ended, "i": self.now if invalid else None}))

    def finding(self, rule, mid, items, scope="game", domain="combat", dedup=None, rev=REV, flag=None,
                computed=None):
        self.n += 1
        return int(self._do(
            "INSERT INTO seat_evidence_findings (scope, domain, dedup_key, rule_id, rules_rev, match_id, "
            " details, computed_at, changed_at, flag_id) "
            "VALUES (:sc, :dom, :dk, :r, :rev, :m, CAST(:d AS jsonb), :t, :t, :f) RETURNING id",
            {"sc": scope, "dom": domain, "dk": dedup or "combat cfc%d|%s|%s" % (self.n, self.lo, self.hi),
             "r": rule, "rev": rev, "m": mid, "d": json.dumps({"items": items}), "t": computed or self.now,
             "f": flag}))

    def not_covered(self):
        """Every game stored so far is reported by somebody else: the sitting check's filter admits none of them."""
        self._do("UPDATE matches SET reported_by = :c", {"c": self.live.ids["c"]})

    def sitting(self, mid, subject_is_lo, day):
        return self.finding(R_SIT, mid, [{"subject_is_lo": subject_is_lo, "r": 0.6, "o": 0.3}],
                            scope="sitting", domain="seat", dedup="%s|%s|%s" % (self.lo, self.hi, day))

    def progress(self, table, mid, rev):
        self.n += 1
        self._do("INSERT INTO %s (stable_game_key, pair_lo, pair_hi, match_id, processed_at, finalized_at, "
                 " evaluated_rev) VALUES (:k, :lo, :hi, :m, :t, :t, :rev)" % table,
                 {"k": "cfcg%d" % self.n, "lo": self.lo, "hi": self.hi, "m": mid, "t": self.now, "rev": rev})

    def flag(self, mid, steams):
        import test_title_ladder_hooks_live as lh     # builder P's way: it fills the ORM table's columns

        async def go():
            async with self.live.sm() as db:
                row = await lh._insert(db, "flagged_matches", {"match_id": mid, "player_steam_ids": steams,
                                                               "flag_reason": "made_up_reason",
                                                               "created_at": self.now})
                await db.commit()
                return str(row["id"])
        return self.live.run(go())

    def ident(self, key, room, seat, other):
        p = json.dumps({})
        self._do("INSERT INTO identity_clock_evidence (stable_game_key, attach_key, seat_player_id, "
                 " other_player_id, header_mod_version, payload, payload_sha256, received_at) "
                 "VALUES (:k, :r, :s, :o, '1.41.0', CAST(:p AS jsonb), :h, :t)",
                 {"k": key, "r": room, "s": seat, "o": other, "p": p, "h": _sha(p), "t": self.ended})

    def ident_game(self, key, mid, n, rev=REV):
        self._do("INSERT INTO identity_clock_games (stable_game_key, pair_lo, pair_hi, match_id, records_n, "
                 " processed_at, finalized_at, evaluated_rev) VALUES (:k, :lo, :hi, :m, :n, :t, :t, :rev)",
                 {"k": key, "lo": self.lo, "hi": self.hi, "m": mid, "n": n, "t": self.now, "rev": rev})

    def indexed_game(self, key, seat_index):
        """A game with both identity records (lo's first) and a `seat` finding
        naming the record at `seat_index`."""
        room = "cfcidroom_%s" % uuid.uuid4().hex[:8]
        mid = self.match(room=room)
        self.ident(key, room, self.lo, self.hi)
        self.ident(key, room, self.hi, self.lo)
        self.ident_game(key, mid, 2)
        fid = self.finding(R_SEAT, mid, [{"seat": seat_index, "n": 1}], domain="seat",
                           dedup="identity %s|%s|%s" % (key, self.lo, self.hi))
        return mid, fid


def _docs(ch):
    return {d["rule_id"]: d for c in ch["cheats"] for d in c["checks"]}


def _cheat_of(ch, rule_id):
    return next(c for c in ch["cheats"] if any(d["rule_id"] == rule_id for d in c["checks"]))


# -- C1 (24, and builder P's casual / invalidated observation) ----------------------------------------

def test_r1_24_invalidated_and_casual_games_are_in_no_figure(live):
    s = Seed(live)
    bad1, bad2 = s.match(invalid=True), s.match(invalid=True)
    casual = s.match(ranked=False)
    good = s.match()
    s.progress("combat_games", good, REV)
    for mid in (bad1, bad2, casual):
        s.finding(R_COMBAT, mid, [{"ms": 0}])
    ch = _get(live, "cheats")
    d = _docs(ch)[R_COMBAT]
    assert (d["games_judged_this_rule_set"], d["times_fired"], d["games_fired"], d["rate_pct"]) == (1, 0, 0, 0.0)
    assert sum(d["daily"]) == 0
    other = _cheat_of(ch, R_COMBAT)
    assert (other["games_fired"], other["findings"]) == (0, 0)
    assert ch["games_ended"] == 1
    assert _get(live, "findings")["items"] == []
    pl = _get(live, "player", id=live.ids["slo"])
    assert pl["games_played"] == 1 and pl["findings"] == [] and pl["findings_total"] == 0
    assert _get(live, "players")["players"] == []
    ov = _get(live, "overview")
    assert sum(x["findings"] for x in ov["days"]) == 0 and sum(x["games_ended"] for x in ov["days"]) == 1
    # control: the same finding on the valid game is counted everywhere
    s.finding(R_COMBAT, good, [{"ms": 0}])
    d = _docs(_get(live, "cheats"))[R_COMBAT]
    assert (d["times_fired"], d["games_fired"], d["rate_pct"]) == (1, 1, 100.0)
    assert len(_get(live, "findings")["items"]) == 1


# -- C2 (25) -----------------------------------------------------------------------------------------

# The games of a sitting check are the games its own conditions admit now: test_sitting_base_db.py.


# -- C1 (26): the rate's base and every judged count are of the loaded revision ----------------------

def test_r1_26_rate_divides_by_games_judged_under_the_loaded_revision(live):
    s = Seed(live)
    fired = s.match()
    s.progress("combat_games", fired, REV)
    s.finding(R_COMBAT, fired, [{"ms": 0}])
    for _ in range(4):
        s.progress("combat_games", s.match(), OLD_REV)
    d = _docs(_get(live, "cheats"))[R_COMBAT]
    assert (d["games_judged"], d["games_judged_this_rule_set"], d["games_fired"]) == (1, 1, 1)
    assert d["rate_pct"] == 100.0


def test_r1_26_every_judged_count_names_the_loaded_revision(live):
    s = Seed(live)
    a, b = s.match(), s.match()
    s.progress("combat_games", a, REV)
    s.progress("combat_games", b, OLD_REV)
    ov = _get(live, "overview")
    assert sum(x["judged"]["combat"] for x in ov["days"]) == 1
    assert ov["coverage"]["30"]["lanes"]["combat"]["judged"] == 1
    pl = _get(live, "player", id=live.ids["slo"])
    assert pl["games_played"] == 2 and pl["games_judged"]["combat"] == 1
    ch = _get(live, "cheats")
    assert ch["games_judged"]["combat"] == 2 and ch["games_judged_this_rule_set"]["combat"] == 1


# -- C1 (30, 31) and law 4 (40) -----------------------------------------------------------------------

def test_r1_30_a_rule_outside_the_loaded_set_counts_alike_in_games_and_findings(live):
    # the finding of a rule id outside the loaded set stands in Unlabelled's findings (round rx: nobody
    # declared a cheat for it); since builder Z5 it counts no game there, because a cheat's games_fired
    # counts only games in a check's own base and that rule id is no check of the row (test_z5_a)
    s = Seed(live)
    s.finding(R_GONE, s.match(), [{"ms": 0}])
    cheats = {c["key"]: c for c in _get(live, "cheats")["cheats"]}
    assert (cheats["unlabelled"]["games_fired"], cheats["unlabelled"]["findings"]) == (0, 1)
    assert cheats["other"]["findings"] == 0


def _recorder(monkeypatch):
    seen = []
    real = cp._cp_rows

    async def rec(db, sql, params=None):
        rows = await real(db, sql, params)
        seen.append((sql, rows))
        return rows
    monkeypatch.setattr(cp, "_cp_rows", rec)
    return seen


def test_r1_31_cheat_totals_come_from_the_rows_of_the_check_figures(live, monkeypatch):
    s = Seed(live)
    s.finding(R_COMBAT, s.match(), [{"ms": 0}])
    seen = _recorder(monkeypatch)
    ch = _get(live, "cheats")
    finding_reads = [(sql, rows) for sql, rows in seen if "seat_evidence_findings" in sql and rows]
    holders = [rows for _sql, rows in finding_reads if any(r.get("kind") == "cheat" for r in rows)]
    assert len(holders) == 1, [sql[:60] for sql, _r in finding_reads]
    kinds = {(r["kind"], r["k"]) for r in holders[0]}
    assert ("rule", R_COMBAT) in kinds and ("cheat", _cheat_of(ch, R_COMBAT)["key"]) in kinds


def test_r1_40_cheats_returns_no_row_per_rule_and_game(live, monkeypatch):
    s = Seed(live)
    for _ in range(12):
        mid = s.match()
        s.progress("combat_games", mid, REV)         # each game is in the check's base (item C)
        s.finding(R_COMBAT, mid, [{"ms": 0}])
    seen = _recorder(monkeypatch)
    d = _docs(_get(live, "cheats"))[R_COMBAT]
    assert d["games_fired"] == 12
    big = [(sql[:60], len(rows)) for sql, rows in seen if len(rows) >= 12]
    assert big == []


def test_z3_c_games_fired_counts_only_games_of_the_checks_own_base(live):
    # ORDER-5Z item C: a rate never passes 100. A finding of the loaded rule set on a game that its
    # check's base does not hold (the lane's progress row carries another revision, no revision, or
    # there is no row) is out of games_fired and rate_pct, and still in times_fired and the findings read.
    s = Seed(live)
    judged = s.match()
    s.progress("combat_games", judged, REV)
    s.finding(R_COMBAT, judged, [{"ms": 0}])
    other_rev = s.match()
    s.progress("combat_games", other_rev, OLD_REV)
    s.finding(R_COMBAT, other_rev, [{"ms": 0}])
    no_rev = s.match()
    s.progress("combat_games", no_rev, None)
    s.finding(R_COMBAT, no_rev, [{"ms": 0}])
    s.finding(R_COMBAT, s.match(), [{"ms": 0}])     # no progress row at all
    # the sitting check covers the games its own conditions admit (here: the reporter is a player): only `seen`
    s.not_covered()
    seen = s.match()
    s.sitting(seen, True, "2026-11-05")
    s.sitting(judged, True, "2026-11-06")            # judged in the combat lane, not covered by the sitting check
    docs = _docs(_get(live, "cheats"))
    d = docs[R_COMBAT]
    assert (d["games_judged_this_rule_set"], d["times_fired"], d["games_fired"], d["rate_pct"]) == (1, 4, 1, 100.0)
    d = docs[R_SIT]
    assert (d["games_judged_this_rule_set"], d["times_fired"], d["games_fired"], d["rate_pct"]) == (1, 2, 1, 100.0)
    assert len(_get(live, "findings")["items"]) == 6
    # control: once the other three games are judged under the loaded revision, they count
    s._do("UPDATE combat_games SET evaluated_rev = :r", {"r": REV})
    s.progress("combat_games", next(it["game"]["match_id"] for it in _get(live, "findings", rule=R_COMBAT)["items"]
                                    if it["game"]["match_id"] not in (judged, other_rev, no_rev)), REV)
    d = _docs(_get(live, "cheats"))[R_COMBAT]
    assert (d["games_judged_this_rule_set"], d["times_fired"], d["games_fired"], d["rate_pct"]) == (4, 4, 4, 100.0)


def test_z5_a_cheats_games_fired_stays_inside_its_checks_bases(live):
    # Builder Z5: a game counts in a cheat's games_fired exactly when it counts in the games_fired of at
    # least one of the cheat's checks, each in its own base. A loaded-revision finding on a game whose
    # progress row carries another revision, or on a game with no progress row, is out of the cheat's
    # games_fired and still in its findings. A note check's games_fired is null: it counts no game.
    s = Seed(live)
    judged = s.match()
    s.progress("combat_games", judged, REV)
    s.finding(R_COMBAT, judged, [{"ms": 0}])
    other_rev = s.match()
    s.progress("combat_games", other_rev, OLD_REV)
    s.finding(R_COMBAT, other_rev, [{"ms": 0}])
    no_row = s.match()
    s.finding(R_COMBAT, no_row, [{"ms": 0}])
    noted = s.match()
    s.progress("combat_games", noted, REV)
    s.finding(R_NOTE, noted, [{"ms": 0}])
    ch = _get(live, "cheats")
    d = _docs(ch)[R_COMBAT]
    assert (d["times_fired"], d["games_fired"]) == (3, 1)
    c = _cheat_of(ch, R_COMBAT)
    assert c["key"] == "instant_reload" and [k["rule_id"] for k in c["checks"]] == [R_COMBAT]
    assert (c["games_fired"], c["findings"]) == (1, 3)
    n = _cheat_of(ch, R_NOTE)
    assert n["key"] == "auto_block" and [k["rule_id"] for k in n["checks"]] == [R_NOTE]
    assert _docs(ch)[R_NOTE]["games_fired"] is None
    assert (n["games_fired"], n["findings"]) == (0, 1)
    # control: once the two games are judged under the loaded revision, the cheat counts all three
    s._do("UPDATE combat_games SET evaluated_rev = :r", {"r": REV})
    s.progress("combat_games", no_row, REV)
    c = _cheat_of(_get(live, "cheats"), R_COMBAT)
    assert (c["games_fired"], c["findings"]) == (3, 3)


# -- C5 (28, 29, 32) -----------------------------------------------------------------------------------

def test_r1_28_player_totals_read_every_finding_not_the_listed_ones(live, monkeypatch):
    monkeypatch.setitem(cp.BOUNDS, "PLAYER_FINDINGS", 3)
    s = Seed(live)
    ga, gb = s.match(), s.match()
    s.sitting(ga, True, "2026-11-01")               # the oldest names lo
    for day in ("2026-11-02", "2026-11-03", "2026-11-04"):
        s.sitting(gb, False, day)                    # the newest three name hi
    pl = _get(live, "player", id=live.ids["slo"])
    assert len(pl["findings"]) == 3 and pl["findings_total"] == 4 and pl["findings_capped"] is True
    assert pl["games_named"] == 1 and pl["totals_partial"] is False
    hi = _get(live, "player", id=live.ids["shi"])
    assert hi["games_named"] == 1 and hi["findings_total"] == 4


def test_r1_29_players_marked_says_when_its_read_was_cut(live, monkeypatch):
    s = Seed(live)
    g = s.match()
    s.sitting(g, True, "2026-11-01")
    s.sitting(g, False, "2026-11-02")
    s.sitting(g, False, "2026-11-03")
    d = _docs(_get(live, "cheats"))[R_SIT]
    assert (d["players_marked"], d["players_marked_partial"]) == (2, False)
    monkeypatch.setitem(cp.BOUNDS, "SITTING_SCAN", 2)
    d = _docs(_get(live, "cheats"))[R_SIT]
    assert d["players_marked_partial"] is True and d["players_marked"] == 1


def test_r1_29_an_indexed_finding_counts_its_named_player(live):
    s = Seed(live)
    s.indexed_game("cfckey1", 1)                     # record 1 is hi's: names hi
    docs = _docs(_get(live, "cheats"))
    assert docs[R_SEAT]["players_marked"] == 1 and docs[R_SEAT]["players_marked_partial"] is False
    assert docs[R_COMBAT]["players_marked"] is None  # a combat check names nobody by its kind


def test_r1_32_game_findings_total_counts_past_the_cut(live, monkeypatch):
    monkeypatch.setitem(cp.BOUNDS, "GAME_FINDINGS", 2)
    s = Seed(live)
    g = s.match()
    for _ in range(3):
        s.finding(R_COMBAT, g, [{"ms": 0}])
    body = _get(live, "game", match_id=g)
    shown = len(body["both"]) + sum(len(c["findings"]) for c in body["columns"])
    assert shown == 2 and body["findings_total"] == 3


# -- C3 (34), C4 (35) ----------------------------------------------------------------------------------

def test_r1_34_a_progress_row_without_a_revision_is_not_judged(live):
    s = Seed(live)
    g = s.match()
    s.progress("seat_evidence_games", g, None)
    s.progress("card_games", g, REV)
    j = _get(live, "game", match_id=g)["judged"]
    assert j["seat"] is None and j["card"]["rev"] == REV


def test_r1_35_judged_any_counts_distinct_games_over_the_lanes(live):
    s = Seed(live)
    x, y = s.match(), s.match()
    s.progress("seat_evidence_games", x, REV)
    s.progress("card_games", y, REV)
    s.progress("combat_games", y, REV)
    ov = _get(live, "overview")
    assert sum(d["judged_any"] for d in ov["days"]) == 2
    assert ov["coverage"]["30"]["judged_any"] == 2 and ov["coverage"]["7"]["judged_any"] == 2
    assert _get(live, "player", id=live.ids["slo"])["games_judged_any"] == 2
    assert _get(live, "cheats")["games_judged_any"] == 2


# -- C6 (21, 22) ---------------------------------------------------------------------------------------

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


def test_r1_21_full_views_show_only_findings_of_the_loaded_revision(live):
    s = Seed(live)
    mid, _fid = s.indexed_game("cfckey2", 0)
    s.finding("r0cfc0099", mid, [{"n": 1}], domain="seat", rev=OLD_REV,
              dedup="identity cfckey2|%s|%s" % (s.lo, s.hi))
    seen = _view_rules(_get(live, "game", match_id=mid, full="1")["views"], [])
    assert R_SEAT in seen, seen                      # the loaded revision's finding is still shown
    assert "r0cfc0099" not in seen
    saved = live.state["rules"]
    live.state["rules"] = ("absent", None, "no rule set")
    try:
        assert _view_rules(_get(live, "game", match_id=mid, full="1")["views"], []) == []
    finally:
        live.state["rules"] = saved


def test_r1_22_every_answer_carries_the_rule_set_state(live):
    s = Seed(live)
    g = s.match()
    reads = (("overview", {}), ("cheats", {}), ("findings", {}), ("game", {"match_id": g}),
             ("player", {"id": live.ids["slo"]}), ("players", {}))
    for read, params in reads:
        body = _get(live, read, **params)
        assert (body["rules_state"], body["rules_rev"]) == ("loaded", REV), read
    saved = live.state["rules"]
    live.state["rules"] = ("absent", None, "no rule set")
    try:
        for read, params in reads:
            body = _get(live, read, **params)
            assert (body["rules_state"], body["rules_rev"]) == ("absent", None), read
        assert _get(live, "overview")["judging"]["summary"] == "This server has no rule set loaded right now."
        # a refusal: the checks do not run, and what ends that; the reasons of the tries are the loader's own
        again, most = rr._Again(), rr._BOUNDS["tries_max"]
        tried = []
        for _ in range(most):
            again.next_try = None                          # as try_again leaves it when a try is due
            tried.append(again.refused("work"))
        stands = "They stay off at least until the api starts again or a changed rule set is put in place."
        for reason, short, rest in (
                ("malformed", "its content is not in the expected form", stands),
                (tried[-1], "checking it took too long; try %d of %d" % (most, most), stands),
                (tried[0], "checking it took too long; try 1 of %d" % most, "The server tries again by itself."),
                ("pointer", "the server's pointer to it cannot be used",
                 "They stay off until the server's pointer names a rule set it can read.")):
            live.state["rules"] = ("refused", None, reason)
            assert _get(live, "overview")["judging"]["summary"] == (
                "The checks are NOT running: this server could not load the rule set (%s). %s"
                % (short, rest)), reason
    finally:
        live.state["rules"] = saved


# -- C7 (15) and law 4 (41, 42, 43) --------------------------------------------------------------------

def test_r1_15_player_flags_are_not_said_to_be_about_the_player(live):
    s = Seed(live)
    g = s.match()
    s.flag(g, [live.ids["slo"], live.ids["shi"]])
    pl = _get(live, "player", id=live.ids["slo"])
    assert len(pl["flags"]) == 1 and pl["flags_total"] == 1
    assert "about_this_player" in pl["flags"][0] and pl["flags"][0]["about_this_player"] is None


def _explain(live, sql, binds):
    for k, v in binds.items():
        sql = sql.replace(":" + k, v)

    async def go():
        async with live.sm() as db:
            await db.execute(text("SET LOCAL enable_seqscan = off"))
            plan = [r[0] for r in (await db.execute(text("EXPLAIN " + sql))).all()]
            await db.rollback()
            return "\n".join(plan)
    return live.run(go())


def test_r1_41_player_flags_statement_is_served_by_the_array_index(live):
    binds = {"steams": "'{%s}'" % S_A, "steam": "'%s'" % S_A, "since": "'2026-01-01T00:00:00+00:00'",
             "now": "'2099-01-01T00:00:00+00:00'", "lim": "100"}
    plan = _explain(live, cp.PLAYER_FLAGS_SQL, binds)
    assert "idx_flagged_matches_steam_ids" in plan, plan
    # control: the scalar `= ANY(array)` form is not served by it
    old = cp.PLAYER_FLAGS_SQL.replace("f.player_steam_ids @> :steams",
                                      "CAST(:steam AS varchar) = ANY(f.player_steam_ids)")
    assert old != cp.PLAYER_FLAGS_SQL
    plan = _explain(live, old, binds)
    assert "idx_flagged_matches_steam_ids" not in plan, plan


def _cte(sql, name):
    m = re.search(r"\b%s AS \(" % name, sql)
    assert m, name
    depth, i = 1, m.end()
    while depth:
        depth += {"(": 1, ")": -1}.get(sql[i], 0)
        i += 1
    return sql[m.end():i - 1]


def test_r1_42_the_ranking_reads_each_side_by_its_own_arm(live):
    gp = _cte(cp.PLAYERS_SQL, "gp")
    assert not re.search(r"\bOR\b", gp, re.I), gp
    s = Seed(live)
    c = live.ids["c"]
    for _ in range(2):
        s.finding(R_COMBAT, s.match(), [{"ms": 0}])
    s.match(p1=s.hi, p2=c)                           # hi's third game, as player 1
    s.match(p1=c, p2=s.lo)                           # lo's third game, as player 2
    rows = {p["steam_id"]: p for p in _get(live, "players")["players"]}
    assert rows[live.ids["slo"]]["games_played"] == 3 and rows[live.ids["shi"]]["games_played"] == 3


def test_r1_43_game_flags_are_limited_and_counted(live, monkeypatch):
    monkeypatch.setitem(cp.BOUNDS, "GAME_FLAGS", 1)
    s = Seed(live)
    g = s.match()
    s.flag(g, [live.ids["slo"], live.ids["shi"]])
    s.flag(g, [live.ids["slo"], live.ids["shi"]])
    body = _get(live, "game", match_id=g)
    assert len(body["flags"]) == 1 and body["flags_total"] == 2


# -- C8: a finding is windowed by its game's end time ---------------------------------------------------

def test_c8_findings_are_windowed_by_their_games_end_time(live):
    s = Seed(live)
    old = s.match(ended=s.now - timedelta(days=40))
    s.finding(R_COMBAT, old, [{"ms": 0}])            # computed now, on a game of 40 days ago
    s.finding(R_COMBAT, None, [{"ms": 0}])           # computed now, no game row
    recent = s.match()
    s.finding(R_COMBAT, recent, [{"ms": 0}])
    s.finding(R_COMBAT, recent, [{"ms": 0}], rev=OLD_REV)
    assert [it["game"]["match_id"] for it in _get(live, "findings")["items"]] == [recent]
    ov = _get(live, "overview")
    assert (ov["findings_all_time"], ov["findings_in_window"]) == (3, 1)
    assert ov["history"]["findings"] == 1
    # control: the same game ended inside the widest window is listed there, and not in the 7-day one
    s._do("UPDATE matches SET ended_at = :e WHERE id = :m", {"e": s.now - timedelta(days=20), "m": old})
    wide = _get(live, "findings", days="30")["items"]
    assert sorted(it["game"]["match_id"] for it in wide) == sorted([old, recent])
    assert [it["game"]["match_id"] for it in _get(live, "findings", days="7")["items"]] == [recent]


# -- every statement lane C wrote or changed ran on PostgreSQL ------------------------------------------

_POS = re.compile(r"\$\d+(?:::[A-Za-z_]+(?:\[\])?)?")
_BIND = re.compile(r"(?<![:\w]):[A-Za-z_]\w*")
LANE_C_STATEMENTS = ("DAYS_SQL", "COVERAGE_SQL", "HISTORY_SQL", "JUDGED_SQL", "RULE_STATS_SQL", "RULE_DAILY_SQL",
                     "CHEATS_NAMED_SQL", "FINDINGS_SQL", "PLUGIN_FINDINGS_SQL", "GAME_FINDINGS_TOTAL_SQL",
                     "GAME_FLAGS_SQL", "PLAYER_GAMES_SQL", "PLAYER_FINDINGS_SQL", "PLAYER_FINDINGS_TOTAL_SQL",
                     "PLAYER_FLAGS_SQL", "PLAYERS_SQL")


def test_every_lane_c_statement_ran(live):
    s = Seed(live)
    g = s.match()
    s.progress("seat_evidence_games", g, REV)
    s.finding(R_COMBAT, g, [{"ms": 0}])
    s.finding(R_PLUG, g, [{"plugins": ["com.example.madeup"]}], domain="seat",
              dedup="identity cfckey9|%s|%s" % (s.lo, s.hi))
    s.sitting(g, True, "2026-11-09")
    s.flag(g, [live.ids["slo"], live.ids["shi"]])
    n0 = len(live.stmts)
    per_read = {}
    for read, params in (("overview", {}), ("cheats", {}), ("findings", {}), ("game", {"match_id": g}),
                         ("player", {"id": live.ids["slo"]}), ("players", {})):
        k = len(live.stmts)
        _get(live, read, **params)
        per_read[read] = len(live.stmts) - k
    # the statements each read sent over this data set (CONTRACT v4 lane c, finding 44)
    print("STATEMENTS PER READ:", per_read)
    ran = {" ".join(_POS.sub("?", x).split()) for x in live.stmts[n0:]}
    mine = {n: getattr(cp, n) for n in LANE_C_STATEMENTS}
    mine.update({"_judged_game_sql(%s)" % l: cp._judged_game_sql(l) for l in cp.LANES})
    never = sorted(n for n, sql in mine.items() if " ".join(_BIND.sub("?", sql).split()) not in ran)
    print("LANE-C CENSUS: %d statements; never executed: %s" % (len(mine), never))
    assert len(mine) == 20 and never == []
