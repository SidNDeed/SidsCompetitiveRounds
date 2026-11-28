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
ESC_RULE = "internal static EscapeTarget EscapeCloses(EscapeTarget open)"   # FIX2 M5: the set of open surfaces
ESC_OPEN = "private static EscapeTarget EscapeOpen()"


def _windows_close(src):
    # FIX2 H1: the one list is NativeUI.PageSurfaces, which ClosePageWindows closes
    _once(_body(src[NU], CLOSE_WINDOWS), "PageSurfaces.CloseAll(")
    _once(_code(src[NU]), ".Add(\"bans windows\", BanAdminUI.CloseWindows)")
    calls = {f: _code(t).count("BanAdminUI.CloseWindows()") for f, t in _plugin(src) if "BanAdminUI.CloseWindows()" in _code(t)}
    assert calls == {CU: 1}, "the windows are closed outside the one list: %r" % calls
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
               lambda s: _replace(s, NU, "            .Add(\"bans windows\", BanAdminUI.CloseWindows)\n", "")),
            _m("M-F5-9 a caller with a list of its own", lambda s: _replace(s, NA, "            if (page != adminPage) ClosePageWindows();",
                                                                           "            if (page != adminPage) BanAdminUI.CloseWindows();"))):
        _check(_windows_close, mutation, _comment_in(NA, "            adminPage = page;"))


def _escape(src):
    consume = _body(src[CU], CONSUME)
    # FIX2 M5: the rule reads the set EscapeOpen builds; Tick reads Escape once
    _order(consume, "switch (OverlayRules.EscapeCloses(EscapeOpen()))",
           "case EscapeTarget.Capture: Keybinds.CancelCapture(\"escape\"); return true;",
           "case EscapeTarget.BanWindow: BanAdminUI.CloseWindows(); return true;", "return false;")
    _order(_body(src[CU], ESC_OPEN), "Esc(Keybinds.KeybindCaptureActive, EscapeTarget.Capture)",
           "Esc(artistPickerOpen, EscapeTarget.ArtistPicker)", "Esc(confirmOpen, EscapeTarget.Confirm)",
           "Esc(playerSearchOpen, EscapeTarget.PlayerSearch)", "Esc(artistPromptOpen, EscapeTarget.ArtistInput)",
           "Esc(BanAdminUI.AnyOpen, EscapeTarget.BanWindow)")
    for flag in ("artistPickerOpen", "confirmOpen", "playerSearchOpen", "artistPromptOpen"):
        assert len(re.findall(r"\bif\s*\(\s*%s\s*\)" % flag, consume)) == 0, "a branch of its own beside the rule: " + flag
    _once(consume, "OverlayRules.EscapeCloses(")
    tick = _body(src[NU], TICK)
    _once(tick, "EscDown()")
    _in(tick, "if(EscDown()){EscConsumedFrame=Time.frameCount;bool took=false;try{took=CompetitiveUI.ConsumePromptEscape();}catch{}"
              "if(!took)Close();return;}")
    rule = _body(src[OR], ESC_RULE)
    _order(rule, "if (On(open, EscapeTarget.Capture)) return EscapeTarget.Capture;",
           "if (On(open, EscapeTarget.BanWindow)) return EscapeTarget.BanWindow;", "return EscapeTarget.None;")


def test_f5_escape_with_a_bans_window_open_closes_the_window_alone_by_the_one_rule():
    for mutation in (
            _m("M-F5-10 the Escape rule no longer hears the Bans windows",
               lambda s: _replace(s, CU, "Esc(BanAdminUI.AnyOpen, EscapeTarget.BanWindow)", "Esc(false, EscapeTarget.BanWindow)")),
            _m("M-F5-11 the rule's answer for the windows closes nothing",
               lambda s: _replace(s, CU, "case EscapeTarget.BanWindow: BanAdminUI.CloseWindows(); return true;", "case EscapeTarget.BanWindow: return false;")),
            _m("M-F5-12 the page's Escape asks no prompt first",
               lambda s: _replace(s, NU, "bool took=false;try{took=CompetitiveUI.ConsumePromptEscape();}catch{}if(!took)Close();",
                                  "bool took=false;if(!took)Close();"))):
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


# == F1: authority and the admin data belong to the identity they were answered for ==
#
# The census rule (the same as the fold's sweep, fold4fix/admin_census.py):
# REQUESTS are the static methods of ApiClient whose body names an admin or
# moderator route (a literal, or a path constant of AdminModel or BanRules) and
# starts a request; READS are those among them that ask by GetRequest. The admin
# FIELDS are, in ApiClient, every static field such a method's body assigns and,
# in each surface file, every static field of that file assigned inside the
# arguments of a call of such a method. Each one is dropped in its file's drop,
# and ApiClient.DropAuthorityData, the one drop, calls every surface's.
AC, GSW, PRU = "ApiClient.cs", "GameStateWatcher.cs", "PlayerReportUI.cs"
ROUTE = re.compile(r"/api/v1/admin/|/api/v1/chat/moderate/|/api/v1/bug-reports[?/]|AdminModel\.\w+Path|BanRules\.Path\w+|\{baseUrl\}\{path\}")
SEND = re.compile(r"\b(?:GetRequest|PostRequest|PostRequestWithRetry|FetchAdminRead)\(")
HEAD = re.compile(r"^[ \t]+(?:(?:public|internal|private|protected)\s+)?static\s+(?!class\b)[\w.<>\[\], ]+?\s(\w+)\s*\([^;{]*\)\s*\{", re.M)
ASSIGN = re.compile(r"(?<![\w.])(\w+)\s*(?:\[[^\]]*\]\s*)?(?:=(?![=>])|\+\+|--|\+=|-=|\|=|&=)|(?:\+\+|--)(\w+)\b"
                    r"|(?<![\w.])(\w+)\.(?:Clear|Add|AddRange|Insert|Remove|RemoveAt|Begin|End|Reset)\(")
DECL = re.compile(r"\bstatic\s+(?:(?:readonly|volatile)\s+)*[\w.]+(?:<[^;(){}]*?>)?(?:\[\])*\??\s+(\w+)\s*(=>|=|;|,|\{)")
SURFACES = (NA, NU, BA, PRU, CU)
# each file's drop (NativeUI is one partial class: its admin pages' drop stands in NativeUI.Admin.cs)
DROPS = {AC: "internal static void DropAuthorityData()", NA: "internal static void DropAdminData()", NU: "internal static void DropAdminData()",
         BA: "private static void Drop()", PRU: "internal static void DropAdminData()", CU: "internal static void DropAdminData()"}
DROP_FILE = {NU: NA}
FLAGS = {"IsAdmin", "IsChatModerator"}   # set by the status answer: held by the flags' own claims below
_MEMO = {}
_MEMO_ORDER = []


def _cached(kind, text, fn):
    """fn(text), kept for the last few texts of each kind (a mutant changes one file; the rest are hits)."""
    key = (kind, text)
    if key in _MEMO:
        return _MEMO[key]
    v = fn(text)
    _MEMO[key] = v
    _MEMO_ORDER.append(key)
    if len(_MEMO_ORDER) > 400:
        _MEMO.pop(_MEMO_ORDER.pop(0), None)
    return v


_code_raw = _code


def _code(text):   # noqa: F811  (the same function, kept per text)
    return _cached("code", text, _code_raw)


