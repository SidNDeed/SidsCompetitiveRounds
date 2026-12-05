"""CLIENT-FOLD-7 FIX 1, Part 2: what the client's sources must say for the review's
findings, each claim run three ways by _source_claims.py's machinery: on the tree
(green), on an in-memory mutation (red) and on an in-memory control edit (green).
Every mutation carries its name (M-P2-<finding>-<k>).

The class claims read the census forms of test_client_fold_fix1.py (the request
methods of ApiClient: a static method whose body names an admin, moderator or
bug-report route and starts a request) so the two files read one class.
"""
import re

from _cs_structure import mask_code
from _source_claims import _body, _check, _code, _replace, _replace_within, _tree  # noqa: F401  (_tree: the mutant runner)
from test_client_fold_fix1 import (AC, FLAGS, SEND, _assigned, _drop_body, _in, _m, _masked_of, _methods, _once,
                                   _order, _requests, _statics)

NU, NA = "NativeUI.cs", "NativeUI.Admin.cs"
COMMENT = "            /* control edit */\n"
DROP = "internal static void DropAuthorityData()"


def _comment_in(fname, anchor):
    return lambda src: _replace(src, fname, anchor, COMMENT + anchor)


def _close(m, i, o="(", c=")"):
    d = 0
    for j in range(i, len(m)):
        if m[j] == o:
            d += 1
        elif m[j] == c:
            d -= 1
            if d == 0:
                return j + 1
    raise AssertionError("unbalanced at %d" % i)


def _args(masked, open_at):
    """The top-level arguments of the call whose '(' stands at open_at, on the masked text."""
    end = _close(masked, open_at)
    out, d, start = [], 0, open_at + 1
    for j in range(open_at + 1, end - 1):
        ch = masked[j]
        d += 1 if ch in "([{" else -1 if ch in ")]}" else 0
        if ch == "," and d == 0:
            out.append(masked[start:j])
            start = j + 1
    out.append(masked[start:end - 1])
    return out


# == P2-F2: every static an admin answer writes is dropped by the one drop ==============
#
# The census of test_client_fold_fix1.py (F1) reads each request method's own body.
# This claim reads the same class TRANSITIVELY: from each request method, every
# ApiClient static method it names, to a fixed point, and every static those bodies
# assign. Each one is dropped by DropAuthorityData, or stands below with its reason.
NOT_ADMIN_DATA = {
    # the shared request path, written for every request of every route; no answer's data
    "_answerStatus": "the request path's last status code",
    "_apiAttemptSerial": "the request path's attempt counter",
    "LastApiAttemptAt": "the request path's clock",
    "LastApiSuccessAt": "the request path's clock",
    "LastResponseWasMaintenance": "the request path's maintenance mark",
    "ForceUpdateRequired": "the version gate of every answer",
    "_loggedSensitiveBlocked": "a log-once mark of the transport check",
    "_loggedTokenWithheld": "a log-once mark of the session header",
    "_adminSecretWarned": "a log-once mark of the signature helper",
    "_nextRequestCarriesAdminCredential": "the signature helper's mark for the next send",
    # public reads asked again after an admin write: the same answer for every identity
    "CachedAlerts": "the public alert list every player reads",
    "LastAlertsRev": "the public alert list's revision",
    "alertsFetchInFlight": "the public alert list's flight mark",
    "CachedShopItems": "the public shop every player reads",
    "_shopItemsCommittedGen": "the public shop's generation",
    "_shopSnapshotGen": "the public shop's generation",
    # the artist route's answer for the identity asked (the identity hook asks the status again)
    "IsArtist": "the artist status of the identity asked, read by the artist route",
}
_CALL = re.compile(r"(?<![\w.])(\w+)\s*\(")


def _admin_writes(src):
    meths = _methods(src[AC])
    reqs, _ = _requests(src)
    pool = _statics(src[AC])
    writes = {}
    for r in sorted(reqs):
        seen, todo = set(), [r]
        while todo:
            m = todo.pop()
            if m in seen or m not in meths:
                continue
            seen.add(m)
            for _, masked in meths[m]:
                for n in _assigned(masked, pool):
                    writes.setdefault(n, set()).add(m)
                todo.extend(c.group(1) for c in _CALL.finditer(masked) if c.group(1) in meths)
    return writes


