"""Lane XJ (after the Codex round on lanes A, H and J): the page script's shell, session, cheat list and findings
list (admin_cheat_page_html.py).

Each check_<item> takes the page document, so a mutant can hand it a changed copy; each test_ runs it on the
served page. The script runs in lane J's node harness (test_admin_cheat_page_r2_J), widened here: a browser
that refuses history.replaceState (rs_throw), and a route that answers late (a route whose fourth item is
"slow", fifth the delay in ms). Made-up players and ids only.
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
_HARNESS_XJ = _sub(_HARNESS_XJ,
                   "return Promise.resolve({ok:st>=200&&st<300,status:st,json:function(){return Promise.resolve(JSON.parse(bd));}});",
                   "const ans={ok:st>=200&&st<300,status:st,json:function(){return Promise.resolve(JSON.parse(bd));}};"
                   "if(r[3]===\"slow\")return new Promise(function(z){setTimeout(function(){z(ans);},r[4]);});"
                   "return Promise.resolve(ans);")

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
