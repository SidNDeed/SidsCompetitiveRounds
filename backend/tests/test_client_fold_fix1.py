"""CLIENT-FOLD-4-FIX1: what the client's sources must say for the fix groups of
the client join's first review round, each claim run three ways by
_source_claims.py's machinery: on the tree (green), on an in-memory mutation
(red) and on an in-memory control edit (green). Every mutation carries its name
(M-F<n>-<k>), so the fold's mutant runner can write one line per mutation. The
pure rules are executed by the client rules harness (suites "avatargrid" and
"overlay"), pinned case by case in test_client_rules_harness.py.
"""
import re

from _source_claims import CsParseError, _body, _check, _code, _replace, _replace_within, _tree  # noqa: F401  (_tree: the mutant runner)

GC, PL, ESC, MRC, MR, MRR = "AvatarGridControls.cs", "Plugin.cs", "EscLeaveRow.cs", "MenuRowClone.cs", "MainMenuRows.cs", "MainMenuRowRules.cs"
NU, NA, CU, BA, OR = "NativeUI.cs", "NativeUI.Admin.cs", "CompetitiveUI.cs", "BanAdminUI.cs", "OverlayRules.cs"
COMMENT = "            /* control edit */\n"


def _m(name, fn):
    """A mutation with its name (the mutant runner prints it)."""
    fn.mutant = name
    return fn


def _in(text, *needles):
    for n in needles:
        assert n in text, "missing: " + n


def _order(text, *needles):
    at = -1
    for n in needles:
        i = text.find(n, at + 1)
        assert i > at, "missing or out of order: " + n
        at = i


def _once(text, *needles):
    for n in needles:
        assert text.count(n) == 1, "%r stands %d times, not once" % (n, text.count(n))


def _comment_in(fname, anchor):
    return lambda src: _replace(src, fname, anchor, COMMENT + anchor)


def _plugin(src):
    return [(f, t) for f, t in src.items() if f.endswith(".cs") and "/" not in f]


def _drop(fname, line):
    return lambda s: _replace(s, fname, line, "")


# == F2: a clone of a game menu row is never active with anything inherited ==========

MAKE = "internal static GameObject Make(GameObject template, Transform parent, string name,"
STRIP = "private static string Strip(GameObject clone, Func<GameObject, UnityEngine.Events.UnityAction> attach)"
SHOW = "internal static bool Show(GameObject clone)"
LEFT = "internal static int InheritedLeft(GameObject clone)"
DISCARD = "private static void Discard(GameObject clone)"
STAGING = "private static Transform Staging()"
MAY_SHOW = "internal static bool MayShowClone(bool madeWhole, int madeFrame, int nowFrame, int inheritedLeft)"
ROW_ACTION = "internal static MenuRowAction RowAction(bool heldAlive, int standing)"


