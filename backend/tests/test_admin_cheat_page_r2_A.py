"""ORDER-R2 lane A: which record a stored index names (round 2's findings 1, 5, 6, 7, 23 and 43 of
r2.out; each test is named after the finding's line).

No database: lane A's stand-in world of test_admin_cheat_page_fix_a.py answers each statement by the
table it reads. The PostgreSQL half (the identity pass itself writing the rows, and the driver's own
hand-over of a jsonb value) is test_admin_cheat_page_r2_A_db.py. Rules and players are MADE UP; the
Steam ids are Sid's own test accounts."""
import asyncio

import admin_cheat_page as cp
import test_admin_cheat_page_fix_a as fa
from test_admin_cheat_page_fix_a import rules  # noqa: F401  (lane A's rule set stand-in)

PA, PB, MID, ROOM, KEY, DK, ENDED = fa.PA, fa.PB, fa.MID, fa.ROOM, fa.KEY, fa.DK, fa.ENDED
LATER = ENDED.replace(minute=7)
UNKNOWN = fa.UNKNOWN
# a game row of the last evaluation (proof b): final, evaluated under the finding's revision, processed
# in the transaction that wrote the finding (the finding rows of fa._row carry computed_at ENDED, rev1)
GAME_BARE = {"k": KEY, "lo": PA, "hi": PB, "n": 2, "mid": MID}        # the base's columns only
GAME_FINAL = dict(GAME_BARE, fin=ENDED, ev="rev1", pat=ENDED)


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def _findings(world):
    return {it["id"]: it for it in _run(cp.build_findings(fa._DB(world), fa._Req(limit="100")))["items"]}


# -- finding 5: the index keys are counted as KEYS, whatever their values --------------------------

def test_r2_5_an_item_holding_both_index_keys_names_nobody_whatever_the_values(rules):
    rule = fa._ix_rule("seat")
    rules(rule)
    both = [{"seat": 0, "witness": None, "n": 2}, {"seat": None, "witness": 0, "n": 2},
            {"witness": None, "seat": 1, "n": 2}]
    rows = [fa._row(rule.id, {"items": [it]}, id=600 + i) for i, it in enumerate(both)]
    rows.append(fa._row(rule.id, {"items": [{"seat": 0, "n": 2}]}, id=610))           # control
    got = _findings(fa._World(findings=rows, records=fa._recs_ab(), games=[GAME_FINAL]))
    for i in range(len(both)):
        it = got[600 + i]
        assert it["about_state"] == "unknown" and fa._marks(it) == UNKNOWN and it["recorded_by"] == [], both[i]
    assert got[610]["about_state"] == "named" and fa._marks(got[610])[0] == ("p1", True, "marked")
    # the reader itself: two keys present is no index; one key is
    assert cp.item_index({"seat": 0, "witness": None}, ("seat",), 2) is None
    assert cp.item_index({"seat": 0}, ("seat",), 2) == ("seat", 0)


def test_r2_5_a_plugin_finding_with_a_null_second_key_gives_no_player_its_names(rules):
    rule = fa._plug_rule()
    rules(rule)
    det = {"items": [{"seat": 0, "witness": None, "plugins": [fa.X]}]}
    it = _findings(fa._World(findings=[fa._row(rule.id, det, id=620)], records=fa._recs_ab(),
                             games=[GAME_FINAL]))[620]
    assert it["about_state"] == "unknown" and it["plugin"]["by_player"] == []
    ok = _findings(fa._World(findings=[fa._row(rule.id, {"items": [{"seat": 0, "plugins": [fa.X]}]}, id=621)],
                             records=fa._recs_ab(), games=[GAME_FINAL]))[621]                      # control
    assert ok["about_state"] == "named" and ok["plugin"]["by_player"][0]["names"] == [fa.X]


# -- findings 6 and 43: the stored value is read once and must be an object -------------------------

