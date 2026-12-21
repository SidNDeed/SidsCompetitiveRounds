"""ORDER-5 lane A: who a finding is about (law 1, proofs S and I), the names
rules N1 to N5, records of one game only (17, 33), stored shapes (20) and one
fraction-to-percent place (58). Each test is named after the line of the
review's report it answers (r1.out).

No database: a stand-in session answers each statement of the module by the
table it reads, and applies the filters the statement's own text states (so a
statement that drops a filter is answered without it). Rules, players and
plugin names are MADE UP; the Steam ids are Sid's own test accounts."""
import asyncio
import datetime as dt

import pytest

import admin_cheat_page as cp
import cp_active  # noqa: E402
import review_measures as rm

PA = "00000000-0000-4000-8000-00000000000a"
PB = "00000000-0000-4000-8000-00000000000b"
PC = "00000000-0000-4000-8000-00000000000c"
STEAM_A, STEAM_B = "76561198040410653", "76561198720512419"   # Sid's own test accounts
MID = "1b2c3d4e-0000-4000-8000-000000000001"
MID_AC = "1b2c3d4e-0000-4000-8000-000000000002"
ROOM = "room-x"
KEY = "key1"
DK = "identity %s|%s|%s" % (KEY, PA, PB)
X, Y = "com.example.madeup.helper", "com.example.madeup.other"
ENDED = dt.datetime(2026, 12, 18, 10, tzinfo=dt.timezone.utc)


class _Rule:
    def __init__(self, **kw):
        self.id = kw.get("id", "r0a1b2c3d")
        self.scope = kw.get("scope", "identity")
        self.effect = kw.get("effect", "flag")
        self.post = kw.get("post", False)
        self.post_since = None
        self.when = kw.get("when")
        self.sitting = kw.get("sitting")
        self.show = kw.get("show", [])
        self.raw = {"line": "made-up line {x}"}


def _cmp(measure, rel="gt", level=0):
    op = rm.Entry("operator", "op.cmp", args=(("a", "expr"), ("rel", "rel"), ("b", "expr")))
    return ("op", op, [("m", rm.Entry("measure", measure)), ("v", rel), ("v", level)])


def _m(name):
    return rm.Entry("measure", name)


def _ix_rule(key="seat", rid="r0e0e0e0e"):
    return _Rule(id=rid, when=_cmp("ic.seat.gdig_not_ok"), show=[(key, _m("ic.seat.index")),
                                                                 ("n", _m("ic.seat.gdig_not_ok"))])


def _plug_rule(rid="r0f0f0f0f", when="ic.seat.plug_names", key="seat"):
    """A check that shows the seat index and the plugin names; its condition
    reads `when`."""
    return _Rule(id=rid, when=_cmp(when, "ne", 0),
                 show=[(key, _m("ic.seat.index")), ("plugins", _m("ic.seat.plug_names"))])


def _sitting(kind="sitting.binomial_vs_own", rid="r0b0b0b0b"):
    return _Rule(id=rid, scope="sitting",
                 sitting=(rm.Entry("sitting", kind), {"successes": "side.shots_hit", "trials": "side.shots_fired",
                                                      "num": "side.shots_hit", "den": "side.shots_fired"}, {}),
                 show=[("s", "successes"), ("t", "trials"), ("p", "p"), ("r", "rate"), ("o", "own_rate")])


def _row(rule_id, details, scope="game", dk=DK, **over):
    r = {"id": 501, "rule_id": rule_id, "scope": scope, "domain": "seat", "dedup_key": dk, "rules_rev": "rev1",
         "match_id": MID, "details": details, "computed_at": ENDED, "changed_at": ENDED, "flag_id": None,
         "ended_at": ENDED, "is_ranked": True, "series_id": None, "player1_id": PA, "player2_id": PB,
         "room": ROOM, "s1": STEAM_A, "n1": "PlayerA", "s2": STEAM_B, "n2": "PlayerB",
         "flag_created": None, "flag_reviewed": None, "flag_reason": None, "g1": 3, "g2": 3}
    r.update(over)
    return r


