"""Which checks a judging answered for, without a database: the reading of the
evaluator's tally, of the players a stored finding names, and of the combat
rows that may be about one of them; and the levels that open a day rule's
statement. Rules, levels, seats and numbers are MADE UP."""

import asyncio
import json
import math
import os
import sys
import types

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence as cbe  # noqa: E402
import combat_evidence_fixtures as cfx  # noqa: E402
import combat_measures as cbm  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402
import seat_evidence as se  # noqa: E402

A, B = cfx.SEAT_A, cfx.SEAT_B            # A is the lower id
LEVEL = 777
ID_AIM = "r0000e001"


# -- the tally ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("row,answered", [
    ({"rows": 2, "answered": 2, "broken": 0}, True),
    ({"rows": 1, "answered": 1, "broken": 0}, True),
    ({"rows": 2, "answered": 1, "broken": 0}, False),        # nobody says whose row stayed open
    ({"rows": 2, "answered": 0, "broken": 0}, False),
    ({"rows": 0, "answered": 0, "broken": 0}, False),        # nothing to range over
    ({"rows": 0, "answered": 0, "broken": 1}, False),
    (None, False)])
def test_a_rule_is_answered_for_when_it_answered_every_row(row, answered):
    full = {"rows": 3, "answered": 3, "broken": 0}
    tally = {"one": full, "beside": full} if row is None else {"one": full, "two": row, "beside": full}
    assert se.answered_rules(tally, ["one", "two"]) == (["one", "two"] if answered else ["one"])


def test_the_seat_evaluators_own_tally_leaves_out_what_one_record_cannot_answer(tmp_path):
    """The two-record rule on one record: it does not fire, does not fail and
    is not answered. With both records it is."""
    store, rev = tk.build_revision(tmp_path)
    rs = rr.load_dir(os.path.join(store, "rules-" + rev))
    got = []
    for records in (tk.game(one_sided=True), tk.game()):
        tally = {}
        findings, _fired, errors = rs.evaluate_game(records, tk.MATCH, tk.registry_of(records), None, tally)
        assert errors == 0 and tk.ID_GAP not in {r.id for r, _d in findings}
        got.append(tk.ID_GAP in se.answered_rules(tally, se.flag_rule_ids(rs, "game")))
    assert got == [False, True]


# -- whom a stored finding names ---------------------------------------------------------------------

@pytest.mark.parametrize("details,sides", [
    ({"items": [{"n": 1}], "subject_is_lo": [True]}, {True}),
    ({"items": [{"n": 1}, {"n": 2}], "subject_is_lo": [True, False]}, {True, False}),
    ({"items": [{"subject_is_lo": False, "n": 1}]}, {False}),                      # a day's finding
    ({"items": [{"subject_is_lo": True}, {"subject_is_lo": False}]}, {True, False}),
    ({"items": [{"n": 1}, {"n": 2}], "subject_is_lo": [True, None]}, None),        # one item leaves it open
    ({"items": [{"n": 1}, {"n": 2}], "subject_is_lo": [True]}, None),
    ({"items": [{"n": 1}], "subject_is_lo": [True], "truncated": 4}, None),        # items were cut
    ({"items": [{"n": 1}]}, None),
    ({"items": [], "subject_is_lo": []}, None),
    ({}, None), (None, None)])
def test_the_players_a_stored_finding_names(details, sides):
    assert se.whom_named(details) == sides
    assert se.whom_named(json.dumps(details)) == sides


@pytest.mark.parametrize("rows,named,answered", [
    ([(True, True), (False, False)], {True}, True),          # the other player's row is open
    ([(True, False), (False, True)], {True}, False),         # the named player's is
    ([(True, True), (False, False)], {True, False}, False),
    ([(True, True), (False, True)], {True, False}, True),
    ([(True, True), (True, False)], {True}, False),          # one of two
    ([(True, True), (None, False)], {True}, False),          # a row that may be about either player
    ([(None, True)], {True}, True),
    ([(False, True)], {True}, False),                        # no row about the named player
    ([], {True}, False), ([(True, True)], set(), False)])
def test_an_answer_about_the_named_player(rows, named, answered):
    assert se.answered_about(rows, named) is answered


# -- the combat rows, with the public measures and a compiled rule set ------------------------------------