def test_r2_6_a_string_holding_object_text_is_unreadable_and_names_nobody():
    text = '{"items":[{"subject_is_lo":true}]}'
    assert cp.read_details(text) is None and cp.read_details(text.encode("utf-8")) is None
    rule = fa._sitting(kind="sitting.rate_vs_own")
    dk = "%s|%s|2026-12-18" % (PA, PB)
    it = fa._item(rule, text, scope="sitting", dk=dk)
    assert it["unreadable"] is True and it["about_state"] == "unknown" and fa._marks(it) == UNKNOWN
    assert it["sentence"] == cp.UNREADABLE_SENTENCE
    ok = fa._item(rule, {"items": [{"subject_is_lo": True}]}, scope="sitting", dk=dk)                 # control
    assert ok["unreadable"] is False and ok["about_state"] == "named"


def test_r2_43_items_null_is_unreadable_and_only_an_absent_key_is_the_empty_list():
    assert cp.read_details({"items": None}) is None
    rule = fa._ix_rule("seat")
    it = fa._item(rule, {"items": None})
    assert it["unreadable"] is True and it["sentence"] == cp.UNREADABLE_SENTENCE and it["numbers"] == []
    # control: an absent key is the empty list, and the finding stays readable
    assert cp.read_details({"notes": ["a note"]}) == {"notes": ["a note"], "items": []}
    absent = fa._item(rule, {"notes": ["a note"]})
    assert absent["unreadable"] is False and absent["notes"] == ["a note"]


# -- finding 7: one lane per finding in the whole answer ---------------------------------------------

def test_r2_7_a_row_whose_shown_lane_is_not_the_rules_lane_names_nobody(rules):
    rule = fa._ix_rule("seat")
    rules(rule)
    det = {"items": [{"seat": 0, "n": 2}]}
    rows = [fa._row(rule.id, det, id=700, domain="combat"), fa._row(rule.id, det, id=701, domain="card"),
            fa._row(rule.id, det, id=702)]                                            # control: domain seat
    got = _findings(fa._World(findings=rows, records=fa._recs_ab(), games=[GAME_FINAL]))
    for fid, lane in ((700, "combat"), (701, "card")):
        assert got[fid]["lane"] == lane
        assert got[fid]["about_state"] == "unknown" and fa._marks(got[fid]) == UNKNOWN, fid
        assert got[fid]["recorded_by"] == []
    assert got[702]["lane"] == "identity_clock" and got[702]["about_state"] == "named"


# -- finding 1: an index is read only under proof (a) one player or (b) the last evaluation ----------

def _order(games, recs=None, **row):
    r = fa._row("r0e0e0e0e", None, **row)
    world = fa._World(findings=[r], records=fa._recs_ab() if recs is None else recs, games=games)
    rows = world.answer(cp.GAME_ROW_SQL["identity_clock"], {
        "fids": [r["id"]], "keys": [KEY], "los": [PA], "his": [PB]})
    return cp.checked_order("identity_clock", r["dedup_key"], ROOM, MID, world.records if recs is None else recs,
                            rows)


def test_r2_1_a_two_player_list_is_read_only_against_the_last_evaluations_game_row():
    assert _order([GAME_FINAL]) == [PA, PB]                                                # control: (b)
    # the reviewer's case: the count agrees with the list now, but the game row is of a LATER
    # evaluation than the one that wrote this finding (a kept posted finding)
    assert _order([dict(GAME_FINAL, pat=LATER)]) == []
    assert _order([dict(GAME_FINAL, fin=None)]) == []                                     # not final
    assert _order([dict(GAME_FINAL, ev="rev0")]) == []                                    # another revision
    assert _order([dict(GAME_FINAL, ev=None)]) == []
    assert _order([dict(GAME_FINAL, pat=None)]) == []
    assert _order([dict(GAME_FINAL, n=3)]) == []                                          # the count differs
    assert _order([dict(GAME_FINAL)], computed_at=LATER) == []
    assert _order([dict(GAME_FINAL)], rules_rev="rev0") == []
    # the base's own game row (no proof-b columns): nobody
    assert _order([GAME_BARE]) == []


