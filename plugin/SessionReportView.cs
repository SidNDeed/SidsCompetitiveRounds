using System;
using System.Collections.Generic;
using System.Globalization;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Sept 6 batch (Group 4 item c) — the F5-owned INTERACTIVE session
    /// report: an IMGUI pager (prev / next / Esc, no auto-advance, no
    /// stream-mode requirement) drawn full-screen over the open F5 overlay.
    /// Three fixed pages (timeline, rates, totals) and then the builds: one
    /// compact block per game, as many blocks per page as fit and as many
    /// pages as needed (board row 30c) - the blocks are PAGED, never
    /// discarded, so the page count is dynamic (<see cref="PageCount"/>) and
    /// every key and footer path reads it (review r1).
    /// It draws a <see cref="SessionReportModel.Model"/> and nothing else — all
    /// parsing, sanitizing and maths live in the model.
    ///
    /// Contracts (verified against the live tree):
    ///  - Opened by NativeUI.OpenSessionReport from the history boxes' "Session"
    ///    buttons. Lives only while the F5 page is open: Draw() self-closes the
    ///    moment NativeUI.IsOpen is false (visibility-backed, the #75/#255
    ///    class — a wedged flag can never strand a full-screen backdrop).
    ///  - Esc: NativeUI.Tick consumes it for THIS view before its own close
    ///    while Active, so one Esc closes the report and the next closes the
    ///    page. OnGUI handles the key too, defensively.
    ///  - Torn down by NativeUI.TeardownOverlaySurfaces — the ONE shared close
    ///    path (#369) — so page close, match-start auto-close and the pageGO
    ///    recovery branch all reach Close().
    ///  - Input: CompetitiveUI's BackdroplessModalOpen includes Active, which
    ///    raises the uGUI click blocker AND ClickHandler.ModalBlockInput
    ///    (#141/#200); mouse/scroll events are Used here after the buttons so
    ///    nothing painted underneath reacts. Gameplay input is already gated by
    ///    the open overlay (OverlayInputGate).
    ///  - Read-only HTTP (ApiClient.FetchSessionReport, strict Steam session,
    ///    participant-only server side). Responses are generation-fenced: a
    ///    slow reply for a closed or superseded view is dropped.
    ///  - Board row 30g: the broadcast seat pages through these same pages
    ///    after a watched set (DrawBroadcast, driven by PostSessionReport, which
    ///    asks the route for the set as a player who played it through the
    ///    broadcast-only `viewer`).
    /// Rendering is Repaint-cheap: every string is pre-composed by the model;
    /// styles are built lazily inside OnGUI (GUI.skin is only valid there).</summary>
    internal static class SessionReportView
    {
        public static bool Active { get; private set; }

        private static int gen;
        private static bool loading;
        /// <summary>A short diagnostic CODE, never prose: one of the ERR_*
        /// constants, ApiClient's own codes (no-identity, session_required,
        /// no-consent, ...) or the HTTP failure text. ErrorMessage translates
        /// the code; the raw tail goes to the log, not the label.</summary>
        private static string errorText;
        private const string ERR_LOCAL = "local";     // the request could not be started
        private const string ERR_PARSE = "parse";     // the body was not an envelope
        private const string ERR_MODEL = "model";     // the model builder threw
        private static SessionReportModel.Model model;
        private static int page;
        /// <summary>Build pages measured by the last DrawBuilds pass (the body
        /// height decides how many rows fit); 1 until a pass has run.</summary>
        private static int buildPages = 1;
        /// <summary>SESSION-STATS-1: the "Your play" pages of the F5 view (after
        /// Progress, before the builds), measured like the builds; 1 until a pass
        /// has run. The broadcast playback measures none: it shows the set page
        /// alone (DrawBroadcast, SessionReportRules.BroadcastMinePages).</summary>
        private static int minePages = 1;

        private static int PageCount() => SessionReportModel.FIXED_PAGES + Mathf.Max(1, minePages) + Mathf.Max(1, buildPages);

        private static bool stylesReady;
        private static GUIStyle stTitle, stHeader, stBody, stSmall, stSmallR, stBtn, stCell, stCellHead, stCenter, stTiny, stChip, stTinyC, stWrap;
        private static readonly Color BACKDROP = new Color(0.04f, 0.05f, 0.08f, 0.95f);
        private static readonly Color PANEL = new Color(1f, 1f, 1f, 0.05f);
        private static readonly Color GRID = new Color(1f, 1f, 1f, 0.08f);
        private static readonly Color DIVIDER = new Color(1f, 1f, 1f, 0.40f);
        private static readonly Color ROW = new Color(1f, 1f, 1f, 0.04f);
        private static readonly Color STRIP_PLAIN = new Color(0.55f, 0.62f, 0.72f);
        private static readonly CultureInfo INV = CultureInfo.InvariantCulture;

        /// <summary>Open (or re-target) the view on one set. `selector` is
        /// series / match / session and `key` the UUID the history row carries;
        /// the server decides what the caller may see.</summary>
        public static void Open(string selector, string key)
        {
            if (string.IsNullOrEmpty(selector) || string.IsNullOrEmpty(key)) return;
            gen++;
            int g = gen;
            Active = true;
            openSelector = selector;
            openKey = key;
            loading = true;
            errorText = null;
            model = null;
            page = 0;
            buildPages = 1;
            minePages = 1;
            try
            {
                ApiClient.FetchSessionReport(selector, key, null, true, (ok, body) => OnFetched(g, ok, body));
            }
            catch (Exception ex)
            {
                loading = false;
                errorText = ERR_LOCAL;
                Plugin.Log.LogWarning($"[SESSION-REPORT] fetch: {ex.Message}");
            }
        }

        private static void OnFetched(int g, bool ok, string body)
        {
            if (g != gen || !Active) return;    // closed or re-targeted meanwhile
            loading = false;
            if (!ok)
            {
                // The label shows a translated line for the CODE; the server's
                // actual text (status line + body head) is for the log only.
                errorText = body ?? "";
                string tail = errorText.Length > 160 ? errorText.Substring(0, 160) : errorText;
                Plugin.Log.LogWarning($"[SESSION-REPORT] fetch failed: {tail}");
                return;
            }
            try
            {
                var env = SessionReportRules.Parse(body);
                if (env == null)
                {
                    errorText = ERR_PARSE;
                    Plugin.Log.LogWarning($"[SESSION-REPORT] parse: body was not an envelope ({(body ?? "").Length} chars)");
                    return;
                }
                model = SessionReportModel.Build(env);
            }
            catch (Exception ex)
            {
                errorText = ERR_MODEL;
                Plugin.Log.LogWarning($"[SESSION-REPORT] build: {ex.Message}");
            }
        }

        /// <summary>Idempotent. Bumps the generation so an in-flight reply is
        /// dropped rather than reviving a closed view.</summary>
        public static void Close()
        {
            if (!Active && model == null && !loading) return;
            gen++;
            Active = false;
            loading = false;
            errorText = null;
            openSelector = null;
            openKey = null;
            devPage = -1;
            model = null;
            page = 0;
            buildPages = 1;
            minePages = 1;
        }

        // ── drawing ──────────────────────────────────────────────────────────

        // -- the witness lever (board row 30f) ----------------------------------

        /// <summary>The set the view was opened on (selector and key as given),
        /// so the lever turns the page of the open set instead of fetching it
        /// again; null when closed.</summary>
        private static string openSelector, openKey;
        /// <summary>The page (0-based) the lever asked for, applied by the next
        /// Draw once the model is built and the build pages are measured; -1
        /// when none is pending.</summary>
        private static int devPage = -1;

        /// <summary>[Broadcast] TestSessionReport (Plugin.TickTestSessionReport,
        /// broadcast identity only, the F5 page open): "close" closes the
        /// report; "selector:key[:page]" opens that set unless it is the one
        /// already open, then asks for the 1-based page (default 1).</summary>
        internal static void DevDirective(string raw)
        {
            string v = (raw ?? "").Trim();
            if (string.Equals(v, "close", StringComparison.OrdinalIgnoreCase))
            {
                Close();
                Plugin.Log.LogInfo("[SESSION-REPORT] test lever: closed");
                return;
            }
            string[] parts = v.Split(':');
            if (parts.Length < 2 || parts.Length > 3)
            {
                Plugin.Log.LogWarning("[SESSION-REPORT] test lever: expected selector:key[:page] or close");
                return;
            }
            string sel = parts[0].Trim(), key = parts[1].Trim();
            int want = 1;
            if (parts.Length == 3 && (!int.TryParse(parts[2].Trim(), NumberStyles.Integer, INV, out want) || want < 1))
            {
                Plugin.Log.LogWarning("[SESSION-REPORT] test lever: the page is a whole number from 1");
                return;
            }
            bool same = Active && sel == openSelector && key == openKey;
            if (!same) NativeUI.OpenSessionReport(sel, key);
            devPage = want - 1;
            Plugin.Log.LogInfo("[SESSION-REPORT] test lever: " + (same ? "" : "opened " + sel + " " + key + ", ") + "page " + want + " asked");
        }

        public static void Draw()
        {
            if (!Active) return;
            if (!NativeUI.IsOpen) { Close(); return; }
            var ev = Event.current;
            if (ev == null) return;
            try
            {
                EnsureStyles();
                if (ev.type == EventType.KeyDown)
                {
                    HandleKey(ev);
                    return;
                }
                Fill(new Rect(0f, 0f, Screen.width, Screen.height), BACKDROP);
                var content = ContentRect();
                DrawHeader(content, model);
                var body = BodyRect(content);
                // The build page count follows the body height: measure it every
                // frame (a few dozen blocks) so the footer and the keys are exact
                // before the builds are ever visited, and a resize can never leave
                // the current page past the end.
                if (model != null) MeasureBuildPages(body, model);
                if (model != null) MeasureMinePages(body, model);
                if (devPage >= 0 && model != null)
                {
                    page = Mathf.Clamp(devPage, 0, PageCount() - 1);
                    devPage = -1;
                    Plugin.Log.LogInfo("[SESSION-REPORT] test lever: showing page " + (page + 1) + "/" + PageCount());
                }
                page = Mathf.Clamp(page, 0, PageCount() - 1);
                if (loading) GUI.Label(body, I18n.Tr("Loading..."), stCenter);
                else if (model == null) GUI.Label(body, ErrorMessage(errorText), stCenter);
                else DrawPage(body, model, page, Mathf.Max(1, minePages), true);

                DrawFooter(new Rect(content.x, content.yMax - 42f, content.width, 42f));

                // Swallow everything the buttons above did not take (#141/#200 —
                // the uGUI and raw-poll paths are gated by the modal flag).
                if (ev.type == EventType.MouseDown || ev.type == EventType.MouseUp
                    || ev.type == EventType.MouseDrag || ev.type == EventType.ScrollWheel)
                    ev.Use();
            }
            catch (Exception ex)
            {
                // Never let a draw fault strand the backdrop (#255 class).
                Plugin.Log.LogWarning($"[SESSION-REPORT] draw: {ex.Message}");
                Close();
            }
        }

        private static void HandleKey(Event ev)
        {
            switch (ev.keyCode)
            {
                case KeyCode.LeftArrow:
                case KeyCode.PageUp:
                    page = Mathf.Max(0, page - 1); ev.Use(); break;
                case KeyCode.RightArrow:
                case KeyCode.PageDown:
                    page = Mathf.Min(PageCount() - 1, page + 1); ev.Use(); break;
                case KeyCode.Home: page = 0; ev.Use(); break;
                case KeyCode.End: page = PageCount() - 1; ev.Use(); break;
                case KeyCode.Escape: Close(); ev.Use(); break;
            }
        }

        /// <summary>The visible line for a diagnostic code. Every branch is a
        /// catalogue string; the only server-authored characters that can reach
        /// the label are the three digits of an HTTP status.</summary>
        private static string ErrorMessage(string raw)
        {
            string e = raw ?? "";
            if (e == ERR_LOCAL)
                return I18n.Tr("The report request could not be started");
            if (e == ERR_PARSE || e == ERR_MODEL)
                return I18n.Tr("The report could not be read");
            if (e == "no-identity")
                return I18n.Tr("Steam identity is not available yet");
            if (e == "no-consent")
                return I18n.Tr("Data sharing is disabled in your settings");
            if (e.Contains("401") || e.Contains("session_required"))
                return I18n.Tr("Steam sign-in is required to view session reports");
            if (e.Contains("404") || e.Contains("not_found"))
                return I18n.Tr("This report is not available");
            string status = HttpStatusOf(e);
            return status.Length > 0
                ? I18n.TrF("Could not load this report (error {0})", status)
                : I18n.Tr("Could not load this report");
        }

        /// <summary>The first three-digit run in an ApiClient failure text
        /// ("HTTP 503 ...", "Error: 500"), or "" — digits only, locale-neutral.</summary>
        private static string HttpStatusOf(string e)
        {
            for (int i = 0; i + 3 <= e.Length; i++)
            {
                if (!char.IsDigit(e[i]) || !char.IsDigit(e[i + 1]) || !char.IsDigit(e[i + 2])) continue;
                if (i > 0 && char.IsDigit(e[i - 1])) continue;
                if (i + 3 < e.Length && char.IsDigit(e[i + 3])) continue;
                if (e[i] < '1' || e[i] > '5') continue;
                return e.Substring(i, 3);
            }
            return "";
        }

        private static void DrawFooter(Rect r)
        {
            Fill(r, PANEL);
            float bw = 110f, bh = 30f, y = r.y + (r.height - bh) / 2f;
            bool wasEnabled = GUI.enabled;
            GUI.enabled = model != null && page > 0;
            if (GUI.Button(new Rect(r.x + 8f, y, bw, bh), I18n.Tr("< Prev"), stBtn)) page = Mathf.Max(0, page - 1);
            int pages = PageCount();
            GUI.enabled = model != null && page < pages - 1;
            if (GUI.Button(new Rect(r.x + 16f + bw, y, bw, bh), I18n.Tr("Next >"), stBtn))
                page = Mathf.Min(pages - 1, page + 1);
            GUI.enabled = wasEnabled;
            string pageLabel = model != null ? PageLine(model, page, pages, Mathf.Max(1, minePages)) : "";
            GUI.Label(new Rect(r.x + 24f + 2f * bw, y, r.width - 48f - 3f * bw, bh), pageLabel, stBody);
            if (GUI.Button(new Rect(r.xMax - bw - 8f, y, bw, bh), I18n.Tr("Close"), stBtn)) Close();
        }

        /// <summary>The page line: page k of n and the page's title; a builds
        /// page names the games it holds, from the same page breaks the draw
        /// path measured. `mine` is the number of "Your play" pages between
        /// Progress and the builds (the stream: 1 with the part, else 0).</summary>
        private static string PageLine(SessionReportModel.Model m, int pg, int pages, int mine)
        {
            int fixedN = SessionReportModel.FIXED_PAGES;
            string head = I18n.TrF("Page {0}/{1}", pg + 1, pages) + "  -  ";
            if (pg >= fixedN && pg < fixedN + mine)
                return head + (m.Mine != null ? m.Mine.Title : "");
            int first = 0, last = 0;
            int bpg = pg >= fixedN ? pg - mine : pg;
            if (bpg >= fixedN && buildStarts.Count > 0)
            {
                int sub = Mathf.Clamp(bpg - fixedN, 0, buildStarts.Count - 1);
                first = buildStarts[sub];
                last = (sub + 1 < buildStarts.Count ? buildStarts[sub + 1] : m.Builds.Count) - 1;
            }
            return head + m.PageTitle(bpg, first, last);
        }

        private static Rect ContentRect()
        {
            float W = Screen.width, H = Screen.height, side = Mathf.Min(40f, W * 0.03f);
            return new Rect(side, 22f, W - 2f * side, H - 44f);
        }

        private static Rect BodyRect(Rect content)
            => new Rect(content.x, content.y + 90f, content.width, content.height - 90f - 50f);

        /// <summary>Header block: title, player-neutral score line, legend, sub-line.</summary>
        private static void DrawHeader(Rect content, SessionReportModel.Model m)
        {
            GUI.Label(new Rect(content.x, content.y, content.width * 0.6f, 30f), I18n.Tr("Session report"), stTitle);
            GUI.Label(new Rect(content.x, content.y + 30f, content.width, 30f), m != null ? m.Header : "", stHeader);
            GUI.Label(new Rect(content.x, content.y + 60f, content.width * 0.6f, 22f), m != null ? m.Legend : "", stBody);
            GUI.Label(new Rect(content.x + content.width * 0.6f, content.y, content.width * 0.4f, 22f), m != null ? m.Sub : "", stSmallR);
            GUI.Label(new Rect(content.x + content.width * 0.6f, content.y + 22f, content.width * 0.4f, 22f), m != null ? m.Note : "", stSmallR);
        }

        // -- broadcast playback (board row 30g) ------------------------------------

        /// <summary>Board row 30g: the broadcast seat's post-set playback draws
        /// the SAME model and pages as the F5 view (header, DrawPage, the
        /// measured builds pages, the page line). PostSessionReport owns the
        /// model, the page index and the dwell clock. What differs is only what
        /// a seat nobody sits at needs: no buttons, no keys, no input taken
        /// (it is called on Repaint only), no F5 requirement (the engine hides
        /// while F5 is open instead) and a footer that is the page line alone.
        /// Returns the page count at this screen size - the fixed pages, the
        /// "Your play" set page when the body carries the part (RULING-10/11:
        /// in the report's own order, the set page alone, no game rows), and the
        /// builds pages measured for this body - which the engine's page walk
        /// reads.</summary>
        internal static int DrawBroadcast(SessionReportModel.Model m, int pg)
        {
            if (m == null) return 0;
            EnsureStyles();
            Fill(new Rect(0f, 0f, Screen.width, Screen.height), BACKDROP);
            var content = ContentRect();
            DrawHeader(content, m);
            var body = BodyRect(content);
            MeasureBuildPages(body, m);
            int mine = SessionReportRules.BroadcastMinePages(m.Env);
            int pages = SessionReportModel.FIXED_PAGES + mine + Mathf.Max(1, buildPages);
            pg = Mathf.Clamp(pg, 0, pages - 1);
            if (mine > 0 && pg == SessionReportModel.FIXED_PAGES) DrawStreamMine(body, m);
            else DrawPage(body, m, pg, mine, false);
            var foot = new Rect(content.x, content.yMax - 42f, content.width, 42f);
            Fill(foot, PANEL);
            GUI.Label(new Rect(foot.x + 16f, foot.y + 6f, foot.width - 32f, 30f), PageLine(m, pg, pages, mine), stBody);
            return pages;
        }

        /// <summary>QUESTION-8 (B) (RULING-14): the stream's "Your play" set page,
        /// drawn alone under a scale of its own (SessionReportRules.STREAM_MINE_SCALE,
        /// 1 where the scaled page would not fit). The page is laid in the body
        /// divided by the scale and drawn through a scale matrix, so it covers
        /// the body's own width and is never cut at an edge; the header and the
        /// footer keep their sizes. F5 never calls this.</summary>
        private static void DrawStreamMine(Rect body, SessionReportModel.Model m)
        {
            float pageH = MINE_SET_H + MINE_GAP + MINE_TILES_H;
            float k = SessionReportRules.StreamPageScale(body.x, body.y, body.width, body.height, pageH, Screen.width, Screen.height);
            Matrix4x4 saved = GUI.matrix;
            try
            {
                GUI.matrix = saved * Matrix4x4.Scale(new Vector3(k, k, 1f));
                DrawMine(new Rect(body.x / k, body.y / k, body.width / k, body.height / k), m, 0, false);
            }
            finally
            {
                GUI.matrix = saved;
            }
        }

        /// <summary>Page `pg`: the six fixed pages, then `mine` "Your play" pages,
        /// then the builds. `rows`: the "Your play" pages carry the game rows
        /// (F5); the stream draws the set page alone (RULING-11).</summary>
        private static void DrawPage(Rect body, SessionReportModel.Model m, int pg, int mine, bool rows)
        {
            int fixedN = SessionReportModel.FIXED_PAGES;
            if (pg >= fixedN && pg < fixedN + mine) { DrawMine(body, m, pg - fixedN, rows); return; }
            if (pg >= fixedN) pg -= mine;
            const float gap = 10f;
            switch (pg)
            {
                case 0:
                {
                    float h1 = (body.height - gap) * 0.56f, h2 = body.height - gap - h1;
                    DrawPanel(new Rect(body.x, body.y, body.width, h1), m.Damage, m, true);
                    DrawPanel(new Rect(body.x, body.y + h1 + gap, body.width, h2), m.Score, m, false);
                    break;
                }
                case 1:
                {
                    float hp = (body.height - 3f * gap) * 0.26f, hs = body.height - 3f * gap - 3f * hp;
                    DrawPanel(new Rect(body.x, body.y, body.width, hp), m.Dps, m, false);
                    DrawPanel(new Rect(body.x, body.y + hp + gap, body.width, hp), m.HitPct, m, false);
                    DrawPanel(new Rect(body.x, body.y + 2f * (hp + gap), body.width, hp), m.BlockPct, m, false);
                    float sy = body.y + 3f * (hp + gap), half = (body.width - gap) / 2f;
                    DrawPanel(new Rect(body.x, sy, half, hs), m.Ping, m, false);
                    DrawPanel(new Rect(body.x + half + gap, sy, half, hs), m.Fps, m, false);
                    break;
                }
                case 2: DrawSetPage(body, m); break;
                case 3: DrawPlayersPage(body, m); break;
                case 4: DrawPerGamePage(body, m); break;
                case 5: DrawProgressPage(body, m); break;
                default: DrawBuilds(body, m, pg - SessionReportModel.FIXED_PAGES); break;
            }
        }

        // ── graph panel ──────────────────────────────────────────────────────

        private static void DrawPanel(Rect r, SessionReportModel.Panel p, SessionReportModel.Model m, bool marks)
        {
            Fill(r, PANEL);
            GUI.Label(new Rect(r.x + 8f, r.y + 2f, r.width * 0.7f, 22f), p.Title, stBody);
            GUI.Label(new Rect(r.xMax - r.width * 0.3f - 8f, r.y + 2f, r.width * 0.3f, 22f), p.Unit, stSmallR);
            if (p.Missing != null)
            {
                GUI.Label(r, "<color=#8FA3B8>" + p.Missing + "</color>", stCenter);
                return;
            }
            // A panel note (round 2 M2: the race's target is not recorded) sits
            // under the title and pushes the plot down by its line.
            float noteH = 0f;
            if (!string.IsNullOrEmpty(p.Note))
            {
                noteH = 16f;
                GUI.Label(new Rect(r.x + 8f, r.y + 22f, r.width - 16f, 18f), "<color=#8FA3B8>" + p.Note + "</color>", stTiny);
            }
            var plot = new Rect(r.x + 60f, r.y + 28f + noteH, r.width - 76f, r.height - 28f - 22f - noteH);
            if (plot.width < 20f || plot.height < 10f) return;

            // Horizontal grid with axis values: one line per round on a rounds
            // race (its top is the rounds the mode is played to, board row
            // 30e), quarters of the NiceCeil top elsewhere.
            int steps = p.Rounds ? Mathf.Max(1, Mathf.RoundToInt(p.MaxY)) : 4;
            for (int k = 0; k <= steps; k++)
            {
                float y = plot.yMax - plot.height * k / steps;
                CompetitiveUI.GuiLine(new Vector2(plot.xMin, y), new Vector2(plot.xMax, y), GRID, 1f);
                float v = p.MaxY * k / steps;
                string lab = p.Percent ? v.ToString("F0", INV) + "%" : v.ToString(v >= 100f ? "F0" : "0.#", INV);
                GUI.Label(new Rect(r.x + 4f, y - 10f, 52f, 20f), "<color=#8FA3B8>" + lab + "</color>", stSmallR);
            }
            // Game dividers, labels and end-time ticks (time space, per-game offsets — C-6).
            float scale = plot.width / Mathf.Max(1f, m.TotalS);
            for (int gi = 0; gi < m.Spans.Count; gi++)
            {
                var sp = m.Spans[gi];
                float x0 = plot.x + sp.X0 * scale, x1 = plot.x + sp.X1 * scale;
                if (gi > 0) CompetitiveUI.GuiLine(new Vector2(x0, plot.yMin), new Vector2(x0, plot.yMax), DIVIDER, 1f);
                float segW = x1 - x0;
                string lab = segW >= 150f ? sp.LabelLong : (segW >= 34f ? sp.LabelShort : "");
                if (lab.Length > 0) GUI.Label(new Rect(x0 + 3f, plot.yMin - 2f, segW - 4f, 18f), lab, stTiny);
                GUI.Label(new Rect(x1 - 44f, plot.yMax + 2f, 44f, 18f),
                    "<color=#8FA3B8>" + SessionReportModel.Clock(sp.X1) + "</color>", stSmallR);
                if (marks)
                {
                    // Card picks: ticks on the divider, stacked by pick order.
                    for (int i = 0; i < sp.Picks.Count && i < 24; i++)
                    {
                        float ty = plot.yMin + 18f + i * 5f;
                        if (ty > plot.yMax - 12f) break;
                        Fill(new Rect(x0 + 1f, ty, 7f, 3f), sp.Picks[i].Tint);
                    }
                }
            }
            // The race's thin within-round lines first (under the rounds steps),
            // and only where they are legible: at least 24 px per round and a
            // game segment at least 90 px wide.
            bool thinLegible = p.Thin.Count > 0 && plot.height / Mathf.Max(1f, p.MaxY) >= 24f;
            for (int li = 0; thinLegible && li < p.Thin.Count; li++)
            {
                var line = p.Thin[li];
                var pts = line.Pts;
                if (pts.Count < 2 || (pts[pts.Count - 1].x - pts[0].x) * scale < 90f) continue;
                var tint = new Color(line.Tint.r, line.Tint.g, line.Tint.b, 0.55f);
                for (int i = 1; i < pts.Count; i++)
                    CompetitiveUI.GuiLine(Map(pts[i - 1], plot, scale, p.MaxY), Map(pts[i], plot, scale, p.MaxY), tint, 1f);
            }
            // Polylines: one per player per game, in the player's colour; a
            // count (rounds won) is drawn as steps.
            for (int li = 0; li < p.Lines.Count; li++)
            {
                var line = p.Lines[li];
                var pts = line.Pts;
                for (int i = 1; i < pts.Count; i++)
                {
                    var a = Map(pts[i - 1], plot, scale, p.MaxY);
                    var b = Map(pts[i], plot, scale, p.MaxY);
                    if (line.Step)
                    {
                        var corner = new Vector2(b.x, a.y);
                        CompetitiveUI.GuiLine(a, corner, line.Tint, 2.5f);
                        CompetitiveUI.GuiLine(corner, b, line.Tint, 2.5f);
                    }
                    else CompetitiveUI.GuiLine(a, b, line.Tint, 2f);
                }
            }
            // End scores of games with no point events, at each game's end.
            for (int i = 0; i < p.Dots.Count; i++)
            {
                var d = p.Dots[i];
                var c = Map(new Vector2(d.X, d.Y), plot, scale, p.MaxY);
                Fill(new Rect(c.x - 5f, c.y - 5f, 10f, 10f), d.Tint);
                GUI.Label(new Rect(c.x - 34f, c.y - 9f, 26f, 18f), d.Label, stSmallR);
            }
            if (marks)
            {
                // Deaths: dots along the bottom, one lane per player.
                for (int i = 0; i < m.Deaths.Count; i++)
                {
                    var d = m.Deaths[i];
                    float x = plot.x + Mathf.Clamp(d.X, 0f, m.TotalS) * scale;
                    float y = plot.yMax - 5f - d.Lane * 7f;
                    Fill(new Rect(x - 3f, y - 3f, 6f, 6f), d.Tint);
                }
            }
        }

        private static Vector2 Map(Vector2 pt, Rect plot, float scale, float maxY)
        {
            float x = plot.x + Mathf.Clamp(pt.x * scale, 0f, plot.width);
            float y = plot.yMax - Mathf.Clamp(pt.y / Mathf.Max(1e-3f, maxY), 0f, 1f) * plot.height;
            return new Vector2(x, y);
        }

        // -- the Totals pages (board row 30d) ---------------------------------------

        /// <summary>Set: the tiles (games, time, shortest, longest, average,
        /// final score), the game-length strip, and the score race summary.</summary>
        private static void DrawSetPage(Rect body, SessionReportModel.Model m)
        {
            const float gap = 10f, tilesH = 86f, stripH = 118f;
            DrawTiles(new Rect(body.x, body.y, body.width, tilesH), m.SetTiles);
            DrawStrip(new Rect(body.x, body.y + tilesH + gap, body.width, stripH), m);
            var race = new Rect(body.x, body.y + tilesH + stripH + 2f * gap, body.width, body.height - tilesH - stripH - 2f * gap);
            Fill(race, PANEL);
            GUI.Label(new Rect(race.x + 8f, race.y + 2f, race.width - 16f, 22f), I18n.Tr("Score race"), stBody);
            float noteH = m.RaceNote.Length > 0 ? 24f : 0f;
            if (noteH > 0f)
                GUI.Label(new Rect(race.x + 8f, race.y + 26f, race.width - 16f, 22f), m.RaceNote, stSmall);
            GUI.Label(new Rect(race.x + 8f, race.y + 28f + noteH, race.width - 16f, race.height - 32f - noteH), m.RaceLine, stWrap);
        }

        /// <summary>Players: the combat table, then cards, points and momentum.</summary>
        private static void DrawPlayersPage(Rect body, SessionReportModel.Model m)
        {
            const float gap = 10f;
            float h1 = (body.height - gap) * 0.5f;
            DrawTable(new Rect(body.x, body.y, body.width, h1), m.Combat, m.Combat.Missing);
            DrawTable(new Rect(body.x, body.y + h1 + gap, body.width, body.height - h1 - gap), m.Play, m.Play.Missing);
        }

        /// <summary>Per game: damage and kills, one bar per player per game.</summary>
        private static void DrawPerGamePage(Rect body, SessionReportModel.Model m)
        {
            const float gap = 10f;
            float h1 = (body.height - gap) * 0.5f;
            DrawBars(new Rect(body.x, body.y, body.width, h1), m.DamageBars, m);
            DrawBars(new Rect(body.x, body.y + h1 + gap, body.width, body.height - h1 - gap), m.KillsBars, m);
        }

        /// <summary>Progress: rating before / after / change, gold and XP this
        /// set, then gold and XP per game where the games recorded them.</summary>
        private static void DrawProgressPage(Rect body, SessionReportModel.Model m)
        {
            const float gap = 10f;
            float h1 = Mathf.Min(body.height * 0.45f, 60f + 28f * (m.Players.Count + 1));
            DrawTable(new Rect(body.x, body.y, body.width, h1), m.Progress, I18n.Tr("no rating, gold or XP recorded for this set"));
            float y = body.y + h1 + gap, h2 = body.height - h1 - gap, half = (body.width - gap) / 2f;
            DrawBars(new Rect(body.x, y, half, h2), m.GoldBars, m);
            DrawBars(new Rect(body.x + half + gap, y, half, h2), m.XpBars, m);
        }

        private static void DrawTiles(Rect r, List<SessionReportModel.Tile> tiles)
        {
            if (tiles.Count == 0) return;
            const float gap = 10f;
            // The final score (the last tile) gets twice a tile's width.
            float unit = (r.width - gap * (tiles.Count - 1)) / (tiles.Count + 1);
            float x = r.x;
            for (int i = 0; i < tiles.Count; i++)
            {
                float w = i == tiles.Count - 1 ? r.xMax - x : unit;
                var t = new Rect(x, r.y, w, r.height);
                Fill(t, PANEL);
                GUI.Label(new Rect(t.x + 10f, t.y + 4f, t.width - 20f, 20f), "<color=#8FA3B8>" + tiles[i].Label + "</color>", stSmall);
                GUI.Label(new Rect(t.x + 10f, t.y + 26f, t.width - 20f, 30f), tiles[i].Value, stHeader);
                if (tiles[i].Sub.Length > 0)
                    GUI.Label(new Rect(t.x + 10f, t.y + 58f, t.width - 20f, 20f), "<color=#8FA3B8>" + tiles[i].Sub + "</color>", stTiny);
                x += w + gap;
            }
        }

        /// <summary>The game-length strip: one segment per timed game, its
        /// width its share of the set's time; the shortest and longest marked.</summary>
        private static void DrawStrip(Rect r, SessionReportModel.Model m)
        {
            Fill(r, PANEL);
            GUI.Label(new Rect(r.x + 8f, r.y + 2f, r.width * 0.5f, 22f), I18n.Tr("Game lengths"), stBody);
            GUI.Label(new Rect(r.x + r.width * 0.5f, r.y + 2f, r.width * 0.5f - 8f, 22f), m.StripKey, stSmallR);
            if (m.Strip.Count == 0 || m.StripTotal <= 0f)
            {
                GUI.Label(r, "<color=#8FA3B8>" + m.StripMissing + "</color>", stCenter);
                return;
            }
            var bar = new Rect(r.x + 8f, r.y + 32f, r.width - 16f, 40f);
            float x = bar.x;
            for (int i = 0; i < m.Strip.Count; i++)
            {
                var s = m.Strip[i];
                float w = bar.width * s.Seconds / m.StripTotal;
                Color c = s.Mark == 1 ? SessionReportModel.STRIP_SHORT : s.Mark == 2 ? SessionReportModel.STRIP_LONG : STRIP_PLAIN;
                Fill(new Rect(x, bar.y, Mathf.Max(1f, w - 2f), bar.height), new Color(c.r, c.g, c.b, 0.55f));
                string lab = w >= 96f ? s.Label : (w >= 18f ? s.Short : "");
                if (lab.Length > 0) GUI.Label(new Rect(x + 4f, bar.y, w - 6f, bar.height), lab, stSmall);
                x += w;
            }
            if (m.StripNote.Length > 0)
                GUI.Label(new Rect(r.x + 8f, bar.yMax + 6f, r.width - 16f, 20f), "<color=#8FA3B8>" + m.StripNote + "</color>", stTiny);
        }

        /// <summary>A Totals table: the columns the model kept (a stat nobody
        /// recorded is not a column), one row per player.</summary>
        private static void DrawTable(Rect r, SessionReportModel.Table t, string missing)
        {
            Fill(r, PANEL);
            GUI.Label(new Rect(r.x + 8f, r.y + 2f, r.width - 16f, 22f), t.Title, stBody);
            int cols = t.Header.Count;
            if (cols == 0)
            {
                GUI.Label(r, "<color=#8FA3B8>" + missing + "</color>", stCenter);
                return;
            }
            float nameW = Mathf.Min(240f, r.width * 0.22f);
            float otherW = (r.width - nameW - 16f) / Mathf.Max(1, cols - 1);
            float rowH = 28f, y = r.y + 28f;
            for (int c = 0; c < cols; c++)
            {
                float x = r.x + 8f + (c == 0 ? 0f : nameW + (c - 1) * otherW);
                GUI.Label(new Rect(x, y, c == 0 ? nameW : otherW, rowH), "<color=#8FA3B8>" + t.Header[c] + "</color>", stCellHead);
            }
            y += rowH;
            for (int ri = 0; ri < t.Rows.Count; ri++)
            {
                if (y + rowH > r.yMax - 2f) break;
                if ((ri & 1) == 0) Fill(new Rect(r.x + 4f, y, r.width - 8f, rowH), ROW);
                var row = t.Rows[ri];
                for (int c = 0; c < cols && c < row.Count; c++)
                {
                    float x = r.x + 8f + (c == 0 ? 0f : nameW + (c - 1) * otherW);
                    GUI.Label(new Rect(x, y, c == 0 ? nameW : otherW, rowH), row[c], stCell);
                }
                y += rowH;
            }
        }

        /// <summary>Per-game grouped bars on a fixed grid: one group per game
        /// (numbered), one bar per player in the player's colour, the value
        /// above the bar where it fits.</summary>
        private static void DrawBars(Rect r, SessionReportModel.Bars b, SessionReportModel.Model m)
        {
            Fill(r, PANEL);
            GUI.Label(new Rect(r.x + 8f, r.y + 2f, r.width * 0.7f, 22f), b.Title, stBody);
            GUI.Label(new Rect(r.xMax - r.width * 0.3f - 8f, r.y + 2f, r.width * 0.3f, 22f), b.Unit, stSmallR);
            if (b.Missing != null)
            {
                GUI.Label(r, "<color=#8FA3B8>" + b.Missing + "</color>", stCenter);
                return;
            }
            var plot = new Rect(r.x + 60f, r.y + 44f, r.width - 76f, r.height - 44f - 22f);
            if (plot.width < 20f || plot.height < 10f) return;
            for (int k = 0; k <= 4; k++)
            {
                float y = plot.yMax - plot.height * k / 4f;
                CompetitiveUI.GuiLine(new Vector2(plot.xMin, y), new Vector2(plot.xMax, y), GRID, 1f);
                float v = b.MaxY * k / 4f;
                GUI.Label(new Rect(r.x + 4f, y - 10f, 52f, 20f),
                    "<color=#8FA3B8>" + v.ToString(v >= 100f ? "F0" : "0.#", INV) + "</color>", stSmallR);
            }
            int games = b.Values.Count, n = m.Players.Count;
            float groupW = plot.width / Mathf.Max(1, games);
            float barW = Mathf.Max(1f, (groupW - 6f) / Mathf.Max(1, n));
            for (int gi = 0; gi < games; gi++)
            {
                float gx = plot.x + gi * groupW + 3f;
                var row = b.Values[gi];
                for (int pi = 0; pi < n && pi < row.Length; pi++)
                {
                    if (!row[pi].HasValue) continue;
                    float hgt = Mathf.Clamp01(Mathf.Max(0f, row[pi].Value) / Mathf.Max(1e-3f, b.MaxY)) * plot.height;
                    var bar = new Rect(gx + pi * barW, plot.yMax - hgt, Mathf.Max(1f, barW - 1f), hgt);
                    Fill(bar, pi < m.Tints.Count ? m.Tints[pi] : Color.white);
                    if (barW >= 28f && b.Texts[gi][pi] != null)
                        GUI.Label(new Rect(bar.x - 6f, bar.y - 18f, barW + 12f, 18f), b.Texts[gi][pi], stTinyC);
                }
                if (groupW >= 14f)
                    GUI.Label(new Rect(gx, plot.yMax + 2f, groupW - 6f, 18f), b.Labels[gi], stTinyC);
            }
        }

        // -- SESSION-STATS-1: the "Your play" pages -------------------------------------

        // Geometry at 1080p: the set panel, the tiles, the per-game rows. Page 0
        // holds the set bar, the tiles and as many game rows as fit; the rest of
        // the rows continue on further pages (SessionReportRules.MinePageStarts,
        // executed by the client harness), none dropped.
        // FORM B: two lanes per bar (one per player), two values per tile.
        private const float MINE_SET_H = 300f, MINE_TILES_H = 230f, MINE_GAP = 10f, MINE_ROWS_HEAD = 30f, MINE_ROW_H = 120f;
        private static readonly Color BAR_TRACK = new Color(0.12f, 0.13f, 0.17f, 1f);
        // RULING-11 (i): a state's colour is never a player's colour. Active is
        // cyan; not active is a neutral light grey, brighter than the axis
        // numbers (#8FA3B8); the mark's form (full or broken) carries the state.
        // Both are held apart from every colour the report gives a player
        // (SessionReportModel.PALETTE) by test_session_stats_client.py.
        private static readonly Color BAR_ACTIVE = new Color(64f / 255f, 224f / 255f, 255f / 255f, 1f);
        private static readonly Color BAR_NOT_ACTIVE = new Color(205f / 255f, 211f / 255f, 219f / 255f, 1f);
        // RULING-17 FIX 3: the 0 mark's line through the track: a neutral mid
        // grey, darker than both press colours and brighter than the track
        // (each pair at a contrast of 3 or more, held by test_session_stats_client.py).
        private static readonly Color ZERO_MARK_LINE = new Color(96f / 255f, 108f / 255f, 126f / 255f, 1f);
        private const float TILE_HEAD_ROW_H = 20f;
        private static readonly Dictionary<string, List<string>> tileHeadRows = new Dictionary<string, List<string>>();
        private static readonly Color BAR_EDGE = new Color(0.86f, 0.52f, 0.95f, 1f);
        private static readonly Color CUT_TEXT = new Color(0.90f, 0.78f, 0.40f, 1f);
        private static readonly List<int> mineStarts = new List<int> { 0 };
        private static SessionReportModel.Model mineModel;
        private static float mineW = -1f, mineH = -1f;

        /// <summary>Measures the "Your play" pages for the current body (cached
        /// until the model or the body size changes) and sets minePages.</summary>
        private static void MeasureMinePages(Rect body, SessionReportModel.Model m)
        {
            if (ReferenceEquals(m, mineModel) && body.width == mineW && body.height == mineH) return;
            mineModel = m; mineW = body.width; mineH = body.height;
            mineStarts.Clear();
            int rows = m.Mine != null && m.Mine.Missing == null ? m.Mine.Rows.Count : 0;
            float firstUse = body.height - MINE_SET_H - MINE_TILES_H - 2f * MINE_GAP - MINE_ROWS_HEAD;
            int firstFits = Mathf.Max(0, Mathf.FloorToInt(firstUse / MINE_ROW_H));
            int nextFits = Mathf.Max(1, Mathf.FloorToInt((body.height - MINE_ROWS_HEAD) / MINE_ROW_H));
            mineStarts.AddRange(SessionReportRules.MinePageStarts(rows, firstFits, nextFits));
            minePages = Mathf.Max(1, mineStarts.Count);
        }

        /// <summary>"Your play" page `sub` (0 = the first): the set bar and the
        /// tiles on the first, then the game rows that page holds. Without
        /// `rows` (the stream, RULING-11) the set page is drawn alone.</summary>
        private static void DrawMine(Rect body, SessionReportModel.Model m, int sub, bool rows)
        {
            var y = m.Mine;
            if (y == null || y.Missing != null)
            {
                Fill(body, PANEL);
                GUI.Label(body, "<color=#8FA3B8>" + (y != null ? y.Missing : "") + "</color>", stCenter);
                return;
            }
            MeasureMinePages(body, m);
            sub = Mathf.Clamp(sub, 0, mineStarts.Count - 1);
            float top = body.y;
            if (sub == 0)
            {
                DrawMineSet(new Rect(body.x, body.y, body.width, MINE_SET_H), y);
                DrawMineTiles(new Rect(body.x, body.y + MINE_SET_H + MINE_GAP, body.width, MINE_TILES_H), y);
                top = body.y + MINE_SET_H + MINE_TILES_H + 2f * MINE_GAP;
            }
            if (!rows) return;
            int first = mineStarts[sub], end = sub + 1 < mineStarts.Count ? mineStarts[sub + 1] : y.Rows.Count;
            var panel = new Rect(body.x, top, body.width, body.yMax - top);
            if (panel.height < MINE_ROWS_HEAD) return;
            Fill(panel, PANEL);
            GUI.Label(new Rect(panel.x + 8f, panel.y + 2f, panel.width - 16f, 24f), y.RowsTitle, stBody);
            float ry = panel.y + MINE_ROWS_HEAD;
            for (int i = first; i < end && i < y.Rows.Count; i++)
            {
                if (ry + MINE_ROW_H > panel.yMax + 1f) break;
                DrawMineRow(new Rect(panel.x + 6f, ry, panel.width - 12f, MINE_ROW_H - 6f), y.Rows[i], y);
                ry += MINE_ROW_H;
            }
        }

        /// <summary>The set panel, FORM B: the page's line on what the numbers
        /// are; one lane per player on the same fixed axis (the player's name
        /// beside it, the 0 mark and its words over the first lane, the ms ticks
        /// under the last), or that lane's absence line; the key; and the three
        /// numbers with one value per player.</summary>
        private static void DrawMineSet(Rect r, SessionReportModel.Mine y)
        {
            Fill(r, PANEL);
            GUI.Label(new Rect(r.x + 8f, r.y + 2f, r.width * 0.6f, 24f), y.BarTitle, stBody);
            GUI.Label(new Rect(r.x + r.width * 0.5f, r.y + 4f, r.width * 0.5f - 8f, 20f), "<color=#8FA3B8>" + y.Unit + "</color>", stSmallR);
            GUI.Label(new Rect(r.x + 8f, r.y + 26f, r.width - 16f, 18f), "<color=#C9D4E0>" + y.Note + "</color>", stTiny);
            int n = y.Sides.Count;
            if (n == 0) return;
            float nameW = Mathf.Min(220f, r.width * 0.13f), numW = Mathf.Min(440f, r.width * 0.28f);
            float laneH = n > 1 ? 56f : 96f, laneGap = 30f, top = r.y + 76f;
            float tx = r.x + nameW + 16f, tw = r.width - nameW - 16f - numW - 40f;
            Rect last = new Rect(tx, top, tw, laneH);
            for (int i = 0; i < n; i++)
            {
                var s = y.Sides[i];
                var track = new Rect(tx, top + i * (laneH + laneGap), tw, laneH);
                last = track;
                Fill(new Rect(r.x + 8f, track.y, 3f, laneH), s.Tint);
                GUI.Label(new Rect(r.x + 16f, track.y + laneH / 2f - 10f, nameW - 8f, 20f), s.Name, stSmall);
                if (s.Set != null) DrawTimingBar(track, s.Set, s.SetLeft, s.SetRight, "", false);
                else
                {
                    Fill(track, BAR_TRACK);
                    GUI.Label(track, "<color=#8FA3B8>" + (s.SetAbsent ?? "") + "</color>", stCenter);
                }
                string under = s.BarSub + (s.CutNote.Length > 0 ? "   " + Tint(CUT_TEXT, s.CutNote) : "");
                if (under.Length > 0 && i + 1 < n)
                    GUI.Label(new Rect(track.x, track.yMax + 4f, track.width, 18f), "<color=#8FA3B8>" + under + "</color>", stTiny);
                else if (under.Length > 0)
                    GUI.Label(new Rect(track.x, track.yMax + 40f, track.width, 18f), "<color=#8FA3B8>" + under + "</color>", stSmallR);
            }
            float zx = tx + tw * (0f - SessionReportRules.BAR_LO_MS) / (SessionReportRules.BAR_HI_MS - SessionReportRules.BAR_LO_MS);
            GUI.Label(new Rect(zx - 120f, top - 26f, 240f, 20f), y.Zero, stTinyC);
            DrawBarTicks(last);
            GUI.Label(new Rect(last.x, last.yMax + 22f, last.width * 0.5f, 18f), "<color=#8FA3B8>" + y.Before + "</color>", stTiny);
            GUI.Label(new Rect(last.x + last.width * 0.5f, last.yMax + 20f, last.width * 0.5f, 18f), "<color=#8FA3B8>" + y.After + "</color>", stSmallR);
            // RULING-12 (a): the key's mark of each state is drawn by the same
            // call as the lane's mark of that state.
            float ky = r.yMax - 24f;
            DrawPressMark(tx, ky, 18f, true);
            GUI.Label(new Rect(tx + 10f, ky, 280f, 18f), "<color=#8FA3B8>" + y.KeyActive + "</color>", stTiny);
            float kx = tx + 300f;
            DrawPressMark(kx, ky, 18f, false);
            GUI.Label(new Rect(kx + 10f, ky, 320f, 18f), "<color=#8FA3B8>" + y.KeyMiss + "</color>", stTiny);
            float nx = tx + tw + 40f, ny = r.y + 54f, colW = numW / n;
            for (int k = 0; k < 3; k++)
            {
                GUI.Label(new Rect(nx, ny, numW, 18f), "<color=#8FA3B8>" + (y.SetLabels[k] ?? "") + "</color>", stSmall);
                for (int i = 0; i < n; i++)
                {
                    var s = y.Sides[i];
                    float cx = nx + i * colW;
                    Fill(new Rect(cx, ny + 22f, 3f, 24f), s.Tint);
                    GUI.Label(new Rect(cx + 8f, ny + 18f, colW - 12f, 30f), s.Set != null ? (s.SetValues[k] ?? "") : "-", stHeader);
                    if (s.Set != null && !string.IsNullOrEmpty(s.SetSubs[k]))
                        GUI.Label(new Rect(cx + 8f, ny + 46f, colW - 12f, 18f), "<color=#8FA3B8>" + s.SetSubs[k] + "</color>", stTiny);
                }
                ny += 70f;
            }
        }

        /// <summary>The ms tick labels under a bar of the fixed axis.</summary>
        private static void DrawBarTicks(Rect t)
        {
            float span = SessionReportRules.BAR_HI_MS - SessionReportRules.BAR_LO_MS;
            for (int ms = SessionReportRules.BAR_LO_MS; ms <= SessionReportRules.BAR_HI_MS; ms += 200)
            {
                float x = t.x + t.width * (ms - SessionReportRules.BAR_LO_MS) / span;
                GUI.Label(new Rect(x - 30f, t.yMax + 2f, 60f, 18f),
                    "<color=#8FA3B8>" + (ms > 0 ? "+" : "") + ms.ToString(INV) + "</color>", stTinyC);
            }
        }

        /// <summary>The bar: a dark track, a grid every 200 ms, one thin line per
        /// press that met a shot (DrawPressMark: full and cyan when the block was
        /// active at the contact; neutral grey and broken in its middle when it
        /// was not, so the form reads by shape as well as colour), the 0 mark
        /// (DrawZeroMark) and the presses beyond each end counted there, both
        /// marks painted under the press marks. No zone is shaded.</summary>
        private static void DrawTimingBar(Rect t, SessionReportRules.TimingBar b, string left, string right, string zero, bool big)
        {
            Fill(t, BAR_TRACK);
            float span = SessionReportRules.BAR_HI_MS - SessionReportRules.BAR_LO_MS;
            for (int ms = SessionReportRules.BAR_LO_MS; ms <= SessionReportRules.BAR_HI_MS; ms += 200)
            {
                float x = t.x + t.width * (ms - SessionReportRules.BAR_LO_MS) / span;
                Fill(new Rect(x, t.y, 1f, t.height), GRID);
                if (big)
                    GUI.Label(new Rect(x - 30f, t.yMax + 2f, 60f, 18f),
                        "<color=#8FA3B8>" + (ms > 0 ? "+" : "") + ms.ToString(INV) + "</color>", stTinyC);
            }
            float mid = t.y + t.height / 2f;
            // RULING-17 FIX 3: every mark is painted BEFORE the press marks, so a
            // press at the contact (or beside an edge) is never covered.
            float zx = DrawZeroMark(t, b.Zero);
            if (big && !string.IsNullOrEmpty(zero))
                GUI.Label(new Rect(zx - 120f, t.y - 28f, 240f, 20f), zero, stTinyC);
            // R22: a press beyond the range is drawn AT the edge with its own mark
            // (a wedge-shaped double tick outside the track, never one of the
            // press lines) and counted in words; none is dropped.
            if (b.Left > 0) DrawEdgeMark(t, true);
            if (b.Right > 0) DrawEdgeMark(t, false);
            for (int i = 0; i < b.X.Count; i++)
                DrawPressMark(t.x + t.width * b.X[i] - 1.5f, t.y, t.height, i < b.Act.Count && b.Act[i]);
            if (left.Length > 0) GUI.Label(new Rect(t.x + 8f, mid - 9f, 260f, 18f), "<color=#8FA3B8>" + left + "</color>", stTiny);
            if (right.Length > 0) GUI.Label(new Rect(t.xMax - 268f, mid - 9f, 260f, 18f), "<color=#8FA3B8>" + right + "</color>", stSmallR);
        }

        /// <summary>RULING-17 FIX 3: the 0 mark (the contact) of a track `t` at
        /// `zero` (0..1 along the axis), painted before the press marks: two
        /// white stubs just above and just below the track, where no press mark
        /// is ever drawn, and a 2 px line through the track in ZERO_MARK_LINE,
        /// a colour on which both press forms read (a press on it covers it;
        /// the broken form's gap shows the line, darker than the press). The
        /// mark reads with and without a press on it. Returns its x.</summary>
        private static float DrawZeroMark(Rect t, float zero)
        {
            float zx = t.x + t.width * zero;
            Fill(new Rect(zx - 2f, t.y - 6f, 4f, 6f), Color.white);
            Fill(new Rect(zx - 1f, t.y, 2f, t.height), ZERO_MARK_LINE);
            Fill(new Rect(zx - 2f, t.yMax, 4f, 6f), Color.white);
            return zx;
        }

        /// <summary>RULING-12 (a): THE one mark of a press in a box of height `h`
        /// at `y`, for the lanes and the key alike: one shape and one colour per
        /// state (SessionReportRules.PressMarkSegments gives the shape). The two
        /// state colours are read here and nowhere else.</summary>
        private static void DrawPressMark(float x, float y, float h, bool active)
        {
            Color c = active ? BAR_ACTIVE : BAR_NOT_ACTIVE;
            foreach (var s in SessionReportRules.PressMarkSegments(y, h, active))
                Fill(new Rect(x, s[0], 3f, s[1]), c);
        }

        /// <summary>RULING-11 (iii): a tile's head in at most two rows inside
        /// `w` (measured with the head's own style, cached per head and width:
        /// the model's strings are fixed, #162).</summary>
        private static List<string> TileHeadRows(string head, float w)
        {
            string key = w.ToString("F0", INV) + "\n" + head;
            List<string> rows;
            if (tileHeadRows.TryGetValue(key, out rows)) return rows;
            if (tileHeadRows.Count > 64) tileHeadRows.Clear();
            rows = SessionReportRules.HeadRows(head ?? "", s => stSmall.CalcSize(new GUIContent(s)).x, w, 2);
            tileHeadRows[key] = rows;
            return rows;
        }

        /// <summary>The mark of the presses beyond one end of the bar: three
        /// stepped ticks just outside the track's edge, in the edge colour.</summary>
        private static void DrawEdgeMark(Rect t, bool left)
        {
            for (int k = 0; k < 3; k++)
            {
                float h = t.height * (1f - 0.25f * k);
                float x = left ? t.x - 4f - 3f * k : t.xMax + 1f + 3f * k;
                Fill(new Rect(x, t.y + (t.height - h) / 2f, 2f, h), BAR_EDGE);
            }
        }

        /// <summary>The tiles: what each counts, its middle, the count behind it;
        /// the aim tile adds its summed histogram.</summary>
        private static void DrawMineTiles(Rect r, SessionReportModel.Mine y)
        {
            int sides = y.Sides.Count;
            int n = sides > 0 ? y.Sides[0].Tiles.Count : 0;
            if (n == 0) return;
            float tw = (r.width - MINE_GAP * (n - 1)) / n;
            for (int i = 0; i < n; i++)
            {
                var t = new Rect(r.x + i * (tw + MINE_GAP), r.y, tw, r.height);
                Fill(t, PANEL);
                // RULING-11 (iii): the head wraps inside its tile, two rows at most.
                var head = TileHeadRows(y.Sides[0].Tiles[i].Label, t.width - 20f);
                for (int k = 0; k < head.Count; k++)
                    GUI.Label(new Rect(t.x + 10f, t.y + 4f + k * TILE_HEAD_ROW_H, t.width - 20f, TILE_HEAD_ROW_H),
                              "<color=#8FA3B8>" + head[k] + "</color>", stSmall);
                float top = t.y + 8f + 2f * TILE_HEAD_ROW_H;
                // one value per player, each marked with the player's colour
                for (int s = 0; s < sides; s++)
                {
                    if (i >= y.Sides[s].Tiles.Count) continue;
                    var tile = y.Sides[s].Tiles[i];
                    float vy = top + s * 50f;
                    Fill(new Rect(t.x + 4f, vy + 4f, 3f, 24f), y.Sides[s].Tint);
                    GUI.Label(new Rect(t.x + 12f, vy, t.width - 22f, 30f), tile.Value, stHeader);
                    GUI.Label(new Rect(t.x + 12f, vy + 28f, t.width - 22f, 20f), "<color=#8FA3B8>" + tile.Sub + "</color>", stTiny);
                }
                if (i != 0) continue;
                // the aim tile: one histogram per player, side by side, each in its colour
                var area = new Rect(t.x + 10f, top + 4f + sides * 50f, t.width - 20f, t.yMax - top - 28f - sides * 50f);
                if (area.height < 12f) continue;
                float hw = (area.width - 8f * (sides - 1)) / Mathf.Max(1, sides);
                bool any = false;
                for (int s = 0; s < sides; s++)
                {
                    if (y.Sides[s].AimF == null) continue;
                    any = true;
                    DrawAimHist(new Rect(area.x + s * (hw + 8f), area.y, hw, area.height), y.Sides[s].AimF, y.Sides[s].Tint);
                }
                if (!any) continue;
                GUI.Label(new Rect(area.x, area.yMax + 2f, 60f, 18f), "<color=#8FA3B8>" + y.AimLo + "</color>", stTiny);
                GUI.Label(new Rect(area.x, area.yMax + 2f, area.width, 18f), "<color=#8FA3B8>" + y.AimAxis + "</color>", stTinyC);
                GUI.Label(new Rect(area.xMax - 80f, area.yMax + 2f, 80f, 18f), "<color=#8FA3B8>" + y.AimHi + "</color>", stSmallR);
            }
        }

        // RULING-16 F-A: the model gives each bar's fraction of the height (one
        // top for every player); the view only multiplies by the height.
        private static void DrawAimHist(Rect r, float[] frac, Color c)
        {
            float bw = r.width / frac.Length;
            for (int k = 0; k < frac.Length; k++)
            {
                float h = r.height * frac[k];
                if (h > 0f) Fill(new Rect(r.x + k * bw + 1f, r.yMax - h, Mathf.Max(1f, bw - 2f), h), c);
            }
        }

        /// <summary>One game's row, FORM B: its header, then one lane per player
        /// (marked with the player's colour): the bar on the set's axis or that
        /// player's absence line, and the lane's numbers and cut note.</summary>
        private static void DrawMineRow(Rect r, SessionReportModel.MineRow row, SessionReportModel.Mine y)
        {
            Fill(r, ROW);
            float headW = Mathf.Min(300f, r.width * 0.2f), numW = Mathf.Min(420f, r.width * 0.27f);
            GUI.Label(new Rect(r.x + 10f, r.y + 4f, headW, 20f), row.Header, stSmall);
            int n = row.Lanes.Count;
            if (n == 0) return;
            float laneH = (r.height - 8f - 4f * (n - 1)) / n;
            float tx = r.x + headW + 20f, tw = r.width - headW - numW - 60f;
            for (int j = 0; j < n; j++)
            {
                var lane = row.Lanes[j];
                var track = new Rect(tx, r.y + 4f + j * (laneH + 4f), tw, laneH);
                if (j < y.Sides.Count) Fill(new Rect(tx - 8f, track.y, 3f, laneH), y.Sides[j].Tint);
                if (lane.Bar != null) DrawTimingBar(track, lane.Bar, lane.Left, lane.Right, "", false);
                else GUI.Label(track, "<color=#8FA3B8>" + (lane.Absent ?? "") + "</color>", stCenter);
                string nums = lane.Numbers + (lane.CutNote.Length > 0 ? "\n" + Tint(CUT_TEXT, lane.CutNote) : "");
                if (nums.Length > 0)
                    GUI.Label(new Rect(r.xMax - numW - 10f, track.y, numW, laneH), nums, stTiny);
            }
        }

        private static string Tint(Color c, string text)
            => "<color=#" + ColorUtility.ToHtmlStringRGB(c) + ">" + text + "</color>";

        // -- builds pages (board row 30c) ------------------------------------------

        /// <summary>A measured builds block: its height and, per player
        /// column, where the column sits in the block, where each chip sits
        /// (SessionReportRules.FlowChips) and the stat lines laid out for the
        /// column's width. Measured with the styles that draw it.</summary>
        private sealed class ColLayout
        {
            public float X, Y, W, H;                 // relative to the block's inner top-left
            public readonly List<float> ChipW = new List<float>();
            public List<SessionReportRules.Pt> ChipAt = new List<SessionReportRules.Pt>();
            public float ChipsH;
            public string Stats = "";
            public float StatsH;
        }

        private sealed class BlockLayout
        {
            public readonly List<ColLayout> Cols = new List<ColLayout>();
        }

        // First block of every builds page, each block's measured height (its
        // gap included) and layout, index-aligned with m.Builds. Re-measured
        // only when the model or the body size changes; the pager, the footer
        // and the draw path all read these same numbers.
        private static readonly List<int> buildStarts = new List<int>();
        private static readonly List<float> blockH = new List<float>();
        private static readonly List<BlockLayout> blockLayouts = new List<BlockLayout>();
        private static SessionReportModel.Model measuredModel;
        private static float measuredW = -1f, measuredH = -1f;

        private const float PAGE_HEAD_H = 30f, BLOCK_GAP = 8f, BLOCK_PAD = 6f, BLOCK_HEAD_H = 26f;
        private const float COL_GAP = 12f, MIN_COL_W = 190f, NAME_H = 20f;
        private const float CHIP_H = 20f, CHIP_GAP = 4f, CHIP_ROW_GAP = 3f;

        /// <summary>Measures every game's block against the current body and
        /// packs them onto pages: as many blocks per page as fit, a block
        /// taller than a page gets one of its own, none is dropped and there
        /// is no cap (SessionReportRules.PackPages, executed by the client
        /// harness). Sets buildPages, which the pager reads.</summary>
        private static void MeasureBuildPages(Rect body, SessionReportModel.Model m)
        {
            if (ReferenceEquals(m, measuredModel) && body.width == measuredW && body.height == measuredH
                && buildStarts.Count > 0 && blockH.Count == m.Builds.Count)
                return;
            buildStarts.Clear();
            blockH.Clear();
            blockLayouts.Clear();
            measuredModel = m; measuredW = body.width; measuredH = body.height;
            if (m.BuildsMissing != null || m.Builds.Count == 0) { buildStarts.Add(0); buildPages = 1; return; }
            EnsureStyles();
            float innerW = body.width - 16f - 2f * BLOCK_PAD;
            for (int i = 0; i < m.Builds.Count; i++)
            {
                float h;
                blockLayouts.Add(MeasureBlock(m.Builds[i], innerW, out h));
                blockH.Add(h);
            }
            buildStarts.AddRange(SessionReportRules.PackPages(blockH, body.height - PAGE_HEAD_H - 4f));
            buildPages = buildStarts.Count;
        }

        /// <summary>One block: the header row, then the players' columns side
        /// by side - as many per row as the width holds at MIN_COL_W (two in
        /// 1v1, one per player in FFA until the width runs out, then a second
        /// row). `h` is the block's full height including the gap below it.</summary>
        private static BlockLayout MeasureBlock(SessionReportModel.GameBuild b, float innerW, out float h)
        {
            var lay = new BlockLayout();
            int n = b.Cols.Count;
            int perRow = Mathf.Clamp(Mathf.FloorToInt((innerW + COL_GAP) / (MIN_COL_W + COL_GAP)), 1, Mathf.Max(1, n));
            float colW = (innerW - (perRow - 1) * COL_GAP) / perRow;
            float y = BLOCK_HEAD_H, rowH = 0f;
            for (int c = 0; c < n; c++)
            {
                if (c > 0 && c % perRow == 0) { y += rowH + 6f; rowH = 0f; }
                var col = b.Cols[c];
                var cl = new ColLayout { X = (c % perRow) * (colW + COL_GAP), Y = y, W = colW };
                foreach (var chip in col.Chips) cl.ChipW.Add(ChipWidth(chip, colW));
                int rows;
                cl.ChipAt = SessionReportRules.FlowChips(cl.ChipW, colW, CHIP_GAP, out rows);
                cl.ChipsH = rows > 0 ? rows * CHIP_H + (rows - 1) * CHIP_ROW_GAP : 18f;
                if (col.StatsWire.Length > 0)
                {
                    // ~7 px per character of the 12 pt stat text: the packer puts
                    // as many stats on a line as the column holds.
                    int budget = Mathf.Max(12, Mathf.FloorToInt(colW / 7f));
                    try { cl.Stats = NativeUI.BuildStatsTipBlock(col.StatsWire, budget) ?? ""; } catch { cl.Stats = ""; }
                    if (cl.Stats.Length > 0)
                        cl.StatsH = Mathf.Ceil(stTiny.CalcHeight(new GUIContent(cl.Stats), colW)) + 2f;
                }
                cl.H = NAME_H + cl.ChipsH + (cl.StatsH > 0f ? 4f + cl.StatsH : 0f);
                rowH = Mathf.Max(rowH, cl.H);
                lay.Cols.Add(cl);
            }
            h = y + rowH + 2f * BLOCK_PAD + BLOCK_GAP;
            return lay;
        }

        /// <summary>A chip's width: its text measured with the style that
        /// draws it, plus the colour bar and padding; never wider than the
        /// column (a chip that wide takes a row of its own).</summary>
        private static float ChipWidth(SessionReportModel.Chip chip, float colW)
        {
            return Mathf.Min(colW, Mathf.Ceil(stChip.CalcSize(new GUIContent(chip.Text)).x) + 14f);
        }

        /// <summary>Builds page `sub` (0 = the first): the blocks between two
        /// measured page breaks, under a header naming the games it holds.</summary>
        private static void DrawBuilds(Rect body, SessionReportModel.Model m, int sub)
        {
            Fill(body, PANEL);
            if (m.BuildsMissing != null || m.Builds.Count == 0)
            {
                GUI.Label(body, "<color=#8FA3B8>" + (m.BuildsMissing ?? "") + "</color>", stCenter);
                return;
            }
            MeasureBuildPages(body, m);                 // cached unless the model or the body changed
            sub = Mathf.Clamp(sub, 0, buildPages - 1);
            int first = buildStarts[sub], end = sub + 1 < buildStarts.Count ? buildStarts[sub + 1] : m.Builds.Count;
            bool rolled = false;
            for (int i = first; i < end; i++) rolled |= m.Builds[i].HasRolled;
            GUI.Label(new Rect(body.x + 10f, body.y + 4f, body.width * 0.5f, 22f), m.BuildsRange(first, end - 1), stBody);
            GUI.Label(new Rect(body.x + body.width * 0.35f, body.y + 4f, body.width * 0.65f - 10f, 22f),
                rolled ? m.RolledKey + "     " + m.ChipKey : m.ChipKey, stSmallR);

            float y = body.y + PAGE_HEAD_H;
            for (int i = first; i < end; i++)
            {
                var b = m.Builds[i];
                var lay = blockLayouts[i];
                var r = new Rect(body.x + 8f, y, body.width - 16f, blockH[i] - BLOCK_GAP);
                Fill(r, ROW);
                float ix = r.x + BLOCK_PAD, iy = r.y + BLOCK_PAD, iw = r.width - 2f * BLOCK_PAD;
                GUI.Label(new Rect(ix, iy, iw - 140f, 22f), b.Header, stBody);
                if (b.Length.Length > 0)
                    GUI.Label(new Rect(ix + iw - 140f, iy, 140f, 22f), "<color=#8FA3B8>" + b.Length + "</color>", stSmallR);
                for (int c = 0; c < b.Cols.Count && c < lay.Cols.Count; c++)
                {
                    var col = b.Cols[c];
                    var cl = lay.Cols[c];
                    float cx = ix + cl.X, cy = iy + cl.Y, chipsY = cy + NAME_H;
                    GUI.Label(new Rect(cx, cy, cl.W, NAME_H), col.Name, stSmall);
                    if (col.Chips.Count == 0)
                        GUI.Label(new Rect(cx, chipsY, cl.W, 18f), "<color=#8FA3B8>" + col.Note + "</color>", stSmall);
                    for (int k = 0; k < col.Chips.Count && k < cl.ChipAt.Count; k++)
                    {
                        var at = cl.ChipAt[k];
                        DrawChip(new Rect(cx + at.X, chipsY + at.Y * (CHIP_H + CHIP_ROW_GAP), cl.ChipW[k], CHIP_H), col.Chips[k]);
                    }
                    if (cl.Stats.Length > 0)
                        GUI.Label(new Rect(cx, chipsY + cl.ChipsH + 4f, cl.W, cl.StatsH), cl.Stats, stTiny);
                }
                y += blockH[i];
            }
        }

        /// <summary>A chip: a faint fill and a bar in the card's rarity colour,
        /// the name (pre-coloured by the model) beside the bar; a rolled-out
        /// card is drawn dimmed.</summary>
        private static void DrawChip(Rect r, SessionReportModel.Chip chip)
        {
            Color t = chip.Tint;
            Fill(r, new Color(t.r, t.g, t.b, chip.Rolled ? 0.05f : 0.14f));
            Fill(new Rect(r.x, r.y, 3f, r.height), new Color(t.r, t.g, t.b, chip.Rolled ? 0.35f : 1f));
            GUI.Label(new Rect(r.x + 7f, r.y, r.width - 8f, r.height), chip.Label, stChip);
        }

        // ── primitives / styles ──────────────────────────────────────────────

        private static void Fill(Rect r, Color c)
            => GUI.DrawTexture(r, Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0f, c, 0f, 0f);

        private static void EnsureStyles()
        {
            if (stylesReady) return;
            stTitle = Mk(24, TextAnchor.MiddleLeft, FontStyle.Bold);
            stHeader = Mk(22, TextAnchor.MiddleLeft, FontStyle.Bold);
            stBody = Mk(16, TextAnchor.MiddleLeft, FontStyle.Bold);
            stSmall = Mk(14, TextAnchor.MiddleLeft, FontStyle.Bold);
            stSmallR = Mk(13, TextAnchor.MiddleRight, FontStyle.Bold);
            stTiny = Mk(12, TextAnchor.UpperLeft, FontStyle.Bold);
            // A card chip: one line, never wrapped (MiddleLeft does not wrap in Mk).
            stChip = Mk(13, TextAnchor.MiddleLeft, FontStyle.Bold);
            stTinyC = Mk(12, TextAnchor.MiddleCenter, FontStyle.Bold);
            stTinyC.wordWrap = false;
            // The score race summary: a paragraph that wraps (UpperLeft wraps in Mk).
            stWrap = Mk(15, TextAnchor.UpperLeft, FontStyle.Bold);
            stCell = Mk(15, TextAnchor.MiddleLeft, FontStyle.Bold);
            stCellHead = Mk(13, TextAnchor.MiddleLeft, FontStyle.Bold);
            stCenter = Mk(18, TextAnchor.MiddleCenter, FontStyle.Bold);
            stBtn = new GUIStyle(GUI.skin.button) { fontSize = 15, fontStyle = FontStyle.Bold, richText = false };
            stylesReady = true;
        }

        private static GUIStyle Mk(int size, TextAnchor anchor, FontStyle fs)
        {
            var st = new GUIStyle(GUI.skin.label)
            {
                fontSize = size,
                alignment = anchor,
                fontStyle = fs,
                richText = true,
                wordWrap = anchor == TextAnchor.UpperLeft || anchor == TextAnchor.MiddleCenter,
                // ROUNDS' IMGUI skin has taller metrics than the point size suggests
                // (#72): let glyphs bleed past a tight rect instead of clipping.
                clipping = TextClipping.Overflow,
            };
            st.normal.textColor = Color.white;
            return st;
        }
    }
}