def _item(rule, details, orders=None, **over):
    return cp.finding_item(_row(rule.id, details, **over), {rule.id: rule}, None, orders=orders)


def _marks(it):
    return [(p["side"], p["marked"], p["role"]) for p in it["players"]]


UNKNOWN = [("p1", None, None), ("p2", None, None)]


# -- a stand-in session ---------------------------------------------------------------------

class _Res:
    def __init__(self, rows):
        self.rows = [dict(r) for r in rows]

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.rows[0] if self.rows else None

    def scalar(self):
        return None


class _Nested:
    def __init__(self, log):
        self.log = log

    async def __aenter__(self):
        self.log.append("SAVEPOINT")
        return self

    async def __aexit__(self, et, ev, tb):
        self.log.append("ROLLBACK TO SAVEPOINT" if et is not None else "RELEASE SAVEPOINT")
        return False


def _pair_ok(rec, lo, hi):
    return {str(rec["seat"]), str(rec["other"])} == {str(lo), str(hi)}


class _World:
    """Rows of the tables the reads ask; each statement is answered by the
    filters its own text states."""

    def __init__(self, findings=(), records=(), games=(), match=None):
        self.findings = list(findings)
        self.records = list(records)        # identity_clock_evidence: id, k, seat, other, room, payload
        self.games = list(games)            # identity_clock_games: k, lo, hi, n, mid
        self.match = match or {"id": MID, "ended_at": ENDED, "is_ranked": True, "series_id": None,
                               "player1_id": PA, "player2_id": PB, "photon_room_id": ROOM,
                               "p1_rounds_won": 3, "p2_rounds_won": 1, "s1": STEAM_A, "n1": "PlayerA",
                               "s2": STEAM_B, "n2": "PlayerB"}
        self.seen = []

    def answer(self, sql, p):
        self.seen.append(sql)
        if sql in (cp._ae.R1_ID_SQL, cp._ae.R1_CODE_SQL):
            return [{"id": MID}]
        if sql == cp.GAME_SQL:
            return [self.match]
        if "FROM players WHERE steam_id" in sql:
            return [{"id": PA, "steam_id": STEAM_A, "display_name": "PlayerA"}]
        if "e.received_at" in sql:
            return []
        # lane C's whole counts beside a cut list (C5): one row with the count, not finding rows
        if sql in (cp.GAME_FINDINGS_TOTAL_SQL, cp.PLAYER_FINDINGS_TOTAL_SQL):
            return [{"n": len(self.findings)}]
        if "FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) f" in sql:
            return self.findings
        if "identity_clock_evidence e ON e.attach_key = m.photon_room_id" in sql:
            m = self.match
            out = [{"mid": m["id"], "seat_player_id": r["seat"], "payload": r.get("payload")}
                   for r in sorted(self.records, key=lambda r: -r["id"])
                   if r["room"] == m["photon_room_id"] and r["seat"] in (m["player1_id"], m["player2_id"])]
            return out[:p["lim"]]
        if "identity_clock_games" in sql and "keys" in p and "fids" in p:
            # ORDER-R2 lane A: each finding's game rows beside the finding's own rules_rev, computed_at, domain
            by_id = {f["id"]: f for f in self.findings}
            out = []
            for fid, k, lo, hi in zip(p["fids"], p["keys"], p["los"], p["his"]):
                f = by_id.get(fid)
                if f is None:
                    continue
                out += [dict(g, fid=fid, frev=f.get("rules_rev"), fat=f.get("computed_at"), fdom=f.get("domain"))
                        for g in self.games if g["k"] == k and (g["lo"], g["hi"]) in ((lo, hi), (hi, lo))]
            return out
        if "identity_clock_games" in sql and "keys" in p:
            out = [g for g in self.games if g["k"] in p["keys"]]
            if "los" in p:
                want = set(zip(p["keys"], p["los"], p["his"]))
                out = [g for g in out if (g["k"], g["lo"], g["hi"]) in want or (g["k"], g["hi"], g["lo"]) in want]
            return out[:p["lim"]] if "LIMIT" in sql else out
        if "identity_clock_evidence e" in sql and "stable_game_key" in sql and "keys" in p:
            out = [r for r in sorted(self.records, key=lambda r: r["id"]) if r["k"] in p["keys"]]
            if "e.attach_key = w.room" in sql and "e.other_player_id = w.hi" in sql:
                want = list(zip(p["keys"], p["rooms"], p["los"], p["his"]))
                out = [r for r in out if any(r["k"] == k and r["room"] == rm_ and _pair_ok(r, lo, hi)
                                             for k, rm_, lo, hi in want)]
            return out[:p["lim"]] if "LIMIT" in sql else out
        return []