def _helper(src):
    make = _body(src[MRC], MAKE)
    _order(make, "if (template.GetComponent<Made>() != null)",
           "clone = UnityEngine.Object.Instantiate(template, Staging());",
           "clone.SetActive(false);", "clone.name = name;", "clone.transform.SetParent(parent, false);",
           "failed = Strip(clone, attach);", "var made = clone.AddComponent<Made>();", "made.Frame = Time.frameCount;",
           "made.Whole = true;", "if (failed != null)", "Discard(clone);", "LogOnce(site, failed);", "return null;", "return clone;")
    _once(make, "clone.SetActive(false);", "failed = Strip(clone, attach);", "made.Whole = true;")
    assert "SetActive(true)" not in make, "the making call shows the clone"
    staging = _body(src[MRC], STAGING)
    _order(staging, 'staging = new GameObject("CR_CloneStaging");', "staging.SetActive(false);", "return staging.transform;")
    strip = _body(src[MRC], STRIP)
    _order(strip, "foreach (var quit in clone.GetComponentsInChildren<QuitButton>(true))", "UnityEngine.Object.Destroy(quit);",
           "foreach (var back in clone.GetComponentsInChildren<GoBack>(true))", "UnityEngine.Object.Destroy(back);",
           "for (int i = 0; i < onClick.GetPersistentEventCount(); i++)",
           "onClick.SetPersistentListenerState(i, UnityEngine.Events.UnityEventCallState.Off);",
           "onClick.RemoveAllListeners();", "attach != null ? attach(clone) : null;",
           'if (click == null) return "the site gave no click";', "add.Invoke(onClick, new object[] { click });", "return null;")
    _once(strip, "UnityEngine.Object.Destroy(quit);", "UnityEngine.Object.Destroy(back);", "onClick.RemoveAllListeners();",
          "add.Invoke(onClick, new object[] { click });", "SetPersistentListenerState(")
    # every early exit of the strip is a failure (a string): success is its one last line
    assert strip.count("return null;") == 1, "the strip says success in %d places" % strip.count("return null;")
    show = _body(src[MRC], SHOW)
    _order(show, "if (clone.activeSelf) return true;", "var made = clone.GetComponent<Made>();",
           "bool whole = made != null && made.Whole;", "int frame = made != null ? made.Frame : int.MaxValue;",
           "if (!MainMenuRowRules.MayShowClone(whole, frame, Time.frameCount, InheritedLeft(clone))) return false;",
           "clone.SetActive(true);")
    assert _code(src[MRC]).count("SetActive(true)") == 1, "a clone is shown outside Show"
    left = _body(src[MRC], LEFT)
    _in(left, "foreach (var quit in clone.GetComponentsInChildren<QuitButton>(true)) if (quit != null) n++;",
        "foreach (var back in clone.GetComponentsInChildren<GoBack>(true)) if (back != null) n++;")
    _order(_body(src[MRC], DISCARD), "clone.SetActive(false);", "UnityEngine.Object.Destroy(clone);")
    may = _body(src[MRR], MAY_SHOW)
    _order(may, "if (!madeWhole) return false;", "if (nowFrame <= madeFrame) return false;", "return inheritedLeft == 0;")


def test_f2_the_helper_makes_each_clone_inactive_strips_and_wires_it_in_the_making_call_and_shows_it_only_later():
    for mutation in (
            _m("M-F2-1 the deactivation in the making call removed", _drop(MRC, "                clone.SetActive(false);\n")),
            _m("M-F2-2 (F10 a, the QuitButton) the QuitButton destroy removed", _drop(MRC, "                UnityEngine.Object.Destroy(quit);\n")),
            _m("M-F2-3 (F10 a) the GoBack destroy removed", _drop(MRC, "                UnityEngine.Object.Destroy(back);\n")),
            _m("M-F2-4 (F10 c) the persistent calls' Off removed",
               _drop(MRC, "                onClick.SetPersistentListenerState(i, UnityEngine.Events.UnityEventCallState.Off);\n")),
            _m("M-F2-5 (F10 b) the removal of runtime listeners removed", _drop(MRC, "            onClick.RemoveAllListeners();\n")),
            _m("M-F2-6 (F10 d) the adding of the click removed", _drop(MRC, "            add.Invoke(onClick, new object[] { click });\n")),
            _m("M-F2-7 the activation moved into the making call",
               lambda s: _replace(_replace(s, MRC, "            clone.SetActive(true);\n            return true;\n        }",
                                           "            return true;\n        }"),
                                  MRC, "                failed = Strip(clone, attach);\n",
                                  "                failed = Strip(clone, attach);\n                clone.SetActive(true);\n")),
            _m("M-F2-8 the activation without the gone check", lambda s: _replace(s, MRC, "Time.frameCount, InheritedLeft(clone)))", "Time.frameCount, 0))")),
            _m("M-F2-9 the activation after a failed step (the whole mark not read)",
               lambda s: _replace(s, MRC, "bool whole = made != null && made.Whole;", "bool whole = made != null;")),
            _m("M-F2-10 (F10 e) the wiring's call removed from the making call",
               lambda s: _replace(s, MRC, "                failed = Strip(clone, attach);\n", "")),
            _m("M-F2-11 a failed making not destroyed", lambda s: _replace(s, MRC, "                Discard(clone);\n", "")),
            _m("M-F2-12 the staging object left active", _drop(MRC, "                staging.SetActive(false);\n"))):
        _check(_helper, mutation, _comment_in(MRC, "            if (clone == null) return false;\n            if (clone.activeSelf) return true;"))


