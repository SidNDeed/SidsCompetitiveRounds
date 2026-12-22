"""The Cheats tab's reads and the checks of a day in ranked 2v2 or ranked FFA, without a database: every measure has
its words, `modes` says what the loaded revision judges, no helper files such a check or finding under another lane,
and one stored row becomes one entry of `mode_findings`.

Every rule, id, level, name and value is MADE UP (cheat_modes_kit). The statements and the whole answers run in
test_admin_cheat_page_db.py.
"""

import asyncio
import datetime
import inspect
import json
import os
import sys
import types
import uuid

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import admin_cheat_page as cp  # noqa: E402
import cheat_modes_kit as mk  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402
from test_admin_cheat_page import _cmp, _Rule  # noqa: E402

P =[str(uuid.UUID(int=9000 + i)) for i in range(4)]
GAME = str(uuid.UUID(int=77))
AT = datetime.datetime(2026, 3, 9, 20, 0, tzinfo=datetime.timezone.utc)


@pytest.fixture(scope="module")
def load(tmp_path_factory):
    """A loaded revision holding the given made-up mode rules beside the synthetic ones."""
    tmp = tmp_path_factory.mktemp("page")

    def make(*rules, base=None):
        doc = tk.synthetic_doc()
        doc["rules"] += list(rules)
        store, rev = tk.build_revision(tmp, doc, name="d%s" % uuid.uuid4().hex[:8])
        return rr.load_dir(os.path.join(store, "rules-" + rev))
    return make


@pytest.fixture(scope="module")
def full(load):
    return load(*(f(m) for m in mk.MODES for f in (mk.hit_rule, mk.block_rule)))


# -- the words -----------------------------------------------------------------------------------------------------

def without_words(measures):
    """The mode lane's registered entries with no row of their own in `measures`."""
    own = {row[0] for row in measures}
    return sorted(n for n, e in rm.REGISTRY.items() if e.kind in ("mode", "counter", "mode_sitting") and n not in own)


def test_every_mode_measure_has_a_row_of_its_own_in_plain_words():
    assert without_words(cp.MEASURES) == []
    mine = sorted(n for n, e in rm.REGISTRY.items() if e.kind in ("mode", "counter", "mode_sitting"))
    assert len(mine) == 8
    for name in mine:
        assert without_words([r for r in cp.MEASURES if r[0] != name]) == [name]
        words = cp.measure_info(name)[0]
        assert words and "_" not in words and name not in words


def test_every_output_a_mode_check_can_show_has_its_words():
    outs = {o for e in rm.REGISTRY.values() if e.kind == "mode_sitting" for o in e.outputs}
    assert outs == set(cp.MODE_OUTPUTS)
    assert all(w and "_" not in w for w, _u in cp.MODE_OUTPUTS.values())


def test_a_mode_check_is_named_in_plain_words(full):
    hit, block = full.rule(mk.ID_HIT["ffa"]), full.rule(mk.ID_BLOCK["2v2"])
    assert cp.rule_sentence(hit) == ("Looks at a player's shots that hit out of their shots on one day, compared with "
                                     "their own rate on their other days of the same mode.")
    assert cp.rule_sentence(block) == (
        "Looks at the right-click blocks that stopped a shot out of their right-click blocks of a player's opponents "
        "on one day, compared with each opponent's own rate in their games without that player; that player is named, "
        "as the one those games were played against.")
    assert cp.rule_label(hit) == "Shots that hit: day rate against own other days"
    assert cp.rule_label(block) == "Right-click blocks that stopped a shot: opponents' day against their own usual"
    assert cp.rule_measures(block) == ["counter.blocks_activated", "counter.blocks_successful"]
    assert cp.rule_about(hit) == cp.rule_about(block) == "subject"
    doc = cp.rule_doc(hit)
    assert (doc["lane"], doc["scope"], doc["index_keys"], doc["grade"]) == ("mode", "mode_sitting", [], "recorded")
    assert "mode=ranked FFA games" in doc["condition"] and "?" not in doc["condition"]
    assert dict(cp.rule_show_units(hit))["own"] == ("the player's own rate on their other days", "fraction")