def _owner_dropped(src):
    writes = _admin_writes(src)
    assert "AdminViewerIsOwner" in writes and "CachedAdmins" in writes and len(writes) >= 40, sorted(writes)
    pool = _statics(src[AC])
    dropped = _assigned(_drop_body(src, AC), pool)
    missing = sorted(n for n in writes if n not in dropped and n not in FLAGS and n not in NOT_ADMIN_DATA)
    assert not missing, "statics an admin answer writes that DropAuthorityData does not drop: " + ", ".join(missing)
    stale = sorted(n for n in NOT_ADMIN_DATA if n not in writes)
    assert not stale, "reasons for statics no admin answer writes any more: " + ", ".join(stale)
    _once(_body(src[AC], DROP), "AdminViewerIsOwner = false;")


def test_p2f2_the_authority_drop_clears_every_static_an_admin_answer_writes_the_roster_owner_flag_included():
    ctl = _comment_in(AC, "        " + DROP + "\n")
    _check(_owner_dropped, _m("M-P2-F2-1 the owner flag no longer dropped", lambda s: _replace_within(
        s, AC, DROP, "            AdminViewerIsOwner = false;\n", "")), ctl)
    # a static written by a helper the answer calls, never in the request's own body: the transitive read finds it
    _check(_owner_dropped, _m("M-P2-F2-2 a helper of an admin answer writes a static the drop misses", lambda s: _replace(
        s, AC, "        " + DROP + "\n",
        "        public static bool PlantedOwnerMark { get; private set; }\n"
        "        private static void PlantedOwnerHelper(string b) { PlantedOwnerMark = b.Length > 0; }\n"
        "        public static void PlantedAdminRead(string sid)\n        {\n"
        "            Plugin.Instance.StartCoroutine(GetRequest($\"{baseUrl}/api/v1/admin/planted\", UnderSameAuthority((ok, body) => PlantedOwnerHelper(body))));\n"
        "        }\n        " + DROP + "\n")), ctl)


def _owner_read_under_authority(src):
    body = _body(src[AC], "public static void FetchAdminAdmins(string adminSteamId, Action<bool> callback = null)")
    m = mask_code(body)
    i = m.index("GetRequest(")
    args = _args(m, i + len("GetRequest"))
    assert args[1].lstrip().startswith("UnderSameAuthority("), "the roster read's answer is taken under any epoch"
    wrap_at = i + len("GetRequest(") + len(args[0]) + 1 + (len(args[1]) - len(args[1].lstrip()))
    a, b = wrap_at, _close(m, wrap_at + len("UnderSameAuthority"))
    writes = [mo.start() for mo in re.finditer(r"AdminViewerIsOwner\s*=(?!=)", m)]
    assert len(writes) == 3 and all(a < w < b for w in writes), "an owner flag write outside the authority's answer"


def test_p2f2_the_owner_flag_is_written_only_inside_the_roster_answer_taken_under_its_authority():
    sig = "public static void FetchAdminAdmins(string adminSteamId, Action<bool> callback = null)"
    _check(_owner_read_under_authority, _m("M-P2-F2-3 the roster read's epoch compare removed", lambda s: _replace_within(
        s, AC, sig, "GetRequest(url, UnderSameAuthority((ok, body) =>", "GetRequest(url, ((ok, body) =>")),
        _comment_in(AC, "        " + sig + "\n"))


# == P2-F5: every admin request's answer runs under the authority it was sent under ======

DELEGATE = "FetchAdminRead("   # FetchAdminOverview and FetchModlog hand their answer to it; its own send wraps


def _every_answer_wrapped(src):
    reqs, reads = _requests(src)
    assert len(reqs) >= 50 and {"AdminRosterAdd", "AdminRosterRemove", "FetchAdminRead"} <= reqs, sorted(reqs)
    unwrapped = []
    for name in sorted(reqs):
        for _, masked in _methods(src[AC])[name]:
            sends = 0
            for mo in SEND.finditer(masked):
                if mo.group(0) == DELEGATE:
                    continue
                sends += 1
                if not any(a.lstrip().startswith("UnderSameAuthority(") for a in _args(masked, mo.end() - 1)[1:]):
                    unwrapped.append("%s (%s)" % (name, mo.group(0)))
            if not sends:
                assert DELEGATE in masked, "%s starts no request of its own and hands to no wrapped read" % name
    assert not unwrapped, "admin answers taken under any epoch: " + ", ".join(unwrapped)


