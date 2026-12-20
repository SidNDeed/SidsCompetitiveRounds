"""ORDER-5Z stage 2, the loose ends of the page's Python (builder Z2).

  * item N (stage 2, item 8): /players answers the rule set's own word as its
    `rules_state`, never the about state of a finding it read.

No database: lane a's stand-in session (test_admin_cheat_page_fix_a). Rules
and players are made up; the Steam ids are Sid's own test accounts."""
import pytest

import admin_cheat_page as cp
import test_admin_cheat_page_fix_a as fa


# -- item N: /players' rules_state is the rule set's word --------------------------------------------

@pytest.mark.parametrize("loaded", [True, False])
def test_z_players_rules_state_is_the_rule_sets_word(monkeypatch, loaded):
    rule = fa._ix_rule("seat")
    rs = fa._RS([rule]) if loaded else None
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("loaded", rs, None) if loaded else ("absent", None, None))
    # stored details that cannot be read: the finding's about state is "unknown", the rule set's word is not
    world = fa._World(findings=[fa._row(rule.id, None, id=900)], records=fa._recs_ab(), games=[fa.GAME_AB])
    out = fa._run(cp.build_players(fa._DB(world), fa._Req()))
    assert [p["steam_id"] for p in out["players"]] == [fa.STEAM_A, fa.STEAM_B]   # the loop ran on a row
    assert out["players"][0]["games_unnamed"] == 1                               # ...an unknown one
    if loaded:
        assert (out["rules_state"], out["rules_rev"]) == ("loaded", "rev1")
    else:
        assert (out["rules_state"], out["rules_rev"]) == ("absent", None)


def test_z_players_rules_state_with_no_row_control(monkeypatch):
    rule = fa._ix_rule("seat")
    monkeypatch.setattr(cp, "loaded_rules", lambda: ("loaded", fa._RS([rule]), None))
    out = fa._run(cp.build_players(fa._DB(fa._World()), fa._Req()))
    assert out["players"] == [] and (out["rules_state"], out["rules_rev"]) == ("loaded", "rev1")
