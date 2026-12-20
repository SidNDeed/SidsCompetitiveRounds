"""Round 2 follow-up, lane XH: the page's player, ranking and game views (admin_cheat_page_html).

The items are the integrator's C5, C8, C9, C16, C17, C19, C21 and C28 (a Codex review of the merged lanes).
Each rule is a check_ helper that takes the page, so the same helper runs on a copy with exactly that rule
taken out (the MUTANTS lists) and must go red there. Expected words and numbers are written here, never
imported from the module under test. The script runs in the node harness of test_admin_cheat_page_html;
answers that change from one call to the next use lane J's widened harness. Made-up players and ids only.
"""
import json
import os
import subprocess
import tempfile

import pytest

import admin_cheat_page_html as page
import test_admin_cheat_page_html as th
import test_admin_cheat_page_r2_J as rj


def _run(html, frag, routes):
    out = th._run_page(html, frag, routes)
    if out["errors"]:
        # Not an AssertionError: a mutant that breaks the script must not count as red.
        raise RuntimeError("the page's script failed: %r" % (out["errors"],))
    return out


def _run_seq(html, frag, routes):
    """routes as _run takes them, plus (path, None, [[status, body], ...], "seq"): each call takes the next
    answer, the last one repeats (lane J's harness)."""
    if not th._NODE:
        pytest.skip("node is not installed on this machine: the page's script cannot run here")
    with tempfile.TemporaryDirectory() as d:
        hj = os.path.join(d, "harness.js")
        ij = os.path.join(d, "in.json")
        with open(hj, "w", encoding="utf-8") as fh:
            fh.write(rj._HARNESS_J)
        with open(ij, "w", encoding="utf-8") as fh:
            json.dump({"frag": frag, "routes": [list(r) for r in routes], "scripts": th._scripts(html),
                       "protocol": "https:", "store": {}, "clicks": []}, fh)
        r = subprocess.run([th._NODE, hj, ij], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-3000:])
    out = json.loads(r.stdout)
    if out["errors"]:
        raise RuntimeError("the page's script failed: %r" % (out["errors"],))
    return out


def _player_view(html, findings_routes=None, **answer):
    routes = list(findings_routes or []) + th._base_routes(player=th._player_answer(**answer))
    return _run(html, "#t=tok&player=pone", routes)


def _game(c1, c2, both=(), total=None, flags=(), flags_total=None):
    g = {"generated_at": "2026-12-19T21:00:00+00:00",
         "game": {"match_id": "m1", "code": "m1", "ended_at": None, "mode": "ranked_1v1", "series_id": None,
                  "rounds": None},
         "columns": [{"player": th._ONE, "findings": list(c1), "witnessed": [], "lanes": {}},
                     {"player": th._TWO, "findings": list(c2), "witnessed": [], "lanes": {}}],
         "both": list(both), "judged": {}, "flags": list(flags), "rules_state": "loaded", "rules_rev": "revA"}
    if total is not None:
        g["findings_total"] = total
    if flags_total is not None:
        g["flags_total"] = flags_total
    return g


def _game_view(html, game):
    return _run(html, "#t=tok&game=m1", th._base_routes() + [("/game", 200, game)])


def _check_mutants(cases):
    html = page.CHEAT_PAGE_HTML
    for check, new, old in cases:
        assert html.count(new) == 1, ("the fixed code is not in the page once", new)
        with pytest.raises(AssertionError):
            check(html.replace(new, old))


_ABOUT = "Findings about Player One"
_OTHER = "Findings about the other player in Player One's games"
_NOBODY = "In this player's games, nobody named"


def _both_marked(fid, rule, match="m1"):
    f = th._finding(fid, rule=rule, match=match)
    for p in f["players"]:
        p["marked"], p["role"] = True, "marked"
    return f


# ==== C5: on a player's page a finding that marks both players stands in both lists ====

def check_c5_both_marked_in_both_lists(html):
    both = _both_marked(801, "rboth")
    out = _player_view(html, [("/findings", 200, th._findings_answer([both]))], findings_total=1)
    v = out["view"]
    assert th._between(v, "Label rboth", _ABOUT, _OTHER), v
    assert th._between(v, "Label rboth", _OTHER, _NOBODY), v
    assert not th._between(v, "None in this window.", _OTHER, _NOBODY), v
    # control: a finding that marks Player One alone stays out of the other player's list
    one = th._finding(802, rule="rone", marked="pone")
    out = _player_view(html, [("/findings", 200, th._findings_answer([one]))], findings_total=1)
    v = out["view"]
    assert th._between(v, "Label rone", _ABOUT, _OTHER) and not th._between(v, "Label rone", _OTHER, _NOBODY), v
    assert th._between(v, "None in this window.", _OTHER, _NOBODY), v
    # control: a finding that marks Player Two alone stands in the other player's list only
    two = th._finding(803, rule="rtwo", marked="ptwo")
    out = _player_view(html, [("/findings", 200, th._findings_answer([two]))], findings_total=1)
    v = out["view"]
    assert th._between(v, "Label rtwo", _OTHER, _NOBODY) and not th._between(v, "Label rtwo", _ABOUT, _OTHER), v


