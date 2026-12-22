"""ADMIN-UI-1: the admin pages of the client, as claims over the plugin's sources.

Each claim is a function over the sources that raises AssertionError when it is
false; it runs against the tree (must pass), against an in-memory mutation (must
red, one at least per claim and one per route) and against a control edit (must
stay green): test_admin_menu's three-way run. What the drawings' arithmetic, the
parser and the pages' words DECIDE is executed by the client rules harness
(suites admincharts, adminmodel, adminpages), pinned in
test_client_rules_harness.py; the layout table's claims are in test_admin_menu.py.

The contract's literals (CONTRACT-ADMIN-1124) stand here once more: the server's
test reads its side, this one reads AdminModel.cs.
"""
import os
import re
import sys

import pytest

import test_admin_menu as T
from test_admin_menu import (ADM, APPLY, BANNED, BUILD, LAUNCHER, NU, PR, RL, _body, _check, _code, _control_comment,
                             _fold, _launchers, _raw, _replace, _replace_within)

sys.path.insert(0, os.path.join(T.REPO, "tools"))

import i18n_extract                                   # noqa: E402

AM = "AdminModel.cs"
CH = "AdminCharts.cs"
CR = "AdminChartRules.cs"
AC = "ApiClient.cs"
CU = "CompetitiveUI.cs"
MAIN, CSPROJ = T.MAIN, T.CSPROJ

# -- the contract's literals -------------------------------------------------------

OVERVIEW_PATH, OVERVIEW_ACTION = "/api/v1/admin/overview", "overview"
MODLOG_PATH, MODLOG_ACTION = "/api/v1/admin/modlog", "modlog_list"
SCALARS = ("now build online queue_1v1 queue_2v2 queue_1v2 queue_ffa live_games active_bans bans_ending_7d active_mutes "
           "games_today games_avg7 dc_today dc_avg7 lockdown alert maintenance").split()
WAITS = "wait_player_reports wait_bug_reports wait_held wait_flagged wait_mail_reports wait_cosmetics".split()
GAMES = "g_ranked g_2v2 g_1v2 g_ffa g_casual".split()
MODS = "m_bans m_mutes m_deleted m_results m_reversed m_other".split()
ARRAYS = "days new_players dcs hours h_online h_queue months b_month versions version_players last".split()
LAST = "at actor action who why".split()
MODLOG_ROW = ("id key at action action_label actor actor_name players reason sentence part target_steam_id "
              "target_match_id target_series_id details").split()

PARSE_OV = "internal static Overview ParseOverview(string body)"
PARSE_LOG = "internal static Modlog ParseModlog(string body)"
LOG_QUERY = "internal static string LogQuery("
READ = "private static void FetchAdminRead(string adminSteamId, string path, string action, string query, Action<bool, long, string> done)"
F_OV = "public static void FetchAdminOverview(string adminSteamId, Action<bool, long, string> done)"
F_LOG = "public static void FetchModlog(string adminSteamId, string query, Action<bool, long, string> done)"
ASK_OV = "private static void AskAdminOverview()"
ASK_LOG = "private static void AskAdminLog()"
LOG_AT = "private static void OpenAdminLogAt(long ticks, string action)"
ASK_LOCK = "private static void AskAdminLockdown()"
ASK_PAGE = "private static void AskAdminPage(bool press = false)"   # FIX2 M7: a press always asks
ASK_SERVER = "private static void AskAdminServer()"
OPENED = "private static void AdminTabOpened()"
REFRESH_DATA = "private static void RefreshAdminData(bool press)"   # FIX2 M7: the press goes through
REFRESH = "private static void RefreshAdmin()"
TICK = "internal static void AdminTick()"
TICK_OV = "private static void TickAdminOverview(bool pointer)"
TICK_LOG = "private static void TickAdminLog(bool pointer)"
FILL_OV = "private static void FillAdminOverview()"
FILL_VERS = "private static void FillAdminVersions(AdminBars bars, AdminModel.Overview o, object key)"
FILL_LAST = "private static void FillAdminLast(AdminModel.Overview o)"
FILL_REVIEWS = "private static void FillAdminReviews()"
FILL_LOG = "private static void FillAdminLog()"
FILL_LOGROW = "private static void FillAdminLogRow(AdminLogRow v, AdminModel.LogRow r, bool sought)"
FILL_SERVER = "private static void FillAdminServer()"
WIRE_WAITS = "private static void WireAdminWaits()"
DRAW_SEARCH = "private static void DrawAdminSearch()"


def _array(src, name):
    return T._STR.findall(_body(src[AM], "internal static readonly string[] %s =" % name))


def _everything(src):
    return "".join(_code(v) for k, v in sorted(src.items()) if k.endswith(".cs") and "/" not in k)


def _c1(src):
    """The parser's literals are the contract's, and it reads each of them."""
    am = _code(src[AM])
    assert 'internal const string OverviewAction = "%s", OverviewPath = "%s";' % (OVERVIEW_ACTION, OVERVIEW_PATH) in am
    assert 'internal const string ModlogAction = "%s", ModlogPath = "%s";' % (MODLOG_ACTION, MODLOG_PATH) in am
    for name, want in (("ScalarKeys", SCALARS), ("WaitKeys", WAITS), ("GameKeys", GAMES), ("ModKeys", MODS), ("ArrayKeys", ARRAYS)):
        assert _array(src, name) == want, (name, _array(src, name))
    ov = _body(src[AM], PARSE_OV)
    for k in SCALARS + ARRAYS:
        assert '"%s"' % k in ov, k
    for k in LAST:
        assert 'Text(r, "%s")' % k in ov or 'Time(r, "%s")' % k in ov, k
    assert 'WaitKeys[i] + "_at"' in ov and "Whole(n, WaitKeys[i])" in ov
    assert "Ints(n, GameKeys[i])" in ov and "Ints(n, ModKeys[i])" in ov
    log = _body(src[AM], PARSE_LOG)
    for k in MODLOG_ROW + ["total", "counts_by_action", "next", "rows", "player", "steam_id", "name", "label", "count"]:
        assert '"%s"' % k in log, k


def test_c1_the_parser_reads_the_contracts_literals():
    _check(_c1, lambda s: _replace(s, AM, '"m_bans", "m_mutes"', '"m_bans", "m_muted"'), _control_comment(AM, PARSE_OV))


def test_c1_a_scalar_the_parser_does_not_read_reds():
    _check(_c1, lambda s: _replace_within(s, AM, PARSE_OV, '"bans_ending_7d"', '"bans_ending"'), _control_comment(AM, PARSE_OV))


def test_c1_a_modlog_key_under_another_name_reds():
    _check(_c1, lambda s: _replace_within(s, AM, PARSE_LOG, '"action_label"', '"actionLabel"'), _control_comment(AM, PARSE_LOG))