def _masked_raw(text):
    from _source_claims import _masked
    m = _masked(text)
    assert len(m) == len(text)
    return m


def _masked_of(text):
    return _cached("masked", text, _masked_raw)


def _close(m, i, o="{", c="}"):
    d = 0
    for j in range(i, len(m)):
        if m[j] == o:
            d += 1
        elif m[j] == c:
            d -= 1
            if d == 0:
                return j + 1
    raise AssertionError("unbalanced block at %d" % i)


def _methods(text):
    """name -> [(the body as written, the body masked)], the spans found on the masked text."""
    key = ("methods", text)
    if key not in _MEMO:
        m = _masked_of(text)
        out = {}
        for mo in HEAD.finditer(m):
            ob = mo.end() - 1
            e = _close(m, ob)
            out.setdefault(mo.group(1), []).append((text[ob:e], m[ob:e]))
        _MEMO[key] = out
    return _MEMO[key]


def _statics(text):
    key = ("statics", text)
    if key not in _MEMO:
        m = _masked_of(text)
        names = set()
        for mo in DECL.finditer(m):
            names.add(mo.group(1))
            if mo.group(2) not in ("=", ","):
                continue
            d, i, piece, pieces = 0, mo.end() - (1 if mo.group(2) == "," else 0), "", []
            while i < len(m) and not (m[i] == ";" and d <= 0):
                ch = m[i]
                d += 1 if ch in "([{<" else -1 if ch in ")]}>" else 0
                if ch == "," and d == 0:
                    pieces.append(piece)
                    piece = ""
                else:
                    piece += ch
                i += 1
            pieces.append(piece)
            for p in pieces[1:]:
                mm = re.match(r"\s*(\w+)\s*(?:=|$)", p)
                if mm:
                    names.add(mm.group(1))
        _MEMO[key] = names
    return _MEMO[key]


def _assigned(span, pool):
    got = set()
    for mo in ASSIGN.finditer(span):
        n = mo.group(1) or mo.group(2) or mo.group(3)
        if n in pool:
            got.add(n)
    return got


def _requests(src):
    """(every request method, the reads among them) of ApiClient."""
    reqs, reads = set(), set()
    for name, bodies in _methods(src[AC]).items():
        for orig, masked in bodies:
            if ROUTE.search(orig) and SEND.search(masked):
                reqs.add(name)
                if "GetRequest(" in masked:
                    reads.add(name)
    return reqs, reads


def _admin_fields(src):
    """file -> the admin fields the census finds there."""
    reqs, _ = _requests(src)
    out = {}
    pool = _statics(src[AC])
    got = set()
    for name in reqs:
        for _, masked in _methods(src[AC])[name]:
            got |= _assigned(masked, pool)
    out[AC] = got - FLAGS
    for f in SURFACES:
        m = _masked_of(src[f])
        pool_f = _statics(src[f])
        got = set()
        for name in reqs:
            for mo in re.finditer(r"ApiClient\." + name + r"\(", m):
                got |= _assigned(m[mo.end() - 1:_close(m, mo.end() - 1, "(", ")")], pool_f)
        out[f] = got
    return out


def _drop_body(src, f):
    return _masked_of(src[DROP_FILE.get(f, f)])[slice(*_drop_span(src, f))]


def _drop_span(src, f):
    t = src[DROP_FILE.get(f, f)]
    i = t.index(DROPS[f])
    ob = _masked_of(t).index("{", i)
    return ob, _close(_masked_of(t), ob)


def _census(src):
    fields = _admin_fields(src)
    reqs, reads = _requests(src)
    # the rule finds what it must (a rule that finds nothing holds nothing)
    _in(" ".join(sorted(reads)), "CheckAdminStatus", "FetchBannedUsers", "FetchAdminRead", "FetchChatMutes", "FetchPlayerReports", "FetchBanLinks")
    assert len(reads) >= 18 and len(fields[AC]) >= 20 and len(fields[NA]) >= 15, (len(reads), {f: len(v) for f, v in fields.items()})
    for f, names in fields.items():
        pool = _statics(src[DROP_FILE.get(f, f)])
        dropped = _assigned(_drop_body(src, f), pool)
        missing = sorted(names - dropped)
        assert not missing, "%s: admin fields the drop (%s) does not drop: %s" % (f, DROPS[f], ", ".join(missing))
    # one drop: ApiClient's calls every surface's, and nothing else calls them
    one = _drop_body(src, AC)
    _order(one, "_authorityEpoch++;", "NativeUI.DropAdminData();", "BanAdminUI.DropAll();", "PlayerReportUI.DropAdminData();",
           "CompetitiveUI.DropAdminData();", "NativeUI.FollowAuthority();")
    calls = {}
    for f, t in _plugin(src):
        c = _code(t)
        for name in ("DropAdminData()", "DropAll()", "DropAuthorityData()"):
            # the literal first: the pattern's optional qualifier tries every position of a large file
            calls[(f, name)] = len(re.findall(r"(?<![\w])(?:\w+\.)?" + re.escape(name) + r"\s*;", c)) if name in c else 0
    for name in ("DropAdminData()", "DropAll()"):
        where = {f: n for (f, nm), n in calls.items() if nm == name and n}
        # FIX2 H1: CompetitiveUI and PlayerReportUI also drop at a departure from a page, from
        # their own ClosePageSurfaces (a closer of NativeUI.PageSurfaces) and nowhere else
        assert where == ({AC: 3, CU: 1, PRU: 1} if name == "DropAdminData()" else {AC: 1}), (name, where)
    for f in (CU, PRU):
        _once(_body(src[f], "internal static void ClosePageSurfaces()"), "DropAdminData();")
    assert {f: n for (f, nm), n in calls.items() if nm == "DropAuthorityData()" and n} == {AC: 2}, "DropAuthorityData has callers besides the two"
    _once(_body(src[AC], "internal static void OnLocalIdentityChanged()"), "DropAuthorityData();")
    _once(_body(src[AC], "private static void SetAuthority(bool admin, bool chatModerator)"), "if (lost) DropAuthorityData();")
    _once(_body(src[BA], "internal static void DropAll()"), "Drop();")


def _drop_line_mutants(src):
    """One mutant per admin field the census finds: that field's statement taken out of its drop."""
    out = []
    for f, names in sorted(_admin_fields(src).items()):
        tf = DROP_FILE.get(f, f)
        a, b = _drop_span(src, f)
        block = src[tf][a:b]
        for n in sorted(names):
            lines = [ln for ln in block.splitlines(True) if re.match(r"\s*" + re.escape(n) + r"(?:\s*(?:=|\+\+)|\.(?:Clear|End)\()", ln)]
            assert len(lines) == 1, (f, n, lines)
            out.append(_m("M-F1-d %s %s dropped no more" % (tf, n),
                          lambda s, tf=tf, f=f, ln=lines[0]: _replace_within(s, tf, DROPS[f], ln, "")))
    return out


