"""Ask 5, turn 2 (Sid's word of 25 Nov): the separate avatar presets page went;
the numbers 1 to 8 stand on the game's own preset grid of the main menu and the
three choices stand directly under it (AvatarGridControls.cs). What the client's
sources must say for it, each claim run three ways by _source_claims.py's
machinery: on the tree, on an in-memory mutation (red) and on an in-memory
control edit (green). The pure rules (the number, the step, the gate, the
digit's place outside its tile, the block under the grid, the red tiles, the
refusals, the QUIT row, the menu lever) are executed by the client rules
harness, suite "avatargrid", pinned case by case in test_client_rules_harness.py.
ADD 2 (the integrator's look at look build 2) moved L1 to L5 into these claims.
"""
import re

from _source_claims import CsParseError, _body, _check, _code, _replace, _replace_within, _tree  # noqa: F401  (_tree: mutants_claims.py)

GC, GR, AD, PL = "AvatarGridControls.cs", "AvatarGridRules.cs", "AvatarDefaults.cs", "Plugin.cs"
MR, MRR, NU, CAT = "MainMenuRows.cs", "MainMenuRowRules.cs", "NativeUI.cs", "I18nCatalogues.cs"
NEW = (GC, GR, MR, MRR)
COMMENT = "            /* control edit */\n"

GRID = "internal static class AvatarGridControls"
PAINT = "internal static void Paint(List<CharacterCreatorPortrait> grid, AvatarSetting s, bool[] vanillaUsable, AvatarUnusable[] vanillaWhy)"
PAINT_NUMBER = "private static void PaintNumber(CharacterCreatorPortrait p, float font, bool above)"
DECIDE = "private static void DecidePlace(List<CharacterCreatorPortrait> grid, float font)"
LOG_DIGITS = "private static void LogDigits(List<CharacterCreatorPortrait> grid)"
PAINT_CHOICES = ("private static void PaintChoices(List<CharacterCreatorPortrait> grid, AvatarSetting s, bool[] vanillaUsable, "
                 "AvatarUnusable[] vanillaWhy, float font)")
LAYOUT = "private static void Layout(List<CharacterCreatorPortrait> grid, Transform gridT, Transform host, float font)"
FIRST_ROW = "private static bool FirstRowTop(Transform host, AvatarBox gridBox, out float top, out string name)"
BUILD = "private static bool Build(Transform host, CharacterCreatorPortrait tile, float font)"
STEP = "internal static bool Step(AvatarChoice kind)"
CLONE = "private static AvatarChoiceRow Clone(ListMenuButton template, AvatarChoice kind)"
HOLD = "private static void HoldWidths()"
FORMS = "internal static List<string> FourthLineForms()"
ALL_VALUES = "internal static List<string> AllValues(AvatarChoice kind)"
RED_TEXT = "internal static string RedText(AvatarUnusable why, string digit)"
ANSWER_TEXT = "internal static string AnswerText(AvatarRefusal why)"
TILE_DIGIT = "internal static string TileDigit(int slot)"
REFUSAL = "internal static AvatarRefusal Refusal(AvatarChoice kind, bool inRoom, bool roomUnreadable, int heldHome, int current, bool[] allowed)"
PRESET_LABEL = "internal static string PresetLabel(int v)"
PAINT_RINGS = "private static void PaintRings()"
MENU_PORTRAITS = "internal static List<CharacterCreatorPortrait> MenuPortraits()"
ROW = "internal sealed class AvatarChoiceRow : MonoBehaviour"
WATCH = "internal sealed class AvatarChoicesWatch : MonoBehaviour"
ON_CLICK = "internal void OnClick()"
TICK_PRESS = "private void TickTestPress()"
TICK_OPEN_TAB = "private void TickTestOpenTab()"
FIND_QUIT = "internal static ListMenuButton FindQuitRow(ListMenuButton[] all, ListMenuButton anchor)"
VAN_ALLOWED = "internal static bool[] VanillaAllowed()"
MOD_ALLOWED = "internal static bool[] ModdedAllowed()"
MOD_USABLE = "internal static bool ModdedUsable(int slot)"
SET_VANILLA = "internal static void SetVanilla(int slot)"
SET_MODDED = "internal static void SetModded(int slot)"

