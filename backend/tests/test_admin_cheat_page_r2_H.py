"""Round 2, lane H: the page's player, ranking and game views (admin_cheat_page_html).

Each rule is a check_ helper that takes the page, so the same helper runs on a copy with exactly that rule
taken out (the MUTANTS lists below) and must go red there. Expected words and numbers are written here,
never imported from the module under test. The page's script runs in the html tests' node harness.
"""

import pytest

import admin_cheat_page_html as page
import test_admin_cheat_page_html as th


def _run(html, frag, routes):
    out = th._run_page(html, frag, routes)
    if out["errors"]:
        # Not an AssertionError: a mutant that breaks the script must not count as red.
        raise RuntimeError("the page's script failed: %r" % (out["errors"],))
    return out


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


def _player_view(html, findings_routes=None, **answer):
    routes = (list(findings_routes or []) + th._base_routes(player=th._player_answer(**answer)))
    return _run(html, "#t=tok&player=pone", routes)


def _check_mutants(cases):
    html = page.CHEAT_PAGE_HTML
    for check, new, old in cases:
        assert html.count(new) == 1, ("the fixed code is not in the page once", new)
        with pytest.raises(AssertionError):
            check(html.replace(new, old))


# ==== finding 11: the game page puts a finding into the column of EVERY player it marks ====

def _both_marked(fid, rule):
    f = th._finding(fid, rule=rule)
    for p in f["players"]:
        p["marked"], p["role"] = True, "marked"
    return f


def check_game_every_marked_column(html):
    both = _both_marked(702, "rboth")
    out = _game_view(html, _game([both], [both]))
    v = out["view"]
    assert "1 finding about Player One; 1 finding about Player Two." in v, v
    assert v.count("Label rboth") == 2, v
    assert "No check fired on this player in this game." not in v, v
    # control: a finding that marks Player One alone stands in Player One's column only
    one = th._finding(703, rule="rone", marked="pone")
    out = _game_view(html, _game([one], []))
    v = out["view"]
    assert "1 finding about Player One; 0 findings about Player Two." in v, v
    assert v.count("Label rone") == 1 and "No check fired on this player in this game." in v, v


def test_r2_11_a_finding_stands_in_the_column_of_every_player_it_marks():
    check_game_every_marked_column(page.CHEAT_PAGE_HTML)


MUTANTS_11 = [
    (check_game_every_marked_column,
     'if(roleOf(me,f)==="marked")at.push(i);', 'if(!at.length&&roleOf(me,f)==="marked")at.push(i);'),
]


def test_r2_11_mutants_go_red():
    _check_mutants(MUTANTS_11)

# ==== end of finding 11 ====
