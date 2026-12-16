"""UI pass 1 (the ask's pictures): what the client's sources must say for U1 to U6,
each claim run three ways (the tree, a mutation that must red, a control edit
that must stay green) by _source_claims.py's machinery. What the
pure rules decide is executed by the client rules harness (suite "uipass").
"""
import colorsys
import re

from _source_claims import CsParseError, _body, _check, _code, _replace, _replace_within, _tree  # noqa: F401

NU, CU, PL, UA = "NativeUI.cs", "CompetitiveUI.cs", "Plugin.cs", "UiAudit.cs"
COMMENT = "            /* control edit */\n"


def _in(text, *needles):
    for n in needles:
        assert n in text, "missing: " + n


def _order(text, *needles):
    at = -1
    for n in needles:
        i = text.find(n, at + 1)
        assert i > at, "missing or out of order: " + n
        at = i


def _comment_in(fname, anchor):
    return lambda src: _replace(src, fname, anchor, COMMENT + anchor)


# -- U1: what shows through -------------------------------------------------

SYNC = "private static void SyncPageBackdrop()"


def test_u1_the_page_takes_its_alpha_from_the_rule_at_its_opening_and_while_it_is_open():
    def claim(src):
        body = _body(src[NU], SYNC)
        _in(body, "PageBackdropRules.PageAlpha(GameStateWatcher.IsInOnlineRoom, menu)", "mm.isOpen",
            "UIFactory.SetImageColor(pageBgGO, new Color(C_BG.r, C_BG.g, C_BG.b, want))")
        opened = _body(src[NU], "public static void Open()")
        _order(opened, "SyncPageBackdrop();", "pageGO.SetActive(true)")
        _in(_body(src[NU], "public static void Tick()"), "SyncPageBackdrop();")
        assert _code(src[NU]).count("SyncPageBackdrop()") == 3
    # CLIENT-FOLD-4-FIX1 F10 sweep: the opening and the open page each lose their sync
    for mutation in (lambda src: _replace(src, NU, "PageBackdropRules.PageAlpha(GameStateWatcher.IsInOnlineRoom, menu)", "PageBackdropRules.PageAlpha(true, menu)"),
                     lambda src: _replace_within(src, NU, "public static void Tick()", "SyncPageBackdrop();", ""),
                     lambda src: _replace_within(src, NU, "public static void Open()", "SyncPageBackdrop();", "")):
        _check(claim, mutation, _comment_in(NU, "            float want = PageBackdropRules.PageAlpha("))


# UI pass 1 (1B, the look's OVERLAP class 1): NativeUI's seven popup boxes are opaque; UiAudit reads the rule (a text under such a box is not seen)
OPAQUE = {CU: 17, NU: 7, UA: 1, "BanUI.cs": 1, "PlayerReportUI.cs": 1, "SessionReportView.cs": 1, "CutTip.cs": 1,
          "BanAdminUI.cs": 1}   # CLIENT-FOLD-4-FIX1 F12 b: the two ban windows' one ground


def test_u1_every_window_over_the_page_has_an_opaque_box():
    def claim(src):
        got = {f: _code(t).count("PageBackdropRules.Opaque") for f, t in src.items()
               if f.endswith(".cs") and "/" not in f and "PageBackdropRules.Opaque" in _code(t)}
        assert got == OPAQUE, got

    def mutation(src):
        s = dict(src)
        i = s[CU].index("PageBackdropRules.Opaque")
        s[CU] = s[CU][:i] + "0.94f" + s[CU][i + len("PageBackdropRules.Opaque"):]
        return s
    _check(claim, mutation, _comment_in(NU, "            float want = PageBackdropRules.PageAlpha("))


# -- U3: readable server colours ---------------------------------------------

READERS = {NU: 21, CU: 1, "MailUI.cs": 2, "PostSessionReport.cs": 1, "ProfileCard.cs": 1, "SpectatorHud.cs": 1, "ReadableSurfaces.cs": 1,
           "TitleLaddersUI.cs": 2}


def test_u3_every_reader_of_a_server_colour_goes_through_the_rule():
    def claim(src):
        got = {f: len(re.findall(r"ReadableColorRules\.Hex\(", _code(t))) for f, t in src.items()
               if f.endswith(".cs") and "/" not in f and f != "ReadableColorRules.cs" and "ReadableColorRules.Hex(" in t}
        assert got == READERS, got
        for f, t in src.items():
            if "/" in f or not f.endswith(".cs"):
                continue
            # the old form: a colour as it came, or a default
            raw = re.findall(r"IsNullOrEmpty\(([\w.]*(?:title_|rank_|titleC|rankC)olor)\)\s*\?\s*\"#[0-9A-Fa-f]+\"\s*:\s*\1", _code(t))
            assert not raw, (f, raw)
        _in(_body(src[NU], "internal static string ReadableNameColor(string hex)") if "internal static string ReadableNameColor(string hex)" in src[NU]
            else src[NU], "ReadableColorRules.Hex(hex, \"#FFFFFF\")")
    _check(claim,
           lambda src: _replace(src, NU, 'string _rkCol=ReadableColorRules.Hex(s.rank_color,"#FFFFFF");', 'string _rkCol=string.IsNullOrEmpty(s.rank_color)?"#FFFFFF":s.rank_color;'),
           lambda src: _replace(src, NU, 'string _rkCol=ReadableColorRules.Hex(', 'string /* control */ _rkCol=ReadableColorRules.Hex('))


# -- U4: room for a name -----------------------------------------------------

TOPNAME = "private static void RefreshTopLeftName()"


def test_u4_the_own_name_is_cut_by_measure_up_to_the_title_and_shown_whole_on_hover():
    def claim(src):
        body = _body(src[NU], TOPNAME)
        _order(body, "float room = TopNameRoom();", "TextFitRules.CutAtEnd(", "CutTip.Note(txtTopLeftName, fits, safeNm, \"\");")
        room = _body(src[NU], "private static float TopNameRoom()")
        _in(room, "BoardTextRules.RoomBefore(", "var title = (txtPageTitle as Component)?.GetComponent<RectTransform>();",
            "float w = UIFactory.MeasureTextWidth(txtPageTitle, UIFactory.GetTmpText(txtPageTitle));")
    # CLIENT-FOLD-4-FIX1 F10 sweep: the cut by measure and the room up to the title, each taken away
    for mutation in (lambda src: _replace(src, NU, "CutTip.Note(txtTopLeftName, fits, safeNm, \"\");", ""),
                     lambda src: _replace(src, NU, "float room = TopNameRoom();", "float room = 400f;"),
                     lambda src: _replace_within(src, NU, "private static float TopNameRoom()", "var title = (txtPageTitle as Component)",
                                                 "var title = (txtTopLeftName as Component)")):
        _check(claim, mutation, _comment_in(NU, "                CutTip.Note(txtTopLeftName"))


def test_u4_the_three_boards_give_the_player_column_the_room_and_say_what_is_cut():
    def claim(src):
        code = _code(src[NU])
        for fit in ("lbFit", "ffaLbFit", "teamLbFit"):
            assert len(re.findall(r"if\s*\(FitBoard\(%s," % fit, code)) == 1, fit
            assert re.search(r"LbTitleSpan\([^;]*%s\.Name" % fit, code), fit
        assert len(re.findall(r"CutTip\.Note\(row\.txtName", code)) == 3
        assert code.count("BoardTextRules.Columns(") == 1
        _in(_body(src[NU], "public static void Tick()"), "CutTip.Tick();")
        _in(_body(src[NU], "private static void TeardownOverlaySurfaces()"), "CutTip.Hide();")
    # CLIENT-FOLD-4-FIX1 F10 sweep: one board no longer says what is cut; one board no longer fits its column
    for mutation in (lambda src: _replace(src, NU, "CutTip.Hide();", ""),
                     lambda src: _replace(src, NU, "CutTip.Note(row.txtName,nameDisplay,Nm(e.display_name),IsPodiumTitle(e.title)?PodiumTitleOnOwnBoard(e.title,\"FFA\"):e.title);", ""),
                     lambda src: _replace(src, NU, "if(FitBoard(ffaLbFit,", "if(false&&FitBoard(ffaLbFit,")):
        _check(claim, mutation, _comment_in(NU, "        private static void SyncPageBackdrop()"))


def test_u4_each_boards_fit_is_made_after_the_widths_it_starts_from():
    """A static is made in the order it is written in: a fit before its widths would stop the whole page."""
    def claim(src):
        code = _code(src[NU])
        for widths, fit in ((r"int\[\] FFA_LB_COL_W ?=", r"ffaLbFit ?= ?new BoardFit\("), (r"int\[\] TLB_COL_W ?=", r"teamLbFit ?= ?new BoardFit\("),
                            (r"[^_A-Z]LB_COL_W ?=", r"[^A-Za-z]lbFit ?= ?new BoardFit\(")):
            a, b = [m.start() for m in re.finditer(widths, code)], [m.start() for m in re.finditer(fit, code)]
            assert len(a) == 1 and len(b) == 1 and a[0] < b[0], (widths, a, b)

    def mutation(src):
        s = _replace(src, NU, "        private static readonly BoardFit teamLbFit = new BoardFit(Widths(TLB_COL_W), 1);\n", "")
        return _replace(s, NU, SYNC, "private static readonly BoardFit teamLbFit = new BoardFit(Widths(TLB_COL_W), 1);\n        " + SYNC)
    _check(claim, mutation, _comment_in(NU, "        private static readonly BoardFit teamLbFit"))


# -- U5: the audit -----------------------------------------------------------

WRITES = (r"\.SetValue\(", r"\.SetActive\(", r"SetText", r"SetColor", r"SetImage", r"\.Invoke\(", r"DevPress",
          r"\.sizeDelta\s*=", r"anchoredPosition\s*=", r"\.enabled\s*=[^=]", r"ClickHandler\.\w+\s*=[^=]")


def test_u5_the_audit_reads_and_its_levers_run_before_any_press():
    def claim(src):
        code = _code(src[UA])
        for w in WRITES:
            assert not re.search(w, code), w
        press = _body(src[PL], "private void TickTestPress()")
        _order(press, "if (want.Length == 0) return;", "if (UiAudit.TryLever(want)) return;", "MainMenuRowRules.PressesMenuRow(")
        assert sum(_code(t).count("UiAudit.TryLever(") for f, t in src.items() if "/" not in f) == 1
    # CLIENT-FOLD-4-FIX1 F10 sweep: the lever no longer runs before the press
    for mutation in (lambda src: _replace(src, UA, "        private static int CountTexts()\n        {\n", "        private static int CountTexts()\n        {\n            NativeUI.AuditPage.gameObject.SetActive(true);\n"),
                     lambda src: _replace(src, PL, "if (UiAudit.TryLever(want)) return;", "")):
        _check(claim, mutation, _comment_in(UA, "        private static int CountTexts()"))


