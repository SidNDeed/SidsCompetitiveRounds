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
    # lane XH (C19): the headings say that a game counts once, in the first class that fits
    apart = "By cheat: this player's games with a finding that names nobody and none about this player"
    assert about in heads and apart in heads, heads
    assert heads.index(about) < heads.index(apart), heads
    # the about table: the named count only (0); the unnamed finding's count (1) stands apart
    assert ["Cheat", "Games about this player"] in rows, rows
    assert ["Aimbot", "0"] in rows, rows
    assert ["Cheat", "From their record, none about them",
            "Names nobody, none about them or from their record"] in rows, rows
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
     'add(viewEl,el("h3",{style:"margin-top:16px",text:"By cheat: this player\'s games with a finding that names nobody and none about this player"}));',
     ""),
    (check_player_by_cheat_named_only,
     "\"By cheat, in your order (findings of this player's games, whomever they are about)\"",
     "\"By cheat, in your order (findings about this player)\""),
]


def test_r2_10_mutants_go_red():
    _check_mutants(MUTANTS_10)

# ==== end of finding 10 ====

# ==== findings 33, 34, 35: a total or an empty list drawn from a cut answer says what was read ====

_PLUG = {"names": ["PlugX"], "shown": ["PlugX"], "sentence": "Made-up sentence.", "games": 2,
         "first_day": "2026-12-01", "last_day": "2026-12-10", "finding_ids": [1]}
_BY_PART = [{"key": "aimbot", "name": "Aimbot", "findings": 3, "games": 3,
             "games_named": 0, "games_source": 0, "games_unnamed": 2}]


def check_player_partial_totals_say_at_least(html):
    kw = dict(games_named=0, games_source=0, games_unnamed=3, by_cheat=_BY_PART, plugins=[_PLUG])
    out = _player_view(html, totals_partial=True, **kw)
    tiles, rows, v = out["tiles"], out["rows"], out["view"]
    assert ["at least 0", "games with a finding about this player"] in tiles, tiles
    # lane XH (C9): a count of one class of games can also fall, so it says what was read, not "at least"
    assert ["3 among the findings read",
            "games with a finding that names nobody and none about this player or raised from their record"] in tiles, tiles
    assert "A count that says \"at least\" may be short: only the newest 5,000 findings were read." in v, v
    assert (["Aimbot", "at least 0"] in rows
            and ["Aimbot", "0 among the findings read", "2 among the findings read"] in rows), rows
    assert "in at least 2 games" in v, v
    assert ("These counts say \"at least\": only the newest 5,000 findings were read, so a first day seen "
            "may be earlier.") in v, v
    # control: a complete read says no "at least" anywhere
    out = _player_view(html, totals_partial=False, **kw)
    assert ["0", "games with a finding about this player"] in out["tiles"], out["tiles"]
    assert ["Aimbot", "0", "2"] in out["rows"], out["rows"]
    assert "in 2 games" in out["view"] and "at least" not in out["view"], out["view"]


def check_overview_capped_plugins_say_at_least(html):
    pl = dict(_PLUG, steam_id="pone", name="Player One", games=7)
    out = _run(html, "#t=tok", th._base_routes()[1:] + [("/overview", 200, th._overview(plugins=[pl],
                                                                                         plugins_capped=True))])
    assert "in at least 7 games" in out["view"], out["view"]
    assert "only the newest 5,000 plugin findings were read" in out["view"], out["view"]
    out = _run(html, "#t=tok", th._base_routes()[1:] + [("/overview", 200, th._overview(plugins=[pl],
                                                                                         plugins_capped=False))])
    assert "in 7 games" in out["view"] and "in at least" not in out["view"], out["view"]
    assert "plugin findings were read" not in out["view"], out["view"]


def test_r2_33_a_partial_read_says_at_least_on_every_total_drawn_from_it():
    check_player_partial_totals_say_at_least(page.CHEAT_PAGE_HTML)
    check_overview_capped_plugins_say_at_least(page.CHEAT_PAGE_HTML)


def _flag(i, about=None):
    return {"id": "fl%d" % i, "match_id": "m%d" % i, "reason": "review",
            "created_at": "2026-12-19T20:00:00+00:00", "reviewed_at": None, "about_this_player": about}


def check_player_flags_total(html):
    out = _player_view(html, flags=[_flag(i) for i in range(100)], flags_total=101)
    assert ["101", "flags posted on games this player took part in"] in out["tiles"], out["tiles"]
    assert "Showing 100 of 101 flags posted on games this player took part in." in out["view"], out["view"]
    # the server says which player some flags are about: the count about this player is a lower bound
    fl = [_flag(1, True), _flag(2, True), _flag(3, False)]
    out = _player_view(html, flags=fl, flags_total=5)
    assert ["at least 2", "flags about this player posted to admins"] in out["tiles"], out["tiles"]
    assert "Showing 3 of 5 flags posted on games this player took part in." in out["view"], out["view"]
    # control: every flag shown
    out = _player_view(html, flags=[_flag(i) for i in range(3)], flags_total=3)
    assert ["3", "flags posted on games this player took part in"] in out["tiles"], out["tiles"]
    assert "Showing" not in out["view"], out["view"]


