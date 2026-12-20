"""The cheat detection admin page (admin_cheat_page_html): checks on the string itself.

Every check is a helper that takes the page (or the headers, or the demo data) as an argument, so the
same helper can be run on a deliberately broken copy to prove it goes red. Expected values are written
here, never imported from the module under test.
"""

import copy
import json
import os
import re

import admin_cheat_page_html as page


# ── helpers ────────────────────────────────────────────────────────────────

def _script(html):
    a = html.index("<script>") + len("<script>")
    b = html.index("</script>", a)
    return html[a:b]


def _style(html):
    a = html.index("<style>") + len("<style>")
    b = html.index("</style>", a)
    return html[a:b]


def _markup(html):
    """The page without its script and style bodies: what the browser parses as tags."""
    s = html
    for open_, close in (("<script>", "</script>"), ("<style>", "</style>")):
        a = s.index(open_) + len(open_)
        b = s.index(close, a)
        s = s[:a] + s[b:]
    return s


def _function(js, name):
    """The text of one top-level `function name(...){...}` by brace count."""
    a = js.index("function " + name + "(")
    i = js.index("{", a)
    depth = 0
    for j in range(i, len(js)):
        if js[j] == "{":
            depth += 1
        elif js[j] == "}":
            depth -= 1
            if depth == 0:
                return js[a:j + 1]
    raise AssertionError("unbalanced " + name)


def _demo_raw(html):
    js = _script(html)
    a = js.index("const DEMO_RAW=") + len("const DEMO_RAW=")
    b = js.index("\n", a)
    lit = js[a:b]
    assert lit.endswith(";"), lit[-40:]
    return json.loads(lit[:-1])


def _unref(raw):
    """The embedded demo with every "@r:<n>" put back from raw["refs"], as the script's resolveDemo does."""
    refs = raw["refs"]

    def ex(v):
        if isinstance(v, str) and v.startswith("@r:"):
            return ex(refs[int(v[3:])])
        if isinstance(v, dict):
            return {k: ex(x) for k, x in v.items()}
        if isinstance(v, list):
            return [ex(x) for x in v]
        return v

    return ex(raw["data"])


def _expanded(demo):
    """The demo as the script answers it: finding ids in game and player views put back as items."""
    d = copy.deepcopy(demo)
    by_id = {f["id"]: f for f in d["findings"]}
    for g in d["games"].values():
        g["both"] = [by_id[i] for i in g["both"]]
        for col in g["columns"]:
            col["findings"] = [by_id[i] for i in col["findings"]]
            col["witnessed"] = [by_id[i] for i in col["witnessed"]]
    for p in d["player"].values():
        p["findings"] = [by_id[i] for i in p["findings"]]
    return d


def check_csp_header(headers):
    csp = headers["Content-Security-Policy"]
    parts = [p.strip() for p in csp.split(";") if p.strip()]
    assert parts == [
        "default-src 'none'",
        "style-src 'unsafe-inline'",
        "script-src 'unsafe-inline'",
        "img-src data:",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ], parts
    assert "unsafe-eval" not in csp
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Cache-Control"] == "no-store"


def check_meta_csp(html):
    m = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', html)
    assert m, "no meta CSP"
    parts = [p.strip() for p in m.group(1).split(";") if p.strip()]
    assert parts == [
        "default-src 'none'",
        "style-src 'unsafe-inline'",
        "script-src 'unsafe-inline'",
        "img-src data:",
        "connect-src 'self'",
        "base-uri 'none'",
        "form-action 'none'",
    ], parts


def check_csp_copies_equal(headers, html):
    """The header policy and the document's meta copy hold the same directives in the same order, except
    frame-ancestors, which a meta policy cannot carry (the meta copy never had it); both allow an inline image."""
    hdr = [p.strip() for p in headers["Content-Security-Policy"].split(";") if p.strip()]
    meta = [p.strip() for p in re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">',
                                         html).group(1).split(";") if p.strip()]
    assert [p for p in hdr if p != "frame-ancestors 'none'"] == meta, (hdr, meta)
    assert "img-src data:" in hdr and "img-src data:" in meta


# The head's two icon lines (K10): an empty data: address each, so that no browser asks the origin for an icon.
_ICON_LINES = ('<link rel="icon" href="data:,">', '<link rel="apple-touch-icon" href="data:,">')


def check_icon_lines(html):
    head = html[html.index("<head>"):html.index("</head>")]
    for line in _ICON_LINES:
        assert head.count(line) == 1, line
        assert html.count(line) == 1, line
    assert head.count("<link") == 2, head.count("<link")


def check_asks_origin_for_nothing(html):
    """The document names nothing for the browser to fetch except the page API: no style sheet or other link but
    the two icon lines, no script with a source, no image element, no source attribute, no url( of any kind, no
    @import, no source map line, no manifest."""
    low = html.lower()
    links = re.findall(r"<link\b[^>]*>", html, re.I)
    assert sorted(links) == sorted(_ICON_LINES), links
    scripts = re.findall(r"<script\b[^>]*>", html, re.I)
    assert scripts == ["<script>"], scripts
    for pat in (r"<img\b", r"<image\b", r"<source\b", r"<video\b", r"<audio\b", r"\bsrc\s*=", r"\bsrcset\s*=",
                r"(?<![a-z0-9_])url\(", r"@import", r"sourcemappingurl", r"sourceurl\s*=",
                r"rel\s*=\s*[\"']?(?:stylesheet|manifest|preload|prefetch|modulepreload|dns-prefetch|preconnect)"):
        hit = re.search(pat, low)
        assert not hit, (pat, low[max(0, hit.start() - 40):hit.end() + 40])


# The one absolute URL the page may hold: the SVG namespace name, an identifier that is never fetched.
_SVG_NS = "http://www.w3.org/2000/svg"


def check_no_outside_resource(html):
    assert html.count(_SVG_NS) == 1, html.count(_SVG_NS)
    rest = html.replace('"' + _SVG_NS + '"', '""')
    # The head's two empty data: icon lines (K10), each exactly once, are the only <link> and href= admitted.
    for line in _ICON_LINES:
        assert rest.count(line) == 1, line
        rest = rest.replace(line, "")
    hit = re.search(r"(?i)\b(?:https?|ftp|wss?):", rest)
    assert not hit, rest[max(0, hit.start() - 40):hit.end() + 40]
    assert not re.search(r"""["'(]\s*//[A-Za-z0-9]""", rest), "protocol-relative URL"
    low = rest.lower()
    for bad in ("<link", "<img", "<iframe", "<object", "<embed", "<base", "<form", "@import", "@font-face",
                " src=", " href=", "srcset"):
        assert bad not in low, bad
    # A CSS url( ...) (not a name ending in "Url(", such as navUrl) and a data: URI (not the words "Little data:").
    hit = re.search(r"(?i)(?<![A-Za-z0-9_])url\(", rest)
    assert not hit, rest[max(0, hit.start() - 40):hit.end() + 40]
    hit = re.search(r"(?i)(?<![A-Za-z0-9_])data:[a-z]+/", rest)
    assert not hit, rest[max(0, hit.start() - 40):hit.end() + 40]
    # The script fetches only the page API, by one fixed base.
    js = _script(html)
    assert js.count("fetch(") == 1, js.count("fetch(")
    assert "fetch(API+path" in js
    assert 'const API="/api/v1/admin/cheat-page";' in js


def check_no_markup_from_data(html):
    js = _script(html)
    for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function",
                "createContextualFragment", "DOMParser", "srcdoc", ".setHTML", "javascript:"):
        assert bad not in js, bad
    # Timers take functions only, never a string to evaluate.
    assert not re.search(r"""set(?:Timeout|Interval)\(\s*["'`]""", js)
    # The element helper refuses on* attributes, so no handler can arrive as an attribute value.
    assert 'if(k.slice(0,2)==="on")continue;' in _function(js, "el")
    # No inline handler attributes in the markup.
    assert not re.search(r"(?i)<[^>]*\son[a-z]+\s*=", _markup(html))
    # Text from data goes in as textContent or a text node.
    assert 'else if(k==="text")n.textContent=String(v);' in _function(js, "el")
    assert "document.createTextNode(String(c))" in _function(js, "add")


def check_token_handling(html):
    js = _script(html)
    assert 'const TOKEN_HEADER="X-Cheat-Page-Token";' in js
    assert "headers:{[TOKEN_HEADER]:TOKEN}" in js
    # The fragment's t= is cleaned, kept in sessionStorage (or dropped off https), then taken off the address bar
    # before any request; a refused replaceState cannot stop the script after the token is settled.
    assert 'if(k==="t")out.t=cleanToken(v);' in _function(js, "parseFrag")
    assert "const FRAG=parseFrag(location.hash);" in js
    strip = 'if(FRAG.t){try{history.replaceState(null,"",location.pathname+location.search);}catch(e){}}'
    assert js.count(strip) == 1, "the fragment strip is gone"
    assert js.index(strip) < js.index("async function api(")
    assert "if(FRAG.t){TOKEN=FRAG.t;try{sessionStorage.setItem(SS_KEY,TOKEN);}catch(e){}}" in js
    assert js.index("let HTTPS_ONLY=!IS_HTTPS;") < js.index(strip)
    assert 'else{try{TOKEN=cleanToken(sessionStorage.getItem(SS_KEY)||"");}catch(e){TOKEN="";}}' in js
    assert "localStorage" not in js
    assert "document.cookie" not in js
    # The clean keeps the token alphabet only and bounds its length.
    assert 'return String(t||"").replace(/[^A-Za-z0-9_.~-]/g,"").slice(0,2048);' in _function(js, "cleanToken")
    # The address the page writes back names the view only, never the token.
    nav = _function(js, "navFrag")
    assert "TOKEN" not in nav and "FRAG.t" not in nav and '"t="' not in nav
    assert "token=" not in js and "?t=" not in js