def test_u5_a_dead_button_is_judged_by_the_handlers_own_gate():
    def claim(src):
        gate = _body(src[NU], "internal string GateAt(Vector3 mp)")
        _order(gate, "if (Eligible(mp)) return null;", "if (rt == null || onClick == null)", "if (!isActiveAndEnabled) return GateDisabled;",
               "if (!ModalAllows()) return GateBehind;", "ChatOverlayTmp.OwnsScreenPoint(mp)", "ProfileCard.SwallowsClickAt(mp)",
               "!ContainsScreenPoint(rt, mp) || !IsInsideAncestorMasks(mp)")
        assert "Invoke" not in gate and "pressed" not in gate
        _in(_code(src[UA]), "at => ch.GateAt(at)")
    # CLIENT-FOLD-4-FIX1 F10 sweep: the gate's modal question taken out of the judgement
    for mutation in (lambda src: _replace(src, NU, "            if (Eligible(mp)) return null;\n", ""),
                     lambda src: _replace_within(src, NU, "internal string GateAt(Vector3 mp)", "if (!ModalAllows()) return GateBehind;", "")):
        _check(claim, mutation, _comment_in(NU, "            if (Eligible(mp)) return null;\n"))


def test_u5_the_run_over_the_tabs_waits_for_a_bounded_time_and_gives_the_language_back():
    def claim(src):
        code = _code(src[UA])
        for w in ("IEnumerator", "yield", "StartCoroutine"):
            assert w not in code, "the audit's steps run in no iterator body (the ruling on Q1): " + w
        _order(_body(src[UA], "private static void AuditBegin(string word, bool langs)"), "auditBefore = I18n.Locale;", "AuditStep();")
        step = _body(src[UA], "private static void AuditStep()")
        _order(step, "if (auditLocales[localeAt] != I18n.Locale)", "AuditWait(2f);", "NativeUI.AuditOpen(auditStops[stopAt]);",
               "Time.realtimeSinceStartup - settleFrom >= 1.5f && Time.realtimeSinceStartup - settleStill >= 1f",
               "if (Time.realtimeSinceStartup - settleFrom < 8f)", "Run(auditWord + ", "AuditWait(0f);")
        _in(step, "| all done: ", "AuditFinish();")
        _order(_body(src[UA], "private void Update()"), "if (Time.realtimeSinceStartup < dueAt) return;", "AuditStep();")
        _order(_body(src[UA], "private static void AuditFinish()"), "running = false;",
               "if (I18n.Locale != auditBefore) NativeUI.AuditLocale(auditBefore);", "UnityEngine.Object.Destroy(go);")
        stops = _body(src["NativeUI.Audit.cs"], "internal static List<string> AuditStops()")
        _in(stops, "i < NUM_TABS", "SHOP_TAB_NAMES.Length", "SETTINGS_TABS", 'stops.Add("16");', "stops.Add(TAB_MAIL")
        audit = _code(src["NativeUI.Audit.cs"])
        assert "ModLanguage" not in audit, "the setting itself is never written"
    _check(claim,
           lambda src: _replace(src, UA, "if (I18n.Locale != auditBefore) NativeUI.AuditLocale(auditBefore);", ""),
           _comment_in(UA, "                if (I18n.Locale != auditBefore)"))

    def respawn(src):
        # the Runner's OnDestroy makes the next Runner only while an audit runs, and none at the application's quit
        # (the host's two routes): both gates stand before the one spawn
        end = _body(src[UA], "private void OnDestroy()")
        assert end.count("AuditSpawn();") == 1, "one spawn in the Runner's OnDestroy"
        _order(end, "if (runner != gameObject) return;", "if (!running) return;", "bool quitting = Plugin.Quitting;",
               "UnityEngine.Application.exitCancellationToken.IsCancellationRequested",
               "if (quitting) { running = false; return; }", "AuditSpawn();")
    spawn = "                    AuditSpawn();\n"
    top = "            private void OnDestroy()\n            {\n"
    for mutation in (lambda src: _replace(src, UA, spawn, ""),                     # the spawn dropped
                     lambda src: _replace(_replace(src, UA, spawn, ""), UA, top,  # the spawn made unconditional
                                          top + "                AuditSpawn();\n")):
        _check(respawn, mutation, _comment_in(UA, "                if (!running) return;"))


# -- U6: My Stats and Refresh --------------------------------------------------

STATS = "private static void RefreshMyStats()"


def test_u6_every_record_line_has_its_share_in_percent_and_its_numbers_by_the_rule():
    def claim(src):
        body = _body(src[NU], STATS)
        for needle in ("RecordLineRules.Share(rW,rL)", "RecordLineRules.Share(t2.series_wins,t2.series_losses)",
                       "RecordLineRules.Share(fw,fg-fw)", "RecordLineRules.Share(cW,cL)"):
            assert body.count(needle) == 1, needle
        assert not re.search(r"\(float\)[rc]W/[rc]L", body), "a wins over losses figure"
        line = body[body.index("UIFactory.SetText(txtTeam2v2Rec,I18n.TrF("):].split(";", 1)[0]
        assert "rating" not in line and "peak" not in line.lower(), line
        ovt = _code(src[NU])
        for needle in ('I18n.Tr("Solo none")', 'I18n.Tr("Duo none")', "RecordLineRules.Share(osw,osl)", "RecordLineRules.Share(odw,odl)", '"1v2 board: #{0} of {1}"'):
            assert ovt.count(needle) == 1, needle
    _check(claim,
           lambda src: _replace(src, NU, "RecordLineRules.Share(cW,cL)", 'cL>0?$"{(float)cW/cL:F1}":""'),
           lambda src: _replace(src, NU, "RecordLineRules.Share(cW,cL)", "/* control */RecordLineRules.Share(cW,cL)"))


def test_u6_the_one_refresh_button_fetches_the_open_tabs_data():
    def claim(src):
        code = _code(src[NU])
        assert code.count("RefreshOpenTabData()") == 2, "the definition and one call"
        assert re.search(r"RefreshData\(true\);RefreshOpenTabData\(\);dirty=true;", code)   # FIX2 M7: the button is a press
        assert "ARefresh" not in code
        body = _body(src[NU], "private static void RefreshOpenTabData()")
        for tab in ("1", "4", "7", "8", "9", "10", "11", "12", "TAB_HOME", "TAB_COLLECTION"):
            assert len(re.findall(r"case %s:" % tab, body)) == 1, tab
        # CLIENT-FOLD-4 (ADMIN-UI-1's pages, ruling ADD2 (a)): the admin tab's open page is read by RefreshData's one
        # call of RefreshAdminData, so RefreshOpenTabData reads nothing for tab 6 or the gone tab 14 (nothing twice)
        assert "case 6:" not in body and "case TAB_BANNED:" not in body
        data = _body(src[NU], "private static void RefreshData(bool press=false)")
        assert data.count("if(currentTab==6)RefreshAdminData(press);") == 1
        adm = src["NativeUI.Admin.cs"]
        refresh = re.sub(r"\s+", " ", _body(adm, "private static void RefreshAdminData(bool press)"))
        assert "AskAdminPage(press);" in refresh and "Fetch" not in refresh.replace("ApiClient.FetchChatMutes(sid);", ""), refresh
        ask = re.sub(r"\s+", " ", _body(adm, "private static void AskAdminPage(bool press = false)"))
        # one page: the open one (FIX2 M7: the ask counts the clamped page it reads, then switches on it)
        assert "int shown = (int)AdminMenuRules.ClampPage(adminPage, true);" in ask and "switch ((AdminMenuRules.Page)shown)" in ask
        bans = ask[ask.index("case AdminMenuRules.Page.Bans:"):]
        bans = bans[:bans.index("break;")]
        assert re.findall(r"\w+\(", bans) == ["FetchBannedUsers("], bans   # the Bans page reads its list and nothing else
    _check(claim,
           lambda src: _replace(src, NU, "RefreshData(true);RefreshOpenTabData();dirty=true;", "RefreshData(true);dirty=true;"),
           lambda src: _replace(src, NU, "RefreshData(true);RefreshOpenTabData();dirty=true;", "RefreshData(true);RefreshOpenTabData();dirty=true;/* control */"))
    control = lambda src: _replace(src, NU, "RefreshData(true);RefreshOpenTabData();dirty=true;", "RefreshData(true);RefreshOpenTabData();dirty=true;/* control */")
    # A's line taken out of RefreshData; a case 6 put back into RefreshOpenTabData; the Bans page's read taken out of
    # RefreshAdminData (its call of the open page's reads)
    _check(claim, lambda src: _replace(src, NU, "if(currentTab==6)RefreshAdminData(press);", ""), control)
    _check(claim, lambda src: _replace(src, NU, "                case 7: ApiClient.FetchTournamentCurrent(",
                                       "                case 6: if(known)ApiClient.FetchBannedUsers(id);break;\n                case 7: ApiClient.FetchTournamentCurrent("), control)
    _check(claim, lambda src: _replace_within(src, "NativeUI.Admin.cs", "private static void RefreshAdminData(bool press)", "AskAdminPage(press);", "/* gone */"), control)


# -- the integrator's own pictures (24 Nov) -------------------------------------

# -- client fold 4, G5: ONE row of the mod on the game's main menu ------------
# The row is made in one place (MainMenuInjector.DoInject: MenuRowClone.Make
# clones the QUIT row, names it ModRowName, gives it the one CompetitiveMenuButton
# and wires its click in the making call: every listener removed, then
# OnButtonClick added once), and TryInject makes none while the row it holds, or a
# row of the mod that stands, lives (CLIENT-FOLD-4-FIX1 F2 and F10 f).

INJECT = "public static void TryInject()"
DO_INJECT = "private static void DoInject()"
MENU_BUTTON = "public class CompetitiveMenuButton : MonoBehaviour"
MRC = "MenuRowClone.cs"
STRIP = "private static string Strip(GameObject clone, Func<GameObject, UnityEngine.Events.UnityAction> attach)"


def _one_menu_row(src):
    cs = [(f, _code(t)) for f, t in src.items() if f.endswith(".cs") and "/" not in f]
    # OnButtonClick twice: its definition and the one action made of it
    for needle, want in (("MainMenuRowRules.ModRowName", {PL: 1, "MainMenuRows.cs": 1}),
                         ("AddComponent<CompetitiveMenuButton>()", {PL: 1}), ("OnButtonClick", {PL: 2})):
        where = {f: t.count(needle) for f, t in cs if needle in t}
        assert where == want, (needle, where)
    gate = _body(src[PL], INJECT)
    _order(gate, "switch (MainMenuRowRules.RowAction(injectedButton != null", "case MenuRowAction.Keep:", "return;",
           "case MenuRowAction.Adopt:", "return;", "DoInject();")
    assert gate.count("DoInject();") == 1
    _order(_body(src[PL], DO_INJECT), "MainMenuRows.FindQuitRow(allButtons, null);",
           "var clone = MenuRowClone.Make(templateTransform.gameObject, container, MainMenuRowRules.ModRowName,",
           "go => go.AddComponent<CompetitiveMenuButton>().OnButtonClick, \"main menu row\");",
           "injectedButton = clone;", "injected = true;")
    strip = _body(src[MRC], STRIP)
    _order(strip, "onClick.RemoveAllListeners();", "add.Invoke(onClick, new object[] { click });")
    assert strip.count("add.Invoke(") == 1 and strip.count("onClick.RemoveAllListeners();") == 1
    start = _body(src[PL], "private void Start()", MENU_BUTTON)
    assert "AddListener" not in start and "RemoveAllListeners" not in start, "the row's click is wired in Start"