def test_p2f5_every_admin_request_takes_its_answer_under_the_authority_it_was_sent_under():
    ctl = _comment_in(AC, "        private static Action<bool, string> UnderSameAuthority(Action<bool, string> answer)\n")
    for verb, path in (("Add", "add"), ("Remove", "remove")):
        _check(_every_answer_wrapped, _m("M-P2-F5-%s the roster %s answer under any epoch" % (verb, path), lambda s, p=path: _replace(
            s, AC, '/api/v1/admin/admins/%s", body, UnderSameAuthority((ok, resp) => callback?.Invoke(ok, resp))));' % p,
            '/api/v1/admin/admins/%s", body, (ok, resp) => callback?.Invoke(ok, resp)));' % p)), ctl)
    # the class: every other wrapped request, one mutant each (its first wrap taken out)
    src = _tree()
    reqs, _ = _requests(src)
    n = 0
    for name in sorted(reqs - {"AdminRosterAdd", "AdminRosterRemove"}):
        sig = [ln.strip() for ln in src[AC].splitlines()
               if re.match(r"\s+(?:public|internal|private) static [^=;]*\b" + name + r"\s*\(", ln)]
        assert len(sig) == 1, (name, sig)
        if "UnderSameAuthority(" not in _body(src[AC], sig[0]):
            continue
        n += 1
        _check(_every_answer_wrapped, _m("M-P2-F5-c %s's answer under any epoch" % name, lambda s, sg=sig[0]: _replace_within(
            s, AC, sg, "UnderSameAuthority(", "(")), ctl)
    assert n >= 45, n


# == P2-F1: an artist or admin answer names its result only on the page that sent it =====
#
# The class: every call of an ApiClient request method (an admin, moderator, bug-report
# or artist route, and every ApiClient method that calls one) from another plugin file,
# and every notice inside that call's arguments. The notice stands after the page ticket
# in that span (Ticketed / TicketedArtist / SurfaceDue, or ShowArtistResultAt, which reads
# the ticket itself), or after a window's open guard, or it is one of the written rows.
ROUTE_ALL = re.compile(r"/api/v1/admin/|/api/v1/chat/moderate/|/api/v1/bug-reports[?/]|AdminModel\.\w+Path"
                       r"|BanRules\.Path\w+|\{baseUrl\}\{path\}|/api/v1/artist/")
HEAD = re.compile(r"^[ \t]+(?:(?:public|internal|private|protected)\s+)?static\s+(?!class\b)[\w.<>\[\], ]+?\s(\w+)\s*\([^;{]*\)\s*\{", re.M)
SHOW = re.compile(r"\b(ShowArtistResult(?:At)?|ShowAdminNotification|ShowNotification|ShowInfoPopupRaw|ShowInfoPopup"
                  r"|ShowModerationResult|ShowModerationOk|ShowModerationRefusal|ShowModerationLate)\(")
OPEN_GUARD = re.compile(r"if \(!\w*Open\b[^)]*\)\s*return;|if \(!\w*Open\s*\|\|[^;]*\)\s*return;")
BOUNDS = ("Ticketed(", "TicketedArtist(", "SurfaceDue(")
# CompetitiveUI's review windows: the notice stands after the window's own open guard, and
# DropAdminData closes those windows (test_client_fold_fix1.py's census holds the drop)
WINDOW_FILES = {"CompetitiveUI.cs"}


def _request_methods(src):
    ac = src[AC]
    m = _masked_of(ac)
    bodies, out = {}, set()
    for mo in HEAD.finditer(m):
        ob = mo.end() - 1
        e = _close(m, ob, "{", "}")
        bodies.setdefault(mo.group(1), []).append(m[ob:e])
        if ROUTE_ALL.search(ac[ob:e]) and SEND.search(m[ob:e]):
            out.add(mo.group(1))
    grew = True
    while grew:
        grew = False
        call = re.compile(r"\b(?:" + "|".join(sorted(out)) + r")\(")
        for name, bs in bodies.items():
            if name not in out and any(call.search(b) for b in bs):
                out.add(name)
                grew = True
    return out


def _notice_rows(src):
    names = _request_methods(src)
    pat = re.compile(r"ApiClient\.(" + "|".join(sorted(names)) + r")\(")
    rows = []
    for f, text in sorted(src.items()):
        if not f.endswith(".cs") or "/" in f or f == AC:
            continue
        m = _masked_of(text)
        if "ApiClient." not in m:
            continue
        spans = [(mo.start(), _close(m, mo.end() - 1), mo.group(1)) for mo in pat.finditer(m)]
        if not spans:
            continue
        for so in SHOW.finditer(m):
            inside = [s for s in spans if s[0] < so.start() < s[1]]
            if not inside:
                continue
            s0, _, name = max(inside, key=lambda s: s[0])
            before = m[s0:so.start()]
            if so.group(1) == "ShowArtistResultAt" or any(b in before for b in BOUNDS):
                bound = "TICKET"
            elif f in WINDOW_FILES and OPEN_GUARD.search(before):
                bound = "WINDOW"
            else:
                bound = "NONE"
            rows.append((f, text.count("\n", 0, so.start()) + 1, name, so.group(1), bound))
    return names, rows


