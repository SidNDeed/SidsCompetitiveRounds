"""Lane XJ (after the Codex round on lanes A, H and J): the page script's shell, session, cheat list and findings
list (admin_cheat_page_html.py).

Each check_<item> takes the page document, so a mutant can hand it a changed copy; each test_ runs it on the
served page. The script runs in lane J's node harness (test_admin_cheat_page_r2_J), widened here: a browser
that refuses history.replaceState (rs_throw), and a route that answers late (a route whose fourth item is
"slow", fifth the delay in ms; or a "seq" answer [status, body, delay in ms or "click:N"]). Made-up players and ids only.
"""
import json
import os
import subprocess
import tempfile

import pytest

import admin_cheat_page_html as page
import test_admin_cheat_page_html as th
import test_admin_cheat_page_r2_J as tj

_sub = tj._sub

_HARNESS_XJ = tj._HARNESS_J
_HARNESS_XJ = _sub(_HARNESS_XJ, "const history={replaceState:function(a,b,u){setUrl(u);},",
                   "const history={replaceState:function(a,b,u){if(inp.rsThrow)throw new Error(\"replaceState refused\");"
                   "setUrl(u);},")
_HARNESS_XJ = _sub(_HARNESS_XJ, "let st=r[1],b0=r[2];", "let st=r[1],b0=r[2],DLY=(r[3]===\"slow\"?r[4]:0);")
_HARNESS_XJ = _sub(_HARNESS_XJ, "st=e[0];b0=e[1];}", "st=e[0];b0=e[1];DLY=e[2]||0;}")
_HARNESS_XJ = _sub(_HARNESS_XJ,
                   "return Promise.resolve({ok:st>=200&&st<300,status:st,json:function(){return Promise.resolve(JSON.parse(bd));}});",
                   "const ans={ok:st>=200&&st<300,status:st,json:function(){return Promise.resolve(JSON.parse(bd));}};"
                   "if(typeof DLY===\"string\"){const cn=Number(DLY.slice(6));return new Promise(function(z){"
                   "(function w(){if(CLICKN>=cn)setTimeout(function(){z(ans);},30);else setTimeout(w,5);})();});}"
                   "if(DLY)return new Promise(function(z){setTimeout(function(){z(ans);},DLY);});"
                   "return Promise.resolve(ans);")
# A "seq" answer whose delay is "click:N" answers only after the Nth click has been dispatched (and the
# synchronous work it started has run), so the order of two answers does not hang on the machine's timers.
_HARNESS_XJ = _sub(_HARNESS_XJ, "const errors=[],calls=[],hdrs=[],SEQN={};",
                   "const errors=[],calls=[],hdrs=[],SEQN={};let CLICKN=0;")
_HARNESS_XJ = _sub(_HARNESS_XJ, "    await settle();\n    steps.push(report().view);",
                   "    CLICKN++;await settle();\n    steps.push(report().view);")

SS_KEY = tj.SS_KEY


def _run(html, frag, routes, protocol="https:", store=None, clicks=None, rs_throw=False):
    if not th._NODE:
        pytest.skip("node is not installed on this machine: the page's script cannot run here")
    with tempfile.TemporaryDirectory() as d:
        hj = os.path.join(d, "harness.js")
        ij = os.path.join(d, "in.json")
        with open(hj, "w", encoding="utf-8") as fh:
            fh.write(_HARNESS_XJ)
        with open(ij, "w", encoding="utf-8") as fh:
            json.dump({"frag": frag, "routes": [list(r) for r in routes], "scripts": th._scripts(html),
                       "protocol": protocol, "store": store or {}, "clicks": clicks or [], "rsThrow": rs_throw}, fh)
        r = subprocess.run([th._NODE, hj, ij], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout)
    assert out["errors"] == [], out["errors"]
    return out


# ── C20: a refused history.replaceState cannot leave a token behind ─────────
def check_c20_a_refused_replacestate_leaves_no_token(html):
    for proto in ("http:", "file:"):
        # A link with the token in its fragment, a token stored from before, and a browser that refuses
        # replaceState: nothing is sent, nothing is kept, the https sentence stands.
        out = _run(html, "#t=tok&tab=findings", th._base_routes(), protocol=proto, store={SS_KEY: "old"},
                   rs_throw=True)
        assert out["calls"] == [], (proto, out["calls"])
        assert SS_KEY not in out["store"], (proto, out["store"])
        assert th.HTTPS_SENTENCE in out["view"], (proto, out["view"])
    # Control: over https the same refusal does not stop the page: it reads with the fragment's token.
    out = _run(html, "#t=tok&tab=findings", th._base_routes(), protocol="https:", rs_throw=True)
    assert out["calls"], out
    assert all(h.get(page.TOKEN_HEADER) == "tok" for h in out["hdrs"]), out["hdrs"]
    assert out["store"].get(SS_KEY) == "tok", out["store"]
    assert "Findings, grouped by check" in out["view"], out["view"]