def _c2(src):
    """The two reads: their route, their signed action, an empty target."""
    ac = src[AC]
    assert 'FetchAdminRead(adminSteamId, AdminModel.OverviewPath, AdminModel.OverviewAction, "", done);' in _body(ac, F_OV)
    assert "FetchAdminRead(adminSteamId, AdminModel.ModlogPath, AdminModel.ModlogAction, query, done);" in _body(ac, F_LOG)
    read = _body(ac, READ)
    assert 'ComputeAdminHmacHex($"admin:{adminSteamId}:{action}:")' in read
    assert 'string url = $"{baseUrl}{path}"' in read
    assert '$"?admin_steam_id={UnityWebRequest.EscapeURL(adminSteamId)}"' in read
    assert '$"&hmac_signature={UnityWebRequest.EscapeURL(sig)}"' in read
    assert 'if (string.IsNullOrEmpty(adminSteamId)) { done(false, 0, ""); return; }' in read
    assert "onResponseCode: c => code = c" in read
    every = _everything(src)
    assert every.count("FetchAdminRead(") == 3, every.count("FetchAdminRead(")
    for path in (OVERVIEW_PATH, MODLOG_PATH):
        assert every.count('"%s"' % path) == 1, path
    q = _fold(_body(src[PR], LOG_QUERY))
    assert 'sb.Append("limit=")' in q
    for word in ("player", "action", "actor", "q", "since", "after"):
        assert 'Add(sb, "%s", ' % word in q, word
    assert "sb.Append('&').Append(key).Append('=').Append(escape == null ? value : escape(value));" in src[PR]


def test_c2_the_overview_read_signs_its_action():
    _check(_c2, lambda s: _replace_within(s, AC, F_OV, "AdminModel.OverviewAction", "AdminModel.ModlogAction"), _control_comment(AC, F_OV))


def test_c2_the_log_read_signs_its_action():
    _check(_c2, lambda s: _replace_within(s, AC, F_LOG, "AdminModel.ModlogPath", "AdminModel.OverviewPath"), _control_comment(AC, F_LOG))


def test_c2_the_target_of_both_is_empty():
    _check(_c2, lambda s: _replace_within(s, AC, READ, "{action}:", "{action}:{path}"), _control_comment(AC, READ))


def _c3(src):
    """The Overview asks one read, one at a time: on opening, by Refresh and
    after 60 s while it is open; nothing else asks it."""
    adm = src[ADM]
    every = _everything(src)
    assert every.count("FetchAdminOverview(") == 2, "a second caller of the Overview's read"
    ask = _fold(_body(adm, ASK_OV))
    # F4 (CLIENT-FOLD-4-FIX1): one at a time by the in-flight mark, whose answer of an older generation changes nothing
    assert ask.startswith("{ if (adminOvMark.Busy(FlightHost.Now)) return;"), ask[:60]
    assert 'if (string.IsNullOrEmpty(sid) || !ApiClient.IsAdmin) return; int gen = adminOvMark.Begin(FlightHost.OfPlugin(), FlightHost.Now); adminOvAsked = Time.unscaledTime;' in ask
    assert "ApiClient.FetchAdminOverview(sid, (ok, code, body) => { if (!adminOvMark.End(gen)) return;" in ask
    # its definition, the page's opening, the minute, and the bottom bar's Refresh
    # on the Server page (by a press alone)
    assert len(re.findall(r"AskAdminOverview\(\)", every)) == 4
    assert "AskAdminPage(press); if (press && AdminMenuRules.ClampPage(adminPage, true) == AdminMenuRules.Page.Server) AskAdminOverview(); }" in _fold(_body(adm, REFRESH_DATA))
    assert '"Refresh"' not in _body(adm, T.P_SERVER), "one Refresh on the Server page: the bottom bar's"
    assert "case AdminMenuRules.Page.Overview: AskAdminOverview(); break;" in _body(adm, ASK_PAGE)
    assert "if (AdminPageRules.OverviewDue(adminOvAsked, Time.unscaledTime, adminOvMark.Busy(FlightHost.Now))) AskAdminOverview();" in _body(adm, TICK_OV)
    assert re.search(r"case AdminMenuRules\.Page\.Overview: TickAdminOverview\(pointer\); break;", _fold(_body(adm, TICK)))
    assert "if (currentTab != 6 || !ApiClient.IsAdmin || adminShown < 0) return;" in _body(adm, TICK)
    assert "internal const double OverviewEverySeconds = 60.0;" in src[PR]
    assert "panel.AddComponent<AdminTicker>();" in _body(adm, BUILD)
    # the failed answer keeps the last one
    assert "if (!adminOvFailed) { adminOv = o;" in ask


def test_c3_the_overview_is_asked_one_at_a_time():
    _check(_c3, lambda s: _replace_within(s, ADM, ASK_OV, "            if (adminOvMark.Busy(FlightHost.Now)) return;\n", ""), _control_comment(ADM, ASK_OV))


def test_c3_the_overview_is_asked_from_its_page_alone():
    _check(_c3, lambda s: T._insert_after_open(s, ADM, ASK_SERVER, "            AskAdminOverview();"), _control_comment(ADM, ASK_SERVER))


def _c4(src):
    """A chat moderator who is no admin: one page, its four buttons, and no read
    but the mute list by Refresh; nothing else is built."""
    adm = src[ADM]
    ask = _body(adm, ASK_PAGE)
    role = ask.find("if (!ApiClient.IsAdmin) return;")
    assert 0 <= role < ask.index("switch ("), ask[:200]
    # F6 (CLIENT-FOLD-4-FIX1): a page built under the admin flag asks its read where it is built;
    # the opening asks only when nothing was built, and only for an admin
    assert "if (!ApplyAdminPanelScope() && ApiClient.IsAdmin) AskAdminPage();" in _body(adm, OPENED)
    assert "if (built && full) AskAdminPage();" in _body(adm, APPLY)
    data = _fold(_body(adm, REFRESH_DATA))
    assert "if (!ApiClient.IsAdmin) { if (ApiClient.IsChatModerator) ApiClient.FetchChatMutes(sid); return; } AskAdminPage(press);" in data
    assert "if (!ApiClient.IsAdmin || adminShown < 0) return;" in _body(adm, REFRESH)
    assert "if (!ApiClient.IsAdmin) return;" not in _body(adm, APPLY)
    for sig in (ASK_OV, ASK_LOG):
        assert "|| !ApiClient.IsAdmin) return;" in _body(adm, sig), sig
    # FIX2 M7: the build (F6), opening the tab and a sub-tab ask as an opening; Refresh passes its press
    assert len(re.findall(r"AskAdminPage\(\)", _code(adm))) == 3 and _code(adm).count("AskAdminPage(press);") == 1
    assert "AskAdminPage" not in _code(src[NU])
    assert len(re.findall(r"AskAdminLockdown\(\)", _code(adm))) == 2
    # SwitchTab and RefreshData reach the pages by one call each
    nu = _code(src[NU])
    assert nu.count("if(idx==6)AdminTabOpened();") == 1 and nu.count("if(currentTab==6)RefreshAdminData(press);") == 1
    assert _code(adm + src[NU]).count("AdminTabOpened()") == 2 and _code(adm + src[NU]).count("RefreshAdminData(press)") == 1
    assert "internal static bool AdminSearchShown => currentTab == 6 && ApiClient.IsAdmin && adminShown == (int)AdminMenuRules.Page.Log;" in adm


