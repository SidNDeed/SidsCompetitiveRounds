using System;
using System.Collections.Generic;
using UnityEngine;

namespace CompetitiveRounds
{
    /// <summary>
    /// What a banned player sees (ask 2026-11-13, B5 and B6): the band and the
    /// ban page. Both are IMGUI and read BanState; neither sends anything but
    /// the appeal routes and Delete my data.
    ///
    /// The band: top centre, a claim on the shared top-centre column
    /// (CompetitiveUI.ClaimTopStrip, the first claimant), painted on Repaint
    /// only, no control, on every screen while the account is locked. Its
    /// text is rebuilt at 2 Hz and on every BanState generation (#162); the
    /// reason's height is measured with CalcHeight and cached per (text,
    /// width) (#237). A reason is an admin's text: shown as written, never
    /// translated, in a richText = false style.
    ///
    /// The ban page: opened by NativeUI.Open (the mod menu's one entry) while
    /// locked, instead of the tabs. A backdrop-less IMGUI modal: it is a term
    /// of CompetitiveUI.BackdroplessModalOpen (the click blocker and the
    /// ClickHandler gate), of NativeUI.InputCaptureActive while it is being
    /// drawn (gameplay input), and it takes the EventSystem's navigation
    /// while open (EventSystemGuard), as the page does. Escape, the menu key
    /// and Close shut it; it shuts by itself when the ban ends.
    /// </summary>
    internal static class BanUI
    {
        // ── the band ────────────────────────────────────────────────────────

        private static GUIStyle _bandTitle, _bandReason, _bandHint;
        private static GUIStyle _pTitle, _pLabel, _pReason, _pField, _pArea, _pButton, _pSmall, _pBold, _pSubject;
        private static int _bandGen = -1;
        private static float _bandBuiltAt = -999f;
        private static string _bandTitleText, _bandHintText;
        private static string _bandReasonMeasured;
        private static float _bandReasonWidth = -1f, _bandReasonH;

        private static void EnsureStyles()
        {
            if (_bandTitle != null) return;
            _bandTitle = new GUIStyle(GUI.skin.label)
            {
                fontSize = 17, fontStyle = FontStyle.Bold, richText = false,
                alignment = TextAnchor.MiddleCenter, wordWrap = false, clipping = TextClipping.Clip,
            };
            _bandTitle.normal.textColor = Color.white;
            _bandReason = new GUIStyle(GUI.skin.label)
            {
                fontSize = 14, fontStyle = FontStyle.Bold, richText = false,
                alignment = TextAnchor.UpperCenter, wordWrap = true, clipping = TextClipping.Clip,
            };
            _bandReason.normal.textColor = new Color(1f, 0.92f, 0.92f);
            _bandHint = new GUIStyle(_bandReason) { fontSize = 12, alignment = TextAnchor.MiddleCenter, wordWrap = false };
            _bandHint.normal.textColor = new Color(1f, 0.85f, 0.85f, 0.9f);

            _pTitle = new GUIStyle(GUI.skin.label) { fontSize = 20, fontStyle = FontStyle.Bold, richText = false, wordWrap = false };
            _pTitle.normal.textColor = new Color(1f, 0.45f, 0.45f);
            _pLabel = new GUIStyle(GUI.skin.label) { fontSize = 14, fontStyle = FontStyle.Bold, richText = true, wordWrap = true };
            _pLabel.normal.textColor = new Color(0.9f, 0.9f, 0.92f);
            _pBold = new GUIStyle(_pLabel) { fontSize = 15 };
            _pBold.normal.textColor = Color.white;
            // A subject is someone's text: no rich text.
            _pSubject = new GUIStyle(_pBold) { richText = false };
            _pSmall = new GUIStyle(_pLabel) { fontSize = 12, richText = false };
            _pSmall.normal.textColor = new Color(0.7f, 0.72f, 0.78f);
            _pReason = new GUIStyle(GUI.skin.label) { fontSize = 14, fontStyle = FontStyle.Bold, richText = false, wordWrap = true };
            _pReason.normal.textColor = new Color(1f, 0.9f, 0.85f);
            _pField = new GUIStyle(GUI.skin.textField) { fontSize = 14, fontStyle = FontStyle.Bold, richText = false };
            _pArea = new GUIStyle(GUI.skin.textArea) { fontSize = 14, fontStyle = FontStyle.Bold, richText = false, wordWrap = true };
            _pButton = new GUIStyle(GUI.skin.button) { fontSize = 14, fontStyle = FontStyle.Bold, richText = false };
        }