def test_xj_c20_a_refused_replacestate_leaves_no_token():
    check_c20_a_refused_replacestate_leaves_no_token(page.CHEAT_PAGE_HTML)


# ── C22: after an ended session no late answer draws the strip ──────────────
def check_c22_no_late_answer_draws_after_the_session_ended(html):
    ended = "Your page session has ended."
    # The strip's overview answers late with 200; the Cheat list's read answered 401 first.
    routes = [("/overview", 200, th._overview(), "slow", 200), ("/cheats", 401, {"detail": "x"})]
    out = _run(html, "#t=tok&tab=cheats", routes)
    assert "NO SESSION" in out["strip"] and "JUDGING" not in out["strip"], out["strip"]
    assert ended in out["view"], out["view"]
    # The same with a late failure (500): the strip does not turn into "JUDGING UNKNOWN" with an error.
    routes = [("/overview", 500, {"detail": "x"}, "slow", 200), ("/cheats", 401, {"detail": "x"})]
    out = _run(html, "#t=tok&tab=cheats", routes)
    assert "NO SESSION" in out["strip"] and "JUDGING" not in out["strip"], out["strip"]
    assert ended in out["view"], out["view"]
    # Control: a live session's late overview draws the strip.
    routes = [("/overview", 200, th._overview(), "slow", 200), ("/cheats", 200, th._cheats([]))]
    out = _run(html, "#t=tok&tab=cheats", routes)
    assert "JUDGING ON" in out["strip"], out["strip"]
    assert ended not in out["view"], out["view"]


def test_xj_c22_no_late_answer_draws_after_the_session_ended():
    check_c22_no_late_answer_draws_after_the_session_ended(page.CHEAT_PAGE_HTML)


# ── C18: a shown value of any JSON shape is drawn without throwing ──────────
_ODD = {"toString": None}


def check_c18_any_json_shape_is_drawn(html):
    def run_with(f):
        return _run(html, "#t=tok&tab=findings", [("/overview", 200, th._overview()), ("/cheats", 200, th._cheats([])),
                                                  ("/findings", 200, th._findings_answer([f]))])
    # The value: an object whose toString is null (the server serializes it as it is stored).
    out = run_with(th._finding(1, rule="ra", numbers=[{"name": "v", "label": "Odd value", "value": _ODD,
                                                         "unit": None}]))
    assert "Label ra" in out["view"] and 'Odd value {"toString":null}' in out["view"], out["view"]
    # The unit of a number in the same shape.
    out = run_with(th._finding(2, rule="rb", numbers=[{"name": "w", "label": "Odd unit", "value": 3, "unit": _ODD}]))
    assert "Label rb" in out["view"] and 'Odd unit 3 {"toString":null}' in out["view"], out["view"]
    # The label and the name, and a compared pair whose name is in that shape.
    out = run_with(th._finding(3, rule="rc", numbers=[{"name": "x", "label": "Mine", "value": 5, "unit": None,
                                                        "compare_to": _ODD},
                                                       {"name": _ODD, "label": _ODD, "value": 4, "unit": None}]))
    assert "Label rc" in out["view"] and 'Mine 5 against {"toString":null} 4' in out["view"], out["view"]
    # A context note whose text is in that shape.
    out = run_with(th._finding(4, rule="rd", notes=[{"text": _ODD}]))
    assert "Label rd" in out["view"] and '{"toString":null}' in out["view"], out["view"]
    # Control: plain values keep their words.
    out = run_with(th._finding(5, rule="re", numbers=[{"name": "y", "label": "Hit rate", "value": 54, "unit": "percent"},
                                                       {"name": "z", "label": "Blocked", "value": True, "unit": None}]))
    assert "Hit rate 54 percent, Blocked yes" in out["view"], out["view"]


def test_xj_c18_any_json_shape_is_drawn():
    check_c18_any_json_shape_is_drawn(page.CHEAT_PAGE_HTML)


# ── C4 (and C27): a group's findings of a check the rule set does not contain ─
def _group(key, name, order, gf, nf, checks):
    return {"key": key, "name": name, "order": order, "words": None, "games_fired": gf, "findings": nf,
            "checks": checks}


def _cheats_with(*groups):
    c = th._cheats([th._check("rx1", 1, 100)])  # Aimbot: one check, fired on 1 game, 1 finding
    c["cheats"].extend(groups)
    return c


def _section(v, name, end=None):
    a = v.index(name)
    return v[a:v.index(end, a)] if end else v[a:]


def _cheat_list(html, c):
    return _run(html, "#t=tok&tab=cheats", [("/overview", 200, th._overview()), ("/cheats", 200, c)])["view"]