def test_f1_every_field_an_admin_or_moderator_route_fills_is_dropped_by_the_one_drop():
    for mut in _drop_line_mutants(_tree()):
        _check(_census, mut, _comment_in(AC, "        internal static void DropAuthorityData()"))
    _check(_census, _m("M-F1-d0 the ban windows' drop no longer called", _drop(AC, "            try { BanAdminUI.DropAll(); } catch (Exception ex) { Plugin.Log?.LogWarning(\"[ADMIN] the ban windows' drop failed: \" + ex.GetType().Name); }\n")),
           _comment_in(AC, "        internal static void DropAuthorityData()"))
    _check(_census, _m("M-F1-d00 the report viewer's drop no longer called", _drop(AC, "            try { PlayerReportUI.DropAdminData(); } catch (Exception ex) { Plugin.Log?.LogWarning(\"[ADMIN] the report viewer's drop failed: \" + ex.GetType().Name); }\n")),
           _comment_in(AC, "        internal static void DropAuthorityData()"))
    _check(_census, _m("M-F1-d01 a second caller keeps a drop of its own",
                       lambda s: _replace(s, NA, "        internal static void FollowAuthority()\n        {\n", "        internal static void FollowAuthority()\n        {\n            DropAdminData();\n")),
           _comment_in(AC, "        internal static void DropAuthorityData()"))


def _flags(src):
    hook = _body(src[AC], "internal static void OnLocalIdentityChanged()")
    _order(hook, "IsAdmin = false;", "IsChatModerator = false;", "DropAuthorityData();")
    st = _body(src[AC], "private static void SetAuthority(bool admin, bool chatModerator)")
    # CLIENT-FOLD-6 FIX 1B R6c: a gained flag is followed; the same flags again follow nothing
    _order(st, "bool lost = (IsAdmin && !admin) || (IsChatModerator && !chatModerator);",
           "bool changed = IsAdmin != admin || IsChatModerator != chatModerator;", "IsAdmin = admin;",
           "IsChatModerator = chatModerator;", "if (lost) DropAuthorityData();", "else if (changed) NativeUI.FollowAuthority();",
           "else NativeUI.MarkDirty();")
    # the flags have no writer but these two and the empty-id branch of the status request
    for f, t in _plugin(src):
        c = _code(t)
        n = len(re.findall(r"(?<![\w.])(?:IsAdmin|IsChatModerator)\s*=(?!=)", c))
        assert n == (4 if f == AC else 0), (f, n)
    _in(_body(src[AC], "public static void CheckAdminStatus(string steamId, Action<bool> callback = null)"),
        "{ SetAuthority(false, false); callback?.Invoke(false); return; }", "SetAuthority(admin, chatMod || admin);")


def test_f1_both_flags_go_false_at_the_identity_hook_and_a_flags_loss_drops_the_admin_data():
    ctl = _comment_in(AC, "        private static void SetAuthority(bool admin, bool chatModerator)")
    _check(_flags, _m("M-F1-r1 the admin flag kept at the identity hook",
                      lambda s: _replace(s, AC, "            IsAdmin = false;\n            IsChatModerator = false;\n", "            IsChatModerator = false;\n")), ctl)
    _check(_flags, _m("M-F1-r2 the moderator flag kept at the identity hook",
                      lambda s: _replace(s, AC, "            IsChatModerator = false;\n            DropAuthorityData();\n", "            DropAuthorityData();\n")), ctl)
    _check(_flags, _m("M-F1-l1 a flag's loss drops nothing", lambda s: _replace(s, AC, "            if (lost) DropAuthorityData();\n", "            if (lost) { }\n")), ctl)


def _ask(src):
    hook = _body(src[GSW], "private static void NoteIdentityTransition(string prevId, string newId)")
    i = hook.index("if (_identityRefetchPending && newResolved)")
    _in(hook[i:], "try { ApiClient.AskAuthorityOnce(newId); } catch { }")
    once = _body(src[AC], "internal static void AskAuthorityOnce(string steamId)")
    _order(once, "if (_authorityAskedIn == _authorityEpoch) return;", "_authorityAskedIn = _authorityEpoch;", "CheckAdminStatus(steamId);")
    callers = {f: len(re.findall(r"\bCheckAdminStatus\(", _code(t))) for f, t in _plugin(src)}
    assert {f: n for f, n in callers.items() if n} == {AC: 2}, callers   # its definition and AskAuthorityOnce
    _in(_code(src[PL]), "try { ApiClient.AskAuthorityOnce(sid); } catch { }")


def test_f1_the_status_is_asked_again_once_for_a_resolved_new_identity():
    ctl = _comment_in(AC, "        internal static void AskAuthorityOnce(string steamId)")
    _check(_ask, _m("M-F1-a1 the second asking removed", _drop(GSW, "                try { ApiClient.AskAuthorityOnce(newId); } catch { }\n")), ctl)
    _check(_ask, _m("M-F1-a2 the status asked at every call, not once", _drop(AC, "            _authorityAskedIn = _authorityEpoch;\n")), ctl)
    _check(_ask, _m("M-F1-a3 the start asks the status past the once rule",
                    lambda s: _replace(s, PL, "try { ApiClient.AskAuthorityOnce(sid); } catch { }", "try { ApiClient.CheckAdminStatus(sid); } catch { }")), ctl)


def _epoch(src):
    w = _body(src[AC], "private static Action<bool, string> UnderSameAuthority(Action<bool, string> answer)")
    # FIX2 H2: the compare is the pure rule AuthorityRules.Under (OverlayRules.cs)
    _order(w, "int sent = _authorityEpoch;", "return AuthorityRules.Under(() => _authorityEpoch, sent, answer,")
    _in(_body(src["OverlayRules.cs"], "internal static Action<bool, string> Under("), "if (sent == current()) answer(ok, body);")
    _order(_drop_body(src, AC), "_authorityEpoch++;")
    _, reads = _requests(src)
    for name in sorted(reads):
        for orig, masked in _methods(src[AC])[name]:
            i = masked.index("GetRequest(")
            d, j, commas = 0, i + len("GetRequest("), []
            while d >= 0:
                ch = masked[j]
                d += 1 if ch in "([{" else -1 if ch in ")]}" else 0
                if ch == "," and d == 0:
                    commas.append(j)
                j += 1
            assert masked[commas[0] + 1:].lstrip().startswith("UnderSameAuthority("), "%s: its answer is taken under any epoch" % name


def test_f1_every_admin_or_moderator_answer_is_taken_only_under_the_epoch_it_was_sent_under():
    src = _tree()
    _, reads = _requests(src)
    ctl = _comment_in(AC, "        private static Action<bool, string> UnderSameAuthority(Action<bool, string> answer)")
    _check(_epoch, _m("M-F1-e0 the epoch compare removed", lambda s: _replace(s, "OverlayRules.cs", "if (sent == current()) answer(ok, body);", "answer(ok, body);")), ctl)
    _check(_epoch, _m("M-F1-e00 the drop advances no epoch", _drop(AC, "            _authorityEpoch++;\n")), ctl)
    for name in sorted(reads):
        sig = [ln.strip() for ln in src[AC].splitlines() if re.match(r"\s+(?:public|internal|private) static [^=;]*\b" + name + r"\s*\(", ln)]
        assert len(sig) == 1, (name, sig)
        tag = "M-F1-e-status the status answer's epoch compare removed" if name == "CheckAdminStatus" else "M-F1-e %s's epoch compare removed" % name
        _check(_epoch, _m(tag, lambda s, sg=sig[0]: _replace_within(s, AC, sg, "UnderSameAuthority(", "(")), ctl)
    # the frames' coroutine stops at an answer of an earlier epoch instead of asking again
    _check(lambda s: _in(_body(s[AC], "private static IEnumerator FetchCosmeticFramesSequential("), "UnderSameAuthority((o, r) => { answered = true; ok = o; body = r; })",
                         "if (!answered) yield break;"),
           _m("M-F1-e-frames the frames go on after a dropped answer", _drop(AC, "                    if (!answered) yield break;   // F1: an answer of an earlier authority epoch ends the reads\n")), ctl)