def test_g5_the_mods_menu_row_is_made_once_and_its_click_wired_once():
    for mutation in (
            lambda s: _replace(s, PL, "                case MenuRowAction.Keep:\n                    return;\n", ""),
            lambda s: _replace(s, PL, "            injectedButton = clone;\n", ""),
            lambda s: _replace(s, PL, "                go => go.AddComponent<CompetitiveMenuButton>().OnButtonClick, \"main menu row\");\n",
                               "                go => go.AddComponent<CompetitiveMenuButton>().OnButtonClick, \"main menu row\");\n"
                               "            var twin = UnityEngine.Object.Instantiate(clone, container);\n"
                               "            twin.name = MainMenuRowRules.ModRowName;\n"),
            lambda s: _replace(s, MRC, "            add.Invoke(onClick, new object[] { click });\n",
                               "            add.Invoke(onClick, new object[] { click });\n"
                               "            add.Invoke(onClick, new object[] { click });\n"),
            lambda s: _replace(s, MRC, "            onClick.RemoveAllListeners();\n", "")):
        _check(_one_menu_row, mutation, _comment_in(PL, "            injectedButton = clone;\n"))


def test_p_the_first_match_hint_stands_in_the_buttons_row_and_not_over_the_name():
    def claim(src):
        draw = _body(src[CU], "private static void DrawRankedHintCallout()")
        _in(draw, "NativeUI.RankedHintLeft(anchor)", "float top = anchor.y + (anchor.height - h) * 0.5f;")
        assert "anchor.y - h" not in draw
        _in(_body(src[NU], "internal static float RankedHintLeft(Rect anchor)"), "txtQueueInfo", "MeasureTextWidth(txtQueueInfo, t) * rt.lossyScale.x")
    # CLIENT-FOLD-4-FIX1 F10 sweep: the hint's left edge no longer measured past the row's text
    for mutation in (lambda src: _replace(src, CU, "float top = anchor.y + (anchor.height - h) * 0.5f;", "float top = anchor.y - h - 20f * k;"),
                     lambda src: _replace_within(src, NU, "internal static float RankedHintLeft(Rect anchor)", "MeasureTextWidth(txtQueueInfo, t) * rt.lossyScale.x", "0f")):
        _check(claim, mutation, _comment_in(CU, "                float top = anchor.y + (anchor.height"))


def test_p_the_compare_rows_take_the_column_and_cut_the_name_by_measure():
    def claim(src):
        code = _code(src[NU])
        assert code.count("new Vector2(COMPARE_ROW_W, 24)") == 3 and code.count("prefW: COMPARE_ROW_W") == 3
        assert "Vector2(168, 24)" not in code and "private const float COMPARE_ROW_W = 228f;" in code
        assert len(re.findall(r"= [^;]*ComparePickName\(comparePickerTexts\[i\]", code)) == 2
        assert len(re.findall(r"CutTip\.Note\(comparePickerTexts\[i\]", code)) == 2
    # CLIENT-FOLD-4-FIX1 F10 sweep: one picker row no longer says its cut name whole
    for mutation in (lambda src: _replace(src, NU, "private const float COMPARE_ROW_W = 228f;", "private const float COMPARE_ROW_W = 168f;"),
                     lambda src: _replace(src, NU, "CutTip.Note(comparePickerTexts[i], rowText, Nm(e.display_name), \"\");", "")):
        _check(claim, mutation, _comment_in(NU, "        private const float COMPARE_ROW_W"))


def test_p_the_histories_bar_has_its_word_before_a_row_is_filled():
    def claim(src):
        code = _code(src[NU])
        for x in ("r", "c"):
            assert code.count("%sCardModeTxt=UIFactory.GetButtonText(%sCardModeBtn);UIFactory.SetTextRaw(%sCardModeTxt,HistoryCardModeLabel());" % (x, x, x)) == 1, x
    # CLIENT-FOLD-4-FIX1 F10 sweep: the other history's bar loses its word too
    for mutation in (lambda src: _replace(src, NU, "UIFactory.SetTextRaw(cCardModeTxt,HistoryCardModeLabel());", ""),
                     lambda src: _replace(src, NU, "UIFactory.SetTextRaw(rCardModeTxt,HistoryCardModeLabel());", "")):
        _check(claim, mutation, _comment_in(NU, "        private static string HistoryCardModeLabel()"))


def test_p_a_joined_line_of_the_release_notes_leaves_one_blank():
    def claim(src):
        body = _body(src[NU], "internal static string UnwrapHardBreaks(string body)")
        _order(body, "sb.Append(joined ? cur.Trim() : cur.TrimEnd());", 'sb.Append(joinable ? " " : "\\n");', "joined = joinable;")
    # CLIENT-FOLD-4-FIX1 F10 sweep: a joined line that leaves two blanks
    for mutation in (lambda src: _replace(src, NU, "joined = joinable;", ""),
                     lambda src: _replace(src, NU, 'sb.Append(joinable ? " " : "\\n");', 'sb.Append(joinable ? "  " : "\\n");')):
        _check(claim, mutation, _comment_in(NU, "                joined = joinable;"))


def test_p_the_home_chat_box_is_as_high_as_whole_lines():
    def claim(src):
        body = _body(src[NU], "private static System.Collections.IEnumerator ScrollChatToBottomNextFrame()")
        _order(body, "BoardTextRules.WholeLines(240f, UIFactory.LineTopsFromTheEnd(txtChatLog))", "UIFactory.SetPrefH(chatScrollRect.gameObject, box);",
               "UIFactory.SetMinH(chatScrollRect.gameObject, box);", "p?.SetValue(chatScrollRect, 0f);")
    # CLIENT-FOLD-4-FIX1 F10 sweep: the box's height no longer whole lines
    for mutation in (lambda src: _replace(src, NU, "UIFactory.SetMinH(chatScrollRect.gameObject, box);", ""),
                     lambda src: _replace(src, NU, "BoardTextRules.WholeLines(240f, UIFactory.LineTopsFromTheEnd(txtChatLog))", "240f")):
        _check(claim, mutation, _comment_in(NU, "                UIFactory.SetMinH(chatScrollRect"))


# -- turn 1B: the integrator's look (24 Nov), class by class -------------------

def _luminance(r, g, b):
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in (r, g, b)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


HEADER_HOLDS = (
    'UIFactory.HoldLongest((txtRankedStatus as Component)?.gameObject,txtRankedStatus,0f,"RANKED: ON","RANKED: OFF");',
    'UIFactory.HoldLongest(qSearchBtn,UIFactory.GetButtonText(qSearchBtn),8f,"Search Ranked");',
    'UIFactory.HoldLongest(qCancelBtn,UIFactory.GetButtonText(qCancelBtn),8f,"Cancel");',
    'UIFactory.HoldLongest(rankOnBtn,UIFactory.GetButtonText(rankOnBtn),8f,"Enable");',
    'UIFactory.HoldLongest(rankOffBtn,UIFactory.GetButtonText(rankOffBtn),8f,"Disable");',
)
RANKED_ROW = "private static void BuildRankedRow(Transform parent)"


def test_1b_cut_a_box_holds_its_longest_text_of_the_five_languages_the_header_first():
    def claim(src):
        forms = _body(src["I18n.cs"], "internal static List<string> AllForms(string english)")
        _order(forms, "forms.Add(english);", "string key = NormalizeLf(english);", "foreach (var cat in _catalogues.Values)",
               "if (cat.TryGetValue(key, out t) && !string.IsNullOrEmpty(t)) forms.Add(t);", "return forms;")
        hold = _body(src[NU], "public static float HoldLongest(GameObject box,object label,float pad,params string[] english)")
        _order(hold, "foreach(var e in english)foreach(var f in I18n.AllForms(e))w=Mathf.Max(w,MeasureTextWidth(label,bold?_BoldWrap(f):f));",
               "w=Mathf.Ceil(w)+2f+pad;", "var les=box.GetComponents(tLE);",
               "if(les.Length>0&&w>built)foreach(var le in les){pLEPrefW.SetValue(le,w);pLEMinW?.SetValue(le,w);}")
        row = _body(src[NU], RANKED_ROW)
        for h in HEADER_HOLDS:
            _order(row, 'rankOffBtn=UIFactory.CreateButton("RankOff",', h)
        for name, text in (("Search", "Search Ranked"), ("Cancel", "Cancel"), ("RankOn", "Enable"), ("RankOff", "Disable")):
            _in(row, 'CreateButton("%s",row.transform,"%s",' % (name, text))
        calls = re.findall(r"SetText\(txtRankedStatus,([^;]*)\);", _code(src[NU]))
        assert calls, "the status's texts"
        for call in calls:
            for lit in re.findall(r'"[^"]*"', call):
                assert lit in HEADER_HOLDS[0], "the status is given a text it does not hold: " + lit
    for mutation in (lambda src: _replace(src, "I18n.cs", "                if (cat.TryGetValue(key, out t) && !string.IsNullOrEmpty(t)) forms.Add(t);\n", ""),
                     lambda src: _replace(src, NU, HEADER_HOLDS[4], "")):
        _check(claim, mutation, _comment_in(NU, '            txtQueueInfo=UIFactory.CreateText("QI",'))


def test_1b_the_audit_holds_its_page_for_its_run_and_names_a_stop_it_could_not_open():
    def claim(src):
        tick = _body(src["OverlayIdleClose.cs"], "internal static void Tick()")
        _order(tick, "if (selfTest) { lastPresenceRt = now; return; }", "if (UiAudit.Running) { lastPresenceRt = now; return; }",
               "float idle = now - lastPresenceRt;", 'CloseIdle("broadcast-room", idle);', 'CloseIdle("broadcast-menu", idle);')
        _in(_code(src[UA]), "internal static bool Running => running;")
        _order(_body(src[UA], "private static void AuditBegin(string word, bool langs)"), "running = true;", "unopened = 0;", "AuditStep();")
        _order(_body(src[UA], "private static void Run(string word)"), "if (surfaces.Count == 0) { unopened++;",
               '" | UNOPENED | no surface is open, the stop is not read"); return; }', "foreach (var s in surfaces)")
        _in(_body(src[UA], "private static void AuditStep()"), '" | all done: " + stopsRun + " stops, " + unopened + " not opened"')
    for mutation in (lambda src: _replace(src, "OverlayIdleClose.cs", "            if (UiAudit.Running) { lastPresenceRt = now; return; }\n", ""),
                     lambda src: _replace(src, UA, "if (surfaces.Count == 0) { unopened++; ", "if (surfaces.Count == 0) { ")):
        _check(claim, mutation, _comment_in("OverlayIdleClose.cs", "            float idle = now - lastPresenceRt;\n"))