def check_c4_findings_of_an_unknown_check_are_shown(html):
    # Other lists one quiet loaded check, and holds one finding of a check the rule set does not contain. The
    # server gives that finding no game (it is in no check's base): games_fired 0, findings 1.
    other = _section(_cheat_list(html, _cheats_with(_group("other", "Other checks", 99, 0, 1,
                                                           [th._check("rq", 0, 100)]))), "Other checks")
    assert "nothing fired" not in other, other
    assert "1 check, 1 finding (no counted game)" in other, other
    assert "1 finding of a check this rule set does not contain." in other, other
    assert "Also checked; nothing found" in other, other
    # Other with no check at all, in the same server shape (no game, two findings).
    other = _section(_cheat_list(html, _cheats_with(_group("other", "Other checks", 99, 0, 2, []))), "Other checks")
    assert "2 findings (no counted game)" in other, other
    assert "2 findings of a check this rule set does not contain." in other, other
    assert "no check yet" not in other and "nothing about it can show up" not in other, other
    # Controls: a quiet group with no finding says nothing fired; a group whose findings are its own checks' has
    # no such line; a group with no check and nothing fired keeps its words.
    v = _cheat_list(html, _cheats_with(_group("card_draw", "Card draw RNG", 2, 0, 0, [th._check("rq", 0, 100)]),
                                       _group("other", "Other checks", 99, 0, 0, [])))
    card = _section(v, "Card draw RNG", "Aimbot")
    assert "1 check, nothing fired" in card and "does not contain" not in card, card
    aim = _section(v, "Aimbot", "Other checks")
    assert "1 check, fired on 1 game (1 finding)" in aim and "does not contain" not in aim, aim
    other = _section(v, "Other checks")
    assert "no check yet" in other and "does not contain" not in other, other


def test_xj_c4_findings_of_an_unknown_check_are_shown():
    check_c4_findings_of_an_unknown_check_are_shown(page.CHEAT_PAGE_HTML)


# ── C10: a game judged by a sitting check is a judged game ──────────────────
_NO_DATA = "No data yet: no game that ended in the last 30 days was judged under the loaded rule set."
_SIT_LINE = ("Games whose sitting was judged under the loaded rule set (the base of the sitting checks), of the "
             "games that ended in the last 30 days: ")


def _sit_check(rule, fired, base):
    return th._check(rule, fired, base, scope="sitting", lane=None)


def _judged(checks, rev_combat, sit, gf=0, nf=0):
    c = th._cheats(checks)
    c["cheats"][0].update(games_fired=gf, findings=nf)
    c.update(games_judged={"combat": 1}, games_judged_this_rule_set={"combat": rev_combat})
    if sit is not None:
        c["games_judged_sitting"] = sit
    return c


def check_c10_a_sitting_judged_game_is_a_judged_game(html):
    # The one game was judged by a current sitting check; its evidence-lane progress is of a retired rule set.
    v = _cheat_list(html, _judged([th._check("rx1", 0, 0), _sit_check("rs", 1, 1)], 0, 1, gf=1, nf=1))
    assert _NO_DATA not in v, v
    assert "Seen in 1 of 1 judged games" in v, v
    assert (_SIT_LINE + "1.") in v, v
    # An answer without the sitting count: the sitting check's own base still says a game was judged.
    v = _cheat_list(html, _judged([th._check("rx1", 0, 0), _sit_check("rs", 1, 1)], 0, None, gf=1, nf=1))
    assert _NO_DATA not in v and _SIT_LINE not in v, v
    # The sitting count alone (no sitting check listed) says a game was judged.
    v = _cheat_list(html, _judged([th._check("rx1", 0, 0)], 0, 1))
    assert _NO_DATA not in v and (_SIT_LINE + "1.") in v, v
    # Control: every base zero: the box stands.
    v = _cheat_list(html, _judged([th._check("rx1", 0, 0), _sit_check("rs", 0, 0)], 0, 0))
    assert _NO_DATA in v and (_SIT_LINE + "0.") in v, v


def test_xj_c10_a_sitting_judged_game_is_a_judged_game():
    check_c10_a_sitting_judged_game_is_a_judged_game(page.CHEAT_PAGE_HTML)


