"""CLIENT-FOLD-4-FIX2: what the client's sources must say for the fixes after the
client join's confirming round. Each class is enumerated from its OPERATION by a
census that reads plugin/ (never a hand list of names), and each census has a
negative control: a site planted on a copy turns it red. Every claim runs three
ways through _source_claims._check (the tree green, a named mutation red, a
control edit green); the fold's mutant runner prints one line per mutation. The
pure rules run in the client rules harness (suite "overlay").
"""
import re

import _admin_routes as ar
import _surface_graph as sg
from _source_claims import CsParseError, _body, _check, _replace, _replace_within, _tree  # noqa: F401  (_tree: the mutant runner)
from test_client_fold_fix1 import (_close, _code, _comment_in, _drop, _in, _m, _masked_of, _methods, _once, _order,  # noqa: F401
                                   _plugin, _statics)

AC, NU, NA, CU, BA, PRU, OR = "ApiClient.cs", "NativeUI.cs", "NativeUI.Admin.cs", "CompetitiveUI.cs", "BanAdminUI.cs", "PlayerReportUI.cs", "OverlayRules.cs"
COMMENT = "            /* control edit */\n"
MUTE_SIG = "public static void AdminChatMute(string steamId, string targetSteamId, string channel,"


def _plant(fname, anchor, text):
    """A planted site on a copy: `text` inserted right after `anchor`."""
    return lambda s: _replace(s, fname, anchor, anchor + text)


# == H2: an admin or moderator completion acts only under the authority it was sent under ==
#
# OPERATION: every request call in plugin/ (GetRequest, PostRequest, PostRequestWithRetry,
# PostRequestRaw, SendRequest and the admin GET helper FetchAdminRead) and the route its
# method names. The server's own route table (backend/api, _admin_routes.py) says which
# routes it answers only for an admin or a moderator; a route it does not hold stands in
# _admin_routes.ELSEWHERE with its contract's class, or the census is red.

_SITES = {}


def _sites(src):
    key = tuple(id(src[f]) for f in sorted(src) if f.endswith(".cs") and "/" not in f)
    if key not in _SITES:
        _SITES.clear()
        _SITES[key] = ar.request_sites(src, _methods)
    return _SITES[key]


def _admin_methods(src):
    """The ApiClient methods that send a request to an admin or moderator route."""
    out = set()
    for s in _sites(src):
        if s["file"] == AC and "admin" in s["classes"].values():
            out.add(s["method"])
    return out


def _request_methods(src):
    return {s["method"] for s in _sites(src) if s["file"] == AC}


def _h2_census(src):
    sites = _sites(src)
    unmatched = sorted({(s["file"], s["method"], s["verb"], p) for s in sites for p, c in s["classes"].items() if c == "unmatched"})
    assert not unmatched, "a request route the census cannot classify (add it to the server table or ELSEWHERE): %r" % unmatched[:4]
    helper = [s for s in sites if s["file"] == AC and s["method"] == "FetchAdminRead"]
    assert len(helper) == 1 and helper[0]["callback_text"].startswith("UnderSameAuthority("), "the admin GET helper's answer is taken under any epoch"
    admin = [s for s in sites if "admin" in s["classes"].values()]
    assert len(admin) >= 45, "the census finds %d admin request calls, fewer than the tree holds" % len(admin)
    bad = []
    for s in admin:
        if s["kind"] == "FetchAdminRead":
            assert set(s["classes"].values()) == {"admin"}, "%s: the admin GET helper is asked for a route that is not an admin route" % s["method"]
            continue
        if not s["callback_text"].startswith("UnderSameAuthority("):
            bad.append("%s.%s %s" % (s["file"], s["method"], s["kind"]))
    assert not bad, "completions of admin or moderator requests taken under any epoch: %s" % ", ".join(bad)


def _completions(src):
    """(file, method, the completion's text): every UnderSameAuthority answer in ApiClient
    and every lambda handed to an admin request method by any plugin file."""
    adm = _admin_methods(src)
    out = []
    m = _masked_of(src[AC])
    t = src[AC]
    for mo in re.finditer(r"\bUnderSameAuthority\(", m):
        e = _close(m, mo.end() - 1, "(", ")")
        out.append((AC, "UnderSameAuthority@%d" % t.count("\n", 0, mo.start()), t[mo.end():e - 1]))
    call = re.compile(r"\bApiClient\.(\w+)\(")
    for f, text in _plugin(src):
        mm = _masked_of(text)
        if "ApiClient." not in mm:
            continue
        for mo in call.finditer(mm):
            if mo.group(1) not in adm:
                continue
            for a, b in ar._args(mm, mo.end() - 1):
                if "=>" in mm[a:b]:
                    out.append((f, mo.group(1), text[a:b]))
                    continue
                # a completion handed over by name: the nearest local lambda of that name before the call
                name = re.match(r"\s*(\w+)\s*$", mm[a:b])
                if not name:
                    continue
                decl = None
                for d in re.finditer(r"(?<![\w.])" + name.group(1) + r"\s*=\s*\([^()]*\)\s*=>", mm[:a]):
                    decl = d
                if decl and mm.rfind("\n        }", decl.end(), a) == -1:   # inside the same method
                    end = mm.find(";", decl.end())
                    depth, j = 0, decl.end()
                    while j < len(mm):
                        ch = mm[j]
                        depth += 1 if ch in "([{" else -1 if ch in ")]}" else 0
                        if ch == ";" and depth == 0:
                            end = j
                            break
                        j += 1
                    out.append((f, mo.group(1) + " (by name)", text[decl.end():end]))
    return out


def _follow_census(src):
    reqs = _request_methods(src)
    comps = _completions(src)
    assert len(comps) >= 50, "the census finds %d completions, fewer than the tree holds" % len(comps)
    call = re.compile(r"(?<![\w.])(?:ApiClient\.)?(\w+)\(\s*([^,()]*)")
    bad = []
    for f, where, text in comps:
        for mo in call.finditer(text):
            if mo.group(1) not in reqs:
                continue
            pre = text[:mo.start()]
            fu = re.search(r"FollowUp\(AuthorityNeed\.\w+,\s*(\w+)\s*=>\s*(?:Plugin\.Instance\.StartCoroutine\(\s*)?$", pre)
            arg = mo.group(2).strip()
            if not fu or (arg and arg != fu.group(1)):
                bad.append("%s %s: %s(%s" % (f, where, mo.group(1), mo.group(2).strip()))
    assert not bad, "follow-up requests built from values captured for the first request: %s" % "; ".join(bad[:40])
    fu = _body(src[AC], "internal static void FollowUp(AuthorityNeed need, Action<string> send)")
    _order(fu, "string sid = AuthorityRules.FollowUpId(MatchTracker.LocalSteamId, need, IsAdmin, IsChatModerator);", "if (sid != null) send(sid);")
    under = _body(src[AC], "private static Action<bool, string> UnderSameAuthority(Action<bool, string> answer)")
    _order(under, "int sent = _authorityEpoch;", "return AuthorityRules.Under(() => _authorityEpoch, sent, answer,", "AnswerNote(ok, body)")
    rule = _body(src[OR], "internal static Action<bool, string> Under(Func<int> current, int sent, Action<bool, string> answer,")
    _order(rule, "if (sent == current()) answer(ok, body);", "else if (dropped != null) dropped(ok, body);")


