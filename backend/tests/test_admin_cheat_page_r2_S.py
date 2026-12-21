"""ORDER-R2 lane S: sitting findings, sentences, plugins. Each test is named
after the line of round 2's report it answers (r2.out): 2 (a sentence names a
player only when the attribution does), 3 (`truncated` is whole only when
absent or exactly false), 4 (a sitting key is read only in the order and
letter form the sitting pass writes), 8 (a plugin finding's sentence, mark and
history come from by_player), 9 (a plugin statement only from a stored name
the check does not allow), 38 (a stored number that cannot be converted is
shown as no number; the read still answers).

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
KEY = "key1"
DK = "identity %s|%s|%s" % (KEY, PA, PB)
SIT_DK = "%s|%s|2026-12-18" % (PA, PB)        # review_rules.sitting_items: norm_pair order, lower id first
X = "com.example.madeup.helper"
ALLOWED = "com.example.madeup.allowed"
ENDED = dt.datetime(2026, 12, 18, 10, tzinfo=dt.timezone.utc)
KINDS = ("sitting.rate_vs_own", "sitting.binomial_vs_own", "sitting.step_ratio")
UNKNOWN = [("p1", None, None), ("p2", None, None)]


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


def _either_rule():
    """Fires on an unlisted plugin name OR on a record conflict (the
    reviewer's rule of finding 9)."""
    return _plug_rule(rid="r0c0c0c0c", when=("any", [_outside("ic.seat.plug_names", [ALLOWED]),
                                                     _cmp("ic.seat.record_conflict", "eq", 1)]))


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


def _no_player_named(sentence):
    return not any(w in sentence for w in ("PlayerA", "PlayerB", STEAM_A, STEAM_B))


# -- 2: a sentence names a player only when the attribution does ----------------------------

SIT_ITEM = {"subject_is_lo": True, "s": 3, "t": 40, "p": 0.4, "r": 0.5, "o": 0.3}


def test_r2_2_a_cut_sitting_finding_names_nobody_in_its_sentence_and_says_not_whom_it_points_at():
    for kind in KINDS:
        rule = _sitting(kind)
        cut = _item(rule, {"items": [dict(SIT_ITEM)], "truncated": True}, scope="sitting", dk=SIT_DK)
        assert cut["about_state"] == "unknown" and _marks(cut) == UNKNOWN, kind
        s = cut["sentence"]
        assert _no_player_named(s), (kind, s)
        assert "points at" not in s, (kind, s)
        assert s.startswith("One player"), (kind, s)          # the item's own line, in neutral words
        # control: the same finding with a whole list names, through the same lines
        ok = _item(rule, {"items": [dict(SIT_ITEM)]}, scope="sitting", dk=SIT_DK)
        assert ok["about_state"] == "named" and ok["sentence"].startswith("PlayerA"), kind
    named = _item(_sitting(), {"items": [dict(SIT_ITEM)]}, scope="sitting", dk=SIT_DK)
    assert named["sentence"].endswith("This points at PlayerB, not at PlayerA.")


def test_r2_2_a_sitting_finding_whose_key_names_another_player_names_nobody_in_its_sentence():
    # PC is not a player of this game: proof S refuses for EVERY kind (S2: the key's two ids are the shown pair),
    # so no line may name PlayerA either
    dk = "%s|%s|2026-12-18" % (PA, PC)
    for kind in KINDS:
        it = _item(_sitting(kind), {"items": [dict(SIT_ITEM)]}, scope="sitting", dk=dk)
        assert it["about_state"] == "unknown" and _marks(it) == UNKNOWN, kind
        assert _no_player_named(it["sentence"]) and "points at" not in it["sentence"], (kind, it["sentence"])
    # control: the same rate_vs_own finding under the game's own key names PA through the same lines (and
    # only PA: lane XS C12, the opponent has no attributed role)
    it = _item(_sitting("sitting.rate_vs_own"), {"items": [dict(SIT_ITEM)]}, scope="sitting", dk=SIT_DK)
    assert it["about_state"] == "named" and _marks(it) == [("p1", True, "marked"), ("p2", False, None)]
    assert it["sentence"].startswith("PlayerA: shots that hit out of their shots against the other player")


# -- 3: `truncated` is whole only when absent or exactly the bool false ----------------------

CUT_VALUES = [None, 0, 0.0, "", "false", [], {}, 1, True]


def test_r2_3_a_sitting_finding_whose_truncated_is_null_or_zero_names_nobody():
    rule = _sitting("sitting.rate_vs_own")
    for tv in CUT_VALUES:
        it = _item(rule, {"items": [{"subject_is_lo": True, "r": 0.5}], "truncated": tv}, scope="sitting", dk=SIT_DK)
        assert it["about_state"] == "unknown" and _marks(it) == UNKNOWN, repr(tv)
        assert it["truncated"] is True, repr(tv)
        assert cp.games_split(STEAM_A, [it])["games_named"] == 0, repr(tv)
    for whole in ({}, {"truncated": False}):                       # controls: absent, exactly false
        it = _item(rule, dict(whole, items=[{"subject_is_lo": True, "r": 0.5}]), scope="sitting", dk=SIT_DK)
        assert it["about_state"] == "named" and _marks(it)[0] == ("p1", True, "marked"), whole
        assert it["truncated"] is False and cp.games_split(STEAM_A, [it])["games_named"] == 1, whole


def test_r2_3_an_identity_finding_whose_truncated_is_null_or_zero_names_nobody():
    rule = _ix_rule("seat")
    for tv in CUT_VALUES:
        it = _item(rule, {"items": [{"seat": 0, "n": 2}], "truncated": tv}, orders={501: [PA, PB]})
        assert it["about_state"] == "unknown" and _marks(it) == UNKNOWN and it["recorded_by"] == [], repr(tv)
        assert it["truncated"] is True, repr(tv)
    for whole in ({}, {"truncated": False}):
        it = _item(rule, dict(whole, items=[{"seat": 0, "n": 2}]), orders={501: [PA, PB]})
        assert it["about_state"] == "named" and _marks(it)[0] == ("p1", True, "marked"), whole
        assert it["truncated"] is False, whole


# -- 4: the sitting key in the pass's order and letter form ---------------------------------

def test_r2_4_a_sitting_key_whose_ids_are_not_in_the_passes_order_names_nobody():
    assert PA < PB                       # review_rules.norm_pair: str(a) < str(b) is the lower id
    rule = _sitting("sitting.rate_vs_own")
    det = {"items": [{"subject_is_lo": True, "r": 0.5}]}
    rev = _item(rule, det, scope="sitting", dk="%s|%s|2026-12-18" % (PB, PA))
    assert rev["about_state"] == "unknown" and _marks(rev) == UNKNOWN
    assert cp.games_split(STEAM_B, [rev])["games_named"] == 0
    assert _no_player_named(rev["sentence"])
    ok = _item(rule, det, scope="sitting", dk=SIT_DK)             # control: the pass's order marks the lower id
    assert ok["about_state"] == "named" and _marks(ok) == [("p1", True, "marked"), ("p2", False, None)]


def test_r2_4_a_sitting_key_in_another_letter_form_reads_no_subject():
    det = {"items": [{"subject_is_lo": True}]}
    assert cp.sitting_subjects(SIT_DK, det) == [(PA, PB)]                                   # control
    assert cp.sitting_subjects("%s|%s|2026-12-18" % (PB, PA), det) == []
    assert cp.sitting_subjects("%s|%s|2026-12-18" % (PA.upper(), PB.upper()), det) == []   # same order, capitals
    assert cp.sitting_subjects("%s|%s|2026-12-18" % (PA, PB.upper()), det) == []


# -- S2: the key's two ids are exactly the two shown players --------------------------------

def test_r2_s2_a_subject_finding_whose_key_names_a_non_player_marks_nobody():
    rule = _sitting("sitting.rate_vs_own")                  # about the subject
    det = {"items": [dict(SIT_ITEM)]}                         # subject_is_lo true
    # PA|PC: the subject PA is player 1, the other id is no player here; PB|PC: the subject PB is player 2
    for dk in ("%s|%s|2026-12-18" % (PA, PC), "%s|%s|2026-12-18" % (PB, PC)):
        off = _item(rule, det, scope="sitting", dk=dk)
        assert off["about_state"] == "unknown" and _marks(off) == UNKNOWN, dk
        s = off["sentence"]
        assert _no_player_named(s) and "points at" not in s, (dk, s)
        assert s.startswith("One player: shots that hit out of their shots against the other player"), (dk, s)
        assert cp.games_split(STEAM_A, [off])["games_named"] == 0, dk
        assert cp.games_split(STEAM_B, [off])["games_named"] == 0, dk
        assert cp.marked_of(rule, dk, det, (PA, PB)) == (None, None), dk


def test_r2_s2_controls_the_shown_pair_still_marks_and_a_bad_pair_is_no_proof():
    det = {"items": [dict(SIT_ITEM)]}
    rate, opp = _sitting("sitting.rate_vs_own"), _sitting("sitting.binomial_vs_own")
    # the right pair, either order: the subject kind marks the subject, the opponent kind the opponent
    assert cp.marked_of(rate, SIT_DK, det, (PA, PB)) == ({PA}, set())
    assert cp.marked_of(rate, SIT_DK, det, (PB, PA)) == ({PA}, set())
    assert cp.marked_of(opp, SIT_DK, det, (PA, PB)) == ({PB}, {PA})
    ok = _item(rate, det, scope="sitting", dk=SIT_DK)
    assert ok["about_state"] == "named" and _marks(ok) == [("p1", True, "marked"), ("p2", False, None)]
    op = _item(opp, det, scope="sitting", dk=SIT_DK)
    assert op["about_state"] == "named" and _marks(op) == [("p1", False, "witness"), ("p2", True, "marked")]
    # a pair that holds one id twice, one id, three ids, or an id in another letter form: no proof
    for bad in ((PA, PA), (PA,), (PA, None), (PA, PB, PC), (PA.upper(), PB)):
        for kind, rule in (("rate_vs_own", rate), ("binomial_vs_own", opp)):
            assert cp.marked_of(rule, SIT_DK, det, bad) == (None, None), (kind, bad)


# -- 8: a plugin finding's sentence, mark and history from by_player ------------------------

def test_r2_8_a_witness_item_with_a_name_is_said_of_the_record_that_holds_it():
    rule = _plug_rule(key="witness")
    it = _item(rule, {"items": [{"witness": 0, "plugins": [X]}]}, orders={501: [PA, PB]})
    assert {b["steam_id"]: b["names"] for b in it["plugin"]["by_player"]} == {STEAM_A: [X]}
    assert it["about_state"] == "named"
    # round rw (M1): the witness key names B; A's record holds the name, said of A's client only
    assert _marks(it) == [("p1", False, "witness"), ("p2", True, "marked")]
    assert it["sentence"] == "PlayerA's client had a plugin loaded that is not part of the mod: %s." % X
    assert "PlayerB" not in it["sentence"]
    assert cp.player_plugins(STEAM_B, [it]) == []
    assert [g["names"] for g in cp.player_plugins(STEAM_A, [it])] == [[X]]


def test_r2_8_a_player_whose_own_items_hold_no_name_is_never_said_to_have_one():
    rule = _plug_rule()
    it = _item(rule, {"items": [{"seat": 0, "plugins": [X]}, {"seat": 1, "plugins": []}]},
               orders={501: [PA, PB]})
    # round rw (M1): both seat items name their own records, so the index marks both; the names are
    # said of A's record only, the one that holds them
    assert _marks(it) == [("p1", True, "marked"), ("p2", True, "marked")]
    assert "PlayerB" not in it["sentence"] and X in it["sentence"]
    assert [b["steam_id"] for b in it["plugin"]["by_player"]] == [STEAM_A]
    assert cp.player_plugins(STEAM_B, [it]) == []
    # control: both records hold a name, both players are marked, each with their own
    both = _item(rule, {"items": [{"seat": 0, "plugins": [X]}, {"seat": 1, "plugins": [X]}]},
                 orders={501: [PA, PB]})
    assert [p["marked"] for p in both["players"]] == [True, True] and "PlayerB's client" in both["sentence"]


def test_r2_8_overview_rows_list_only_the_player_whose_record_holds_the_name():
    rule = _plug_rule(key="witness")
    rows = [_row(rule.id, {"items": [{"witness": 0, "plugins": [X]}]})]
    got = cp.plugin_rows(rows, {rule.id: rule}, {501: [PA, PB]})
    assert [(g["steam_id"], g["names"]) for g in got] == [(STEAM_A, [X])]


# -- 9: a plugin statement only from a stored name the check does not allow ------------------

def test_r2_9_a_rule_that_only_mentions_the_plugin_measure_makes_no_plugin_statement():
    rule = _either_rule()
    assert cp.is_plugin_rule(rule) and cp.rule_allowed_names(rule) == {ALLOWED}
    it = _item(rule, {"items": [{"seat": 0, "plugins": [ALLOWED]}]}, orders={501: [PA, PB]})
    assert it["plugin"] is None
    assert it["sentence"] == cp.rule_sentence(rule) and "client had a plugin" not in it["sentence"]
    assert cp.player_plugins(STEAM_A, [it]) == []
    assert _marks(it)[0] == ("p1", True, "marked")          # an ordinary finding: the index names A's record
    rows = [_row(rule.id, {"items": [{"seat": 0, "plugins": [ALLOWED]}]})]
    assert cp.plugin_rows(rows, {rule.id: rule}, {501: [PA, PB]}) == []
    # control: a stored name the check does not allow is the plugin statement
    found = _item(rule, {"items": [{"seat": 0, "plugins": [ALLOWED, X]}]}, orders={501: [PA, PB]})
    assert found["plugin"]["names"] == [X]
    assert found["sentence"] == "PlayerA's client had a plugin loaded that is not part of the mod: %s." % X


def test_r2_9_a_finding_that_names_nobody_and_holds_no_found_name_makes_no_plugin_statement():
    rule = _either_rule()
    it = _item(rule, {"items": [{"seat": 0, "plugins": [ALLOWED]}]}, orders={})
    assert it["about_state"] == "unknown" and it["plugin"] is None
    assert it["sentence"] == cp.rule_sentence(rule)


# -- 38: a stored number that cannot be converted --------------------------------------------

HUGE = 10 ** 400               # a legal JSONB integer; float(HUGE) raises OverflowError


def test_r2_38_a_sitting_fraction_too_large_for_a_float_is_shown_as_no_number():
    for kind in KINDS:
        det = {"items": [{"subject_is_lo": True, "s": 3, "t": 40, "p": HUGE, "r": HUGE, "o": 1e307}]}
        it = _item(_sitting(kind), det, scope="sitting", dk=SIT_DK)
        vals = {n["name"]: n["value"] for n in it["numbers"][0]}
        assert vals["p"] is None and vals["r"] is None and vals["o"] is None, (kind, vals)
        assert vals["s"] == 3 and vals["t"] == 40, kind
        json.dumps(it, allow_nan=False)
    rate = _item(_sitting("sitting.rate_vs_own"), {"items": [{"subject_is_lo": True, "r": HUGE, "o": HUGE}]},
                 scope="sitting", dk=SIT_DK)
    assert rate["sentence"] == ("PlayerA: shots that hit out of their shots against the other player on 2026-12-18, "
                                "compared with their own rate in their other games (" + cp.TOO_LARGE_WORDS + ").")
    assert cp.sitting_value("rate", 0.54) == (0.54, "measured")                     # control


def test_r2_38_a_stored_number_that_decodes_as_infinity_is_shown_as_no_number():
    # PostgreSQL JSONB holds 1e400; json.loads (the driver's decoder) makes it inf, which no JSON answer carries
    assert json.loads("1e400") == float("inf")
    rule = _ix_rule("seat")
    it = _item(rule, {"items": [{"seat": 0, "n": json.loads("1e400")}]}, orders={501: [PA, PB]})
    assert [n["value"] for n in it["numbers"][0] if n["name"] == "n"] == [None]
    assert JSONResponse(content=it).status_code == 200
    # a measure with no list cap (WD7b ruling 3: a capped value without its record is no data)
    free = _Rule(id="r0e0e0e1e", when=_cmp("ic.seat.gclk_rate_ppm"), show=[("seat", _m("ic.seat.index")),
                                                                         ("n", _m("ic.seat.gclk_rate_ppm"))])
    ok = _item(free, {"items": [{"seat": 0, "n": 2.5}]}, orders={501: [PA, PB]})           # control
    assert [n["value"] for n in ok["numbers"][0] if n["name"] == "n"] == [2.5]


class _Res:
    def __init__(self, rows):
        self.rows = [dict(r) for r in rows]

    def mappings(self):
        return self

    def all(self):
        return self.rows


class _SitDB:
    """Answers the findings statement with its rows and every other statement
    with none (a sitting finding needs no record lookup)."""

    def __init__(self, rows):
        self.rows = rows

    async def execute(self, clause, params=None):
        return _Res(self.rows if "FROM (SELECT * FROM seat_evidence_findings WHERE retired_reason IS NULL) f" in str(clause) else [])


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


def test_r2_38_the_findings_read_answers_with_a_number_too_large_for_a_float(monkeypatch):
    rule = _sitting("sitting.binomial_vs_own")
    cp_active.use(monkeypatch, lambda: ("loaded", _RS([rule]), None))
    row = _row(rule.id, {"items": [{"subject_is_lo": True, "s": 3, "t": 40, "p": HUGE}]}, scope="sitting",
               dk=SIT_DK)
    body = asyncio.new_event_loop().run_until_complete(cp.build_findings(_SitDB([row]), _Req()))
    resp = JSONResponse(content=body)
    assert resp.status_code == 200
    got = json.loads(resp.body)["items"][0]
    assert [n["value"] for n in got["numbers"][0] if n["name"] == "p"] == [None]
    assert "usually about" not in got["sentence"]
