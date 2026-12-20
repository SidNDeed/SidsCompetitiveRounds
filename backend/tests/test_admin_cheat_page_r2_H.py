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

# ==== finding 10: a table or tile headed as about a player holds only findings that mark that player ====

_BY_UNNAMED = [{"key": "aimbot", "name": "Aimbot", "findings": 1, "games": 1,
                "games_named": 0, "games_source": 0, "games_unnamed": 1}]


def check_player_by_cheat_named_only(html):
    out = _player_view(html, by_cheat=_BY_UNNAMED, games_named=0, games_source=0, games_unnamed=1)
    heads, rows = out["heads"], out["rows"]
    about = "By cheat, in your order: games with a finding about this player"
    apart = "By cheat: this player's games with a finding that names nobody"
    assert about in heads and apart in heads, heads
    assert heads.index(about) < heads.index(apart), heads
    # the about table: the named count only (0); the unnamed finding's count (1) stands apart
    assert ["Cheat", "Games about this player"] in rows, rows
    assert ["Aimbot", "0"] in rows, rows
    assert ["Cheat", "From their record, whom not recorded", "Names nobody"] in rows, rows
    assert ["Aimbot", "0", "1"] in rows, rows
    assert not any(r[:2] == ["Aimbot", "1"] for r in rows), rows
    # an older answer without the three counts: its mixed counts never stand under an "about" heading
    old = [{"key": "aimbot", "name": "Aimbot", "findings": 1, "games": 1}]
    out = _player_view(html, by_cheat=old)
    bych = [h for h in out["heads"] if h.startswith("By cheat")]
    assert bych and not any("about this player" in h for h in bych), out["heads"]
    assert "By cheat, in your order (findings of this player's games, whomever they are about)" in bych, bych


def _rank_row(sid, name, named, unnamed, by_check, by_cheat):
    return {"steam_id": sid, "name": name, "games_played": 10, "games_named": named, "games_source": 0,
            "games_unnamed": unnamed, "findings": named + unnamed, "flags": 0, "by_cheat": by_cheat,
            "by_check": by_check}


def check_ranking_about_column_named_only(html):
    rows = [_rank_row("pone", "Player One", 2, 0, [{"rule_id": "rx", "label": "Label rx", "grade": "recorded",
                                                     "games": 2}], {"aimbot": 2}),
            _rank_row("ptwo", "Player Two", 0, 3, [], {"aimbot": 3})]
    ans = {"generated_at": "x", "days": 30, "limit": 100, "scan_capped": False, "players": rows,
           "rules_state": "loaded", "rules_rev": "revA"}
    out = _run(html, "#t=tok&tab=players", th._base_routes() + [("/players", 200, ans)])
    head = out["rows"][0]
    assert "Checks, the rarest first (games about them)" in head, head
    cells = [c for r in out["rows"][1:] for c in r]
    assert any("Label rx: 2 games" in c for c in cells), cells
    # Player Two's games name nobody: no count of theirs stands under the "games about them" heading
    assert not any("Aimbot: 3 games" in c for c in cells), cells
    assert not any("Aimbot" in c for c in cells), cells


def test_r2_10_the_player_view_by_cheat_table_holds_only_games_that_name_the_player():
    check_player_by_cheat_named_only(page.CHEAT_PAGE_HTML)


def test_r2_10_the_ranking_about_column_holds_only_named_counts_in_every_row():
    check_ranking_about_column_named_only(page.CHEAT_PAGE_HTML)


MUTANTS_10 = [
    (check_ranking_about_column_named_only, "if(byCheck)bk.forEach(", "if(bk.length)bk.forEach("),
    (check_player_by_cheat_named_only, "return [b.games_named];", "return [b.findings];"),
    (check_player_by_cheat_named_only,
     'add(viewEl,el("h3",{style:"margin-top:16px",text:"By cheat: this player\'s games with a finding that names nobody"}));',
     ""),
    (check_player_by_cheat_named_only,
     "\"By cheat, in your order (findings of this player's games, whomever they are about)\"",
     "\"By cheat, in your order (findings about this player)\""),
]


def test_r2_10_mutants_go_red():
    _check_mutants(MUTANTS_10)

# ==== end of finding 10 ====