class _DB:
    def __init__(self, world):
        self.world = world
        self.log = []                # transaction control, in order

    async def execute(self, clause, params=None):
        return _Res(self.world.answer(str(clause), params or {}))

    def begin_nested(self):
        return _Nested(self.log)

    async def rollback(self):
        self.log.append("ROLLBACK")

    async def commit(self):
        self.log.append("COMMIT")


class _Req:
    def __init__(self, **q):
        self.query_params = q


class _RS:
    rev = "rev1"
    params = {}

    def __init__(self, rules):
        self.rules = rules

    def render_line(self, rule, items):
        return "made-up line"


@pytest.fixture
def rules(monkeypatch):
    box = {}

    def use(*rs):
        box["rs"] = _RS(list(rs))
        cp_active.use(monkeypatch, lambda: ("loaded", box["rs"], None))
        return box["rs"]

    async def _no_audit(*a, **k):
        return None
    monkeypatch.setattr(cp, "audit", _no_audit)
    return use


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _recs_ab(a_payload=None, b_payload=None):
    return [{"id": 8, "k": KEY, "seat": PA, "other": PB, "room": ROOM, "payload": a_payload},
            {"id": 9, "k": KEY, "seat": PB, "other": PA, "room": ROOM, "payload": b_payload}]


# fin, ev, pat (ORDER-R2 lane A, proof b): the game row of the evaluation that wrote the findings of _row
GAME_AB = {"k": KEY, "lo": PA, "hi": PB, "n": 2, "mid": MID, "fin": ENDED, "ev": "rev1", "pat": ENDED}


# -- proof S --------------------------------------------------------------------------------

def test_r1_4_a_sitting_finding_of_an_unknown_rule_or_kind_names_nobody():
    det = {"items": [{"subject_is_lo": True, "s": 1, "t": 9}]}
    dk = "%s|%s|2026-12-18" % (PA, PB)
    gone = cp.finding_item(_row("r0b0b0b0b", det, scope="sitting", dk=dk), {}, None, orders={})
    assert gone["about_state"] == "unknown" and _marks(gone) == UNKNOWN
    odd = _sitting(kind="sitting.made_up_kind")
    it = _item(odd, det, scope="sitting", dk=dk)
    assert it["about_state"] == "unknown" and _marks(it) == UNKNOWN
    # control: the same finding under a loaded rule of a known kind names the opponent (binomial: about "opponent")
    ok = _item(_sitting(), det, scope="sitting", dk=dk)
    assert ok["about_state"] == "named" and _marks(ok) == [("p1", False, "witness"), ("p2", True, "marked")]


def test_r1_4_every_sitting_item_must_say_its_subject_and_the_key_two_different_ids():
    rule = _sitting()
    dk = "%s|%s|2026-12-18" % (PA, PB)
    mixed = _item(rule, {"items": [{"subject_is_lo": True}, {"s": 3}]}, scope="sitting", dk=dk)
    assert mixed["about_state"] == "unknown" and _marks(mixed) == UNKNOWN
    same = _item(rule, {"items": [{"subject_is_lo": True}]}, scope="sitting", dk="%s|%s|2026-12-18" % (PA, PA))
    assert same["about_state"] == "unknown"
    # a key whose ids are not this game's players names nobody
    other = _item(rule, {"items": [{"subject_is_lo": True}]}, scope="sitting", dk="%s|%s|2026-12-18" % (PA, PC))
    assert other["about_state"] == "unknown" and _marks(other) == UNKNOWN


