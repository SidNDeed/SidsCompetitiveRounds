using System;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>UI pass 1 (U5): the broadcast seat's lever that lists what a player
    /// would see wrong on every open surface (the F5 page with its tab, a popup, a
    /// window). It reads and writes to the log, nothing else; UiAuditRules
    /// judges. "audit-all" opens each tab and sub-tab in turn and runs it there.</summary>
    internal static class UiAudit
    {
        private static readonly string[] Locales = { "en", "es", "ru", "uk", "sv" };
        private static bool running;
        /// <summary>UI pass 1 (1B, the look: the page closed itself at its 60th second and a stop was lost in ru,
        /// uk and sv): true while an audit runs; the idle close holds the page for it (OverlayIdleClose).</summary>
        internal static bool Running => running;

        /// <summary>False: the press is not an audit. The caller has checked the
        /// identity.</summary>
        internal static bool TryLever(string want)
        {
            string word;
            bool all, langs;
            if (!UiAuditRules.Lever(want, out word, out all, out langs)) return false;
            if (!all) { Run(word); return true; }
            if (running) { Plugin.Log.LogInfo("[AUDIT] " + word + " | refused: one is under way"); return true; }
            AuditBegin(word, langs);
            return true;
        }

        // -- audit-all ------------------------------------------------------------------
        // Its steps run from AuditStep, which its own Runner's Update drives with its own timer
        // (dueAt); no iterator body calls them: the response-writer census of
        // test_settings_row_click reads an iterator method's body after its first yield as a
        // response writer, and this lever is none (the integrator's ruling on Q1, 17:34:40Z).
        // The steps, their order and their waits are those of the coroutine they replace:
        //   per language: switch to it when it is not the shown one, then 2 s of real time;
        //   open the page on tab 13 when none is open; per stop: open it, then once a frame
        //   until nothing waits to be drawn and the number of texts has stood still for 1 s
        //   (at least 1.5 s, at most 8 s of real time), read it, then one frame;
        //   at the end, or on a failure, the shown language goes back to the one before.
        // The step names are no plugin method's name: the keybind manifest tool reads names.

        private enum AuditAt { ToLanguage, ToPage, ToStop, ToSettle, ToRead, NoStep }

        private static AuditAt next = AuditAt.NoStep;
        private static float dueAt = float.PositiveInfinity;   // the timer: the real time the next step is due at
        private static int waitFrame = -1;                      // a wait never ends in the frame that began it
        private static string auditWord, auditBefore;
        private static string[] auditLocales, auditStops;
        private static int localeAt, stopAt, stopsRun, settleSeen, unopened;
        private static float settleFrom, settleStill;
        private static GameObject runner;

        private static void AuditBegin(string word, bool langs)
        {
            AuditSpawn();
            running = true;
            auditWord = word;
            auditBefore = I18n.Locale;
            auditLocales = langs ? Locales : new[] { auditBefore };
            localeAt = 0;
            stopsRun = 0;
            unopened = 0;
            waitFrame = -1;
            dueAt = float.NegativeInfinity;
            next = AuditAt.ToLanguage;
            AuditStep();   // as the coroutine's start did: the steps before the first wait run within the press
        }

        private static void AuditSpawn()
        {
            var go = new GameObject("CR_UiAudit") { hideFlags = HideFlags.HideAndDontSave };
            UnityEngine.Object.DontDestroyOnLoad(go);
            go.AddComponent<Runner>();
            runner = go;
        }

        /// <summary>The lever's driver, alive only while an audit runs: while the lever waits,
        /// its Update makes one comparison and nothing else; when the timer is due it takes the
        /// next steps. The game's scene changes destroy it (DontDestroyOnLoad does not hold
        /// across them); its OnDestroy then spawns the next one, as the plugin's persistent host
        /// respawns itself, except at application quit. The lever's state is static, so the
        /// next Runner goes on with the same step and the same timer.</summary>
        private sealed class Runner : MonoBehaviour
        {
            private void Update()
            {
                if (Time.realtimeSinceStartup < dueAt) return;
                AuditStep();
            }

            private void OnDestroy()
            {
                if (runner != gameObject) return;   // the lever's own end, or a runner it no longer holds
                runner = null;
                if (!running) return;
                // Nothing is created at application quit; the quit is read by the host's two routes.
                bool quitting = Plugin.Quitting;
                if (!quitting)
                {
                    try { quitting = UnityEngine.Application.exitCancellationToken.IsCancellationRequested; } catch { }
                }
                if (quitting) { running = false; return; }
                try
                {
                    AuditSpawn();
                    Plugin.Log.LogInfo("[AUDIT] " + auditWord + " | the runner was destroyed (a scene change); spawned again at step " + next);
                }
                catch (Exception ex)
                {
                    AuditFinish();
                    Plugin.Log.LogWarning("[AUDIT] " + auditWord + " | the runner was destroyed and not spawned again: " + ex);
                }
            }
        }

        /// <summary>The next step is due after this many seconds of real time; 0: at the next
        /// frame (the coroutine's one-frame wait). Never in the frame that began the wait.</summary>
        private static void AuditWait(float seconds)
        {
            waitFrame = Time.frameCount;
            dueAt = seconds > 0f ? Time.realtimeSinceStartup + seconds : float.NegativeInfinity;
        }

        private static void AuditStep()
        {
            if (Time.frameCount == waitFrame) return;
            try
            {
                while (true)
                {
                    switch (next)
                    {
                        case AuditAt.ToLanguage:
                            if (localeAt == auditLocales.Length)
                            {
                                Plugin.Log.LogInfo("[AUDIT] " + auditWord + " | all done: " + stopsRun + " stops, " + unopened + " not opened");
                                AuditFinish();
                                return;
                            }
                            next = AuditAt.ToPage;
                            if (auditLocales[localeAt] != I18n.Locale)
                            {
                                NativeUI.AuditLocale(auditLocales[localeAt]);
                                AuditWait(2f);
                                return;
                            }
                            break;
                        case AuditAt.ToPage:
                            if (NativeUI.AuditPage == null) NativeUI.AuditOpen("13");
                            auditStops = NativeUI.AuditStops().ToArray();
                            stopAt = 0;
                            next = AuditAt.ToStop;
                            break;
                        case AuditAt.ToStop:
                            if (stopAt == auditStops.Length) { localeAt++; next = AuditAt.ToLanguage; break; }
                            NativeUI.AuditOpen(auditStops[stopAt]);
                            // The data: at least 1.5 s, until nothing is waiting to be drawn and the
                            // number of texts has stood still for a second, at most 8 s.
                            settleFrom = Time.realtimeSinceStartup;
                            settleStill = settleFrom;
                            settleSeen = -1;
                            next = AuditAt.ToRead;
                            if (Time.realtimeSinceStartup - settleFrom < 8f) { next = AuditAt.ToSettle; AuditWait(0f); return; }
                            break;
                        case AuditAt.ToSettle:
                        {
                            int now = CountTexts();
                            if (now != settleSeen || !NativeUI.AuditSettled) { settleSeen = now; settleStill = Time.realtimeSinceStartup; }
                            next = AuditAt.ToRead;
                            if (Time.realtimeSinceStartup - settleFrom >= 1.5f && Time.realtimeSinceStartup - settleStill >= 1f) break;
                            if (Time.realtimeSinceStartup - settleFrom < 8f) { next = AuditAt.ToSettle; AuditWait(0f); return; }
                            break;
                        }
                        case AuditAt.ToRead:
                            Run(auditWord + " " + auditLocales[localeAt] + " " + auditStops[stopAt]);
                            stopsRun++;
                            stopAt++;
                            next = AuditAt.ToStop;
                            AuditWait(0f);
                            return;
                        default:
                            return;
                    }
                }
            }
            catch (Exception ex)
            {
                AuditFinish();
                UnityEngine.Debug.LogException(ex);
            }
        }

        /// <summary>The end, as the coroutine's finally was: the lever is free, the shown
        /// language goes back to the one before, the runner goes. It throws nothing.</summary>
        private static void AuditFinish()
        {
            next = AuditAt.NoStep;
            dueAt = float.PositiveInfinity;
            running = false;
            var go = runner;
            runner = null;
            try
            {
                if (I18n.Locale != auditBefore) NativeUI.AuditLocale(auditBefore);
            }
            catch (Exception ex) { UnityEngine.Debug.LogException(ex); }
            finally
            {
                if (go != null) UnityEngine.Object.Destroy(go);
            }
        }

        private static int CountTexts()
        {
            int n = 0;
            foreach (var s in Surfaces()) n += s.root.GetComponentsInChildren(UIFactory.tTMP, false).Length;
            return n;
        }

        // -- one reading ------------------------------------------------------------

        private struct Surface { internal string name; internal Transform root; internal Color back; }

        private sealed class Text
        {
            internal string path, plain;
            internal Component tmp;
            internal UiAuditRules.Box drawn, seen;
        }

        private static List<Surface> Surfaces()
        {
            var list = new List<Surface>();
            var page = NativeUI.AuditPage;
            if (page != null) list.Add(new Surface { name = "F5 tab " + NativeUI.AuditTab, root = page, back = NativeUI.AuditPageColor });
            foreach (var s in UnityEngine.Object.FindObjectsOfType<InputSurface>())
                if (page == null || !s.transform.IsChildOf(page))
                    list.Add(new Surface { name = s.name, root = s.transform, back = Color.black });
            return list;
        }

        private static void Run(string word)
        {
            var surfaces = Surfaces();
            // UI pass 1 (1B): a stop it could not open is a line of its own class, and the run's last line counts it
            if (surfaces.Count == 0) { unopened++; Plugin.Log.LogInfo("[AUDIT] " + word + " | UNOPENED | no surface is open, the stop is not read"); return; }
            foreach (var s in surfaces)
            {
                try { One(word, s); }
                catch (Exception ex) { Plugin.Log.LogWarning("[AUDIT] " + word + " | " + s.name + " | failed: " + ex); }
            }
        }

        private static void One(string word, Surface s)
        {
            int cut = 0, overlap = 0, outside = 0, dead = 0, twice = 0, faint = 0, mark = 0, disabled = 0, behind = 0;
            Camera cam = CameraOf(s.root);
            var screen = new UiAuditRules.Box(0f, 0f, Screen.width, Screen.height);
            var texts = new List<Text>();
            var same = new Dictionary<string, List<string>>();
            // UI pass 1 (1B, the look's OVERLAP class 1): the top surface's opaque box hides this surface's texts under it
            var topRoot = InputSurface.TopRoot;
            var lids = topRoot != null && topRoot != s.root ? OpaqueBoxes(topRoot) : new List<UiAuditRules.Box>();
            // F3 (CLIENT-FOLD-4-FIX1): under a surface marked as holding admin data
            // (AdminDataMark, set where each admin page is built) a text is written as
            // its length alone (UiAuditRules.Said); its path and measures stay.
            var marked = new List<string>();
            foreach (var mk in s.root.GetComponentsInChildren<AdminDataMark>(true))
                if (mk != null) marked.Add(mk.transform == s.root ? "" : Path(mk.transform, s.root));
            bool allMarked = marked.Contains("");
            Action<string, string, string, string, bool> sayAs = (kind, path, plain, numbers, admin) =>
                Plugin.Log.LogInfo(UiAuditRules.Line(word, s.name, kind, path, plain, numbers, admin || allMarked));
            Action<string, string, string, string> say = (kind, path, plain, numbers) =>
                sayAs(kind, path, plain, numbers, UiAuditRules.UnderAny(path, marked));

            foreach (Component tmp in s.root.GetComponentsInChildren(UIFactory.tTMP, false))
            {
                var b = tmp as Behaviour;
                var rt = tmp.transform as RectTransform;
                string rich = UIFactory.GetTmpText(tmp);
                string plain = GameStateWatcher.StripRichText(rich ?? "");
                if (b == null || !b.enabled || rt == null || plain.Trim().Length == 0) continue;
                Color own = Prop(tmp, "color", Color.white);
                if (own.a < 0.05f) continue;
                var t = new Text { tmp = tmp, plain = plain, path = Path(tmp.transform, s.root) };
                var box = BoxOf(rt, rt.rect, cam);
                Bounds local = Prop(tmp, "textBounds", new Bounds(Vector3.zero, Vector3.zero));
                t.drawn = local.size.x > 0f && local.size.y > 0f
                    ? BoxOf(rt, new Rect(local.min.x, local.min.y, local.size.x, local.size.y), cam) : box;

                // CUT
                int mode = Convert.ToInt32(Prop<object>(tmp, "overflowMode", 0));
                bool wraps = Prop(tmp, "enableWordWrapping", false);
                float wantW = UIFactory.MeasureTextWidth(tmp, rich), wantH = wraps ? UIFactory.MeasureTextHeight(tmp, rich, rt.rect.width) : 0f;
                bool saysSo = Prop(tmp, "isTextTruncated", false) || Prop(tmp, "isTextOverflowing", false);
                if (UiAuditRules.Cut(mode != 0, wraps, wantW, wantH, rt.rect.width, rt.rect.height, saysSo))
                {
                    cut++;
                    say("CUT", t.path, plain, "wants " + UiAuditRules.N(wantW) + "x" + UiAuditRules.N(wantH) + " has "
                        + UiAuditRules.N(rt.rect.width) + "x" + UiAuditRules.N(rt.rect.height) + " mode " + mode + (wraps ? " wraps" : "") + (saysSo ? " (its own word)" : ""));
                }

                // OUTSIDE, and what of it is to be seen
                Window(rt, s.root, cam, screen, t.drawn, out t.seen, out float by, out var window);
                if (by > 0f)
                {
                    outside++;
                    say("OUTSIDE", t.path, plain, "by " + UiAuditRules.N(by) + ": " + t.drawn.Text + " in " + window.Text);
                }
                // UI pass 1 (1B, the look's OVERLAP class 1): what the top surface's opaque box covers of a text not on it is not seen
                if (lids.Count > 0 && !tmp.transform.IsChildOf(topRoot)) foreach (var lid in lids) t.seen = UiAuditRules.Uncovered(t.seen, lid);
                if (!t.seen.Empty) texts.Add(t);

                // DOUBLE
                string key = UiAuditRules.SameText(plain);
                if (key != null)
                {
                    List<string> at;
                    if (!same.TryGetValue(key, out at)) same[key] = at = new List<string>();
                    at.Add(t.path);
                }

                // FAINT. UI pass 1 (1B, the look's Compare rows: white names after a dim mark): a colour counts as
                // FAINT where it colours a letter or a digit; a colour of marks alone is MARK, named and counted apart.
                Color back = BackOf(tmp.transform, s);
                var words = UiAuditRules.Colours(rich, true);
                double worst = double.MaxValue, worstMark = double.MaxValue;
                string worstOf = "", markOf = "";
                foreach (string hex in UiAuditRules.Colours(rich))
                {
                    Color c = own;
                    if (hex != null && !ColorUtility.TryParseHtmlString(hex, out c)) continue;
                    float r = back.r, g = back.g, bl = back.b;
                    UiAuditRules.Over(c.r, c.g, c.b, hex == null ? c.a : c.a * own.a, ref r, ref g, ref bl);
                    double con = UiAuditRules.Contrast(r, g, bl, back.r, back.g, back.b);
                    string name = hex ?? "#" + ColorUtility.ToHtmlStringRGB(c);
                    if (words.Contains(hex)) { if (con < worst) { worst = con; worstOf = name; } }
                    else if (con < worstMark) { worstMark = con; markOf = name; }
                }
                if (worst < UiAuditRules.Faint)
                {
                    faint++;
                    say("FAINT", t.path, plain, UiAuditRules.N(worst) + ": " + worstOf + " on #" + ColorUtility.ToHtmlStringRGB(back));
                }
                else if (worstMark < UiAuditRules.Faint)
                {
                    mark++;
                    say("MARK", t.path, plain, UiAuditRules.N(worstMark) + ": " + markOf + " on #" + ColorUtility.ToHtmlStringRGB(back)
                        + " (a mark: it colours no letter or digit)");
                }
            }

            // OVERLAP
            texts.Sort((a, b) => a.seen.Y0.CompareTo(b.seen.Y0));
            for (int i = 0; i < texts.Count; i++)
                for (int j = i + 1; j < texts.Count && texts[j].seen.Y0 < texts[i].seen.Y1; j++)
                {
                    float x, y;
                    if (!UiAuditRules.Cross(texts[i].seen, texts[j].seen, out x, out y)) continue;
                    overlap++;
                    string over = UiAuditRules.Said(texts[j].plain.Length > 30 ? texts[j].plain.Substring(0, 30) : texts[j].plain, UiAuditRules.UnderAny(texts[j].path, marked) || allMarked);
                    say("OVERLAP", texts[i].path + " with " + texts[j].path, texts[i].plain, UiAuditRules.N(x) + "x" + UiAuditRules.N(y) + " over \"" + over.Replace('\n', ' ') + "\"");
                }

            // DOUBLE
            foreach (var kv in same)
            {
                if (kv.Value.Count < 2) continue;
                twice++;
                bool held = false;
                foreach (string p in kv.Value) held |= UiAuditRules.UnderAny(p, marked);
                sayAs("DOUBLE", kv.Value[0] + " and " + kv.Value[1], kv.Key, kv.Value.Count + " places", held);
            }

            // DEAD
            int buttons = 0;
            var done = new HashSet<GameObject>();
            foreach (var ch in s.root.GetComponentsInChildren<ClickHandler>(false))
            {
                done.Add(ch.gameObject);
                buttons++;
                Judge(ch.transform, s, cam, screen, say, at => ch.GateAt(at), ref dead, ref outside, ref disabled, ref behind);
            }
            if (UIFactory.tButton != null)
                foreach (Component button in s.root.GetComponentsInChildren(UIFactory.tButton, false))
                {
                    if (!done.Add(button.gameObject)) continue;
                    buttons++;
                    Judge(button.transform, s, cam, screen, say, at =>
                    {
                        if (!Prop(button, "interactable", true) || !((Behaviour)button).enabled) return ClickHandler.GateDisabled;
                        var top = TopGraphicAt(s.root, at, cam);
                        return top == null || !top.IsChildOf(button.transform) ? "covered by " + (top == null ? "nothing that takes a click" : Path(top, s.root)) : null;
                    }, ref dead, ref outside, ref disabled, ref behind);
                }
            Plugin.Log.LogInfo("[AUDIT] " + word + " | " + s.name + " | end: texts " + texts.Count + " buttons " + buttons + " (" + disabled + " greyed, " + behind + " behind the top surface)"
                + " CUT " + cut + " OVERLAP " + overlap + " OUTSIDE " + outside + " DEAD " + dead + " DOUBLE " + twice + " FAINT " + faint + " MARK " + mark);
        }

        private static void Judge(Transform t, Surface s, Camera cam, UiAuditRules.Box screen, Action<string, string, string, string> say,
                                  Func<Vector3, string> gate, ref int dead, ref int outside, ref int disabled, ref int behind)
        {
            var rt = t as RectTransform;
            if (rt == null || rt.rect.width <= 0f || rt.rect.height <= 0f) return;
            var box = BoxOf(rt, rt.rect, cam);
            UiAuditRules.Box seen, window;
            float by;
            Window(rt, s.root, cam, screen, box, out seen, out by, out window);
            string path = Path(t, s.root), label = LabelOf(t);
            if (by > 0f)
            {
                outside++;
                say("OUTSIDE", path, label, "button, by " + UiAuditRules.N(by) + ": " + box.Text + " in " + window.Text);
            }
            var at = new Vector3((box.X0 + box.X1) / 2f, (box.Y0 + box.Y1) / 2f, 0f);
            if (seen.Empty || at.x < seen.X0 || at.x > seen.X1 || at.y < seen.Y0 || at.y > seen.Y1) return;   // scrolled away: its centre is not on the screen
            string why = gate(at);
            if (why == null || why == ClickHandler.GateOwnControl) return;
            if (why == ClickHandler.GateBehind && InputSurface.TopRoot != s.root) { behind++; return; }   // counted: the page under an open popup
            if (why == ClickHandler.GateDisabled) { disabled++; return; }
            dead++;
            say("DEAD", path, label, why + " at " + UiAuditRules.N(at.x) + "," + UiAuditRules.N(at.y));
        }

        // -- reading the hierarchy ----------------------------------------------------

        /// <summary>What of a rectangle its masks leave, and how far it leaves the
        /// innermost window that does not show it by scrolling.</summary>
        private static void Window(RectTransform rt, Transform root, Camera cam, UiAuditRules.Box screen, UiAuditRules.Box box,
                                   out UiAuditRules.Box seen, out float by, out UiAuditRules.Box window)
        {
            seen = box.Within(screen);
            window = screen;
            by = 0f;
            bool scrollsX = false, scrollsY = false, inList = false;
            for (var p = rt.parent; p != null; p = p.parent)
            {
                bool masks = (UIFactory.tMask != null && p.GetComponent(UIFactory.tMask) != null)
                          || (UIFactory.tRectMask2D != null && p.GetComponent(UIFactory.tRectMask2D) != null);
                if (masks)
                {
                    var w = BoxOf((RectTransform)p, ((RectTransform)p).rect, cam);
                    var scroll = UIFactory.tScrollRect != null ? p.GetComponentInParent(UIFactory.tScrollRect) : null;
                    bool sx = scroll != null && Prop(scroll, "horizontal", false), sy = scroll != null && Prop(scroll, "vertical", false);
                    float leaves = UiAuditRules.Leaves(box, w, scrollsX || sx, scrollsY || sy);
                    if (leaves > by) { by = leaves; window = w; }
                    scrollsX |= sx; scrollsY |= sy; inList = true;
                    seen = seen.Within(w);
                }
                if (p == root) break;
            }
            float off = UiAuditRules.Leaves(box, screen, scrollsX, scrollsY);
            if (off > by && !(inList && seen.Empty)) { by = off; window = screen; }
            if (inList && seen.Empty && (scrollsX || scrollsY)) by = 0f;   // scrolled away
        }

        private static Color BackOf(Transform t, Surface s)
        {
            float r = s.back.r, g = s.back.g, b = s.back.b;
            var chain = new List<Transform>();
            for (var p = t; p != null; p = p.parent) { chain.Add(p); if (p == s.root) break; }
            for (int i = chain.Count - 1; i >= 0; i--)
            {
                var img = UIFactory.tImage != null ? chain[i].GetComponent(UIFactory.tImage) as Behaviour : null;
                if (img == null || !img.enabled) continue;
                Color c = Prop(img, "color", Color.clear);
                UiAuditRules.Over(c.r, c.g, c.b, c.a, ref r, ref g, ref b);
            }
            return new Color(r, g, b, 1f);
        }

        /// <summary>UI pass 1 (1B, the look's OVERLAP class 1): the Collection page's texts read inside the Music
        /// popup's box. The boxes a surface draws opaque over what is under it, its children whose Image has the alpha
        /// of PageBackdropRules.Opaque, on the screen. What of another surface's text one of them covers is not seen.</summary>
        private static List<UiAuditRules.Box> OpaqueBoxes(Transform root)
        {
            var lids = new List<UiAuditRules.Box>();
            Camera cam = CameraOf(root);
            for (int i = 0; i < root.childCount; i++)
            {
                var rt = root.GetChild(i) as RectTransform;
                var img = rt != null && rt.gameObject.activeInHierarchy && UIFactory.tImage != null ? rt.GetComponent(UIFactory.tImage) as Behaviour : null;
                if (img == null || !img.enabled || Prop(img, "color", Color.clear).a < PageBackdropRules.Opaque) continue;
                lids.Add(BoxOf(rt, rt.rect, cam));
            }
            return lids;
        }

        private static Transform TopGraphicAt(Transform root, Vector3 at, Camera cam)
        {
            Transform top = null;
            foreach (var rt in root.GetComponentsInChildren<RectTransform>(false))
                {
                if (!ClickHandler.IsRaycastGraphic(rt)) continue;
                var b = BoxOf(rt, rt.rect, cam);
                if (at.x >= b.X0 && at.x <= b.X1 && at.y >= b.Y0 && at.y <= b.Y1) top = rt;
            }
            return top;
        }

        private static UiAuditRules.Box BoxOf(RectTransform rt, Rect local, Camera cam)
        {
            Vector3 a = rt.TransformPoint(new Vector3(local.xMin, local.yMin, 0f)), b = rt.TransformPoint(new Vector3(local.xMax, local.yMax, 0f));
            if (cam != null) { a = cam.WorldToScreenPoint(a); b = cam.WorldToScreenPoint(b); }
            return new UiAuditRules.Box(Mathf.Min(a.x, b.x), Mathf.Min(a.y, b.y), Mathf.Max(a.x, b.x), Mathf.Max(a.y, b.y));
        }

        private static Camera CameraOf(Transform t)
        {
            for (; t != null; t = t.parent)
            {
                var cc = UIFactory.tCanvas != null ? t.GetComponent(UIFactory.tCanvas) : null;
                if (cc == null) continue;
                if (Convert.ToInt32(Prop<object>(cc, "renderMode", 0)) == 0) return null;
                return Prop<Camera>(cc, "worldCamera", null) ?? Camera.main;
            }
            return null;
        }

        private static string LabelOf(Transform t)
        {
            foreach (Component tmp in t.GetComponentsInChildren(UIFactory.tTMP, false))
                return GameStateWatcher.StripRichText(UIFactory.GetTmpText(tmp) ?? "");
            return "";
        }

        private static string Path(Transform t, Transform root)
        {
            string path = t.name;
            for (var p = t.parent; p != null && t != root && p != root; p = p.parent) path = p.name + "/" + path;
            return path;
        }

        private static T Prop<T>(object of, string name, T otherwise)
        {
            try
            {
                var p = of.GetType().GetProperty(name, BindingFlags.Public | BindingFlags.Instance);
                return p != null && p.GetValue(of, null) is T v ? v : otherwise;
            }
            catch { return otherwise; }
        }
    }

    /// <summary>F3 (CLIENT-FOLD-4-FIX1): the mark "this surface holds admin data". It is
    /// added where the admin tab's panel and each admin page are built (NativeUI.Admin.cs:
    /// BuildAdminTab, BuildAdminPage); the audit writes no shown text under it.</summary>
    internal sealed class AdminDataMark : MonoBehaviour
    {
    }
}