def _answers_ticketed(src):
    names, rows = _notice_rows(src)
    assert len(names) >= 60 and "AdminSetArtist" in names and "ArtistGift" in names, len(names)
    assert sum(r[4] == "TICKET" for r in rows) >= 20 and sum(r[4] == "WINDOW" for r in rows) == 8, len(rows)
    none = ["%s:%d %s -> %s" % r[:4] for r in rows if r[4] == "NONE"]
    assert not none, "notices of an admin or artist answer bound to no page ticket: " + "; ".join(none)
    # the helpers: the ticket is taken at the send; the full words only while it is due
    _in(_body(src[NU], "private static Action<bool, string> TicketedArtist(string surface, Func<bool, string, string> words)"),
        "return Ticketed((ticket, ok, resp) => ShowArtistResultAt(ticket, surface, ok, () => words(ok, resp)));")
    _order(_body(src[NU], "private static void ShowArtistResultAt(int ticket, string surface, bool ok, Func<string> words)"),
           "if (SurfaceDue(ticket)) { ShowArtistResult(ok, words()); return; }",
           "ShowModerationLate(OverlayRules.ModerationShown(false, ok, surface, null,")
    # by operation: the 19 answer lambdas and the GIF upload's refusal
    assert sum(_code(src[f]).count("TicketedArtist(I18n.Tr(") for f in (NU, NA)) == 19
    _once(_code(src[NU]), "int gifTicket = SurfaceTicket();", "ShowArtistResultAt(gifTicket, ")
    # the record removal shows its notices itself: its own due check stands before both
    c = _code(src[NU])
    i = c.index('"admin removal via Records UI", Ticketed((mtk, ok, resp) =>')
    _order(c[i:i + 3000], "Ticketed((mtk, ok, resp) =>", "if (!SurfaceDue(mtk))", "ShowModerationLate(", "else if (ok)",
           'I18n.Tr("Record removed.")', 'I18n.TrF("Record removal failed: {0}"')


def test_p2f1_every_artist_or_admin_answer_names_its_result_only_while_its_page_ticket_is_due():
    ctl = _comment_in(NU, "        private static void ShowArtistResultAt(int ticket, string surface, bool ok, Func<string> words)\n")
    _check(_answers_ticketed, _m("M-P2-F1-1 the artist grant's answer unbound", lambda s: _replace(
        s, NA, 'TicketedArtist(I18n.Tr("Grant Artist..."), (ok, resp) => ok ? I18n.TrF("Artist role granted to {0}.", pname) : resp)',
        '(ok, resp) => ShowArtistResult(ok, ok ? I18n.TrF("Artist role granted to {0}.", pname) : resp)')), ctl)
    _check(_answers_ticketed, _m("M-P2-F1-2 the gift's answer unbound", lambda s: _replace(
        s, NU, 'TicketedArtist(I18n.Tr("Gift"), (ok, resp) => ok ? $"Gifted {rName} to {pname}." : resp)',
        '(ok, resp) => ShowArtistResult(ok, ok ? $"Gifted {rName} to {pname}." : resp)')), ctl)
    _check(_answers_ticketed, _m("M-P2-F1-3 the due check removed (every answer named on any page)", lambda s: _replace(
        s, NU, "if (SurfaceDue(ticket)) { ShowArtistResult(ok, words()); return; }", "{ ShowArtistResult(ok, words()); return; }")), ctl)
    _check(_answers_ticketed, _m("M-P2-F1-4 the record removal's due check removed", lambda s: _replace(
        s, NU, "if (!SurfaceDue(mtk))\n", "if (false)\n")), ctl)
    _check(_answers_ticketed, _m("M-P2-F1-5 the GIF upload's refusal unbound", lambda s: _replace(
        s, NU, 'ShowArtistResultAt(gifTicket, I18n.Tr("Upload a Cosmetic..."), false, () => resp)', "ShowArtistResult(false, resp)")), ctl)


# == P2-F4: the Session button only where the row's own data proves a game the report loads ==

def _sq(text):
    return re.sub(r"\s+", "", text)