def test_r1_23_a_sitting_finding_whose_game_or_player_row_is_gone_names_nobody():
    rule = _sitting(kind="sitting.rate_vs_own")
    dk = "%s|%s|2026-12-18" % (PA, PB)
    det = {"items": [{"subject_is_lo": True, "r": 0.5}]}
    no_game = _item(rule, det, scope="sitting", dk=dk, match_id=None, player1_id=None, player2_id=None,
                    ended_at=None, s1=None, s2=None, n1=None, n2=None, room=None)
    assert no_game["about_state"] == "unknown" and no_game["players"] == [] and no_game["game"] is None
    no_player = _item(rule, det, scope="sitting", dk=dk, s1=None, n1=None)
    assert no_player["about_state"] == "unknown"
    assert all(p["marked"] is None for p in no_player["players"])
    control = _item(rule, det, scope="sitting", dk=dk)
    assert control["about_state"] == "named" and _marks(control)[0] == ("p1", True, "marked")


# -- proof I --------------------------------------------------------------------------------

def test_r1_5_an_item_with_both_index_keys_names_nobody():
    rule = _ix_rule("seat")
    it = _item(rule, {"items": [{"seat": 0, "witness": 1, "n": 2}]}, orders={501: [PA, PB]})
    assert it["about_state"] == "unknown" and _marks(it) == UNKNOWN and it["recorded_by"] == []
    ok = _item(rule, {"items": [{"seat": 0, "n": 2}]}, orders={501: [PA, PB]})       # control
    assert ok["about_state"] == "named" and _marks(ok)[0] == ("p1", True, "marked")


def test_r1_6_one_item_that_is_not_an_object_makes_the_finding_unknown():
    rule = _ix_rule("seat")
    for bad in (None, 3, "seat", [0]):
        it = _item(rule, {"items": [{"seat": 0, "n": 2}, bad]}, orders={501: [PA, PB]})
        assert it["about_state"] == "unknown" and _marks(it) == UNKNOWN and it["recorded_by"] == [], bad


def test_r1_7_a_truncated_finding_names_nobody_and_counts_no_named_game():
    rule = _ix_rule("seat")
    it = _item(rule, {"items": [{"seat": 0, "n": 2}], "truncated": True}, orders={501: [PA, PB]})
    assert it["about_state"] == "unknown" and _marks(it) == UNKNOWN and it["truncated"] is True
    assert cp.games_split(STEAM_A, [it])["games_named"] == 0
    ok = _item(rule, {"items": [{"seat": 0, "n": 2}], "truncated": False}, orders={501: [PA, PB]})
    assert ok["about_state"] == "named" and cp.games_split(STEAM_A, [ok])["games_named"] == 1


def test_r1_8_the_record_order_counts_every_record_of_the_pair_and_room_with_no_row_limit(rules):
    rule = _ix_rule("seat")
    rules(rule)
    # seven records of ANOTHER pair under the same key come first; then A's and B's records of this game
    others = [{"id": i, "k": KEY, "seat": PC, "other": PB, "room": "room-other"} for i in range(1, 8)]
    stale = dict(GAME_AB, n=1)                  # the game row still counts one record: two are attached now
    world = _World(findings=[_row(rule.id, {"items": [{"seat": 0, "n": 2}]})],
                   records=others + _recs_ab(), games=[stale])
    body = _run(cp.build_findings(_DB(world), _Req()))
    it = body["items"][0]
    assert it["about_state"] == "unknown" and _marks(it) == UNKNOWN
    # control: with the game row counting both records, index 0 is A's record
    world.games = [GAME_AB]
    it = _run(cp.build_findings(_DB(world), _Req()))["items"][0]
    assert it["about_state"] == "named" and _marks(it)[0] == ("p1", True, "marked")


def test_r1_8_two_game_rows_or_a_count_that_is_a_bool_read_no_order():
    recs = _recs_ab()
    game = dict(GAME_AB, frev="rev1", fat=ENDED)         # the finding's own columns beside its game row
    assert cp.checked_order("identity_clock", DK, ROOM, MID, recs, [game]) == [PA, PB]           # control
    assert cp.checked_order("identity_clock", DK, ROOM, MID, recs, [game, dict(game)]) == []
    assert cp.checked_order("identity_clock", DK, ROOM, MID, recs, [dict(game, n=True)]) == []


