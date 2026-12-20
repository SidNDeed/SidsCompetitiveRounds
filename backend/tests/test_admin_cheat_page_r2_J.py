"""ORDER-R2 lane J: the page's script, shell, session, cheat list and findings list (admin_cheat_page_html.py).

Each check_<finding> takes the page document, so a mutant can hand it a changed copy; each test_ runs it on the
served page. The script runs in the node harness of test_admin_cheat_page_html, widened here: the address's
protocol, a sessionStorage filled before the script runs, answers that change from one call to the next
(a route whose fourth item is "seq"), clicks on buttons or check boxes after the page settles, the headers of
every request, and what sessionStorage holds at the end. Made-up players and ids only.
"""
import json
import os
import subprocess
import tempfile

import pytest

import admin_cheat_page_html as page
import test_admin_cheat_page_html as th


def _sub(s, old, new):
    assert s.count(old) == 1, ("harness anchor found %d times" % s.count(old), old[:80])
    return s.replace(old, new)


_HARNESS_J = th._HARNESS_JS
_HARNESS_J = _sub(_HARNESS_J, "const errors=[],calls=[];", "const errors=[],calls=[],hdrs=[],SEQN={};")
_HARNESS_J = _sub(_HARNESS_J, "const store={};", "const store=Object.assign({},inp.store||{});")
_HARNESS_J = _sub(_HARNESS_J, "calls.push(String(url));",
                  "calls.push(String(url));hdrs.push(Object.assign({},(opts&&opts.headers)||{}));")
_HARNESS_J = _sub(_HARNESS_J, "const st=r[1],bd=JSON.stringify(r[2]);",
                  "let st=r[1],b0=r[2];if(r[3]===\"seq\"){const n=SEQN[r[0]]=(SEQN[r[0]]||0)+1;"
                  "const e=r[2][Math.min(n,r[2].length)-1];st=e[0];b0=e[1];}const bd=JSON.stringify(b0);")
_HARNESS_J = _sub(_HARNESS_J, "errors:errors,title:", "errors:errors,store:store,hdrs:hdrs,title:")
_HARNESS_J = _sub(_HARNESS_J, """  for(let i=0;i<40;i++)await new Promise(function(r){setTimeout(r,20);});
  process.stdout.write(JSON.stringify(report()));""", """  async function settle(){for(let i=0;i<40;i++)await new Promise(function(r){setTimeout(r,20);});}
  await settle();
  const first=report(),firstView=first.view,steps=[];
  for(const want of (inp.clicks||[])){
    let hit=null;
    if(want.indexOf("toggle:")===0){const lab=want.slice(7);
      walk(body,function(n){if(!hit&&n.tagName==="LABEL"&&n.textContent===lab)hit=n.children.filter(function(c){return c.tagName==="INPUT";})[0]||null;});
      if(hit){hit.checked=!hit.checked;(hit.listeners.change||[]).forEach(function(f){f({preventDefault:function(){}});});}}
    else{walk(body,function(n){if(!hit&&n.tagName==="BUTTON"&&n.textContent===want)hit=n;});
      if(hit)(hit.listeners.click||[]).forEach(function(f){f({preventDefault:function(){}});});}
    if(!hit){errors.push("no control: "+want);break;}
    await settle();
    steps.push(report().view);
  }
  const out=report();out.firstView=firstView;out.steps=steps;
  process.stdout.write(JSON.stringify(out));""")


def _run(html, frag, routes, protocol="https:", store=None, clicks=None):
    """Run the document's script in node; routes as th._run_page takes them, plus (path, None, [[status, body],
    ...], "seq"): each call to that route takes the next answer, the last one repeats."""
    if not th._NODE:
        pytest.skip("node is not installed on this machine: the page's script cannot run here")
    with tempfile.TemporaryDirectory() as d:
        hj = os.path.join(d, "harness.js")
        ij = os.path.join(d, "in.json")
        with open(hj, "w", encoding="utf-8") as fh:
            fh.write(_HARNESS_J)
        with open(ij, "w", encoding="utf-8") as fh:
            json.dump({"frag": frag, "routes": [list(r) for r in routes], "scripts": th._scripts(html),
                       "protocol": protocol, "store": store or {}, "clicks": clicks or []}, fh)
        r = subprocess.run([th._NODE, hj, ij], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout)
    assert out["errors"] == [], out["errors"]
    return out