def _follow(src):
    _order(_drop_body(src, AC), "NativeUI.FollowAuthority();")
    fo = _body(src[NA], "internal static void FollowAuthority()")
    _order(fo, "if (!CanModerateChat)", "ClosePageWindows();", "if (currentTab == 6)", "if (groupButtons != null) SwitchTab(TAB_HOME);",
           "else currentTab = TAB_HOME;", "UpdateTabBarVisual();", "ApplyAdminPanelScope();")
    _in(_body(src[NA], "internal static void DropAdminData()"), "ClearAdminPages();")


def test_f1_the_ui_follows_the_flags_in_the_same_tick():
    ctl = _comment_in(NA, "        internal static void FollowAuthority()")
    _check(_follow, _m("M-F1-u1 the drop leaves the UI as it was", lambda s: _replace(s, AC, "            NativeUI.FollowAuthority();\n        }", "        }")), ctl)
    _check(_follow, _m("M-F1-u2 the windows stay over a page without authority", _replace_fn(NA, "internal static void FollowAuthority()", "                    ClosePageWindows();\n", "")), ctl)
    _check(_follow, _m("M-F1-u3 the admin tab stays open without authority",
                       lambda s: _replace(s, NA, "if (groupButtons != null) SwitchTab(TAB_HOME);", "if (groupButtons != null) { }")), ctl)
    _check(_follow, _m("M-F1-u4 the tab bar keeps the admin slot", _replace_fn(NA, "internal static void FollowAuthority()", "                UpdateTabBarVisual();\n", "")), ctl)
    _check(_follow, _m("M-F1-u5 the admin pages built for the old identity stay",
                       _replace_fn(NA, "internal static void DropAdminData()", "            ClearAdminPages();\n", "")), ctl)


def _replace_fn(fname, sig, old, new):
    return lambda s: _replace_within(s, fname, sig, old, new)


def _writers(src):
    m = _code(src[GSW])
    at = [mo.start() for mo in re.finditer(r"(?<![\w.])localSteamId\s*=(?!=)", m)]
    decl = m.index('private static string localSteamId = "";')
    at = [a for a in at if not (decl <= a < decl + 60)]
    assert len(at) == 3, "the writers of the local identity: %d, not the three of IdentifyLocalPlayer" % len(at)
    ident = _body(src[GSW], "private static void IdentifyLocalPlayer()")
    for a in at:
        seg = m[a:m.index("}", a)]
        assert seg in ident, "a writer of the local identity outside IdentifyLocalPlayer"
        _in(seg, "NoteIdentityTransition(prevId, localSteamId);")
    for f, t in _plugin(src):
        if f != GSW:
            assert not re.search(r"(?<![\w])localSteamId\s*=(?!=)", _code(t)), f + " writes the local identity"
    hook = _body(src[GSW], "private static void NoteIdentityTransition(string prevId, string newId)")
    assert hook.count("ApiClient.OnLocalIdentityChanged();") == 2, "both edges (a change and the first resolution) reach the hook"


def test_f1_every_writer_of_the_local_identity_reaches_the_identity_hook():
    ctl = _comment_in(GSW, "        private static void IdentifyLocalPlayer()")
    _check(_writers, _m("M-F1-w1 the Photon writer skips the hook",
                        lambda s: _replace(s, GSW, "                localDisplayName = CleanPlayerName(PhotonNetwork.LocalPlayer?.NickName ?? \"Unknown\");\n                NoteIdentityTransition(prevId, localSteamId);\n",
                                           "                localDisplayName = CleanPlayerName(PhotonNetwork.LocalPlayer?.NickName ?? \"Unknown\");\n")), ctl)
    _check(_writers, _m("M-F1-w2 the first resolution reaches no hook",
                        lambda s: _replace(s, GSW, "                try { ApiClient.OnLocalIdentityChanged(); } catch { }\n                try { PlayerCardsUI.OnIdentityChanged(); } catch { }\n                _identityRefetchPending = true;\n",
                                           "                try { PlayerCardsUI.OnIdentityChanged(); } catch { }\n                _identityRefetchPending = true;\n")), ctl)


# == F3: no private text in the log file ==============================================
#
# The class, bound by function: every admin or moderator request of ApiClient (the
# census rule of F1) and the opponent's ban check; in NativeUI.cs and CompetitiveUI.cs
# every function that calls such a request; and the admin files whole. A log call's
# argument names no answer body, no row text and no other account's id; it may hold
# the outcome note (ApiClient.AnswerNote: status and length) and a body's length.
LOG = re.compile(r"\bLog\.Log(?:Info|Warning|Error|Debug|Message)\(")
TOKENS = re.compile(r"\b(?:body|resp|response|text|Trunc120|targetSteamId|artistSteamId|steam_id|display_name|displayName|pname|ban_reason"
                    r"|reason|Reason|details|Details|region|Region|Place|label)\b")
ALLOWED = re.compile(r"AnswerNote\([^()]*\)|\(\s*(?:body|resp|response)\s*\?\?\s*\"\"\s*\)\.Length|\bStatusOf\(\s*(?:body|resp|response)\s*\)")
WHOLE = ("NativeUI.Admin.cs", "BanAdminUI.cs", "BanListRules.cs", "AdminModel.cs", "AdminPageRules.cs", "BanRules.cs", PRU)


def _log_args(orig, masked):
    """Each log call's argument: its code (string contents blanked) and the holes of its interpolated strings."""
    out = []
    for mo in LOG.finditer(masked):
        a, b = mo.end() - 1, _close(masked, mo.end() - 1, "(", ")")
        code, text = masked[a:b], orig[a:b]
        holes = " ".join(re.findall(r"(?<!\{)\{([^{}\"]+)\}", text)) if '$"' in text else ""
        out.append((text.strip()[:110], ALLOWED.sub(" ", code + " " + holes)))
    return out


def _class_spans(src):
    """(file, function, the body as written, the body masked) of every span of the class."""
    reqs, _ = _requests(src)
    spans = []
    for name, bodies in _methods(src[AC]).items():
        if name in reqs or name == "CheckOpponentRanked":
            spans += [(AC, name, o, m) for o, m in bodies]
    calls = re.compile(r"ApiClient\.(?:" + "|".join(sorted(reqs)) + r")\(")
    for f in (NU, CU):
        for name, bodies in _methods(src[f]).items():
            spans += [(f, name, o, m) for o, m in bodies if calls.search(m)]
    for f in WHOLE:
        spans.append((f, "(whole file)", src[f], _masked_of(src[f])))
    return spans


def _logs_clean(src):
    seen = 0
    for f, name, orig, masked in _class_spans(src):
        for shown, arg in _log_args(orig, masked):
            seen += 1
            hit = TOKENS.search(arg)
            assert not hit, "%s %s: a log line names %r: %s" % (f, name, hit.group(0), shown)
            if f == AC:
                assert "ex.Message" not in arg, "%s %s: a parse error's message stands in the log: %s" % (f, name, shown)
    assert seen >= 60, "the class holds %d log calls: the rule finds too little" % seen


