"""ORDER-5Z stage 2, the loose ends of the page's Python (builder Z2).

  * item N (stage 2, item 8): /players answers the rule set's own word as its
    `rules_state`, never the about state of a finding it read.
  * item K (finding 59 of round 1): a heading built from a check's line never
    shows a placeholder, in any form the rule loader accepts.
  * stage 2, item 2: the operator command, when its audit row cannot be
    written, prints one plain refusal line and no token, no traceback.

No database: lane a's stand-in session (test_admin_cheat_page_fix_a) and lane
b's recording session (test_admin_cheat_page_fix_b). Rules and players are
made up; the Steam ids are Sid's own test accounts."""
import asyncio
import logging

import pytest

import admin_cheat_page as cp
import review_rules
import test_admin_cheat_page_fix_a as fa
import test_admin_cheat_page_fix_b as fb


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


# -- item K (finding 59): every placeholder form of the rule loader --------------------------------

# The rule loader's grammar (review_rules._PLACE): {label}, {label:D}, {label|none}, {label:D|none}; a
# label is [a-z_]\w*, D one digit.
FORMS = ["{n}", "{n:2}", "{n|none}", "{n:2|none}", "{shots_fired}", "{shots_fired:0|none}", "{x9|none}",
         "{_lead:9}"]


class _LineRule:
    id = "r0c0c0c0c"

    def __init__(self, line):
        self.raw = {"line": line}


@pytest.mark.parametrize("form", FORMS)
def test_r1_59_a_heading_never_shows_a_placeholder_of_any_loader_form(form):
    m = review_rules._PLACE.fullmatch(form)
    assert m, form                                                     # the form is one the loader takes
    assert review_rules._compile_template("Fired %s times." % form, {m.group(1)})
    for line, want in (("The player fired %s shots in one game." % form, "The player fired \u2026 shots in one game."),
                       ("%s shots were fired." % form, "\u2026 shots were fired."),
                       ("Shots fired: %s." % form, "Shots fired: \u2026."),
                       ("From %s to %s in one game." % (form, form), "From \u2026 to \u2026 in one game.")):
        t = cp.rule_title(_LineRule(line))
        assert t == want, (form, line, t)
        assert not any(c in t for c in "{}|") and "none" not in t and "_" not in t, t


def test_r1_59_a_line_that_is_no_sentence_still_gives_no_heading_control():
    assert cp.rule_title(_LineRule("Fired {n|none} times")) is None           # no full stop
    assert cp.rule_title(_LineRule("shots: {n|none}.")) is None               # a key and a colon
    assert cp.rule_title(_LineRule("Fired {n|none times.")) is None           # a lone brace


# -- stage 2, item 2: the operator command when its audit row cannot be written ----------------------

def test_z_the_operator_command_refuses_in_one_plain_line_when_its_audit_row_fails(monkeypatch, capsys):
    import database
    monkeypatch.setenv("API_SECRET_KEY", fb.SECRET)
    monkeypatch.setenv("CHEAT_PAGE_BASE_URL", "https://page.example.invalid")
    # as the command runs from a shell: no logging handler, so a warning would reach stderr too
    monkeypatch.setattr(logging.getLogger(), "handlers", [])
    db = fb._admin_db(fail_insert=True)
    monkeypatch.setattr(database, "async_session", fb._fake_session_factory(db))
    assert asyncio.run(cp._mint_cli(fb.STEAM, 12)) == 1
    out = capsys.readouterr()
    assert out.out == ""                                               # no page address, no token
    lines = out.err.splitlines()
    assert lines == ["refused: the audit row could not be written, so no token is given"], lines
    assert "cp1." not in out.err and "Traceback" not in out.err
    assert db.index(fb._is_sql("INSERT INTO admin_actions")) is not None   # the write was tried
    assert db.audit_rows == []


def test_z_the_operator_command_with_its_audit_row_written_prints_the_address_control(monkeypatch, capsys):
    import database
    monkeypatch.setenv("API_SECRET_KEY", fb.SECRET)
    monkeypatch.setenv("CHEAT_PAGE_BASE_URL", "https://page.example.invalid")
    monkeypatch.setattr(logging.getLogger(), "handlers", [])
    db = fb._admin_db()
    monkeypatch.setattr(database, "async_session", fb._fake_session_factory(db))
    assert asyncio.run(cp._mint_cli(fb.STEAM, 12)) == 0
    out = capsys.readouterr()
    assert out.err == "" and out.out.startswith("https://page.example.invalid/admin/cheats#t=cp1.")
    assert len(db.audit_rows) == 1
