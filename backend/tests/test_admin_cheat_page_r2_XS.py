"""Lane XS: the admin page's server reads where the review of lanes S and A
(codex-r2lanes, RL-JUDGED C1..C28) found them still wrong. Each test is named
after its item: C1 (a rate finding keyed to a non-player counts for nobody),
C2 (a name allowed for one name measure is still found in another), C3 (an
empty plugin name is no name), C7 (every decoded number finite, arrays
included), C12 (a sentence names only an attributed player), C13 (a sitting
key whose day fails its form marks nobody), C14 (a sitting finding stored in
another lane than its rule's marks nobody), C24 (a malformed key is never the
day), C25 (the page and the identity view read one stored value alike), C26
(plugin names are gathered in linear work).

No database: each finding is a pure read of its row. Rules, players and
plugin names are MADE UP; the Steam ids are Sid's own test accounts."""
import asyncio
import datetime as dt
import json

from fastapi.responses import JSONResponse

import admin_cheat_page as cp
import cp_active  # noqa: E402
import review_measures as rm

PA = "00000000-0000-4000-8000-00000000000a"
PB = "00000000-0000-4000-8000-00000000000b"
PC = "00000000-0000-4000-8000-00000000000c"
STEAM_A, STEAM_B = "76561198040410653", "76561198720512419"   # Sid's own test accounts
MID = "1b2c3d4e-0000-4000-8000-000000000001"
ROOM = "room-x"
DK = "identity key1|%s|%s" % (PA, PB)
SIT_DK = "%s|%s|2026-12-18" % (PA, PB)        # review_rules.sitting_items: norm_pair order, lower id first
OFF_DK = "%s|%s|2026-12-18" % (PA, PC)        # PC is no player of this game
X = "com.example.madeup.helper"
ALLOWED = "com.example.madeup.allowed"
ENDED = dt.datetime(2026, 12, 18, 10, tzinfo=dt.timezone.utc)
UNKNOWN = [("p1", None, None), ("p2", None, None)]
SIT_ITEM = {"subject_is_lo": True, "s": 3, "t": 40, "p": 0.4, "r": 0.5, "o": 0.3}
ORD = {501: [PA, PB]}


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


def _m(name):
    return rm.Entry("measure", name)


def _cmp(measure, rel="gt", level=0):
    op = rm.Entry("operator", "op.cmp", args=(("a", "expr"), ("rel", "rel"), ("b", "expr")))
    return ("op", op, [("m", _m(measure)), ("v", rel), ("v", level)])


def _outside(measure, allowed):
    op = rm.Entry("operator", "op.ic_any_outside", args=(("a", "expr"), ("set", "expr")))
    return ("op", op, [("m", _m(measure)), ("v", list(allowed))])


def _ix_rule(key="seat", rid="r0e0e0e0e"):
    return _Rule(id=rid, when=_cmp("ic.seat.gdig_not_ok"), show=[(key, _m("ic.seat.index")),
                                                                 ("n", _m("ic.seat.gdig_not_ok"))])


def _plug_rule(rid="r0f0f0f0f", key="seat", when=None):
    return _Rule(id=rid, when=when if when is not None else _cmp("ic.seat.plug_names", "ne", 0),
                 show=[(key, _m("ic.seat.index")), ("plugins", _m("ic.seat.plug_names"))])


def _sitting(kind="sitting.binomial_vs_own", rid="r0b0b0b0b"):
    return _Rule(id=rid, scope="sitting",
                 sitting=(rm.Entry("sitting", kind), {"successes": "side.shots_hit", "trials": "side.shots_fired",
                                                      "num": "side.shots_hit", "den": "side.shots_fired"}, {}),
                 show=[("s", "successes"), ("t", "trials"), ("p", "p"), ("r", "rate"), ("o", "own_rate")])