SS_KEY = "scr_cheat_page_token"


# ── 14: the token leaves the browser only over https ─────────────────────────
def check_14_no_request_and_no_token_off_https(html):
    for proto in ("http:", "file:"):
        # A link with the token in its fragment, opened at an address that is not https.
        out = _run(html, "#t=tok&tab=findings", th._base_routes(), protocol=proto)
        assert out["calls"] == [], (proto, out["calls"])
        assert th.HTTPS_SENTENCE in out["view"], (proto, out["view"])
        assert SS_KEY not in out["store"], (proto, out["store"])
        # A token kept in this tab from before: removed, and still nothing is sent.
        out = _run(html, "#player=pone", th._base_routes(), protocol=proto, store={SS_KEY: "tok"})
        assert out["calls"] == [], (proto, out["calls"])
        assert th.HTTPS_SENTENCE in out["view"], (proto, out["view"])
        assert SS_KEY not in out["store"], (proto, out["store"])
    # Control: over https the same link reads, every request carries the token, the sentence is not shown.
    out = _run(html, "#t=tok&tab=findings", th._base_routes(), protocol="https:")
    assert out["calls"], out
    assert all(h.get(page.TOKEN_HEADER) == "tok" for h in out["hdrs"]), out["hdrs"]
    assert th.HTTPS_SENTENCE not in out["view"], out["view"]
    assert out["store"].get(SS_KEY) == "tok", out["store"]


def check_14_the_demo_copy_still_renders_from_a_file(html_demo):
    out = _run(html_demo, "#demo&tab=overview", [], protocol="file:")
    assert out["calls"] == [], out["calls"]
    assert "JUDGING ON" in out["strip"], out["strip"]
    assert th.HTTPS_SENTENCE not in out["view"], out["view"]


def test_r2_14_no_request_and_no_token_off_https():
    check_14_no_request_and_no_token_off_https(page.CHEAT_PAGE_HTML)


def test_r2_14_the_demo_copy_still_renders_from_a_file():
    check_14_the_demo_copy_still_renders_from_a_file(page.demo_page_html())


# ── 39: an ended session during any request clears the evidence ─────────────
def _older_routes(second):
    first = th._findings_answer([th._finding(9, rule="rx1")], next_before=5, limit=50)
    whole = th._findings_answer([th._finding(9, rule="rx1")])  # the grouped view (pages of 200) before the toggle
    return [("/overview", 200, th._overview()), ("/cheats", 200, th._cheats([th._check("rx1", 1, 100)])),
            ("/findings?limit=200", 200, whole), ("/findings?before=5", second[0], second[1]),
            ("/findings", 200, first)]


def check_39_an_ended_session_clears_the_evidence(html):
    # "Load older findings" answered 401: the rows go, the session-ended view stands alone.
    out = _run(html, "#t=tok&tab=findings", _older_routes((401, {"detail": "x"})),
               clicks=["toggle:Group by check", "Load older findings"])
    assert "Label rx1" in out["steps"][0], out["steps"][0]  # the first page stood before the click
    v = out["view"]
    assert "Your page session has ended." in v, v
    assert "Label rx1" not in v and "Load older findings" not in v and "Window" not in v, v
    assert "NO SESSION" in out["strip"], out["strip"]
    # The player view: its tiles and flags are on screen when its findings read answers 401.
    routes = [("/overview", 200, th._overview()), ("/cheats", 200, th._cheats([])),
              ("/player", 200, th._player_answer()), ("/findings", 401, {"detail": "x"})]
    out = _run(html, "#t=tok&player=pone", routes)
    v = out["view"]
    assert "Your page session has ended." in v, v
    assert out["tiles"] == [] and "ranked 1v1 games played" not in v and "Player One" not in v, v
    # Control: any other failure of "Load older findings" keeps the rows and says what failed, with a retry.
    out = _run(html, "#t=tok&tab=findings", _older_routes((500, {"detail": "x"})),
               clicks=["toggle:Group by check", "Load older findings"])
    v = out["view"]
    assert "Label rx1" in v and "Could not load older findings" in v, v
    assert "Your page session has ended." not in v, v


def test_r2_39_an_ended_session_clears_the_evidence():
    check_39_an_ended_session_clears_the_evidence(page.CHEAT_PAGE_HTML)


# ── 36: a list holds findings of ONE rule set ───────────────────────────────
_RULES_CHANGED = "The rule set changed while this list was loading, so the list was loaded again from the start."