def test_c4_a_moderators_opening_asks_nothing():
    _check(_c4, lambda s: _replace_within(s, ADM, OPENED, "if (!ApplyAdminPanelScope() && ApiClient.IsAdmin) AskAdminPage();",
                                          "if (!ApplyAdminPanelScope()) AskAdminPage();"), _control_comment(ADM, OPENED))
    _check(_c4, lambda s: _replace_within(s, ADM, APPLY, "if (built && full) AskAdminPage();", "if (built) AskAdminPage();"),
           _control_comment(ADM, OPENED))


def test_c4_a_page_is_asked_behind_the_role():
    _check(_c4, lambda s: _replace_within(s, ADM, ASK_PAGE, "            if (!ApiClient.IsAdmin) return;\n", ""), _control_comment(ADM, ASK_PAGE))


def test_c4_the_log_is_asked_behind_the_role():
    _check(_c4, lambda s: _replace_within(s, ADM, ASK_LOG, " || !ApiClient.IsAdmin", ""), _control_comment(ADM, ASK_LOG))


# Page -> the reads its opening asks.
READS = {
    "Bans": "ApiClient.FetchBannedUsers(sid);",
    "Chat": "ApiClient.FetchChatMutes(sid); AskAdminLockdown();",
    "Reviews": "ApiClient.FetchFlaggedMatches(sid); ApiClient.FetchAdminRecentSeries(sid); ApiClient.FetchAdminQuarantine(sid);",
    "Log": "ReloadAdminLog();",
    "Server": "AskAdminServer();",
    "Overview": "AskAdminOverview();",
}


def _c5(src):
    """Each page asks its own reads when it is opened and has a case of its own to
    paint; the read of every list reports both its ends (ApiClient.AskList)."""
    ask, paint = _body(src[ADM], ASK_PAGE), _body(src[ADM], REFRESH)
    assert len(re.findall(r"case AdminMenuRules\.Page\.", ask)) == len(READS)
    for page, calls in READS.items():
        assert "case AdminMenuRules.Page.%s: %s break;" % (page, calls) in ask, page
        assert "case AdminMenuRules.Page.%s: " % page in paint, page
    server = _body(src[ADM], ASK_SERVER)
    for call in ("ApiClient.FetchAdminAlerts();", "ApiClient.FetchAdminAdmins(sid);", "ApiClient.FetchArtistsList();", "ApiClient.FetchI18nGrants(sid);"):
        assert server.count(call) == 1, call
    api = src[AC]
    for one in ("callback = AskList(ArtistsList, callback);", "callback = AskList(TranslatorsList, callback);", "callback = AskList(FlaggedList, callback);",
                "callback = AskList(SeriesList, callback);", "callback = AskList(RejectedList, callback);", "callback = AskList(AdminsList, callback);",
                "callback = AskList(MutesList, callback);", "onDone = AskList(AlertsList, onDone);", "if (!ok) { onDone(false); return; }"):
        assert api.count(one) == 1, one
    assert api.count("AskList(") == 9, "a list's read without its word on the page, or twice"
    said = _code(src[ADM])
    for state in ("ArtistsList", "TranslatorsList", "FlaggedList", "SeriesList", "RejectedList", "AdminsList", "MutesList", "AlertsList"):
        # its words once on its page: by AdminPageRules.Says itself or by AdminListHead (F5)
        n = said.count("AdminPageRules.Says(ApiClient.%s, " % state) + len(re.findall(r'AdminListHead\(I18n\.Tr\("[^"]+"\), ApiClient\.%s, ' % state, said))
        assert n == 1, state
    # no read of these pages leaves from another tab's paint
    nu = _code(src[NU])
    for call in ("ApiClient.FetchModlog(", "ApiClient.FetchAdminAlerts(", "ApiClient.FetchAdminOverview("):
        assert call not in nu, call


def test_c5_each_page_asks_its_own_reads():
    _check(_c5, lambda s: _replace_within(s, ADM, ASK_PAGE, " ApiClient.FetchAdminQuarantine(sid);", ""), _control_comment(ADM, ASK_PAGE))


def test_c5_a_failed_read_of_the_alerts_reaches_the_page():
    _check(_c5, lambda s: _replace_within(s, AC, "public static void FetchAdminAlerts(Action<bool> onDone = null)", "if (!ok) { onDone(false); return; }", "if (!ok) return;"), _control_comment(ADM, ASK_PAGE))


def _c6(src):
    """An older server: no answer and no key are drawn as "not recorded yet" in
    their place, each block by its own check; the page stays whole."""
    fill = _body(src[ADM], FILL_OV)
    assert "var o = adminOv ?? AdminModel.ParseOverview(null);" in fill
    assert "string none = AdminNoneWord();" in fill and "string v = adminOv != null ? AdminPageRules.TileValue(i, o) : none;" in fill
    assert "private static string AdminNoneWord() { return AdminPageRules.NoneWord(AdminOvRead()); }" in _code(src[ADM])
    assert fill.count(".SayNone(key, none);") == 6, fill.count(".SayNone(key, none);")
    assert fill.count("AdminChartRules.Drawable(") == 5
    for one in ("adminGames", "adminHours", "adminNew", "adminMods", "adminMonths", "adminWaits"):
        assert "%s.SayNone(key, none);" % one in fill, one
    vers = _body(src[ADM], FILL_VERS)
    assert "if (!there) { bars.SayNone(key, AdminNoneWord()); return; }" in vers and "AdminChartRules.Drawable(" in vers
    assert 'o.LastRows == null ? AdminNoneWord() : I18n.Tr("no moderator action is recorded")' in _body(src[ADM], FILL_LAST)
    assert "if (adminLog == null || adminLog.Counts == null) { adminLogKinds.SayNone(key, AdminPageRules.NoneWord(adminLog != null, AdminLogBusy, adminLogFailed || AdminLogGaveUp, adminLogCode)); return; }" in _body(src[ADM], FILL_LOG)
    assert 'internal static string NotRecorded() { return I18n.Tr("not recorded yet"); }' in src[PR]
    server = _body(src[ADM], FILL_SERVER)
    assert "AdminPageRules.ForReview(adminOv, AdminNoneWord(), AdminOvRead(), AdminOvWhen())" in src[ADM]
    assert "AdminPageRules.Maintenance(adminOv, AdminNoneWord())" in server and "NotRecorded()" not in server