def _row(rule_id, details, scope="game", dk=DK, **over):
    r = {"id": 501, "rule_id": rule_id, "scope": scope, "domain": "seat", "dedup_key": dk, "rules_rev": "rev1",
         "match_id": MID, "details": details, "first_found_at": ENDED,
         "computed_at": ENDED, "changed_at": ENDED, "flag_id": None,
         "ended_at": ENDED, "is_ranked": True, "series_id": None, "player1_id": PA, "player2_id": PB,
         "room": ROOM, "s1": STEAM_A, "n1": "PlayerA", "s2": STEAM_B, "n2": "PlayerB",
         "flag_created": None, "flag_reviewed": None, "flag_reason": None, "g1": 3, "g2": 3}
    r.update(over)
    return r


def _item(rule, details, orders=None, **over):
    return cp.finding_item(_row(rule.id, details, **over), {rule.id: rule}, None, orders=orders)


def _marks(it):
    return [(p["side"], p["marked"], p["role"]) for p in it["players"]]


def _no_player_named(sentence):
    return not any(w in sentence for w in ("PlayerA", "PlayerB", STEAM_A, STEAM_B))


class _Res:
    def __init__(self, rows):
        self.rows = [dict(r) for r in rows]

    def mappings(self):
        return self

    def all(self):
        return self.rows


class _DB:
    """Answers every findings statement with its rows and every other
    statement with none (a sitting finding needs no record lookup)."""

    def __init__(self, rows):
        self.rows = rows

    async def execute(self, clause, params=None):
        return _Res(self.rows if "FROM seat_evidence_findings f" in str(clause) else [])


class _RS:
    rev = "rev1"
    params = {}

    def __init__(self, rules):
        self.rules = rules

    def render_line(self, rule, items):
        return "made-up line"


class _Req:
    def __init__(self, **q):
        self.query_params = q


def _run(co):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(co)
    finally:
        loop.close()


# -- C1: a rate finding keyed to a non-player counts for nobody, in every count ------------------

def test_xs_c1_a_rate_finding_keyed_to_a_non_player_marks_nobody_in_any_count(monkeypatch):
    rule = _sitting("sitting.rate_vs_own")
    cp_active.use(monkeypatch, lambda: ("loaded", _RS([rule]), None))
    det = {"items": [dict(SIT_ITEM)]}
    for dk, want in ((OFF_DK, 0), (SIT_DK, 1)):          # A|C: no proof; control A|B: the subject A
        assert cp.marked_of(rule, dk, det, (PA, PB)) == (({PA}, set()) if want else (None, None)), dk
        row = _row(rule.id, det, scope="sitting", dk=dk)
        it = cp.finding_item(row, {rule.id: rule}, _RS([rule]))
        assert it["about_state"] == ("named" if want else "unknown"), dk
        # /player: games_named and each cheat's named split (build_player: games_split, _counts_for)
        assert cp.games_split(STEAM_A, [it])["games_named"] == want, dk
        assert cp.games_split(STEAM_B, [it])["games_named"] == 0, dk
        # (lane W's base_ids: the finding is inside its check's base, so only the marking decides)
        inb = {it["id"]}
        a_counts = cp._counts_for(PA, STEAM_A, [it], inb, inb)["unlabelled"]["classes"]
        assert cp.split_games(a_counts)["games_named"] == want, dk
        assert cp.split_games(cp._counts_for(PB, STEAM_B, [it], inb, inb)["unlabelled"]["classes"])["games_named"] == 0, dk
        # /players: its own about_of over PLAYERS_SQL's rows
        body = _run(cp.build_players(_DB([row]), _Req()))
        rows = {p["steam_id"]: p for p in body["players"]}
        assert rows[STEAM_A]["games_named"] == want, (dk, rows)
        assert [c["rule_id"] for c in rows[STEAM_A]["by_check"]] == ([rule.id] if want else []), dk
        b = rows.get(STEAM_B)
        if want:                      # a finding that names A does not count for B at all
            assert b is None, (dk, b)
        else:                         # a finding that names nobody counts for B as unnamed only
            assert b["games_named"] == 0 and b["games_unnamed"] == 1 and b["by_check"] == [], (dk, b)
        # /cheats: players_marked
        marked, read = _run(cp._cheats_marked(_DB([row]), _RS([rule]), {rule.id: rule}, ENDED))
        assert marked.get(rule.id, set()) == ({STEAM_A} if want else set()) and read == {rule.id: 1}, dk


