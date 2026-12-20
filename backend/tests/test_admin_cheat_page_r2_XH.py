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


# ==== C9: a class count from a cut read says what was read; only a count that can only grow says "at least" ====

_BY_C9 = [{"key": "aimbot", "name": "Aimbot", "findings": 2, "games": 2,
           "games_named": 0, "games_source": 1, "games_unnamed": 1}]
_READ_NOTE = ("A count that says \"among the findings read\" counts only the newest 5,000 findings: a game in it "
              "may move to another count once older findings are read.")


def _tile(tiles, cap_start):
    hits = [t for t in tiles if len(t) == 2 and t[1].startswith(cap_start)]
    assert len(hits) == 1, (cap_start, tiles)
    return hits[0][0]


def check_c9_class_counts_say_what_was_read(html):
    kw = dict(games_named=1, games_source=1, games_unnamed=1, by_cheat=_BY_C9)
    out = _player_view(html, totals_partial=True, **kw)
    tiles, rows, v = out["tiles"], out["rows"], out["view"]
    # the named count can only grow: a lower bound
    assert _tile(tiles, "games with a finding about this player") == "at least 1", tiles
    # the two other classes can also fall: never "at least"
    assert _tile(tiles, "games with a finding raised from their record") == "1 among the findings read", tiles
    assert _tile(tiles, "games with a finding that names nobody") == "1 among the findings read", tiles
    assert ["Aimbot", "1 among the findings read", "1 among the findings read"] in rows, rows
    assert ["Aimbot", "at least 0"] in rows, rows
    assert _READ_NOTE in v, v
    # control: a complete read shows the bare numbers and neither note
    out = _player_view(html, totals_partial=False, **kw)
    assert _tile(out["tiles"], "games with a finding that names nobody") == "1", out["tiles"]
    assert ["Aimbot", "1", "1"] in out["rows"], out["rows"]
    assert "among the findings read" not in out["view"] and "at least" not in out["view"], out["view"]
    # the ranking of a capped scan says that the two other classes may move, not only that counts may be short
    row = {"steam_id": "pone", "name": "Player One", "games_played": 10, "games_named": 1, "games_source": 1,
           "games_unnamed": 1, "findings": 3, "flags": 0, "by_cheat": {}, "by_check": []}
    ans = {"generated_at": "x", "days": 30, "limit": 100, "players": [row], "rules_state": "loaded",
           "rules_rev": "revA"}
    out = _run(html, "#t=tok&tab=players", th._base_routes() + [("/players", 200, dict(ans, scan_capped=True))])
    assert ("a game counted as from their record or as naming nobody may move to another count once older "
            "findings are read.") in out["view"], out["view"]
    out = _run(html, "#t=tok&tab=players", th._base_routes() + [("/players", 200, dict(ans, scan_capped=False))])
    assert "may move to another count" not in out["view"], out["view"]


def test_c9_a_class_count_of_a_cut_read_says_what_was_read():
    check_c9_class_counts_say_what_was_read(page.CHEAT_PAGE_HTML)


MUTANTS_C9 = [
    (check_c9_class_counts_say_what_was_read, "v3?tile(readCount(r.games_source,part),",
     "v3?tile(atLeast(r.games_source,part),"),
    (check_c9_class_counts_say_what_was_read, "v3?tile(readCount(r.games_unnamed,part),",
     "v3?tile(atLeast(r.games_unnamed,part),"),
    (check_c9_class_counts_say_what_was_read, "text:moves?readCount(v,part):", "text:false?readCount(v,part):"),
    (check_c9_class_counts_say_what_was_read, "return [b.games_source,b.games_unnamed];},true));",
     "return [b.games_source,b.games_unnamed];}));"),
    (check_c9_class_counts_say_what_was_read, "if(part&&v3)add(viewEl,", "if(false)add(viewEl,"),
    (check_c9_class_counts_say_what_was_read, "(the newest 5,000 findings), so the counts about them may be short, "
     "and a game counted as from their record or as naming nobody may move to another count once older findings "
     "are read.", ", so these counts may be short."),
]


def test_c9_mutants_go_red():
    _check_mutants(MUTANTS_C9)

# ==== end of C9 ====


# ==== C16: the overview's plugin heading counts players "at least" when the plugin scan was capped ====

def _plug(sid, name):
    return {"steam_id": sid, "name": name, "names": ["PlugX"], "shown": ["PlugX"], "sentence": "Made-up.",
            "games": 2, "first_day": "2026-12-01", "last_day": "2026-12-10", "finding_ids": [1]}