RED_NOT_CLEAN = "<color=#FF6B6B>Red ring</color> on preset {0}: it has items an unmodded player cannot see, so it is not used as your vanilla avatar"
RED_UNAUTHORED = "<color=#FF6B6B>Red ring</color> on preset {0}: it has never been customised, so it is not used as your vanilla avatar"
ANSWERS = (
    ("case AvatarRefusal.RoomUnreadable:", "Change this in the menu, outside a game room"),
    ("case AvatarRefusal.RestorationOwed:", "Your own avatar is being put back first: try again in a moment"),
    ("case AvatarRefusal.NoModdedPreset:", "No preset has been customised yet: build one in the character menu first"),
    ("case AvatarRefusal.NoVanillaPreset:", "No preset an unmodded player can see yet: build one from base-game items only"),
)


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
    assert digits == 3, "the tile's digit is made in %d places (the tile, its proof line and the red line)" % digits
    for f in (GC, AD):
        assert not re.search(r"\bslot\s*\+\s*1\b|\bv\s*\+\s*1\b", _code(src[f])), "%s counts a preset by itself" % f


def test_a2_the_tiles_number_and_the_choices_number_come_from_one_function():
    for mutation in (
            lambda s: _replace(s, AD, "AvatarGridRules.PresetNumber(v))", "v + 1)"),
            lambda s: _replace(s, GR, "            int n = PresetNumber(slot);", "            int n = slot + 1;"),
            lambda s: _replace(s, GC, "AvatarGridRules.TileDigit(slot) + \"</b>\");", "(slot + 1).ToString() + \"</b>\");")):
        _check(_one_number, mutation, _comment_in(GC, "            if (!go.activeSelf) go.SetActive(true);"))


def _no_click(src):
    body = _body(src[GC], PAINT_NUMBER, GRID)
    _order(body, "var txt = UIFactory.CreateText(NumberName, p.transform, \"\", font, digitColor, UIFactory.AlignMidCenter,",
           "sizeDelta: new Vector2(w, h), raycastTarget: false);")
    for w in ("AddComponent", "onClick", "ClickHandler", "UIFactory.CreateButton(", "raycastTarget: true", "CreatePanel("):
        assert w not in body, "the number takes a click or carries a plate: " + w


def test_a2_the_number_takes_no_click():
    for mutation in (lambda s: _replace_within(s, GC, PAINT_NUMBER, "raycastTarget: false);", "raycastTarget: true);", GRID),
                     lambda s: _replace(s, GC, "            if (!go.activeSelf) go.SetActive(true);",
                                        "            go.AddComponent<ClickHandler>(); if (!go.activeSelf) go.SetActive(true);")):
        _check(_no_click, mutation, _comment_in(GC, "            if (!go.activeSelf) go.SetActive(true);"))


# -- ADD 2, L1: the digit whole, outside its tile ------------------------------------

def _outside(src):
    body = _body(src[GC], PAINT_NUMBER, GRID)
    _order(body, "float h = AvatarGridRules.DigitHeight(font);",
           "ColorUtility.TryParseHtmlString(AvatarGridRules.DigitColor, out digitColor);",
           "float gap = AvatarGridRules.RingOut + AvatarGridRules.DigitGap;",
           "if (above)", "rt.anchorMin = rt.anchorMax = new Vector2(0.5f, 1f);", "rt.pivot = new Vector2(0.5f, 0f);",
           "rt.anchoredPosition = new Vector2(0f, gap);",
           "rt.anchorMin = rt.anchorMax = new Vector2(0.5f, 0f);", "rt.pivot = new Vector2(0.5f, 1f);",
           "rt.anchoredPosition = new Vector2(0f, -gap);", "rt.sizeDelta = new Vector2(w, h);")
    assert "SetAsLastSibling" not in body and "Plate" not in body, "the digit is drawn over the face"
    assert body.count('"<b>" + AvatarGridRules.TileDigit(slot) + "</b>"') == 1   # bold
    paint = _body(src[GC], PAINT, GRID)
    _order(paint, "float font = AvatarGridRules.LineFont(TileHeight(grid[0]));", "DecidePlace(grid, font);",
           "PaintNumber(p, font, digitsAbove);", "LogDigits(grid);", "PaintChoices(grid, s, vanillaUsable, vanillaWhy, font);")
    _in(_body(src[GC], BUILD, GRID), "rowFont = font;")       # the digit's font is the lines' font
    decide = _body(src[GC], DECIDE, GRID)
    _order(decide, "foreach (var p in grid) digits.Add(AvatarGridRules.DigitBox(LocalBox(p.transform as RectTransform, host), font, true));",
           "if (AvatarGridRules.Intersects(d, box)) { taken = gt.name; break; }", "digitsAbove = taken == null;")
    _in(_body(src[GC], LOG_DIGITS, GRID),
        "bool clear = !AvatarGridRules.Intersects(AvatarGridRules.Outset(tile, AvatarGridRules.RingOut * px), digit);")
    for gone in ("PlateColor", "PlateShare", "PlateOffMiddle", "DigitContrast", "FallbackPlate"):
        assert all(gone not in t for _, t in _plugin(src)), gone