def _h2_unwrap_mutants(src):
    """One mutant per admin request call: its completion taken out of the epoch rule."""
    out = []
    seen = {}
    for s in _sites(src):
        if s["kind"] == "FetchAdminRead" or "admin" not in s["classes"].values() or s["file"] != AC:
            continue
        cb = s["callback_text"]
        if not cb.startswith("UnderSameAuthority("):
            continue
        n = seen.get(s["method"], 0)
        seen[s["method"]] = n + 1
        sig = [ln.strip() for ln in src[AC].splitlines() if re.match(r"\s+(?:public|internal|private) static [^=;]*\b" + s["method"] + r"\s*\(", ln)]
        if len(sig) != 1:
            continue
        kind = "read" if s["verb"] == "GET" else "write"
        out.append(_m("M-H2-%s %s's %s completion taken out of the epoch rule%s" % (kind, s["method"], kind, "" if n == 0 else " (%d)" % n),
                      lambda x, sg=sig[0], k=n: _unwrap_nth(x, sg, k)))
    return out


def _unwrap_nth(src, sig, k):
    s = dict(src)
    t = s[AC]
    i = t.index(sig)
    for _ in range(k + 1):
        i = t.index("UnderSameAuthority(", i + 1)
    s[AC] = t[:i] + "(" + t[i + len("UnderSameAuthority("):]
    m = _masked_of(s[AC])
    e = _close(m, i, "(", ")")
    # the wrapper's own closing parenthesis goes with it
    s[AC] = s[AC][:e] + s[AC][e + 1:] if s[AC][e] == ")" else s[AC]
    return s


def test_h2_every_admin_request_completion_is_under_the_epoch_it_was_sent_under():
    ctl = _comment_in(AC, "        internal static void FollowUp(AuthorityNeed need, Action<string> send)")
    muts = _h2_unwrap_mutants(_tree())
    assert len(muts) >= 40, len(muts)
    for mut in muts:
        _check(_h2_census, mut, ctl)


def test_h2_the_route_census_is_red_for_a_route_it_cannot_classify_and_for_a_completion_without_the_rule():
    ctl = _comment_in(AC, "        internal static void FollowUp(AuthorityNeed need, Action<string> send)")
    anchor = "        internal static void FollowUp(AuthorityNeed need, Action<string> send)\n"
    _check(_h2_census, _m("M-H2-plant-route a request of a route no table holds",
                          lambda s: _replace(s, AC, anchor, "        internal static void PlantRoute() { Plugin.Instance.StartCoroutine(GetRequest($\"{baseUrl}/api/v1/plant/nowhere\", (ok, body) => { })); }\n\n" + anchor)), ctl)
    _check(_h2_census, _m("M-H2-plant-admin an admin read planted without the epoch rule",
                          lambda s: _replace(s, AC, anchor, "        internal static void PlantAdmin(string sid) { Plugin.Instance.StartCoroutine(GetRequest($\"{baseUrl}/api/v1/admin/banned-users?admin_steam_id={sid}\", (ok, body) => { })); }\n\n" + anchor)), ctl)


# The server census reads a route as admin when its handler calls an authority check or hands one to a call by
# value. Since item 43 (main ed448017, joined at ecc5ab00) the quarantine list runs its admin check through the read
# handle (`await h.run(_require_admin, ...)` inside _triage_read_txn's read); a census that saw calls alone read
# that route as open, and the client's quarantine read fell out of every admin census of this file.
_ROUTES_PLANT = (
    '@app.get("/api/v1/plant/call")\n'
    'async def plant_call(db=None):\n'
    '    await _require_admin(db, 1)\n'
    '    return 1\n'
    '\n'
    '@app.get("/api/v1/plant/value")\n'
    'async def plant_value(db=None):\n'
    '    async def read(h):\n'
    '        await h.run(_require_admin, 1, 2)\n'
    '    return await _plant_txn(db, read)\n'
    '\n'
    'def _plant_gate(h):\n'
    '    return h.run(_verify_admin_hmac, 1)\n'
    '\n'
    '@app.get("/api/v1/plant/helper")\n'
    'async def plant_helper(db=None):\n'
    '    return await _plant_gate(db)\n'
    '\n'
    '@app.get("/api/v1/plant/prose")\n'
    'async def plant_prose(db=None):\n'
    '    """No check of its own (_require_admin)."""\n'
    '    return 1\n'
)


def test_h2_a_check_handed_by_value_makes_its_route_admin(monkeypatch):
    got = {p: a for _, p, a in ar.routes_of([("plant.py", _ROUTES_PLANT)])}
    assert got == {"/api/v1/plant/call": True, "/api/v1/plant/value": True,
                   "/api/v1/plant/helper": True, "/api/v1/plant/prose": False}, got
    # the tree: the quarantine list is an admin route, and its client read is an admin request method
    assert ar.classify("GET", "/api/v1/admin/quarantine") == "admin"
    assert "FetchAdminQuarantine" in _admin_methods(_tree())
    # negative control: without the by-value reading the handed-on checks read as open, the called one stays admin
    monkeypatch.setattr(ar, "PASSED", re.compile(r"(?!x)x"))
    blind = {p: a for _, p, a in ar.routes_of([("plant.py", _ROUTES_PLANT)])}
    assert blind == {"/api/v1/plant/call": True, "/api/v1/plant/value": False,
                     "/api/v1/plant/helper": False, "/api/v1/plant/prose": False}, blind


