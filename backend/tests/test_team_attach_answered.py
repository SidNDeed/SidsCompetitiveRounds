"""team_attach's `answered`: about whom the stored judging of a game could have made a finding. The Cheats tab says
"no finding" of these players alone.

Players, records, rules and the numbers `need` and `most` are MADE UP (test_team_pairs holds the rules and the record
builder). The states are written out as team_pairs' answers; two of them are also made by the real judging. MUTANTS
holds, for each, the rule without its part; the check must then fail by its own assertion.
"""

import inspect
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import team_attach as ta  # noqa: E402
import test_team_pairs as ttp  # noqa: E402

P = ttp.P[:4]


def answer(result, asked=(), own_asked=False, player="A"):
    return {"rule": "r1", "player": player, "result": result, "asked": list(asked), "own_asked": own_asked}


def line(need, *answers):
    """The players judged_line names, for one made-up rule."""
    kept = ta.judged_line({"combat": {"records": {}, "counts": {}, "faults": [], "need": {"r1": need},
                                      "answers": list(answers)}})
    return kept["combat"]["answered"]


def check_one_other_record_is_not_enough_for_two():
    """Two are needed and one other record is there: no finding could be made."""
    assert line(2, answer("none", ["D"])) == []
    assert line(2, answer("below_need", ["D"])) == []
    assert line(2, answer("none", ["C", "D"])) == ["A"] == line(2, answer("below_need", ["C", "D"]))


def check_a_record_turned_round_answers_about_nobody():
    """The one record that fired is left out as the odd one, and nobody else could answer."""
    assert line(1, answer("turned"), answer("turned", player="B"), answer("turned", player="C")) == []
    assert line(1, answer("turned", ["C"])) == ["A"]                       # another record could answer


def check_a_player_judged_alone_has_no_witness():
    """An FFA card record names no other player: with one other needed nothing can be found."""
    assert line(1, answer("none", own_asked=True)) == []
    assert line(0, answer("none", own_asked=True)) == ["A"]                # none needed: the own record is enough


def check_an_own_record_does_not_stand_for_another():
    """The own record answers and one other of the two that are needed: still one short."""
    assert line(2, answer("none", ["D"], own_asked=True)) == []
    assert line(1, answer("none", ["D"], own_asked=True)) == ["A"]


def check_a_finding_is_always_named_and_no_answer_never():
    assert line(1, answer("finding", ["D"])) == ["A"] and line(3, answer("finding")) == ["A"]
    assert line(0, answer("not_run")) == [] == line(1, answer("not_run"))
    assert line(0, answer("none", ["D"])) == ["A"]


def check_the_number_is_the_lists_own_for_each_rule():
    """Two rules, two numbers: a player is named when one of them could have made a finding."""
    a, b = answer("none", ["D"]), dict(answer("none", ["D"]), rule="r2")
    kept = {"records": {}, "counts": {}, "faults": [], "answers": [a, b]}
    for need, who in (({"r1": 2, "r2": 1}, ["A"]), ({"r1": 2, "r2": 2}, [])):
        assert ta.judged_line({"combat": dict(kept, need=need)})["combat"]["answered"] == who


def real(rules, hits, seats):
    """The real judging of an FFA game after the wait for late records, with the records of `seats` alone."""
    records = [r for r in ttp.combat_game(P, hits=hits) if r["seat"] in seats]
    load = {"mode": "ffa", "game": {"players": P, "team": {}}, "records": records, "registry": {}, "late_over": True,
            "absent": {}}
    return ta.judge_load(load, ttp.ruleset(), [dict(r, most=0.6) for r in rules], lambda: False)


def check_a_check_that_raised_is_no_answer_about_the_pair():
    """The real judging: the check raises on the pair of the first two players and answers on every other pair. A second
    check that answers on all of them does not stand for it."""
    raises, aim = ttp.listed(ttp.RAISES), ttp.listed(ttp.AIM)
    for rules in ([raises], [raises, aim]):
        out = real(rules, {(P[1], P[0])}, set(P))
        assert [f["word"] for f in out["combat"]["faults"]] == ["rule.failed"]
        kept = ta.judged_line(out)["combat"]
        assert (kept["answered"], kept["raised"], kept["counts"]["rule_errors"]) == (sorted(P[2:]), sorted(P[:2]), 1)