def test_l1_every_digit_stands_whole_outside_its_tile_at_the_lines_size():
    for mutation in (lambda s: _replace(s, GC, "rt.anchoredPosition = new Vector2(0f, gap);", "rt.anchoredPosition = new Vector2(0f, -h);"),
                     lambda s: _replace(s, GC, "rt.pivot = new Vector2(0.5f, 0f);", "rt.pivot = new Vector2(0.5f, 1f);"),
                     lambda s: _replace(s, GC, "float font = AvatarGridRules.LineFont(TileHeight(grid[0]));", "float font = 12f;"),
                     lambda s: _replace(s, GC, "digitsAbove = taken == null;", "digitsAbove = true;"),
                     lambda s: _replace(s, GC, "            rowFont = font;\n", "            rowFont = 24f;\n")):
        _check(_outside, mutation, _comment_in(GC, "            if (!go.activeSelf) go.SetActive(true);"))


def _with_the_rings(src):
    rings = _body(src[AD], PAINT_RINGS)
    _order(rings, "var grid = TickPortraits();", "if (grid == null || grid.Count == 0 || !grid[0].gameObject.activeInHierarchy) return;",
           "foreach (var p in grid)", "AvatarGridControls.Paint(grid, s, vanillaUsable, vanillaWhy);")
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
                     lambda s: _replace(s, AD, "            AvatarGridControls.Paint(grid, s, vanillaUsable, vanillaWhy);\n", "")):
        _check(_with_the_rings, mutation, _comment_in(GC, "            if (!choices.activeSelf) choices.SetActive(true);"))


# -- ADD 2, L2: the block ends above the page's first row ----------------------------

def _block(src):
    choices = _body(src[GC], PAINT_CHOICES, GRID)
    _order(choices, "Layout(grid, gridT, host, font);", "if (rows[0] != null) rows[0].Show(AutoText(s.Auto));")
    lay = _body(src[GC], LAYOUT, GRID)
    _order(lay, "float top = AvatarGridRules.BlockTop(gridBox.YMin, tileBottom, font, !digitsAbove);",
           "bool found = FirstRowTop(host, gridBox, out rowTop, out rowName);", "float room = found ? top - rowTop : 0f;",
           "float clear = AvatarGridRules.ClearPixels / Mathf.Max(0.01f, px);",
           "float h = AvatarGridRules.RowHeightFor(room, font, clear);", "bool fits = AvatarGridRules.BlockFits(room, font, h, clear);",
           "if (!Mathf.Approximately(h, rowHeight)) ApplyRowHeight(h);", "float blockH = AvatarGridRules.BlockHeight(h, font);",
           "crt.sizeDelta = new Vector2(crt.sizeDelta.x, blockH);",
           "crt.position = host.TransformPoint(new Vector3((gridBox.XMin + gridBox.XMax) / 2f, top, 0f));",
           '"first row " + rowName + " top " + F(rowTopPx) + " px, clear " + F(blockBottomPx - rowTopPx) + " px -> " + (fits ? "FITS" : "DOES NOT FIT")')
    first = _body(src[GC], FIRST_ROW, GRID)
    _order(first, "if (MainMenuRowRules.IsModRow(row.gameObject.name)) continue;",
           "if (!row.hideBar && row.setBarHeight > b.Height) t = (b.YMin + b.YMax) / 2f + row.setBarHeight / 2f;",
           "if (t > gridBox.YMin || b.XMax <= gridBox.XMin || b.XMin >= gridBox.XMax) continue;")
    build = _body(src[GC], BUILD, GRID)
    _in(build, "float lineH = AvatarGridRules.FourthHeight(font);", "UIFactory.AddLE(redLineGO, minH: lineH, prefH: lineH);",
        "UIFactory.AddVLG(choices, spacing: AvatarGridRules.RowSpacing, forceExpandW: false, forceExpandH: false);",
        "AvatarGridRules.FourthFont(font)")