def _page_of(items, rev, state="loaded", nxt=None, limit=200):
    return th._findings_answer(items, rules_rev=rev, rules_state=state, next_before=nxt, limit=limit)


def check_36_a_later_page_of_another_rule_set_restarts_the_list(html):
    fa = th._finding(11, rule="ra", rev="revA")
    fb = th._finding(7, rule="rb", rev="revB", match="m2")
    fc = th._finding(12, rule="rc", rev="revB", match="m3")
    # Grouped (pages of 200): page 1 of revA, page 2 of revB; the new start reads revB from the newest.
    seq = [[200, _page_of([fa], "revA", nxt=11)], [200, _page_of([fb], "revB")], [200, _page_of([fc, fb], "revB")]]
    routes = [("/overview", 200, th._overview()), ("/cheats", 200, th._cheats([])), ("/findings", None, seq, "seq")]
    out = _run(html, "#t=tok&tab=findings", routes)
    v = out["view"]
    fcalls = [c for c in out["calls"] if "/findings" in c]
    assert len(fcalls) == 3 and "before=" not in fcalls[2], fcalls
    assert "Label ra" not in v, v
    assert "Label rb" in v and "Label rc" in v and v.count(_RULES_CHANGED) == 1, v
    assert "2 findings from 2 checks" in v, v
    # The same rule set id with another state is another rule set too.
    seq2 = [[200, _page_of([fa], "revA", nxt=11)], [200, _page_of([fb], "revA", state="refused")],
            [200, _page_of([fc], "revA")]]
    out = _run(html, "#t=tok&tab=findings", routes[:2] + [("/findings", None, seq2, "seq")])
    assert "Label ra" not in out["view"] and _RULES_CHANGED in out["view"], out["view"]
    # A rule set that keeps changing: at most two new starts, then the list shows no finding and says why
    # (RL-JUDGED C6).
    flip = [[200, _page_of([fa], "revA", nxt=11)], [200, _page_of([fb], "revB", nxt=7)]] * 4
    out = _run(html, "#t=tok&tab=findings", routes[:2] + [("/findings", None, flip, "seq")])
    v = out["view"]
    assert len([c for c in out["calls"] if "/findings" in c]) == 6, out["calls"]
    assert "Label rb" not in v and "Label ra" not in v and "the rule set kept changing" in v and "Retry" in v, v
    # The player view's lists come from the same loader.
    seqp = [[200, _page_of([fa], "revA", nxt=11)], [200, _page_of([fb], "revB")], [200, _page_of([fc], "revB")]]
    routes_p = [("/overview", 200, th._overview()), ("/cheats", 200, th._cheats([])),
                ("/player", 200, th._player_answer()), ("/findings", None, seqp, "seq")]
    out = _run(html, "#t=tok&player=pone", routes_p)
    assert "Label ra" not in out["view"] and _RULES_CHANGED in out["view"], out["view"]
    # The flat list: "Load older findings" brings a page of another rule set: the list starts again.
    seqf = [[200, _page_of([fa], "revA")]] + [[200, _page_of([fa], "revA", nxt=11, limit=50)],
                                              [200, _page_of([fb], "revB", limit=50)],
                                              [200, _page_of([fc], "revB", limit=50)]]
    out = _run(html, "#t=tok&tab=findings", routes[:2] + [("/findings", None, seqf, "seq")],
               clicks=["toggle:Group by check", "Load older findings"])
    v = out["view"]
    assert "Label ra" in out["steps"][0], out["steps"][0]
    assert "Label ra" not in v and "Label rc" in v and v.count(_RULES_CHANGED) == 1, v
    # Control: pages of one rule set are appended, and no sentence.
    seqk = [[200, _page_of([fa], "revA")], [200, _page_of([fa], "revA", nxt=11, limit=50)],
            [200, _page_of([th._finding(5, rule="rd", rev="revA")], "revA", limit=50)]]
    out = _run(html, "#t=tok&tab=findings", routes[:2] + [("/findings", None, seqk, "seq")],
               clicks=["toggle:Group by check", "Load older findings"])
    v = out["view"]
    assert "Label ra" in v and "Label rd" in v and _RULES_CHANGED not in v, v


def test_r2_36_a_later_page_of_another_rule_set_restarts_the_list():
    check_36_a_later_page_of_another_rule_set_restarts_the_list(page.CHEAT_PAGE_HTML)


