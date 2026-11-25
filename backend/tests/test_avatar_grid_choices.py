"""Ask 5, turn 2 (Sid's word of 25 Nov): the separate avatar presets page went;
the numbers 1 to 8 stand on the game's own preset grid of the main menu and the
three choices stand directly under it (AvatarGridControls.cs). What the client's
sources must say for it, each claim run three ways by _source_claims.py's
machinery: on the tree, on an in-memory mutation (red) and on an in-memory
control edit (green). The pure rules (the number, the step, the gate, the plate,
the QUIT row, the levers) are executed by the client rules harness, suite
"avatargrid", pinned case by case in test_client_rules_harness.py.
"""
import re

from _source_claims import CsParseError, _body, _check, _code, _replace, _replace_within, _tree  # noqa: F401  (_tree: mutants_claims.py)

GC, GR, AD, PL = "AvatarGridControls.cs", "AvatarGridRules.cs", "AvatarDefaults.cs", "Plugin.cs"
MR, MRR, NU = "MainMenuRows.cs", "MainMenuRowRules.cs", "NativeUI.cs"
NEW = (GC, GR, MR, MRR)
COMMENT = "            /* control edit */\n"

GRID = "internal static class AvatarGridControls"
PAINT_NUMBER = "private static void PaintNumber(CharacterCreatorPortrait p)"
PAINT_CHOICES = "private static void PaintChoices(List<CharacterCreatorPortrait> grid, AvatarSetting s, bool[] vanillaAllowed)"
STEP = "internal static bool Step(AvatarChoice kind)"
CLONE = "private static AvatarChoiceRow Clone(ListMenuButton template, AvatarChoice kind)"
HOLD = "private static void HoldWidths()"
ALL_VALUES = "internal static List<string> AllValues(AvatarChoice kind)"
TILE_DIGIT = "internal static string TileDigit(int slot)"
PRESET_LABEL = "internal static string PresetLabel(int v)"
PAINT_RINGS = "private static void PaintRings()"
MENU_PORTRAITS = "internal static List<CharacterCreatorPortrait> MenuPortraits()"
ROW = "internal sealed class AvatarChoiceRow : MonoBehaviour"
WATCH = "internal sealed class AvatarChoicesWatch : MonoBehaviour"
ON_CLICK = "private void OnClick()"
TICK_PRESS = "private void TickTestPress()"
TICK_OPEN_TAB = "private void TickTestOpenTab()"
DEV_OPEN = "internal static string DevOpenPresetPage()"
FIND_QUIT = "internal static ListMenuButton FindQuitRow(ListMenuButton[] all, ListMenuButton anchor)"
VAN_ALLOWED = "internal static bool[] VanillaAllowed()"
SET_VANILLA = "internal static void SetVanilla(int slot)"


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


def _plugin(src):
    return [(f, t) for f, t in src.items() if f.endswith(".cs") and "/" not in f]


# -- A2: the tile's number and the choice's number ------------------------------

def _one_number(src):
    _in(_body(src[GR], TILE_DIGIT), "int n = PresetNumber(slot);")
    _in(_body(src[AD], PRESET_LABEL), 'I18n.TrF("Preset {0}", AvatarGridRules.PresetNumber(v))')
    _in(_body(src[GC], PAINT_NUMBER, GRID), 'UIFactory.SetTextRaw(txt, "<b>" + AvatarGridRules.TileDigit(slot) + "</b>");')
    calls = sum(_code(t).count("AvatarGridRules.PresetNumber(") for _, t in _plugin(src))
    assert calls == 1, "the choice's number is made in %d places" % calls
    digits = sum(_code(t).count("AvatarGridRules.TileDigit(") for _, t in _plugin(src))
    assert digits == 2, "the tile's digit is made in %d places (the tile and the red line)" % digits
    for f in (GC, AD):
        assert not re.search(r"\bslot\s*\+\s*1\b|\bv\s*\+\s*1\b", _code(src[f])), "%s counts a preset by itself" % f