# -- what the page says is judged -------------------------------------------------------------------------------------

NOT_YET = "Not judged yet."


def judged(rs, *looked):
    rows = cp.page_modes(rs, *looked)
    assert [r["mode"] for r in rows] == ["ranked_1v1", "casual_1v1", "ranked_2v2", "ffa", "1v2"]
    assert all(list(r) == ["mode", "judged", "words"] and type(r["judged"]) is bool and type(r["words"]) is str
               for r in rows)
    return {r["mode"]: (r["judged"], r["words"]) for r in rows}


def test_a_mode_is_judged_only_while_the_loaded_revision_holds_a_check_of_it(load, full):
    fixed = {"ranked_1v1": (True, "Judged: ranked 1v1 games."), "casual_1v1": (False, "Recorded, not judged."),
             "1v2": (False, "Not judged: unrated.")}
    off = (False, NOT_YET)
    team = (True, "Judged: ranked 2v2 games. Their findings are listed apart from the 1v1 lists.")
    ffa = (True, "Judged: ranked FFA games. Their findings are listed apart from the 1v1 lists.")
    for rs, want2, want_ffa in ((None, off, off), (load(), off, off), (load(mk.hit_rule("2v2")), team, off),
                                (load(mk.block_rule("ffa")), off, ffa), (full, team, ffa)):
        assert judged(rs) == dict(fixed, ranked_2v2=want2, ffa=want_ffa)
    assert judged(None)["ranked_2v2"] == off                          # an answer never changes the table


def test_a_mode_is_judged_once_a_game_of_it_was_judged_pair_by_pair(load, full):
    """Without a check of its days: by what mode_looked answers alone, and an answer that could not be read is said."""
    rs, off = load(), (False, NOT_YET)
    team, ffa = (judged(full)[k] for k in ("ranked_2v2", "ffa"))
    assert cp.MODES_NOT_READ != NOT_YET and judged(rs, {"ffa"}) == dict(judged(rs), ffa=ffa)
    assert judged(rs, {"2v2", "ffa"}) == judged(full) == judged(full, None) == judged(full, {"2v2"})
    assert judged(rs, set())["ranked_2v2"] == off
    assert judged(rs, None) == dict(judged(rs), ranked_2v2=(False, cp.MODES_NOT_READ), ffa=(False, cp.MODES_NOT_READ))
    half = judged(load(mk.hit_rule("2v2")), None)
    assert (half["ranked_2v2"], half["ffa"]) == (team, (False, cp.MODES_NOT_READ))


# -- no helper files the lane under another ----------------------------------------------------------------------------

def test_no_helper_files_a_mode_check_or_an_unknown_one_under_the_seat_lane(full):
    rule = full.rule(mk.ID_HIT["2v2"])
    assert (cp.rule_lane(rule), cp.rule_base(rule)) == ("mode", "mode")
    for scope in ("made_up_scope", None):
        odd = types.SimpleNamespace(scope=scope, sitting=None, show=[("seat", rm.Entry("measure", "ic.seat.index"))])
        assert (cp.rule_lane(odd), cp.rule_base(odd), cp.index_keys(odd)) == ("unknown", "unknown", ())
    assert {s: cp.SCOPE_LANE[s] for s in ("game", "sitting", "card", "combat", "identity")} == {
        "game": "seat", "sitting": "seat", "card": "card", "combat": "combat", "identity": "identity_clock"}
    assert "mode" not in cp.LANES
    lane = {d: cp.finding_lane({"domain": d, "dedup_key": "k"}) for d in ("seat", "card", "combat", "mode", "made_up")}
    assert lane == {"seat": "seat", "card": "card", "combat": "combat", "mode": "mode", "made_up": "unknown"}
    assert cp.finding_lane({"domain": "seat", "dedup_key": "identity k|a|b"}) == "identity_clock"
    assert cp.finding_lane({"domain": "mode", "dedup_key": "identity k|a|b"}) == "mode"


