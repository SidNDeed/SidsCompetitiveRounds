using System;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Ask 5 as Sid worded it on 25 Nov: on the game's own preset grid of
    /// the main menu every tile shows its number, and item 19's three choices stand
    /// directly under that grid. No page of the mod's own: the grid, its tiles and
    /// the page are the game's. AvatarDefaults' ring painter calls Paint on the same
    /// ticks it paints the rings, so the numbers and the choices are drawn whenever
    /// the rings are and go with the page that holds them.
    ///
    /// The numbers (ADD 2, L1): a child of each tile (never a sibling: the game's
    /// ShownFace walks the grid's children and reads each one's Frame), a bold white
    /// digit with no plate, centred directly ABOVE its tile and outside it and its
    /// ring (AvatarGridRules.DigitBox), so nothing of the mod's is drawn over a face.
    /// Where the place above is taken (outside the canvas, or another shown graphic
    /// there) every digit stands directly below its tile instead and the block under
    /// the grid moves down by its height. It is not a raycast target, so the tile's
    /// own left and right click work as before.
    ///
    /// The choices: three rows cloned from the game's own QUIT row (MainMenuRows.
    /// FindQuitRow; its QuitButton and GoBack components destroyed, every listener of
    /// its click switched off), so the mouse, the keyboard and a controller reach
    /// them as they reach the game's other rows. A click (ClickGuard, 0.2 s) steps
    /// its choice to the next allowed value through item 19's own setters, behind
    /// the same write gate as before (AvatarGridRules.WriteAllowed). A press that
    /// changes nothing plays the game's own Nope on the row and is answered in plain
    /// words in the line under the rows (L4, AvatarGridRules.Refusal); otherwise that
    /// line names the tiles that carry the red ring and why (L3, AvatarGridRules.
    /// RedTiles, the rule the ring painter paints by). The rows take the height the
    /// room between the grid and the page's first row allows, so the block ends above
    /// that row (L2, AvatarGridRules.RowHeightFor). They stand on the grid's parent's
    /// parent, ignored by its layout (where the rings' legend stood). Every object is
    /// built through UIFactory or reflection; mainMenuGroup, the menu's raycaster and
    /// the EventSystem are never touched.</summary>
    internal static class AvatarGridControls
    {
        private const string NumberName = "CR_AvatarNumber";
        private const string ChoicesName = "CR_AvatarChoices";
        private const string RedLineName = "CR_AvatarRedLine";
        private const string AnswerHex = "#FFCC66";

        private static GameObject choices;
        private static readonly AvatarChoiceRow[] rows = new AvatarChoiceRow[3];
        private static object redLine;
        private static GameObject redLineGO;
        private static bool loggedLayout;
        private static bool loggedNoTemplate;
        private static int widthsGeneration = -1;
        private static float rowWidth;
        private static float rowFont, rowHeight;
        private static ListMenuButton[] pageRows;

        // the digits' place, decided once per grid and screen size
        private static string placeKey;
        private static bool digitsAbove = true;
        private static int placeLines, blockLines, digitLines;
        private static string lastBlockLine, lastDigitLine;
        private static readonly Vector3[] corners = new Vector3[4];

        // the answer to the last press that changed nothing
        private static string answerText;
        private static float answerUntil = -1f;

        internal static readonly string GoldHex = "#FFD94D";   // item 19's gold ring
        internal static readonly string BlueHex = "#7FD4FF";   // its blue ring
        internal static readonly string RedHex = "#FF6B6B";    // its red ring

        // ---- the words: one function each, read by the rows and by the width hold ----

        internal static string AutoText(bool on)
        {
            return on ? I18n.Tr("Avatar auto-switch: <color=#88FF88>ON</color>")
                      : I18n.Tr("Avatar auto-switch: <color=#FF9966>OFF</color>");
        }

        internal static string ModdedText(int slot)
        {
            return I18n.TrF("Modded avatar, <color=#FFD94D>gold ring</color>: {0}", AvatarDefaults.PresetLabel(slot));
        }

        internal static string VanillaText(int slot)
        {
            return I18n.TrF("Vanilla avatar, <color=#7FD4FF>blue ring</color>: {0}", AvatarDefaults.PresetLabel(slot));
        }

        /// <summary>The red tile's words, by the reason its preset is not used: a
        /// never-authored preset is never said to hold items an unmodded player
        /// cannot see.</summary>
        internal static string RedText(AvatarUnusable why, string digit)
        {
            return why == AvatarUnusable.NotClean
                ? I18n.TrF("<color=#FF6B6B>Red ring</color> on preset {0}: it has items an unmodded player cannot see, so it is not used as your vanilla avatar", digit)
                : I18n.TrF("<color=#FF6B6B>Red ring</color> on preset {0}: it has never been customised, so it is not used as your vanilla avatar", digit);
        }

        /// <summary>The answer to a press that changed nothing, one per reason.</summary>
        internal static string AnswerText(AvatarRefusal why)
        {
            switch (why)
            {
                case AvatarRefusal.InRoom:
                case AvatarRefusal.RoomUnreadable:
                    return I18n.Tr("Change this in the menu, outside a game room");
                case AvatarRefusal.RestorationOwed:
                    return I18n.Tr("Your own avatar is being put back first: try again in a moment");
                case AvatarRefusal.NoModdedPreset:
                    return I18n.Tr("No preset has been customised yet: build one in the character menu first");
                case AvatarRefusal.NoVanillaPreset:
                    return I18n.Tr("No preset an unmodded player can see yet: build one from base-game items only");
                default:
                    return "";
            }
        }

        // ---- painting ----------------------------------------------------------------

        /// <summary>From the ring painter, with the grid it painted, the setting it
        /// read and, per slot, whether the slot is usable as the vanilla avatar and,
        /// if not, why.</summary>
        internal static void Paint(List<CharacterCreatorPortrait> grid, AvatarSetting s, bool[] vanillaUsable, AvatarUnusable[] vanillaWhy)
        {
            if (grid == null || grid.Count == 0) return;
            float font = AvatarGridRules.LineFont(TileHeight(grid[0]));
            try { DecidePlace(grid, font); } catch (Exception ex) { Plugin.Log.LogWarning("[AVATAR] the digits' place could not be read: " + ex.Message); }
            foreach (var p in grid)
            {
                try { PaintNumber(p, font, digitsAbove); } catch { }
            }
            try { LogDigits(grid); } catch { }
            try { PaintChoices(grid, s, vanillaUsable, vanillaWhy, font); }
            catch (Exception ex) { Plugin.Log.LogWarning("[AVATAR] the choices under the grid failed: " + ex.Message); }
        }

        private static float TileHeight(CharacterCreatorPortrait p)
        {
            var rt = p.transform as RectTransform;
            float h = rt != null ? rt.rect.height : 0f;
            if (h > 0f) return h;
            var bg = p.transform.Find("BG") as RectTransform;
            return bg != null ? bg.rect.height : 0f;
        }

        private static void PaintNumber(CharacterCreatorPortrait p, float font, bool above)
        {
            int slot = p.transform.GetSiblingIndex();
            var tileRt = p.transform as RectTransform;
            float h = AvatarGridRules.DigitHeight(font);
            float w = tileRt != null && tileRt.rect.width > 0f ? tileRt.rect.width : h * 2f;
            var t = p.transform.Find(NumberName);
            GameObject go;
            if (t == null)
            {
                Color digitColor;
                ColorUtility.TryParseHtmlString(AvatarGridRules.DigitColor, out digitColor);
                var txt = UIFactory.CreateText(NumberName, p.transform, "", font, digitColor, UIFactory.AlignMidCenter,
                    sizeDelta: new Vector2(w, h), raycastTarget: false);
                go = ((Component)txt).gameObject;
                UIFactory.SetTextRaw(txt, "<b>" + AvatarGridRules.TileDigit(slot) + "</b>");
            }
            else go = t.gameObject;
            var rt = go.GetComponent<RectTransform>();
            float gap = AvatarGridRules.RingOut + AvatarGridRules.DigitGap;
            if (above)
            {
                rt.anchorMin = rt.anchorMax = new Vector2(0.5f, 1f);
                rt.pivot = new Vector2(0.5f, 0f);
                rt.anchoredPosition = new Vector2(0f, gap);
            }
            else
            {
                rt.anchorMin = rt.anchorMax = new Vector2(0.5f, 0f);
                rt.pivot = new Vector2(0.5f, 1f);
                rt.anchoredPosition = new Vector2(0f, -gap);
            }
            rt.sizeDelta = new Vector2(w, h);
            if (!go.activeSelf) go.SetActive(true);
        }

        /// <summary>Above or below: decided once per grid object and screen size, the
        /// first time the grid's tiles have a size. Above unless a digit there would
        /// leave the canvas or meet another shown graphic of the menu (one that holds
        /// the whole grid is a background behind it and does not count).</summary>
        private static void DecidePlace(List<CharacterCreatorPortrait> grid, float font)
        {
            var gridT = grid[0].transform.parent;
            var host = gridT != null ? gridT.parent : null;
            if (host == null || !(TileHeight(grid[0]) > 0f)) return;
            string key = grid[0].GetInstanceID() + ":" + Screen.width + "x" + Screen.height;
            if (key == placeKey) return;
            placeKey = key;
            lastDigitLine = null;
            var gridBox = LocalBox(gridT as RectTransform, host);
            var digits = new List<AvatarBox>();
            foreach (var p in grid) digits.Add(AvatarGridRules.DigitBox(LocalBox(p.transform as RectTransform, host), font, true));
            string taken = null;
            var canvasRt = RootCanvasRect(host);
            if (canvasRt != null)
            {
                var c = LocalBox(canvasRt, host);
                foreach (var d in digits) if (d.YMax > c.YMax || d.XMin < c.XMin || d.XMax > c.XMax) { taken = "the canvas's edge"; break; }
            }
            var tGraphic = GraphicType();
            if (taken == null && tGraphic != null)
            {
                foreach (var g in host.root.GetComponentsInChildren(tGraphic, false))
                {
                    var gt = g.transform;
                    if (gt == null || gt.IsChildOf(gridT) || (choices != null && gt.IsChildOf(choices.transform))) continue;
                    var b = g as Behaviour;
                    if (b != null && !b.enabled) continue;
                    if (Alpha(g, tGraphic) < 0.05f) continue;
                    var box = LocalBox(gt as RectTransform, host);
                    if (box.XMin <= gridBox.XMin && box.XMax >= gridBox.XMax && box.YMin <= gridBox.YMin && box.YMax >= gridBox.YMax) continue;
                    foreach (var d in digits)
                        if (AvatarGridRules.Intersects(d, box)) { taken = gt.name; break; }
                    if (taken != null) break;
                }
            }
            digitsAbove = taken == null;
            if (placeLines < 4)
            {
                placeLines++;
                Plugin.Log.LogInfo("[AVATAR] the tiles' numbers stand " + (digitsAbove ? "above" : "below") + " their tiles: font " + F(font)
                    + ", height " + F(AvatarGridRules.DigitHeight(font)) + ", screen " + Screen.width + "x" + Screen.height
                    + (taken != null ? ", the place above is taken by " + taken : "") + ", masks over the tiles: " + Masks(gridT));
            }
        }

        /// <summary>The L1 proof line: per tile, the digit's rectangle and the tile's in
        /// screen pixels and whether they intersect (the tile taken with its ring).
        /// Logged when it changes, at most four times.</summary>
        private static void LogDigits(List<CharacterCreatorPortrait> grid)
        {
            if (digitLines >= 4) return;
            var sb = new System.Text.StringBuilder();
            bool allClear = true;
            foreach (var p in grid)
            {
                var t = p.transform.Find(NumberName);
                AvatarBox tile, digit;
                if (t == null || !ScreenBox(p.transform as RectTransform, out tile) || !ScreenBox(t as RectTransform, out digit)) return;
                if (!(tile.Height > 0f)) return;
                float px = tile.Height / Mathf.Max(1f, TileHeight(p));
                bool clear = !AvatarGridRules.Intersects(AvatarGridRules.Outset(tile, AvatarGridRules.RingOut * px), digit);
                allClear &= clear;
                sb.Append(' ').Append(AvatarGridRules.TileDigit(p.transform.GetSiblingIndex())).Append(": digit ").Append(digit)
                  .Append(" tile ").Append(tile).Append(clear ? " clear;" : " INTERSECT;");
            }
            string line = "[AVATAR] the tiles' numbers in screen pixels (" + (digitsAbove ? "above" : "below") + ", "
                + (allClear ? "no digit intersects its tile or ring" : "A DIGIT INTERSECTS ITS TILE") + "):" + sb;
            if (line == lastDigitLine) return;
            lastDigitLine = line;
            digitLines++;
            Plugin.Log.LogInfo(line);
        }

        private static void PaintChoices(List<CharacterCreatorPortrait> grid, AvatarSetting s, bool[] vanillaUsable, AvatarUnusable[] vanillaWhy, float font)
        {
            var gridT = grid[0].transform.parent;
            var host = gridT != null ? gridT.parent : null;
            if (host == null) return;
            if (choices == null)
            {
                var old = host.Find(ChoicesName);
                if (old != null) UnityEngine.Object.Destroy(old.gameObject);
                if (!Build(host, grid[0], font)) return;
            }
            // Gone when the grid goes: the watch hides the choices the frame the
            // grid is no longer shown; the painter shows them again with the rings.
            var watch = choices.GetComponent<AvatarChoicesWatch>();
            if (watch == null) watch = choices.AddComponent<AvatarChoicesWatch>();
            watch.Grid = gridT;
            if (!choices.activeSelf) choices.SetActive(true);
            Layout(grid, gridT, host, font);
            if (rows[0] != null) rows[0].Show(AutoText(s.Auto));
            if (rows[1] != null) rows[1].Show(ModdedText(s.Modded));
            if (rows[2] != null) rows[2].Show(VanillaText(s.Vanilla));
            var red = AvatarGridRules.RedTiles(grid.Count, s.Vanilla, vanillaUsable);
            var line = AvatarGridRules.FourthLine(AvatarGridRules.AnswerLive(Time.unscaledTime, answerUntil), red.Count);
            if (redLineGO != null)
            {
                bool show = line != AvatarFourthLine.None;
                if (redLineGO.activeSelf != show) redLineGO.SetActive(show);
                if (line == AvatarFourthLine.Answer)
                    UIFactory.SetTextRaw(redLine, "<b><color=" + AnswerHex + ">" + answerText + "</color></b>");
                else if (line == AvatarFourthLine.Red)
                {
                    int slot = red[0];
                    var why = vanillaWhy != null && slot < vanillaWhy.Length ? vanillaWhy[slot] : AvatarUnusable.Unauthored;
                    UIFactory.SetTextRaw(redLine, "<b>" + RedText(why, AvatarGridRules.TileDigit(slot)) + "</b>");
                }
            }
            HoldWidths();
        }

        /// <summary>The block under the grid (L2): its top under the grid, the rings
        /// and the digits when they stand below; the rows as tall as the room to the
        /// page's first row allows, so the block ends ClearPixels above that row.</summary>
        private static void Layout(List<CharacterCreatorPortrait> grid, Transform gridT, Transform host, float font)
        {
            var crt = choices.GetComponent<RectTransform>();
            var grt = gridT as RectTransform;
            if (crt == null || grt == null) return;
            var gridBox = LocalBox(grt, host);
            float tileBottom = float.MaxValue;
            foreach (var p in grid) tileBottom = Mathf.Min(tileBottom, LocalBox(p.transform as RectTransform, host).YMin);
            if (tileBottom == float.MaxValue) tileBottom = gridBox.YMin;
            float top = AvatarGridRules.BlockTop(gridBox.YMin, tileBottom, font, !digitsAbove);
            string rowName;
            float rowTop;
            bool found = FirstRowTop(host, gridBox, out rowTop, out rowName);
            float room = found ? top - rowTop : 0f;
            AvatarBox gridScreen;
            float px = ScreenBox(grt, out gridScreen) && gridBox.Height > 0f ? gridScreen.Height / gridBox.Height : 1f;
            float clear = AvatarGridRules.ClearPixels / Mathf.Max(0.01f, px);
            float h = AvatarGridRules.RowHeightFor(room, font, clear);
            bool fits = AvatarGridRules.BlockFits(room, font, h, clear);
            if (!Mathf.Approximately(h, rowHeight)) ApplyRowHeight(h);
            float blockH = AvatarGridRules.BlockHeight(h, font);
            crt.sizeDelta = new Vector2(crt.sizeDelta.x, blockH);
            crt.position = host.TransformPoint(new Vector3((gridBox.XMin + gridBox.XMax) / 2f, top, 0f));
            if (blockLines >= 6) return;
            float blockBottomPx, rowTopPx = 0f;
            ScreenY(host, top - blockH, out blockBottomPx);
            if (found) ScreenY(host, rowTop, out rowTopPx);
            string line = "[AVATAR] the block under the grid: rows " + F(h) + ", line " + F(AvatarGridRules.FourthHeight(font))
                + ", font " + F(font) + ", block " + F(blockH) + " of room " + F(room) + " units; screen " + Screen.width + "x" + Screen.height
                + ", " + F(px) + " px per unit: block bottom " + F(blockBottomPx) + " px, "
                + (found ? "first row " + rowName + " top " + F(rowTopPx) + " px, clear " + F(blockBottomPx - rowTopPx) + " px -> " + (fits ? "FITS" : "DOES NOT FIT")
                         : "no row under the grid") + "; " + Scaler(host);
            if (line == lastBlockLine) return;
            lastBlockLine = line;
            blockLines++;
            Plugin.Log.LogInfo(line);
        }

        private static void ApplyRowHeight(float h)
        {
            rowHeight = h;
            for (int i = 0; i < rows.Length; i++)
            {
                if (rows[i] == null) continue;
                var go = rows[i].gameObject;
                HoldHeight(go, h);
                try { var lmb = go.GetComponent<ListMenuButton>(); if (lmb != null) lmb.setBarHeight = h; } catch { }
            }
        }

        /// <summary>The top of the page's first row under the grid, in the host's
        /// space: the highest top among the shown rows of the game's menu (never a
        /// choice row) that stand under the grid and across it; a row that shows its
        /// bar taller than its rect counts the bar.</summary>
        private static bool FirstRowTop(Transform host, AvatarBox gridBox, out float top, out string name)
        {
            top = float.MinValue;
            name = null;
            if (pageRows == null) return false;
            foreach (var row in pageRows)
            {
                if (row == null || !row.gameObject.activeInHierarchy) continue;
                if (MainMenuRowRules.IsModRow(row.gameObject.name)) continue;
                if (choices != null && row.transform.IsChildOf(choices.transform)) continue;
                var b = LocalBox(row.transform as RectTransform, host);
                float t = b.YMax;
                try
                {
                    if (!row.hideBar && row.setBarHeight > b.Height) t = (b.YMin + b.YMax) / 2f + row.setBarHeight / 2f;
                }
                catch { }
                if (t > gridBox.YMin || b.XMax <= gridBox.XMin || b.XMin >= gridBox.XMax) continue;
                if (t > top) { top = t; name = row.gameObject.name; }
            }
            return name != null;
        }

        /// <summary>The container, the three rows and the line under them, built once
        /// per grid object. False when the template cannot be found yet (the next tick
        /// tries again).</summary>
        private static bool Build(Transform host, CharacterCreatorPortrait tile, float font)
        {
            var template = Template();
            if (template == null)
            {
                if (!loggedNoTemplate) { loggedNoTemplate = true; Plugin.Log.LogWarning("[AVATAR] no QUIT row to clone the choices from yet"); }
                return false;
            }
            float tileH = TileHeight(tile);
            rowFont = font;
            rowHeight = AvatarGridRules.RowHeightNominal(font);
            float lineH = AvatarGridRules.FourthHeight(font);
            choices = new GameObject(ChoicesName);
            choices.transform.SetParent(host, false);
            var crt = choices.AddComponent<RectTransform>();
            crt.pivot = new Vector2(0.5f, 1f);
            crt.sizeDelta = new Vector2(600f, AvatarGridRules.BlockHeight(rowHeight, font));
            try
            {
                var le = choices.AddComponent(UIFactory.tLE);
                UIFactory.tLE.GetProperty("ignoreLayout", BindingFlags.Public | BindingFlags.Instance)?.SetValue(le, true);
            }
            catch { }
            UIFactory.AddVLG(choices, spacing: AvatarGridRules.RowSpacing, forceExpandW: false, forceExpandH: false);
            AlignUpperCenter(choices);
            AvatarChoice[] kinds = { AvatarChoice.Auto, AvatarChoice.Modded, AvatarChoice.Vanilla };
            for (int i = 0; i < kinds.Length; i++) rows[i] = Clone(template, kinds[i]);
            redLine = UIFactory.CreateText(RedLineName, choices.transform, "", AvatarGridRules.FourthFont(font), Color.white,
                UIFactory.AlignMidCenter, sizeDelta: new Vector2(600f, lineH), raycastTarget: false);
            redLineGO = ((Component)redLine).gameObject;
            UIFactory.AddLE(redLineGO, minH: lineH, prefH: lineH);
            pageRows = PageRows();
            widthsGeneration = -1;
            if (!loggedLayout)
            {
                loggedLayout = true;
                Plugin.Log.LogInfo("[AVATAR] the choices stand under the grid: host " + host.name + ", grid " + tile.transform.parent.name
                    + ", tile height " + F(tileH) + ", row font " + F(rowFont) + ", row height " + F(rowHeight)
                    + ", template " + template.gameObject.name + ", tile navigation " + NavigationMode(tile.gameObject)
                    + ", menu rows " + (pageRows != null ? pageRows.Length : 0));
            }
            return true;
        }

        /// <summary>The game's QUIT row of the main menu (under its MainMenuHandler,
        /// active or not: the main page is hidden while the preset page is up).</summary>
        private static ListMenuButton Template()
        {
            return MainMenuRows.FindQuitRow(PageRows(), null);
        }

        /// <summary>Every row of the game's main menu (under its MainMenuHandler),
        /// shown or not.</summary>
        private static ListMenuButton[] PageRows()
        {
            var found = new List<ListMenuButton>();
            foreach (var b in Resources.FindObjectsOfTypeAll<ListMenuButton>())
            {
                if (b == null || !b.gameObject.scene.IsValid()) continue;
                bool underMenu = false;
                for (var t = b.transform; t != null && !underMenu; t = t.parent)
                    if (t.GetComponent<MainMenuHandler>() != null) underMenu = true;
                if (underMenu) found.Add(b);
            }
            return found.ToArray();
        }

        private static AvatarChoiceRow Clone(ListMenuButton template, AvatarChoice kind)
        {
            var clone = UnityEngine.Object.Instantiate(template.gameObject, choices.transform);
            clone.name = MainMenuRowRules.ChoiceRowPrefix + kind;
            if (clone.GetComponent<CompetitiveMenuButton>() != null)
            {
                Plugin.Log.LogWarning("[AVATAR] the clone carries the mod row's component; no choice row is made");
                clone.SetActive(false);
                UnityEngine.Object.Destroy(clone);
                return null;
            }
            try { var quit = clone.GetComponent<QuitButton>(); if (quit != null) UnityEngine.Object.Destroy(quit); } catch { }
            try { var back = clone.GetComponent<GoBack>(); if (back != null) UnityEngine.Object.Destroy(back); } catch { }
            try
            {
                var lmb = clone.GetComponent<ListMenuButton>();
                if (lmb != null) { lmb.hideBar = false; lmb.setBarHeight = rowHeight; }
            }
            catch { }
            UIFactory.AddLE(clone, minH: rowHeight, prefH: rowHeight, prefW: 600f);
            HoldHeight(clone, rowHeight);
            SetNavigationAutomatic(clone);
            var row = clone.AddComponent<AvatarChoiceRow>();
            row.Init(kind, rowFont);
            return row;
        }

        /// <summary>Each row's box holds the longest form of its words in the five
        /// languages (the rule of UIFactory.HoldLongest: each form measured as the
        /// row draws it, in bold, two units over), over every value the row can
        /// show; the line under them holds the longest form of each answer and of
        /// each red line; the container takes the widest. Measured again when the
        /// catalogue changes.</summary>
        private static void HoldWidths()
        {
            if (widthsGeneration == I18n.CatalogueGeneration) return;
            float w = 0f;
            for (int i = 0; i < rows.Length; i++)
            {
                if (rows[i] == null) continue;
                w = Mathf.Max(w, rows[i].Longest(AllValues(rows[i].Kind)));
            }
            if (redLine != null)
            {
                float line = 0f;
                foreach (var f in FourthLineForms())
                    line = Mathf.Max(line, UIFactory.MeasureTextWidth(redLine, "<b>" + f + "</b>"));
                if (line > 0f) w = Mathf.Max(w, Mathf.Ceil(line) + 2f);
            }
            if (!(w > 0f)) return;
            widthsGeneration = I18n.CatalogueGeneration;
            rowWidth = w;
            for (int i = 0; i < rows.Length; i++)
                if (rows[i] != null) { UIFactory.SetPrefW(rows[i].gameObject, w); UIFactory.SetMinW(rows[i].gameObject, w); }
            if (redLineGO != null) { UIFactory.SetPrefW(redLineGO, w); UIFactory.SetMinW(redLineGO, w); }
            var crt = choices != null ? choices.GetComponent<RectTransform>() : null;
            if (crt != null) crt.sizeDelta = new Vector2(w, crt.sizeDelta.y);
        }

        /// <summary>Every text the line under the rows can show, in every language:
        /// each answer, and each red line with the widest digit.</summary>
        internal static List<string> FourthLineForms()
        {
            var all = new List<string>();
            all.AddRange(I18n.AllForms("Change this in the menu, outside a game room"));
            all.AddRange(I18n.AllForms("Your own avatar is being put back first: try again in a moment"));
            all.AddRange(I18n.AllForms("No preset has been customised yet: build one in the character menu first"));
            all.AddRange(I18n.AllForms("No preset an unmodded player can see yet: build one from base-game items only"));
            foreach (var f in I18n.AllForms("<color=#FF6B6B>Red ring</color> on preset {0}: it has items an unmodded player cannot see, so it is not used as your vanilla avatar"))
                all.Add(f.Replace("{0}", "8"));
            foreach (var f in I18n.AllForms("<color=#FF6B6B>Red ring</color> on preset {0}: it has never been customised, so it is not used as your vanilla avatar"))
                all.Add(f.Replace("{0}", "8"));
            return all;
        }

        /// <summary>Every text a row can show, in every language: each form of its
        /// words with each form of each value put in.</summary>
        internal static List<string> AllValues(AvatarChoice kind)
        {
            var all = new List<string>();
            if (kind == AvatarChoice.Auto)
            {
                all.AddRange(I18n.AllForms("Avatar auto-switch: <color=#88FF88>ON</color>"));
                all.AddRange(I18n.AllForms("Avatar auto-switch: <color=#FF9966>OFF</color>"));
                return all;
            }
            string words = kind == AvatarChoice.Modded ? "Modded avatar, <color=#FFD94D>gold ring</color>: {0}"
                                                       : "Vanilla avatar, <color=#7FD4FF>blue ring</color>: {0}";
            var values = new List<string>();
            values.AddRange(I18n.AllForms("None"));
            foreach (var f in I18n.AllForms("Preset {0}")) values.Add(f.Replace("{0}", "8"));
            foreach (var f in I18n.AllForms(words))
                foreach (var v in values) all.Add(f.Replace("{0}", v));
            return all;
        }

        // ---- the click --------------------------------------------------------------

        /// <summary>A row's click: one step of its choice through item 19's own
        /// setter, behind the write gate, read live at the click. A press that would
        /// change nothing is answered in the line under the rows (AvatarGridRules.
        /// Refusal) and returns false, so the row plays the game's Nope. The rings,
        /// the numbers and the rows follow at once.</summary>
        internal static bool Step(AvatarChoice kind)
        {
            if (CompetitiveUI.InputOwnedOverMenu) return false;
            bool inRoom = false, unreadable = false;
            try { inRoom = Photon.Pun.PhotonNetwork.InRoom && !Photon.Pun.PhotonNetwork.OfflineMode; } catch { unreadable = true; }
            int heldHome = -1;
            try { if (Plugin.AvatarHomeSlot != null) heldHome = Plugin.AvatarHomeSlot.Value; } catch { unreadable = true; }
            var s = AvatarDefaults.ReadSetting();
            bool[] allowed = kind == AvatarChoice.Modded ? AvatarDefaults.ModdedAllowed()
                           : kind == AvatarChoice.Vanilla ? AvatarDefaults.VanillaAllowed() : null;
            int current = kind == AvatarChoice.Modded ? s.Modded : kind == AvatarChoice.Vanilla ? s.Vanilla : -1;
            var why = AvatarGridRules.Refusal(kind, inRoom, unreadable, heldHome, current, allowed);
            if (why != AvatarRefusal.None)
            {
                answerText = AnswerText(why);
                answerUntil = Time.unscaledTime + AvatarGridRules.AnswerSeconds;
                Plugin.Log.LogInfo("[AVATAR] the " + kind + " choice refused: " + why + "; answered: " + answerText);
                AvatarDefaults.RepaintNow();
                return false;
            }
            switch (kind)
            {
                case AvatarChoice.Auto:
                    AvatarDefaults.SetAuto(!s.Auto);
                    break;
                case AvatarChoice.Modded:
                    AvatarDefaults.SetModded(AvatarGridRules.NextChoice(s.Modded, allowed));
                    break;
                case AvatarChoice.Vanilla:
                    AvatarDefaults.SetVanilla(AvatarGridRules.NextChoice(s.Vanilla, allowed));
                    break;
            }
            answerUntil = -1f;
            AvatarDefaults.RepaintNow();
            return true;
        }

        // ---- measuring ---------------------------------------------------------------

        /// <summary>A RectTransform's box in another transform's local space.</summary>
        private static AvatarBox LocalBox(RectTransform rt, Transform space)
        {
            if (rt == null || space == null) return new AvatarBox(0f, 0f, 0f, 0f);
            rt.GetWorldCorners(corners);
            float x0 = float.MaxValue, y0 = float.MaxValue, x1 = float.MinValue, y1 = float.MinValue;
            for (int c = 0; c < 4; c++)
            {
                var p = space.InverseTransformPoint(corners[c]);
                x0 = Mathf.Min(x0, p.x); y0 = Mathf.Min(y0, p.y); x1 = Mathf.Max(x1, p.x); y1 = Mathf.Max(y1, p.y);
            }
            return new AvatarBox(x0, y0, x1, y1);
        }

        /// <summary>A RectTransform's box in screen pixels (y up), through its canvas's
        /// camera: a ScreenSpaceOverlay canvas's world corners are screen points already.</summary>
        private static bool ScreenBox(RectTransform rt, out AvatarBox box)
        {
            box = new AvatarBox(0f, 0f, 0f, 0f);
            if (rt == null) return false;
            bool overlay;
            var cam = UiCamera(rt, out overlay);
            rt.GetWorldCorners(corners);
            float x0 = float.MaxValue, y0 = float.MaxValue, x1 = float.MinValue, y1 = float.MinValue;
            for (int c = 0; c < 4; c++)
            {
                Vector3 p = overlay || cam == null ? corners[c] : cam.WorldToScreenPoint(corners[c]);
                x0 = Mathf.Min(x0, p.x); y0 = Mathf.Min(y0, p.y); x1 = Mathf.Max(x1, p.x); y1 = Mathf.Max(y1, p.y);
            }
            box = new AvatarBox(x0, y0, x1, y1);
            return true;
        }

        private static bool ScreenY(Transform space, float localY, out float y)
        {
            bool overlay;
            var cam = UiCamera(space, out overlay);
            var w = space.TransformPoint(new Vector3(0f, localY, 0f));
            y = overlay || cam == null ? w.y : cam.WorldToScreenPoint(w).y;
            return true;
        }

        /// <summary>The nearest canvas's camera (renderMode 0, ScreenSpaceOverlay,
        /// has none and sets overlay).</summary>
        private static Camera UiCamera(Transform t, out bool overlay)
        {
            overlay = false;
            try
            {
                var tc = UIFactory.tCanvas;
                if (tc == null) return null;
                var bf = BindingFlags.Public | BindingFlags.Instance;
                for (; t != null; t = t.parent)
                {
                    var cc = t.GetComponent(tc);
                    if (cc == null) continue;
                    var rm = tc.GetProperty("renderMode", bf)?.GetValue(cc);
                    if (rm != null && Convert.ToInt32(rm) == 0) { overlay = true; return null; }
                    var cam = tc.GetProperty("worldCamera", bf)?.GetValue(cc) as Camera;
                    return cam != null ? cam : Camera.main;
                }
            }
            catch { }
            return null;
        }

        private static RectTransform RootCanvasRect(Transform t)
        {
            RectTransform found = null;
            var tc = UIFactory.tCanvas;
            if (tc == null) return null;
            for (; t != null; t = t.parent)
                if (t.GetComponent(tc) != null) found = t as RectTransform;
            return found;
        }

        /// <summary>The root canvas's scaler, as the L2 line reports it (the numbers
        /// at another window size follow from it).</summary>
        private static string Scaler(Transform host)
        {
            try
            {
                var root = RootCanvasRect(host);
                var ts = UIFactory.tCanvasScaler;
                var sc = root != null && ts != null ? root.GetComponent(ts) : null;
                if (sc == null) return "no canvas scaler";
                var bf = BindingFlags.Public | BindingFlags.Instance;
                return "scaler " + ts.GetProperty("uiScaleMode", bf)?.GetValue(sc) + ", reference " + ts.GetProperty("referenceResolution", bf)?.GetValue(sc)
                    + ", match " + ts.GetProperty("matchWidthOrHeight", bf)?.GetValue(sc) + ", canvas " + F(root.rect.width) + "x" + F(root.rect.height);
            }
            catch { return "scaler unread"; }
        }

        private static Type graphicType;

        private static Type GraphicType()
        {
            if (graphicType != null) return graphicType;
            for (var t = UIFactory.tImage; t != null; t = t.BaseType)
                if (t.Name == "Graphic") { graphicType = t; break; }
            return graphicType;
        }

        private static float Alpha(Component g, Type tGraphic)
        {
            try
            {
                var c = tGraphic.GetProperty("color", BindingFlags.Public | BindingFlags.Instance)?.GetValue(g);
                return c is Color col ? col.a : 1f;
            }
            catch { return 1f; }
        }

        private static string Masks(Transform t)
        {
            var names = new List<string>();
            for (; t != null; t = t.parent)
            {
                if (UIFactory.tMask != null && t.GetComponent(UIFactory.tMask) != null) names.Add(t.name);
                else if (UIFactory.tRectMask2D != null && t.GetComponent(UIFactory.tRectMask2D) != null) names.Add(t.name);
            }
            return names.Count == 0 ? "none" : string.Join(", ", names.ToArray());
        }

        // ---- helpers ----------------------------------------------------------------

        private static void AlignUpperCenter(GameObject vlgOwner)
        {
            try
            {
                var t = vlgOwner.GetComponent("VerticalLayoutGroup");
                if (t == null) return;
                var p = t.GetType().GetProperty("childAlignment", BindingFlags.Public | BindingFlags.Instance);
                if (p != null) p.SetValue(t, Enum.ToObject(p.PropertyType, 1));   // TextAnchor.UpperCenter
            }
            catch { }
        }

        /// <summary>Every LayoutElement the clone carries (the template's own among
        /// them) asks the row's height: the layout takes the largest of equal
        /// priority, so the main page's own row height would win otherwise.</summary>
        private static void HoldHeight(GameObject go, float h)
        {
            try
            {
                if (UIFactory.tLE == null) return;
                var bf = BindingFlags.Public | BindingFlags.Instance;
                var minH = UIFactory.tLE.GetProperty("minHeight", bf);
                var prefH = UIFactory.tLE.GetProperty("preferredHeight", bf);
                foreach (var le in go.GetComponents(UIFactory.tLE))
                {
                    minH?.SetValue(le, h);
                    prefH?.SetValue(le, h);
                }
            }
            catch { }
        }

        /// <summary>The clone's Selectable navigation becomes Automatic: the QUIT
        /// row's own may name the main page's rows, which are hidden on this page.</summary>
        private static void SetNavigationAutomatic(GameObject go)
        {
            try
            {
                if (UIFactory.tButton == null) return;
                var btn = go.GetComponent(UIFactory.tButton);
                var navProp = btn != null ? UIFactory.tButton.GetProperty("navigation", BindingFlags.Public | BindingFlags.Instance) : null;
                if (navProp == null) return;
                object nav = navProp.GetValue(btn);
                var mode = nav.GetType().GetProperty("mode", BindingFlags.Public | BindingFlags.Instance);
                if (mode == null) return;
                mode.SetValue(nav, Enum.ToObject(mode.PropertyType, 3));   // Navigation.Mode.Automatic
                navProp.SetValue(btn, nav);
            }
            catch { }
        }

        private static string NavigationMode(GameObject go)
        {
            try
            {
                Component sel = null;
                foreach (var c in go.GetComponents<Component>())
                    if (c != null && UIFactory.tButton != null && UIFactory.tButton.BaseType != null && UIFactory.tButton.BaseType.IsInstanceOfType(c)) { sel = c; break; }
                if (sel == null) return "no selectable";
                var nav = sel.GetType().GetProperty("navigation", BindingFlags.Public | BindingFlags.Instance)?.GetValue(sel);
                return nav != null ? Convert.ToString(nav.GetType().GetProperty("mode")?.GetValue(nav)) : "unread";
            }
            catch { return "unread"; }
        }

        private static string F(float v) { return v.ToString("0.#", System.Globalization.CultureInfo.InvariantCulture); }
    }

    /// <summary>The choices stand while the grid is shown and go when it goes: the
    /// game closes its preset page by hiding the grid, not the object the choices
    /// stand on, so the container hides itself when the grid it was painted for is
    /// no longer active (or destroyed). The ring painter, which paints only a shown
    /// grid, shows it again.</summary>
    internal sealed class AvatarChoicesWatch : MonoBehaviour
    {
        internal Transform Grid;

        private void LateUpdate()
        {
            if (Grid == null || !Grid.gameObject.activeInHierarchy) gameObject.SetActive(false);
        }
    }

    /// <summary>One choice row on the game's preset page: a clone of the game's QUIT
    /// row. Its Button's click is cleared and re-wired by reflection once in Start
    /// (every listener the template carried, runtime and persistent, switched off;
    /// the click through ClickGuard, 0.2 s per control), and its words re-asserted
    /// five times a second from a cached string, in bold (the game's ListMenuButton
    /// takes the bold style off a row it deselects, and resets a row's text after a
    /// page change); no lookup runs per frame.</summary>
    internal sealed class AvatarChoiceRow : MonoBehaviour
    {
        internal AvatarChoice Kind;
        private object tmp;
        private PropertyInfo textProp;
        private string label = "";
        private float enforceTimer;
        private float fontSize;
        private bool wired;

        internal void Init(AvatarChoice kind, float font)
        {
            Kind = kind;
            fontSize = font;
            try
            {
                var t = MainMenuRows.TmpTextType;
                if (t != null)
                {
                    tmp = GetComponentInChildren(t, true);
                    textProp = MainMenuRows.TmpTextProp;
                    var fs = t.GetProperty("fontSize", BindingFlags.Public | BindingFlags.Instance);
                    if (tmp != null && fs != null) fs.SetValue(tmp, font);
                    var auto = t.GetProperty("enableAutoSizing", BindingFlags.Public | BindingFlags.Instance);
                    if (tmp != null && auto != null) auto.SetValue(tmp, false);
                    var rich = t.GetProperty("richText", BindingFlags.Public | BindingFlags.Instance);
                    if (tmp != null && rich != null) rich.SetValue(tmp, true);
                }
            }
            catch { }
        }

        /// <summary>The words the row shows now (the painter's), bold.</summary>
        internal void Show(string words)
        {
            label = "<b>" + (words ?? "") + "</b>";
            Assert();
        }

        /// <summary>The widest of the given texts as this row draws them, two units over.</summary>
        internal float Longest(List<string> texts)
        {
            if (tmp == null) return 0f;
            float w = 0f;
            foreach (var s in texts) w = Mathf.Max(w, UIFactory.MeasureTextWidth(tmp, "<b>" + s + "</b>"));
            return w > 0f ? Mathf.Ceil(w) + 2f : 0f;
        }

        private void Start()
        {
            wired = TryWire();
            if (!wired) Plugin.Log.LogWarning("[AVATAR] the " + Kind + " choice row could not be wired; it takes no click");
        }

        private bool TryWire()
        {
            try
            {
                var bt = UIFactory.tButton;
                if (bt == null) return false;
                var btn = GetComponent(bt);
                if (btn == null) return false;
                var onClick = bt.GetProperty("onClick", BindingFlags.Public | BindingFlags.Instance)?.GetValue(btn) as UnityEngine.Events.UnityEventBase;
                if (onClick == null) return false;
                onClick.RemoveAllListeners();
                for (int i = 0; i < onClick.GetPersistentEventCount(); i++)
                    onClick.SetPersistentListenerState(i, UnityEngine.Events.UnityEventCallState.Off);
                var add = onClick.GetType().GetMethod("AddListener");
                if (add == null) return false;
                UnityEngine.Events.UnityAction action = OnClick;
                add.Invoke(onClick, new object[] { action });
                return true;
            }
            catch (Exception ex) { Plugin.Log.LogWarning("[AVATAR] choice row wiring failed: " + ex.Message); return false; }
        }

        private void LateUpdate()
        {
            enforceTimer += Time.unscaledDeltaTime;
            if (enforceTimer < 0.2f) return;
            enforceTimer = 0f;
            Assert();
        }

        private void Assert()
        {
            if (tmp == null || textProp == null) return;
            try { if ((textProp.GetValue(tmp) as string) != label) textProp.SetValue(tmp, label); }
            catch { }
        }

        private void OnClick()
        {
            if (!ClickGuard.Claim(this)) return;
            if (AvatarGridControls.Step(Kind)) return;
            try { var lmb = GetComponent<ListMenuButton>(); if (lmb != null) lmb.Nope(); } catch { }
        }
    }
}