# Every Instantiate( under plugin/, by its statement, with its kind. A site that
# is not in the table, or a table row whose statement is gone, turns the test red.
INSTANTIATE = (
    (MRC, "clone = UnityEngine.Object.Instantiate(template, Staging());", "menu clone: the one helper"),
    ("CustomCosmetics.cs", "GameObject btn = UnityEngine.Object.Instantiate(sourceButton, sourceButton.transform.parent);",
     "keeps its source's behaviour on purpose: a cosmetic's button runs the game's own CharacterItemButton click"),
    ("CustomCosmetics.cs", "GameObject vis = UnityEngine.Object.Instantiate(def.Template.gameObject, itemParent);", "not a control: the item's picture"),
    ("CustomMapColors.cs", "var copy = UnityEngine.Object.Instantiate(s);", "not a control: a post-process setting"),
    ("FfaMode.cs", "clone = UnityEngine.Object.Instantiate(prefab.gameObject,", "not a control: a card"),
    (PL, "var component = PhotonNetwork.Instantiate(", "not a control: the network player"),
    (PL, "var cloneObj = UnityEngine.Object.Instantiate(bar1.gameObject, bar1.transform.parent);", "not a control: a card bar"),
    (PL, "var clone0Obj = UnityEngine.Object.Instantiate(bar0.gameObject, bar0.transform.parent);", "not a control: a card bar"),
    (PL, "var clone1Obj = UnityEngine.Object.Instantiate(bar1.gameObject, bar1.transform.parent);", "not a control: a card bar"),
    (PL, "mateCrown = UnityEngine.Object.Instantiate(crown, __instance.transform.parent);", "not a control: the crown"),
    ("PortraitGrade.cs", "var cg = Own(UnityEngine.Object.Instantiate(src.grades[0]));", "not a control: a grading setting"),
    ("PortraitRender.cs", "clone = UnityEngine.Object.Instantiate(prefab, _root.transform);", "not a control: the portrait rig"),
)

GRID = "internal static class AvatarGridControls"
CLONE = "private static AvatarChoiceRow Clone(ListMenuButton template, AvatarChoice kind)"
PAINT_CHOICES = ("private static void PaintChoices(List<CharacterCreatorPortrait> grid, AvatarSetting s, bool[] vanillaUsable, "
                 "AvatarUnusable[] vanillaWhy, float font)")
DO_INJECT = "private static void DoInject()"
INJECT = "public static void TryInject()"
LEAVE_INJECT = "private static bool TryInject()"
ROW_VISIBLE = "private static void SetRowVisible(bool on)"
ROW = "internal sealed class AvatarChoiceRow : MonoBehaviour"
MENU_BUTTON = "public class CompetitiveMenuButton : MonoBehaviour"
# the three sites, each with the one call that makes its clone and the click it gives
SITES = (
    (GC, CLONE, GRID, "go => { row = go.AddComponent<AvatarChoiceRow>(); row.Init(kind, rowFont); return row.OnClick; },"),
    (PL, DO_INJECT, None, "go => go.AddComponent<CompetitiveMenuButton>().OnButtonClick, \"main menu row\");"),
    (ESC, LEAVE_INJECT, None, "go => OnRowClicked, \"leave row\");"),
)


def _sites(src):
    seen = {}
    for f, t in _plugin(src):
        n = _code(t).count("Instantiate(")
        if n:
            seen[f] = n
    want = {}
    for f, stmt, kind in INSTANTIATE:
        assert kind, stmt
        assert _code(src[f]).count(stmt) == 1, "%s: the pinned site %r is gone or stands twice" % (f, stmt)
        want[f] = want.get(f, 0) + 1
    assert seen == want, "Instantiate( sites outside the table: %r against %r" % (seen, want)
    assert sum(_code(t).count("MenuRowClone.Make(") for _, t in _plugin(src)) == len(SITES)
    for f, sig, within, attach in SITES:
        body = _body(src[f], sig, within)
        _once(body, "MenuRowClone.Make(", attach)
        assert "Instantiate(" not in body and "QuitButton" not in body and "GoBack" not in body, f
        assert "if (clone == null) return" in body, "%s goes on with a failed clone" % f