def test_r1_8_a_key_whose_pair_is_not_the_games_players_reads_no_order(rules):
    rule = _ix_rule("seat")
    rules(rule)
    dk = "identity %s|%s|%s" % (KEY, PA, PC)
    world = _World(findings=[_row(rule.id, {"items": [{"seat": 0, "n": 2}]}, dk=dk)],
                   records=[{"id": 8, "k": KEY, "seat": PA, "other": PC, "room": ROOM}],
                   games=[{"k": KEY, "lo": PA, "hi": PC, "n": 1, "mid": MID}])
    it = _run(cp.build_findings(_DB(world), _Req()))["items"][0]
    assert it["about_state"] == "unknown"


# -- names ----------------------------------------------------------------------------------

def test_r1_10_names_come_only_from_the_findings_own_items(rules):
    rule = _plug_rule()
    rules(rule)
    # A's record against C in the SAME room lists X; this finding (A against B) stores no name
    rec_ac = {"id": 3, "k": "key-ac", "seat": PA, "other": PC, "room": ROOM, "payload": {"plug": [X]}}
    world = _World(findings=[_row(rule.id, {"items": [{"seat": 0, "plugins": []}]})],
                   records=[rec_ac] + _recs_ab(), games=[GAME_AB])
    it = _run(cp.build_findings(_DB(world), _Req()))["items"][0]
    # R2 finding 9: no stored foreign name, no plugin statement (the block is null)
    assert it["plugin"] is None and X not in it["sentence"]
    assert not any("e.attach_key = m.photon_room_id" in s for s in world.seen)
    assert not hasattr(cp, "plugin_seats") and not hasattr(cp, "PLUGIN_SEATS_SQL")


def test_r1_11_each_player_gets_only_the_names_of_the_items_that_name_their_record():
    rule = _plug_rule()
    it = _item(rule, {"items": [{"seat": 0, "plugins": [X]}, {"seat": 1, "plugins": [Y]}]},
               orders={501: [PA, PB]})
    assert it["about_state"] == "named" and [p["marked"] for p in it["players"]] == [True, True]
    by = {b["steam_id"]: b["names"] for b in it["plugin"]["by_player"]}
    assert by == {STEAM_A: [X], STEAM_B: [Y]}
    a_part, b_part = it["sentence"].split("PlayerB's", 1)
    assert X in a_part and Y not in a_part and Y in b_part and X not in b_part
    got_a = cp.player_plugins(STEAM_A, [it])
    assert [g["names"] for g in got_a] == [[X]]
    assert [g["names"] for g in cp.player_plugins(STEAM_B, [it])] == [[Y]]


def test_r1_11_overview_rows_give_each_player_their_own_names(rules):
    rule = _plug_rule()
    rules(rule)
    world = _World(findings=[_row(rule.id, {"items": [{"seat": 0, "plugins": [X]}, {"seat": 1, "plugins": [Y]}]})],
                   records=_recs_ab(), games=[GAME_AB])
    got, _capped = _run(cp.overview_plugins(_DB(world), world_rs(rule), ENDED - dt.timedelta(days=30)))
    assert sorted((g["steam_id"], g["names"]) for g in got) == [(STEAM_A, [X]), (STEAM_B, [Y])]


def world_rs(rule):
    return _RS([rule])


def test_r1_12_a_check_that_only_shows_names_is_no_plugin_check(rules):
    rule = _plug_rule(when="ic.seat.gdig_not_ok")      # its condition reads a timing measure
    rules(rule)
    world = _World(findings=[_row(rule.id, {"items": [{"seat": 0, "plugins": []}]})],
                   records=_recs_ab(b_payload={"plug": [X]}), games=[GAME_AB])
    it = _run(cp.build_findings(_DB(world), _Req()))["items"][0]
    assert it["plugin"] is None and "plugin" not in it["sentence"]
    assert _marks(it) == [("p1", True, "marked"), ("p2", False, None)]      # by the index: A's record