# -- C2: a name allowed for one name measure is still found in another ---------------------------

def _owner_rule():
    """Allows X as a patch owner; tests the plugin list against ALLOWED only."""
    return _Rule(id="r0a0a0a0a",
                 when=("any", [_outside("ic.seat.plug_names", [ALLOWED]), _outside("ic.seat.hp_owner_names", [X])]),
                 show=[("witness", _m("ic.seat.index")), ("plugins", _m("ic.seat.plug_names")),
                       ("owners", _m("ic.seat.hp_owner_names"))])


def test_xs_c2_a_name_allowed_as_a_patch_owner_is_still_found_in_the_plugin_list():
    rule = _owner_rule()
    it = _item(rule, {"items": [{"witness": 0, "plugins": [X], "owners": []}]}, orders=ORD)
    assert it["plugin"] is not None and it["plugin"]["names"] == [X], it["plugin"]
    assert {b["steam_id"]: b["names"] for b in it["plugin"]["by_player"]} == {STEAM_A: [X]}
    assert _marks(it) == [("p1", False, "witness"), ("p2", True, "marked")]      # round rw: the key marks
    assert it["sentence"] == "PlayerA's client listed these names: %s." % X
    assert [g["names"] for g in cp.player_plugins(STEAM_A, [it])] == [[X]]
    assert cp.player_plugins(STEAM_B, [it]) == []
    rows = [_row(rule.id, {"items": [{"witness": 0, "plugins": [X], "owners": []}]})]
    assert [(g["steam_id"], g["names"]) for g in cp.plugin_rows(rows, {rule.id: rule}, ORD)] == [(STEAM_A, [X])]
    # control: X as a patch owner is what the check's own owner test allows: never said to be found
    own = _item(rule, {"items": [{"witness": 0, "plugins": [], "owners": [X]}]}, orders=ORD)
    assert own["plugin"] is None and "client listed these names" not in own["sentence"]
    # control: ALLOWED in the plugin list stays allowed
    ok = _item(rule, {"items": [{"witness": 0, "plugins": [ALLOWED], "owners": []}]}, orders=ORD)
    assert ok["plugin"] is None


# -- C3: an empty plugin name is no name ---------------------------------------------------------

def test_xs_c3_an_empty_plugin_name_accuses_nobody_and_makes_no_history_row():
    rule = _plug_rule()
    for empty in ([""], ["", "   "], ["", cp.MOD_PLUGIN_ID]):
        det = {"items": [{"seat": 0, "plugins": empty}]}
        it = _item(rule, det, orders=ORD)
        assert it["plugin"] is None, (empty, it["plugin"])
        assert it["sentence"] == cp.rule_sentence(rule) and "client listed these names" not in it["sentence"], empty
        assert cp.player_plugins(STEAM_A, [it]) == [] and cp.player_plugins(STEAM_B, [it]) == [], empty
        assert cp.plugin_rows([_row(rule.id, det)], {rule.id: rule}, ORD) == [], empty
        assert cp.foreign_names(empty) == [], empty
    # control: a real name beside an empty one is found, on the player whose record holds it
    it = _item(rule, {"items": [{"seat": 0, "plugins": ["", X]}]}, orders=ORD)
    assert it["plugin"]["names"] == [X]
    assert {b["steam_id"]: b["names"] for b in it["plugin"]["by_player"]} == {STEAM_A: [X]}


# -- C7: every decoded number finite, arrays included ---------------------------------------------