def test_r2_1_one_player_in_the_list_marks_by_proof_a_on_any_game_row_state():
    only_a = [{"id": 8, "k": KEY, "seat": PA, "other": PB, "room": ROOM}]
    for g in (dict(GAME_BARE, n=1), dict(GAME_FINAL, n=1, fin=None, pat=LATER), dict(GAME_BARE, n=5)):
        assert _order([g], recs=only_a) == [PA], g
    # (a) is EVERY record: one record of B among A's is no longer one player
    two_a_one_b = only_a + [{"id": 9, "k": KEY, "seat": PB, "other": PA, "room": ROOM},
                            {"id": 10, "k": KEY, "seat": PA, "other": PB, "room": ROOM}]
    assert _order([dict(GAME_BARE, n=3)], recs=two_a_one_b) == []
    # proof I's other conditions still stand under (a): another match's game row, or no game row
    assert _order([dict(GAME_BARE, n=1, mid=fa.MID_AC)], recs=only_a) == []
    assert _order([], recs=only_a) == []


def test_r2_1_the_findings_read_marks_by_the_last_evaluation_only(rules):
    rule = fa._ix_rule("seat")
    rules(rule)
    det = {"items": [{"seat": 0, "n": 2}]}
    world = fa._World(findings=[fa._row(rule.id, det, id=800)], records=fa._recs_ab(),
                      games=[dict(GAME_FINAL, pat=LATER)])
    it = _findings(world)[800]
    assert it["about_state"] == "unknown" and fa._marks(it) == UNKNOWN
    world.games = [GAME_FINAL]                                                            # control
    it = _findings(world)[800]
    assert it["about_state"] == "named" and fa._marks(it)[0] == ("p1", True, "marked")


# -- finding 23: the batch is indexed once ----------------------------------------------------------

class _Counted(dict):
    """A row that counts every read of a field (the counter of the test)."""
    reads = [0]

    def __getitem__(self, k):
        self.reads[0] += 1
        return dict.__getitem__(self, k)

    def get(self, k, default=None):
        self.reads[0] += 1
        return dict.get(self, k, default)


def _batch(n):
    """n indexed findings, each of its own two-record game (its own key, room and match)."""
    rule = fa._ix_rule("seat")
    rows, recs, games = [], [], []
    for i in range(n):
        key, room, mid = "kk%d" % i, "room%d" % i, "1b2c3d4e-0000-4000-8000-%012d" % (100 + i)
        rows.append(fa._row(rule.id, {"items": [{"seat": 0, "n": 2}]}, id=10000 + i, match_id=mid, room=room,
                            dedup_key="identity %s|%s|%s" % (key, PA, PB)))
        recs += [{"id": 2 * i + 1, "k": key, "seat": PA, "other": PB, "room": room},
                 {"id": 2 * i + 2, "k": key, "seat": PB, "other": PA, "room": room}]
        games.append({"k": key, "lo": PA, "hi": PB, "n": 2, "mid": mid, "fin": ENDED, "ev": "rev1", "pat": ENDED,
                      "fid": 10000 + i, "frev": "rev1", "fat": ENDED, "fdom": "seat"})
    return rule, rows, recs, games


def _reads(n, monkeypatch):
    rule, rows, recs, games = _batch(n)

    async def rows_of(db, sql, params=None):
        if sql == cp.ORDER_SQL["identity_clock"]:
            return [_Counted(r) for r in recs]
        if sql == cp.GAME_ROW_SQL["identity_clock"]:
            return [_Counted(g) for g in games]
        raise AssertionError(sql)
    monkeypatch.setattr(cp, "_cp_rows", rows_of)
    _Counted.reads[0] = 0
    orders = _run(cp.seat_orders(None, rows, {rule.id: rule}))
    assert len(orders) == n and all(orders[10000 + i] == [PA, PB] for i in range(n))       # every order read
    return _Counted.reads[0]


def test_r2_23_the_lookup_work_grows_with_the_findings_not_with_their_square(monkeypatch):
    small, big = _reads(40, monkeypatch), _reads(160, monkeypatch)
    # linear work: four times the findings is about four times the reads; the square would be sixteen
    assert big <= 5 * small, (small, big)
    assert big <= 40 * 160, big