def test_c5_a_finding_that_marks_both_players_stands_in_both_lists():
    check_c5_both_marked_in_both_lists(page.CHEAT_PAGE_HTML)


MUTANTS_C5 = [
    # the finding of both players back in the first list only
    (check_c5_both_marked_in_both_lists, "if(ot)other.push(f);", "if(ot&&!mk)other.push(f);"),
    # the test of the other player's mark taken out (every named finding in the other list)
    (check_c5_both_marked_in_both_lists, "if(ot)other.push(f);", "other.push(f);"),
]


def test_c5_mutants_go_red():
    _check_mutants(MUTANTS_C5)

# ==== end of C5 ====


# ==== C8: a player's cut sentence rests on the list's own rule set, never on another rule set's total ====

_CLEAR = "No finding on games that ended in the last 90 days says it is about Player One."


def _player_seq(html, pages, rev, total):
    routes = [("/overview", 200, th._overview()), ("/cheats", 200, th._cheats([])),
              ("/player", 200, th._player_answer(rules_rev=rev, findings_total=total)),
              ("/findings", None, [[200, p] for p in pages], "seq")]
    return _run_seq(html, "#t=tok&player=pone", routes)


def check_c8_cut_rests_on_the_lists_own_rule_set(html):
    fa = th._finding(11, rule="ra", rev="revA", marked="ptwo")
    fb = th._finding(7, rule="rb", rev="revB", marked="ptwo", match="m2")
    pa = rj._page_of([fa], "revA", nxt=11)
    pb = rj._page_of([fb], "revB")
    # /player counted 201 findings under revA; the list started again and read revB's complete list of one
    out = _player_seq(html, [pa, pb, pb], "revA", 201)
    v = out["view"]
    assert rj._RULES_CHANGED in v, v
    assert "were not read" not in v and "Showing" not in v, v
    assert _CLEAR in v, v
    # no new start, but every page is of another rule set than the /player answer's
    out = _player_seq(html, [pb], "revA", 201)
    v = out["view"]
    assert "were not read" not in v and "Showing" not in v and _CLEAR in v, v
    # a new start onto the /player answer's own rule set: still the list's own pages only
    out = _player_seq(html, [pa, pb, pb], "revB", 201)
    v = out["view"]
    assert "were not read" not in v and "Showing" not in v and _CLEAR in v, v
    # control: one rule set throughout keeps the server's total and says what was read
    fb_a = th._finding(7, rule="rb", rev="revA", marked="ptwo", match="m2")
    out = _player_seq(html, [rj._page_of([fb_a], "revA")], "revA", 201)
    v = out["view"]
    assert ("None among the newest 1 finding of Player One's games says it is about Player One; "
            "200 more were not read.") in v, v
    assert "Showing 1 of 201 findings of this player's games." in v, v


def test_c8_a_restarted_list_never_borrows_the_first_answers_total():
    check_c8_cut_rests_on_the_lists_own_rule_set(page.CHEAT_PAGE_HTML)


_C8_FIX = "const sameRules=!res.changed&&res.first!==null&&rulesKey(r)===rulesKey(res.first);"
MUTANTS_C8 = [
    (check_c8_cut_rests_on_the_lists_own_rule_set, _C8_FIX, "const sameRules=true;"),
    # the new start no longer drops the total
    (check_c8_cut_rests_on_the_lists_own_rule_set, _C8_FIX,
     "const sameRules=res.first!==null&&rulesKey(r)===rulesKey(res.first);"),
    # the rule set comparison taken out
    (check_c8_cut_rests_on_the_lists_own_rule_set, _C8_FIX, "const sameRules=!res.changed&&res.first!==null;"),
]


def test_c8_mutants_go_red():
    _check_mutants(MUTANTS_C8)

# ==== end of C8 ====


# The lane's step tool (red on the base, green on the tree, every mutant red) reads this table.
STEPS = {
    "C5": ("html", [check_c5_both_marked_in_both_lists], MUTANTS_C5),
    "C8": ("html", [check_c8_cut_rests_on_the_lists_own_rule_set], MUTANTS_C8),
}
