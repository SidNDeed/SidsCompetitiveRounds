using System;
using System.Collections.Generic;
using System.Reflection;
using System.Text;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>
    /// The Admin tab (ORDER ADMIN-UI-1): one row of seven sub-tabs, and the page
    /// under each. AdminMenuRules holds which launcher stands on which page and
    /// who sees what, AdminPageRules the words, AdminModel the two reads'
    /// answers, AdminCharts the drawings; this file builds the pages and asks
    /// each page's reads when it is opened.
    ///
    /// A page is built when its role first opens it, so a chat moderator who is
    /// no admin has the Chat page with its four buttons and nothing else is
    /// built or asked for that role. The roles resolve after the panel is built;
    /// a change of role builds the pages anew.
    /// </summary>
    public static partial class NativeUI
    {
        // ---- state ---------------------------------------------------------
        private static Transform adminPagesRoot;
        private static GameObject adminPageBar;
        private static GameObject[] adminPageBtns;
        private static object[] adminPageTexts;
        private static readonly GameObject[] adminPages = new GameObject[AdminMenuRules.PageCount];
        private static bool adminBuiltFull;
        /// <summary>The page asked for; it outlives rebuilds (a language switch
        /// re-runs BuildPage). The page shown is the role's clamp of it.</summary>
        private static int adminPage;
        private static int adminShown = -1;

        private static object txtAdminFlagsHdr, txtAdminBansHdr, txtAdminSeriesHdr, txtAdminQuarantineHdr;
        private static GameObject adminFlagsContainer, adminBansContainer, adminSeriesContainer, adminQuarantineContainer;
        private static readonly List<GameObject> adminFlagRowPool = new List<GameObject>();
        private static readonly List<GameObject> adminBanRowPool = new List<GameObject>();
        private static readonly List<GameObject> adminSeriesRowPool = new List<GameObject>();
        private static readonly List<GameObject> adminQuarantineRowPool = new List<GameObject>();
        private static readonly List<ApiClient.QuarantineReportEntry> adminQuarantineRowBindings = new List<ApiClient.QuarantineReportEntry>();
        private const int ADMIN_QUARANTINE_ROW_CAP = 20;

        /* Supported translation languages, mirroring the server's I18N_LANGS -
         * it rejects anything else outright (a transposed code would mint a
         * grant no pack can ever serve). Labels stay in their own language, as
         * they do in the Settings picker; codes are the wire values and must
         * never be translated. */
        private static readonly string[] I18N_GRANT_LANG_LABELS = { "Espanol (es)", "Russkiy (ru)", "Ukrainska (uk)", "Svenska (sv)" };
        private static readonly string[] I18N_GRANT_LANG_CODES = { "es", "ru", "uk", "sv" };

        /// <summary>The rule's three verdict colours: one green for grant or
        /// restore, one red for remove or revert, one grey for disabled. With
        /// C_BTN for every other launcher the admin region draws exactly four
        /// button colours; navigation is C_TAB/C_TABACT like every bar in this UI.</summary>
        private static readonly Color C_ADMIN_POS = new Color(0.2f, 0.45f, 0.2f, 0.9f);
        private static readonly Color C_ADMIN_NEG = new Color(0.5f, 0.25f, 0.16f, 0.9f);
        private static readonly Color C_ADMIN_OFF = new Color(0.18f, 0.18f, 0.18f, 0.75f);

        private static Color AdminToneColour(AdminMenuRules.Tone tone)
        {
            switch (tone)
            {
                case AdminMenuRules.Tone.NavActive: return C_TABACT;
                case AdminMenuRules.Tone.Nav: return C_TAB;
                case AdminMenuRules.Tone.Positive: return C_ADMIN_POS;
                case AdminMenuRules.Tone.Negative: return C_ADMIN_NEG;
                case AdminMenuRules.Tone.Disabled: return C_ADMIN_OFF;
                default: return C_BTN;
            }
        }

        /// <summary>A verdict button's colour from its label's kind and its state.</summary>
        private static Color AdminVerdictColour(string label, bool enabled)
        {
            return AdminToneColour(AdminMenuRules.ToneFor(AdminMenuRules.KindOfVerdict(label), enabled));
        }

        /// <summary>A launcher's size: the width its translated label needs by the
        /// rule, at the launcher height. Callers pass the same literal their
        /// CreateButton translates, so box and text agree in every locale.</summary>
        private static Vector2 AdminLauncherSize(string label)
        {
            return new Vector2(AdminMenuRules.LauncherWidth(I18n.Tr(label)), 26);
        }

        // Ask 14: the count of open player reports, on the launcher's corner.
        private static GameObject playerReportBadgeGO;
        private static object playerReportBadgeTxt;
        private static int playerReportOpen;

        /// <summary>The badge of the Player Reports launcher: the mail badge's
        /// disc at 20 px, anchored on the button's top right corner. It is a
        /// child of the button, so it takes no width and the packed row does not
        /// move, and it takes no clicks.</summary>
        private static void BuildPlayerReportBadge(GameObject launcher)
        {
            playerReportBadgeGO = null; playerReportBadgeTxt = null;
            if (launcher == null) return;
            var badge = new GameObject("APlrRptBadge");
            badge.transform.SetParent(launcher.transform, false);
            var brt = badge.AddComponent<RectTransform>();
            brt.anchorMin = brt.anchorMax = new Vector2(1f, 1f);
            brt.pivot = new Vector2(0.5f, 0.5f);
            brt.anchoredPosition = new Vector2(-4f, -4f);
            brt.sizeDelta = new Vector2(20f, 20f);
            if (UIFactory.tImage != null)
            {
                var bimg = badge.AddComponent(UIFactory.tImage);
                try
                {
                    var bf = BindingFlags.Public | BindingFlags.Instance;
                    UIFactory.tImage.GetProperty("sprite", bf)?.SetValue(bimg, GetUtilBadgeSprite());
                    UIFactory.tImage.GetProperty("preserveAspect", bf)?.SetValue(bimg, true);
                    UIFactory.tImage.GetProperty("raycastTarget", bf)?.SetValue(bimg, false);
                    UIFactory.tImage.GetProperty("color", bf)?.SetValue(bimg, new Color(0.898f, 0.224f, 0.208f, 1f));   // #E53935, the mail badge's red
                }
                catch { }
            }
            playerReportBadgeTxt = UIFactory.CreateText("APlrRptBadgeTxt", badge.transform, "", 12f, C_WHITE, UIFactory.AlignMidCenter, sizeDelta: new Vector2(20, 20));
            var tgo = (playerReportBadgeTxt as Component)?.gameObject;
            if (tgo != null) { var trt = tgo.GetComponent<RectTransform>(); trt.anchorMin = Vector2.zero; trt.anchorMax = Vector2.one; trt.offsetMin = Vector2.zero; trt.offsetMax = Vector2.zero; }
            UIFactory.SetBold(playerReportBadgeTxt, true);
            UIFactory.FitOneLine(playerReportBadgeTxt);
            playerReportBadgeGO = badge;
            SetPlayerReportBadge(playerReportOpen);
        }

        /// <summary>The count of open reports as the last admin read gave it
        /// (PlayerReportUI). The badge hides at 0 and reads "99+" past 99.</summary>
        internal static void SetPlayerReportBadge(int open)
        {
            playerReportOpen = open < 0 ? 0 : open;
            try
            {
                if (playerReportBadgeGO == null) return;
                string t = PlayerReportRules.CountText(playerReportOpen);
                bool show = t.Length > 0;
                if (playerReportBadgeGO.activeSelf != show) playerReportBadgeGO.SetActive(show);
                if (show && playerReportBadgeTxt != null) UIFactory.SetTextRaw(playerReportBadgeTxt, t);
            }
            catch { }
        }

        // ---- the frame -------------------------------------------------------

        private static GameObject NewAdminBlock(string name, Transform parent, int spacing)
        {
            var go = new GameObject(name); go.transform.SetParent(parent, false); go.AddComponent<RectTransform>();
            UIFactory.AddVLG(go, spacing: spacing);
            return go;
        }

        private static GameObject NewAdminRow(string name, Transform parent, float height, int spacing = AdminMenuRules.RowSpacing)
        {
            var go = new GameObject(name); go.transform.SetParent(parent, false); go.AddComponent<RectTransform>();
            UIFactory.AddHLG(go, spacing: spacing); UIFactory.AddLE(go, prefH: height, minH: height, flexH: 0);
            return go;
        }

        /// <summary>A caption that takes the width its row leaves.</summary>
        private static object AdminCaption(string name, Transform parent, float pt)
        {
            var t = UIFactory.CreateText(name, parent, "", pt, C_SUB, UIFactory.AlignMidLeft, sizeDelta: new Vector2(300, 22));
            UIFactory.FitOneLine(t);
            UIFactory.SetBold(t, true);
            var go = (t as Component)?.gameObject;
            if (go != null) UIFactory.AddLE(go, minW: 120, prefW: 300, flexW: 1, flexH: 0);
            return t;
        }

        private static object AdminLine(string name, Transform parent, float pt, Color colour)
        {
            var t = UIFactory.CreateText(name, parent, "", pt, colour, UIFactory.AlignMidLeft, sizeDelta: new Vector2(400, 18));
            UIFactory.FitOneLine(t);
            return t;
        }

        /// <summary>A line of words that may take two.</summary>
        private static object AdminWrapped(string name, Transform parent, float pt)
        {
            var t = UIFactory.CreateText(name, parent, "", pt, C_SUB, UIFactory.AlignTopLeft, sizeDelta: new Vector2(AdminPageRules.ThirdWidth, 38));
            UIFactory.SetWordWrap(t, true);
            return t;
        }

        private static void AdminSpacer(Transform row)
        {
            var go = new GameObject("S"); go.transform.SetParent(row, false); go.AddComponent<RectTransform>();
            UIFactory.AddLE(go, flexW: 1);
        }

        /// <summary>The rows a page's launcher buttons go in, for the role, packed
        /// by the rule from the translated labels; slots maps an id to its row.</summary>
        private static Dictionary<string, Transform> AdminButtonRows(Transform parent, AdminMenuRules.Page page, bool full)
        {
            var slots = new Dictionary<string, Transform>(StringComparer.Ordinal);
            var ls = AdminMenuRules.PageButtons(page, full);
            var widths = new int[ls.Length];
            for (int i = 0; i < ls.Length; i++) widths[i] = AdminMenuRules.LauncherWidth(I18n.Tr(ls[i].Label));
            var rows = AdminMenuRules.PackRows(widths, AdminMenuRules.RowSpacing, AdminMenuRules.ContentWidth);
            GameObject row = null;
            int cur = -1;
            for (int i = 0; i < ls.Length; i++)
            {
                if (rows[i] != cur) { cur = rows[i]; row = NewAdminRow("AGR" + page + cur, parent, 30f); }
                slots[ls[i].Id] = row.transform;
            }
            return slots;
        }

        /// <summary>One launcher by its table row: label, page, scope and colour
        /// come from AdminMenuRules, the handler from the call site, main's
        /// unchanged. The box is sized from the translated label CreateButton
        /// draws (CreateText calls I18n.Tr), so box and text agree in every
        /// locale. Call sites run in the table's order, which is a row's
        /// left-to-right order.</summary>
        private static GameObject AdminLauncher(Dictionary<string, Transform> slots, string id, UnityEngine.Events.UnityAction onClick)
        {
            var l = AdminMenuRules.LauncherById(id);
            Transform row;
            if (l == null || !slots.TryGetValue(id, out row) || row == null)
            {
                Plugin.Log.LogWarning("[AdminMenu] no table row for launcher " + id);
                return null;
            }
            return UIFactory.CreateButton(id, row, l.Label, 13f, C_WHITE, AdminToneColour(AdminMenuRules.ToneOf(l)), onClick, sizeDelta: AdminLauncherSize(l.Label));
        }

        private static GameObject BuildAdminTab(Transform parent)
        {
            var panel = new GameObject("AdminPanel");
            panel.transform.SetParent(parent, false);
            panel.AddComponent<RectTransform>();
            panel.AddComponent<AdminDataMark>();   // F3: the audit writes no shown text of the admin tab
            UIFactory.AddVLG(panel, spacing: 6, padL: 8, padR: 8, padT: 6, padB: 6);
            UIFactory.AddLE(panel, flexH: 1);
            panel.AddComponent<AdminTicker>();

            adminPageBar = new GameObject("APages"); adminPageBar.transform.SetParent(panel.transform, false); adminPageBar.AddComponent<RectTransform>();
            UIFactory.AddHLG(adminPageBar, spacing: AdminMenuRules.PageTabSpacing); UIFactory.AddLE(adminPageBar, prefH: 28, minH: 28, flexH: 0);
            adminPageBtns = new GameObject[AdminMenuRules.PageLabels.Length];
            adminPageTexts = new object[AdminMenuRules.PageLabels.Length];
            for (int p = 0; p < AdminMenuRules.PageLabels.Length; p++)
            {
                int pi = p;
                var pb = UIFactory.CreateButton("APage" + p, adminPageBar.transform, AdminMenuRules.PageLabels[p], AdminMenuRules.PageTabPt, C_LABEL,
                    AdminToneColour(AdminMenuRules.NavTone(false)), () => OpenAdminPage(pi), sizeDelta: new Vector2(AdminMenuRules.PageTabWidth, 26));
                adminPageBtns[p] = pb;
                adminPageTexts[p] = UIFactory.GetButtonText(pb);
                UIFactory.FitOneLine(adminPageTexts[p]);
            }
            adminPagesRoot = NewAdminBlock("APagesRoot", panel.transform, 0).transform;
            UIFactory.AddLE(adminPagesRoot.gameObject, flexH: 1);
            ClearAdminPages();
            ApplyAdminPanelScope();
            return panel;
        }

        /// <summary>Forget every page body and what stands in it. The answers in
        /// hand stay while the identity and its flags stay: the pages are filled
        /// from them when they are built again. A change of identity or the loss of
        /// a flag drops every answer, through DropAdminData, which ApiClient's one
        /// drop (DropAuthorityData) calls. The moderator log's answer is also
        /// dropped by its own page: when it is opened at a record (OpenAdminLogAt,
        /// whose filters it clears) and when a read for another question fails
        /// in AskAdminLog (the rows held answer the question before it).</summary>
        private static void ClearAdminPages()
        {
            for (int p = 0; p < adminPages.Length; p++)
            {
                if (adminPages[p] != null) UnityEngine.Object.Destroy(adminPages[p]);
                adminPages[p] = null;
            }
            adminAskedOpen = -1;   // M7: a page built again asks its reads again
            adminFlagRowPool.Clear(); adminBanRowPool.Clear(); adminSeriesRowPool.Clear();
            adminQuarantineRowPool.Clear();   // its bindings are written again by each row's next fill
            adminFlagsContainer = adminBansContainer = adminSeriesContainer = adminQuarantineContainer = null;
            txtAdminFlagsHdr = txtAdminBansHdr = txtAdminSeriesHdr = txtAdminQuarantineHdr = null;
            playerReportBadgeGO = null; playerReportBadgeTxt = null;
            ClearAdminOverview(); ClearAdminLog(); ClearAdminChat(); ClearAdminServer(); ClearAdminReviews();
            adminShown = -1;
        }

        /// <summary>F1 (CLIENT-FOLD-4-FIX1): everything the admin pages hold from an
        /// admin or moderator read, dropped at a change of identity and at the loss of
        /// a flag. Called by ApiClient.DropAuthorityData alone. The page bodies go with
        /// it; a page is built again, and reads again, under the new authority. One
        /// statement per field: the census test holds each one here.</summary>
        internal static void DropAdminData()
        {
            ClosePageWindows();   // H1: every surface over the page closes, emptied, before the data goes
            adminAskedOpen = -1;   // M7: the next opening of a page under the new identity asks its reads
            adminOv = null;
            adminOvAt = default(DateTime);
            adminOvSkew = TimeSpan.Zero;
            adminOvMark.Clear();
            adminOvFailed = false;
            adminOvCode = 0;
            adminOvAsked = -1f;
            adminOvDrawn = null;
            adminLockWhen = "";
            adminLockWho = "";
            adminLockMark.Clear();
            adminLockRead = false;
            adminLockFailed = false;
            adminLockCode = 0;
            adminLog = null;
            adminLogAt = default(DateTime);
            adminLogCode = 0;
            adminLogFailed = false;
            adminLogMark.Clear();
            adminLogHeld = "";
            adminLogDrawn = null;
            // FIX 1 M1: the Log page's filters (a player's and an actor's id and name taken from an answer, the
            // kind, the search text) and its page keys, and the quarantine rows' entries, go with the authority
            adminLogPlayer = "";
            adminLogPlayerName = "";
            adminLogKind = "";
            adminLogKindLabel = "";
            adminLogActor = "";
            adminLogActorName = "";
            adminLogSearch = "";
            adminLogAsked = "";
            adminLogKeys.Clear();
            adminLogAfter = "";
            adminLogSeek = false;
            adminLogSeekAt = null;
            adminLogSeekAction = "";
            adminQuarantineRowBindings.Clear();
            playerReportOpen = 0;
            ClearAdminPages();
            dirty = true;
        }

        /// <summary>F1: the UI follows the authority flags in the tick they change. Without
        /// either flag no admin tab, no admin page and no window over one stands: the
        /// windows close, an open admin tab gives way to Home, the tab bar loses the
        /// admin slot. With a flag the pages are scoped to it (ApplyAdminPanelScope).
        /// Called by ApiClient.SetAuthority and ApiClient.DropAuthorityData.</summary>
        internal static void FollowAuthority()
        {
            try
            {
                if (!CanModerateChat)
                {
                    ClosePageWindows();
                    if (currentTab == 6)
                    {
                        if (groupButtons != null) SwitchTab(TAB_HOME);
                        else currentTab = TAB_HOME;
                    }
                }
                UpdateTabBarVisual();
                ApplyAdminPanelScope();
            }
            catch (Exception ex) { Plugin.Log?.LogWarning("[ADMIN] the UI's follow of the flags failed: " + ex.GetType().Name); }
            dirty = true;
        }

        /// <summary>Shows the page of the role: builds it when it is not built,
        /// hides the others, paints the row of sub-tabs. Called at build, when
        /// the tab is opened, by the sub-tabs and on every refresh, because the
        /// authority resolves asynchronously. A page it builds under the admin flag
        /// asks its first read at once (F6), whatever built it; true when it built
        /// one, so a caller does not ask the same reads again.</summary>
        private static bool ApplyAdminPanelScope()
        {
            bool full = ApiClient.IsAdmin;
            if (adminBuiltFull != full) { ClearAdminPages(); adminBuiltFull = full; }
            if (adminPageBar != null) adminPageBar.SetActive(AdminMenuRules.PageBarShown(full));
            int page = (int)AdminMenuRules.ClampPage(adminPage, full);
            bool built = false;
            if (adminPagesRoot != null && adminPages[page] == null && CanModerateChat && currentTab == 6)
            {
                adminPages[page] = BuildAdminPage((AdminMenuRules.Page)page, full);
                built = adminPages[page] != null;
            }
            for (int p = 0; p < adminPages.Length; p++)
                if (adminPages[p] != null && adminPages[p].activeSelf != (p == page)) adminPages[p].SetActive(p == page);
            adminShown = adminPages[page] != null ? page : -1;
            PaintAdminPageBar(page);
            // F6: a page built under authority starts its first read (and with it the
            // Overview's minute timer) without any press.
            if (built && full) AskAdminPage();
            return built;
        }

        private static void PaintAdminPageBar(int page)
        {
            if (adminPageBtns == null) return;
            for (int i = 0; i < adminPageBtns.Length; i++)
            {
                if (adminPageBtns[i] == null) continue;
                bool active = i == page;
                UIFactory.SetImageColor(adminPageBtns[i], AdminToneColour(AdminMenuRules.NavTone(active)));
                if (adminPageTexts == null || i >= adminPageTexts.Length || adminPageTexts[i] == null) continue;
                UIFactory.SetColor(adminPageTexts[i], active ? C_WHITE : C_LABEL);
                UIFactory.SetBold(adminPageTexts[i], active);
                UIFactory.SetTextRaw(adminPageTexts[i], AdminMenuRules.TabLabel(I18n.Tr(AdminMenuRules.PageLabels[i]), AdminPageWaiting((AdminMenuRules.Page)i)));
            }
        }

        /// <summary>The small number on a sub-tab: Reviews has the sum of what
        /// waits as the Overview's last answer gave it; no other page counts.</summary>
        private static int? AdminPageWaiting(AdminMenuRules.Page page)
        {
            // F1: a number without room for its time is cleared when the last read failed.
            return page == AdminMenuRules.Page.Reviews && AdminOvRead() == AdminPageRules.ReadSays.Read ? AdminModel.WaitSum(adminOv) : null;
        }

        private static GameObject BuildAdminPage(AdminMenuRules.Page page, bool full)
        {
            adminTickStopped &= ~(1 << (int)page);
            var body = NewAdminBlock("APage" + page, adminPagesRoot, 6);
            body.AddComponent<AdminDataMark>();   // F3: each admin page holds admin data
            UIFactory.AddLE(body, flexH: 1);
            switch (page)
            {
                case AdminMenuRules.Page.Overview: BuildAdminOverview(body.transform); break;
                case AdminMenuRules.Page.Players: BuildAdminPlayers(body.transform); break;
                case AdminMenuRules.Page.Bans: BuildBannedTab(body.transform); break;
                case AdminMenuRules.Page.Chat: BuildAdminChat(body.transform, full); break;
                case AdminMenuRules.Page.Reviews: BuildAdminReviews(body.transform); break;
                case AdminMenuRules.Page.Log: BuildAdminLog(body.transform); break;
                case AdminMenuRules.Page.Server: BuildAdminServer(body.transform); break;
            }
            return body;
        }

        /// <summary>A sub-tab's press: the page is shown and its reads are asked once.</summary>
        private static void OpenAdminPage(int page)
        {
            if (page != adminPage) ClosePageWindows();   // F5: a window over the page closes with its page
            adminPage = page;
            if (!ApplyAdminPanelScope()) AskAdminPage();   // a page it built has asked already (F6)
            dirty = true;
        }

        /// <summary>The tab was opened (SwitchTab).</summary>
        private static void AdminTabOpened()
        {
            if (!ApplyAdminPanelScope() && ApiClient.IsAdmin) AskAdminPage();
        }

        /// <summary>The reads of the page that is open: asked when it is opened,
        /// and again by the bottom bar's Refresh. A moderator's opening asks
        /// nothing; their Refresh asks the mute list, as before.</summary>
        private static void AskAdminPage(bool press = false)
        {
            var sid = MatchTracker.LocalSteamId;
            if (string.IsNullOrEmpty(sid)) return;
            if (!ApiClient.IsAdmin) return;
            int shown = (int)AdminMenuRules.ClampPage(adminPage, true);
            // M7 (FIX2): a page's reads are asked when an opening reaches it and not again while it stays the
            // page; only the last page asked is remembered, so A, B, A asks A twice (L5, FIX 1).
            if (!AdminMenuRules.AskOnOpen(press, adminAskedOpen, adminAskedPage, AdminOpening, shown)) return;
            adminAskedOpen = AdminOpening; adminAskedPage = shown;
            switch ((AdminMenuRules.Page)shown)
            {
                case AdminMenuRules.Page.Overview: AskAdminOverview(); break;
                case AdminMenuRules.Page.Bans: ApiClient.FetchBannedUsers(sid); break;
                case AdminMenuRules.Page.Chat: ApiClient.FetchChatMutes(sid); AskAdminLockdown(); break;
                case AdminMenuRules.Page.Reviews: ApiClient.FetchFlaggedMatches(sid); ApiClient.FetchAdminRecentSeries(sid); ApiClient.FetchAdminQuarantine(sid); break;
                case AdminMenuRules.Page.Log: ReloadAdminLog(); break;
                case AdminMenuRules.Page.Server: AskAdminServer(); break;
            }
        }

        /// <summary>The bottom bar's Refresh on this tab (RefreshData): `press` is true for
        /// the button and false for the overlay's opening (Open calls RefreshData too).</summary>
        private static void RefreshAdminData(bool press)
        {
            var sid = MatchTracker.LocalSteamId;
            if (string.IsNullOrEmpty(sid)) return;
            // Every other read here is admin-HMAC gated, so for a moderator it is a
            // guaranteed 403; the mute list is the only live data on their view.
            if (!ApiClient.IsAdmin) { if (ApiClient.IsChatModerator) ApiClient.FetchChatMutes(sid); return; }
            AskAdminPage(press);
            // On the Server page the press reads the overview as well (its opening
            // asks nothing of it).
            if (press && AdminMenuRules.ClampPage(adminPage, true) == AdminMenuRules.Page.Server) AskAdminOverview();
        }

        // M7 (FIX2): the opening and the page of the last ask (AskAdminPage).
        private static int adminAskedOpen = -1, adminAskedPage = -1;

        private static void RefreshAdmin()
        {
            ApplyAdminPanelScope();
            if (!ApiClient.IsAdmin || adminShown < 0) return;
            switch ((AdminMenuRules.Page)adminShown)
            {
                case AdminMenuRules.Page.Overview: FillAdminOverview(); break;
                case AdminMenuRules.Page.Bans: RefreshBannedTab(); break;
                case AdminMenuRules.Page.Chat: FillAdminChat(); break;
                case AdminMenuRules.Page.Reviews: FillAdminReviews(); break;
                case AdminMenuRules.Page.Log: FillAdminLog(); break;
                case AdminMenuRules.Page.Server: FillAdminServer(); break;
            }
        }

        /// <summary>The pages whose pointer work has thrown (a bit each), until
        /// each is built again.</summary>
        private static int adminTickStopped;

        /// <summary>A pointer rule has thrown: said once, and the page shown has
        /// no pointer work until it is built again.</summary>
        internal static void AdminTickFailed(Exception ex)
        {
            if (adminShown >= 0) adminTickStopped |= 1 << adminShown;
            Plugin.Log.LogWarning("[ADMIN] the pointer work of the shown admin page stopped: " + ex.GetType().Name);
        }

        /// <summary>One frame of the open panel (AdminTicker).</summary>
        internal static void AdminTick()
        {
            if (currentTab != 6 || !ApiClient.IsAdmin || adminShown < 0) return;
            if ((adminTickStopped & (1 << adminShown)) != 0) return;
            bool pointer = IsOpen && !CompetitiveUI.PageImguiHidden && !ClickHandler.ModalBlockInput && !SessionReportView.Active;
            switch ((AdminMenuRules.Page)adminShown)
            {
                case AdminMenuRules.Page.Overview:
                    TickAdminOverview(pointer);
                    break;
                case AdminMenuRules.Page.Log:
                    TickAdminLog(pointer);
                    break;
            }
        }

        /// <summary>A time in the viewer's own zone, with its date.</summary>
        private static string AdminWhen(DateTime? utc)
        {
            if (!utc.HasValue) return "";
            DateTime l = utc.Value.ToLocalTime();
            return DateFmt.FullShortYear(l) + " " + l.ToString("HH:mm", _INV);
        }

        // ---- Overview ----------------------------------------------------------

        private static AdminModel.Overview adminOv;
        private static TimeSpan adminOvSkew = TimeSpan.Zero;
        private static bool adminOvFailed;
        private static readonly InFlightMark adminOvMark = new InFlightMark(InFlightMark.AdminReadSeconds);   // F4
        private static long adminOvCode;
        private static float adminOvAsked = -1f;
        private static DateTime adminOvAt;
        private static object[] adminTileTitles, adminTileValues, adminTileWords, adminTileNotes;
        private static object txtAdminOvLine;
        private static AdminChart adminGames, adminHours, adminNew, adminMods, adminMonths;
        private static AdminBars adminWaits, adminVersions;
        private static object adminOvDrawn;
        private static object txtAdminLastTitle, txtAdminLastUnit, txtAdminLastNone;
        private static Transform adminLastBox;
        private static readonly List<GameObject> adminLastRows = new List<GameObject>();
        private static readonly List<object> adminLastTexts = new List<object>();

        private static void ClearAdminOverview()
        {
            adminTileTitles = adminTileValues = adminTileWords = adminTileNotes = null; txtAdminOvLine = null;
            adminGames = adminHours = adminNew = adminMods = adminMonths = null;
            adminWaits = null; adminVersions = null; adminOvDrawn = null;
            txtAdminLastTitle = txtAdminLastUnit = txtAdminLastNone = null; adminLastBox = null;
            adminLastRows.Clear(); adminLastTexts.Clear();
        }

        private static void BuildAdminOverview(Transform body)
        {
            var tiles = NewAdminRow("AOTiles", body, 102f);
            adminTileTitles = new object[AdminPageRules.Tiles]; adminTileValues = new object[AdminPageRules.Tiles]; adminTileWords = new object[AdminPageRules.Tiles]; adminTileNotes = new object[AdminPageRules.Tiles];
            for (int i = 0; i < AdminPageRules.Tiles; i++)
            {
                var tile = UIFactory.CreatePanel("AOTile" + i, tiles.transform, AdminCharts.PANEL);
                UIFactory.AddLE(tile, flexW: 1);
                adminTileTitles[i] = AdminCharts.Text(tile.transform, "AOTT" + i, AdminPageRules.TextPt, AdminCharts.DIM, UIFactory.AlignMidLeft, true);
                AdminCharts.Top(AdminCharts.Go(adminTileTitles[i]), 10f, 6f, 5f, 18f);
                adminTileValues[i] = AdminCharts.Text(tile.transform, "AOTV" + i, AdminPageRules.TileValuePt(true), AdminCharts.TEXT, UIFactory.AlignMidLeft, true);
                AdminCharts.Top(AdminCharts.Go(adminTileValues[i]), 10f, 6f, 24f, 34f);
                // F3: the words for a missing value in the value size, on up to two lines in the number's place.
                adminTileWords[i] = AdminCharts.Text(tile.transform, "AOTW" + i, AdminPageRules.TileValuePt(false), AdminCharts.DIM, UIFactory.AlignMidLeft, false);
                UIFactory.SetWordWrap(adminTileWords[i], true);
                AdminCharts.Top(AdminCharts.Go(adminTileWords[i]), 10f, 6f, 24f, 34f);
                // The note may take two lines (AdminPageRules.TileNoteWidth): what the sum leaves out, and the UTC day.
                adminTileNotes[i] = AdminCharts.Text(tile.transform, "AOTN" + i, AdminPageRules.TextPt, AdminCharts.TEXT, UIFactory.AlignTopLeft, false);
                UIFactory.SetWordWrap(adminTileNotes[i], true);
                AdminCharts.Top(AdminCharts.Go(adminTileNotes[i]), 10f, 6f, 60f, 36f);
            }
            txtAdminOvLine = AdminLine("AOLine", body, AdminPageRules.TextPt, AdminCharts.DIM);

            var cols = new GameObject("AOCols"); cols.transform.SetParent(body, false); cols.AddComponent<RectTransform>();
            UIFactory.AddHLG(cols, spacing: 8, forceExpandW: true); UIFactory.AddLE(cols, flexH: 1);
            var left = NewAdminBlock("AOLeft", cols.transform, 6); UIFactory.AddLE(left, prefW: 900, flexW: 1, flexH: 1);
            var right = NewAdminBlock("AORight", cols.transform, 6); UIFactory.AddLE(right, prefW: 900, flexW: 1, flexH: 1);
            adminGames = new AdminChart("AOGames", left.transform, true, 120f, 1.3f);
            adminHours = new AdminChart("AOHours", right.transform, true, 120f, 1.3f);
            adminWaits = new AdminBars("AOWaits", left.transform, AdminPageRules.WaitLabelWidth, AdminPageRules.WaitValueWidth, 17f, 156f, 0.4f, false);
            adminNew = new AdminChart("AONew", right.transform, true, 120f, 1f);
            adminMods = new AdminChart("AOMods", left.transform, true, 120f, 1f);
            adminMonths = new AdminChart("AOMonths", right.transform, false, 100f, 0.7f);
            adminVersions = new AdminBars("AOVers", left.transform, AdminPageRules.VersionLabelWidth, AdminPageRules.VersionValueWidth, 16f, 186f, 0f, false);

            var last = UIFactory.CreatePanel("AOLast", right.transform, AdminCharts.PANEL);
            UIFactory.AddLE(last, minH: 200f, flexH: 0f, flexW: 1);
            txtAdminLastTitle = AdminCharts.Text(last.transform, "AOLT", AdminPageRules.TitlePt, AdminCharts.TEXT, UIFactory.AlignMidLeft, true);
            AdminCharts.Top(AdminCharts.Go(txtAdminLastTitle), 8f, 6f, 4f, 20f);
            txtAdminLastUnit = AdminCharts.Text(last.transform, "AOLU", AdminPageRules.TextPt, AdminCharts.DIM, UIFactory.AlignMidRight, false);
            AdminCharts.Top(AdminCharts.Go(txtAdminLastUnit), 6f, 8f, 4f, 20f);
            txtAdminLastNone = AdminCharts.Text(last.transform, "AOLN", AdminPageRules.ValuePt, AdminCharts.DIM, UIFactory.AlignMidCenter, false);
            AdminCharts.Fill(AdminCharts.Go(txtAdminLastNone), 6f, 6f, 6f, 20f);
            var box = NewAdminBlock("AOLB", last.transform, 1);
            AdminCharts.Fill(box, 6f, 4f, 6f, 26f);
            adminLastBox = box.transform;
            adminOvDrawn = null;
            FillAdminOverview();
        }

        /// <summary>The Overview's one read. Asked when its page is opened, by
        /// Refresh, and after a minute while it is open; one at a time.</summary>
        private static void AskAdminOverview()
        {
            if (adminOvMark.Busy(FlightHost.Now)) return;
            var sid = MatchTracker.LocalSteamId;
            if (string.IsNullOrEmpty(sid) || !ApiClient.IsAdmin) return;
            int gen = adminOvMark.Begin(FlightHost.OfPlugin(), FlightHost.Now);
            adminOvAsked = Time.unscaledTime;
            dirty = true;   // with no answer standing the blocks say that it is being read
            ApiClient.FetchAdminOverview(sid, (ok, code, body) =>
            {
                if (!adminOvMark.End(gen)) return;   // F4: an older read's answer changes nothing
                adminOvCode = code;
                var o = ok ? AdminModel.ParseOverview(body) : null;
                adminOvFailed = o == null || !o.Read;
                if (!adminOvFailed)
                {
                    adminOv = o;
                    adminOvAt = DateTime.UtcNow;
                    adminOvSkew = o.Now.HasValue ? o.Now.Value - DateTime.UtcNow : TimeSpan.Zero;
                }
                adminOvDrawn = null;
                dirty = true;
            });
        }

        /// <summary>The word where the Overview has no number to give.</summary>
        private static string AdminNoneWord() { return AdminPageRules.NoneWord(AdminOvRead()); }

        /// <summary>The overview's read as every page that shows it says it (F1):
        /// the Overview, the Reviews page's line and sub-tab, the Server page.</summary>
        private static AdminPageRules.ReadSays AdminOvRead()
        {
            // F4: a read given up (its host gone, its bound passed) says it failed, never "reading"
            double now = FlightHost.Now;
            return AdminPageRules.ReadOf(adminOv != null, adminOvMark.Busy(now), adminOvFailed || adminOvMark.GaveUp(now), adminOvCode);
        }

        private static string AdminOvWhen() { return AdminWhen(adminOv != null ? (DateTime?)adminOvAt : null); }

        /// <summary>A list's caption by its own read (F5): no number after a failed
        /// read; the rows of the last good read stand with that read's time.</summary>
        private static string AdminListHead(string name, AdminModel.ListState st, int count, string none)
        {
            return AdminPageRules.ListHead(name, AdminPageRules.Says(st, count), count, none, AdminWhen(st.At));
        }

        /// <summary>F6: a list's scroll view is as high as its shown rows (no band
        /// before the next list), at most its share of the page, which it scrolls past.</summary>
        private static void SizeAdminList(GameObject scroll, IList<GameObject> rows, int shown, float spacing)
        {
            if (scroll == null) return;
            var heights = new List<float>();
            for (int i = 0; i < shown && i < rows.Count; i++) heights.Add(rows[i] != null ? UIFactory.GetPrefH(rows[i]) : 0f);
            float h = AdminPageRules.ListHeight(AdminPageRules.RowsHeight(heights, spacing), AdminPageHeight());
            UIFactory.SetMinH(scroll, AdminPageRules.ListLeast(h)); UIFactory.SetPrefH(scroll, h);
        }

        /// <summary>The height of the place the pages stand in; before its first
        /// layout, AdminPagePlace (the canvas is 1080 high).</summary>
        private static float AdminPageHeight()
        {
            var rt = adminPagesRoot as RectTransform;
            return rt != null && rt.rect.height > 1f ? rt.rect.height : AdminPagePlace;
        }

        private const float AdminPagePlace = 760f;

        private static DateTime AdminNow() { return DateTime.UtcNow + adminOvSkew; }

        /// <summary>A UTC day of the answer in the viewer's order of date parts.</summary>
        private static string AdminDay(string day)
        {
            DateTime? d = AdminModel.ParseTime(day);
            return d.HasValue ? DateFmt.Short(d.Value) : AdminDisplay(day, 12);
        }

        private static string[] AdminDays(string[] days)
        {
            if (days == null) return null;
            var a = new string[days.Length];
            for (int i = 0; i < a.Length; i++) a[i] = AdminDay(days[i]);
            return a;
        }

        private static void FillAdminOverview()
        {
            if (adminGames == null || adminTileTitles == null) return;
            UIFactory.SetTextRaw(txtAdminOvLine, AdminPageRules.OverviewLine(AdminOvRead(), AdminOvWhen()));
            string none = AdminNoneWord();
            object key = adminOv != null ? (object)adminOv : none;
            if (ReferenceEquals(adminOvDrawn, key)) return;
            adminOvDrawn = key;
            var o = adminOv ?? AdminModel.ParseOverview(null);
            DateTime now = AdminNow();
            for (int i = 0; i < AdminPageRules.Tiles; i++)
            {
                UIFactory.SetTextRaw(adminTileTitles[i], AdminPageRules.TileTitle(i));
                bool number = adminOv != null && AdminPageRules.TileIsNumber(i, o);
                string v = adminOv != null ? AdminPageRules.TileValue(i, o) : none;
                UIFactory.SetTextRaw(adminTileValues[i], number ? UIFactory.FitToWidth(adminTileValues[i], v, AdminPageRules.TileWidth) : "");
                UIFactory.SetTextRaw(adminTileWords[i], number ? "" : v);
                var vgo = AdminCharts.Go(adminTileValues[i]); if (vgo != null) vgo.SetActive(number);
                var wgo = AdminCharts.Go(adminTileWords[i]); if (wgo != null) wgo.SetActive(!number);
                UIFactory.SetTextRaw(adminTileNotes[i], AdminPageRules.TileNote(i, o, now));
            }
            var games = AdminPageRules.GameWords();
            var days = AdminDays(o.Days);
            adminGames.Head(AdminPageRules.BlockTitle(0), AdminPageRules.BlockUnit(0));
            if (days != null && AdminChartRules.Drawable(days.Length, o.Games))
                adminGames.Stacked(key, days, games, AdminChartRules.ModeColours, o.Games, AdminPageRules.Column(days[days.Length - 1], games, o.Games, days.Length - 1),
                    i => AdminPageRules.Column(days[i], games, o.Games, i));
            else adminGames.SayNone(key, none);

            var hours = AdminPageRules.HourWords();
            var hourSeries = new[] { o.HOnline, o.HQueue };
            adminHours.Head(AdminPageRules.BlockTitle(1), AdminPageRules.BlockUnit(1));
            if (o.Hours != null && AdminChartRules.Drawable(o.Hours.Length, hourSeries))
            {
                var hs = AdminHours(o.Hours, true); var hd = AdminHours(o.Hours, false);
                int at = Math.Max(AdminChartRules.LastReading(o.HOnline), AdminChartRules.LastReading(o.HQueue));
                adminHours.Lines(key, hd, hours, AdminChartRules.HourColours, hourSeries, 24, at < 0 ? I18n.Tr("no reading") : AdminPageRules.Column(hs[at], hours, hourSeries, at),
                    i => AdminPageRules.Column(hs[i], hours, hourSeries, i));
            }
            else adminHours.SayNone(key, none);

            var rows = new List<AdminBars.Row>();
            bool anyWait = false;
            for (int i = 0; i < o.Waits.Count; i++)
            {
                var w = o.Waits[i];
                anyWait |= w.Count.State != AdminModel.Have.Absent;
                rows.Add(new AdminBars.Row { Label = AdminPageRules.WaitWord(i), Value = AdminPageRules.WaitValue(w, now), Amount = w.Count.Known ? (int?)w.Count.Int : null, Series = AdminChartRules.Gold });
            }
            adminWaits.Head(AdminPageRules.BlockTitle(2), AdminPageRules.BlockUnit(2), AdminPageRules.WaitLine(o));
            if (!anyWait) adminWaits.SayNone(key, none);
            else if (adminWaits.Set(key, rows)) WireAdminWaits();

            var news = AdminPageRules.NewWords();
            var newSeries = new[] { o.NewPlayers, o.Dcs };
            adminNew.Head(AdminPageRules.BlockTitle(3), AdminPageRules.BlockUnit(3));
            adminNew.Note(AdminPageRules.DisconnectNote());
            if (days != null && AdminChartRules.Drawable(days.Length, newSeries))
                adminNew.Twin(key, days, news, AdminChartRules.NewColours, newSeries, AdminPageRules.Column(days[days.Length - 1], news, newSeries, days.Length - 1),
                    i => AdminPageRules.Column(days[i], news, newSeries, i));
            else adminNew.SayNone(key, none);

            var mods = AdminPageRules.ModWords();
            adminMods.Head(AdminPageRules.BlockTitle(4), AdminPageRules.BlockUnit(4));
            if (days != null && AdminChartRules.Drawable(days.Length, o.Mods))
                adminMods.Stacked(key, days, mods, AdminChartRules.GroupColours, o.Mods, AdminPageRules.Column(days[days.Length - 1], mods, o.Mods, days.Length - 1),
                    i => AdminPageRules.Column(days[i], mods, o.Mods, i));
            else adminMods.SayNone(key, none);

            var monthSeries = new[] { o.BMonth };
            adminMonths.Head(AdminPageRules.BlockTitle(5), AdminPageRules.BlockUnit(5));
            if (o.Months != null && AdminChartRules.Drawable(o.Months.Length, monthSeries))
                adminMonths.Stacked(key, o.Months, new[] { AdminPageRules.BlockTitle(5) }, AdminChartRules.MonthColours, monthSeries, AdminPageRules.One(o.Months[o.Months.Length - 1], o.BMonth, o.Months.Length - 1),
                    i => AdminPageRules.One(o.Months[i], o.BMonth, i));
            else adminMonths.SayNone(key, none);

            FillAdminVersions(adminVersions, o, key);
            FillAdminLast(o);
            PaintAdminPageBar(adminShown);
        }

        private static string[] AdminHours(string[] hours, bool withTime)
        {
            var a = new string[hours.Length];
            for (int i = 0; i < a.Length; i++)
            {
                DateTime? t = AdminModel.ParseTime(hours[i]);
                if (!t.HasValue) { a[i] = AdminDisplay(hours[i], 16); continue; }
                DateTime l = t.Value.ToLocalTime();
                a[i] = withTime ? DateFmt.Short(l) + " " + l.ToString("HH:00", _INV) : DateFmt.Short(l);
            }
            return a;
        }

        private static void FillAdminVersions(AdminBars bars, AdminModel.Overview o, object key)
        {
            if (bars == null) return;
            int sum = AdminPageRules.SumOf(o.VersionPlayers);
            bool there = o.Versions != null && AdminChartRules.Drawable(o.Versions.Length, new[] { o.VersionPlayers });
            bars.Head(AdminPageRules.BlockTitle(6), AdminPageRules.BlockUnit(6), there ? I18n.TrF("{0} players", AdminPageRules.N(sum)) : "");
            if (!there) { bars.SayNone(key, AdminNoneWord()); return; }
            int cur = AdminPageRules.CurrentVersion(o.Versions, ApiClient.LatestModVersion);
            var rows = new List<AdminBars.Row>();
            for (int i = 0; i < o.Versions.Length; i++)
            {
                int? v = o.VersionPlayers[i];
                rows.Add(new AdminBars.Row { Label = AdminPageRules.VersionWord(AdminDisplay(o.Versions[i], 24), i == cur), Value = v.HasValue ? AdminPageRules.N(v.Value) : I18n.Tr("no reading"), Amount = v, Series = AdminChartRules.Blue, Strong = i == cur });
            }
            if (!bars.Set(key, rows)) return;
            for (int i = 0; i < bars.Count; i++) SetButtonInteractable(bars.RowAt(i), false);   // a picture, not a button
        }

        private static void WireAdminWaits()
        {
            for (int i = 0; i < adminWaits.Count; i++)
            {
                int at = i;
                bool opens = AdminPageRules.WaitOpens(i);
                SetButtonInteractable(adminWaits.RowAt(i), opens);
                if (opens) WireButton(adminWaits.RowAt(i), AdminModel.WaitKeys[i], () => OpenAdminWait(at));
            }
        }

        /// <summary>Where a waiting thing is decided.</summary>
        private static void OpenAdminWait(int i)
        {
            switch (i)
            {
                case 0: PlayerReportUI.OpenAdmin(); break;
                case 1: CompetitiveUI.OpenBugReportAdminViewer(); break;
                case 2: case 3: OpenAdminPage((int)AdminMenuRules.Page.Reviews); break;
                case 5: CompetitiveUI.OpenCosmeticReview(); break;
            }
        }

        private static void FillAdminLast(AdminModel.Overview o)
        {
            if (adminLastBox == null) return;
            UIFactory.SetTextRaw(txtAdminLastTitle, AdminPageRules.BlockTitle(7));
            UIFactory.SetTextRaw(txtAdminLastUnit, AdminPageRules.BlockUnit(7));
            int n = o.LastRows == null ? 0 : Math.Min(10, o.LastRows.Count);
            var noneGO = AdminCharts.Go(txtAdminLastNone);
            if (noneGO != null) noneGO.SetActive(n == 0);
            UIFactory.SetTextRaw(txtAdminLastNone, o.LastRows == null ? AdminNoneWord() : I18n.Tr("no moderator action is recorded"));
            for (int i = n; i < adminLastRows.Count; i++) adminLastRows[i].SetActive(false);
            for (int i = 0; i < n; i++)
            {
                if (i >= adminLastRows.Count)
                {
                    var row = UIFactory.CreateButton("AOL" + i, adminLastBox, "", AdminPageRules.TextPt, AdminCharts.TEXT, new Color(1f, 1f, 1f, 0.03f), null, sizeDelta: new Vector2(100, 16));
                    var txt = UIFactory.GetButtonText(row);
                    UIFactory.SetAlign(txt, UIFactory.AlignMidLeft);
                    UIFactory.FitOneLine(txt);
                    AdminCharts.Fill(AdminCharts.Go(txt), 6f, 0f, 6f, 0f);
                    adminLastRows.Add(row); adminLastTexts.Add(txt);
                }
                var r = o.LastRows[i];
                adminLastRows[i].SetActive(true);
                string line = AdminWhen(r.At) + "   " + AdminDisplay(r.Actor, 24) + "   " + AdminDisplay(r.Action, 40)
                            + (r.Who.Length > 0 ? "   " + AdminDisplay(r.Who, 32) : "") + (r.Why.Length > 0 ? "   " + AdminDisplay(r.Why, 160) : "");
                UIFactory.SetTextRaw(adminLastTexts[i], UIFactory.FitToWidth(adminLastTexts[i], line, AdminPageRules.BlockWidth - 20));
                long ticks = r.At.HasValue ? r.At.Value.Ticks : 0L;
                string action = r.Action;
                WireButton(adminLastRows[i], ticks.ToString(_INV) + action, () => OpenAdminLogAt(ticks, action));
            }
        }

        private static void TickAdminOverview(bool pointer)
        {
            Vector3 m = Input.mousePosition;
            if (adminGames != null)
            {
                adminGames.Tick(m, pointer); adminHours.Tick(m, pointer); adminNew.Tick(m, pointer);
                adminMods.Tick(m, pointer); adminMonths.Tick(m, pointer);
            }
            if (AdminPageRules.OverviewDue(adminOvAsked, Time.unscaledTime, adminOvMark.Busy(FlightHost.Now))) AskAdminOverview();
        }

        // ---- Players ---------------------------------------------------------------

        private static void BuildAdminPlayers(Transform body)
        {
            var find = NewAdminRow("AFindRow", body, 30f);
            UIFactory.CreateButton("AFind", find.transform, "Find Player...", 13f, C_WHITE, AdminToneColour(AdminMenuRules.Tone.Launcher), () =>
                OpenAdminPlayerSearch(), sizeDelta: AdminLauncherSize("Find Player..."));
            var slots = AdminButtonRows(body, AdminMenuRules.Page.Players, true);
            AdminLauncher(slots, "AGrant", () =>
                CompetitiveUI.OpenAdminPrompt("grant"));
            AdminLauncher(slots, "ABan", () =>
                StartAdminBanFlow());
        }

        /// <summary>The player search of the Players page: the pick shows that
        /// player's name and Steam ID in an info popup.</summary>
        private static void OpenAdminPlayerSearch()
        {
            CompetitiveUI.OpenPlayerSearch(I18n.Tr("Find a player"), (sid, pname) => ShowAdminPlayer(sid, pname));
        }

        private static void ShowAdminPlayer(string sid, string pname)
        {
            if (string.IsNullOrEmpty(sid)) return;
            ShowInfoPopupRaw(AdminDisplay(pname, 60), I18n.TrF("Steam ID: {0}", sid));
        }

        // ---- Chat ----------------------------------------------------------------------

        private static object txtAdminLock, txtAdminMutes;
        private static Transform adminMutesBox;
        private static GameObject adminMutesScroll;
        private static readonly List<AdminMuteRow> adminMuteRows = new List<AdminMuteRow>();
        private static string adminLockWhen = "", adminLockWho = "";
        private static bool adminLockRead, adminLockFailed;
        private static readonly InFlightMark adminLockMark = new InFlightMark(InFlightMark.AdminReadSeconds);   // F4
        private static long adminLockCode;

        private sealed class AdminMuteRow
        {
            internal GameObject Row, Unmute, Track, Fill;
            internal object Name, Channel, Left, By, Reason;
        }

        private static void ClearAdminChat()
        {
            txtAdminLock = txtAdminMutes = null; adminMutesBox = null; adminMutesScroll = null; adminMuteRows.Clear();
        }

        private static void BuildAdminChat(Transform body, bool full)
        {
            if (!full)
            {
                // A chat moderator who is no admin: the four buttons of their
                // granted channels and nothing else (the server's scope decides
                // which channels; its refusal is shown word for word).
                UIFactory.CreateText("AT", body, "<b>Chat Moderation</b>  <color=#888>(your granted channels only)</color>", 18f, new Color(1f, 0.7f, 0.3f), UIFactory.AlignMidLeft, sizeDelta: new Vector2(600, 28));
                BuildAdminChatButtons(body, false);
                return;
            }
            var lockRow = NewAdminRow("ALockRow", body, 26f);
            txtAdminLock = AdminCaption("ALockT", lockRow.transform, 14f);
            var head = NewAdminRow("AMuteHead", body, 24f);
            txtAdminMutes = AdminCaption("AMuteT", head.transform, 16f);
            AdminKey(head.transform, AdminChartRules.Grey, I18n.Tr("Time served"));
            AdminKey(head.transform, AdminChartRules.Gold, I18n.Tr("Time left"));
            var sv = UIFactory.CreateScrollView("AMuteSV", body, spacing: ADMIN_LIST_SPACING);
            // F6: as high as its rows (FillAdminChat), the buttons follow it.
            UIFactory.AddLE(sv.scrollGO, minH: 0, prefH: 0, flexH: 0);
            adminMutesScroll = sv.scrollGO;
            adminMutesBox = sv.content.transform;
            BuildAdminChatButtons(body, true);
            FillAdminChat();
        }

        /// <summary>An image of a height of its own in the middle of a row that
        /// stretches its children.</summary>
        private static GameObject AdminBarIn(Transform row, string name, float w, float h)
        {
            var place = new GameObject(name); place.transform.SetParent(row, false); place.AddComponent<RectTransform>();
            UIFactory.AddLE(place, prefW: w, minW: w, flexW: 0);
            var bar = AdminCharts.Image(place.transform, name + "i");
            var rt = bar.GetComponent<RectTransform>();
            rt.anchorMin = new Vector2(0f, 0.5f); rt.anchorMax = new Vector2(1f, 0.5f);
            rt.pivot = new Vector2(0.5f, 0.5f); rt.anchoredPosition = Vector2.zero; rt.sizeDelta = new Vector2(0f, h);
            return bar;
        }

        /// <summary>One key of a legend in a row: its colour and its word.</summary>
        private static void AdminKey(Transform row, int series, string words)
        {
            UIFactory.SetImageColor(AdminBarIn(row, "AKB" + series, 11f, 11f), AdminCharts.Of(series));
            var t = UIFactory.CreateText("AKT" + series, row, "", AdminPageRules.TextPt, C_LABEL, UIFactory.AlignMidLeft, sizeDelta: new Vector2((float)AdminMenuRules.TextWidth(words, AdminPageRules.TextPt) + 8f, 18));
            UIFactory.FitOneLine(t);
            UIFactory.SetTextRaw(t, words);
        }

        private static void BuildAdminChatButtons(Transform body, bool full)
        {
            var slots = AdminButtonRows(body, AdminMenuRules.Page.Chat, full);
            AdminLauncher(slots, "AMuteNew", () =>
                StartChatMuteFlow());
            // Mute-by-message (design v3 S6): works on BRIDGED chatters too
            // (Twitch/YouTube/Discord), which the player-search flow above
            // structurally cannot reach - they have no players row. The server
            // scopes language moderators to their own rows and refuses the rest.
            AdminLauncher(slots, "AMuteMsg", () =>
                OpenChatMuteFromMessagePicker());
            // An admin has the mute list in the page, with Unmute on every row.
            if (!full) AdminLauncher(slots, "AMutes", () =>
                OpenChatMutePicker());
            AdminLauncher(slots, "AChatDel", () =>
                OpenChatDeletePicker());
            // Whole-channel lockdown (design v3 S7): admin HMAC only.
            if (full) AdminLauncher(slots, "ALockdown", () =>
                StartChatLockdownFlow());
        }

        /// <summary>The newest lockdown record of the moderator log: when the
        /// lockdown was last changed.</summary>
        private static void AskAdminLockdown()
        {
            var sid = MatchTracker.LocalSteamId;
            if (adminLockMark.Busy(FlightHost.Now) || string.IsNullOrEmpty(sid)) return;
            int gen = adminLockMark.Begin(FlightHost.OfPlugin(), FlightHost.Now);
            ApiClient.FetchModlog(sid, AdminPageRules.LogQuery("", "chat_lockdown", "", "", null, "", 1, UnityEngine.Networking.UnityWebRequest.EscapeURL), (ok, code, body) =>
            {
                if (!adminLockMark.End(gen)) return;   // F4: an older read's answer changes nothing
                adminLockCode = code;
                var m = ok ? AdminModel.ParseModlog(body) : null;
                adminLockFailed = m == null || !m.Read;
                // F1: a failed read keeps the record of the read before; Lockdown says the last read failed.
                if (!adminLockFailed)
                {
                    adminLockRead = true;
                    bool any = m.Rows.Count > 0 && m.Rows[0].At.HasValue;
                    adminLockWhen = any ? AdminWhen(m.Rows[0].At) : "";
                    adminLockWho = any ? AdminDisplay(AdminPageRules.Who(m.Rows[0]), 32) : "";
                }
                dirty = true;
            });
        }

        private static void FillAdminChat()
        {
            if (adminMutesBox == null) return;
            double lockNow = FlightHost.Now;   // F4: a read given up says it failed, never "reading"
            var lockRead = AdminPageRules.ReadOf(adminLockRead, adminLockMark.Busy(lockNow), adminLockFailed || adminLockMark.GaveUp(lockNow), adminLockCode);
            UIFactory.SetTextRaw(txtAdminLock, AdminPageRules.Lockdown(ChatClient.ChatLocked, lockRead, adminLockWhen, adminLockWho));
            UIFactory.SetColor(txtAdminLock, ChatClient.ChatLocked ? C_RED : C_SUB);
            var keys = AdminMuteKeys();
            UIFactory.SetTextRaw(txtAdminMutes, AdminListHead(I18n.Tr("Muted"), ApiClient.MutesList, keys.Count, I18n.Tr("nobody")));
            for (int i = keys.Count; i < adminMuteRows.Count; i++) adminMuteRows[i].Row.SetActive(false);
            var rows = new List<GameObject>();
            for (int i = 0; i < keys.Count; i++)
            {
                if (i >= adminMuteRows.Count) adminMuteRows.Add(NewAdminMuteRow(i));
                FillAdminMuteRow(adminMuteRows[i], keys[i]);
                rows.Add(adminMuteRows[i].Row.activeSelf ? adminMuteRows[i].Row : null);
            }
            SizeAdminList(adminMutesScroll, rows, rows.Count, ADMIN_LIST_SPACING);
        }

        /// <summary>The keys of the mute list's rows, the picker's own rule: a row
        /// without an id has no identity and is not offered.</summary>
        private static List<string> AdminMuteKeys()
        {
            var keys = new List<string>();
            var src = ApiClient.CachedChatMutes;
            if (src != null) foreach (var m in src) if (m != null && m.id > 0 && !string.IsNullOrEmpty(m.steam_id)) keys.Add("s:" + m.id.ToString(_INV));
            var bsrc = ApiClient.CachedBridgeMutes;
            if (bsrc != null) foreach (var b in bsrc) if (b != null && b.mute_id > 0) keys.Add("b:" + b.mute_id.ToString(_INV));
            return keys;
        }

        private static AdminMuteRow NewAdminMuteRow(int i)
        {
            var r = new AdminMuteRow();
            r.Row = UIFactory.CreatePanel("AMR" + i, adminMutesBox, C_PANEL);
            UIFactory.AddHLG(r.Row, spacing: 8, padL: 8, padR: 8, padT: 3, padB: 3);
            UIFactory.AddLE(r.Row, prefH: 30, minH: 30, flexH: 0);
            r.Name = UIFactory.CreateText("AMN" + i, r.Row.transform, "", 13f, C_WHITE, UIFactory.AlignMidLeft, sizeDelta: new Vector2(280, 24));
            r.Channel = UIFactory.CreateText("AMC" + i, r.Row.transform, "", 12f, C_LABEL, UIFactory.AlignMidLeft, sizeDelta: new Vector2(120, 24));
            r.Track = AdminBarIn(r.Row.transform, "AMT" + i, 130f, 12f);
            r.Fill = AdminCharts.Image(r.Track.transform, "AMF" + i);
            UIFactory.SetImageColor(r.Fill, AdminCharts.Of(AdminChartRules.Gold));
            r.Left = UIFactory.CreateText("AML" + i, r.Row.transform, "", 12f, C_WHITE, UIFactory.AlignMidLeft, sizeDelta: new Vector2(190, 24));
            r.By = UIFactory.CreateText("AMB" + i, r.Row.transform, "", 12f, C_LABEL, UIFactory.AlignMidLeft, sizeDelta: new Vector2(210, 24));
            r.Reason = UIFactory.CreateText("AMW" + i, r.Row.transform, "", 12f, C_SUB, UIFactory.AlignMidLeft, sizeDelta: new Vector2(ADMIN_MUTE_REASON_W, 24));
            UIFactory.SetWordWrap(r.Reason, true);
            var rgo = AdminCharts.Go(r.Reason); if (rgo != null) UIFactory.SetFlexW(rgo, 1f);
            foreach (var t in new[] { r.Name, r.Channel, r.Left, r.By }) UIFactory.FitOneLine(t);
            int w = AdminMenuRules.VerdictWidth(I18n.Tr("Unmute"));
            r.Unmute = UIFactory.CreateButton("AMU" + i, r.Row.transform, "Unmute", 12f, C_WHITE, AdminVerdictColour("Unmute", true), null, sizeDelta: new Vector2(w, 24));
            return r;
        }

        private const float ADMIN_MUTE_REASON_W = 560f;

        private static void FillAdminMuteRow(AdminMuteRow r, string key)
        {
            string name, channel, by, reason, from, until; bool permanent;
            var b = FindBridgeMute(key);
            if (b != null)
            {
                name = "[" + AdminDisplay(b.platform, 8).ToUpperInvariant() + "] " + AdminDisplay(string.IsNullOrEmpty(b.display_name) ? (string.IsNullOrEmpty(b.platform_login) ? b.platform_user_id : b.platform_login) : b.display_name, 32);
                channel = b.channel; by = b.muted_by; reason = b.reason; from = b.created_at; until = b.expires_at; permanent = b.permanent;
            }
            else
            {
                var e = FindChatMute(key);
                if (e == null) { r.Row.SetActive(false); return; }
                name = AdminDisplay(string.IsNullOrEmpty(e.display_name) ? e.steam_id : e.display_name, 32);
                channel = e.channel; by = string.IsNullOrEmpty(e.muted_by_name) ? e.muted_by_steam_id : e.muted_by_name; reason = e.reason; from = e.created_at; until = e.expires_at; permanent = e.permanent;
            }
            r.Row.SetActive(true);
            UIFactory.SetTextRaw(r.Name, UIFactory.FitToWidth(r.Name, name, 278f));
            UIFactory.SetTextRaw(r.Channel, UIFactory.FitToWidth(r.Channel, ChatChannelLabel(channel), 118f));
            DateTime? end = permanent ? null : AdminModel.ParseTime(until);
            DateTime now = AdminNow();
            float? passed = AdminPageRules.Passed(AdminModel.ParseTime(from), end, now);
            var rt = r.Fill.GetComponent<RectTransform>();
            // The time served from the left in grey, the time left in gold; a bar
            // whose ends are not known stays empty.
            UIFactory.SetImageColor(r.Track, passed.HasValue ? AdminCharts.Of(AdminChartRules.Grey) : AdminCharts.TRACK);
            rt.anchorMin = new Vector2(passed.HasValue ? passed.Value : permanent ? 0f : 1f, 0f); rt.anchorMax = Vector2.one;
            rt.offsetMin = Vector2.zero; rt.offsetMax = Vector2.zero;
            UIFactory.SetTextRaw(r.Left, permanent ? I18n.Tr("no end") : end.HasValue ? AdminPageRules.Left(end.Value, now) : I18n.Tr("no end recorded"));
            UIFactory.SetTextRaw(r.By, UIFactory.FitToWidth(r.By, string.IsNullOrEmpty(by) ? "" : I18n.TrF("Muted by {0}", AdminDisplay(by, 32)), 208f));
            string why = string.IsNullOrEmpty(reason) ? I18n.Tr("no reason recorded") : AdminDisplay(reason, 300);
            UIFactory.SetTextRaw(r.Reason, why);
            float h = Mathf.Max(24f, UIFactory.MeasureTextHeight(r.Reason, why, ADMIN_MUTE_REASON_W));
            var rgo = AdminCharts.Go(r.Reason);
            UIFactory.SetMinH(rgo, h); UIFactory.SetPrefH(rgo, h);
            UIFactory.SetMinH(r.Row, h + 6f); UIFactory.SetPrefH(r.Row, h + 6f);
            PoolBinding.Bind(r.Row, key);
            WireButton(r.Unmute, key, () => ConfirmChatUnmute(key));
        }

        // ---- Reviews ---------------------------------------------------------------------

        private static object txtAdminWait;
        private static readonly GameObject[] adminReviewLists = new GameObject[3];
        private static GameObject adminReviewFiller;

        private static void ClearAdminReviews()
        {
            txtAdminWait = null; adminReviewFiller = null;
            for (int i = 0; i < 3; i++) adminReviewLists[i] = null;
        }

        private static void BuildAdminReviews(Transform body)
        {
            var waitRow = NewAdminRow("AWaitRow", body, 22f);
            txtAdminWait = AdminCaption("AWaitT", waitRow.transform, 14f);
            var slots = AdminButtonRows(body, AdminMenuRules.Page.Reviews, true);
            AdminLauncher(slots, "ABugRpt", () =>
                CompetitiveUI.OpenBugReportAdminViewer());
            // Ask 14: the player reports' viewer. The badge on its corner is the
            // count of open reports (SetPlayerReportBadge; hidden at 0).
            BuildPlayerReportBadge(AdminLauncher(slots, "APlrRpt", () =>
                PlayerReportUI.OpenAdmin()));
            // Round 3 item 2: review queue for artist-submitted cosmetics.
            AdminLauncher(slots, "ACosR", () =>
                CompetitiveUI.OpenCosmeticReview());
            AdminLauncher(slots, "ACosQ", () =>
                CompetitiveUI.OpenCosmeticReleaseQueue());
            // Recent Ranked Series - the main series-management section (Award/Void/Reverse);
            // Reverse Series by id sits on its header row.
            var seriesHdrRow = NewAdminRow("ASHRow", body, 26f);
            txtAdminSeriesHdr = AdminCaption("ASH", seriesHdrRow.transform, 16f);
            var revBtn = UIFactory.CreateButton("ARev", seriesHdrRow.transform, "Reverse Series...", 13f, C_WHITE, AdminToneColour(AdminMenuRules.Tone.Negative), () =>
                StartAdminReverseFlow(), sizeDelta: AdminLauncherSize("Reverse Series..."));
            UIFactory.AddLE(revBtn, prefW: AdminLauncherSize("Reverse Series...").x, prefH: 26, flexW: 0, flexH: 0);
            adminSeriesContainer = AdminReviewList(0, "ASSV", body);

            // Rejected reports are independently scrollable and client-capped
            // (#199/#245). Each child has prefH (#63).
            var quarantineHdrRow = NewAdminRow("AQHRow", body, 24f);
            txtAdminQuarantineHdr = AdminCaption("AQH", quarantineHdrRow.transform, 16f);
            adminQuarantineContainer = AdminReviewList(1, "AQSV", body);

            var flagHdrRow = NewAdminRow("AFHRow", body, 24f);
            txtAdminFlagsHdr = AdminCaption("AFH", flagHdrRow.transform, 16f);
            adminFlagsContainer = AdminReviewList(2, "AFSV", body);

            adminReviewFiller = new GameObject("AFill"); adminReviewFiller.transform.SetParent(body, false); adminReviewFiller.AddComponent<RectTransform>();
            UIFactory.AddLE(adminReviewFiller, flexH: 1);
            FillAdminReviews();
        }

        private static GameObject AdminReviewList(int i, string name, Transform body)
        {
            var sv = UIFactory.CreateScrollView(name, body, spacing: ADMIN_LIST_SPACING);
            // F6: sized to its rows by SplitAdminReviews; the filler below the last list takes the rest.
            UIFactory.AddLE(sv.scrollGO, minH: 0, prefH: 0, flexH: 0);
            adminReviewLists[i] = sv.scrollGO;
            return sv.content;
        }

        private const float ADMIN_LIST_SPACING = 3f;

        /// <summary>F6: the lists follow each other. Each is as high as its rows
        /// and at most half the page (it scrolls past that); an empty list gives
        /// its place away and its head says so in words; the filler under the
        /// last list takes what is left of the page.</summary>
        private static void SplitAdminReviews(int series, int rejected, int flags)
        {
            var n = new[] { series, rejected, flags };
            var pools = new[] { adminSeriesRowPool, adminQuarantineRowPool, adminFlagRowPool };
            for (int i = 0; i < 3; i++)
            {
                if (adminReviewLists[i] == null) continue;
                adminReviewLists[i].SetActive(n[i] > 0);
                SizeAdminList(adminReviewLists[i], pools[i], n[i], ADMIN_LIST_SPACING);
            }
        }

        private static void FillAdminReviews()
        {
            if (adminSeriesContainer == null) return;
            // Ask 14: the open player reports' count for the launcher's badge. One
            // admin read per opening of the menu and never two inside a minute
            // (PlayerReportRules.MayAskCount, through PlayerReportUI).
            PlayerReportUI.RefreshOpenCount();
            UIFactory.SetTextRaw(txtAdminWait, AdminPageRules.ForReview(adminOv, AdminNoneWord(), AdminOvRead(), AdminOvWhen()));

            // F6: each list's head says its state in the list's own words: what waits for review
            // says "nothing waits" when empty, the recent series "none".
            var flags = ApiClient.CachedFlaggedMatches ?? new List<ApiClient.FlaggedMatchEntry>();
            UIFactory.SetText(txtAdminFlagsHdr, AdminListHead(I18n.Tr("Flagged Matches"), ApiClient.FlaggedList, flags.Count, AdminPageRules.NothingWaits()));
            for (int i = flags.Count; i < adminFlagRowPool.Count; i++) adminFlagRowPool[i].SetActive(false);
            for (int i = 0; i < flags.Count; i++)
            {
                if (i >= adminFlagRowPool.Count) adminFlagRowPool.Add(BuildAdminFlagRow(adminFlagsContainer.transform, i));
                FillAdminFlagRow(adminFlagRowPool[i], flags[i]);
            }

            // Recent series rows (Award/Void/Reverse)
            var series = ApiClient.CachedAdminSeries ?? new List<ApiClient.AdminSeriesEntry>();
            int needResolve = 0;
            foreach (var s in series) if (s.incomplete && s.ladder == "2v2") needResolve++;
            var seriesSays = AdminPageRules.Says(ApiClient.SeriesList, series.Count);
            UIFactory.SetText(txtAdminSeriesHdr, needResolve > 0 && seriesSays == AdminPageRules.ListSays.Count
                ? I18n.TrF("Recent Ranked Series ({0}, of them 2v2 to resolve: {1})", AdminPageRules.N(series.Count), AdminPageRules.N(needResolve))
                : AdminPageRules.ListHead(I18n.Tr("Recent Ranked Series"), seriesSays, series.Count, I18n.Tr("none"), AdminWhen(ApiClient.SeriesList.At)));
            for (int i = series.Count; i < adminSeriesRowPool.Count; i++) adminSeriesRowPool[i].SetActive(false);
            for (int i = 0; i < series.Count; i++)
            {
                if (i >= adminSeriesRowPool.Count) adminSeriesRowPool.Add(BuildAdminSeriesRow(adminSeriesContainer.transform, i));
                FillAdminSeriesRow(adminSeriesRowPool[i], series[i]);
            }

            // Quarantined match reports. The server's can_accept decision is
            // authoritative; the client only renders it and disables the button.
            var rejected = ApiClient.CachedQuarantineReports ?? new List<ApiClient.QuarantineReportEntry>();
            int shown = Math.Min(ADMIN_QUARANTINE_ROW_CAP, rejected.Count);
            var rejectedSays = AdminPageRules.Says(ApiClient.RejectedList, rejected.Count);
            UIFactory.SetText(txtAdminQuarantineHdr, rejected.Count > shown && rejectedSays == AdminPageRules.ListSays.Count
                ? I18n.TrF("Rejected Reports ({0}, showing {1})", AdminPageRules.N(rejected.Count), AdminPageRules.N(shown))
                : AdminPageRules.ListHead(I18n.Tr("Rejected Reports"), rejectedSays, rejected.Count, AdminPageRules.NothingWaits(), AdminWhen(ApiClient.RejectedList.At)));
            for (int i = shown; i < adminQuarantineRowPool.Count; i++) adminQuarantineRowPool[i].SetActive(false);
            for (int i = 0; i < shown; i++)
            {
                if (i >= adminQuarantineRowPool.Count)
                    adminQuarantineRowPool.Add(BuildAdminQuarantineRow(adminQuarantineContainer.transform, i));
                FillAdminQuarantineRow(adminQuarantineRowPool[i], rejected[i]);
            }
            SplitAdminReviews(series.Count, shown, flags.Count);
        }

        // ---- Log -----------------------------------------------------------------------------

        private static AdminModel.Modlog adminLog;
        private static string adminLogPlayer = "", adminLogPlayerName = "", adminLogKind = "", adminLogKindLabel = "", adminLogActor = "", adminLogActorName = "";
        private static string adminLogSearch = "", adminLogAsked = "";
        private static float adminLogTypedAt = -1f;
        private static int adminLogSpan = 3;
        private static bool adminLogFailed;
        private static readonly InFlightMark adminLogMark = new InFlightMark(InFlightMark.AdminReadSeconds);   // F4
        private static bool AdminLogBusy { get { return adminLogMark.Busy(FlightHost.Now); } }
        private static bool AdminLogGaveUp { get { return adminLogMark.GaveUp(FlightHost.Now); } }
        private static long adminLogCode;
        private static DateTime adminLogAt;
        private static string adminLogHeld = "";   // the question the answer held answered
        /// <summary>The keys of the pages before this one; the first page has none.</summary>
        private static readonly List<string> adminLogKeys = new List<string>();
        private static string adminLogAfter = "";
        private static DateTime? adminLogSeekAt;
        private static string adminLogSeekAction = "";
        private static bool adminLogSeek;

        private static object txtAdminLogHead, txtAdminLogNote, txtAdminLogWhole, adminLogField;
        private static GameObject adminLogBtnPlayer, adminLogBtnKind, adminLogBtnActor, adminLogBtnNewer, adminLogBtnOlder, adminLogBtnClear;
        private static readonly GameObject[] adminLogBtnSpan = new GameObject[4];
        private static RectTransform adminLogContent, adminLogView;
        private static readonly List<AdminLogRow> adminLogRows = new List<AdminLogRow>();
        private static AdminBars adminLogKinds;
        private static object adminLogDrawn;
        private static float adminLogWholeH = 54f;   // the hover line's height (it grows to its words)
        private static int adminLogHover = -2;
        private const float ADMIN_LOG_ROW_H = 22f;

        private sealed class AdminLogRow { internal GameObject Row; internal object When, Who, What, Whom, Why; }

        private static void ClearAdminLog()
        {
            txtAdminLogHead = txtAdminLogNote = txtAdminLogWhole = adminLogField = null;
            adminLogBtnPlayer = adminLogBtnKind = adminLogBtnActor = adminLogBtnNewer = adminLogBtnOlder = adminLogBtnClear = null;
            for (int i = 0; i < adminLogBtnSpan.Length; i++) adminLogBtnSpan[i] = null;
            adminLogContent = adminLogView = null; adminLogRows.Clear(); adminLogKinds = null; adminLogDrawn = null; adminLogHover = -2; adminLogWholeH = 54f;
        }

        private static void BuildAdminLog(Transform body)
        {
            var filters = NewAdminRow("ALogF", body, 28f, 6);
            var tone = AdminToneColour(AdminMenuRules.Tone.Launcher);
            adminLogBtnPlayer = UIFactory.CreateButton("ALogP", filters.transform, "Player: anyone", 13f, C_WHITE, tone, () => PickAdminLogPlayer(), sizeDelta: new Vector2(230, 26));
            adminLogBtnKind = UIFactory.CreateButton("ALogK", filters.transform, "Kind: all", 13f, C_WHITE, tone, () => PickAdminLogKind(), sizeDelta: new Vector2(270, 26));
            adminLogBtnActor = UIFactory.CreateButton("ALogA", filters.transform, "By: anyone", 13f, C_WHITE, tone, () => PickAdminLogActor(), sizeDelta: new Vector2(230, 26));
            for (int i = 0; i < AdminPageRules.SpanHours.Length; i++)
            {
                int si = i;
                adminLogBtnSpan[i] = UIFactory.CreateButton("ALogS" + i, filters.transform, AdminPageRules.SpanWord(i), 13f, C_WHITE, tone, () => SetAdminLogSpan(si),
                    sizeDelta: new Vector2(AdminMenuRules.LauncherWidth(AdminPageRules.SpanWord(i)), 26));
            }
            adminLogField = UIFactory.CreateText("ALogQ", filters.transform, "", 13f, C_LABEL, UIFactory.AlignMidLeft, sizeDelta: new Vector2(240, 24));
            { var go = AdminCharts.Go(adminLogField); if (go != null) UIFactory.SetFlexW(go, 1f); }
            adminLogBtnClear = UIFactory.CreateButton("ALogX", filters.transform, "Clear filters", 13f, C_WHITE, tone, () => ClearAdminLogFilters(), sizeDelta: AdminLauncherSize("Clear filters"));
            foreach (var b in new[] { adminLogBtnPlayer, adminLogBtnKind, adminLogBtnActor }) UIFactory.FitOneLine(UIFactory.GetButtonText(b));

            var split = new GameObject("ALogSplit"); split.transform.SetParent(body, false); split.AddComponent<RectTransform>();
            UIFactory.AddHLG(split, spacing: 8); UIFactory.AddLE(split, flexH: 1);
            var left = NewAdminBlock("ALogL", split.transform, 4); UIFactory.AddLE(left, flexW: 1, flexH: 1);
            var head = NewAdminRow("ALogHead", left.transform, 26f);
            txtAdminLogHead = AdminCaption("ALogT", head.transform, 15f);
            adminLogBtnNewer = UIFactory.CreateButton("ALogNew", head.transform, "Newer", 13f, C_WHITE, tone, () => PageAdminLog(false), sizeDelta: AdminLauncherSize("Newer"));
            adminLogBtnOlder = UIFactory.CreateButton("ALogOld", head.transform, "Older", 13f, C_WHITE, tone, () => PageAdminLog(true), sizeDelta: AdminLauncherSize("Older"));
            var names = NewAdminRow("ALogN", left.transform, 18f, 6);
            AdminLogHead(names.transform, I18n.Tr("Time"), AdminPageRules.LogTimeWidth); AdminLogHead(names.transform, I18n.Tr("Who"), AdminPageRules.LogWhoWidth);
            AdminLogHead(names.transform, I18n.Tr("What"), AdminPageRules.LogWhatWidth); AdminLogHead(names.transform, I18n.Tr("Whom"), AdminPageRules.LogWhomWidth);
            AdminLogHead(names.transform, I18n.Tr("Why"), 200);
            txtAdminLogNote = AdminLine("ALogNote", left.transform, 13f, C_LABEL);
            var sv = UIFactory.CreateScrollView("ALogSV", left.transform, spacing: 2);
            UIFactory.AddLE(sv.scrollGO, minH: 100, flexH: 1);
            adminLogContent = sv.contentRT != null ? sv.contentRT : sv.content.GetComponent<RectTransform>();
            adminLogView = sv.scrollGO.GetComponent<RectTransform>();
            txtAdminLogWhole = UIFactory.CreateText("ALogW", left.transform, "", 13f, C_SUB, UIFactory.AlignTopLeft, sizeDelta: new Vector2(600, 54));
            UIFactory.SetWordWrap(txtAdminLogWhole, true);

            adminLogKinds = new AdminBars("ALogKinds", split.transform, AdminPageRules.KindLabelWidth, AdminPageRules.KindValueWidth, 20f, 100f, 1f, true);
            UIFactory.SetMinW(adminLogKinds.Root, 430f); UIFactory.SetPrefW(adminLogKinds.Root, 430f); UIFactory.SetFlexW(adminLogKinds.Root, 0f);
            FillAdminLog();
        }

        private static void AdminLogHead(Transform row, string word, int width)
        {
            var t = UIFactory.CreateText("ALogH", row, "", 12f, C_DIM, UIFactory.AlignMidLeft, sizeDelta: new Vector2(width, 16));
            UIFactory.FitOneLine(t);
            UIFactory.SetTextRaw(t, word);
        }

        // The log's search box: the IMGUI field over the row's empty cell
        // (CompetitiveUI.DrawAdminSearch), asked 0.6 s after the last key.
        internal static string AdminSearch
        {
            get { return adminLogSearch; }
            set
            {
                string v = value ?? "";
                if (v.Length > AdminPageRules.LogSearchMax) v = v.Substring(0, AdminPageRules.LogSearchMax);
                if (adminLogSearch == v) return;
                adminLogSearch = v;
                adminLogTypedAt = Time.unscaledTime;
            }
        }

        internal static bool AdminSearchShown => currentTab == 6 && ApiClient.IsAdmin && adminShown == (int)AdminMenuRules.Page.Log;

        internal static Rect GetAdminSearchScreenRect()
        {
            try
            {
                var go = AdminCharts.Go(adminLogField);
                var rt = go != null ? go.GetComponent<RectTransform>() : null;
                if (rt == null || !go.activeInHierarchy) return new Rect(0, 0, 0, 0);
                var c = new Vector3[4]; rt.GetWorldCorners(c);
                float w = c[2].x - c[0].x, h = c[1].y - c[0].y;
                return w < 1f || h < 1f ? new Rect(0, 0, 0, 0) : new Rect(c[0].x, Screen.height - c[1].y, w, h);
            }
            catch { return new Rect(0, 0, 0, 0); }
        }

        private static void ReloadAdminLog() { adminLogKeys.Clear(); adminLogAfter = ""; AskAdminLog(); }

        private static void AskAdminLog()
        {
            var sid = MatchTracker.LocalSteamId;
            if (string.IsNullOrEmpty(sid) || !ApiClient.IsAdmin) return;
            // F4: the mark's generation numbers the question; a new question replaces the old one's
            int gen = adminLogMark.Begin(FlightHost.OfPlugin(), FlightHost.Now);
            adminLogAsked = adminLogSearch;
            adminLogTypedAt = -1f;
            int hours = AdminPageRules.SpanHours[adminLogSpan];
            DateTime? since = hours > 0 ? (DateTime?)AdminNow().AddHours(-hours) : null;
            string q = AdminPageRules.LogQuery(adminLogPlayer, adminLogKind, adminLogActor, adminLogSearch, since, adminLogAfter, AdminPageRules.LogPage, UnityEngine.Networking.UnityWebRequest.EscapeURL);
            // The question without its moving start time: a Refresh asks the same one again.
            string question = string.Join("\u0001", new[] { adminLogPlayer, adminLogKind, adminLogActor, adminLogSearch, adminLogSpan.ToString(_INV), adminLogAfter });
            ApiClient.FetchModlog(sid, q, (ok, code, body) =>
            {
                if (!adminLogMark.End(gen)) return;   // an answer to a question that was replaced changes nothing
                adminLogCode = code;
                var m = ok ? AdminModel.ParseModlog(body) : null;
                adminLogFailed = m == null || !m.Read;
                if (!adminLogFailed) { adminLog = m; adminLogAt = DateTime.UtcNow; adminLogHeld = question; }
                // F1: after a failed read the answer held stands, with its time, for the same
                // question alone; the records of another filter or page are not shown under this one.
                else if (!string.Equals(adminLogHeld, question, StringComparison.Ordinal)) adminLog = null;
                adminLogDrawn = null;
                dirty = true;
            });
            dirty = true;
        }

        private static void PickAdminLogPlayer()
        {
            if (adminLogPlayer.Length > 0) { SetAdminLogPlayer("", ""); return; }
            CompetitiveUI.OpenPlayerSearch(I18n.Tr("Log of which player?"), (sid, pname) => SetAdminLogPlayer(sid, pname));
        }

        private static void SetAdminLogPlayer(string sid, string pname)
        {
            adminLogPlayer = sid ?? ""; adminLogPlayerName = pname ?? "";
            ReloadAdminLog();
        }

        private const string ADMIN_LOG_ALL = "\u0001all";

        private static void PickAdminLogKind()
        {
            var labels = new Dictionary<string, string>(StringComparer.Ordinal) { { ADMIN_LOG_ALL, I18n.Tr("All kinds") } };
            var keys = new List<string> { ADMIN_LOG_ALL };
            if (adminLog != null && adminLog.Counts != null)
                foreach (var c in adminLog.Counts)
                {
                    if (labels.ContainsKey(c.Action)) continue;
                    keys.Add(c.Action);
                    labels[c.Action] = AdminDisplay(c.Label, 48) + "   " + AdminPageRules.N(c.N);
                }
            ShowPicker(I18n.Tr("Kind of action - type to search"), () => keys,
                k => labels.TryGetValue(k, out string l) ? l : k, _ => new Color(0.82f, 0.84f, 0.88f), k => k == adminLogKind,
                k => SetAdminLogKind(k == ADMIN_LOG_ALL ? "" : k), multiSelect: false);
        }

        private static void SetAdminLogKind(string kind)
        {
            adminLogKind = kind ?? "";
            adminLogKindLabel = "";
            if (adminLog != null && adminLog.Counts != null)
                foreach (var c in adminLog.Counts) if (c.Action == adminLogKind) adminLogKindLabel = AdminDisplay(c.Label, 48);
            ReloadAdminLog();
        }

        private static void PickAdminLogActor()
        {
            var sid = MatchTracker.LocalSteamId;
            if (string.IsNullOrEmpty(sid)) return;
            if (adminLogActor.Length > 0) { SetAdminLogActor("", ""); return; }
            // The roster and whoever wrote a record of this page.
            int surfaceAt = SurfaceTicket();   // M4 (FIX2): the page and request this completion may open over
            ApiClient.FetchAdminAdmins(sid, ok =>
            {
                if (!SurfaceDue(surfaceAt)) return;   // M4: the page was left or a newer request was sent
                var labels = new Dictionary<string, string>(StringComparer.Ordinal);
                var keys = new List<string>();
                if (adminLog != null)
                    foreach (var r in adminLog.Rows)
                        if (r.Actor.Length > 0 && !labels.ContainsKey(r.Actor)) { labels[r.Actor] = AdminDisplay(AdminPageRules.Who(r), 40); keys.Add(r.Actor); }
                if (ok && ApiClient.CachedAdmins != null)
                    foreach (var a in ApiClient.CachedAdmins)
                        if (a != null && !string.IsNullOrEmpty(a.steam_id) && !labels.ContainsKey(a.steam_id)) { labels[a.steam_id] = AdminDisplay(string.IsNullOrEmpty(a.display_name) ? a.steam_id : a.display_name, 40); keys.Add(a.steam_id); }
                ShowPicker(I18n.Tr("Who acted - type to search"), () => keys,
                    k => labels.TryGetValue(k, out string l) ? l : k, _ => new Color(0.82f, 0.84f, 0.88f), _ => false,
                    k => SetAdminLogActor(k, labels.TryGetValue(k, out string n) ? n : k), multiSelect: false);
            });
        }

        private static void SetAdminLogActor(string actor, string name)
        {
            adminLogActor = actor ?? ""; adminLogActorName = name ?? "";
            ReloadAdminLog();
        }

        private static void SetAdminLogSpan(int i) { adminLogSpan = i; ReloadAdminLog(); }

        private static void ClearAdminLogFilters()
        {
            adminLogPlayer = adminLogPlayerName = adminLogKind = adminLogKindLabel = adminLogActor = adminLogActorName = adminLogSearch = "";
            adminLogSpan = 3;
            ReloadAdminLog();
        }

        private static void PageAdminLog(bool older)
        {
            if (AdminLogBusy || adminLog == null) return;
            if (older)
            {
                if (adminLog.Next.Length == 0) return;
                adminLogKeys.Add(adminLogAfter); adminLogAfter = adminLog.Next;
            }
            else
            {
                if (adminLogKeys.Count == 0) return;
                adminLogAfter = adminLogKeys[adminLogKeys.Count - 1]; adminLogKeys.RemoveAt(adminLogKeys.Count - 1);
            }
            AskAdminLog();
        }

        /// <summary>The Log page at one record (the Overview's last actions): every
        /// filter off, so the newest page holds it unless more than a page of actions
        /// came after it. The answer held is dropped (it was asked under the filters
        /// cleared here; a first build of the page after a language rebuild would
        /// draw it and spend the seek on it), and the record's row is marked by its
        /// colour when the reload's answer holds it.</summary>
        private static void OpenAdminLogAt(long ticks, string action)
        {
            adminLogPlayer = adminLogPlayerName = adminLogKind = adminLogKindLabel = adminLogActor = adminLogActorName = adminLogSearch = "";
            adminLogSpan = 3;
            adminLog = null;
            adminLogSeek = ticks > 0; adminLogSeekAt = ticks > 0 ? (DateTime?)new DateTime(ticks, DateTimeKind.Utc) : null; adminLogSeekAction = action ?? "";
            OpenAdminPage((int)AdminMenuRules.Page.Log);
        }

        private static void FillAdminLog()
        {
            if (adminLogContent == null) return;
            AdminLogButton(adminLogBtnPlayer, adminLogPlayer.Length == 0 ? I18n.Tr("Player: anyone") : I18n.TrF("Player: {0} (x)", AdminDisplay(adminLogPlayerName, 32)), 222f);
            AdminLogButton(adminLogBtnKind, adminLogKind.Length == 0 ? I18n.Tr("Kind: all") : I18n.TrF("Kind: {0}", adminLogKindLabel.Length > 0 ? adminLogKindLabel : adminLogKind), 262f);
            AdminLogButton(adminLogBtnActor, adminLogActor.Length == 0 ? I18n.Tr("By: anyone") : I18n.TrF("By: {0} (x)", AdminDisplay(adminLogActorName, 32)), 222f);
            for (int i = 0; i < adminLogBtnSpan.Length; i++)
                if (adminLogBtnSpan[i] != null) UIFactory.SetImageColor(adminLogBtnSpan[i], AdminToneColour(AdminMenuRules.NavTone(i == adminLogSpan)));
            SetButtonInteractable(adminLogBtnNewer, !AdminLogBusy && adminLogKeys.Count > 0);
            SetButtonInteractable(adminLogBtnOlder, !AdminLogBusy && adminLog != null && adminLog.Next.Length > 0);
            // F4: a read given up says it failed, never "reading"
            string note = AdminPageRules.LogNote(adminLog != null, AdminLogBusy, adminLogFailed || AdminLogGaveUp, adminLogCode, adminLog != null ? adminLog.Rows.Count : 0, AdminWhen(adminLog != null ? (DateTime?)adminLogAt : null));
            UIFactory.SetTextRaw(txtAdminLogNote, note);
            var noteGO = AdminCharts.Go(txtAdminLogNote); if (noteGO != null) noteGO.SetActive(note.Length > 0);
            object key = adminLog != null ? (object)adminLog : AdminModel.WaitKeys;
            if (ReferenceEquals(adminLogDrawn, key)) return;
            adminLogDrawn = key;
            adminLogHover = -2;
            UIFactory.SetTextRaw(txtAdminLogHead, AdminPageRules.LogCaption(adminLog, adminLogKeys.Count * AdminPageRules.LogPage));
            int n = adminLog != null ? adminLog.Rows.Count : 0;
            int seek = -1;
            for (int i = n; i < adminLogRows.Count; i++) adminLogRows[i].Row.SetActive(false);
            for (int i = 0; i < n; i++)
            {
                if (i >= adminLogRows.Count) adminLogRows.Add(NewAdminLogRow(i));
                var r = adminLog.Rows[i];
                bool sought = adminLogSeek && seek < 0 && AdminPageRules.Sought(r, adminLogSeekAt, adminLogSeekAction);
                if (sought) seek = i;
                FillAdminLogRow(adminLogRows[i], r, sought);
            }
            if (adminLog != null && !AdminLogBusy) adminLogSeek = false;
            adminLogContent.anchoredPosition = new Vector2(adminLogContent.anchoredPosition.x, seek > 0 ? Mathf.Max(0f, (seek - 2) * (ADMIN_LOG_ROW_H + 2f)) : 0f);

            adminLogKinds.Head(I18n.Tr("By kind"), I18n.Tr("a click filters"), adminLog != null && adminLog.Counts != null ? I18n.TrF("Actions: {0}", AdminPageRules.N(AdminPageRules.CountSum(adminLog.Counts))) : "");
            if (adminLog == null || adminLog.Counts == null) { adminLogKinds.SayNone(key, AdminPageRules.NoneWord(adminLog != null, AdminLogBusy, adminLogFailed || AdminLogGaveUp, adminLogCode)); return; }
            var rows = new List<AdminBars.Row>();
            foreach (var c in adminLog.Counts) rows.Add(new AdminBars.Row { Label = AdminDisplay(c.Label, 48), Value = AdminPageRules.N(c.N), Amount = c.N, Series = AdminPageRules.KindColour(c.Action), Strong = c.Action == adminLogKind });
            if (!adminLogKinds.Set(key, rows)) return;
            for (int i = 0; i < adminLogKinds.Count; i++)
            {
                string kind = adminLog.Counts[i].Action;
                WireButton(adminLogKinds.RowAt(i), kind, () => SetAdminLogKind(kind));
            }
        }

        private static void AdminLogButton(GameObject btn, string words, float width)
        {
            var t = UIFactory.GetButtonText(btn);
            UIFactory.SetTextRaw(t, UIFactory.FitToWidth(t, words, width));
        }

        private static AdminLogRow NewAdminLogRow(int i)
        {
            var r = new AdminLogRow();
            r.Row = UIFactory.CreateButton("ALR" + i, adminLogContent, "", 12f, C_WHITE, C_PANEL, null, sizeDelta: new Vector2(100, ADMIN_LOG_ROW_H));
            UIFactory.AddHLG(r.Row, spacing: 6, padL: 2);
            UIFactory.SetMinH(r.Row, ADMIN_LOG_ROW_H);
            var own = AdminCharts.Go(UIFactory.GetButtonText(r.Row)); if (own != null) own.SetActive(false);
            r.When = AdminLogCell("t" + i, r.Row.transform, AdminPageRules.LogTimeWidth - 2, C_LABEL);
            r.Who = AdminLogCell("w" + i, r.Row.transform, AdminPageRules.LogWhoWidth, C_WHITE);
            r.What = AdminLogCell("a" + i, r.Row.transform, AdminPageRules.LogWhatWidth, C_SUB);
            r.Whom = AdminLogCell("p" + i, r.Row.transform, AdminPageRules.LogWhomWidth, C_WHITE);
            r.Why = AdminLogCell("y" + i, r.Row.transform, 200, C_LABEL);
            var go = AdminCharts.Go(r.Why); if (go != null) UIFactory.SetFlexW(go, 1f);
            return r;
        }

        private static object AdminLogCell(string name, Transform row, int width, Color colour)
        {
            var t = UIFactory.CreateText(name, row, "", 12f, colour, UIFactory.AlignMidLeft, sizeDelta: new Vector2(width, ADMIN_LOG_ROW_H - 4f));
            UIFactory.FitOneLine(t);
            return t;
        }

        private static void FillAdminLogRow(AdminLogRow v, AdminModel.LogRow r, bool sought)
        {
            v.Row.SetActive(true);
            UIFactory.SetImageColor(v.Row, sought ? C_TABACT : C_PANEL);
            UIFactory.SetTextRaw(v.When, AdminWhen(r.At));
            UIFactory.SetTextRaw(v.Who, UIFactory.FitToWidth(v.Who, AdminDisplay(AdminPageRules.Who(r), 60), AdminPageRules.LogWhoWidth - 4));
            UIFactory.SetTextRaw(v.What, UIFactory.FitToWidth(v.What, AdminDisplay(r.Label.Length > 0 ? r.Label : r.Action, 60), AdminPageRules.LogWhatWidth - 4));
            UIFactory.SetTextRaw(v.Whom, UIFactory.FitToWidth(v.Whom, AdminDisplay(AdminPageRules.Whom(r), 120), AdminPageRules.LogWhomWidth - 4));
            UIFactory.SetTextRaw(v.Why, UIFactory.FitToWidth(v.Why, AdminDisplay(AdminPageRules.Why(r), 300), AdminLogWhyWidth()));
            string id = r.Id.Length > 0 ? r.Id : r.Key;
            string words = AdminPageRules.Details(r, AdminWhen(r.At)).Replace('<', '[').Replace('>', ']');
            WireButton(v.Row, id, () => ShowAdminLogRow(words));
        }

        /// <summary>The width the last column has now; its smallest before the
        /// first layout.</summary>
        private static float AdminLogWhyWidth()
        {
            float w = adminLogContent != null ? adminLogContent.rect.width : 0f;
            float rest = AdminPageRules.LogTimeWidth + AdminPageRules.LogWhoWidth + AdminPageRules.LogWhatWidth + AdminPageRules.LogWhomWidth + 4 * 6 + 12;
            return Mathf.Max(200f, w - rest);
        }

        private static void ShowAdminLogRow(string words) { ShowInfoPopupRaw(I18n.Tr("Moderator action"), words); }

        private static readonly Vector3[] adminLogCorners = new Vector3[4];

        private static void TickAdminLog(bool pointer)
        {
            if (adminLogTypedAt >= 0f && Time.unscaledTime - adminLogTypedAt >= 0.6f)
            {
                adminLogTypedAt = -1f;
                if (adminLogSearch != adminLogAsked) ReloadAdminLog();
            }
            if (adminLogContent == null || adminLogView == null || adminLog == null) return;
            int at = -1;
            if (pointer)
            {
                Vector3 m = Input.mousePosition;
                adminLogView.GetWorldCorners(adminLogCorners);
                bool inside = m.x >= adminLogCorners[0].x && m.x < adminLogCorners[2].x && m.y >= adminLogCorners[0].y && m.y < adminLogCorners[2].y;
                adminLogContent.GetWorldCorners(adminLogCorners);
                float unit = Mathf.Max(0.0001f, adminLogContent.lossyScale.y);
                if (inside) at = (int)Mathf.Floor((adminLogCorners[1].y - m.y) / unit / (ADMIN_LOG_ROW_H + 2f));
                if (at >= adminLog.Rows.Count || at < 0) at = -1;
            }
            if (at == adminLogHover) return;
            adminLogHover = at;
            string whole = "";
            if (at >= 0)
            {
                var r = adminLog.Rows[at];
                whole = AdminWhen(r.At) + "   " + AdminDisplay(AdminPageRules.Who(r), 60) + "   " + AdminDisplay(r.Label.Length > 0 ? r.Label : r.Action, 60)
                      + "   " + AdminDisplay(AdminPageRules.Whom(r), 160) + "   " + AdminDisplay(AdminPageRules.Why(r), 400);
            }
            UIFactory.SetTextRaw(txtAdminLogWhole, whole);
            // Whole on hover (the order): the line takes the height its words need and keeps it while
            // the page stands; it never shrinks back, so the table's view does not change size row by row.
            float need = whole.Length == 0 ? 0f : UIFactory.MeasureTextHeight(txtAdminLogWhole, whole, 600f);
            if (need > adminLogWholeH)
            {
                adminLogWholeH = need;
                var wgo = AdminCharts.Go(txtAdminLogWhole);
                UIFactory.SetMinH(wgo, need); UIFactory.SetPrefH(wgo, need);
            }
        }

        // ---- Server ---------------------------------------------------------------------------

        private static object txtAdminState, txtAdminLockState, txtAdminOvTime, txtAdminAlerts, txtAdminRoster, txtAdminArtists, txtAdminTranslators;
        private static Transform adminAlertsBox, adminRosterBox;
        private static GameObject adminAlertsScroll;
        private static AdminBars adminServerVersions;
        private static readonly List<AdminAlertRow> adminAlertRows = new List<AdminAlertRow>();
        private static readonly List<GameObject> adminRosterRows = new List<GameObject>();
        // ROSTER-OWNER-1's owner controls on this page (CLIENT-FOLD-7, the integrator's ruling Q1):
        // the add button in the roster's head row and one Remove on each roster row (a child of
        // the row's button, pooled with it). Both are shown only to the owner; the server checks
        // the owner again on each route (403 owner_only).
        private static GameObject adminRosterAdd;
        private static readonly List<GameObject> adminRosterRemove = new List<GameObject>();

        private sealed class AdminAlertRow { internal GameObject Row, End; internal object Words; }

        private static void ClearAdminServer()
        {
            txtAdminState = txtAdminLockState = txtAdminOvTime = txtAdminAlerts = txtAdminRoster = txtAdminArtists = txtAdminTranslators = null;
            adminAlertsBox = adminRosterBox = null; adminAlertsScroll = null; adminServerVersions = null;
            adminAlertRows.Clear(); adminRosterRows.Clear();
            adminRosterRemove.Clear(); adminRosterAdd = null;
        }

        private static void BuildAdminServer(Transform body)
        {
            // The places of the drawing: the alerts over two thirds and the
            // state beside them; below, the roster, the two roles, the versions.
            // F6: the top row is as high as its alerts (sized to their rows) or its state column,
            // whichever is higher; the roster, the roles and the versions follow it.
            var top = new GameObject("ASrvTop"); top.transform.SetParent(body, false); top.AddComponent<RectTransform>();
            UIFactory.AddHLG(top, spacing: 12); UIFactory.AddLE(top, flexH: 0f);
            var alertsCol = NewAdminBlock("ASrvAlerts", top.transform, 6); UIFactory.AddLE(alertsCol, prefW: 1212, flexW: 2, flexH: 1);
            var stateCol = NewAdminBlock("ASrvState", top.transform, 6); UIFactory.AddLE(stateCol, prefW: AdminPageRules.ThirdWidth, minW: AdminPageRules.ThirdWidth, flexW: 0, flexH: 1);
            var low = new GameObject("ASrvLow"); low.transform.SetParent(body, false); low.AddComponent<RectTransform>();
            UIFactory.AddHLG(low, spacing: 12, forceExpandW: true); UIFactory.AddLE(low, flexH: 1);
            var rosterCol = NewAdminBlock("ASrvRoster", low.transform, 6); UIFactory.AddLE(rosterCol, prefW: AdminPageRules.ThirdWidth, flexW: 1, flexH: 1);
            var rolesCol = NewAdminBlock("ASrvRoles", low.transform, 6); UIFactory.AddLE(rolesCol, prefW: AdminPageRules.ThirdWidth, flexW: 1, flexH: 1);
            var versionsCol = NewAdminBlock("ASrvVers", low.transform, 6); UIFactory.AddLE(versionsCol, prefW: AdminPageRules.ThirdWidth, flexW: 1, flexH: 1);
            var slots = new Dictionary<string, Transform>(StringComparer.Ordinal);

            var alertHead = NewAdminRow("AAlertHead", alertsCol.transform, 28f);
            txtAdminAlerts = AdminCaption("AAlertT", alertHead.transform, 16f);
            slots["AAlertNew"] = alertHead.transform;
            var alertSV = UIFactory.CreateScrollView("AAlertSV", alertsCol.transform, spacing: ADMIN_LIST_SPACING);
            UIFactory.AddLE(alertSV.scrollGO, minH: 0, prefH: 0, flexH: 0);
            adminAlertsScroll = alertSV.scrollGO;
            adminAlertsBox = alertSV.content.transform;

            txtAdminState = AdminWrapped("ASrvM", stateCol.transform, 14f);
            txtAdminLockState = AdminWrapped("ASrvL", stateCol.transform, 14f);
            txtAdminOvTime = AdminWrapped("ASrvT", stateCol.transform, 12f);

            var rosterHead = NewAdminRow("AAdminsHead", rosterCol.transform, 28f);
            txtAdminRoster = AdminCaption("AAdminsT", rosterHead.transform, 16f);
            // The owner's add stands in the roster's head row, as the alerts' compose button
            // stands in theirs; FillAdminServer shows it only while the roster answer said
            // this caller is the owner.
            adminRosterAdd = UIFactory.CreateButton("AAdminAdd", rosterHead.transform, "Add an admin...", 13f, C_WHITE,
                AdminVerdictColour("Add an admin...", true), StartAdminRosterAddFlow, sizeDelta: AdminLauncherSize("Add an admin..."));
            adminRosterAdd.SetActive(false);
            var rosterSV = UIFactory.CreateScrollView("AAdminsSV", rosterCol.transform, spacing: 2);
            UIFactory.AddLE(rosterSV.scrollGO, minH: 100, flexH: 1);
            adminRosterBox = rosterSV.content.transform;
            txtAdminArtists = AdminCaption("AArtT", NewAdminRow("AArtHead", rolesCol.transform, 28f).transform, 16f);
            slots["AArtG"] = slots["AArtR"] = NewAdminRow("AArtRow", rolesCol.transform, 30f).transform;
            txtAdminTranslators = AdminCaption("ATrT", NewAdminRow("ATrHead", rolesCol.transform, 34f).transform, 16f);
            slots["ATrG"] = slots["ATrR"] = NewAdminRow("ATrRow", rolesCol.transform, 30f).transform;
            adminServerVersions = new AdminBars("ASrvV", versionsCol.transform, AdminPageRules.VersionLabelWidth, AdminPageRules.VersionValueWidth, 18f, 206f, 0f, false);

            /* Aug 7 item 1: standing server alerts — compose (category picker,
             * message prompt, confirm); ending one is a button on its row. */
            AdminLauncher(slots, "AAlertNew", () =>
                CompetitiveUI.OpenArtistPicker(I18n.Tr("Alert category"),
                    new[] { "Outage", "Issue", "Update", "Info" },
                    new[] { "outage", "issue", "update", "info" },
                    cat =>
                    {
                        if (string.IsNullOrEmpty(cat)) return;
                        CompetitiveUI.OpenArtistInput(I18n.Tr("Server alert"), I18n.Tr("Message (shown to every player)"), "",
                            msg =>
                            {
                                if (string.IsNullOrEmpty(msg) || msg.Trim().Length == 0) return;
                                CompetitiveUI.OpenConfirm(
                                    I18n.TrF("Broadcast [{0}] \"{1}\" to ALL players? It stands until revoked.", cat.ToUpperInvariant(), Trunc(msg, 60)),
                                    () => ApiClient.AdminCreateAlert(cat, msg, 0,
                                        TicketedArtist(I18n.Tr("Server Alert..."), (ok, resp) => ok ? I18n.Tr("Alert is live.") : resp)));
                            });
                    },
                    actionLabel: I18n.Tr("Pick"), showClear: false, itemNoun: ""));
            // Item 1 (v1.30): artist-role management. Assigning ITEMS to an
            // artist lives on the shop rows (the admin-only Artist button there).
            AdminLauncher(slots, "AArtG", () =>
                // Grant targets someone who ISN'T an artist yet, so the roster
                // can't offer them — use the name search (elo disambiguates).
                CompetitiveUI.OpenPlayerSearch(I18n.Tr("Grant the artist role - find the player"),
                    (sid, pname) => { if (!string.IsNullOrEmpty(sid)) ApiClient.AdminSetArtist(MatchTracker.LocalSteamId, sid, true,
                        TicketedArtist(I18n.Tr("Grant Artist..."), (ok, resp) => ok ? I18n.TrF("Artist role granted to {0}.", pname) : resp)); }));
            AdminLauncher(slots, "AArtR", () =>
            {
                // Bug batch item 5: revoking should list the CURRENT artists, not
                // ask for a raw Steam64.
                int surfaceAt = SurfaceTicket();   // M4 (FIX2): the page and request this completion may open over
                ApiClient.FetchArtistsList(ok =>
                {
                    if (!SurfaceDue(surfaceAt)) return;   // M4: the page was left or a newer request was sent
                    var roster = ApiClient.CachedAllArtists;
                    if (roster == null || roster.Count == 0)
                    {
                        ShowArtistResult(false, I18n.Tr("nobody holds the artist role"));
                        return;
                    }
                    var names = new string[roster.Count];
                    var ids = new string[roster.Count];
                    for (int ai = 0; ai < roster.Count; ai++)
                    { names[ai] = roster[ai].display_name; ids[ai] = roster[ai].steam_id; }
                    CompetitiveUI.OpenArtistPicker(I18n.Tr("Revoke which artist?"), names, ids,
                        picked => { if (!string.IsNullOrEmpty(picked)) ApiClient.AdminSetArtist(MatchTracker.LocalSteamId, picked, false,
                            TicketedArtist(I18n.Tr("Revoke Artist..."), (ok2, resp) => ok2 ? I18n.Tr("Artist revoked.") : resp)); },
                        actionLabel: I18n.Tr("Revoke"), showClear: false);
                });
            });
            BuildAdminTranslators(slots);
            FillAdminServer();
        }

        private static void BuildAdminTranslators(Dictionary<string, Transform> slots)
        {
            /* Bug #158: translation-moderator roles. Same two-button shape as the
             * artist roles (search to grant, roster-pick to revoke) because a
             * grant targets someone who by definition is NOT on the roster yet. */
            AdminLauncher(slots, "ATrG", () =>
                CompetitiveUI.OpenPlayerSearch(I18n.Tr("Grant a translation role - find the player"),
                    (sid, pname) =>
                    {
                        if (string.IsNullOrEmpty(sid)) return;
                        // Language second: the grant is per-language, and the
                        // server rejects any code outside the supported set.
                        CompetitiveUI.OpenArtistPicker(I18n.TrF("Which language for {0}?", pname),
                            I18N_GRANT_LANG_LABELS, I18N_GRANT_LANG_CODES,
                            lang =>
                            {
                                if (string.IsNullOrEmpty(lang)) return;
                                ApiClient.FollowUp(AuthorityNeed.Admin, nowId => ApiClient.AdminSetI18nGrant(nowId, sid, lang, true,
                                    TicketedArtist(I18n.Tr("Grant Translator..."), (ok, resp) => ok
                                        ? I18n.TrF("{0} can now translate {1}.", pname, lang.ToUpperInvariant())
                                        : resp)));
                            },
                            actionLabel: I18n.Tr("Grant"), showClear: false, itemNoun: "");
                    }));
            AdminLauncher(slots, "ATrR", () =>
            {
                int surfaceAt = SurfaceTicket();   // M4 (FIX2): the page and request this completion may open over
                ApiClient.FetchI18nGrants(MatchTracker.LocalSteamId, ok =>
                {
                    if (!SurfaceDue(surfaceAt)) return;   // M4: the page was left or a newer request was sent
                    var roster = ApiClient.CachedI18nGrants;
                    if (!ok || roster == null)
                    { ShowArtistResult(false, I18n.Tr("the translators could not be read")); return; }
                    if (roster.Count == 0)
                    { ShowArtistResult(false, I18n.Tr("nobody holds a translation role")); return; }
                    /* One entry per (player, language) — a moderator for both
                     * languages appears twice, because revoking is per-language
                     * and collapsing them would make one click ambiguous. The
                     * id carries both halves so the callback needs no lookup. */
                    var names = new string[roster.Count];
                    var ids = new string[roster.Count];
                    for (int gi = 0; gi < roster.Count; gi++)
                    {
                        string who = string.IsNullOrEmpty(roster[gi].display_name)
                                   ? roster[gi].steam_id : roster[gi].display_name;
                        // Escape: these names are user-authored and the picker
                        // renders rich text — an unescaped <size=40> would let one
                        // roster entry cover or spoof its neighbours (r2 find 18).
                        names[gi] = $"{Escape(who)}  [{(roster[gi].language_code ?? "").ToUpperInvariant()}]";
                        ids[gi] = roster[gi].steam_id + "|" + roster[gi].language_code;
                    }
                    CompetitiveUI.OpenArtistPicker(I18n.Tr("Revoke which translation role?"), names, ids,
                        picked =>
                        {
                            if (string.IsNullOrEmpty(picked)) return;
                            // LastIndexOf, not IndexOf (r2 find 17): the id half
                            // is a free-text column that may itself contain '|',
                            // while a language code never does — so the FINAL
                            // separator is the only unambiguous one.
                            int bar = picked.LastIndexOf('|');
                            if (bar <= 0) return;
                            ApiClient.FollowUp(AuthorityNeed.Admin, nowId => ApiClient.AdminSetI18nGrant(nowId,
                                picked.Substring(0, bar), picked.Substring(bar + 1), false,
                                TicketedArtist(I18n.Tr("Revoke Translator..."), (ok2, resp) => ok2 ? I18n.Tr("Translation role revoked.") : resp)));
                        },
                        actionLabel: I18n.Tr("Revoke"), showClear: false, itemNoun: "");
                });
            });
        }

        private static void AskAdminServer()
        {
            var sid = MatchTracker.LocalSteamId;
            if (string.IsNullOrEmpty(sid)) return;
            ApiClient.FetchAdminAlerts();
            ApiClient.FetchAdminAdmins(sid);
            ApiClient.FetchArtistsList();
            ApiClient.FetchI18nGrants(sid);
        }

        /// <summary>After an alert or a role was changed (ShowArtistResult): the
        /// open Server page asks its lists again.</summary>
        private static void AdminServerChanged()
        {
            if (currentTab == 6 && ApiClient.IsAdmin && adminShown == (int)AdminMenuRules.Page.Server) AskAdminServer();
        }

        private static void FillAdminServer()
        {
            if (adminAlertsBox == null) return;
            UIFactory.SetTextRaw(txtAdminState, AdminPageRules.Maintenance(adminOv, AdminNoneWord()));
            UIFactory.SetTextRaw(txtAdminLockState, AdminPageRules.LockdownWord(ChatClient.ChatLocked));
            UIFactory.SetColor(txtAdminLockState, ChatClient.ChatLocked ? C_RED : C_SUB);
            UIFactory.SetTextRaw(txtAdminOvTime, AdminPageRules.ServerLine(AdminOvRead(), AdminOvWhen()));
            FillAdminVersions(adminServerVersions, adminOv ?? AdminModel.ParseOverview(null), adminOv != null ? (object)adminOv : AdminNoneWord());

            var alerts = new List<ApiClient.AlertEntry>();
            if (ApiClient.CachedAdminAlerts != null)
                foreach (var a in ApiClient.CachedAdminAlerts) if (AdminAlertStands(a)) alerts.Add(a);
            UIFactory.SetTextRaw(txtAdminAlerts, AdminListHead(I18n.Tr("Standing alerts"), ApiClient.AlertsList, alerts.Count, I18n.Tr("none")));
            for (int i = alerts.Count; i < adminAlertRows.Count; i++) adminAlertRows[i].Row.SetActive(false);
            var alertRows = new List<GameObject>();
            for (int i = 0; i < alerts.Count; i++)
            {
                if (i >= adminAlertRows.Count) adminAlertRows.Add(NewAdminAlertRow(i));
                FillAdminAlertRow(adminAlertRows[i], alerts[i]);
                alertRows.Add(adminAlertRows[i].Row);
            }
            SizeAdminList(adminAlertsScroll, alertRows, alertRows.Count, ADMIN_LIST_SPACING);

            var admins = ApiClient.CachedAdmins ?? new List<ApiClient.AdminUserEntry>();
            UIFactory.SetTextRaw(txtAdminRoster, AdminListHead(I18n.Tr("Admins"), ApiClient.AdminsList, admins.Count, I18n.Tr("none")));
            for (int i = admins.Count; i < adminRosterRows.Count; i++) adminRosterRows[i].SetActive(false);
            for (int i = 0; i < admins.Count; i++)
            {
                if (i >= adminRosterRows.Count)
                {
                    var row = UIFactory.CreateButton("AAR" + i, adminRosterBox, "", 13f, C_WHITE, C_PANEL, null, sizeDelta: new Vector2(100, 24));
                    var t = UIFactory.GetButtonText(row);
                    UIFactory.SetAlign(t, UIFactory.AlignMidLeft); UIFactory.FitOneLine(t);
                    AdminCharts.Fill(AdminCharts.Go(t), 8f, 0f, 8f, 0f);
                    adminRosterRows.Add(row);
                    adminRosterRemove.Add(NewAdminRosterRemove(i, row));
                }
                string steamId = admins[i].steam_id ?? "";
                string rowName = admins[i].display_name;
                var txt = UIFactory.GetButtonText(adminRosterRows[i]);
                adminRosterRows[i].SetActive(true);
                // Set at every fill, both ways: a pooled row never keeps another admin's Remove.
                bool removable = AdminRosterRemovable(steamId);
                adminRosterRemove[i].SetActive(removable);
                float removeW = removable ? AdminMenuRules.VerdictWidth(I18n.Tr("Remove")) + 4f : 0f;
                UIFactory.SetTextRaw(txt, UIFactory.FitToWidth(txt, AdminRosterLabel(steamId), AdminPageRules.ThirdWidth - 24 - removeW));
                WireButton(adminRosterRows[i], steamId, () => ShowAdminRosterEntry(steamId));
                WireButton(adminRosterRemove[i], steamId, () => ConfirmAdminRosterRemove(MatchTracker.LocalSteamId, steamId, rowName));
            }
            if (adminRosterAdd != null) adminRosterAdd.SetActive(ApiClient.AdminViewerIsOwner);
            int artists = ApiClient.CachedAllArtists != null ? ApiClient.CachedAllArtists.Count : 0, translators = ApiClient.CachedI18nGrants != null ? ApiClient.CachedI18nGrants.Count : 0;
            // F7: the roles show the number of holders beside their four buttons (ORDER A1); the
            // holders themselves are the Revoke pickers' lists (RULING-ADMIN-UI-Q1 point 2).
            UIFactory.SetTextRaw(txtAdminArtists, AdminListHead(I18n.Tr("Artists"), ApiClient.ArtistsList, artists, I18n.Tr("none")));
            UIFactory.SetTextRaw(txtAdminTranslators, AdminListHead(I18n.Tr("Translators"), ApiClient.TranslatorsList, translators, I18n.Tr("none")));
        }

        private static bool AdminAlertStands(ApiClient.AlertEntry a)
        {
            if (a == null || a.id <= 0 || (a.category ?? "").StartsWith("revoked ", StringComparison.Ordinal)) return false;
            DateTime? end = AdminModel.ParseTime(a.expires_at);
            return !end.HasValue || end.Value > AdminNow();
        }

        private static AdminAlertRow NewAdminAlertRow(int i)
        {
            var r = new AdminAlertRow();
            r.Row = UIFactory.CreatePanel("AAE" + i, adminAlertsBox, C_PANEL);
            UIFactory.AddHLG(r.Row, spacing: 8, padL: 8, padR: 8, padT: 3, padB: 3);
            UIFactory.AddLE(r.Row, prefH: 30, minH: 30, flexH: 0);
            r.Words = UIFactory.CreateText("AAEW" + i, r.Row.transform, "", 13f, C_WHITE, UIFactory.AlignMidLeft, sizeDelta: new Vector2(ADMIN_ALERT_W, 24));
            UIFactory.SetWordWrap(r.Words, true);
            var go = AdminCharts.Go(r.Words); if (go != null) UIFactory.SetFlexW(go, 1f);
            r.End = UIFactory.CreateButton("AAEE" + i, r.Row.transform, "End alert", 12f, C_WHITE, AdminVerdictColour("End alert", true), null, sizeDelta: new Vector2(AdminMenuRules.VerdictWidth(I18n.Tr("End alert")), 24));
            return r;
        }

        private const float ADMIN_ALERT_W = 740f;

        private static void FillAdminAlertRow(AdminAlertRow r, ApiClient.AlertEntry a)
        {
            r.Row.SetActive(true);
            string words = "[" + AdminDisplay(a.category, 20).ToUpperInvariant() + "] " + AdminDisplay(a.message, 400) + "   "
                         + I18n.TrF("Posted {0} by {1}", AdminWhen(AdminModel.ParseTime(a.created_at)), AdminDisplay(a.admin_name, 32));
            UIFactory.SetTextRaw(r.Words, words);
            float h = Mathf.Max(24f, UIFactory.MeasureTextHeight(r.Words, words, ADMIN_ALERT_W - 10f));
            var go = AdminCharts.Go(r.Words);
            UIFactory.SetMinH(go, h); UIFactory.SetPrefH(go, h);
            UIFactory.SetMinH(r.Row, h + 6f); UIFactory.SetPrefH(r.Row, h + 6f);
            int id = a.id;
            string shown = AdminDisplay(a.message, 60);
            PoolBinding.Bind(r.Row, id);
            WireButton(r.End, id, () => ConfirmAdminAlertEnd(id, shown));
        }

        private static void ConfirmAdminAlertEnd(int id, string shown)
        {
            CompetitiveUI.OpenConfirm(I18n.TrF("End this alert for every player?\n\n\"{0}\"", shown),
                () => ApiClient.AdminRevokeAlert(id, TicketedArtist(I18n.Tr("End alert"), (ok, resp) => ok ? I18n.Tr("Alert revoked.") : resp)));
        }

        private static void ShowAdminRosterEntry(string steamId)
        {
            var e = FindAdminUser(steamId);
            if (e == null) return;
            // The roster is informational; a row opens the full record because
            // `notes` never fits on a one-line row.
            // F4: every word of the record through the catalogue; the names and notes as written.
            ShowInfoPopupRaw(I18n.Tr("Admin"),
                AdminDisplay(string.IsNullOrEmpty(e.display_name) ? steamId : e.display_name, 60) + "\n"
              + steamId + "\n\n"
              + I18n.TrF("Granted: {0}", AdminDisplay(e.granted_at, 40)) + "\n"
              + I18n.TrF("Granted by: {0}", AdminDisplay(string.IsNullOrEmpty(e.granted_by_name) ? e.granted_by_steam_id : e.granted_by_name, 60)) + "\n\n"
              + I18n.TrF("Notes: {0}", string.IsNullOrEmpty(e.notes) ? I18n.Tr("none") : AdminDisplay(e.notes, 600)));
        }

        /* ROSTER-OWNER-1 (O8), the owner's add and remove, ported from the roster
         * picker onto this page (CLIENT-FOLD-7, the integrator's ruling Q1). The
         * gates read ApiClient.AdminViewerIsOwner, which AdminRosterRules'
         * ParseViewerIsOwner reads from the roster answer: true only when the
         * server proved this caller the owner. The server checks the owner again
         * on each route (403 owner_only) and keeps the owner's own row (409
         * owner_row_kept). Each confirm captures the ids when it opens, so a
         * refresh between the question and Yes cannot retarget it; only Yes
         * sends. Each answer goes through the ticket helpers (ShowModerationResult:
         * a refusal shows the server's words, a late answer only its outcome),
         * and after a success the page reads its lists again. */

        /// <summary>A roster row offers Remove only to the owner, and never on the
        /// owner's own row (nor while the local id is unknown).</summary>
        private static bool AdminRosterRemovable(string steamId)
        {
            string me = MatchTracker.LocalSteamId;
            return ApiClient.AdminViewerIsOwner && !string.IsNullOrEmpty(me) && !string.IsNullOrEmpty(steamId) && steamId != me;
        }

        /// <summary>A roster row's Remove: a verdict button inside the row's button,
        /// at its right edge, out of the row's layout; hidden until a fill shows it.</summary>
        private static GameObject NewAdminRosterRemove(int i, GameObject row)
        {
            float w = AdminMenuRules.VerdictWidth(I18n.Tr("Remove"));
            var b = UIFactory.CreateButton("AARX" + i, row.transform, "Remove", 11f, C_WHITE, AdminVerdictColour("Remove", true), null, sizeDelta: new Vector2(w, 20));
            try
            {
                var bf = System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance;
                if (UIFactory.tLE != null)
                {
                    var le = b.GetComponent(UIFactory.tLE) ?? b.AddComponent(UIFactory.tLE);
                    UIFactory.tLE.GetProperty("ignoreLayout", bf)?.SetValue(le, true);
                }
            }
            catch { }
            var rt = b.GetComponent<RectTransform>();
            rt.anchorMin = new Vector2(1f, 0.5f); rt.anchorMax = new Vector2(1f, 0.5f); rt.pivot = new Vector2(1f, 0.5f);
            rt.anchoredPosition = new Vector2(-2f, 0f); rt.sizeDelta = new Vector2(w, 20f);
            b.SetActive(false);
            return b;
        }

        private static void StartAdminRosterAddFlow()
        {
            string sid = MatchTracker.LocalSteamId;
            if (string.IsNullOrEmpty(sid) || !ApiClient.AdminViewerIsOwner) return;
            CompetitiveUI.OpenArtistInput(I18n.Tr("Add an admin"), I18n.Tr("Target Steam ID"), "", raw =>
            {
                string target = (raw ?? "").Trim();
                if (string.IsNullOrEmpty(target)) return;
                CompetitiveUI.OpenConfirm(
                    I18n.TrF("Add this Steam ID to the admin list?\n\n{0}\n\nThey can use every admin control at once.",
                             AdminDisplay(target, 40)),
                    () => ApiClient.AdminRosterAdd(sid, target, Ticketed((mtk, ok, resp) =>
                    {
                        ShowModerationResult(mtk, ok, I18n.Tr("Add an admin"), AdminRosterOkText(resp, target), resp);
                        if (ok) AdminServerChanged();
                    })));
            });
        }

        private static void ConfirmAdminRosterRemove(string sid, string targetSteamId, string displayName)
        {
            if (string.IsNullOrEmpty(sid) || !AdminRosterRemovable(targetSteamId)) return;
            string who = AdminDisplay(string.IsNullOrEmpty(displayName) ? targetSteamId : displayName, 28);
            CompetitiveUI.OpenConfirm(
                I18n.TrF("Remove from the admin list?\n\n{0}\n{1}\n\nTheir admin controls stop at once.", who, targetSteamId),
                () => ApiClient.AdminRosterRemove(sid, targetSteamId, Ticketed((mtk, ok, resp) =>
                {
                    ShowModerationResult(mtk, ok, I18n.Tr("Remove an admin"), AdminRosterOkText(resp, targetSteamId), resp);
                    if (ok) AdminServerChanged();
                })));
        }

        /// <summary>The success toast from the server's status word: a press that
        /// changed nothing (already_admin, not_admin) says so.</summary>
        private static string AdminRosterOkText(string resp, string targetSteamId)
        {
            string status = ApiClient.ExtractJsonStringPublic(resp ?? "", "status");
            string id = AdminDisplay(targetSteamId, 40);
            switch (status)
            {
                case "added": return I18n.TrF("Added to the admin list: {0}", id);
                case "already_admin": return I18n.TrF("Already on the admin list: {0}", id);
                case "removed": return I18n.TrF("Removed from the admin list: {0}", id);
                case "not_admin": return I18n.TrF("Not on the admin list: {0}", id);
                default: return I18n.TrF("Admin list updated: {0}", id);
            }
        }
    }
}