def test_f3_no_admin_or_ban_log_line_holds_an_answer_body_a_row_text_or_another_accounts_id():
    ctl = _comment_in(AC, "        internal static string AnswerNote(bool ok, string answer)")
    _check(_logs_clean, _m("M-F3-c1 one answer body back in one log line",
                           lambda s: _replace(s, AC, 'Plugin.Log.LogWarning("[ADMIN] bans fetch " + AnswerNote(false, body));', 'Plugin.Log.LogWarning($"[ADMIN] bans fetch failed: {body}");')), ctl)
    _check(_logs_clean, _m("M-F3-c2 another account's id back in a ban line",
                           lambda s: _replace(s, NU, 'Plugin.Log.LogInfo("[ADMIN] unban: " + ApiClient.AnswerNote(ok, resp));', 'Plugin.Log.LogInfo("[ADMIN] unban " + targetSteamId + ": " + ApiClient.AnswerNote(ok, resp));')), ctl)
    _check(_logs_clean, _m("M-F3-c3 the opponent's ban reason back",
                           lambda s: _replace(s, AC, 'Plugin.Log.LogWarning("[BAN] the opponent is mod-banned — leaving match");', 'Plugin.Log.LogWarning($"[BAN] the opponent is mod-banned ({data.ban_reason}) — leaving match");')), ctl)
    _check(_logs_clean, _m("M-F3-c4 a parse error's message back in an admin read",
                           lambda s: _replace(s, AC, 'Plugin.Log.LogWarning("[ADMIN] bans parse: " + ex.GetType().Name);', 'Plugin.Log.LogWarning("[ADMIN] bans parse: " + ex.Message);')), ctl)


def _lever(src):
    lb = _body(src[NU], "private static string DevLabelBefore(Transform tr)")
    _in(lb, "return tr.parent.GetChild(i - 1).gameObject.name;")
    for sig in ("private static string DevLabelBefore(Transform tr)", "internal static string DevPressButton(string name)",
                "private static string DevPressUnder(Transform root, string name)", "internal static string DevPressMenuRow(string name)"):
        b = _body(src[NU], sig)
        for word in ("GetButtonText", "GetTmpText", "GetText", ".text", "\"text\""):
            assert word not in b, "%s reads a control's shown text (%s)" % (sig, word)


def test_f3_the_press_lever_names_controls_by_object_name_alone():
    _check(_lever, _m("M-F3-a1 the label back in the lever's answer",
                      lambda s: _replace(s, NU, "            return tr.parent.GetChild(i - 1).gameObject.name;\n",
                                         "            var prev = tr.parent.GetChild(i - 1).gameObject;\n            return UIFactory.GetTmpText(UIFactory.GetButtonText(prev) as Component) ?? prev.name;\n")),
           _comment_in(NU, "        private static string DevLabelBefore(Transform tr)"))


def _marks(src):
    page = _body(src[NA], "private static GameObject BuildAdminPage(AdminMenuRules.Page page, bool full)")
    _order(page, 'var body = NewAdminBlock("APage" + page, adminPagesRoot, 6);', "body.AddComponent<AdminDataMark>();", "switch (page)")
    _in(_body(src[NA], "private static GameObject BuildAdminTab(Transform parent)"), "panel.AddComponent<AdminDataMark>();")
    # every admin page is made there and nowhere else
    pages = sum(len(re.findall(r'NewAdminBlock\("APage"', _code(t))) for f, t in _plugin(src))
    assert pages == 1, "admin pages are made in %d places" % pages
    one = _body(src["UiAudit.cs"], "private static void One(string word, Surface s)")
    _order(one, "GetComponentsInChildren<AdminDataMark>(true)", "UiAuditRules.Line(word, s.name, kind, path, plain, numbers, admin || allMarked)",
           "sayAs(kind, path, plain, numbers, UiAuditRules.UnderAny(path, marked))")
    _in(one, "UiAuditRules.UnderAny(texts[j].path, marked) || allMarked", "sayAs(\"DOUBLE\"")
    assert one.count("UiAuditRules.Line(") == 1, "an audit line is written past the rule"


def test_f3_every_admin_page_carries_the_mark_and_the_audit_writes_no_text_under_it():
    ctl = _comment_in(NA, "        private static GameObject BuildAdminPage(AdminMenuRules.Page page, bool full)")
    _check(_marks, _m("M-F3-b1 an admin page without its mark", _drop(NA, "            body.AddComponent<AdminDataMark>();   // F3: each admin page holds admin data\n")), ctl)
    _check(_marks, _m("M-F3-b2 the admin tab's panel without its mark", _drop(NA, "            panel.AddComponent<AdminDataMark>();   // F3: the audit writes no shown text of the admin tab\n")), ctl)
    _check(_marks, _m("M-F3-b3 the audit writes texts under the mark",
                      lambda s: _replace(s, "UiAudit.cs", "UiAuditRules.Line(word, s.name, kind, path, plain, numbers, admin || allMarked)", "UiAuditRules.Line(word, s.name, kind, path, plain, numbers)")), ctl)
    _check(_marks, _m("M-F3-b4 the overlapped text written under the mark",
                      lambda s: _replace(s, "UiAudit.cs", "UiAuditRules.UnderAny(texts[j].path, marked) || allMarked", "false")), ctl)


# == F4: every in-flight mark of the fold goes through the one helper ================
#
# Per mark: (file, mark, the function that sends the read, the function that shows it).
# The send begins the mark and the answer's first statement ends it by its generation;
# the drop clears it; what the page shows reads Busy and counts GaveUp as failed. The old
# bool or counter marks stand nowhere. The rule itself is held by value in the harness
# ("flight: ...", suite overlay).
FLIGHTS = (
    (NA, "adminOvMark", "private static void AskAdminOverview()", "private static AdminPageRules.ReadSays AdminOvRead()"),
    (NA, "adminLockMark", "private static void AskAdminLockdown()", "private static void FillAdminChat()"),
    (NA, "adminLogMark", "private static void AskAdminLog()", "private static bool AdminLogGaveUp"),
    (AC, "BannedUsersMark", "public static void FetchBannedUsers(string adminSteamId, Action<bool> callback = null)", "public static bool BannedUsersGaveUp"),
)
OLD_MARKS = re.compile(r"\b(?:adminOvFlight|adminLockFlight|adminLogFlight|adminLogSeq|BannedUsersReading)\b")