# ── C11: no view shows an older cheat list than one already seen ────────────
def check_c11_no_view_shows_an_older_cheat_list_than_one_seen(html):
    a = th._cheats([th._check("rx1", 5, 100)])
    b = th._cheats([th._check("rx1", 7, 300)])
    f = th._findings_answer([th._finding(1, rule="rx1")])
    # Findings, Cheat list, Findings: the second visit to Findings shows the Cheat list's newer numbers.
    routes = [("/overview", 200, th._overview()), ("/cheats", None, [[200, a], [200, b]], "seq"), ("/findings", 200, f)]
    out = _run(html, "#t=tok&tab=findings", routes, clicks=["Cheat list", "Findings"])
    assert "Seen in 5 of 100 judged games" in out["firstView"], out["firstView"]
    assert "Seen in 7 of 300 judged games" in out["steps"][0], out["steps"][0]
    assert "Seen in 7 of 300 judged games" in out["view"] and "of 100 judged" not in out["view"], out["view"]
    # The first Findings' read is still out when the Cheat list's newer answer arrives: it is not kept.
    routes = [("/overview", 200, th._overview()), ("/cheats", None, [[200, a, "click:1"], [200, b]], "seq"),
              ("/findings", 200, f)]
    out = _run(html, "#t=tok&tab=findings", routes, clicks=["Cheat list", "Findings"])
    assert "Seen in" not in out["firstView"], out["firstView"]  # the first read was still out at the click
    assert "Seen in 7 of 300 judged games" in out["steps"][0], out["steps"][0]
    assert "Seen in 7 of 300 judged games" in out["view"] and "of 100 judged" not in out["view"], out["view"]


def test_xj_c11_no_view_shows_an_older_cheat_list_than_one_seen():
    check_c11_no_view_shows_an_older_cheat_list_than_one_seen(page.CHEAT_PAGE_HTML)


# ── C6: a rule set that keeps changing: no list mixes or keeps a left rule set ─
_UNSETTLED = "the rule set kept changing while the list was loading, so no findings are shown."


def check_c6_a_rule_set_that_keeps_changing_shows_no_findings(html):
    fa = th._finding(11, rule="ra", rev="revA")
    fb = th._finding(7, rule="rb", rev="revB", match="m2")
    pa = tj._page_of([fa], "revA", nxt=11)
    # The third mismatch is a refused rule set (the reviewer's case).
    seq = [[200, pa], [200, tj._page_of([fb], "revB")], [200, pa], [200, tj._page_of([fb], "revB")],
           [200, pa], [200, tj._page_of([], "revA", state="refused")]]
    base = [("/overview", 200, th._overview()), ("/cheats", 200, th._cheats([]))]
    out = _run(html, "#t=tok&tab=findings", base + [("/findings", None, seq, "seq")])
    v = out["view"]
    assert len([c for c in out["calls"] if "/findings" in c]) == 6, out["calls"]
    assert "Label ra" not in v and "Label rb" not in v, v
    assert _UNSETTLED in v and "Retry" in v, v
    # The player view's lists come from the same loader: the same, and nothing there clears a player.
    out = _run(html, "#t=tok&player=pone", base + [("/player", 200, th._player_answer()),
                                                   ("/findings", None, seq, "seq")])
    v = out["view"]
    assert "Label ra" not in v and "Label rb" not in v and _UNSETTLED in v, v
    # The three lists (and their empty-state sentences) are not drawn at all: the error stands in their place.
    for clearing in ("Findings about the other player", "In this player's games, nobody named",
                     "Nothing fired on this player", "No finding on games", "None among"):
        assert clearing not in v, (clearing, v)
    # Control: one change, then the new rule set's pages: the list loads again and shows them.
    seq2 = [[200, pa], [200, tj._page_of([fb], "revB")], [200, tj._page_of([fb], "revB")]]
    out = _run(html, "#t=tok&tab=findings", base + [("/findings", None, seq2, "seq")])
    assert "Label rb" in out["view"] and _UNSETTLED not in out["view"], out["view"]


def test_xj_c6_a_rule_set_that_keeps_changing_shows_no_findings():
    check_c6_a_rule_set_that_keeps_changing_shows_no_findings(page.CHEAT_PAGE_HTML)


# ── C23: the all-time line is true for a still-stored game made invalid ─────
def check_c23_the_all_time_line_names_games_made_invalid(html):
    out = _run(html, "#t=tok", [("/overview", 200, th._overview(findings_all_time=40, findings_in_window=30))])
    v = out["view"]
    line = [ln for ln in v.split("\n") if "in all;" in ln]
    assert line == ["40 findings in all; 30 on games that ended in the last 30 days. The rest are on games this "
                    "range does not count, such as older games, games made invalid and games no longer stored. A "
                    "time range counts only ranked games that ended in it and are still valid and stored."], line
    # The old sentence said every finding outside the range is on an older or a deleted game.
    assert "The rest are on older games or on games no longer stored" not in v, v
    # Control: equal counts: no line.
    out = _run(html, "#t=tok", [("/overview", 200, th._overview(findings_all_time=30, findings_in_window=30))])
    assert "in all;" not in out["view"], out["view"]


def test_xj_c23_the_all_time_line_names_games_made_invalid():
    check_c23_the_all_time_line_names_games_made_invalid(page.CHEAT_PAGE_HTML)
