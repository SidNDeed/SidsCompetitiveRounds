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
    /// The numbers: a child of each tile (never a sibling: the game's ShownFace walks
    /// the grid's children and reads each one's Frame), an opaque plate in the tile's
    /// upper left corner with a bold digit (AvatarGridRules.TileDigit, the rule
    /// PresetLabel uses too). Neither the plate nor the digit is a raycast target,
    /// so the tile's own left and right click work as before.
    ///
    /// The choices: three rows cloned from the game's own QUIT row (MainMenuRows.
    /// FindQuitRow; its QuitButton and GoBack components destroyed, every listener of
    /// its click switched off), so the mouse, the keyboard and a controller reach
    /// them as they reach the game's other rows. A click (ClickGuard, 0.2 s) steps
    /// its choice to the next allowed value through item 19's own setters, behind
    /// the same write gate as before (AvatarGridRules.WriteAllowed); a refusal is the
    /// game's own Nope on the row. Under them, one line in the red ring's colour
    /// while a preset is not offered as the vanilla avatar. They stand on the grid's
    /// parent's parent, ignored by its layout (where the rings' legend stood). Every
    /// object is built through UIFactory or reflection; mainMenuGroup, the menu's
    /// raycaster and the EventSystem are never touched.</summary>
    internal static class AvatarGridControls
    {
        private const string NumberName = "CR_AvatarNumber";
        private const string ChoicesName = "CR_AvatarChoices";
        private const string RedLineName = "CR_AvatarRedLine";

        private static GameObject choices;
        private static readonly AvatarChoiceRow[] rows = new AvatarChoiceRow[3];
        private static object redLine;
        private static GameObject redLineGO;
        private static bool loggedLayout;
        private static bool loggedNoTemplate;
        private static int widthsGeneration = -1;
        private static float rowWidth;
        private static float rowFont, rowHeight;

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

        internal static string RedText(string digits)
        {
            return I18n.TrF("<color=#FF6B6B>Red ring</color>: items an unmodded player cannot see, so not offered as your vanilla avatar: {0}", digits);
        }

        // ---- painting ----------------------------------------------------------------

        /// <summary>From the ring painter, with the grid it painted, the setting it
        /// read and, per slot, whether the slot is offered as the vanilla avatar.</summary>
        internal static void Paint(List<CharacterCreatorPortrait> grid, AvatarSetting s, bool[] vanillaAllowed)
        {
            if (grid == null || grid.Count == 0) return;
            foreach (var p in grid)
            {
                try { PaintNumber(p); } catch { }
            }
            try { PaintChoices(grid, s, vanillaAllowed); }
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

        private static void PaintNumber(CharacterCreatorPortrait p)
        {
            int slot = p.transform.GetSiblingIndex();
            var t = p.transform.Find(NumberName);
            GameObject plate;
            if (t == null)
            {
                var tileRt = p.transform as RectTransform;
                float tileH = TileHeight(p), tileW = tileRt != null ? tileRt.rect.width : 0f;
                float side, font, inset;
                AvatarGridRules.Plate(tileH, out side, out font, out inset);
                Color plateColor, digitColor;
                ColorUtility.TryParseHtmlString(AvatarGridRules.PlateColor, out plateColor);
                ColorUtility.TryParseHtmlString(AvatarGridRules.DigitColor, out digitColor);
                plate = UIFactory.CreatePanel(NumberName, p.transform, plateColor, new Vector2(side, side));
                SetRaycast(plate, false);
                var rt = plate.GetComponent<RectTransform>();
                rt.anchorMin = rt.anchorMax = rt.pivot = new Vector2(0f, 1f);
                rt.sizeDelta = new Vector2(side, side);
                rt.anchoredPosition = new Vector2(inset, -inset);
                var txt = UIFactory.CreateText("Digit", plate.transform, "", font, digitColor, UIFactory.AlignMidCenter,
                    sizeDelta: new Vector2(side, side), raycastTarget: false);
                var trt = ((Component)txt).GetComponent<RectTransform>();
                trt.anchorMin = Vector2.zero; trt.anchorMax = Vector2.one;
                trt.offsetMin = Vector2.zero; trt.offsetMax = Vector2.zero;
                UIFactory.SetTextRaw(txt, "<b>" + AvatarGridRules.TileDigit(slot) + "</b>");
                if (slot == 0)
                    Plugin.Log.LogInfo("[AVATAR] the tiles' numbers: tile " + F(tileW) + " x " + F(tileH) + ", plate " + F(side)
                        + ", digit " + F(font) + ", inset " + F(inset) + ", off the middle " + AvatarGridRules.PlateOffMiddle(tileW, tileH, side, inset)
                        + ", contrast " + AvatarGridRules.DigitContrast().ToString("0.0", System.Globalization.CultureInfo.InvariantCulture));
            }
            else plate = t.gameObject;
            if (!plate.activeSelf) plate.SetActive(true);
            plate.transform.SetAsLastSibling();   // over the ring, which the painter set last just before
        }

        private static void PaintChoices(List<CharacterCreatorPortrait> grid, AvatarSetting s, bool[] vanillaAllowed)
        {
            var gridT = grid[0].transform.parent;
            var host = gridT != null ? gridT.parent : null;
            if (host == null) return;
            if (choices == null)
            {
                var old = host.Find(ChoicesName);
                if (old != null) UnityEngine.Object.Destroy(old.gameObject);
                if (!Build(host, grid[0])) return;
            }
            // Gone when the grid goes: the watch hides the choices the frame the
            // grid is no longer shown; the painter shows them again with the rings.
            var watch = choices.GetComponent<AvatarChoicesWatch>();
            if (watch == null) watch = choices.AddComponent<AvatarChoicesWatch>();
            watch.Grid = gridT;
            if (!choices.activeSelf) choices.SetActive(true);
            // Directly under the grid: the container's top edge 6 units below the grid's rect.
            var crt = choices.GetComponent<RectTransform>();
            var grt = gridT as RectTransform;
            if (crt != null && grt != null)
            {
                var r = grt.rect;
                crt.position = grt.TransformPoint(new Vector3(r.center.x, r.yMin - 6f, 0f));
            }
            if (rows[0] != null) rows[0].Show(AutoText(s.Auto));
            if (rows[1] != null) rows[1].Show(ModdedText(s.Modded));
            if (rows[2] != null) rows[2].Show(VanillaText(s.Vanilla));
            var skipped = new List<string>();
            for (int i = 0; vanillaAllowed != null && i < vanillaAllowed.Length; i++)
                if (!vanillaAllowed[i]) skipped.Add(AvatarGridRules.TileDigit(i));
            bool showRed = skipped.Count > 0;
            if (redLineGO != null)
            {
                if (redLineGO.activeSelf != showRed) redLineGO.SetActive(showRed);
                if (showRed) UIFactory.SetTextRaw(redLine, "<b>" + RedText(string.Join(", ", skipped.ToArray())) + "</b>");
            }
            HoldWidths();
        }

        /// <summary>The container, the three rows and the red line, built once per
        /// grid object. False when the template cannot be found yet (the next tick
        /// tries again).</summary>
        private static bool Build(Transform host, CharacterCreatorPortrait tile)
        {
            var template = Template();
            if (template == null)
            {
                if (!loggedNoTemplate) { loggedNoTemplate = true; Plugin.Log.LogWarning("[AVATAR] no QUIT row to clone the choices from yet"); }
                return false;
            }
            float tileH = TileHeight(tile);
            rowFont = Mathf.Clamp(tileH > 0f ? tileH * 0.16f : 24f, 18f, 40f);
            rowHeight = Mathf.Ceil(rowFont * 1.6f);
            choices = new GameObject(ChoicesName);
            choices.transform.SetParent(host, false);
            var crt = choices.AddComponent<RectTransform>();
            crt.pivot = new Vector2(0.5f, 1f);
            crt.sizeDelta = new Vector2(600f, rowHeight * 3f + rowFont * 1.4f + 12f);
            try
            {
                var le = choices.AddComponent(UIFactory.tLE);
                UIFactory.tLE.GetProperty("ignoreLayout", BindingFlags.Public | BindingFlags.Instance)?.SetValue(le, true);
            }
            catch { }
            UIFactory.AddVLG(choices, spacing: 2, forceExpandW: false, forceExpandH: false);
            AlignUpperCenter(choices);
            AvatarChoice[] kinds = { AvatarChoice.Auto, AvatarChoice.Modded, AvatarChoice.Vanilla };
            for (int i = 0; i < kinds.Length; i++) rows[i] = Clone(template, kinds[i]);
            redLine = UIFactory.CreateText(RedLineName, choices.transform, "", Mathf.Round(rowFont * 0.8f), Color.white,
                UIFactory.AlignMidCenter, sizeDelta: new Vector2(600f, Mathf.Ceil(rowFont * 1.4f)), raycastTarget: false);
            redLineGO = ((Component)redLine).gameObject;
            UIFactory.AddLE(redLineGO, minH: Mathf.Ceil(rowFont * 1.4f), prefH: Mathf.Ceil(rowFont * 1.4f));
            widthsGeneration = -1;
            if (!loggedLayout)
            {
                loggedLayout = true;
                Plugin.Log.LogInfo("[AVATAR] the choices stand under the grid: host " + host.name + ", grid " + tile.transform.parent.name
                    + ", tile height " + F(tileH) + ", row font " + F(rowFont) + ", row height " + F(rowHeight)
                    + ", template " + template.gameObject.name + ", tile navigation " + NavigationMode(tile.gameObject));
            }
            return true;
        }

        /// <summary>The game's QUIT row of the main menu (under its MainMenuHandler,
        /// active or not: the main page is hidden while the preset page is up).</summary>
        private static ListMenuButton Template()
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
            return MainMenuRows.FindQuitRow(found.ToArray(), null);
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
        /// show; the container takes the widest row. Measured again when the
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
                float red = 0f;
                foreach (var f in I18n.AllForms("<color=#FF6B6B>Red ring</color>: items an unmodded player cannot see, so not offered as your vanilla avatar: {0}"))
                    red = Mathf.Max(red, UIFactory.MeasureTextWidth(redLine, "<b>" + f.Replace("{0}", "1, 2, 3, 4, 5, 6, 7, 8") + "</b>"));
                if (red > 0f) w = Mathf.Max(w, Mathf.Ceil(red) + 2f);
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
        /// setter, behind the write gate, read live at the click. The rings, the
        /// numbers and the rows follow at once.</summary>
        internal static bool Step(AvatarChoice kind)
        {
            if (CompetitiveUI.InputOwnedOverMenu) return false;
            bool inRoom = false, unreadable = false;
            try { inRoom = Photon.Pun.PhotonNetwork.InRoom && !Photon.Pun.PhotonNetwork.OfflineMode; } catch { unreadable = true; }
            int heldHome = -1;
            try { if (Plugin.AvatarHomeSlot != null) heldHome = Plugin.AvatarHomeSlot.Value; } catch { unreadable = true; }
            if (!AvatarGridRules.WriteAllowed(inRoom, unreadable, heldHome))
            {
                Plugin.Log.LogInfo("[AVATAR] the " + kind + " choice refused: " + (inRoom ? "in a room" : unreadable ? "room state unreadable" : "a restoration of the home face is owed"));
                return false;
            }
            var s = AvatarDefaults.ReadSetting();
            switch (kind)
            {
                case AvatarChoice.Auto:
                    AvatarDefaults.SetAuto(!s.Auto);
                    break;
                case AvatarChoice.Modded:
                    AvatarDefaults.SetModded(AvatarGridRules.NextChoice(s.Modded, AvatarDefaults.ModdedAllowed()));
                    break;
                case AvatarChoice.Vanilla:
                    AvatarDefaults.SetVanilla(AvatarGridRules.NextChoice(s.Vanilla, AvatarDefaults.VanillaAllowed()));
                    break;
            }
            AvatarDefaults.RepaintNow();
            return true;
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

        private static void SetRaycast(GameObject go, bool on)
        {
            try
            {
                if (go == null || UIFactory.tImage == null) return;
                var img = go.GetComponent(UIFactory.tImage);
                if (img != null) UIFactory.tImage.GetProperty("raycastTarget", BindingFlags.Public | BindingFlags.Instance)?.SetValue(img, on);
            }
            catch { }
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