def test_the_1v1_lists_see_the_revision_without_its_mode_checks(load, full):
    view = cp.pair_rules(full)
    assert not any(cp.is_mode_rule(r) for r in view.rules) and len(full.rules) - len(view.rules) == 4
    assert (view.rev, view.params) == (full.rev, full.params)
    plain = load()
    assert cp.pair_rules(plain) is plain and cp.pair_rules(None) is None
    assert [r.id for r in view.rules] == [r.id for r in plain.rules]


# -- one entry of mode_findings ----------------------------------------------------------------------------------------

def seats(order=(0, 1, 2, 3)):
    return [{"game_id": GAME, "pid": uuid.UUID(P[i]), "steam_id": "100000000000920%d" % i,
             "display_name": "Made-up %s" % "ABCD"[i], "place": n} for n, i in enumerate(order)]


def stored(rule, mode, marked=2, **over):
    """A finding row as the statement reads it, from the rule's own item builder."""
    row = {"subject": P[marked], "d": datetime.date(2026, 3, 9), "games": 2, "trials": 200, "successes": 120,
           "rate": 0.6, "own_rate": 0.2, "own_games": 8, "own_trials": 800, "opponents": 2, "short": 2,
           "expected": 80.0, "z": 14.142135, "seat": 2, "last_mid": GAME, "not_separable": None}
    row.update(over.pop("out", {}))
    ((_m, key, game, details),) = rr.mode_items(rule, [row])
    out = {"id": 5, "mode": mode, "game_id": uuid.UUID(game), "scope": "sitting", "domain": "mode", "dedup_key": key,
           "rule_id": rule.id, "rules_rev": "made-up", "details_text": json.dumps(details), "first_found_at": AT, "computed_at": AT,
           "changed_at": AT, "ended_at": AT, "flag_id": None}
    out.update(over)
    return out


@pytest.mark.parametrize("mode, key, teams", (("2v2", "ranked_2v2", [2, 1, 1, 2]), ("ffa", "ffa", [None] * 4)))
def test_an_entry_names_the_marked_player_first_and_every_other(full, mode, key, teams):
    rule = full.rule(mk.ID_BLOCK[mode])
    row = stored(rule, mode, out={"not_separable": [uuid.UUID(P[3])]})
    names = {P[3]: {"steam_id": "1000000000009203", "display_name": "Made-up D"}}
    it = cp.mode_item(row, seats(), names, rule, {rule.id: "aimbot"})
    assert (it["match_id"], it["mode"], it["day"], it["scope"], it["lane"]) == (
        None, key, "2026-03-09", "mode_sitting", "mode")
    assert it["game"]["game_id"] == GAME
    assert [(p["name"], p["seat"], p["marked"]) for p in it["players"]] == [
        ("Made-up C", 2, True), ("Made-up A", 0, False), ("Made-up B", 1, False), ("Made-up D", 3, False)]
    assert [p["team"] for p in it["players"]] == teams
    assert it["not_separable"] == [{"steam_id": "1000000000009203", "name": "Made-up D"}]
    # the item shows more successes than the opponents' own rates lead to: the words claim no shortfall
    assert it["sentence"] == (
        "Opponents of Made-up C: right-click blocks that stopped a shot out of their right-click blocks on 2026-03-09 "
        "in %s, compared with what their own rates in games without Made-up C lead to. Made-up C is named as the "
        "opponent in those games; the others playing badly or poor connections can give the same numbers."
        % cp.MODE_NAMES[mode][1])
    assert (it["about_state"], it["unreadable"], it["flag"]) == ("named", False, None)
    assert (it["check"]["cheat"], it["check"]["grade"], it["check"]["known"]) == ("aimbot", "recorded", True)
    (nums,) = it["numbers"]
    assert [n["name"] for n in nums] == ["d", "games", "opponents", "short", "blocks", "expected"]     # no seat
    assert {n["name"]: n["value"] for n in nums}["blocks"] == 120 and not any(n["unreadable"] for n in nums)