def test_f2_every_instantiate_site_stands_in_the_table_and_the_three_menu_clones_go_through_the_helper():
    for mutation in (
            _m("M-F2-13 the choice rows made without the helper",
               lambda s: _replace(s, GC, "var clone = MenuRowClone.Make(template.gameObject, choices.transform, MainMenuRowRules.ChoiceRowPrefix + kind,",
                                  "var clone = UnityEngine.Object.Instantiate(template.gameObject, choices.transform); var unused = (MainMenuRowRules.ChoiceRowPrefix + kind,")),
            _m("M-F2-14 the mod's main menu row made without the helper",
               lambda s: _replace(s, PL, "var clone = MenuRowClone.Make(templateTransform.gameObject, container, MainMenuRowRules.ModRowName,",
                                  "var clone = UnityEngine.Object.Instantiate(templateTransform.gameObject, container); var unused = (MainMenuRowRules.ModRowName,")),
            _m("M-F2-15 the leave row made without the helper",
               lambda s: _replace(s, ESC, 'clone = MenuRowClone.Make(template.gameObject, container, "CR_LeaveMatchRow",',
                                  'clone = UnityEngine.Object.Instantiate(template.gameObject, container); var unused = ("CR_LeaveMatchRow",')),
            _m("M-F2-16 (F10 e, a site's own statement) the choice row's click not given",
               lambda s: _replace(s, GC, "row.Init(kind, rowFont); return row.OnClick; },", "row.Init(kind, rowFont); return null; },")),
            _m("M-F2-17 (F10 e, a site's own statement) the mod row's component and click not given",
               lambda s: _replace(s, PL, "go => go.AddComponent<CompetitiveMenuButton>().OnButtonClick,", "go => null,")),
            _m("M-F2-18 a new Instantiate site outside the table",
               lambda s: _replace(s, "CustomMapColors.cs", "var copy = UnityEngine.Object.Instantiate(s);",
                                  "var copy = UnityEngine.Object.Instantiate(s); var copy2 = UnityEngine.Object.Instantiate(s);"))):
        _check(_sites, mutation, _comment_in(MRC, "            if (clone == null) return false;\n            if (clone.activeSelf) return true;"))


def _shown_later(src):
    paint = _body(src[GC], PAINT_CHOICES, GRID)
    _order(paint, "if (!choices.activeSelf) choices.SetActive(true);", "for (int i = 0; i < rows.Length; i++)",
           "if (rows[i] != null) MenuRowClone.Show(rows[i].gameObject);")
    inject = _body(src[PL], INJECT)
    _order(inject, "if (injectedButton != null && !injectedButton.activeSelf) MenuRowClone.Show(injectedButton);",
           "checkTimer += Time.deltaTime;")
    vis = _body(src[ESC], ROW_VISIBLE)
    _order(vis, "if (rowGO == null || rowGO.activeSelf == on) return;", "if (on) MenuRowClone.Show(rowGO);", "else rowGO.SetActive(false);")
    for f, names in ((GC, ("rows[i].gameObject.SetActive(true)", "clone.SetActive(true)", "row.gameObject.SetActive(true)")),
                     (PL, ("injectedButton.SetActive(true)", "clone.SetActive(true)")),
                     (ESC, ("rowGO.SetActive(true)", "rowGO.SetActive(on)", "clone.SetActive(true)"))):
        for n in names:
            assert n not in _code(src[f]), "%s shows a clone without the gate: %s" % (f, n)
    # e: no wiring waits in a component's Start
    for f, cls in ((GC, ROW), (PL, MENU_BUTTON)):
        start = _body(src[f], "private void Start()", cls) if "private void Start()" in _body(src[f], cls) else ""
        for w in ("AddListener", "RemoveAllListeners", "SetPersistentListenerState", "TryWire"):
            assert w not in start, "%s wires its click in Start: %s" % (f, w)
    assert "TryWire" not in _code(src[GC])
    assert "GetMethod(\"AddListener\")" not in _body(src[PL], MENU_BUTTON)


def test_f2_each_site_shows_its_clone_only_through_the_gate_and_wires_nothing_in_start():
    for mutation in (
            _m("M-F2-19 the choice rows shown without the gate",
               lambda s: _replace(s, GC, "if (rows[i] != null) MenuRowClone.Show(rows[i].gameObject);", "if (rows[i] != null) rows[i].gameObject.SetActive(true);")),
            _m("M-F2-20 the mod's row shown without the gate",
               lambda s: _replace(s, PL, "!injectedButton.activeSelf) MenuRowClone.Show(injectedButton);", "!injectedButton.activeSelf) injectedButton.SetActive(true);")),
            _m("M-F2-21 the leave row shown without the gate",
               lambda s: _replace(s, ESC, "if (on) MenuRowClone.Show(rowGO);", "if (on) rowGO.SetActive(true);")),
            _m("M-F2-22 the mod row's click wired in Start again",
               lambda s: _replace(s, PL, "            CacheTmpReferences();\n        }",
                                  "            CacheTmpReferences();\n            var addListener = GetType().GetMethod(\"AddListener\");\n        }"))):
        _check(_shown_later, mutation, _comment_in(ESC, "                if (on) MenuRowClone.Show(rowGO);"))