def test_c6_an_absent_block_says_so_in_its_place():
    _check(_c6, lambda s: _replace_within(s, ADM, FILL_OV, "else adminMods.SayNone(key, none);", "else { }"), _control_comment(ADM, FILL_OV))


def test_c6_an_answer_that_is_not_there_is_an_empty_one():
    _check(_c6, lambda s: _replace_within(s, ADM, FILL_OV, "var o = adminOv ?? AdminModel.ParseOverview(null);", "var o = adminOv;"),
           _control_comment(ADM, FILL_OV))


def _c7(src):
    """The drawings are UIFactory images built when the data changes: no texture,
    no OnGUI, one Update (the panel's ticker, which catches what a pointer rule
    throws and leaves that page alone until it is built again), and the Overview is
    filled once per answer."""
    ch = _code(src[CH])
    for word in ("Texture2D", "OnGUI", "LateUpdate", "FixedUpdate", "GUI.", "JsonUtility", "new Mesh", "Shader"):
        assert word not in ch, word
        assert word in ("GUI.",) or word not in _code(src[CR]), word
    assert ch.count("Update()") == 1
    assert "private void Update() { try { NativeUI.AdminTick(); } catch (System.Exception ex) { NativeUI.AdminTickFailed(ex); } }" in _fold(ch)
    assert "if ((adminTickStopped & (1 << adminShown)) != 0) return;" in _body(src[ADM], TICK)
    assert "if (adminShown >= 0) adminTickStopped |= 1 << adminShown;" in _body(src[ADM], "internal static void AdminTickFailed(Exception ex)")
    assert "adminTickStopped &= ~(1 << (int)page);" in _body(src[ADM], "private static GameObject BuildAdminPage(AdminMenuRules.Page page, bool full)")
    assert "if (key != null && key.Equals(dataKey) && kind == k) return;" in ch
    assert "if (key != null && key.Equals(dataKey) && kind == Kind.None) return;" in ch
    assert "if (key != null && key.Equals(dataKey) && Count == data.Count) return false;" in ch
    fill = _fold(_body(src[ADM], FILL_OV))
    assert "if (ReferenceEquals(adminOvDrawn, key)) return; adminOvDrawn = key;" in fill
    log = _fold(_body(src[ADM], FILL_LOG))
    assert "if (ReferenceEquals(adminLogDrawn, key)) return; adminLogDrawn = key;" in log
    tick = _body(src[CH], "internal void Tick(Vector3 mouse, bool pointer)")
    assert "if (Root == null || !Root.activeInHierarchy) return;" in tick
    assert "if (at == under) return;" in tick
    adm = _code(src[ADM])
    assert "JsonUtility" not in adm and "OnGUI" not in adm and "Texture2D" not in adm
    assert "JsonUtility" not in _code(src[AM]) and "UnityEngine" not in _code(src[AM]) + _code(src[CR]) + _code(src[PR])


def test_c7_a_pointer_rule_that_throws_is_caught_once():
    _check(_c7, lambda s: _replace_within(s, CH, "private void Update()", "try { NativeUI.AdminTick(); }", "NativeUI.AdminTick(); try { }"), _control_comment(ADM, FILL_OV))
    _check(_c7, lambda s: _replace_within(s, ADM, TICK, "            if ((adminTickStopped & (1 << adminShown)) != 0) return;\n", ""), _control_comment(ADM, FILL_OV))


def test_c7_a_drawing_is_built_when_its_data_changes_only():
    _check(_c7, lambda s: _replace_within(s, ADM, FILL_OV, "            if (ReferenceEquals(adminOvDrawn, key)) return;\n", ""), _control_comment(ADM, FILL_OV))


def _c8(src):
    """Texts of people reach a label by AdminDisplay and SetTextRaw; the three
    SetText calls left are FillAdminReviews' list heads (words and counts)."""
    adm = _code(src[ADM])
    assert len(re.findall(r"UIFactory\.SetText\(", adm)) == 3, re.findall(r"UIFactory\.SetText\([^;]*", adm)
    assert len(re.findall(r"UIFactory\.SetText\(", _body(src[ADM], FILL_REVIEWS))) == 3
    last = _body(src[ADM], FILL_LAST)
    for field in ("r.Actor", "r.Action", "r.Who", "r.Why"):
        assert "AdminDisplay(%s, " % field in last, field
    row = _body(src[ADM], FILL_LOGROW)
    for field in ("AdminPageRules.Who(r)", "AdminPageRules.Whom(r)", "AdminPageRules.Why(r)", "r.Label.Length > 0 ? r.Label : r.Action"):
        assert "AdminDisplay(%s, " % field in row, field
    assert "AdminPageRules.Details(r, AdminWhen(r.At)).Replace('<', '[').Replace('>', ']')" in row
    vers = _body(src[ADM], FILL_VERS)
    assert "AdminDisplay(o.Versions[i], 24)" in vers


def test_c8_a_text_of_a_person_is_shown_by_its_display_form():
    _check(_c8, lambda s: _replace_within(s, ADM, FILL_LAST, "AdminDisplay(r.Why, 160)", "r.Why"), _control_comment(ADM, FILL_LAST))


def _c9(src):
    """The old audit picker, its read and the pages it stood on are gone."""
    every = _everything(src)
    for word in ("/api/v1/admin/actions", "FetchAdminActions", "ParseAdminActions", "AdminActionEntry", "CachedAdminActions",
                 "OpenAdminActionLogPicker", "OpenAdminRosterPicker", "SetAdminPage(", "adminOnlySections", "adminPageQueues", "admin_actions_list"):
        assert word not in every, word
    assert "int[][] GROUP_MEMBERS=" in _code(src[NU])
    assert "tabPanels[14]=" not in _code(src[NU])
    assert _code(src[NU] + src[ADM]).count("BuildBannedTab(") == 2 and "BuildBannedTab(body.transform)" in _code(src[ADM])
    assert "if (!ApiClient.IsAdmin || adminBansContainer == null) return;" in _body(src[NU], T.REFRESH_BANNED)


def test_c9_the_old_audit_picker_and_its_read_are_gone():
    _check(_c9, lambda s: T._insert_after_open(s, AC, READ, '            var old = "/api/v1/admin/actions";'), _control_comment(AC, READ))


def _c10(src):
    """What takes something away is red and stands last in its row."""
    rows = _launchers(src)
    for page in ("Players", "Chat", "Reviews"):
        flags = [r[6] == "true" for r in rows if r[4] == page]
        assert flags == sorted(flags), (page, flags)
    server = [r[0] for r in rows if r[4] == "Server" and r[0].startswith(("AArt", "ATr"))]
    assert server == ["AArtG", "AArtR", "ATrG", "ATrR"], server
    red = sorted(r[0] for r in rows if r[6] == "true")
    assert red == sorted(["AChatDel", "ALockdown", "ABan", "AArtR", "ATrR"]), red
    assert "return l.Destructive ? Tone.Negative : Tone.Launcher;" in _body(src[RL], "internal static Tone ToneOf(Launcher l)")
    assert "AdminToneColour(AdminMenuRules.ToneOf(l))" in _body(src[ADM], LAUNCHER)