def test_the_stored_id_says_who_is_marked_not_the_stored_place(full):
    """C's account was deleted: his id is the same and his place, read from the Steam ids, is another."""
    rule = full.rule(mk.ID_HIT["ffa"])
    it = cp.mode_item(stored(rule, "ffa"), seats((0, 1, 3, 2)), {}, rule, {})
    assert [(p["name"], p["seat"], p["marked"]) for p in it["players"]][0] == ("Made-up C", 3, True)
    assert [p["name"] for p in it["players"] if p["marked"]] == ["Made-up C"]


@pytest.mark.parametrize("over", (
    {"details_text": "[1]"}, {"details_text": "{}"}, {"dedup_key": "mode 2v2|%s|2026-03-09" % P[2]},
    {"dedup_key": "mode ffa|%s|2026-03-09" % P[1]}, {"dedup_key": "mode ffa|%s|not a day" % P[2]},
    {"dedup_key": "mode ffa|%s" % P[2]},
    {"details_text": json.dumps({"items": [{"games": 1}], "player": P[2], "not_separable": ["x'"]})}))
def test_a_row_that_cannot_be_read_is_listed_and_names_nobody(full, over):
    rule = full.rule(mk.ID_HIT["ffa"])
    it = cp.mode_item(stored(rule, "ffa", **over), seats(), {}, rule, {})
    assert it["unreadable"] is True and it["about_state"] == "unknown" and it["numbers"] == []
    assert [(p["seat"], p["marked"]) for p in it["players"]] == [(0, None), (1, None), (2, None), (3, None)]
    assert it["sentence"] == cp.UNREADABLE_SENTENCE and it["day"] is None and it["not_separable"] == []


def test_a_named_player_who_is_not_in_the_game_marks_nobody(full):
    rule = full.rule(mk.ID_HIT["ffa"])
    it = cp.mode_item(stored(rule, "ffa"), seats((0, 1, 3)), {}, rule, {})
    assert it["unreadable"] is True and not any(p["marked"] for p in it["players"])


def with_marks(row, marks):
    """`row` with the list `at_least` beside its items, as a 1v1 finding stores it."""
    return dict(row, details_text=json.dumps(dict(json.loads(row["details_text"]), at_least=marks)))


@pytest.mark.parametrize("mode", mk.MODES)
def test_a_number_that_is_a_lower_bound_says_so_as_in_a_1v1_finding(full, mode):
    rule = full.rule(mk.ID_BLOCK[mode])
    row = stored(rule, mode)
    plain = cp.mode_item(row, seats(), {}, rule, {})
    got = cp.mode_item(with_marks(row, [["blocks", "d"]]), seats(), {}, rule, {})
    (was,), (nums,) = plain["numbers"], got["numbers"]
    # the marked number alone is said otherwise; the marked day is no number and stays the day it is
    assert nums == [dict(n, value="at least 120") if n["name"] == "blocks" else n for n in was]
    assert {n["name"]: n["value"] for n in nums}["d"] == "2026-03-09"
    assert dict(got, numbers=None) == dict(plain, numbers=None)


@pytest.mark.parametrize("marks", (None, False, [], [[]], [None], [False], ["blocks"], [["other"]],
                                   [["blocks"], []], {"0": ["blocks"]}))
def test_without_a_lower_bound_the_entry_is_what_it_was(full, marks):
    """No such list, or one that marks nothing of the item: the answer is the same text."""
    rule = full.rule(mk.ID_BLOCK["2v2"])
    row = stored(rule, "2v2")
    assert json.dumps(cp.mode_item(with_marks(row, marks), seats(), {}, rule, {})) == json.dumps(
        cp.mode_item(row, seats(), {}, rule, {}))


# -- a finding about one game, judged pair by pair -----------------------------------------------------------------------

def pair_rule(scope="combat", effect="flag"):
    return _Rule(id="r0000c009", scope=scope, effect=effect, when=_cmp("b1.hist.meas_volleys", "gt", 0),
                 show=[("volleys", rm.Entry("measure", "b1.hist.meas_volleys"))])


def rules_of(*rules):
    return types.SimpleNamespace(rev="made-up", rules=list(rules))