def test_1b_faint_is_judged_on_the_colours_of_letters_and_a_mark_is_counted_apart():
    def claim(src):
        one = _body(src[UA], "private static void One(string word, Surface s)")
        _order(one, "var words = UiAuditRules.Colours(rich, true);", "foreach (string hex in UiAuditRules.Colours(rich))",
               "if (words.Contains(hex)) { if (con < worst) { worst = con; worstOf = name; } }",
               "else if (con < worstMark) { worstMark = con; markOf = name; }",
               "if (worst < UiAuditRules.Faint)", "faint++;", "else if (worstMark < UiAuditRules.Faint)", "mark++;",
               'say("MARK", t.path, plain,', '" FAINT " + faint + " MARK " + mark')
        cols = _body(src["UiAuditRules.cs"], "internal static List<string> Colours(string rich, bool wordsOnly = false)")
        _order(cols, "if (char.IsWhiteSpace(s[i])) continue;", "if (wordsOnly && !char.IsLetterOrDigit(s[i])) continue;",
               "if (!found.Contains(now)) found.Add(now);")
    for mutation in (lambda src: _replace(src, UA, "if (words.Contains(hex)) { if (con < worst)", "if (true) { if (con < worst)"),
                     lambda src: _replace(src, "UiAuditRules.cs", "                if (wordsOnly && !char.IsLetterOrDigit(s[i])) continue;\n", "")):
        _check(claim, mutation, _comment_in(UA, "                var words = UiAuditRules.Colours(rich, true);\n"))


def test_1b_faint_the_search_pulse_keeps_its_white_label_readable_at_every_hue():
    def claim(src):
        _in(_body(src[NU], RANKED_ROW), 'qSearchBtn=UIFactory.CreateButton("Search",row.transform,"Search Ranked",15f,C_WHITE,C_BTN,')
        found = re.findall(r"Color\.HSVToRGB\(hue, ([0-9.]+)f, ([0-9.]+)f\)", _body(src[NU], "private static void TickRankedHint()"))
        assert len(found) == 1, found
        s, v = (float(x) for x in found[0])
        worst = min(1.05 / (_luminance(*colorsys.hsv_to_rgb(i / 720.0, s, v)) + 0.05) for i in range(720))
        assert worst >= 4.5, "white on the pulse at its worst hue: %.2f to 1" % worst
    _check(claim,
           lambda src: _replace(src, NU, "Color.HSVToRGB(hue, 0.65f, 0.46f)", "Color.HSVToRGB(hue, 0.65f, 0.80f)"),
           _comment_in(NU, "                float hue = (Time.unscaledTime * 0.35f) % 1f;\n"))