def _session_gates(src):
    c = _sq(_code(src[NU]))
    _in(_sq(_body(src[NU], "private static bool SittingSessionShown(ApiClient.MatchHistoryEntry e)")),
        "returne!=null&&e.sitting_head&&!string.IsNullOrEmpty(e.match_id)&&!string.IsNullOrEmpty(e.ended_at);")
    for row, entry in (("rankedRows[ri]", "m"), ("rankedRows[ri]", "first"), ("casualRows[ri]", "casual[i]")):
        assert c.count('if(SittingSessionShown(%s))SetSessionButton(%s,"sitting",%s.match_id);' % (entry, row, entry)) == 1, entry
    assert c.count('"sitting",') == 3, "a sitting Session button outside the three gated rows"
    assert c.count("boolsessionOwn=!string.IsNullOrEmpty(s.series_id)&&s.matches!=null&&s.matches.Count>0&&mySlot!=null") == 1
    assert c.count("&&!string.IsNullOrEmpty(s.series_id)&&s.matches!=null&&s.matches.Count>0"
                   "&&(meSteam==s.solo_steam||meSteam==s.duo_a_steam||meSteam==s.duo_b_steam);") == 1


def test_p2f4_the_session_button_needs_the_rows_own_proof_of_a_game_the_report_loads():
    ctl = _comment_in(NU, "        private static bool IsOwnSessionPlayer(string steamId){")
    _check(_session_gates, _m("M-P2-F4-1 the 1v1 gate drops the head's end time", lambda s: _replace(
        s, NU, "&&!string.IsNullOrEmpty(e.ended_at);}", ";}")), ctl)
    _check(_session_gates, _m("M-P2-F4-2 one 1v1 row back on the head flag alone", lambda s: _replace(
        s, NU, 'if(SittingSessionShown(first))SetSessionButton(', 'if(first.sitting_head)SetSessionButton(')), ctl)
    _check(_session_gates, _m("M-P2-F4-3 the 2v2 header without a recorded game", lambda s: _replace(
        s, NU, "!string.IsNullOrEmpty(s.series_id) && s.matches != null && s.matches.Count > 0\n", "!string.IsNullOrEmpty(s.series_id)\n")), ctl)
    _check(_session_gates, _m("M-P2-F4-4 the 1v2 row without a recorded game", lambda s: _replace(
        s, NU, "                          &&s.matches!=null&&s.matches.Count>0\n", "")), ctl)


# == P2-F4, the integrator's answer to Q-P2F4: an invalidated series keeps the button; its press
# gets the report's 404, and the view shows the report's own translated not-found line ==========
SRV = "SessionReportView.cs"


def _not_found_view(src):
    fetched = _body(src[SRV], "private static void OnFetched(int g, bool ok, string body)")
    _order(fetched, "if (!ok)", "errorText = body ?? \"\";", "return;")
    _once(_code(src[SRV]), "else if (model == null) GUI.Label(body, ErrorMessage(errorText), stCenter);")
    msg = _body(src[SRV], "private static string ErrorMessage(string raw)")
    _order(msg, 'if (e.Contains("404") || e.Contains("not_found"))', 'return I18n.Tr("This report is not available");')
    returns = re.findall(r"return\s+([^;]+);", msg)
    assert all(r.startswith(("I18n.Tr(", "status.Length > 0")) for r in returns), returns
    assert src["I18nCatalogues.cs"].count('["This report is not available"]') >= 2, "the not-found line has no translation"


def test_p2f4_a_press_on_a_series_the_report_refuses_shows_the_reports_translated_not_found_line():
    ctl = _comment_in(SRV, "        private static string ErrorMessage(string raw)\n")
    _check(_not_found_view, _m("M-P2-F4-5 the 404 shows the server's text", lambda s: _replace(
        s, SRV, 'return I18n.Tr("This report is not available");', "return e;")), ctl)
    _check(_not_found_view, _m("M-P2-F4-6 the view shows the raw failure text", lambda s: _replace(
        s, SRV, "GUI.Label(body, ErrorMessage(errorText), stCenter);", "GUI.Label(body, errorText, stCenter);")), ctl)


# == Part 3, ROUND-T2 R1: the exits read the departing room's own record ============================
# The harness cannot compile GameStateWatcher, ApiClient, EscLeaveRow or TeamHoldReturn; their wiring is pinned
# here by operation, each claim with mutants that put a process-wide read or write back.
GSW, EXIT_OPEN, EXIT_FFA = "GameStateWatcher.cs", 'if ((photonRoomId ?? "").StartsWith("ovt_"))', 'if ((photonRoomId ?? "").StartsWith("ffa_"))'
HOLD = "TeamHoldReturn.cs"