# The by-value reading's reach on the api tree, named before it was measured on a seat (a text pass over
# backend/api/*.py on 1 Dec 2026: the three handlers that run `h.run(_require_admin, ...)`, nothing else). A route
# or a helper that the reading moves beyond these is red here by name: a docstring or a tuple that names a check
# with a comma after it, or a new handler that hands a check on (then name it here, with its reason).
REACH_ROUTES = {
    ("GET", "/api/v1/admin/quarantine"),
    ("GET", "/api/v1/admin/quarantine/triage"),
    ("GET", "/api/v1/admin/quarantine/triage/{mode}/{group_id}"),
}
REACH_HELPERS = {"admin_list_quarantine", "admin_quarantine_triage", "admin_quarantine_triage_group"}
_REACH_PROSE = (
    '@app.get("/api/v1/plant/prose_tuple")\n'
    'async def plant_prose_tuple(db=None):\n'
    '    """Checked by the caller (_require_admin, as the list says)."""\n'
    '    return 1\n'
)


def _reach(texts, monkeypatch):
    on_routes, on_helpers = ar.routes_of(texts), ar.authority_helpers(texts)
    with monkeypatch.context() as mp:
        mp.setattr(ar, "PASSED", re.compile(r"(?!x)x"))
        off_routes, off_helpers = ar.routes_of(texts), ar.authority_helpers(texts)
    assert [(v, p) for v, p, _ in on_routes] == [(v, p) for v, p, _ in off_routes]
    assert off_helpers <= on_helpers, sorted(off_helpers - on_helpers)
    moved = {(v, p) for (v, p, a), (_, _, b) in zip(on_routes, off_routes) if a != b}
    assert all(a for v, p, a in on_routes if (v, p) in moved), "the reading made a route open"
    return moved, on_helpers - off_helpers


def test_h2_the_by_value_reading_moves_exactly_the_named_routes_and_helpers(monkeypatch):
    texts = ar._texts()
    moved, helpers = _reach(texts, monkeypatch)
    assert moved == REACH_ROUTES, ("routes", sorted(moved ^ REACH_ROUTES))
    assert helpers == REACH_HELPERS, ("helpers", sorted(helpers ^ REACH_HELPERS))
    # negative control: prose naming a check with a comma after it moves one more route and one more helper, by name
    moved2, helpers2 = _reach(texts + [("plant.py", _REACH_PROSE)], monkeypatch)
    assert moved2 - REACH_ROUTES == {("GET", "/api/v1/plant/prose_tuple")}, sorted(moved2 ^ REACH_ROUTES)
    assert helpers2 - REACH_HELPERS == {"plant_prose_tuple"}, sorted(helpers2 ^ REACH_HELPERS)


def test_h2_a_follow_up_request_is_sent_as_the_identity_current_at_its_sending():
    ctl = _comment_in(AC, "        internal static void FollowUp(AuthorityNeed need, Action<string> send)")
    _check(_follow_census, _m("M-H2-follow the mute write's refetch sent as the captured id",
                              lambda s: _replace_within(s, AC, MUTE_SIG, "if (ok) FollowUp(AuthorityNeed.Moderator, sid => FetchChatMutes(sid));", "if (ok) FetchChatMutes(steamId);")), ctl)
    _check(_follow_census, _m("M-H2-follow-grant the translation grant's refetch sent as the captured id",
                              lambda s: _replace(s, AC, "if (ok) FollowUp(AuthorityNeed.Admin, sid => FetchI18nGrants(sid));", "if (ok) FetchI18nGrants(adminSteamId);")), ctl)
    _check(_follow_census, _m("M-H2-follow-id the follow-up sends the id it was handed, not its own",
                              lambda s: _replace(s, AC, "if (ok) FollowUp(AuthorityNeed.Admin, sid => FetchI18nGrants(sid));", "if (ok) FollowUp(AuthorityNeed.Admin, sid => FetchI18nGrants(adminSteamId));")), ctl)
    _check(_follow_census, _m("M-H2-follow-now FollowUp reads no current identity",
                              lambda s: _replace(s, AC, "AuthorityRules.FollowUpId(MatchTracker.LocalSteamId, need,", "AuthorityRules.FollowUpId(\"\" + _authorityAskedIn, need,")), ctl)
    _check(_follow_census, _m("M-H2-compare the epoch rule's compare removed",
                              lambda s: _replace(s, OR, "if (sent == current()) answer(ok, body);", "answer(ok, body);")), ctl)
    _check(_follow_census, _m("M-H2-plant-follow a follow-up planted inside a completion",
                              lambda s: _replace(s, AC, "if (ok) FollowUp(AuthorityNeed.Admin, sid => FetchI18nGrants(sid));", "if (ok) FollowUp(AuthorityNeed.Admin, sid => FetchI18nGrants(sid)); FetchChatMutes(adminSteamId);")), ctl)


# == H1: every surface that shows admin data goes at the one drop and at its page's departure ==
#
# The census (_surface_graph.py) finds every surface the admin and ban code makes. RULE:
# each surface's state is reset by the closers of the one list (NativeUI.PageSurfaces,
# which ClosePageWindows closes at every departure from a page and which the drop closes),
# or it is a page body (reset by ClearAdminPages); and every datum its opener captures (a
# static of a reference type that the opener assigns: names, ids, rows, callbacks) is
# reset by the drop (the four drops ApiClient.DropAuthorityData calls).

DROPS4 = [("NativeUI", "DropAdminData"), ("BanAdminUI", "DropAll"), ("PlayerReportUI", "DropAdminData"), ("CompetitiveUI", "DropAdminData")]


def _h1_census(src):
    g, reached, sites = sg.surfaces(src, _admin_methods(src))
    assert len(reached) >= 150 and len(sites) >= 12, (len(reached), len(sites))
    close = g.reach([("NativeUI", "ClosePageWindows")])
    pages = g.reach([("NativeUI", "ClearAdminPages")])
    drop = g.reach(DROPS4)
    assert ("NativeUI", "ClosePageWindows") in drop, "the drop does not close the surfaces over a page"
    bad = []
    for cls, name, kind, opener, f, line in sites:
        if not (g.resets(close, cls, name) or g.resets(pages, cls, name)):
            bad.append("%s.%s (%s:%d, made by %s) is closed neither by the one list nor with the page bodies" % (cls, name, f, line, opener[1]))
    for opener in sorted({s[3] for s in sites}):
        for f, body, _ in g.bodies(opener):
            types = sg.static_types(src[f])
            for n in sorted(sg._assigned(body, set(types))):
                if sg.VALUE_TYPES.match(types[n]) or g.resets(drop, opener[0], n):
                    continue
                bad.append("%s.%s captures %s, which the drop leaves" % (opener[0], opener[1], n))
    assert not bad, "; ".join(sorted(set(bad))[:60])