def check_deep_links(html):
    js = _script(html)
    pf = _function(js, "parseFrag")
    assert "demo" not in pf
    assert 'else if(k==="tab"&&NAV_TABS.indexOf(v)>=0)out.tab=v;' in pf
    assert 'else if(k==="game")out.game=cleanId(v);' in pf
    assert 'else if(k==="player")out.player=cleanId(v);' in pf
    assert 'const NAV_TABS=["overview","cheats","findings","players"];' in js
    assert 'return String(v||"").replace(/[^A-Za-z0-9_-]/g,"").slice(0,64);' in _function(js, "cleanId")
    assert ('const S={tab:FRAG.tab||"overview",view:FRAG.game?{kind:"game",id:FRAG.game}:'
            '(FRAG.player?{kind:"player",id:FRAG.player}:null),') in js
    assert 'history.pushState(snap(),"",navUrl());' in _function(js, "go")
    assert 'history.replaceState(snap(),"",navUrl());' in js


def check_login_texts(html):
    js = _script(html)
    assert 'const LOGIN_TEXT="Open this page from Discord with /cheatpage.";' in js
    assert 'const NO_LINK_TEXT="Get your link with /cheatpage in Discord.";' in js
    # A 401 drops the stored token and switches the page to the logged-out view.
    assert 'if(r.status===401){forgetToken();LOGGED_OUT=true;OUT_WHY="ended";render();throw new ApiError(401,"");}' in js
    assert 'TOKEN="";try{sessionStorage.removeItem(SS_KEY);}catch(e){}' in _function(js, "forgetToken")
    # With no token at all, no request is made.
    assert 'if(!TOKEN){LOGGED_OUT=true;OUT_WHY=OUT_WHY||"none";throw new ApiError(401,"");}' in js
    assert "let LOGGED_OUT=!TOKEN;" in js
    assert "if(e&&e.status===401){showLoggedOut();return loginBox();}" in _function(js, "errorBox")
    assert "if(LOGGED_OUT){showLoggedOut();clear(viewEl);viewEl.appendChild(loginBox());return;}" in _function(js, "render")
    lb = _function(js, "loginBox")
    assert 'if(OUT_WHY==="ended")' in lb and "LOGIN_TEXT" in lb and "NO_LINK_TEXT" in lb


def check_demo_makes_no_call(html):
    js = _script(html)
    # The demo block replaces fetch before the page's own code is read, and carries its data.
    assert js.index("window.fetch=function(url){") < js.index("async function api(")
    assert "/*DEMO_DATA*/null" not in js
    for frag in ("#demo&tab=findings", "#demo&player=demo-player-c"):
        out = _ok(_run_page(html, frag, []))
        assert out["calls"] == [], out["calls"]
        assert "Player C" in out["view"], out["view"][:300]


_LANES = ["seat", "card", "combat", "identity_clock"]
_CHEAT_KEYS = ["extra_cards", "card_draw", "auto_block", "aimbot", "game_speed", "extra_shots",
               "instant_reload", "modified_client", "vpn_shared", "other"]
_FINDING_KEYS = {"id", "found_at", "changed_at", "scope", "lane", "rules_rev", "check", "sentence", "rendered",
                 "numbers", "notes", "truncated", "game", "players", "flag", "about_state", "plugin", "recorded_by"}
_CHECK_KEYS = {"rule_id", "label", "lane", "scope", "effect", "posts", "post_since", "sentence", "line",
               "condition", "measures", "games_judged", "times_fired", "games_fired", "rate_pct",
               "players_in_games", "players_marked", "last_fired", "little_data", "counted", "counted_words",
               "daily", "grade", "about", "games_judged_this_rule_set"}
_GRADES = ("posts", "recorded", "context")


def _check_finding(f):
    assert set(f) == _FINDING_KEYS, set(f) ^ _FINDING_KEYS
    assert isinstance(f["id"], int)
    assert set(f["check"]) - {"title"} == {"rule_id", "label", "effect", "cheat", "cheat_name", "known", "grade",
                                           "about"}
    assert isinstance(f["check"].get("title", ""), str)
    assert f["check"]["grade"] in _GRADES
    assert f["about_state"] in ("named", "source", "unknown")
    roles = [p["role"] for p in f["players"]]
    # CONTRACT v3 item 2: a player is "marked" only when the server names that player; marked is true for "marked" only.
    if f["about_state"] == "named":
        assert roles.count("marked") == 1, roles
    else:
        assert "marked" not in roles and all(p["marked"] is None for p in f["players"]), f["players"]
    if f["about_state"] == "source":
        assert roles.count("source") == 1, roles
    if f["about_state"] == "unknown":
        assert roles == [None, None], roles
    assert f["check"]["cheat"] in _CHEAT_KEYS
    assert isinstance(f["numbers"], list) and all(isinstance(row, list) for row in f["numbers"])
    for row in f["numbers"]:
        for p in row:
            assert set(p) == {"name", "label", "value", "unit", "compare_to"}, p
    assert all(isinstance(n, str) for n in f["notes"])
    if f["game"] is not None:
        assert set(f["game"]) == {"match_id", "code", "ended_at", "mode", "series_id"}
    for p in f["players"]:
        assert set(p) == {"steam_id", "name", "side", "marked", "role"}
        assert p["marked"] in (True, False, None)
        assert p["role"] in ("marked", "witness", "source", None)
        assert (p["marked"] is True) == (p["role"] == "marked")
        for row in f["numbers"]:
            assert all(q["name"] != "seat" for q in row)
    # J's `recorded_by`: the player(s) whose record raised it, each one of the game's players.
    assert isinstance(f["recorded_by"], list)
    for x in f["recorded_by"]:
        assert set(x) == {"steam_id", "name", "side"}, x
        assert any(p["steam_id"] == x["steam_id"] and p["side"] == x["side"] for p in f["players"]), x
    if f["plugin"] is not None:
        # Lane A (ORDER-5 N2): source is "finding" or null; by_player holds each marked player's own names.
        assert set(f["plugin"]) == {"names", "shown", "source", "by_player"}, f["plugin"]
        assert f["plugin"]["source"] in ("finding", None)
        marked = {p["steam_id"] for p in f["players"] if p["marked"] is True}
        for x in f["plugin"]["by_player"]:
            assert set(x) == {"steam_id", "names", "shown"} and x["steam_id"] in marked, x
    if f["flag"] is not None:
        assert set(f["flag"]) == {"id", "created_at", "reviewed_at", "reason"}


def check_demo_shapes(demo):
    """The demo answers in the shapes of CONTRACT.md v1 (19 Dec) and its answers to PAGE-7..9."""
    assert set(demo) == {"overview", "cheats", "findings", "games", "players", "player"}
    ov = demo["overview"]
    assert set(ov) == {"generated_at", "judging", "modes", "days", "coverage", "checks", "plugins", "history"}
    assert set(ov["checks"]) == {"posts", "recorded", "context", "held"}
    for row in ov["plugins"]:
        assert set(row) == {"steam_id", "name", "names", "shown", "games", "first_at", "last_at"}
    assert set(ov["history"]) == {"findings", "rule_sets", "words"}
    j = ov["judging"]
    assert {"on", "summary", "rules", "workers", "last_pass_at", "last_pass_by_lane", "pass_every_minutes",
            "on_since", "on_since_words", "held_checks", "held_words"} == set(j)
    assert set(j["rules"]) == {"state", "rev", "reason", "checks", "flags", "notes", "posting", "first_finding_at"}
    assert set(j["workers"]) == set(_LANES)
    assert all(set(m) == {"mode", "judged", "words"} for m in ov["modes"])
    assert [m["mode"] for m in ov["modes"] if m["judged"]] == ["ranked_1v1"]
    assert len(ov["days"]) == 30
    assert [d["day"] for d in ov["days"]] == ["@day-%d" % i for i in range(30)]  # newest first
    for d in ov["days"]:
        assert set(d) == {"day", "games_ended", "judged", "judged_any", "findings", "flags_posted"}
        assert d["judged_any"] >= max(d["judged"].values()) or d["judged_any"] == d["games_ended"]
        assert set(d["judged"]) == set(_LANES)
    assert set(ov["coverage"]) == {"7", "30"}
    for w in ov["coverage"].values():
        assert set(w) == {"games", "lanes", "judged_any"} and set(w["lanes"]) == set(_LANES)
        assert all(set(c) == {"one", "both", "judged"} for c in w["lanes"].values())

    ch = demo["cheats"]
    assert set(ch) == {"generated_at", "days", "rules_rev", "rules_state", "games_judged", "games_ended", "cheats",
                       "retired"}
    assert [c["key"] for c in ch["cheats"]] == _CHEAT_KEYS
    for c in ch["cheats"]:
        assert set(c) == {"key", "name", "order", "words", "games_fired", "findings", "checks"}
        for k in c["checks"]:
            assert set(k) - {"title"} == _CHECK_KEYS, set(k) ^ _CHECK_KEYS
            assert k["effect"] in ("flag", "note")
            assert k["grade"] in _GRADES and (k["grade"] == "context") == (k["effect"] == "note")
            assert (k["grade"] == "posts") == (k["posts"] is True)
            if k["effect"] == "note":
                assert k["counted"] is False and k["games_judged"] is None and k["daily"] is None
            else:
                assert len(k["daily"]) == 30
    for r in ch["retired"]:
        assert set(r) == {"rule_id", "findings", "last_fired", "cheat"}

    assert demo["findings"], "no demo findings"
    ids = [f["id"] for f in demo["findings"]]
    assert ids == sorted(ids, reverse=True)  # newest first by id
    for f in demo["findings"]:
        _check_finding(f)
    assert any(f["flag"] for f in demo["findings"]) and any(not f["flag"] for f in demo["findings"])
    assert any(f["notes"] for f in demo["findings"])
    # Every game a finding names can be opened in the demo.
    for f in demo["findings"]:
        assert f["game"]["match_id"] in demo["games"]

    full = _expanded(demo)
    for g in full["games"].values():
        assert set(g) == {"generated_at", "game", "columns", "both", "judged", "flags"}
        assert set(g["game"]) == {"match_id", "code", "ended_at", "mode", "series_id", "rounds"}
        assert len(g["columns"]) == 2
        for col in g["columns"]:
            assert set(col) == {"player", "findings", "witnessed", "lanes"}
            sid = col["player"]["steam_id"]
            for f in col["findings"]:
                assert any(q["steam_id"] == sid and q["role"] == "marked" for q in f["players"])
            for f in col["witnessed"]:
                assert any(q["steam_id"] == sid and q["role"] == "witness" for q in f["players"])
                _check_finding(f)
            assert set(col["player"]) == {"steam_id", "name", "side"}
            assert set(col["lanes"]) == set(_LANES)
            assert all(set(v) == {"record", "received_at", "mod_version", "conflict"} for v in col["lanes"].values())
            for f in col["findings"]:
                _check_finding(f)
        for f in g["both"]:
            _check_finding(f)
        assert set(g["judged"]) == set(_LANES)
    assert any(g["both"] for g in full["games"].values())

    pl = demo["players"]
    assert set(pl) == {"generated_at", "days", "limit", "players", "scan_capped"}
    for p in pl["players"]:
        assert set(p) - {"by_check"} == {"steam_id", "name", "games_played", "games_named", "games_source",
                                         "games_unnamed", "findings", "flags", "by_cheat"}
        assert isinstance(p["by_cheat"], dict) and set(p["by_cheat"]) <= set(_CHEAT_KEYS)
        # The optional `by_check`: at most four, each {"rule_id", "label", "grade", "games"}.
        for x in p.get("by_check", []):
            assert set(x) == {"rule_id", "label", "grade", "games"} and x["grade"] in _GRADES, x
        assert len(p.get("by_check", [])) <= 4
    # CONTRACT v3 item 3: ordered by games_named, then games_source, then games_unnamed.
    order = [(-p["games_named"], -p["games_source"], -p["games_unnamed"]) for p in pl["players"]]
    assert order == sorted(order)
    for p in full["player"].values():
        assert set(p) == {"generated_at", "days", "player", "games_played", "games_judged", "games_judged_any",
                          "by_cheat", "findings",
                          "flags", "games_named", "games_source", "games_unnamed", "findings_capped", "plugins"}
        for x in p["plugins"]:
            assert set(x) == {"names", "shown", "sentence", "games", "first_day", "last_day", "finding_ids"}
        assert [b["key"] for b in p["by_cheat"]] == _CHEAT_KEYS
        for f in p["findings"]:
            _check_finding(f)
        for fl in p["flags"]:
            assert set(fl) == {"id", "match_id", "reason", "created_at", "reviewed_at"}