def test_r1_13_a_names_finding_is_marked_by_the_index_alone_and_keeps_recorded_by(rules):
    rule = _plug_rule()
    rules(rule)
    world = _World(findings=[_row(rule.id, {"items": [{"seat": 0, "plugins": [X]}]})],
                   records=_recs_ab(a_payload={"plug": [X]}), games=[GAME_AB])
    it = _run(cp.build_findings(_DB(world), _Req()))["items"][0]
    assert _marks(it)[0] == ("p1", True, "marked")
    assert it["recorded_by"] == [{"steam_id": STEAM_A, "name": "PlayerA", "side": "p1"}]


def test_r1_13_a_witness_index_never_gives_the_marked_player_the_recorders_names():
    rule = _plug_rule(key="witness")
    it = _item(rule, {"items": [{"witness": 0, "plugins": [X]}]}, orders={501: [PA, PB]})
    # round rw (M1): the witness key alone marks (B named, A the witness); the sentence and the history
    # follow by_player, A's own record's names, and give B (whose record holds no name) no entry
    assert _marks(it) == [("p1", False, "witness"), ("p2", True, "marked")]
    assert it["sentence"].startswith("PlayerA's client") and "PlayerB" not in it["sentence"]
    assert {b["steam_id"]: b["names"] for b in it["plugin"]["by_player"]} == {STEAM_A: [X]}
    assert cp.player_plugins(STEAM_B, [it]) == []
    assert [g["names"] for g in cp.player_plugins(STEAM_A, [it])] == [[X]]


def test_r1_14_a_null_mark_is_never_a_plugin_yes():
    def item(marked):
        return {"id": 1, "sentence": "s", "game": {"match_id": MID, "ended_at": "2026-12-18T10:00:00Z"},
                "plugin": {"names": [X], "shown": [X], "source": "finding",
                           "by_player": [{"steam_id": STEAM_A, "names": [X], "shown": [X]}]},
                "players": [{"steam_id": STEAM_A, "name": "PlayerA", "marked": marked}]}
    # round rw (M1): the history follows the player's own record's names, whatever `marked` says
    for marked in (None, False, True):
        assert len(cp.player_plugins(STEAM_A, [item(marked)])) == 1, marked
    # control: a player whose own record lists no name has no history row
    assert cp.player_plugins(STEAM_B, [item(True)]) == []


# -- one game only ---------------------------------------------------------------------------

def _view(match_id, records):
    return {"review_rules": "rev1", "games": [{"stable_game_key": KEY, "match_id": match_id, "records": records,
                                                 "findings": []}]}


def test_r1_17_the_full_view_keeps_only_this_games_pair_and_room(rules, monkeypatch):
    rules()
    import card_evidence
    import combat_evidence
    import identity_clock_evidence
    import seat_evidence
    mine = {"seat_steam_id": STEAM_A, "other_steam_id": STEAM_B, "attach_key": ROOM}
    other_room = dict(mine, attach_key="room-other")
    other_pair = dict(mine, other_steam_id="76561198709950406")

    async def view(db, **kw):
        v = _view(MID, [mine, other_room, other_pair])
        v["games"].append(_view(MID_AC, [other_pair])["games"][0])
        v["games"].append(_view(None, [mine, other_room])["games"][0])
        return v
    for mod, name in ((seat_evidence, "admin_view"), (card_evidence, "admin_view"),
                      (combat_evidence, "admin_view"), (identity_clock_evidence, "ice_admin_view")):
        monkeypatch.setattr(mod, name, view)
    body = _run(cp.build_game(_DB(_World()), _Req(match_id=MID, full="1"), {"account_id": "x"}))
    for lane in cp.LANES:
        games = body["views"][lane]["games"]
        assert [g["match_id"] for g in games] == [MID], lane
        assert games[0]["records"] == [mine], lane