def _h1_rule(src):
    """ClosePageWindows closes the one list; the drop and the overlay's teardown each call
    it once; each closer stands once in the list; the list runs every closer."""
    closers = sg.registry(src)
    assert len(closers) == len(set(closers)) >= 5, closers
    _once(_body(src[NU], "internal static void ClosePageWindows()"), "PageSurfaces.CloseAll(")
    _once(_body(src[NA], "internal static void DropAdminData()"), "ClosePageWindows();")
    _once(_body(src[NU], "private static void TeardownOverlaySurfaces()"), "ClosePageWindows();")
    body = _body(src[OR], "internal int CloseAll(Action<string, Exception> failed)")
    _in(body, "for (int i = 0; i < _closers.Count; i++)")
    _in(body, "try { _closers[i].Value(); }")
    _in(body, "catch (Exception ex)")
    for cls, n in closers:
        files = sg.class_files(src).get(cls, set())
        assert any(re.search(r"static void " + n + r"\(\)", src[f]) for f in files), (cls, n)


PLANT_SURFACE = ("private static bool plantSurfaceOpen;\n        private static void DrawPlantSurface()\n        {\n            if (!plantSurfaceOpen) return;\n        }\n\n        "
                 "internal static void ClosePageSurfaces()")
# CLIENT-FOLD-6 FIX 1 M4: the same popup reached only through an expression-bodied bridge (as
# ShowInfoPopupRaw => ShowInfoPopup is); a census that reads block bodies alone stays green on it
PLANT_BRIDGE = ("private static void PlantSurfaceOpen()\n        {\n            plantSurfaceOpen = true;\n        }\n\n        "
                "private static void PlantSurfaceBridge() => PlantSurfaceOpen();\n\n        " + PLANT_SURFACE)


def test_m4_fix1_the_surface_census_reads_an_expression_bodied_bridge():
    ctl = _comment_in(NU, "        internal static void ClosePageWindows()")
    _check(_h1_census, _m("M-FIX1-M4 a popup an admin completion opens through an expression-bodied bridge",
                          lambda s: _replace(_replace(s, CU, "internal static void ClosePageSurfaces()", PLANT_BRIDGE),
                                             CU, "int feG = flagEvidenceFlight.Set();\n            ApiClient.AdminReviewFlag(",
                                             "int feG = flagEvidenceFlight.Set(); PlantSurfaceBridge();\n            ApiClient.AdminReviewFlag(")), ctl)
    # the bridge the plant stands for is read: the moderation refusal reaches the info popup through it
    g = sg.Graph(_tree())
    assert ("NativeUI", "ShowInfoPopup") in g.callees(("NativeUI", "ShowInfoPopupRaw")), g.callees(("NativeUI", "ShowInfoPopupRaw"))


def test_h1_every_surface_over_a_page_closes_at_the_one_list_and_its_capture_goes_at_the_drop():
    _h1_census(_tree())
    _h1_rule(_tree())


def test_h1_the_surface_census_is_red_for_a_planted_surface_and_for_each_closer_removed():
    ctl = _comment_in(NU, "        internal static void ClosePageWindows()")
    _check(_h1_census, _m("M-H1-plant a popup an admin completion opens that no closer closes",
                          lambda s: _replace(_replace(s, CU, "internal static void ClosePageSurfaces()", PLANT_SURFACE),
                                             CU, "int feG = flagEvidenceFlight.Set();\n            ApiClient.AdminReviewFlag(",
                                             "int feG = flagEvidenceFlight.Set(); plantSurfaceOpen = true;\n            ApiClient.AdminReviewFlag(")), ctl)
    _check(_h1_census, _m("M-H1-drop the drop no longer closes the list",
                          lambda s: _replace(s, NA, "ClosePageWindows();   // H1: every surface over the page closes, emptied, before the data goes", "")), ctl)
    for name in ("bans windows", "list picker", "info popup", "prompts and admin windows", "report surfaces", "trail preview"):
        _check(_h1_census, _m("M-H1-reg the list without %s" % name,
                              lambda s, name=name: _replace(s, NU, re.search(r"\n\s*\.Add\(\"" + name + r"\", [\w.]+\)", s[NU]).group(0), "")), ctl)
    _check(_h1_census, _m("M-H1-picker HidePicker keeps the picker's title",
                          lambda s: _replace(s, NU, "pickerTitle = \"\"; pickerMulti = false;", "pickerMulti = false;")), ctl)
    _check(_h1_rule, _m("M-H1-teardown the overlay's teardown no longer closes the list",
                        lambda s: _replace(s, NU, "private static void TeardownOverlaySurfaces(){ClosePageWindows();", "private static void TeardownOverlaySurfaces(){")), ctl)
    _check(_h1_rule, _m("M-H1-closeall a closer that throws stops the rest",
                        lambda s: _replace(s, OR, "try { _closers[i].Value(); }", "_closers[i].Value(); try { }")), ctl)


# == M8: Make's catch disposes the incomplete clone and reports the refusal ==
#
# OPERATION: every catch clause of MenuRowClone.Make. RULE: each one records a failure
# (assigns `failed` a text naming what threw), and the one refusal block that follows
# (`if (failed != null)`) disposes the clone, reports the failure once and returns null.

MRC = "MenuRowClone.cs"
MAKE = "internal static GameObject Make(GameObject template, Transform parent, string name,"
CATCH = re.compile(r"catch\s*\(\s*Exception\s+ex\s*\)\s*\{([^{}]*)\}")


def _m8(src):
    make = _body(src[MRC], MAKE)
    catches = CATCH.findall(make)
    assert len(catches) >= 2, "Make has %d catch clauses, fewer than its two steps" % len(catches)
    for c in catches:
        assert re.search(r"\bfailed\s*=\s*\"[^\"]+\"\s*\+\s*ex\.GetType\(\)\.Name\s*;", c), "a catch of Make records no failure: %r" % c.strip()
    refuse = make[make.index("if (failed != null)"):]
    block = refuse[refuse.index("{") + 1:refuse.index("}")]
    _order(block, "Discard(clone);", "LogOnce(site, failed);", "return null;")
    assert make.rfind("if (failed != null)") > make.rfind("catch ("), "the refusal does not follow every catch"
    disc = _body(src[MRC], "private static void Discard(GameObject clone)")
    _in(disc, "if (clone == null) return;")