def pair_row(mode="2v2", over=(), **row):
    """A pair finding of C as team_attach stores it: B and D could see it, D does, and so does C's own record."""
    details = {"player": P[2], "kind": "combat", "asked": [P[1], P[3]], "witnesses": [P[3]], "own": True,
               "own_asked": True, "records": P, "one_sided": False,
               "items": [{"show": {"volleys": 7}, "with": [P[3]], "n": 2}, {"show": {"volleys": 9}, "with": [], "n": 1}],
               "at_least": [["volleys"], []]}
    details.update(over)
    out = {"id": 6, "mode": mode, "game_id": uuid.UUID(GAME), "scope": "game", "domain": "mode",
           "dedup_key": "pair %s|%s|combat|%s" % (mode, GAME, P[2]), "rule_id": "r0000c009", "rules_rev": "made-up",
           "details_text": json.dumps(details), "first_found_at": AT, "computed_at": AT, "changed_at": AT,
           "ended_at": AT, "flag_id": None}
    out.update(row)
    return out


def test_a_pair_finding_says_what_was_judged_whose_it_is_and_its_lower_bounds(full):
    rule = pair_rule()
    it = cp.pair_item(pair_row(), seats(), {}, rule, {rule.id: "aimbot"})
    assert [(p["name"], p["team"], p["marked"]) for p in it["players"]] == [
        ("Made-up C", 2, True), ("Made-up A", 1, False), ("Made-up B", 1, False), ("Made-up D", 2, False)]
    assert (it["scope"], it["mode"], it["day"], it["match_id"], it["game"]["game_id"], it["lane"], it["about_state"],
            it["unreadable"], it["not_separable"]) == (
        "mode_pair", "ranked_2v2", None, None, GAME, "mode", "named", False, [])
    assert it["sentence"] == cp.rule_sentence(rule) + (
        " About Made-up C in one game of ranked 2v2, judged from the combat records of each two of its players. It is "
        "in the records of 1 of the 2 other players whose record could show it, and in the player's own record.")
    assert [[(n["name"], n["value"], n["unreadable"]) for n in nums] for nums in it["numbers"]] == [
        [("volleys", "at least 7", False)], [("volleys", 9, False)]]
    assert it["numbers"][0][0]["label"] == cp.measure_info("b1.hist.meas_volleys")[0]
    assert it["check"]["cheat"] == "aimbot"
    assert it["pair"] == {
        "kind": "combat", "asked": 2, "witnesses": 1, "own": True, "own_asked": True, "one_sided": False, "items_cut": 0,
        "items": [{"with": [{"steam_id": "1000000000009203", "name": "Made-up D"}], "times": 2},
                  {"with": [], "times": 1}]}
    # no key of a day's entry is missing or has another name: the tab reads both kinds with one reader
    day = cp.mode_item(stored(full.rule(mk.ID_HIT["2v2"]), "2v2"), seats(), {}, full.rule(mk.ID_HIT["2v2"]), {})
    assert set(it) == set(day) | {"pair"} and set(it["numbers"][0][0]) == set(day["numbers"][0][0])


def test_a_pair_finding_says_what_its_records_leave_open():
    over = {"asked": [P[1]], "witnesses": [P[1]], "own": False, "one_sided": True, "items_cut": 3}
    it = cp.pair_item(pair_row("ffa", over), seats(), {}, None, {})
    assert it["sentence"] == (
        "A check of an older rule set. About Made-up C in one game of ranked FFA, judged from the combat records of each "
        "two of its players. It is in the records of 1 of the 1 other player whose record could show it, and not in "
        "the player's own record. Two players of whom one record was there were judged from that one. 3 more of what "
        "was seen were not stored.")
    assert it["pair"]["items_cut"] == 3 and it["pair"]["one_sided"] is True
    quiet = cp.pair_item(pair_row(over={"own": False, "own_asked": False}), seats(), {}, None, {})
    assert quiet["sentence"].endswith("whose record could show it.")