def _exit_span(src):
    c = _code(src[GSW])
    a = c.index(EXIT_OPEN)
    return c[a:c.index(EXIT_FFA, a)]


def _exits_read_the_record(src):
    x = _exit_span(src)
    for table in ("Ovt1v2", "Team2v2", "Ranked1v1"):
        assert x.count("RoomExitLeaveRule.PlanExit(RoomExitLeaveRule.LeaveTable.%s, RoomExitMarks.%s," % (table, table)) == 1, table
    for decl in ("string ovtFence = ovtPlan.Fence;", "string teamFence = teamPlan.Fence;", "string rankedFence = rankedPlan.Fence;"):
        assert x.count(decl) == 1, decl
    for send in ("ApiClient.OvtLeaveQueue(ovtLeave.Cause, ovtFence)", "ApiClient.TeamRoomExit(MatchTracker.LocalSteamId, teamFence)",
                 "ApiClient.TeamRoomExitLeave(MatchTracker.LocalSteamId, teamFence)",
                 "ApiClient.RankedRoomExit(MatchTracker.LocalSteamId, rankedFence)"):
        assert x.count(send) == 1, send
    # the process-wide state: read only inside the guarded clears, written only by them
    assert x.count("ApiClient.ActiveTeamSeriesId") == 2 and x.count("RoomExitLeaveRule.ClearsBelief(teamLeave, ApiClient.ActiveTeamSeriesId, teamFence)") == 1
    assert x.count("ApiClient.ActiveOvt1v2SeriesId") == 2 and x.count("RoomExitLeaveRule.ClearsOvtBelief(ApiClient.ActiveOvt1v2SeriesId, ovtFence)") == 1
    for gone in ("ApiClient.ActiveRankedSeriesId", "TeamLeaveInFlight", "OvtQueueStatus", "RoomExitLeaveRule.Decide(", ".TakeAtExit("):
        assert gone not in x, gone
    assert "TeamLeaveInFlight" not in _code(src[AC]), "the process-wide team in-flight read is back"


def test_p3r1_every_exit_branch_plans_from_the_departing_rooms_record_and_clears_only_its_own_belief():
    ctl = _comment_in(GSW, "                    var teamLeave = teamPlan.Leave;\n")
    for name, old, new in (
            ("M-R1-W1 the 2v2 fence read process-wide again", "string teamFence = teamPlan.Fence;", "string teamFence = ApiClient.ActiveTeamSeriesId;"),
            ("M-R1-W2 the 1v2 fence read process-wide again", "string ovtFence = ovtPlan.Fence;", "string ovtFence = ApiClient.ActiveOvt1v2SeriesId;"),
            ("M-R1-W3 the ranked fence read from the binding again", "string rankedFence = rankedPlan.Fence;", "string rankedFence = ApiClient.ActiveRankedSeriesId;"),
            ("M-R1-W4 the 1v2 leave held by the process-wide in-flight state", "var ovtLeave = ovtPlan.Leave;",
             'var ovtLeave = ApiClient.OvtQueueStatus == "leaving" ? default(RoomExitLeaveRule.Decision) : ovtPlan.Leave;'),
            ("M-R1-W5 the 2v2 belief cleared unguarded", "RoomExitLeaveRule.ClearsBelief(teamLeave, ApiClient.ActiveTeamSeriesId, teamFence)",
             "RoomExitLeaveRule.ClearsBelief(teamLeave)"),
            ("M-R1-W6 the 1v2 belief cleared unguarded", "if (RoomExitLeaveRule.ClearsOvtBelief(ApiClient.ActiveOvt1v2SeriesId, ovtFence))", "if (true)"),
            ("M-R1-W7 the 2v2 untagged leave reads the fence itself again", "ApiClient.TeamRoomExitLeave(MatchTracker.LocalSteamId, teamFence)",
             "ApiClient.TeamRoomExitLeave(MatchTracker.LocalSteamId, ApiClient.ActiveTeamSeriesId)")):
        _check(_exits_read_the_record, _m(name, lambda s, o=old, n=new: _replace(s, GSW, o, n)), ctl)


WRITES = (
    (AC, "private static void ParseTeamQueuePoll(", "RoomExitMarks.BindEverySeries(data.room_name, data.series_id);"),
    (AC, "public static void RequestContinuationSeries(", "RoomExitMarks.BindEverySeries(roomId, sid);"),
    (AC, "public static void RequestOvtContinuationSeries(", "RoomExitMarks.BindEverySeries(roomId, sidNew);"),
    (AC, "public static void PublishActiveSeries(string seriesId, string room)", "RoomExitMarks.BindEverySeries(room, seriesId);"),
    (HOLD, "private static void Stage(TeamHoldNet.MineAnswer offer, TeamHoldNet.ClaimAnswer a)", "RoomExitMarks.BindEverySeries(a.Room, a.SeriesId);"),
)