def _overview_heads(html, plugins, capped):
    out = _run(html, "#t=tok", th._base_routes()[1:] + [("/overview", 200, th._overview(plugins=plugins,
                                                                                       plugins_capped=capped))])
    return [h for h in out["heads"] if "plugin that is not on the allowed list" in h]


def check_c16_capped_plugin_heading_says_at_least(html):
    two = [_plug("pone", "Player One"), _plug("ptwo", "Player Two")]
    assert _overview_heads(html, two, True) == [
        "At least 2 players' games run a plugin that is not on the allowed list"], _overview_heads(html, two, True)
    assert _overview_heads(html, two[:1], True) == [
        "At least one player's game runs a plugin that is not on the allowed list"], _overview_heads(html, two[:1], True)
    # control: a complete scan counts exactly
    assert _overview_heads(html, two, False) == [
        "2 players' games run a plugin that is not on the allowed list"], _overview_heads(html, two, False)
    assert _overview_heads(html, two[:1], False) == [
        "One player's game runs a plugin that is not on the allowed list"], _overview_heads(html, two[:1], False)


def test_c16_a_capped_plugin_heading_counts_players_at_least():
    check_c16_capped_plugin_heading_says_at_least(page.CHEAT_PAGE_HTML)


MUTANTS_C16 = [
    (check_c16_capped_plugin_heading_says_at_least,
     '(partial?"At least ":"")+plural(list.length,', 'plural(list.length,'),
    (check_c16_capped_plugin_heading_says_at_least,
     '(partial?"At least one player\'s game runs":"One player\'s game runs")', '"One player\'s game runs"'),
]


def test_c16_mutants_go_red():
    _check_mutants(MUTANTS_C16)

# ==== end of C16 ====


# ==== C17: a finding that does not say whom it is about keeps a game column from clearing its player ====

_FIRED_NONE = "No check fired on this player in this game."


def check_c17_unsaid_finding_clears_nobody(html):
    unread = th._finding(901, rule="runread", unreadable=True)
    out = _game_view(html, _game([], [], both=[unread], total=1))
    v, heads = out["view"], out["heads"]
    assert _FIRED_NONE not in v, v
    assert v.count("No finding of this game says it is about this player; 1 finding does not say which player it "
                   "is about (shown above).") == 2, v
    assert not any(h.endswith("no findings") for h in heads), heads
    assert sum(1 for h in heads if h.endswith("none names them")) == 2, heads
    # two findings that name nobody (one raised from Player One's record, one unknown): the plural words
    src = th._finding(902, rule="rsrc", state="source")
    src["players"][0]["role"] = "source"
    unk = th._finding(903, rule="runk", state="unknown")
    out = _game_view(html, _game([], [], both=[src, unk], total=2))
    v = out["view"]
    assert _FIRED_NONE not in v, v
    assert v.count("No finding of this game says it is about this player; 2 findings do not say which player they "
                   "are about (shown above).") == 2, v
    # control: a complete game with no such finding still clears the player it does not name
    one = th._finding(904, rule="rone", marked="pone")
    out = _game_view(html, _game([one], [], total=1))
    assert out["view"].count(_FIRED_NONE) == 1, out["view"]
    assert any(h.endswith("no findings") for h in out["heads"]), out["heads"]


def test_c17_a_finding_that_names_nobody_keeps_a_column_from_clearing():
    check_c17_unsaid_finding_clears_nobody(page.CHEAT_PAGE_HTML)


MUTANTS_C17 = [
    (check_c17_unsaid_finding_clears_nobody, ':shared.length?"No finding of this game says it is about this player; "',
     ':false?"No finding of this game says it is about this player; "'),
    (check_c17_unsaid_finding_clears_nobody, '(shared.length?"none names them":"no findings")', '"no findings"'),
]


def test_c17_mutants_go_red():
    _check_mutants(MUTANTS_C17)

# ==== end of C17 ====


# ==== C19: the headings of the two later classes say that a game counts once, in the first class that fits ====

_SRC_CAP = ("games with a finding raised from their record (which player it is about is not recorded) and none "
            "about this player")
_UNN_CAP = "games with a finding that names nobody and none about this player or raised from their record"