def check_demo_is_plainly_fake(html, demo):
    names = {p["name"] for p in demo["players"]["players"]}
    ids = {p["steam_id"] for p in demo["players"]["players"]}
    assert names <= {"Player " + c for c in "ABCDEFGHIJKLMN"} and len(names) >= 6, names
    assert ids <= {"demo-player-" + c for c in "abcdefghijklmn"}, ids
    for row in demo["overview"]["plugins"]:
        assert row["name"] in names and row["steam_id"] in ids
        assert all(n.startswith("demo.plugin.") for n in row["names"] + row["shown"]), row
    for f in demo["findings"]:
        for p in f["players"]:
            assert p["name"] in names and p["steam_id"] in ids
        assert re.fullmatch(r"rdemo\d\d", f["check"]["rule_id"]), f["check"]["rule_id"]
    for c in demo["cheats"]["cheats"]:
        for k in c["checks"]:
            assert re.fullmatch(r"rdemo\d\d", k["rule_id"]), k["rule_id"]
            # A condition carries no level, only the placeholder.
            assert "[made-up level]" in k["condition"], k["condition"]
            assert not re.search(r"\d", k["condition"]), k["condition"]
    # No long digit run (a Steam id is 17 digits) anywhere in the page.
    hit = re.search(r"\d{15,}", html)
    assert not hit, hit.group(0)


# The texts a reader sees for each state.
_STATE_TEXTS = [
    "JUDGING ON", "JUDGING OFF", "JUDGING UNKNOWN", "NO SESSION",
    "Get your link with /cheatpage in Discord.",
    "Your page session has ended. ",
    "Judging is off: no new game is being judged. ",
    "No rule set is loaded, so no game is judged.",
    "A rule set failed to load",
    "That is late: it normally runs every ",
    "No pass has been recorded yet.",
    "No data yet: no game has been judged in this window.",
    "Nothing fired in this window.",
    "Every judged game passed every check.",
    "No check looks for this yet, so nothing about it can show up on this page.",
    "Has not fired on games that ended in the last ",
    "Little data: judged on only ",
    "Seen in ",
    " judged games",
    "about 1 game in ",
    "Not counted on its own. ",
    "Nothing fired that matches these filters on games that ended in the last ",
    "No findings: judging is off.",
    "No player has a finding on games that ended in the last ",
    "No check fired on this player in this game.",
    "nothing arrived",
    "Two records for this game disagree.",
    "Could not load ",
    "the server could not be reached. Check the connection and retry.",
    "the server's answer could not be read.",
    "Retry",
    "Load older findings",
    "That is every finding in this window.",
    "Posted to admins",
    "Back",
    "Findings that do not say which player they are about",
    "Not recorded which player this is about.",
    "Not recorded which of the two players this is about.",
    "What is checked: ",
    " held back and do not run yet.",
    "Seen by this player's record, about the other player",
    "The server sent one mixed count of games for these players, not the three counts.",
]


def check_grades(html):
    """CONTRACT v3 item 1: three badges with these words; red is for "posts" alone."""
    js = _script(html)
    assert 'const GRADE_WORDS={posts:"Posts to admins",recorded:"Recorded only",context:"Context note"};' in js
    css = _style(html)
    red = "var(--flag)"
    for g, is_red in (("posts", True), ("recorded", False), ("context", False)):
        m = re.search(r"\.b-" + g + r"\{([^}]*)\}", css)
        assert m, g
        assert (red in m.group(1)) == is_red, (g, m.group(1))
    # A check with no grade falls back by effect and posts; never to "posts" on its own.
    go = _function(js, "gradeOf")
    assert 'if(k.effect&&!isFlag(k.effect))return "context";' in go
    assert 'if(k.posts===true)return "posts";' in go
    assert go.rstrip("}").rstrip().endswith('return "recorded";')
    # Every badge on the page goes through gradeBadge: the old FLAG/NOTE badge is gone.
    assert "effectBadge" not in js and '"FLAG"' not in js


def check_about_states(html):
    """CONTRACT v3 item 2: the four states beside a finding, in these words, from the server's answer only."""
    js = _script(html)
    assert ('const ROLE_CHIPS={marked:["chip marked","about this player"],witness:["chip witness","saw it"],\n'
            '  source:["chip source","raised from this player\'s record"]};') in js
    ro = _function(js, "roleOf")
    # Only the server's role (or marked === true), in a finding whose own state is "named", makes a player
    # "about this player".
    assert 'if(st==="named"&&(p.role==="marked"||p.marked===true))return "marked";' in ro
    assert "const st=aboutState(f);" in ro
    assert ro.count('return "marked"') == 1
    an = _function(js, "aboutNote")
    assert 'if(s==="unknown")return "Not recorded which player this is about.";' in an
    fr = _function(js, "findingRow")
    assert "roleChip(p,f)" in fr and "aboutNote(f)" in fr and "marked===true" not in fr
    # The item keys "seat" and "witness" are never shown among the numbers (ORDER-3 K4).
    assert 'const HIDDEN_ITEM_KEYS=["seat","witness"];' in js
    assert "HIDDEN_ITEM_KEYS.indexOf(anyText(p.name))<0" in _function(js, "pairsLine")


def check_recorded_by(html):
    """ORDER-3 K4: a finding with `recorded_by` gets one muted line, above the bold sentence."""
    js = _script(html)
    rb = _function(js, "recordedByLine")
    assert "Array.isArray(f&&f.recorded_by)" in rb
    assert "if(!rb.length)return null;" in rb
    assert 'el("div",{class:"small muted recby",text:"Recorded by "+' in rb
    assert """return String(x.name||x.steam_id)+"'s client";}).join(" and ")""" in rb
    w = _function(js, "whatItSaw")
    # First in the list, so above the bold sentence (class "rendered").
    assert "return [recordedByLine(f),el(\"div\",{class:\"rendered\",text:head})," in w


def check_players_split(html):
    """CONTRACT v3 item 3: the players list and the player view show the three counts apart."""
    js = _script(html)
    vp = _function(js, "viewPlayers")
    for k in ("p.games_named", "p.games_source", "p.games_unnamed"):
        assert k in vp, k
    assert "games_with_finding" not in vp  # the mixed count is never shown as "about them"
    assert "A finding counts for both players" not in html
    pv = _function(js, "viewPlayer")
    for k in ("r.games_named", "r.games_source", "r.games_unnamed"):
        assert k in pv, k


def check_overview_v3(html):
    """CONTRACT v3 item 4 and v2: the plugins block first, the checks line, the history line."""
    js = _script(html)
    ov = _function(js, "viewOverview")
    # round 2 finding 33: the call also passes plugins_capped's words
    assert ov.index("pluginBlock(ov.plugins,") < ov.index('el("h2"')
    assert "checksLine(ov.checks,r)" in ov and "ov.history" in ov
    pv = _function(js, "viewPlayer")
    assert pv.index("pluginBlock(") < pv.index('el("div",{class:"tiles"}')
    cl = _function(js, "checksLine")
    for k in ("c.posts", "c.recorded", "c.context", "const hl=heldLine(c);", '+"."+(hl?"  "+hl:""),'):
        assert k in cl, k


def check_grouping(html):
    """ORDER-2 5.3: findings grouped by check, the rarest first; a group over 20 rows opens closed."""
    js = _script(html)
    assert "const GROUP_OPEN_MAX=20, GROUP_PAGES=10;" in js
    gb = _function(js, "groupByCheck")
    assert "const rar={};keys.forEach(function(k){rar[k]=rarityOf(k,by[k][0].rules_rev);});" in gb
    assert "||((ra!==null&&rb!==null)?ra-rb:0)||(gamesIn(by[a])-gamesIn(by[b]))||" in gb
    assert "by[a].length-by[b].length" not in gb
    assert "function plug(k){return (pluginFirst&&by[k].some(function(f){return !!f.plugin;}))?0:1;}" in gb
    gf = _function(js, "groupedFindings")
    assert "groupByCheck(items,false)" in gf and "loadAllFindings(params,stale)" in gf
    g = _function(js, "findingGroup")
    assert "const shut=closed===true||list.length>GROUP_OPEN_MAX;" in g and "if(!shut){det.open=true;fill();}" in g
    assert "groupPlayers(list)" in g
    vf = _function(js, "viewFindings")
    assert "const grouped=F.group!==false&&!F.rule;" in vf
    assert "group:true}" in js[js.index("const FDEF="):js.index("const FDEF=") + 120]