# -- F10 f: make the mod's row once, keep the one that stands ---------------------------

RESET = "public static void Reset()"
STANDING = "internal static List<GameObject> StandingModRows()"


def _row_once(src):
    inject = _body(src[PL], INJECT)
    _order(inject, "List<GameObject> standing = injectedButton != null ? null : MainMenuRows.StandingModRows();",
           "switch (MainMenuRowRules.RowAction(injectedButton != null, standing != null ? standing.Count : 0))",
           "case MenuRowAction.Keep:", "return;", "case MenuRowAction.Adopt:", "injectedButton = standing[0];", "return;",
           "DoInject();")
    _once(inject, "MainMenuRowRules.RowAction(", "DoInject();")
    assert "Reset(" not in inject, "the injector forgets its row inside its own tick"
    resets = sum(_code(t).count("MainMenuInjector.Reset()") for _, t in _plugin(src))
    assert resets == 1, "MainMenuInjector.Reset() is called %d times (the host respawn alone)" % resets
    _order(_code(src[PL]), 'Plugin.Log.LogWarning("[PERSIST] Destroyed! Attempting respawn...");', "MainMenuInjector.Reset();")
    assert "DoInject" not in _body(src[PL], RESET)
    standing = _body(src[MR], STANDING)
    _order(standing, "Resources.FindObjectsOfTypeAll<ListMenuButton>()", "!b.gameObject.scene.IsValid()",
           "b.gameObject.name != MainMenuRowRules.ModRowName", "b.GetComponent<MenuRowClone.Made>() == null", "found.Add(b.gameObject);")
    _order(_body(src[MRR], ROW_ACTION), "if (heldAlive) return MenuRowAction.Keep;", "if (standing > 0) return MenuRowAction.Adopt;",
           "return MenuRowAction.Make;")
    do = _body(src[PL], DO_INJECT)
    _order(do, "MainMenuRows.FindQuitRow(allButtons, null);", "var clone = MenuRowClone.Make(", "if (clone == null) return;",
           "injectedButton = clone;", "injected = true;", 'Plugin.Log.LogInfo("[MENU] Competitive button injected into main menu!");',
           'Plugin.Log.LogInfo("[MENU] Button onClick wired successfully");')
    _once(_code(src[PL]), '"[MENU] Competitive button injected into main menu!"', '"[MENU] Button onClick wired successfully"')


def test_f10f_a_standing_row_of_the_mod_is_kept_and_a_row_is_made_only_when_none_stands():
    for mutation in (
            _m("M-F10-f1 Reset() placed just before TryInject's guard",
               lambda s: _replace(s, PL, "            List<GameObject> standing = injectedButton != null ? null : MainMenuRows.StandingModRows();",
                                  "            Reset();\n            List<GameObject> standing = injectedButton != null ? null : MainMenuRows.StandingModRows();")),
            _m("M-F10-f2 the adopting arm removed (a standing row after the respawn's Reset is made again)",
               lambda s: _replace(s, PL, "                    injectedButton = standing[0];\n", "")),
            _m("M-F10-f3 the standing rows read from the shown objects alone",
               lambda s: _replace(s, MR, "Resources.FindObjectsOfTypeAll<ListMenuButton>()", "UnityEngine.Object.FindObjectsOfType<ListMenuButton>()")),
            _m("M-F10-f4 the keeping arm reads no held row",
               lambda s: _replace(s, PL, "switch (MainMenuRowRules.RowAction(injectedButton != null,", "switch (MainMenuRowRules.RowAction(false,")),
            _m("M-F10-f5 a second Reset caller", lambda s: _replace(s, PL, "            retryCount++;\n\n            try\n            {\n                DoInject();",
                                                                   "            retryCount++;\n            MainMenuInjector.Reset();\n\n            try\n            {\n                DoInject();"))):
        _check(_row_once, mutation, _comment_in(PL, "            injectedButton = clone;\n"))