@pytest.mark.parametrize("row", (
    pair_row(details_text="[1]"), pair_row(details_text="{}"), pair_row(dedup_key="pair ffa|%s|combat|%s" % (GAME, P[2])),
    pair_row(dedup_key="pair 2v2|%s|combat|%s" % (P[0], P[2])), pair_row(dedup_key="pair 2v2|%s|card|%s" % (GAME, P[2])),
    pair_row(dedup_key="pair 2v2|%s|combat|%s" % (GAME, P[1])), pair_row(dedup_key="mode 2v2|%s|2026-03-09" % P[2]),
    pair_row(over={"witnesses": None}), pair_row(over={"asked": ["x'"]}), pair_row(over={"items": [{"volleys": 7}]}),
    pair_row(over={"items": [{"show": {"volleys": 7}, "with": "x"}]}),
    pair_row(over={"player": P[0][:-1] + "f"}, dedup_key="pair 2v2|%s|combat|%s" % (GAME, P[0][:-1] + "f"))))
def test_a_pair_row_that_cannot_be_read_is_listed_and_names_nobody(row):
    it = cp.pair_item(row, seats(), {}, pair_rule(), {})
    assert (it["unreadable"], it["about_state"], it["numbers"], it["pair"], it["day"]) == (True, "unknown", [], None, None)
    assert it["sentence"] == cp.UNREADABLE_SENTENCE
    assert [(p["seat"], p["marked"]) for p in it["players"]] == [(0, None), (1, None), (2, None), (3, None)]


def test_the_scopes_asked_for_are_those_the_revision_has_a_check_for(load, full):
    note = pair_rule(effect="note")
    for rs, want in ((None, []), (load(), []), (full, ["sitting"]), (rules_of(note), []),
                     (rules_of(pair_rule("identity")), []), (rules_of(pair_rule("card")), ["game"]),
                     (rules_of(note, pair_rule(), *full.rules), ["sitting", "game"])):
        assert cp.mode_scopes(rs) == want
        if rs is not None:
            assert cp._mode_binds(rs, AT, AT)["scopes"] == want
    assert cp.MODE_FINDINGS_SQL.count("f.scope") == 2 and cp.MODE_FINDINGS_SQL.count(
        " AND f.scope = ANY(CAST(:scopes AS varchar[]))") == 1


def test_both_kinds_of_finding_stand_in_one_list_each_once(full):
    rule = full.rule(mk.ID_HIT["2v2"])
    rows = [dict(pair_row(), total=2), dict(stored(rule, "2v2"), total=2)]
    for rs in (rules_of(pair_rule(), *full.rules), rules_of(pair_rule())):
        got, _db = read_modes(rs, {cp.MODE_FINDINGS_SQL: rows, cp.MODE_PLAYERS_SQL: seats()})
        assert got["total"] == 2 and [(i["id"], i["scope"], i["unreadable"]) for i in got["items"]] == [
            (6, "mode_pair", False), (5, "mode_sitting", False)]
        assert got["items"][0]["check"]["known"] is True


def looked(rs, answer=()):
    db = FakeSession({str(cp._cp_text(cp.MODE_LOOKED_SQL)): answer}, {})
    return asyncio.run(cp.mode_looked(db, rs)), db


def test_what_was_judged_is_asked_only_of_a_revision_that_can_judge_pairs(full):
    assert [(got, db.sent) for got, db in (looked(None), looked(full))] == [(set(), [])] * 2
    rs = rules_of(pair_rule())
    got, db = looked(rs, [{"mode": "ffa"}])
    assert got == {"ffa"} and db.log == ["savepoint", "released"] and len(db.sent) == 2
    assert looked(rs)[0] == set()
    got, db = looked(rs, RuntimeError("made up"))
    assert got is None and db.log == ["savepoint", "undone"]


def test_a_revision_with_no_mode_check_reads_nothing(load):
    import asyncio
    for rs in (None, load()):
        got = asyncio.run(cp.mode_findings(None, rs, AT, AT))           # no session: a read would raise
        assert got == {"items": [], "total": 0}