def check_empty_line(html):
    """ORDER-2 5.5: a line that says only "raised for review" is never shown alone."""
    js = _script(html)
    assert "function isEmptyLine(s){return /^\\s*raised for review\\.?\\s*$/i.test(String(s||\"\"));}" in js
    w = _function(js, "whatItSaw")
    assert "const plain=!!(f.rendered&&!isEmptyLine(f.rendered));" in w
    assert 'const head=plain?String(f.rendered):(f.sentence?String(f.sentence):checkName(c)+" fired.");' in w
    for fn in ("findingRow", "findingCard"):
        assert "whatItSaw(f)" in _function(js, fn), fn
        assert "f.rendered" not in _function(js, fn), fn


def check_live_shape(demo):
    """ORDER-2 5.4: the demo has the shape of the live month (numbers written here, not imported)."""
    # held 0, as the live server sends today: the pictures show the page without the held line.
    assert demo["overview"]["checks"] == {"posts": 1, "recorded": 37, "context": 14, "held": 0}
    grades = [k["grade"] for c in demo["cheats"]["cheats"] for k in c["checks"]]
    assert (grades.count("posts"), grades.count("recorded"), grades.count("context")) == (1, 37, 14)
    fired = sorted(k["games_fired"] for c in demo["cheats"]["cheats"] for k in c["checks"] if k["games_fired"])
    assert fired == [1, 2, 4, 55, 70, 80, 160], fired
    assert len(demo["findings"]) == 372
    plugins = demo["overview"]["plugins"]
    assert len(plugins) == 1 and plugins[0]["games"] == 80
    states = [f["about_state"] for f in demo["findings"]]
    # The live server never sends "source" (the word stays in the contract, unused): nor does the demo.
    assert states.count("named") > len(states) // 2 and states.count("unknown") and not states.count("source")
    assert not any(p["role"] == "source" for f in demo["findings"] for p in f["players"])
    # recorded_by: on the findings whose record's seat is known, and only there.
    assert any(f["recorded_by"] for f in demo["findings"]) and any(not f["recorded_by"] for f in demo["findings"])
    # Most findings' own line says only "raised for review", as the live rule set's do today.
    assert sum(1 for f in demo["findings"] if f["rendered"] == "raised for review") > len(states) // 2


def check_state_texts(html):
    for t in _STATE_TEXTS:
        assert t in html, t


def check_views(html):
    js = _script(html)
    assert 'const TABS=[["overview","Overview"],["cheats","Cheat list"],["findings","Findings"],["players","Players"]];' in js
    for path in ('"/overview"', '"/cheats"', '"/findings"', '"/game"', '"/player"', '"/players"'):
        assert ("api(" + path) in js, path
    assert 'role:"tab"' in js and 'role="tablist"' in html
    assert ":focus-visible{" in _style(html)
    assert 'ev.key==="ArrowRight"' in js and 'ev.key==="ArrowLeft"' in js


def check_phone_width(html):
    css = _style(html)
    m = re.search(r"@media \(max-width:720px\)\{(.*?)\n\}", css, re.S)
    assert m, "no 720px block"
    narrow = m.group(1)
    # Tables become stacked cards, the header stops being sticky.
    assert "table.resp thead{display:none}" in narrow
    assert "table.resp tr{display:block;" in narrow and "table.resp td{display:block;" in narrow
    assert "header.top{position:static}" in narrow
    # The two players of a game stand one above the other below 860 px.
    m2 = re.search(r"@media \(max-width:860px\)\{(.*?)\n\}", css, re.S)
    assert m2 and ".grid2{grid-template-columns:1fr}" in m2.group(1)
    # Long ids wrap instead of widening the page (anywhere on a phone, at word ends on a wide screen);
    # the tab row scrolls inside its own box.
    assert "td,.mono,.rendered,.strip span{overflow-wrap:anywhere}" in narrow
    assert "td,.mono,.rendered,.strip span{overflow-wrap:break-word}" in css
    assert ".tabs{display:flex;gap:2px;overflow-x:auto}" in css
    # A group's open/close marker stands inside its box, never in the page's edge (ORDER-3 K6, phone).
    assert ".grp>summary{cursor:pointer;padding:12px 16px;list-style-position:inside}" in css
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in html


def check_demo_embedded(html, demo):
    js = _script(html)
    assert "</" not in js
    raw = _demo_raw(html)
    assert set(raw) == {"refs", "data"}
    assert _unref(raw) == json.loads(json.dumps(demo))
    # The script puts refs back before anything else reads the data.
    rd = _function(js, "resolveDemo")
    assert 'if(v.indexOf("@r:")===0)return resolveDemo(DEMO_REFS[Number(v.slice(3))],now);' in rd
    assert rd.index('"@r:"') < rd.index('"@s-"')
    assert "resolveDemo(DEMO_RAW.data,Date.now())" in js


# The demo's own markers (ORDER-3 K1): its players' ids, its plugin's name, its rule set's id, its check ids.
_DEMO_MARKERS = ("demo-player-", "demo.plugin.", "demo0rules0rev04", "rdemo0", "Player C")


def check_served_has_no_demo(html):
    """ORDER-3 K1: the served page carries no demo data and has no demo mode."""
    for m in _DEMO_MARKERS:
        assert m not in html, m
    size = len(html.encode("utf-8"))
    assert size < 96 * 1024, size
    # ORDER-5 63: no demo path at all (no branch, no decoder, no badge, no style): not one "demo" in it.
    assert "demo" not in html.lower()
    assert "let LOGGED_OUT=!TOKEN;" in _script(html)


def check_group_rows(html):
    """ORDER-3 K3: inside a group a row has no Check column; its posted chip stands under WHEN."""
    js = _script(html)
    fr = _function(js, "findingRow")
    assert "const checkCell=inGroup?null:el(\"td\",{\"data-label\":\"Check\"}" in fr
    assert "inGroup?posted:null]),checkCell,what,gcell,pcell]);" in fr
    # The flat table (not in a group) keeps the chip in the Check cell.
    assert "worthLine(c.rule_id,f.rules_rev),posted]);" in fr
    ft = _function(js, "findingsTable")
    assert 'inGroup?null:el("th",{text:"Check"})' in ft
    g = _function(js, "findingGroup")
    assert 'c.rule_id?el("span",{class:"mono muted small rid",text:String(c.rule_id)}):null' in g
    assert "findingsTable(list,true)" in g


def check_player_lists(html):
    """ORDER-3 K2: the player view groups its findings in two lists from /findings."""
    js = _script(html)
    pv = _function(js, "viewPlayer")
    assert "playerFindings(box,p.steam_id||id," in pv
    assert "r.findings" not in pv  # the /player read's own list is no longer shown
    pf = _function(js, "playerFindings")
    assert "loadAllFindings({days:days,player:sid,flags_only:\"0\",limit:200},stale)" in pf
    # lane XH (C5): a finding that marks both players stands in both lists
    assert ('if(st!=="named"){nobody.push(f);return;}' in pf and 'if(mk)mine.push(f);' in pf
            and 'if(ot)other.push(f);' in pf)
    assert '"Findings about "+name' in pf and "\"Findings about the other player in \"+name+\"'s games\"" in pf
    assert '"In this player\'s games, nobody named"' in pf
    assert "groupByCheck(mine,true).forEach(function(list){add(box,findingGroup(list));});" in pf
    assert "groupByCheck(other,false).forEach(function(list){add(box,findingGroup(list,true));});" in pf
    assert "groupByCheck(nobody,false).forEach(function(list){add(box,findingGroup(list,true));});" in pf
    # One line says what each of the two later lists is, before it.
    assert pf.index("These name the other player.") < pf.index("groupByCheck(other,false)")
    assert pf.index("These do not say which player") < pf.index("groupByCheck(nobody,false)")


def check_words_k5(html):
    """ORDER-3 K5: the group's players line, the held line, the Players tab's chips by check."""
    js = _script(html)
    gp = _function(js, "groupPlayers")
    assert 'if(x.open)w.push("nobody named in "+plural(x.open,"game","games"));' in gp
    assert 'if(x.source)w.push("from their record in "+plural(x.source,"game","games"));' in gp
    assert "if(gk){const gs=t[id].games;(gs[gk]=gs[gk]||{})[cls]=1;}else t[id].nogame++;" in gp
    assert "whom not recorded" not in gp and "raised from their record" not in gp
    hl = _function(js, "heldLine")
    assert "const h=(c&&typeof c===\"object\")?num(c.held):null;" in hl
    assert 'if(h===null||!(h>0))return "";' in hl
    assert '" more checks are held back and do not run yet."' in hl
    assert "in the rule set" not in js and "held_words" not in js and "held_checks" not in js
    assert "const hl=heldLine(ov&&ov.checks);" in _function(js, "renderStrip")
    vp = _function(js, "viewPlayers")
    # round 2 finding 10: the column's one heading (byCheck) decides every row's chips
    assert "if(byCheck)bk.forEach(" in vp and "else if(bc&&typeof bc===\"object\"" in vp
    assert 'String(x.label||x.rule_id||"unknown check")+": "+plural(x.games,"game","games")' in vp
    assert "Array.isArray(p.by_check)?p.by_check.filter(" in vp and ".slice(0,4)" in vp


# ── tests ──────────────────────────────────────────────────────────────────

def test_csp_header_parts():
    check_csp_header(page.CHEAT_PAGE_HEADERS)


def test_meta_csp_parts():
    check_meta_csp(page.CHEAT_PAGE_HTML)


def test_the_two_policy_copies_are_equal_and_allow_an_inline_image():
    check_csp_copies_equal(page.CHEAT_PAGE_HEADERS, page.CHEAT_PAGE_HTML)


def test_the_head_holds_the_two_empty_icon_lines():
    check_icon_lines(page.CHEAT_PAGE_HTML)


def test_the_document_asks_its_origin_for_nothing_but_the_page_api():
    check_asks_origin_for_nothing(page.CHEAT_PAGE_HTML)
    check_asks_origin_for_nothing(page.demo_page_html())


