using System;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Ask 5 (2026-11-08): the
    /// "AVATAR PRESETS" row on the game's main menu and the picker it opens.
    /// The picker shows the eight character-creator face slots labelled 1-8,
    /// each face composed from the game's own CharacterItem sprites the way
    /// vanilla's portrait draws it, and lets the player nominate item 19's two
    /// defaults (AvatarDefaults.SetModded / SetVanilla) and its auto-switch
    /// (SetAuto). It nominates only: it never selects the worn face, writes no
    /// PlayerPrefs and calls neither SelectFace nor ClickButton.
    ///
    /// The row is cloned the way MainMenuInjector clones the mod's own row: the
    /// template is the game's QUIT row (AvatarPickerRules.QuitRow: the QuitButton
    /// component, fallback the TMP text "QUIT" read through reflection; never a row
    /// the mod made), the clone is placed with
    /// SetSiblingIndex only, its QuitButton and GoBack components are destroyed,
    /// its click runs through ClickGuard. Every UI object is built through
    /// UIFactory by reflection; no UnityEngine.UI or TMPro reference. The picker
    /// lives on its own overlay canvas (sortingOrder 30000, a background panel
    /// that swallows clicks), never touches mainMenuGroup, the menu's raycaster
    /// or the EventSystem. The face composition runs once per open and once per
    /// write, never per frame; no reflection lookup sits in a per-frame path.</summary>
    internal static class AvatarPresetPicker
    {
        // ---- D1: the page and the anchor ----------------------------------------
        /// <summary>The anchor is the mod's own main-menu row (its clone name,
        /// set by MainMenuInjector); the new row sits right after it. The
        /// ONLINE-page alternative is this constant and FindAnchorRow().</summary>
        internal const string AnchorRowName = AvatarPickerRules.ModRowName;
        internal const string RowName = AvatarPickerRules.AvatarRowName;

        private static bool rowAdded;
        private static GameObject addedRow;
        private static float checkTimer;
        private static int retryCount;
        private const int MaxRetries = 30;
        private static bool wasInRoom;
        private static bool loggedExhausted;
        private static bool loggedFirst;

        private static Type tmpTextType;
        private static PropertyInfo tmpTextProp;
        private static PropertyInfo imgRaycastProp;

        internal static Type TmpTextType { get { return EnsureTmpText() ? tmpTextType : null; } }
        internal static PropertyInfo TmpTextProp { get { return EnsureTmpText() ? tmpTextProp : null; } }

        /// <summary>Called beside MainMenuInjector.Reset() when the persistent
        /// object respawns, so the row is placed again on the new scene.</summary>
        internal static void Reset()
        {
            rowAdded = false;
            addedRow = null;
            retryCount = 0;
        }

        /// <summary>Once a second from the plugin's Update, beside
        /// MainMenuInjector.TryInject(). The precondition (the anchor row exists)
        /// is checked BEFORE a retry is spent (lore #98: a budget must not tick
        /// while its precondition is unmet); a room closes the picker and costs
        /// nothing; leaving a room refreshes the budget; past the budget the
        /// cadence drops to one try in ten, never to none.</summary>
        internal static void TryPlaceRow()
        {
            checkTimer += Time.deltaTime;
            if (checkTimer < 1f) return;
            checkTimer = 0f;

            bool inRoom = false;
            try { inRoom = Photon.Pun.PhotonNetwork.InRoom && !Photon.Pun.PhotonNetwork.OfflineMode; } catch { }
            if (inRoom)
            {
                wasInRoom = true;
                if (IsOpen) Close();
                return;
            }
            if (wasInRoom)
            {
                wasInRoom = false;
                retryCount = 0;
                loggedExhausted = false;
            }

            if (rowAdded && addedRow != null)
            {
                SyncPadding(addedRow.transform.parent, addedRow);   // one compare once the list is moved
                return;
            }
            if (rowAdded && addedRow == null)
            {
                rowAdded = false;          // the scene rebuilt the menu
                retryCount = 0;
            }

            // Codex r1 M1: the row's Button is rewired through UIFactory's cached
            // Button type, and the menu can be up before InitTypes runs (~3 s
            // after start); until the types resolve the row is not placed. A
            // precondition like the anchor's: no retry spent.
            if (UIFactory.tButton == null && !UIFactory.InitTypes()) return;

            ListMenuButton anchor = FindAnchorRow();
            if (anchor == null) return;    // the precondition: no retry spent

            if (retryCount >= MaxRetries)
            {
                if (!loggedExhausted)
                {
                    loggedExhausted = true;
                    Plugin.Log.LogWarning("[AVATARPICK] row placement still failing after " + MaxRetries + " attempts - slow retry (10s)");
                }
                if (retryCount % 10 != 0) { retryCount++; return; }
            }
            retryCount++;
            try { PlaceRow(anchor); }
            catch (Exception ex) { Plugin.Log.LogWarning("[AVATARPICK] row placement failed: " + ex.Message); }
        }

        /// <summary>The mod's own main-menu row, by the clone name
        /// MainMenuInjector gives it (locale-independent).</summary>
        private static ListMenuButton FindAnchorRow()
        {
            try
            {
                var all = UnityEngine.Object.FindObjectsOfType<ListMenuButton>();
                if (all == null) return null;
                foreach (var b in all)
                {
                    if (b != null && b.gameObject != null && b.gameObject.name == AnchorRowName) return b;
                }
            }
            catch { }
            return null;
        }

        /// <summary>The game's QUIT row among the given rows (AvatarPickerRules.QuitRow
        /// decides; this gathers the facts): beside the anchor when there is one,
        /// anywhere when there is none (MainMenuInjector). The labels are read,
        /// through reflection, only when no row's component decided.</summary>
        internal static ListMenuButton FindQuitRow(ListMenuButton[] all, ListMenuButton anchor)
        {
            if (all == null) return null;
            var rows = new MenuRow[all.Length];
            for (int i = 0; i < all.Length; i++) rows[i] = Facts(all[i], anchor);
            int at = AvatarPickerRules.QuitRow(rows);
            if (at < 0 && EnsureTmpText())
            {
                for (int i = 0; i < all.Length; i++)
                {
                    if (rows[i].SameParent) rows[i].Text = RowText(all[i]);
                }
                at = AvatarPickerRules.QuitRow(rows);
            }
            return at >= 0 ? all[at] : null;
        }

        private static MenuRow Facts(ListMenuButton b, ListMenuButton anchor)
        {
            var row = new MenuRow();
            try
            {
                if (b == null) return row;
                row.Name = b.gameObject.name;
                row.IsAnchor = anchor != null && ReferenceEquals(b, anchor);
                row.HasQuitButton = b.GetComponent<QuitButton>() != null;
                row.SameParent = anchor == null || b.transform.parent == anchor.transform.parent;   // last: an unreadable row is nobody's
            }
            catch { }
            return row;
        }

        private static string RowText(ListMenuButton b)
        {
            try
            {
                var tmp = b.GetComponentInChildren(tmpTextType, true);
                return tmp != null ? tmpTextProp.GetValue(tmp) as string : null;
            }
            catch { return null; }
        }

        // ---- fold fix 1 (F2): the list keeps its distance to the logo -------------
        //
        // The rows' container is the main page's grid (UI_MainMenu .. ListSelector /
        // Main / Group): a VerticalLayoutGroup that centres its rows, and the logo is
        // a plain child of that same container. Moving the container would take the
        // logo along, so the rows are moved by the layout group's top padding. A page
        // change (ListMenuPage.Show and Hide) only switches the grid on and off, which
        // makes the group lay out again with the padding it has.
        private static Transform paddedContainer;    // whose padding carries ours; never cleared by Reset, so never added twice
        private static int paddedBy;
        private static GameObject paddedFor;         // the row it was added for
        private static bool loggedPadding;

        /// <summary>The list's padding follows the row: `row` is the row that stands
        /// in the container, null when it has gone. Nothing is looked up once the
        /// padding is what it should be.</summary>
        private static void SyncPadding(Transform container, GameObject row)
        {
            try
            {
                if (container == null) return;
                int have = paddedContainer == container ? paddedBy : 0;
                if (row != null ? have != 0 : have == 0) return;
                if (row != null && !container.gameObject.activeInHierarchy) return;   // a sub-page is up
                var group = container.GetComponent("VerticalLayoutGroup");
                if (group == null) return;
                var bf = BindingFlags.Public | BindingFlags.Instance;
                var paddingProp = group.GetType().GetProperty("padding", bf);
                var alignProp = group.GetType().GetProperty("childAlignment", bf);
                var padding = paddingProp != null ? paddingProp.GetValue(group) as RectOffset : null;
                if (padding == null || alignProp == null) return;
                bool centred = Convert.ToInt32(alignProp.GetValue(group)) / 3 == 1;   // TextAnchor's middle row
                int step = AvatarPickerRules.PaddingStep(row != null, row != null ? RowPitch(container) : 0f, centred, have);
                if (step == 0) return;
                // A new RectOffset: the setter marks the layout for a rebuild only when the object differs.
                paddingProp.SetValue(group, new RectOffset(padding.left, padding.right, padding.top + step, padding.bottom));
                paddedContainer = container;
                paddedBy = have + step;
                paddedFor = row;
                if (!loggedPadding)
                {
                    loggedPadding = true;
                    Plugin.Log.LogInfo("[AVATARPICK] the list moves down by half of one row pitch (top padding " + (step > 0 ? "+" : "") + step + ")");
                }
            }
            catch (Exception ex) { Plugin.Log.LogWarning("[AVATARPICK] list padding failed: " + ex.Message); }
        }

        /// <summary>The distance between the menu's rows, from the active ones; the
        /// avatar row itself is left out (its layout may not have run yet).</summary>
        private static float RowPitch(Transform container)
        {
            var ys = new List<float>();
            for (int i = 0; i < container.childCount; i++)
            {
                var ch = container.GetChild(i);
                if (ch == null || !ch.gameObject.activeSelf || ch.gameObject.name == RowName) continue;
                if (ch.GetComponent<ListMenuButton>() == null) continue;
                ys.Add(ch.localPosition.y);
            }
            return AvatarPickerRules.RowPitch(ys.ToArray());
        }

        /// <summary>The row's own OnDestroy: what was added for it is taken back.</summary>
        internal static void RowGone(GameObject row)
        {
            if (Plugin.Quitting || !ReferenceEquals(row, paddedFor)) return;
            SyncPadding(paddedContainer, null);
        }

        private static void PlaceRow(ListMenuButton anchor)
        {
            if (!EnsureTmpText()) return;
            var template = FindQuitRow(UnityEngine.Object.FindObjectsOfType<ListMenuButton>(), anchor);
            if (template == null)
            {
                if (!loggedFirst) Plugin.Log.LogWarning("[AVATARPICK] no QUIT template beside the anchor row");
                return;
            }
            var container = template.transform.parent;
            var clone = UnityEngine.Object.Instantiate(template.gameObject, container);
            clone.name = RowName;
            // Fold fix 1 (F1): the mod row's component writes the mod's title over the
            // label every frame; a clone that carries it is not a row. The next tick
            // places it again, within the retry budget.
            if (clone.GetComponent<CompetitiveMenuButton>() != null)
            {
                Plugin.Log.LogWarning("[AVATARPICK] the clone carries the mod row's component; the row is removed and placed again");
                clone.SetActive(false);
                UnityEngine.Object.Destroy(clone);
                return;
            }
            // Sibling index is for positioning only: directly under the anchor row.
            clone.transform.SetSiblingIndex(anchor.transform.GetSiblingIndex() + 1);
            try
            {
                var quit = clone.GetComponent<QuitButton>();
                if (quit != null) UnityEngine.Object.Destroy(quit);
            }
            catch { }
            try
            {
                var back = clone.GetComponent<GoBack>();
                if (back != null) UnityEngine.Object.Destroy(back);
            }
            catch { }
            try
            {
                var tmp = clone.GetComponentInChildren(tmpTextType);
                if (tmp != null) tmpTextProp.SetValue(tmp, I18n.Tr("AVATAR PRESETS"));
            }
            catch (Exception ex) { Plugin.Log.LogWarning("[AVATARPICK] row text failed: " + ex.Message); }
            clone.AddComponent<AvatarPresetsMenuButton>();
            addedRow = clone;
            rowAdded = true;
            SyncPadding(container, clone);
            if (!loggedFirst)
            {
                loggedFirst = true;
                Plugin.Log.LogInfo("[AVATARPICK] row placed under " + anchor.gameObject.name);
            }
        }

        private static bool EnsureTmpText()
        {
            if (tmpTextType != null && tmpTextProp != null) return true;
            try
            {
                foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
                {
                    tmpTextType = asm.GetType("TMPro.TMP_Text");
                    if (tmpTextType != null) break;
                }
                if (tmpTextType == null) return false;
                tmpTextProp = tmpTextType.GetProperty("text", BindingFlags.Public | BindingFlags.Instance);
                return tmpTextProp != null;
            }
            catch { return false; }
        }

        // ---- the picker --------------------------------------------------------
        private static GameObject canvasGO;
        private static GameObject rootPanel;
        private static readonly List<GameObject> content = new List<GameObject>();

        private const float TileFace = 180f;
        private static readonly Color PanelColor = new Color(0.07f, 0.07f, 0.09f, PageBackdropRules.Opaque);
        private static readonly Color FaceColor = new Color(0.12f, 0.12f, 0.15f, 1f);   // only where no live portrait gives its own
        private static readonly Color ButtonColor = new Color(0.18f, 0.20f, 0.26f, 1f);
        private static readonly Color DeadColor = new Color(0.11f, 0.11f, 0.13f, 1f);
        private static readonly Color DeadText = new Color(0.45f, 0.45f, 0.48f, 1f);
        private static readonly Color Gold = new Color(1f, 0.851f, 0.302f, 1f);    // #FFD94D, item 19's gold ring
        private static readonly Color Blue = new Color(0.498f, 0.831f, 1f, 1f);    // #7FD4FF, its blue ring
        private static readonly Color Red = new Color(1f, 0.42f, 0.42f, 1f);       // #FF6B6B, its red ring

        private static string shownLook = "";   // what the page's avatars were drawn from, for the one log line per open
        private static int openGeneration;   // the catalogue generation the open picker's text was built from (L1)
        // UI pass 1 (1B, the look's broadcast-identity lever): TestPress avatar:samples:1 / :0 alone sets it; it lives in memory and nothing saves it.
        private static bool samplesOn;

        internal static bool IsOpen { get { return canvasGO != null && canvasGO.activeSelf; } }

        /// <summary>The open picker's root for the broadcast seat's press lever; null
        /// while it is closed.</summary>
        internal static Transform DevRoot { get { return IsOpen && rootPanel != null ? rootPanel.transform : null; } }

        internal static void Toggle()
        {
            if (IsOpen) Close(); else Open();
        }

        internal static void Open()
        {
            try
            {
                if (CompetitiveUI.InputOwnedBesidesAvatarPicker) return;   // Codex r1/r2 H2: the menu or any other input owner has the screen; the surfaces never overlap
                EnsureCanvas();
                if (canvasGO == null) return;
                canvasGO.SetActive(true);
                Rebuild();
                Plugin.Log.LogInfo("[AVATARPICK] page open: " + shownLook);
            }
            catch (Exception ex) { Plugin.Log.LogWarning("[AVATARPICK] open failed: " + ex.Message); }
        }

        /// <summary>L1 (Codex r2 H3): the open picker's text follows the catalogue by
        /// CLOSING. A Rebuild from the per-frame tick would put the preview composition
        /// and its lookups on that path, so a catalogue change closes the picker and the
        /// next Open composes from the new catalogue. One int compare per frame.</summary>
        internal static void CloseIfStale()
        {
            if (!IsOpen) return;
            if (I18n.CatalogueGeneration == openGeneration) return;
            Close();
        }

        internal static void Close()
        {
            try
            {
                if (canvasGO == null) return;
                ClearContent();
                canvasGO.SetActive(false);
            }
            catch { }
        }

        /// <summary>The overlay canvas, the pattern of NativeUI.EnsureOverlayCanvas:
        /// its own Canvas at sortingOrder 30000, a 1920x1080 scaler, its own
        /// GraphicRaycaster, and a background panel whose Image is a raycast
        /// target so clicks meant for the menu behind end here.</summary>
        private static void EnsureCanvas()
        {
            if (canvasGO != null) return;
            if (!UIFactory.InitTypes()) return;
            var bf = BindingFlags.Public | BindingFlags.Instance;
            canvasGO = new GameObject("CR_AvatarPickerCanvas");
            canvasGO.hideFlags = HideFlags.HideAndDontSave;
            UnityEngine.Object.DontDestroyOnLoad(canvasGO);
            canvasGO.AddComponent<InputSurface>();
            if (UIFactory.tCanvas != null)
            {
                var cv = canvasGO.AddComponent(UIFactory.tCanvas);
                var rm = UIFactory.tCanvas.GetProperty("renderMode", bf);
                if (rm != null) rm.SetValue(cv, Enum.ToObject(rm.PropertyType, 0));
                var so = UIFactory.tCanvas.GetProperty("sortingOrder", bf);
                if (so != null) so.SetValue(cv, 30000);
            }
            if (UIFactory.tCanvasScaler != null)
            {
                var sc = canvasGO.AddComponent(UIFactory.tCanvasScaler);
                var smp = UIFactory.tCanvasScaler.GetProperty("uiScaleMode", bf);
                if (smp != null) smp.SetValue(sc, Enum.ToObject(smp.PropertyType, 1));
                var rr = UIFactory.tCanvasScaler.GetProperty("referenceResolution", bf);
                if (rr != null) rr.SetValue(sc, new Vector2(1920, 1080));
                // Match the screen HEIGHT: the picker is 1000 reference px tall, so an
                // ultrawide screen (1080 reference px high this way) shows all of it;
                // a 4:3 screen trims the 1600-px root's sides a little instead.
                var mw = UIFactory.tCanvasScaler.GetProperty("matchWidthOrHeight", bf);
                if (mw != null) mw.SetValue(sc, 1f);
            }
            if (UIFactory.tGR != null) canvasGO.AddComponent(UIFactory.tGR);
            canvasGO.AddComponent<AvatarPickerEscape>();
            if (UIFactory.tImage != null && imgRaycastProp == null)
                imgRaycastProp = UIFactory.tImage.GetProperty("raycastTarget", bf);

            // The background: CreatePanel gives its Image raycastTarget = true.
            // Opaque (UI pass 1, U1): neither the menu nor the chat reads through the page.
            UIFactory.CreatePanel("BG", canvasGO.transform, new Color(0f, 0f, 0f, PageBackdropRules.Opaque));

            rootPanel = UIFactory.CreatePanel("Root", canvasGO.transform, PanelColor, new Vector2(1600f, 1000f));
            var rrt = rootPanel.GetComponent<RectTransform>();
            rrt.anchorMin = rrt.anchorMax = new Vector2(0.5f, 0.5f);
            rrt.pivot = new Vector2(0.5f, 0.5f);
            rrt.sizeDelta = new Vector2(1600f, 1000f);
            rrt.anchoredPosition = Vector2.zero;
            UIFactory.AddVLG(rootPanel, spacing: 10, padL: 32, padR: 32, padT: 18, padB: 18, forceExpandW: true, forceExpandH: false);
        }

        private static void ClearContent()
        {
            foreach (var go in content)
            {
                try { if (go != null) UnityEngine.Object.Destroy(go); } catch { }
            }
            content.Clear();
        }

        /// <summary>Everything the picker shows, built from the game's current
        /// state: once per open and once per write. Never from an Update.</summary>
        private static void Rebuild()
        {
            openGeneration = I18n.CatalogueGeneration;
            if (rootPanel == null) return;
            ClearContent();
            var setting = AvatarDefaults.ReadSetting();
            var cch = CharacterCreatorHandler.instance;
            // UI pass 1 (1B, the look's broadcast-identity lever): while the samples show, every tile reads the picker's own sample array, not cch.playerFaces (never written here).
            string sampleNote = null;
            PlayerFace[] samples = SamplesShown ? SampleFaces(out sampleNote) : null;
            var faces = samples ?? (cch != null ? cch.playerFaces : null);
            var look = ReadLook(TileFace);
            shownLook = look.Source + ", tile " + F(TileFace) + ": " + F(look.K) + " px per world unit";
            // UI pass 1 (1B, the look's broadcast-identity lever): the open's one log line says what the samples are.
            if (sampleNote != null) shownLook += ", " + sampleNote;

            // Header row 1: title, the auto-switch, a spacer, Back at the right edge.
            var header = Panel("Header", rootPanel.transform, new Color(0f, 0f, 0f, 0f), 0f, 48f);
            UIFactory.AddHLG(header, spacing: 18, forceExpandW: false, forceExpandH: true);
            UIFactory.CreateText("Title", header.transform, "Avatar presets", 34f, Color.white, UIFactory.AlignMidLeft, new Vector2(420f, 48f));
            bool auto = setting.Auto;
            Own(UIFactory.CreateButton("AutoToggle", header.transform,
                auto ? "Avatar auto-switch: <color=#88CCFF>ON</color>" : "Avatar auto-switch: <color=#88CCFF>OFF</color>",
                20f, Color.white, ButtonColor, () => { if (Mine()) ToggleAuto(); }, new Vector2(360f, 44f)));
            var spacer = UIFactory.CreatePanel("Spacer", header.transform, new Color(0f, 0f, 0f, 0f));
            UIFactory.AddLE(spacer, flexW: 1f);
            Own(UIFactory.CreateButton("Back", header.transform, "Back", 22f, Color.white, ButtonColor, () => { if (Mine()) Close(); }, new Vector2(140f, 44f)));

            // Header row 2: the two choices with their Clear buttons.
            var choices = Panel("Choices", rootPanel.transform, new Color(0f, 0f, 0f, 0f), 0f, 44f);
            UIFactory.AddHLG(choices, spacing: 18, forceExpandW: false, forceExpandH: true);
            var modded = UIFactory.CreateText("ModdedReadout", choices.transform, "", 20f, Color.white, UIFactory.AlignMidLeft, new Vector2(340f, 44f));
            UIFactory.SetTextRaw(modded, "<b>" + I18n.TrF("Modded avatar: <color=#88CCFF>{0}</color>", AvatarDefaults.PresetLabel(setting.Modded)) + "</b>");
            Own(UIFactory.CreateButton("ClearModded", choices.transform, "Clear", 18f, Color.white,
                setting.Modded >= 0 ? ButtonColor : DeadColor,
                setting.Modded >= 0 ? (UnityEngine.Events.UnityAction)(() => { if (Mine()) Apply(PickerAction.ClearModded, -1); }) : null, new Vector2(96f, 40f)));
            var vanilla = UIFactory.CreateText("VanillaReadout", choices.transform, "", 20f, Color.white, UIFactory.AlignMidLeft, new Vector2(340f, 44f));
            UIFactory.SetTextRaw(vanilla, "<b>" + I18n.TrF("Vanilla avatar: <color=#88CCFF>{0}</color>", AvatarDefaults.PresetLabel(setting.Vanilla)) + "</b>");
            Own(UIFactory.CreateButton("ClearVanilla", choices.transform, "Clear", 18f, Color.white,
                setting.Vanilla >= 0 ? ButtonColor : DeadColor,
                setting.Vanilla >= 0 ? (UnityEngine.Events.UnityAction)(() => { if (Mine()) Apply(PickerAction.ClearVanilla, -1); }) : null, new Vector2(96f, 40f)));

            // The legend: item 19's own ring words, in its colours.
            var legend = UIFactory.CreateText("Legend", rootPanel.transform, "", 17f, new Color(0.85f, 0.85f, 0.88f, 1f), UIFactory.AlignTopLeft, new Vector2(1536f, 76f));
            UIFactory.SetTextRaw(legend,
                "<b><color=#FFD94D>" + I18n.Tr("Gold ring: your modded default") + "</color>   "
                + "<color=#7FD4FF>" + I18n.Tr("Blue ring: your vanilla default") + "</color>   "
                + I18n.Tr("Both rings: this preset is both of your defaults") + "\n"
                + "<color=#FF6B6B>" + I18n.Tr("Red ring: this preset has items an unmodded player cannot see, so it cannot be your vanilla default") + "</color></b>");
            var legendGO = legend as Component;
            if (legendGO != null) content.Add(legendGO.gameObject);

            // The grid: two rows of four tiles, slot order.
            GameObject[] rows = new GameObject[AvatarPickerRules.Tiles / AvatarPickerRules.Columns];
            for (int rI = 0; rI < rows.Length; rI++)
            {
                rows[rI] = Panel("Row" + rI, rootPanel.transform, new Color(0f, 0f, 0f, 0f), 0f, 372f);
                UIFactory.AddHLG(rows[rI], spacing: 16, forceExpandW: true, forceExpandH: true);
            }
            for (int s = 0; s < AvatarPickerRules.Tiles; s++)
            {
                PlayerFace face = faces != null && s < faces.Length ? faces[s] : null;
                bool present = face != null;
                bool authored = present && !(face.eyeID == 0 && face.mouthID == 0 && face.detailID == 0 && face.detail2ID == 0);
                // UI pass 1 (1B, the look's broadcast-identity lever): a sample's ids resolve in the base lists (SampleIds), the test VanillaClean applies, so it is clean; VanillaUsable(s) reads the account's own slot.
                bool clean = authored && (samples != null || AvatarDefaults.VanillaUsable(s));
                var tile = AvatarPickerRules.Tile(s, present, authored, clean, setting.Modded, setting.Vanilla);
                // UI pass 1 (1B, the look's broadcast-identity lever): a sample is shown, never chosen: both of its buttons are dead.
                if (samples != null) tile = AvatarPickerRules.SampleTile(tile);
                BuildTile(rows[AvatarPickerRules.Row(s)].transform, tile, face, look);
            }
        }

        private static GameObject Panel(string name, Transform parent, Color color, float w, float h)
        {
            var go = UIFactory.CreatePanel(name, parent, color);
            // flexH 0: a row with a horizontal group reports the group's own flexible height (1,
            // it expands its children), and the column would hand its left-over height to it.
            UIFactory.AddLE(go, minH: h, prefH: h, prefW: w > 0f ? w : -1f, flexW: w > 0f ? -1f : 1f, flexH: 0f);
            content.Add(go);
            return go;
        }

        private static void BuildTile(Transform row, PickerTile tile, PlayerFace face, PortraitLook look)
        {
            var cell = UIFactory.CreatePanel("Tile" + tile.Label, row, new Color(0f, 0f, 0f, 0f));
            UIFactory.AddLE(cell, minH: 372f, prefH: 372f, flexW: 1f, flexH: 0f);
            UIFactory.AddVLG(cell, spacing: 6, forceExpandW: false, forceExpandH: false);
            AlignChildrenCenter(cell);

            // The ring(s) and the face area, centred boxes inside a fixed holder.
            var holder = UIFactory.CreatePanel("Holder", cell.transform, new Color(0f, 0f, 0f, 0f), new Vector2(TileFace + 24f, TileFace + 24f));
            UIFactory.AddLE(holder, minW: TileFace + 24f, minH: TileFace + 24f, prefW: TileFace + 24f, prefH: TileFace + 24f);
            Transform faceParent = holder.transform;
            if (tile.Ring == PickerRing.Both)
            {
                faceParent = Box("RingOuter", faceParent, Gold, TileFace + 20f).transform;
                faceParent = Box("RingInner", faceParent, Blue, TileFace + 10f).transform;
            }
            else if (tile.Ring != PickerRing.None)
            {
                var c = tile.Ring == PickerRing.Gold ? Gold : tile.Ring == PickerRing.Blue ? Blue : Red;
                faceParent = Box("Ring", faceParent, c, TileFace + 12f).transform;
            }
            var area = Box("Face", faceParent, look.Background, TileFace);
            if (UIFactory.tRectMask2D != null) { try { area.AddComponent(UIFactory.tRectMask2D); } catch { } }
            if (!tile.Empty) Compose(area, face, look);

            // The digit is an identity string: set raw, never a translation key.
            var label = UIFactory.CreateText("Label", cell.transform, "", 28f, Color.white, UIFactory.AlignMidCenter, new Vector2(TileFace, 34f));
            UIFactory.SetTextRaw(label, "<b>" + tile.Label + "</b>");
            var hint = UIFactory.CreateText("Hint", cell.transform, "", 15f,
                tile.Dirty ? Red : DeadText, UIFactory.AlignMidCenter, new Vector2(TileFace + 100f, 22f));
            // The red ring's legend says what it means once for all tiles (UI pass 1, U2);
            // the line under the number stays in its place and speaks on hover only.
            if (tile.Empty) UIFactory.SetText(hint, "Empty");

            var buttons = UIFactory.CreatePanel("Buttons", cell.transform, new Color(0f, 0f, 0f, 0f), new Vector2(TileFace + 100f, 44f));
            UIFactory.AddLE(buttons, minW: TileFace + 100f, minH: 44f, prefW: TileFace + 100f, prefH: 44f, flexH: 0f);
            UIFactory.AddHLG(buttons, spacing: 10, forceExpandW: false, forceExpandH: true);
            var t = tile;
            // The tile is built once per paint and never written after (AvatarPickerRules.Tile), so
            // each button's action and slot are taken here and the callbacks capture only those two
            // values: the settings-row census (ask item 10) reads a callback that captures the tile
            // object as a pooled read of every field of that name in the plugin.
            var moddedAct = AvatarPickerRules.ModdedClick(t);
            var vanillaAct = AvatarPickerRules.VanillaClick(t);
            int tSlot = t.Slot;
            Own(UIFactory.CreateButton("Modded", buttons.transform, "Modded", 18f,
                t.ModdedEnabled ? Color.white : DeadText,
                t.ModdedEnabled ? (t.IsModded ? Gold * 0.6f : ButtonColor) : DeadColor,
                t.ModdedEnabled ? (UnityEngine.Events.UnityAction)(() => { if (Mine()) Apply(moddedAct, tSlot); }) : null, new Vector2(132f, 44f)));
            var vanillaBtn = Own(UIFactory.CreateButton("Vanilla", buttons.transform, "Vanilla", 18f,
                t.VanillaEnabled ? Color.white : DeadText,
                t.VanillaEnabled ? (t.IsVanilla ? Blue * 0.6f : ButtonColor) : DeadColor,
                t.VanillaEnabled ? (UnityEngine.Events.UnityAction)(() => { if (Mine()) Apply(vanillaAct, tSlot); }) : null, new Vector2(132f, 44f)));
            if (tile.Dirty) vanillaBtn.AddComponent<AvatarPickerHover>().Bind(hint, "<b>" + I18n.Tr("Has modded items") + "</b>");
        }

        /// <summary>Client fold fix 1 (M2): the picker's own buttons act while the
        /// picker holds the modal block. Since 227813a2 (ask 5, Codex r1) the open
        /// picker is a term of CompetitiveUI.OtherModalOwnsInput, so it sets the
        /// click handlers' ModalBlockInput, which every handler without
        /// bypassModalBlock obeys - its own buttons among them. Own sets
        /// bypassModalBlock on each picker button's handler (UIFactory.
        /// ActUnderModalBlock, that one flag), and each action, as it is built,
        /// first asks Mine(): it runs only while no other input owner has the
        /// screen (InputOwnedBesidesAvatarPicker, the picker's own yield rule), so
        /// under any other owner it does nothing, and under a backdrop-less modal
        /// BypassSuspended still blocks the handler. No handler's callback is
        /// replaced after it is built. A dead choice has no action to run.</summary>
        private static GameObject Own(GameObject button)
        {
            UIFactory.ActUnderModalBlock(button);
            return button;
        }

        /// <summary>True while the picker is the one input owner (M2).</summary>
        private static bool Mine() { return !CompetitiveUI.InputOwnedBesidesAvatarPicker; }

        private static void AlignChildrenCenter(GameObject vlgOwner)
        {
            // The VLG's childAlignment = MiddleCenter (TextAnchor 4), by reflection once per tile build.
            try
            {
                var t = vlgOwner.GetComponent("VerticalLayoutGroup");
                if (t == null) return;
                var p = t.GetType().GetProperty("childAlignment", BindingFlags.Public | BindingFlags.Instance);
                if (p != null) p.SetValue(t, Enum.ToObject(p.PropertyType, 4));
            }
            catch { }
        }

        /// <summary>A fixed square box centred in its parent.</summary>
        private static GameObject Box(string name, Transform parent, Color color, float size)
        {
            var go = UIFactory.CreatePanel(name, parent, color, new Vector2(size, size));
            var rt = go.GetComponent<RectTransform>();
            rt.anchorMin = rt.anchorMax = rt.pivot = new Vector2(0.5f, 0.5f);
            rt.sizeDelta = new Vector2(size, size);
            rt.anchoredPosition = Vector2.zero;
            SetRaycast(go, false);
            return go;
        }

        /// <summary>The writes: item 19's three setters and nothing else, then a
        /// rebuild so the rings, readouts and buttons follow the new state.</summary>
        /// <summary>Codex r1 H1: the live gate before every write. Item 19's
        /// setters each evaluate E8, and E8 applies a face in an online room or
        /// while the player's own face is held in Home for a restoration; the
        /// picker writes only when neither holds, read HERE at the click (the
        /// one-second poll is stale for a join that landed after it). A refusal
        /// closes the picker: it never changes the worn face (D5).</summary>
        private static bool WriteGateOpen(string what)
        {
            bool inRoom = false, unreadable = false;
            // Codex r2 H1: GameStateWatcher.IsInOnlineRoom is a flag its 0.1 s poll writes, so it
            // can say "menu" for a join that landed since the last poll; E8 reads Photon itself
            // (AvatarDefaults.cs), so the gate reads the same two live flags, failing closed on a throw.
            try { inRoom = Photon.Pun.PhotonNetwork.InRoom && !Photon.Pun.PhotonNetwork.OfflineMode; } catch { unreadable = true; }
            int heldHome = -1;
            try { if (Plugin.AvatarHomeSlot != null) heldHome = Plugin.AvatarHomeSlot.Value; } catch { unreadable = true; }
            if (AvatarPickerRules.WriteAllowed(inRoom, unreadable, heldHome)) return true;
            Plugin.Log.LogInfo("[AVATARPICK] " + what + " refused: " + (inRoom ? "in a room" : unreadable ? "room state unreadable" : "a restoration of the home face is owed") + "; the picker closes");
            return false;
        }

        private static void ToggleAuto()
        {
            // UI pass 1 (1B, the look's broadcast-identity lever): while the samples show, the auto toggle writes nothing.
            if (SamplesRefused("auto toggle")) return;
            if (!WriteGateOpen("auto toggle")) { Close(); return; }
            AvatarDefaults.SetAuto(!AvatarDefaults.ReadSetting().Auto);
            Rebuild();
        }

        private static void Apply(PickerAction action, int slot)
        {
            // UI pass 1 (1B, the look's broadcast-identity lever): while the samples show, a nomination writes nothing.
            if (SamplesRefused("nomination")) return;
            if (!WriteGateOpen("nomination")) { Close(); return; }
            switch (action)
            {
                case PickerAction.SetModded: AvatarDefaults.SetModded(slot); break;
                case PickerAction.ClearModded: AvatarDefaults.SetModded(-1); break;
                case PickerAction.SetVanilla: AvatarDefaults.SetVanilla(slot); break;
                case PickerAction.ClearVanilla: AvatarDefaults.SetVanilla(-1); break;
                default: return;
            }
            Rebuild();
        }

        // UI pass 1 (1B, the look's broadcast-identity lever): the samples show on the broadcast identity alone, while its lever holds them on.
        private static bool SamplesShown { get { return samplesOn && BroadcastMode.IsBroadcastIdentity; } }

        // UI pass 1 (1B, the look's broadcast-identity lever): TestPress "avatar:samples:1[:nonce]" fills the tiles with built-in sample faces, "avatar:samples:0[:nonce]" gives the account's own back; an open picker is drawn again at once. False for any other press; the caller has asked the identity.
        internal static bool SamplesLever(string want)
        {
            bool on;
            if (!AvatarPickerRules.SamplesAsked(want, out on)) return false;
            samplesOn = on;
            if (IsOpen) Rebuild();
            Plugin.Log.LogInfo("[AVATARPICK] sample faces " + (on ? "on" : "off")
                + (IsOpen ? "; the open page is drawn again: " + shownLook : "; the picker is closed, its next open follows"));
            return true;
        }

        // UI pass 1 (1B, the look's broadcast-identity lever): true, with one log line, while the samples show: no setter runs, so the config and the worn face stay as they are.
        private static bool SamplesRefused(string what)
        {
            if (!SamplesShown) return false;
            Plugin.Log.LogInfo("[AVATARPICK] " + what + " refused: the sample faces show; nothing is written");
            return true;
        }

        // UI pass 1 (1B, the look's broadcast-identity lever): up to eight different sample faces from the first ids of the loader's own lists, made per paint and held by that paint alone (never cch.playerFaces, never saved).
        private static PlayerFace[] SampleFaces(out string note)
        {
            note = "no sample faces: no item loader";
            var loader = CharacterCreatorItemLoader.instance;
            if (loader == null) return null;
            var eyeIds = SampleIds(loader, loader.eyes != null ? loader.eyes.Length : 0, CharacterItemType.Eyes, true);
            var mouthIds = SampleIds(loader, loader.mouths != null ? loader.mouths.Length : 0, CharacterItemType.Mouth, true);
            var detailIds = SampleIds(loader, loader.accessories != null ? loader.accessories.Length : 0, CharacterItemType.Detail, false);
            note = "no sample faces: the lists gave " + eyeIds.Count + " eyes, " + mouthIds.Count + " mouths, " + detailIds.Count + " details";
            if (eyeIds.Count == 0 || mouthIds.Count == 0 || detailIds.Count == 0) return null;
            var faces = new PlayerFace[AvatarPickerRules.Tiles];
            string ids = "";
            int made = 0;
            for (int k = 0; k < faces.Length; k++)
            {
                int e, m, d;
                if (!AvatarPickerRules.SampleSlot(k, eyeIds.Count, mouthIds.Count, detailIds.Count, out e, out m, out d)) continue;
                faces[k] = PlayerFace.CreateFace(eyeIds[e], Vector2.zero, mouthIds[m], Vector2.zero, detailIds[d], Vector2.zero, detailIds[0], Vector2.zero);
                ids += " " + eyeIds[e] + "/" + mouthIds[m] + "/" + detailIds[d] + "/" + detailIds[0];
                made++;
            }
            if (made == 0) return null;
            note = made + " of " + faces.Length + " tiles show sample faces, eye/mouth/detail/detail2:" + ids;
            return faces;
        }

        // UI pass 1 (1B, the look's broadcast-identity lever): the ids among one list's first SampleSpan, below its length, whose item GetItem resolves; an eye or a mouth also needs a sprite to draw.
        private static List<int> SampleIds(CharacterCreatorItemLoader loader, int length, CharacterItemType type, bool drawn)
        {
            var ids = new List<int>(AvatarPickerRules.SampleSpan);
            for (int id = 0; id < length && id < AvatarPickerRules.SampleSpan; id++)
            {
                CharacterItem item = null;
                try { item = loader.GetItem(id, type); } catch { }
                if (item == null) continue;
                if (drawn && item.sprite == null)
                {
                    SpriteRenderer sr = null;
                    try { sr = item.GetComponent<SpriteRenderer>(); } catch { }
                    if (sr == null || sr.sprite == null) continue;
                }
                ids.Add(id);
            }
            return ids;
        }

        // ---- the face, composed from the game's own sprites -----------------------
        private struct Part
        {
            internal Sprite Sprite;
            internal Color Color;
            internal int Order;
            internal float Scale;
            internal Vector2 Offset, FaceOffset, Size, PivotFrac;
            internal Rect Drawn;          // what the sprite's own mesh covers, in world units about its pivot
        }

        /// <summary>What a tile takes from a live menu portrait (ReadLook).</summary>
        private struct PortraitLook
        {
            internal float K;             // tile pixels per world unit of a part
            internal Sprite Body;         // null: no portrait answered, the parts alone are shown
            internal Color BodyColor;
            internal Vector2 BodySize;    // tile pixels
            internal Vector2 BodyAt;      // tile pixels from the parts' origin
            internal float Share;         // the body's share of the portrait: the whole avatar's share of a tile
            internal Color Background;
            internal string Source;       // the log line
        }

        /// <summary>Vanilla's CharacterCreatorItemEquipper.EquipFace, in UI: the
        /// body of the menu portrait, then the four parts through the one funnel
        /// CharacterCreatorItemLoader.GetItem (the mod's ids >= 1000 resolve in its
        /// prefix), each an Image with the prefab's sprite and colour, placed by
        /// AvatarPickerRules.PartRect, ordered by the prefab's sorting order and
        /// fitted as one whole (AvatarPortraitRules.Fit).</summary>
        private static void Compose(GameObject area, PlayerFace face, PortraitLook look)
        {
            var loader = CharacterCreatorItemLoader.instance;
            if (loader == null || face == null) return;
            var parts = new List<Part>(4);
            AddPart(parts, loader, face.eyeID, CharacterItemType.Eyes, face.eyeOffset);
            AddPart(parts, loader, face.mouthID, CharacterItemType.Mouth, face.mouthOffset);
            AddPart(parts, loader, face.detailID, CharacterItemType.Detail, face.detailOffset);
            AddPart(parts, loader, face.detail2ID, CharacterItemType.Detail, face.detail2Offset);
            parts.Sort((p, q) => p.Order.CompareTo(q.Order));
            var rects = new Rect[parts.Count];   // x, y: the Image's centre; tile pixels about the parts' origin
            float minX = float.MaxValue, maxX = float.MinValue, minY = float.MaxValue, maxY = float.MinValue;
            if (look.Body != null)
            {
                minX = look.BodyAt.x - look.BodySize.x / 2f; maxX = look.BodyAt.x + look.BodySize.x / 2f;
                minY = look.BodyAt.y - look.BodySize.y / 2f; maxY = look.BodyAt.y + look.BodySize.y / 2f;
            }
            for (int i = 0; i < parts.Count; i++)
            {
                var p = parts[i];
                float w, h, x, y;
                AvatarPickerRules.PartRect(p.Size.x, p.Size.y, p.PivotFrac.x, p.PivotFrac.y, p.Scale,
                                           p.Offset.x, p.Offset.y, p.FaceOffset.x, p.FaceOffset.y, look.K,
                                           out w, out h, out x, out y);
                rects[i] = new Rect(x, y, w, h);
                float ox = (p.Offset.x + p.FaceOffset.x) * look.K, oy = (p.Offset.y + p.FaceOffset.y) * look.K, pk = p.Scale * look.K;
                minX = Mathf.Min(minX, ox + p.Drawn.xMin * pk); maxX = Mathf.Max(maxX, ox + p.Drawn.xMax * pk);
                minY = Mathf.Min(minY, oy + p.Drawn.yMin * pk); maxY = Mathf.Max(maxY, oy + p.Drawn.yMax * pk);
            }
            float fit, dx, dy;
            AvatarPortraitRules.Fit(minX, maxX, minY, maxY, look.Share * TileFace, out fit, out dx, out dy);
            if (look.Body != null)
                Place(area, "Body", look.Body, look.BodyColor, new Rect(look.BodyAt.x, look.BodyAt.y, look.BodySize.x, look.BodySize.y), fit, dx, dy);
            for (int i = 0; i < parts.Count; i++)
                Place(area, "Part" + i, parts[i].Sprite, parts[i].Color, rects[i], fit, dx, dy);
        }

        private static void Place(GameObject area, string name, Sprite sprite, Color color, Rect at, float fit, float dx, float dy)
        {
            var go = UIFactory.CreatePanel(name, area.transform, color);
            UIFactory.SetImageSprite(go, sprite);
            SetRaycast(go, false);
            var rt = go.GetComponent<RectTransform>();
            rt.anchorMin = rt.anchorMax = rt.pivot = new Vector2(0.5f, 0.5f);
            rt.sizeDelta = new Vector2(at.width * fit, at.height * fit);
            rt.anchoredPosition = new Vector2(at.x * fit + dx, at.y * fit + dy);
        }

        /// <summary>What a sprite draws, in world units about its pivot: its mesh
        /// (tight for the game's sprites and for the mod's own, so a large empty
        /// border of a picture does not count), else its bounds.</summary>
        private static Rect DrawnOf(Sprite sprite)
        {
            try
            {
                var v = sprite.vertices;
                if (v != null && v.Length > 2)
                {
                    Vector2 lo = v[0], hi = v[0];
                    for (int i = 1; i < v.Length; i++) { lo = Vector2.Min(lo, v[i]); hi = Vector2.Max(hi, v[i]); }
                    if (hi.x > lo.x && hi.y > lo.y) return Rect.MinMaxRect(lo.x, lo.y, hi.x, hi.y);
                }
            }
            catch { }
            var b = sprite.bounds;
            return Rect.MinMaxRect(b.min.x, b.min.y, b.max.x, b.max.y);
        }

        private static void AddPart(List<Part> parts, CharacterCreatorItemLoader loader, int id, CharacterItemType type, Vector2 faceOffset)
        {
            CharacterItem item = null;
            try { item = loader.GetItem(id, type); } catch { }
            if (item == null) return;
            SpriteRenderer sr = null;
            try { sr = item.GetComponent<SpriteRenderer>(); } catch { }
            var sprite = item.sprite != null ? item.sprite : (sr != null ? sr.sprite : null);
            if (sprite == null) return;
            var rect = sprite.rect;
            var pivot = rect.width > 0f && rect.height > 0f ? new Vector2(sprite.pivot.x / rect.width, sprite.pivot.y / rect.height) : new Vector2(0.5f, 0.5f);
            parts.Add(new Part
            {
                Sprite = sprite,
                Color = sr != null ? sr.color : Color.white,
                Order = sr != null ? sr.sortingOrder : 0,
                Scale = item.scale,
                Offset = item.offset,
                FaceOffset = faceOffset,
                Size = sprite.bounds.size,
                PivotFrac = pivot,
                Drawn = DrawnOf(sprite),
            });
        }

        /// <summary>What a live main-menu portrait shows, in a tile's pixels: the
        /// scale of its parts (the equipper's scaleM under the parts' parent), its
        /// body, its background (AvatarPortraitRules says where each stands). Without
        /// a portrait the parts alone at the fallback scale.</summary>
        private static PortraitLook ReadLook(float tile)
        {
            var look = new PortraitLook
            {
                K = AvatarPickerRules.FallbackK(tile),
                Share = AvatarPortraitRules.FallbackShare,
                Background = FaceColor,
                Source = "no live portrait",
            };
            try
            {
                foreach (var p in AvatarDefaults.MenuPortraits())
                {
                    if (p == null) continue;
                    var eq = p.GetComponentInChildren<CharacterCreatorItemEquipper>(true);
                    var bg = p.transform.Find("BG");
                    var bgRt = bg != null ? bg.GetComponent<RectTransform>() : null;
                    float bgW = bgRt != null ? bgRt.rect.width : 0f;
                    var parent = eq != null && eq.itemParent != null ? eq.itemParent.transform : null;
                    if (parent == null || !(bgW > 0f)) continue;
                    float partScale, px, py;
                    Walk(parent, p.transform, out partScale, out px, out py);
                    float units = AvatarPortraitRules.PartUnits(eq.scaleM, partScale);
                    look.K = AvatarPickerRules.Calibration(units, bgW, tile, look.K);
                    look.Source = "portrait " + p.gameObject.name + " (playerId " + p.playerId + "): scaleM " + F(eq.scaleM)
                        + " x parts " + F(partScale) + " = " + F(units) + " units per world unit, BG " + F(bgW);
                    object bgImg = UIFactory.tImage != null ? bg.GetComponent(UIFactory.tImage) : null;
                    var colorProp = bgImg != null ? bgImg.GetType().GetProperty("color", BindingFlags.Public | BindingFlags.Instance) : null;
                    if (colorProp != null)
                    {
                        var c = (Color)colorProp.GetValue(bgImg);
                        look.Background = new Color(c.r, c.g, c.b, 1f);
                    }
                    var body = BodyOf(parent);
                    if (body == null) break;
                    float bodyScale, bx, by;
                    Walk(body.transform, p.transform, out bodyScale, out bx, out by);
                    Vector2 world = body.sprite.bounds.size;
                    float perUnit = tile / bgW;
                    look.Body = body.sprite;
                    look.BodyColor = body.color;
                    look.BodySize = world * (bodyScale * perUnit);
                    look.BodyAt = new Vector2(bx - px, by - py) * perUnit;
                    look.Share = AvatarPortraitRules.BodyShare(Mathf.Max(world.x, world.y), bodyScale, bgW);
                    look.Source += ", body " + body.sprite.name + " " + F(world.x) + " x " + F(bodyScale) + " = share " + F(look.Share);
                    break;
                }
            }
            catch (Exception ex) { look.Source += " (" + ex.Message + ")"; }
            return look;
        }

        private static string F(float v) { return v.ToString("0.###", System.Globalization.CultureInfo.InvariantCulture); }

        /// <summary>The portrait's body: the sprite that stands beside the parts'
        /// parent and is shown.</summary>
        private static SpriteRenderer BodyOf(Transform parts)
        {
            var holder = parts.parent;
            for (int i = 0; holder != null && i < holder.childCount; i++)
            {
                var ch = holder.GetChild(i);
                if (ch == parts || !ch.gameObject.activeSelf) continue;
                var sr = ch.GetComponent<SpriteRenderer>();
                if (sr != null && sr.enabled && sr.sprite != null) return sr;
            }
            return null;
        }

        private static void Walk(Transform from, Transform ancestor, out float scale, out float x, out float y)
        {
            var chain = new List<Transform>(4);
            for (var t = from; t != null && t != ancestor; t = t.parent) chain.Add(t);
            var scales = new float[chain.Count];
            var xs = new float[chain.Count];
            var ys = new float[chain.Count];
            for (int i = 0; i < chain.Count; i++)
            {
                scales[i] = chain[i].localScale.x;
                xs[i] = chain[i].localPosition.x;
                ys[i] = chain[i].localPosition.y;
            }
            AvatarPortraitRules.Chain(scales, xs, ys, out scale, out x, out y);
        }

        private static void SetRaycast(GameObject go, bool on)
        {
            try
            {
                if (go == null || UIFactory.tImage == null || imgRaycastProp == null) return;
                var img = go.GetComponent(UIFactory.tImage);
                if (img != null) imgRaycastProp.SetValue(img, on);
            }
            catch { }
        }
    }

    /// <summary>The row's click: the Button's onClick cleared and re-wired by
    /// reflection once in Start (as CompetitiveMenuButton does), the click
    /// through ClickGuard (0.2 s per control), and the label re-asserted five
    /// times a second from cached handles (ROUNDS' ListMenuButton resets the
    /// text after submenu navigation); no lookup runs per frame.</summary>
    internal sealed class AvatarPresetsMenuButton : MonoBehaviour
    {
        private object tmp;
        private PropertyInfo textProp;
        private string label;
        private float enforceTimer;
        private int labelGeneration;

        private void Start()
        {
            try
            {
                var t = AvatarPresetPicker.TmpTextType;
                if (t != null)
                {
                    tmp = GetComponentInChildren(t);
                    textProp = AvatarPresetPicker.TmpTextProp;
                }
            }
            catch { }
            labelGeneration = I18n.CatalogueGeneration;
            label = RowLabel();
            // Codex r1 M1: a row whose Button could not be rewired is not a row; it
            // goes away and TryPlaceRow places it again on its next tick (bounded
            // by its retry budget), with no lookup in any per-frame path.
            if (!TryWire())
            {
                Plugin.Log.LogWarning("[AVATARPICK] row wiring incomplete; the row is removed and placed again");
                UnityEngine.Object.Destroy(gameObject);
            }
        }

        private void OnDestroy()
        {
            AvatarPresetPicker.RowGone(gameObject);
        }

        private static string RowLabel()
        {
            return I18n.Tr("AVATAR PRESETS");
        }

        /// <summary>The clone's Button.onClick loses the template's listener and
        /// gains OnClick, through UIFactory's cached Button type. False when
        /// anything along that path is missing.</summary>
        private bool TryWire()
        {
            try
            {
                var bt = UIFactory.tButton;
                if (bt == null) return false;
                var btn = GetComponent(bt);
                if (btn == null) return false;
                var onClickProp = bt.GetProperty("onClick", BindingFlags.Public | BindingFlags.Instance);
                var onClick = onClickProp != null ? onClickProp.GetValue(btn) : null;
                if (onClick == null) return false;
                var removeAll = onClick.GetType().GetMethod("RemoveAllListeners");
                if (removeAll != null) removeAll.Invoke(onClick, null);
                var add = onClick.GetType().GetMethod("AddListener");
                if (add == null) return false;
                UnityEngine.Events.UnityAction action = OnClick;
                add.Invoke(onClick, new object[] { action });
                return true;
            }
            catch (Exception ex) { Plugin.Log.LogWarning("[AVATARPICK] row wiring failed: " + ex.Message); return false; }
        }

        private void LateUpdate()
        {
            if (tmp == null || textProp == null) return;
            enforceTimer += Time.unscaledDeltaTime;
            if (enforceTimer < 0.2f) return;
            enforceTimer = 0f;
            try
            {
                int gen = I18n.CatalogueGeneration;
                if (gen != labelGeneration) { labelGeneration = gen; label = RowLabel(); }   // L1: a language change re-translates the label
                if ((textProp.GetValue(tmp) as string) != label) textProp.SetValue(tmp, label);
            }
            catch { }
        }

        private void OnClick()
        {
            if (!ClickGuard.Claim(this)) return;
            AvatarPresetPicker.Toggle();
        }
    }

    /// <summary>The open picker's per-frame tick: Escape closes it; the F5 menu or
    /// any other input owner appearing closes it too (Codex r1/r2 H2: the surfaces
    /// never overlap); a catalogue change closes it (L1, Codex r2 H3: no rebuild on
    /// this path). Per frame: one predicate of boolean flags, one key, one int compare; no lookup, no composition.</summary>
    internal sealed class AvatarPickerEscape : MonoBehaviour
    {
        private void Update()
        {
            if (CompetitiveUI.InputOwnedBesidesAvatarPicker) { AvatarPresetPicker.Close(); return; }
            if (Input.GetKeyDown(KeyCode.Escape)) { AvatarPresetPicker.Close(); return; }
            AvatarPresetPicker.CloseIfStale();
        }
    }

    /// <summary>UI pass 1 (U2): why a greyed Vanilla button is grey, said in the
    /// tile's own line while the mouse is over the button. Per frame: one rectangle
    /// test; the text is written on a change only.</summary>
    internal sealed class AvatarPickerHover : MonoBehaviour
    {
        private object line;
        private string reason;
        private bool shown;

        internal void Bind(object hintLine, string why)
        {
            line = hintLine;
            reason = why;
        }

        private void Update()
        {
            bool over = NativeUI.PointerOverActive(gameObject);
            if (over == shown) return;
            shown = over;
            UIFactory.SetTextRaw(line, over ? reason : "");
        }
    }
}