def test_l2_the_rows_take_the_room_above_the_first_row_and_the_block_ends_clear_of_it():
    for mutation in (lambda s: _replace(s, GC, "font, !digitsAbove);", "font, false);"),
                     lambda s: _replace(s, GC, "float room = found ? top - rowTop : 0f;", "float room = 0f;"),
                     lambda s: _replace(s, GC, "                if (MainMenuRowRules.IsModRow(row.gameObject.name)) continue;\n", ""),
                     lambda s: _replace(s, GC, "            if (!Mathf.Approximately(h, rowHeight)) ApplyRowHeight(h);\n", ""),
                     lambda s: _replace(s, GC, "UIFactory.AddLE(redLineGO, minH: lineH, prefH: lineH);", "UIFactory.AddLE(redLineGO);")):
        _check(_block, mutation, _comment_in(GC, "            Layout(grid, gridT, host, font);"))


# -- A3: the three choices ----------------------------------------------------------

STEPS = {
    "auto": ("case AvatarChoice.Auto:", "AvatarDefaults.SetAuto(!s.Auto);"),
    "mod": ("case AvatarChoice.Modded:", "AvatarDefaults.SetModded(AvatarGridRules.NextChoice(s.Modded, allowed));"),
    "van": ("case AvatarChoice.Vanilla:", "AvatarDefaults.SetVanilla(AvatarGridRules.NextChoice(s.Vanilla, allowed));"),
}


def _writes(src):
    step = _body(src[GC], STEP, GRID)
    _order(step, "var s = AvatarDefaults.ReadSetting();",
           "bool[] allowed = kind == AvatarChoice.Modded ? AvatarDefaults.ModdedAllowed()",
           ": kind == AvatarChoice.Vanilla ? AvatarDefaults.VanillaAllowed() : null;",
           "int current = kind == AvatarChoice.Modded ? s.Modded : kind == AvatarChoice.Vanilla ? s.Vanilla : -1;",
           "switch (kind)")
    for case, call in STEPS.values():
        i = step.index(case)
        assert call in step[i:step.index("break;", i)], "the choice does not write what its settings row wrote: " + call
    _order(step, "switch (kind)", "answerUntil = -1f;", "AvatarDefaults.RepaintNow();", "return true;")
    _in(_body(src[AD], "internal static void RepaintNow()"), "PaintRings();")


def test_a3_each_choice_writes_what_its_settings_row_wrote_and_the_grid_follows_at_once():
    for mutation in (lambda s: _replace(s, GC, "AvatarDefaults.SetAuto(!s.Auto);", "AvatarDefaults.SetAuto(s.Auto);"),
                     lambda s: _replace(s, GC, "NextChoice(s.Modded, allowed)", "NextChoice(s.Vanilla, allowed)"),
                     lambda s: _replace(s, GC, "bool[] allowed = kind == AvatarChoice.Modded ? AvatarDefaults.ModdedAllowed()",
                                        "bool[] allowed = kind == AvatarChoice.Modded ? AvatarDefaults.VanillaAllowed()"),
                     lambda s: _replace(s, GC, "            answerUntil = -1f;\n            AvatarDefaults.RepaintNow();\n", "            answerUntil = -1f;\n")):
        _check(_writes, mutation, _comment_in(GC, "            var s = AvatarDefaults.ReadSetting();"))


# -- ADD 2, L3 and L4: one truth for the red tile, and no preset offered that is never worn