def test_the_origin_scan_sees_each_planted_ask_control():
    served = page.CHEAT_PAGE_HTML
    anchor = '<meta name="referrer" content="no-referrer">'
    assert served.count(anchor) == 1 and served.count('"use strict";') == 1
    for planted in (served.replace(anchor, anchor + '\n<script src="/x.js"></script>'),
                    served.replace(anchor, anchor + '\n<link rel="stylesheet" href="/x.css">'),
                    served.replace('"use strict";', '"use strict";\n//# sourceMappingURL=/x.js.map')):
        try:
            check_asks_origin_for_nothing(planted)
        except AssertionError:
            continue
        raise AssertionError("a planted ask passed the scan")


HTTPS_SENTENCE = ("This page only works at its https address. "
                  "Open your link again and check that it starts with https.")


def check_https_sentence(html):
    """On a 400 with detail cheat_page_https: the one sentence in place of everything, no further call."""
    js = _script(html)
    assert 'const HTTPS_DETAIL="cheat_page_https";' in js
    assert js.count('const HTTPS_TEXT="' + HTTPS_SENTENCE + '";') == 1
    assert js.count(HTTPS_SENTENCE) == 1
    api = _function(js, "api")
    # the refusal is recognised by status AND detail, sets the state, redraws, and no call follows it
    assert "if(r.status===400&&d===HTTPS_DETAIL){HTTPS_ONLY=true;render();throw new ApiError(400,HTTPS_DETAIL);}" \
        in api
    assert api.index("if(HTTPS_ONLY)throw new ApiError(400,HTTPS_DETAIL);") < api.index("fetch(")
    render = _function(js, "render")
    first = ('if(HTTPS_ONLY){++SEQ;showHttpsOnly();clear(viewEl);viewEl.appendChild(el("div",'
             '{class:"error",role:"alert"},[el("div",{text:HTTPS_TEXT})]));return;}')
    assert render.count(first) == 1 and render.index(first) < render.index("if(LOGGED_OUT)")
    assert render.index(first) < render.index("markTabs();")
    assert "const stale=function(){return my!==SEQ||LOGGED_OUT||HTTPS_ONLY;};" in render
    assert "clear(tabsEl);" in _function(js, "showHttpsOnly")
    assert 'clear(document.getElementById("strip"));' in _function(js, "showHttpsOnly")
    assert "if(HTTPS_ONLY||LOGGED_OUT||(e&&e.status===401)){render();return;}" in _function(js, "loadStrip")
    assert 'if(!LOGGED_OUT&&!HTTPS_ONLY&&document.visibilityState==="visible")loadStrip();' in js


def test_a_read_refused_for_https_shows_the_one_sentence_and_stops():
    check_https_sentence(page.CHEAT_PAGE_HTML)


def test_no_outside_resource():
    check_no_outside_resource(page.CHEAT_PAGE_HTML)


def test_no_markup_from_data():
    check_no_markup_from_data(page.CHEAT_PAGE_HTML)


def test_token_from_fragment_to_header():
    check_token_handling(page.CHEAT_PAGE_HTML)


def test_deep_links_in_the_fragment():
    check_deep_links(page.CHEAT_PAGE_HTML)


def test_login_texts_with_no_token_and_on_401():
    check_login_texts(page.CHEAT_PAGE_HTML)
    assert page.LOGIN_TEXT == "Open this page from Discord with /cheatpage."
    assert page.TOKEN_HEADER == "X-Cheat-Page-Token"


def test_demo_mode_makes_no_call():
    check_demo_makes_no_call(page.demo_page_html())


def test_demo_data_has_the_contract_shapes():
    check_demo_shapes(page.demo_data())


def test_demo_data_is_plainly_fake():
    check_demo_is_plainly_fake(page.demo_page_html(), page.demo_data())


def test_served_page_carries_no_demo():
    check_served_has_no_demo(page.CHEAT_PAGE_HTML)
    # The demo page is the same page with the demo in it: it does carry the markers.
    demo = page.demo_page_html()
    assert all(m in demo for m in _DEMO_MARKERS)
    assert demo.replace(_script(demo), "") == page.CHEAT_PAGE_HTML.replace(_script(page.CHEAT_PAGE_HTML), "")


def test_group_rows_drop_the_check_column():
    check_group_rows(page.CHEAT_PAGE_HTML)


def test_player_view_two_grouped_lists():
    check_player_lists(page.CHEAT_PAGE_HTML)


def test_recorded_by_line_and_hidden_item_keys():
    check_recorded_by(page.CHEAT_PAGE_HTML)
    check_about_states(page.CHEAT_PAGE_HTML)


def test_words_held_line_and_chips_by_check():
    check_words_k5(page.CHEAT_PAGE_HTML)


def check_check_titles(html):
    """ORDER-3 K8: headings show `title` when it is a non-empty string, else the label; small places keep the label."""
    js = _script(html)
    ct = _function(js, "checkTitle")
    assert 'if(c.known!==false&&typeof c.title==="string"&&c.title.trim())return c.title;' in ct
    assert ct.rstrip("}").rstrip().endswith("return checkName(c);")
    lu = _function(js, "labelUnder")
    assert 'return (l&&l!==checkTitle(c))?el("div",{class:"small muted chklabel",text:l}):null;' in lu
    # Headings: the group head, the Cheat list's fired check, the flat row, the game view's card.
    assert 'el("span",{class:"t",text:checkTitle(c)})' in _function(js, "findingGroup")
    assert "labelUnder(c)" in _function(js, "findingGroup")
    assert 'el("span",{class:"t",text:checkTitle(k)})' in _function(js, "checkBlock")
    assert "labelUnder(k)" in _function(js, "checkBlock")
    assert 'el("span",{text:checkTitle(c)}),labelUnder(c),' in _function(js, "findingRow")
    assert 'el("strong",{text:checkTitle(c)})' in _function(js, "findingCard")
    assert "labelUnder(c)" in _function(js, "findingCard")
    # Small places keep the label: the Check filter (label, then the id), the quiet lists, the by_check chips.
    assert 'text:(k.label&&k.rule_id)?k.label+" ("+k.rule_id+")":(k.label||k.rule_id)' in _function(js, "viewFindings")
    assert "checkTitle" not in _function(js, "quietList") and "checkTitle" not in _function(js, "viewPlayers")


def test_headings_show_the_check_title():
    check_check_titles(page.CHEAT_PAGE_HTML)
    titled = [k for c in page.demo_data()["cheats"]["cheats"] for k in c["checks"] if k.get("title")]
    assert len(titled) >= 3 and len({k["label"] for k in titled}) < len(titled)
    assert any(not k.get("title") for c in page.demo_data()["cheats"]["cheats"] for k in c["checks"])


def check_imports_aliased(source):
    """The route fingerprint tool folds import lines into route rows: json is imported under its own alias."""
    assert not re.search(r"^\s*import\s+json\s*$", source, re.M), "plain import json"
    assert not re.search(r"^\s*from\s+json\s+import\b", source, re.M), "from json import"
    assert re.search(r"^import json as _cp_html_json$", source, re.M)


def test_json_import_is_aliased():
    with open(page.__file__, encoding="utf-8") as fh:
        check_imports_aliased(fh.read())


# The page module's companion: admin_cheat_page.py serves this module's string from its page route, and every
# route that reaches a name both modules bind (TOKEN_HEADER, LANES, CHEATS today) is one of the page's own rows.
_COMPANION = "admin_cheat_page.py"


def _binding_lines(names):
    """One pattern for every way a line can bind one of `names`, at ANY indentation: a def or class, an
    assignment (plain, annotated, tuple), an import (plain, aliased, from ... import, a name alone on a line of a
    parenthesised import). Wider than the route gate's module-scope rule (a function's local of the same name
    hits too), never narrower, and it reads no module through `ast`, so main.py costs a text scan only."""
    alt = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(
        r"^[ \t]*(?:async[ \t]+)?(?:def|class)[ \t]+(?P<d>%s)\b"
        r"|^[ \t]*(?:\w+[ \t]*,[ \t]*)*(?P<a>%s)[ \t]*(?:,[ \t]*\w+[ \t]*)*(?::[^=\n]*)?=(?!=)"
        r"|\bimport[ \t]+(?P<i>%s)\b"
        r"|\bas[ \t]+(?P<s>%s)\b"
        r"|^[ \t]*from[ \t]+\S+[ \t]+import[ \t]+[^\n#]*?\b(?P<f>%s)\b"
        r"|^[ \t]+(?P<p>%s)[ \t]*,?[ \t]*$" % ((alt,) * 6), re.M)


def check_names_own(own, sources):
    """`own`: the page module's module-level names. `sources`: {file name: text} of every OTHER api module.
    No other module may bind one of them: the route gate resolves a name in every module that binds it and folds
    each binding into the fingerprint of every route that reaches the name, so a shared name ties the page's
    text to another module's routes (the `_HELD` of card_measures and the `_uuid` of player_cards did)."""
    pat = _binding_lines(own)
    hits = []
    for fname, text in sorted(sources.items()):
        for m in pat.finditer(text):
            hits.append("%s:%d %s" % (fname, text.count("\n", 0, m.start()) + 1,
                                      next(g for g in m.groups() if g)))
    assert not hits, hits


def _page_names():
    """Every name the page module binds at module level, read from the loaded module itself (so the names of an
    if/try block count, and a mutant applied in memory is what is checked)."""
    return {n for n in vars(page) if not (n.startswith("__") and n.endswith("__"))}


def _other_api_sources():
    api = os.path.dirname(os.path.abspath(page.__file__))
    out = {}
    for fname in os.listdir(api):
        if fname.endswith(".py") and fname not in (os.path.basename(page.__file__), _COMPANION):
            with open(os.path.join(api, fname), encoding="utf-8") as fh:
                out[fname] = fh.read()
    return out


def test_the_page_module_binds_no_name_another_api_module_binds():
    own = _page_names()
    assert {"_CP_HTML_HELD", "_cp_html_uuid", "_cp_html_json", "CHEAT_PAGE_HTML"} <= own
    sources = _other_api_sources()
    assert "main.py" in sources and "card_measures.py" in sources and "player_cards.py" in sources
    check_names_own(own, sources)