def aim_doc():
    doc = tk.synthetic_doc()
    doc["rules"].append({
        "id": ID_AIM, "scope": "combat", "subject": "combat.record", "effect": "flag", "post": False,
        "post_since": None, "when": tk.cmp(tk.M("rec.a1sum.a1s.size"), "gt", tk.V(LEVEL)),
        "show": [["size", "rec.a1sum.a1s.size"]], "line": "synthetic aim {size}"})
    return doc


def with_aim(rec, mean):
    """The record with one own-shot sample of this mean, or with none."""
    names = [f[0] for f in cbm.SPEC["a1sum"][2]]
    vals = {"n": 0 if mean is None else 1, "mean": mean or 0}
    rec["a1sum"][cbm.A1_SETS.index("a1s")] = [vals.get(f, 0) for f in names]
    return rec


def aim_records(first, second):
    one, two = cfx.a24_pair()
    return cfx.records(with_aim(one, first), with_aim(two, second))


@pytest.fixture(scope="module")
def aim(tmp_path_factory):
    cases = tk.quiet_cases() + [{"combat": aim_records(LEVEL + 1, 0), "fire": [ID_AIM]}]
    store, rev = tk.build_revision(tmp_path_factory.mktemp("aim"), aim_doc(), cases, name="aim")
    return rr.load_dir(os.path.join(store, "rules-" + rev))


class _Db:
    """Answers the one read of _answered_rules; `sent` holds its binds."""

    def __init__(self, details):
        self.details, self.sent = details, []

    async def execute(self, _sql, binds):
        self.sent.append(binds)
        rows = [] if self.details is None else [(ID_AIM, self.details)]
        return types.SimpleNamespace(all=lambda: rows)


def _judged(aim, first, second, details, produced=()):
    records, tally = aim_records(first, second), {}
    findings, _fired, errors = aim.evaluate_combat(records, None, tally)
    assert errors == 0 and (produced or not findings)
    db = _Db(details)
    return asyncio.run(cbe._answered_rules(db, "k", records, aim, tally, set(produced))), db.sent


NAMES_A = {"items": [{"size": 900}], "subject_is_lo": [True]}
NAMES_B = {"items": [{"size": 900}], "subject_is_lo": [False]}
NAMES_NOBODY = {"items": [{"size": 900}]}


@pytest.mark.parametrize("first,second,details,answered", [
    (1, 1, NAMES_A, True),
    (1, None, NAMES_A, True),                  # A is known, B is not, and the finding is about A
    (None, 1, NAMES_A, False),                 # the same game, the other way round
    (1, None, NAMES_B, False),
    (None, 1, NAMES_B, True),
    (None, None, NAMES_A, False),
    (1, None, NAMES_NOBODY, False),            # the finding does not say whom: every row is needed
    (1, 1, NAMES_NOBODY, True)])
def test_the_combat_pass_answers_for_the_player_the_finding_names(aim, first, second, details, answered):
    got, sent = _judged(aim, first, second, details)
    assert got == ([ID_AIM] if answered else [])
    # nothing is read again where every row was answered
    assert len(sent) == (0 if None not in (first, second) else 1)


def test_no_row_is_read_again_without_a_flagged_finding_or_for_a_produced_one(aim, monkeypatch):
    def never(*_a):
        raise AssertionError("rows were read again")
    monkeypatch.setattr(cbe, "_rows_answered", never)
    got, sent = _judged(aim, 1, None, None)
    assert got == [] and [b["ids"] for b in sent] == [[ID_AIM]]
    got, sent = _judged(aim, LEVEL + 1, None, NAMES_A, produced=(ID_AIM,))
    assert got == [] and sent == []


# -- the open levels of the day rules --------------------------------------------------------------------

def test_every_day_operator_has_its_levels_open_and_nothing_else():
    """Each level (an argument of kind num) of each day operator is open, save
    the second side of a two-sided one; no count of what must be known is."""
    ops = {e.name: e for e in rm.REGISTRY.values() if e.kind in ("sitting", "mode_sitting")}
    assert set(se.LEVELS_OPEN) == set(ops)
    for name, opened in se.LEVELS_OPEN.items():
        kinds = dict(ops[name].args)
        assert {kinds[a] for a in opened} == {"num"}, name
        assert {a for a, kind in kinds.items() if kind == "num"} - set(opened) == (
            {"high"} if name == "sitting.step_ratio" else set()), name
        assert all(v == 0 or math.isinf(v) for v in opened.values()), name