def _every_path_in_writes_the_record(src):
    for f, sig, op in WRITES:
        assert _body(src[f], sig).count(op) == 1, (sig, op)
    ovt = _code(src[AC])
    assert ovt.count('RoomExitMarks.BindEverySeries(room, ExtractJsonString(resp, "series_id"));') == 1
    _order(ovt, 'RoomExitMarks.BindEverySeries(room, ExtractJsonString(resp, "series_id"));',
           'Plugin.SetPendingRoom(room, region, ExtractJsonString(resp, "rules_prop"), ExtractRulesSrc(resp));\n                        Plugin.Log.LogInfo($"[1v2] All ready!')
    assert _code(src[AC]).count("RoomExitMarks.BindEverySeries(") + _code(src[HOLD]).count("RoomExitMarks.BindEverySeries(") == 6
    # the report's end of the binding and the 2v2 completion touch no record
    assert "RoomExitMarks" not in _body(src[AC], "public static void ClearActiveSeries()")


def test_p3r1_every_path_into_a_room_writes_its_series_and_the_report_writes_none():
    ctl = _comment_in(HOLD, "            if (offer.Mode == TeamHoldRules.MODE_TEAM) Plugin.SetPending2v2Slot(a.Slot);\n")
    _check(_every_path_in_writes_the_record, _m("M-R1-P1 the readmission writes no record", lambda s: _replace(
        s, HOLD, "            try { RoomExitMarks.BindEverySeries(a.Room, a.SeriesId); } catch { }\n", "")), ctl)
    _check(_every_path_in_writes_the_record, _m("M-R1-P2 the ranked binding writes no record", lambda s: _replace(
        s, AC, "            try { RoomExitMarks.BindEverySeries(room, seriesId); } catch { }\n", "")), ctl)
    _check(_every_path_in_writes_the_record, _m("M-R1-P3 the report ends the room's record", lambda s: _replace_within(
        s, AC, "public static void ClearActiveSeries()", "H2HRules.RoomSession.OnSeriesEnded(ref roomSession);",
        "H2HRules.RoomSession.OnSeriesEnded(ref roomSession); RoomExitMarks.Ranked1v1.NoteLeaveEnded(ActiveRankedSeriesId);")), ctl)


MARKS = (
    ("public static void TeamRoomExitLeave(string steamId, string fenceSeriesId)", "Team2v2", "fenceSeriesId"),
    ("public static void AbandonTeamAssembly(string steamId)", "Team2v2", "fenceSeriesId"),
    ("public static void LeaveTeamQueue(", "Team2v2", "fenceSeriesId"),
    ("public static void TeamRoomExit(string steamId, string seriesId)", "Team2v2", "seriesId"),
    ("public static void RankedRoomExit(string steamId, string seriesId)", "Ranked1v1", "seriesId"),
    ("public static void OvtLeaveQueue(string cause =", "Ovt1v2", "fenceSeriesId"),   # a literal in a signature is masked
)


def _every_leave_marks_its_rooms(src):
    for sig, mode, fence in MARKS:
        b = _body(src[AC], sig)
        sent = "RoomExitMarks.%s.NoteLeaveSent(%s, Time.realtimeSinceStartup);" % (mode, fence)
        ended = "RoomExitMarks.%s.NoteLeaveEnded(%s);" % (mode, fence)
        assert b.count(sent) == 1 and b.count(ended) == 1, sig
        _order(b, sent, ended)
    ovt = _body(src[AC], MARKS[-1][0])
    _in(ovt, 'if (OvtQueueStatus == "leaving"\n                && (roomFence == null || string.Equals(_ovtLeavingFence, roomFence, StringComparison.Ordinal))) return;',
        "string fenceSeriesId = roomFence ?? ActiveOvt1v2SeriesId;", "_ovtLeavingFence = fenceSeriesId;")
    team = _body(src[AC], MARKS[0][0])
    assert "ActiveTeamSeriesId;" not in team.split("PostRequestWithRetry(")[0], "the untagged leave reads its fence itself again"