def test_the_name_scan_sees_each_binding_form_control():
    """Each form of binding, written into a made-up module, is seen; the same names in plain use are not."""
    own = {"_HELD", "_uuid", "LANES", "_role"}
    for text in ("_HELD = _NAMED + ('first',)\n", "import uuid as _uuid\n", "def _role(f):\n    pass\n",
                 "    LANES: tuple = ()\n", "a, _HELD = 1, 2\n", "from x import y, _uuid\n",
                 "from x import (\n    _role,\n)\n", "import _uuid\n"):
        try:
            check_names_own(own, {"m.py": text})
        except AssertionError:
            continue
        raise AssertionError("not seen: " + text)
    check_names_own(own, {"m.py": "x = _HELD + LANES\nif _uuid == _role:\n    f(_HELD)\n"})
    check_names_own(own, {"m.py": "_HELDX = 1\nmy_uuid = 2\n"})


def test_every_state_text_is_present():
    check_state_texts(page.CHEAT_PAGE_HTML)


def test_four_tabs_and_six_reads():
    check_views(page.CHEAT_PAGE_HTML)


def test_phone_width_rules():
    check_phone_width(page.CHEAT_PAGE_HTML)


def test_three_grade_badges_red_for_posts_alone():
    check_grades(page.CHEAT_PAGE_HTML)


def test_four_states_beside_a_finding():
    check_about_states(page.CHEAT_PAGE_HTML)


def test_players_split_three_ways():
    check_players_split(page.CHEAT_PAGE_HTML)


def test_overview_plugins_first_checks_and_history():
    check_overview_v3(page.CHEAT_PAGE_HTML)


def test_findings_grouped_rarest_first():
    check_grouping(page.CHEAT_PAGE_HTML)


def test_raised_for_review_never_alone():
    check_empty_line(page.CHEAT_PAGE_HTML)


def test_demo_has_the_live_shape():
    check_live_shape(page.demo_data())


def test_demo_data_embedded_once_and_safely():
    check_demo_embedded(page.demo_page_html(), page.demo_data())
    assert page.demo_page_html().count("const DEMO_RAW=") == 1
    assert page.CHEAT_PAGE_HTML.count("DEMO_RAW") == 0


# ── ORDER-5 lane H: the page run in a small harness ─────────────────────────
#
# The served script runs in node against a fake document and a fake fetch that answers from the routes a test
# gives. The harness reports the view's text, the strip's text, the headings, the tiles, the table rows, every
# request the page made, and every error it threw. Made-up players and ids only.

import shutil  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402

import pytest  # noqa: E402

_NODE = shutil.which("node")

_HARNESS_JS = r"""
const fs=require("fs"),vm=require("vm");
const inp=JSON.parse(fs.readFileSync(process.argv[2],"utf8"));
const API="/api/v1/admin/cheat-page";
const errors=[],calls=[];
process.on("unhandledRejection",function(e){errors.push(String(e&&e.stack||e));});
class N{
  constructor(tag){this.tagName=String(tag).toUpperCase();this.children=[];this.attrs={};this._t=null;this.className="";
    this.listeners={};this.parentNode=null;this.style={};this.hidden=false;this.open=false;this.disabled=false;
    this.checked=false;this.value="";this.selected=false;}
  get firstChild(){return this.children[0]||null;}
  get options(){return this.children.filter(function(c){return c.tagName==="OPTION";});}
  appendChild(c){if(c.parentNode)c.parentNode.removeChild(c);c.parentNode=this;this.children.push(c);return c;}
  removeChild(c){const i=this.children.indexOf(c);if(i>=0)this.children.splice(i,1);c.parentNode=null;return c;}
  set textContent(v){this.children=[];this._t=String(v);}
  get textContent(){if(this.tagName==="#TEXT")return this._t;
    return (this._t||"")+this.children.map(function(c){return c.textContent;}).join("");}
  setAttribute(k,v){this.attrs[k]=String(v);}
  getAttribute(k){return Object.prototype.hasOwnProperty.call(this.attrs,k)?this.attrs[k]:null;}
  addEventListener(e,f){(this.listeners[e]=this.listeners[e]||[]).push(f);}
  querySelector(s){const t=String(s).toUpperCase();const st=this.children.slice();
    while(st.length){const c=st.shift();if(c.tagName===t)return c;st.unshift.apply(st,c.children);}return null;}
  focus(){}
}
const ids={};
const body=new N("body");
["strip","tabs","view"].forEach(function(id){const n=new N(id==="view"?"main":"div");ids[id]=n;body.appendChild(n);});
const document={createElement:function(t){return new N(t);},createElementNS:function(ns,t){return new N(t);},
  createTextNode:function(s){const n=new N("#text");n._t=String(s);return n;},
  getElementById:function(id){return ids[id]||null;},activeElement:null,visibilityState:"visible",title:"Cheat detection",body:body};
const location={hash:inp.frag,protocol:inp.protocol||"https:",pathname:"/admin/cheats",search:"",reload:function(){}};
function setUrl(u){const s=String(u||"");const i=s.indexOf("#");location.hash=i<0?"":s.slice(i);}
const history={replaceState:function(a,b,u){setUrl(u);},pushState:function(a,b,u){setUrl(u);},back:function(){}};
const store={};
const sessionStorage={getItem:function(k){return Object.prototype.hasOwnProperty.call(store,k)?store[k]:null;},
  setItem:function(k,v){store[k]=String(v);},removeItem:function(k){delete store[k];}};
function fetchFake(url,opts){
  calls.push(String(url));
  const u=new URL(String(url),"https://h");
  for(const r of inp.routes){
    const ku=new URL(API+r[0],"https://h");if(ku.pathname!==u.pathname)continue;
    let ok=true;ku.searchParams.forEach(function(v,k){if(u.searchParams.get(k)!==v)ok=false;});if(!ok)continue;
    const st=r[1],bd=JSON.stringify(r[2]);
    return Promise.resolve({ok:st>=200&&st<300,status:st,json:function(){return Promise.resolve(JSON.parse(bd));}});
  }
  return Promise.resolve({ok:false,status:404,json:function(){return Promise.resolve({detail:"not_found"});}});
}
const ctx=vm.createContext({document:document,location:location,history:history,sessionStorage:sessionStorage,
  fetch:fetchFake,URLSearchParams:URLSearchParams,URL:URL,console:console,
  setInterval:function(){return 0;},setTimeout:setTimeout,clearTimeout:clearTimeout});
ctx.window=ctx;ctx.addEventListener=function(){};ctx.scrollTo=function(){};
const INLINE={"SPAN":1,"STRONG":1,"TIME":1,"BUTTON":1,"A":1,"EM":1,"#TEXT":1,"LABEL":1};
function textOf(n){if(n.tagName==="#TEXT")return n._t;let s=n._t||"";
  n.children.forEach(function(c){const b=INLINE[c.tagName]?"":"\n";s+=b+textOf(c)+b;});return s;}
function norm(s){return s.replace(/\n\s*\n+/g,"\n").replace(/^\n+|\n+$/g,"");}
function walk(n,fn){fn(n);n.children.forEach(function(c){walk(c,fn);});}
function report(){
  const heads=[],tiles=[],rows=[];
  walk(ids.view,function(n){
    if(n.tagName==="H2"||n.tagName==="H3")heads.push(norm(textOf(n)).replace(/\n/g," "));
    if(n.className==="tile")tiles.push(n.children.map(function(c){return c.textContent;}));
    if(n.tagName==="TR")rows.push(n.children.map(function(c){return norm(textOf(c)).replace(/\n/g," | ");}));
  });
  return {view:norm(textOf(ids.view)),strip:norm(textOf(ids.strip)),heads:heads,tiles:tiles,rows:rows,calls:calls,
    errors:errors,title:document.title,body:norm(textOf(body))};
}
(async function(){
  try{inp.scripts.forEach(function(s){vm.runInContext(s,ctx);});}catch(e){errors.push(String(e&&e.stack||e));}
  for(let i=0;i<40;i++)await new Promise(function(r){setTimeout(r,20);});
  process.stdout.write(JSON.stringify(report()));
})();
"""


def _scripts(html):
    out, at = [], 0
    while True:
        a = html.find("<script>", at)
        if a < 0:
            return out
        b = html.index("</script>", a)
        out.append(html[a + len("<script>"):b])
        at = b


def _run_page(html, frag, routes):
    """Run the document's script(s) in node; routes: [(path with optional query, status, body), ...]."""
    if not _NODE:
        pytest.skip("node is not installed on this machine: the page's script cannot run here")
    with tempfile.TemporaryDirectory() as d:
        hj = os.path.join(d, "harness.js")
        ij = os.path.join(d, "in.json")
        with open(hj, "w", encoding="utf-8") as fh:
            fh.write(_HARNESS_JS)
        with open(ij, "w", encoding="utf-8") as fh:
            json.dump({"frag": frag, "routes": [list(r) for r in routes], "scripts": _scripts(html)}, fh)
        r = subprocess.run([_NODE, hj, ij], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-3000:]
    return json.loads(r.stdout)


def _ok(out):
    assert out["errors"] == [], out["errors"]
    return out


_ONE = {"steam_id": "pone", "name": "Player One", "side": "p1"}
_TWO = {"steam_id": "ptwo", "name": "Player Two", "side": "p2"}


def _players(marked=None, witness=None, state="named"):
    out = []
    for p in (_ONE, _TWO):
        q = dict(p, marked=None, role=None)
        if state == "named" and marked:
            q["marked"] = p["steam_id"] == marked
            q["role"] = "marked" if p["steam_id"] == marked else ("witness" if p["steam_id"] == witness else None)
        out.append(q)
    return out


def _finding(fid, rule="rx1", match="m1", state="named", marked="pone", witness=None, rev="revA", **kw):
    f = {"id": fid, "found_at": "2026-12-19T20:00:00+00:00", "changed_at": None, "scope": "game", "lane": "combat",
         "rules_rev": rev,
         "check": {"rule_id": rule, "label": "Label " + rule, "effect": "flag", "cheat": "aimbot",
                   "cheat_name": "Aimbot", "known": True, "grade": "recorded"},
         "sentence": "Looks at a made-up thing.", "rendered": "raised for review", "numbers": [], "notes": [],
         "truncated": False,
         "game": {"match_id": match, "code": match, "ended_at": "2026-12-19T19:00:00+00:00", "mode": "ranked_1v1",
                  "series_id": None},
         "players": _players(marked if state == "named" else None, witness, state), "flag": None,
         "about_state": state, "plugin": None, "recorded_by": []}
    f.update(kw)
    return f