def _flight(src):
    for f, t in _plugin(src):
        hit = OLD_MARKS.search(_code(t))
        assert not hit, "%s: the old mark %s stands" % (f, hit.group(0))
    for f, mark, send, shown in FLIGHTS:
        code = _code(src[f])
        assert re.search(r"static readonly InFlightMark %s = new InFlightMark\(InFlightMark\.AdminReadSeconds\);" % mark, code), mark + ": not one helper"
        body = _body(src[f], send)
        _order(body, "int gen = %s.Begin(FlightHost.OfPlugin(), FlightHost.Now);" % mark, "(ok, ", "if (!%s.End(gen)) return;" % mark)
        lam = body[body.index("(ok, "):]
        first = lam[lam.index("{") + 1:].strip()
        assert first.startswith("if (!%s.End(gen)) return;" % mark), "%s: the answer does something before its generation is compared" % mark
        assert len(re.findall(r"\b%s\.End\(" % mark, code)) == 1, mark + ": ended at more than the answer"
        assert len(re.findall(r"\b%s\.Begin\(" % mark, code)) == 1, mark + ": begun at more than the send"
        drop = _body(src[AC if f == AC else NA], DROPS[f])
        _once(drop, "%s.Clear();" % mark)
        at = code.index(shown)
        assert ("%s.GaveUp(" % mark) in code[at:at + 600], mark + ": a mark given up is not counted as failed where it is shown"
    # the pages that show a read count a given-up read as failed, never as reading
    _in(_body(src[NA], "private static AdminPageRules.ReadSays AdminOvRead()"), "adminOvFailed || adminOvMark.GaveUp(now)")
    _in(_body(src[NA], "private static void FillAdminChat()"), "adminLockFailed || adminLockMark.GaveUp(lockNow)")
    _in(_code(src[NA]), "adminLogFailed || AdminLogGaveUp, adminLogCode, adminLog != null ? adminLog.Rows.Count : 0",
        "AdminPageRules.NoneWord(adminLog != null, AdminLogBusy, adminLogFailed || AdminLogGaveUp, adminLogCode)")
    _in(_body(src[NU], "private static void RefreshBannedTab()"), "bool failed = ApiClient.BannedUsersReadFailed || ApiClient.BannedUsersGaveUp;")
    fh = _code(src["FlightHost.cs"])
    _in(fh, "MonoBehaviour host = Plugin.Instance;", "return () => host == null;", "return Time.realtimeSinceStartup;")


def test_f4_every_in_flight_mark_records_its_host_and_generation_and_expires_by_its_bound():
    ctl = _comment_in(NA, "        private static void AskAdminOverview()")
    _check(_flight, _m("M-F4-s0 an old bool mark back",
                       lambda s: _replace(s, NA, "        private static bool adminOvFailed;\n", "        private static bool adminOvFlight, adminOvFailed;\n")), ctl)
    _check(_flight, _m("M-F4-sov the Overview's answer taken outside the mark",
                       lambda s: _replace(s, NA, "                if (!adminOvMark.End(gen)) return;   // F4: an older read's answer changes nothing\n", "")), ctl)
    _check(_flight, _m("M-F4-slock the lockdown's answer taken outside the mark",
                       lambda s: _replace(s, NA, "                if (!adminLockMark.End(gen)) return;   // F4: an older read's answer changes nothing\n", "")), ctl)
    _check(_flight, _m("M-F4-slog the log's answer taken outside the mark",
                       lambda s: _replace(s, NA, "                if (!adminLogMark.End(gen)) return;   // an answer to a question that was replaced changes nothing\n", "")), ctl)
    _check(_flight, _m("M-F4-sbans the bans list's answer taken outside the mark",
                       lambda s: _replace(s, AC, "                if (!BannedUsersMark.End(gen)) return;   // F4: a replaced read's answer changes nothing\n", "")), ctl)
    _check(_flight, _m("M-F4-gov a given-up Overview read says reading",
                       lambda s: _replace(s, NA, "adminOvFailed || adminOvMark.GaveUp(now)", "adminOvFailed")), ctl)
    _check(_flight, _m("M-F4-gbans a given-up bans read says reading",
                       lambda s: _replace(s, NU, "bool failed = ApiClient.BannedUsersReadFailed || ApiClient.BannedUsersGaveUp;", "bool failed = ApiClient.BannedUsersReadFailed;")), ctl)
    _check(_flight, _m("M-F4-host the host is not recorded",
                       lambda s: _replace(s, "FlightHost.cs", "return () => host == null;", "return () => false;")), ctl)


# == F7: the Bans heading is the one list caption ====================================

def _bans_head(src):
    body = _body(src[NU], "private static void RefreshBannedTab()")
    _order(body, "bool read = ApiClient.BannedUsersReadAt.HasValue;", "bool busy = ApiClient.BannedUsersBusy;",
           "UIFactory.SetTextRaw(txtAdminBansHdr, BanRules.BansHead(read, failed, busy, bans.Count, when));",
           "UIFactory.SetText(txtAdminBansRead, BanRules.ListReadText(busy, failed, when));")
    assert body.count("txtAdminBansHdr") == 1, "the heading is written past the one caption"
    writes = sum(len(re.findall(r"SetText(?:Raw)?\(txtAdminBansHdr,", _code(t))) for f, t in _plugin(src))
    assert writes == 1, "the heading is written in %d places" % writes
    head = _body(src["BanListRules.cs"], "internal static string BansHead(bool read, bool failed, bool underWay, int count, string when)")
    _in(head, 'AdminPageRules.ListHead(I18n.Tr("Banned Players"), AdminPageRules.Says(read, failed, underWay, count),')
    assert "ListHeading(" not in _code(src["BanListRules.cs"]), "the old heading stands"


def test_f7_the_bans_heading_follows_the_shared_list_caption_in_its_three_states():
    ctl = _comment_in(NU, "        private static void RefreshBannedTab()")
    _check(_bans_head, _m("M-F7-s1 the heading taken off the shared function",
                          lambda s: _replace(s, NU, "UIFactory.SetTextRaw(txtAdminBansHdr, BanRules.BansHead(read, failed, busy, bans.Count, when));",
                                             'UIFactory.SetTextRaw(txtAdminBansHdr, I18n.Tr("Banned Players") + " (" + bans.Count + ")");')), ctl)
    _check(_bans_head, _m("M-F7-s2 the failed arm removed from the heading",
                          lambda s: _replace(s, NU, "BanRules.BansHead(read, failed, busy, bans.Count, when)", "BanRules.BansHead(read, false, busy, bans.Count, when)")), ctl)


# == F8, F9, F10 g and h: the cut-text line ============================================
#
# The line's text is written in one place (Say), which also records what it says. It is
# written again whenever OverlayRules.TipRewrite says so (another cell, hidden, or a new
# text: held by value in the harness, "tip: ..."), at every show and at every fill of the
# cell it shows; a fill after which the cell shows all of its text hides the line. A cell
# gets the line only while the surface that owns the pointer owns it (the click gate's
# rule, ClickHandler.SurfaceOwns over InputSurfaceRules.Acts) and no profile card stands.
CT = "CutTip.cs"
TIP_SHOW = "private static void Show(object key, Cell c, Vector2 mouse)"
TIP_NOTE = "internal static void Note(object tmp, string shownRich, string name, string title)"
TIP_SAY = "private static void Say(string whole)"
TIP_TICK = "internal static void Tick()"


def _tip(src):
    say = _body(src[CT], TIP_SAY)
    _order(say, "shownText = whole;", 'UIFactory.SetTextRaw(line, "<b>" + whole.Replace("<", "(").Replace(">", ")") + "</b>");')
    code = _code(src[CT])
    assert code.count("SetTextRaw(") == 1 and code.count("Say(") == 3, "the line's text is written past Say"
    show = _body(src[CT], TIP_SHOW)
    _order(show, "if (OverlayRules.TipRewrite(ReferenceEquals(shownFor, key), panel.Visible, shownText, c.whole))", "shownFor = key;", "Say(c.whole);", "panel.Show();")
    note = _body(src[CT], TIP_NOTE)
    _order(note, "cells.Remove(tmp);", "if (ReferenceEquals(shownFor, tmp)) Hide();", "return;",
           "c.whole = name + ", "if (ReferenceEquals(shownFor, tmp) && line != null && OverlayRules.TipRewrite(true, panel != null && panel.Visible, shownText, c.whole))",
           "Say(c.whole);")
    _in(_body(src[CT], "internal static void Hide()"), "shownFor = null;", "shownText = null;")