        /// <summary>Called first in CompetitiveUI.DrawUI. A no-op unless the
        /// account is locked; Repaint only; no control.</summary>
        internal static void DrawBand()
        {
            if (!BanState.Locked) return;
            var ev = Event.current;
            if (ev == null || ev.type != EventType.Repaint) return;
            EnsureStyles();
            float now = Time.realtimeSinceStartup;
            if (_bandGen != BanState.Generation || now - _bandBuiltAt >= 0.5f)
            {
                _bandGen = BanState.Generation;
                _bandBuiltAt = now;
                _bandTitleText = BandTitle();
                _bandHintText = I18n.Tr("Open the mod menu to write to the admins.");
            }
            string reason = BanState.Reason;
            float w = Mathf.Min(Screen.width - 32f, 960f);
            float textW = w - 24f;
            if (!string.IsNullOrEmpty(reason)
                && (!string.Equals(reason, _bandReasonMeasured, StringComparison.Ordinal) || Math.Abs(textW - _bandReasonWidth) > 0.5f))
            {
                _bandReasonMeasured = reason;
                _bandReasonWidth = textW;
                // The band is a strip, not the page: at most four lines of
                // the reason here, the whole of it on the page.
                _bandReasonH = Mathf.Min(_bandReason.CalcHeight(new GUIContent(reason), textW), 4 * 18f);
            }
            float reasonH = string.IsNullOrEmpty(reason) ? 0f : _bandReasonH + 2f;
            float h = 6f + 24f + reasonH + 18f + 6f;
            float y = CompetitiveUI.ClaimTopStrip(h);
            float x = (Screen.width - w) / 2f;
            GUI.DrawTexture(new Rect(x, y, w, h), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0,
                            new Color(0.55f, 0.06f, 0.06f, 0.93f), 0, 0);
            GUI.DrawTexture(new Rect(x, y + h - 2f, w, 2f), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0,
                            new Color(1f, 0.35f, 0.35f, 0.95f), 0, 0);
            GUI.Label(new Rect(x + 12f, y + 6f, textW, 24f), _bandTitleText ?? "", _bandTitle);
            if (reasonH > 0f)
                GUI.Label(new Rect(x + 12f, y + 30f, textW, _bandReasonH), reason, _bandReason);
            GUI.Label(new Rect(x + 12f, y + 30f + reasonH, textW, 18f), _bandHintText ?? "", _bandHint);
        }

        private static string BandTitle()
        {
            switch (BanRules.ShowEnd(BanState.Answered, BanState.End))
            {
                case BanRules.EndShown.Permanent:
                    return I18n.Tr("Banned from the mod's online features - permanent");
                case BanRules.EndShown.Timed:
                    return I18n.TrF("Banned from the mod's online features - {0} left", BanRules.TimeLeftText(BanState.SecondsLeftNow()));
                default:
                    return I18n.Tr("Banned from the mod's online features");
            }
        }

        // ── the page ────────────────────────────────────────────────────────

        private static bool _pageOpen;
        private static float _openedAt = -999f, _lastDrawAt = -999f;
        private static bool _dropFocus;

        /// <summary>True while the ban page is up (CompetitiveUI's modal set).</summary>
        internal static bool PageOpen => _pageOpen;