def _check(rule, fired, base, **kw):
    k = {"rule_id": rule, "label": "Label " + rule, "lane": "combat", "scope": "game", "effect": "flag",
         "posts": False, "post_since": None, "sentence": "Looks at " + rule + ".", "line": None, "condition": None,
         "measures": [], "games_judged": base, "games_judged_this_rule_set": base, "times_fired": fired,
         "games_fired": fired, "rate_pct": (100.0 * fired / base) if base else None, "players_in_games": 2,
         "players_marked": None, "last_fired": None, "little_data": False, "counted": True, "counted_words": None,
         "daily": None, "grade": "recorded", "about": None}
    k.update(kw)
    return k


def _cheats(checks, days=30, rev="revA"):
    return {"generated_at": "2026-12-19T21:00:00+00:00", "days": days, "rules_rev": rev, "rules_state": "loaded",
            "games_judged": {"combat": 100}, "games_ended": 100,
            "cheats": [{"key": "aimbot", "name": "Aimbot", "order": 4, "words": "Aim.", "games_fired": 1,
                        "findings": 1, "checks": checks}], "retired": []}


def _overview(**kw):
    ov = {"generated_at": "2026-12-19T21:00:00+00:00",
          "judging": {"on": True, "summary": "Judging is ON.", "rules": {"state": "loaded", "rev": "revA"},
                      "workers": {}, "last_pass_at": None},
          "modes": [], "days": [], "coverage": {}, "checks": None, "plugins": [], "history": None,
          "rules_state": "loaded", "rules_rev": "revA"}
    ov.update(kw)
    return ov


def _findings_answer(items, **kw):
    a = {"generated_at": "2026-12-19T21:00:00+00:00", "limit": 200, "next_before": None, "items": items,
         "rules_state": "loaded", "rules_rev": "revA"}
    a.update(kw)
    return a


def _player_answer(**kw):
    a = {"generated_at": "2026-12-19T21:00:00+00:00", "days": 90, "player": {"steam_id": "pone", "name": "Player One"},
         "games_played": 10, "games_judged": {"combat": 5}, "games_judged_any": 5, "by_cheat": [], "findings": [],
         "flags": [], "games_named": 1, "games_source": 0, "games_unnamed": 1, "findings_capped": False,
         "plugins": [], "rules_state": "loaded", "rules_rev": "revA"}
    a.update(kw)
    return a


def _base_routes(cheats=None, findings=None, player=None):
    return [("/overview", 200, _overview()), ("/cheats", 200, cheats or _cheats([])),
            ("/findings", 200, findings or _findings_answer([])), ("/player", 200, player or _player_answer())]


def _between(text, item, start, end=None):
    """True when item stands after the heading start and before the heading end (or the end of the text)."""
    a = text.index(start)
    b = text.index(end, a) if end else len(text)
    i = text.find(item, a)
    return 0 <= i < b


# 15: a flag counts as about the player only when the server says the flag is about them (C7).
def test_r1_15_flags_count_as_about_the_player_only_when_the_flag_says_so():
    flags = [{"id": "fa", "match_id": "m1", "reason": "review", "created_at": "2026-12-19T20:00:00+00:00",
              "reviewed_at": None, "about_this_player": False},
             {"id": "fb", "match_id": "m2", "reason": "review", "created_at": "2026-12-18T20:00:00+00:00",
              "reviewed_at": None, "about_this_player": True}]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&player=pone", _base_routes(player=_player_answer(flags=flags))))
    assert ["1", "flags about this player posted to admins"] in out["tiles"], out["tiles"]
    assert "Posted to admins about this player" in out["heads"], out["heads"]
    assert "Posted to admins about the other player" in out["heads"], out["heads"]
    # A flag row that names no subject (about_this_player null, or an older answer without it): never "about".
    for v in (None, "absent"):
        fl = [dict(flags[0]), dict(flags[1])]
        for x in fl:
            if v == "absent":
                del x["about_this_player"]
            else:
                x["about_this_player"] = None
        out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&player=pone", _base_routes(player=_player_answer(flags=fl))))
        assert "Flags on games this player took part in" in out["heads"], out["heads"]
        assert ["2", "flags posted on games this player took part in"] in out["tiles"], out["tiles"]
        assert not any("about this player" in t[1] and "flag" in t[1] for t in out["tiles"]), out["tiles"]


# 16 (with the page's side of 14): only a finding that names this player stands under "about"; a finding that
# names nobody has its own heading, whatever its `marked` fields say.
def test_r1_16_unnamed_findings_never_stand_under_about_this_player():
    contradict = _finding(4, rule="rcontra", state="unknown")
    contradict["players"][0]["marked"] = True  # about_state "unknown" wins over a stray marked
    unread = _finding(6, rule="runread", unreadable=True)  # marks Player One, but its details could not be read
    nullm = _finding(7, rule="rnullm", state="named", marked=None)  # named, yet no player marked: nobody
    items = [_finding(1, rule="rme"), _finding(2, rule="rother", marked="ptwo", witness="pone"),
             _finding(3, rule="runknown", state="unknown"), contradict, unread, nullm]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&player=pone",
                        _base_routes(findings=_findings_answer(items))))
    v = out["view"]
    about, other, nobody = ("Findings about Player One", "Findings about the other player in Player One's games",
                            "In this player's games, nobody named")
    for h in (about, other, nobody):
        assert h in out["heads"], (h, out["heads"])
    assert _between(v, "Label rme", about, other)
    assert _between(v, "Label rother", other, nobody)
    for r in ("runknown", "rcontra", "runread", "rnullm"):
        assert _between(v, "Label " + r, nobody), r
        assert not _between(v, "Label " + r, about, other), r


def test_r1_16_the_ranking_never_calls_a_mixed_count_about_them():
    rows = [{"steam_id": "pone", "name": "Player One", "games_played": 10, "games_with_finding": 3, "pct": 30.0,
             "findings": 4, "flags": 0, "by_cheat": {"aimbot": 3}}]
    routes = _base_routes() + [("/players", 200, {"generated_at": "x", "days": 30, "limit": 100, "players": rows})]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=players", routes))
    head = out["rows"][0]
    bc = [h for h in head if h.startswith("By cheat")]
    assert bc and not any("about them" in h for h in bc), head


# 62: a group's players line counts distinct games, and never calls a finding a game.
def test_r1_62_group_players_count_distinct_games():
    items = [_finding(1, rule="rg", state="unknown", match="m1"), _finding(2, rule="rg", state="unknown", match="m1"),
             _finding(3, rule="rh", marked="pone", match="m2"), _finding(4, rule="rh", marked="pone", match="m2")]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=findings",
                        _base_routes(findings=_findings_answer(items))))
    v = out["view"]
    assert "2 of their games" not in v, v
    assert "Player One: nobody named in 1 game" in v, v
    assert "Player One: about them in 1 game" in v, v


# 27: a rate is shown only from the cheat list of the view's own window and the finding's own rule set.
def test_r1_27_rates_come_from_the_views_own_window_and_rule_set():
    items = [_finding(1, rule="rw")]
    r30 = _cheats([_check("rw", 5, 100)], days=30)
    r90 = _cheats([_check("rw", 7, 300)], days=90)
    routes = [("/overview", 200, _overview()), ("/cheats?days=30", 200, r30), ("/cheats?days=90", 200, r90),
              ("/findings", 200, _findings_answer(items)), ("/player", 200, _player_answer())]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&player=pone", routes))
    assert "Seen in 7 of 300 judged games" in out["view"], out["view"]
    assert "of 100 judged" not in out["view"]
    assert not any("/cheats?days=30" in c for c in out["calls"]), out["calls"]
    # The window's cheat list is of another rule set than the finding: no rate at all.
    routes[2] = ("/cheats?days=90", 200, _cheats([_check("rw", 7, 300)], days=90, rev="revB"))
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&player=pone", routes))
    assert "Seen in" not in out["view"], out["view"]


# 35: games judged is the server's distinct count over all lanes, never the largest lane's count.
def test_r1_35_games_judged_is_the_distinct_count_never_the_largest_lane():
    day = {"day": "2026-12-19", "games_ended": 3, "judged": {"seat": 1, "card": 1, "combat": 0, "identity_clock": 0},
           "judged_any": 2, "findings": 0, "flags_posted": 0}
    cov = {"7": {"games": 3, "judged_any": 2, "lanes": {"seat": {"one": 1, "both": 1, "judged": 1}}}}
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok", [("/overview", 200, _overview(days=[day], coverage=cov))]))
    tiles = {t[1].split(" (")[0]: t[0] for t in out["tiles"]}
    assert tiles.get("games judged") == "2", out["tiles"]
    assert any("2 judged in any kind of evidence" in h for r in out["rows"] for h in r), out["rows"]
    # An answer without the distinct count: the page says it does not know, and does not break.
    d2 = dict(day)
    del d2["judged_any"]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok", [("/overview", 200, _overview(days=[d2]))]))
    tiles = {t[1].split(" (")[0]: t[0] for t in out["tiles"]}
    assert tiles.get("games judged") == "unknown", out["tiles"]
    # The player's tile.
    pa = _player_answer(games_judged={"seat": 1, "card": 1}, games_judged_any=2)
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&player=pone", _base_routes(player=pa)))
    assert any(t[0] == "2" and t[1].startswith("games judged") for t in out["tiles"]), out["tiles"]
    pa = _player_answer(games_judged={"seat": 3, "card": 1})
    del pa["games_judged_any"]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&player=pone", _base_routes(player=pa)))
    assert any(t[0] == "unknown" and t[1].startswith("games judged") for t in out["tiles"]), out["tiles"]


# 36: the history line shows its own counts.
def test_r1_36_the_history_line_shows_its_counts():
    hist = {"findings": 12, "rule_sets": 2, "words": "Findings of earlier rule sets; not shown."}
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok", [("/overview", 200, _overview(history=hist))]))
    assert "12 findings from 2 earlier rule sets" in out["view"], out["view"]


# 60: quiet checks stand under their own base.
def test_r1_60_quiet_checks_each_stand_under_their_own_base():
    ch = _cheats([_check("rqa", 0, 100), _check("rqb", 0, 10)])
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=cheats", _base_routes(cheats=ch)))
    v = out["view"]
    a = "nothing found on games that ended in the last 30 days (100 games judged)"
    b = "nothing found on games that ended in the last 30 days (10 games judged)"
    assert a in v and b in v, v
    assert _between(v, "Label rqa", a, b) and _between(v, "Label rqb", b)