def test_r1_9_a_failing_full_view_neither_rolls_back_nor_commits_the_read(rules, monkeypatch):
    # the read's one snapshot (lane B's door) must outlive a failed view: the view runs in a savepoint
    rules()
    import card_evidence
    import combat_evidence
    import identity_clock_evidence
    import seat_evidence

    async def ok(db, **kw):
        return _view(MID, [])

    async def broken(db, **kw):
        await db.execute("SELECT made_up_column FROM seat_evidence_games")
        raise RuntimeError("a failed statement")
    monkeypatch.setattr(seat_evidence, "admin_view", broken)
    for mod, name in ((card_evidence, "admin_view"), (combat_evidence, "admin_view"),
                      (identity_clock_evidence, "ice_admin_view")):
        monkeypatch.setattr(mod, name, ok)
    db = _DB(_World())
    body = _run(cp.build_game(db, _Req(match_id=MID, full="1"), {"account_id": "x"}))
    assert body["views"]["seat"] == {"error": "RuntimeError"}
    assert body["views"]["card"]["games"][0]["match_id"] == MID           # the others still ran
    assert "ROLLBACK" not in db.log and "COMMIT" not in db.log, db.log
    assert db.log[:2] == ["SAVEPOINT", "ROLLBACK TO SAVEPOINT"] and db.log.count("SAVEPOINT") == 4


def test_r1_33_r2_24_coverage_and_columns_take_a_record_by_its_lanes_game_row_and_room():
    # ORDER-R2 finding 24 replaced round 1's rule (room and pair, no game row): a record counts for
    # the game its lane's game row of (stable key, pair) names, when its own attach key is that
    # game's room. The proofs with rows are test_admin_cheat_page_r2_G_db.py's test_r2_24_* cases;
    # this pins the text of each statement.
    cov = cp.COVERAGE_SQL
    assert "GROUP BY e.attach_key" not in cov
    for lane in cp.LANES:
        ev, pg = cp.EVIDENCE_TABLE[lane], cp.PROGRESS_TABLE[lane]
        cte = cov[cov.index("r_%s AS (" % lane):]
        cte = cte[:cte.index("GROUP BY")]
        assert "JOIN %s g ON g.match_id = m.id" % pg in cte and "JOIN %s e" % ev in cte, lane
        assert "e.attach_key = m.room" in cte, lane
        assert "(e.seat_player_id = m.p1 AND e.other_player_id = m.p2)" in cte, lane
        assert "(e.seat_player_id = m.p2 AND e.other_player_id = m.p1)" in cte, lane
        rec = cp._records_sql(lane)
        assert "JOIN %s g" % pg in rec and "g.match_id = CAST(:id AS uuid)" in rec and "FROM %s e" % ev in rec, lane
        assert "e.attach_key = CAST(:room AS varchar)" in rec, lane
        assert "(e.seat_player_id = CAST(:p1 AS uuid) AND e.other_player_id = CAST(:p2 AS uuid))" in rec, lane
        assert "(e.seat_player_id = CAST(:p2 AS uuid) AND e.other_player_id = CAST(:p1 AS uuid))" in rec, lane
        assert "seat_player_id = ANY" not in rec


def test_a2_r2_24_the_full_view_keeps_only_entries_attached_to_this_match():
    # the columns' rule in game_only_view (ORDER-R2 finding 24): an entry is this game's only when
    # its lane attached it to this match; an entry with no match (even one whose records are all
    # this pair's in this room), a mixed one, an empty one and another match's entry are left out
    mine = {"seat_steam_id": STEAM_A, "other_steam_id": STEAM_B, "attach_key": ROOM}
    theirs = {"seat_steam_id": STEAM_B, "other_steam_id": STEAM_A, "attach_key": ROOM}
    other_room = dict(mine, attach_key="room-other")
    view = {"games": [{"match_id": MID, "records": [mine, other_room], "tag": "attached"},
                      {"match_id": None, "records": [mine, theirs], "tag": "unattached-mine"},
                      {"match_id": None, "records": [mine, other_room], "tag": "unattached-mixed"},
                      {"match_id": None, "records": [], "tag": "unattached-empty"},
                      {"match_id": MID_AC, "records": [mine], "tag": "another-match"}]}
    out = cp.game_only_view(view, MID, ROOM, {STEAM_A, STEAM_B}, lane="seat", pair=(PA, PB), finding_keys=())
    assert [g["tag"] for g in out["games"]] == ["attached"]
    assert out["games"][0]["records"] == [mine]                         # control: the attached cut stands