def _red_and_offered(src):
    _in(_body(src[AD], VAN_ALLOWED), "for (int i = 0; i < a.Length; i++) a[i] = VanillaUsable(i);")
    _order(_body(src[AD], SET_VANILLA), "if (slot >= 0 && !VanillaUsable(slot)) return;", "Plugin.AvatarVanillaPreset.Value =")
    _in(_body(src[AD], MOD_ALLOWED), "for (int i = 0; i < a.Length; i++) a[i] = ModdedUsable(i);")
    _in(_body(src[AD], MOD_USABLE), "return new AvatarRules().Usable(slot, AvatarFacing.Modded, ReadFaces(cch), ReadLoader());")
    _order(_body(src[AD], SET_MODDED), "if (slot >= 0 && !ModdedUsable(slot)) return;", "Plugin.AvatarModdedPreset.Value =")
    rings = _body(src[AD], PAINT_RINGS)
    _order(rings, "vanillaWhy[i] = rules.WhyUnusable(i, AvatarFacing.Vanilla, faces, loader);",
           "vanillaUsable[i] = rules.Usable(i, AvatarFacing.Vanilla, faces, loader);",
           "bool red = AvatarGridRules.IsRed(slot, s.Vanilla, vanillaUsable);")
    assert sum(_code(t).count("AvatarGridRules.IsRed(") for _, t in _plugin(src)) == 1, "a second red rule"
    _in(_body(src[GR], "internal static List<int> RedTiles(int tileCount, int vanillaSlot, bool[] vanillaUsable)"),
        "if (IsRed(i, vanillaSlot, vanillaUsable)) red.Add(i);")
    choices = _body(src[GC], PAINT_CHOICES, GRID)
    _order(choices, "var red = AvatarGridRules.RedTiles(grid.Count, s.Vanilla, vanillaUsable);",
           "var line = AvatarGridRules.FourthLine(AvatarGridRules.AnswerLive(Time.unscaledTime, answerUntil), red.Count);",
           "bool show = line != AvatarFourthLine.None;", "if (redLineGO.activeSelf != show) redLineGO.SetActive(show);",
           "var why = vanillaWhy != null && slot < vanillaWhy.Length ? vanillaWhy[slot] : AvatarUnusable.Unauthored;",
           'UIFactory.SetTextRaw(redLine, "<b>" + RedText(why, AvatarGridRules.TileDigit(slot)) + "</b>");')
    red_text = _body(src[GC], RED_TEXT, GRID)
    _order(red_text, "return why == AvatarUnusable.NotClean", 'I18n.TrF("' + RED_NOT_CLEAN + '", digit)', 'I18n.TrF("' + RED_UNAUTHORED + '", digit)')
    assert "vanillaAllowed" not in _code(src[GC]) + _code(src[AD]), "the old list of every unusable slot is read"
    # ONE line under the rows: the container's only text besides the three rows; the digit is the other text
    assert _code(src[GC]).count("UIFactory.CreateText(RedLineName,") == 1
    assert _code(src[GC]).count("UIFactory.CreateText(") == 2, "a text besides the line and the tile's digit"


def test_l3_l4_the_red_line_names_the_red_tiles_by_their_reason_and_no_unworn_preset_is_offered():
    for mutation in (lambda s: _replace(s, AD, "a[i] = ModdedUsable(i);", "a[i] = true;"),
                     lambda s: _replace(s, AD, "            if (slot >= 0 && !ModdedUsable(slot)) return;", "            if (slot >= 0 && false) return;"),
                     lambda s: _replace(s, AD, "bool red = AvatarGridRules.IsRed(slot, s.Vanilla, vanillaUsable);", "bool red = !vanillaUsable[slot];"),
                     lambda s: _replace(s, GC, "AvatarGridRules.RedTiles(grid.Count, s.Vanilla, vanillaUsable);", "AvatarGridRules.RedTiles(grid.Count, -1, vanillaUsable);"),
                     lambda s: _replace(s, GC, "return why == AvatarUnusable.NotClean", "return why != AvatarUnusable.NotClean"),
                     lambda s: _replace(s, AD, "a[i] = VanillaUsable(i);", "a[i] = true;")):
        _check(_red_and_offered, mutation, _comment_in(GC, "            HoldWidths();\n        }\n\n        /// <summary>The block under the grid (L2)"))


# -- ADD 2, L4: a press that changes nothing is answered -------------------------------