        /// <summary>True while the page is up AND being drawn (the gameplay
        /// input gate, NativeUI.InputCaptureActive): a page that stopped
        /// painting can never hold the player's input.</summary>
        internal static bool PageCapturing
        {
            get
            {
                if (!_pageOpen) return false;
                float now = Time.realtimeSinceStartup;
                return now - _lastDrawAt < 0.5f || now - _openedAt < 0.5f;
            }
        }

        // composer
        private static string _subject = "", _body = "";
        private static string _idem;
        private static bool _sending;
        private static string _status;
        private static bool _statusOk;
        private static Vector2 _bodyScroll, _threadScroll, _reasonScroll;

        // thread
        private static readonly List<BanRules.AppealItem> _thread = new List<BanRules.AppealItem>();
        private static string _threadCursor;
        private static bool _threadLoading, _threadFailed, _threadLoaded;
        private static string _threadRev;
        private static int _threadGen;
        private static int _threadMeasuredGen = -1;
        private static float _threadMeasuredW = -1f;
        private static readonly List<float> _itemHeights = new List<float>();
        private static float _threadContentH;

        // page reason measure
        private static string _pageReasonMeasured;
        private static float _pageReasonW = -1f, _pageReasonH;

        // delete my data
        private static bool _deleteArmed, _deleting;
        private static string _deleteStatus;

        /// <summary>NativeUI.Open, while locked.</summary>
        internal static void ShowPage()
        {
            if (!BanState.Locked || _pageOpen) return;
            _pageOpen = true;
            _openedAt = Time.realtimeSinceStartup;
            _deleteArmed = false;
            try { EventSystemGuard.OnCaptureStart(); } catch { }
            Plugin.Log.LogInfo("[BAN] ban page opened (mail " + (BanState.MailAvailable ? "on" : "off") + ")");
            if (BanState.MailAvailable) FetchThread(false);
        }

        internal static void ClosePage()
        {
            if (!_pageOpen) return;
            _pageOpen = false;
            _dropFocus = true;
            _deleteArmed = false;
            try { EventSystemGuard.OnCaptureEnd(); } catch { }
            Plugin.Log.LogInfo("[BAN] ban page closed");
        }

        /// <summary>BanState.Unlock: the page goes, the composer and the
        /// thread are forgotten.</summary>
        internal static void OnUnlocked()
        {
            ClosePage();
            _subject = ""; _body = ""; _idem = null; _sending = false; _status = null;
            _thread.Clear(); _threadCursor = null; _threadLoaded = false; _threadFailed = false; _threadLoading = false;
            _threadRev = null; _threadGen++;
            _deleteStatus = null; _deleting = false;
        }

        /// <summary>From CompetitiveUI.Tick (Update), every frame.</summary>
        internal static void Tick()
        {
            if (!_pageOpen) return;
            if (!BanState.Locked) { ClosePage(); return; }
            float now = Time.realtimeSinceStartup;
            // The draw stopped (an OnGUI that throws, a host gone): the page
            // closes rather than holding the EventSystem's navigation.
            if (now - _openedAt > 2f && now - _lastDrawAt > 2f) { ClosePage(); return; }
            try { EventSystemGuard.AssertWhileActive(); } catch { }
            // A new admin answer (appeal_rev from /ban/me), or the mail came
            // on while the page was open.
            if (BanState.MailAvailable && !_threadLoading
                && (!_threadLoaded || !string.Equals(BanState.AppealRev, _threadRev, StringComparison.Ordinal)))
                FetchThread(false);
        }