# == F5: a window over the page closes with its page; Escape closes the topmost alone ==

CLOSE_WINDOWS = "internal static void ClosePageWindows()"
TEARDOWN = "private static void TeardownOverlaySurfaces()"
SWITCH = "private static void SwitchTab(int idx)"
OPEN_PAGE = "private static void OpenAdminPage(int page)"
DEV_OPEN3 = "internal static void DevOpenTab(int idx, float shopScroll, string infoArticleKey = null)"
DEV_OPEN1 = "internal static void DevOpenTab(int idx)"
CLOSE = "public static void Close()"
TICK = "public static void Tick()"
CONSUME = "public static bool ConsumePromptEscape()"
ESC_RULE = "internal static EscapeTarget EscapeCloses(bool capture, bool picker, bool confirm, bool playerSearch,"


def _windows_close(src):
    _once(_body(src[NU], CLOSE_WINDOWS), "BanAdminUI.CloseWindows();")
    calls = {f: _code(t).count("BanAdminUI.CloseWindows()") for f, t in _plugin(src) if "BanAdminUI.CloseWindows()" in _code(t)}
    assert calls == {NU: 1, CU: 1}, "the windows are closed outside the one list: %r" % calls
    assert _body(src[NU], TEARDOWN).lstrip("{ \n").startswith("ClosePageWindows();"), "the overlay's teardown does not close them"
    assert _code(_body(src[NU], SWITCH)).startswith("{if(idx!=currentTab){ClosePageWindows();"), "a change of tab leaves them"
    _order(_body(src[NA], OPEN_PAGE), "if (page != adminPage) ClosePageWindows();", "adminPage = page;")
    _in(_body(src[NU], DEV_OPEN3), "if (idx >= 0 && idx < NUM_TABS && idx != currentTab) SwitchTab(idx);")
    _in(_body(src[NU], DEV_OPEN1), "try { Open(); SwitchTab(idx); MarkDirty(); }")
    _in(_body(src[NU], CLOSE), "TeardownOverlaySurfaces();")
    tick = _body(src[NU], TICK)
    _order(tick, "if(pageGO==null||!pageGO.activeInHierarchy)", "isOpen=false;pageBuilt=false;", "TeardownOverlaySurfaces();",
           "catalogueRebuildPending=false;", "int backTo=currentTab;", "Close();", "Open();", "SwitchTab(backTo);")
    # every other writer of the admin page goes through OpenAdminPage
    writes = sum(len(re.findall(r"\badminPage\s*=[^=]", _code(t))) for _, t in _plugin(src))
    assert writes == 1, "adminPage is written in %d places" % writes


def test_f5_the_bans_windows_close_at_every_departure_from_their_page():
    for mutation in (
            _m("M-F5-1 a change of tab no longer closes the windows",
               lambda s: _replace(s, NU, "if(idx!=currentTab){ClosePageWindows();", "if(idx!=currentTab){")),
            _m("M-F5-2 a change of admin page no longer closes the windows",
               _drop(NA, "            if (page != adminPage) ClosePageWindows();   // F5: a window over the page closes with its page\n")),
            _m("M-F5-3 the tab lever (DevOpenTab with a scroll) changes the tab around SwitchTab",
               lambda s: _replace(s, NU, "if (idx >= 0 && idx < NUM_TABS && idx != currentTab) SwitchTab(idx);",
                                  "if (idx >= 0 && idx < NUM_TABS && idx != currentTab) currentTab = idx;")),
            _m("M-F5-4 the tab lever (DevOpenTab) changes the tab around SwitchTab",
               lambda s: _replace(s, NU, "try { Open(); SwitchTab(idx); MarkDirty(); }", "try { Open(); currentTab = idx; MarkDirty(); }")),
            _m("M-F5-5 the overlay's close no longer closes the windows",
               lambda s: _replace(s, NU, "private static void TeardownOverlaySurfaces(){ClosePageWindows();", "private static void TeardownOverlaySurfaces(){")),
            _m("M-F5-6 the rebuild after a change of language skips the close",
               lambda s: _replace(s, NU, "                int backTo=currentTab;\n                Close();\n", "                int backTo=currentTab;\n                isOpen=false;\n")),
            _m("M-F5-7 the recovery after a host respawn skips the teardown",
               lambda s: _replace(s, NU, "                if(pageGO!=null){try{UnityEngine.Object.Destroy(pageGO);}catch{}pageGO=null;}\n                TeardownOverlaySurfaces();\n",
                                  "                if(pageGO!=null){try{UnityEngine.Object.Destroy(pageGO);}catch{}pageGO=null;}\n")),
            _m("M-F5-8 the one list no longer names the Bans windows",
               lambda s: _replace(s, NU, "internal static void ClosePageWindows(){try{BanAdminUI.CloseWindows();}catch{}}", "internal static void ClosePageWindows(){}")),
            _m("M-F5-9 a caller with a list of its own", lambda s: _replace(s, NA, "            if (page != adminPage) ClosePageWindows();",
                                                                           "            if (page != adminPage) BanAdminUI.CloseWindows();"))):
        _check(_windows_close, mutation, _comment_in(NA, "            adminPage = page;"))