def test_m8_a_failed_making_disposes_its_clone_and_reports_the_refusal():
    ctl = _comment_in(MRC, "            if (failed != null)\n")
    _check(_m8, _m("M-M8-c1 the step's catch records nothing",
                   lambda s: _replace(s, MRC, 'catch (Exception ex) { failed = "threw " + ex.GetType().Name; }', "catch (Exception ex) { }")), ctl)
    _check(_m8, _m("M-M8-c2 the mark's catch records nothing",
                   lambda s: _replace(s, MRC, 'catch (Exception ex) { failed = "the mark threw " + ex.GetType().Name; }', "catch (Exception ex) { }")), ctl)
    _check(_m8, _m("M-M8-d the refusal keeps the incomplete clone",
                   lambda s: _replace(s, MRC, "                Discard(clone);\n                LogOnce(site, failed);", "                LogOnce(site, failed);")), ctl)
    _check(_m8, _m("M-M8-l the refusal is not reported",
                   lambda s: _replace(s, MRC, "                Discard(clone);\n                LogOnce(site, failed);", "                Discard(clone);")), ctl)
    _check(_m8, _m("M-M8-r the refusal hands the clone on",
                   lambda s: _replace(s, MRC, "                LogOnce(site, failed);\n                return null;", "                LogOnce(site, failed);")), ctl)


# == L1: the comment over ClearAdminPages names every other writer that drops an answer ==
#
# OPERATION: every assignment `adminLog = null` in plugin/. RULE: each stands in
# DropAdminData or in a method the summary over ClearAdminPages names, and the summary
# claims no "nothing else".

def _l1(src):
    t = src[NA]
    at = t.index("private static void ClearAdminPages()")
    summary = t[t.rindex("/// <summary>", 0, at):at]
    assert "nothing else" not in summary, "the summary claims no other writer"
    writers = set()
    for name, bodies in _methods(t).items():
        for orig, masked in bodies:
            if re.search(r"(?<![\w.])adminLog\s*=\s*null\s*;", masked):
                writers.add(name)
    for f, other in _plugin(src):
        if f != NA:
            assert not re.search(r"(?<![\w.])adminLog\s*=\s*null\s*;", _masked_of(other)), "%s drops the moderator log" % f
    assert "DropAdminData" in writers and len(writers) >= 3, writers
    missing = sorted(w for w in writers if w != "DropAdminData" and w not in summary)
    assert not missing, "the summary over ClearAdminPages does not name: %s" % ", ".join(missing)


def test_l1_the_summary_over_clear_admin_pages_names_every_writer_that_drops_an_answer():
    ctl = _comment_in(NA, "        private static void ClearAdminPages()\n")
    _check(_l1, _m("M-L1-claim the summary claims nothing else drops them",
                   lambda s: _replace(s, NA, "drop (DropAuthorityData) calls. The moderator log's",
                                      "drop (DropAuthorityData) calls; nothing else drops them. The moderator log's")), ctl)
    _check(_l1, _m("M-L1-writer a writer the summary does not name",
                   lambda s: _replace(s, NA, "        private static void ClearAdminPages()\n        {\n",
                                      "        private static void ClearAdminPages()\n        {\n            adminLog = null;\n")), ctl)


# == M3: a mark held while an admin request is out follows the in-flight helper's rules ==
#
# OPERATION: at every admin or moderator request (the route census's sites in ApiClient,
# and every call of an admin request method from another file), a name set true or
# counted up on the path to the call and set false or counted down in its completion. A
# set inside a branch that returns before the call is not on that path. RULE: there is
# none such: every such mark is an InFlightMark (a list's ListState, or a FlightFlag),
# whose busy reading ends with its host, with its bound and with a newer generation.

M3_SET = re.compile(r"(?<![\w.])(\w+)\s*(?:=\s*true\b|\+\+|\+=\s*1\b)")
M3_REL = r"(?<![\w.])%s\s*(?:=\s*false\b|--|-=\s*1\b)"


def _m3_on_path(pre, at):
    """False when the statement at `at` sits in a block that returns before it closes."""
    end = pre.find(";", at)
    close = pre.find("}", end)
    return not (close != -1 and re.search(r"\breturn\b", pre[end:close]))


def _m3_marks(src):
    found = []
    for s in _sites(src):
        if "admin" not in s["classes"].values() or not s["callback"]:
            continue
        a, b = s["callback"]
        pre, comp = s["masked"][:a], s["masked"][a:b]
        for mo in M3_SET.finditer(pre):
            if _m3_on_path(pre, mo.start()) and re.search(M3_REL % mo.group(1), comp):
                found.append("%s %s: %s" % (s["file"], s["method"], mo.group(1)))
    adm = _admin_methods(src)
    call = re.compile(r"\bApiClient\.(\w+)\(")
    n = 0
    for f, text in _plugin(src):
        if f == AC:
            continue
        for name, bodies in _methods(text).items():
            for orig, masked in bodies:
                for mo in call.finditer(masked):
                    if mo.group(1) not in adm:
                        continue
                    n += 1
                    pre = masked[:mo.start()]
                    comp = "".join(masked[x:y] for x, y in ar._args(masked, mo.end() - 1) if "=>" in masked[x:y])
                    for so in M3_SET.finditer(pre):
                        if _m3_on_path(pre, so.start()) and re.search(M3_REL % so.group(1), comp):
                            found.append("%s %s -> %s: %s" % (f, name, mo.group(1), so.group(1)))
    return found, n


def _m3(src):
    found, calls = _m3_marks(src)
    assert calls >= 40, "the census reads %d calls of admin request methods, fewer than the tree holds" % calls
    assert not found, "marks held outside the in-flight helper: %s" % "; ".join(sorted(set(found)))
    ls = _body(src["AdminModel.cs"], "internal sealed class ListState")
    _in(ls, "private readonly InFlightMark _mark = new InFlightMark(InFlightMark.AdminReadSeconds);",
        "internal bool UnderWay { get { return _mark.Busy(_clock()); } }", "if (!_mark.End(g)) return false;")
    _in(_body(src["AdminPageRules.cs"], "internal static ListSays Says(AdminModel.ListState s, int count)"), "s.Failed || s.GaveUp")
    _in(_body(src[AC], "private static Action<bool> AskList(AdminModel.ListState state, Action<bool> then)"),
        # CLIENT-FOLD-6 FIX 1B R1: the callback is handed to the state; the read ends through Answer
        "int g = state.Begin(FlightHost.OfPlugin(), then);", "state.Answer(g, ok, DateTime.UtcNow);")