def _answers(src):
    text = _body(src[GC], ANSWER_TEXT, GRID)
    _order(text, "case AvatarRefusal.InRoom:", *[n for pair in ANSWERS for n in (pair[0], 'return I18n.Tr("' + pair[1] + '");')])
    step = _body(src[GC], STEP, GRID)
    _order(step, "var why = AvatarGridRules.Refusal(kind, inRoom, unreadable, heldHome, current, allowed);",
           "if (why != AvatarRefusal.None)", "answerText = AnswerText(why);",
           "answerUntil = Time.unscaledTime + AvatarGridRules.AnswerSeconds;", "AvatarDefaults.RepaintNow();", "return false;",
           "switch (kind)")
    assert step.count("return false;") == 2
    _in(_body(src[GC], PAINT_CHOICES, GRID), 'UIFactory.SetTextRaw(redLine, "<b><color=" + AnswerHex + ">" + answerText + "</color></b>");')
    forms = _body(src[GC], FORMS, GRID)
    keys = [k for _, k in ANSWERS] + [RED_NOT_CLEAN, RED_UNAUTHORED]
    for k in keys:
        assert forms.count('I18n.AllForms("' + k + '")') == 1, "the line's hold misses: " + k
        n = src[CAT].count('["' + k + '"] = ')
        assert n == 4, "%d catalogue rows for %s" % (n, k)
    assert forms.count("I18n.AllForms(") == len(keys)
    old = "<color=#FF6B6B>Red ring</color>: items an unmodded player cannot see, so not offered as your vanilla avatar: {0}"
    assert all(old not in t for _, t in _plugin(src)), "the line's old words stand"


def test_l4_every_refusal_is_answered_in_plain_words_in_five_languages():
    for mutation in (lambda s: _replace(s, GC, 'return I18n.Tr("Change this in the menu, outside a game room");', 'return "";'),
                     lambda s: _replace(s, GC, "                answerText = AnswerText(why);\n", ""),
                     lambda s: _replace(s, GC, 'all.AddRange(I18n.AllForms("' + ANSWERS[3][1] + '"));\n', ""),
                     lambda s: dict(s, **{CAT: s[CAT].replace('["' + ANSWERS[2][1] + '"] = ', '["x' + ANSWERS[2][1] + '"] = ', 1)}),
                     lambda s: _replace(s, GC, "            if (why != AvatarRefusal.None)", "            if (false)")):
        _check(_answers, mutation, _comment_in(GC, "                answerText = AnswerText(why);"))


def _gate(src):
    step = _body(src[GC], STEP, GRID)
    _order(step, "if (CompetitiveUI.InputOwnedOverMenu) return false;",
           "try { inRoom = Photon.Pun.PhotonNetwork.InRoom && !Photon.Pun.PhotonNetwork.OfflineMode; } catch { unreadable = true; }",
           "try { if (Plugin.AvatarHomeSlot != null) heldHome = Plugin.AvatarHomeSlot.Value; } catch { unreadable = true; }",
           "var why = AvatarGridRules.Refusal(kind, inRoom, unreadable, heldHome, current, allowed);", "return false;",
           "switch (kind)")
    _in(_body(src[GR], REFUSAL), "if (!WriteAllowed(inRoom, roomUnreadable, heldHome))")
    for setter in ("AvatarDefaults.SetAuto(", "AvatarDefaults.SetModded(", "AvatarDefaults.SetVanilla("):
        n = sum(_code(t).count(setter) for _, t in _plugin(src))
        assert n == 1 and step.count(setter) == 1, "%s is called outside the gated step (%d)" % (setter, n)


def test_a3_the_write_gate_stands_before_every_write():
    for mutation in (lambda s: _replace(s, GR, "if (!WriteAllowed(inRoom, roomUnreadable, heldHome))", "if (false)"),
                     lambda s: _replace(s, GC, "heldHome = Plugin.AvatarHomeSlot.Value;", "heldHome = -1;"),
                     lambda s: _replace(s, GC, "            if (CompetitiveUI.InputOwnedOverMenu) return false;\n", "")):
        _check(_gate, mutation, _comment_in(GC, "            var s = AvatarDefaults.ReadSetting();"))