# ── 46: the Cheat list view writes nothing into the per-window cache ─────────
def check_46_reopening_reads_fresh_numbers(html):
    first = th._cheats([th._check("rx1", 5, 100)])
    second = th._cheats([th._check("rx1", 7, 300)])
    routes = [("/overview", 200, th._overview()), ("/cheats", None, [[200, first], [200, second]], "seq"),
              ("/findings", 200, th._findings_answer([th._finding(1, rule="rx1")]))]
    # The Cheat list, then Findings for the same window: the findings' rate is from a fresh read, not the list's.
    out = _run(html, "#t=tok&tab=cheats", routes, clicks=["Findings"])
    assert "Seen in 5 of 100 judged games" in out["firstView"], out["firstView"]
    assert "Seen in 7 of 300 judged games" in out["view"], out["view"]
    assert "of 100 judged" not in out["view"], out["view"]
    assert sum(1 for c in out["calls"] if "/cheats" in c) == 2, out["calls"]
    # Control: the findings view keeps its own window's list while no newer list was seen (a filter change draws
    # the view again with no second read). After the Cheat list it reads again (RL-JUDGED C11).
    out = _run(html, "#t=tok&tab=findings", routes, clicks=["toggle:Group by check"])
    assert sum(1 for c in out["calls"] if "/cheats" in c) == 1, out["calls"]


def test_r2_46_reopening_reads_fresh_numbers():
    check_46_reopening_reads_fresh_numbers(page.CHEAT_PAGE_HTML)


# ── 30: the cheat list's summary is the loaded rule set's count ──────────────
def _lines_with(v, text):
    return [ln for ln in v.split("\n") if text in ln]


def check_30_the_summary_counts_games_judged_under_the_loaded_rule_set(html):
    # The only combat game was judged under a retired rule set: 1 of every rule set, 0 of the loaded one.
    c = th._cheats([th._check("rx1", 0, 0)])
    c.update(games_judged={"combat": 1}, games_judged_this_rule_set={"combat": 0})
    out = _run(html, "#t=tok&tab=cheats", [("/overview", 200, th._overview()), ("/cheats", 200, c)])
    v = out["view"]
    loaded = _lines_with(v, "under the loaded rule set, of the games that ended in the last 30 days")
    assert loaded == ["Games judged under the loaded rule set, of the games that ended in the last 30 days: "
                      "Combat evidence 0."], v
    # The count of every rule set stands only in its own words.
    for ln in _lines_with(v, "Combat evidence 1"):
        assert "any rule set, retired ones included" in ln, ln
    assert _lines_with(v, "Combat evidence 1"), v
    assert "No data yet: no game that ended in the last 30 days was judged under the loaded rule set." in v, v
    # Control: the two counts equal: one line, no second count, no "no data" box.
    c2 = th._cheats([th._check("rx1", 1, 100)])
    c2.update(games_judged={"combat": 100}, games_judged_this_rule_set={"combat": 100})
    out = _run(html, "#t=tok&tab=cheats", [("/overview", 200, th._overview()), ("/cheats", 200, c2)])
    v = out["view"]
    assert _lines_with(v, "Combat evidence 100") == [
        "Games judged under the loaded rule set, of the games that ended in the last 30 days: Combat evidence 100."], v
    assert "any rule set" not in v and "No data yet" not in v, v
    # An answer without the loaded rule set's count: its one count is said as every rule set's.
    c3 = th._cheats([th._check("rx1", 1, 100)])
    out = _run(html, "#t=tok&tab=cheats", [("/overview", 200, th._overview()), ("/cheats", 200, c3)])
    v = out["view"]
    assert "under the loaded rule set" not in v, v
    assert _lines_with(v, "Combat evidence 100") and all(
        "any rule set" in ln for ln in _lines_with(v, "Combat evidence 100")), v


def test_r2_30_the_summary_counts_games_judged_under_the_loaded_rule_set():
    check_30_the_summary_counts_games_judged_under_the_loaded_rule_set(page.CHEAT_PAGE_HTML)



