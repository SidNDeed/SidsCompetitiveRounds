using System;
using System.Collections.Generic;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>The Bans page's two windows (ask 2026-11-24): the details
    /// editor and the links of one ban. IMGUI over the F5 page, in the player
    /// report form's shape (PlayerReportUI): Frame, styles without rich text
    /// for other people's text, Escape, and the pointer used up behind. What a
    /// press may send, what each answer means, which editor is kept and every
    /// text shown are BanRules', which the client-rules harness executes.</summary>
    internal static class BanAdminUI
    {
        private static BanRules.BanEntry _ban;            // the ban the open window shows
        private static BanRules.DetailsEdit _edit;        // the editor, while its window is open
        private static readonly BanRules.DetailsEditors _editors = new BanRules.DetailsEditors();
        private static bool _linksOpen;
        private static BanRules.BanLinks _links;
        private static string _linksStatus = "";
        private static int _opening;                      // counts the links window's openings
        private static Vector2 _textScroll, _linksScroll;
        private static bool _clearFocus;
        private static bool _failLogged;                  // one log line a session for a throw of the windows
        private static readonly BanRules.CopyMark _copy = new BanRules.CopyMark();
        private static GUIStyle _titleStyle, _labelStyle, _noteStyle, _plainStyle, _boldStyle, _creditStyle, _areaStyle, _fieldStyle, _buttonStyle;

        internal static bool AnyOpen { get { return _edit != null || _linksOpen; } }

        /// <summary>Details of one ban. An editor of this ban that an earlier
        /// close kept (changed, or its save in flight) comes back with its
        /// text, so one ban has one editor, and Save stays closed while its
        /// save is in flight, until the answer or BanRules.LostSaveSeconds
        /// after that editor's own send (BanRules.DetailsEditors).</summary>
        internal static void OpenDetails(BanRules.BanEntry b)
        {
            if (b == null) return;
            Close();
            _ban = b;
            _clearFocus = true;
            _textScroll = Vector2.zero;
            _edit = _editors.Open(b, Time.realtimeSinceStartup);
        }

        internal static void OpenLinks(BanRules.BanEntry b)
        {
            var sid = MatchTracker.LocalSteamId;
            if (b == null || string.IsNullOrEmpty(sid)) return;
            Close();
            _ban = b;
            _clearFocus = true;
            _linksOpen = true;
            _links = null;
            _linksStatus = I18n.Tr("Loading...");
            _linksScroll = Vector2.zero;
            int mine = ++_opening;
            ApiClient.FetchBanLinks(sid, b.SteamId, (ok, resp) =>
            {
                if (mine != _opening) return;
                BanRules.BanLinks a = ok ? BanRules.ParseBanLinks(resp) : null;
                if (a != null && a.Parsed) { _links = a; _linksStatus = ""; }
                else _linksStatus = ok ? I18n.Tr("The server's answer could not be read.") : BanRules.LinksRefusal(resp);
            });
        }

        /// <summary>Every departure from the Bans page (NativeUI.ClosePageWindows:
        /// a change of tab or of admin page, the overlay's close and its rebuild
        /// and recovery) and an Escape that the overlay's rule gives to these
        /// windows (CompetitiveUI.ConsumePromptEscape) close both windows here.</summary>
        internal static void CloseWindows()
        {
            if (AnyOpen) Close();
        }

        /// <summary>Closes both windows (Escape, the page, another window, an
        /// error): the editor is kept when it is changed or its save is in
        /// flight.</summary>
        private static void Close()
        {
            _editors.Park(_edit);
            _edit = null;
            _linksOpen = false;
            _links = null;
            _opening++;
        }

        /// <summary>F1 (CLIENT-FOLD-4-FIX1): a change of identity or the loss of a flag
        /// (ApiClient.DropAuthorityData, its one caller): nothing of the page is kept.</summary>
        internal static void DropAll()
        {
            Drop();
        }

        /// <summary>The viewer is no admin any more: the kept editors, the ban
        /// and the links go, whether a window is open or not.</summary>
        private static void Drop()
        {
            _edit = null;
            _editors.Clear();
            _ban = null;
            _linksOpen = false;
            _links = null;
            _linksStatus = "";
            _opening++;
        }

        private static void Save()
        {
            var sid = MatchTracker.LocalSteamId;
            BanRules.DetailsEdit edit = _edit;
            BanRules.BanEntry entry = _ban;
            if (edit == null || string.IsNullOrEmpty(sid)) return;
            BanRules.DetailsSave save = edit.BeginSave(Time.realtimeSinceStartup);
            if (save == null) return;
            ApiClient.SaveBanDetails(sid, edit.SteamId, save, (ok, resp) =>
            {
                if (!edit.Takes(save)) return;   // the answer of a save this editor gave up on moves nothing
                bool saved = edit.Answer(ok, resp, save);
                Plugin.Log.LogInfo("[ADMIN] ban details " + (saved ? "OK" : "FAIL (HTTP " + BanRules.StatusOf(resp) + ")"));
                if (!saved || !ApiClient.IsAdmin) return;
                // What was saved goes into the row's entry now (the one the
                // window opened from and the list's current one); the list is
                // then read again.
                BanRules.DetailsAnswer a = BanRules.ParseDetailsAnswer(resp);
                BanRules.ApplySaved(entry, save, a);
                var list = ApiClient.CachedBannedUsers;
                if (list != null)
                    foreach (var row in list)
                        if (row != null && row.rec != null && !ReferenceEquals(row.rec, entry) && row.steam_id == edit.SteamId)
                            BanRules.ApplySaved(row.rec, save, a);
                NativeUI.MarkDirty();
                ApiClient.FollowUp(AuthorityNeed.Admin, nowId => ApiClient.FetchBannedUsers(nowId));
            });
        }

        // ---- drawing -------------------------------------------------------------

        private static void EnsureStyles()
        {
            if (_titleStyle != null) return;
            // The titles wrap and are measured: a kept name of 64 characters, or
            // the word with the id, may need a second line.
            _titleStyle = new GUIStyle(GUI.skin.label)
            { fontSize = 18, fontStyle = FontStyle.Bold, richText = false, wordWrap = true, alignment = TextAnchor.UpperLeft };
            _titleStyle.normal.textColor = new Color(1f, 0.9f, 0.5f);
            _labelStyle = new GUIStyle(GUI.skin.label) { fontSize = 13, fontStyle = FontStyle.Bold, richText = false };
            _noteStyle = new GUIStyle(GUI.skin.label) { fontSize = 13, richText = false, wordWrap = true, alignment = TextAnchor.UpperLeft };
            _noteStyle.normal.textColor = new Color(0.72f, 0.74f, 0.78f);
            _plainStyle = new GUIStyle(GUI.skin.label) { fontSize = 13, richText = false, wordWrap = true, alignment = TextAnchor.UpperLeft };
            _boldStyle = new GUIStyle(_plainStyle) { fontStyle = FontStyle.Bold };
            _creditStyle = new GUIStyle(_noteStyle) { fontSize = 10 };
            _areaStyle = new GUIStyle(GUI.skin.textArea) { fontSize = 13, wordWrap = true, richText = false };
            _fieldStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, richText = false };
            _buttonStyle = new GUIStyle(GUI.skin.button) { fontSize = 13 };
        }

        private static void Frame(float x, float y, float w, float h)
        {
            GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, 0.45f), 0, 0);
            GUI.DrawTexture(new Rect(x - 10, y - 10, w + 20, h + 20), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0.07f, 0.08f, 0.11f, PageBackdropRules.Opaque), 0, 0);
            GUI.DrawTexture(new Rect(x - 10, y - 10, w + 20, 1), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(1f, 1f, 1f, 0.4f), 0, 0);
        }

        /// <summary>A text's height at a width, as the style draws it.</summary>
        private static float Height(GUIStyle style, string text, float w)
        {
            return string.IsNullOrEmpty(text) ? 0f : style.CalcHeight(new GUIContent(text), w);
        }

        /// <summary>Called from CompetitiveUI.DrawUI, before the page's own
        /// IMGUI (hidden meanwhile) and before the player report form, inside
        /// one guard with UseUpPointerBehind (Failed).</summary>
        internal static void Draw()
        {
            // The role first: when the viewer is no admin any more, nothing of
            // the page is kept, whether a window is open or not.
            if (!ApiClient.IsAdmin)
            {
                if (AnyOpen || _ban != null || _editors.Kept > 0) Drop();
                return;
            }
            if (!AnyOpen) return;
            if (!NativeUI.IsOpen) { Close(); return; }
            EnsureStyles();
            if (_clearFocus) { _clearFocus = false; GUIUtility.keyboardControl = 0; }
            // A real Escape is taken in NativeUI.Tick (Update, before this draw) by
            // the overlay's one rule (OverlayRules.EscapeCloses, through
            // CompetitiveUI.ConsumePromptEscape), which closes the topmost surface
            // alone; this branch does nothing in a frame whose Escape was taken there
            // (M5), so a surface over these windows never closes them with it.
            var ev = Event.current;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame) { Close(); ev.Use(); return; }
            if (_edit != null) DrawEditor();
            else DrawLinks();
        }

        /// <summary>CompetitiveUI's guard around Draw and UseUpPointerBehind:
        /// a throw closes both windows (the editor kept as on Escape), sets
        /// GUI.enabled back, and writes one log line a session; the rest of
        /// the frame goes on.</summary>
        internal static void Failed(Exception ex)
        {
            try { Close(); }
            catch { _edit = null; _linksOpen = false; _links = null; }
            GUI.enabled = true;
            if (_failLogged) return;
            _failLogged = true;
            Plugin.Log.LogWarning("[ADMIN] a ban window closed after an error: "
                                  + (ex == null ? "(none)" : ex.GetType().Name));   // M1 (FIX2): the type, never the text
        }

        /// <summary>The windows' IMGUI backdrop: a mouse or wheel event their
        /// controls left unused ends here.</summary>
        internal static void UseUpPointerBehind()
        {
            if (!AnyOpen) return;
            var ev = Event.current;
            if (ev == null) return;
            switch (ev.type)
            {
                case EventType.MouseDown:
                case EventType.MouseUp:
                case EventType.MouseDrag:
                case EventType.ScrollWheel:
                case EventType.ContextClick:
                    ev.Use();
                    break;
            }
        }

        private static void DrawEditor()
        {
            BanRules.DetailsEdit e = _edit;
            e.GiveUp(Time.realtimeSinceStartup);
            bool free = !e.InFlight;
            float w = Mathf.Min(760f, Screen.width - 60f);
            string title = I18n.TrF("Details of the ban: {0}", BanRules.Who(_ban, NativeUI.AdminWhole));
            string note = I18n.Tr("This account has no live name. Write the name it is known by; it is kept with the ban.");
            string closed = e.Closed();
            string line = string.IsNullOrEmpty(closed) ? e.Status : closed;
            // Every text is measured at the window's width, and what stands
            // under it moves by its height.
            float titleH = Mathf.Max(28f, Height(_titleStyle, title, w));
            float noteH = e.NameShown ? Height(_noteStyle, note, w) : 0f;
            float lineH = Height(_plainStyle, line, w);
            const float box = 230f;
            float h = titleH + 6f + (e.NameShown ? 20f + noteH + 30f : 0f) + 22f + box + 8f + lineH + 8f + 32f;
            float x = (Screen.width - w) / 2f, y = Mathf.Max(10f, (Screen.height - h) / 2f);
            Frame(x, y, w, h);
            GUI.Label(new Rect(x, y, w, titleH), title, _titleStyle);
            float cy = y + titleH + 6f;
            if (e.NameShown)
            {
                GUI.Label(new Rect(x, cy, w, 20), I18n.Tr("Name"), _labelStyle);
                cy += 20;
                GUI.Label(new Rect(x, cy, w, noteH), note, _noteStyle);
                cy += noteH;
                GUI.enabled = free;
                e.Name = GUI.TextField(new Rect(x, cy, w, 24), e.Name ?? "", BanRules.FieldCap(BanRules.NameMax), _fieldStyle);
                GUI.enabled = true;
                cy += 30;
            }
            GUI.Label(new Rect(x, cy, w, 20), I18n.Tr("Details"), _labelStyle);
            string count = I18n.TrF("{0} of {1} characters", BanRules.CodePoints(e.Details), BanRules.DetailsMax);
            float cw = _labelStyle.CalcSize(new GUIContent(count)).x;
            GUI.Label(new Rect(x + w - cw, cy, cw, 20), count, _labelStyle);
            cy += 22;
            float areaH = Mathf.Max(box, _areaStyle.CalcHeight(new GUIContent(e.Details ?? ""), w - 20) + 8f);
            _textScroll = GUI.BeginScrollView(new Rect(x, cy, w, box), _textScroll, new Rect(0, 0, w - 20, areaH));
            try
            {
                GUI.enabled = free;
                // IMGUI cuts a longer text without a word; at FieldCap a cut text
                // still reads over the limit, and Closed() says so.
                e.Details = GUI.TextArea(new Rect(0, 0, w - 20, areaH), e.Details ?? "", BanRules.FieldCap(BanRules.DetailsMax), _areaStyle);
            }
            finally { GUI.EndScrollView(); }
            GUI.enabled = true;
            cy += box + 8f;
            if (lineH > 0f)
            {
                var prev = GUI.color;
                GUI.color = string.IsNullOrEmpty(closed) && e.Good ? new Color(0.7f, 1f, 0.7f) : new Color(1f, 0.65f, 0.55f);
                try { GUI.Label(new Rect(x, cy, w, lineH), line, _plainStyle); }
                finally { GUI.color = prev; }
            }
            float by = y + h - 32f;
            closed = e.Closed();
            GUI.enabled = free && closed == null;
            if (GUI.Button(new Rect(x, by, 140, 28), I18n.Tr("Save"), _buttonStyle) && ClickGuard.Claim("cr_bandetails_save"))
                Save();
            GUI.enabled = true;
            // The one control that drops typed text: its word says so
            // (DetailsEdit.CancelWord); with a save in flight it closes and keeps.
            string second = e.CancelWord();
            float sw = Mathf.Max(140f, _buttonStyle.CalcSize(new GUIContent(second)).x + 20f);
            if (GUI.Button(new Rect(x + w - sw, by, sw, 28), second, _buttonStyle) && ClickGuard.Claim("cr_bandetails_cancel"))
            {
                _editors.Discard(e);
                _edit = null;
            }
        }

        private static float Text(float y, float w, string text, GUIStyle style)
        {
            float h = style.CalcHeight(new GUIContent(text), w);
            GUI.Label(new Rect(0, y, w, h), text, style);
            return y + h + 2f;
        }

        private static float Measure(float y, float w, string text, GUIStyle style)
        {
            return y + style.CalcHeight(new GUIContent(text), w) + 2f;
        }

        private static void DrawLinks()
        {
            float w = Mathf.Min(900f, Screen.width - 60f), h = Mathf.Min(620f, Screen.height - 60f);
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            string title = I18n.TrF("Links of the banned account: {0}", BanRules.Who(_ban, NativeUI.AdminWhole));
            string note = BanRules.LinkNote();
            // The title and the note are measured; the list below starts under them.
            float titleH = Mathf.Max(28f, Height(_titleStyle, title, w));
            float noteH = Height(_noteStyle, note, w);
            Frame(x, y, w, h);
            GUI.Label(new Rect(x, y, w, titleH), title, _titleStyle);
            GUI.Label(new Rect(x, y + titleH + 2f, w, noteH), note, _noteStyle);
            float top = y + titleH + 2f + noteH + 4f, boxH = Mathf.Max(40f, y + h - 42f - top), iw = w - 24f;
            if (_links == null)
                GUI.Label(new Rect(x, top, w, boxH), _linksStatus, _plainStyle);
            else
            {
                float ch = LinksBody(iw, false);
                _linksScroll = GUI.BeginScrollView(new Rect(x, top, w, boxH), _linksScroll, new Rect(0, 0, iw, ch));
                try { LinksBody(iw, true); }
                finally { GUI.EndScrollView(); }
            }
            if (GUI.Button(new Rect(x + w - 140, y + h - 32f, 140, 28), I18n.Tr("Close"), _buttonStyle) && ClickGuard.Claim("cr_banlinks_close"))
                Close();
        }

        /// <summary>The list's content: drawn, or only measured (the scroll
        /// view's height comes from the same walk).</summary>
        private static float LinksBody(float w, bool draw)
        {
            Func<float, string, GUIStyle, float> put = (cy, text, style) =>
                draw ? Text(cy, w, text, style) : Measure(cy, w, text, style);
            BanRules.BanLinks a = _links;
            float y = 0f;
            string off = BanRules.RecordingOffLine(a);
            if (off.Length > 0) y = put(y, off, _noteStyle) + 6f;
            y = put(y, I18n.Tr("Regions"), _boldStyle);
            if (a.Regions.Count == 0) y = put(y, BanRules.EmptyLinksText(a), _plainStyle);
            foreach (BanRules.BanRegion g in a.Regions)
                y = put(y, BanRules.RegionRowText(g, NativeUI.AdminWhole, NativeUI.AdminDate), _plainStyle);
            string credit = BanRules.RegionCreditLine(a);
            if (credit.Length > 0) y = put(y, credit, _creditStyle);
            y += 10f;
            y = put(y, I18n.Tr("Linked accounts"), _boldStyle);
            if (a.Links.Count == 0) y = put(y, BanRules.EmptyLinksText(a), _plainStyle);
            foreach (BanRules.BanLink l in a.Links)
            {
                y = put(y, BanRules.LinkName(l, NativeUI.AdminWhole), _boldStyle);
                if (draw)
                {
                    float now = Time.realtimeSinceStartup;
                    string id = I18n.TrF("Steam ID: {0}", l.SteamId);
                    float idW = _plainStyle.CalcSize(new GUIContent(id)).x + 10f;
                    GUI.Label(new Rect(0, y + 2, idW, 22), id, _plainStyle);
                    if (l.SteamId.Length > 0 && GUI.Button(new Rect(idW, y, 120, 24), _copy.Label(l.SteamId, now), _buttonStyle)
                        && ClickGuard.Claim("cr_banlinks_copy_" + l.SteamId))
                        _copy.Press(l.SteamId, now, s => GUIUtility.systemCopyBuffer = s);
                }
                y += 26f;
                y = put(y, BanRules.LinkRowText(l, NativeUI.AdminWhole, NativeUI.AdminDate), _plainStyle) + 6f;
            }
            string more = BanRules.LinksCountText(a);
            if (more.Length > 0) y = put(y, more, _noteStyle);
            return y;
        }
    }
}