def check_a_pair_that_raised_as_a_whole_is_no_answer():
    """Such a fault names no rule, and is counted. A fault that is no error takes no answer away."""
    kind = {"records": {}, "counts": {"below_need": 2, "rule_errors": 0}, "need": {"r1": 1},
            "answers": [answer("none", ["C"]), answer("none", ["A"], player="C")]}
    for word, who, lost in (("pair.failed", ["C"], ["A", "B"]), ("pair.left_out", ["A", "C"], [])):
        faults = [{"word": word, "kind": "combat", "players": ["A", "B"]}]
        kept = ta.judged_line({"combat": dict(kind, faults=faults)})["combat"]
        assert (kept["answered"], kept["raised"], kept["counts"]) == (
            who, lost, {"below_need": 2, "rule_errors": 1 if lost else 0}), word


def judged(need, hits, seats):
    out = real([ttp.listed(ttp.AIM, need)], hits, seats)
    said = {a["player"]: (a["result"], a["asked"]) for a in out["combat"]["answers"]}
    return said, ta.judged_line(out)["combat"]["answered"]


def check_the_real_judging_gives_these_states():
    said, who = judged(2, set(), {P[3]})
    assert [said[p] for p in P[:3]] == [("none", [P[3]])] * 3 and who == []
    said, who = judged(1, {(P[3], p) for p in P[:3]}, {P[3]})
    assert [said[p] for p in P[:3]] == [("turned", [])] * 3 and who == []
    said, who = judged(1, set(), set(P))
    assert {r for r, _a in said.values()} == {"none"} and who == sorted(P)


CHECKS = {n[6:]: f for n, f in list(globals().items()) if n.startswith("check_")}


@pytest.mark.parametrize("name", sorted(CHECKS))
def test_the_rule_holds(name):
    CHECKS[name]()


RETURN = 'return len(answer["asked"]) >= need if need > 0 else bool(answer["asked"] or answer["own_asked"])'
# (name, the function, the text there, the text without the rule, the check)
MUTANTS = [
    ("one-is-enough", "could_find", 'len(answer["asked"]) >= need if', 'bool(answer["asked"]) if',
     "one_other_record_is_not_enough_for_two"),
    ("every-result", "could_find", RETURN, 'return answer["result"] != "not_run"',
     "a_record_turned_round_answers_about_nobody"),
    ("own-is-enough", "could_find", 'len(answer["asked"]) >= need if',
     'len(answer["asked"]) >= need or answer["own_asked"] if', "a_player_judged_alone_has_no_witness"),
    ("own-counts-as-one", "could_find", 'len(answer["asked"]) >= need if',
     'len(answer["asked"]) + (1 if answer["own_asked"] and answer["asked"] else 0) >= need if',
     "an_own_record_does_not_stand_for_another"),
    ("finding-unnamed", "could_find", 'if answer["result"] == "finding":', "if False:",
     "a_finding_is_always_named_and_no_answer_never"),
    ("one-number-for-all", "judged_line", 'a["need"][x["rule"]]', 'max(a["need"].values())',
     "the_number_is_the_lists_own_for_each_rule"),
    ("as-it-was", "could_find", RETURN, 'return answer["result"] != "not_run"',
     "the_real_judging_gives_these_states"),
    ("raised-answers", "judged_line", 'x["player"] not in lost and ', "",
     "a_check_that_raised_is_no_answer_about_the_pair"),
    ("raised-unstored", "judged_line", '"raised": sorted(lost)', '"raised": []',
     "a_check_that_raised_is_no_answer_about_the_pair"),
    ("failed-pair-uncounted", "judged_line", 'dict(a["counts"], rule_errors=len(raised))', 'a["counts"]',
     "a_pair_that_raised_as_a_whole_is_no_answer"),
    ("every-fault-is-an-error", "raised_faults", ' if f["word"] in NO_ANSWER', "",
     "a_pair_that_raised_as_a_whole_is_no_answer"),
]


@pytest.mark.parametrize("name,where,old,new,check", MUTANTS, ids=[m[0] for m in MUTANTS])
def test_a_mutant_is_caught(monkeypatch, name, where, old, new, check):
    source = inspect.getsource(getattr(ta, where))
    assert source.count(old) == 1, "the mutant's text is not there exactly once"
    CHECKS[check]()                                                    # green on the module itself
    made = {}
    exec(compile(source.replace(old, new), "<mutant>", "exec", dont_inherit=True), ta.__dict__, made)
    monkeypatch.setattr(ta, where, made[where])
    with pytest.raises(AssertionError):
        CHECKS[check]()