@pytest.mark.parametrize("literal", ("1e400", "NaN", "-Infinity", "9" * 400))
def test_a_stored_number_no_json_can_carry_is_unreadable_never_sent(full, monkeypatch, literal):
    """The body stays strict JSON whatever a stored row holds; without the guard the number itself would go out."""
    rule = full.rule(mk.ID_BLOCK["ffa"])
    row = stored(rule, "ffa")
    held = '"expected": 80.0'
    assert row["details_text"].count(held) == 1
    row["details_text"] = row["details_text"].replace(held, '"expected": ' + literal)

    def expected(of):
        entry = cp.mode_item(row, seats(), {}, of, {})
        (nums,) = entry["numbers"]
        return entry, {n["name"]: (n["value"], n["unreadable"]) for n in nums}["expected"]
    for of in (rule, None):                                                  # a check of today, one no longer known
        entry, got = expected(of)
        json.dumps(entry, allow_nan=False)
        assert got == (None, True)
    monkeypatch.setattr(cp, "_number_unreadable", lambda v: False)
    try:
        sent = expected(rule)[1][0]
    except (OverflowError, ValueError):
        return
    assert sent is not None and not (type(sent) is float and abs(sent) < 1e300)


class FakeSession:
    """A session that answers by statement: rows, or an exception to raise."""

    def __init__(self, answers, info):
        self.answers, self.info, self.sent, self.log = answers, info, [], []

    def begin_nested(self):
        return self

    async def __aenter__(self):
        self.log.append("savepoint")

    async def __aexit__(self, kind, _exc, _tb):
        self.log.append("released" if kind is None else "undone")

    async def execute(self, clause, params=None):
        self.sent.append(str(clause))
        got = self.answers.get(str(clause), [])
        if isinstance(got, Exception):
            raise got
        return types.SimpleNamespace(mappings=lambda: types.SimpleNamespace(all=lambda: got))


def read_modes(full, answers, info=None):
    db = FakeSession({str(cp._cp_text(k)): v for k, v in answers.items()}, dict(info or {}))
    return asyncio.run(cp.mode_findings(db, full, AT, AT, {})), db


def test_whatever_fails_the_answer_is_null_and_the_savepoint_is_undone(full, monkeypatch):
    rule = full.rule(mk.ID_BLOCK["ffa"])
    row = dict(stored(rule, "ffa", out={"not_separable": [uuid.UUID(P[3])]}), total=1)
    good = {cp.MODE_FINDINGS_SQL: [row], cp.MODE_PLAYERS_SQL: seats()}
    limit, *reads = (str(cp._cp_text(s)) for s in (
        cp.MODE_LIMIT_SQL, cp.MODE_FINDINGS_SQL, cp.MODE_PLAYERS_SQL, cp.MODE_OTHERS_SQL))
    got, db = read_modes(full, good)
    assert (got["total"], len(got["items"]), db.log) == (1, 1, ["savepoint", "released"])
    assert db.sent == [s for r in reads for s in (limit, r)]                 # a time limit before each statement
    for sql in (cp.MODE_LIMIT_SQL, cp.MODE_FINDINGS_SQL, cp.MODE_PLAYERS_SQL, cp.MODE_OTHERS_SQL):
        got, db = read_modes(full, dict(good, **{sql: RuntimeError("made up")}))
        assert got is None and db.log == ["savepoint", "undone"], sql
    monkeypatch.setattr(cp, "mode_item", lambda *a: 1 / 0)
    got, db = read_modes(full, good)
    assert got is None and db.log == ["savepoint", "undone"]


def test_the_mode_statements_leave_the_read_its_last_second(full, monkeypatch):
    monkeypatch.setattr(cp, "_cp_clock", lambda: 100.0)
    room = cp.CP_MODE_LEAVE_MS / 1000.0
    got, db = read_modes(full, {}, {cp._CP_DEADLINE: 100.0 + room})
    assert got is None and db.sent == []
    got, db = read_modes(full, {}, {cp._CP_DEADLINE: 100.0 + room + 0.5})
    assert got == {"items": [], "total": 0} and len(db.sent) == 2


# -- the overview's sentence, for a client that does not know mode_findings ---------------------------------------------

SUMMARY_CUT = 300                                        # where the released client cuts judging.summary