def check_game_flags_total(html):
    fl = [{"id": "g%d" % i, "reason": "review", "created_at": "2026-12-19T20:00:00+00:00", "reviewed_at": None}
          for i in range(50)]
    out = _game_view(html, _game([], [], flags=fl, flags_total=51))
    assert "Showing 50 of 51 flags posted to admins for this game." in out["view"], out["view"]
    out = _game_view(html, _game([], [], flags=fl[:2], flags_total=2))
    assert "Showing" not in out["view"], out["view"]


def test_r2_34_a_flags_count_shows_flags_total_and_showing_n_of_m():
    check_player_flags_total(page.CHEAT_PAGE_HTML)
    check_game_flags_total(page.CHEAT_PAGE_HTML)


def _pages(n_pages):
    """/findings answered in pages of one finding each (every one names Player Two); the last page still
    names an older page, so the page's loader stops at its limit of pages with findings left unread."""
    routes = []
    for i in range(1, n_pages):
        routes.append(("/findings?before=k%d" % i, 200,
                       th._findings_answer([th._finding(500 - i, rule="ro%d" % i, marked="ptwo", match="m%d" % i)],
                                           next_before="k%d" % (i + 1))))
    routes.append(("/findings", 200, th._findings_answer([th._finding(500, rule="ro0", marked="ptwo", match="m0")],
                                                         next_before="k1")))
    return routes


def check_player_lists_cut_by_the_page_limit(html):
    out = _player_view(html, _pages(10), findings_total=25)
    v = out["view"]
    assert ("None among the newest 10 findings of Player One's games says it is about Player One; "
            "15 more were not read.") in v, v
    assert "None among the newest 10 findings of Player One's games names nobody; 15 more were not read." in v, v
    assert "says it is about Player One." not in v, v
    # the whole count unknown: the page still says that older ones were not read
    out = _player_view(html, _pages(10), findings_total=None)
    v = out["view"]
    assert ("None among the newest 10 findings of Player One's games says it is about Player One; "
            "older ones were not read.") in v, v


def check_player_lists_cut_by_the_total(html):
    other = th._finding(9, rule="rother", marked="ptwo")
    out = _player_view(html, [("/findings", 200, th._findings_answer([th._finding(8, rule="rme")]))],
                       findings_total=300)
    v = out["view"]
    assert ("None among the newest 1 finding of Player One's games names the other player; "
            "299 more were not read.") in v, v
    out = _player_view(html, [("/findings", 200, th._findings_answer([other]))], findings_total=300)
    v = out["view"]
    assert ("None among the newest 1 finding of Player One's games says it is about Player One; "
            "299 more were not read.") in v, v
    # nothing loaded at all, yet the server counts findings
    out = _player_view(html, [("/findings", 200, th._findings_answer([]))], findings_total=3)
    assert "No finding of Player One's games was loaded; 3 were not read." in out["view"], out["view"]
    assert "Nothing fired on this player in this window." not in out["view"], out["view"]
    # control: a complete list keeps the clearing sentences
    out = _player_view(html, [("/findings", 200, th._findings_answer([other]))], findings_total=1)
    v = out["view"]
    assert "No finding on games that ended in the last 90 days says it is about Player One." in v, v
    assert "None in this window." in v and "were not read" not in v, v
    out = _player_view(html, [("/findings", 200, th._findings_answer([]))], findings_total=0)
    assert "Nothing fired on this player in this window." in out["view"], out["view"]


def check_game_column_cut(html):
    one = th._finding(8, rule="rn", marked="pone")
    out = _game_view(html, _game([one], [], total=5))
    v, heads = out["view"], out["heads"]
    assert "None among the newest 1 finding of this game names this player; 4 more were not read." in v, v
    assert "No check fired on this player in this game." not in v, v
    assert "at least 1 finding about Player One; at least 0 findings about Player Two." in v, v
    assert any("none among the newest 1" in h for h in heads) and not any("no findings" in h for h in heads), heads
    out = _game_view(html, _game([one], [], total=1))
    v = out["view"]
    assert "No check fired on this player in this game." in v and "at least" not in v, v
    assert any("no findings" in h for h in out["heads"]), out["heads"]


def check_player_flags_none_when_cut(html):
    out = _player_view(html, flags=[_flag(1, False)], flags_total=4)
    v = out["view"]
    assert th._between(v, "None among the newest 1 flag; 3 more were not read.", "Posted to admins about this player",
                       "Posted to admins about the other player"), v
    out = _player_view(html, flags=[_flag(1, False)], flags_total=1)
    assert th._between(out["view"], "None in this window.", "Posted to admins about this player",
                       "Posted to admins about the other player"), out["view"]