def check_c19_class_headings_say_what_is_counted(html):
    # one game holds a finding about Player One and one that names nobody: the server counts it as named only
    by = [{"key": "aimbot", "name": "Aimbot", "findings": 2, "games": 1,
           "games_named": 1, "games_source": 0, "games_unnamed": 0}]
    out = _player_view(html, games_named=1, games_source=0, games_unnamed=0, by_cheat=by)
    tiles, rows, heads = out["tiles"], out["rows"], out["heads"]
    assert ["0", _SRC_CAP] in tiles and ["0", _UNN_CAP] in tiles, tiles
    assert not any(t[1:] == ["games with a finding that names nobody"] for t in tiles), tiles
    assert ("By cheat: this player's games with a finding that names nobody and none about this player"
            in heads), heads
    assert ["Cheat", "From their record, none about them",
            "Names nobody, none about them or from their record"] in rows, rows
    assert ("Each game counts once, in the first count that fits: about this player, then raised from their "
            "record, then names nobody.") in out["view"], out["view"]
    # the ranking's column headings say the same
    row = {"steam_id": "pone", "name": "Player One", "games_played": 10, "games_named": 1, "games_source": 0,
           "games_unnamed": 0, "findings": 2, "flags": 0, "by_cheat": {}, "by_check": []}
    ans = {"generated_at": "x", "days": 30, "limit": 100, "players": [row], "scan_capped": False,
           "rules_state": "loaded", "rules_rev": "revA"}
    out = _run(html, "#t=tok&tab=players", th._base_routes() + [("/players", 200, ans)])
    head = out["rows"][0]
    assert "Games with a finding from their record, whom not recorded, and none about them" in head, head
    assert "Games with a finding that names nobody, and none about them or from their record" in head, head
    assert "Each game counts once, in the first that fits." in out["view"], out["view"]


def test_c19_the_class_headings_say_a_game_counts_once():
    check_c19_class_headings_say_what_is_counted(page.CHEAT_PAGE_HTML)


MUTANTS_C19 = [
    (check_c19_class_headings_say_what_is_counted, "v3?tile(readCount(r.games_source,part),GAMES_SOURCE_WORDS)",
     'v3?tile(readCount(r.games_source,part),"games with a finding raised from their record; which player it is '
     'about is not recorded")'),
    (check_c19_class_headings_say_what_is_counted, "v3?tile(readCount(r.games_unnamed,part),GAMES_UNNAMED_WORDS)",
     'v3?tile(readCount(r.games_unnamed,part),"games with a finding that names nobody")'),
    (check_c19_class_headings_say_what_is_counted,
     'byTable(["From their record, none about them","Names nobody, none about them or from their record"]',
     'byTable(["From their record, whom not recorded","Names nobody"]'),
    (check_c19_class_headings_say_what_is_counted,
     'text:"Games with a finding that names nobody, and none about them or from their record"',
     'text:"Games with a finding that names nobody"'),
    (check_c19_class_headings_say_what_is_counted,
     'text:"Games with a finding from their record, whom not recorded, and none about them"',
     'text:"Games with a finding from their record, whom not recorded"'),
]


def test_c19_mutants_go_red():
    _check_mutants(MUTANTS_C19)

# ==== end of C19 ====


# ==== C21: a flags heading shows the total also when every flag is shown ====

def _gflag(i):
    return {"id": "g%d" % i, "reason": "review", "created_at": "2026-12-19T20:00:00+00:00", "reviewed_at": None}


def _pflag(i, about):
    return {"id": "fl%d" % i, "match_id": "m%d" % i, "reason": "review",
            "created_at": "2026-12-19T20:00:00+00:00", "reviewed_at": None, "about_this_player": about}


def check_c21_flags_heading_shows_the_total(html):
    out = _game_view(html, _game([], [], flags=[_gflag(1), _gflag(2)], flags_total=2))
    assert "2 flags posted to admins for this game" in out["heads"], out["heads"]
    assert "Showing" not in out["view"], out["view"]
    # an older answer without flags_total: the rows' count
    out = _game_view(html, _game([], [], flags=[_gflag(1)]))
    assert "1 flag posted to admins for this game" in out["heads"], out["heads"]
    # a cut list: the heading shows the whole count and the line says how many are shown
    out = _game_view(html, _game([], [], flags=[_gflag(1)], flags_total=3))
    assert "3 flags posted to admins for this game" in out["heads"], out["heads"]
    assert "Showing 1 of 3 flags posted to admins for this game." in out["view"], out["view"]
    # control: no flag, no heading
    out = _game_view(html, _game([], [], flags_total=0))
    assert not any("posted to admins for this game" in h for h in out["heads"]), out["heads"]
    # the player view: with the flags split by whom they are about, the whole count still stands
    out = _player_view(html, flags=[_pflag(1, True), _pflag(2, False)], flags_total=2)
    assert th._between(out["view"], "2 flags posted on games this player took part in, in all.",
                       "Posted to admins about this player"), out["view"]
    out = _player_view(html, flags=[], flags_total=0)
    assert "in all." not in out["view"], out["view"]


def test_c21_a_flags_heading_shows_the_total():
    check_c21_flags_heading_shows_the_total(page.CHEAT_PAGE_HTML)


