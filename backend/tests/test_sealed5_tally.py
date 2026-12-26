"""What each check could not test, counted where it runs: per check and game the
rows it ranged over, how many it answered, and whether it broke. Every value
here is made up."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "api"))
sys.path.insert(0, HERE)

import combat_evidence_fixtures as fx  # noqa: E402
import review_measures as rm  # noqa: E402
import review_rules as rr  # noqa: E402
import review_testkit as tk  # noqa: E402

ID_REXP, ID_TRANSIT = "r0000e511", "r0000e512"


def _combat(tmp_path):
    doc = tk.synthetic_doc()
    for rid, subject, name in ((ID_REXP, "combat.cycle", "b2.cycle.rexp"),
                               (ID_TRANSIT, "combat.chain", "b5.chain.msg_transit")):
        doc["rules"].append({"id": rid, "scope": "combat", "subject": subject, "effect": "flag",
                             "post": False, "post_since": None,
                             "when": tk.cmp(tk.M(name), "gt", tk.V(777)), "show": [["x", name]],
                             "line": "synthetic {x}"})
    cases = tk.quiet_cases() + [{"combat": fx.records(*fx.a24_pair()), "fire": [ID_REXP]},
                                {"combat": fx.records(fx.empty_record(), None), "fire": []}]
    store, rev = tk.build_revision(tmp_path, doc, cases, name="tally")
    return rr.load_dir(os.path.join(store, "rules-" + rev))


def test_the_tally_tells_a_quiet_check_from_one_that_could_not_be_tested(tmp_path):
    rs = _combat(tmp_path)
    tally = {}
    victim, shooter = fx.r_sections_pair()
    assert rs.evaluate_combat(fx.records(victim, shooter), tally=tally) == ([], [], 0)
    assert tally == {ID_REXP: {"rows": 0, "answered": 0, "broken": 0},       # no gun cycle in this game
                     ID_TRANSIT: {"rows": 1, "answered": 1, "broken": 0}}    # tested, and quiet
    tally = {}
    rs.evaluate_combat(fx.records(victim, None), tally=tally)
    assert tally[ID_TRANSIT] == {"rows": 1, "answered": 0, "broken": 0}      # the other seat's half is missing


def test_the_answers_do_not_depend_on_the_tally(tmp_path):
    rs = _combat(tmp_path)
    records = fx.records(*fx.a24_pair())
    tally = {}
    plain, counted = rs.evaluate_combat(records), rs.evaluate_combat(records, tally=tally)
    assert plain == counted and plain[1] == [ID_REXP]
    assert tally[ID_REXP] == {"rows": 2, "answered": 2, "broken": 0}


def test_a_check_that_breaks_is_counted_as_broken_and_the_others_go_on(tmp_path, monkeypatch):
    rs = _combat(tmp_path)

    def broken(_ctx, _p):
        raise ValueError("synthetic")
    entry = next(e for e in _entries(rs) if e.name == "b2.cycle.rexp")
    monkeypatch.setattr(entry, "impl", (broken,))
    tally = {}
    _findings, fired, errors = rs.evaluate_combat(fx.records(*fx.a24_pair()), tally=tally)
    assert fired == [] and errors == 1
    assert tally[ID_REXP] == {"rows": 0, "answered": 0, "broken": 1}
    assert tally[ID_TRANSIT] == {"rows": 0, "answered": 0, "broken": 0}


def _entries(rs):
    """The registry entries the loaded rules hold (a loaded rule keeps its own)."""
    seen, stack = [], [r.when for r in rs.combat_rules]
    while stack:
        node = stack.pop()
        if isinstance(node, rm.Entry):
            seen.append(node)
        elif isinstance(node, (tuple, list)):
            stack.extend(node)
        elif isinstance(node, dict):
            stack.extend(node.values())
    return seen


def test_the_game_checks_are_counted_the_same_way(tmp_path):
    store, rev = tk.build_revision(tmp_path)
    rs = rr.load_dir(os.path.join(store, "rules-" + rev))
    tally = {}
    rs.evaluate_game(tk.game(), tk.MATCH, tk.registry_of(tk.game()), tally=tally)
    assert set(tally) == {tk.ID_PUB, tk.ID_GAP, tk.ID_NOT_GAP, tk.ID_NOTE}
    assert tally[tk.ID_GAP] == {"rows": 2, "answered": 2, "broken": 0}
    alone = tk.game(one_sided=True)
    tally = {}
    rs.evaluate_game(alone, tk.MATCH, tk.registry_of(alone), tally=tally)
    assert tally[tk.ID_GAP] == {"rows": 1, "answered": 0, "broken": 0}       # it needs both records