BIG = json.loads("1" * 400 + ".5")          # a legal JSONB decimal; the driver's json.loads makes it inf


def test_xs_c7_a_stored_array_holding_a_number_that_decodes_as_infinity_still_answers():
    assert BIG == float("inf")
    rule = _ix_rule("seat")
    det = {"items": [{"seat": 0, "n": [BIG, 2, -BIG, float("nan")], "m": {"deep": [BIG, 1.5]}}]}
    it = _item(rule, det, orders=ORD)
    vals = {n["name"]: n["value"] for n in it["numbers"][0]}
    assert vals["n"] == [None, 2, None, None] and vals["m"] == {"deep": [None, 1.5]}, vals
    assert JSONResponse(content=it).status_code == 200
    json.dumps(it, allow_nan=False)
    # a sentence never carries a stored number that cannot be shown
    sit = _item(_sitting("sitting.binomial_vs_own"), {"items": [dict(SIT_ITEM, s=BIG)]}, scope="sitting", dk=SIT_DK)
    assert "inf" not in sit["sentence"], sit["sentence"]
    # the full views of a game: the identity view hands over decoded details as stored
    views = cp._loaded_views({"identity_clock": {"games": [{"findings": [
        {"rules_rev": "rev1", "details": {"items": [{"x": [BIG, 3]}]}}], "fits": [{"fit": {"a": BIG}}]}]}}, "rev1")
    g = views["identity_clock"]["games"][0]
    assert g["findings"][0]["details"]["items"][0]["x"] == [None, 3] and g["fits"][0]["fit"] == {"a": None}
    assert JSONResponse(content=views).status_code == 200
    # control: finite numbers, lists and objects pass whole
    # measures with no list cap (WD7b ruling 3: a capped value without its record is no data)
    free = _Rule(id="r0e0e0e1e", when=_cmp("ic.seat.gclk_rate_ppm"), show=[("seat", _m("ic.seat.index")),
                 ("n", _m("ic.seat.gclk_rate_ppm")), ("m", _m("ic.seat.gclk_rate_ppm"))])
    ok = _item(free, {"items": [{"seat": 0, "n": [1, 2.5], "m": {"deep": [3]}}]}, orders=ORD)
    assert {n["name"]: n["value"] for n in ok["numbers"][0]} == {"n": [1, 2.5], "m": {"deep": [3]}}


# -- C12: a sentence names only an attributed player ----------------------------------------------

def test_xs_c12_a_rate_finding_that_marks_one_player_names_only_that_player():
    rule = _sitting("sitting.rate_vs_own")
    it = _item(rule, {"items": [dict(SIT_ITEM)]}, scope="sitting", dk=SIT_DK)
    assert _marks(it) == [("p1", True, "marked"), ("p2", False, None)]
    assert it["sentence"] == (
        "PlayerA: shots that hit out of their shots against the other player on 2026-12-18, tested against all "
        "players' games and above their own usual."), it["sentence"]
    itb = _item(rule, {"items": [dict(SIT_ITEM, subject_is_lo=False)]}, scope="sitting", dk=SIT_DK)
    assert _marks(itb) == [("p1", False, None), ("p2", True, "marked")]
    assert itb["sentence"].startswith("PlayerB: shots that hit out of their shots against the other player")
    assert "PlayerA" not in itb["sentence"] and STEAM_A not in itb["sentence"]
    # control: the opponent kind marks the opponent and holds the subject as witness: both attributed, both named
    op = _item(_sitting("sitting.binomial_vs_own"), {"items": [dict(SIT_ITEM)]}, scope="sitting", dk=SIT_DK)
    assert _marks(op) == [("p1", False, "witness"), ("p2", True, "marked")]
    assert op["sentence"].startswith("PlayerA") and "PlayerB" in op["sentence"], op["sentence"]
    # the step kind attributes nothing to anybody: neither is named
    step = _item(_sitting("sitting.step_ratio"), {"items": [dict(SIT_ITEM)]}, scope="sitting", dk=SIT_DK)
    assert _marks(step) == UNKNOWN and _no_player_named(step["sentence"]), step["sentence"]