def test_c10_a_destructive_launcher_stands_last():
    def swap(s):
        a = [l for l in s[RL].split("\n") if 'new Launcher("AGrant",' in l][0]
        b = [l for l in s[RL].split("\n") if 'new Launcher("ABan",' in l][0]
        return _replace(s, RL, a + "\n" + b, b + "\n" + a)
    _check(_c10, swap, _control_comment(RL, T.RULES, indent="        "))


def _c11(src):
    """The Log's search field is the fields' pattern: hidden under a report
    screen, part of the keys' mutex in the three places; an answer to a
    replaced question is dropped, and so is the answer held when the Log is
    opened at a record."""
    draw = _body(src[CU], DRAW_SEARCH)
    assert "if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.AdminSearchShown, SessionReportView.Active) || PageImguiHidden) return;" in draw
    assert _fold(draw).startswith("{ adminSearchFocused = false;")
    assert "adminSearchFocused = GUI.GetNameOfFocusedControl() == ADMIN_SEARCH_CTRL;" in draw
    assert len(re.findall(r"\|\| adminSearchFocused", _code(src[CU]))) == 3
    tick = _body(src[ADM], TICK_LOG)
    assert "Time.unscaledTime - adminLogTypedAt >= 0.6f" in tick
    ask = _fold(_body(src[ADM], ASK_LOG))
    # F4 (CLIENT-FOLD-4-FIX1): the in-flight mark's generation numbers the question
    assert "int gen = adminLogMark.Begin(FlightHost.OfPlugin(), FlightHost.Now);" in ask and "if (!adminLogMark.End(gen)) return;" in ask
    # Opening the Log at a record drops the answer held, asked under the filters it clears.
    assert "adminLogSpan = 3; adminLog = null;" in _fold(_body(src[ADM], LOG_AT))
    assert "AdminPageRules.LogQuery(adminLogPlayer, adminLogKind, adminLogActor, adminLogSearch, since, adminLogAfter, AdminPageRules.LogPage," in ask
    assert "internal const int LogPage = 50, LogSearchMax = 64;" in src[PR]


def test_c11_an_answer_to_a_replaced_question_is_dropped():
    _check(_c11, lambda s: _replace_within(s, ADM, ASK_LOG, "if (!adminLogMark.End(gen)) return;", "if (false) return;"), _control_comment(ADM, ASK_LOG))


def test_c11_the_log_at_a_record_drops_the_answer_held():
    _check(_c11, lambda s: _replace_within(s, ADM, LOG_AT, "            adminLog = null;\n", ""), _control_comment(ADM, LOG_AT))


def _c12(src):
    """The waiting bars: each opens its place, the mail reports' is no button."""
    wire = _fold(_body(src[ADM], WIRE_WAITS))
    assert "bool opens = AdminPageRules.WaitOpens(i); SetButtonInteractable(adminWaits.RowAt(i), opens);" in wire
    assert "if (opens) WireButton(adminWaits.RowAt(i), AdminModel.WaitKeys[i], () => OpenAdminWait(at));" in wire
    opens = _fold(_body(src[ADM], "private static void OpenAdminWait(int i)"))
    cases = re.findall(r"case (\d):", opens)
    assert cases == ["0", "1", "2", "3", "5"], cases
    for call in ("PlayerReportUI.OpenAdmin();", "CompetitiveUI.OpenBugReportAdminViewer();", "CompetitiveUI.OpenCosmeticReview();",
                 "OpenAdminPage((int)AdminMenuRules.Page.Reviews);"):
        assert opens.count(call) == 1, call
    assert "return i >= 0 && i < AdminModel.WaitKeys.Length && i != 4;" in _body(src[PR], "internal static bool WaitOpens(int i)")


def test_c12_a_bar_without_a_place_is_no_button():
    _check(_c12, lambda s: _replace_within(s, ADM, WIRE_WAITS, "if (opens) WireButton", "WireButton"), _control_comment(ADM, WIRE_WAITS))


def _c13(src):
    """The three suites are registered and the files they run are compiled."""
    for suite, cls in (("admincharts", "AdminChartRules"), ("adminmodel", "AdminModel"), ("adminpages", "AdminPageRules")):
        a, b = T._span(src[MAIN], 'RunSuite("%s"' % suite, raw=True)
        block = _code(src[MAIN][a:b])
        assert "var r = %s.SelfTest();" % cls in block and "return new Suite(r.Passed + r.Failed, r.Failed, r.Report.ToString());" in block
        assert '<Compile Include="../../plugin/%s.cs" />' % cls in src[CSPROJ] and '<Compile Include="%sSelfTest.cs" />' % cls in src[CSPROJ]


def test_c13_the_three_suites_are_registered():
    _check(_c13, lambda s: _replace(s, CSPROJ, '    <Compile Include="AdminModelSelfTest.cs" />\n', ""),
           lambda s: T._insert_after_open(s, MAIN, 'RunSuite("adminmodel"', "                              // control", raw=True))


def _c15(src):
    """One meaning, one colour: each drawing takes its own set of the palette, a
    kind's bar its group's, the mutes' bars are named for what they count."""
    fill = _body(src[ADM], FILL_OV)
    for call in ("adminGames.Stacked(key, days, games, AdminChartRules.ModeColours, o.Games,", "adminHours.Lines(key, hd, hours, AdminChartRules.HourColours, hourSeries,",
                 "adminNew.Twin(key, days, news, AdminChartRules.NewColours, newSeries,", "adminMods.Stacked(key, days, mods, AdminChartRules.GroupColours, o.Mods,",
                 "AdminChartRules.MonthColours, monthSeries,"):
        assert fill.count(call) == 1, call
    assert "Series = AdminPageRules.KindColour(c.Action)" in _body(src[ADM], FILL_LOG)
    assert "adminLogSeek && seek < 0 && AdminPageRules.Sought(r, adminLogSeekAt, adminLogSeekAction);" in _body(src[ADM], FILL_LOG)
    chat = _body(src[ADM], T.P_CHAT)
    assert 'AdminKey(head.transform, AdminChartRules.Grey, I18n.Tr("Time served"));' in chat
    assert 'AdminKey(head.transform, AdminChartRules.Gold, I18n.Tr("Time left"));' in chat
    row = _body(src[ADM], T.STANDS_IN["AMutes"][1])
    assert "rt.anchorMin = new Vector2(passed.HasValue ? passed.Value : permanent ? 0f : 1f, 0f); rt.anchorMax = Vector2.one;" in row
    ch = _code(src[CH])
    assert ch.count("AdminCharts.Of(colours[") == 3 and "AdminCharts.Of(s)" not in ch