MUTANTS_C21 = [
    (check_c21_flags_heading_shows_the_total, "if(gfn>0)add(viewEl,", "if(false)add(viewEl,"),
    (check_c21_flags_heading_shows_the_total, "const gfn=Math.max(gft===null?0:gft,flags.length);",
     "const gfn=flags.length;"),
    (check_c21_flags_heading_shows_the_total, "((ftot!==null&&ftot>0)?el(", "(false?el("),
]


def test_c21_mutants_go_red():
    _check_mutants(MUTANTS_C21)

# ==== end of C21 ====


# ==== C28: the demo's per-cheat and ranking totals count every finding the live answer counts ====

def _module_source():
    with open(page.__file__, encoding="utf-8") as fh:
        return fh.read()


def _demo_from(src):
    ns = {"__name__": "xh_demo_copy"}
    exec(compile(src, "admin_cheat_page_html_copy.py", "exec"), ns)
    return ns["_build_demo"]()


def _counted_for(f, sid):
    """A finding counts for a player as the live answer counts it: about them, raised from their record, or in
    their game and naming nobody; a finding that names the other player does not."""
    role = [q["role"] for q in f["players"] if q["steam_id"] == sid]
    if not role:
        return False
    return role[0] in ("marked", "source") or f["about_state"] != "named"


def check_c28_demo_totals_count_every_class(src):
    d = _demo_from(src)
    rows = [b for pv in d["player"].values() for b in pv["by_cheat"]]
    # the reviewer's case is in the demo: a cheat row with games that name nobody and none about the player
    assert any(b["games_named"] == 0 and b["games_source"] + b["games_unnamed"] > 0 for b in rows), rows
    for sid, pv in d["player"].items():
        for b in pv["by_cheat"]:
            three = b["games_named"] + b["games_source"] + b["games_unnamed"]
            assert b["games"] == three, (sid, b)
            assert b["findings"] >= b["games"], (sid, b)
        # the player view lists every flag posted on a game this player took part in
        want = sorted(f["flag"]["id"] for f in d["findings"]
                      if f["flag"] and any(q["steam_id"] == sid for q in f["players"]))
        assert sorted(fl["id"] for fl in pv["flags"]) == want, sid
    for p in d["players"]["players"]:
        sid = p["steam_id"]
        mine = [f for f in d["findings"] if _counted_for(f, sid)]
        assert p["findings"] == len(mine), p
        assert p["flags"] == len({f["flag"]["id"] for f in mine if f["flag"]}), p
        games = p["games_named"] + p["games_source"] + p["games_unnamed"]
        assert sum(p["by_cheat"].values()) >= games, p


def test_c28_the_demo_totals_count_every_class():
    check_c28_demo_totals_count_every_class(_module_source())


MUTANTS_C28 = [
    (check_c28_demo_totals_count_every_class, 'gs = len({f["game"]["match_id"] for f in fa})',
     'gs = len({f["game"]["match_id"] for f in fs})'),
    (check_c28_demo_totals_count_every_class, '"findings": len(fa), "games": gs,', '"findings": len(fs), "games": gs,'),
    (check_c28_demo_totals_count_every_class, '"findings": len(counted),', '"findings": len(named),'),
    (check_c28_demo_totals_count_every_class, 'for f in findings if f["flag"] and _in_game(f, sid)]',
     'for f in named if f["flag"]]'),
    # Not a mutant here: n_flags over `named` instead of `counted` is equivalent on the demo's data (no flagged
    # demo finding is raised from a record or names nobody for a player), so no check can tell them apart.
]


def test_c28_mutants_go_red():
    src = _module_source()
    for check, new, old in MUTANTS_C28:
        assert src.count(new) == 1, ("the fixed code is not in the module once", new)
        with pytest.raises(AssertionError):
            check(src.replace(new, old))

# ==== end of C28 ====


# The lane's step tool (red on the base, green on the tree, every mutant red) reads this table.
STEPS = {
    "C5": ("html", [check_c5_both_marked_in_both_lists], MUTANTS_C5),
    "C8": ("html", [check_c8_cut_rests_on_the_lists_own_rule_set], MUTANTS_C8),
    "C9": ("html", [check_c9_class_counts_say_what_was_read], MUTANTS_C9),
    "C16": ("html", [check_c16_capped_plugin_heading_says_at_least], MUTANTS_C16),
    "C17": ("html", [check_c17_unsaid_finding_clears_nobody], MUTANTS_C17),
    "C19": ("html", [check_c19_class_headings_say_what_is_counted], MUTANTS_C19),
    "C21": ("html", [check_c21_flags_heading_shows_the_total], MUTANTS_C21),
    "C28": ("source", [check_c28_demo_totals_count_every_class], MUTANTS_C28),
}