def _ratio(fg, bg):
    def rgb(h):
        h = h.lstrip("#")
        h = "".join(c * 2 for c in h) if len(h) == 3 else h
        return [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    a, b = _luminance(*rgb(fg)), _luminance(*rgb(bg))
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


# (the code that shows the colour, the colour, the background the audit read under it)
FAINT_FIXED = (
    ("UIFactory.SetColor(row.txtIcon,got?C_GOLD:new Color(0.51f,0.51f,0.6f));", "#828299", "#191B23"),
    ('line.Replace("<color=#556270>", "<color=#7A8DA0>").Replace("<color=#667788>", "<color=#7E93A8>");', "#7A8DA0", "#1F222B"),
    ('line.Replace("<color=#556270>", "<color=#7A8DA0>").Replace("<color=#667788>", "<color=#7E93A8>");', "#7E93A8", "#1F222B"),
    ('string addedTag=!string.IsNullOrEmpty(addedDisp)?$"  <color=#888>{addedDisp}</color>":"";', "#888", "#181B22"),
    ('.Replace("<color=#664444>","<color=#AF7676>")', "#AF7676", "#181B22"),
    ('txt += $"    <color=#AF7676>-> {bettorTag} bet', "#AF7676", "#181B22"),
    ("if (teamLBSortBtns[hi] != null) UIFactory.SetColor(teamLBHeaderTexts[hi], active ? C_WHITE : C_LABEL);", "#FFFFFF", "#496286"),
)
FAINT_RULED = (
    "string cards=FfaCardsReadable(BuildFfaCardsText(player,out string cardsHover));",
    "string wrapped = ReadableColorRules.Spans(NametagStyler.WrapForSku(previewName, it.sku), rowModel);",
    'ReadableColorRules.Spans(I18n.Tr("<color=#666><i>Hide yourself here:',
    'string _tc=ReadableColorRules.Hex(e.title_color,"#FFFFFF",RowBack(LbRowTint(e.rank,e.steam_id==selectedSteamId)));',
    'string _rc=ReadableColorRules.Hex(e.rank_color,"#FFFFFF",RowBack(LbRowTint(e.rank,e.steam_id==selectedSteamId)));',
    "UIFactory.SetImageColor(row.hlWrap,LbRowTint(e.rank,sel));",
    "private static string RowBack(Color tint) => ReadableColorRules.TintedBackground(tint.r, tint.g, tint.b, tint.a);",
    "private static Color LbRowTint(int rank, bool selected) => selected ? new Color(0.2f, 0.25f, 0.4f, 0.4f) : PodiumRowTint(rank);",
)


def test_1b_faint_each_group_reads_on_the_background_it_is_shown_on():
    def claim(src):
        code = _code(src[NU])
        for shown, fg, bg in FAINT_FIXED:
            assert shown in code, "missing: " + shown
            assert _ratio(fg, bg) >= 4.5, "%s on %s reads %.2f to 1" % (fg, bg, _ratio(fg, bg))
        for line in FAINT_RULED:
            assert line in code, "missing: " + line
        assert code.count('ReadableColorRules.Hex(e.title_color,"#FFD94D",RowBack(PodiumRowTint(e.rank)));') == 2, "the 2v2 and FFA titles"
        assert "bool sel=e.steam_id==selectedSteamId;" in code, "the row's selection is the one the tint is judged by"
    for mutation in (lambda src: _replace(src, NU, FAINT_RULED[0], "string cards=BuildFfaCardsText(player,out string cardsHover);"),
                     lambda src: _replace(src, NU, FAINT_RULED[4], 'string _rc=ReadableColorRules.Hex(e.rank_color,"#FFFFFF");'),
                     lambda src: _replace(src, NU, FAINT_FIXED[-1][0], ""),
                     lambda src: _replace(src, NU, FAINT_FIXED[0][0], "UIFactory.SetColor(row.txtIcon,got?C_GOLD:new Color(0.3f,0.3f,0.35f));")):
        _check(claim, mutation, _comment_in(NU, "        private static string RowBack(Color tint)"))


# -- 1B: the look's CUT after the header, stem by stem (the hold, how many times) -----------------------------------

HOLD_SIG = "public static float HoldLongest(GameObject box,object label,float pad,params string[] english)"
KEY_WITH_PAD = r'string key=look+"|"+string.Join("\u0001",english)+"|"+Mathf.Round(pad*100f)+(bold?"|b":"");'
CUT_HOLDS = (
    ('UIFactory.HoldLongest(row.watchBtn,UIFactory.GetButtonText(row.watchBtn),8f,"WATCH")', 1),
    ('UIFactory.HoldLongest((row.txtHit as Component)?.gameObject,row.txtHit,Mathf.Max(0f,UIFactory.MeasureTextWidth(row.txtHit,"100")'
     '-UIFactory.MeasureTextWidth(row.txtHit,"{0}")),"<color=#FF9988>Hit</color> {0}%")', 1),
    ('UIFactory.HoldLongest(row.joinBtn,UIFactory.GetButtonText(row.joinBtn),8f,"Join")', 2),
    ('UIFactory.HoldLongest(ovtSideBtn,UIFactory.GetButtonText(ovtSideBtn),8f,"Side: Any","Side: Solo","Side: Duo")', 1),
    ('UIFactory.HoldLongest(ovtExtraBtn,UIFactory.GetButtonText(ovtExtraBtn),8f,"Solo extra pick (host): OFF","Solo extra pick (host): ON")', 1),
    ('UIFactory.HoldLongest(linkCodeBtn,UIFactory.GetButtonText(linkCodeBtn),8f,"Get Link Code")', 1),
    ('UIFactory.HoldLongest(hsClr,UIFactory.GetButtonText(hsClr),8f,"Clear")', 1),
    ('UIFactory.HoldLongest(lbsClr,UIFactory.GetButtonText(lbsClr),8f,"Clear")', 1),
    ('UIFactory.HoldLongest(isClr, UIFactory.GetButtonText(isClr), 8f, "Clear")', 1),
    ('UIFactory.HoldLongest(rPrev,UIFactory.GetButtonText(rPrev),8f,"< Prev")', 1),
    ('UIFactory.HoldLongest(rNext,UIFactory.GetButtonText(rNext),8f,"Next >")', 1),
    ('UIFactory.HoldLongest(cPrev,UIFactory.GetButtonText(cPrev),8f,"< Prev")', 1),
    ('UIFactory.HoldLongest(cNext,UIFactory.GetButtonText(cNext),8f,"Next >")', 1),
    ('UIFactory.HoldLongest(seriesPrev,UIFactory.GetButtonText(seriesPrev),8f,"< Prev")', 1),
    ('UIFactory.HoldLongest(seriesNext,UIFactory.GetButtonText(seriesNext),8f,"Next >")', 1),
    ('float expW=Mathf.Max(180f,UIFactory.HoldLongest(expBtnInline,UIFactory.GetButtonText(expBtnInline),8f,"Export Tier List"));', 1),
    ('float dirW=Mathf.Max(180f,UIFactory.HoldLongest(openFolderBtn,UIFactory.GetButtonText(openFolderBtn),8f,"Open Tier List Folder"));', 1),
    ('CS_COL_W[hi]=Mathf.Max(CS_COL_W[hi],UIFactory.HoldLongest(hBtn,UIFactory.GetButtonText(hBtn),8f+Mathf.Max(UIFactory.MeasureTextWidth('
     'UIFactory.GetButtonText(hBtn)," v"),UIFactory.MeasureTextWidth(UIFactory.GetButtonText(hBtn)," ^")),hE[hi]));', 1),
    ('UIFactory.HoldLongest((achSortL as Component)?.gameObject,achSortL,0f,"Sort:")', 1),
    ('UIFactory.HoldLongest(achSortDateBtn,UIFactory.GetButtonText(achSortDateBtn),8f,"Date Earned")', 1),
    ('UIFactory.HoldLongest((achClickHint as Component)?.gameObject,achClickHint,0f,'
     '"<color=#667>click an achievement to see who earned it</color>")', 1),
    ('UIFactory.HoldLongest(artUpDir, UIFactory.GetButtonText(artUpDir), 8f, "Open Upload Folder")', 1),
    ('UIFactory.HoldLongest(liveWatch, UIFactory.GetButtonText(liveWatch), 8f, "WATCH")', 1),
    ('UIFactory.HoldLongest(btn, UIFactory.GetButtonText(btn), 8f, "WATCH")', 1),
    ('UIFactory.HoldLongest(r.watchBtn, UIFactory.GetButtonText(r.watchBtn), 8f, "WATCH")', 1),
    ('UIFactory.HoldLongest(tb, shopTabTexts[i], 8f, SHOP_TAB_EN[i])', 1),
    ('UIFactory.HoldLongest(row.previewBtn, row.previewBtnTxt, 8f, "Preview", "Stop")', 1),
    # shop fix 7 (F3): the card's other three buttons hold their longest labels too
    ('UIFactory.HoldLongest(row.buyBtn, row.buyBtnTxt, 8f, "Buy", "Sold out")', 1),
    ('UIFactory.HoldLongest(row.artistBtn, UIFactory.GetButtonText(row.artistBtn), 8f, "Artist")', 1),
    ('UIFactory.HoldLongest(row.setActiveBtn, UIFactory.GetButtonText(row.setActiveBtn), 8f, '
     '"Set Active", "Unequip", "Equip", "Remove", "Show Gold", "Hide Gold")', 1),
    ('UIFactory.HoldLongest(t.playBtn, UIFactory.GetButtonText(t.playBtn), 8f, "Play")', 1),
    ('UIFactory.HoldLongest((tdl as Component)?.gameObject, tdl, 0f, "Clock:")', 1),
    ('bw = Mathf.Max(bw, UIFactory.HoldLongest(tb, UIFactory.GetButtonText(tb), 8f, AXIS_EN[bi]));', 1),
    # turn 2, step 3: the Leaderboard graph's axis row holds its labels as the compare graph's row does
    ('own[bi] = Mathf.Max(56f, UIFactory.HoldLongest(tb, UIFactory.GetButtonText(tb), 8f, AXIS_EN[bi]));', 1),
)
FILTER_SPAN = ("float pf=Mathf.Floor((held-2f*2f)/3f);",
               "foreach(var le in cardFilterBtns[fi].GetComponents(UIFactory.tLE)){try{pw?.SetValue(le,pf);mw?.SetValue(le,pf);}catch{}}")


def test_1b_cut_every_stem_after_the_header_holds_its_longest_form():
    def claim(src):
        code = _code(src[NU])
        for call, times in CUT_HOLDS:
            assert code.count(call) == times, "%d, not %d: %s" % (code.count(call), times, call)
        assert code.count("UIFactory.HoldLongest(") == len(HEADER_HOLDS) + sum(t for _, t in CUT_HOLDS), "a hold not named here"
        _in(_body(src[NU], HOLD_SIG), KEY_WITH_PAD)
        en = re.search(r"SHOP_TAB_EN = \{([^}]*)\};", code)
        names = re.search(r"SHOP_TAB_NAMES => new\[\] \{([^}]*)\};", code)
        assert en and names, "the shop tab arrays"
        assert re.findall(r'"([^"]*)"', en.group(1)) == re.findall(r'I18n\.Tr\("([^"]*)"\)', names.group(1)), "SHOP_TAB_EN is not SHOP_TAB_NAMES' sources"
        hl = re.search(r'string\[\]hL=\{(I18n\.Tr\("Tier"\)[^}]*)\};', code)
        he = re.search(r"string\[\]hE=\{([^}]*)\};", code)
        assert hl and he, "the Card Stats header arrays"
        assert re.findall(r'"([^"]*)"', he.group(1)) == re.findall(r'I18n\.Tr\("([^"]*)"\)', hl.group(1)), "hE is not hL's sources"
        for btn, call in (("ovtSideBtn", CUT_HOLDS[3][0]), ("ovtExtraBtn", CUT_HOLDS[4][0])):
            painted = re.findall(r"SetText\(UIFactory\.GetButtonText\(%s\),([^;]*)\);" % btn, code)
            assert painted, "the texts of " + btn
            for lit in re.findall(r'"[^"]*"', " ".join(painted)):
                assert lit in call, btn + " is given a text it does not hold: " + lit
        _order(code, "cardSortTexts[hi]=UIFactory.GetButtonText(hBtn);}", *FILTER_SPAN)
    for mutation in (lambda src: _replace(src, NU, '            UIFactory.HoldLongest(r.watchBtn, UIFactory.GetButtonText(r.watchBtn), 8f, "WATCH");\n', ""),
                     lambda src: _replace(src, NU, '"Body/Team Color", "Cursor"', '"Cursor", "Body/Team Color"'),
                     lambda src: _replace(src, NU, '+"|"+Mathf.Round(pad*100f)+(bold?"|b":"");', '+(bold?"|b":"");'),
                     lambda src: _replace(src, NU, FILTER_SPAN[0], "float pf=perFilterW;")):
        _check(claim, mutation, _comment_in(NU, "        private static bool SeriesFits(string line){"))


CUT_FOLLOWS = (
    "UIFactory.AddHLG(r.root,spacing:8,padL:2,padR:2,forceExpandH:true);UIFactory.AddLE(r.root,minH:80,flexH:0);",
    "UIFactory.SetWordWrap(r.txt,true);UIFactory.SetPrefH((r.txt as Component)?.gameObject,-1f);",
    "UIFactory.SetWordWrap(artHint, true); UIFactory.SetPrefH((artHint as Component)?.gameObject, -1f);",
    "UIFactory.AddLE(sRow, minH: 30, flexH: 0);",
    "{ var tdgGO = (txtTDiscordGate as Component)?.gameObject; UIFactory.SetFlexW(tdgGO, 1f); UIFactory.SetWordWrap(txtTDiscordGate, true);"
    " UIFactory.SetPrefH(tdgGO, -1f); }",
    "UIFactory.SetPrefH((txtTVoteHdr as Component)?.gameObject, -1f);",
    "UIFactory.AddLE(submitRow, minH: 28, flexH: 0);",
    "UIFactory.SetWordWrap(txtTForceCount, true);",
    'CreateText("LBDScrollHint",right.transform,"<color=#777><i>hover the panel and scroll for more</i></color>",11f,C_DIM,'
    "UIFactory.AlignMidCenter,sizeDelta:new Vector2(340,20));",
    "private static readonly int[] TLB_COL_W = new int[] { 36, 186, 84, 80, 60, 92, 76, 88 };",
    "UIFactory.SetFlexW((txtChatHeader as Component)?.gameObject,1f);",
)
CUT_BY_MEASURE = (
    "if(budget<=12||SeriesFits(line))break;",
    r"if(nb<=8||SeriesFits(line.Substring(betAt).TrimEnd('\n')))break;",
    "if(nc<6||SeriesFits(txt))break;wNameT=Nm(wName,nc);lNameT=Nm(lName,nc);",
    'mutedLine = UIFactory.FitToWidth(txtChatHeader, mutedLine, Mathf.Max(1f, chRt.rect.width - UIFactory.MeasureTextWidth(txtChatHeader, head + "  ") - 4f));',
)


def test_1b_cut_a_text_without_room_to_grow_wraps_with_its_height_or_gives_way_by_measure():
    def claim(src):
        code = _code(src[NU])
        for line in CUT_FOLLOWS + CUT_BY_MEASURE:
            assert line in code, "missing: " + line
        fits = _body(src[NU], "private static bool SeriesFits(string line)")
        _order(fits, "var rt=recentSeriesRowsParent as RectTransform;float room=rt!=null?rt.rect.width-2f:0f;if(room<=0f)return true;",
               "float w=UIFactory.MeasureTextWidth(txtRecentSeries,line);return w<=0f||w<=room;")
    for mutation in (lambda src: _replace(src, NU, "UIFactory.SetWordWrap(txtTDiscordGate, true);", ""),
                     lambda src: _replace(src, NU, "if(nc<6||SeriesFits(txt))break;", "break;")):
        _check(claim, mutation, _comment_in(NU, "            UIFactory.SetWordWrap(txtTForceCount, true);\n"))


# -- 1B: the look's OVERLAP and OUTSIDE ---------------------------------------------------------------------------

POPUP_BOXES = (
    'var card = UIFactory.CreatePanel("Card", cardPreviewGO.transform, new Color(0.10f, 0.12f, 0.16f, PageBackdropRules.Opaque));',
    'var box = UIFactory.CreatePanel("Box", langPromptGO.transform, new Color(0.10f, 0.12f, 0.16f, PageBackdropRules.Opaque));',
    'utilBoxGO = UIFactory.CreatePanel("Box", utilPopupGO.transform, new Color(0.10f, 0.12f, 0.16f, PageBackdropRules.Opaque));',
    'var box = UIFactory.CreatePanel("Box", tournBetsPopupGO.transform, new Color(0.10f, 0.12f, 0.16f, PageBackdropRules.Opaque));',
    'var box = UIFactory.CreatePanel("Box", recentTournPopupGO.transform, new Color(0.10f, 0.12f, 0.16f, PageBackdropRules.Opaque));',
    'var box = UIFactory.CreatePanel("Box", infoPopupGO.transform, new Color(0.10f, 0.12f, 0.16f, PageBackdropRules.Opaque));',
    'var box = UIFactory.CreatePanel("Box", pickerGO.transform, new Color(0.10f, 0.12f, 0.16f, PageBackdropRules.Opaque));',
)
UNDER_A_BOX = "if (lids.Count > 0 && !tmp.transform.IsChildOf(topRoot)) foreach (var lid in lids) t.seen = UiAuditRules.Uncovered(t.seen, lid);"


def test_1b_overlap_a_popups_box_is_opaque_and_the_audit_does_not_read_the_page_under_it():
    def claim(src):
        code = _code(src[NU])
        for box in POPUP_BOXES:
            assert box in code, "missing: " + box
        assert "UIFactory.AddLE(stats,prefH:25,minH:25,flexH:0);" in code, "the FFA Stats row is as high as its 25 px cells"
        one = _body(src[UA], "private static void One(string word, Surface s)")
        _order(one, "var topRoot = InputSurface.TopRoot;",
               "var lids = topRoot != null && topRoot != s.root ? OpaqueBoxes(topRoot) : new List<UiAuditRules.Box>();",
               "Window(rt, s.root, cam, screen, t.drawn, out t.seen, out float by, out var window);", UNDER_A_BOX,
               "if (!t.seen.Empty) texts.Add(t);")
        _in(_body(src[UA], "private static List<UiAuditRules.Box> OpaqueBoxes(Transform root)"),
            'Prop(img, "color", Color.clear).a < PageBackdropRules.Opaque) continue;', "lids.Add(BoxOf(rt, rt.rect, cam));")
    for mutation in (lambda src: _replace(src, NU, POPUP_BOXES[2], POPUP_BOXES[2].replace("PageBackdropRules.Opaque", "0.97f")),
                     lambda src: _replace(src, UA, "foreach (var lid in lids) t.seen = UiAuditRules.Uncovered(t.seen, lid);", "{ }"),
                     lambda src: _replace(src, NU, "UIFactory.AddLE(stats,prefH:25,minH:25,flexH:0);", "UIFactory.AddLE(stats,prefH:19,minH:19,flexH:0);")):
        _check(claim, mutation, _comment_in(UA, "            var topRoot = InputSurface.TopRoot;\n"))


AXIS_EN = 'private static readonly string[] AXIS_EN = { "Updates", "Calendar", "Since first" };'
AXIS_HOLD = "bw = Mathf.Max(bw, UIFactory.HoldLongest(tb, UIFactory.GetButtonText(tb), 8f, AXIS_EN[bi]));"


def test_1b_overlap_the_graph_axis_buttons_take_the_width_of_their_longest_label():
    def claim(src):
        code = _code(src[NU])
        assert AXIS_EN in code, "missing: " + AXIS_EN
        modes = re.search(r"Modes = \{ ([^}]*) \};", _code(src["RatingGraphAxis.cs"])).group(1).replace(" ", "").split(",")
        label = _body(src["RatingGraphAxis.cs"], "public static string Label(string mode)")
        said = dict(re.findall(r'case (\w+): return I18n\.Tr\("([^"]*)"\);', label))
        said["default"] = re.search(r'default: return I18n\.Tr\("([^"]*)"\);', label).group(1)
        want = [said.get(m, said["default"]) for m in modes]
        assert re.findall(r'"([^"]*)"', AXIS_EN) == want, "AXIS_EN is not Label's sources in Modes' order: %s" % want
        _order(_body(src[NU], "private static void DrawCompareAxisControls(string axisMode, float W, float padL, float padR)"),
               AXIS_HOLD, "for (int bi = 0; bi < axisBtns.Length; bi++)", "trt.sizeDelta = new Vector2(bw, bh);")
    for mutation in (lambda src: _replace(src, NU, '{ "Updates", "Calendar", "Since first" }', '{ "Calendar", "Updates", "Since first" }'),
                     lambda src: _replace(src, NU, "                " + AXIS_HOLD + "\n", "")):
        _check(claim, mutation, _comment_in(NU, "            const float bh = 18f, gap = 4f;\n"))


# UI pass 1, turn 2 (step 3, the integrator's layout ruling): the Leaderboard graph's axis row (GAx). The caption keeps
# the band directly under the plot at the panel's width less its pads; the three buttons stand in a band of their own
# under it, right-aligned to the right pad, at one common width (the longest label of the five languages, by
# HoldLongest), each at its own longest when three at that width do not fit. The panel's height and the graph's are
# ONE value (LbGraphHeight), larger by the band only where the rating graph shows its axis row; the plot keeps its 72.
GRAPH = "private static void BuildFormGraph(List<float> ratingHistory, List<float> ratingTimes, List<string> form)"
GAX_HOLD = "own[bi] = Mathf.Max(56f, UIFactory.HoldLongest(tb, UIFactory.GetButtonText(tb), 8f, AXIS_EN[bi]));"
LB_HEIGHT = "private static float LbGraphHeight(bool axisRow) { return LB_GRAPH_H + (axisRow ? LB_GRAPH_AXIS_BAND : 0f); }"
LB_BUILD = "UIFactory.AddLE(lbGraphPanel,prefH:LbGraphHeight(false),minH:LbGraphHeight(false),flexH:0);"
GAX_CAP = "crt.anchoredPosition=new Vector2(padL,LB_GRAPH_AXIS_BAND+(LB_GRAPH_CAPTION_BAND-16f)/2f);crt.sizeDelta=new Vector2(room,16);"


def _gax(src):
    code = _code(src[NU])
    _in(code, LB_HEIGHT)
    assert code.count(LB_BUILD) == 1, "the panel's built height is not the one value"
    assert len(re.findall(r"AddLE\(lbGraphPanel,", code)) == 1 and "LbGraphHeight(" in code
    consts = dict((k, float(v)) for k, v in re.findall(r"(LB_GRAPH_\w+) = (\d+)f", code))
    assert consts.get("LB_GRAPH_H") == 110.0, consts
    body = _body(src[NU], GRAPH)
    _order(body, "float graphH = LbGraphHeight(useElo);", "UIFactory.SetPrefH(lbGraphPanel, graphH);",
           "UIFactory.SetMinH(lbGraphPanel, graphH);",
           "float padL = 6f, padR = 44f, padT = 18f, padB = useElo ? LB_GRAPH_CAPTION_BAND + LB_GRAPH_AXIS_BAND : 6f;",
           "float plotH = graphH - padT - padB;")
    # the plot keeps its height: the band is added to the graph and to its bottom pad alike
    plot_elo = consts["LB_GRAPH_H"] + consts["LB_GRAPH_AXIS_BAND"] - 18 - (consts["LB_GRAPH_CAPTION_BAND"] + consts["LB_GRAPH_AXIS_BAND"])
    assert plot_elo == 72.0 and consts["LB_GRAPH_H"] - 18 - 6 == 86.0, plot_elo
    a = body.index("if (useElo)\n") if "if (useElo)\n" in body else body.index("if (useElo)")
    row = body[a:]
    _order(row, "float room = panelW - padL - padR;", GAX_HOLD, "common = Mathf.Max(common, own[bi]);",
           "bool same = axisBtns.Length * common + (axisBtns.Length - 1) * LB_GRAPH_AXIS_GAP <= room;",
           "float bw = same ? common : own[bi];",
           "trt.anchoredPosition = new Vector2(-padR - right, (LB_GRAPH_AXIS_BAND - abh) / 2f);",
           "trt.sizeDelta = new Vector2(bw, abh);", "right += bw + LB_GRAPH_AXIS_GAP;",
           "sizeDelta: new Vector2(room, 16));", GAX_CAP)
    assert row.count("UIFactory.CreateButton($\"GAx{bi}\"") == 1


def test_t2_the_graph_axis_row_holds_its_longest_labels_under_the_caption_and_the_panel_grows_by_its_band():
    for mutation in (lambda src: _replace(src, NU, GAX_HOLD, "own[bi] = 56f;"),
                     lambda src: _replace(src, NU, "float bw = same ? common : own[bi];", "float bw = own[bi];"),
                     lambda src: _replace(src, NU, LB_BUILD, "UIFactory.AddLE(lbGraphPanel,prefH:110,minH:110,flexH:0);"),
                     lambda src: _replace(src, NU, "float graphH = LbGraphHeight(useElo);", "float graphH = LbGraphHeight(false);"),
                     lambda src: _replace(src, NU, "padB = useElo ? LB_GRAPH_CAPTION_BAND + LB_GRAPH_AXIS_BAND : 6f;",
                                          "padB = useElo ? LB_GRAPH_CAPTION_BAND : 6f;"),
                     lambda src: _replace(src, NU, "sizeDelta: new Vector2(room, 16));", "sizeDelta: new Vector2(230, 16));"),
                     lambda src: _replace(src, NU, "new Vector2(-padR - right,", "new Vector2(-padR - 2f - right,")):
        _check(_gax, mutation, _comment_in(NU, "                float room = panelW - padL - padR;\n"))


# UI pass 1 (1B, Q7 ruled (a)): the 2v2 board sorts one way only; its sorted header draws no mark and is told apart by
# its fill and its label's colour
TEAM_SORT_FROM = "bool active = teamLBSortKeys[hi] != null && teamLBSortKeys[hi] == sortKey;"
TEAM_SORT_FETCH = 'public static void FetchTeamLeaderboard(int limit = 200, string sortBy = "rating")'
TEAM_SORT_RAW = "                    UIFactory.SetTextRaw(teamLBHeaderTexts[hi], label);\n"


def _rgba(expr, code):
    """A colour of NativeUI's: Color.white, new Color(r, g, b[, a]), or a C_ name defined as one of them."""
    expr = expr.strip()
    named = re.search(r"\b%s\s*=\s*(Color\.white|new Color\([^)]*\))" % re.escape(expr), code) if expr.startswith("C_") else None
    if named:
        expr = named.group(1)
    if expr == "Color.white":
        return (1.0, 1.0, 1.0, 1.0)
    m = re.fullmatch(r"new Color\(([^)]*)\)", expr)
    assert m, "not a colour: " + expr
    v = [float(x.strip().rstrip("f")) for x in m.group(1).split(",")]
    return tuple(v + [1.0] * (4 - len(v)))


def test_1b_q7_the_2v2_boards_sorted_header_is_told_apart_without_the_mark():
    def claim(src):
        code = _code(src[NU])
        body = _body(src[NU], "private static void RefreshTeamTab()")
        i = body.index(TEAM_SORT_FROM)
        block = body[i:body.index("_podiumTeamRows.Clear();", i)]
        assert "label +=" not in block and '" v"' not in block and '" ^"' not in block, "the sorted header draws a mark"
        _in(block, TEAM_SORT_RAW.strip())
        fill = re.search(r"UIFactory\.SetImageColor\(teamLBSortBtns\[hi\],\s*active \? (new Color\([^)]*\)) : (new Color\([^)]*\))\);", block)
        assert fill and _rgba(fill.group(1), code) != _rgba(fill.group(2), code), "the sorted header's fill is not its own"
        ink = re.search(r"UIFactory\.SetColor\(teamLBHeaderTexts\[hi\], active \? (\w+) : (\w+)\);", block)
        assert ink and _rgba(ink.group(1), code) != _rgba(ink.group(2), code), "the sorted header's label colour is not its own"
        assert TEAM_SORT_FETCH in _code(src["ApiClient.cs"]), "the board's fetch is not one way: " + TEAM_SORT_FETCH
    for mutation in (lambda src: _replace(src, NU, TEAM_SORT_RAW, '                    if (active) label += " v";\n' + TEAM_SORT_RAW),
                     lambda src: _replace(src, NU, "active ? new Color(0.30f, 0.40f, 0.55f, 0.95f) :", "active ? new Color(0.18f, 0.20f, 0.24f, 0.85f) :"),
                     lambda src: _replace(src, NU, "UIFactory.SetColor(teamLBHeaderTexts[hi], active ? C_WHITE : C_LABEL);",
                                          "UIFactory.SetColor(teamLBHeaderTexts[hi], active ? C_LABEL : C_LABEL);"),
                     lambda src: _replace(src, "ApiClient.cs", TEAM_SORT_FETCH, TEAM_SORT_FETCH[:-1] + ", bool desc = true)")):
        _check(claim, mutation, _comment_in(NU, TEAM_SORT_RAW))


# UI pass 1 (1B): a hold measures each form as the label draws it (in <b>, as the text setters write it and UiAudit reads it)
BOLD_FLAG = "bool bold=true;try{if(pTmpRichText!=null)bold=(bool)pTmpRichText.GetValue(label);}catch{}"
BOLD_MEASURE = "foreach(var e in english)foreach(var f in I18n.AllForms(e))w=Mathf.Max(w,MeasureTextWidth(label,bold?_BoldWrap(f):f));"
CREATE_TEXT = ("public static object CreateText(string name,Transform parent,string text,float fontSize,Color color,"
               "int alignment=AlignTopLeft,Vector2? sizeDelta=null,bool richText=true,bool raycastTarget=false)")


def test_1b_cut_a_hold_measures_each_form_as_the_label_draws_it():
    def claim(src):
        _order(_body(src[NU], HOLD_SIG), BOLD_FLAG, KEY_WITH_PAD, BOLD_MEASURE)
        _in(_body(src[NU], CREATE_TEXT), "pTmpText?.SetValue(tmp,richText?_BoldWrap(text):text);", "pTmpRichText?.SetValue(tmp,richText);")
        for setter in ("public static void SetText(object t,string s)", "public static void SetTextRaw(object t,string s)"):
            _in(_body(src[NU], setter), 'pTmpText?.SetValue(t,_BoldWrap(s??""));')
        _order(_code(src[UA]), "string rich = UIFactory.GetTmpText(tmp);", "float wantW = UIFactory.MeasureTextWidth(tmp, rich)")
    for mutation in (lambda src: _replace(src, NU, "MeasureTextWidth(label,bold?_BoldWrap(f):f)", "MeasureTextWidth(label,f)"),
                     lambda src: _replace(src, NU, BOLD_FLAG, "bool bold=false;")):
        _check(claim, mutation, _comment_in(NU, "            " + BOLD_FLAG + "\n"))


OUTSIDE_FIXED = (
    ("UIFactory.SetWordWrap(infoBodyTxt, true);", "UIFactory.SetRightMargin(infoBodyTxt, 3f);"),
    ("UIFactory.SetWordWrap(extra, true);", "UIFactory.SetRightMargin(extra, 3f);"),
    ("UIFactory.SetWordWrap(txtHomeReleases,true);UIFactory.SetTextAutoHeight(txtHomeReleases);", "UIFactory.SetRightMargin(txtHomeReleases,2f);"),
    ("UIFactory.FitOneLine(txtTState);", "UIFactory.SetWordWrap(txtTState, true); UIFactory.SetTextAutoHeight(txtTState, 32f);"),
)


def test_1b_outside_a_wrapped_text_keeps_its_lines_inside_its_window():
    def claim(src):
        code = _code(src[NU])
        _in(_body(src[NU], "public static void SetRightMargin(object t,float px)"),
            'var p=tTMP.GetProperty("margin",BindingFlags.Public|BindingFlags.Instance);', "var m=(Vector4)p.GetValue(t,null);m.z=px;p.SetValue(t,m,null);")
        for first, then in OUTSIDE_FIXED:
            _order(code, first, then)
    for mutation in (lambda src: _replace(src, NU, "            UIFactory.SetRightMargin(txtHomeReleases,2f);\n", ""),
                     lambda src: _replace(src, NU, "m.z=px;", "m.x=px;")):
        _check(claim, mutation, _comment_in(NU, "            UIFactory.SetRightMargin(infoBodyTxt, 3f);\n"))


# -- 1B: a row with a button at its end fits beside the button, by class -------------------------------------------

FILL_SIG = "private static void FillBesideEnd(object cell,Func<string[],string> line,params string[] names)"
BESIDE_END = (
    ("private static void ApplySpectateLiveRow(GameObject row, ApiClient.SpectateGameInfo g)",
     'FillBesideEnd(t, n => $"{tag} <color=#DDD>{FfaSafeRich(n[0])}</color>", g.names ?? "");'),
    ("private static void ApplyHeaderRow(GameObject row, ApiClient.ActiveSeriesEntry s)",
     'FillBesideEnd(t, line, s.p1_name ?? "", s.p2_name ?? "");'),
    ("private static void ApplyTeamHeaderRow(GameObject row, ApiClient.ActiveTeamSeriesEntry s)",
     'FillBesideEnd(t, line, s.t1a_name ?? "", s.t1b_name ?? "", s.t2a_name ?? "", s.t2b_name ?? "");'),
    ("private static void ApplyBetRow(GameObject row, ApiClient.ActiveSeriesEntry s, bool betOnP1)",
     'FillBesideEnd(betLabel, n => $"Bet on <b>{Nm(n[0])}</b> @{odds:F1}x:", (betOnP1 ? s.p1_name : s.p2_name) ?? "");'),
    ("private static void ApplyTeamBetRow(GameObject row, ApiClient.ActiveTeamSeriesEntry s, int team)",
     'FillBesideEnd(betLabel, n => $"Bet on <b>{sideName} ({Nm(n[0])}+{Nm(n[1])})</b> @{odds:F1}x:",'),
)
BESIDE_END_ELSEWHERE = (
    'FillBesideEnd(row.txt, oline, g.names ?? "");',
    'FillBesideEnd(row.txt, tline, ts.t1a_name ?? "", ts.t1b_name ?? "", ts.t2a_name ?? "", ts.t2b_name ?? "");',
    'FillBesideEnd(row.txtInfo, infoLine, it.name ?? "");',
    'FillBesideEnd(row.txtInfo, blockLine, b.display_name ?? "");',
)


def test_1b_a_row_with_a_button_at_its_end_fits_its_line_beside_the_button():
    def claim(src):
        code = _code(src[NU])
        fill = _body(src[NU], FILL_SIG)
        _order(fill, "float room=UIFactory.TakeRoomBesideEnd(cell)-2f;", "string whole=line(names);", "if(all>room)",
               "var share=BoardTextRules.NameShares(want,room-rest);",
               "cut[i]=TextFitRules.CutAtEnd(names[i],Mathf.Max(1f,share[i]),inLine[i],out c);",
               'CutTip.Note(cell,shown,GameStateWatcher.StripRichText(whole),"");', "UIFactory.SetTextRaw(cell,shown);")
        _in(_body(src[NU], "public static float TakeRoomBesideEnd(object cell)"),
            "pLEPrefW.SetValue(le,0f,null);pLEMinW.SetValue(le,0f,null);pLEFlexW.SetValue(le,1f,null);", "if(ch==me.gameObject||!ch.activeSelf)continue;")
        for sig, call in BESIDE_END:
            _in(_body(src[NU], sig), call)
        for call in BESIDE_END_ELSEWHERE:
            assert call in code, "missing: " + call
        _order(_body(src[NU], BESIDE_END[2][0]), "AddSpectateButton(row.transform, s.series_id);", BESIDE_END[2][1])
        assert code.count("FillBesideEnd(") == len(BESIDE_END) + len(BESIDE_END_ELSEWHERE) + 1, "a row not named here"
    for mutation in (lambda src: _replace(src, NU, "            " + BESIDE_END[2][1] + "\n", ""),
                     lambda src: _replace(src, NU, "pLEFlexW.SetValue(le,1f,null);", "pLEFlexW.SetValue(le,0f,null);")):
        _check(claim, mutation, _comment_in(NU, "        " + FILL_SIG + "\n"))


# -- bug report 470 (the top three rows): the boards' rows carry no outline, and every cell reads by one table ---
#
# The three boards (1v1 RefreshLeaderboard, 2v2 RefreshTeamTab, FFA RefreshFfaTab, and their row builders) laid a
# dark TMP outline on rows 1 to 3; it darkened the letters the rule had lifted. It is gone, and every cell colour of
# those rows comes from ReadableSurfaces' cell table (CellColor, CellOn); the client rules harness judges the table
# ("cell (470) R2").

BOARD_FILLS = ("private static void RefreshLeaderboard()", "private static void RefreshTeamTab()", "private static void RefreshFfaTab()")
BOARD_ROWS = ("private static LBRow CreateLBRow(", "private static TeamLBRow CreateTeamLBRow(", "private static FfaLBRow CreateFfaLBRow(")
OUTLINE_OPS = ("LbRowOutline(", "ApplyOutlineToLabel(", "BuildDarkOutlineMaterial(", "_OutlineWidth", "_OutlineColor")
CELL_FIELDS = r"txt(?:Rank|Lv|Name|Rating|W|L|WL|Gold|Games|Wins|Top3|AvgPl|WR|Mate|Xp)"


def test_470_r1_no_outline_is_laid_on_the_three_boards_rows_and_the_name_tags_keep_theirs():
    def claim(src):
        for sig in BOARD_FILLS + BOARD_ROWS:
            body = _body(src[NU], sig)
            for op in OUTLINE_OPS:
                assert body.count(op) == 0, (sig, op)
        code = _code(src[NU])
        for op in OUTLINE_OPS:
            assert code.count(op) == 0, ("NativeUI.cs", op)
        glow = _code(src["NametagGlowRenderer.cs"])
        assert glow.count("ApplyOutlineToLabel(") == 0 and glow.count("BuildDarkOutlineMaterial(") == 0
        # the name tags' own: the glow material's rim and the four labels that take it
        assert glow.count('clone.SetFloat("_OutlineWidth", 0.15f);') == 1
        assert code.count("NametagGlowRenderer.ApplyGlowToLabel(") == 4
    _check(claim,
           lambda src: _replace(src, NU, "                UIFactory.SetImageColor(row.root,PodiumRowTint(e.rank));\n",
                                "                UIFactory.SetImageColor(row.root,PodiumRowTint(e.rank));\n"
                                "                NametagGlowRenderer.ApplyOutlineToLabel(row.txtRating,e.rank<=3,null,null);\n"),
           _comment_in(NU, "        private static string RowBack(Color tint)"))


def test_470_r2_the_three_boards_cells_take_their_colours_from_the_one_table():
    def claim(src):
        for sig in BOARD_ROWS:
            body = _body(src[NU], sig)
            made = re.findall(r"row\.(%s)\s*=\s*UIFactory\.CreateText\([^;]*?,\s*\d+f,\s*([^,]+)," % CELL_FIELDS, body)
            assert made, sig
            for field, colour in made:
                assert colour.startswith("CellColor(ReadableSurfaces."), (sig, field, colour)
        for sig in BOARD_FILLS:
            body = _body(src[NU], sig)
            set_ = re.findall(r"UIFactory\.SetColor\(row\.(%s),\s*([^;]*)\);" % CELL_FIELDS, body)
            assert set_, sig
            for field, colour in set_:
                assert colour.startswith("CellColor("), (sig, field, colour)
            assert "#9AA0A6" not in body and "0.84f" not in body, sig
            assert body.count("ReadableColorRules.Spans(") == (2 if sig == BOARD_FILLS[0] else 1), (sig, "the name cell's tags, and the 1v1 board's hidden gold, against the row")
        assert _body(src[NU], BOARD_FILLS[0]).count("UIFactory.SetColor(row.txtL,CellColor(ReadableSurfaces.Losses,_back));") == 1
        assert _code(src[NU]).count("glint ? ReadableSurfaces.TitleGlint.Hex : hex") == 1
        # the three literals that stand outside the table hold the table's colours
        rs = _code(src["ReadableSurfaces.cs"])
        code = _code(src[NU])
        assert 'internal const string InactiveGrey="#8A8A96";' in code and '"#8A8A96", Use.Lifted)' in rs
        assert 'internal const string OnlineDot="<color=#66FF88>' in code and '"#66FF88", Use.Shown)' in rs
        assert 'ReadableColorRules.Spans(I18n.Tr("<color=#888><i>Hidden</i></color>"),_back)' in _body(src[NU], BOARD_FILLS[0]) and '"#888888", Use.Lifted)' in rs
    for mutation in (lambda src: _replace(src, NU, 'row.txtL=UIFactory.CreateText("ls",row.hlWrap.transform,"",15f,CellColor(ReadableSurfaces.Losses),',
                                          'row.txtL=UIFactory.CreateText("ls",row.hlWrap.transform,"",15f,C_RED,'),
                     lambda src: _replace(src, NU, "UIFactory.SetColor(row.txtL,CellColor(ReadableSurfaces.Losses,_back));", ""),
                     lambda src: _replace(src, "ReadableSurfaces.cs", '"#8A8A96", Use.Lifted)', '"#8A8A97", Use.Lifted)')):
        _check(claim, mutation, _comment_in(NU, "        private static string RowBack(Color tint)"))


# -- bug report 470: the surfaces lighter than the page, in ONE table (ReadableSurfaces.Surfaces) -----------------
#
# A text the rule lifts is judged against the surface it stands on. The table names each surface, its tint and what
# it lies on; the code paints the images with the same numbers beside them, and every lifting call on such a surface
# names it. The client rules harness runs the lift's P1 to P9 over every surface's model ("surface (470)").

TL, MU, RS = "TitleLaddersUI.cs", "MailUI.cs", "ReadableSurfaces.cs"
_F4 = r"([0-9.]+)f,\s*([0-9.]+)f,\s*([0-9.]+)f,\s*([0-9.]+)f"
_TABLE_ROW = re.compile(r"new Surface\((\w+), " + _F4 + r", (\w+)\)")


def _floats(m, at=1):
    return tuple(float(m.group(at + i)) for i in range(4))


def _surfaces_in_code(src):
    """Each surface's tint as the code paints its image, in the table's order."""
    def one(text, pattern):
        found = re.findall(pattern, text)
        assert len(found) == 1, (pattern, len(found))
        return tuple(float(v) for v in found[0])
    nu, mail, tl = _code(src[NU]), _code(src[MU]), _code(src[TL])
    ffa = _body(src[NU], "private static FfaRecentMatchRow CreateFfaRecentMatchRow(Transform parent,string name,RectTransform listViewport)")
    ach = _body(src[NU], "private static GameObject BuildAchievementsTab(Transform parent)")
    scale = re.findall(r"UIFactory\.SetImageColor\(e\.root, open \? Dimmed\(RungColor\(held\), ([0-9.]+)f\) : C_PANEL\);", tl)
    alpha = re.findall(r"return new Color\(c\.r \* f, c\.g \* f, c\.b \* f, ([0-9.]+)f\);", tl)
    assert len(scale) == 1 and len(alpha) == 1, (scale, alpha)
    # FIX 1 M5: the dropdown (C_DROP), its tier row (C_CARD) and its held tier's row (Dimmed(rc, 0.45f))
    held = re.findall(r"UIFactory\.SetImageColor\(row\.root, heldRow \? Dimmed\(rc, ([0-9.]+)f\) : C_CARD\);", tl)
    assert len(held) == 1, held
    return [
        ("MailRow", one(mail, r"Color C_ROW = new Color\(" + _F4 + r"\);")),
        ("MailUnreadRow", one(mail, r"Color C_ROWUNREAD = new Color\(" + _F4 + r"\);")),
        ("FfaRecentRow", one(ffa, r"row\.root=UIFactory\.CreatePanel\(name,parent,new Color\(" + _F4 + r"\)\);")),
        ("ShopRow", one(nu, r",C_PANEL=new Color\(" + _F4 + r"\);")),
        ("ShopSelectedRow", one(nu, r"Color C_ROWSEL = new Color\(" + _F4 + r"\);")),
        ("AchievementEarners", one(ach, r'achEarnersPanel=UIFactory\.CreatePanel\("AchEarn",achEarnersStash\.transform,new Color\(' + _F4 + r"\)\);")),
        ("LadderOpen", (float(scale[0]),) * 3 + (float(alpha[0]),)),
        ("LadderDrop", one(tl, r"Color C_DROP = new Color\(" + _F4 + r"\);")),
        ("LadderDropRow", one(tl, r"Color C_CARD = new Color\(" + _F4 + r"\);")),
        ("LadderDropHeld", (float(held[0]),) * 3 + (float(alpha[0]),)),
    ]


def test_470_r3_the_table_of_surfaces_is_the_code_constants_row_by_row():
    def claim(src):
        table = [(m.group(1), _floats(m, 2), m.group(6)) for m in _TABLE_ROW.finditer(_code(src[RS]))]
        code = _surfaces_in_code(src)
        assert [(n, t) for n, t, _ in table] == code, (table, code)
        # FIX 1 M5: the dropdown's two rows lie on the dropdown, every other surface on the page
        assert [b for _, _, b in table] == ["Page"] * 8 + ["LadderDrop"] * 2, table
        # the title ladder's closed entry is the shop's row
        assert re.findall(r"Color C_PANEL = new Color\(" + _F4 + r"\);", _code(src[TL])) == \
            [tuple(str(v) for v in m) for m in re.findall(r",C_PANEL=new Color\(" + _F4 + r"\);", _code(src[NU]))]
    for mutation in (lambda src: _replace(src, MU, "Color C_ROW = new Color(0.14f, 0.15f, 0.19f, 0.92f);", "Color C_ROW = new Color(0.14f, 0.15f, 0.19f, 0.82f);"),
                     lambda src: _replace(src, RS, "            new Surface(MailRow, 0.14f, 0.15f, 0.19f, 0.92f, Page),\n            new Surface(MailUnreadRow, 0.17f, 0.21f, 0.30f, 0.95f, Page),\n",
                                          "            new Surface(MailUnreadRow, 0.17f, 0.21f, 0.30f, 0.95f, Page),\n            new Surface(MailRow, 0.14f, 0.15f, 0.19f, 0.92f, Page),\n"),
                     # FIX 1 M5: the held tier's tint changed in the code only, and the tier row laid on the page
                     lambda src: _replace(src, TL, "heldRow ? Dimmed(rc, 0.45f) : C_CARD", "heldRow ? Dimmed(rc, 0.55f) : C_CARD"),
                     lambda src: _replace(src, RS, "new Surface(LadderDropRow, 0.07f, 0.08f, 0.10f, 0.97f, LadderDrop)",
                                          "new Surface(LadderDropRow, 0.07f, 0.08f, 0.10f, 0.97f, Page)")):
        _check(claim, mutation, _comment_in(MU, "        private static string RowLabel(MailClient.Summary s, bool unread)"))


SURFACE_CALLS = (
    (MU, "private static string RowLabel(MailClient.Summary s, bool unread)",
     ("string surface = unread ? ReadableSurfaces.MailUnreadRow : ReadableSurfaces.MailRow;",
      'ReadableColorRules.Hex(s.sender.titleColor, "#FFFFFF", ReadableSurfaces.Model(surface))',
      "return ReadableColorRules.Spans(sb.ToString(), ReadableSurfaces.Model(surface));")),
    (NU, "internal static string ReadableNameColor(string hex, string surface)",
     ('ReadableColorRules.Hex(hex, "#FFFFFF", ReadableSurfaces.Model(surface))',)),
    (NU, "private static string FfaTitleHex(string value)",
     ('ReadableColorRules.Hex(value,"#FFD94D",ReadableSurfaces.Model(ReadableSurfaces.FfaRecentRow))',)),
    (NU, "private static void BuildFfaRecentRowText(ApiClient.FfaRecentMatch match,FfaRecentMatchRow row)",
     ("ReadableNameColor(stampHex,ReadableSurfaces.FfaRecentRow)",
      "UIFactory.SetTextRaw(row.txtHeader,ReadableColorRules.Spans(",
      '" <color=#888888>(left)</color>"),ReadableSurfaces.Model(ReadableSurfaces.FfaRecentRow))',
      "UIFactory.SetText(ui.txtCards,ReadableColorRules.Spans(cards,ReadableSurfaces.Model(ReadableSurfaces.FfaRecentRow)));")),
    (NU, "private static FfaRecentPlayerRow CreateFfaRecentPlayerRow(Transform parent,string name)",
     ("16f,OnSurface(C_DIM,ReadableSurfaces.Model(ReadableSurfaces.FfaRecentRow))",
      "14f,OnSurface(C_DIM,ReadableSurfaces.Model(ReadableSurfaces.FfaRecentRow))",
      "13f,OnSurface(C_DIM,ReadableSurfaces.Model(ReadableSurfaces.FfaRecentRow))",
      "OnSurface(new Color(0.4f,0.47f,0.55f),ReadableSurfaces.Model(ReadableSurfaces.FfaRecentRow))")),
    (NU, "private static void ApplyShopRow(ShopRow r, ApiClient.ShopItemData it, int balance, ApiClient.PlayerStatsData s)",
     ("string rowSurface = rowSel ? ReadableSurfaces.ShopSelectedRow : ReadableSurfaces.ShopRow;",
      "string rowModel = ReadableSurfaces.Model(rowSurface);",
      "UIFactory.SetImageColor(r.root, rowSel ? C_ROWSEL : C_PANEL);",
      "string col = ReadableNameColor(it.preview_color, rowSurface);",
      "NametagStyler.WrapForSku(previewName, it.sku), rowModel);",
      "r.rowModel = rowModel;",
      "UIFactory.SetColor(r.txtPrice, OnSurface(C_DIM, rowModel));",
      "UIFactory.SetColor(r.txtDesc, OnSurface(C_DIM, rowModel));")),
    # shop fix 9: the name and the description are painted by methods of their own, against the surface the card keeps
    (NU, "private static void PaintShopName(ShopRow r)",
     ("rowModel = r.rowModel;",
      'UIFactory.SetTextRaw(r.txtName, ReadableColorRules.Spans($"<color={col}>{nameDisp}</color>  <color=#888>({rarityDisp})</color>", rowModel));')),
    (NU, "private static void PaintShopWords(ShopRow r)",
     ("UIFactory.SetTextRaw(r.txtDesc, ReadableColorRules.Spans(words, r.rowModel));",)),
    (NU, "private static void RefreshAchievements()",
     ('ReadableColorRules.Hex(en.title_color,"#CCCCCC",ReadableSurfaces.Model(ReadableSurfaces.AchievementEarners))',
      "UIFactory.SetText(achEarnersBody,ReadableColorRules.Spans(sb.ToString(),ReadableSurfaces.Model(ReadableSurfaces.AchievementEarners)));")),
    (TL, "private static void PaintEntry(Entry e, ApiClient.TitleLadderLine ln)",
     ("string back = open ? ReadableSurfaces.ModelOf(ReadableSurfaces.LadderOpen, rung.r, rung.g, rung.b)",
      ": ReadableSurfaces.Model(ReadableSurfaces.ShopRow);",
      'ReadableColorRules.Hex(held.preview_color, "#FFFFFF", back)',
      "<color=#888>({hint})</color>\", back));",
      "UIFactory.SetColor(e.txtPrice, NativeUI.OnSurface(C_LABEL, back));")),
)


def test_470_r5_each_lifting_call_on_a_lighter_surface_names_its_surface():
    def claim(src):
        for f, sig, calls in SURFACE_CALLS:
            body = _body(src[f], sig)
            for call in calls:
                assert body.count(call) == 1, (sig, call, body.count(call))
            # no call there lifts against the page alone
            assert not re.search(r'ReadableColorRules\.Hex\([^;()]*(?:\([^;()]*\))?[^;()]*,\s*"#[0-9A-F]+"\)', body), (sig, "Hex against the page")
            assert not re.search(r"ReadableNameColor\([^,;()]*\)", body), (sig, "ReadableNameColor against the page")
            assert "ReadableColorRules.Background" not in body, (sig, "Background")
    for mutation in (lambda src: _replace(src, NU, 'ReadableColorRules.Hex(value,"#FFD94D",ReadableSurfaces.Model(ReadableSurfaces.FfaRecentRow))', 'ReadableColorRules.Hex(value,"#FFD94D")'),
                     lambda src: _replace(src, NU, "string col = ReadableNameColor(it.preview_color, rowSurface);", "string col = ReadableNameColor(it.preview_color);"),
                     # Q1 (ruled): the open ladder entry passing a fixed colour instead of its rung's
                     lambda src: _replace(src, TL, "ReadableSurfaces.ModelOf(ReadableSurfaces.LadderOpen, rung.r, rung.g, rung.b)",
                                          "ReadableSurfaces.ModelOf(ReadableSurfaces.LadderOpen, 1f, 1f, 1f)"),
                     lambda src: _replace(src, MU, 'ReadableColorRules.Hex(s.sender.titleColor, "#FFFFFF", ReadableSurfaces.Model(surface))',
                                          'ReadableColorRules.Hex(s.sender.titleColor, "#FFFFFF", ReadableColorRules.Background)')):
        _check(claim, mutation, _comment_in(MU, "        private static string RowLabel(MailClient.Summary s, bool unread)"))