def test_m3_every_mark_held_over_an_admin_request_is_the_in_flight_helpers():
    ctl = _comment_in("AdminModel.cs", "        internal sealed class ListState\n")
    _check(_m3, _m("M-M3-plant a raw busy flag over an admin write",
                   lambda s: _replace(_replace(s, CU, "int crG = cosReviewFlight.Set();\n            cosReviewStatus",
                                               "cosPlantBusy = true;\n            cosReviewStatus"),
                                      CU, "                cosReviewFlight.Release(crG);\n                if (!cosReviewOpen) return;\n                if (!ok) { cosReviewStatus",
                                      "                cosPlantBusy = false;\n                if (!cosReviewOpen) return;\n                if (!ok) { cosReviewStatus")), ctl)
    _check(_m3, _m("M-M3-count a raw counter over an admin read",
                   lambda s: _replace(_replace(s, AC, "            int qG = QuarantineFlight.Set();", "            quarantineOut++;"),
                                      AC, "                QuarantineFlight.Release(qG);", "                quarantineOut--;")), ctl)
    _check(_m3, _m("M-M3-bound the list mark without its bound or host",
                   lambda s: _replace(s, "AdminModel.cs", "internal bool UnderWay { get { return _mark.Busy(_clock()); } }",
                                      "internal bool UnderWay { get { return true; } }")), ctl)
    _check(_m3, _m("M-M3-gen an older read's answer changes the list",
                   lambda s: _replace(s, "AdminModel.cs", "if (!_mark.End(g)) return false;", "_mark.End(g);")), ctl)
    _check(_m3, _m("M-M3-gaveup a given-up read reads as reading",
                   lambda s: _replace(s, "AdminPageRules.cs", "s.Failed || s.GaveUp", "s.Failed")), ctl)


# == M7: one opening of the overlay sends at most one read of each admin list ==
#
# OPERATION: every call of AskAdminPage in plugin/ (the one place the page's reads are
# sent from on an opening), and every read call that AskAdminPage's switch sends. RULE:
# AskAdminPage asks only through AdminMenuRules.AskOnOpen (one opening, one ask per
# page; a press always); a press is passed only from the Refresh button's path; the
# opening counts itself before it builds; no opening path sends a page read itself.

OPEN_PATHS = ("private static bool ApplyAdminPanelScope()", "private static void OpenAdminPage(int page)",
              "private static void AdminTabOpened()", "private static void RefreshAdminData(bool press)")


def _m7(src):
    ask = _body(src[NA], "private static void AskAdminPage(bool press = false)")
    _order(ask, "if (!AdminMenuRules.AskOnOpen(press, adminAskedOpen, adminAskedPage, AdminOpening, shown)) return;",
           "adminAskedOpen = AdminOpening; adminAskedPage = shown;", "switch ((AdminMenuRules.Page)shown)")
    reads = set(re.findall(r"\b(?:ApiClient\.)?(Fetch\w+|Ask\w+|Reload\w+)\(", ask[ask.index("switch"):]))
    assert len(reads) >= 6, reads
    calls = []
    for f, t in _plugin(src):
        for mo in re.finditer(r"(?<![\w.])AskAdminPage\(([^()]*)\)", _code(t)):
            if not mo.group(1).strip().startswith("bool "):   # the declaration
                calls.append((f, mo.group(1).strip()))
    assert len(calls) >= 4, calls
    pressed = [c for c in calls if c[1] not in ("", "press")]
    assert not pressed, "an opening path asks as a press: %r" % pressed
    _once(_body(src[NA], "private static void RefreshAdminData(bool press)"), "AskAdminPage(press);")
    data = _code(src[NU])
    assert len(re.findall(r"RefreshData\(true\)", data)) == 1, "a press is passed from more than the Refresh button"
    _in(data, "currentTab==6)RefreshAdminData(press);")
    _order(_body(src[NU], "public static void Open()"), "AdminOpening++;", "EnsureOverlayCanvas();\n            bool builtThisOpen=false;", "RefreshData();")
    # RefreshAdminData's two reads of its own: a moderator's mute list (AskAdminPage asks
    # nothing for a moderator) and the Server page's overview on a press alone.
    OWN = ("if (!ApiClient.IsAdmin) { if (ApiClient.IsChatModerator) ApiClient.FetchChatMutes(sid); return; }",
           "if (press && AdminMenuRules.ClampPage(adminPage, true) == AdminMenuRules.Page.Server) AskAdminOverview();")
    for sig in OPEN_PATHS:
        body = _body(src[NA], sig)
        if sig == OPEN_PATHS[3]:
            for own in OWN:
                _once(body, own)
                body = body.replace(own, "")
        sent = [r for r in reads if re.search(r"(?<![\w.])(?:ApiClient\.)?" + r + r"\(", body)]
        assert not sent, "%s sends a page read past the one ask: %r" % (sig, sent)


def test_m7_one_opening_sends_at_most_one_read_of_each_list():
    ctl = _comment_in(NA, "        private static void AdminTabOpened()\n")
    _check(_m7, _m("M-M7-gate the ask without its rule",
                   lambda s: _replace(s, NA, "            if (!AdminMenuRules.AskOnOpen(press, adminAskedOpen, adminAskedPage, AdminOpening, shown)) return;\n", "")), ctl)
    _check(_m7, _m("M-M7-open the opening no longer counts itself",
                   lambda s: _replace(s, NU, "            AdminOpening++;", "            ")), ctl)
    _check(_m7, _m("M-M7-press the opening's RefreshData asks as a press",
                   lambda s: _replace(s, NU, "dirty=true;RefreshData();ApiClient.ResetQueueCountTimer();", "dirty=true;RefreshData(true);ApiClient.ResetQueueCountTimer();")), ctl)
    _check(_m7, _m("M-M7-caller the tab's path sends a page read itself",
                   lambda s: _replace(s, NA, "            if (!ApplyAdminPanelScope() && ApiClient.IsAdmin) AskAdminPage();",
                                      "            if (!ApplyAdminPanelScope() && ApiClient.IsAdmin) { AskAdminPage(); ApiClient.FetchBannedUsers(MatchTracker.LocalSteamId); }")), ctl)


# == M4: a completion opens a surface only over the page it was asked from, newest first ==
#
# OPERATION: every completion in plugin/ (each request site's callback in ApiClient, and
# every lambda handed to an ApiClient request method from another file) whose own text,
# nested completions left out, calls a method that reaches one of the H1 census's surface
# makers. RULE: its first statement is `if (!SurfaceDue(surfaceAt)) return;` (or the
# qualified NativeUI.SurfaceDue) with `surfaceAt` taken by SurfaceTicket() before the send;
# SurfaceDue asks OverlayRules.SurfaceDue, and every departure from a page moves PageEpoch.