def test_a2_the_tiles_number_and_the_choices_number_come_from_one_function():
    for mutation in (
            lambda s: _replace(s, AD, "AvatarGridRules.PresetNumber(v))", "v + 1)"),
            lambda s: _replace(s, GR, "            int n = PresetNumber(slot);", "            int n = slot + 1;"),
            lambda s: _replace(s, GC, "AvatarGridRules.TileDigit(slot) + \"</b>\");", "(slot + 1).ToString() + \"</b>\");")):
        _check(_one_number, mutation, _comment_in(GC, "            plate.transform.SetAsLastSibling();"))


def _no_click(src):
    body = _body(src[GC], PAINT_NUMBER, GRID)
    _order(body, "plate = UIFactory.CreatePanel(NumberName, p.transform, plateColor, new Vector2(side, side));",
           "SetRaycast(plate, false);",
           'var txt = UIFactory.CreateText("Digit", plate.transform, "", font, digitColor, UIFactory.AlignMidCenter,',
           "raycastTarget: false);")
    for w in ("AddComponent", "onClick", "ClickHandler", "UIFactory.CreateButton(", "raycastTarget: true", "SetRaycast(plate, true)"):
        assert w not in body, "the number takes a click: " + w
    assert _body(src[GC], "private static void SetRaycast(GameObject go, bool on)", GRID).count(".SetValue(img, on)") == 1


def test_a2_the_number_takes_no_click():
    for mutation in (lambda s: _replace(s, GC, "SetRaycast(plate, false);", "SetRaycast(plate, true);"),
                     lambda s: _replace_within(s, GC, PAINT_NUMBER, "raycastTarget: false);", "raycastTarget: true);", GRID)):
        _check(_no_click, mutation, _comment_in(GC, "            plate.transform.SetAsLastSibling();"))


def _corner(src):
    body = _body(src[GC], PAINT_NUMBER, GRID)
    _in(body, "AvatarGridRules.Plate(tileH, out side, out font, out inset);",
        "rt.anchorMin = rt.anchorMax = rt.pivot = new Vector2(0f, 1f);",
        "rt.anchoredPosition = new Vector2(inset, -inset);",
        "ColorUtility.TryParseHtmlString(AvatarGridRules.PlateColor, out plateColor);",
        "ColorUtility.TryParseHtmlString(AvatarGridRules.DigitColor, out digitColor);")
    _order(body, "if (!plate.activeSelf) plate.SetActive(true);", "plate.transform.SetAsLastSibling();")
    # the digit is bold: its text carries the tag
    assert body.count('"<b>" + AvatarGridRules.TileDigit(slot) + "</b>"') == 1


def test_a2_every_tile_has_its_number_in_the_same_corner_over_the_ring():
    for mutation in (lambda s: _replace(s, GC, "rt.anchorMin = rt.anchorMax = rt.pivot = new Vector2(0f, 1f);",
                                        "rt.anchorMin = rt.anchorMax = rt.pivot = new Vector2(0.5f, 0.5f);"),
                     lambda s: _replace(s, GC, "            plate.transform.SetAsLastSibling();", "            plate.transform.SetAsFirstSibling();")):
        _check(_corner, mutation, _comment_in(GC, "            if (!plate.activeSelf) plate.SetActive(true);"))


def _with_the_rings(src):
    rings = _body(src[AD], PAINT_RINGS)
    _order(rings, "var grid = TickPortraits();", "if (grid == null || grid.Count == 0 || !grid[0].gameObject.activeInHierarchy) return;",
           "foreach (var p in grid)", "AvatarGridControls.Paint(grid, s, vanillaAllowed);")
    n = sum(_code(t).count("AvatarGridControls.Paint(") for _, t in _plugin(src))
    assert n == 1, "the grid's numbers and choices are painted from %d places" % n
    _in(_body(src[AD], MENU_PORTRAITS), ".Where(x => x.playerId == -1)")
    _in(_body(src[AD], "private static List<CharacterCreatorPortrait> TickPortraits()"), "g = MenuPortraits();")
    _in(_body(src[GC], PAINT_CHOICES, GRID), "watch.Grid = gridT;", "if (!choices.activeSelf) choices.SetActive(true);")
    _in(_body(src[GC], "private void LateUpdate()", WATCH),
        "if (Grid == null || !Grid.gameObject.activeInHierarchy) gameObject.SetActive(false);")