# 61: "rarest first" is games fired over games judged, not the number of rows loaded.
def test_r1_61_rarest_first_sorts_by_games_fired_over_games_judged():
    # rmany: 10 rows in 3 games, fired in 3 of 300 judged games (1 percent). rfew: 2 rows in 1 game, fired in
    # 5 of 100 (5 percent). Fewest rows or fewest games would put rfew first; the rate puts rmany first.
    items = [_finding(i, rule="rmany", match="m%d" % (1 + i % 3)) for i in range(1, 11)]
    items += [_finding(11, rule="rfew", match="m9"), _finding(12, rule="rfew", match="m9")]
    ch = _cheats([_check("rmany", 3, 300), _check("rfew", 5, 100)])
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=findings",
                        _base_routes(cheats=ch, findings=_findings_answer(items))))
    v = out["view"]
    at = v.index("findings from 2 checks")  # after the filter bar, whose Check list names both
    assert at < v.index("Label rmany", at) < v.index("Label rfew", at), v


# 63: the served document holds no demo at all; the demo document is built by a function production never calls.
def test_r1_63_the_served_document_holds_no_demo_and_import_builds_none():
    served = page.CHEAT_PAGE_HTML
    assert "demo" not in served.lower(), served[max(0, served.lower().find("demo") - 60):][:160]
    size = len(served.encode("utf-8"))
    assert size < 96 * 1024, size
    # Importing builds no demo data: no module-level name holds it, and no top-level statement calls a demo builder.
    assert not hasattr(page, "DEMO_DATA")
    import ast
    with open(page.__file__, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)):
            continue
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                name = getattr(sub.func, "id", "") or getattr(sub.func, "attr", "")
                assert "demo" not in name.lower(), name
    # The preview tool's document still renders the made-up month and asks the network for nothing.
    out = _ok(_run_page(page.demo_page_html(), "#demo&tab=overview", []))
    assert out["calls"] == [], out["calls"]
    assert "JUDGING ON" in out["strip"], out["strip"]
    assert "DEMO: made-up data, no server" in out["body"], out["body"][:300]
    assert out["title"].startswith("DEMO - ")


# 64: one request per answer per view; the overview is asked for once on open.
def test_r1_64_the_overview_is_asked_for_once_on_open():
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok", [("/overview", 200, _overview())]))
    assert sum(1 for c in out["calls"] if "/overview" in c) == 1, out["calls"]
    assert "JUDGING ON" in out["strip"]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&player=pone", _base_routes()))
    paths = [c.split("?")[0].rsplit("/", 1)[-1] for c in out["calls"]]
    for p in ("overview", "cheats", "player"):
        assert paths.count(p) == 1, (p, out["calls"])


# 14, the page's side: in a game, a finding stands under a player only when it names that player.
def test_r1_14_a_null_marked_never_puts_a_finding_under_a_player():
    stray = _finding(9, rule="rstray", state="unknown")  # sent in a column by mistake: marked null for both
    named = _finding(8, rule="rnamed", marked="pone")
    game = {"generated_at": "x", "game": {"match_id": "m1", "code": "m1", "ended_at": None, "mode": "ranked_1v1",
                                          "series_id": None, "rounds": [3, 1]},
            "columns": [{"player": _ONE, "findings": [named, stray], "witnessed": [], "lanes": {}},
                        {"player": _TWO, "findings": [], "witnessed": [], "lanes": {}}],
            "both": [], "judged": {}, "flags": [], "rules_state": "loaded", "rules_rev": "revA"}
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&game=m1", _base_routes() + [("/game", 200, game)]))
    v = out["view"]
    shared = "Findings that do not say which player they are about"
    assert shared in out["heads"], out["heads"]
    assert _between(v, "Label rstray", shared, "Findings about this player")
    assert not _between(v, "Label rstray", "Findings about this player")
    assert _between(v, "Label rnamed", "Findings about this player")


# The new words of the wire (ORDER-5, the end of lane H): each is read, and each may be absent.
def test_wire_no_rule_set_loaded_is_said_where_lists_would_be_empty():
    for path, frag in (("/findings", "#t=tok&tab=findings"), ("/player", "#t=tok&player=pone")):
        routes = _base_routes(findings=_findings_answer([], rules_state="absent", rules_rev=None),
                              player=_player_answer(rules_state="absent", rules_rev=None))
        out = _ok(_run_page(page.CHEAT_PAGE_HTML, frag, routes))
        assert "No rule set is loaded" in out["view"], (path, out["view"])
        assert "Nothing fired" not in out["view"], (path, out["view"])


def test_wire_an_unreadable_finding_shows_one_sentence_and_names_nobody():
    f = _finding(1, rule="ru", unreadable=True, rendered="ratio 99 percent",
                 numbers=[[{"name": "x", "label": "made-up ratio", "value": 0.99, "unit": "ratio",
                            "compare_to": None}]],
                 sentence="This finding's stored details could not be read.")
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=findings", _base_routes(findings=_findings_answer([f]))))
    v = out["view"]
    assert "This finding's stored details could not be read." in v, v
    assert "made-up ratio" not in v and "ratio 99 percent" not in v, v
    assert "about this player" not in " ".join(r[-1] for r in out["rows"] if len(r) > 1), out["rows"]


def test_wire_plugin_names_stand_beside_their_own_player():
    plugin = {"names": ["made.up.a", "made.up.b"], "shown": ["made.up.a", "made.up.b"], "source": "finding",
              "by_player": [{"steam_id": "pone", "names": ["made.up.a"], "shown": ["made.up.a"]},
                            {"steam_id": "ptwo", "names": ["made.up.b"], "shown": ["made.up.b"]}]}
    f = _finding(1, rule="rp", plugin=plugin)
    f["players"][1]["marked"], f["players"][1]["role"] = True, "marked"  # both marked: one name list each
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=findings", _base_routes(findings=_findings_answer([f]))))
    cell = [r for r in out["rows"] if any("Player One" in c for c in r)][0][-1]
    a, b = cell.index("Player One"), cell.index("Player Two")
    assert a < cell.index("made.up.a") < b < cell.index("made.up.b"), cell
    # Without by_player the page gives nobody the finding's whole list.
    del plugin["by_player"]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=findings", _base_routes(findings=_findings_answer([f]))))
    cell = [r for r in out["rows"] if any("Player One" in c for c in r)][0][-1]
    assert "made.up" not in cell, cell


def test_wire_a_cut_list_says_showing_n_of_m():
    named = _finding(8, rule="rn", marked="pone")
    game = {"generated_at": "x", "game": {"match_id": "m1", "code": "m1", "ended_at": None, "mode": "ranked_1v1",
                                          "series_id": None, "rounds": None},
            "columns": [{"player": _ONE, "findings": [named], "witnessed": [], "lanes": {}},
                        {"player": _TWO, "findings": [], "witnessed": [], "lanes": {}}],
            "both": [_finding(9, rule="ru", state="unknown")], "judged": {}, "flags": [], "findings_total": 5}
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&game=m1", _base_routes() + [("/game", 200, game)]))
    assert "Showing 2 of 5 findings of this game." in out["view"], out["view"]
    del game["findings_total"]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&game=m1", _base_routes() + [("/game", 200, game)]))
    assert "Showing" not in out["view"]
    pa = _player_answer(findings_total=300)
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&player=pone",
                        _base_routes(player=pa, findings=_findings_answer([named]))))
    assert "Showing 1 of 300 findings of this player's games." in out["view"], out["view"]


def test_wire_a_partial_count_of_players_says_at_least():
    ch = _cheats([_check("rpm", 3, 100, players_marked=4, players_marked_partial=True)])
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=cheats", _base_routes(cheats=ch)))
    assert "at least 4 different players" in out["view"], out["view"]
    ch = _cheats([_check("rpm", 3, 100, players_marked=4)])
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=cheats", _base_routes(cheats=ch)))
    assert "about 4 different players" in out["view"] and "at least" not in out["view"], out["view"]


def test_wire_a_slow_view_says_try_a_shorter_time_range():
    routes = [("/overview", 200, _overview()), ("/cheats", 200, _cheats([])),
              ("/findings", 503, {"detail": "cheat_page_slow"})]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=findings", routes))
    assert "This view took too long. Try a shorter time range." in out["view"], out["view"]
    assert "audit" not in out["view"], out["view"]


# The integrator's addition to lane H (20 Dec): a time range says what it selects, and when the overview's two
# counts differ, one plain line says how many findings stand outside the 30-day range.
_ALL_LINE = ("40 findings in all; 30 on games that ended in the last 30 days. The rest are on games this range "
             "does not count, such as older games, games made invalid and games no longer stored. A time range "
             "counts only ranked games that ended in it and are still valid and stored.")


def test_add_a_time_range_says_it_selects_games_by_when_they_ended():
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=findings", _base_routes()))
    assert "Games that ended in the last 30 days" in out["view"], out["view"]
    assert "Last 30 days" not in out["view"], out["view"]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&player=pone", _base_routes()))
    assert "Games that ended in the last 90 days." in out["view"], out["view"]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok", [("/overview", 200, _overview())]))
    assert "Games that ended in the last 30 days" in out["heads"], out["heads"]


def test_add_one_line_says_how_many_findings_stand_outside_the_range():
    ov = _overview(findings_all_time=40, findings_in_window=30)
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok", [("/overview", 200, ov)]))
    assert out["view"].count(_ALL_LINE) == 1, out["view"]
    routes = [("/overview", 200, ov), ("/cheats", 200, _cheats([])), ("/findings", 200, _findings_answer([]))]
    out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok&tab=findings", routes))
    assert out["view"].count(_ALL_LINE) == 1, out["view"]
    assert sum(1 for c in out["calls"] if "/overview" in c) == 1, out["calls"]
    # Equal counts, or either count absent: no line, and nothing breaks.
    for kw in ({"findings_all_time": 30, "findings_in_window": 30}, {"findings_all_time": 40}, {}):
        out = _ok(_run_page(page.CHEAT_PAGE_HTML, "#t=tok", [("/overview", 200, _overview(**kw))]))
        assert "in all;" not in out["view"], (kw, out["view"])