def _escape(src):
    consume = _body(src[CU], CONSUME)
    _order(consume, "switch (OverlayRules.EscapeCloses(Keybinds.KeybindCaptureActive, artistPickerOpen, confirmOpen, playerSearchOpen,",
           "artistPromptOpen, BanAdminUI.AnyOpen))", "case EscapeTarget.Capture: Keybinds.CancelCapture(\"escape\"); return true;",
           "case EscapeTarget.BanWindow: BanAdminUI.CloseWindows(); return true;", "return false;")
    for flag in ("artistPickerOpen", "confirmOpen", "playerSearchOpen", "artistPromptOpen"):
        assert len(re.findall(r"\bif\s*\(\s*%s\s*\)" % flag, consume)) == 0, "a branch of its own beside the rule: " + flag
    _once(consume, "OverlayRules.EscapeCloses(")
    tick = _body(src[NU], TICK)
    _order(tick, "if(EscDown()){bool tookPrompt=false;try{tookPrompt=CompetitiveUI.ConsumePromptEscape();}catch{}if(tookPrompt){EscConsumedFrame=Time.frameCount;return;}}",
           "if(EscDown()){EscConsumedFrame=Time.frameCount;", "Close();return;}")
    rule = _body(src[OR], ESC_RULE)
    _order(rule, "if (capture) return EscapeTarget.Capture;", "if (banWindow) return EscapeTarget.BanWindow;", "return EscapeTarget.None;")


def test_f5_escape_with_a_bans_window_open_closes_the_window_alone_by_the_one_rule():
    for mutation in (
            _m("M-F5-10 the Escape rule no longer hears the Bans windows",
               lambda s: _replace(s, CU, "artistPromptOpen, BanAdminUI.AnyOpen))", "artistPromptOpen, false))")),
            _m("M-F5-11 the rule's answer for the windows closes nothing",
               lambda s: _replace(s, CU, "case EscapeTarget.BanWindow: BanAdminUI.CloseWindows(); return true;", "case EscapeTarget.BanWindow: return false;")),
            _m("M-F5-12 the page's Escape asks no prompt first",
               lambda s: _replace(s, NU, "if(EscDown()){bool tookPrompt=false;try{tookPrompt=CompetitiveUI.ConsumePromptEscape();}catch{}",
                                  "if(EscDown()){bool tookPrompt=false;"))):
        _check(_escape, mutation, _comment_in(CU, "            return false;\n        }\n\n        private static void DrawConfirm()"))


# -- F12 b: the Links window's ground is as opaque as the Details window's --------------

def _opaque(src):
    frame = _body(src[BA], "private static void Frame(float x, float y, float w, float h)")
    _in(frame, "new Color(0.07f, 0.08f, 0.11f, PageBackdropRules.Opaque)")
    _in(_body(src[BA], "private static void DrawLinks()"), "Frame(x, y, w, h);")
    _in(_body(src[BA], "private static void DrawEditor()"), "Frame(x, y, w, h);")


def test_f12b_both_ban_windows_stand_on_the_same_opaque_ground():
    _check(_opaque, _m("M-F12-b1 the windows' ground back to 0.97",
                       lambda s: _replace(s, BA, "new Color(0.07f, 0.08f, 0.11f, PageBackdropRules.Opaque)", "new Color(0.07f, 0.08f, 0.11f, 0.97f)")),
           _comment_in(BA, "        private static void DrawLinks()"))