def test_a2_the_numbers_and_choices_come_and_go_with_the_rings_on_the_main_menus_grid_alone():
    for mutation in (lambda s: _replace(s, AD, "                    .Where(x => x.playerId == -1)\n", ""),
                     lambda s: _replace(s, GC, "            watch.Grid = gridT;\n", ""),
                     lambda s: _replace(s, AD, "            AvatarGridControls.Paint(grid, s, vanillaAllowed);\n", "")):
        _check(_with_the_rings, mutation, _comment_in(GC, "            if (!choices.activeSelf) choices.SetActive(true);"))


# -- A3: the three choices ----------------------------------------------------------

STEPS = {
    "auto": ("case AvatarChoice.Auto:", "AvatarDefaults.SetAuto(!s.Auto);"),
    "mod": ("case AvatarChoice.Modded:", "AvatarDefaults.SetModded(AvatarGridRules.NextChoice(s.Modded, AvatarDefaults.ModdedAllowed()));"),
    "van": ("case AvatarChoice.Vanilla:", "AvatarDefaults.SetVanilla(AvatarGridRules.NextChoice(s.Vanilla, AvatarDefaults.VanillaAllowed()));"),
}


def _writes(src):
    step = _body(src[GC], STEP, GRID)
    _order(step, "var s = AvatarDefaults.ReadSetting();", "switch (kind)")
    for case, call in STEPS.values():
        i = step.index(case)
        assert call in step[i:step.index("break;", i)], "the choice does not write what its settings row wrote: " + call
    _order(step, "switch (kind)", "AvatarDefaults.RepaintNow();", "return true;")
    _in(_body(src[AD], "internal static void RepaintNow()"), "PaintRings();")


def test_a3_each_choice_writes_what_its_settings_row_wrote_and_the_grid_follows_at_once():
    for mutation in (lambda s: _replace(s, GC, "AvatarDefaults.SetAuto(!s.Auto);", "AvatarDefaults.SetAuto(s.Auto);"),
                     lambda s: _replace(s, GC, "NextChoice(s.Modded, AvatarDefaults.ModdedAllowed())", "NextChoice(s.Vanilla, AvatarDefaults.ModdedAllowed())"),
                     lambda s: _replace(s, GC, "NextChoice(s.Vanilla, AvatarDefaults.VanillaAllowed())", "NextChoice(s.Vanilla, AvatarDefaults.ModdedAllowed())"),
                     lambda s: _replace(s, GC, "            AvatarDefaults.RepaintNow();\n", "")):
        _check(_writes, mutation, _comment_in(GC, "            var s = AvatarDefaults.ReadSetting();"))


def _vanilla_refusal(src):
    _in(_body(src[AD], VAN_ALLOWED), "for (int i = 0; i < a.Length; i++) a[i] = VanillaUsable(i);")
    _order(_body(src[AD], SET_VANILLA), "if (slot >= 0 && !VanillaUsable(slot)) return;", "Plugin.AvatarVanillaPreset.Value =")
    rings = _body(src[AD], PAINT_RINGS)
    _in(rings, "vanillaAllowed[i] = rules.Usable(i, AvatarFacing.Vanilla, faces, loader);")
    choices = _body(src[GC], PAINT_CHOICES, GRID)
    _order(choices, "if (!vanillaAllowed[i]) skipped.Add(AvatarGridRules.TileDigit(i));", "bool showRed = skipped.Count > 0;",
           "if (redLineGO.activeSelf != showRed) redLineGO.SetActive(showRed);",
           'UIFactory.SetTextRaw(redLine, "<b>" + RedText(string.Join(", ", skipped.ToArray())) + "</b>");')
    # ONE red line: the container's only text besides the three rows
    assert _code(src[GC]).count("UIFactory.CreateText(RedLineName,") == 1
    assert _code(src[GC]).count("UIFactory.CreateText(") == 2, "a text besides the red line and the tile's digit"


def test_a3_a_dirty_preset_is_not_offered_and_the_one_red_line_says_why():
    for mutation in (lambda s: _replace(s, AD, "a[i] = VanillaUsable(i);", "a[i] = true;"),
                     lambda s: _replace(s, AD, "            if (slot >= 0 && !VanillaUsable(slot)) return;", "            if (slot >= 0 && false) return;"),
                     lambda s: _replace(s, GC, "if (!vanillaAllowed[i]) skipped.Add(", "if (vanillaAllowed[i]) skipped.Add(")):
        _check(_vanilla_refusal, mutation, _comment_in(GC, "            bool showRed = skipped.Count > 0;"))