# -- stored shapes ---------------------------------------------------------------------------

SHAPES = [None, "not json", "\"a json string\"", 7, [1, 2], {"items": "x"}, {"items": [None, 3, []]},
          {"items": [{"n": 1}], "notes": 3}, {"items": [{"n": 1}], "notes": "a note"},
          {"items": [{"n": 1}], "notes": {"a": 1}}, {"items": [{"notes": 3, "n": 1}]},
          {"items": [{"notes": "x", "n": 1}]}, {"items": [{"notes": {"a": 1}, "n": 1}]}]


def test_r1_20_no_stored_shape_makes_any_read_answer_500(rules):
    rule = _ix_rule("seat")
    sit = _sitting()
    rules(rule, sit)
    dk_s = "%s|%s|2026-12-18" % (PA, PB)
    rows = []
    for i, d in enumerate(SHAPES):
        rows.append(_row(rule.id, d, id=1000 + 2 * i))
        rows.append(_row(sit.id, d, scope="sitting", dk=dk_s, id=1001 + 2 * i))
    world = _World(findings=rows, records=_recs_ab(), games=[GAME_AB])
    db = _DB(world)
    got = _run(cp.build_findings(db, _Req(limit="100")))["items"]
    assert len(got) == len(rows)
    _run(cp.build_game(db, _Req(match_id=MID), {"account_id": "x"}))
    _run(cp.build_player(db, _Req(id=STEAM_A), {"account_id": "x"}))
    _run(cp.build_players(db, _Req()))
    by = {it["id"]: it for it in got}
    for i, d in enumerate(SHAPES):
        for fid in (1000 + 2 * i, 1001 + 2 * i):
            it = by[fid]
            bad = not isinstance(d, dict) or not isinstance(d.get("items"), list) or \
                not all(isinstance(x, dict) for x in d["items"])
            if d == "\"a json string\"" or d == "not json":
                bad = True
            assert it["unreadable"] is bad, (d, it["unreadable"])
            if bad:
                assert it["sentence"] == "This finding's stored details could not be read."
                assert it["numbers"] == [] and it["about_state"] == "unknown" and _marks(it) == UNKNOWN
            assert all(isinstance(n, str) for n in it["notes"]), d


def test_r1_20_a_number_of_another_type_where_the_sentence_wants_a_fraction_is_no_500():
    rule = _sitting(kind="sitting.rate_vs_own")
    it = _item(rule, {"items": [{"subject_is_lo": True, "r": "high", "o": [1]}]}, scope="sitting",
               dk="%s|%s|2026-12-18" % (PA, PB))
    # round rx: no number in the sentence; the item says one could not be read, and the measures say which
    assert cp.TOO_LARGE_WORDS in it["sentence"] and "percent" not in it["sentence"]
    assert {n["name"]: (n["value"], n["state"]) for n in it["numbers"][0]} == {
        "r": (None, "unreadable"), "o": (None, "unreadable")}


# -- one percentage --------------------------------------------------------------------------

def test_r1_58_a_stored_fraction_goes_out_as_stored_and_the_sentence_carries_no_number():
    rule = _sitting(kind="sitting.rate_vs_own")
    it = _item(rule, {"items": [{"subject_is_lo": True, "r": 0.54, "o": 0.31}]}, scope="sitting",
               dk="%s|%s|2026-12-18" % (PA, PB))
    nums = {n["name"]: (n["value"], n["unit"]) for n in it["numbers"][0]}
    # round rx (rx 11, 22): the fraction is the value, unrounded; the sentence names the rate, no number
    assert nums == {"r": (0.54, "fraction"), "o": (0.31, "fraction")}
    assert "percent" not in it["sentence"] and "0.54" not in it["sentence"]