        private static void FetchThread(bool older)
        {
            if (_threadLoading) return;
            if (older && string.IsNullOrEmpty(_threadCursor)) return;
            _threadLoading = true;
            int gen = _threadGen;
            string rev = BanState.AppealRev;
            ApiClient.BanAppealThread(older ? _threadCursor : null, (ok, resp) =>
            {
                if (gen != _threadGen) return;
                _threadLoading = false;
                _threadRev = rev;
                if (!ok)
                {
                    _threadFailed = true;
                    // Mark as loaded so an error is not re-asked every frame;
                    // the next appeal_rev change or a send asks again.
                    _threadLoaded = true;
                    return;
                }
                var page = BanRules.ParseAppealPage(resp);
                if (!page.Parsed) { _threadFailed = true; _threadLoaded = true; return; }
                _threadFailed = false;
                _threadLoaded = true;
                if (!older) _thread.Clear();
                _thread.AddRange(page.Items);
                _threadCursor = page.NextCursor;
                _threadGen++;
            });
        }

        private static void Send()
        {
            if (_sending || !BanState.MailAvailable) return;
            string subject = (_subject ?? "").Trim();
            string body = (_body ?? "").Trim();
            if (subject.Length == 0 || body.Length == 0)
            {
                _status = I18n.Tr("Write a subject and a message.");
                _statusOk = false;
                return;
            }
            if (subject.Length > BanRules.AppealSubjectMax) subject = subject.Substring(0, BanRules.AppealSubjectMax);
            if (body.Length > BanRules.AppealBodyMax) body = body.Substring(0, BanRules.AppealBodyMax);
            // One key per message: a retry of the same text after a lost
            // answer is the same message to the server.
            if (_idem == null) _idem = Guid.NewGuid().ToString("N");
            _sending = true;
            _status = I18n.Tr("Sending...");
            _statusOk = true;
            string idem = _idem;
            ApiClient.BanAppealSend(subject, body, idem, (ok, resp) =>
            {
                _sending = false;
                if (ok)
                {
                    Plugin.Log.LogInfo("[BAN] message to the admins sent");
                    // D1: the draft is cleared only when the fields still hold
                    // what was sent; text typed while the send was in flight
                    // stays (that edit already dropped _idem, so it is a new
                    // message). The fields stay live while sending.
                    if (BanRules.DraftStillSent(subject, body, _subject, _body)) { _subject = ""; _body = ""; _idem = null; }
                    _status = I18n.Tr("Sent. The admins answer here.");
                    _statusOk = true;
                    _threadLoaded = false;   // Tick asks for the thread again
                    return;
                }
                _status = BanRules.AppealRefusalText(resp) ?? MailClient.ErrorDetail(resp);
                _statusOk = false;
                Plugin.Log.LogInfo("[BAN] message to the admins refused (HTTP " + BanRules.StatusOf(resp) + ")");
            });
        }

        private static void DeleteMyData()
        {
            if (_deleting) return;
            var id = MatchTracker.LocalSteamId;
            if (string.IsNullOrEmpty(id) || id == "unknown") return;
            _deleteArmed = false;
            _deleting = true;
            _deleteStatus = I18n.Tr("Deleting...");
            ApiClient.DeletePlayerData(id, (ok, msg) =>
            {
                _deleting = false;
                Plugin.Log.LogInfo($"[PRIVACY] Delete result (ban page): ok={ok}");
                if (ok)
                {
                    ConsentSetting.Set(false);   // the consent row's one writer, as the Settings flow does
                    _deleteStatus = I18n.Tr("<color=#88FF88>Profile anonymized. Data reporting is now off; past matches stay.</color>");
                }
                else
                {
                    _deleteStatus = I18n.TrF("<color=#FF6666>Deletion failed: {0}</color>", msg ?? "");
                }
            });
        }

        /// <summary>Drawn from CompetitiveUI.DrawUI, beside the other IMGUI
        /// modals.</summary>
        internal static void DrawPage()
        {
            var ev = Event.current;
            if (_dropFocus && ev != null && ev.type == EventType.Layout)
            {
                _dropFocus = false;
                try { GUI.FocusControl(null); } catch { }
            }
            if (!_pageOpen) return;
            if (!BanState.Locked) { ClosePage(); return; }
            _lastDrawAt = Time.realtimeSinceStartup;
            EnsureStyles();
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape)
            {
                ClosePage(); ev.Use(); return;
            }