def _gate(src):
    step = _body(src[GC], STEP, GRID)
    _order(step, "if (CompetitiveUI.InputOwnedOverMenu) return false;",
           "try { inRoom = Photon.Pun.PhotonNetwork.InRoom && !Photon.Pun.PhotonNetwork.OfflineMode; } catch { unreadable = true; }",
           "try { if (Plugin.AvatarHomeSlot != null) heldHome = Plugin.AvatarHomeSlot.Value; } catch { unreadable = true; }",
           "if (!AvatarGridRules.WriteAllowed(inRoom, unreadable, heldHome))", "return false;",
           "var s = AvatarDefaults.ReadSetting();")
    assert step.count("return false;") == 2
    for setter in ("AvatarDefaults.SetAuto(", "AvatarDefaults.SetModded(", "AvatarDefaults.SetVanilla("):
        n = sum(_code(t).count(setter) for _, t in _plugin(src))
        assert n == 1 and step.count(setter) == 1, "%s is called outside the gated step (%d)" % (setter, n)


def test_a3_the_write_gate_stands_before_every_write():
    for mutation in (lambda s: _replace(s, GC, "if (!AvatarGridRules.WriteAllowed(inRoom, unreadable, heldHome))", "if (false)"),
                     lambda s: _replace(s, GC, "heldHome = Plugin.AvatarHomeSlot.Value;", "heldHome = -1;"),
                     lambda s: _replace(s, GC, "            if (CompetitiveUI.InputOwnedOverMenu) return false;\n", "")):
        _check(_gate, mutation, _comment_in(GC, "            var s = AvatarDefaults.ReadSetting();"))


def _house(src):
    code = _code(src[GC])
    for w in ("mainMenuGroup", "EventSystem", "GraphicRaycaster", "using UnityEngine.UI", "using TMPro", "TextMeshPro", "UnityEngine.UI."):
        assert w not in code, "a house rule is broken: " + w
    clone = _body(src[GC], CLONE, GRID)
    _order(clone, "var clone = UnityEngine.Object.Instantiate(template.gameObject, choices.transform);",
           "if (clone.GetComponent<CompetitiveMenuButton>() != null)",
           "var quit = clone.GetComponent<QuitButton>(); if (quit != null) UnityEngine.Object.Destroy(quit);",
           "SetNavigationAutomatic(clone);", "var row = clone.AddComponent<AvatarChoiceRow>();")
    click = _body(src[GC], ON_CLICK, ROW)
    _order(click, "if (!ClickGuard.Claim(this)) return;", "if (AvatarGridControls.Step(Kind)) return;", "lmb.Nope();")
    _in(_body(src[GC], "private void Assert()", ROW), "textProp.SetValue(tmp, label);")
    _in(_body(src[GC], "internal void Show(string words)", ROW), 'label = "<b>" + (words ?? "") + "</b>";')
    _in(_body(src[GC], "private static ListMenuButton Template()", GRID), "return MainMenuRows.FindQuitRow(found.ToArray(), null);")


def test_a3_the_choices_keep_the_house_rules():
    for mutation in (lambda s: _replace(s, GC, "var quit = clone.GetComponent<QuitButton>(); if (quit != null) UnityEngine.Object.Destroy(quit);", ""),
                     lambda s: _replace(s, GC, "            if (!ClickGuard.Claim(this)) return;\n", ""),
                     lambda s: _replace(s, GC, 'label = "<b>" + (words ?? "") + "</b>";', "label = words ?? \"\";")):
        _check(_house, mutation, _comment_in(GC, "            SetNavigationAutomatic(clone);"))


def _quit_row(src):
    find = _body(src[MR], FIND_QUIT)
    assert find.count("MainMenuRowRules.QuitRow(rows)") == 2, "the rule does not decide both readings"
    n = sum(_code(t).count("FindQuitRow(") for _, t in _plugin(src))
    assert n == 3, "the QUIT row is found in %d places (the definition, the mod's row, the choices)" % n
    assert sum(_code(t).count("GetComponent<QuitButton>() != null") for _, t in _plugin(src)) == 1, "a second reader of the component"