def sign(rs, rows=(), days=cp.BOUNDS["OVERVIEW_DAYS"], **kw):
    db = FakeSession({str(cp._cp_text(cp.MODE_FINDINGS_SQL)): rows if isinstance(rows, Exception) else list(rows)}, {})
    return asyncio.run(cp.mode_sign(db, rs, days, AT, **kw)), db


def test_the_summary_gains_one_sentence_while_a_check_of_these_modes_is_loaded(load, full):
    shown = ", in a list of their own (older versions of the tab do not show that list)."
    assert sign(full)[0] == " Ranked 2v2 and FFA: 0 findings in the last 30 days" + shown
    assert sign(full, [{"total": 1}])[0] == " Ranked 2v2 and FFA: 1 finding in the last 30 days" + shown
    assert sign(full, [{"total": 3}], days=12)[0] == " Ranked 2v2 and FFA: 3 findings in the last 12 days" + shown
    assert sign(load(mk.hit_rule("2v2")))[0].startswith(" Ranked 2v2: 0 ")
    assert sign(load(mk.block_rule("ffa")))[0].startswith(" Ranked FFA: 0 ")
    # no such check, or no rule set: not a character, and nothing is asked
    for rs in (None, types.SimpleNamespace(rev="made-up", rules=[types.SimpleNamespace(id="r1", scope="game")])):
        said, db = sign(rs)
        assert (said, db.sent, db.log) == ("", [], [])


def test_the_summary_names_a_mode_that_was_judged_pair_by_pair(load):
    rs = rules_of(pair_rule())
    for looked_at, want in (({"ffa"}, " Ranked FFA: 2 "), ({"2v2", "ffa"}, " Ranked 2v2 and FFA: 2 "),
                            (None, " Ranked 2v2 and FFA: 2 ")):
        assert sign(rs, [{"total": 2}], looked=looked_at)[0].startswith(want)
    assert sign(load(mk.hit_rule("2v2")), looked={"ffa"})[0].startswith(" Ranked 2v2 and FFA: 0 ")
    said, db = sign(rs, looked=set())
    assert (said, db.sent) == ("", [])


def test_the_sentence_counts_the_overviews_window_by_the_lists_own_statement(full, monkeypatch):
    asked = []

    async def rows(db, sql, params=None):
        asked.append((sql, params))
        return [{"total": 4}]
    monkeypatch.setattr(cp, "_cp_rows", rows)
    assert ": 4 findings in the last 12 days," in sign(full, days=12)[0]
    ((_l, _p), (sql, binds)) = asked
    assert sql == cp.MODE_FINDINGS_SQL
    assert (binds["rev"], binds["since"], binds["now"]) == (full.rev, cp._since(12, AT), AT)
    assert [binds[k] for k in ("rules", "not_rules", "pid", "flags_only")] == [None, None, None, False]


def test_a_count_that_failed_is_said_and_is_never_nought(full):
    said, db = sign(full, RuntimeError("made up"))
    assert said == (" Ranked 2v2 and FFA: the findings of the last 30 days could not be counted this time. They "
                    "have a list of their own (older versions of the tab do not show that list).")
    assert db.log == ["savepoint", "undone"]


def test_the_whole_summary_stays_inside_the_clients_cut(full):
    """The longest text there is: a revision word of the one length the loader takes, all four workers on, a count of
    ten digits; and the same with the count that failed."""
    src = inspect.getsource(cp.build_overview)
    head = "Judging is ON: rule set %s is loaded; %d of 4 evidence workers run (%s)."
    off = "Judging is OFF: rule set %s is loaded but every evidence worker is switched off."
    assert src.count(head) == src.count(off) == 1
    rev = "f" * rr._BOUNDS["rev_hex"]
    assert rr._REV_DIR.fullmatch("rules-" + rev) and not rr._REV_DIR.fullmatch("rules-" + rev + "f")
    for first in (head % (rev, 4, ", ".join(cp.LANES)), off % rev):
        for rows in ([{"total": 9999999999}], RuntimeError("made up")):
            assert len(first + sign(full, rows)[0]) <= SUMMARY_CUT