def check_ranking_empty_when_capped(html):
    ans = {"generated_at": "x", "days": 30, "limit": 100, "players": [], "rules_state": "loaded", "rules_rev": "revA"}
    out = _run(html, "#t=tok&tab=players", th._base_routes() + [("/players", 200, dict(ans, scan_capped=True))])
    assert ("No player is named among the newest 5,000 findings that were read; older ones were not read."
            in out["view"]), out["view"]
    assert "No player has a finding" not in out["view"], out["view"]
    out = _run(html, "#t=tok&tab=players", th._base_routes() + [("/players", 200, dict(ans, scan_capped=False))])
    assert "No player has a finding on games that ended in the last 30 days." in out["view"], out["view"]


def test_r2_35_an_empty_list_cut_by_the_page_limit_clears_nobody():
    check_player_lists_cut_by_the_page_limit(page.CHEAT_PAGE_HTML)


def test_r2_35_an_empty_list_cut_by_the_servers_total_clears_nobody():
    check_player_lists_cut_by_the_total(page.CHEAT_PAGE_HTML)


def test_r2_35_a_game_column_of_a_cut_game_clears_nobody():
    check_game_column_cut(page.CHEAT_PAGE_HTML)


def test_r2_35_no_flag_sentence_clears_a_player_when_flags_are_cut():
    check_player_flags_none_when_cut(page.CHEAT_PAGE_HTML)


def test_r2_35_an_empty_ranking_of_a_capped_scan_clears_nobody():
    check_ranking_empty_when_capped(page.CHEAT_PAGE_HTML)


MUTANTS_CUT = [
    # 33
    (check_player_partial_totals_say_at_least, "v3?tile(atLeast(r.games_named,part),",
     "v3?tile(atLeast(r.games_named,false),"),
    (check_player_partial_totals_say_at_least, ":atLeast(v,part)});", ":atLeast(v,false)});"),
    (check_player_partial_totals_say_at_least, '(partial?"at least ":"")+plural(games,"game","games")',
     'plural(games,"game","games")'),
    (check_player_partial_totals_say_at_least,
     'if(part)add(viewEl,el("p",{class:"small warnline",', 'if(false)add(viewEl,el("p",{class:"small warnline",'),
    (check_player_partial_totals_say_at_least, 'if(partial)add(box,el("div",', 'if(false)add(box,el("div",'),
    (check_overview_capped_plugins_say_at_least, "ov.plugins_capped===true?", "false?"),
    # 34
    (check_player_flags_total, "tile(fmtInt(fcut?ftot:flags.length),", "tile(fmtInt(flags.length),"),
    (check_player_flags_total, 'said?tile((fcut?"at least ":"")+fmtInt(fa.length),', "said?tile(fmtInt(fa.length),"),
    (check_player_flags_total, "const fline=fcut?", "const fline=false?"),
    (check_game_flags_total, "if(gft!==null&&gft>flags.length)add(viewEl,", "if(false)add(viewEl,"),
    # 35
    (check_player_lists_cut_by_the_page_limit, "if(!mine.length)box.appendChild(cut?",
     "if(!mine.length)box.appendChild(false?"),
    (check_player_lists_cut_by_the_total, "if(!other.length)box.appendChild(cut?",
     "if(!other.length)box.appendChild(false?"),
    (check_player_lists_cut_by_the_page_limit, "if(!nobody.length)box.appendChild(cut?",
     "if(!nobody.length)box.appendChild(false?"),
    (check_player_lists_cut_by_the_page_limit, "cut=res.next!==null||(total", "cut=(total"),
    (check_player_lists_cut_by_the_total, "||(total!==null&&total>n);", ";"),
    (check_player_lists_cut_by_the_total, '(cut?emptyBox(readNote("No finding of "',
     '(false?emptyBox(readNote("No finding of "'),
    (check_game_column_cut, 'text:gcut?readNote("None among the newest "', 'text:false?readNote("None among the newest "'),
    (check_game_column_cut, 'least=gcut?"at least ":""', 'least=""'),
    (check_game_column_cut, 'text:gcut?"none among the newest "+fmtInt(shown):(shared.length?"none names them":"no findings")',
     'text:"no findings"'),
    (check_player_flags_none_when_cut, 'text:fcut?readNote("None among the newest "+plural(flags.length',
     'text:false?readNote("None among the newest "+plural(flags.length'),
    (check_ranking_empty_when_capped, 'r.scan_capped===true?emptyBox("No player is named',
     'false?emptyBox("No player is named'),
]


def test_r2_33_34_35_mutants_go_red():
    _check_mutants(MUTANTS_CUT)

# ==== end of findings 33, 34, 35 ====