GUARD_RE = re.compile(r"^\s*\{\s*if\s*\(\s*!\s*(?:NativeUI\.)?SurfaceDue\(\s*surfaceAt\s*\)\s*\)\s*return\s*;")
# CLIENT-FOLD-6 FIX 1 M3: a moderation completion made by Ticketed((ticket, ok, resp) => ...) and the
# openers that take its ticket first and gate on SurfaceDue(ticket) themselves
TICKETED_RE = re.compile(r"^\s*Ticketed\(\(\s*(\w+)\s*,")
TICKET_OPENERS = ("ShowModerationResult", "ShowModerationRefusal", "ShowModerationOk")


def _m4_completions(src):
    reqs = set(_request_methods(src))
    comps = []
    for s in _sites(src):
        if s["callback_text"]:
            comps.append((s["file"], s["method"], s["callback_text"], s["masked"][s["callback"][0]:s["callback"][1]]))
    call = re.compile(r"\bApiClient\.(\w+)\(")
    for f, text in _plugin(src):
        if f == AC:
            continue
        m = _masked_of(text)
        for mo in call.finditer(m):
            if mo.group(1) in reqs:
                for x, y in ar._args(m, mo.end() - 1):
                    if "=>" in m[x:y]:
                        comps.append((f, mo.group(1), text[x:y], m[x:y]))
    return comps


def _own_text(masked):
    """A completion's text with the completions nested in it left out."""
    out, i = [], 0
    for mo in re.finditer(r"\bApiClient\.\w+\(", masked):
        if mo.start() < i:
            continue
        args = ar._args(masked, mo.end() - 1)
        lam = [(x, y) for x, y in args if "=>" in masked[x:y]]
        if lam:
            out.append(masked[i:lam[0][0]])
            i = lam[-1][1]
    out.append(masked[i:])
    return "".join(out)


def _m4(src):
    g, reached, sites = sg.surfaces(src, _admin_methods(src))
    openers = {s[3] for s in sites}
    memo = {}

    def opens(key, depth=0):
        if key not in memo:
            memo[key] = False
            if key in openers:
                memo[key] = True
            elif depth <= 12 and key[0] not in sg.SKIP:
                memo[key] = any(opens(c, depth + 1) for c in g.callees(key))
        return memo[key]

    bad, guarded, ticketed = [], 0, 0
    for f, where, text, masked in _m4_completions(src):
        cls = "NativeUI" if f.startswith("NativeUI") else f[:-3]
        own = _own_text(masked)
        hits = set()
        for mo in sg.CALLX.finditer(own):
            q, n = mo.group(1), mo.group(2)
            c = cls if q is None else q
            g.methods_of(c)
            if (c, n) in g.idx and opens((c, n)):
                hits.add(n)
        if not hits:
            continue
        # CLIENT-FOLD-6 FIX 1 M3: the ticket route. A moderation completion made by Ticketed carries the
        # ticket taken when it was asked; it opens only the ticketed openers, each with that ticket as its
        # first argument, and each opener shows over the page only when SurfaceDue(ticket) holds (held below).
        tm = TICKETED_RE.match(masked)
        if tm and hits <= set(TICKET_OPENERS) and all(
                set(re.findall(r"\b%s\(\s*(\w+)\s*," % n, own)) == {tm.group(1)} for n in hits):
            ticketed += 1
            continue
        body = masked[masked.index("=>") + 2:]
        if GUARD_RE.match(body):
            guarded += 1
        else:
            bad.append("%s %s opens %s" % (f, where, ",".join(sorted(hits))))
    assert guarded >= 7, "the census finds %d guarded completions, fewer than the tree holds" % guarded
    assert ticketed >= 8, "the census finds %d ticketed completions, fewer than the tree holds" % ticketed
    assert not bad, "completions that open a surface without the page's ticket: %s" % "; ".join(sorted(set(bad)))
    _order(_body(src[NU], "private static Action<bool, string> Ticketed(Action<int, bool, string> done)"),
           "int ticket = SurfaceTicket();", "return (ok, resp) => done(ticket, ok, resp);")
    res = _body(src[NU], "private static void ShowModerationResult(int ticket, bool ok, string surface, string okText, string resp)")
    _in(res, "if (ok) ShowModerationOk(ticket, ")
    _in(res, "else ShowModerationRefusal(ticket, ")
    # FIX 1C: each opener asks OverlayRules.ModerationShown with SurfaceDue(ticket); its due arm opens the surface
    refusal = _body(src[NU], "private static void ShowModerationRefusal(int ticket, string surface, string raw)")
    _order(refusal, "string late = OverlayRules.ModerationShown(SurfaceDue(ticket), false,", "if (late == null) ShowInfoPopupRaw(")
    okb = _body(src[NU], "private static void ShowModerationOk(int ticket, string surface, string message, Color color, float duration)")
    _order(okb, "bool due = SurfaceDue(ticket);", "if (due) CompetitiveUI.ShowAdminNotification(")
    due = _body(src[NU], "internal static bool SurfaceDue(int ticket)")
    _in(due, "OverlayRules.SurfaceDue(ticket, surfaceAsked, surfacePageAt, PageEpoch, isOpen)")
    _order(_body(src[NU], "internal static int SurfaceTicket()"), "surfaceAsked++;", "surfacePageAt = PageEpoch;", "return surfaceAsked;")
    _in(_body(src[NU], "internal static void ClosePageWindows()"), "PageEpoch++;")
    rule = _body(src[OR], "internal static bool SurfaceDue(int ticket, int latest, int pageAt, int pageNow, bool open)")
    _in(rule, "return open && ticket == latest && pageAt == pageNow;")


def test_m4_a_completion_opens_a_surface_only_over_the_page_it_was_asked_from():
    ctl = _comment_in(NU, "        internal static int SurfaceTicket()\n")
    _check(_m4, _m("M-M4-guard the ban length step opens with no ticket",
                   lambda s: _replace(s, NU, "            ApiClient.ModCheckAsk(targetSteamId, answer =>\n            {\n                if (!SurfaceDue(surfaceAt)) return;",
                                      "            ApiClient.ModCheckAsk(targetSteamId, answer =>\n            {")), ctl)
    _check(_m4, _m("M-M4-epoch a departure no longer moves the page epoch",
                   lambda s: _replace(s, NU, "            PageEpoch++;\n", "")), ctl)
    _check(_m4, _m("M-M4-latest an older request opens over a newer one",
                   lambda s: _replace(s, OR, "return open && ticket == latest && pageAt == pageNow;", "return open && pageAt == pageNow;")), ctl)
    _check(_m4, _m("M-M4-page a surface opens over another page",
                   lambda s: _replace(s, OR, "return open && ticket == latest && pageAt == pageNow;", "return open && ticket == latest;")), ctl)
    # FIX 1 M3's ticket route: a ticketed completion that hands its opener a fresh ticket, and an opener
    # that shows over any page
    _check(_m4, _m("M-M4-ticket a ticketed completion hands its opener a ticket taken at the answer",
                   lambda s: _replace(s, NU, 'ShowModerationResult(mtk, ok, I18n.Tr("Lockdown"),',
                                      'ShowModerationResult(SurfaceTicket(), ok, I18n.Tr("Lockdown"),')), ctl)
    _check(_m4, _m("M-M4-opener a refusal opens its popup over any page",
                   lambda s: _replace(s, NU, "string late = OverlayRules.ModerationShown(SurfaceDue(ticket), false,",
                                      "string late = OverlayRules.ModerationShown(true, false,")), ctl)