def test_c15_the_moderator_groups_take_their_own_colours():
    _check(_c15, lambda s: _replace_within(s, ADM, FILL_OV, "AdminChartRules.GroupColours", "AdminChartRules.ModeColours"), _control_comment(ADM, FILL_OV))


def _c16(src):
    """The contract's erratum 1, E3: the disconnect series carries the sentence
    that a leave from an FFA game is not in it; it is drawn by its legend."""
    fill = _body(src[ADM], FILL_OV)
    at = fill.find("adminNew.Note(AdminPageRules.DisconnectNote());")
    assert 0 <= at < fill.index("adminNew.Twin("), fill[:120]
    assert 'UIFactory.SetTextRaw(note, n > 0 ? noteWords : "");' in src[CH]
    assert 'I18n.Tr("Disconnects do not include leaves from FFA games.")' in src[PR]


def test_c16_the_disconnects_say_what_they_do_not_hold():
    _check(_c16, lambda s: _replace_within(s, ADM, FILL_OV, "adminNew.Note(AdminPageRules.DisconnectNote());", ""), _control_comment(ADM, FILL_OV))


def _c14(src):
    """Times are drawn in the viewer's own zone with the date; a UTC day of a
    series keeps its day."""
    when = _body(src[ADM], "private static string AdminWhen(DateTime? utc)")
    assert "utc.Value.ToLocalTime();" in when and "DateFmt.FullShortYear(l)" in when
    day = _body(src[ADM], "private static string AdminDay(string day)")
    assert "ToLocalTime" not in day and "AdminModel.ParseTime(day)" in day
    parse = _body(src[AM], "internal static DateTime? ParseTime(string iso)")
    assert "DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal" in parse
    assert "UIFactory.SetTextRaw(v.When, AdminWhen(r.At));" in _body(src[ADM], FILL_LOGROW)


def test_c14_a_record_is_drawn_in_the_viewers_zone():
    _check(_c14, lambda s: _replace_within(s, ADM, "private static string AdminWhen(DateTime? utc)", "utc.Value.ToLocalTime();", "utc.Value;"),
           _control_comment(ADM, "private static string AdminWhen(DateTime? utc)"))


# -- turn 2: the findings of the integrator's first look (RULING-ADMIN-UI-LOOK1), each by class --

READ_OF = "internal static ReadSays ReadOf(bool any, bool flight, bool failed, long code)"
OV_READ = "private static AdminPageRules.ReadSays AdminOvRead()"
FILL_CHAT = "private static void FillAdminChat()"
BUILD_OV = "private static void BuildAdminOverview(Transform body)"
LIST_HEAD = "private static string AdminListHead(string name, AdminModel.ListState st, int count, string none)"
LIST_END = "internal bool End(int g, bool ok, DateTime now)"   # FIX2 M3: the read's generation (InFlightMark)
SIZE_LIST = "private static void SizeAdminList(GameObject scroll, IList<GameObject> rows, int shown, float spacing)"
SPLIT_REVIEWS = "private static void SplitAdminReviews(int series, int rejected, int flags)"
CH_DRAW = "private void Draw()"
CH_SCALE = "private float DrawScale(int max, float y0, float h, float w, bool topAlone, float floor)"
CH_AXIS = "private void DrawAxis(float w)"
REVERSE = "private static void ConfirmReverseSeries(ApiClient.AdminSeriesEntry e)"
# NativeUI.cs's admin rows and the moderation windows the pages' buttons open, from the rejected
# reports' row to the series' reverse.
FLOWS_FROM = "private static GameObject BuildAdminQuarantineRow(Transform parent, int idx)"
# The calls that draw their text as given; the argument positions that hold the text.
RAW_SINKS = ((re.compile(r"UIFactory\.SetTextRaw\s*\("), (1,)), (re.compile(r"(?<![.\w])ShowInfoPopupRaw\s*\("), (0, 1)),
             (re.compile(r"CompetitiveUI\.OpenConfirm\s*\("), (0,)), (re.compile(r"(?<![.\w])SetAdminRowText\s*\("), (1,)),
             (re.compile(r"UIFactory\.FitToWidth\s*\("), (1,)))
_TR_CALL = re.compile(r"I18n\.Tr[FC]?\s*\(")


def _c17(src):
    """F1: one rule for every answer that is not a good read (AdminPageRules.ReadOf). After a
    good read a failed one, a 404 as well, leaves that read standing with its time; that the
    server has none is said only when nothing was read. The Overview, the Reviews line, the
    Server page, the Log and the Chat's lockdown each say their read by it, and the answer
    handlers keep the read before when the new one failed."""
    rd = _body(src[PR], READ_OF)
    first = "if (any) return failed ? ReadSays.Stale : ReadSays.Read;"
    assert first in rd and rd.index(first) < rd.index("if (failed && code == 404) return ReadSays.Missing;"), rd
    assert "return AdminPageRules.ReadOf(adminOv != null, adminOvMark.Busy(now), adminOvFailed || adminOvMark.GaveUp(now), adminOvCode);" in _body(src[ADM], OV_READ)
    assert "AdminPageRules.OverviewLine(AdminOvRead(), AdminOvWhen())" in _body(src[ADM], FILL_OV)
    assert "AdminPageRules.ForReview(adminOv, AdminNoneWord(), AdminOvRead(), AdminOvWhen())" in _body(src[ADM], FILL_REVIEWS)
    assert "AdminPageRules.ServerLine(AdminOvRead(), AdminOvWhen())" in _body(src[ADM], FILL_SERVER)
    assert "AdminPageRules.LogNote(adminLog != null, AdminLogBusy, adminLogFailed || AdminLogGaveUp, adminLogCode, " in _body(src[ADM], FILL_LOG)
    assert "AdminPageRules.ReadOf(adminLockRead, adminLockMark.Busy(lockNow), adminLockFailed || adminLockMark.GaveUp(lockNow), adminLockCode)" in _body(src[ADM], FILL_CHAT)
    ov = _body(src[ADM], ASK_OV)
    assert "if (!adminOvFailed)" in ov and ov.count("adminOv = ") == 1 and "adminOv = o;" in ov, ov
    log = _body(src[ADM], ASK_LOG)
    assert "if (!adminLogFailed) { adminLog = m; adminLogAt = DateTime.UtcNow; adminLogHeld = question; }" in log
    assert "else if (!string.Equals(adminLogHeld, question, StringComparison.Ordinal)) adminLog = null;" in log


def test_c17_a_404_after_a_good_read_leaves_its_numbers_with_their_time():
    _check(_c17, lambda s: _replace_within(s, PR, READ_OF, "if (any) return failed ? ReadSays.Stale : ReadSays.Read;",
                                           "if (any && !(failed && code == 404)) return failed ? ReadSays.Stale : ReadSays.Read;"),
           _control_comment(PR, READ_OF))