# -- C13: a sitting key whose day fails its form marks nobody -------------------------------------

BAD_DAYS = ("", "PlayerB", "2026-13-01", "2026-02-30", "2026-12-18x", " 2026-12-18", "20261218")


def test_xs_c13_a_sitting_key_whose_day_fails_its_form_marks_nobody():
    rule = _sitting("sitting.rate_vs_own")
    det = {"items": [dict(SIT_ITEM)]}
    for day in BAD_DAYS:
        dk = "%s|%s|%s" % (PA, PB, day)
        assert cp.sitting_subjects(dk, det) == [], repr(day)
        assert cp.marked_of(rule, dk, det, (PA, PB)) == (None, None), repr(day)
        it = _item(rule, det, scope="sitting", dk=dk)
        assert it["about_state"] == "unknown" and _marks(it) == UNKNOWN, repr(day)
        assert cp.games_split(STEAM_A, [it])["games_named"] == 0, repr(day)
    # control: the pass's own form (str of a date) marks the subject
    assert cp.sitting_subjects(SIT_DK, det) == [(PA, PB)]
    ok = _item(rule, det, scope="sitting", dk=SIT_DK)
    assert ok["about_state"] == "named" and cp.games_split(STEAM_A, [ok])["games_named"] == 1


# -- C14: the stored lane must be the rule's lane, for sitting findings ---------------------------

def test_xs_c14_a_sitting_finding_stored_in_another_lane_marks_nobody(monkeypatch):
    rule = _sitting("sitting.rate_vs_own")
    assert cp.rule_lane(rule) == "seat"
    cp_active.use(monkeypatch, lambda: ("loaded", _RS([rule]), None))
    det = {"items": [dict(SIT_ITEM)]}
    for dom in ("combat", "card"):
        it = _item(rule, det, scope="sitting", dk=SIT_DK, domain=dom)
        assert it["lane"] == dom
        assert it["about_state"] == "unknown" and _marks(it) == UNKNOWN, dom
        assert _no_player_named(it["sentence"]), (dom, it["sentence"])
        assert cp.games_split(STEAM_A, [it])["games_named"] == 0, dom
        body = _run(cp.build_players(_DB([_row(rule.id, det, scope="sitting", dk=SIT_DK, domain=dom)]), _Req()))
        assert {p["steam_id"]: p["games_named"] for p in body["players"]} == {STEAM_A: 0, STEAM_B: 0}, dom
    # a row that does not say its lane proves nothing (every statement that feeds about_of selects f.domain)
    bare = _row(rule.id, det, scope="sitting", dk=SIT_DK)
    del bare["domain"]
    assert cp.finding_item(bare, {rule.id: rule}, None)["about_state"] == "unknown"
    assert "f.domain" in cp.PLAYERS_SQL.split("fp AS")[0] and "f.domain" in cp.PLAYERS_SQL.split("SELECT f.id")[-1]
    # control: the seat lane, stored as 'seat' or as null (seat_evidence.py writes no domain), marks the subject
    for dom in ("seat", None):
        ok = _item(rule, det, scope="sitting", dk=SIT_DK, domain=dom)
        assert ok["about_state"] == "named" and _marks(ok)[0] == ("p1", True, "marked"), dom
    body = _run(cp.build_players(_DB([_row(rule.id, det, scope="sitting", dk=SIT_DK)]), _Req()))
    assert {p["steam_id"]: p["games_named"] for p in body["players"]} == {STEAM_A: 1}   # B: no row (named A)


# -- C24: a malformed key is never the day of a sentence ------------------------------------------