def _house(src):
    code = _code(src[GC])
    for w in ("mainMenuGroup", "EventSystem", "GraphicRaycaster", "using UnityEngine.UI", "using TMPro", "TextMeshPro", "UnityEngine.UI."):
        assert w not in code, "a house rule is broken: " + w
    # The clone is made, stripped and wired by MenuRowClone.Make (CLIENT-FOLD-4-FIX1 F2;
    # its statements are held by test_client_fold_fix1.py): the row's click is the row's own.
    clone = _body(src[GC], CLONE, GRID)
    _order(clone, "var clone = MenuRowClone.Make(template.gameObject, choices.transform, MainMenuRowRules.ChoiceRowPrefix + kind,",
           "go => { row = go.AddComponent<AvatarChoiceRow>(); row.Init(kind, rowFont); return row.OnClick; },",
           "if (clone == null) return null;", "SetNavigationAutomatic(clone);", "return row;")
    click = _body(src[GC], ON_CLICK, ROW)
    _order(click, "if (!ClickGuard.Claim(this)) return;", "if (AvatarGridControls.Step(Kind)) return;", "lmb.Nope();")
    _in(_body(src[GC], "private void Assert()", ROW), "textProp.SetValue(tmp, label);")
    _in(_body(src[GC], "internal void Show(string words)", ROW), 'label = "<b>" + (words ?? "") + "</b>";')
    _in(_body(src[GC], "private static ListMenuButton Template()", GRID), "return MainMenuRows.FindQuitRow(PageRows(), null);")


def test_a3_the_choices_keep_the_house_rules():
    for mutation in (lambda s: _replace(s, GC, "row.Init(kind, rowFont); return row.OnClick; },", "row.Init(kind, rowFont); return null; },"),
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
    _in(hold, "w = Mathf.Max(w, rows[i].Longest(AllValues(rows[i].Kind)));", "foreach (var f in FourthLineForms())",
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
                     lambda s: _replace(s, GC, 'values.AddRange(I18n.AllForms("None"));', 'values.Add("None");'),
                     lambda s: _replace(s, GC, "foreach (var f in FourthLineForms())", "foreach (var f in new List<string>())")):
        _check(_holds, mutation, _comment_in(GC, "            if (widthsGeneration == I18n.CatalogueGeneration) return;"))


# -- ADD 2, L5: the lever that found no row is out; the preset page opens by menu:Online --

LEVER_GONE = ("avatar:page", "DevOpenPresetPage", "OpensPresetPage", "PresetPageWord")


def _lever(src):
    press = _body(src[PL], TICK_PRESS)
    _order(press, "if (UiAudit.TryLever(want)) return;", "bool menu = MainMenuRowRules.PressesMenuRow(want, out name);",
           "string outcome = menu ? NativeUI.DevPressMenuRow(name) : NativeUI.DevPressButton(name);")
    tab = _body(src[PL], TICK_OPEN_TAB)
    _order(tab, "if (Plugin.BroadcastTestOpenTab == null || !BroadcastMode.IsBroadcastIdentity) return;", "TickTestPress();")
    assert sum(_code(t).count("TickTestPress()") for _, t in _plugin(src)) == 2, "the lever is reached another way"
    for f, t in src.items():
        if f.endswith(".cs"):
            for n in LEVER_GONE:
                assert n not in t, "%s names %s" % (f, n)
    assert "menu:Online opens the game's own preset page." in src[PL]


def test_l5_the_preset_page_lever_is_menu_online_and_the_lever_that_found_no_row_is_gone():
    for mutation in (lambda s: _replace(s, MRR, "        internal static bool IsModRow(string name)",
                                        "        internal const string PresetPageWord = \"avatar:page\";\n        internal static bool IsModRow(string name)"),
                     lambda s: _replace(s, PL, "                if (UiAudit.TryLever(want)) return;",
                                        "                if (UiAudit.TryLever(want)) return;\n                if (want == \"avatar:page\") return;"),
                     lambda s: _replace(s, PL, "if (Plugin.BroadcastTestOpenTab == null || !BroadcastMode.IsBroadcastIdentity) return;",
                                        "if (Plugin.BroadcastTestOpenTab == null) return;")):
        _check(_lever, mutation, _comment_in(MR, "            if (all == null) return null;"))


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