def test_c17_a_failed_read_of_the_overview_keeps_the_one_before():
    _check(_c17, lambda s: _replace_within(s, ADM, ASK_OV, "adminOvFailed = o == null || !o.Read;",
                                           "adminOvFailed = o == null || !o.Read; if (adminOvFailed) adminOv = null;"),
           _control_comment(ADM, ASK_OV))


def _c18(src):
    """F2: the drawings put every word where the chart rules place it: a twin's two plots by
    TwinParts with the upper's scale words over the lower's (FloorOver), each scale word by
    ScaleWords, each axis word by AxisWords. No word is placed by the drawing's own arithmetic."""
    draw = _body(src[CH], CH_DRAW)
    for one in ("AdminChartRules.TwinParts(h, out lowH, out highY0, out highH);",
                "float lowTop = DrawColumns(1, 1, 0f, lowH, w, -AdminChartRules.LabelH / 2f);",
                "DrawColumns(0, 1, highY0, highH, w, AdminChartRules.FloorOver(lowTop));",
                "DrawColumns(0, series.Length, 0f, h, w, -AdminChartRules.LabelH / 2f);"):
        assert one in draw, one
    scale = _body(src[CH], CH_SCALE)
    assert "var words = AdminChartRules.ScaleWords(max, y0, h, topAlone, floor);" in scale and "return AdminChartRules.WordsTop(words);" in scale
    assert "NextLabel(AdminPageRules.N(s.Value), -Left, s.Bottom, AdminChartRules.ScaleW, AdminChartRules.LabelH, UIFactory.AlignMidRight);" in scale
    axis = _body(src[CH], CH_AXIS)
    assert "foreach (var a in AdminChartRules.AxisWords(axis.Length, w, strideUnit))" in axis
    assert "NextLabel(axis[a.Index], a.Left, -AxisH, AdminChartRules.AxisW, AdminChartRules.LabelH, UIFactory.AlignMidCenter);" in axis
    ch = _code(src[CH])
    assert "private const float Left = AdminChartRules.ScaleLeft, AxisH = AdminChartRules.AxisH," in ch
    # its definition and the two words' calls above: no other word in a plot
    assert len(re.findall(r"(?<![\w.])NextLabel\(", ch)) == 3, re.findall(r"(?<![\w.])NextLabel\([^;]*", ch)
    assert "0.54f" not in ch


def test_c18_the_upper_plots_words_start_over_the_lowers():
    _check(_c18, lambda s: _replace_within(s, CH, CH_DRAW, "AdminChartRules.FloorOver(lowTop)", "-AdminChartRules.LabelH / 2f"),
           _control_comment(CH, CH_DRAW))


def _c19(src):
    """F3: a tile shows its number in the number's size, and the words for a missing value in
    the value size on up to two lines in the number's place (AdminPageRules.TileIsNumber),
    never cut to the number's width."""
    build = _body(src[ADM], BUILD_OV)
    assert 'adminTileValues[i] = AdminCharts.Text(tile.transform, "AOTV" + i, AdminPageRules.TileValuePt(true), AdminCharts.TEXT, UIFactory.AlignMidLeft, true);' in build
    assert 'adminTileWords[i] = AdminCharts.Text(tile.transform, "AOTW" + i, AdminPageRules.TileValuePt(false), AdminCharts.DIM, UIFactory.AlignMidLeft, false);' in build
    assert "UIFactory.SetWordWrap(adminTileWords[i], true);" in build
    fill = _body(src[ADM], FILL_OV)
    for one in ("bool number = adminOv != null && AdminPageRules.TileIsNumber(i, o);",
                'UIFactory.SetTextRaw(adminTileValues[i], number ? UIFactory.FitToWidth(adminTileValues[i], v, AdminPageRules.TileWidth) : "");',
                'UIFactory.SetTextRaw(adminTileWords[i], number ? "" : v);'):
        assert one in fill, one


def test_c19_a_tiles_words_stand_in_the_value_size():
    _check(_c19, lambda s: _replace_within(s, ADM, FILL_OV, "bool number = adminOv != null && AdminPageRules.TileIsNumber(i, o);", "bool number = adminOv != null;"),
           _control_comment(ADM, FILL_OV))


def _pages_source(src):
    """The source of the seven pages and of the windows their buttons open."""
    nu = src[NU]
    out = {NU: nu[nu.index(FLOWS_FROM):T._span(nu, REVERSE)[1]]}
    for f in (ADM, PR, CH, CR, AM):
        out[f] = src[f]
    return out


def _without_tr(arg):
    """An argument with its I18n.Tr/TrF/TrC calls taken out."""
    out, i = [], 0
    while True:
        m = _TR_CALL.search(arg, i)
        if not m:
            return "".join(out) + arg[i:]
        out.append(arg[i:m.start()])
        i = m.end() - 1 + len(i18n_extract.find_call_body(arg, m.end() - 1)) + 2


def _c20(src):
    """F4: every text of the seven pages, and of the windows their buttons open, that the
    client builds is read through the catalogue when it is drawn and has its four entries:
    each key the extractor finds in the pages' source has an entry in ES, RU, UK and SV, and
    no literal with words reaches a call that draws its text as given outside I18n.Tr/TrF."""
    pages = _pages_source(src)
    found, sites = {}, {}
    for fn, text in pages.items():
        i18n_extract.harvest_source(fn, text, found, sites)
    assert len(found) >= 250, len(found)   # 306 keys on this tree: the sweep reads the pages, not an empty span
    blocks = {loc: _body(src[T.CAT], T.DECL % loc) for loc in T.LOCALES}
    lack = []
    for k in sorted(found):
        entry = '["%s"]' % i18n_extract.cs_escape(k)
        missing = [loc for loc in T.LOCALES if entry not in blocks[loc]]
        if missing:
            lack.append("%r %s" % (k, "/".join(missing)))
    assert not lack, "keys of the pages' source without their four entries: %s" % lack
    raw, sinks = [], 0
    for fn, text in pages.items():
        code = _code(text)
        for rx, at in RAW_SINKS:
            for m in rx.finditer(code):
                args = i18n_extract.split_top_level_args(i18n_extract.find_call_body(code, m.end() - 1))
                for p in at:
                    if p < len(args):
                        sinks += 1
                        raw += ["%s: %s" % (fn, lit) for lit in i18n_extract.STR_LIT.findall(_without_tr(args[p]))
                                if i18n_extract.looks_translatable(i18n_extract.unescape(lit))]
    assert sinks >= 80, sinks   # 96 calls on this tree: the sweep reads the pages' raw texts
    assert not raw, "texts drawn as given, outside the catalogue: %s" % raw


def test_c20_a_page_text_without_its_entries_reds():
    _check(_c20, lambda s: _replace(s, ADM, 'I18n.Tr("nobody holds the artist role")', 'I18n.Tr("nobody holds the artist role now")'),
           _control_comment(ADM, T.P_SERVER))