def test_p3r1_every_leave_notes_itself_on_the_rooms_naming_its_series_until_its_answer():
    ctl = _comment_in(AC, "        public static void TeamRoomExitLeave(string steamId, string fenceSeriesId)\n")
    _check(_every_leave_marks_its_rooms, _m("M-R1-F1 the untagged leave marks nothing", lambda s: _replace(
        s, AC, "            try { RoomExitMarks.Team2v2.NoteLeaveSent(fenceSeriesId, Time.realtimeSinceStartup); } catch { }\n            string leaveUrl = $\"{baseUrl}/api/v1/team/queue/leave?steam_id={Escape(steamId)}\"\n                              + $\"&expected_series_id",
        "            string leaveUrl = $\"{baseUrl}/api/v1/team/queue/leave?steam_id={Escape(steamId)}\"\n                              + $\"&expected_series_id")), ctl)
    _check(_every_leave_marks_its_rooms, _m("M-R1-F2 the 1v2 exit's leave held by any leave in flight", lambda s: _replace(
        s, AC, "&& (roomFence == null || string.Equals(_ovtLeavingFence, roomFence, StringComparison.Ordinal))) return;", ") return;")), ctl)
    _check(_every_leave_marks_its_rooms, _m("M-R1-F3 the ranked room-exit's answer ends nothing", lambda s: _replace(
        s, AC, "ok => { try { RoomExitMarks.Ranked1v1.NoteLeaveEnded(seriesId); } catch { } });", "null);")), ctl)


# == Part 3, ROUND-T2 R2: both room-exit senders decide every answer by RoomExitAttempts ==============
RUN = "private static IEnumerator RoomExitSendRun(string tag, string url, Action<bool> onAnswer)"


def _senders_use_the_stepper(src):
    run = _body(src[AC], RUN)
    for op in ("new RoomExitLeaveRule.RoomExitAttempts(tag)", "run.Answered(ok, code, !ok && answered && code <= 0)",
               "maxRetries: 1", "if (run.Warn) Plugin.Log.LogWarning(run.Line);", "if (run.Notice != null)",
               "CompetitiveUI.ShowNotification(run.Notice,", "onAnswer?.Invoke(run.Ok)"):
        assert run.count(op) == 1, op
    _order(run, "while (more)", "run.Answered(", "if (run.Warn)", "if (run.Notice != null)", "onAnswer?.Invoke(run.Ok)")
    assert run.count("ShowNotification(") == 1 and "RoomExitRetries" not in run and "stopOn" not in run
    send = _body(src[AC], "private static void RoomExitSend(string tag, string url, Action<bool> onAnswer)")
    assert send.count("Plugin.Instance.StartCoroutine(RoomExitSendRun(tag, url, onAnswer));") == 1
    assert "PostRequestWithRetry" not in send and "ShowNotification" not in send
    for sig in ("public static void TeamRoomExit(string steamId, string seriesId)", "public static void RankedRoomExit(string steamId, string seriesId)"):
        b = _body(src[AC], sig)
        assert b.count("RoomExitSend(") == 1 and "PostRequest" not in b and "ShowNotification" not in b, sig
    rule = _code(src["RoomExitLeaveRule.cs"])
    _in(rule, "if (ok || refusedHere || !RoomExitRetries(Status) || Sent >= RoomExitMaxAttempts)",
        "internal string Notice { get { return null; } }")


def test_p3r2_both_room_exit_senders_decide_every_answer_by_the_one_stepper():
    ctl = _comment_in(AC, "        private static IEnumerator RoomExitSendRun(string tag, string url, Action<bool> onAnswer)\n")
    for name, f, old, new in (
            ("M-R2-1 the stop rule's 4xx clause removed", "RoomExitLeaveRule.cs", "!RoomExitRetries(Status) || ", ""),
            ("M-R2-2 a notice on a 404", "RoomExitLeaveRule.cs", "internal string Notice { get { return null; } }",
             'internal string Notice { get { return Status == 404 ? "404" : null; } }'),
            ("M-R2-3 the sender retries by its own loop again", AC, "maxRetries: 1, retryDelay: 0f", "maxRetries: 3, retryDelay: 2f"),
            ("M-R2-4 the sender shows a notice of its own", AC, "            if (run.Warn) Plugin.Log.LogWarning(run.Line);\n",
             "            if (run.Warn) Plugin.Log.LogWarning(run.Line);\n            if (!run.Ok) CompetitiveUI.ShowNotification(run.Line, Color.red, 3f);\n"),
            ("M-R2-5 the ranked sender bypasses RoomExitSend", AC, "            RoomExitSend(\"1v1-EXIT\",", "            RoomExitSendRaw(\"1v1-EXIT\",")):
        _check(_senders_use_the_stepper, _m(name, lambda s, f=f, o=old, n=new: _replace(s, f, o, n)), ctl)