def test_f8_the_cut_text_line_says_the_new_text_of_its_cell_at_once_or_hides():
    ctl = _comment_in(CT, "        " + TIP_SHOW)
    _check(_tip, _m("M-F10-g the line's text assignment removed",
                    lambda s: _replace(s, CT, '            UIFactory.SetTextRaw(line, "<b>" + whole.Replace("<", "(").Replace(">", ")") + "</b>");\n', "")), ctl)
    _check(_tip, _m("M-F10-h the line's content branch removed",
                    lambda s: _replace(s, CT, "            if (OverlayRules.TipRewrite(ReferenceEquals(shownFor, key), panel.Visible, shownText, c.whole))\n            {\n                shownFor = key;\n                Say(c.whole);\n            }\n",
                                       "            shownFor = key;\n")), ctl)
    _check(_tip, _m("M-F8-s1 a fill that fits leaves the line standing",
                    _drop(CT, "                if (ReferenceEquals(shownFor, tmp)) Hide();\n")), ctl)
    _check(_tip, _m("M-F8-s2 a fill with a new text leaves the old text on the line",
                    lambda s: _replace(s, CT, "            if (ReferenceEquals(shownFor, tmp) && line != null && OverlayRules.TipRewrite(true, panel != null && panel.Visible, shownText, c.whole))\n                Say(c.whole);\n", "")), ctl)
    _check(_tip, _m("M-F8-s3 the line forgets what it says",
                    lambda s: _replace(s, CT, "            shownText = whole;\n", "")), ctl)


def _tip_gate(src):
    tick = _body(src[CT], TIP_TICK)
    _order(tick, "if (cells.Count == 0 || ProfileCard.IsOpen) { Hide(); return; }",
           "if (!NativeUI.PointerOverActive(c.tmp.gameObject) || Masked(c.tmp.transform)) continue;",
           "if (!ClickHandler.SurfaceOwns(c.tmp.transform)) continue;", "Show(kv.Key, c, mouse);")
    owns = _body(src[NU], "internal static bool SurfaceOwns(Transform t)")
    _in(owns, "return t != null && OwnerAllows(t, false);")
    modal = _body(src[NU], "private bool ModalAllows()")
    _in(modal, "return OwnerAllows(transform, bypassModalBlock);")
    _in(_body(src[NU], "private static bool OwnerAllows(Transform t, bool bypass)"),
        "return InputSurfaceRules.Acts(ModalBlockInput, BypassSuspended, InputSurface.Under(t), bypass);")
    # the IMGUI windows (the ban windows, the report windows) and the utility popup are in the gate's input
    cu = _code(src[CU])
    _in(cu, "ClickHandler.ModalBlockInput = KeyboardInputOwnedByModal || Keybinds.CaptureOwnsInput;",
        "private static bool AnyModalOwnsInput => OtherModalOwnsInput || NativeUI.UtilityPopupOpen;")
    other = cu[cu.index("internal static bool OtherModalOwnsInput =>"):]
    assert other[:other.index(";")].split("=>", 1)[1].split()[0] == "BackdroplessModalOpen", "the backdrop-less windows are not in the gate's input"
    back = cu[cu.index("private static bool BackdroplessModalOpen =>"):]
    back = back[:back.index(";")]
    for term in ("BanAdminUI.AnyOpen", "PlayerReportUI.AnyOpen", "logViewerOpen", "flagEvidenceOpen"):
        assert re.search(r"\|\|\s*%s\b" % re.escape(term), back), term + " is not in the gate's input"


def test_f9_the_cut_text_line_shows_only_for_the_surface_that_owns_the_pointer():
    ctl = _comment_in(CT, "        " + TIP_TICK)
    _check(_tip_gate, _m("M-F9-1 the gate's call removed", _drop(CT, "                if (!ClickHandler.SurfaceOwns(c.tmp.transform)) continue;\n")), ctl)
    _check(_tip_gate, _m("M-F9-2 the gate answers yes for a cell under a window",
                         lambda s: _replace(s, NU, "return t != null && OwnerAllows(t, false);", "return t != null && OwnerAllows(t, true);")), ctl)
    _check(_tip_gate, _m("M-F9-3 the profile card's term removed",
                         lambda s: _replace(s, CT, "if (cells.Count == 0 || ProfileCard.IsOpen) { Hide(); return; }", "if (cells.Count == 0) { Hide(); return; }")), ctl)
    _check(_tip_gate, _m("M-F9-4 the ban windows out of the gate's input",
                         lambda s: _replace(s, CU, "            || BanAdminUI.AnyOpen\n", "\n")), ctl)



# == F11: each shown sentence of the ban and admin pages is one template ============
#
# In the class (BanListRules.cs, BanRules.cs, BanAdminUI.cs, NativeUI.Admin.cs,
# AdminPageRules.cs and the Bans rows of NativeUI.cs) no statement joins a translated
# part to another, or appends one to a text, with a separator that stands in code: a
# string literal with no letter in it (", ", " - ", " (", "  "). A translated part is an
# I18n call or a call of a function of the class that returns translated words. The
# sentence forms themselves are held by value in the harness ("sentences (F11): ...",
# suite ban), and every new key in each of the four catalogues ("catalogue <loc>: every
# text of the page has a row").
JOIN_FILES = ("BanListRules.cs", "BanRules.cs", BA, NA, "AdminPageRules.cs")
BAN_ROWS = ("private static void FillAdminBanRow(GameObject row, ApiClient.BannedUserEntry e)", "private static void RefreshBannedTab()")
TRANSLATED = re.compile(r"\bI18n\.Tr(?:F|C|CF)?\(|\b(?:HowText|ConnText|NameWord|NotRecorded|NoneSoFar|TimeLeftText|RegionText|LinksText"
                        r"|RouteMissingText|RowTimeLeft|AdminOf|ListNone|NothingWaits|NoneWord|ServerWord)\(")
LITERAL = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
LOCAL_TEXT = re.compile(r"\b(?:string|var)\s+(\w+)\s*=\s*([^;]*);")
# A function's head (statements split at braces, so a head stands alone): the locals a
# function holds are its own.
FUNC_HEAD = re.compile(r"^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|internal|private|protected|static|override|sealed)\s+)+"
                       r"[\w.<>\[\],? ]+?\s+\w+\s*\([^;]*\)\s*$")
# The row's first line is three fields, each in its own colour (the name, its word, the time
# left): a row of tags drawn side by side, not a sentence. It is the one place excused.
JOIN_EXCUSED = ("t.Word", "t.Left")
# Whole sentences one after another (". ") are not parts of one sentence.
SENTENCE_GAP = ". "


def _statements(orig, masked):
    at = 0
    for i, ch in enumerate(masked):
        if ch in ";{}":
            if i > at:
                yield orig[at:i], masked[at:i]
            at = i + 1