def test_a1_the_quit_row_finder_stayed_and_every_place_asks_the_rule():
    _check(_quit_row,
           lambda s: _replace(s, MR, "            int at = MainMenuRowRules.QuitRow(rows);", "            int at = -1;"),
           _comment_in(MR, "            if (all == null) return null;"))


def _holds(src):
    hold = _body(src[GC], HOLD, GRID)
    _in(hold, "w = Mathf.Max(w, rows[i].Longest(AllValues(rows[i].Kind)));",
        'foreach (var f in I18n.AllForms("<color=#FF6B6B>Red ring</color>: items an unmodded player cannot see, so not offered as your vanilla avatar: {0}"))',
        "if (widthsGeneration == I18n.CatalogueGeneration) return;")
    values = _body(src[GC], ALL_VALUES, GRID)
    _in(values, 'all.AddRange(I18n.AllForms("Avatar auto-switch: <color=#88FF88>ON</color>"));',
        'all.AddRange(I18n.AllForms("Avatar auto-switch: <color=#FF9966>OFF</color>"));',
        'values.AddRange(I18n.AllForms("None"));', 'foreach (var f in I18n.AllForms("Preset {0}")) values.Add(f.Replace("{0}", "8"));',
        "foreach (var f in I18n.AllForms(words))")
    # each row's words are the painter's own: the hold measures the same keys the rows show
    for key in ('"Modded avatar, <color=#FFD94D>gold ring</color>: {0}"', '"Vanilla avatar, <color=#7FD4FF>blue ring</color>: {0}"'):
        assert _code(src[GC]).count(key) == 2, key


def test_a5_every_choice_holds_its_longest_form_of_the_five_languages():
    for mutation in (lambda s: _replace(s, GC, "foreach (var f in I18n.AllForms(words))", "foreach (var f in new[] { words })"),
                     lambda s: _replace(s, GC, 'values.AddRange(I18n.AllForms("None"));', 'values.Add("None");')):
        _check(_holds, mutation, _comment_in(GC, "            if (widthsGeneration == I18n.CatalogueGeneration) return;"))


# -- A6: the broadcast identity's lever --------------------------------------------

def _lever(src):
    press = _body(src[PL], TICK_PRESS)
    _order(press, "if (UiAudit.TryLever(want)) return;", "if (MainMenuRowRules.OpensPresetPage(want))",
           "MainMenuRows.DevOpenPresetPage()", "return;", "MainMenuRowRules.PressesMenuRow(want, out name);")
    tab = _body(src[PL], TICK_OPEN_TAB)
    _order(tab, "if (Plugin.BroadcastTestOpenTab == null || !BroadcastMode.IsBroadcastIdentity) return;", "TickTestPress();")
    assert sum(_code(t).count("TickTestPress()") for _, t in _plugin(src)) == 2, "the lever is reached another way"
    dev = _body(src[MR], DEV_OPEN)
    _order(dev, "var grid = AvatarDefaults.MenuPortraits();", "onClick.GetPersistentTarget(i)",
           'if (rows > 1) return rows + " rows open the preset page; pressed none";', "NativeUI.DevPressMenuRow(rowName)")
    for w in ("SetActive(", "OpenPage(", ".Open()", "Invoke("):
        assert w not in dev, "the lever opens the page another way than the row's own click: " + w


def test_a6_the_broadcast_identitys_lever_presses_the_row_that_opens_the_page():
    for mutation in (lambda s: _replace(s, PL, "if (MainMenuRowRules.OpensPresetPage(want))", "if (false)"),
                     lambda s: _replace(s, MR, "NativeUI.DevPressMenuRow(rowName)", "NativeUI.DevPressButton(rowName)"),
                     lambda s: _replace(s, MR, '            if (rows > 1) return rows + " rows open the preset page; pressed none";\n', "")):
        _check(_lever, mutation, _comment_in(MR, "            var grid = AvatarDefaults.MenuPortraits();"))


# -- A1 and A4: what went ------------------------------------------------------------