            float w = Mathf.Min(760f, Screen.width - 32f);
            float h = Mathf.Min(700f, Screen.height - 32f);
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, 0.5f), 0, 0);
            GUI.DrawTexture(new Rect(x - 10, y - 10, w + 20, h + 20), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0.08f, 0.06f, 0.07f, 0.98f), 0, 0);
            GUI.DrawTexture(new Rect(x - 10, y - 10, w + 20, 2), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(1f, 0.35f, 0.35f, 0.9f), 0, 0);

            float cy = y;
            GUI.Label(new Rect(x, cy, w, 28), I18n.Tr("Banned from the mod's online features"), _pTitle);
            cy += 30;
            string timeLine;
            switch (BanRules.ShowEnd(BanState.Answered, BanState.End))
            {
                case BanRules.EndShown.Asking: timeLine = I18n.Tr("Asking the server how long the ban lasts..."); break;
                case BanRules.EndShown.Unknown: timeLine = I18n.Tr("The server did not say when the ban ends."); break;
                case BanRules.EndShown.Permanent: timeLine = I18n.Tr("This ban is permanent."); break;
                default: timeLine = I18n.TrF("Time left: {0}", BanRules.TimeLeftText(BanState.SecondsLeftNow())); break;
            }
            GUI.Label(new Rect(x, cy, w, 22), timeLine, _pBold);
            cy += 24;
            GUI.Label(new Rect(x, cy, w, 20), I18n.Tr("While the ban lasts, the mod's online features are off for this account."), _pSmall);
            cy += 24;

            // The whole reason, wrapped (an admin's text, as written).
            GUI.Label(new Rect(x, cy, w, 20), I18n.Tr("Reason:"), _pLabel);
            cy += 20;
            string reason = BanState.Reason;
            if (string.IsNullOrEmpty(reason)) reason = I18n.Tr("No reason was given.");
            float rw = w - 24f;
            if (!string.Equals(reason, _pageReasonMeasured, StringComparison.Ordinal) || Math.Abs(rw - _pageReasonW) > 0.5f)
            {
                _pageReasonMeasured = reason;
                _pageReasonW = rw;
                _pageReasonH = _pReason.CalcHeight(new GUIContent(reason), rw);
            }
            float rBox = Mathf.Min(_pageReasonH + 4f, 110f);
            _reasonScroll = GUI.BeginScrollView(new Rect(x, cy, w, rBox), _reasonScroll, new Rect(0, 0, rw, _pageReasonH + 4f));
            GUI.Label(new Rect(0, 2, rw, _pageReasonH), reason, _pReason);
            GUI.EndScrollView();
            cy += rBox + 10f;

            // Write to the admins.
            GUI.DrawTexture(new Rect(x, cy, w, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, new Color(1f, 1f, 1f, 0.2f), 0, 0);
            cy += 6;
            GUI.Label(new Rect(x, cy, w, 22), I18n.Tr("Write to the admins"), _pBold);
            cy += 24;
            float bottomRow = y + h - 34f;
            if (!BanState.MailAvailable)
            {
                string why = BanState.Current == BanRules.LockMode.Fallback
                    ? I18n.Tr("Mail to the admins is unavailable right now.")
                    : I18n.Tr("Connecting the mail to the admins...");
                GUI.Label(new Rect(x, cy, w, 22), why, _pLabel);
                cy += 26;
            }
            else
            {
                // The request names no recipient: the server addresses every admin.
                GUI.Label(new Rect(x, cy, w, 20), I18n.Tr("To: the admins"), _pSmall);
                cy += 20;
                GUI.Label(new Rect(x, cy, 90, 22), I18n.Tr("Subject"), _pLabel);
                GUI.Label(new Rect(x + w - 80, cy, 80, 22), (_subject ?? "").Length + "/" + BanRules.AppealSubjectMax, _pSmall);
                GUI.SetNextControlName("cr_ban_subject");
                string ns = GUI.TextField(new Rect(x + 90, cy, w - 180, 24), _subject ?? "", BanRules.AppealSubjectMax, _pField);
                if (!string.Equals(ns, _subject, StringComparison.Ordinal)) { _subject = ns; _idem = null; }
                cy += 28;
                GUI.Label(new Rect(x, cy, 200, 20), I18n.Tr("Message"), _pLabel);
                GUI.Label(new Rect(x + w - 80, cy, 80, 20), (_body ?? "").Length + "/" + BanRules.AppealBodyMax, _pSmall);
                cy += 20;
                float areaH = 84f;
                float innerH = Mathf.Max(areaH, BodyHeight(w - 20f) + 8f);
                _bodyScroll = GUI.BeginScrollView(new Rect(x, cy, w, areaH), _bodyScroll, new Rect(0, 0, w - 20f, innerH));
                GUI.SetNextControlName("cr_ban_body");
                string nb = GUI.TextArea(new Rect(0, 0, w - 20f, innerH), _body ?? "", BanRules.AppealBodyMax, _pArea);
                if (!string.Equals(nb, _body, StringComparison.Ordinal)) { _body = nb; _idem = null; }
                GUI.EndScrollView();
                cy += areaH + 6f;
                GUI.enabled = !_sending;
                if (GUI.Button(new Rect(x + w - 140, cy, 140, 28), _sending ? I18n.Tr("Sending...") : I18n.Tr("Send"), _pButton)
                    && ClickGuard.Claim("cr_ban_send"))
                    Send();
                GUI.enabled = true;
                if (!string.IsNullOrEmpty(_status))
                {
                    var prev = GUI.color;
                    GUI.color = _statusOk ? new Color(0.7f, 1f, 0.7f) : new Color(1f, 0.6f, 0.5f);
                    GUI.Label(new Rect(x, cy, w - 150, 40), _status, _pSmall);
                    GUI.color = prev;
                }
                cy += 34;

                // The thread: the player's own messages and the admins' answers.
                GUI.Label(new Rect(x, cy, w, 20), I18n.Tr("Your messages to the admins"), _pLabel);
                cy += 22;
                float listH = bottomRow - 8f - cy;
                if (listH >= 40f) DrawThread(new Rect(x, cy, w, listH));
            }

            // Bottom row: Delete my data (armed), Close.
            if (!_deleteArmed)
            {
                GUI.enabled = !_deleting;
                if (GUI.Button(new Rect(x, bottomRow, 170, 28), I18n.Tr("Delete My Data"), _pButton) && ClickGuard.Claim("cr_ban_delete"))
                    _deleteArmed = true;
                GUI.enabled = true;
            }
            else
            {
                if (GUI.Button(new Rect(x, bottomRow, 220, 28), I18n.Tr("Confirm — really delete"), _pButton) && ClickGuard.Claim("cr_ban_delete_confirm"))
                    DeleteMyData();
                if (GUI.Button(new Rect(x + 228, bottomRow, 90, 28), I18n.Tr("Cancel"), _pButton) && ClickGuard.Claim("cr_ban_delete_cancel"))
                    _deleteArmed = false;
            }
            if (!string.IsNullOrEmpty(_deleteStatus))
                GUI.Label(new Rect(x + 330, bottomRow + 4, w - 450, 24), _deleteStatus, _pLabel);
            if (GUI.Button(new Rect(x + w - 110, bottomRow, 110, 28), I18n.Tr("Close"), _pButton) && ClickGuard.Claim("cr_ban_close"))
                ClosePage();
        }

        private static void DrawThread(Rect area)
        {
            float iw = area.width - 24f;
            if (_threadMeasuredGen != _threadGen || Math.Abs(iw - _threadMeasuredW) > 0.5f)
            {
                _threadMeasuredGen = _threadGen;
                _threadMeasuredW = iw;
                _itemHeights.Clear();
                _threadContentH = 0f;
                foreach (var it in _thread)
                {
                    float hh = 18f;
                    if (!string.IsNullOrEmpty(it.Subject)) hh += _pSubject.CalcHeight(new GUIContent(it.Subject), iw);
                    hh += _pReason.CalcHeight(new GUIContent(it.Body ?? ""), iw) + 10f;
                    _itemHeights.Add(hh);
                    _threadContentH += hh;
                }
                if (!string.IsNullOrEmpty(_threadCursor)) _threadContentH += 32f;
            }
            if (_thread.Count == 0)
            {
                string t = _threadLoading || !_threadLoaded ? I18n.Tr("Loading...")
                         : _threadFailed ? I18n.Tr("Could not load the messages.")
                         : I18n.Tr("No messages yet.");
                GUI.Label(new Rect(area.x, area.y, area.width, 22), t, _pSmall);
                return;
            }
            _threadScroll = GUI.BeginScrollView(area, _threadScroll, new Rect(0, 0, iw, Mathf.Max(_threadContentH, area.height)));
            float yy = 0f;
            for (int i = 0; i < _thread.Count && i < _itemHeights.Count; i++)
            {
                var it = _thread[i];
                float hh = _itemHeights[i];
                // Only what is in view is painted.
                if (yy + hh >= _threadScroll.y && yy <= _threadScroll.y + area.height)
                {
                    var prev = GUI.color;
                    GUI.color = it.FromAdmin ? new Color(1f, 0.85f, 0.5f) : new Color(0.7f, 0.85f, 1f);
                    GUI.Label(new Rect(0, yy, iw, 18), BanRules.SenderLabel(it) + "  " + ShortTime(it.CreatedAt), _pSmall);
                    GUI.color = prev;
                    float sy = yy + 18f;
                    if (!string.IsNullOrEmpty(it.Subject))
                    {
                        float sh = _pSubject.CalcHeight(new GUIContent(it.Subject), iw);
                        GUI.Label(new Rect(0, sy, iw, sh), it.Subject, _pSubject);
                        sy += sh;
                    }
                    GUI.Label(new Rect(0, sy, iw, hh - (sy - yy) - 8f), it.Body ?? "", _pReason);
                }
                yy += hh;
            }
            if (!string.IsNullOrEmpty(_threadCursor))
            {
                GUI.enabled = !_threadLoading;
                if (GUI.Button(new Rect(0, yy + 2f, 220, 26), I18n.Tr("Show older messages"), _pButton) && ClickGuard.Claim("cr_ban_older"))
                    FetchThread(true);
                GUI.enabled = true;
            }
            GUI.EndScrollView();
        }

        // The composer's height, measured once per (text, width) (#237).
        private static string _bodyMeasured;
        private static float _bodyMeasuredW = -1f, _bodyH;
        private static float BodyHeight(float width)
        {
            string b = _body ?? "";
            if (!string.Equals(b, _bodyMeasured, StringComparison.Ordinal) || Math.Abs(width - _bodyMeasuredW) > 0.5f)
            {
                _bodyMeasured = b;
                _bodyMeasuredW = width;
                _bodyH = _pArea.CalcHeight(new GUIContent(b), width);
            }
            return _bodyH;
        }

        private static string ShortTime(string iso)
        {
            if (string.IsNullOrEmpty(iso)) return "";
            string s = iso.Length >= 16 ? iso.Substring(0, 16).Replace('T', ' ') : iso;
            bool utc = iso.EndsWith("Z", StringComparison.Ordinal) || iso.EndsWith("+00:00", StringComparison.Ordinal);
            return utc ? s + " UTC" : s;
        }
    }
}