def _joins(src):
    spans = [(f, src[f]) for f in JOIN_FILES] + [(NU, _body(src[NU], sig)) for sig in BAN_ROWS]
    hits, seen = [], 0
    for f, text in spans:
        masked = _masked_of(text)
        # a local that holds a translated part counts as one where its function reads it
        # (string how = HowText(...); ... how + ", " + I18n.Tr(...))
        held = set()
        for o, m in _statements(text, masked):
            code = _code(o)
            if FUNC_HEAD.match(code):
                held = set()
                continue
            decl = LOCAL_TEXT.match(m.strip() + ";")
            parts = len(TRANSLATED.findall(m)) + sum(len(re.findall(r"(?<![\w.])%s\b" % n, m)) for n in held
                                                     if not (decl and decl.group(1) == n))
            if decl and TRANSLATED.search(decl.group(2)):
                held.add(decl.group(1))
            if "+" not in m or any(x in code for x in JOIN_EXCUSED):
                continue
            seps = [s for s in LITERAL.findall(code) if s and s != SENTENCE_GAP and not re.search(r"[A-Za-zÀ-￿{]", s)]
            if not seps or parts == 0:
                continue
            seen += 1
            if parts >= 2 or re.search(r"\+=", m):
                hits.append("%s: %s" % (f, " ".join(code.split())[:150]))
    assert not hits, "translated parts joined in code:\n  " + "\n  ".join(hits)
    assert seen >= 1, "the rule saw no statement with a translated part and a separator: it finds nothing"


def test_f11_no_shown_sentence_of_the_ban_and_admin_pages_joins_translated_parts():
    ctl = _comment_in("BanListRules.cs", "        internal static string LinkRowText(BanLink l, Func<string, string> flat, Func<string, string> date)")
    _check(_joins, _m("M-F11-s1 one join put back",
                      lambda s: _replace(s, "BanListRules.cs", "            if (at.Length > 0 && many) return I18n.TrF(\"{0}, last seen {1} ({2} different regions)\", region, at, e.Regions.Value);\n",
                                         "            if (at.Length > 0 && many) return region + \", \" + I18n.TrF(\"last seen {0}\", at) + \" (\" + I18n.TrF(\"{0} different regions\", e.Regions.Value) + \")\";\n")), ctl)
    _check(_joins, _m("M-F11-s2 a two-part join in the links window",
                      lambda s: _replace(s, "BanListRules.cs", "                default: return how;\n",
                                         "                default: return how + \", \" + I18n.Tr(\"on one day\");\n")), ctl)
    _check(_joins, _m("M-F11-s4 a join of two translated calls in one statement",
                      lambda s: _replace(s, "BanListRules.cs", "                default: return how;\n",
                                         "                default: return HowText(l.How, flat) + \", \" + I18n.Tr(\"on one day\");\n")), ctl)
    _check(_joins, _m("M-F11-s5 the version's mark joined again",
                      lambda s: _replace(s, "AdminPageRules.cs", "            return current ? I18n.TrF(\"{0} (current)\", v) : v;",
                                         "            return current ? v + \" \" + I18n.Tr(\"(current)\") : v;")), ctl)
    _check(_joins, _m("M-F11-s3 the label pair joined again",
                      lambda s: _replace(s, "BanListRules.cs", "            t.Place = I18n.TrF(\"Region: {0}     Linked accounts: {1}\", RegionText(e, flat, date), LinksText(e));",
                                         "            t.Place = I18n.TrF(\"Region: {0}\", RegionText(e, flat, date)) + \"     \" + I18n.TrF(\"Linked accounts: {0}\", LinksText(e));")), ctl)


# == F6: a page built under authority reads ==========================================
#
# The read of a page is asked in one place, AskAdminPage, per page kind; the place that
# BUILDS a page under authority asks it (so a status answer that arrives after the page
# was chosen, or F1's second asking, starts the first read and the Overview's minute
# timer, which AskAdminOverview sets, with no press); the two openers ask it only when
# the build did not.
SCOPE = "private static bool ApplyAdminPanelScope()"
ASK_PAGE = "private static void AskAdminPage(bool press = false)"   # FIX2 M7: a press always asks
PAGE_READS = (("Overview", "AskAdminOverview();"), ("Bans", "ApiClient.FetchBannedUsers(sid);"),
              ("Chat", "ApiClient.FetchChatMutes(sid); AskAdminLockdown();"),
              ("Reviews", "ApiClient.FetchFlaggedMatches(sid); ApiClient.FetchAdminRecentSeries(sid); ApiClient.FetchAdminQuarantine(sid);"),
              ("Log", "ReloadAdminLog();"), ("Server", "AskAdminServer();"))


def _built_reads(src):
    scope = _body(src[NA], SCOPE)
    _order(scope, "adminPages[page] = BuildAdminPage((AdminMenuRules.Page)page, full);", "built = adminPages[page] != null;",
           "if (built && full) AskAdminPage();", "return built;")
    _in(_body(src[NA], "private static void OpenAdminPage(int page)"), "if (!ApplyAdminPanelScope()) AskAdminPage();")
    _in(_body(src[NA], "private static void AdminTabOpened()"), "if (!ApplyAdminPanelScope() && ApiClient.IsAdmin) AskAdminPage();")
    ask = _body(src[NA], ASK_PAGE)
    for page, read in PAGE_READS:
        _in(ask, "case AdminMenuRules.Page.%s: %s break;" % (page, read))
    _in(_body(src[NA], "private static void AskAdminOverview()"), "adminOvAsked = Time.unscaledTime;")
    asked = len(re.findall(r"\bAskAdminPage\(\);", _code(src[NA])))
    # FIX2 M7: the build, the sub-tab and the tab ask as an opening; Refresh passes its press
    assert asked == 3, "AskAdminPage is asked in %d places" % asked
    _once(_body(src[NA], "private static void RefreshAdminData(bool press)"), "AskAdminPage(press);")


def test_f6_a_page_built_under_authority_starts_its_first_read_with_no_press():
    ctl = _comment_in(NA, "        " + SCOPE)
    _check(_built_reads, _m("M-F6-1 the asking removed from the build path", _drop(NA, "            if (built && full) AskAdminPage();\n")), ctl)
    _check(_built_reads, _m("M-F6-2 the page press asks nothing",
                            lambda s: _replace(s, NA, "            if (!ApplyAdminPanelScope()) AskAdminPage();   // a page it built has asked already (F6)\n", "            ApplyAdminPanelScope();\n")), ctl)
    _check(_built_reads, _m("M-F6-3 the tab's opening asks nothing",
                            lambda s: _replace(s, NA, "            if (!ApplyAdminPanelScope() && ApiClient.IsAdmin) AskAdminPage();\n", "            ApplyAdminPanelScope();\n")), ctl)
    for page, read in PAGE_READS:
        _check(_built_reads, _m("M-F6-p %s page reads nothing when built" % page,
                                (lambda pg, rd: lambda s: _replace(s, NA, "case AdminMenuRules.Page.%s: %s break;" % (pg, rd), "case AdminMenuRules.Page.%s: break;" % pg))(page, read)), ctl)
    _check(_built_reads, _m("M-F6-t the Overview's minute timer does not start",
                            _drop(NA, "            adminOvAsked = Time.unscaledTime;\n")), ctl)