def test_c20_a_window_text_without_its_entries_reds():
    _check(_c20, lambda s: _replace_within(s, NU, REVERSE, 'I18n.TrF("Reverse {0} series #{1}?', 'I18n.TrF("Reverse the {0} series #{1}?'),
           _control_comment(NU, REVERSE))


def test_c20_a_text_drawn_as_given_reds():
    _check(_c20, lambda s: _replace_within(s, ADM, FILL_SERVER, "UIFactory.SetTextRaw(txtAdminOvTime, AdminPageRules.ServerLine(",
                                           'UIFactory.SetTextRaw(txtAdminOvTime, "Server: " + AdminPageRules.ServerLine('),
           _control_comment(ADM, FILL_SERVER))


def _c21(src):
    """F5: a list whose newest read failed shows no number; the rows of its last good read
    stand with that read's time. Every list head of the pages is said by its own read
    (AdminListHead, or ListHead with the list's time), and a list's state keeps the time of
    its last good read."""
    head = _body(src[ADM], LIST_HEAD)
    assert "return AdminPageRules.ListHead(name, AdminPageRules.Says(st, count), count, none, AdminWhen(st.At));" in head, head
    assert len(re.findall(r'AdminListHead\(I18n\.Tr\("[^"]+"\), ApiClient\.\w+List, ', _code(src[ADM]))) == 6
    rev = _body(src[ADM], FILL_REVIEWS)
    for one in ('AdminPageRules.ListHead(I18n.Tr("Recent Ranked Series"), seriesSays, series.Count, I18n.Tr("none"), AdminWhen(ApiClient.SeriesList.At))',
                'AdminPageRules.ListHead(I18n.Tr("Rejected Reports"), rejectedSays, rejected.Count, AdminPageRules.NothingWaits(), AdminWhen(ApiClient.RejectedList.At))',
                "needResolve > 0 && seriesSays == AdminPageRules.ListSays.Count", "rejected.Count > shown && rejectedSays == AdminPageRules.ListSays.Count"):
        assert one in rev, one
    end = _body(src[AM], LIST_END)
    assert "if (ok) { Read = true; At = now; }" in end and "Failed = !ok;" in end, end
    # CLIENT-FOLD-6 FIX 1B R1: the read ends through the state's Answer, which ends it by End
    assert "state.Answer(g, ok, DateTime.UtcNow);" in _code(src[AC])
    assert "if (!End(g, ok, now)) return false;" in _body(src[AM], "internal bool Answer(int g, bool ok, DateTime now)")


def test_c21_a_failed_refresh_shows_no_number():
    _check(_c21, lambda s: _replace_within(s, ADM, LIST_HEAD, "AdminPageRules.Says(st, count)", "(st.Read ? AdminPageRules.ListSays.Count : AdminPageRules.Says(st, count))"),
           _control_comment(ADM, LIST_HEAD))


def test_c21_the_rows_keep_the_time_of_their_read():
    _check(_c21, lambda s: _replace_within(s, AM, LIST_END, "if (ok) { Read = true; At = now; }", "if (ok) Read = true; At = now;"),
           _control_comment(AM, LIST_END, indent="                "))


def _c22(src):
    """F6: the lists follow each other. Each list's place is as high as its rows and at most
    its share of the page (AdminPageRules.ListHeight), on the Chat, Reviews and Server pages;
    an empty review list gives its place away; the recent series say "none" when there is
    none, as nothing of theirs waits."""
    size = _body(src[ADM], SIZE_LIST)
    assert "float h = AdminPageRules.ListHeight(AdminPageRules.RowsHeight(heights, spacing), AdminPageHeight());" in size
    assert "UIFactory.SetMinH(scroll, AdminPageRules.ListLeast(h)); UIFactory.SetPrefH(scroll, h);" in size
    split = _body(src[ADM], SPLIT_REVIEWS)
    assert "adminReviewLists[i].SetActive(n[i] > 0);" in split and "SizeAdminList(adminReviewLists[i], pools[i], n[i], ADMIN_LIST_SPACING);" in split
    assert "SplitAdminReviews(series.Count, shown, flags.Count);" in _body(src[ADM], FILL_REVIEWS)
    assert "SizeAdminList(adminMutesScroll, " in _body(src[ADM], FILL_CHAT)
    assert "SizeAdminList(adminAlertsScroll, " in _body(src[ADM], FILL_SERVER)
    assert _code(src[ADM]).count("SizeAdminList(") == 4   # its definition and the three calls above
    assert 'I18n.Tr("Recent Ranked Series"), seriesSays, series.Count, I18n.Tr("none"),' in _body(src[ADM], FILL_REVIEWS)


def test_c22_a_lists_place_is_its_rows():
    _check(_c22, lambda s: _replace_within(s, ADM, SIZE_LIST, " UIFactory.SetPrefH(scroll, h);", ""), _control_comment(ADM, SIZE_LIST))


def test_c22_the_recent_series_do_not_wait():
    _check(_c22, lambda s: _replace_within(s, ADM, FILL_REVIEWS, 'I18n.Tr("Recent Ranked Series"), seriesSays, series.Count, I18n.Tr("none"),',
                                           'I18n.Tr("Recent Ranked Series"), seriesSays, series.Count, AdminPageRules.NothingWaits(),'),
           _control_comment(ADM, FILL_REVIEWS))


CLAIMS = [k for k in sorted(globals()) if re.match(r"^_c\d+$", k)]


def test_every_claim_has_its_test():
    assert len(CLAIMS) == 22, CLAIMS
    # Each test belongs to the claim its name begins with (test_c5_... to _c5), and the count per
    # claim is pinned exactly, as test_admin_menu.py pins its own: a mutant test added or dropped
    # moves a number here.
    names = [k for k in globals() if k.startswith("test_c")]
    owner = {n: "_" + n.split("_")[1] for n in names}
    assert set(owner.values()) <= set(CLAIMS), sorted(n for n, c in owner.items() if c not in CLAIMS)
    per = {c: sum(1 for o in owner.values() if o == c) for c in CLAIMS}
    assert per == TESTS_PER_CLAIM, per


TESTS_PER_CLAIM = {"_c1": 3, "_c2": 3, "_c3": 2, "_c4": 3, "_c5": 2, "_c6": 2, "_c7": 2, "_c8": 1, "_c9": 1, "_c10": 1,
                   "_c11": 2, "_c12": 1, "_c13": 1, "_c14": 1, "_c15": 1, "_c16": 1,
                   "_c17": 2, "_c18": 1, "_c19": 1, "_c20": 3, "_c21": 2, "_c22": 2}


@pytest.mark.parametrize("claim", CLAIMS)
def test_each_claim_states_itself(claim):
    assert (globals()[claim].__doc__ or "").strip(), claim