def test_xs_c24_a_malformed_sitting_key_is_never_read_as_the_day():
    rule = _sitting("sitting.rate_vs_own")
    det = {"items": [dict(SIT_ITEM)]}
    for dk in ("PlayerB", "%s|PlayerB" % PA, "%s|%s|PlayerB" % (PA, PB), "a|b|PlayerB", "%s|%s|" % (PA, PB)):
        it = _item(rule, det, scope="sitting", dk=dk)
        assert it["about_state"] == "unknown", dk
        s = it["sentence"]
        assert _no_player_named(s), (dk, s)
        assert s == ("One player: shots that hit out of their shots against the other player on ?, tested against "
                     "all players' games and above their own usual."), (dk, s)
    # control: a key in the pass's form gives its day, also when it names nobody (a player who is not of the game)
    dk = "%s|%s|2026-12-18" % (PA, PC)
    other = _item(rule, det, scope="sitting", dk=dk)
    assert other["about_state"] == "unknown" and " on 2026-12-18, " in other["sentence"]


# -- C25: the page and the identity view read one stored value alike ------------------------------

C25_OBJ = {"items": [{"seat": 0, "n": 1}]}
# what the driver hands over: a jsonb object as a dict; a jsonb STRING scalar as a str (or bytes) holding its text
C25_RAWS = [C25_OBJ, json.dumps(C25_OBJ), json.dumps(C25_OBJ).encode(), "[1, 2]", '"text"']


def _c25_full_game(monkeypatch, lanes_rows):
    """build_game(full=1) over one game whose listed findings are `lanes_rows`
    ({lane: [(row id, rule id, stored details)]}, each row keyed in its lane's
    namespace). Each lane's view answers its own rows' findings, decoding the
    stored value the way that lane's own admin view does (seat_evidence :1013
    and card_evidence :1038 with se._jsonv, combat_evidence :693 with its
    _jsonv, identity_clock_evidence :808 with se._jsonv)."""
    import card_evidence
    import combat_evidence
    import identity_clock_evidence
    import seat_evidence as se
    import test_admin_cheat_page_fix_a as fa
    decode = {"seat": se._jsonv, "card": se._jsonv, "combat": combat_evidence._jsonv,
              "identity_clock": se._jsonv}
    mods = {"seat": (se, "admin_view"), "card": (card_evidence, "admin_view"),
            "combat": (combat_evidence, "admin_view"), "identity_clock": (identity_clock_evidence, "ice_admin_view")}
    rules, rows = [], []
    for lane, made in lanes_rows.items():
        dk = cp.view_finding_key(lane, "key1", PA, PB)
        for fid, rid, raw in made:
            rules.append(_Rule(id=rid, when=_cmp("ic.seat.gdig_not_ok"), show=[("n", _m("ic.seat.gdig_not_ok"))]))
            rows.append(_row(rid, raw, dk=dk, id=fid))

    def view_of(lane):
        async def view(db, **kw):
            mine = [r for r in rows if r["dedup_key"] == cp.view_finding_key(lane, "key1", PA, PB)]
            return {"games": [{"stable_game_key": "key1", "match_id": MID, "records": [],
                               "findings": [{"rule_id": r["rule_id"], "rules_rev": r["rules_rev"],
                                             "details": decode[lane](r["details"]), "posted_flag_id": None}
                                            for r in mine]}]}
        return view
    for lane, (mod, name) in mods.items():
        monkeypatch.setattr(mod, name, view_of(lane))
    rs = _RS(rules)
    cp_active.use(monkeypatch, lambda: ("loaded", rs, None))

    async def _no_audit(*a, **k):
        return None
    monkeypatch.setattr(cp, "audit", _no_audit)
    body = _run(cp.build_game(fa._DB(fa._World(findings=rows)), _Req(match_id=MID, full="1"), {"account_id": "x"}))
    items = {it["id"]: it for it in body["both"] + [x for c in body["columns"] for x in c["findings"]]}
    shown = {lane: {f["rule_id"]: f for g in body["views"][lane]["games"] for f in g["findings"]}
             for lane in lanes_rows}
    return items, shown