# ── 31: the group Other shows what the answer holds ─────────────────────────
def check_31_other_shows_findings_of_a_check_the_rule_set_does_not_contain(html):
    c = th._cheats([th._check("rx1", 0, 100)])
    # The server's shape for a check id the rule set does not contain: the finding counts, on no game (it is in
    # no check's base), so games_fired is 0 (RL-JUDGED C27: with 1 here the findings count was never tested).
    c["cheats"].append({"key": "other", "name": "Other checks", "order": 99, "words": None, "games_fired": 0,
                        "findings": 1, "checks": []})
    c["cheats"].append({"key": "card_draw", "name": "Card draw RNG", "order": 2, "words": None, "games_fired": 0,
                        "findings": 0, "checks": []})
    out = _run(html, "#t=tok&tab=cheats", [("/overview", 200, th._overview()), ("/cheats", 200, c)])
    v = out["view"]
    other = v[v.index("Other checks"):]
    assert "1 finding of a check this rule set does not contain" in other, other
    assert "1 finding (no counted game)" in other, other
    assert "no check yet" not in other and "nothing about it can show up" not in other, other
    # Control: a cheat with no check and nothing fired still says so.
    card = v[v.index("Card draw RNG"):v.index("Aimbot")]
    assert "no check yet" in card and "No check looks for this yet" in card, card


def test_r2_31_other_shows_findings_of_a_check_the_rule_set_does_not_contain():
    check_31_other_shows_findings_of_a_check_the_rule_set_does_not_contain(page.CHEAT_PAGE_HTML)


# ── 32: a game counts once in a player's grouped summary ────────────────────
def _source_finding(fid, rule, match, source="pone"):
    f = th._finding(fid, rule=rule, match=match, state="source")
    for p in f["players"]:
        p["marked"], p["role"] = None, ("source" if p["steam_id"] == source else None)
    return f


def _players_line(v, rule):
    """The players line of the group of one check (the line after its "N findings in M games" line)."""
    block = v[v.index("Label " + rule):]
    i = block.index("Players: ")
    return block[i:block.index("\n", i) if "\n" in block[i:] else len(block)]


def check_32_a_game_counts_once_per_player(html):
    items = [
        # one game: a finding naming Player One and one naming nobody -> about them, once
        th._finding(1, rule="r1", match="m1", marked="pone"), th._finding(2, rule="r1", match="m1", state="unknown"),
        # one game: Player One saw it (names Player Two), and one naming nobody -> nobody named, once
        th._finding(3, rule="r2", match="m2", marked="ptwo", witness="pone"),
        th._finding(4, rule="r2", match="m2", state="unknown"),
        # one game: raised from Player One's record, and one naming nobody -> from their record, once
        _source_finding(5, "r3", "m3"), th._finding(6, rule="r3", match="m3", state="unknown"),
        # control: two games, one of each class -> both counts stand
        th._finding(7, rule="r4", match="m4", marked="pone"), th._finding(8, rule="r4", match="m5", state="unknown"),
    ]
    out = _run(html, "#t=tok&tab=findings", [("/overview", 200, th._overview()), ("/cheats", 200, th._cheats([])),
                                             ("/findings", 200, th._findings_answer(items))])
    v = out["view"]
    want = {"r1": ("Player One: about them in 1 game", "Player Two: nobody named in 1 game"),
            "r2": ("Player Two: about them in 1 game", "Player One: nobody named in 1 game"),
            "r3": ("Player One: from their record in 1 game", "Player Two: nobody named in 1 game"),
            "r4": ("Player One: about them in 1 game, nobody named in 1 game", "Player Two: nobody named in 1 game")}
    for rule, (a, b) in want.items():
        line = _players_line(v, rule)
        assert line == "Players: " + a + b, (rule, line)


def test_r2_32_a_game_counts_once_per_player():
    check_32_a_game_counts_once_per_player(page.CHEAT_PAGE_HTML)



# ── 47: the all-time line promises no range ─────────────────────────────────
_ALL_LINE_47 = ("40 findings in all; 30 on games that ended in the last 30 days. The rest are on games this range "
                "does not count, such as older games, games made invalid and games no longer stored. A time range "
                "counts only ranked games that ended in it and are still valid and stored.")


def check_47_the_all_time_line_promises_no_range(html):
    ov = th._overview(findings_all_time=40, findings_in_window=30)
    out = _run(html, "#t=tok", [("/overview", 200, ov)])
    assert out["view"].count(_ALL_LINE_47) == 1, out["view"]
    assert "longer range" not in out["view"], out["view"]


def test_r2_47_the_all_time_line_promises_no_range():
    check_47_the_all_time_line_promises_no_range(page.CHEAT_PAGE_HTML)