# == M2: every surface that may show admin data carries AdminDataMark; the audit writes
#    no shown text of a marked surface in any category ==
#
# OPERATION (marks): every object surface of the H1 census (a static field assigned a new
# GameObject, an Instantiate or an editor's Open). RULE: its maker adds AdminDataMark to
# that object (MARKED); or it is made under the admin panel, which BuildAdminTab marks
# (UNDER: a maker of NativeUI.Admin.cs); or it is no GameObject (EDITOR: an editor's
# Open, drawn by IMGUI, which the audit does not read); or it holds no text (NO-TEXT: its
# maker creates no text, and its class has no text maker).
# OPERATION (audit): every log write in UiAudit.One and every category's say. RULE: a log
# write that carries a shown text goes through sayAs, which hands Line the mark (the
# path's UnderAny, or a marked root), and OVERLAP's second text and DOUBLE's text are
# written under the same mark.

TEXT_MAKER = re.compile(r"\b(?:CreateText|CreateTMP|AddText|tTMP|SetTextRaw|SetText)\b")


def _m2_marks(src):
    g, reached, sites = sg.surfaces(src, _admin_methods(src))
    out, bad = {}, []
    for cls, name, kind, opener, f, line in sites:
        if kind != "object":
            continue
        bodies = [b for _, b, _ in g.bodies(opener)]
        if any(re.search(r"(?<![\w.])" + name + r"\.AddComponent<AdminDataMark>\(\)", b) for b in bodies):
            out[name] = "MARKED"
        elif f == NA:
            out[name] = "UNDER"
        elif any(re.search(r"(?<![\w.])" + name + r"\s*=\s*[\w.]+\.Open\(", b) for b in bodies):
            out[name] = "EDITOR"
        elif not any(TEXT_MAKER.search(b) for b in bodies) and not TEXT_MAKER.search(_masked_of(src[f])):
            out[name] = "NO-TEXT"
        else:
            bad.append("%s.%s (%s:%d, made by %s)" % (cls, name, f, line, opener[1]))
    return out, bad


def _m2(src):
    out, bad = _m2_marks(src)
    assert len(out) + len(bad) >= 4, (out, bad)
    assert not bad, "surfaces that may show admin data and carry no mark: %s" % "; ".join(bad)
    assert out.get("pickerGO") == "MARKED" and out.get("infoPopupGO") == "MARKED", out
    _in(_body(src[NA], "private static GameObject BuildAdminTab(Transform parent)"), "panel.AddComponent<AdminDataMark>();")
    one = _body(src["UiAudit.cs"], "private static void One(string word, Surface s)")
    logs = [mo.start() for mo in re.finditer(r"\bPlugin\.Log\.Log\w+\(", one)]
    assert len(logs) >= 2, logs
    for at in logs:
        args = ar._args(one, one.index("(", at))
        arg = one[args[0][0]:args[0][1]]
        if "UiAuditRules.Line(" in arg:
            _in(arg, "admin || allMarked")
        else:
            assert "plain" not in arg and "label" not in arg and ".Key" not in arg, "a log write of the audit carries a shown text: %s" % arg.strip()[:120]
    _in(one, "sayAs(kind, path, plain, numbers, UiAuditRules.UnderAny(path, marked));",
        "UiAuditRules.Said(texts[j].plain.Length > 30 ? texts[j].plain.Substring(0, 30) : texts[j].plain, UiAuditRules.UnderAny(texts[j].path, marked) || allMarked);",
        "foreach (string p in kv.Value) held |= UiAuditRules.UnderAny(p, marked);",
        "sayAs(\"DOUBLE\", kv.Value[0] + \" and \" + kv.Value[1], kv.Key, kv.Value.Count + \" places\", held);")
    says = re.findall(r"(?<![\w.])say(?:As)?\(\"([A-Z]+)\"", one)
    assert set(says) >= {"CUT", "OUTSIDE", "FAINT", "MARK", "OVERLAP", "DOUBLE"}, says


def test_m2_every_surface_that_may_show_admin_data_is_marked_and_the_audit_writes_none_of_its_text():
    ctl = _comment_in("UiAudit.cs", "        private static void One(string word, Surface s)\n")
    _check(_m2, _m("M-M2-picker the list picker made with no mark",
                   lambda s: _replace(s, NU, "if (ApiClient.IsAdmin || ApiClient.IsChatModerator) pickerGO.AddComponent<AdminDataMark>();", "")), ctl)
    _check(_m2, _m("M-M2-info the info popup made with no mark",
                   lambda s: _replace(s, NU, "if (ApiClient.IsAdmin || ApiClient.IsChatModerator) infoPopupGO.AddComponent<AdminDataMark>();", "")), ctl)
    _check(_m2, _m("M-M2-root a marked root no longer marks its lines",
                   lambda s: _replace(s, "UiAudit.cs", "admin || allMarked));", "admin));")), ctl)
    _check(_m2, _m("M-M2-double the DOUBLE line written unmarked",
                   lambda s: _replace(s, "UiAudit.cs", "kv.Value.Count + \" places\", held);", "kv.Value.Count + \" places\", false);")), ctl)
    _check(_m2, _m("M-M2-overlap OVERLAP's second text written unmarked",
                   lambda s: _replace(s, "UiAudit.cs", "UiAuditRules.UnderAny(texts[j].path, marked) || allMarked);", "false);")), ctl)
    _check(_m2, _m("M-M2-log a log write of a shown text past the mark",
                   lambda s: _replace(s, "UiAudit.cs", "                sayAs(\"DOUBLE\",", "                Plugin.Log.LogInfo(\"[AUDIT] \" + kv.Key);\n                sayAs(\"DOUBLE\",")), ctl)
