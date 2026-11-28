using System;
using System.Collections.Generic;
using System.Globalization;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>Ask 14: the player report form (the flag icon of the utility
    /// strip) and the admins' viewer (Admin > Queues > Player Reports...).
    /// IMGUI, on the bug form's pattern. This file draws and carries; what a
    /// press may send and what each answer closes are PlayerReportRules',
    /// which the client-rules harness executes.
    ///
    /// Three things hold in every draw: a name, a detail or a log line is
    /// another person's text and is drawn through PlayerReportRules.Plain or a
    /// style without rich text; every word the mod writes goes through
    /// I18n.Tr; and nothing is sent except by a press that
    /// PlayerReportRules.Check allowed.</summary>
    internal static class PlayerReportUI
    {
        // ---- the form ------------------------------------------------------------

        private static bool _open;
        /// <summary>What answers closed, for this run of the game (never cleared).</summary>
        private static readonly PlayerReportRules.FormState _state = new PlayerReportRules.FormState();
        private static PlayerReportRules.ListState _list = PlayerReportRules.ListState.Loading;
        private static List<PlayerReportRules.Game> _games = new List<PlayerReportRules.Game>();
        private static int _opening;                 // counts the form's openings
        private static PlayerReportRules.Game _game;
        private static PlayerReportRules.Other _other;
        private static string _reason = "";
        private static string _details = "";
        private static bool _withLog = true;         // ticked at first, as the bug form's box is
        private static bool _sending;
        private static string _status = "";          // what the last answer said, translated
        private static bool _statusGood;
        private static Vector2 _detailsScroll;
        private static GUIStyle _titleStyle, _labelStyle, _noteStyle, _plainStyle, _areaStyle, _fieldStyle, _buttonStyle,
                                _pickedStyle, _selectStyle, _tickStyle, _rowStyle, _rowDimStyle, _logStyle;

        internal static bool AnyOpen { get { return _open || _adminOpen; } }
        internal static bool FormOpen { get { return _open; } }
        internal static bool ViewerOpen { get { return _adminOpen; } }

        /// <summary>M5 (CLIENT-FOLD-4-FIX2): the form's Escape, which the overlay's one
        /// rule gives it when nothing it opened stands over it
        /// (CompetitiveUI.ConsumePromptEscape).</summary>
        internal static void CloseForm()
        {
            _open = false;
        }

        /// <summary>M5 (CLIENT-FOLD-4-FIX2): one Escape in the viewer steps back once
        /// (OverlayRules.ViewerEscapeStep): the log, then the question, then the
        /// viewer. The overlay's one rule calls it (CompetitiveUI.ConsumePromptEscape).</summary>
        internal static void EscapeStep()
        {
            switch (OverlayRules.ViewerEscapeStep(_logFor != null, _confirm.Length > 0))
            {
                case ViewerStep.Log: _logFor = null; _logLines = null; break;
                case ViewerStep.Question: _confirm = ""; break;
                default: _adminOpen = false; break;
            }
        }

        // ---- over the page (client fold fix 1, M4) -----------------------------------
        //
        // Both screens are IMGUI with no uGUI backdrop, drawn by CompetitiveUI
        // before the page's own IMGUI. While either is open the page block is
        // hidden (CompetitiveUI.PageImguiHidden reads AnyOpen); on top of that a
        // page field that held the keyboard keeps nothing (its focus is cleared
        // on the first frame drawn after an opening), and every pointer event the
        // screens' own controls left unused ends here, so nothing IMGUI drawn
        // after them takes it - except the list picker and the log preview the
        // form opens, which draw after it and own the mouse while they are up.
        // Never the EventSystem, never the main menu's raycaster.
        private static bool _clearFocus;

        private static void ClearPageFocus()
        {
            if (!_clearFocus) return;
            _clearFocus = false;
            GUIUtility.keyboardControl = 0;
        }

        /// <summary>Called by CompetitiveUI.DrawUI right after Draw and DrawAdmin:
        /// the screens' IMGUI backdrop. A mouse or wheel event that is still
        /// unused is used up here.</summary>
        internal static void UseUpPointerBehind()
        {
            if (!AnyOpen) return;
            if (CompetitiveUI.ArtistPromptOpen || CompetitiveUI.LogViewerOpen) return;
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

        private static string SessionKeyNow()
        {
            return MarkOf(ApiClient.SessionTokenToStamp());
        }

        /// <summary>The mark of a token ("" = none), the one place the form
        /// makes it: from the token a request would carry now (SessionKeyNow;
        /// "" while the transport withholds it), and from the one a request
        /// carried as its transport stamped it, which a refresh while the body
        /// was built or the read was held makes newer (ask 14 R1 H1). Both are
        /// what a request carries, so a 401 closes Send for the sign-in the
        /// next press would send.</summary>
        private static string MarkOf(string token)
        {
            return PlayerReportRules.SessionKey(token);
        }

        /// <summary>Opens the form and asks once for the caller's games, when
        /// the rules allow the question. An answer to an earlier opening closes
        /// only the sign-in its own GET carried (ApplyLateList) and is otherwise
        /// dropped: the run's close is the newer opening's answer to make.</summary>
        internal static void Open()
        {
            _open = true;
            _clearFocus = true;
            if (!_sending)
            {
                _game = null; _other = null; _reason = ""; _details = ""; _status = "";
            }
            _games = new List<PlayerReportRules.Game>();
            string key = SessionKeyNow();
            _list = PlayerReportRules.BeforeList(_state, key);
            int mine = ++_opening;
            if (_list != PlayerReportRules.ListState.Loading) return;
            int accepted = _state.Accepted;
            ApiClient.FetchReportableGames((status, code, games, remaining, carried) =>
            {
                // A refusal closes the sign-in the GET carried; key stands in
                // only when nothing went out, and such an answer closes none.
                string mark = carried == null ? key : MarkOf(carried);
                if (mine != _opening) { PlayerReportRules.ApplyLateList(_state, status, mark); return; }
                PlayerReportRules.ListState answered = PlayerReportRules.ApplyList(_state, status, code, mark);
                if (status == 200) PlayerReportRules.NoteRemaining(_state, remaining, accepted);
                _list = answered;
                if (answered == PlayerReportRules.ListState.Loaded && games != null) _games = games;
            });
        }

        private static void EnsureStyles()
        {
            if (_titleStyle != null) return;
            _titleStyle = new GUIStyle(GUI.skin.label)
            { fontSize = 19, fontStyle = FontStyle.Bold, richText = true, alignment = TextAnchor.MiddleLeft };
            _labelStyle = new GUIStyle(GUI.skin.label) { fontSize = 13, richText = true };
            _plainStyle = new GUIStyle(GUI.skin.label) { fontSize = 13, richText = false, wordWrap = true, alignment = TextAnchor.UpperLeft };
            _areaStyle = new GUIStyle(GUI.skin.textArea) { fontSize = 13, wordWrap = true, richText = false };
            _buttonStyle = new GUIStyle(GUI.skin.button) { fontSize = 13 };
            _selectStyle = new GUIStyle(GUI.skin.button) { fontSize = 13, richText = false, alignment = TextAnchor.MiddleLeft };
            _noteStyle = new GUIStyle(_labelStyle) { wordWrap = true, alignment = TextAnchor.UpperLeft };
            _fieldStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, richText = false };
            _tickStyle = new GUIStyle(GUI.skin.label)
            { fontSize = 16, fontStyle = FontStyle.Bold, richText = false, alignment = TextAnchor.MiddleCenter };
            _rowStyle = new GUIStyle(GUI.skin.label) { fontSize = 13, richText = false, wordWrap = false };
            _rowDimStyle = new GUIStyle(_rowStyle) { fontSize = 12 };
            _rowDimStyle.normal.textColor = new Color(0.7f, 0.72f, 0.76f);
            _logStyle = new GUIStyle(GUI.skin.label)
            { fontSize = 12, richText = false, wordWrap = false, alignment = TextAnchor.UpperLeft };
            _pickedStyle = new GUIStyle(GUI.skin.button) { fontSize = 13, fontStyle = FontStyle.Bold };
            _pickedStyle.normal.background = Texture2D.whiteTexture; _pickedStyle.normal.textColor = Color.black;
            _pickedStyle.hover.background = Texture2D.whiteTexture; _pickedStyle.hover.textColor = Color.black;
            _pickedStyle.active.background = Texture2D.whiteTexture; _pickedStyle.active.textColor = Color.black;
        }

        // ---- label boxes (fold fix 1, F3) -----------------------------------------
        //
        // A style cuts its text at its own padding, so a label's box must hold one
        // line AND the padding: the skin's label has 3 px over and under, which at 13 px
        // makes 21, at 12 px 20. The style itself is asked, once; a box is never lower.
        private static readonly Dictionary<GUIStyle, float> _lineH = new Dictionary<GUIStyle, float>();

        /// <summary>The height a one-line box of at least h needs in this style.</summary>
        internal static float LabelH(float h, GUIStyle style)
        {
            float own;
            if (!_lineH.TryGetValue(style, out own))
            {
                own = Mathf.Ceil(style.CalcHeight(new GUIContent("x"), 4096f));
                _lineH[style] = own;
            }
            return Mathf.Max(h, own);
        }

        private static Rect LabelBox(float x, float y, float w, float h, GUIStyle style)
        {
            return new Rect(x, y, w, LabelH(h, style));
        }

        /// <summary>A game's end in the player's own time and date order.</summary>
        private static string When(string stamp)
        {
            DateTime utc;
            if (!PlayerReportRules.TryParseUtc(stamp, out utc)) return "";
            DateTime local = utc.ToLocalTime();
            return DateFmt.Short(local) + " " + local.ToString("HH:mm", CultureInfo.InvariantCulture);
        }

        // Each selector is a wide button showing the current choice; a press
        // opens the mod's list picker. The picker draws after this form, so it
        // is on top, and Draw leaves Escape and every control to it meanwhile.

        private static void PickGame()
        {
            int n = _games.Count;
            if (n == 0) return;
            var names = new string[n];
            var ids = new string[n];
            for (int i = 0; i < n; i++)
            {
                names[i] = PlayerReportRules.GameLabel(_games[i], When(_games[i].EndedAt));
                ids[i] = PlayerReportRules.GameKey(_games[i]);
            }
            CompetitiveUI.OpenArtistPicker(I18n.Tr("Choose a game"), names, ids, picked =>
            {
                foreach (PlayerReportRules.Game g in _games)
                {
                    if (PlayerReportRules.GameKey(g) != picked) continue;
                    if (!ReferenceEquals(g, _game))
                    {
                        _game = g;
                        _other = g.Others.Length == 1 ? g.Others[0] : null;   // one other player: nothing to choose
                        _status = "";
                    }
                    break;
                }
            }, actionLabel: I18n.Tr("Select"), showClear: false, itemNoun: "",
               selectedId: _game == null ? null : PlayerReportRules.GameKey(_game), showIds: false);
        }

        private static void PickPlayer()
        {
            PlayerReportRules.Game g = _game;
            if (g == null || g.Others.Length == 0) return;
            var names = new string[g.Others.Length];
            var ids = new string[g.Others.Length];
            for (int i = 0; i < g.Others.Length; i++)
            {
                names[i] = PlayerReportRules.OtherLabel(_state, g, g.Others[i]);
                ids[i] = g.Others[i].SteamId;
            }
            CompetitiveUI.OpenArtistPicker(I18n.Tr("Choose a player"), names, ids, picked =>
            {
                if (!ReferenceEquals(g, _game)) return;
                foreach (PlayerReportRules.Other o in g.Others)
                    if (o.SteamId == picked) { _other = o; _status = ""; break; }
            }, actionLabel: I18n.Tr("Select"), showClear: false, itemNoun: "",
               selectedId: _other == null ? null : _other.SteamId, showIds: false);
        }

        private static void PickReason()
        {
            int n = PlayerReportRules.ReasonCodes.Length;
            var names = new string[n];
            for (int i = 0; i < n; i++) names[i] = PlayerReportRules.ReasonText(i);
            CompetitiveUI.OpenArtistPicker(I18n.Tr("Choose a reason"), names, PlayerReportRules.ReasonCodes, picked =>
            {
                if (Array.IndexOf(PlayerReportRules.ReasonCodes, picked) >= 0) { _reason = picked; _status = ""; }
            }, actionLabel: I18n.Tr("Select"), showClear: false, itemNoun: "",
               selectedId: _reason.Length == 0 ? null : _reason, showIds: false);
        }

        private static void Frame(float x, float y, float w, float h, float dim)
        {
            GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, dim), 0, 0);
            GUI.DrawTexture(new Rect(x - 10, y - 10, w + 20, h + 20), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0.07f, 0.08f, 0.11f, PageBackdropRules.Opaque), 0, 0);
            GUI.DrawTexture(new Rect(x - 10, y - 10, w + 20, 1), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(1f, 1f, 1f, 0.4f), 0, 0);
        }

        /// <summary>The bug form's hand-drawn tick box: a filled square, its
        /// four edges and an X.</summary>
        private static void TickBox(Rect box, bool on)
        {
            Color fill = on ? new Color(0.25f, 0.7f, 0.3f, 0.95f) : new Color(0.18f, 0.18f, 0.22f, 0.95f);
            GUI.DrawTexture(box, Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, fill, 0, 0);
            GUI.DrawTexture(new Rect(box.x, box.y, box.width, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, Color.white, 0, 0);
            GUI.DrawTexture(new Rect(box.x, box.y + box.height - 1, box.width, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, Color.white, 0, 0);
            GUI.DrawTexture(new Rect(box.x, box.y, 1, box.height), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, Color.white, 0, 0);
            GUI.DrawTexture(new Rect(box.x + box.width - 1, box.y, 1, box.height), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, Color.white, 0, 0);
            float tickH = LabelH(box.height, _tickStyle);
            if (on) GUI.Label(new Rect(box.x, box.y - (tickH - box.height) / 2f, box.width, tickH), "X", _tickStyle);
        }

        /// <summary>The form. Called from CompetitiveUI.DrawUI ahead of the
        /// list picker and the log preview, which therefore draw on top.</summary>
        internal static void Draw()
        {
            if (!_open) return;
            if (!NativeUI.IsOpen) { _open = false; return; }
            EnsureStyles();
            ClearPageFocus();

            // A picker or the log preview is up: it owns Escape and the mouse. A real
            // Escape is decided in NativeUI.Tick by the overlay's one rule (M5), so
            // this branch does nothing in a frame whose Escape was taken there.
            bool covered = CompetitiveUI.ArtistPromptOpen || CompetitiveUI.LogViewerOpen;
            var ev = Event.current;
            if (!covered && ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            { CloseForm(); ev.Use(); return; }

            float w = 680, h = 470;
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            Frame(x, y, w, h, 0.45f);

            GUI.Label(LabelBox(x, y, w, 28, _titleStyle), "<color=#FFE580>" + I18n.Tr("Report a Player") + "</color>", _titleStyle);
            GUI.Label(LabelBox(x, y + 30, w, 22, _noteStyle),
                      "<color=#AAAAAA>" + I18n.Tr("Reports go to the mod team. Pick the game, the player and a reason.") + "</color>",
                      _noteStyle);

            string key = SessionKeyNow();
            bool loaded = _list == PlayerReportRules.ListState.Loaded;
            bool free = !covered && !_sending;
            const float fieldX = 110f;

            GUI.Label(LabelBox(x, y + 62, fieldX, 22, _labelStyle), "<b>" + I18n.Tr("Game:") + "</b>", _labelStyle);
            GUI.enabled = free && loaded && _games.Count > 0;
            if (GUI.Button(new Rect(x + fieldX, y + 58, w - fieldX, 28),
                           _game == null ? I18n.Tr("Choose a game") : PlayerReportRules.GameLabel(_game, When(_game.EndedAt)),
                           _selectStyle))
                PickGame();

            GUI.enabled = true;
            GUI.Label(LabelBox(x, y + 98, fieldX, 22, _labelStyle), "<b>" + I18n.Tr("Player:") + "</b>", _labelStyle);
            GUI.enabled = free && loaded && _game != null;
            if (GUI.Button(new Rect(x + fieldX, y + 94, w - fieldX, 28),
                           _other == null ? I18n.Tr("Choose a player") : PlayerReportRules.OtherLabel(_state, _game, _other),
                           _selectStyle))
                PickPlayer();

            GUI.enabled = true;
            GUI.Label(LabelBox(x, y + 134, fieldX, 22, _labelStyle), "<b>" + I18n.Tr("Reason:") + "</b>", _labelStyle);
            GUI.enabled = free;
            if (GUI.Button(new Rect(x + fieldX, y + 130, w - fieldX, 28),
                           _reason.Length == 0 ? I18n.Tr("Choose a reason") : PlayerReportRules.ReasonTextOf(_reason),
                           _selectStyle))
                PickReason();

            GUI.enabled = true;
            // Under the reason's button (it ends at y + 158), over the text area (y + 190).
            GUI.Label(LabelBox(x, y + 166, w, 22, _labelStyle),
                      _reason == PlayerReportRules.ReasonNeedsDetails
                          ? I18n.Tr("<b>What happened?</b> <color=#FF9966>(required)</color>")
                          : I18n.Tr("<b>What happened?</b> <color=#888>(optional)</color>"),
                      _labelStyle);
            float areaH = Mathf.Max(120, (_details == null ? 0 : _details.Length) / 4);
            _detailsScroll = GUI.BeginScrollView(new Rect(x, y + 190, w, 120), _detailsScroll, new Rect(0, 0, w - 20, areaH));
            GUI.enabled = free;
            _details = GUI.TextArea(new Rect(0, 0, w - 20, areaH), _details ?? "", PlayerReportRules.DetailsMax, _areaStyle);
            GUI.enabled = true;
            GUI.EndScrollView();

            // The log row: tick box and label on the left (their own hit
            // area), the preview button on the right, as the bug form has it.
            GUI.enabled = free;
            if (GUI.Button(new Rect(x, y + 322, 300, 26), GUIContent.none, GUIStyle.none)) _withLog = !_withLog;
            TickBox(new Rect(x + 2, y + 324, 20, 20), _withLog);
            GUI.Label(LabelBox(x + 28, y + 322, 268, 26, _labelStyle), I18n.Tr("Attach game logs (recommended)"), _labelStyle);
            GUI.enabled = !covered;
            if (GUI.Button(new Rect(x + 316, y + 322, 140, 24), I18n.Tr("Preview logs"), _buttonStyle))
                CompetitiveUI.OpenLogViewer();
            GUI.enabled = true;

            // One line: the list's state while there is no list, then what the
            // last answer said, then why Send is closed.
            PlayerReportRules.Outcome why;
            PlayerReportRules.Block block = PlayerReportRules.Check(_state, _game, _other, _reason, _details, _withLog,
                                                                    _sending, key, out why);
            string line;
            bool good = false;
            if (!loaded || _games.Count == 0) line = PlayerReportRules.ListText(_list, _state, _games.Count);
            else if (_status.Length > 0) { line = _status; good = _statusGood; }
            else line = PlayerReportRules.BlockText(block, why);
            if (line.Length > 0)
                GUI.Label(LabelBox(x, y + 356, w, 40, _noteStyle), "<color=" + (good ? "#88FF88" : "#FFCC66") + ">" + line + "</color>", _noteStyle);

            GUI.enabled = !covered;
            if (GUI.Button(new Rect(x, y + h - 44, 120, 30), I18n.Tr("Close"), _buttonStyle))
            { _open = false; GUI.enabled = true; return; }
            GUI.enabled = !covered && loaded && block == PlayerReportRules.Block.None;
            if (GUI.Button(new Rect(x + w - 160, y + h - 44, 160, 30),
                           _sending ? I18n.Tr("Submitting...") : I18n.Tr("Submit Report"), _buttonStyle))
                Send();
            GUI.enabled = true;
        }

        // ---- the send --------------------------------------------------------------
        //
        // The bug form's split (CompetitiveUI.SubmitBugReportNow): nothing
        // proportional to the logs runs on the game thread.
        //   MAIN THREAD, on the press: Check, the fields, CaptureLogBundleInputs
        //   and starting the worker.
        //   WORKER: the capped reads, the scrub, the JSON body and its bytes.
        //   MAIN THREAD, from Plugin's persistent tick (Pump): the one POST.
        // The pump does not depend on the form being open, so a report whose
        // form is closed while it builds is still sent, once.

        /// <summary>What one press chose, kept until its answer arrives.</summary>
        private sealed class Pending
        {
            internal PlayerReportRules.Game Game;
            internal PlayerReportRules.Other Other;
            internal string Reason, Details, Key;
            internal bool WithLog;
        }

        /// <summary>What the worker hands back. Not changed once published.</summary>
        private sealed class Bundle
        {
            internal byte[] Body;
            internal string Probe;
            internal int Scrubbed;
            internal string Diagnostic;
            internal string Failure;
        }

        private static Pending _pending;
        private static readonly LogBundleCore.OffMainJob<Bundle> _job = new LogBundleCore.OffMainJob<Bundle>();

        private static void Send()
        {
            string key = SessionKeyNow();
            PlayerReportRules.Outcome why;
            if (PlayerReportRules.Check(_state, _game, _other, _reason, _details, _withLog, _sending, key, out why)
                != PlayerReportRules.Block.None)
                return;
            if (_job.Busy || _pending != null) return;
            PlayerReportRules.Game game = _game;
            PlayerReportRules.Other other = _other;
            string reason = _reason;
            string details = (_details ?? "").Trim();
            bool withLog = _withLog;
            CompetitiveUI.LogBundleInputs inputs = withLog ? CompetitiveUI.CaptureLogBundleInputs() : null;
            _pending = new Pending { Game = game, Other = other, Reason = reason, Details = details, Key = key, WithLog = withLog };
            _sending = true;
            _status = "";
            bool started = _job.Start("SCR-PlayerReportBundle", () =>
            {
                var r = new Bundle();
                string log = null;
                if (inputs != null)
                {
                    var info = new LogBundleCore.ComposeInfo();
                    log = CompetitiveUI.ComposeLogBundle(inputs, info);
                    r.Scrubbed = info.Scrubbed;
                    r.Diagnostic = info.Diagnostic;
                }
                string body = PlayerReportRules.BuildBody(game.Kind, game.Id, other.SteamId, reason, details, log);
                r.Body = System.Text.Encoding.UTF8.GetBytes(body);
                r.Probe = ApiClient.SensitiveBodyProbe(body);
                return r;
            },
            // The type name only: an exception message from a file read can
            // carry the path that produced it.
            ex => new Bundle { Failure = ex.GetType().Name });
            if (!started) Finish(0, "", false);
        }

        /// <summary>MAIN THREAD, once a frame from Plugin's persistent tick:
        /// hands a finished body to the one request of its press.</summary>
        internal static void Pump()
        {
            if (_countAsked && !NativeUI.IsOpen) _countAsked = false;     // the next opening of the menu may ask again
            ReleaseLostRequests();
            PumpAdminLog();
            int workerId;
            Bundle r = _job.TakeFinished(out workerId);
            if (r == null)
            {
                if (workerId != 0) Finish(0, "", false);     // the worker ended without a body
                return;
            }
            if (r.Failure != null || r.Body == null)
            {
                Plugin.Log.LogWarning("[PLAYER-REPORT] the report could not be built (" + (r.Failure ?? "no body") + ")");
                Finish(0, "", false);
                return;
            }
            if (!string.IsNullOrEmpty(r.Diagnostic))
            {
                if (r.Scrubbed < 0) Plugin.Log.LogError(r.Diagnostic); else Plugin.Log.LogInfo(r.Diagnostic);
            }
            if (r.Body.Length > PlayerReportRules.BodyMax)
            {
                // The server reads no more than this: refused here, by the
                // same row of the table, instead of sent to be refused.
                Finish(413, "body_too_large", false);
                return;
            }
            _sendOnHost.Begin();
            ApiClient.SubmitPlayerReportBody(r.Body, r.Probe, Finish);
        }

        // ---- requests whose coroutine host is destroyed (client fold fix 1, M3) ----
        //
        // Each request's answer is a callback run by a coroutine on Plugin's
        // behaviour, and Unity stops a coroutine without running anything more
        // when that behaviour is destroyed, which a scene change does (#508).
        // The busy flags of this file - _sending with _pending (the form's
        // Send), _adminLoading (the list), _closing (a verdict) and _logLoading
        // (a stored log's read) - were cleared only in those callbacks, so one
        // lost answer held its button for the rest of the run. Each request now
        // records the behaviour it started on; once Unity reports that behaviour
        // destroyed and no answer came, the next tick clears the request's flag.
        // The clean-up sends nothing: a press after it is a new press.
        private sealed class OnHost
        {
            private MonoBehaviour _host;
            private bool _waiting;

            internal void Begin() { _host = Plugin.Instance; _waiting = true; }
            internal void End() { _waiting = false; _host = null; }

            /// <summary>True once, for a request still waiting on a behaviour
            /// Unity reports destroyed (UnityEngine.Object's == null).</summary>
            internal bool Lost()
            {
                if (!_waiting || _host != null) return false;
                _waiting = false;
                return true;
            }
        }

        private static readonly OnHost _sendOnHost = new OnHost(), _adminLoadOnHost = new OnHost(),
                                       _closeOnHost = new OnHost(), _logOnHost = new OnHost();

        /// <summary>MAIN THREAD, from Pump: each request whose host is gone ends
        /// as a request with no answer, and its flag is cleared.</summary>
        private static void ReleaseLostRequests()
        {
            if (_sendOnHost.Lost())
            {
                Plugin.Log.LogInfo("[PLAYER-REPORT] the report's request was stopped with its host; Send is free again");
                Finish(0, "", false);
            }
            if (_adminLoadOnHost.Lost()) _adminLoadFlight.Clear();
            if (_closeOnHost.Lost()) { _closeFlight.Clear(); _confirm = ""; }
            if (_logOnHost.Lost()) { _logFlight.Clear(); _logFor = null; }
        }

        /// <summary>The answer to a press (or the reason there was none): into
        /// the state by the rules' table, then onto the status line. A 401
        /// closes the sign-in the request carried (<paramref name="carried"/>,
        /// stamped at dispatch, after the worker built the body); the press's
        /// mark stands in only when nothing went out, and such an answer closes
        /// no sign-in.</summary>
        private static void Finish(int status, string code, bool logStored, string carried = null)
        {
            _sendOnHost.End();
            Pending p = _pending;
            _pending = null;
            _sending = false;
            if (p == null) return;
            PlayerReportRules.Outcome said = PlayerReportRules.Apply(_state, status, code, logStored, p.Game, p.Other,
                                                                      p.Reason, p.Details, p.WithLog,
                                                                      carried == null ? p.Key : MarkOf(carried));
            _status = PlayerReportRules.AnswerText(said);
            _statusGood = said == PlayerReportRules.Outcome.Sent || said == PlayerReportRules.Outcome.SentWithoutLog;
            if (!_statusGood) return;
            if (ReferenceEquals(_other, p.Other)) { _other = null; _details = ""; }
            CompetitiveUI.ShowNotification(_status, new Color(0.5f, 1f, 0.5f), 5f);
        }

        // ---- the admins' viewer ------------------------------------------------------
        //
        // A list on the left, the chosen report on the right. Closing a report
        // records a verdict and an optional note and does nothing else: no
        // sanction is applied and nobody is told. Each of the viewer's three
        // requests is signed with its own action word (ApiClient), and after
        // an answer that does not depend on the report asked for (401, 403,
        // 426, 429, 503) the viewer sends nothing more for this run of the game.

        private sealed class LogLines
        {
            internal string ReportId;
            internal string[] Lines;
        }

        private const int LogTailChars = 400000;     // what the viewer shows of a stored log
        private const int LogLineChars = 1000;
        private const float LogLineH = 14f;
        private const float LabelW = 170f;           // the detail pane's label column (the longest label is Swedish)
        private const float NoteLabelW = 190f;

        private static bool _adminOpen;
        private static bool _adminClosed;            // a refusal ended the viewer's requests for this run
        // M3 (FIX2): each mark is the one in-flight helper's (host, bound, generation).
        private static readonly FlightFlag _adminLoadFlight = FlightHost.AdminFlag(), _closeFlight = FlightHost.AdminFlag(),
                                           _logFlight = FlightHost.AdminFlag();
        private static bool _adminLoading => _adminLoadFlight.On;
        private static bool _closing => _closeFlight.On;
        private static bool _logLoading => _logFlight.On;
        private static int _adminLoad;
        private static int _badgeAsked, _badgeShown;     // the badge's reads, numbered as sent (NewerAnswer)
        private static string _adminFilter = "open";
        private static List<PlayerReportRules.Report> _reports = new List<PlayerReportRules.Report>();
        private static string _selectedId;
        private static string _adminStatus = "";
        private static string _confirm = "";         // the verdict that waits for Yes
        private static string _note = "";
        private static string _logFor;               // the report whose log is shown or being read
        private static string[] _logLines;
        private static Vector2 _listScroll, _detailScroll, _logScroll;
        private static float _countAskedAt = -1000f;
        private static bool _countAsked;             // for this opening of the menu (Pump clears it when the menu closes)
        private static readonly LogBundleCore.OffMainJob<LogLines> _logJob = new LogBundleCore.OffMainJob<LogLines>();

        internal static void OpenAdmin()
        {
            _adminOpen = true;
            _clearFocus = true;
            _selectedId = null; _confirm = ""; _note = ""; _adminStatus = "";
            _logFor = null; _logLines = null;
            LoadAdmin();
        }

        /// <summary>What every admin answer does first: a refusal that does not
        /// depend on the report closes the viewer's requests for the run. The
        /// answer that closed them keeps its line: an answer to an overlapping
        /// request that lands later writes nothing over it (ask 14 R2's sweep).</summary>
        private static void AdminAnswered(int status, string code)
        {
            if (_adminClosed) return;
            if (PlayerReportRules.AdminCloses(status)) _adminClosed = true;
            _adminStatus = PlayerReportRules.AdminAnswerText(status, code);
        }

        /// <summary>F1 (CLIENT-FOLD-4-FIX1): the viewer's reports, its stored log and its
        /// requests' state belong to the identity they were read for; at a change of
        /// identity or the loss of a flag the viewer closes and holds nothing. Called by
        /// ApiClient.DropAuthorityData and by ClosePageSurfaces (H1, FIX2: every departure
        /// from a page). At a change of identity the answers still on the wire are dropped
        /// by the authority epoch; at either, the list read still on the wire is dropped
        /// by the count below, and the three marks release nothing of a later request
        /// (their generation, M3).</summary>
        internal static void DropAdminData()
        {
            _adminOpen = false;
            _adminClosed = false;
            _adminLoadFlight.Clear();
            _adminLoad++;
            _adminStatus = "";
            _closeFlight.Clear();
            _confirm = "";
            _note = "";
            _logFor = null;
            _logLines = null;
            _logFlight.Clear();
            _reports = new List<PlayerReportRules.Report>();
            _selectedId = null;
            _countAsked = false;
            _adminLoadOnHost.End();
            _closeOnHost.End();
            _logOnHost.End();
        }

        /// <summary>H1 (CLIENT-FOLD-4-FIX2): one closer of NativeUI.PageSurfaces. The
        /// player report form and the admin report viewer close at every departure from
        /// the page; the viewer goes with what it read (DropAdminData).</summary>
        internal static void ClosePageSurfaces()
        {
            _open = false;
            DropAdminData();
        }

        /// <summary>Reads the list. <paramref name="said"/> is what the press
        /// that asked for it has to say once the list is in ("" for nothing).</summary>
        private static void LoadAdmin(string said = "")
        {
            if (_adminClosed || _adminLoading) return;
            if (!ApiClient.IsAdmin) { _adminStatus = I18n.Tr("Not allowed."); return; }
            int alG = _adminLoadFlight.Set();
            int mine = ++_adminLoad;
            int ticket = ++_badgeAsked;
            _adminLoadOnHost.Begin();
            ApiClient.FetchPlayerReports(MatchTracker.LocalSteamId, _adminFilter, 100, (status, code, reports, openTotal) =>
            {
                _adminLoadOnHost.End();
                _adminLoadFlight.Release(alG);
                if (mine != _adminLoad) return;   // FIX 1B R3: an older read's answer writes nothing
                AdminAnswered(status, code);
                if (status != 200) return;
                if (!_adminClosed) _adminStatus = said;
                _reports = reports ?? new List<PlayerReportRules.Report>();
                if (PlayerReportRules.NewerAnswer(ref _badgeShown, ticket)) NativeUI.SetPlayerReportBadge(openTotal);
            });
        }

        /// <summary>One admin read for the launcher's badge when the admin tab
        /// is shown, by PlayerReportRules.MayAskCount: admins only, once per
        /// opening of the menu, never twice inside a minute, and never after
        /// a refusal closed the viewer's requests.</summary>
        internal static void RefreshOpenCount()
        {
            float now = Time.realtimeSinceStartup;
            if (!PlayerReportRules.MayAskCount(ApiClient.IsAdmin, _adminClosed, _countAsked, now, _countAskedAt)) return;
            _countAsked = true;
            _countAskedAt = now;
            int ticket = ++_badgeAsked;
            // FIX 1B R3: a drop moves _adminLoad, and so does a newer list read, so this count's answer then writes
            // nothing. That list read sets the badge only on its own 200 and only as the newer ticket (NewerAnswer);
            // when it fails, the badge stays as it was (FIX 1C C6).
            int load = _adminLoad;
            ApiClient.FetchPlayerReports(MatchTracker.LocalSteamId, "open", 1, (status, code, reports, openTotal) =>
            {
                if (load != _adminLoad) return;
                if (PlayerReportRules.AdminCloses(status)) _adminClosed = true;
                // The list's answers set the badge too: only the newer read's lands.
                if (status == 200 && PlayerReportRules.NewerAnswer(ref _badgeShown, ticket)) NativeUI.SetPlayerReportBadge(openTotal);
            });
        }

        private static PlayerReportRules.Report Selected()
        {
            if (_selectedId == null) return null;
            foreach (PlayerReportRules.Report r in _reports)
                if (r.Id == _selectedId) return r;
            return null;
        }

        private static void CloseReport(PlayerReportRules.Report r, string verdict)
        {
            if (_adminClosed || _closing || r == null) return;
            int clG = _closeFlight.Set();
            _closeOnHost.Begin();
            ApiClient.ClosePlayerReport(MatchTracker.LocalSteamId, r.Id, verdict, (_note ?? "").Trim(), (status, code) =>
            {
                _closeOnHost.End();
                if (!_closeFlight.IsCurrent(clG)) return;   // FIX 1B R3: an answer from before a drop writes nothing
                _closeFlight.Release(clG);
                _confirm = "";
                AdminAnswered(status, code);
                if (status != 200) return;        // a refusal is shown; the admin presses Refresh
                _note = "";
                if (!_adminClosed) _adminStatus = I18n.Tr("Report closed.");
                LoadAdmin(_adminStatus);
            });
        }

        private static void ViewLog(PlayerReportRules.Report r)
        {
            if (_adminClosed || _logLoading || r == null || !r.HasLog) return;
            string id = r.Id;
            _logFor = id; _logLines = null; int lgG = _logFlight.Set();
            _logOnHost.Begin();
            ApiClient.FetchPlayerReportLog(MatchTracker.LocalSteamId, id, (status, code, text) =>
            {
                _logOnHost.End();
                // FIX 1B R3: an answer for a log no longer asked (a drop, or another log) writes nothing
                if (!_logFlight.IsCurrent(lgG) || _logFor != id) { _logFlight.Release(lgG); return; }
                AdminAnswered(status, code);
                bool started = status == 200
                    && _logJob.Start("SCR-PlayerReportLog",
                                     () => new LogLines { ReportId = id, Lines = SplitLines(text) },
                                     ex => new LogLines { ReportId = id, Lines = new string[0] });
                if (started) return;
                _logFlight.Release(lgG);
                if (_logFor == id) _logFor = null;
            });
        }

        /// <summary>WORKER THREAD: the tail of a stored log as lines, each cut
        /// to what a row shows.</summary>
        private static string[] SplitLines(string text)
        {
            string tail = PlayerReportRules.Tail(text ?? "", LogTailChars);
            string[] lines = tail.Split('\n');
            for (int i = 0; i < lines.Length; i++)
            {
                string l = lines[i];
                if (l.Length > 0 && l[l.Length - 1] == '\r') l = l.Substring(0, l.Length - 1);
                if (l.Length > LogLineChars) l = l.Substring(0, LogLineChars) + " ...";
                lines[i] = l;
            }
            return lines;
        }

        private static void PumpAdminLog()
        {
            int workerId;
            LogLines r = _logJob.TakeFinished(out workerId);
            if (r == null)
            {
                if (workerId != 0) { _logFlight.Clear(); _logFor = null; }
                return;
            }
            _logFlight.Clear();
            if (r.ReportId != _logFor) return;
            _logLines = r.Lines;
            _logScroll = Vector2.zero;
        }

        /// <summary>The viewer. Called from CompetitiveUI.DrawUI beside the form.</summary>
        internal static void DrawAdmin()
        {
            if (!_adminOpen) return;
            if (!NativeUI.IsOpen) { _adminOpen = false; return; }
            EnsureStyles();
            ClearPageFocus();

            var ev = Event.current;
            // Escape steps back once (EscapeStep). A real Escape is decided in
            // NativeUI.Tick by the overlay's one rule (M5), so this branch does
            // nothing in a frame whose Escape was taken there.
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            {
                EscapeStep();
                ev.Use();
                return;
            }

            float w = Mathf.Min(Screen.width - 40, 1180);
            float h = Mathf.Min(Screen.height - 60, 700);
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            Frame(x, y, w, h, 0.55f);

            bool can = !_adminClosed && !_adminLoading && !_closing;
            GUI.Label(LabelBox(x, y, 300, 28, _titleStyle), "<color=#FFE580>" + I18n.Tr("Player Reports") + "</color>", _titleStyle);
            GUI.enabled = can;
            if (GUI.Button(new Rect(x + 320, y, 110, 26), I18n.Tr("Pending"), _adminFilter == "open" ? _pickedStyle : _buttonStyle)
                && _adminFilter != "open")
            { _adminFilter = "open"; LoadAdmin(); }
            if (GUI.Button(new Rect(x + 436, y, 110, 26), I18n.Tr("All"), _adminFilter.Length == 0 ? _pickedStyle : _buttonStyle)
                && _adminFilter.Length != 0)
            { _adminFilter = ""; LoadAdmin(); }
            if (GUI.Button(new Rect(x + w - 216, y, 106, 26), I18n.Tr("Refresh"), _buttonStyle)) LoadAdmin();
            GUI.enabled = true;
            if (GUI.Button(new Rect(x + w - 104, y, 104, 26), I18n.Tr("Close"), _buttonStyle)) { _adminOpen = false; return; }

            string note = _adminLoading ? I18n.Tr("Loading...") : _adminStatus;
            if (note.Length > 0) GUI.Label(LabelBox(x, y + 30, w, 22, _labelStyle), "<color=#FFCC66>" + note + "</color>", _labelStyle);

            // The list: two lines a row, drawn without rich text because both
            // names are players' own text.
            float listW = Mathf.Min(520, w * 0.45f);
            float bodyY = y + 56, bodyH = h - 56;
            const float rowH = 46f, rowGap = 4f;
            float contentW = listW - 20;
            float contentH = Mathf.Max(bodyH - 4, _reports.Count * (rowH + rowGap) + 4);
            _listScroll = GUI.BeginScrollView(new Rect(x, bodyY, listW, bodyH), _listScroll, new Rect(0, 0, contentW, contentH));
            for (int i = 0; i < _reports.Count; i++)
            {
                PlayerReportRules.Report r = _reports[i];
                var rect = new Rect(0, i * (rowH + rowGap), contentW, rowH);
                bool selected = r.Id == _selectedId;
                GUI.DrawTexture(rect, Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0,
                                selected ? new Color(0.20f, 0.30f, 0.45f, 0.95f) : new Color(0.13f, 0.15f, 0.19f, 0.95f), 0, 0);
                GUI.Label(LabelBox(8, rect.y + 2, contentW - 16, 22, _rowStyle), PlayerReportRules.ReportLine(r, When(r.CreatedAt)), _rowStyle);
                GUI.Label(LabelBox(8, rect.y + 24, contentW - 16, 22, _rowDimStyle),
                          PlayerReportRules.StatusText(r.Status) + (r.HasLog ? "   " + I18n.Tr("Log attached") : ""), _rowDimStyle);
                if (GUI.Button(rect, GUIContent.none, GUIStyle.none) && !selected)
                {
                    _selectedId = r.Id;
                    _confirm = ""; _note = ""; _logFor = null; _logLines = null;
                    _detailScroll = Vector2.zero;
                }
            }
            if (_reports.Count == 0 && !_adminLoading)
                GUI.Label(LabelBox(8, 8, contentW - 16, 24, _rowDimStyle), I18n.Tr("No reports."), _rowDimStyle);
            GUI.EndScrollView();

            PlayerReportRules.Report sel = Selected();
            if (sel == null) return;
            float dx = x + listW + 14, dw = w - listW - 14;
            if (_logFor == sel.Id) DrawLog(dx, bodyY, dw, bodyH);
            else DrawDetail(sel, dx, bodyY, dw, bodyH, can);
        }

        /// <summary>One labelled line of the detail pane: the label is the
        /// mod's (rich text), the value a player's (plain).</summary>
        private static float Line(float x, float y, float w, string label, string value)
        {
            GUI.Label(LabelBox(x, y, LabelW, 22, _labelStyle), "<b>" + label + "</b>", _labelStyle);
            GUI.Label(LabelBox(x + LabelW + 4, y, w - LabelW - 4, 22, _rowStyle), value ?? "", _rowStyle);
            return y + 22;
        }

        private static void DrawDetail(PlayerReportRules.Report r, float x, float y, float w, float h, bool can)
        {
            float cy = y;
            cy = Line(x, cy, w, I18n.Tr("Reporter:"), r.ReporterName + "   " + r.ReporterSteamId);
            cy = Line(x, cy, w, I18n.Tr("Reported player:"), r.ReportedName + "   " + r.ReportedSteamId);
            cy = Line(x, cy, w, "", I18n.TrF("Reporters in the last 30 days: {0}", r.Reporters30d));
            cy = Line(x, cy, w, I18n.Tr("Game:"), PlayerReportRules.KindLabel(r.GameKind) + "   " + When(r.GameEndedAt));
            cy = Line(x, cy, w, I18n.Tr("Reason:"), PlayerReportRules.ReasonTextOf(r.Reason));
            string status = PlayerReportRules.StatusText(r.Status);
            if (r.ClosedBy.Length > 0) status += "   " + I18n.TrF("Closed by {0}", r.ClosedBy);
            if (r.ClosedAt.Length > 0) status += "   " + When(r.ClosedAt);
            cy = Line(x, cy, w, I18n.Tr("Status:"), status);
            if (r.CloseNote.Length > 0) cy = Line(x, cy, w, I18n.Tr("Note:"), r.CloseNote);

            GUI.Label(LabelBox(x, cy, w, 22, _labelStyle), "<b>" + I18n.Tr("Details:") + "</b>", _labelStyle);
            cy += 22;
            float areaH = Mathf.Max(60, y + h - cy - 84);
            string details = r.Details.Length == 0 ? "-" : r.Details;
            float textH = Mathf.Max(areaH, _plainStyle.CalcHeight(new GUIContent(details), w - 24));
            _detailScroll = GUI.BeginScrollView(new Rect(x, cy, w, areaH), _detailScroll, new Rect(0, 0, w - 20, textH));
            GUI.Label(new Rect(0, 0, w - 24, textH), details, _plainStyle);
            GUI.EndScrollView();
            cy += areaH + 8;

            if (_confirm.Length == 0)
            {
                GUI.enabled = can && r.HasLog && !_logLoading;
                if (GUI.Button(new Rect(x, cy, 130, 28), I18n.Tr("View Log"), _buttonStyle)) ViewLog(r);
                GUI.enabled = can && r.Status == "open";
                if (GUI.Button(new Rect(x + w - 300, cy, 140, 28), I18n.Tr("Dismiss"), _buttonStyle)) _confirm = "dismissed";
                if (GUI.Button(new Rect(x + w - 150, cy, 150, 28), I18n.Tr("Mark Actioned"), _buttonStyle)) _confirm = "actioned";
                GUI.enabled = true;
                return;
            }

            // The question, an optional note, then Yes or Cancel: a verdict is
            // never one press.
            GUI.Label(LabelBox(x, cy, w, 22, _labelStyle), "<color=#FFCC66>" + PlayerReportRules.VerdictQuestion(_confirm) + "</color>", _labelStyle);
            cy += 24;
            GUI.Label(LabelBox(x, cy + 3, NoteLabelW, 22, _labelStyle), I18n.Tr("Note (optional):"), _labelStyle);
            GUI.enabled = can;
            _note = GUI.TextField(new Rect(x + NoteLabelW + 4, cy, w - NoteLabelW - 4 - 230, 24), _note ?? "",
                                  PlayerReportRules.NoteMax, _fieldStyle);
            if (GUI.Button(new Rect(x + w - 220, cy, 100, 26), I18n.Tr("Yes"), _buttonStyle)) CloseReport(r, _confirm);
            GUI.enabled = !_closing;
            if (GUI.Button(new Rect(x + w - 110, cy, 110, 26), I18n.Tr("Cancel"), _buttonStyle)) _confirm = "";
            GUI.enabled = true;
        }

        /// <summary>A stored log, read-only: only the lines inside the scroll
        /// window are drawn, each without rich text.</summary>
        private static void DrawLog(float x, float y, float w, float h)
        {
            if (GUI.Button(new Rect(x + w - 110, y, 110, 26), I18n.Tr("Close"), _buttonStyle))
            { _logFor = null; _logLines = null; return; }
            string[] lines = _logLines;
            if (lines == null)
            {
                GUI.Label(LabelBox(x, y + 3, w - 120, 22, _labelStyle), I18n.Tr("Loading..."), _labelStyle);
                return;
            }
            float viewY = y + 32, viewH = h - 32;
            const float contentW = 7200f;
            float contentH = Mathf.Max(viewH, lines.Length * LogLineH + 8);
            _logScroll = GUI.BeginScrollView(new Rect(x, viewY, w, viewH), _logScroll, new Rect(0, 0, contentW, contentH), true, true);
            int first = Mathf.Max(0, (int)(_logScroll.y / LogLineH) - 2);
            int last = Mathf.Min(lines.Length - 1, first + (int)(viewH / LogLineH) + 4);
            for (int i = first; i <= last; i++)
                GUI.Label(LabelBox(0, i * LogLineH, contentW, LogLineH + 6f, _logStyle), lines[i], _logStyle);
            GUI.EndScrollView();
        }
    }
}