def test_xs_c25_the_page_and_the_identity_view_read_a_stored_details_value_alike(monkeypatch):
    # RULING (RL-JUDGED C25): identity_clock_evidence.ice_admin_view decodes a stored details value itself
    # (se._jsonv, :808) and is not changed in this batch; the page's full game view shows that view's entry
    # in the page's unreadable form whenever the page's own read makes the same finding unreadable.
    # The first form of this test compared read_details with se._jsonv directly: two functions no page fix
    # can bring together, so it now states the ruling's form through build_game(full=1).
    import seat_evidence as se
    assert isinstance(se._jsonv(C25_RAWS[1]), dict)      # baseline: the view alone shows object text as an object
    made = [(600 + i, "r0c25000%d" % i, raw) for i, raw in enumerate(C25_RAWS)]
    items, shown = _c25_full_game(monkeypatch, {"identity_clock": made})
    view = shown["identity_clock"]
    assert sorted(view) == sorted(rid for _f, rid, _r in made)
    assert [items[fid]["unreadable"] for fid, _r, _x in made] == [False, True, True, True, True]
    for fid, rid, raw in made:
        if items[fid]["unreadable"]:
            assert view[rid]["details"] is None and view[rid]["unreadable"] is True, (raw, view[rid])
        else:                                            # control: a readable finding is shown as the view gave it
            assert view[rid]["details"] == C25_OBJ and "unreadable" not in view[rid], (raw, view[rid])


def test_xc_c25_sweep_every_other_lane_view_shows_a_finding_the_page_reads_unreadable_alike(monkeypatch):
    # sweep: the seat, card and combat admin views decode the stored details on their own too (seat_evidence
    # :1013, card_evidence :1038, combat_evidence :693), so the full game view applies the same rule to them
    lanes = {"seat": 700, "card": 710, "combat": 720}
    made = {lane: [(base, "r0c25%s0" % lane[:2], C25_OBJ), (base + 1, "r0c25%s1" % lane[:2], json.dumps(C25_OBJ))]
            for lane, base in lanes.items()}
    items, shown = _c25_full_game(monkeypatch, made)
    for lane, rows in made.items():
        (ok_id, ok_rid, _o), (bad_id, bad_rid, _b) = rows
        assert (items[ok_id]["unreadable"], items[bad_id]["unreadable"]) == (False, True), lane
        assert shown[lane][bad_rid]["details"] is None and shown[lane][bad_rid]["unreadable"] is True, lane
        assert shown[lane][ok_rid]["details"] == C25_OBJ and "unreadable" not in shown[lane][ok_rid], lane


# -- C26: plugin names are gathered in linear work ------------------------------------------------

class _Name(str):
    """A plugin name that counts the comparisons made with it."""
    eq = 0

    def __eq__(self, other):
        _Name.eq += 1
        return str.__eq__(self, other)

    def __ne__(self, other):
        return not self.__eq__(other)

    __hash__ = str.__hash__


def _plugin_rows_comparisons(n):
    rule = _plug_rule()
    rows = [_row(rule.id, {"items": [{"seat": 0, "plugins": [_Name("com.example.madeup.p%05d" % i)]}]}, id=1000 + i)
            for i in range(n)]
    orders = {1000 + i: [PA, PB] for i in range(n)}
    _Name.eq = 0
    got = cp.plugin_rows(rows, {rule.id: rule}, orders)
    assert len(got) == 1 and len(got[0]["names"]) == n and len(got[0]["shown"]) == n
    return _Name.eq


def test_xs_c26_one_players_distinct_plugin_names_cost_linear_comparisons():
    small, big = _plugin_rows_comparisons(100), _plugin_rows_comparisons(400)
    assert small > 0                         # the counter sees the comparisons (control)
    assert big <= 6 * small, (small, big)    # four times the findings: about four times the work, never sixteen