PICKER_NAMES = ("AvatarPresetPicker", "AvatarPickerRules", "AvatarPortraitRules", "AvatarPresetsMenuButton", "AvatarPickerEscape",
                "AvatarPickerHover", "AvatarPresetsButton", "[AVATARPICK]", "BesidesAvatarPicker", "SamplesLever", "SamplesAsked",
                "avatarpicker", "PortraitLook")
GONE_FILES = ("AvatarPresetPicker.cs", "AvatarPickerRules.cs", "AvatarPortraitRules.cs")


def _picker_gone(src):
    for f in GONE_FILES:
        assert f not in src, "%s still stands" % f
    for f, t in src.items():
        if f.endswith(".cs") or f.endswith(".csproj"):
            for n in PICKER_NAMES:
                assert n not in t, "%s names %s" % (f, n)   # the whole text, comments too
    assert "avatar:samples" not in "".join(_code(t) for f, t in _plugin(src)), "the sample lever is still read"
    assert 'RunSuite("avatargrid"' in src["tools/client-rules-harness/Main.cs"]
    assert '"AvatarGridControls.cs"' in src["tools/i18n_extract.py"] and '"AvatarPresetPicker.cs"' not in src["tools/i18n_extract.py"]


def test_a1_no_name_of_the_picker_is_left():
    for mutation in (lambda s: _replace(s, NU, "        internal static string DevPressButton(string name)",
                                        "        // AvatarPresetPicker\n        internal static string DevPressButton(string name)"),
                     lambda s: dict(s, **{"AvatarPickerRules.cs": "internal static class X { }"}),
                     lambda s: _replace(s, "tools/client-rules-harness/client-rules-harness.csproj",
                                        '<Compile Include="../../plugin/AvatarGridRules.cs" />',
                                        '<Compile Include="../../plugin/AvatarGridRules.cs" /><Compile Include="../../plugin/AvatarPortraitRules.cs" />')):
        _check(_picker_gone, mutation, _comment_in(GC, "            SetNavigationAutomatic(clone);"))


JSON = "tools/settings/item13_descriptors.json"
ROW_NAMES = ("SAvAuto", "SAvMod", "SAvVan", "avatarAutoBtn", "avatarAutoTxt", "avatarModBtn", "avatarModTxt", "avatarVanBtn",
             "avatarVanTxt", "PaintAvatarAuto", "PaintAvatarModded", "PaintAvatarVanilla", "DrvVanillaAway", "ModdedOptionIds",
             "ModdedOptionNames", "VanillaOptionIds", "VanillaOptionNames", "ParseSlot", "PaintLegend", "CR_AvatarLegend")


def _rows_gone(src):
    for f, t in src.items():
        if f.endswith(".cs") or f.endswith(".json"):
            for n in ROW_NAMES:
                assert n not in t, "%s names %s" % (f, n)
    # the four stored settings stand as they were: bound once each, read by item 19
    binds = re.findall(r"\b(Avatar\w+) = Config\.Bind\(", _code(src[PL]))
    assert sorted(binds) == ["AvatarAutoSwitch", "AvatarHomeSlot", "AvatarModdedPreset", "AvatarVanillaPreset"], binds
    for f in NEW:
        c = _code(src[f])
        for w in ("PlayerPrefs.", "Config.Bind(", "AvatarAutoSwitch.Value =", "AvatarModdedPreset.Value =",
                  "AvatarVanillaPreset.Value =", "AvatarHomeSlot.Value ="):
            assert w not in c, "%s stores something of its own: %s" % (f, w)


def test_a4_the_three_settings_rows_are_gone_and_nothing_new_is_stored():
    for mutation in (lambda s: _replace(s, "NativeUI.Settings.cs", '            "SCT", "SChatTtl", "SCursor",', '            "SCT", "SChatTtl", "SCursor", "SAvMod",'),
                     lambda s: dict(s, **{JSON: s[JSON].replace('"SCursor"', '"SAvVan"', 1)}),
                     lambda s: _replace(s, GC, "            var s = AvatarDefaults.ReadSetting();\n",
                                        "            var s = AvatarDefaults.ReadSetting();\n            PlayerPrefs.SetInt(\"cr_av\", 1);\n")):
        _check(_rows_gone, mutation, _comment_in(GC, "            SetNavigationAutomatic(clone);"))
