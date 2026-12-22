using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using Photon.Pun;
using UnityEngine;

namespace CompetitiveRounds
{
    public static class CompetitiveUI
    {
        public static int LastKnownLevel = -1;

        // FPS
        private static float fpsTimer = 0f;
        private static int fpsCnt = 0;
        private static float fpsVal = 0f;
        private static GUIStyle fpsStyle;
        private static string fpsLabel = "";
        private static float fpsLabelWidth = 60f;
        private static bool fpsLabelShowFps, fpsLabelShowRegion;

        // Notification (IMGUI)
        private static string notifText = "";
        private static Color notifColor = Color.white;
        private static float notifTimer = 0f;
        private static List<QueuedNotif> notifQueue = new List<QueuedNotif>();
        /// <summary>While unscaled time is below this, the notification slot
        /// belongs to a match-critical cue: ordinary toasts are DROPPED for
        /// the duration rather than replacing it (Aug 12 review r2/r3).</summary>
        private static float notifCriticalUntil = 0f;
        private struct QueuedNotif { public string text; public Color color; public float dur; }
        /// <summary>FIX 1 M1: the slot's text was made by an admin or artist page
        /// (ShowAdminNotification). Every other writer of the slot
        /// clears it. DropAdminNotifications erases such a text, and DropAdminData calls it at
        /// every departure from a page and at the end of the authority; the draw erases it
        /// when its time is up.</summary>
        private static bool notifAdmin;
        private static GUIStyle notifStyle;

        // Match status
        private static GUIStyle statusStyle;

        public static void ToggleOverlay() => NativeUI.Toggle();

        /// <summary>Returns whether the toast was actually placed in the slot
        /// (Sept 4, idle-close r1 MEDIUM 4): a caller that promises the player a
        /// warning must not act on a toast this surface dropped.</summary>
        public static bool ShowNotification(string text, Color color, float duration = 5f)
        {
            if (!Plugin.ShowNotifications.Value) return false;
            // A critical cue owns the slot for its whole duration (Aug 12
            // review r2): ordinary toasts write the same three fields, so an
            // FFA pick toast landing a second after the leave-confirm cue
            // erased it while the 4s gate stayed armed — the player sees
            // "nothing happened". Ordinary toasts are DROPPED for that window,
            // not queued: this surface is latest-wins by design, and queueing
            // them (self-audit) let a busy FFA stack minutes of stale toasts
            // that then replayed out of context.
            if (Time.unscaledTime < notifCriticalUntil) return false;
            // L10n chokepoint for the IMGUI toast surface (Codex client
            // review find 7): these render via GUI.Label, never through
            // UIFactory, so without this the exact catalogue entries for
            // toast strings were unreachable. Tr is identity for unknown /
            // interpolated strings.
            try { text = I18n.Tr(text); } catch { }
            notifText = text;
            notifColor = color;
            notifTimer = duration;
            notifAdmin = false;
            return true;
        }

        /// <summary>FIX 1 M1: the toast of an admin or artist page (the moderation,
        /// ban, quarantine, artist, alert, cosmetic review and flag review results). It
        /// shows as ShowNotification does and is erased with its page and with the
        /// authority (DropAdminNotifications).</summary>
        internal static bool ShowAdminNotification(string text, Color color, float duration = 5f)
        {
            bool placed = ShowNotification(text, color, duration);
            if (placed) notifAdmin = true;
            return placed;
        }

        /// <summary>FIX 1 M1: closes and erases the toast an admin page made. No admin page
        /// queues a toast (QueueNotification's callers are the match, series, gold and
        /// server-notice toasts), so the slot is the only place one stands. Called by
        /// DropAdminData (each departure from a page, and the end of the authority).</summary>
        internal static void DropAdminNotifications()
        {
            if (notifAdmin) DropAdminNotificationSlot();
        }

        private static void DropAdminNotificationSlot()
        {
            notifText = "";
            notifTimer = 0f;
            notifAdmin = false;
        }

        /// <summary>Item 19: is the toast slot showing exactly this text right
        /// now (translated the way ShowNotification translates it, timer
        /// live)? A read of the two statics above; writes nothing. The timer
        /// half is load-bearing: notifText is never cleared when a toast
        /// expires, so a text-only test would suppress a message forever.</summary>
        internal static bool IsShowing(string raw)
        {
            string t = raw;
            try { t = I18n.Tr(raw); } catch { }
            return notifTimer > 0f && notifText == t;
        }

        public static void QueueNotification(string text, Color color, float duration = 5f)
        {
            if (!Plugin.ShowNotifications.Value) return;
            try { text = I18n.Tr(text); } catch { }
            notifQueue.Add(new QueuedNotif { text = text, color = color, dur = duration });
        }

        /// <summary>Match-critical toast: bypasses the optional
        /// ShowNotifications preference AND owns the slot for its duration.
        /// Reserved for TERMINAL, ACTIONABLE cues — ones instructing a manual
        /// action that nothing will retry (leave-to-menu after an opponent
        /// DC, requeue after a failed join, the 2v2 start timeout). Every
        /// such cue added here also narrows what ordinary toasts can show,
        /// so do not reach for it for anything a player can miss safely.</summary>
        public static void ShowNotificationCritical(string text, Color color, float duration = 5f)
        {
            try { text = I18n.Tr(text); } catch { }
            notifText = text;
            notifColor = color;
            notifTimer = duration;
            notifAdmin = false;
            notifCriticalUntil = Time.unscaledTime + duration;
            // A critical cue OWNS the whole notification surface for its
            // duration (#356), and the set band is part of that surface. This
            // is a no-op for every pre-existing caller: the band can only be
            // non-empty once something calls ShowNotificationSet.
            notifSetEntries.Clear();
        }

        // ── Multi-entry notification band (item 10) ───────────────────────
        // The single slot above is LATEST-WINS and the notifQueue serialises
        // in TIME, so a caller that raises N toasts in one loop shows exactly
        // one of them (the FFA manifest apply, which announces every player's
        // pick, is the reported case). This is a SECOND, parallel surface that
        // shows a whole SET at once, laid out horizontally across the bottom.
        //
        // It is deliberately parallel rather than a replacement: every
        // existing ShowNotification / QueueNotification / ShowNotificationCritical
        // caller keeps the exact single-slot renderer it has today, byte for
        // byte, and the only interaction is that the single toast lifts by the
        // band's height while the band is on screen (a state that cannot
        // occur at all until something calls ShowNotificationSet).
        public struct NotifSetItem
        {
            public string text;
            public Color color;
            public NotifSetItem(string text, Color color) { this.text = text; this.color = color; }
        }

        private class NotifSetEntry
        {
            public string text;
            public Color color;
            public float until;    // Time.unscaledTime deadline (per-entry expiry)
            public Rect rect;      // laid out lazily; see LayoutNotificationSet
            public bool shown;     // survived the overflow cull
        }

        private static readonly List<NotifSetEntry> notifSetEntries = new List<NotifSetEntry>();
        private static GUIStyle notifSetStyle;
        private static int notifSetLayoutWidth = -1;   // Screen.width the layout was built for
        private static int notifSetLayoutCount = -1;   // entry count it was built for
        private static float notifSetRowH = 0f;
        private static string notifSetOverflowText = "";
        private static Rect notifSetOverflowRect;
        /// <summary>Hard per-cell character cap. Bounds the width budget at the
        /// SOURCE so no single entry can ever exceed the band (see the budget
        /// model on LayoutNotificationSet).</summary>
        private const int NOTIF_SET_MAX_CHARS = 34;

        /// <summary>Show a whole SET of short messages together, as one
        /// horizontal band across the bottom. Latest set wins (same semantics
        /// as the single slot); every entry carries its own expiry.
        /// Respects BOTH the ShowNotifications preference and the
        /// critical-cue window, exactly like ShowNotification.
        ///
        /// L10N TRAP — READ BEFORE CONVERTING A CALLER. This is NOT a harvest
        /// site: tools/i18n_extract.py matches
        /// `ShowNotification(?:Critical)?\s*\(`, which "ShowNotificationSet("
        /// deliberately does not satisfy (its argument is a list, not a
        /// literal). So moving an existing single-message call that passes a
        /// string literal onto this method RETIRES that string's translations
        /// in every locale (#289/#357).
        /// NOTE: do NOT write an example call with a quoted argument in this
        /// comment — the extractor matches the call pattern without stripping
        /// comments, so it harvests the example itself as a bogus catalogue
        /// key. It did exactly that once ('some text').
        /// Callers must build each entry's text through
        /// I18n.Tr / I18n.TrF with the LITERAL at their own call site — which
        /// is also where the key belongs, since only the caller knows the
        /// sentence.</summary>
        public static void ShowNotificationSet(IList<NotifSetItem> items, float duration = 4.5f)
        {
            if (items == null || items.Count == 0) return;
            if (!Plugin.ShowNotifications.Value) return;
            // Same rule as the single slot: while a critical cue owns the
            // surface, an ordinary push is DROPPED, not queued (#356).
            if (Time.unscaledTime < notifCriticalUntil) return;
            notifSetEntries.Clear();
            float until = Time.unscaledTime + duration;
            for (int i = 0; i < items.Count; i++)
            {
                string t = items[i].text ?? "";
                // Rich-text neutralisation is the CALLER's job for anything it
                // sources from a player (the FFA path already runs display
                // names through GameStateWatcher.StripRichText); the band's
                // own style additionally has richText OFF, so a tag that slips
                // through renders literally instead of colouring the band.
                try { t = I18n.Tr(t); } catch { }
                if (t.Length > NOTIF_SET_MAX_CHARS)
                    t = t.Substring(0, NOTIF_SET_MAX_CHARS - 2) + "..";
                if (t.Length == 0) continue;
                notifSetEntries.Add(new NotifSetEntry
                { text = t, color = items[i].color, until = until });
            }
            notifSetLayoutWidth = -1;   // force a fresh layout
        }

        // Match-found notification sound
        private static AudioClip matchFoundClip;
        private static GameObject soundObj;

        public static void PlayMatchFoundSound()
        {
            try
            {
                if (matchFoundClip == null)
                {
                    int sampleRate = 44100;
                    float dur = 0.45f;
                    int samples = (int)(sampleRate * dur);
                    matchFoundClip = AudioClip.Create("MatchFound", samples, 1, sampleRate, false);
                    float[] data = new float[samples];
                    int half = samples / 2;
                    for (int i = 0; i < samples; i++)
                    {
                        float t = (float)i / sampleRate;
                        float freq = i < half ? 660f : 880f; // two-tone ascending
                        data[i] = Mathf.Sin(2f * Mathf.PI * freq * t) * 0.35f;
                        // Fade within each tone
                        float pos = i < half ? (float)i / half : (float)(i - half) / (samples - half);
                        float env = Mathf.Clamp01(pos * 10f) * Mathf.Clamp01((1f - pos) * 5f);
                        data[i] *= env;
                    }
                    matchFoundClip.SetData(data, 0);
                }
                if (soundObj == null)
                {
                    soundObj = new GameObject("CR_Sound");
                    soundObj.hideFlags = HideFlags.HideAndDontSave;
                    UnityEngine.Object.DontDestroyOnLoad(soundObj);
                }
                var src = soundObj.GetComponent<AudioSource>();
                if (src == null) src = soundObj.AddComponent<AudioSource>();
                src.clip = matchFoundClip;
                src.volume = 0.7f;
                src.Play();
            }
            catch (Exception ex)
            {
                Plugin.Log.LogWarning($"[SOUND] Match found sound failed: {ex.Message}");
            }
        }

        public static void ResetStyles() { }

        public static void CacheRaycasters() { }

        public static void MarkDirty() => NativeUI.MarkDirty();

        /// <summary>Called from Update. Ticks the native UI.</summary>
        public static void Tick()
        {
            // Second, independent release path for the chat input lock: this call
            // site is try/caught in Plugin.Update, so it survives an OnGUI that
            // throws every frame (bug #128, FINDING 6).
            TickChatLockWatchdog();
            // Bug 213: keep the published chat-mute marker in step with the
            // config. The M hotkey publishes directly and OnJoinedRoom
            // republishes per room, but ShowIngameChat is ALSO writable from
            // the F5 Settings toggle — a surface this file does not own — so
            // this reconciler makes the marker correct no matter which path
            // changed the value. Nearly free: PublishChatMuteState reads one
            // dictionary entry and returns when the value already matches, so
            // the 2s throttle is about the InRoom check, not the write.
            if (Time.unscaledTime - chatMutePublishTickAt > 2f)
            {
                chatMutePublishTickAt = Time.unscaledTime;
                PublishChatMuteState();
            }
            // Item 17: the ChatChannel tap is read from the PHYSICAL key stream
            // once a frame (KeybindRules.TapDetector over every KeyCode member,
            // the typed text and, fix pass 3 M1, the key-down messages the game
            // thread took from its queue since the previous frame, drained from
            // an event accumulator), not from IMGUI events: a key pressed with
            // it - also in the same frame as a click - or a modifier use
            // disarms the tap, and so does a keyboard press no KeyCode names,
            // also one that went down and up between two frames, whenever that
            // event source is live.
            try { if (Keybinds.ChatChannelTapped(chatInputOpen)) CycleChatSendChannel(); }
            catch (Exception e) { VanillaFixSupport.DiagLimited("KeybindChatTap", "[KEYBIND] chat tap: " + e.Message, 3); }
            // The ban page (ask 2026-11-13): closes when the ban ends or its
            // draw stops, and holds the EventSystem's navigation while open.
            try { BanUI.Tick(); } catch { }
            NativeUI.Tick();
        }

        private static float chatMutePublishTickAt = -999f;

        // ── The modal set, defined ONCE ─────────────────────────────────────
        // Three hand-maintained copies of "is a modal on screen" used to exist:
        // the click-blocker assignment in DrawUI, DrawChatInput's T/M guard and
        // DrawQuickChat's open guard (Q since Aug 31). They had drifted — neither hotkey guard
        // listed the generic yes/no confirm (DrawConfirm) or the spectator
        // leave menu, so pressing M behind either cycled and PERSISTED the chat
        // overlay mode underneath it and toasted about it, and Y opened the
        // quick-chat popup behind it (Aug 12 UI review).
        // Adding the missing flag to each copy would leave the next one to
        // drift the same way, so the list itself is now the single source of
        // truth and the copies are gone (#310: remove the reachability, don't
        // add an exception to it).
        //
        // BackdroplessModalOpen — modals that paint IMGUI with no uGUI backdrop
        // of their own, so clicks behind them have to be absorbed explicitly on
        // BOTH input paths (#141/#200). This is exactly the old anyModal list.
        private static bool BackdroplessModalOpen =>
               bugModalOpen || logViewerOpen || bugAdminOpen
            || adminPromptOpen
            // ArtistPromptOpen is itself a composite: artist input, artist
            // picker, player search, cosmetic test, cosmetic review.
            || ArtistPromptOpen
            || cosReleaseOpen
            || flagEvidenceOpen
            || NativeUI.CustomBetPromptOpen || NativeUI.LfpPromptOpen
            // Spectator leave-confirm and the generic yes/no confirm: both
            // backdrop-less, so a click outside their box would otherwise reach
            // the very rows they exist to guard.
            || SpectatorHud.MenuOpen
            || confirmOpen
            // Sept 6 mail: the report-reason picker (IMGUI, backdrop-less).
            || MailUI.ModalOpen
            // Sept 6 item c: the full-screen IMGUI session report over the F5 page.
            || SessionReportView.Active
            // The ban page (ask 2026-11-13): IMGUI over whatever screen is up.
            || BanUI.PageOpen
            // Ask 14: the player report form and the admins' report viewer (IMGUI,
            // backdrop-less).
            // Ask 2026-11-24: the Bans page's details editor and links window (the
            // same kind of surface).
            || BanAdminUI.AnyOpen
            || PlayerReportUI.AnyOpen;

        // AnyModalOwnsInput — the above PLUS every modal that raises its own
        // uGUI backdrop. A backdrop absorbs EventSystem clicks; NOTHING absorbs
        // a raw keystroke, so every keyboard hotkey (T, M, Y) must consult THIS
        // one, not the click-blocker set. Consent is included via
        // !DataConsentAsked for the same reason.
        //
        // quickChatOpen is deliberately ABSENT: the popup is itself one of the
        // hotkey surfaces gated by this property, so including it would make
        // DrawChatInput's guard close the popup that DrawQuickChat is drawing.
        // Each consumer ORs it in explicitly where it means "a modal is up".
        //
        // Sept 7 item 1: the utility popup (Mail / Music, its own uGUI backdrop)
        // joins here — ONE term that covers ModalBlockInput and the three hotkey
        // guards. OtherModalOwnsInput is the same set WITHOUT the popup's own
        // term: NativeUI.OpenUtilityPopup refuses while it is true, so a modal
        // raised elsewhere never sits under a popup.
        internal static bool OtherModalOwnsInput =>
               BackdroplessModalOpen
            || NativeUI.InfoPopupOpen || NativeUI.TournBetsPopupOpen
            || NativeUI.RecentTournPopupOpen
            || NativeUI.PickerOpen || NativeUI.LangPromptOpen
            // Sept 8 r1b M1: the card preview's backdrop is a raw ClickHandler with
            // no occlusion test, so the Card Stats rows under it stayed live and a
            // backdrop click could open ANOTHER preview instead of dismissing this one.
            || NativeUI.CardPreviewOpen
            // Sept 12 (Player Cards): the full-screen card view raises its own
            // uGUI backdrop over the binder. Without this term the backdrop
            // click that dismissed it ALSO reached the armed Discard on the
            // tile beneath, in the same click (#141/#200).
            || PlayerCardsUI.CardPopupOpen
            // BINDER-UI-1 T2-1: the trade's confirm view is a full-screen uGUI
            // surface with its own backdrop; the page's raw handlers beneath it
            // (the tray, the rows, the binder's cards) take no click while it stands.
            || PlayerCardsUI.ConfirmOpen
            // BINDER-UI-1 B3: the binder's player match list paints (IMGUI)
            // over the cards, whose raw ClickHandlers would otherwise take the
            // same click; while it is drawn it owns the clicks, and a click
            // beside it only closes it (true only while it was drawn this
            // frame or the last, so it can never hold the page).
            || PlayerCardsUI.PlayerListOwnsInput
            // (The title ladders' tier popup was a term here until the
            // five-tier build replaced it with a dropdown inside the Shop's
            // own list: no backdrop, nothing to own input for.)
            || !Plugin.DataConsentAsked;
        private static bool AnyModalOwnsInput => OtherModalOwnsInput || NativeUI.UtilityPopupOpen;

        /// <summary>What the main menu's own rows yield to: the F5 menu and every
        /// input owner of the mod. The broadcast seat's menu press refuses while this
        /// is true, and so does a click on an avatar choice under the game's preset
        /// grid (AvatarGridControls.Step).</summary>
        internal static bool InputOwnedOverMenu =>
               NativeUI.IsOpen || OtherModalOwnsInput
            || NativeUI.UtilityPopupOpen || quickChatOpen || danceWheelOpen;

        /// <summary>Item 13: the raw-keystroke gate, named ONCE. It is what
        /// ClickHandler.ModalBlockInput is written from, and it is the first
        /// thing the settings page's keyboard poll reads, live, so a modal
        /// that opens this frame already owns the keys (ModalBlockInput is
        /// written from OnGUI and is one frame stale in Update).</summary>
        internal static bool KeyboardInputOwnedByModal => AnyModalOwnsInput || quickChatOpen || danceWheelOpen;

        /// <summary>Item 13: the T-chat box is a typing surface but not a
        /// modal (it can be open over the F5 page, and it must not block
        /// clicks), so it is not in the gate above; the settings keyboard poll
        /// reads this beside it so a space typed into chat never presses a
        /// settings row.</summary>
        internal static bool ChatTypingOwnsKeyboard => chatInputOpen;

        // Sept 8 item 1: IMGUI is painted after the mod's uGUI canvases, so a page's
        // IMGUI (the search boxes, the hover graphs, the session report, the shop
        // previews, the ranked-hint callout) drew OVER the Music/Mail popup's
        // backdrop and box. Input was already gated (AnyModalOwnsInput); only the
        // paint order was wrong. Every PAGE-level IMGUI draw checks this ONE
        // predicate - the popups' own IMGUI (the mail composer, confirms, the
        // recipient picker) and the global overlays do not.
        // PopupCoversPage = a uGUI surface on the overlay canvas covers the page.
        // The metric/card picker is such a surface too (design round HIGH: with
        // both fields painted, typing reached the Compare filter under the
        // picker), so PageImguiHidden includes it and the picker's OWN field is
        // drawn alone, after the block, while no popup covers the picker.
        internal static bool PopupCoversPage =>
               NativeUI.UtilityPopupOpen || NativeUI.InfoPopupOpen
            || NativeUI.TournBetsPopupOpen || NativeUI.RecentTournPopupOpen
            || NativeUI.CardPreviewOpen
            || PlayerCardsUI.CardPopupOpen
            || PlayerCardsUI.ConfirmOpen   // BINDER-UI-1 T2-1: the binder's search fields are page IMGUI under it
            // Sept 8 r1b L2: the language chooser is a backdrop modal too (Home has the
            // ranked-hint callout + caret as page IMGUI).
            || NativeUI.LangPromptOpen;
        // Client fold fix 1 (M4): the player report form and the admins' report
        // viewer are IMGUI surfaces over the F5 page with no uGUI backdrop. They
        // are drawn before the page block, so while either is open the page's
        // fields would still take clicks outside the report's box and keys once
        // focused; PlayerReportUI.AnyOpen hides the page block like a popup does,
        // and BanAdminUI.AnyOpen (the Bans page's two windows) the same way.
        // The report's own children (the list picker, the log preview) are not
        // page IMGUI and are drawn after the block, as before.
        internal static bool PageImguiHidden => PopupCoversPage || NativeUI.PickerOpen || BanAdminUI.AnyOpen || PlayerReportUI.AnyOpen;

        /// <summary>Called from OnGUI. FPS + notifications + match status. The server-down
        /// banner moved to the F5 menu (NativeUI.RefreshServerBanner) — it was constantly
        /// firing in-game during quiet periods + felt obtrusive.</summary>
        public static void DrawUI()
        {
            // FIRST, before anything that can throw: releases the chat input lock
            // if the box stopped rendering (bug #128 — see TickChatLockWatchdog).
            TickChatLockWatchdog();
            // The ban band (ask 2026-11-13, B5): the first claim on the
            // top-centre column, so nothing paints over it; Repaint only, no
            // control, its own try so it can never starve what follows.
            try { BanUI.DrawBand(); } catch { }
            // Spectator blackout/HUD draws EARLY (#255): it must not be
            // starveable by a later overlay throwing, and everything after it
            // may legitimately paint on top (notifications, Tab stats, chat).
            SpectatorHud.Draw();
            // Broadcast stat panels (SCR Broadcast §4) sit directly above the
            // spectator layer: self-gating (broadcast identity + director +
            // activated session), a no-op everywhere else.
            BroadcastHud.Draw();
            // Post-session report screens (W7, Aug 19): broadcast seat only,
            // idle-time only — self-gating no-op everywhere else. Draws under
            // notifications/chat so operator-facing surfaces stay on top.
            PostSessionReport.Draw();
            // Music credit line (bottom-left): broadcast attribution / opt-in
            // now-playing toast. Drawn EARLY on purpose — chat input, the
            // debug input overlay and every modal paint over it.
            DrawMusicCredit();
            DrawFPS();
            DrawH2HBanner();          // Release B §1: "vs NAME · last played · H2H" (10 s)
            DrawLagNotices();   // Release B §4: opt-in network notices under the corner label
            DamageNumbers.Draw();     // v1.41.0 item 21: damage/heal numbers, under the board and every modal
            TabStatsOverlay.Draw();   // hold-Tab scoreboard (bug batch item 3)
            if (!PageImguiHidden)   // Sept 8 item 1: page IMGUI never paints over a popup
            {
                PlayerEffectCosmetic.DrawPreview();  // shop effect preview (IMGUI sim, always above the menu)
                DrawDancePreview();   // dance shop preview puppet (Aug 31 item 5)
            }
            DrawSpawnSpotlight();
            // Item 10: the horizontal multi-entry band draws BEFORE the single
            // slot, because DrawNotification reads NotificationSetLift() to
            // step above it and must see this pass's freshly-ticked state.
            DrawNotificationSet();
            DrawNotification();
            DrawSpectatorRoster();   // fighter-side "Spectators (N)" (design §6.8)
            DrawFfaScoreStrip();
            DrawMatchStatus();
            DrawInGameChat();
            DrawChatInput();
            DrawQuickChat();   // §2.6 hold-Q radial quick-chat wheel (Aug 31)
            DrawDanceWheel();  // hold-E dance wheel (Aug 31 item 5)
            DrawDanceCountdown();   // bug 341: countdown ring over the LOCAL dancer only
            DrawAdminPrompt();
            DrawConfirm();
            DrawBugReportModal();
            try { BanUI.DrawPage(); } catch { }   // the ban page (ask 2026-11-13, B5)
            // The Bans page's windows (ask 2026-11-24): a throw closes them and
            // the rest of the frame goes on (BanAdminUI.Failed).
            try { BanAdminUI.Draw(); BanAdminUI.UseUpPointerBehind(); }
            catch (Exception ex) { BanAdminUI.Failed(ex); }
            DrawBugReportAdminViewer();
            // Ask 14: ahead of the log preview and the list picker, which the
            // form opens and which therefore have to draw on top of it.
            PlayerReportUI.Draw();
            PlayerReportUI.DrawAdmin();
            PlayerReportUI.UseUpPointerBehind();   // M4: the report screens' IMGUI backdrop
            DrawLogViewerModal();
            DrawBlockDebug();  // debug-only; toggle via BlockDebugEnabled below
            DrawInputOverlay();
            // V3 P4.2: the non-modal FFA readmission bar. Drawn before the
            // session report, so the report (and any popup) covers it.
            if (!PageImguiHidden) { try { FfaReadmit.DrawBar(); } catch { } }
            // v1.28: the physical "match-found stuck" escape-hatch overlay is retired.
            // Its real target — the EscapeMenuHandler/SetInputActive NRE that wedged
            // Escape and locked inputs — is now fixed in code (PlayerManagerSetInputActiveNullGuard
            // + EscapeMenuToggleEscFinalizer in PerfPatches.cs). The overlay also false-
            // positived during normal matchmaking (being in the queue room legitimately
            // looks like "in a room with no match"), which is the flicker Sid reported.
            // DrawMatchFoundStuckOverlay();  // intentionally not called — kept for reference
            // Sept 8 item 1: the page-level IMGUI block. Painted only while no
            // overlay-canvas popup is up (PageImguiHidden) - IMGUI would otherwise
            // draw over the popup. The popups' own IMGUI below is NOT inside.
            if (!PageImguiHidden)
            {
                DrawCardHoverTooltip();
                DrawScoreHoverGraph();
                DrawFpsHoverGraph();
                // Sept 6 item c: above the F5 hover popups. The search fields below
                // are painted AFTER it (IMGUI stacks by call order), so since board
                // row 30b each of them - and the picker's field, the admin player
                // search and the ranked callout further down - stands down while the
                // report is open: no paint, no input, focus flag false
                // (SessionReportRules.PageElementMayDraw). The rest drawn after it
                // is a modal, a toast or an alert strip meant to sit on top; that
                // census is ON_TOP in test_session_report_overlay_guard.py. The FFA
                // and 1v2 tabs' row hover tooltips paint from their own behaviours'
                // OnGUI, outside this order, and ask the same rule; that test also
                // classifies every behaviour with an OnGUI.
                SessionReportView.Draw();
                DrawCompareSearch();
                DrawLeaderboardSearch();
                DrawCardStatsSearch();   // Aug 31 — Card Stats card search
                DrawShopSearch();     // SHOP-REDESIGN-1 — the shop's search
                DrawHistorySearch();  // Bug 263 — My Stats opponent search
                DrawInfoSearch();     // Aug 23 r2 — Info library article search
                DrawAdminSearch();    // ADMIN-UI-1: the admin pages' search field
                DrawBinderSearch();   // BINDER-UI-1 B2 — the binder's card search
                DrawBinderPlayerSearch();   // BINDER-UI-1 B3 — the binder's player search and its match list
            }
            // The picker's own search field, alone: the picker is one of the surfaces
            // the block hides under (its field and the page's must not share focus).
            // M4: a report screen over the picker hides its field as well.
            if (NativeUI.PickerOpen && !PopupCoversPage && !PlayerReportUI.AnyOpen)
                DrawPickerSearch();   // Aug 6 item 2 — searchable metric/card dropdown
            // The shop's trail preview stands on a uGUI canvas ABOVE the popups'
            // (30001 vs 30000) and follows the cursor, so it would paint through
            // whatever covers the page. Shop fix 9 (rules 6 and 14): while the shop's
            // own artist picker alone covers the Shop, the same trail goes on behind
            // the picker, and above again when it closes. Every other cover ends it in
            // the frame it opens: a popup (also one over that picker), the report
            // windows, the Bans page's windows, any other picker, and a picker over a
            // page that is not the Shop. A window that hides no page (the admins' picker
            // of an artist) ends it over the shop's picker, and leaves it alone otherwise.
            if (TrailPreview.IsActive)
            {
                var shopPicker = NativeUI.ShopPickerCover;
                var place = ShopRules.TrailUnder(PageImguiHidden, NativeUI.IsOpen && NativeUI.CurrentTab == 4, shopPicker != null,
                    PopupCoversPage || BackdroplessModalOpen);
                if (place == ShopRules.TrailPlace.Stop) TrailPreview.Stop();
                else TrailPreview.Under(place == ShopRules.TrailPlace.Behind ? shopPicker : null);
            }
            DrawMapColorToast();
            DrawCustomBetPrompt();
            DrawLfpPrompt();
            DrawArtistInput();
            DrawArtistPicker();
            DrawPlayerSearch();
            MailUI.DrawImgui();   // Sept 6 mail: composer fields over their uGUI anchors + the report modal
            if (!PageImguiHidden) DrawCosmeticTestPreview();   // Sept 8 item 1
            DrawCosmeticReview();
            DrawCosmeticReleaseQueue();
            DrawFlagEvidence();
            DrawLeaverBanner();
            DrawTournamentBanner();
            DrawRoomRulesBanner();    // Sept 15: persistent same-cards strip, docked under the top-centre stack
            // Block clicks to the F5 page behind any open IMGUI modal (lopi #14:
            // clicks on the bug-report form were also hitting F5 buttons underneath).
            // TWO independent input paths must be blocked: the uGUI EventSystem
            // (SetClickBlocker's raycast-absorbing Image) AND the mod's own
            // ClickHandler poller, which hit-tests the mouse button itself
            // and ignores the uGUI blocker (bug #75 — artist price/stock modal).
            // Consent modal has its OWN dedicated blocker (EnsureConsentBlocker),
            // which is why it is not in the click-blocker half.
            //
            // Both halves come from the shared predicates above; the only thing
            // stated here is quick chat, which those deliberately exclude.
            // Wave-2 find 10: the quick-chat popup can overlap live F5 buttons —
            // a phrase click must not ALSO fire the shop/queue control
            // underneath, on EITHER input path.
            if (!PageImguiHidden) DrawRankedHintCallout();   // Sept 8 item 1: the callout is IMGUI too
            bool anyModal = BackdroplessModalOpen || quickChatOpen || danceWheelOpen;
            NativeUI.SetClickBlocker(anyModal || Keybinds.CaptureOwnsInput);   // item 17 property 7
            // The raw-poll half additionally covers the modals that DO raise
            // their own uGUI backdrop (info popup, picker, language prompt,
            // consent) — a backdrop stops EventSystem clicks but not a
            // ClickHandler polling the mouse button itself (#141/#200).
            // Adding them to anyModal instead would double-blocker them.
            // Item 17: a keybind capture owns clicks on BOTH paths, but never joins
            // KeyboardInputOwnedByModal - the capture poll reads that gate first.
            ClickHandler.ModalBlockInput = KeyboardInputOwnedByModal || Keybinds.CaptureOwnsInput;
            // Sept 7 item 1 (contract 7 / 1-1a): a backdropless modal is topmost
            // by definition, so while one is up every popup's bypass handlers
            // are inert as well. Single writer, beside ModalBlockInput's. The
            // consent question is such a modal too: it is IMGUI over everything,
            // and on a first start the language prompt can stand under it (F5:
            // the prompt's buttons act by standing under the top surface).
            ClickHandler.BypassSuspended = BackdroplessModalOpen || !Plugin.DataConsentAsked;
            // Consent modal drawn LAST so it paints on top of everything.
            DrawConsentModal();
        }

        /// <summary>First-timer Search-Ranked callout (Spirit, Aug 27):
        /// bouncing gold pointer in the rainbow-tinted button's own row, after
        /// its buttons (under it is the tab bar, over it the player's name; UI
        /// pass 1). IMGUI so it has ZERO layout footprint; anchor rect
        /// read LIVE per draw (#143); display-only, raycast-free by nature.
        /// Geometry and font scale with the uGUI canvas's width-match factor
        /// (r2 nit: fixed pixels read ~half-size on ultrawide). It stands down
        /// while the session report is open (board row 30b): drawn after the
        /// report, it painted over it.</summary>
        private static GUIStyle rankedHintStyle;
        private static void DrawRankedHintCallout()
        {
            try
            {
                if (Event.current == null || Event.current.type != EventType.Repaint) return;
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.RankedHintActive, SessionReportView.Active)) return;
                var anchor = NativeUI.GetRankedHintAnchorRect();
                if (anchor.width < 1f) return;
                float k = Mathf.Clamp(Screen.width / 1920f, 1f, 2f);
                if (rankedHintStyle == null)
                {
                    rankedHintStyle = new GUIStyle(GUI.skin.label)
                    {
                        fontStyle = FontStyle.Bold,
                        alignment = TextAnchor.MiddleCenter,
                        wordWrap = false,
                        richText = false,
                        clipping = TextClipping.Overflow,   // #143: IMGUI metrics clip short rects
                    };
                }
                rankedHintStyle.fontSize = Mathf.RoundToInt(14f * k);
                float bounce = 4f * k * Mathf.Abs(Mathf.Sin(Time.unscaledTime * 3f));
                float w = 300f * k, h = 24f * k;
                float left = Mathf.Min(NativeUI.RankedHintLeft(anchor), Screen.width - w - 28f * k);
                float top = anchor.y + (anchor.height - h) * 0.5f;
                var r = new Rect(left + 24f * k, top, w, h);
                var caret = new Rect(left + bounce, top, 20f * k, h);
                var bg = new Color(0.08f, 0.07f, 0.02f, 0.85f);
                var old = GUI.color;
                GUI.color = bg; GUI.DrawTexture(r, Texture2D.whiteTexture);
                GUI.color = new Color(1f, 0.85f, 0.35f, 1f);
                GUI.Label(r, I18n.Tr("Play your first ranked match here"), rankedHintStyle);
                GUI.Label(caret, "<", rankedHintStyle);
                GUI.color = old;
            }
            catch { }
        }

        // -- Spectator roster (fighter-side, design §6.8) -------------------
        // Compact top-right line while any spectator is in the room. Names
        // come from the cr_spec_roster room property — validated identities
        // published by the master, never NickName (#162: 3s string cache,
        // Repaint draws cached only).
        private static string specRosterLine = "";
        private static float specRosterCachedAt = -999f;

        private static void DrawSpectatorRoster()
        {
            try
            {
                // Spectators see it too (item 4, Aug 10): the spectator HUD
                // never took this over, so spectators had no way to know who
                // else was watching. Same bottom-right line for every seat,
                // fed by the master's server-validated cr_spec_roster names.
                if (Time.unscaledTime - specRosterCachedAt > 3f)
                {
                    specRosterCachedAt = Time.unscaledTime;
                    specRosterLine = "";
                    if (Photon.Pun.PhotonNetwork.InRoom && !Photon.Pun.PhotonNetwork.OfflineMode)
                    {
                        int n = RoomActors.SpectatorCount();
                        if (n > 0)
                        {
                            string names = "";
                            try
                            {
                                var rp = Photon.Pun.PhotonNetwork.CurrentRoom?.CustomProperties;
                                if (rp != null && rp.ContainsKey("cr_spec_roster"))
                                    names = (rp["cr_spec_roster"] as string ?? "").Replace("|", ", ");
                            }
                            catch { }
                            // Neutralise rich-text (IMGUI label, same rule as quick-chat).
                            names = SanitizeForImgui(names);
                            if (names.Length > 60) names = names.Substring(0, 60);
                            specRosterLine = names.Length > 0
                                ? I18n.TrF("Spectators ({0}): {1}", n, names)
                                : I18n.TrF("Spectators ({0})", n);
                        }
                    }
                }
                if (specRosterLine.Length == 0) return;
                var style = GUI.skin.label;
                var prev = GUI.color;
                GUI.color = new Color(1f, 1f, 1f, 0.75f);
                // BOTTOM-right (Sid, playtest #169c): the top-right corner
                // already carries the card bars — the roster was crowding it.
                GUI.Label(new Rect(Screen.width - 420, Screen.height - 28, 412, 22), specRosterLine,
                          new GUIStyle(style) { alignment = TextAnchor.MiddleRight, fontStyle = FontStyle.Bold, clipping = TextClipping.Overflow });
                GUI.color = prev;
            }
            catch { }
        }

        // -- FFA score HUD --------------------------------------------------
        // Fixed slot rows mirror vanilla's small dot counter without relying
        // on its two-team object. Slow state is cached; Repaint only draws
        // cached strings, colors, positions and textures (learning #162).
        private const int FfaHudMaxRows = 10;
        private const int FfaHudNameChars = 12;
        private struct FfaHudRow
        {
            public bool active;
            public bool dead;
            public bool halfDot;
            public string name;
            public Color nameColor;
            public Color dotColor;
            public int fullDots;
            public Rect nameRect;
            public float dotX;
            public float dotY;
        }

        private static readonly FfaHudRow[] ffaHudRows = new FfaHudRow[FfaHudMaxRows];
        private static readonly char[] ffaHudNameBuffer = new char[FfaHudNameChars];
        private static readonly string[] ffaHudFallbackNames =
            { "P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "P9", "P10" };
        private static int ffaHudRowExtent;
        private static int ffaHudLayoutExtent = -1;
        private static int ffaHudScreenWidth = -1;
        private static int ffaHudScreenHeight = -1;
        private static float ffaHudRowsCachedAt = -999f;
        private static float ffaVanillaCounterCheckedAt = -999f;
        private static float ffaHudScale = 1f;
        private static float ffaHudDotSize;
        private static float ffaHudDotPitch;
        private static Rect ffaHudBackingRect;
        private static Rect ffaPickBannerRect;
        private static GUIStyle ffaHudNameStyle;
        private static GUIStyle ffaPickBannerStyle;
        private static Texture2D ffaFullDotTexture;
        private static Texture2D ffaHalfDotTexture;
        private static string ffaPickBannerText = "";
        private static float ffaPickBannerCachedAt = -999f;
        private static int ffaPickBannerSeconds = -1;
        private static bool ffaPickBannerLocal;
        // Aug 8 (Sid): the banner rect is content-fitted at draw time (#237 —
        // never size an IMGUI text rect from a guess); measure cache keyed by
        // (text, fontSize), and the REAL bottom edge for the banners stacked
        // beneath.
        private static Vector2 ffaPickBannerMeasured;
        private static string ffaPickBannerMeasuredText;
        private static int ffaPickBannerMeasuredFont = -1;
        // Band-ABSOLUTE bottom of the pick banner's drawn (or empty) slot; the
        // settings and match-point banners chain off it. Written by
        // DrawFfaPickBanner every Repaint, never by the layout refresh — the
        // refresh runs before the band origin is known.
        private static float ffaPickBannerYMax;
        // The band DrawFfaScoreStrip opens for the three banners: its origin,
        // and the lowest edge any of them painted (still the origin when none
        // did, which is how the band consumes nothing).
        private static float ffaBannerBandTop;
        private static float ffaBannerBandBottom;

        // Bug #132: 5s "FFA starting" countdown between the host's Start and
        // the room join. Realtime clock — the countdown must tick at menu
        // timescale AND inside a casual game being left.
        private static float ffaStartCountdownUntil = -999f;

        public static void ShowFfaStartCountdown(float seconds)
        {
            ffaStartCountdownUntil = Time.realtimeSinceStartup + seconds;
        }

        public static bool FfaStartCountdownActive =>
            Time.realtimeSinceStartup < ffaStartCountdownUntil;

        /// <summary>Codex batch find 15: every path that abandons the pending
        /// join must also retire the banner, or "FFA STARTING..." lies on
        /// screen until the original deadline.</summary>
        public static void CancelFfaStartCountdown()
        {
            ffaStartCountdownUntil = -999f;
        }

        private static void DrawFfaScoreStrip()
        {
            if (Event.current == null) return;
            try
            {
                bool inMatch = FfaMode.InFfaMatch;
                bool pickActive = FfaMode.PickPhaseActive;
                bool startCountdown = Time.realtimeSinceStartup < ffaStartCountdownUntil;
                if (!inMatch && !pickActive && !startCountdown)
                {
                    ffaHudRowsCachedAt = -999f;
                    ffaHudRowExtent = 0;
                    ffaPickBannerText = "";
                    ffaPickBannerSeconds = -1;
                    ffaMpBannerText = "";      // item 10: never survive the match
                    ffaMpSignature = null;
                    return;
                }

                float now = Time.realtimeSinceStartup;
                // Refresh on Layout so the following Repaint performs no
                // string or row-cache allocations.
                if (Event.current.type == EventType.Layout)
                {
                    if (inMatch)
                    {
                        SuppressFfaVanillaCounter(now);
                        if (now - ffaHudRowsCachedAt >= 0.5f)
                        {
                            ffaHudRowsCachedAt = now;
                            RefreshFfaHudRows();
                        }
                    }
                    else ffaHudRowExtent = 0;
                    RefreshFfaPickBanner(now, pickActive);
                    RefreshFfaMatchPointBanner(now, inMatch);
                    return;
                }
                if (Event.current.type != EventType.Repaint) return;

                EnsureFfaHudResources();
                RefreshFfaHudLayout();
                if (inMatch) DrawFfaScoreRows();
                // The three banners below are ONE claimant of the top-centre
                // column: they chain downward off each other through
                // ffaPickBannerYMax, so the band is opened once here and closed
                // with the lowest edge any of them actually painted. Before
                // this they took no part in the column at all and the leaver
                // and tournament bars painted straight across them.
                // (The per-player score rows above are top-LEFT, not in this
                // column, and deliberately claim nothing.)
                ffaBannerBandTop = OpenTopStrip();
                ffaBannerBandBottom = ffaBannerBandTop;
                DrawFfaPickBanner(now);
                DrawFfaSettingsBanner(now);
                DrawFfaMatchPointBanner(now);
                CloseTopStrip(ffaBannerBandBottom);
            }
            catch { }
        }

        private static void EnsureFfaHudResources()
        {
            if (ffaHudNameStyle == null)
            {
                ffaHudNameStyle = new GUIStyle(GUI.skin.label)
                {
                    alignment = TextAnchor.MiddleLeft,
                    fontStyle = FontStyle.Bold,
                    richText = false,
                    clipping = TextClipping.Clip,
                };
                ffaHudNameStyle.normal.textColor = Color.white;
            }
            if (ffaPickBannerStyle == null)
            {
                ffaPickBannerStyle = new GUIStyle(GUI.skin.label)
                {
                    alignment = TextAnchor.MiddleCenter,
                    fontStyle = FontStyle.Bold,
                    richText = false,
                    // #143 — IMGUI metrics run taller than the point size, and
                    // the skin's wordWrap can add a second line; Clip was
                    // shaving GET READY top and bottom (Sid, Aug 8 screenshot).
                    // The rect is content-fitted at draw time; Overflow is the
                    // backstop.
                    clipping = TextClipping.Overflow,
                };
                ffaPickBannerStyle.normal.textColor = Color.white;
            }
            if (ffaFullDotTexture == null)
                ffaFullDotTexture = BuildFfaDotTexture(false, "CR_FFA_FullDot");
            if (ffaHalfDotTexture == null)
                ffaHalfDotTexture = BuildFfaDotTexture(true, "CR_FFA_HalfDot");
        }

        private static Texture2D BuildFfaDotTexture(bool half, string textureName)
        {
            const int size = 32;
            var texture = new Texture2D(size, size, TextureFormat.RGBA32, false);
            texture.name = textureName;
            texture.hideFlags = HideFlags.HideAndDontSave;
            texture.filterMode = FilterMode.Bilinear;
            texture.wrapMode = TextureWrapMode.Clamp;
            var pixels = new Color32[size * size];
            float center = size * 0.5f;
            float radius = center - 1f;
            for (int y = 0; y < size; y++)
            {
                float py = y + 0.5f - center;
                for (int x = 0; x < size; x++)
                {
                    float px = x + 0.5f - center;
                    float alpha = Mathf.Clamp01(radius + 0.5f - Mathf.Sqrt(px * px + py * py));
                    if (half && px > 0f) alpha = 0f; // left half filled
                    pixels[y * size + x] = new Color32(255, 255, 255,
                        (byte)Mathf.RoundToInt(alpha * 255f));
                }
            }
            texture.SetPixels32(pixels);
            texture.Apply(false, true);
            return texture;
        }

        private static void RefreshFfaHudRows()
        {
            for (int i = 0; i < FfaHudMaxRows; i++)
            {
                var empty = ffaHudRows[i];
                empty.active = false;
                empty.name = null;
                ffaHudRows[i] = empty;
            }
            ffaHudRowExtent = 0;

            var pm = PlayerManager.instance;
            if (pm == null || pm.players == null) return;
            foreach (var p in pm.players)
            {
                if (p == null || p.gameObject == null || p.data == null) continue;
                int slot = p.TeamID;
                if (slot < 0 || slot >= FfaHudMaxRows) continue;

                string rawName = null;
                try { rawName = p.data.view?.Owner?.NickName; } catch { }
                Color rawColor = Color.white;
                try
                {
                    // Aug 6 item 7: in FFA every player IS their own team, so the
                    // strip's identity colour is simply that player's equipped body
                    // colour when they have one. Falls through to the vanilla slot
                    // skin (which repeats every 4 slots — see the FFA clamp in
                    // PlayerSkinBank_GetPlayerSkinColors_2v2_Patch) otherwise.
                    // Codex r2 f11: gate on TintsEnabled — with tints off the
                    // bodies render the vanilla slot palette, so the HUD names
                    // and dots must match THAT, not an identity colour nothing
                    // on screen is wearing.
                    Color equipped;
                    if (TeamColorIdentity.TintsEnabled
                        && TeamColorIdentity.TryGetColor(slot, out equipped))
                    {
                        rawColor = equipped;
                    }
                    else
                    {
                        var skin = PlayerSkinBank.GetPlayerSkinColors(slot);
                        if (skin != null) rawColor = skin.color;
                    }
                }
                catch { }

                var row = ffaHudRows[slot];
                row.active = true;
                row.dead = p.data.dead;
                row.name = StripFfaHudName(rawName, slot);
                row.nameColor = FfaHudReadableNameColor(rawColor);
                row.dotColor = rawColor;
                row.fullDots = Mathf.Clamp(FfaMode.RoundsFor(slot), 0, FfaMode.RoundsToWin);
                row.halfDot = row.fullDots < FfaMode.RoundsToWin
                              && FfaMode.PointsFor(slot) >= 1;
                ffaHudRows[slot] = row;
                if (slot + 1 > ffaHudRowExtent) ffaHudRowExtent = slot + 1;
            }
        }

        private static string StripFfaHudName(string input, int slot)
        {
            // Bracket names: only the tags NametagStyler publishes are dropped and
            // every other angle bracket shows as a paren, so "<Name>" reads "(Name)"
            // here instead of the slot fallback (GameStateWatcher.CleanPlayerName).
            // Runs on the 0.5 s row refresh, not per frame.
            string clean = GameStateWatcher.CleanPlayerName(input);
            if (string.IsNullOrEmpty(clean)) return ffaHudFallbackNames[slot];
            int count = 0;
            for (int i = 0; i < clean.Length && count < FfaHudNameChars; i++)
            {
                char c = clean[i];
                ffaHudNameBuffer[count++] = c < ' ' ? ' ' : c;
            }
            while (count > 0 && ffaHudNameBuffer[count - 1] == ' ') count--;
            int start = 0;
            while (start < count && ffaHudNameBuffer[start] == ' ') start++;
            return start >= count
                ? ffaHudFallbackNames[slot]
                : new string(ffaHudNameBuffer, start, count - start);
        }

        /// <summary>A player's skin colour as the colour of its name: the one rule
        /// (UI pass 1, U3), on the row refresh (0.5 s).</summary>
        private static Color FfaHudReadableNameColor(Color raw)
        {
            Color c;
            return ColorUtility.TryParseHtmlString(
                ReadableColorRules.Hex("#" + ColorUtility.ToHtmlStringRGB(raw), "#FFFFFF"), out c) ? c : Color.white;
        }

        private static int ffaHudLayoutTarget = -1;
        private static void RefreshFfaHudLayout()
        {
            int width = Screen.width;
            int height = Screen.height;
            // Score target joined the cache key in v1.36: RoundsToWin is
            // per-lobby config now, and the dot-strip width derives from it —
            // a config change between sittings must rebuild the layout (§4b).
            if (width == ffaHudScreenWidth && height == ffaHudScreenHeight
                && ffaHudLayoutExtent == ffaHudRowExtent
                && ffaHudLayoutTarget == FfaMode.RoundsToWin) return;

            ffaHudScreenWidth = width;
            ffaHudScreenHeight = height;
            ffaHudLayoutExtent = ffaHudRowExtent;
            ffaHudLayoutTarget = FfaMode.RoundsToWin;
            ffaHudScale = height / 1080f;
            float paddingX = 6f * ffaHudScale;
            float paddingY = 4f * ffaHudScale;
            float nameWidth = 100f * ffaHudScale;
            float nameToDots = 8f * ffaHudScale;
            float rowPitch = 18f * ffaHudScale;
            ffaHudDotSize = 12f * ffaHudScale;
            ffaHudDotPitch = 16f * ffaHudScale;
            float x = 16f * ffaHudScale;
            float y = 46f * ffaHudScale;
            float dotsWidth = FfaMode.RoundsToWin * ffaHudDotSize
                              + (FfaMode.RoundsToWin - 1) * 4f * ffaHudScale;
            ffaHudBackingRect = new Rect(x, y,
                paddingX + nameWidth + nameToDots + dotsWidth + paddingX,
                paddingY * 2f + ffaHudRowExtent * rowPitch);

            for (int slot = 0; slot < FfaHudMaxRows; slot++)
            {
                var row = ffaHudRows[slot];
                float rowY = y + paddingY + slot * rowPitch;
                row.nameRect = new Rect(x + paddingX, rowY, nameWidth, rowPitch);
                row.dotX = x + paddingX + nameWidth + nameToDots;
                row.dotY = rowY + (rowPitch - ffaHudDotSize) * 0.5f;
                ffaHudRows[slot] = row;
            }

            float bannerW = 260f * ffaHudScale;
            // The y here is the banner stack's INSET inside its band, not a
            // screen coordinate: DrawFfaPickBanner adds the band origin. Not a
            // place to set ffaPickBannerYMax — this runs before the band is
            // opened, so anything it wrote would be band-relative and the two
            // banners chaining off it would paint into the column above.
            ffaPickBannerRect = new Rect((width - bannerW) * 0.5f, 6f * ffaHudScale,
                bannerW, 28f * ffaHudScale);
            ffaHudNameStyle.fontSize = Mathf.Max(1, Mathf.RoundToInt(12f * ffaHudScale));
            ffaPickBannerStyle.fontSize = Mathf.Max(1, Mathf.RoundToInt(14f * ffaHudScale));
        }

        private static void DrawFfaScoreRows()
        {
            if (ffaHudRowExtent <= 0) return;
            Color previous = GUI.color;
            // Bug #138 (Stan via Sid): no backing box — the strip sits directly
            // on the scene like vanilla's counter. Names keep their contrast
            // via a 1px drop shadow instead.

            for (int slot = 0; slot < ffaHudRowExtent; slot++)
            {
                var row = ffaHudRows[slot];
                if (!row.active) continue;
                float nameAlpha = row.dead ? 0.5f : 1f;
                GUI.color = new Color(0f, 0f, 0f, 0.75f * nameAlpha);
                GUI.Label(new Rect(row.nameRect.x + ffaHudScale, row.nameRect.y + ffaHudScale,
                    row.nameRect.width, row.nameRect.height), row.name, ffaHudNameStyle);
                GUI.color = new Color(row.nameColor.r, row.nameColor.g, row.nameColor.b, nameAlpha);
                GUI.Label(row.nameRect, row.name, ffaHudNameStyle);

                // Bug #138: every unscored point renders as a teeny grey dot
                // (vanilla-style) so the win target is legible at a glance.
                int placeholderFrom = row.fullDots + (row.halfDot ? 1 : 0);
                GUI.color = new Color(0.62f, 0.62f, 0.62f, 0.55f);
                float tinySize = ffaHudDotSize * 0.45f;
                float tinyInset = (ffaHudDotSize - tinySize) * 0.5f;
                for (int dot = placeholderFrom; dot < FfaMode.RoundsToWin; dot++)
                    GUI.DrawTexture(new Rect(row.dotX + dot * ffaHudDotPitch + tinyInset,
                        row.dotY + tinyInset, tinySize, tinySize), ffaFullDotTexture);

                GUI.color = row.dotColor;
                for (int dot = 0; dot < row.fullDots; dot++)
                    GUI.DrawTexture(new Rect(row.dotX + dot * ffaHudDotPitch, row.dotY,
                        ffaHudDotSize, ffaHudDotSize), ffaFullDotTexture);
                if (row.halfDot)
                    GUI.DrawTexture(new Rect(row.dotX + row.fullDots * ffaHudDotPitch, row.dotY,
                        ffaHudDotSize, ffaHudDotSize), ffaHalfDotTexture);
            }
            GUI.color = previous;
        }

        private static void RefreshFfaPickBanner(float now, bool active)
        {
            if (!active)
            {
                // Bug #132: the start countdown owns this slot between the
                // host's Start and the room join. LOCAL styling with the live
                // second — it is a call to act (your game is about to begin,
                // possibly pulling you out of a casual room).
                float cdLeft = ffaStartCountdownUntil - now;
                if (cdLeft > 0f)
                {
                    int cdSec = Mathf.CeilToInt(cdLeft);
                    if (cdSec != ffaPickBannerSeconds || !ffaPickBannerLocal
                        || string.IsNullOrEmpty(ffaPickBannerText))
                    {
                        ffaPickBannerLocal = true;
                        ffaPickBannerSeconds = cdSec;
                        ffaPickBannerText = I18n.TrF("FFA STARTING IN {0}...", cdSec);
                    }
                    return;
                }
                // Bug #119: outside the pick phase this banner slot carries the
                // spawn grace cue, so players can see WHY the trigger is dead
                // for the first second of a round rather than reading it as a
                // hitch. Non-local styling (dim grey) - it is information, not
                // a call to act.
                if (FfaMode.SpawnGraceActive)
                {
                    ffaPickBannerLocal = false;
                    ffaPickBannerSeconds = -1;
                    ffaPickBannerText = I18n.Tr("GET READY - fire and block unlock in a moment");
                    return;
                }
                ffaPickBannerText = "";
                ffaPickBannerSeconds = -1;
                return;
            }

            bool localOpen = FfaMode.LocalPickOpen;
            // Bug #184 (Stan): spectators saw "card picking ends in XXs" when
            // nobody was picking. Two gates: (a) a spectator only shows the
            // banner for a cycle whose deadline was READ from the master's
            // published prop — a phantom local pick phase (mid-join score
            // drift) never publishes one; (b) for anyone not themselves
            // picking, a closed window (0s left, phase lingering while the
            // manifest settles) is bookkeeping, not information — hide it.
            if (!localOpen &&
                (FfaMode.PickWindowSecondsLeft <= 0f ||
                 (RoomActors.LocalIsSpectator && !FfaMode.PickDeadlineShared)))
            {
                ffaPickBannerText = "";
                ffaPickBannerSeconds = -1;
                return;
            }
            if (string.IsNullOrEmpty(ffaPickBannerText)
                || now - ffaPickBannerCachedAt >= 0.25f
                || localOpen != ffaPickBannerLocal)
            {
                ffaPickBannerCachedAt = now;
                ffaPickBannerLocal = localOpen;
                // Pickers see the auto-confirm clock (0 = your highlighted
                // card locks in); spectators of the phase see the REAL window
                // close, which runs ~5s later (Codex Jul-29 find 11).
                ffaPickBannerSeconds = Mathf.CeilToInt(
                    localOpen ? FfaMode.PickSecondsLeft : FfaMode.PickWindowSecondsLeft);
                ffaPickBannerText = localOpen
                    ? I18n.TrF("PICK YOUR CARD - {0}s", ffaPickBannerSeconds)
                    : I18n.TrF("Card picks close in {0}s", ffaPickBannerSeconds);
            }
        }

        // ── v1.36 settings banner (§7c/§8): the lobby's rules in force, shown
        // large during load-in at every game start. Fed by FfaMode.OnGameStart
        // AFTER the config latch, so it reads the same statics the engine
        // reads and cannot disagree with the rules actually applied. ──
        private static string ffaCfgBannerText = "";
        private static float ffaCfgBannerUntil;
        private static Vector2 ffaCfgBannerSize;
        private static GUIStyle ffaCfgBannerStyle;

        public static void ShowFfaSettingsBanner(string text, float seconds)
        {
            ffaCfgBannerText = text ?? "";
            ffaCfgBannerUntil = Time.realtimeSinceStartup + seconds;
            ffaCfgBannerSize = Vector2.zero;   // re-measure on next draw
        }

        private static void DrawFfaSettingsBanner(float now)
        {
            if (string.IsNullOrEmpty(ffaCfgBannerText) || now > ffaCfgBannerUntil) return;
            if (Event.current.type != EventType.Repaint) return;   // #162
            if (ffaCfgBannerStyle == null)
            {
                ffaCfgBannerStyle = new GUIStyle(GUI.skin.label)
                {
                    alignment = TextAnchor.MiddleCenter,
                    fontSize = Mathf.Max(14, Mathf.RoundToInt(19f * (Screen.height / 1080f))),
                    fontStyle = FontStyle.Bold,
                    clipping = TextClipping.Overflow,   // #143 — IMGUI metrics run tall
                };
            }
            if (ffaCfgBannerSize == Vector2.zero)
                ffaCfgBannerSize = ffaCfgBannerStyle.CalcSize(new GUIContent(ffaCfgBannerText));
            float w = ffaCfgBannerSize.x + 34f, h = ffaCfgBannerSize.y + 14f;
            var rect = new Rect((Screen.width - w) * 0.5f, ffaPickBannerYMax + 8f, w, h);
            if (rect.yMax > ffaBannerBandBottom) ffaBannerBandBottom = rect.yMax;
            float fade = Mathf.Clamp01(ffaCfgBannerUntil - now);   // last second fades out
            Color previous = GUI.color;
            GUI.color = new Color(0.10f, 0.13f, 0.20f, 0.90f * fade);
            GUI.DrawTexture(rect, Texture2D.whiteTexture);
            GUI.color = new Color(1f, 0.86f, 0.30f, fade);
            GUI.Label(rect, ffaCfgBannerText, ffaCfgBannerStyle);
            GUI.color = previous;
        }

        // ── Aug 6 item 10: match-point warning banner ─────────────────────────
        // "When someone is half a point from winning, warn everyone so they know
        // to target them." Yellow, names the player(s), and carries the sudden-
        // death note when that lobby option is on. Multiple players can sit at
        // match point at once (they each need one more half point), so the plural
        // case is first-class rather than an afterthought.
        //
        // Names keep the b/i/color subset accepted by SpectatorHud. Unlike the
        // leaver banner, which strips player-supplied tags before adding its own
        // emphasis, this surface retains those basic styles so a match-point
        // player remains recognisable.
        private const int FfaMpMaxNames = 4;
        private static string ffaMpBannerText = "";
        private static string ffaMpSignature;
        private static float ffaMpCachedAt = -999f;
        private static Vector2 ffaMpBannerSize;
        private static GUIStyle ffaMpBannerStyle;
        private static readonly List<int> ffaMpTeams = new List<int>(10);

        private static void RefreshFfaMatchPointBanner(float now, bool inMatch)
        {
            if (!inMatch)
            {
                ffaMpBannerText = "";
                ffaMpSignature = null;
                return;
            }
            if (now - ffaMpCachedAt < 0.5f) return;
            ffaMpCachedAt = now;

            FfaMode.CollectMatchPointTeams(ffaMpTeams);
            if (ffaMpTeams.Count == 0)
            {
                // Cleared as soon as nobody is at match point any more — a
                // converted point or a fresh game both land here.
                ffaMpBannerText = "";
                ffaMpSignature = null;
                return;
            }

            // Signature covers the roster AND the sudden-death flag, so the
            // string is rebuilt only when the banner's meaning changes.
            var sig = new System.Text.StringBuilder(24);
            foreach (int t in ffaMpTeams) sig.Append(t).Append(',');
            sig.Append(FfaMode.SuddenDeath ? '1' : '0');
            string signature = sig.ToString();
            if (signature == ffaMpSignature && !string.IsNullOrEmpty(ffaMpBannerText)) return;
            ffaMpSignature = signature;

            var names = new System.Text.StringBuilder(96);
            int shown = 0, extra = 0;
            foreach (int t in ffaMpTeams)
            {
                string nm = FfaMatchPointName(t);
                if (string.IsNullOrEmpty(nm)) continue;
                if (shown >= FfaMpMaxNames) { extra++; continue; }
                if (shown > 0) names.Append(", ");
                names.Append(nm);
                shown++;
            }
            if (shown == 0) { ffaMpBannerText = ""; return; }
            // Whole phrase, not a bare " +N more" connector: a fragment with
            // under three letters can never be harvested as a key (#295c), and
            // composing after Tr is the recurring i18n bug shape (#298c).
            string who = extra > 0
                ? I18n.TrF("{0} and {1} more", names.ToString(), extra)
                : names.ToString();
            string text = shown == 1
                ? I18n.TrF("MATCH POINT - {0} is half a point from the win!", who)
                : I18n.TrF("MATCH POINT - {0} are half a point from the win!", who);
            if (FfaMode.SuddenDeath)
                text += I18n.Tr("   -   SUDDEN DEATH: everyone else cannot damage each other");
            ffaMpBannerText = text;
            ffaMpBannerSize = Vector2.zero;   // re-measure on the next Repaint
        }

        /// <summary>Styled nickname for the player holding a match-point slot.
        /// Rich text is preserved, but an absurdly long nickname falls back to the
        /// tag-stripped form rather than being cut mid-tag (a truncated
        /// "&lt;colo" would corrupt the rest of the banner's markup).</summary>
        private static string FfaMatchPointName(int teamId)
        {
            try
            {
                var pm = PlayerManager.instance;
                if (pm == null || pm.players == null) return null;
                foreach (var p in pm.players)
                {
                    if (p == null || p.gameObject == null || p.data == null) continue;
                    if (p.TeamID != teamId) continue;
                    string raw = null;
                    try { raw = p.data.view != null && p.data.view.Owner != null ? p.data.view.Owner.NickName : null; }
                    catch { }
                    if (string.IsNullOrEmpty(raw)) return "P" + (teamId + 1);
                    // Control characters are hostile input for a GUI label (#100).
                    var sb = new System.Text.StringBuilder(raw.Length);
                    foreach (char c in raw) sb.Append(c < ' ' ? ' ' : c);
                    string safe = SpectatorHud.SanitizeStyledName(sb.ToString());
                    if (string.IsNullOrWhiteSpace(safe))
                    {
                        safe = GameStateWatcher.CleanPlayerName(raw) ?? "";
                        if (string.IsNullOrWhiteSpace(safe)) return "?";
                    }
                    if (safe.Length <= 64) return safe;
                    string clean = GameStateWatcher.CleanPlayerName(safe) ?? "";
                    if (clean.Length > 16) clean = clean.Substring(0, 16);
                    return clean.Length == 0 ? "P" + (teamId + 1) : clean;
                }
            }
            catch { }
            return null;
        }

        private static void DrawFfaMatchPointBanner(float now)
        {
            if (string.IsNullOrEmpty(ffaMpBannerText)) return;
            if (Event.current.type != EventType.Repaint) return;   // #162
            if (ffaMpBannerStyle == null)
            {
                ffaMpBannerStyle = new GUIStyle(GUI.skin.label)
                {
                    alignment = TextAnchor.MiddleCenter,
                    fontSize = Mathf.Max(14, Mathf.RoundToInt(19f * (Screen.height / 1080f))),
                    fontStyle = FontStyle.Bold,
                    richText = true,                    // styled nametags
                    clipping = TextClipping.Overflow,   // #143 — IMGUI metrics run tall
                };
            }
            if (ffaMpBannerSize == Vector2.zero)
                ffaMpBannerSize = ffaMpBannerStyle.CalcSize(new GUIContent(ffaMpBannerText));
            float w = Mathf.Min(ffaMpBannerSize.x + 34f, Screen.width - 20f);
            float h = ffaMpBannerSize.y + 14f;
            // Sits in the settings banner's slot. In practice they never collide
            // (the settings banner runs for 9s at game start, when every score is
            // 0 and match point is arithmetically impossible), but stacking below
            // a live one costs two lines and removes the question entirely.
            float y = ffaPickBannerYMax + 8f;
            if (!string.IsNullOrEmpty(ffaCfgBannerText) && now <= ffaCfgBannerUntil)
                y += ffaCfgBannerSize.y + 20f;
            var rect = new Rect((Screen.width - w) * 0.5f, y, w, h);
            if (rect.yMax > ffaBannerBandBottom) ffaBannerBandBottom = rect.yMax;
            float pulse = 0.80f + 0.20f * Mathf.Sin(now * 5f);
            Color previous = GUI.color;
            GUI.color = new Color(0.36f, 0.26f, 0.03f, 0.92f * pulse);
            GUI.DrawTexture(rect, Texture2D.whiteTexture);
            GUI.color = new Color(1f, 0.88f, 0.22f, 1f);
            GUI.Label(rect, ffaMpBannerText, ffaMpBannerStyle);
            GUI.color = previous;
        }

        private static void DrawFfaPickBanner(float now)
        {
            if (string.IsNullOrEmpty(ffaPickBannerText))
            {
                // Empty slot: the two banners below still chain off it (their
                // own layout is unchanged), but nothing painted, so the band's
                // bottom is NOT advanced here. Only a banner that actually
                // paints moves ffaBannerBandBottom.
                ffaPickBannerYMax = ffaBannerBandTop + ffaPickBannerRect.yMax;
                return;
            }
            Color background;
            Color foreground;
            if (!ffaPickBannerLocal)
            {
                background = new Color(0.08f, 0.08f, 0.09f, 0.66f);
                foreground = new Color(0.62f, 0.62f, 0.64f, 0.9f);
            }
            else if (ffaPickBannerSeconds <= 5)
            {
                float pulse = 0.5f + 0.5f * Mathf.Sin(now * 7f);
                background = Color.Lerp(new Color(0.78f, 0.08f, 0.04f, 0.92f),
                    new Color(0.92f, 0.55f, 0.04f, 0.94f), pulse);
                foreground = Color.Lerp(new Color(1f, 0.78f, 0.16f, 1f), Color.white, pulse);
            }
            else
            {
                background = new Color(0.12f, 0.20f, 0.31f, 0.88f);
                foreground = new Color(1f, 0.86f, 0.30f, 1f);
            }

            // Fit the rect to the RENDERED text (#237): the 260px layout slot
            // clipped the two-line GET READY string top and bottom. Measured
            // once per (text, fontSize); the slot keeps the anchor (center x,
            // top y) and acts as the minimum footprint so the short countdown
            // strings don't shrink the box frame-to-frame.
            if (ffaPickBannerText != ffaPickBannerMeasuredText
                || ffaPickBannerStyle.fontSize != ffaPickBannerMeasuredFont)
            {
                ffaPickBannerMeasuredText = ffaPickBannerText;
                ffaPickBannerMeasuredFont = ffaPickBannerStyle.fontSize;
                ffaPickBannerMeasured = ffaPickBannerStyle.CalcSize(new GUIContent(ffaPickBannerText));
            }
            float bw = Mathf.Min(Mathf.Max(ffaPickBannerRect.width, ffaPickBannerMeasured.x + 26f),
                Screen.width - 20f);
            float bh = Mathf.Max(ffaPickBannerRect.height, ffaPickBannerMeasured.y + 8f);
            var bannerRect = new Rect((Screen.width - bw) * 0.5f,
                ffaBannerBandTop + ffaPickBannerRect.y, bw, bh);
            ffaPickBannerYMax = bannerRect.yMax;
            if (bannerRect.yMax > ffaBannerBandBottom) ffaBannerBandBottom = bannerRect.yMax;

            Color previous = GUI.color;
            GUI.color = background;
            GUI.DrawTexture(bannerRect, Texture2D.whiteTexture);
            GUI.color = foreground;
            GUI.Label(bannerRect, ffaPickBannerText, ffaPickBannerStyle);
            GUI.color = previous;
        }

        private static void SuppressFfaVanillaCounter(float now)
        {
            if (now - ffaVanillaCounterCheckedAt < 1f) return;
            ffaVanillaCounterCheckedAt = now;
            try
            {
                var ui = UIHandler.instance;
                var counter = ui != null ? ui.roundCounterSmall : null;
                if (counter != null && counter.gameObject.activeSelf)
                    counter.gameObject.SetActive(false);
            }
            catch { }
        }

        // ── Tournament banner (item 3, v1.30) ─────────────────────────────
        // Big top-center banner so nobody misses a sync tournament. Four states:
        //   yellow  — signed-up tournament starts in <=15 min: "stay in ROUNDS"
        //   green   — my match is ready, auto-connect in progress
        //   red     — my match is ready but I'm sitting in ANOTHER room: leave!
        //             (shows the live no-show countdown)
        //   thin blue — tournament running, I'm alive in the bracket, waiting
        //             for my next match (menu only, so it never clutters games)
        // Plays the match-found sound + flashes the taskbar once per match.
        private static readonly HashSet<string> _tourneyBannerAnnounced = new HashSet<string>();
        private static GUIStyle tourneyBannerStyle;

        // ── July 22 item 2 (bug #81): "player left" banner ─────────────────
        // Full-width top bar naming who disconnected/quit, shown on every
        // remaining seat in every mode (casual/ranked/2v2/1v2). Red = mid-game
        // DC, orange = between-games leave with the series unfinished. NOT
        // gated on Plugin.ShowNotifications — match-critical information.
        private static string _leaverText;
        private static float _leaverUntil;
        private static bool _leaverRed;
        private static GUIStyle _leaverStyle;
        public static void ShowLeaverBanner(string text, bool red)
        {
            if (string.IsNullOrEmpty(text)) return;
            bool live = Time.unscaledTime < _leaverUntil && !string.IsNullOrEmpty(_leaverText);
            // A second leaver inside the display window (duo rage-quit) appends
            // rather than replaces, so both names are visible.
            if (live && _leaverText != text && _leaverText.Length < 160)
                _leaverText = _leaverText + "    +    " + text;
            else
                _leaverText = text;
            _leaverRed = red || (live && _leaverRed);
            _leaverUntil = Time.unscaledTime + 9f;
            try { TaskbarFlash.Flash(); } catch { }
        }
        public static void ClearLeaverBanner() { _leaverUntil = 0f; _leaverText = null; _leaverRed = false; }
        private static void DrawLeaverBanner()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            if (string.IsNullOrEmpty(_leaverText) || Time.unscaledTime >= _leaverUntil) return;
            float barH = 34f;
            Color bg = _leaverRed ? new Color(0.72f, 0.10f, 0.10f, 0f) : new Color(0.82f, 0.52f, 0.08f, 0f);
            // Same pulse family as the tournament banner; fade out over the last second.
            float pulse = 0.78f + 0.14f * Mathf.Sin(Time.unscaledTime * 5f);
            float fade = Mathf.Clamp01(_leaverUntil - Time.unscaledTime);
            bg.a = 0.92f * pulse * fade;
            // Full-width bar, but it no longer assumes y=0: the match status
            // lines and the FFA banners claim the column above it, and this bar
            // used to paint straight over both.
            float barY = ClaimTopStrip(barH);
            GUI.DrawTexture(new Rect(0, barY, Screen.width, barH), Texture2D.whiteTexture,
                ScaleMode.StretchToFill, true, 0, bg, 0, 0);
            if (_leaverStyle == null)
                _leaverStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 16, fontStyle = FontStyle.Bold, richText = true,
                    alignment = TextAnchor.MiddleCenter, clipping = TextClipping.Overflow,
                };
            var prev = GUI.color;
            GUI.color = new Color(1f, 1f, 1f, Mathf.Clamp01(fade * 1.5f));
            GUI.Label(new Rect(0, barY, Screen.width, barH), _leaverText, _leaverStyle);
            GUI.color = prev;
        }

        private static void DrawTournamentBanner()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            try
            {
                ApiClient.ActiveTournamentMatch ready = null;
                ApiClient.ActiveTournamentMatch scheduled = null;
                var list = ApiClient.CachedMyActiveTournamentMatches;
                if (list != null)
                    foreach (var m in list)
                    {
                        if (m == null || m.kind != "sync") continue;
                        if (m.status == "ready") { ready = m; break; }
                        if (m.status == "scheduled" && scheduled == null) scheduled = m;
                    }

                string text = null;
                Color bg = Color.black;
                float barH = 44f;

                // Break state (July 17 round 2): slim countdown to the next
                // match — informational, no urgency (the break can't forfeit).
                if (ready == null && scheduled != null)
                {
                    int bsecs = -1;
                    if (scheduled.scheduled_seconds_left >= 0)
                        bsecs = Mathf.Max(0, scheduled.scheduled_seconds_left - (int)(Time.realtimeSinceStartup - scheduled.fetched_at_realtime));
                    // i18n: this banner is GUI.Label-drawn (no Tr chokepoint), so
                    // every fragment translates at composition. The clock stays
                    // pre-formatted (a {N:00} spec would be translator bait) and
                    // the in/soon wording lives INSIDE the main templates — a
                    // bare " in {0}" fragment has under 3 letters, which
                    // looks_translatable rejects, so it could never be keyed.
                    string bopp = scheduled.opponent_display_name ?? I18n.Tr("opponent");
                    string early = scheduled.my_early_ok
                        ? I18n.Tr(" (Play Now sent - waiting on them)")
                        : I18n.Tr(" (both press Play Now in F5 to start early)");
                    text = bsecs >= 0
                        ? I18n.TrF("Next tournament match vs {0} in {1}{2}", bopp, $"{bsecs / 60}:{bsecs % 60:00}", early)
                        : I18n.TrF("Next tournament match vs {0} soon{1}", bopp, early);
                    bg = new Color(0.12f, 0.25f, 0.45f, 0.85f);
                    barH = 26f;
                }
                else if (ready != null)
                {
                    bool inRoom = false, inTargetRoom = false;
                    try
                    {
                        inRoom = Photon.Pun.PhotonNetwork.InRoom && !Photon.Pun.PhotonNetwork.OfflineMode;
                        var room = Photon.Pun.PhotonNetwork.CurrentRoom;
                        inTargetRoom = inRoom && room != null && room.Name == ready.photon_room_name;
                    }
                    catch { }
                    if (inTargetRoom) return; // we're where we should be

                    if (!_tourneyBannerAnnounced.Contains(ready.match_id))
                    {
                        _tourneyBannerAnnounced.Add(ready.match_id);
                        try { PlayMatchFoundSound(); } catch { }
                        try { TaskbarFlash.Flash(); } catch { }
                    }
                    // Live countdown from the snapshot + elapsed-since-fetch.
                    int secs = -1;
                    if (ready.ready_seconds_left >= 0)
                        secs = Mathf.Max(0, ready.ready_seconds_left - (int)(Time.realtimeSinceStartup - ready.fetched_at_realtime));
                    string clock = secs >= 0 ? $"   {secs / 60}:{secs % 60:00}" : "";
                    string opp = ready.opponent_display_name ?? I18n.Tr("opponent");
                    if (inRoom)
                    {
                        text = I18n.TrF("TOURNAMENT MATCH vs {0} IS WAITING - LEAVE THIS GAME NOW!{1}", opp, clock);
                        bg = new Color(0.72f, 0.10f, 0.10f, 0.93f);
                    }
                    else
                    {
                        text = I18n.TrF("TOURNAMENT MATCH vs {0} - connecting automatically, hold tight...{1}", opp, clock);
                        bg = new Color(0.08f, 0.48f, 0.20f, 0.93f);
                    }
                }
                else
                {
                    var t = ApiClient.CachedTournament;
                    if (t == null || t.kind != "sync" || string.IsNullOrEmpty(t.my_signup_id)) return;
                    if (t.status == "locked" && !string.IsNullOrEmpty(t.scheduled_start_ts))
                    {
                        DateTime start;
                        if (DateTime.TryParse(t.scheduled_start_ts, null,
                                System.Globalization.DateTimeStyles.RoundtripKind, out start))
                        {
                            double mins = (start.ToUniversalTime() - DateTime.UtcNow).TotalMinutes;
                            if (mins > 0 && mins <= 15)
                            {
                                int s = (int)((start.ToUniversalTime() - DateTime.UtcNow).TotalSeconds);
                                text = I18n.TrF("TOURNAMENT STARTS IN {0} - stay in ROUNDS at the main menu!",
                                    $"{s / 60}:{s % 60:00}");
                                bg = new Color(0.75f, 0.60f, 0.05f, 0.93f);
                            }
                            else if (mins <= 0 && mins > -10)
                            {
                                text = I18n.Tr("TOURNAMENT STARTING - matches are being created, hold tight...");
                                bg = new Color(0.75f, 0.60f, 0.05f, 0.93f);
                            }
                        }
                    }
                    else if (t.status == "running")
                    {
                        // Alive in the bracket, between matches, at the menu.
                        bool inRoom = false;
                        try { inRoom = Photon.Pun.PhotonNetwork.InRoom && !Photon.Pun.PhotonNetwork.OfflineMode; } catch { }
                        if (inRoom) return;
                        bool alive = false;
                        if (t.signups != null)
                            foreach (var s in t.signups)
                                if (s != null && s.signup_id == t.my_signup_id)
                                { alive = !s.forfeited && s.placed_rank <= 0; break; }
                        if (!alive) return;
                        text = I18n.Tr("Tournament in progress - your next match will connect automatically. Keep ROUNDS open.");
                        bg = new Color(0.12f, 0.25f, 0.45f, 0.85f);
                        barH = 26f;
                    }
                }

                if (text == null) return;
                // Claimed AFTER the last early return, so a frame on which this
                // banner decides not to paint leaves no hole in the column.
                float barY = ClaimTopStrip(barH);
                if (tourneyBannerStyle == null)
                    tourneyBannerStyle = new GUIStyle(GUI.skin.label)
                    { fontSize = 17, alignment = TextAnchor.MiddleCenter, fontStyle = FontStyle.Bold, richText = false };
                tourneyBannerStyle.fontSize = barH > 30f ? 17 : 13;
                // Pulse the big banners' alpha slightly so they read as live.
                float pulse = barH > 30f ? 0.85f + 0.15f * Mathf.PingPong(Time.unscaledTime * 1.6f, 1f) : 1f;
                var prev = GUI.color;
                // Same shape, same reason as DrawRoomRulesBanner (review item
                // 3): this body is wrapped in catch { } too, so the restore has
                // to run from a finally or a throw mid-bar leaks the banner tint
                // into every surface drawn later in the pass.
                try
                {
                    GUI.color = new Color(bg.r, bg.g, bg.b, bg.a * pulse);
                    GUI.DrawTexture(new Rect(0, barY, Screen.width, barH), Texture2D.whiteTexture, ScaleMode.StretchToFill);
                    GUI.color = Color.white;
                    GUI.Label(new Rect(0, barY, Screen.width, barH), text, tourneyBannerStyle);
                }
                finally { GUI.color = prev; }
            }
            catch { }
        }

        // -- Room rules: the standing strip (Sept 15; friendly fire: item 22) --------
        // The game-start toast (RoomRules.OnGameStart) is an ARRIVAL cue: one
        // 6 s bottom-centre notification per latched room, behind its own
        // `announced` latch. It cannot serve a seat that joins after it fired,
        // and once it fades nothing on screen says the rule is still live. This
        // strip is the standing statement of the same fact: it re-reads the
        // rule every Repaint — no event, no timer — so a late joiner, a
        // reconnect and a mid-series spectator all see it from the frame their
        // own join latches the rules. Both are kept, and they sit at opposite
        // edges (toast bottom-centre, strip top-centre), so neither covers the
        // other.
        //
        // ONE PREDICATE, BOTH MODES — AND IT IS StripState(), NOT RuleOn()
        // (Codex client r2 LOW, this paragraph). What stood here said the
        // strip reads RuleOn() and that "label and deal cannot disagree by
        // construction". Both halves stopped being true in the round the
        // painter moved: RuleOn() is the CONFIGURATION and stays true through
        // every fallback LatchForGame takes, so a strip drawn from it promises
        // shared hands for a whole game in which this seat rolls privately.
        //
        // The painter reads FfaCardSequence.StripState(), derived from the two
        // fields the DEALER reads (_latchedGame, _active): Off / Pending /
        // Active / FellBack, with a different sentence for the last two. That
        // is a guarantee about EVERY exit from LatchForGame, which is why the
        // exception catch in it had to start latching too — one exit that left
        // the fields alone was enough to bring the contradiction back.
        //
        // RuleOn() is still the mode-choosing predicate underneath
        // StripState() — it picks the flag belonging to the room's own mode
        // (RoomRules.SameCards for the vanilla pick modes, FfaMode.SameCardRule
        // for an FFA lobby) — and a second copy of that choice here would be
        // free to drift the way RoomRules.SameCards already had: it is the
        // VANILLA half only, so an FFA room running its lobby's same-card rule
        // showed nothing.
        //
        // The rule dies with the room, and that is also this strip's off
        // switch. Outside any room FfaMode.EngineActive() is false, so RuleOn
        // answers on the vanilla flag — which RoomRules.ResetLatched clears on
        // the left-room and disconnect edges — and nothing paints, whatever an
        // FFA lobby left behind in its own field. A mismatching room latches
        // the DEFAULTS before leaving, so the strip never shows on the way out
        // either. Exactly one of the two flags is ever READ, because RuleOn
        // chooses by mode: whichever side answers, the strip says the one
        // sentence and says it once.
        //
        // FRIENDLY FIRE, since v1.41.0 item 22 (Sid: while any game-changing
        // room rule is active, a standing indicator names it for the whole
        // game; a toast is not enough). The strip used to name only the rule
        // that changes what you are handed and left friendly fire OFF to the
        // six-second toast. It now reads RoomRules.FriendlyFireOff (the LATCHED
        // rule, Latched && !FriendlyFire, so the defaults and every FFA lobby
        // read false) beside StripState(), and RoomRulesStrip.Choose turns the
        // pair into one sentence: friendly fire alone, same cards alone (or
        // its fell-back line), or both in one line. The game-start toast is
        // unchanged and still fires once per latched room.
        //
        // [UI] ShowRoomRulesIndicator (default true) hides the strip and
        // nothing else: the toast and the rules themselves are untouched, and
        // a hidden strip logs one "suppressed" line per change, so that it was
        // hidden is still a readable fact.
        //
        // Why this strip and not a standing copy of the toast: the toast's slot
        // (DrawNotification, bottom-centre) is where the 6 s and 9 s toasts
        // paint, so a standing line there would collide with every toast for a
        // whole game. This strip is the standing statement at the opposite
        // edge, and one pill for every rule rather than two indicators.
        //
        // RECT: a centred pill, 22px tall, docked under whatever else painted in
        // the top-centre strip in THIS Repaint — the in-match banner/series/H2H
        // lines (DrawMatchStatus, y 8..84 worst case) and the full-width leaver
        // and tournament bars — via the reservation below; y=2 when the strip is
        // otherwise empty, which is the between-games and card-pick case the
        // late joiner actually arrives into. Clear of the top-LEFT column (FPS
        // label, the H2H line at x 6..906 y 22..42, the opt-in lag notices at
        // x 6..646 y 24..88) at ordinary widths; on a narrow window it can reach
        // their right end, and since both are drawn EARLIER in DrawUI this paints
        // over them — the precedence those two already take from every later
        // overlay.
        //
        // Sept 15 review item 4 - WHY THIS ONE IS GATED AND THE OTHER TWO ARE
        // NOT. DrawLeaverBanner and DrawTournamentBanner paint over popups too,
        // and that is correct for them: they are seconds long and
        // match-critical. This strip lasts as long as the room, so the same
        // behaviour means floating over the F5 page, the shop, Player Cards and
        // the bug-report form for a whole sitting. It is a standing reminder,
        // not an alert; the rule is still there when the popup closes.
        //
        // The flag is NOT PageImguiHidden, which is the gate the page-level
        // IMGUI block uses: that one means "a uGUI popup, the metric picker or a
        // player report screen covers the F5 PAGE", so it is FALSE for the other
        // backdrop-less IMGUI modals (bug report, log viewer, confirms, admin
        // prompt, session report - they live in BackdroplessModalOpen) and FALSE
        // for a plainly open F5 menu, which are most of what this strip was
        // painting over. AnyModalOwnsInput is the superset: it contains every
        // term of PageImguiHidden (the report screens via BackdroplessModalOpen,
        // the rest via
        // OtherModalOwnsInput) plus those modals. NativeUI.IsOpen adds the menu
        // itself, and it is live at OnGUI time - SpectatorHud.DrawBlackout
        // already chooses the bar over the cover by reading it there.
        // Deliberately absent: quickChatOpen / danceWheelOpen (held wheels, not
        // pages, and excluded from AnyModalOwnsInput by design).
        //
        // PAINT ONLY. The reservation writers upstream are untouched, so the
        // stack arithmetic keeps running while this is hidden and the strip
        // comes back at the right y on the frame the popup closes.
        private static bool RoomStripHidden => AnyModalOwnsInput || NativeUI.IsOpen;

        private static GUIStyle roomRuleStyle;
        private static string roomRuleText;
        private static float roomRuleWidth;
        // Edge latch for the log line below: set on the first Repaint that
        // actually PAINTS the strip, cleared when the rule goes off, so a
        // room's worth of Repaints emits ONE line and the next room emits
        // another. Not a "once ever" flag — a seat that leaves and rejoins
        // should log again, because that is a second arrival.
        // Holds the LINE it logged, not a bool: the strip's claim changes when
        // the dealer falls back mid-room, and one line per room would have hid
        // exactly the transition worth reading.
        private static RoomRulesStrip.Line roomRuleLogged = RoomRulesStrip.Line.None;
        // The same edge latch for the [UI] ShowRoomRulesIndicator=false branch:
        // one "suppressed" line per line the key hid, not one per frame.
        private static RoomRulesStrip.Line roomRuleSuppressed = RoomRulesStrip.Line.None;

        private static void DrawRoomRulesBanner()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            // Whole body guarded: DrawUI has no outer try/catch (#255).
            try
            {
                // The DEALER'S LATCHED STATE, not the configuration. RuleOn()
                // stays true after LatchForGame takes any of its fallbacks
                // (capability adverts, seed prop, card pool, pool hash), so a
                // strip drawn from it promised "same cards for everyone" for a
                // whole game in which this seat rolled privately. StripState()
                // reads the two fields the dealer itself reads.
                FfaCardSequence.RuleDisplayState state;
                try { state = FfaCardSequence.StripState(); }
                catch { state = FfaCardSequence.RuleDisplayState.Off; }
                bool fellBack = state == FfaCardSequence.RuleDisplayState.FellBack;
                // Pending renders the configured rule (a room lobby should show
                // its own rule) -- only a LATCHED fallback changes the claim.
                RoomRulesStrip.SameCards sameCards = fellBack
                    ? RoomRulesStrip.SameCards.FellBack
                    : state == FfaCardSequence.RuleDisplayState.Off
                        ? RoomRulesStrip.SameCards.Off
                        : RoomRulesStrip.SameCards.On;
                // Item 22: the latched friendly-fire rule, named beside it.
                bool ffOff;
                try { ffOff = RoomRules.FriendlyFireOff; }
                catch { ffOff = false; }
                RoomRulesStrip.Line line = RoomRulesStrip.Choose(ffOff, sameCards);
                if (line == RoomRulesStrip.Line.None)
                {
                    roomRuleLogged = RoomRulesStrip.Line.None;
                    roomRuleSuppressed = RoomRulesStrip.Line.None;
                    return;
                }
                // The player's key (default true). A missing entry (a config
                // that failed to bind) shows the strip: hiding is the opt-out.
                bool enabled;
                try { enabled = Plugin.ShowRoomRulesIndicator == null || Plugin.ShowRoomRulesIndicator.Value; }
                catch { enabled = true; }
                if (!RoomRulesStrip.Paints(enabled, line))
                {
                    if (roomRuleSuppressed != line)
                    {
                        roomRuleSuppressed = line;
                        // Shown again later is a new arrival and logs again.
                        roomRuleLogged = RoomRulesStrip.Line.None;
                        Plugin.Log.LogInfo("[ROOM-RULES] indicator suppressed by [UI] ShowRoomRulesIndicator=false: "
                            + line + " (same cards " + state + ")");
                    }
                    return;
                }
                roomRuleSuppressed = RoomRulesStrip.Line.None;
                // Item 4: yields to anything the player opened. See RoomStripHidden.
                if (RoomStripHidden) return;
                if (roomRuleLogged != line)
                {
                    roomRuleLogged = line;
                    // Written on the first PAINTING Repaint of each line, never
                    // per frame (#162): it claims the strip was shown, so it is
                    // emitted past the hidden gate rather than at the rule edge.
                    // The only place this tag is written (#306).
                    Plugin.Log.LogInfo("[ROOM-RULES] indicator shown: " + line
                        + " (same cards " + state + ")");
                }
                if (roomRuleStyle == null)
                {
                    roomRuleStyle = new GUIStyle(GUI.skin.label)
                    {
                        fontSize = 13, fontStyle = FontStyle.Bold, richText = false,
                        alignment = TextAnchor.MiddleCenter, clipping = TextClipping.Overflow,
                    };
                }
                // Colour is per-state and set every frame, not once at style
                // creation: the style is cached across states, so a colour
                // written only inside the "if (style == null)" block would stay
                // whatever the FIRST state of the session painted.
                bool amber = RoomRulesStrip.IsFallback(line);
                roomRuleStyle.normal.textColor = amber
                    ? new Color(1f, 0.86f, 0.55f, 1f)          // amber: a downgrade
                    : new Color(0.78f, 0.92f, 1f, 1f);          // cyan, as the toast
                // One catalogue string per line; the three friendly-fire lines
                // reuse the toast's own keys where the toast says the same
                // thing, and the fell-back combination is the one new key.
                string text;
                switch (line)
                {
                    case RoomRulesStrip.Line.SameCards:
                        text = I18n.Tr("Room rule: same cards for everyone"); break;
                    case RoomRulesStrip.Line.SameCardsOff:
                        text = I18n.Tr("Room rule: same cards is off this game"); break;
                    case RoomRulesStrip.Line.FriendlyFireOff:
                        text = I18n.Tr("Room rules: friendly fire OFF"); break;
                    case RoomRulesStrip.Line.FriendlyFireOffSameCards:
                        text = I18n.Tr("Room rules: friendly fire OFF, same cards for everyone"); break;
                    default:
                        text = I18n.Tr("Room rules: friendly fire OFF, same cards is off this game"); break;
                }
                // CalcSize on CHANGE only — never per Repaint (#162). The text
                // moves when the locale or the state does, and the reference
                // compare below costs one ordinal string compare per frame.
                if (!string.Equals(text, roomRuleText, StringComparison.Ordinal))
                {
                    roomRuleText = text;
                    roomRuleWidth = roomRuleStyle.CalcSize(new GUIContent(text)).x + 26f;
                }
                const float barH = 22f;
                float w = Mathf.Min(roomRuleWidth, Screen.width - 8f);
                float x = (Screen.width - w) / 2f;
                // Last claimant in DrawUI's order, so this band starts below
                // everything else painting in the top-centre column.
                float y = ClaimTopStrip(barH);
                var prev = GUI.color;
                // try/finally, not a trailing restore (Sept 15 review item 3):
                // this whole body sits inside catch { }, so a throw out of
                // DrawTexture or Label would swallow the restore and leave
                // GUI.color navy-tinted for every surface drawn after this one
                // in the same IMGUI pass.
                try
                {
                    GUI.color = amber
                        ? new Color(0.30f, 0.22f, 0.06f, 0.78f)
                        : new Color(0.10f, 0.22f, 0.40f, 0.72f);
                    GUI.DrawTexture(new Rect(x, y, w, barH), Texture2D.whiteTexture, ScaleMode.StretchToFill);
                    GUI.color = Color.white;
                    GUI.Label(new Rect(x, y, w, barH), text, roomRuleStyle);
                }
                finally { GUI.color = prev; }
            }
            catch { }
        }

        // ── Top-centre strip: a band ALLOCATOR, not a maximum ──────────────
        // Every surface painting in the top-centre column CLAIMS a band of its
        // own height and is told the y to paint at; the next claim starts below
        // it. The previous shape stored only the MAX bottom edge, which laid
        // out exactly one surface (the room-rules strip, which read the max and
        // docked under it) and left every other pair overlapping: the leaver
        // bar and the tournament bar are both full-width at y=0, the match
        // status lines start at y=8 under both of them, the spectator live bar
        // sits at y=4, and the FFA pick/configuration/match-point banners start
        // near y=6 and did not take part at all.
        //
        // CLAIM ORDER IS DrawUI'S CALL ORDER, and that is the whole contract —
        // there is no priority table to keep in sync with it. In DrawUI:
        //   SpectatorHud.Draw()  →  DrawFfaScoreStrip()  →  DrawMatchStatus()
        //   →  DrawLeaverBanner()  →  DrawTournamentBanner()
        //   →  DrawRoomRulesBanner()
        // so a seat's own mode HUD keeps the top of the column and the
        // transient alert bars stack beneath it. test_same_cards_indicator.py
        // pins that order against a reordering edit.
        //
        // Claims are made on Repaint ONLY (every claimant is repaint-gated) and
        // the running total is stamped with the frame it belongs to, so a
        // surface that stops drawing simply stops claiming and the ones below
        // it move up — never one frame stale, and a Layout pass in the same
        // frame cannot double-count.
        //
        // KNOWN AND ACCEPTED (Sept 15 review item 5): when a leaver or
        // tournament banner ends, or a match stops being tracked, that
        // claimant simply stops claiming and the strip snaps up - one frame
        // after the surface above it disappeared. Cosmetic, one frame, no state
        // damage; the alternative is a decay timer holding a band for a surface
        // that is already gone. Deliberate. Please do not file it as a bug.
        // The arithmetic itself lives in TopStripBand, which is free of Unity
        // so tools/client-rules-harness can EXECUTE it: the ordering and the
        // never-climbs-back guarantee are proven by running, not by a test
        // reading this file (#391). Everything below is the Unity edge —
        // supplying the frame number and nothing else.
        private static TopStripBand topStrip;

        /// <summary>Claim a band of <paramref name="height"/> at the bottom of
        /// the top-centre column and return the y to paint at. internal, not
        /// private: SpectatorHud.DrawLiveBar is a claimant and is its own
        /// class.</summary>
        internal static float ClaimTopStrip(float height)
        {
            return topStrip.Claim(Time.frameCount, height);
        }

        /// <summary>Open a band for a claimant that lays ITSELF out downward
        /// and only knows its bottom edge once it has painted (DrawMatchStatus'
        /// optional banner/series/H2H lines; the FFA banner chain). Returns the
        /// y to start at; the claimant must call CloseTopStrip with the lowest
        /// edge it actually painted.</summary>
        internal static float OpenTopStrip()
        {
            return topStrip.Open(Time.frameCount);
        }

        /// <summary>Close the band OpenTopStrip returned, stating the lowest y
        /// the claimant painted. A bottom at or above the band's own origin
        /// means it painted nothing and consumes no space.</summary>
        internal static void CloseTopStrip(float bottomY)
        {
            topStrip.Close(Time.frameCount, bottomY);
        }

        // Bottom-center toast naming the map skin you just Shift-cycled to, so you can
        // hunt for a specific one (e.g. Magma) by sight. Driven by MapColorState.ShowToast.
        private static GUIStyle mapToastStyle;
        private static void DrawMapColorToast()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            try
            {
                if (Time.unscaledTime >= MapColorState.ToastUntil) return;
                string t = MapColorState.ToastText;
                if (string.IsNullOrEmpty(t)) return;
                if (mapToastStyle == null)
                    mapToastStyle = new GUIStyle(GUI.skin.label)
                    { fontSize = 22, alignment = TextAnchor.MiddleCenter, fontStyle = FontStyle.Bold, richText = true };
                float w = 460f, h = 40f;
                float x = (Screen.width - w) / 2f;
                float y = Screen.height - 120f;
                // Fade out over the last 0.6s.
                float remain = MapColorState.ToastUntil - Time.unscaledTime;
                float a = Mathf.Clamp01(remain / 0.6f);
                var prev = GUI.color;
                GUI.color = new Color(0f, 0f, 0f, 0.55f * a);
                GUI.DrawTexture(new Rect(x, y, w, h), Texture2D.whiteTexture);
                GUI.color = new Color(1f, 1f, 1f, a);
                GUI.Label(new Rect(x, y, w, h),
                    I18n.TrF("<color=#FFD94D>Map skin:</color> <color=#FFFFFF>{0}</color>", t), mapToastStyle);
                GUI.color = prev;
            }
            catch { }
        }

        // ── Custom bet amount prompt (v1.29, F6) ───────────────────────────────
        // Small centered IMGUI modal opened by the "..." button on a bet row.
        // Enter = place, Escape = cancel. Digits only; validation + placement
        // live in NativeUI.SubmitCustomBet.
        private static GUIStyle betPromptStyle, betPromptTitleStyle;
        private const string BET_AMOUNT_CTRL = "CustomBetAmount";
        private static void DrawCustomBetPrompt()
        {
            if (!NativeUI.CustomBetPromptOpen) return;
            try
            {
                var ev = Event.current;
                if (ev != null && ev.type == EventType.KeyDown)
                {
                    if (ev.keyCode == KeyCode.Return || ev.keyCode == KeyCode.KeypadEnter)
                    { ev.Use(); NativeUI.SubmitCustomBet(); return; }
                    if (ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
                    { ev.Use(); NativeUI.CancelCustomBet(); return; }
                }
                if (betPromptStyle == null)
                    betPromptStyle = new GUIStyle(GUI.skin.textField) { fontSize = 18, alignment = TextAnchor.MiddleCenter };
                if (betPromptTitleStyle == null)
                    betPromptTitleStyle = new GUIStyle(GUI.skin.label) { fontSize = 14, alignment = TextAnchor.MiddleCenter, richText = true, fontStyle = FontStyle.Bold };
                float w = 340f, h = 128f;
                float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
                // Dim backdrop + eat stray clicks outside the box (IMGUI side).
                GUI.color = new Color(0f, 0f, 0f, 0.55f);
                GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), Texture2D.whiteTexture);
                GUI.color = new Color(0.10f, 0.11f, 0.14f, PageBackdropRules.Opaque);
                GUI.DrawTexture(new Rect(x, y, w, h), Texture2D.whiteTexture);
                GUI.color = Color.white;
                GUI.Label(new Rect(x, y + 6f, w, 22f),
                    I18n.TrF("<color=#FFD94D>Custom bet</color> on <color=#FFFFFF>{0}</color>",
                             NativeUI.CustomBetTargetLabel), betPromptTitleStyle);
                GUI.SetNextControlName(BET_AMOUNT_CTRL);
                string next = GUI.TextField(new Rect(x + 40f, y + 34f, w - 80f, 30f), NativeUI.CustomBetAmountText ?? "", 5, betPromptStyle);
                // Digits only (commas allowed, stripped at submit).
                var filtered = new System.Text.StringBuilder(next.Length);
                foreach (char c in next) if (char.IsDigit(c) || c == ',') filtered.Append(c);
                NativeUI.CustomBetAmountText = filtered.ToString();
                GUI.FocusControl(BET_AMOUNT_CTRL);
                GUI.Label(new Rect(x, y + 64f, w, 16f), I18n.Tr("<color=#8899AA>1 - 2,000 gold</color>"), betPromptTitleStyle);
                if (GUI.Button(new Rect(x + 34f, y + 86f, 130f, 30f), I18n.Tr("Place bet")))
                    NativeUI.SubmitCustomBet();
                if (GUI.Button(new Rect(x + w - 164f, y + 86f, 130f, 30f), I18n.Tr("Cancel")))
                    NativeUI.CancelCustomBet();
            }
            catch { }
        }

        // ── LFP Discord ping prompt (July 21 item 8) ──────────────────────
        // Message box + expiry picker. The LfpPromptOpen flag is in BOTH the
        // anyModal set (uGUI + ClickHandler blocking, learning #141) and the
        // DrawChatInput guard (typing 't' must not open chat).
        private static GUIStyle lfpFieldStyle, lfpTitleStyle, lfpWarnStyle;
        private const string LFP_MSG_CTRL = "LfpMsgField";
        private static void DrawLfpPrompt()
        {
            if (!NativeUI.LfpPromptOpen) return;
            try
            {
                var ev = Event.current;
                if (ev != null && ev.type == EventType.KeyDown)
                {
                    if (ev.keyCode == KeyCode.Return || ev.keyCode == KeyCode.KeypadEnter)
                    { ev.Use(); NativeUI.SubmitLfpPing(); return; }
                    if (ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
                    { ev.Use(); NativeUI.CancelLfpPing(); return; }
                }
                if (lfpFieldStyle == null)
                    lfpFieldStyle = new GUIStyle(GUI.skin.textField) { fontSize = 15, alignment = TextAnchor.MiddleLeft };
                if (lfpTitleStyle == null)
                    lfpTitleStyle = new GUIStyle(GUI.skin.label) { fontSize = 14, alignment = TextAnchor.MiddleCenter, richText = true, fontStyle = FontStyle.Bold, clipping = TextClipping.Overflow };
                // Aug 7 item 11: +48px for the mode row; Send/Cancel shift down
                // with it (absolute-offset IMGUI — grow the box or overlap, #199).
                // LFP-CASUAL-1 review round 1: +32px for the standing refusal
                // line under the mode row; the box keeps one size either way.
                if (lfpWarnStyle == null)
                    lfpWarnStyle = new GUIStyle(GUI.skin.label) { fontSize = 13, alignment = TextAnchor.MiddleCenter, richText = true, fontStyle = FontStyle.Bold, wordWrap = true };
                float w = 520f, h = 288f;
                float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
                GUI.color = new Color(0f, 0f, 0f, 0.55f);
                GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), Texture2D.whiteTexture);
                GUI.color = new Color(0.10f, 0.11f, 0.14f, PageBackdropRules.Opaque);
                GUI.DrawTexture(new Rect(x, y, w, h), Texture2D.whiteTexture);
                GUI.color = Color.white;
                GUI.Label(new Rect(x, y + 6f, w, 22f),
                    I18n.Tr("<color=#FFD94D>Looking For Player</color> - Discord ping"), lfpTitleStyle);
                GUI.Label(new Rect(x, y + 28f, w, 18f),
                    I18n.Tr("<color=#8899AA>Pings the role of each mode you pick, ranked or casual (max 1 per hour). Optional message:</color>"), lfpTitleStyle);
                GUI.SetNextControlName(LFP_MSG_CTRL);
                string next = GUI.TextField(new Rect(x + 20f, y + 52f, w - 40f, 30f), NativeUI.LfpMessageText ?? "", 200, lfpFieldStyle);
                NativeUI.LfpMessageText = next;
                GUI.FocusControl(LFP_MSG_CTRL);
                GUI.Label(new Rect(x, y + 90f, w, 18f),
                    I18n.Tr("<color=#8899AA>How long are you searching? (shown to players as an expiry)</color>"), lfpTitleStyle);
                float bw = 70f, bx = x + (w - (bw * 4 + 24f)) / 2f;
                for (int i = 0; i < 4; i++)
                {
                    bool sel = NativeUI.LfpExpiryIdx == i;
                    GUI.color = sel ? new Color(0.35f, 0.55f, 0.85f, 1f) : new Color(0.22f, 0.24f, 0.30f, 1f);
                    GUI.DrawTexture(new Rect(bx + i * (bw + 8f), y + 112f, bw, 26f), Texture2D.whiteTexture);
                    GUI.color = Color.white;
                    if (GUI.Button(new Rect(bx + i * (bw + 8f), y + 112f, bw, 26f), NativeUI.LfpExpiryLabels[i], lfpTitleStyle))
                        NativeUI.LfpExpiryIdx = i;
                }
                // Mode multi-select: TOGGLES (any combination), not radio.
                GUI.Label(new Rect(x, y + 144f, w, 18f),
                    I18n.Tr("<color=#8899AA>Which modes? (pick any)</color>"), lfpTitleStyle);
                // LFP-CASUAL-1: four toggles (1v1, 2v2, FFA, Casual), laid out
                // as the four expiry buttons above are.
                int modeCount = NativeUI.LfpModeLabels.Length;
                float mbx = x + (w - (bw * modeCount + 8f * (modeCount - 1))) / 2f;
                for (int i = 0; i < modeCount; i++)
                {
                    bool sel = NativeUI.LfpModeSel[i];
                    GUI.color = sel ? new Color(0.35f, 0.55f, 0.85f, 1f) : new Color(0.22f, 0.24f, 0.30f, 1f);
                    GUI.DrawTexture(new Rect(mbx + i * (bw + 8f), y + 166f, bw, 26f), Texture2D.whiteTexture);
                    GUI.color = Color.white;
                    if (GUI.Button(new Rect(mbx + i * (bw + 8f), y + 166f, bw, 26f), NativeUI.LfpModeLabel(i), lfpTitleStyle))
                        NativeUI.LfpModeSel[i] = !NativeUI.LfpModeSel[i];
                }
                // The refusal of a ranked pick while ranked is off, drawn by the
                // prompt itself every frame the condition holds: it does not rest
                // on the notification slot (which can be off or taken).
                if (NativeUI.LfpRankedPickRefused())
                    GUI.Label(new Rect(x + 16f, y + 198f, w - 32f, 32f),
                        "<color=#FFCC4D>" + I18n.Tr("Ranked is off - only the Casual ping can be sent. Untick the ranked modes, or press Enable on the RANKED row first.") + "</color>", lfpWarnStyle);
                if (GUI.Button(new Rect(x + 60f, y + 236f, 180f, 32f), I18n.Tr("Send ping")))
                    NativeUI.SubmitLfpPing();
                if (GUI.Button(new Rect(x + w - 240f, y + 236f, 180f, 32f), I18n.Tr("Cancel")))
                    NativeUI.CancelLfpPing();
            }
            catch { }
        }

        // IMGUI search field for the Compare tab's player picker. The native UI does
        // all text entry via IMGUI (no TMP InputField reflection), so this field is
        // drawn EXACTLY over the native placeholder label (NativeUI reports its real
        // screen rect from the overlay canvas's world corners — no layout guessing).
        // Writes to NativeUI.CompareSearch.
        private static GUIStyle compareSearchStyle, compareSearchHintStyle;
        // True while the Compare search IMGUI field has keyboard focus. Read by
        // DrawChatInput so typing (e.g. "t") into the search box doesn't also open
        // the in-game T chat. Reset every frame; set only when the field is focused.
        private static bool compareSearchFocused = false;
        public static bool IsCompareSearchFocused => compareSearchFocused;
        private const string CMP_SEARCH_CTRL = "CmpSearchField";
        private static void DrawCompareSearch()
        {
            compareSearchFocused = false;
            try
            {
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.CurrentTab == 9, SessionReportView.Active) || PageImguiHidden) return;   // M4
                Rect r = NativeUI.GetCompareSearchScreenRect();
                if (r.width < 1f || r.height < 1f) return;
                if (compareSearchStyle == null)
                    compareSearchStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, alignment = TextAnchor.MiddleLeft };
                if (compareSearchHintStyle == null)
                    compareSearchHintStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, alignment = TextAnchor.MiddleLeft, richText = true };
                // Give the field a usable height/width even if the label is short.
                float h = Mathf.Max(r.height, 22f);
                var fieldRect = new Rect(r.x, r.y, Mathf.Max(r.width, 200f), h);
                string cur = NativeUI.CompareSearch ?? "";
                GUI.SetNextControlName(CMP_SEARCH_CTRL);
                string next = GUI.TextField(fieldRect, cur, compareSearchStyle);
                compareSearchFocused = GUI.GetNameOfFocusedControl() == CMP_SEARCH_CTRL;
                if (string.IsNullOrEmpty(next))
                    /* Aug 7 item 2 — one shared field, two lists. The Cards
                     * sub-tab's chooser used to be a modal dropdown with its own
                     * search; it is now a persistent left-column list filtered by
                     * THIS box, so the placeholder has to name what it filters or
                     * it reads as the wrong control. Both literals sit inside
                     * their own Tr call — I18n.Tr(variable) harvests nothing
                     * (#295a), so a composed string would never be translatable. */
                    GUI.Label(new Rect(fieldRect.x + 6f, fieldRect.y, fieldRect.width - 8f, h),
                              NativeUI.CompareCardsSubTab
                                ? I18n.Tr("<color=#7788AA><i>search cards...</i></color>")
                                : I18n.Tr("<color=#7788AA><i>search players...</i></color>"),
                              compareSearchHintStyle);
                if (next != cur)
                {
                    NativeUI.CompareSearch = next;
                    NativeUI.MarkDirty();
                }
            }
            catch { /* search is best-effort cosmetic */ }
        }

        // Aug 6 item 2: the searchable metric/card dropdown. Same
        // IMGUI-over-anchor clone as the two searches above, but gated on the
        // PICKER being open rather than on a tab index — the overlay can be
        // raised from more than one tab, and it must stop painting the instant
        // it closes or the field would linger over whatever is underneath.
        //
        // Two contracts that are easy to get wrong:
        //  - Do NOT MarkDirty() on change. NativeUI's PickerSearch setter
        //    rebuilds the filtered list itself; a second rebuild per keystroke
        //    is pure waste on a per-frame IMGUI path (#162).
        //  - pickerSearchFocused MUST feed the same chat mutex the other two
        //    do, or typing "t" here opens the in-game chat box mid-search.
        private static bool pickerSearchFocused = false;
        public static bool IsPickerSearchFocused => pickerSearchFocused;
        private const string PICKER_SEARCH_CTRL = "PickerSearchField";
        private static GUIStyle pickerSearchStyle, pickerSearchHintStyle;
        private static void DrawPickerSearch()
        {
            pickerSearchFocused = false;
            try
            {
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.PickerOpen, SessionReportView.Active)) return;
                Rect r = NativeUI.GetPickerSearchScreenRect();
                if (r.width < 1f || r.height < 1f) return;
                if (pickerSearchStyle == null)
                    pickerSearchStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, alignment = TextAnchor.MiddleLeft };
                if (pickerSearchHintStyle == null)
                    pickerSearchHintStyle = new GUIStyle(GUI.skin.label) { alignment = TextAnchor.MiddleLeft, richText = true, padding = pickerSearchStyle.padding };
                float h = Mathf.Max(r.height, 22f);
                var fieldRect = new Rect(r.x, r.y, Mathf.Max(r.width, 200f), h);
                // Fold fix 1 (F7): the field is as high as the canvas draws its
                // anchor (26 units, 35 px at 1440 lines); its text follows that
                // height, and the hint is drawn in the field's own rect at the
                // field's own size.
                pickerSearchStyle.fontSize = Mathf.Clamp(Mathf.RoundToInt(h * 0.5f), 13, 28);
                pickerSearchHintStyle.fontSize = pickerSearchStyle.fontSize;
                string cur = NativeUI.PickerSearch ?? "";
                GUI.SetNextControlName(PICKER_SEARCH_CTRL);
                string next = GUI.TextField(fieldRect, cur, pickerSearchStyle);
                pickerSearchFocused = GUI.GetNameOfFocusedControl() == PICKER_SEARCH_CTRL;
                if (string.IsNullOrEmpty(next))
                    GUI.Label(fieldRect, I18n.Tr("<color=#7788AA><i>search...</i></color>"), pickerSearchHintStyle);
                if (next != cur)
                    NativeUI.PickerSearch = next;   // setter rebuilds the list
                DrawPickerHover();
            }
            catch { /* search is best-effort cosmetic */ }
        }

        private static GUIStyle pickerHoverStyle;
        /// <summary>Fold fix 1 (F7): the hover line of a picker row that is cut: its
        /// whole text under the row (over it where the screen ends), as wide as the
        /// row, as high as the text measures there.</summary>
        private static void DrawPickerHover()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            Rect row;
            string text = NativeUI.PickerCutRowUnderPointer(out row);
            if (string.IsNullOrEmpty(text)) return;
            if (pickerHoverStyle == null)
            {
                pickerHoverStyle = new GUIStyle(GUI.skin.label)
                {
                    richText = false, wordWrap = true, fontStyle = FontStyle.Bold,
                    alignment = TextAnchor.UpperLeft, padding = new RectOffset(10, 10, 6, 6),
                };
                pickerHoverStyle.normal.textColor = Color.white;
            }
            pickerHoverStyle.fontSize = Mathf.Clamp(Mathf.RoundToInt(row.height * 0.55f), 14, 28);
            text = text.Replace('\r', ' ').Replace('\n', ' ');
            float h = pickerHoverStyle.CalcHeight(new GUIContent(text), row.width);
            float y = row.yMax + 2f;
            if (y + h > Screen.height) y = row.y - 2f - h;
            var box = new Rect(row.x, y, row.width, h);
            GUI.DrawTexture(box, Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, new Color(0.04f, 0.05f, 0.08f, 0.98f), 0, 0);
            GUI.Label(box, text, pickerHoverStyle);
        }

        // July 22 item 8: leaderboard search — same IMGUI-over-anchor clone,
        // gated to tab 1, own focus flag feeding the T-chat mutex.
        private static bool lbSearchFocused = false;
        public static bool IsLbSearchFocused => lbSearchFocused;
        private const string LB_SEARCH_CTRL = "LbSearchField";
        private static void DrawLeaderboardSearch()
        {
            lbSearchFocused = false;
            try
            {
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.CurrentTab == 1, SessionReportView.Active) || PageImguiHidden) return;   // M4: never under a popup or a report screen, whoever calls it
                Rect r = NativeUI.GetLbSearchScreenRect();
                if (r.width < 1f || r.height < 1f) return;
                if (compareSearchStyle == null)
                    compareSearchStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, alignment = TextAnchor.MiddleLeft };
                if (compareSearchHintStyle == null)
                    compareSearchHintStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, alignment = TextAnchor.MiddleLeft, richText = true };
                float h = Mathf.Max(r.height, 22f);
                var fieldRect = new Rect(r.x, r.y, Mathf.Max(r.width, 200f), h);
                string cur = NativeUI.LeaderboardSearch ?? "";
                GUI.SetNextControlName(LB_SEARCH_CTRL);
                string next = GUI.TextField(fieldRect, cur, compareSearchStyle);
                lbSearchFocused = GUI.GetNameOfFocusedControl() == LB_SEARCH_CTRL;
                if (string.IsNullOrEmpty(next))
                    GUI.Label(new Rect(fieldRect.x + 6f, fieldRect.y, fieldRect.width - 8f, h),
                              I18n.Tr("<color=#7788AA><i>search players...</i></color>"), compareSearchHintStyle);
                if (next != cur)
                {
                    NativeUI.LeaderboardSearch = next;
                    NativeUI.MarkDirty();
                }
            }
            catch { /* search is best-effort cosmetic */ }
        }

        // Card Stats search (Aug 31) — 6th instance of the IMGUI-over-anchor
        // clone, gated to tab 2, own focus flag feeding the T-chat mutex.
        private static bool cardStatsSearchFocused = false;
        public static bool IsCardStatsSearchFocused => cardStatsSearchFocused;
        private const string CARDSTATS_SEARCH_CTRL = "CardStatsSearchField";
        private static void DrawCardStatsSearch()
        {
            cardStatsSearchFocused = false;
            try
            {
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.CurrentTab == 2, SessionReportView.Active) || PageImguiHidden) return;   // M4
                Rect r = NativeUI.GetCardStatsSearchScreenRect();
                if (r.width < 1f || r.height < 1f) return;
                if (compareSearchStyle == null)
                    compareSearchStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, alignment = TextAnchor.MiddleLeft };
                if (compareSearchHintStyle == null)
                    compareSearchHintStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, alignment = TextAnchor.MiddleLeft, richText = true };
                float h = Mathf.Max(r.height, 22f);
                var fieldRect = new Rect(r.x, r.y, Mathf.Max(r.width, 200f), h);
                string cur = NativeUI.CardStatsSearch ?? "";
                GUI.SetNextControlName(CARDSTATS_SEARCH_CTRL);
                string next = GUI.TextField(fieldRect, cur, compareSearchStyle);
                cardStatsSearchFocused = GUI.GetNameOfFocusedControl() == CARDSTATS_SEARCH_CTRL;
                if (string.IsNullOrEmpty(next))
                    GUI.Label(new Rect(fieldRect.x + 6f, fieldRect.y, fieldRect.width - 8f, h),
                              I18n.Tr("<color=#7788AA><i>search cards...</i></color>"), compareSearchHintStyle);
                if (next != cur)
                {
                    NativeUI.CardStatsSearch = next;
                    NativeUI.MarkDirty();
                }
            }
            catch { /* search is best-effort cosmetic */ }
        }

        // SHOP-REDESIGN-1 (T2): the shop's search, the IMGUI-over-anchor clone
        // again, gated to tab 4 like its siblings (the report screen, the popups
        // over the page), own focus flag feeding the T-chat mutex. A key only
        // writes NativeUI.ShopSearch, whose settle clock makes the one plan.
        private static bool shopSearchFocused = false;
        public static bool IsShopSearchFocused => shopSearchFocused;
        private const string SHOP_SEARCH_CTRL = "ShopSearchField";
        // Shop fix 8 (MEDIUM 3, and the search's bold text): the shop field's own styles.
        private static GUIStyle shopSearchStyle, shopSearchHintStyle;

        /// <summary>Shop fix 8 (MEDIUM 3): the shop's search field in its anchor, as
        /// ShopRules.FieldRect places it.</summary>
        internal static Rect ShopSearchFieldRect(Rect anchor)
        {
            var f = ShopRules.FieldRect(new ShopRules.Box { X = anchor.x, Y = anchor.y, W = anchor.width, H = anchor.height });
            return new Rect(f.X, f.Y, f.W, f.H);
        }

        /// <summary>The field's text size for its height (ShopRules.FieldFont).</summary>
        internal static int ShopSearchFontSize(float height, int full)
        {
            return ShopRules.FieldFont(height, full);
        }

        private static void DrawShopSearch()
        {
            shopSearchFocused = false;
            try
            {
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.CurrentTab == 4, SessionReportView.Active) || PageImguiHidden) return;
                Rect r = NativeUI.GetShopSearchScreenRect();
                if (r.width < 1f || r.height < 1f) return;
                if (shopSearchStyle == null)
                    shopSearchStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, alignment = TextAnchor.MiddleLeft, fontStyle = FontStyle.Bold };
                if (shopSearchHintStyle == null)
                    shopSearchHintStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, alignment = TextAnchor.MiddleLeft, richText = true, fontStyle = FontStyle.Bold };
                // Shop fix 8 (MEDIUM 3): the field is its anchor, at 1280x720 and at the
                // largest scale alike, so it never lies over Clear; the text size
                // follows the anchor's height (13 at full size, never under 9).
                var fieldRect = ShopSearchFieldRect(r);
                float h = fieldRect.height;
                shopSearchStyle.fontSize = ShopSearchFontSize(h, 13);
                shopSearchHintStyle.fontSize = ShopSearchFontSize(h, 12);
                string cur = NativeUI.ShopSearch ?? "";
                GUI.SetNextControlName(SHOP_SEARCH_CTRL);
                string next = GUI.TextField(fieldRect, cur, shopSearchStyle);
                shopSearchFocused = GUI.GetNameOfFocusedControl() == SHOP_SEARCH_CTRL;
                if (string.IsNullOrEmpty(next))
                    GUI.Label(new Rect(fieldRect.x + 6f, fieldRect.y, fieldRect.width - 8f, h),
                              I18n.Tr("<color=#7788AA><i>search the shop...</i></color>"), shopSearchHintStyle);
                if (next != cur)
                    NativeUI.ShopSearch = next;
            }
            catch { /* search is best-effort cosmetic */ }
        }

        // BINDER-UI-1 B2: the binder's card search, the IMGUI-over-anchor
        // clone again, gated to the Collection tab's Binder view, own focus
        // flag feeding the T-chat mutex (a key typed here opens no chat and
        // fires no hotkey). PlayerCardsUI.BinderSearch keeps the text (at most
        // BinderViewRules.QueryMax characters) and repaints the binder.
        private static bool binderSearchFocused = false;
        public static bool IsBinderSearchFocused => binderSearchFocused;
        private const string BINDER_SEARCH_CTRL = "BinderCardSearchField";
        private static void DrawBinderSearch()
        {
            binderSearchFocused = false;
            try
            {
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.CurrentTab == NativeUI.TAB_COLLECTION && PlayerCardsUI.BinderFieldsShown, SessionReportView.Active) || PageImguiHidden) return;
                Rect r = PlayerCardsUI.CardSearchScreenRect();
                if (r.width < 1f || r.height < 1f) return;
                if (compareSearchStyle == null)
                    compareSearchStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, alignment = TextAnchor.MiddleLeft };
                if (compareSearchHintStyle == null)
                    compareSearchHintStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, alignment = TextAnchor.MiddleLeft, richText = true };
                float h = Mathf.Max(r.height, 22f);
                var fieldRect = new Rect(r.x, r.y, r.width, h);
                string cur = PlayerCardsUI.BinderSearch ?? "";
                GUI.SetNextControlName(BINDER_SEARCH_CTRL);
                string next = GUI.TextField(fieldRect, cur, BinderViewRules.QueryMax, compareSearchStyle);
                binderSearchFocused = GUI.GetNameOfFocusedControl() == BINDER_SEARCH_CTRL;
                if (string.IsNullOrEmpty(next))
                    GUI.Label(new Rect(fieldRect.x + 6f, fieldRect.y, fieldRect.width - 8f, h),
                              I18n.Tr("<color=#7788AA><i>search cards...</i></color>"), compareSearchHintStyle);
                if (next != cur) PlayerCardsUI.BinderSearch = next;
            }
            catch { /* search is best-effort cosmetic */ }
        }

        // BINDER-UI-1 B3: the binder's player search, next to the card search.
        // The field writes its text to PlayerCardsUI.PlayerSearchTyped, whose
        // clock asks /players/search once typing has rested (keys typed slower than the rest each ask)
        // and drops an older answer. The matches stand as a short list right
        // under the field, drawn here in IMGUI so it paints over the cards; while
        // it stands it owns the clicks (PlayerCardsUI.PlayerListOwnsInput, a
        // term of the modal gate), so a click beside it only closes it.
        private static bool binderPlayerSearchFocused = false;
        public static bool IsBinderPlayerSearchFocused => binderPlayerSearchFocused;
        private const string BINDER_PLAYER_CTRL = "BinderPlayerSearchField";
        private const float BINDER_PLAYER_ROW_H = 24f;
        private static void DrawBinderPlayerSearch()
        {
            binderPlayerSearchFocused = false;
            try
            {
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.CurrentTab == NativeUI.TAB_COLLECTION && PlayerCardsUI.BinderFieldsShown, SessionReportView.Active) || PageImguiHidden) return;
                Rect r = PlayerCardsUI.PlayerSearchScreenRect();
                if (r.width < 1f || r.height < 1f) return;
                if (compareSearchStyle == null)
                    compareSearchStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, alignment = TextAnchor.MiddleLeft };
                if (compareSearchHintStyle == null)
                    compareSearchHintStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, alignment = TextAnchor.MiddleLeft, richText = true };
                float h = Mathf.Max(r.height, 22f);
                var fieldRect = new Rect(r.x, r.y, r.width, h);
                var ev = Event.current;
                if (ev != null && ev.type == EventType.MouseDown && fieldRect.Contains(ev.mousePosition)) PlayerCardsUI.ReopenPlayerList();
                string cur = PlayerCardsUI.PlayerSearchText ?? "";
                GUI.SetNextControlName(BINDER_PLAYER_CTRL);
                string next = GUI.TextField(fieldRect, cur, BinderViewRules.QueryMax, compareSearchStyle);
                binderPlayerSearchFocused = GUI.GetNameOfFocusedControl() == BINDER_PLAYER_CTRL;
                if (string.IsNullOrEmpty(next))
                    GUI.Label(new Rect(fieldRect.x + 6f, fieldRect.y, fieldRect.width - 8f, h),
                              I18n.Tr("<color=#7788AA><i>search players...</i></color>"), compareSearchHintStyle);
                // every frame: the clock's rest is measured while nothing is typed
                PlayerCardsUI.PlayerSearchTyped(next);
                if (!PlayerCardsUI.PlayerListShows) return;
                // FIX 1 M4: Escape over the list is the shared dispatcher's (EscapeTarget.BinderPlayerList),
                // which takes the press in Update before this draw sees it
                var matches = PlayerCardsUI.PlayerMatches;
                int rows = Mathf.Max(1, matches.Count);
                var listRect = new Rect(fieldRect.x, fieldRect.yMax + 2f, Mathf.Max(fieldRect.width, 260f), rows * BINDER_PLAYER_ROW_H + 4f);
                if (ev != null && ev.type == EventType.MouseDown && !fieldRect.Contains(ev.mousePosition) && !listRect.Contains(ev.mousePosition))
                { PlayerCardsUI.ClosePlayerList(); ev.Use(); return; }
                PlayerCardsUI.PlayerListDrawn();
                var keep = GUI.color;
                GUI.color = new Color(0.07f, 0.08f, 0.11f, 1f);
                GUI.DrawTexture(listRect, Texture2D.whiteTexture);
                GUI.color = keep;
                if (matches.Count == 0)
                {
                    GUI.Label(new Rect(listRect.x + 8f, listRect.y + 2f, listRect.width - 12f, BINDER_PLAYER_ROW_H),
                              "<b>" + I18n.Tr("No player found") + "</b>", compareSearchHintStyle);
                    return;
                }
                for (int i = 0; i < matches.Count; i++)
                {
                    var m = matches[i];
                    string name = string.IsNullOrEmpty(m.display_name) ? I18n.Tr("Unnamed player") : m.display_name;
                    name = name.Replace("<", "");
                    if (name.Length > 24) name = name.Substring(0, 24);
                    var row = new Rect(listRect.x + 2f, listRect.y + 2f + i * BINDER_PLAYER_ROW_H, listRect.width - 4f, BINDER_PLAYER_ROW_H - 2f);
                    if (GUI.Button(row, "<b>" + name + "</b>  " + m.rating, compareSearchHintStyle))
                    {
                        PlayerCardsUI.OpenTheirBinder(m.steam_id, m.display_name);
                        ev?.Use();
                        return;
                    }
                }
            }
            catch { /* search is best-effort cosmetic */ }
        }

        // Info library search (Aug 23 round 2) — 5th instance of the
        // IMGUI-over-anchor clone, gated to tab 15, own focus flag feeding
        // the T-chat mutex. NativeUI.InfoSearch's setter filters the static
        // nav list itself — no MarkDirty, no debounce, no server call.
        private static bool infoSearchFocused = false;
        public static bool IsInfoSearchFocused => infoSearchFocused;
        private const string INFO_SEARCH_CTRL = "InfoSearchField";
        private static void DrawInfoSearch()
        {
            infoSearchFocused = false;
            try
            {
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.CurrentTab == 15, SessionReportView.Active) || PageImguiHidden) return;   // M4
                Rect r = NativeUI.GetInfoSearchScreenRect();
                if (r.width < 1f || r.height < 1f) return;
                if (compareSearchStyle == null)
                    compareSearchStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, alignment = TextAnchor.MiddleLeft };
                if (compareSearchHintStyle == null)
                    compareSearchHintStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, alignment = TextAnchor.MiddleLeft, richText = true };
                float h = Mathf.Max(r.height, 22f);
                // Min width 120, not 200 — the anchor sits beside a Clear
                // button in a 350-unit column and a forced 200px field would
                // paint over it at low resolutions (the DrawHistorySearch
                // lesson, review r1 find 9).
                var fieldRect = new Rect(r.x, r.y, Mathf.Max(r.width, 120f), h);
                string cur = NativeUI.InfoSearch ?? "";
                GUI.SetNextControlName(INFO_SEARCH_CTRL);
                string next = GUI.TextField(fieldRect, cur, compareSearchStyle);
                infoSearchFocused = GUI.GetNameOfFocusedControl() == INFO_SEARCH_CTRL;
                if (string.IsNullOrEmpty(next))
                    // Deliberately the EXISTING "search..." key (picker search)
                    // so the hint ships translated on day one (#289).
                    GUI.Label(new Rect(fieldRect.x + 6f, fieldRect.y, fieldRect.width - 8f, h),
                              I18n.Tr("<color=#7788AA><i>search...</i></color>"), compareSearchHintStyle);
                if (next != cur)
                    NativeUI.InfoSearch = next;   // setter filters the nav list
            }
            catch { /* search is best-effort cosmetic */ }
        }

        // Bug 263 (Stan): My Stats history opponent search — 4th instance of
        // the IMGUI-over-anchor clone, gated to tab 0, own focus flag feeding
        // the T-chat mutex. NativeUI.HistorySearch's setter owns the debounce
        // stamp + dirty, so this only writes the property on change.
        private static bool histSearchFocused = false;
        public static bool IsHistSearchFocused => histSearchFocused;
        private const string HIST_SEARCH_CTRL = "HistSearchField";
        private static void DrawHistorySearch()
        {
            histSearchFocused = false;
            try
            {
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.CurrentTab == 0, SessionReportView.Active) || PageImguiHidden) return;   // M4
                Rect r = NativeUI.GetHistorySearchScreenRect();
                if (r.width < 1f || r.height < 1f) return;
                if (compareSearchStyle == null)
                    compareSearchStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, alignment = TextAnchor.MiddleLeft };
                if (compareSearchHintStyle == null)
                    compareSearchHintStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, alignment = TextAnchor.MiddleLeft, richText = true };
                float h = Mathf.Max(r.height, 22f);
                // Min width 120 (not the siblings' 200 — review r1 find 9):
                // the 240-unit anchor scales to ~160px at 720p, and a forced
                // 200px field would paint over the Clear button beside it.
                var fieldRect = new Rect(r.x, r.y, Mathf.Max(r.width, 120f), h);
                string cur = NativeUI.HistorySearch ?? "";
                GUI.SetNextControlName(HIST_SEARCH_CTRL);
                string next = GUI.TextField(fieldRect, cur, compareSearchStyle);
                // Cap the VISIBLE field to the server filter length (surrogate-
                // safe, no trim): the shown text, the request and the cache
                // identity then describe the same query, so stale rows can't
                // render under a longer label (review r2).
                next = ApiClient.CapHistoryQueryUnits(next);
                histSearchFocused = GUI.GetNameOfFocusedControl() == HIST_SEARCH_CTRL;
                if (string.IsNullOrEmpty(next))
                    // Deliberately the EXISTING "search players..." key — the
                    // filter matches opponent display names, and reusing the
                    // key ships translated in every locale on day one (#289).
                    GUI.Label(new Rect(fieldRect.x + 6f, fieldRect.y, fieldRect.width - 8f, h),
                              I18n.Tr("<color=#7788AA><i>search players...</i></color>"), compareSearchHintStyle);
                if (next != cur)
                    NativeUI.HistorySearch = next;
            }
            catch { /* search is best-effort cosmetic */ }
        }

        // ADMIN-UI-1: the admin pages' search field (the Log's today), the same
        // IMGUI-over-anchor pattern, its own focus flag in the T-chat mutex.
        // NativeUI.AdminSearch owns the debounce.
        private static bool adminSearchFocused = false;
        private const string ADMIN_SEARCH_CTRL = "AdminSearchField";
        private static void DrawAdminSearch()
        {
            adminSearchFocused = false;
            try
            {
                if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, NativeUI.AdminSearchShown, SessionReportView.Active) || PageImguiHidden) return;
                Rect r = NativeUI.GetAdminSearchScreenRect();
                if (r.width < 1f || r.height < 1f) return;
                if (compareSearchStyle == null)
                    compareSearchStyle = new GUIStyle(GUI.skin.textField) { fontSize = 13, alignment = TextAnchor.MiddleLeft };
                if (compareSearchHintStyle == null)
                    compareSearchHintStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, alignment = TextAnchor.MiddleLeft, richText = true };
                float h = Mathf.Max(r.height, 22f);
                var fieldRect = new Rect(r.x, r.y, r.width, h);
                string cur = NativeUI.AdminSearch;
                GUI.SetNextControlName(ADMIN_SEARCH_CTRL);
                string next = GUI.TextField(fieldRect, cur, compareSearchStyle);
                adminSearchFocused = GUI.GetNameOfFocusedControl() == ADMIN_SEARCH_CTRL;
                if (string.IsNullOrEmpty(next))
                    GUI.Label(new Rect(fieldRect.x + 6f, fieldRect.y, fieldRect.width - 8f, h),
                              I18n.Tr("<color=#7788AA><i>search...</i></color>"), compareSearchHintStyle);
                if (next != cur)
                    NativeUI.AdminSearch = next;
            }
            catch { /* search is best-effort cosmetic */ }
        }

        // ── Card hover tooltip (v1.26.8) ───────────────────────────────
        // NativeUI.FillRow registers a screen-space rect + the full card list
        // for each history row's chips line. On every OnGUI tick we check
        // Input.mousePosition against those rects and render a floating IMGUI
        // panel near the cursor showing the long card names — Sid's "vanilla
        // 2-letter chip with hover tooltip" request.
        public struct CardHoverRegion
        {
            public Rect screenRect;       // screen coordinates (origin bottom-left for Input.mousePosition)
            public string fullCardLine;    // pre-formatted "Mayhem, Empower, Echo, ..." string from server
            public bool isOpponent;        // tint the tooltip accent accordingly
            // Overrides (used by the 2v2 tab). titleOverride: null = default
            // "Your/Opponent's picks" header; "" = render NO header. bodyOverride:
            // null = derive bulleted lines from fullCardLine; else render this
            // pre-formatted (possibly multi-line, rich-text) string verbatim.
            public string titleOverride;
            public string bodyOverride;
            // Bug #61: live tracking. When sourceRT is set the hit test recomputes
            // the screen rect from the element's CURRENT world corners each frame,
            // so scrolling the history list can't desync the region from its text.
            // screenRect stays as the fallback if the element is destroyed.
            public RectTransform sourceRT;
            public Camera sourceCam;      // null = overlay canvas (corners are screen coords)
            public float widthFrac;       // rendered-text width fraction (learning #90); <=0 = full
            public RectTransform clipRT;  // scroll Viewport (Mask) — rows scrolled out don't hover
            // Bug #72: the width fraction froze at REGISTRATION time, and on the
            // first render after open/data-arrival TMP hasn't generated the text
            // yet — preferredWidth reads tiny/zero and the region registered
            // nearly unhittable ("hover doesn't work until the page is
            // refreshed"). Keep the text component and compute the fraction LIVE
            // at hit-test time, same treatment #61 gave the rect itself.
            public object sourceTxt;
        }
        private static readonly List<CardHoverRegion> _cardHoverRegions = new List<CardHoverRegion>(40);
        public static void ClearCardHoverRegions()
        {
            _cardHoverRegions.Clear();
            // Sept 6 item a, review a-M2: the profile-card name targets are NOT cleared
            // here. The FFA and 2v2 boards register their names and then call this to
            // re-register the recent-row hovers, which erased the names a moment after
            // registration. Name targets are cleared on tab switch (NativeUI.SwitchTab)
            // and page teardown (ProfileCard.Teardown); refreshes re-register by component.
            _scoreGraphRegions.Clear();
            _fpsGraphRegions.Clear();
        }

        // Bug #61: recompute a region's screen rect from its source element every
        // hit test. GetWorldCorners reflects the ScrollRect's current content
        // offset, so regions follow their rows while the user scrolls. Falls back
        // to the registration-time rect when the element is gone (pooled rows are
        // reused, not destroyed, so this only happens in teardown races).
        private static readonly Vector3[] _liveCornerBuf = new Vector3[4];
        private static readonly Rect _offscreenRect = new Rect(-99999f, -99999f, 1f, 1f);

        // Bug #72: rendered-text width fraction computed LIVE (see sourceTxt note).
        private static System.Reflection.PropertyInfo _pPrefWidth;
        internal static float LiveWidthFrac(object txt, RectTransform rt, float fallback)
        {
            try
            {
                if (txt == null || rt == null) return fallback;
                if (_pPrefWidth == null)
                    _pPrefWidth = txt.GetType().GetProperty("preferredWidth",
                        System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance);
                if (_pPrefWidth == null) return fallback;
                float localW = rt.rect.width;
                if (localW <= 0f) return fallback;
                float pref = (float)_pPrefWidth.GetValue(txt);
                if (pref <= 0f) return fallback;
                return Mathf.Clamp01(pref / localW);
            }
            catch { return fallback; }
        }
        internal static Rect LiveRegionRect(RectTransform rt, Camera cam, float frac, RectTransform clip, Rect fallback,
                                            RectTransform outerClip = null)
        {
            try
            {
                if (rt == null) return fallback;          // Unity fake-null when destroyed
                if (!rt.gameObject.activeInHierarchy) return _offscreenRect;
                Rect r = ScreenRectOf(rt, cam);
                if (frac > 0f && frac <= 1f) r.width = Mathf.Min(r.width, r.width * frac + 12f);
                // Clip against the scroll Viewport (its Mask hides rows visually;
                // without this a row scrolled out of the box would still hover).
                if (clip != null)
                {
                    Rect c = ScreenRectOf(clip, cam);
                    float xMin = Mathf.Max(r.xMin, c.xMin), xMax = Mathf.Min(r.xMax, c.xMax);
                    float yMin = Mathf.Max(r.yMin, c.yMin), yMax = Mathf.Min(r.yMax, c.yMax);
                    if (xMax - xMin < 1f || yMax - yMin < 1f) return _offscreenRect;
                    r = new Rect(xMin, yMin, xMax - xMin, yMax - yMin);
                }
                // F9: second mask — the FFA tab's whole-page outer viewport. A
                // row can be visible inside its list scroll yet outer-scrolled
                // beneath the page chrome; clip at hit-test time exactly like
                // the FFA cards/header path (TryGetFfaViewportClippedRect).
                if (outerClip != null)
                {
                    Rect c = ScreenRectOf(outerClip, cam);
                    float xMin = Mathf.Max(r.xMin, c.xMin), xMax = Mathf.Min(r.xMax, c.xMax);
                    float yMin = Mathf.Max(r.yMin, c.yMin), yMax = Mathf.Min(r.yMax, c.yMax);
                    if (xMax - xMin < 1f || yMax - yMin < 1f) return _offscreenRect;
                    r = new Rect(xMin, yMin, xMax - xMin, yMax - yMin);
                }
                return r;
            }
            catch { return fallback; }
        }
        private static Rect ScreenRectOf(RectTransform rt, Camera cam)
        {
            rt.GetWorldCorners(_liveCornerBuf);
            Vector2 sMin, sMax;
            if (cam == null)
            {
                sMin = new Vector2(_liveCornerBuf[0].x, _liveCornerBuf[0].y);
                sMax = new Vector2(_liveCornerBuf[2].x, _liveCornerBuf[2].y);
            }
            else
            {
                Vector3 p0 = cam.WorldToScreenPoint(_liveCornerBuf[0]);
                Vector3 p2 = cam.WorldToScreenPoint(_liveCornerBuf[2]);
                sMin = new Vector2(p0.x, p0.y);
                sMax = new Vector2(p2.x, p2.y);
            }
            return new Rect(sMin.x, sMin.y, Mathf.Max(1f, sMax.x - sMin.x), Mathf.Max(1f, sMax.y - sMin.y));
        }

        // ── Score-history hover graph (item 4, v1.30) ──────────────────
        // FillRow registers each history row's W/L score text with the match's
        // cumulative scoring timeline ("myTotal:oppTotal,..."). Hovering pops a
        // small line graph: green = you, red = opponent, x = scoring events.
        public struct ScoreGraphRegion
        {
            public Rect screenRect;   // bottom-left-origin screen coords
            public string timeline;
            public bool won;
            public RectTransform sourceRT;   // bug #61: live tracking (see CardHoverRegion)
            public Camera sourceCam;
            public float widthFrac;
            public RectTransform clipRT;
            public object sourceTxt;         // bug #72: live width fraction (see CardHoverRegion)
        }
        private static readonly List<ScoreGraphRegion> _scoreGraphRegions = new List<ScoreGraphRegion>(40);
        public static void RegisterScoreGraphRegion(Rect screenRect, string timeline, bool won)
            => RegisterScoreGraphRegion(screenRect, timeline, won, null, null, -1f, null);
        public static void RegisterScoreGraphRegion(Rect screenRect, string timeline, bool won,
                                                    RectTransform sourceRT, Camera sourceCam, float widthFrac,
                                                    RectTransform clipRT, object sourceTxt = null)
        {
            if (string.IsNullOrEmpty(timeline)) return;
            _scoreGraphRegions.Add(new ScoreGraphRegion {
                screenRect = screenRect, timeline = timeline, won = won,
                sourceRT = sourceRT, sourceCam = sourceCam, widthFrac = widthFrac, clipRT = clipRT,
                sourceTxt = sourceTxt,
            });
        }

        // Rotated-texture line segment — IMGUI has no native line primitive.
        internal static void GuiLine(Vector2 a, Vector2 b, Color color, float width)
        {
            var prev = GUI.color;
            GUI.color = color;
            float len = Vector2.Distance(a, b);
            if (len < 0.5f) { GUI.color = prev; return; }
            float ang = Mathf.Atan2(b.y - a.y, b.x - a.x) * Mathf.Rad2Deg;
            var mtx = GUI.matrix;
            GUIUtility.RotateAroundPivot(ang, a);
            GUI.DrawTexture(new Rect(a.x, a.y - width / 2f, len, width), Texture2D.whiteTexture);
            GUI.matrix = mtx;
            GUI.color = prev;
        }

        private static GUIStyle _scoreGraphLbl;
        private static void DrawScoreHoverGraph()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            // July 22: tab 8 (2v2) hosts hover graphs too.
            if (!NativeUI.IsOpen || (NativeUI.CurrentTab != 0 && NativeUI.CurrentTab != 8)) return;
            if (_scoreGraphRegions.Count == 0) return;
            Vector2 mp = Input.mousePosition;
            ScoreGraphRegion? hit = null;
            for (int i = _scoreGraphRegions.Count - 1; i >= 0; i--)
            {
                var reg = _scoreGraphRegions[i];
                // Bug #61: live rect so scrolling can't desync region from row.
                // Bug #72: live width fraction too (frozen frac was ~0 on first render).
                float liveFrac = LiveWidthFrac(reg.sourceTxt, reg.sourceRT, reg.widthFrac);
                Rect rr = LiveRegionRect(reg.sourceRT, reg.sourceCam, liveFrac, reg.clipRT, reg.screenRect);
                if (rr.Contains(mp)) { hit = reg; break; }
            }
            if (hit == null) return;

            // W7 (Aug 19): popup rect near the mouse exactly as before; the
            // parse+paint core moved to PaintScoreGraph so a fixed-rect caller
            // can render the same chart.
            float w = 280f, h = 178f;
            // IMGUI is top-left origin; mousePosition is bottom-left.
            float gx = Mathf.Min(mp.x + 18f, Screen.width - w - 8f);
            float gy = Mathf.Clamp(Screen.height - mp.y - h / 2f, 8f, Screen.height - h - 8f);
            PaintScoreGraph(new Rect(gx, gy, w, h), hit.Value.timeline, hit.Value.won);
        }

        // W7 (Aug 19): fixed-rect paint core of the scoring-history chart. No
        // NativeUI/tab/Repaint gating in here — callers own that (the hover
        // wrapper above stays Repaint-gated; a fixed-rect caller gates itself).
        // `box` is the chart body ((gx,gy,w,h) of the old popup); the black
        // backdrop paints 4px past it on every side, as the popup always has.
        // `won` is not consumed by the paint (line colors are fixed green =
        // subject / red = opponent) — carried so the fixed-rect contract keeps
        // the row's result alongside its timeline without a second lookup.
        // `subjectLabel` (PRE-SANITIZED display name, #100/#156 — sanitize at
        // the caller) selects a named header; null keeps the hover path's
        // you-vs-opponent template byte-identically.
        public static void PaintScoreGraph(Rect box, string pointTimeline, bool won, string subjectLabel = null)
        {
            // Parse "a:b,a:b,..." into two cumulative series (prepend 0:0).
            if (string.IsNullOrEmpty(pointTimeline)) return;
            var parts = pointTimeline.Split(',');
            int n = parts.Length + 1;
            if (n < 3) return;
            var mine = new int[n]; var theirs = new int[n];
            int maxV = 1;
            for (int i = 1; i < n; i++)
            {
                var ab = parts[i - 1].Split(':');
                if (ab.Length != 2) return;
                int a, b;
                if (!int.TryParse(ab[0], out a) || !int.TryParse(ab[1], out b)) return;
                mine[i] = a; theirs[i] = b;
                if (a > maxV) maxV = a; if (b > maxV) maxV = b;
            }

            if (_scoreGraphLbl == null)
                _scoreGraphLbl = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 12, richText = true, fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleLeft,
                    // Bug #72 part 2: ROUNDS' IMGUI skin has taller font metrics than
                    // 12pt suggests — glyphs were clipped top+bottom inside the short
                    // label rects ("totally unreadable"). Overflow lets glyphs render
                    // past the rect instead of clipping; rects also got taller.
                    clipping = TextClipping.Overflow, wordWrap = false,
                };

            float w = box.width, h = box.height, pad = 30f;
            float gx = box.x, gy = box.y;
            GUI.DrawTexture(new Rect(gx - 4, gy - 4, w + 8, h + 8), Texture2D.whiteTexture,
                ScaleMode.StretchToFill, true, 0, new Color(0f, 0f, 0f, 0.93f), 0, 0);
            // W7: the named branch keeps the opponent legend — this chart is
            // inherently two-sided, so dropping the red legend (the F13 rule
            // for single-participant series) would leave a line unexplained.
            string header = !string.IsNullOrEmpty(subjectLabel)
                ? I18n.TrF("<color=#CCCCCC>Scoring history</color>  <color=#66DD66>{0}</color> <color=#888>vs</color> <color=#DD7777>opponent</color>", subjectLabel)
                : I18n.Tr("<color=#CCCCCC>Scoring history</color>  <color=#66DD66>you</color> <color=#888>vs</color> <color=#DD7777>opponent</color>");
            GUI.Label(new Rect(gx + 8, gy + 2, w - 16, 24),
                header,
                _scoreGraphLbl);

            Rect plot = new Rect(gx + pad, gy + 30f, w - pad - 10f, h - 30f - 26f);
            // Gridlines at each full round (2 points).
            for (int v = 0; v <= maxV; v += 2)
            {
                float y = plot.yMax - plot.height * v / maxV;
                GuiLine(new Vector2(plot.xMin, y), new Vector2(plot.xMax, y), new Color(1f, 1f, 1f, 0.08f), 1f);
                GUI.Label(new Rect(gx + 4, y - 11f, pad - 6f, 22f), $"<color=#777>{v / 2}</color>", _scoreGraphLbl);
            }
            // Polylines.
            for (int i = 1; i < n; i++)
            {
                float x0 = plot.xMin + plot.width * (i - 1) / (n - 1);
                float x1 = plot.xMin + plot.width * i / (n - 1);
                float myY0 = plot.yMax - plot.height * mine[i - 1] / maxV;
                float myY1 = plot.yMax - plot.height * mine[i] / maxV;
                float opY0 = plot.yMax - plot.height * theirs[i - 1] / maxV;
                float opY1 = plot.yMax - plot.height * theirs[i] / maxV;
                GuiLine(new Vector2(x0, opY0), new Vector2(x1, opY1), new Color(0.87f, 0.47f, 0.47f, 0.95f), 2f);
                GuiLine(new Vector2(x0, myY0), new Vector2(x1, myY1), new Color(0.40f, 0.87f, 0.40f, 0.95f), 2f);
            }
            GUI.Label(new Rect(gx + 8, gy + h - 24f, w - 16, 22f),
                I18n.Tr("<color=#777>rounds on the left - each step is one point scored</color>"), _scoreGraphLbl);
        }

        // ── FPS / Ping hover graphs (July 21 item 2 · July 22 item 3) ────────
        // FillRow registers the FPS text and the Ping text as SEPARATE regions —
        // hovering FPS pops only the FPS chart, hovering Ping pops only the ping
        // chart, each using the full popup so both get plenty of room. `isPing`
        // just picks the axis units/gridlines. Colors match the row tags
        // (blue #99B3E6 = you, red-ish #E69988 = opponent). You-series samples
        // at 5s (fps) / 3s (ping); opponent at 3s — a shared time axis aligns
        // them so a genuine network hiccup shows on both lines together.
        public struct FpsGraphRegion
        {
            public Rect screenRect;
            public string mySeries;
            public string oppSeries;
            public int kind;            // 0=fps 1=ping 2=hit pairs 3=block pairs 4=player combo (2v2) 5=dps
            public float myStep;        // seconds per "my" sample (5 = 1v1 fps buckets, else 3)
            public bool subjectIsOpp;   // kind 2/3/4: hovered player uses the red/orange palette
            public string pairHit;      // kind 4: "fired:hit,..." for the combo popup
            public string pairBlock;    // kind 4: "dmgTaken:blocksSucc,..."
            public string subjectLabel; // kind 4: player name for the popup title
            public string pointTimes;   // "12,47,..." seconds since match start (marker X)
            public string pointTimeline;// "mine:theirs,..." viewer-relative (marker color = scorer)
            // Bug 181 (Stan) item 2: the row's real match length in seconds.
            // >0 = the pair chart scales its samples across the whole game
            // (x = duration * i/(n-1)) — correct for BOTH old fixed-cadence
            // and new decimated timelines; 0 = legacy (n-1)*3s estimate.
            public int durationSeconds;
            // F9: FFA regions also carry the whole-tab OUTER viewport — the
            // hit test clips against BOTH masks live (the inner list clip
            // alone let a row outer-scrolled under the page chrome keep a
            // live hover region). Null for tabs 0/8 = behavior unchanged.
            public RectTransform outerClipRT;
            public RectTransform sourceRT;
            public Camera sourceCam;
            public float widthFrac;
            public RectTransform clipRT;
            public object sourceTxt;
        }
        private static readonly List<FpsGraphRegion> _fpsGraphRegions = new List<FpsGraphRegion>(60);
        public static void RegisterFpsGraphRegion(Rect screenRect, string mySeries, string oppSeries, bool isPing,
                                                  RectTransform sourceRT, Camera sourceCam, float widthFrac,
                                                  RectTransform clipRT, object sourceTxt = null,
                                                  string pointTimes = null, string pointTimeline = null,
                                                  float myStep = 0f,
                                                  RectTransform outerClipRT = null, string subjectLabel = null,
                                                  int durationSeconds = 0)
        {
            if (string.IsNullOrEmpty(mySeries) && string.IsNullOrEmpty(oppSeries)) return;
            _fpsGraphRegions.Add(new FpsGraphRegion {
                screenRect = screenRect, mySeries = mySeries ?? "", oppSeries = oppSeries ?? "",
                kind = isPing ? 1 : 0, myStep = myStep > 0f ? myStep : (isPing ? 3f : 5f),
                pointTimes = pointTimes, pointTimeline = pointTimeline,
                outerClipRT = outerClipRT, subjectLabel = subjectLabel,
                // F7 (Codex r3): decimated timelines have variable stride —
                // the row's real duration lets the chart spread each series
                // across the whole game instead of assuming 3s/5s cadence.
                durationSeconds = durationSeconds > 0 ? durationSeconds : 0,
                sourceRT = sourceRT, sourceCam = sourceCam, widthFrac = widthFrac, clipRT = clipRT,
                sourceTxt = sourceTxt,
            });
        }

        // Aug 7 item 3d: damage-per-second. Shares the fps/ping popup (one big
        // plot, point markers, auto Y) but is its OWN kind because a DPS series
        // is DERIVED — an idle interval is a genuine 0, and kind 0/1's parser
        // drops zeros, which would shift every later sample left and make the
        // time axis lie. `myStep` is the emitter's sample interval; unlike
        // fps/ping (where the opponent line is always the 3s heartbeat) BOTH
        // DPS lines come from the same cadence, so the caller's step drives both.
        public static void RegisterDpsGraphRegion(Rect screenRect, string mySeries, string oppSeries,
                                                  RectTransform sourceRT, Camera sourceCam, float widthFrac,
                                                  RectTransform clipRT, object sourceTxt = null,
                                                  string pointTimes = null, string pointTimeline = null,
                                                  float myStep = 0f,
                                                  RectTransform outerClipRT = null, string subjectLabel = null,
                                                  int durationSeconds = 0)
        {
            if (string.IsNullOrEmpty(mySeries) && string.IsNullOrEmpty(oppSeries)) return;
            _fpsGraphRegions.Add(new FpsGraphRegion {
                screenRect = screenRect, mySeries = mySeries ?? "", oppSeries = oppSeries ?? "",
                kind = 5, myStep = myStep > 0f ? myStep : 3f,
                pointTimes = pointTimes, pointTimeline = pointTimeline,
                outerClipRT = outerClipRT, subjectLabel = subjectLabel,
                durationSeconds = durationSeconds > 0 ? durationSeconds : 0,   // F7 (Codex r3)
                sourceRT = sourceRT, sourceCam = sourceCam, widthFrac = widthFrac, clipRT = clipRT,
                sourceTxt = sourceTxt,
            });
        }

        // July 22 item 1: hover region for a single player's cumulative PAIR
        // series — Hit% ("fired:hit,...") or Block% ("dmgTaken:blocksSucc,...").
        public static void RegisterPairGraphRegion(Rect screenRect, string pairSeries, bool isBlock, bool subjectIsOpp,
                                                   RectTransform sourceRT, Camera sourceCam, float widthFrac,
                                                   RectTransform clipRT, object sourceTxt,
                                                   string pointTimes, string pointTimeline,
                                                   RectTransform outerClipRT = null, string subjectLabel = null,
                                                   int durationSeconds = 0)
        {
            if (string.IsNullOrEmpty(pairSeries) || pairSeries.IndexOf(':') < 0) return;
            _fpsGraphRegions.Add(new FpsGraphRegion {
                screenRect = screenRect, mySeries = pairSeries, oppSeries = "",
                kind = isBlock ? 3 : 2, myStep = 3f, subjectIsOpp = subjectIsOpp,
                pointTimes = pointTimes, pointTimeline = pointTimeline,
                outerClipRT = outerClipRT, subjectLabel = subjectLabel,
                durationSeconds = durationSeconds > 0 ? durationSeconds : 0,
                sourceRT = sourceRT, sourceCam = sourceCam, widthFrac = widthFrac, clipRT = clipRT,
                sourceTxt = sourceTxt,
            });
        }

        // July 22 item 7: one hover target per 2v2 player — pops a 2x2 combo
        // popup (FPS / Ping / Hit / Block) for that player.
        public static void RegisterPlayerComboRegion(Rect screenRect, string fpsSeries, string pingSeries,
                                                     string hitPairs, string blockPairs,
                                                     string playerName, bool isRightTeam,
                                                     RectTransform sourceRT, Camera sourceCam, float widthFrac,
                                                     RectTransform clipRT, object sourceTxt)
        {
            if (string.IsNullOrEmpty(fpsSeries) && string.IsNullOrEmpty(pingSeries)
                && string.IsNullOrEmpty(hitPairs) && string.IsNullOrEmpty(blockPairs)) return;
            _fpsGraphRegions.Add(new FpsGraphRegion {
                screenRect = screenRect, mySeries = fpsSeries ?? "", oppSeries = pingSeries ?? "",
                kind = 4, myStep = 3f, subjectIsOpp = isRightTeam,
                pairHit = hitPairs, pairBlock = blockPairs, subjectLabel = playerName,
                sourceRT = sourceRT, sourceCam = sourceCam, widthFrac = widthFrac, clipRT = clipRT,
                sourceTxt = sourceTxt,
            });
        }

        private static int[] ParseFpsSeries(string csv)
        {
            if (string.IsNullOrEmpty(csv)) return null;
            var parts = csv.Split(',');
            var vals = new List<int>(parts.Length);
            foreach (var s in parts) { int v; if (int.TryParse(s, out v) && v > 0) vals.Add(v); }
            return vals.Count >= 2 ? vals.ToArray() : null;
        }

        // Parse "a:b,a:b,..." cumulative pairs into two aligned arrays. Unlike
        // ParseFpsSeries, zeros are KEPT (a 0-damage or 0-hit prefix is real
        // data on a cumulative series); a 0:0 origin is prepended.
        private static bool ParsePairSeries(string csv, out int[] first, out int[] second)
        {
            first = null; second = null;
            if (string.IsNullOrEmpty(csv)) return false;
            var parts = csv.Split(',');
            var a = new List<int>(parts.Length + 1) { 0 };
            var b = new List<int>(parts.Length + 1) { 0 };
            foreach (var s in parts)
            {
                int ci = s.IndexOf(':');
                if (ci <= 0) continue;
                int x, y;
                if (!int.TryParse(s.Substring(0, ci), out x) || !int.TryParse(s.Substring(ci + 1), out y)) continue;
                a.Add(x); b.Add(y);
            }
            if (a.Count < 3) return false;
            first = a.ToArray(); second = b.ToArray();
            return true;
        }

        // Flat int series that KEEPS zeros — same rule as ParsePairSeries, no
        // pair split and no prepended origin (a DPS sample IS an interval, so
        // the caller's first entry is already the first one). Dropping a 0 here
        // would not just lose a point, it would slide every later sample one
        // interval earlier on the shared time axis.
        private static int[] ParseIntSeriesKeepZeros(string csv)
        {
            if (string.IsNullOrEmpty(csv)) return null;
            var parts = csv.Split(',');
            var vals = new List<int>(parts.Length);
            foreach (var s in parts) { int v; if (int.TryParse(s, out v)) vals.Add(v); }
            return vals.Count >= 2 ? vals.ToArray() : null;
        }

        // July 22 item 1: vertical marker per point scored, colored by scorer
        // (green = the viewer, red = opponent side). Times come from point_times
        // (seconds since start); who-scored is derived by diffing the
        // viewer-relative point_timeline pairs. Drawn UNDER the series lines.
        private static float DrawPointMarkers(Rect plot, float maxT, string pointTimes, string pointTimeline, bool drawNow)
        {
            if (string.IsNullOrEmpty(pointTimes) || string.IsNullOrEmpty(pointTimeline)) return 0f;
            var tParts = pointTimes.Split(',');
            var sParts = pointTimeline.Split(',');
            int n = Mathf.Min(tParts.Length, sParts.Length);
            float lastT = 0f;
            int prevMine = 0, prevTheirs = 0;
            for (int i = 0; i < n; i++)
            {
                int t;
                if (!int.TryParse(tParts[i], out t)) continue;
                if (t > lastT) lastT = t;
                if (!drawNow) { }
                int ci = sParts[i].IndexOf(':');
                if (ci <= 0) continue;
                int mv, tv;
                if (!int.TryParse(sParts[i].Substring(0, ci), out mv) || !int.TryParse(sParts[i].Substring(ci + 1), out tv)) continue;
                bool mineScored = mv > prevMine;
                bool theirsScored = tv > prevTheirs;
                prevMine = mv; prevTheirs = tv;
                if (drawNow && maxT > 0f)
                {
                    float x = plot.xMin + plot.width * Mathf.Clamp01(t / maxT);
                    // Both changed in one poll tick (rare) → draw both, offset 2px.
                    if (mineScored)
                        GuiLine(new Vector2(x, plot.yMin), new Vector2(x, plot.yMax), new Color(0.30f, 0.85f, 0.30f, 0.35f), 2f);
                    if (theirsScored)
                        GuiLine(new Vector2(x + (mineScored ? 2f : 0f), plot.yMin), new Vector2(x + (mineScored ? 2f : 0f), plot.yMax), new Color(0.90f, 0.30f, 0.30f, 0.35f), 2f);
                }
            }
            return lastT;
        }

        private static void DrawFpsHoverGraph()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            // Gate = the set of tabs that REGISTER into _fpsGraphRegions: My
            // Stats (0), 2v2 (8) and the FFA tab (12 — per-player Hit/Block/
            // FPS/ping cells). Safe because SwitchTab clears every region list
            // on tab change, so allowing a tab here can't resurrect stale
            // regions from another tab's last render.
            if (!NativeUI.IsOpen || (NativeUI.CurrentTab != 0 && NativeUI.CurrentTab != 8 && NativeUI.CurrentTab != 12)) return;
            if (_fpsGraphRegions.Count == 0) return;
            Vector2 mp = Input.mousePosition;
            FpsGraphRegion? hit = null;
            for (int i = _fpsGraphRegions.Count - 1; i >= 0; i--)
            {
                var reg = _fpsGraphRegions[i];
                float liveFrac = LiveWidthFrac(reg.sourceTxt, reg.sourceRT, reg.widthFrac);
                Rect rr = LiveRegionRect(reg.sourceRT, reg.sourceCam, liveFrac, reg.clipRT, reg.screenRect, reg.outerClipRT);
                if (rr.Contains(mp)) { hit = reg; break; }
            }
            if (hit == null) return;

            int kind = hit.Value.kind;
            if (kind == 4) { DrawPlayerComboGraph(hit.Value, mp); return; }
            // Only 2/3 are the pair chart — 5 (dps) is a flat series and falls
            // through to this popup, so the old `kind >= 2` catch-all would have
            // sent it to the wrong renderer.
            if (kind == 2 || kind == 3) { DrawPairHoverGraph(hit.Value, mp); return; }

            // W7 (Aug 19): popup rect near the mouse exactly as before; the
            // parse+paint core moved to PaintTeleGraph so a fixed-rect caller
            // can render the same chart. (The _scoreGraphLbl lazy init that
            // used to sit above the kind dispatch lives in each painter now —
            // DrawPlayerComboGraph always had its own.)
            float w = 360f, h = 230f;
            float gx = Mathf.Min(mp.x + 18f, Screen.width - w - 8f);
            float gy = Mathf.Clamp(Screen.height - mp.y - h / 2f, 8f, Screen.height - h - 8f);
            PaintTeleGraph(new Rect(gx, gy, w, h), hit.Value.mySeries, hit.Value.oppSeries, kind,
                           hit.Value.myStep, hit.Value.pointTimes, hit.Value.pointTimeline,
                           hit.Value.subjectLabel, hit.Value.durationSeconds);
        }

        // W7 (Aug 19): fixed-rect paint core of the FPS/Ping/DPS chart —
        // DrawFpsHoverGraph's parse+paint body, with (gx,gy,w,h) taken from
        // `box`. No NativeUI/tab/Repaint gating in here — callers own that.
        // The black backdrop paints 4px past the box on every side, as the
        // hover popup always has. kind: 0 fps / 1 ping / 5 dps (pair kinds 2/3
        // live in PaintPairGraph; the 2v2 combo stays in DrawPlayerComboGraph).
        // legendMine/legendOpp (PRE-SANITIZED display names, #100/#156 —
        // sanitize at the caller) select a two-name header; when null,
        // subjectLabel / you-vs-opponent render byte-identically to the hover
        // path.
        public static void PaintTeleGraph(Rect box, string mySeries, string oppSeries, int kind,
                                          float myStep, string pointTimes, string pointTimeline,
                                          string subjectLabel, int durationSeconds,
                                          string legendMine = null, string legendOpp = null)
        {
            bool isPing = kind == 1;
            bool isDps = kind == 5;
            // Hover regions always carry a positive step (registration defaults
            // it); mirror those defaults so a fixed-rect caller may pass 0.
            if (myStep <= 0f) myStep = isDps || isPing ? 3f : 5f;
            // DPS keeps its zeros (see ParseIntSeriesKeepZeros); fps/ping drop
            // theirs, where a 0 means "no sample", not "zero frames".
            var mine = isDps ? ParseIntSeriesKeepZeros(mySeries) : ParseFpsSeries(mySeries);
            var opp = isDps ? ParseIntSeriesKeepZeros(oppSeries) : ParseFpsSeries(oppSeries);
            if (mine == null && opp == null) return;
            // Both DPS lines share the emitter cadence; fps/ping opponent
            // samples are always the 3s heartbeat.
            float oppStep = isDps ? myStep : 3f;
            // F7 (Codex r3): decimated timelines have variable stride — when
            // the registration site knew the row's real duration, spread each
            // series across it (interval = duration/(n-1)) instead of the
            // fixed 3s/5s cadence, exactly like the pair chart already does.
            // Legacy rows (no duration) keep the cadence estimate.
            int knownDur = durationSeconds;
            if (knownDur > 0)
            {
                if (mine != null && mine.Length >= 2) myStep = knownDur / (float)(mine.Length - 1);
                if (opp != null && opp.Length >= 2) oppStep = knownDur / (float)(opp.Length - 1);
            }

            if (_scoreGraphLbl == null)
                _scoreGraphLbl = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 12, richText = true, fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleLeft,
                    clipping = TextClipping.Overflow, wordWrap = false,
                };

            // One big chart per hover (July 22): the whole popup is the plot, so
            // a 600-vs-30 FPS gap or a big latency spike still reads clearly.
            float w = box.width, h = box.height, pad = 44f;
            float gx = box.x, gy = box.y;
            GUI.DrawTexture(new Rect(gx - 4, gy - 4, w + 8, h + 8), Texture2D.whiteTexture,
                ScaleMode.StretchToFill, true, 0, new Color(0f, 0f, 0f, 0.93f), 0, 0);
            // F13: FFA regions carry a subject label — a single participant's
            // series, so the you-vs-opponent phrasing (and its legend) would
            // misattribute the line. Name the player instead and drop the
            // opponent legend. Tabs 0/8 never set the label → byte-identical.
            // Aug 3: the UNLABELED branch (tabs 0/8) is now two whole templates
            // too. It used to interpolate a `title` local into the sentence, so
            // the finished string could never match a catalogue key — and the
            // you/vs/opponent legend has to travel WITH the sentence to be
            // translatable as one unit.
            // Aug 7: the metric name is baked INTO each sentence, so a new kind
            // needs its own pair of whole templates — there is no hole a caller
            // could fill to stop the fps one saying FPS.
            // W7 (Aug 19): legendMine/legendOpp name BOTH lines. The name pair
            // rides the existing named-subject template's single hole — holes
            // carry DATA, and markup-through-holes is established practice (the
            // combo header passes a color hex through one) — so the metric
            // sentences keep their catalogue keys (#289/#357). The gray "vs"
            // separator is a literal, the one token this composition leaves
            // untranslated.
            bool namedPair = !string.IsNullOrEmpty(legendMine) && !string.IsNullOrEmpty(legendOpp);
            string subjectArg = namedPair
                ? legendMine + "</color> <color=#888>vs</color> <color=#E69988>" + legendOpp
                : subjectLabel;
            string header = namedPair || !string.IsNullOrEmpty(subjectLabel)
                ? (isDps
                    ? I18n.TrF("<color=#CCCCCC>Damage per second over the match</color>  <color=#99B3E6>{0}</color>", subjectArg)
                    : isPing
                    ? I18n.TrF("<color=#CCCCCC>Latency (ms) over the match</color>  <color=#99B3E6>{0}</color>", subjectArg)
                    : I18n.TrF("<color=#CCCCCC>FPS over the match</color>  <color=#99B3E6>{0}</color>", subjectArg))
                : (isDps
                    ? I18n.Tr("<color=#CCCCCC>Damage per second over the match</color>  <color=#99B3E6>you</color> <color=#888>vs</color> <color=#E69988>opponent</color>")
                    : isPing
                    ? I18n.Tr("<color=#CCCCCC>Latency (ms) over the match</color>  <color=#99B3E6>you</color> <color=#888>vs</color> <color=#E69988>opponent</color>")
                    : I18n.Tr("<color=#CCCCCC>FPS over the match</color>  <color=#99B3E6>you</color> <color=#888>vs</color> <color=#E69988>opponent</color>"));
            GUI.Label(new Rect(gx + 8, gy + 2, w - 16, 24),
                header,
                _scoreGraphLbl);

            float maxT = 1f;
            if (mine != null) maxT = Mathf.Max(maxT, (mine.Length - 1) * myStep);
            if (opp != null) maxT = Mathf.Max(maxT, (opp.Length - 1) * oppStep);
            if (knownDur > maxT) maxT = knownDur;   // F7: the real match length owns the axis
            // Marker times can outrun the series (samples cap earlier) — include
            // them in the axis so late points still land inside the plot.
            Rect plotProbe = default(Rect);
            float lastMarkT = DrawPointMarkers(plotProbe, 0f, pointTimes, pointTimeline, false);
            if (lastMarkT > maxT) maxT = lastMarkT;

            // Auto-scaled Y so a huge FPS ceiling or a latency spike both fit,
            // with a small headroom margin so the peak isn't glued to the top.
            // DPS seeds low (a quiet match genuinely peaks in single digits) and
            // auto-scales up from there like the other two.
            int maxV = isDps ? 10 : isPing ? 60 : 90;
            if (mine != null) foreach (var v in mine) if (v > maxV) maxV = v;
            if (opp != null) foreach (var v in opp) if (v > maxV) maxV = v;
            maxV = Mathf.CeilToInt(maxV * 1.08f);

            Rect plot = new Rect(gx + pad, gy + 34f, w - pad - 12f, h - 34f - 14f);

            // Adaptive gridlines: a "nice" step that yields ~4-6 lines across the
            // current range — so a 30-FPS chart and a 600-FPS chart both read.
            // DPS borrows the pair chart's finer ladder: its range often ends at
            // ~11, where the fps ladder's 10 floor draws exactly one line.
            int[] steps = isDps
                ? new[] { 1, 2, 5, 10, 20, 25, 50, 100, 150, 200, 300, 500, 1000 }
                : new[] { 10, 20, 25, 30, 50, 60, 100, 120, 150, 200, 250, 300, 500, 600, 1000 };
            int gstep = steps[steps.Length - 1];
            foreach (int s in steps) { if (maxV / s <= 6) { gstep = s; break; } }
            for (int gl = gstep; gl <= maxV; gl += gstep)
            {
                float y = plot.yMax - plot.height * gl / maxV;
                GuiLine(new Vector2(plot.xMin, y), new Vector2(plot.xMax, y), new Color(1f, 1f, 1f, 0.08f), 1f);
                GUI.Label(new Rect(gx + 2, y - 11f, pad - 6f, 22f), $"<color=#777>{gl}</color>", _scoreGraphLbl);
            }

            // Point-scored markers (July 22 item 1) — under the series lines.
            DrawPointMarkers(plot, maxT, pointTimes, pointTimeline, true);

            System.Action<int[], float, Color> drawSeries = (vals, step, col) =>
            {
                if (vals == null) return;
                for (int i = 1; i < vals.Length; i++)
                {
                    float x0 = plot.xMin + plot.width * ((i - 1) * step / maxT);
                    float x1 = plot.xMin + plot.width * (i * step / maxT);
                    float y0 = plot.yMax - plot.height * Mathf.Min(vals[i - 1], maxV) / maxV;
                    float y1 = plot.yMax - plot.height * Mathf.Min(vals[i], maxV) / maxV;
                    GuiLine(new Vector2(x0, y0), new Vector2(x1, y1), col, 2f);
                }
            };
            drawSeries(opp, oppStep, new Color(0.90f, 0.60f, 0.53f, 0.95f));
            drawSeries(mine, myStep, new Color(0.60f, 0.70f, 0.90f, 0.95f));
        }

        // July 22 item 1 / bug 181 (Stan) redesign: single-player cumulative
        // pair chart.
        // kind 2 (Hit Rate): shots fired vs shots hit, one Y scale.
        // kind 3 (Block): TWO dialects. "v2|"-prefixed series carry cumulative
        //   "activated:successful" pairs (the redesigned sampler) and render
        //   as "Block Rate" on ONE shared y-scale like the shots graph (bug
        //   #182, Stan — successes <= activations is structural enough that a
        //   second axis just misleads); UNPREFIXED legacy series stay the
        //   honest old "damage taken vs successful blocks" and KEEP dual axes
        //   (damage is ~100x block counts — one scale would flatten the
        //   success line to zero).
        // Header is two lines: identity line, then a legend whose TEXT colours
        // are the two line colours — deliberately DISTINCT hues (amber vs
        // cyan) instead of two shades of one side colour (Stan: "less similar
        // colors"), and the identity line stays grey so neither collides.
        private static void DrawPairHoverGraph(FpsGraphRegion reg, Vector2 mp)
        {
            // W7 (Aug 19): popup rect near the mouse exactly as before; the
            // parse+paint core moved to PaintPairGraph. The popup HEIGHT
            // depends on whether point markers render (third header line), so
            // the wrapper runs the same marker probe the painter does.
            float lastMarkT = DrawPointMarkers(default(Rect), 0f, reg.pointTimes, reg.pointTimeline, false);
            float headerH = lastMarkT > 0f ? 60f : 42f;   // 2 or 3 18px header lines
            // Plot area stays ~178px tall; bottom band = 20px mm:ss ticks +
            // 22px footer. Net h: 262 without markers, 280 with.
            float w = 360f, h = headerH + 178f + 42f;
            float gx = Mathf.Min(mp.x + 18f, Screen.width - w - 8f);
            float gy = Mathf.Clamp(Screen.height - mp.y - h / 2f, 8f, Screen.height - h - 8f);
            PaintPairGraph(new Rect(gx, gy, w, h), reg.mySeries, reg.kind == 3,
                           reg.pointTimes, reg.pointTimeline, reg.subjectLabel,
                           reg.durationSeconds, reg.subjectIsOpp);
        }

        // W7 (Aug 19): fixed-rect paint core of the Hit/Block pair chart — the
        // old DrawPairHoverGraph body with (gx,gy,w,h) taken from `box`. No
        // NativeUI/tab/Repaint gating in here — callers own that. The black
        // backdrop paints 4px past the box on every side, as the popup always
        // has. The v2| block dialect logic is intact (v2 = cumulative
        // activated:successful on ONE shared axis; legacy = damage-vs-blocks
        // on dual axes). `subjectIsOpp` is not in the brief's signature but is
        // required for byte-identical unlabeled titles (it picks Opponent/Your
        // on tabs 0/8); fixed-rect callers naming their subject never set it.
        public static void PaintPairGraph(Rect box, string pairSeries, bool isBlock,
                                          string pointTimes, string pointTimeline,
                                          string subjectLabel, int durationSeconds,
                                          bool subjectIsOpp = false)
        {
            string series = pairSeries ?? "";
            bool blockV2 = false;
            if (isBlock && series.StartsWith("v2|", StringComparison.Ordinal))
            {
                blockV2 = true;
                series = series.Substring(3);
            }
            int[] a, b;
            if (!ParsePairSeries(series, out a, out b)) return;
            // A = denominator line (fired / activated / dmg taken) in amber;
            // B = numerator line (hits / successes) in cyan.
            Color colA = new Color(0.91f, 0.72f, 0.31f, 0.95f);
            Color colB = new Color(0.36f, 0.78f, 0.94f, 0.95f);
            string hexA = "#E8B84F", hexB = "#5CC7F0";

            if (_scoreGraphLbl == null)
                _scoreGraphLbl = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 12, richText = true, fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleLeft,
                    clipping = TextClipping.Overflow, wordWrap = false,
                };

            // Marker probe BEFORE layout: when markers render, the marker
            // legend gets its own third header line (never appended blindly —
            // a translated v2 legend plus the marker glyphs cannot be assumed
            // to fit 360px, #237).
            int n = a.Length;
            // Bug 181 item 2: scale samples across the row's REAL duration
            // when the registration site knew it; legacy 3s estimate otherwise.
            float dur = durationSeconds > 0 ? durationSeconds : (n - 1) * 3f;
            if (dur < 1f) dur = 1f;
            float step = n > 1 ? dur / (n - 1) : dur;
            float lastMarkT = DrawPointMarkers(default(Rect), 0f, pointTimes, pointTimeline, false);
            float maxT = Mathf.Max(dur, Mathf.Max(1f, lastMarkT));
            bool hasMarkers = lastMarkT > 0f;

            float headerH = hasMarkers ? 60f : 42f;   // 2 or 3 18px header lines
            // The hover wrapper sizes the box so the plot lands at 178px; a
            // fixed-rect caller's plot flexes with box.height instead.
            float w = box.width, h = box.height, pad = 44f, padR = (isBlock && !blockV2) ? 34f : 12f;
            float gx = box.x, gy = box.y;
            GUI.DrawTexture(new Rect(gx - 4, gy - 4, w + 8, h + 8), Texture2D.whiteTexture,
                ScaleMode.StretchToFill, true, 0, new Color(0f, 0f, 0f, 0.93f), 0, 0);

            // Line 1 — identity. F13: FFA rows register per-participant series
            // with a subject label; tabs 0/8 take the whole-sentence you/
            // opponent keys (a bare "you" key is uninflectable, #295).
            bool hasSubject = !string.IsNullOrEmpty(subjectLabel);
            string title;
            if (isBlock && !blockV2)
                title = hasSubject ? I18n.TrF("{0} Blocks", subjectLabel)
                    : subjectIsOpp ? I18n.Tr("Opponent Blocks") : I18n.Tr("Your Blocks");
            else if (isBlock)
                title = hasSubject ? I18n.TrF("{0} Block Rate", subjectLabel)
                    : subjectIsOpp ? I18n.Tr("Opponent Block Rate") : I18n.Tr("Your Block Rate");
            else
                title = hasSubject ? I18n.TrF("{0} Hit Rate", subjectLabel)
                    : subjectIsOpp ? I18n.Tr("Opponent Hit Rate") : I18n.Tr("Your Hit Rate");
            GUI.Label(new Rect(gx + 8, gy + 2, w - 16, 18), $"<color=#DDDDDD>{title}</color>", _scoreGraphLbl);

            // Line 2 — series legend, coloured AS the lines.
            string legend;
            if (isBlock && !blockV2)
                legend = I18n.TrF("<color={0}>damage taken</color> <color=#888>·</color> <color={1}>successful blocks</color>", hexA, hexB);
            else if (isBlock)
                legend = I18n.TrF("<color={0}>blocks activated</color> <color=#888>·</color> <color={1}>blocks successful</color>", hexA, hexB);
            else
                legend = I18n.TrF("<color={0}>shots fired</color> <color=#888>·</color> <color={1}>shots hit</color>", hexA, hexB);
            GUI.Label(new Rect(gx + 8, gy + 20, w - 16, 18), legend, _scoreGraphLbl);

            // Line 3 — marker legend, only when markers actually render (bug
            // 181 item 4: no phantom "markers" text on markerless FFA rows).
            // Glyph-and-label positions come from CalcSize, never guessed (#237).
            if (hasMarkers)
            {
                float ly = gy + 38f, lx = gx + 8f;
                var wonContent = new GUIContent("<color=#4CD94C>" + I18n.Tr("point won") + "</color>");
                var lostContent = new GUIContent("<color=#E05555>" + I18n.Tr("point lost") + "</color>");
                Vector2 wonSz = _scoreGraphLbl.CalcSize(wonContent);
                Vector2 lostSz = _scoreGraphLbl.CalcSize(lostContent);
                GuiLine(new Vector2(lx, ly + 9f), new Vector2(lx + 12f, ly + 9f), new Color(0.30f, 0.85f, 0.30f, 0.9f), 2f);
                GUI.Label(new Rect(lx + 16f, ly, wonSz.x, 18f), wonContent, _scoreGraphLbl);
                lx += 16f + wonSz.x + 14f;
                GuiLine(new Vector2(lx, ly + 9f), new Vector2(lx + 12f, ly + 9f), new Color(0.90f, 0.30f, 0.30f, 0.9f), 2f);
                GUI.Label(new Rect(lx + 16f, ly, lostSz.x, 18f), lostContent, _scoreGraphLbl);
            }

            int maxA = 1, maxB = 1;
            foreach (var v in a) if (v > maxA) maxA = v;
            foreach (var v in b) if (v > maxB) maxB = v;
            maxA = Mathf.CeilToInt(maxA * 1.08f);
            // Hit chart and the v2 block chart share one scale (numerator <=
            // denominator structurally; bug #182); only the LEGACY block chart
            // (damage vs blocks, ~100x apart) scales each line to its own max.
            int maxBAxis = (isBlock && !blockV2) ? Mathf.CeilToInt(maxB * 1.08f) : maxA;
            if (maxBAxis < 1) maxBAxis = 1;

            Rect plot = new Rect(gx + pad, gy + headerH, w - pad - padR, h - headerH - 42f);

            // Left-axis gridlines from the A series (fired / activated / damage).
            int[] steps = { 1, 2, 5, 10, 20, 25, 50, 100, 150, 200, 300, 500, 1000, 2000 };
            int gstep = steps[steps.Length - 1];
            foreach (int s in steps) { if (maxA / s <= 6) { gstep = s; break; } }
            for (int gl = gstep; gl <= maxA; gl += gstep)
            {
                float y = plot.yMax - plot.height * gl / maxA;
                GuiLine(new Vector2(plot.xMin, y), new Vector2(plot.xMax, y), new Color(1f, 1f, 1f, 0.08f), 1f);
                GUI.Label(new Rect(gx + 2, y - 11f, pad - 6f, 22f), $"<color=#777>{gl}</color>", _scoreGraphLbl);
            }
            if (isBlock && !blockV2)
            {
                // Right-axis reference for the B line — label the AXIS ceiling
                // (maxBAxis, what the line is actually scaled to), not the raw
                // series max (review [9]). Legacy-only since bug #182: the v2
                // chart shares the left axis and has no right-axis reference.
                GUI.Label(new Rect(plot.xMax + 4f, plot.yMin - 11f, padR - 4f, 22f),
                    $"<color={hexB}>{maxBAxis}</color>", _scoreGraphLbl);
                GUI.Label(new Rect(plot.xMax + 4f, plot.yMax - 11f, padR - 4f, 22f),
                    $"<color={hexB}>0</color>", _scoreGraphLbl);
            }

            // Bug 181 item 2: 4 mm:ss tick marks across the real time axis.
            // Tick label rects are sized by CalcSize (#237) and clamped inside
            // the popup so the end labels never bleed off the panel.
            for (int ti = 0; ti <= 3; ti++)
            {
                float tv = maxT * ti / 3f;
                float x = plot.xMin + plot.width * (tv / maxT);
                GuiLine(new Vector2(x, plot.yMax), new Vector2(x, plot.yMax + 4f), new Color(1f, 1f, 1f, 0.35f), 1f);
                var tickContent = new GUIContent($"<color=#777>{(int)(tv / 60f)}:{(int)tv % 60:00}</color>");
                Vector2 tickSz = _scoreGraphLbl.CalcSize(tickContent);
                float lx = Mathf.Clamp(x - tickSz.x / 2f, gx + 2f, gx + w - tickSz.x - 2f);
                GUI.Label(new Rect(lx, plot.yMax + 4f, tickSz.x, 16f), tickContent, _scoreGraphLbl);
            }

            DrawPointMarkers(plot, maxT, pointTimes, pointTimeline, true);

            System.Action<int[], int, Color> drawSeries = (vals, maxV, col) =>
            {
                for (int i = 1; i < vals.Length; i++)
                {
                    float x0 = plot.xMin + plot.width * ((i - 1) * step / maxT);
                    float x1 = plot.xMin + plot.width * (i * step / maxT);
                    float y0 = plot.yMax - plot.height * Mathf.Min(vals[i - 1], maxV) / (float)maxV;
                    float y1 = plot.yMax - plot.height * Mathf.Min(vals[i], maxV) / (float)maxV;
                    GuiLine(new Vector2(x0, y0), new Vector2(x1, y1), col, 2f);
                }
            };
            drawSeries(a, maxA, colA);
            drawSeries(b, maxBAxis, colB);

            // Footer: final tallies only — the marker explanation moved into
            // the header legend (bug 181 item 4), so "markers = points scored"
            // is gone from every branch. {2:F0} formats under InvariantCulture
            // (TrF).
            string footer;
            if (isBlock && !blockV2)
                footer = I18n.TrF("<color=#777>{0} dmg taken · {1} successful blocks</color>", a[n - 1], b[n - 1]);
            else if (isBlock)
            {
                float bpct = a[n - 1] > 0 ? 100f * b[n - 1] / a[n - 1] : 0f;
                footer = I18n.TrF("<color=#777>{0} activated · {1} successful · {2:F0}%</color>", a[n - 1], b[n - 1], bpct);
            }
            else
            {
                float pct = a[n - 1] > 0 ? 100f * b[n - 1] / a[n - 1] : 0f;
                footer = I18n.TrF("<color=#777>{0} fired · {1} hit · {2:F0}%</color>", a[n - 1], b[n - 1], pct);
            }
            GUI.Label(new Rect(gx + 8, gy + h - 22f, w - 16, 22f), footer, _scoreGraphLbl);
        }

        // July 22 item 7: 2v2 per-player combo popup — 2x2 mini panels
        // (FPS / Ping / shots fired-vs-hit / dmg-vs-blocks) for one player.
        private static void DrawPlayerComboGraph(FpsGraphRegion reg, Vector2 mp)
        {
            var fps = ParseFpsSeries(reg.mySeries);
            var ping = ParseFpsSeries(reg.oppSeries);
            int[] hA = null, hB = null, bA = null, bB = null;
            ParsePairSeries(reg.pairHit, out hA, out hB);
            // Bug 181 item 3: a "v2|"-prefixed block timeline carries
            // activated:successful pairs — strip the marker before pair-
            // parsing (the prefix would silently eat the first pair) and
            // re-label the mini panel below.
            string comboBlock = reg.pairBlock ?? "";
            bool comboBlockV2 = comboBlock.StartsWith("v2|", StringComparison.Ordinal);
            if (comboBlockV2) comboBlock = comboBlock.Substring(3);
            ParsePairSeries(comboBlock, out bA, out bB);
            if (fps == null && ping == null && hA == null && bA == null) return;

            bool right = reg.subjectIsOpp;
            Color bright = right ? new Color(1.00f, 0.69f, 0.53f, 0.95f) : new Color(0.55f, 0.80f, 1.00f, 0.95f);
            Color dim = right ? new Color(0.72f, 0.50f, 0.40f, 0.85f) : new Color(0.42f, 0.58f, 0.72f, 0.85f);
            string nameHex = right ? "#FFB086" : "#8CCFFF";

            if (_scoreGraphLbl == null)
                _scoreGraphLbl = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 12, richText = true, fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleLeft,
                    clipping = TextClipping.Overflow, wordWrap = false,
                };

            float w = 430f, h = 306f;
            float gx = Mathf.Min(mp.x + 18f, Screen.width - w - 8f);
            float gy = Mathf.Clamp(Screen.height - mp.y - h / 2f, 8f, Screen.height - h - 8f);
            GUI.DrawTexture(new Rect(gx - 4, gy - 4, w + 8, h + 8), Texture2D.whiteTexture,
                ScaleMode.StretchToFill, true, 0, new Color(0f, 0f, 0f, 0.93f), 0, 0);
            GUI.Label(new Rect(gx + 8, gy + 2, w - 16, 22),
                I18n.TrF("<color={1}>{0}</color> <color=#888>— match telemetry</color>",
                         reg.subjectLabel, nameHex), _scoreGraphLbl);

            // Panel grid: 2 x 2, each panel has its own auto Y scale.
            float pw = (w - 30f) / 2f, ph = (h - 40f) / 2f;
            System.Action<Rect, string, int[], int[], Color, Color, string> panel =
                (r, title, s1, s2, c1, c2, foot) =>
            {
                GUI.Label(new Rect(r.x, r.y - 4f, r.width, 18f), title, _scoreGraphLbl);
                Rect plot = new Rect(r.x + 26f, r.y + 16f, r.width - 30f, r.height - 40f);
                int maxV = 1;
                if (s1 != null) foreach (var v in s1) if (v > maxV) maxV = v;
                if (s2 != null) foreach (var v in s2) if (v > maxV) maxV = v;
                maxV = Mathf.CeilToInt(maxV * 1.08f);
                GuiLine(new Vector2(plot.xMin, plot.yMax), new Vector2(plot.xMax, plot.yMax), new Color(1f, 1f, 1f, 0.15f), 1f);
                GuiLine(new Vector2(plot.xMin, plot.yMin), new Vector2(plot.xMax, plot.yMin), new Color(1f, 1f, 1f, 0.06f), 1f);
                GUI.Label(new Rect(r.x - 2f, plot.yMin - 10f, 30f, 20f), $"<color=#777>{maxV}</color>", _scoreGraphLbl);
                int nMax = Mathf.Max(s1 != null ? s1.Length : 0, s2 != null ? s2.Length : 0);
                if (nMax < 2) return;
                System.Action<int[], Color> line = (vals, col) =>
                {
                    if (vals == null || vals.Length < 2) return;
                    for (int i = 1; i < vals.Length; i++)
                    {
                        float x0 = plot.xMin + plot.width * (i - 1) / (nMax - 1);
                        float x1 = plot.xMin + plot.width * i / (nMax - 1);
                        float y0 = plot.yMax - plot.height * Mathf.Min(vals[i - 1], maxV) / (float)maxV;
                        float y1 = plot.yMax - plot.height * Mathf.Min(vals[i], maxV) / (float)maxV;
                        GuiLine(new Vector2(x0, y0), new Vector2(x1, y1), col, 2f);
                    }
                };
                line(s1, c1);
                line(s2, c2);
                if (!string.IsNullOrEmpty(foot))
                    GUI.Label(new Rect(r.x + 4f, r.yMax - 18f, r.width - 8f, 18f), foot, _scoreGraphLbl);
            };

            string hitFoot = hA != null && hA.Length > 1
                ? I18n.TrF("<color=#777>{0} fired / {1} hit ({2:F0}%)</color>",
                           hA[hA.Length - 1], hB[hB.Length - 1],
                           hA[hA.Length - 1] > 0 ? 100f * hB[hB.Length - 1] / hA[hA.Length - 1] : 0f) : "";
            string blkFoot = bA != null && bA.Length > 1
                ? (comboBlockV2
                    ? I18n.TrF("<color=#777>{0} activated / {1} successful</color>",
                               bA[bA.Length - 1], bB[bB.Length - 1])
                    : I18n.TrF("<color=#777>{0} dmg / {1} blocks</color>",
                               bA[bA.Length - 1], bB[bB.Length - 1])) : "";
            // LEGACY series only: blocks are ~100x smaller than damage — rescale
            // the blocks line to the damage axis so the mini panel shows both
            // trends (real numbers live in the footer). v2 activated/successful
            // pairs share one honest scale instead (bug #182 — stretching the
            // success line to the activations ceiling misreads as ~100%).
            int[] bBScaled = bB;
            if (!comboBlockV2 && bA != null && bB != null)
            {
                int maxDmg = 1, maxBlk = 1;
                foreach (var v in bA) if (v > maxDmg) maxDmg = v;
                foreach (var v in bB) if (v > maxBlk) maxBlk = v;
                bBScaled = new int[bB.Length];
                for (int i = 0; i < bB.Length; i++) bBScaled[i] = (int)((long)bB[i] * maxDmg / maxBlk);
            }
            panel(new Rect(gx + 10f, gy + 40f, pw, ph), I18n.Tr("<color=#CCC>FPS</color>"), fps, null, bright, bright, "");
            panel(new Rect(gx + 20f + pw, gy + 40f, pw, ph), I18n.Tr("<color=#CCC>Ping (ms)</color>"), ping, null, bright, bright, "");
            panel(new Rect(gx + 10f, gy + 44f + ph, pw, ph), I18n.Tr("<color=#CCC>Shots fired vs hits</color>"), hA, hB, dim, bright, hitFoot);
            panel(new Rect(gx + 20f + pw, gy + 44f + ph, pw, ph),
                comboBlockV2 ? I18n.Tr("<color=#CCC>Blocks vs successes</color>")
                             : I18n.Tr("<color=#CCC>Dmg taken vs blocks</color>"),
                bA, bBScaled, dim, bright, blkFoot);
        }
        public static void RegisterCardHoverRegion(Rect screenRect, string fullCardLine, bool isOpponent)
            => RegisterCardHoverRegion(screenRect, fullCardLine, isOpponent, null, null, null, null, -1f, null);
        public static void RegisterCardHoverRegion(Rect screenRect, string fullCardLine, bool isOpponent,
                                                   string titleOverride, string bodyOverride)
            => RegisterCardHoverRegion(screenRect, fullCardLine, isOpponent, titleOverride, bodyOverride, null, null, -1f, null);
        public static void RegisterCardHoverRegion(Rect screenRect, string fullCardLine, bool isOpponent,
                                                   string titleOverride, string bodyOverride,
                                                   RectTransform sourceRT, Camera sourceCam, float widthFrac,
                                                   RectTransform clipRT, object sourceTxt = null)
        {
            // Need SOMETHING to show — either a legacy comma line or an explicit body.
            if (string.IsNullOrEmpty(fullCardLine) && string.IsNullOrEmpty(bodyOverride)) return;
            _cardHoverRegions.Add(new CardHoverRegion {
                screenRect = screenRect, fullCardLine = fullCardLine, isOpponent = isOpponent,
                titleOverride = titleOverride, bodyOverride = bodyOverride,
                sourceRT = sourceRT, sourceCam = sourceCam, widthFrac = widthFrac, clipRT = clipRT,
                sourceTxt = sourceTxt,
            });
        }

        private static GUIStyle _cardTipTitleStyle, _cardTipBodyStyle;
        // Comma-split tooltip body memo: rebuilt only when the hovered row's
        // raw card line (or the translation state) changes, not per Repaint —
        // the CardTextLocalizer.DisplayName lookups ride this cache so card
        // localization adds zero steady-state per-frame work (#162).
        //
        // Aug-3 review F10 sweep: this is the file's other memo holding
        // translated text behind a locale-only key. Unlike the chat header it
        // is NOT reachable today — the body resolves through ROUNDS' own
        // localization table (CardTextLocalizer), and the only I18n input is
        // PrettyCase's IsEnglish check, which the locale key already covers. So
        // the generation is carried defensively: it costs one int compare, and
        // it means the memo cannot silently rot the day a card display name
        // starts routing through the catalogue.
        private static string _cardTipCacheKey, _cardTipCacheBody, _cardTipCacheLocale;
        private static int _cardTipCacheLines;
        private static int _cardTipCacheGen = -1;
        private static void DrawCardHoverTooltip()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            if (!NativeUI.IsOpen) return;
            // My Stats (tab 0), the Tournaments tab (tab 7 — bracket name
            // hovers, Aug 17), the 2v2 tab (tab 8) and the COMPARE tab
            // (tab 9 — Records rows; round-2 f6: the first pass allowed tab 1
            // on the false belief Compare lived inside the Leaderboard panel,
            // which made every Records tooltip unreachable) register card
            // hover regions. On any OTHER tab the regions from the last
            // render would falsely fire when the cursor crosses those screen
            // positions over the Shop / Admin / Settings panels. SwitchTab
            // also clears the regions on tab change; this is the cheap
            // belt-and-suspenders.
            if (NativeUI.CurrentTab != 0 && NativeUI.CurrentTab != 7
                && NativeUI.CurrentTab != 8 && NativeUI.CurrentTab != 9) return;
            // Review F11 (Aug 17): while any modal owns input, a region under
            // the popup must not draw its tooltip through it. ModalBlockInput
            // is the single per-frame assignment of exactly that condition.
            if (ClickHandler.ModalBlockInput) return;
            if (_cardHoverRegions.Count == 0) return;

            Vector2 mp = Input.mousePosition;  // bottom-left origin
            CardHoverRegion? hit = null;
            // Last-registered first so newer rows on top of stacked layouts win.
            for (int i = _cardHoverRegions.Count - 1; i >= 0; i--)
            {
                var reg = _cardHoverRegions[i];
                // Bug #61: live rect so scrolling can't desync region from row.
                // Bug #72: live width fraction too (frozen frac was ~0 on first render).
                float liveFrac = LiveWidthFrac(reg.sourceTxt, reg.sourceRT, reg.widthFrac);
                Rect rr = LiveRegionRect(reg.sourceRT, reg.sourceCam, liveFrac, reg.clipRT, reg.screenRect);
                if (rr.Contains(mp))
                {
                    hit = reg;
                    break;
                }
            }
            if (hit == null) return;

            if (_cardTipTitleStyle == null)
            {
                // 14pt bold floor everywhere (Sid, Aug 18: nothing smaller
                // than the My Stats FPS/Ping text, everything bold).
                _cardTipTitleStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 14, richText = true, fontStyle = FontStyle.Bold,
                    alignment = TextAnchor.MiddleLeft,
                };
                _cardTipBodyStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 14, richText = true, wordWrap = true,
                    fontStyle = FontStyle.Bold,
                    alignment = TextAnchor.UpperLeft,
                };
            }

            // Body: either a pre-formatted override (2v2 — grouped by player,
            // one card per line) or the legacy comma-split bullet list (My Stats).
            string body;
            int lineCount;
            if (hit.Value.bodyOverride != null)
            {
                body = hit.Value.bodyOverride;
                lineCount = 1;
                for (int ci = 0; ci < body.Length; ci++) if (body[ci] == '\n') lineCount++;
            }
            else
            {
                string raw = hit.Value.fullCardLine;
                int tipGen = I18n.CatalogueGeneration;
                if (!string.Equals(raw, _cardTipCacheKey, StringComparison.Ordinal)
                    || _cardTipCacheLocale != I18n.Locale
                    || _cardTipCacheGen != tipGen)
                {
                    string[] cards;
                    try { cards = raw.Split(','); }
                    catch { cards = new[] { raw }; }
                    int lines = 0;
                    var sb = new System.Text.StringBuilder();
                    foreach (var c in cards)
                    {
                        string name = c.Trim();
                        if (string.IsNullOrEmpty(name)) continue;
                        lines++;
                        // The server comma-list carries the frozen English
                        // card names (identity — never changed on any data
                        // path); display resolves through the game's own
                        // card localization, falling back to the English
                        // name when the game has none.
                        string disp = null;
                        try { disp = CardTextLocalizer.PrettyName(name, name); } catch { }
                        sb.Append("• ").Append(disp ?? name).Append('\n');
                    }
                    _cardTipCacheKey = raw;
                    _cardTipCacheLocale = I18n.Locale;
                    _cardTipCacheGen = tipGen;
                    _cardTipCacheBody = sb.ToString().TrimEnd();
                    _cardTipCacheLines = lines;
                }
                body = _cardTipCacheBody;
                lineCount = _cardTipCacheLines;
            }

            // Title: default "Your/Opponent's picks", or an override ("" = no header).
            string title = hit.Value.titleOverride != null
                         ? hit.Value.titleOverride
                         : (hit.Value.isOpponent ? I18n.Tr("Opponent's picks") : I18n.Tr("Your picks"));
            bool showTitle = !string.IsNullOrEmpty(title);

            float headH = showTitle ? 22f : 6f;   // title band height (or just top pad)
            // Fit the box to the SCREEN, not just to the cursor. Position was
            // clamped here from the start; HEIGHT never was, so the box simply
            // grew with its line count. Once the end-of-game build block was
            // added under the cards, the 2v2 body (two players, each cards +
            // build) models at ~42 lines / ~686px — taller than the whole client
            // area of an 800x600 window, so it pinned to y=4 and painted its
            // last ~90px off the bottom edge, silently, with no scrolling and no
            // marker (Aug 12 UI review). EnsureTipLayout flows the body into
            // columns and MEASURES the result, so h below can never exceed
            // Screen.height - 8.
            EnsureTipLayout(body, lineCount, showTitle, headH);
            var tipCols = _tipLayCols;
            float w = tipCols.Length * TIP_COL_W + (tipCols.Length - 1) * TIP_COL_GAP;
            float h = headH + _tipLayBodyH + 8f;
            float x = Input.mousePosition.x + 14f;
            float y = (Screen.height - Input.mousePosition.y) + 14f;  // IMGUI y is top-down
            // Clamp inside screen. The x floor matters now that the box can be
            // wider than one column: EnsureTipLayout caps the column count at
            // what the screen is wide enough for, so this only ever backstops a
            // narrower-than-modelled window.
            if (x + w > Screen.width) x = Screen.width - w - 4f;
            if (x < 4f) x = 4f;
            if (y + h > Screen.height) y = Screen.height - h - 4f;
            if (y < 4f) y = 4f;

            // Backdrop + accent border that matches existing modals
            GUI.DrawTexture(new Rect(x, y, w, h), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0,
                            new Color(0.06f, 0.07f, 0.10f, 0.97f), 0, 0);
            var accent = hit.Value.isOpponent
                       ? new Color(0.95f, 0.55f, 0.45f, 0.9f)
                       : new Color(0.40f, 0.70f, 1.00f, 0.9f);
            GUI.DrawTexture(new Rect(x, y, w, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, accent, 0, 0);
            GUI.DrawTexture(new Rect(x, y + h - 1, w, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, accent, 0, 0);
            GUI.DrawTexture(new Rect(x, y, 1, h), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, accent, 0, 0);
            GUI.DrawTexture(new Rect(x + w - 1, y, 1, h), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, accent, 0, 0);

            if (showTitle)
                GUI.Label(new Rect(x + 8, y + 6, w - 16, 18),
                          $"<color=#{(hit.Value.isOpponent ? "FF9988" : "8BB6FF")}>{title}</color>",
                          _cardTipTitleStyle);
            for (int c = 0; c < tipCols.Length; c++)
            {
                float cx = x + c * (TIP_COL_W + TIP_COL_GAP);
                if (c > 0)
                    GUI.DrawTexture(new Rect(cx - TIP_COL_GAP / 2f, y + headH, 1, h - headH - 6f),
                                    Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0,
                                    new Color(1f, 1f, 1f, 0.12f), 0, 0);
                GUI.Label(new Rect(cx + 8, y + headH, TIP_COL_W - 16, h - headH - 4f),
                          $"<color=#DDDDDD>{tipCols[c]}</color>",
                          _cardTipBodyStyle);
            }
        }

        // ── Tooltip column layout ────────────────────────────────────────────
        // One 260px column, 16px a line, is the shape this tooltip has always
        // had; what is new is that the content can outgrow the screen (see the
        // call site). The rule, in order:
        //
        //   1. A column holds floor((Screen.height - 8 - headH - 8) / 16) lines
        //      — 36 in an 800x600 window with no title band, 65 at 1080p.
        //   2. Flow into as many columns as the body needs, capped at what the
        //      screen is wide enough for: 2 at 800px, 4 at 1280px. So the
        //      smallest window we model holds 72 lines against a ~42-line worst
        //      case, which is why the elision below is a backstop and not a
        //      normal path.
        //   3. Only if it still does not fit: drop lines from the END, skipping
        //      card bullets and player-name headers on the first pass, and add a
        //      "+N more" marker so a cut is never silent. Both body builders
        //      (NativeUI.CardsPlusBuildBody and BuildTeamCardsTooltipBody) emit
        //      a player's build AFTER that player's cards, so the build block is
        //      what this eats; a card line can only be reached in a window too
        //      small to hold the card list on its own.
        //
        // The whole layout is memoised on (body, title, screen size) because
        // OnGUI runs several times a frame (#162) — so the per-event cost is one
        // string compare, and the CalcHeight measurement (#237: model line
        // counts lie the moment a long localised card name wraps) is paid once.
        private const float TIP_COL_W = 260f;
        private const float TIP_COL_GAP = 8f;
        private const float TIP_LINE_H = 19f;   // 14pt bold line box (was 16 for 12pt)
        private static string[] _tipLayCols = new string[0];
        private static float _tipLayBodyH;
        private static string _tipLayBody;
        private static bool _tipLayTitle;
        private static int _tipLayScrW, _tipLayScrH;

        private static void EnsureTipLayout(string body, int lineCount, bool showTitle, float headH)
        {
            int sw = Screen.width, sh = Screen.height;
            if (_tipLayCols.Length > 0 && _tipLayScrW == sw && _tipLayScrH == sh
                && _tipLayTitle == showTitle
                && string.Equals(_tipLayBody, body, StringComparison.Ordinal))
                return;
            _tipLayBody = body; _tipLayTitle = showTitle; _tipLayScrW = sw; _tipLayScrH = sh;

            // 4px margin top and bottom, plus the box's own 8px bottom pad.
            float availBodyH = Math.Max(TIP_LINE_H, sh - 8f - headH - 8f);
            int maxCols = Math.Max(1, (int)((sw - 8f + TIP_COL_GAP) / (TIP_COL_W + TIP_COL_GAP)));
            int perCol = Math.Max(1, (int)(availBodyH / TIP_LINE_H));

            for (int attempt = 0; ; attempt++)
            {
                FlowTipColumns(body, lineCount, perCol, maxCols);
                float measured = 0f;
                for (int c = 0; c < _tipLayCols.Length; c++)
                {
                    string col = _tipLayCols[c];
                    // Fall back to the row model if the style is somehow not
                    // built yet — never to a value from a previous layout.
                    float ch = TIP_LINE_H;
                    for (int k = 0; k < col.Length; k++) if (col[k] == '\n') ch += TIP_LINE_H;
                    try { ch = _cardTipBodyStyle.CalcHeight(new GUIContent(col), TIP_COL_W - 16f); }
                    catch { }
                    if (ch > measured) measured = ch;
                }
                // Wrapped lines make the rendered column taller than the row
                // model; shrink the per-column budget by the overflow and re-flow
                // (which spends the difference on another column, or on the
                // elision if there is no room for one). Bounded: three passes,
                // then take the clamp and accept the model.
                if (measured <= availBodyH || attempt >= 2 || perCol <= 1)
                {
                    _tipLayBodyH = Math.Min(measured, availBodyH);
                    return;
                }
                int over = (int)Math.Ceiling((measured - availBodyH) / TIP_LINE_H);
                perCol = Math.Max(1, perCol - Math.Max(1, over));
            }
        }

        private static void FlowTipColumns(string body, int lineCount, int perCol, int maxCols)
        {
            if (lineCount <= perCol)
            {
                // Common case (a 1v1 cards+build body is ~15 lines): no split, no
                // per-line allocation, byte-identical to the pre-column render.
                _tipLayCols = new[] { body };
                return;
            }
            var lines = new List<string>(body.Split('\n'));
            int nCols = Math.Min(maxCols, Math.Max(1, (lines.Count + perCol - 1) / perCol));
            int capacity = nCols * perCol;
            if (lines.Count > capacity)
            {
                int dropped = lines.Count - capacity + 1;   // +1 reserves the marker row
                int drop = dropped;
                for (int i = lines.Count - 1; i >= 0 && drop > 0; i--)
                {
                    if (IsTipCardLine(lines[i])) continue;
                    lines.RemoveAt(i); drop--;
                }
                while (drop > 0 && lines.Count > 0) { lines.RemoveAt(lines.Count - 1); drop--; }
                lines.Add("<color=#888888>" + I18n.TrF("+{0} more lines", dropped) + "</color>");
            }
            int rows = Math.Min(perCol, Math.Max(1, (lines.Count + nCols - 1) / nCols));
            var cols = new string[nCols];
            var sb = new System.Text.StringBuilder(body.Length / nCols + 32);
            int idx = 0;
            for (int c = 0; c < nCols; c++)
            {
                sb.Length = 0;
                for (int r = 0; r < rows && idx < lines.Count; r++, idx++)
                {
                    if (r > 0) sb.Append('\n');
                    sb.Append(lines[idx]);
                }
                cols[c] = sb.ToString();
            }
            _tipLayCols = cols;
        }

        /// <summary>A line the overflow rule keeps if it possibly can: a card
        /// bullet, or the bold player-name header that owns the bullets under
        /// it. COUPLED to the two body builders in NativeUI — CardsBulletBody
        /// emits "• name", BuildTeamCardsTooltipBody emits "&lt;b&gt;Name&lt;/b&gt;" and
        /// "  • name", and every line of a build block opens with a colour tag
        /// instead. Change that format and this predicate has to change with
        /// it, or the elision stops protecting the cards.</summary>
        private static bool IsTipCardLine(string line)
        {
            if (string.IsNullOrEmpty(line)) return false;
            int i = 0;
            while (i < line.Length && line[i] == ' ') i++;
            if (i >= line.Length) return false;
            if (line[i] == '•') return true;                              // • bullet
            return string.CompareOrdinal(line, i, "<b>", 0, 3) == 0;           // player name
        }

        // ── Stuck match-found overlay (v1.26.8) ─────────────────────────
        // Renders when GameStateWatcher's watchdog says we've been sitting in
        // a non-mod-issued Photon room for ≥20s without a match starting —
        // matches the symptom of the vanilla "press space to ready" freeze.
        // Player gets a single-click escape hatch (`PhotonNetwork.LeaveRoom`)
        // so they never need alt+F4. Also a "Dismiss (1 min)" so legitimate
        // custom-lobby waits aren't nagged.
        private static GUIStyle stuckTitleStyle;
        private static GUIStyle stuckTextStyle;
        private static GUIStyle stuckButtonStyle;
        private static void DrawMatchFoundStuckOverlay()
        {
            if (!GameStateWatcher.ShouldShowMatchFoundStuckOverlay) return;
            if (NativeUI.IsOpen) return;  // F5 menu already covers the screen

            if (stuckTitleStyle == null)
            {
                stuckTitleStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 17, richText = true, fontStyle = FontStyle.Bold,
                    alignment = TextAnchor.MiddleLeft,
                };
                stuckTextStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 13, richText = true, wordWrap = true,
                    alignment = TextAnchor.UpperLeft,
                };
                stuckButtonStyle = new GUIStyle(GUI.skin.button) { fontSize = 14 };
            }

            float w = 560f, h = 132f;
            float x = (Screen.width - w) / 2f;
            float y = 60f;

            GUI.DrawTexture(new Rect(x, y, w, h), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0,
                            new Color(0.10f, 0.06f, 0.06f, 0.94f), 0, 0);
            // Thin amber border so it reads as a warning.
            var amber = new Color(0.95f, 0.65f, 0.20f, 0.9f);
            GUI.DrawTexture(new Rect(x, y, w, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, amber, 0, 0);
            GUI.DrawTexture(new Rect(x, y + h - 1, w, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, amber, 0, 0);
            GUI.DrawTexture(new Rect(x, y, 1, h), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, amber, 0, 0);
            GUI.DrawTexture(new Rect(x + w - 1, y, 1, h), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, amber, 0, 0);

            // Sept 6 (bug 329): the half-spawned variant — our player is in, another
            // fighter's never appeared. Same frame, different title, different exits:
            // Requeue only in the vanilla quick-match context, Return to menu always.
            if (GameStateWatcher.HalfSpawnedRoom)
            {
                GUI.Label(new Rect(x + 14, y + 8, w - 28, 22),
                          I18n.Tr("<color=#FFD080>The other player has not joined the game yet</color>"),
                          stuckTitleStyle);
                GUI.Label(new Rect(x + 14, y + 32, w - 28, 50),
                          I18n.TrF("<color=#CCCCCC>Players in: <b>{0}</b>. Your player is in, but the other player has not pressed Jump to join — their game may be unfocused or stuck on its ready prompt. Leaving here costs nothing: no match has started.</color>", GameStateWatcher.HalfSpawnedCounts),
                          stuckTextStyle);
                float bx = x + 14;
                if (GameStateWatcher.InVanillaQuickmatch())
                {
                    if (GUI.Button(new Rect(bx, y + h - 38, 150, 28), I18n.Tr("Requeue"), stuckButtonStyle))
                    {
                        GameStateWatcher.RequestQuickplayRecovery(true);
                        GameStateWatcher.DismissMatchFoundStuckOverlay();
                    }
                    bx += 160f;
                }
                if (GUI.Button(new Rect(bx, y + h - 38, 170, 28), I18n.Tr("Return to menu"), stuckButtonStyle))
                {
                    GameStateWatcher.RequestQuickplayRecovery(false);
                    GameStateWatcher.DismissMatchFoundStuckOverlay();
                }
                if (GUI.Button(new Rect(x + w - 174, y + h - 38, 160, 28), I18n.Tr("Dismiss (1 min)"), stuckButtonStyle))
                {
                    GameStateWatcher.DismissMatchFoundStuckOverlay();
                }
                return;
            }

            int secs = GameStateWatcher.SecondsInUnstartedRoom;
            GUI.Label(new Rect(x + 14, y + 8, w - 28, 22),
                      I18n.Tr("<color=#FFD080>Match-found screen might be stuck</color>"),
                      stuckTitleStyle);
            GUI.Label(new Rect(x + 14, y + 32, w - 28, 50),
                      I18n.TrF("<color=#CCCCCC>In this Photon room for <b>{0}s</b> with no match started. Vanilla matchmaking sometimes hangs here when one player has ROUNDS unfocused. Click into the ROUNDS window first and try {1} again, or use the escape hatch below.</color>", secs, NativeUI.KeybindRowFace(KeybindRules.Jump)),
                      stuckTextStyle);

            if (GUI.Button(new Rect(x + 14, y + h - 38, 220, 28), I18n.Tr("Force exit room"), stuckButtonStyle))
            {
                try { Photon.Pun.PhotonNetwork.LeaveRoom(); }
                catch (Exception ex) { Plugin.Log.LogWarning($"[STUCK] LeaveRoom failed: {ex.Message}"); }
                GameStateWatcher.DismissMatchFoundStuckOverlay();
            }
            if (GUI.Button(new Rect(x + w - 174, y + h - 38, 160, 28), I18n.Tr("Dismiss (1 min)"), stuckButtonStyle))
            {
                GameStateWatcher.DismissMatchFoundStuckOverlay();
            }
        }

        // ── Admin: bug-report viewer (v1.26.7) ─────────────────────────
        private static readonly string[] BUG_STATUSES = new[] { "open", "triaged", "resolved", "wontfix", "dupe" };
        private static bool bugAdminOpen = false;
        private static string bugAdminSelectedId = null;
        private static Vector2 bugAdminListScroll, bugAdminDetailScroll;
        private static readonly FlightFlag bugAdminFlight = FlightHost.AdminFlag();   // M3 (FIX2): host, bound and generation
        private static bool bugAdminLoading => bugAdminFlight.On;
        private static GUIStyle bugAdminRowStyle, bugAdminDetailStyle, bugAdminTabStyle, bugAdminTabActiveStyle;
        // richText = FALSE: an attached game log contains real rich-text tags
        // and tag-shaped stack frames, so it must be drawn verbatim (#115).
        private static GUIStyle bugAdminLogStyle;
        // Measured chunk layout, recomputed only when the selected report, its
        // log, or the pane width changes.
        private static List<string> bugAdminLogChunks;
        private static List<float> bugAdminLogHeights;
        private static float bugAdminLogTotalH, bugAdminMetaH, bugAdminLayoutW = -1f;
        private static string bugAdminLayoutKey = null;

        private static void EnsureBugLogLayout(string reportId, string meta, string log, float width)
        {
            string key = (reportId ?? "") + "|" + (meta == null ? 0 : meta.Length)
                         + "|" + (log == null ? 0 : log.Length);
            if (key == bugAdminLayoutKey && Mathf.Approximately(width, bugAdminLayoutW)) return;
            bugAdminLayoutKey = key;
            bugAdminLayoutW = width;
            bugAdminLogChunks = new List<string>();
            bugAdminLogHeights = new List<float>();
            bugAdminLogTotalH = 0f;
            try
            {
                bugAdminMetaH = bugAdminDetailStyle.CalcHeight(new GUIContent(meta ?? ""), width) + 8f;
                if (!string.IsNullOrEmpty(log))
                {
                    const int LOG_CHUNK = 12_000;
                    for (int start = 0; start < log.Length; start += LOG_CHUNK)
                    {
                        string piece = log.Substring(start, Math.Min(LOG_CHUNK, log.Length - start));
                        float h = bugAdminLogStyle.CalcHeight(new GUIContent(piece), width);
                        bugAdminLogChunks.Add(piece);
                        bugAdminLogHeights.Add(h);
                        bugAdminLogTotalH += h;
                    }
                }
            }
            catch (Exception ex)
            {
                Plugin.Log.LogWarning($"[BUG-ADMIN] log layout: {ex.Message}");
                bugAdminMetaH = 400f;
            }
        }
        private static string bugAdminCommentDraft = "";
        private static int bugAdminStatusIdx = 0;
        private static string bugAdminActionStatus = "";
        private static string bugAdminLookup = "";

        public static void OpenBugReportAdminViewer()
        {
            bugAdminOpen = true;
            bugAdminSelectedId = null;
            ApiClient.CachedBugReportDetail = null;
            int bugG = bugAdminFlight.Set();
            bugAdminCommentDraft = "";
            bugAdminActionStatus = "";
            string sid = MatchTracker.LocalSteamId;
            ApiClient.FetchBugReports(sid, ok => { bugAdminFlight.Release(bugG); });
        }

        private static void DrawBugReportAdminViewer()
        {
            if (!bugAdminOpen) return;
            if (!NativeUI.IsOpen) { bugAdminOpen = false; return; }

            var ev = Event.current;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            { bugAdminOpen = false; ev.Use(); return; }

            if (bugAdminRowStyle == null)
            {
                bugAdminRowStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, richText = true, wordWrap = false };
                bugAdminDetailStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, richText = true, wordWrap = true, alignment = TextAnchor.UpperLeft };
                bugAdminLogStyle = new GUIStyle(GUI.skin.label) { fontSize = 12, richText = false, wordWrap = true, alignment = TextAnchor.UpperLeft };
                bugAdminTabStyle = new GUIStyle(GUI.skin.button) { fontSize = 12 };
                bugAdminTabActiveStyle = new GUIStyle(GUI.skin.button)
                {
                    fontSize = 12, fontStyle = FontStyle.Bold,
                    normal = { background = Texture2D.whiteTexture, textColor = Color.black },
                    hover  = { background = Texture2D.whiteTexture, textColor = Color.black },
                };
            }

            float w = Mathf.Min(Screen.width - 40, 1280);
            float h = Mathf.Min(Screen.height - 60, 760);
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, 0.55f), 0, 0);
            GUI.DrawTexture(new Rect(x - 10, y - 10, w + 20, h + 20), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0.05f, 0.06f, 0.08f, PageBackdropRules.Opaque), 0, 0);

            // #115 companion: bugTitleStyle is created by EnsureBugStyles(),
            // whose only other caller is the SUBMIT modal — so opening this
            // viewer without having filed a report first left it null and the
            // fallback GUI.skin.label (richText defaults to FALSE) rendered the
            // title as the literal text "<b>Bug Reports</b>".
            try { EnsureBugStyles(); } catch { }
            GUI.Label(new Rect(x, y, w, 24), "<b>Bug Reports</b>", bugTitleStyle ?? GUI.skin.label);
            if (GUI.Button(new Rect(x + w - 100, y, 100, 26), "Close")) { bugAdminOpen = false; return; }
            if (GUI.Button(new Rect(x + w - 210, y, 100, 26), "Refresh"))
            {
                int bugG = bugAdminFlight.Set();
                string sid = MatchTracker.LocalSteamId;
                ApiClient.FetchBugReports(sid, ok => { bugAdminFlight.Release(bugG); });
                if (!string.IsNullOrEmpty(bugAdminSelectedId))
                    ApiClient.FetchBugReportDetail(sid, bugAdminSelectedId);
            }
            if (bugAdminLoading)
                GUI.Label(new Rect(x + 200, y, 200, 24), "<color=#888>loading...</color>", bugAdminRowStyle);

            // Layout: left list (40%) + right detail (60%).
            float listW = w * 0.40f;
            float bodyY = y + 36;
            float bodyH = h - 46;

            // ── Left pane: report list ───────────────────────────────
            GUI.DrawTexture(new Rect(x, bodyY, listW - 6, bodyH), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0.08f, 0.10f, 0.13f, 0.95f), 0, 0);

            // Lookup box at top of list — filters cached reports by bug #
            // (exact match) or by case-insensitive substring of description/name.
            float lookupY = bodyY + 4;
            GUI.Label(new Rect(x + 6, lookupY + 2, 48, 22), "<b>Find:</b>", bugAdminRowStyle);
            bugAdminLookup = GUI.TextField(new Rect(x + 56, lookupY, listW - 70, 22), bugAdminLookup ?? "");

            var allReports = ApiClient.CachedBugReports ?? new List<ApiClient.BugReportSummary>();
            var reports = allReports;
            string q = (bugAdminLookup ?? "").Trim();
            if (!string.IsNullOrEmpty(q))
            {
                reports = new List<ApiClient.BugReportSummary>();
                bool numQ = int.TryParse(q, out int qNum);
                string qLower = q.ToLowerInvariant();
                foreach (var r in allReports)
                {
                    if (numQ && r.bug_number == qNum) { reports.Add(r); continue; }
                    if ((r.description ?? "").ToLowerInvariant().Contains(qLower)) { reports.Add(r); continue; }
                    if ((r.display_name ?? "").ToLowerInvariant().Contains(qLower)) { reports.Add(r); continue; }
                    if ((r.steam_id ?? "").Contains(q)) { reports.Add(r); }
                }
            }
            // Bigger rows so the 3-line content (badge / who-when / description)
            // never clips — each line is 20px, header pad 6px, footer pad 8px,
            // bottom margin 4px = 84px total. Previously 72px which cut the
            // user-name line off because per-line height + padding exceeded it.
            const float rowH = 84f;
            const float rowGap = 4f;
            const float linePadTop = 6f;
            const float lineH = 20f;
            float listBodyY = lookupY + 28;
            float listBodyH = bodyH - 28 - 4;
            float viewportW = listW - 18;            // scroll viewport
            float contentW  = viewportW - 16;        // minus scrollbar
            float contentH  = Mathf.Max(listBodyH - 8, reports.Count * (rowH + rowGap) + 8);
            bugAdminListScroll = GUI.BeginScrollView(new Rect(x + 4, listBodyY, viewportW, listBodyH),
                                                     bugAdminListScroll,
                                                     new Rect(0, 0, contentW, contentH));
            for (int i = 0; i < reports.Count; i++)
            {
                var r = reports[i];
                var rect = new Rect(2, i * (rowH + rowGap) + 2, contentW - 6, rowH);
                bool selected = r.id == bugAdminSelectedId;
                Color bg = selected ? new Color(0.20f, 0.30f, 0.45f, 0.95f) : new Color(0.13f, 0.15f, 0.19f, 0.95f);
                GUI.DrawTexture(rect, Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, bg, 0, 0);
                string sevColor = r.severity == "crash" ? "#FF5555" : r.severity == "high" ? "#FF9966" : r.severity == "medium" ? "#FFCC66" : "#88AABB";
                string statusColor = r.status == "resolved" ? "#88FF88" : r.status == "wontfix" ? "#888888" : r.status == "dupe" ? "#888888" : r.status == "triaged" ? "#FFCC66" : "#FF6688";
                string idTag = r.bug_number > 0 ? $"<b><color=#FFFFFF>#{r.bug_number}</color></b>  " : "";
                string title = $"{idTag}<b><color={sevColor}>[{(r.severity ?? "?").ToUpper()}/{(r.category ?? "?").ToUpper()}]</color></b>  <color={statusColor}>{(r.status ?? "?").ToUpper()}</color>";
                string who = $"{r.display_name ?? r.steam_id ?? "?"} <color=#888>({r.mod_version ?? "?"})</color>";
                string when = ShortDate(r.created_at);
                string desc = (r.description ?? "").Replace("\n", " ");
                if (desc.Length > 70) desc = desc.Substring(0, 70) + "...";
                // 3 line slots, each 20px tall + 6px top pad. Total = 6+20+20+20 = 66, leaves 18px bottom breathing room.
                GUI.Label(new Rect(rect.x + 8, rect.y + linePadTop,                rect.width - 16, lineH), title, bugAdminRowStyle);
                GUI.Label(new Rect(rect.x + 8, rect.y + linePadTop + lineH,        rect.width - 16, lineH),
                          $"<color=#CCCCCC>{who}</color>  <color=#888>{when}</color>{(r.has_log ? "  <color=#88FF88>[log]</color>" : "")}", bugAdminRowStyle);
                GUI.Label(new Rect(rect.x + 8, rect.y + linePadTop + lineH * 2,    rect.width - 16, lineH),
                          $"<color=#EEEEEE>{desc}</color>", bugAdminRowStyle);
                if (GUI.Button(rect, GUIContent.none, GUIStyle.none))
                {
                    bugAdminSelectedId = r.id;
                    ApiClient.CachedBugReportDetail = null;
                    bugAdminCommentDraft = "";
                    bugAdminActionStatus = "";
                    string sid = MatchTracker.LocalSteamId;
                    ApiClient.FetchBugReportDetail(sid, r.id);
                }
            }
            if (reports.Count == 0)
            {
                string msg = string.IsNullOrEmpty(q)
                    ? "<color=#888>(no reports yet)</color>"
                    : $"<color=#888>(no reports match '{q}')</color>";
                GUI.Label(new Rect(8, 8, listW - 40, 30), msg, bugAdminRowStyle);
            }
            GUI.EndScrollView();

            // ── Right pane: detail + actions + activity ──────────────
            float detailX = x + listW;
            float detailW = w - listW;
            GUI.DrawTexture(new Rect(detailX, bodyY, detailW, bodyH), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0.05f, 0.07f, 0.10f, 0.95f), 0, 0);
            var d = ApiClient.CachedBugReportDetail;
            if (d == null || string.IsNullOrEmpty(bugAdminSelectedId))
            {
                GUI.Label(new Rect(detailX + 12, bodyY + 12, detailW - 24, 30),
                          "<color=#888>Click a report on the left to view full detail + log.</color>", bugAdminRowStyle);
                return;
            }

            // Status action row at top of detail.
            // Sync the dropdown index to the loaded status so the picker
            // doesn't display the previously-selected report's status.
            int curIdx = Array.IndexOf(BUG_STATUSES, (d.status ?? "open").ToLower());
            if (curIdx < 0) curIdx = 0;
            if (bugAdminStatusIdx < 0 || bugAdminStatusIdx >= BUG_STATUSES.Length)
                bugAdminStatusIdx = curIdx;

            float actY = bodyY + 8;
            GUI.Label(new Rect(detailX + 8, actY, 80, 22), "<b>Status:</b>", bugAdminRowStyle);
            for (int si = 0; si < BUG_STATUSES.Length; si++)
            {
                bool picked = si == bugAdminStatusIdx;
                if (GUI.Button(new Rect(detailX + 80 + si * 76, actY - 2, 72, 24),
                               BUG_STATUSES[si].ToUpper(),
                               picked ? bugAdminTabActiveStyle : bugAdminTabStyle))
                    bugAdminStatusIdx = si;
            }
            if (GUI.Button(new Rect(detailX + 80 + BUG_STATUSES.Length * 76 + 8, actY - 2, 96, 24), "Apply Status"))
            {
                string sid = MatchTracker.LocalSteamId;
                string ns = BUG_STATUSES[bugAdminStatusIdx];
                bugAdminActionStatus = "<color=#88CCFF>updating...</color>";
                ApiClient.AdminBugReportStatus(sid, d.id, ns, null, (ok, resp) =>
                {
                    bugAdminActionStatus = ok ? "<color=#88FF88>status updated</color>"
                                              : $"<color=#FF6666>fail: {(resp ?? "").Replace("\n", " ")}</color>";
                    if (ok)
                    {
                        ApiClient.FollowUp(AuthorityNeed.Admin, nowId => ApiClient.FetchBugReportDetail(nowId, d.id));
                        ApiClient.FollowUp(AuthorityNeed.Admin, nowId => ApiClient.FetchBugReports(nowId));
                    }
                });
            }
            if (!string.IsNullOrEmpty(bugAdminActionStatus))
                GUI.Label(new Rect(detailX + 8, actY + 24, detailW - 16, 18), bugAdminActionStatus, bugAdminRowStyle);

            // Detail body (description + repro + log + events).
            var sbDet = new System.Text.StringBuilder();
            string headerId = d.bug_number > 0 ? $"<color=#FFE580>#{d.bug_number}</color>  " : "";
            sbDet.AppendLine($"{headerId}<b>{(d.display_name ?? d.steam_id)}</b>  <color=#888>{d.steam_id}</color>");
            sbDet.AppendLine($"<color=#888>{ShortDate(d.created_at)} | mod={d.mod_version} | game={d.game_version}</color>");
            sbDet.AppendLine($"<b>severity:</b> {d.severity}   <b>category:</b> {d.category}   <b>status:</b> {d.status}");
            sbDet.AppendLine();
            sbDet.AppendLine($"<b><color=#FFD94D>Description:</color></b>");
            sbDet.AppendLine(d.description ?? "(empty)");
            if (!string.IsNullOrEmpty(d.repro_steps))
            {
                sbDet.AppendLine();
                sbDet.AppendLine($"<b><color=#FFD94D>Repro:</color></b>");
                sbDet.AppendLine(d.repro_steps);
            }
            if (d.events != null && d.events.Count > 0)
            {
                sbDet.AppendLine();
                sbDet.AppendLine($"<b><color=#99CCFF>Activity ({d.events.Count}):</color></b>");
                foreach (var e in d.events)
                {
                    string ts = ShortDate(e.created_at);
                    string who = e.actor_name ?? "?";
                    if (e.event_type == "status_change")
                        sbDet.AppendLine($"  <color=#888>{ts}</color> <b>{who}</b> <color=#FFCC66>{e.old_status ?? "?"} -> {e.new_status ?? "?"}</color>{(string.IsNullOrEmpty(e.comment) ? "" : "  -- " + e.comment)}");
                    else if (e.event_type == "created")
                        sbDet.AppendLine($"  <color=#888>{ts}</color> <b>{who}</b> <color=#88FF88>filed report</color>");
                    else
                        sbDet.AppendLine($"  <color=#888>{ts}</color> <b>{who}:</b> {e.comment ?? ""}");
                }
            }
            // Bug #115: the attached log is drawn SEPARATELY, below, in a
            // richText=FALSE style — it is never concatenated into this
            // rich-text label. Two independent reasons:
            //  1. A raw game log is hostile input for rich text. It is full of
            //     real tags (our own nametag publishes emit <b><i><color=...>)
            //     and tag-shaped stack frames (<4ed2dee7...>), so rendering it
            //     as rich text mangles the log even when it "works" — and
            //     concatenating ~400k characters of it into one GUI.Label is
            //     what made the whole pane render its tags verbatim.
            //  2. It keeps this label a few hundred characters, which is the
            //     only structural difference between this pane and the report
            //     LIST pane that has always rendered its colours correctly.
            string logBody = null;
            string logHeader = null;
            if (!string.IsNullOrEmpty(d.log_text))
            {
                int fullLen = d.log_text.Length;
                const int DISPLAY_CAP = 200_000;
                logBody = d.log_text;
                string truncNote = "";
                if (logBody.Length > DISPLAY_CAP)
                {
                    logBody = "[... earlier content trimmed for display - see ssh bug-log:" + d.bug_number + " for full ...]\n"
                              + logBody.Substring(logBody.Length - DISPLAY_CAP);
                    truncNote = $" — <color=#FFCC66>showing last {DISPLAY_CAP:N0} of {fullLen:N0} chars</color>";
                }
                sbDet.AppendLine();
                logHeader = $"<b><color=#88CCFF>Attached log ({d.log_bytes:N0} bytes gzipped on disk, {fullLen:N0} chars decoded){truncNote}:</color></b>";
                sbDet.AppendLine(logHeader);
            }

            string body = sbDet.ToString();
            float scrollTop = actY + 48;
            float commentRowH = 96;      // reserved at bottom for comment input
            float scrollH = bodyH - (scrollTop - bodyY) - commentRowH - 8;
            float bw = detailW - 24;
            float labelW = bw - 12;
            // The log is split across several labels of LOG_CHUNK characters
            // each so no single IMGUI label ever carries a mesh-breaking string
            // (the previous single 400k-char label is what broke this pane).
            //
            // Heights are MEASURED, not estimated. A chars-per-line guess is
            // wrong by 2-3x on real attachments — sampled bug logs average
            // 39-81 characters per line, not the ~90 an eyeballed constant
            // assumes — and an undersized rect makes each chunk overpaint the
            // one below it. CalcHeight is exact and also accounts for wrapping;
            // it is cached per report because it is far too expensive to run
            // over ~200k characters on every IMGUI event (#162).
            EnsureBugLogLayout(d.id, body, logBody, labelW);
            float metaH = bugAdminMetaH;
            float bh = Mathf.Max(scrollH, bugAdminLogTotalH + metaH + 40f);
            bugAdminDetailScroll = GUI.BeginScrollView(new Rect(detailX + 8, scrollTop, detailW - 12, scrollH),
                                                        bugAdminDetailScroll,
                                                        new Rect(0, 0, labelW, bh));
            GUI.Label(new Rect(4, 4, labelW, metaH), body, bugAdminDetailStyle);
            if (bugAdminLogChunks != null)
            {
                float ly = 4 + metaH;
                for (int ci = 0; ci < bugAdminLogChunks.Count; ci++)
                {
                    GUI.Label(new Rect(4, ly, labelW, bugAdminLogHeights[ci]),
                              bugAdminLogChunks[ci], bugAdminLogStyle);
                    ly += bugAdminLogHeights[ci];
                }
            }
            GUI.EndScrollView();

            // Comment input + submit at the bottom.
            float cY = bodyY + bodyH - commentRowH;
            GUI.Label(new Rect(detailX + 8, cY, 200, 18), "<b>Add comment:</b>", bugAdminRowStyle);
            bugAdminCommentDraft = GUI.TextArea(new Rect(detailX + 8, cY + 20, detailW - 130, commentRowH - 26),
                                                bugAdminCommentDraft ?? "", 2000);
            bool canSubmit = !string.IsNullOrEmpty((bugAdminCommentDraft ?? "").Trim());
            GUI.enabled = canSubmit;
            if (GUI.Button(new Rect(detailX + detailW - 116, cY + 20, 108, commentRowH - 26), "Post Comment"))
            {
                string sid = MatchTracker.LocalSteamId;
                string c = (bugAdminCommentDraft ?? "").Trim();
                bugAdminActionStatus = "<color=#88CCFF>posting...</color>";
                ApiClient.AdminBugReportComment(sid, d.id, c, (ok, resp) =>
                {
                    bugAdminActionStatus = ok ? "<color=#88FF88>comment posted</color>"
                                              : $"<color=#FF6666>fail: {(resp ?? "").Replace("\n", " ")}</color>";
                    if (ok)
                    {
                        bugAdminCommentDraft = "";
                        ApiClient.FollowUp(AuthorityNeed.Admin, nowId => ApiClient.FetchBugReportDetail(nowId, d.id));
                    }
                });
            }
            GUI.enabled = true;
        }

        private static string ShortDate(string isoStr)
        {
            if (string.IsNullOrEmpty(isoStr)) return "?";
            try
            {
                var dt = DateTime.Parse(isoStr, null, System.Globalization.DateTimeStyles.RoundtripKind).ToLocalTime();
                // Date half via DateFmt (locale-aware day/month ORDER, numeric
                // only — #47: no localized month names through the SDF font);
                // time half stays invariant HH:mm.
                return DateFmt.Short(dt) + " " + dt.ToString("HH:mm", System.Globalization.CultureInfo.InvariantCulture);
            }
            catch { return isoStr; }
        }

        // ── Input overlay (UI.ShowInputOverlay) ──────────────────
        // Bottom-left WASD + Space + LMB/RMB indicator. Pressed keys turn red.
        // Only drawn while in a match — useful for stream overlays and for
        // confirming inputs register (helps debug "block didn't fire" reports).
        private static GUIStyle inputKeyStyle;
        private static GUIStyle inputKeySmallStyle;
        private static void DrawInputOverlay()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            if (Plugin.ShowInputOverlay == null || !Plugin.ShowInputOverlay.Value) return;
            if (!GameStateWatcher.IsInMatch) return;
            if (inputKeyStyle == null)
            {
                inputKeyStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 18, richText = true,
                    alignment = TextAnchor.MiddleCenter, fontStyle = FontStyle.Bold,
                };
                inputKeySmallStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 12, richText = true,
                    alignment = TextAnchor.MiddleCenter, fontStyle = FontStyle.Bold,
                };
            }

            // Item 17: the BOUND sources, read through the one total accessor
            // (an unreadable source reads as not pressed, never as a throw).
            bool w = Keybinds.ReadBoundSource(KeybindRules.MoveUp, Keybinds.Mode.Held) == Read.Down;
            bool a = Keybinds.ReadBoundSource(KeybindRules.MoveLeft, Keybinds.Mode.Held) == Read.Down;
            bool s = Keybinds.ReadBoundSource(KeybindRules.MoveDown, Keybinds.Mode.Held) == Read.Down;
            bool d = Keybinds.ReadBoundSource(KeybindRules.MoveRight, Keybinds.Mode.Held) == Read.Down;
            bool space = Keybinds.ReadBoundSource(KeybindRules.Jump, Keybinds.Mode.Held) == Read.Down;
            bool lmb = Keybinds.ReadBoundSource(KeybindRules.Fire, Keybinds.Mode.Held) == Read.Down;
            bool rmb = Keybinds.ReadBoundSource(KeybindRules.Block, Keybinds.Mode.Held) == Read.Down;
            // A spectating seat's keyboard is not the watched player's: semantic caps.
            bool specSeat = false;
            try { specSeat = RoomActors.LocalIsSpectator; } catch { }

            // Geometry: bottom-left, two stacked rows for keyboard, mouse row below.
            float keyW = 38, keyH = 38, gap = 4;
            float originX = 14;
            // Layout from the bottom up: mouse row, spacer, WASD rows.
            float bottomY = Screen.height - 14;
            // Mouse row (LMB + RMB, wider keys labeled).
            float mouseRowY = bottomY - keyH;
            float mKeyW = keyW * 1.6f;
            DrawKeyBox(new Rect(originX, mouseRowY, mKeyW, keyH), NativeUI.KeybindOverlayCap(KeybindRules.Fire, specSeat), lmb, true);
            DrawKeyBox(new Rect(originX + mKeyW + gap, mouseRowY, mKeyW, keyH), NativeUI.KeybindOverlayCap(KeybindRules.Block, specSeat), rmb, true);
            float mouseRowW = (mKeyW * 2) + gap;
            // Spacer
            float wasdBottomY = mouseRowY - 10 - keyH;
            // Bottom WASD row: A S D
            float asdX = originX + keyW + gap;  // align under W
            DrawKeyBox(new Rect(originX,                 wasdBottomY, keyW, keyH), NativeUI.KeybindOverlayCap(KeybindRules.MoveLeft, specSeat), a, OverlaySmall(KeybindRules.MoveLeft, specSeat));
            DrawKeyBox(new Rect(originX + keyW + gap,    wasdBottomY, keyW, keyH), NativeUI.KeybindOverlayCap(KeybindRules.MoveDown, specSeat), s, OverlaySmall(KeybindRules.MoveDown, specSeat));
            DrawKeyBox(new Rect(originX + (keyW+gap)*2,  wasdBottomY, keyW, keyH), NativeUI.KeybindOverlayCap(KeybindRules.MoveRight, specSeat), d, OverlaySmall(KeybindRules.MoveRight, specSeat));
            // W row on top
            float wRowY = wasdBottomY - keyH - gap;
            DrawKeyBox(new Rect(originX + keyW + gap,    wRowY, keyW, keyH), NativeUI.KeybindOverlayCap(KeybindRules.MoveUp, specSeat), w, OverlaySmall(KeybindRules.MoveUp, specSeat));
            // Space bar (wide) under the WASD cluster, between WASD and mouse.
            float spaceY = mouseRowY - 6 - keyH;
            float spaceW = (keyW + gap) * 3 - gap;
            // But this collides with WASD layout — instead place SPACE to the
            // right of WASD on the same row as the bottom WASD line.
            DrawKeyBox(new Rect(originX + (keyW+gap)*3 + 8, wasdBottomY, spaceW, keyH), NativeUI.KeybindOverlayCap(KeybindRules.Jump, specSeat), space, true);
        }

        /// <summary>Item 17: a cap longer than one character takes the small
        /// face in a 38 px movement key.</summary>
        private static bool OverlaySmall(int row, bool spectator)
        {
            return NativeUI.KeybindOverlayCap(row, spectator).Length > 1;
        }

        private static void DrawKeyBox(Rect r, string label, bool pressed, bool small)
        {
            // Pressed = red fill + bright label; idle = dim gray fill, white label.
            Color fill = pressed
                ? new Color(0.85f, 0.18f, 0.18f, 0.92f)
                : new Color(0.10f, 0.10f, 0.13f, 0.78f);
            Color edge = pressed
                ? new Color(1f, 0.5f, 0.5f, 0.9f)
                : new Color(1f, 1f, 1f, 0.35f);
            GUI.DrawTexture(r, Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, fill, 0, 0);
            // 1px edge — drawn as 4 thin rects.
            GUI.DrawTexture(new Rect(r.x, r.y, r.width, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, edge, 0, 0);
            GUI.DrawTexture(new Rect(r.x, r.y + r.height - 1, r.width, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, edge, 0, 0);
            GUI.DrawTexture(new Rect(r.x, r.y, 1, r.height), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, edge, 0, 0);
            GUI.DrawTexture(new Rect(r.x + r.width - 1, r.y, 1, r.height), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, edge, 0, 0);
            var prev = GUI.contentColor;
            GUI.contentColor = Color.white;
            GUI.Label(r, label, small ? inputKeySmallStyle : inputKeyStyle);
            GUI.contentColor = prev;
        }

        // ── Block debug overlay (opt-in, UI.ShowBlockDebug config) ────────
        // Top-right floating panel showing live Act/Succ counters plus the last
        // event type + flash, so players can eyeball every TryBlock + DoBlock
        // fire during a match. Also classifies hits (too early / too slow /
        // unblockable).
        private static GUIStyle blockDbgStyle;
        private static GUIStyle blockDbgSmallStyle;

        private static void DrawBlockDebug()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            if (Plugin.ShowBlockDebug == null || !Plugin.ShowBlockDebug.Value) return;
            if (!GameStateWatcher.IsInMatch) return;

            if (blockDbgStyle == null)
            {
                blockDbgStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 15, richText = true, alignment = TextAnchor.UpperLeft,
                    fontStyle = FontStyle.Bold,
                };
                blockDbgSmallStyle = new GUIStyle(GUI.skin.label)
                {
                    fontSize = 12, richText = true, alignment = TextAnchor.UpperLeft,
                };
            }

            int act = GameStateWatcher.LocalBlocksActivatedThisMatch;
            int succ = GameStateWatcher.LocalBlocksSuccessfulThisMatch;
            int raw = GameStateWatcher.LocalBlockRawAbsorbs;
            int drops = GameStateWatcher.LocalBlockDedupeDrops;
            float now = Time.time;
            float sinceAct = now - GameStateWatcher.LastBlockActivatedTime;
            float sinceSucc = now - GameStateWatcher.LastBlockSuccessfulTime;
            float sinceAbs = now - GameStateWatcher.LastBlockAbsorbTime;
            float sinceMiss = now - GameStateWatcher.LastBlockMissTime;
            string lastEvent = GameStateWatcher.LastBlockEventLabel ?? "";

            // Panel geometry — top-right, about 260×120.
            float w = 270, h = 110, pad = 6;
            float x = Screen.width - w - 12, y = 12;

            // Flash: most-recent of {success, activation, deduped-absorb, miss}
            // wins the backdrop tint for ~0.35s. Miss = red (too slow/early/etc),
            // success = green, activation = blue, absorb-deduped = yellow.
            Color bg = new Color(0, 0, 0, 0.72f);
            float minAge = Mathf.Min(sinceAct, Mathf.Min(sinceSucc, Mathf.Min(sinceAbs, sinceMiss)));
            if (minAge >= 0f && minAge < 0.35f)
            {
                float t = 1f - (minAge / 0.35f);  // 1 → 0
                Color flash;
                if (sinceMiss <= minAge + 0.001f)
                    flash = new Color(0.95f, 0.25f, 0.25f, 0.9f);  // red = hit/miss
                else if (sinceSucc <= minAge + 0.001f)
                    flash = new Color(0.2f, 0.9f, 0.2f, 0.85f);    // green = credited success
                else if (sinceAct <= minAge + 0.001f)
                    flash = new Color(0.3f, 0.55f, 1f, 0.85f);     // blue = activation
                else
                    flash = new Color(0.95f, 0.7f, 0.1f, 0.85f);   // yellow = absorb-but-deduped
                bg = Color.Lerp(bg, flash, t);
            }

            GUI.DrawTexture(new Rect(x, y, w, h),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, bg, 0, 0);
            GUI.DrawTexture(new Rect(x, y, w, 1),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, new Color(1,1,1,0.5f), 0, 0);

            var prev = GUI.contentColor;
            GUI.contentColor = Color.white;
            GUI.Label(new Rect(x + pad, y + pad, w - pad*2, 20), "<color=#FFE580>BLOCK DEBUG</color>", blockDbgStyle);

            // Big counters line
            string counters =
                $"<color=#88CCFF>Act:</color> <b>{act}</b>   " +
                $"<color=#88FF88>Succ:</color> <b>{succ}</b>   " +
                $"<color=#CCCCCC>Raw:</color> {raw}";
            GUI.Label(new Rect(x + pad, y + pad + 22, w - pad*2, 20), counters, blockDbgStyle);

            // Secondary line — dedupe drops + pct
            string pct = act > 0 ? $"{(float)succ * 100f / act:F0}%" : "-";
            string line3 = $"<color=#AAAAAA>Drops:</color> {drops}   <color=#AAAAAA>Rate:</color> <b>{pct}</b>";
            GUI.Label(new Rect(x + pad, y + pad + 44, w - pad*2, 18), line3, blockDbgSmallStyle);

            // Last event
            string ageTxt = "";
            if (!string.IsNullOrEmpty(lastEvent) && minAge < 5f && minAge >= 0)
                ageTxt = $"{lastEvent}  <color=#888>(+{minAge:F1}s)</color>";
            GUI.Label(new Rect(x + pad, y + pad + 64, w - pad*2, 18), ageTxt, blockDbgSmallStyle);

            GUI.Label(new Rect(x + pad, y + pad + 82, w - pad*2, 14),
                "<color=#666><i>debug overlay — CompetitiveUI.BlockDebugEnabled</i></color>",
                blockDbgSmallStyle);
            GUI.contentColor = prev;
        }

        // ── In-game chat overlay ─────────────────────────────────
        // Persistent left-side panel so players see messages without opening F5.
        // Hidden while the F5 Home chat pane is up (it shows the full log) and
        // behind the consent modal. Bug 333: rendered by ChatOverlayTmp (TMP).
        // Bug 333: the panel is TextMeshPro now — measurement, the 3-line cut
        // with its "[see F5]" indicator and the drawing live in ChatOverlayTmp.
        // This file keeps the gates, the fade math and the two scratch buffers
        // below (OnGUI runs several times per rendered frame, #162, so they are
        // reused rather than allocated).
        private static readonly List<NativeUI.ChatEntry> _chatEntryScratch =
            new List<NativeUI.ChatEntry>(8);
        private static float[] _chatAlphaScratch = new float[8];

        // ── Chat overlay mode: ONE key cycles three states (bugs 211 + 213) ──
        // Sid's chosen design, M cycles:
        //   Normal : show = true,  pinned = false  -> fades after the TTL
        //   Pinned : show = true,  pinned = true   -> never fades
        //   Muted  : show = false, pinned = false  -> hidden + marker published
        //
        // The on/off half of the state IS Plugin.ShowIngameChat — the SAME
        // ConfigEntry the Settings toggle writes — so the hotkey and the
        // toggle cannot disagree; only "pinned" needed a new config key.
        // A hand-edited cfg holding (show=false, pinned=true) reads as Muted
        // (the !show test comes first) and the next cycle normalises it away.
        internal enum ChatOverlayMode { Normal, Pinned, Muted }

        internal static ChatOverlayMode CurrentChatOverlayMode()
        {
            // Null entry == pre-Awake init order: treat as the shipped default
            // (visible, unpinned), exactly like the old ShowIngameChat guard.
            bool show = Plugin.ShowIngameChat == null || Plugin.ShowIngameChat.Value;
            if (!show) return ChatOverlayMode.Muted;
            bool pinned = Plugin.ChatOverlayPinned != null && Plugin.ChatOverlayPinned.Value;
            return pinned ? ChatOverlayMode.Pinned : ChatOverlayMode.Normal;
        }

        /// <summary>True while this client has the community chat muted (M's
        /// third state, or the Settings toggle turned off). Public so any
        /// other chat-shaped pop-up surface can suppress itself.</summary>
        public static bool ChatMuted => CurrentChatOverlayMode() == ChatOverlayMode.Muted;

        /// <summary>Advance Normal -> Pinned -> Muted -> Normal, persist,
        /// republish the marker and ANNOUNCE the new state. The announcement
        /// is not decoration: a silent mode key is exactly the invisible-timer
        /// failure of #250/#221 — the player must be told which state they
        /// just entered, especially Muted.</summary>
        internal static void CycleChatOverlayMode()
        {
            ChatOverlayMode next;
            switch (CurrentChatOverlayMode())
            {
                case ChatOverlayMode.Normal: next = ChatOverlayMode.Pinned; break;
                case ChatOverlayMode.Pinned: next = ChatOverlayMode.Muted;  break;
                default:                     next = ChatOverlayMode.Normal; break;
            }
            SetChatOverlayMode(next);
        }

        /// <summary>Item 13: the value-taking writer behind the M hotkey's
        /// cycle, the settings page's segmented row and its per-tab reset.
        /// Persists both entries, republishes the room marker IN THIS CALL
        /// STACK (the 2 s reconciler in Tick is a safety net, never the
        /// publisher), repaints, and announces the state entered. The state
        /// already stored returns before anything is written, published or
        /// announced (the M cycle never asks for it; a segmented click on the
        /// lit option and a reset of a tab already at Normal do). A value
        /// outside the three members is refused, and so is a pair with either
        /// entry unbound: a half-written pair paints a state nobody chose.</summary>
        internal static void SetChatOverlayMode(ChatOverlayMode next)
        {
            if (next != ChatOverlayMode.Normal && next != ChatOverlayMode.Pinned && next != ChatOverlayMode.Muted) return;
            if (Plugin.ShowIngameChat == null || Plugin.ChatOverlayPinned == null) return;
            if (next == CurrentChatOverlayMode()) return;
            try
            {
                Plugin.ShowIngameChat.Value = next != ChatOverlayMode.Muted;
                Plugin.ChatOverlayPinned.Value = next == ChatOverlayMode.Pinned;
            }
            catch { }
            try { PublishChatMuteState(); } catch { }
            NativeUI.MarkDirty();   // the Settings label reads the same entries
            Plugin.Log.LogInfo($"[CHAT] overlay mode -> {next}");
            // Literals at the call site: ShowNotification IS the l10n
            // chokepoint for this surface and the extractor harvests literals
            // there, so these must NOT be composed or pre-Tr'd (#295a).
            // ASCII hyphen, never an em-dash: Gravity has no U+2014 (#47).
            switch (next)
            {
                case ChatOverlayMode.Pinned:
                    ShowNotification("Chat overlay: PINNED - messages stay on screen",
                                     new Color(0.7f, 0.9f, 1f), 3f);
                    break;
                case ChatOverlayMode.Muted:
                    ShowNotification("Chat overlay: MUTED - hidden, and the room is told",
                                     new Color(1f, 0.75f, 0.5f), 3f);
                    break;
                default:
                    ShowNotification("Chat overlay: NORMAL - messages fade out",
                                     new Color(0.7f, 1f, 0.8f), 3f);
                    break;
            }
        }

        // ── "chat muted" marker, published to the room (bug 213) ──────────
        // A courtesy indicator, NOT a capability gate: it carries no gameplay
        // meaning, so eventual consistency is fine and it does not need the
        // pre-join staging discipline (#287) that cr_pois2 / cr_grow2 do.
        internal const string CHAT_MUTE_PROP = "cr_cmute";
        private static string chatMuteLine = "";
        private static float chatMuteLineCachedAt = -999f;
        // The room the cached line describes. Part of the cache KEY, not a
        // check performed after the cache is returned — see MutedPlayersLine.
        private static string chatMuteLineRoom = "";

        /// <summary>Neutralise rich text in USER-AUTHORED strings before they
        /// reach a richText IMGUI style. Mirrors NativeUI.Escape (private
        /// there, so every IMGUI site in the mod restates the rule): ASCII
        /// parens, never the CJK/fullwidth twins, which are tofu outside the
        /// TMP fallback atlas (#47).</summary>
        internal static string SanitizeForImgui(string s)
        {
            return string.IsNullOrEmpty(s) ? "" : s.Replace("<", "(").Replace(">", ")");
        }

        /// <summary>Publish (or clear) this seat's chat-mute marker. Safe to
        /// call from anywhere; a no-op outside an online room.</summary>
        public static void PublishChatMuteState()
        {
            try
            {
                if (!PhotonNetwork.InRoom || PhotonNetwork.OfflineMode) return;
                var local = PhotonNetwork.LocalPlayer;
                if (local == null) return;
                int want = ChatMuted ? 1 : 0;
                // Write only on a real change. SetCustomProperties broadcasts
                // to every client in the room, and a redundant publish storm
                // is exactly what made the F5 menu hitch on the OPPONENT's
                // machine (#109). The value is written as 0 rather than
                // removed so a stale 1 from a previous room cannot survive
                // (player props persist across rooms, #182).
                object cur = null;
                var props = local.CustomProperties;
                if (props != null) props.TryGetValue(CHAT_MUTE_PROP, out cur);
                if (cur is int && (int)cur == want) return;
                var h = new ExitGames.Client.Photon.Hashtable();
                h[CHAT_MUTE_PROP] = want;
                local.SetCustomProperties(h);
                chatMuteLineCachedAt = -999f;   // our own row changed — re-read now
            }
            catch { }
        }

        /// <summary>"chat muted: A, B" for every actor in the room carrying
        /// the marker, or "" when nobody is (or we are not in an online
        /// room). Cached for 3s: OnGUI runs several times per frame (#162)
        /// and PhotonNetwork.PlayerList sorts + allocates on every read.
        /// Public so the F5 Home chat pane can render the same line.</summary>
        public static string MutedPlayersLine()
        {
            // The room is part of the cache KEY. It used to be checked only
            // INSIDE the miss path, so the hit path could hand back a line
            // naming players from the room we had just left — up to 3s of
            // "chat muted: Alice" after leaving room A or joining room B, and
            // nothing invalidated on a room change (Aug 12 UI review). Reading
            // the room name first makes that unrepresentable rather than
            // narrower. "" is both "not in an online room" and the key the
            // empty line is cached under, so the menu case still costs one
            // property read.
            string room = "";
            try
            {
                if (PhotonNetwork.InRoom && !PhotonNetwork.OfflineMode)
                {
                    var cr = PhotonNetwork.CurrentRoom;
                    room = cr != null ? (cr.Name ?? "") : "";
                }
            }
            catch { room = ""; }
            if (Time.unscaledTime - chatMuteLineCachedAt <= 3f
                && string.Equals(room, chatMuteLineRoom, StringComparison.Ordinal))
                return chatMuteLine;
            chatMuteLineCachedAt = Time.unscaledTime;
            chatMuteLineRoom = room;
            chatMuteLine = "";
            try
            {
                if (room.Length == 0) return chatMuteLine;
                // ALL actors, spectators included: a spectator can mute chat
                // too, and the fighters should see that.
                var list = PhotonNetwork.PlayerList;
                if (list == null) return chatMuteLine;
                string names = "";
                int shown = 0, extra = 0;
                for (int i = 0; i < list.Length; i++)
                {
                    var p = list[i];
                    if (p == null) continue;
                    object v = null;
                    var props = p.CustomProperties;
                    if (props == null || !props.TryGetValue(CHAT_MUTE_PROP, out v)) continue;
                    if (!(v is int) || (int)v != 1) continue;
                    if (shown >= 4) { extra++; continue; }
                    // NickName is user-authored: STRIP the styling tags first
                    // (a styled nametag publishes markup into NickName — bug
                    // 259: "<color=#55CCFF>" is 15 chars, so the 14-char
                    // truncation below sliced mid-tag and the header read
                    // "chat muted: (color=#55CCFF" with the name gone).
                    // KNOWN tags only (review r1 find 3): the blanket
                    // StripRichText would also eat legitimate raw angle
                    // brackets in names ("AC<DC>Fan" -> "ACFan"), which the
                    // paren-sanitiser below has always rendered as
                    // "AC(DC)Fan". Strip, then sanitise, then truncate.
                    string n = SanitizeForImgui(GameStateWatcher.CleanPlayerName(p.NickName ?? ""));
                    if (n.Length == 0) n = "?";
                    if (n.Length > 14) n = n.Substring(0, 14);
                    names = shown == 0 ? n : names + ", " + n;
                    shown++;
                }
                if (shown == 0) return chatMuteLine;
                // Two whole templates, never a composed suffix (#298c): a
                // "(N more)" fragment appended after Tr cannot be translated,
                // and a leading "+{1}" risks the extractor's +-folding rule
                // (#295b).
                chatMuteLine = extra > 0
                    ? I18n.TrF("chat muted: {0} and {1} more", names, extra)
                    : I18n.TrF("chat muted: {0}", names);
            }
            catch { chatMuteLine = ""; }
            return chatMuteLine;
        }

        private static void DrawInGameChat()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            // SCR Broadcast: the broadcast seat keeps stream frames clean —
            // no floating chat pane. The config is only CONSULTED on the
            // broadcast identity (a normal install's pane never touches it),
            // and this hides the render only; the chat log itself keeps
            // accumulating for the F5 view.
            try
            {
                if (BroadcastMode.IsBroadcastIdentity
                    && Plugin.BroadcastHideChatPane != null && Plugin.BroadcastHideChatPane.Value)
                { ChatOverlayTmp.Hide(); return; }
            }
            catch { }
            // Bug 211/213: Muted is stored AS ShowIngameChat=false, so this is
            // the same predicate the old guard used — one state for both the
            // Settings toggle and the M hotkey.
            var chatMode = CurrentChatOverlayMode();
            if (chatMode == ChatOverlayMode.Muted) { ChatOverlayTmp.Hide(); return; }
            if (!Plugin.DataConsentGranted) { ChatOverlayTmp.Hide(); return; }
            /* Aug 7 item 3: the old `if (NativeUI.IsOpen) return;` assumed "the
             * F5 chat panel covers this" — true only on the Home tab. Now chat
             * stays visible on every OTHER menu tab, repositioned to the right
             * edge so it sits over dead chrome instead of the left-column
             * tables. Display-only IMGUI (no input path), so #141/#200 are
             * moot; IMGUI paints above the uGUI page, and DrawUI order keeps
             * every modal painting above THIS. */
            if (NativeUI.HomeChatPaneVisible) { ChatOverlayTmp.Hide(); return; }  // the Home tab chat pane covers this

            NativeUI.CopyChatTail(_chatEntryScratch, 8);
            var entries = _chatEntryScratch;
            if (entries.Count == 0) { ChatOverlayTmp.Hide(); return; }

            // Compute alphas first so the backdrop can match the most-visible line.
            var now = DateTime.UtcNow;
            if (_chatAlphaScratch.Length < entries.Count)
                _chatAlphaScratch = new float[entries.Count];
            var alphas = _chatAlphaScratch;
            float maxAlpha = 0f;
            int visibleCount = 0;
            // Item 4: TTL is configurable. READ AND CLAMP ONCE, above the loop
            // — OnGUI runs several times per rendered frame (#162), and a
            // per-entry ConfigEntry read plus clamp would repeat that cost for
            // every line every pass. Null-guarded for init order exactly like
            // the ShowIngameChat read above. The 10s fade tail stays fixed;
            // only the fully-opaque window is user-controlled.
            //
            // NOTE for whoever next "fixes a TTL that appears not to work":
            // the overlay draws at most the last 8 entries (CopyChatTail
            // above) out of a ring capped at NativeUI.CHAT_LOG_MAX = 60. A
            // longer TTL therefore cannot show MORE lines, cannot grow the
            // panel past 8 rows, and cannot resurrect an evicted line — it
            // only decides how long those 8 stay opaque.
            const double CHAT_FADE_SECONDS = 10.0;
            double ttl = Plugin.ChatOverlaySeconds != null
                ? Mathf.Clamp(Plugin.ChatOverlaySeconds.Value, 1f, 600f)
                : 25f;
            // Pinned never fades (bug 211): the TTL does not apply at all.
            bool pinned = chatMode == ChatOverlayMode.Pinned;
            for (int i = 0; i < entries.Count; i++)
            {
                float a;
                if (pinned) a = 1f;
                else
                {
                    double age = (now - entries[i].AddedUtc).TotalSeconds;
                    a = age < ttl ? 1f
                      : age < ttl + CHAT_FADE_SECONDS
                          ? 1f - (float)((age - ttl) / CHAT_FADE_SECONDS)
                          : 0f;
                }
                alphas[i] = a;
                if (a > 0.02f) { visibleCount++; if (a > maxAlpha) maxAlpha = a; }
            }
            if (visibleCount == 0) { ChatOverlayTmp.Hide(); return; }

            // Anchor bottom-left always (Sid, Aug 8: the right-edge menu
            // placement was jarring — chat lives on the left everywhere except
            // the Home tab, where the dedicated pane shows instead). Bug 333:
            // the panel itself is TextMeshPro (ChatOverlayTmp) — the same text
            // system as the F5 pane, so emoji and non-Latin glyphs render
            // through the OS fallback chain instead of as boxes. This method
            // keeps every gate above and the fade math; it only hands the
            // lines over, newest first (entries[last] is the bottom row).
            //
            // Bug 213: who in this room has chat muted, as a dim header row
            // inside the same panel (Sid picked the chat panel as the place
            // for the indicator). "" whenever nobody is muted or we are not in
            // an online room, and the row is then omitted entirely. SCOPE: an
            // annotation ON the chat panel, so it appears only while the panel
            // itself is up; the always-available surface is the F5 Home chat
            // pane, which renders the same string from MutedPlayersLine().
            string muteLine = MutedPlayersLine();
            ChatOverlayTmp.Begin();
            for (int i = entries.Count - 1; i >= 0; i--)
            {
                float a = alphas[i];
                if (a <= 0.02f) continue;
                ChatOverlayTmp.Add(entries[i].Line, a, Color.white);
            }
            if (muteLine.Length > 0)
                ChatOverlayTmp.Add(muteLine, maxAlpha * 0.75f, new Color(0.72f, 0.76f, 0.84f));
            // Ask 2 (Nov 2026): while the SCR menu is open (every tab but Home,
            // whose own chat pane hides this panel above) the backdrop is
            // SOLID, so the lines read over the menu chrome instead of showing
            // it through. Keyed on NativeUI.IsOpen alone - never on room state
            // (#122: OfflineMode keeps InRoom true at the main menu). The fade
            // is untouched: a normal-mode line's alpha still comes from the TTL
            // and the 10 s tail above, Pinned still holds every line at 1 and
            // the muted-players row stays at 0.75 x the most visible line, menu
            // open or not; with the menu closed the 0.55 backdrop still follows
            // the most visible line as before. A solid panel also owns the
            // clicks over its body (ChatOverlayTmp.OwnsScreenPoint plus its
            // raycaster), so nothing hidden under it can fire.
            ChatOverlayTmp.End(NativeUI.IsOpen ? 1f : 0.55f * maxAlpha);
        }

        // ── Admin prompt (IMGUI overlay) ─────────────────────────
        // Modal called from the Admin tab buttons. Mode determines which fields are shown:
        //   "ban":     target_steam_id + reason
        //   "grant":   target_steam_id + achievement_key
        //   "reverse": series_id + reason
        // Submit invokes the matching ApiClient.Admin* call. Closes on Submit / Cancel / Escape.
        private static bool adminPromptOpen = false;
        private static string adminPromptMode = "";  // "ban" | "grant" | "unban" | "reverse"
        private static string adminInputA = "";       // primary id (steam_id or series_id)
        private static string adminInputB = "";       // secondary (reason or achievement_key)
        private static GUIStyle adminFieldStyle, adminLabelStyle;
        // Achievement key list for the grant prompt. Must match the keys in
        // ACHIEVEMENT_DEFS in backend/api/main.py — wrong keys here gave a 400
        // when picked. (Earlier list had "first_blood", "comeback_kid", "phoenix"
        // etc. that didn't exist server-side.)
        private static readonly string[] ADMIN_ACHIEVEMENT_KEYS = new[] {
            "untouchable", "silent_assassin", "total_mayhem", "fragile_perfection",
            "no_escape", "rise_from_the_ashes", "the_comeback_kid", "stacked_deck",
            "regicide", "stan_slayer", "pacifist", "immovable_object",
            "master_rank", "team_sweep", "grand_master",
            // v1.30 expansion (item 5, revised July 12)
            "flawless", "bullet_hell", "spray_and_pray", "demolitionist",
            "controlled_burst", "field_medic", "god_build", "double_nova",
            "lumberjack", "pristine_perfection", "silent_drill", "double_glass",
            "sustained_power", "deep_end", "clutch", "collector",
            "grounded", "instinct", "rising_star", "on_fire", "unstoppable",
            "immortal", "casual_century", "casual_conqueror", "touch_grass",
            "twins",   // July 21: was missing — admin grant couldn't select it
        };

        public static void OpenAdminPrompt(string mode)
        {
            adminPromptMode = mode ?? "";
            adminInputA = "";
            adminInputB = mode == "grant" ? ADMIN_ACHIEVEMENT_KEYS[0] : "";
            adminPromptOpen = true;
        }

        // Generic yes/no confirm modal, used by the admin recent-series resolve/reverse
        // buttons so a destructive ranked action can't be a single misclick.
        private static bool confirmOpen = false;
        private static string confirmMessage = "";
        private static Action confirmOnYes = null;

        public static void OpenConfirm(string message, Action onYes)
        {
            confirmMessage = message ?? "Are you sure?";
            confirmOnYes = onYes;
            confirmOpen = true;
        }

        /// <summary>Sept 7 item 1 — read-only views for MailUI and NativeUI's
        /// utility popup: the composer yields under a confirm (contract 7 /
        /// 1-1b); the popup's backdrop self-vetoes while a prompt is up.</summary>
        public static bool ConfirmOpen => confirmOpen;
        public static bool PromptOpen => confirmOpen || playerSearchOpen;
        /// <summary>MailUI.OnPopupClosed: the resets DrawConfirm / DrawPlayerSearch
        /// perform when the page is not open, callable. The callback reference
        /// is nulled with the flag, so a cancelled prompt cannot fire later.</summary>
        public static void CancelPrompts()
        {
            // Item 13: the artist picker (the settings page's dropdowns) is a
            // prompt of this set too, and its callback is nulled with its flag.
            Keybinds.CancelCapture("prompts cancelled");   // item 17: first, like ConsumePromptEscape
            artistPickerOpen = false; artistPickerOnPick = null;
            confirmOpen = false; confirmOnYes = null;
            playerSearchOpen = false; playerSearchOnPick = null;
        }
        /// <summary>The surfaces standing over the open page now, one bit each, for
        /// the one Escape rule (OverlayRules.EscapeCloses).</summary>
        private static EscapeTarget EscapeOpen()
        {
            return Esc(SessionReportView.Active, EscapeTarget.SessionReport)
                 | Esc(MailUI.ModalOpen, EscapeTarget.MailReport)
                 | Esc(Keybinds.KeybindCaptureActive, EscapeTarget.Capture)
                 | Esc(artistPickerOpen, EscapeTarget.ArtistPicker)
                 | Esc(confirmOpen, EscapeTarget.Confirm)
                 | Esc(playerSearchOpen, EscapeTarget.PlayerSearch)
                 | Esc(artistPromptOpen, EscapeTarget.ArtistInput)
                 | Esc(BanAdminUI.AnyOpen, EscapeTarget.BanWindow)
                 | Esc(adminPromptOpen, EscapeTarget.AdminPrompt)
                 | Esc(NativeUI.CustomBetPromptOpen, EscapeTarget.CustomBetPrompt)
                 | Esc(NativeUI.LfpPromptOpen, EscapeTarget.LfpPrompt)
                 | Esc(logViewerOpen, EscapeTarget.LogViewer)
                 | Esc(cosTestOpen, EscapeTarget.CosmeticTest)
                 | Esc(cosReviewOpen, EscapeTarget.CosmeticReview)
                 | Esc(cosReleaseOpen, EscapeTarget.ReleaseQueue)
                 | Esc(flagEvidenceOpen, EscapeTarget.FlagEvidence)
                 | Esc(bugAdminOpen, EscapeTarget.BugAdminViewer)
                 | Esc(PlayerReportUI.ViewerOpen, EscapeTarget.ReportViewer)
                 | Esc(PlayerReportUI.FormOpen, EscapeTarget.ReportForm)
                 | Esc(bugModalOpen, EscapeTarget.BugReport)
                 | Esc(chatInputOpen, EscapeTarget.ChatInput)
                 | Esc(quickChatOpen, EscapeTarget.QuickChat)
                 | Esc(danceWheelOpen, EscapeTarget.DanceWheel)
                 | Esc(NativeUI.LangPromptOpen, EscapeTarget.LangPrompt)
                 | Esc(NativeUI.CardPreviewOpen, EscapeTarget.CardPreview)
                 | Esc(NativeUI.InfoPopupOpen, EscapeTarget.InfoPopup)
                 | Esc(NativeUI.PickerOpen, EscapeTarget.ListPicker)
                 | Esc(NativeUI.TournBetsPopupOpen, EscapeTarget.TournBetsPopup)
                 | Esc(NativeUI.RecentTournPopupOpen, EscapeTarget.RecentTournPopup)
                 | Esc(NativeUI.UtilityPopupOpen, EscapeTarget.UtilityPopup)
                 | Esc(PlayerCardsUI.CardPopupOpen, EscapeTarget.BinderCard)              // FIX 1 M4
                 | Esc(PlayerCardsUI.ConfirmOpen, EscapeTarget.BinderConfirm)
                 | Esc(PlayerCardsUI.PlayerListOwnsInput, EscapeTarget.BinderPlayerList)
                 | Esc(ProfileCard.IsPinned, EscapeTarget.ProfileCard);
        }

        private static EscapeTarget Esc(bool open, EscapeTarget one)
        {
            return open ? one : EscapeTarget.None;
        }

        /// <summary>NativeUI.Tick, every Escape while the page is open: the one rule
        /// (OverlayRules.EscapeCloses) names the topmost surface over the page and
        /// it closes alone (a step of the admin report viewer); true when a surface
        /// took the press, false when none stands and the page closes. Runs in
        /// Update, before the IMGUI draw would see the same press; every IMGUI
        /// Escape branch of these surfaces does nothing in that frame
        /// (OverlayInputGate.EscapeConsumedThisFrame).</summary>
        public static bool ConsumePromptEscape()
        {
            // Item 13: the picker is backdrop-less IMGUI and so topmost by
            // definition; without its clause the page closed under an open dropdown.
            // Item 17: an armed keybind capture - Escape cancels it and the page stays.
            // CLIENT-FOLD-4-FIX1 F5: one rule decides (OverlayRules.EscapeCloses); a
            // text input and the Bans page's two windows close alone too.
            // M5 (CLIENT-FOLD-4-FIX2): every surface over the page is in the same
            // rule: the session report, the utility popup and its report modal,
            // the pinned profile card (each once a branch of Tick of its own), the
            // player report form, the admin report viewer, the admin windows, the
            // prompts, the chat box, the two wheels and the overlay canvas's popups (the
            // language prompt, the card preview, the info popup, the list picker, the
            // tournament bets and recent tournaments). The page closes on the press
            // that no surface takes.
            switch (OverlayRules.EscapeCloses(EscapeOpen()))
            {
                case EscapeTarget.SessionReport: SessionReportView.Close(); return true;
                case EscapeTarget.MailReport: return MailUI.ConsumeEscape();
                case EscapeTarget.Capture: Keybinds.CancelCapture("escape"); return true;
                case EscapeTarget.ArtistPicker: artistPickerOpen = false; artistPickerOnPick = null; return true;
                case EscapeTarget.Confirm: confirmOpen = false; confirmOnYes = null; return true;
                case EscapeTarget.PlayerSearch: playerSearchOpen = false; playerSearchOnPick = null; return true;
                case EscapeTarget.ArtistInput: artistPromptOpen = false; artistPromptOnSubmit = null; return true;
                case EscapeTarget.BanWindow: BanAdminUI.CloseWindows(); return true;
                case EscapeTarget.AdminPrompt: adminPromptOpen = false; return true;
                case EscapeTarget.CustomBetPrompt: NativeUI.CancelCustomBet(); return true;
                case EscapeTarget.LfpPrompt: NativeUI.CancelLfpPing(); return true;
                case EscapeTarget.LogViewer: logViewerOpen = false; return true;
                case EscapeTarget.CosmeticTest: CloseCosmeticTestPreview(false); return true;
                case EscapeTarget.CosmeticReview: CloseCosmeticReview(); return true;
                case EscapeTarget.ReleaseQueue: cosReleaseOpen = false; return true;
                case EscapeTarget.FlagEvidence: CloseFlagEvidence(); return true;
                case EscapeTarget.BugAdminViewer: bugAdminOpen = false; return true;
                case EscapeTarget.ReportViewer: PlayerReportUI.EscapeStep(); return true;
                case EscapeTarget.ReportForm: PlayerReportUI.CloseForm(); return true;
                case EscapeTarget.BugReport: bugModalOpen = false; return true;
                case EscapeTarget.ChatInput: CloseChatInput(discardDraft: false); return true;
                case EscapeTarget.QuickChat: QcClose(); return true;
                case EscapeTarget.DanceWheel: DwClose(); return true;
                case EscapeTarget.LangPrompt: return true;   // the ask-once prompt is never dismissed without a choice: the press is taken and the page stays
                case EscapeTarget.CardPreview: NativeUI.HideCardPreview(); return true;
                case EscapeTarget.InfoPopup: NativeUI.HideInfoPopup(); return true;
                case EscapeTarget.ListPicker: NativeUI.HidePicker(); return true;
                case EscapeTarget.TournBetsPopup: NativeUI.HideTournamentBetsPopup(); return true;
                case EscapeTarget.RecentTournPopup: NativeUI.HideRecentTournamentsPopup(); return true;
                case EscapeTarget.UtilityPopup: NativeUI.CloseUtilityPopup(); return true;
                case EscapeTarget.BinderCard: PlayerCardsUI.HideCardPopup(); return true;   // FIX 1 M4: the card alone, the binder stays
                case EscapeTarget.BinderConfirm: PlayerCardsUI.CloseConfirmView(); return true;
                case EscapeTarget.BinderPlayerList: PlayerCardsUI.ClosePlayerList(); return true;
                case EscapeTarget.ProfileCard: return ProfileCard.ConsumeEscape();
            }
            return false;
        }

        private static void DrawConfirm()
        {
            if (!confirmOpen) return;
            if (!NativeUI.IsOpen) { confirmOpen = false; confirmOnYes = null; return; }
            var ev = Event.current;
            bool yes = false, no = false;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame) { no = true; ev.Use(); }
            if (adminLabelStyle == null) adminLabelStyle = new GUIStyle(GUI.skin.label) { fontSize = 14 };

            float w = 540, h = 170;
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(x - 8, y - 8, w + 16, h + 16),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, PageBackdropRules.Opaque), 0, 0);
            GUI.Label(new Rect(x + 12, y + 10, w - 24, 26), I18n.Tr("Confirm"),
                new GUIStyle(adminLabelStyle) { fontSize = 17, fontStyle = FontStyle.Bold });
            GUI.Label(new Rect(x + 12, y + 42, w - 24, 70), confirmMessage,
                new GUIStyle(adminLabelStyle) { fontSize = 14, wordWrap = true });
            if (GUI.Button(new Rect(x + 12, y + h - 40, 120, 30), I18n.Tr("Cancel"))) no = true;
            if (GUI.Button(new Rect(x + w - 132, y + h - 40, 120, 30), I18n.Tr("Confirm"))) yes = true;

            if (no) { confirmOpen = false; confirmOnYes = null; return; }
            if (yes)
            {
                var cb = confirmOnYes;
                confirmOpen = false; confirmOnYes = null;
                try { cb?.Invoke(); } catch (Exception ex) { Plugin.Log.LogWarning($"[ADMIN] confirm action: {ex.Message}"); }
            }
        }

        // ── Artist input modal (v1.30) ─────────────────────────
        // Generic one-field prompt used by the Artist tab (set price / set
        // stock / gift / block). Mirrors the admin prompt's IMGUI pattern:
        // Escape cancels, Submit invokes the callback with the field text.
        private static bool artistPromptOpen = false;
        private static string artistPromptTitle = "", artistPromptLabel = "", artistPromptValue = "";
        private static Action<string> artistPromptOnSubmit = null;

        public static void OpenArtistInput(string title, string label, string initial, Action<string> onSubmit)
        {
            artistPromptTitle = title ?? "Artist action";
            artistPromptLabel = label ?? "Value";
            artistPromptValue = initial ?? "";
            artistPromptOnSubmit = onSubmit;
            artistPromptOpen = true;
        }

        public static bool ArtistPromptOpen => artistPromptOpen || artistPickerOpen || playerSearchOpen
                                            || cosTestOpen || cosReviewOpen;

        // ── Artist picker modal (July 12 item 3; list form per bug batch item 5) ──
        // Lists the full artist roster so admins assign/revoke without typing steam
        // ids. Click a row to select, then confirm with the action button. onPick
        // receives the steam id ("" = clear/house item, assignment mode only).
        private static bool artistPickerOpen = false;
        private static string artistPickerTitle = "";
        private static string[] artistPickerNames = null;
        private static string[] artistPickerIds = null;
        private static int artistPickerIdx = 0;
        private static string artistPickerNoun = "artist";
        private static Action<string> artistPickerOnPick = null;
        private static string artistPickerAction = "Assign";
        private static bool artistPickerShowClear = true;
        private static bool artistPickerShowIds = true;
        private static Vector2 artistPickerScroll = Vector2.zero;
        private static GUIStyle pickerRowStyle;

        /// <param name="itemNoun">What the rows ARE. The picker is reused for
        /// artists, translators and languages, so the count line must not say
        /// "artists" for a language list (Codex review). Pass "" to omit it.</param>
        /// <param name="selectedId">Pre-selects the current value, so pressing
        /// the action button without clicking a row keeps what you already had
        /// instead of silently choosing the first row.</param>
        /// <param name="showIds">Item 13: false hides the grey id beside each
        /// row (the settings page's dropdowns, whose ids are storage values such
        /// as MDY, not something a player picks by).</param>
        public static void OpenArtistPicker(string title, string[] names, string[] ids, Action<string> onPick,
                                            string actionLabel = "Assign", bool showClear = true,
                                            string itemNoun = "artist", string selectedId = null,
                                            bool showIds = true)
        {
            if (names == null || ids == null || names.Length == 0 || names.Length != ids.Length) return;
            artistPickerTitle = title ?? "Pick an artist";
            artistPickerNames = names;
            artistPickerIds = ids;
            artistPickerNoun = itemNoun ?? "";
            artistPickerIdx = 0;
            if (!string.IsNullOrEmpty(selectedId))
                for (int i = 0; i < ids.Length; i++)
                    if (ids[i] == selectedId) { artistPickerIdx = i; break; }
            artistPickerOnPick = onPick;
            artistPickerAction = string.IsNullOrEmpty(actionLabel) ? "Assign" : actionLabel;
            artistPickerShowClear = showClear;
            artistPickerShowIds = showIds;
            artistPickerScroll = Vector2.zero;
            artistPickerOpen = true;
        }

        private static void DrawArtistPicker()
        {
            if (!artistPickerOpen) return;
            if (!NativeUI.IsOpen) { artistPickerOpen = false; artistPickerOnPick = null; return; }
            var ev = Event.current;
            bool cancel = false;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame) { cancel = true; ev.Use(); }
            if (adminLabelStyle == null) adminLabelStyle = new GUIStyle(GUI.skin.label) { fontSize = 14 };
            if (pickerRowStyle == null)
                pickerRowStyle = new GUIStyle(GUI.skin.button)
                { fontSize = 14, fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleLeft, richText = true };

            int n = artistPickerNames.Length;
            artistPickerIdx = Mathf.Clamp(artistPickerIdx, 0, n - 1);
            float rowH = 32f;
            float listH = Mathf.Min(n * rowH + 4f, 330f);
            float w = 540, h = 118f + listH;
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(x - 8, y - 8, w + 16, h + 16),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, PageBackdropRules.Opaque), 0, 0);
            string countNote = string.IsNullOrEmpty(artistPickerNoun) ? ""
                : $"  <color=#999>({n} {artistPickerNoun}{(n == 1 ? "" : "s")})</color>";
            GUI.Label(new Rect(x + 12, y + 10, w - 24, 26), $"{artistPickerTitle}{countNote}",
                new GUIStyle(adminLabelStyle) { fontSize = 17, fontStyle = FontStyle.Bold, richText = true });

            artistPickerScroll = GUI.BeginScrollView(new Rect(x + 12, y + 44, w - 24, listH),
                artistPickerScroll, new Rect(0, 0, w - 45, n * rowH));
            for (int i = 0; i < n; i++)
            {
                bool sel = (i == artistPickerIdx);
                if (sel)
                    GUI.DrawTexture(new Rect(0, i * rowH, w - 45, rowH - 2), Texture2D.whiteTexture,
                        ScaleMode.StretchToFill, true, 0, new Color(0.25f, 0.45f, 0.25f, 0.85f), 0, 0);
                string line = artistPickerShowIds
                    ? $"{(sel ? "> " : "")}{artistPickerNames[i]}   <color=#888><size=11>{artistPickerIds[i]}</size></color>"
                    : $"{(sel ? "> " : "")}{artistPickerNames[i]}";
                if (GUI.Button(new Rect(0, i * rowH, w - 45, rowH - 2), line, pickerRowStyle))
                    artistPickerIdx = i;
            }
            GUI.EndScrollView();

            if (GUI.Button(new Rect(x + 12, y + h - 40, 110, 30), "Cancel")) cancel = true;
            if (artistPickerShowClear &&
                GUI.Button(new Rect(x + (w - 130) / 2f, y + h - 40, 130, 30), "Clear (house)"))
            {
                var cb = artistPickerOnPick;
                artistPickerOpen = false; artistPickerOnPick = null;
                try { cb?.Invoke(""); } catch (Exception ex) { Plugin.Log.LogWarning($"[ARTIST] picker clear: {ex.Message}"); }
                return;
            }
            if (GUI.Button(new Rect(x + w - 122, y + h - 40, 110, 30), artistPickerAction))
            {
                var cb = artistPickerOnPick;
                string picked = artistPickerIds[artistPickerIdx];
                artistPickerOpen = false; artistPickerOnPick = null;
                try { cb?.Invoke(picked); } catch (Exception ex) { Plugin.Log.LogWarning($"[ARTIST] picker pick: {ex.Message}"); }
                return;
            }
            if (cancel) { artistPickerOpen = false; artistPickerOnPick = null; }
        }

        // ── Player search modal (bug batch item 8) ──────────────────────
        // Search players by steam display name; each result shows the CURRENT elo
        // beside the name so a rename-imposter can't pass as the real player.
        // onPick receives (steam_id, display_name).
        private static bool playerSearchOpen = false;
        private static string playerSearchTitle = "";
        private static string playerSearchQuery = "", playerSearchPrevQuery = "";
        private static string playerSearchLastFetched = null;
        private static float playerSearchTypedAt = 0f;
        private static bool playerSearchBusy = false;
        private static string playerSearchStatus = "";
        private static List<ApiClient.PlayerSearchResult> playerSearchResults = new List<ApiClient.PlayerSearchResult>();
        private static Action<string, string> playerSearchOnPick = null;

        public static void OpenPlayerSearch(string title, Action<string, string> onPick)
        {
            playerSearchTitle = title ?? "Find a player";
            playerSearchQuery = ""; playerSearchPrevQuery = "";
            playerSearchLastFetched = null;
            playerSearchBusy = false;
            playerSearchStatus = "Type at least 2 letters of the player's name.";
            playerSearchResults.Clear();
            playerSearchOnPick = onPick;
            playerSearchOpen = true;
        }

        private static void DrawPlayerSearch()
        {
            if (!playerSearchOpen) return;
            if (!NativeUI.IsOpen) { playerSearchOpen = false; playerSearchOnPick = null; return; }
            // Board row 30b: under an open session report the search modal stands
            // down (it stays open and comes back when the report closes).
            if (!SessionReportRules.PageElementMayDraw(NativeUI.IsOpen, playerSearchOpen, SessionReportView.Active)) return;
            var ev = Event.current;
            bool cancel = false;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame) { cancel = true; ev.Use(); }
            if (adminFieldStyle == null) adminFieldStyle = new GUIStyle(GUI.skin.textField) { fontSize = 15 };
            if (adminLabelStyle == null) adminLabelStyle = new GUIStyle(GUI.skin.label) { fontSize = 14 };
            if (pickerRowStyle == null)
                pickerRowStyle = new GUIStyle(GUI.skin.button)
                { fontSize = 14, fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleLeft, richText = true };

            int n = playerSearchResults.Count;
            float rowH = 32f;
            float listH = Mathf.Max(64f, Mathf.Min(n * rowH + 4f, 8 * rowH));
            float w = 560, h = 158f + listH;
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(x - 8, y - 8, w + 16, h + 16),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, PageBackdropRules.Opaque), 0, 0);
            GUI.Label(new Rect(x + 12, y + 10, w - 24, 26), playerSearchTitle,
                new GUIStyle(adminLabelStyle) { fontSize = 17, fontStyle = FontStyle.Bold });
            GUI.Label(new Rect(x + 12, y + 40, w - 24, 20), "Steam name", adminLabelStyle);
            playerSearchQuery = GUI.TextField(new Rect(x + 12, y + 62, w - 24, 28), playerSearchQuery ?? "", adminFieldStyle);
            if (playerSearchQuery != playerSearchPrevQuery)
            {
                playerSearchPrevQuery = playerSearchQuery;
                playerSearchTypedAt = Time.unscaledTime;
            }

            // Debounced auto-search: 0.35s after the last keystroke, once per query.
            // Repaint-gated so IMGUI's multiple per-frame passes can't double-fire.
            string q = (playerSearchQuery ?? "").Trim();
            if (ev != null && ev.type == EventType.Repaint && !playerSearchBusy
                && q.Length >= 2 && q != playerSearchLastFetched
                && Time.unscaledTime - playerSearchTypedAt > 0.35f)
            {
                playerSearchBusy = true;
                playerSearchStatus = "Searching...";
                string sent = q;
                ApiClient.SearchPlayers(sent, (ok, list) =>
                {
                    playerSearchBusy = false;
                    if (!playerSearchOpen) return;
                    playerSearchLastFetched = sent;
                    if (ok)
                    {
                        playerSearchResults = list ?? new List<ApiClient.PlayerSearchResult>();
                        playerSearchStatus = playerSearchResults.Count == 0
                            ? "No players match."
                            : "Click a player. The elo beside the name is live - an imposter with a copied name won't have their rating.";
                    }
                    else playerSearchStatus = "Search failed - server unreachable?";
                });
            }

            GUI.Label(new Rect(x + 12, y + 92, w - 24, 20), playerSearchStatus,
                new GUIStyle(adminLabelStyle) { fontSize = 12, wordWrap = false });

            float listY = y + 114;
            for (int i = 0; i < n && i < 8; i++)
            {
                var r = playerSearchResults[i];
                string line = $"{r.display_name}   <color=#FFD75E>{r.rating} elo</color>   <color=#777><size=11>{r.steam_id}</size></color>";
                if (GUI.Button(new Rect(x + 12, listY + i * rowH, w - 24, rowH - 2), line, pickerRowStyle))
                {
                    var cb = playerSearchOnPick;
                    string sid = r.steam_id, sname = r.display_name;
                    playerSearchOpen = false; playerSearchOnPick = null;
                    try { cb?.Invoke(sid, sname); }
                    catch (Exception ex) { Plugin.Log.LogWarning($"[SEARCH] pick: {ex.Message}"); }
                    return;
                }
            }

            if (GUI.Button(new Rect(x + 12, y + h - 40, 110, 30), "Cancel")) cancel = true;
            if (cancel) { playerSearchOpen = false; playerSearchOnPick = null; }
        }

        // ── Cosmetic review modal (July 12 round 3, item 2) ──────────────
        // Admin queue for artist-submitted cosmetics: real art preview (decoded
        // from the server's base64), Approve mints the shop row (born out of
        // stock), Deny asks for a note the artist will see.
        // Artist-side scale preview. A 512px canvas does not equal one player
        // body: with the game's 100 PPU sprite and 0.16 item-parent scale, the
        // body is approximately 662.5 source pixels across at render scale 1.
        // The fixed orange circle below is the body; the submitted canvas grows
        // around it exactly as the in-game render scale changes.
        private static bool cosTestOpen = false;
        private static Texture2D cosTestTex = null;
        private static string cosTestName = "", cosTestSlot = "";
        private static float cosTestScale = 1.30f;
        private static Vector2 cosTestOffset = Vector2.zero;
        // The offset the item CAME IN with — what Submit sends back out,
        // regardless of any preview dragging (item 5: drags are never saved).
        private static Vector2 cosTestInitialOffset = Vector2.zero;
        private static bool cosTestDragging = false;
        private static Vector2 cosTestLastMouse = Vector2.zero;
        private static string cosTestSubmitLabel = "Submit";
        private static bool cosTestIsRevision = false;
        private static Action<float, float, float> cosTestOnSubmit = null;
        // Aug 7 item 10: view-only mode (shop body preview). Frames are the
        // SHARED catalog sprites — never destroyed here; only cosTestTex (our
        // own decode) is owned by this modal.
        private static bool cosTestViewOnly = false;
        private static Sprite[] cosTestFrames = null;
        private static float cosTestFps = 2.5f;
        // Aug 7 item 8: animated ARTIST upload preview — these textures are
        // OURS (decoded from the artist's files) and are destroyed on close;
        // fps is artist-editable via a slider and rides the submit callback.
        private static Texture2D[] cosTestOwnedFrames = null;
        private static float cosTestFpsEdit = 2.5f;
        private static Action<float, float, float, float> cosTestOnSubmitAnim = null;
        private const float COS_BODY_SOURCE_PX = 662.5f;
        // CharacterItem.offset is expressed before the face-parent's 0.16
        // scale. A 1.06-world-unit body is therefore about 6.625 local units.
        private const float COS_BODY_LOCAL_DIAMETER = 6.625f;
        private static readonly Color COS_BODY_ORANGE = new Color(0.96f, 0.55f, 0.23f, 0.82f);

        public static void OpenCosmeticTestPreview(byte[] pngBytes, string name, string slot,
            Action<float, float, float> onSubmit, float initialScale = 1.30f,
            float initialOffsetX = 0f, float initialOffsetY = 0f,
            string submitLabel = "Submit", bool isRevision = false)
        {
            Texture2D tex = null;
            try
            {
                tex = new Texture2D(2, 2, TextureFormat.RGBA32, false);
                if (pngBytes == null || !tex.LoadImage(pngBytes))
                {
                    UnityEngine.Object.Destroy(tex);
                    ShowNotification("Could not open that cosmetic preview.", new Color(1f, 0.45f, 0.4f), 5f);
                    return;
                }
            }
            catch
            {
                try { if (tex != null) UnityEngine.Object.Destroy(tex); } catch { }
                ShowNotification("Could not open that cosmetic preview.", new Color(1f, 0.45f, 0.4f), 5f);
                return;
            }

            CloseCosmeticTestPreview(false);
            // A delayed preview fetch can finish after the artist reopened the
            // selector. The preview owns the next step, so retire that selector
            // explicitly instead of drawing two IMGUI modals on top of each
            // other until the user cancels one.
            artistPickerOpen = false;
            artistPickerOnPick = null;
            cosTestTex = tex;
            cosTestName = name ?? "Cosmetic";
            cosTestSlot = slot ?? "detail";
            cosTestScale = Mathf.Clamp(initialScale, 0.50f, 2.25f);
            // July 26 (Sid item 5) + adversarial-review correction: the DRAG is
            // a preview-only visual aid and is never persisted — the modal
            // submits the item's INITIAL offset back unchanged (see
            // CloseCosmeticTestPreview). New submissions open and submit
            // centered (callers pass 0,0), so new cosmetics spawn centered for
            // player customization; revisions of EXISTING items carry their
            // stored placement through untouched (zeroing them would have
            // recentered Crown/Halo/etc. at the next release — offsets are
            // load-bearing at render time, CustomCosmetics.cs item.offset).
            cosTestInitialOffset = Vector2.ClampMagnitude(
                new Vector2(initialOffsetX, initialOffsetY), 4.50f);
            cosTestOffset = cosTestInitialOffset;
            cosTestDragging = false;
            cosTestSubmitLabel = string.IsNullOrEmpty(submitLabel) ? "Submit" : submitLabel;
            cosTestIsRevision = isRevision;
            cosTestOnSubmit = onSubmit;
            cosTestViewOnly = false;
            cosTestFrames = null;
            DestroyOwnedFrames();
            cosTestOnSubmitAnim = null;
            cosTestOpen = true;
        }

        /// <summary>Aug 7 item 8: animated ARTIST preview — all frames decoded
        /// locally (multi-PNG path), cycling live, with an fps slider whose
        /// value rides the submit callback (scale, offsetX, offsetY, fps).</summary>
        public static void OpenCosmeticAnimTestPreview(List<byte[]> framePngs, string name, string slot,
            Action<float, float, float, float> onSubmit, float initialFps = 2.5f)
        {
            if (framePngs == null || framePngs.Count < 2) return;
            var frames = new Texture2D[framePngs.Count];
            for (int i = 0; i < framePngs.Count; i++)
            {
                var tex = new Texture2D(2, 2, TextureFormat.RGBA32, false);
                if (framePngs[i] == null || !tex.LoadImage(framePngs[i]))
                {
                    try { UnityEngine.Object.Destroy(tex); } catch { }
                    for (int k = 0; k < i; k++) { try { UnityEngine.Object.Destroy(frames[k]); } catch { } }
                    ShowNotification("Could not decode one of the animation frames.", new Color(1f, 0.45f, 0.4f), 5f);
                    return;
                }
                frames[i] = tex;
            }
            // Reuse the static open for all the shared state (it clears any
            // previous animated state), then layer the animation on top. The
            // static path already decoded frame 1 into cosTestTex; the owned
            // array is the cycling source and is destroyed on close.
            OpenCosmeticTestPreview(framePngs[0], name, slot, null);
            if (!cosTestOpen)
            {
                foreach (var f in frames) { try { UnityEngine.Object.Destroy(f); } catch { } }
                return;
            }
            cosTestOwnedFrames = frames;
            cosTestFpsEdit = Mathf.Clamp(initialFps, 0.5f, 15f);
            cosTestOnSubmitAnim = onSubmit;
        }

        private static void DestroyOwnedFrames()
        {
            if (cosTestOwnedFrames == null) return;
            foreach (var f in cosTestOwnedFrames)
            {
                if (f == null || ReferenceEquals(f, cosTestTex)) continue;  // cosTestTex has its own Destroy
                try { UnityEngine.Object.Destroy(f); } catch { }
            }
            cosTestOwnedFrames = null;
        }

        /// <summary>Aug 7 item 10: view-only body preview for any BUNDLED
        /// catalog cosmetic (shop browsing — "see it on the body before you
        /// buy"). Reuses the artist modal wholesale: same body-circle renderer,
        /// same input gating (cosTestOpen is already in the anyModal set), with
        /// the editing chrome hidden. Placement comes from the COMPILED catalog
        /// via TryGetPublishedPlacement — the shipped values, never the
        /// server's mutable proposal columns (#164/#165).</summary>
        public static void OpenCosmeticBodyPreview(string sku, string displayName)
        {
            try
            {
                if (!CustomCosmetics.TryGetPublishedPlacement(sku, out string slot, out float scale,
                        out Vector2 off, out byte[] png) || png == null)
                {
                    // GitHub installs can be mid-bootstrap (cosmetics.zip
                    // download in flight) — degrade like the Home fill does.
                    ShowNotification("Preview art isn't downloaded yet - try again in a minute.",
                        new Color(1f, 0.75f, 0.4f), 5f);
                    return;
                }
                OpenCosmeticTestPreview(png, displayName, slot, null, scale, off.x, off.y, "Close");
                if (!cosTestOpen) return;   // decode failed; the notification already fired
                cosTestViewOnly = true;
                var frames = CustomCosmetics.GetShopFrames(sku, out float fps);
                // Honor the player's animation toggle (a frozen preview is the
                // "Animated Cosmetics: OFF" contract, not a bug).
                if (frames != null && frames.Length > 1 && fps > 0f
                    && (Plugin.AnimatedCosmetics == null || Plugin.AnimatedCosmetics.Value))
                {
                    cosTestFrames = frames;
                    cosTestFps = fps;
                }
            }
            catch (Exception ex) { Plugin.Log.LogWarning($"[SHOP] body preview: {ex.Message}"); }
        }

        private static void CloseCosmeticTestPreview(bool submit)
        {
            var cb = submit ? cosTestOnSubmit : null;
            var cbAnim = submit ? cosTestOnSubmitAnim : null;
            float fpsOut = Mathf.Clamp(cosTestFpsEdit, 0.5f, 15f);
            float scale = Mathf.Clamp(cosTestScale, 0.50f, 2.25f);
            cosTestOpen = false;
            cosTestDragging = false;
            cosTestOnSubmit = null;
            cosTestOnSubmitAnim = null;
            cosTestViewOnly = false;
            cosTestFrames = null;   // shared catalog sprites — do NOT destroy
            DestroyOwnedFrames();   // artist-upload frame decodes — OURS
            try { if (cosTestTex != null) UnityEngine.Object.Destroy(cosTestTex); } catch { }
            cosTestTex = null;
            cosTestName = "";
            cosTestSlot = "";
            cosTestOffset = Vector2.zero;
            Vector2 initialOffset = cosTestInitialOffset;
            cosTestInitialOffset = Vector2.zero;
            if (cb != null)
            {
                // The drag is a visual aid only (Sid item 5): submit the
                // INITIAL offset unchanged. New submissions came in at 0,0 and
                // stay centered; placement revisions of shipped items keep
                // their load-bearing stored offset. Scale is the only number
                // the modal actually edits.
                try { cb(scale, initialOffset.x, initialOffset.y); }
                catch (Exception ex) { Plugin.Log.LogWarning("[COSMETIC] preview submit: " + ex.GetType().Name); }
            }
            if (cbAnim != null)
            {
                // Animated submit: same placement contract + the edited fps.
                try { cbAnim(scale, initialOffset.x, initialOffset.y, fpsOut); }
                catch (Exception ex) { Plugin.Log.LogWarning("[COSMETIC] anim preview submit: " + ex.GetType().Name); }
            }
        }

        private static void DrawRectOutline(Rect r, Color color, float thickness = 1f)
        {
            GUI.DrawTexture(new Rect(r.x, r.y, r.width, thickness), Texture2D.whiteTexture,
                ScaleMode.StretchToFill, true, 0, color, 0, 0);
            GUI.DrawTexture(new Rect(r.x, r.yMax - thickness, r.width, thickness), Texture2D.whiteTexture,
                ScaleMode.StretchToFill, true, 0, color, 0, 0);
            GUI.DrawTexture(new Rect(r.x, r.y, thickness, r.height), Texture2D.whiteTexture,
                ScaleMode.StretchToFill, true, 0, color, 0, 0);
            GUI.DrawTexture(new Rect(r.xMax - thickness, r.y, thickness, r.height), Texture2D.whiteTexture,
                ScaleMode.StretchToFill, true, 0, color, 0, 0);
        }

        private static void DrawCosmeticScalePreview(
            Rect bounds, Texture2D tex, float scale, Vector2 offset)
        {
            GUI.DrawTexture(bounds, Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0,
                new Color(0.16f, 0.17f, 0.20f, 1f), 0, 4);

            float bodyD = bounds.width * 0.50f;
            Rect body = new Rect(bounds.center.x - bodyD / 2f, bounds.center.y - bodyD / 2f, bodyD, bodyD);
            GUI.DrawTexture(body, Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0,
                COS_BODY_ORANGE, 0, bodyD / 2f);

            float canvasD = bodyD * (512f / COS_BODY_SOURCE_PX) * Mathf.Clamp(scale, 0.50f, 2.25f);
            float pixelsPerOffsetUnit = bodyD / COS_BODY_LOCAL_DIAMETER;
            Vector2 center = new Vector2(
                bounds.center.x + offset.x * pixelsPerOffsetUnit,
                bounds.center.y - offset.y * pixelsPerOffsetUnit);
            Rect canvas = new Rect(center.x - canvasD / 2f, center.y - canvasD / 2f,
                                   canvasD, canvasD);
            DrawRectOutline(canvas, new Color(1f, 1f, 1f, 0.55f), 1f);
            if (tex != null) GUI.DrawTexture(canvas, tex, ScaleMode.ScaleToFit, true);
        }

        private static void HandleCosmeticPlacementDrag(
            Rect bounds, ref Vector2 offset, ref bool dragging, ref Vector2 lastMouse)
        {
            var ev = Event.current;
            if (ev == null) return;
            if (ev.type == EventType.MouseDown && ev.button == 0 && bounds.Contains(ev.mousePosition))
            {
                dragging = true;
                lastMouse = ev.mousePosition;
                ev.Use();
                return;
            }
            if (ev.type == EventType.MouseDrag && ev.button == 0 && dragging)
            {
                float bodyD = bounds.width * 0.50f;
                float unitsPerPixel = COS_BODY_LOCAL_DIAMETER / Mathf.Max(1f, bodyD);
                Vector2 delta = ev.mousePosition - lastMouse;
                offset += new Vector2(delta.x * unitsPerPixel, -delta.y * unitsPerPixel);
                offset = Vector2.ClampMagnitude(offset, 4.50f);
                lastMouse = ev.mousePosition;
                ev.Use();
                return;
            }
            if (ev.type == EventType.MouseUp && ev.button == 0 && dragging)
            {
                dragging = false;
                ev.Use();
            }
        }

        private static void DrawCosmeticTestPreview()
        {
            if (!cosTestOpen) return;
            if (!NativeUI.IsOpen) { CloseCosmeticTestPreview(false); return; }
            var ev = Event.current;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            { ev.Use(); CloseCosmeticTestPreview(false); return; }
            if (adminLabelStyle == null) adminLabelStyle = new GUIStyle(GUI.skin.label) { fontSize = 14 };

            float w = Mathf.Min(760f, Mathf.Max(500f, Screen.width - 24f));
            float h = Mathf.Min(560f, Mathf.Max(450f, Screen.height - 24f));
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(x - 8, y - 8, w + 16, h + 16),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0,
                new Color(0, 0, 0, PageBackdropRules.Opaque), 0, 0);
            GUI.Label(new Rect(x + 12, y + 10, w - 24, 26),
                $"Placement preview: '{cosTestName}' ({cosTestSlot})",
                new GUIStyle(adminLabelStyle) { fontSize = 17, fontStyle = FontStyle.Bold });
            GUI.Label(new Rect(x + 12, y + 40, w - 24, 38),
                cosTestViewOnly
                    ? "Orange circle = player body, shown at this item's shipped scale and position. Drag the art to peek around - nothing is saved."
                    : "Orange circle = player body. Drag to preview positions (visual aid only - position is never saved; items spawn centered and players drag them in the character editor). White square = your 512x512 canvas.",
                new GUIStyle(adminLabelStyle) { fontSize = 12, wordWrap = true });

            float previewSize = Mathf.Min(h - 142f, w - 330f);
            previewSize = Mathf.Clamp(previewSize, 300f, 414f);
            Rect preview = new Rect(x + 12, y + 80, previewSize, previewSize);
            // Aug 7 item 10: animated catalog items cycle in view-only mode
            // (IMGUI repaints continuously, so this is free).
            Texture2D drawTex = cosTestTex;
            if (cosTestViewOnly && cosTestFrames != null && cosTestFrames.Length > 1 && cosTestFps > 0f)
            {
                int fi = (int)(Time.unscaledTime * cosTestFps) % cosTestFrames.Length;
                var ft = cosTestFrames[fi] != null ? cosTestFrames[fi].texture : null;
                if (ft != null) drawTex = ft;
            }
            // Aug 7 item 8: artist animated upload — cycle the OWNED frames at
            // the fps the slider currently holds, so the artist sees exactly
            // what they are submitting.
            else if (cosTestOwnedFrames != null && cosTestOwnedFrames.Length > 1)
            {
                int fi = (int)(Time.unscaledTime * Mathf.Max(0.5f, cosTestFpsEdit)) % cosTestOwnedFrames.Length;
                if (cosTestOwnedFrames[fi] != null) drawTex = cosTestOwnedFrames[fi];
            }
            DrawCosmeticScalePreview(preview, drawTex, cosTestScale, cosTestOffset);
            HandleCosmeticPlacementDrag(
                preview, ref cosTestOffset, ref cosTestDragging, ref cosTestLastMouse);

            float rx = preview.xMax + 18f;
            float rw = x + w - 12f - rx;
            if (cosTestViewOnly)
            {
                // Buyer-facing chrome only: no slider/presets/submit copy — the
                // artist controls would read as editable (and 403 for
                // non-artists on submit).
                GUI.Label(new Rect(rx, y + 84, rw, 24), $"Render scale: {cosTestScale:F2}x",
                    new GUIStyle(adminLabelStyle) { fontSize = 16, fontStyle = FontStyle.Bold });
                GUI.Label(new Rect(rx, y + 112, rw, 76),
                    "This is exactly how the item renders on a player in-game.",
                    new GUIStyle(adminLabelStyle) { fontSize = 12, wordWrap = true });
                if (cosTestFrames != null && cosTestFrames.Length > 1)
                    GUI.Label(new Rect(rx, y + 192, rw, 22),
                        $"Animated - {cosTestFrames.Length} frames @ {cosTestFps:0.#} fps", adminLabelStyle);
                if (GUI.Button(new Rect(x + w - 152, y + h - 42, 140, 30), "Close"))
                { CloseCosmeticTestPreview(false); return; }
                return;
            }
            GUI.Label(new Rect(rx, y + 84, rw, 24), $"Render scale: {cosTestScale:F2}x",
                new GUIStyle(adminLabelStyle) { fontSize = 16, fontStyle = FontStyle.Bold });
            int bodyPx = Mathf.RoundToInt(COS_BODY_SOURCE_PX / cosTestScale);
            GUI.Label(new Rect(rx, y + 112, rw, 52),
                $"At this scale, the player body is about {bodyPx}px across in your source image.\n" +
                "Transparent pixels still count toward the 512px canvas.",
                new GUIStyle(adminLabelStyle) { fontSize = 12, wordWrap = true });
            cosTestScale = GUI.HorizontalSlider(new Rect(rx, y + 158, rw, 22),
                cosTestScale, 0.50f, 2.25f);
            cosTestScale = Mathf.Round(cosTestScale * 20f) / 20f;

            if (GUI.Button(new Rect(rx, y + 184, 42, 28), "-")) cosTestScale -= 0.05f;
            if (GUI.Button(new Rect(rx + 50, y + 184, 42, 28), "+")) cosTestScale += 0.05f;
            if (GUI.Button(new Rect(rx + 100, y + 184, Mathf.Max(64f, rw - 100f), 28), "Center"))
                cosTestOffset = Vector2.zero;
            cosTestScale = Mathf.Clamp(cosTestScale, 0.50f, 2.25f);

            GUI.Label(new Rect(rx, y + 218, rw, 22),
                $"Preview offset: {cosTestOffset.x:F2}, {cosTestOffset.y:F2} (not saved)", adminLabelStyle);
            if (cosTestOwnedFrames != null && cosTestOwnedFrames.Length > 1)
            {
                // Aug 7 item 8: the artist sets the animation speed here — it
                // rides the submission. Replaces the scale presets (the slider
                // and +/- still cover scale).
                GUI.Label(new Rect(rx, y + 244, rw, 22),
                    $"Frame rate: {cosTestFpsEdit:0.0} fps  ({cosTestOwnedFrames.Length} frames, "
                    + $"loop {cosTestOwnedFrames.Length / Mathf.Max(0.5f, cosTestFpsEdit):0.0}s)",
                    adminLabelStyle);
                cosTestFpsEdit = GUI.HorizontalSlider(new Rect(rx, y + 270, rw, 22), cosTestFpsEdit, 0.5f, 15f);
                cosTestFpsEdit = Mathf.Round(cosTestFpsEdit * 10f) / 10f;
            }
            else
            {
                GUI.Label(new Rect(rx, y + 244, rw, 22), "Useful scale presets:", adminLabelStyle);
                float bw = (rw - 8f) / 2f;
                if (GUI.Button(new Rect(rx, y + 268, bw, 28), "1.00  compact")) cosTestScale = 1.00f;
                if (GUI.Button(new Rect(rx + bw + 8, y + 268, bw, 28), "1.30  body")) cosTestScale = 1.30f;
                if (GUI.Button(new Rect(rx, y + 302, bw, 28), "1.70  cape")) cosTestScale = 1.70f;
                if (GUI.Button(new Rect(rx + bw + 8, y + 302, bw, 28), "2.10  wings")) cosTestScale = 2.10f;
            }
            GUI.Label(new Rect(rx, y + 336, rw, 72),
                (cosTestIsRevision
                    ? "Changing scale or placement sends this cosmetic back to admin review. Its last approved placement stays active meanwhile. "
                    : "Scale and placement are part of approval. ")
                + "Badly scaled, obstructive, or misplaced art will be rejected or rescaled/repositioned by an admin.",
                new GUIStyle(adminLabelStyle) { fontSize = 12, wordWrap = true });

            if (GUI.Button(new Rect(x + 12, y + h - 42, 110, 30), "Cancel"))
            { CloseCosmeticTestPreview(false); return; }
            if (GUI.Button(new Rect(x + w - 152, y + h - 42, 140, 30), cosTestSubmitLabel))
            { CloseCosmeticTestPreview(true); return; }
        }

        private static bool cosReviewOpen = false;
        private static List<ApiClient.CosmeticSubmission> cosReviewSubs = null;
        private static int cosReviewIdx = 0;
        private static readonly FlightFlag cosReviewFlight = FlightHost.AdminFlag();   // M3 (FIX2): host, bound and generation
        private static bool cosReviewBusy => cosReviewFlight.On;
        private static string cosReviewStatus = "";
        private static string cosReviewDenialReason = "";
        private static bool cosReviewDragging = false;
        // Local, per-submission preview drag state — visual aid only, never
        // written back to the submission or sent to the server (item 5).
        private static Vector2 cosReviewPreviewOffset = Vector2.zero;
        private static int cosReviewPreviewSubId = -1;
        private static Vector2 cosReviewLastMouse = Vector2.zero;
        private static GUIStyle cosReviewReasonStyle;
        private static readonly Dictionary<int, Texture2D> cosReviewTex = new Dictionary<int, Texture2D>();

        public static bool CosmeticReviewOpen => cosReviewOpen;

        public static void OpenCosmeticReview()
        {
            cosReleaseOpen = false;
            cosReviewOpen = true;
            cosReviewSubs = null;
            cosReviewIdx = 0;
            int crG = cosReviewFlight.Set();
            cosReviewStatus = "Loading pending submissions...";
            cosReviewDenialReason = "";
            cosReviewDragging = false;
            ApiClient.FetchCosmeticSubmissionsAdmin(MatchTracker.LocalSteamId, (ok, list) =>
            {
                cosReviewFlight.Release(crG);
                if (!cosReviewOpen) return;
                if (!ok) { cosReviewStatus = "Fetch failed - are you an admin?"; return; }
                cosReviewSubs = list;
                cosReviewStatus = list.Count == 0 ? "No pending submissions." : "";
            });
        }

        private static void CloseCosmeticReview()
        {
            cosReviewOpen = false;
            foreach (var t in cosReviewTex.Values) { try { if (t != null) UnityEngine.Object.Destroy(t); } catch { } }
            cosReviewTex.Clear();
            // Aug 7 item 8: animation frames too (index 0 aliases the frame-1
            // texture destroyed above — DropCosReviewFrames skips it).
            var animIds = new List<int>(cosReviewFrames.Keys);
            foreach (int id in animIds) DropCosReviewFrames(id);
            cosReviewSubs = null;
            cosReviewDenialReason = "";
            cosReviewDragging = false;
        }

        private static Texture2D CosReviewTexture(ApiClient.CosmeticSubmission s)
        {
            Texture2D t;
            if (cosReviewTex.TryGetValue(s.id, out t)) return t;
            try
            {
                var bytes = Convert.FromBase64String(s.png_base64 ?? "");
                t = new Texture2D(2, 2, TextureFormat.RGBA32, false);
                if (!t.LoadImage(bytes)) { UnityEngine.Object.Destroy(t); t = null; }
            }
            catch { t = null; }
            cosReviewTex[s.id] = t;
            return t;
        }

        private static void RemoveCosReview(int id)
        {
            if (cosReviewSubs == null) return;
            cosReviewSubs.RemoveAll(q => q.id == id);
            Texture2D t;
            if (cosReviewTex.TryGetValue(id, out t)) { try { if (t != null) UnityEngine.Object.Destroy(t); } catch { } cosReviewTex.Remove(id); }
            DropCosReviewFrames(id);
            if (cosReviewSubs.Count == 0) cosReviewStatus = "All reviewed!";
            cosReviewDenialReason = "";
            cosReviewDragging = false;
        }

        // ── Aug 7 item 8: animated review preview ────────────────────────────
        // Frames 2..N are fetched LAZILY per submission (the list response
        // deliberately carries only frame 1) and decoded once; index 0 aliases
        // the frame-1 texture owned by cosReviewTex, so cleanup skips it.
        private static readonly Dictionary<int, Texture2D[]> cosReviewFrames =
            new Dictionary<int, Texture2D[]>();

        private static void DropCosReviewFrames(int id)
        {
            Texture2D[] frames;
            if (!cosReviewFrames.TryGetValue(id, out frames)) return;
            for (int i = 1; i < frames.Length; i++)   // 0 = cosReviewTex's texture
                { try { if (frames[i] != null) UnityEngine.Object.Destroy(frames[i]); } catch { } }
            cosReviewFrames.Remove(id);
        }

        private static Texture2D CosReviewFrameTexture(ApiClient.CosmeticSubmission s, Texture2D frame1)
        {
            if (s == null || s.frame_count <= 1 || frame1 == null) return frame1;
            // Kick the lazy fetch (deduped inside). Codex r1 f11: frames now
            // arrive ONE REQUEST AT A TIME — grow the decoded cycle as each
            // lands instead of waiting for (or ever holding) one giant payload.
            ApiClient.FetchCosmeticFrames(MatchTracker.LocalSteamId, s.id);
            List<string> b64s;
            ApiClient.CachedCosmeticFrames.TryGetValue(s.id, out b64s);
            int avail = b64s != null ? b64s.Count : 0;
            Texture2D[] frames;
            bool have = cosReviewFrames.TryGetValue(s.id, out frames);
            if (!have || frames.Length != avail + 1)
            {
                if (avail == 0) return frame1;
                var next = new Texture2D[avail + 1];
                next[0] = frame1;   // index 0 aliases cosReviewTex's texture
                for (int i = 0; i < avail; i++)
                {
                    // Already-decoded frames carry over; only the new ones decode.
                    if (have && i + 1 < frames.Length && frames[i + 1] != null)
                    { next[i + 1] = frames[i + 1]; continue; }
                    try
                    {
                        var t = new Texture2D(2, 2, TextureFormat.RGBA32, false);
                        if (t.LoadImage(Convert.FromBase64String(b64s[i]))) next[i + 1] = t;
                        else UnityEngine.Object.Destroy(t);
                    }
                    catch { }
                }
                cosReviewFrames[s.id] = next;
                frames = next;
            }
            float fps = s.anim_fps > 0f ? s.anim_fps : 2.5f;
            int fi = (int)(Time.unscaledTime * fps) % frames.Length;
            return frames[fi] != null ? frames[fi] : frame1;
        }

        private static string CosTrunc(string s, int n) => string.IsNullOrEmpty(s) ? "" : (s.Length <= n ? s : s.Substring(0, n));

        private static void DrawCosmeticReview()
        {
            if (!cosReviewOpen) return;
            if (!NativeUI.IsOpen) { CloseCosmeticReview(); return; }
            var ev = Event.current;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame) { ev.Use(); CloseCosmeticReview(); return; }
            if (adminLabelStyle == null) adminLabelStyle = new GUIStyle(GUI.skin.label) { fontSize = 14 };
            if (cosReviewReasonStyle == null)
                cosReviewReasonStyle = new GUIStyle(GUI.skin.textArea) { fontSize = 13, wordWrap = true };

            // Clamp to the actual game window. The previous fixed 720x650
            // panel put the title/Close button above a 1024x576 window.
            float w = Mathf.Min(720f, Mathf.Max(500f, Screen.width - 24f));
            float h = Mathf.Min(620f, Mathf.Max(500f, Screen.height - 24f));
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(x - 8, y - 8, w + 16, h + 16),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, PageBackdropRules.Opaque), 0, 0);
            GUI.Label(new Rect(x + 12, y + 10, w - 24, 26), "Cosmetic submissions",
                new GUIStyle(adminLabelStyle) { fontSize = 17, fontStyle = FontStyle.Bold });
            if (GUI.Button(new Rect(x + w - 90, y + 10, 78, 26), "Close")) { CloseCosmeticReview(); return; }

            GUI.Label(new Rect(x + 12, y + 42, w - 24, 118),
                "<b>Approval guidelines</b>\n" +
                "1. All cosmetics must have a transparent background.\n" +
                "2. All cosmetics must be tasteful, attractive, and fitting with the current cosmetics.\n" +
                "3. Cosmetics must not be large just to be large, purposely distracting or flashing, or made only for one player's personal use.\n" +
                "4. The cosmetic type must fit the art (for example, no mouths in the eyes section).\n" +
                "5. Scale and placement must fit the body/slot and not obscure play; reject or adjust anything disproportionate or misplaced.",
                new GUIStyle(adminLabelStyle) { fontSize = 11, richText = true, wordWrap = true });

            var subs = cosReviewSubs;
            if (cosReviewBusy || subs == null || subs.Count == 0)
            {
                GUI.Label(new Rect(x + 12, y + 164, w - 24, 30),
                    string.IsNullOrEmpty(cosReviewStatus) ? "..." : cosReviewStatus, adminLabelStyle);
                return;
            }
            cosReviewIdx = Mathf.Clamp(cosReviewIdx, 0, subs.Count - 1);
            var s = subs[cosReviewIdx];
            int approxKb = (s.png_base64 != null ? s.png_base64.Length * 3 / 4 : 0) / 1024;
            string reviewKind = s.review_kind == "placement" ? "PLACEMENT CHANGE" : "NEW COSMETIC";
            // Aug 7 item 8: an animated submission announces itself — an admin
            // approving one must see it MOVE (#161's cycling-preview rule).
            string animTag = s.frame_count > 1
                ? $"  ANIMATED {s.frame_count}f @ {(s.anim_fps > 0f ? s.anim_fps : 2.5f):0.0}fps"
                : "";
            // Codex r1 f11: frames stream in one request at a time — say how
            // much of the cycle is on screen, and flag a partial fetch.
            if (s.frame_count > 1
                && ApiClient.CosmeticFrameProgress.TryGetValue(s.id, out var fprog)
                && fprog != null && fprog.total > 0 && (!fprog.done || fprog.failed))
            {
                animTag += $"  ({fprog.fetched + 1}/{fprog.total + 1} frames"
                         + (fprog.failed ? " - fetch incomplete)" : "...)");
            }
            GUI.Label(new Rect(x + 12, y + 164, w - 24, 22),
                $"[{reviewKind}]{animTag}  #{s.id} rev {s.placement_revision}  '{s.name}' ({s.slot}) by {s.artist_name}  {approxKb} KB   -   {cosReviewIdx + 1}/{subs.Count}",
                new GUIStyle(adminLabelStyle) { fontStyle = FontStyle.Bold });
            float prevSize = Mathf.Clamp(h - 320f, 170f, 235f);
            Rect prev = new Rect(x + 12, y + 192, prevSize, prevSize);
            var tex = CosReviewFrameTexture(s, CosReviewTexture(s));
            if (s.render_scale <= 0f) s.render_scale = 1f;
            // Adversarial-review correction (item 5): the drag lives in a LOCAL
            // preview offset and is never written back onto the submission —
            // Approve/Deny send the STORED proposal offset untouched. (The old
            // write-back meant an admin's idle drag became the approved
            // placement; combined with zeroing it would have recentered
            // shipped items like Crown at their next revision.)
            if (cosReviewPreviewSubId != s.id)
            {
                cosReviewPreviewSubId = s.id;
                cosReviewPreviewOffset = new Vector2(s.render_offset_x, s.render_offset_y);
            }
            DrawCosmeticScalePreview(prev, tex, s.render_scale, cosReviewPreviewOffset);
            HandleCosmeticPlacementDrag(
                prev, ref cosReviewPreviewOffset, ref cosReviewDragging, ref cosReviewLastMouse);
            if (tex == null)
                GUI.Label(new Rect(prev.x, prev.center.y - 15, prev.width, 30), "  (preview failed to decode)", adminLabelStyle);

            float rx = prev.xMax + 14f;
            float rw = x + w - 12f - rx;
            GUI.Label(new Rect(rx, y + 194, rw, 24), $"Render scale: {s.render_scale:F2}x",
                new GUIStyle(adminLabelStyle) { fontSize = 15, fontStyle = FontStyle.Bold });
            s.render_scale = GUI.HorizontalSlider(
                new Rect(rx, y + 222, rw, 20), s.render_scale, 0.50f, 2.25f);
            s.render_scale = Mathf.Round(s.render_scale * 20f) / 20f;
            if (GUI.Button(new Rect(rx, y + 248, 42, 27), "-")) s.render_scale -= 0.05f;
            if (GUI.Button(new Rect(rx + 50, y + 248, 42, 27), "+")) s.render_scale += 0.05f;
            if (GUI.Button(new Rect(rx + 100, y + 248, Mathf.Max(64f, rw - 100f), 27), "Center"))
            {
                cosReviewPreviewOffset = Vector2.zero;  // visual only, never saved
            }
            s.render_scale = Mathf.Clamp(s.render_scale, 0.50f, 2.25f);
            // July 26 (Sid item 5): the drag is a preview-only visual aid — the
            // dragged position is NEVER saved (Approve sends offset 0,0, and
            // cosmetics always spawn centered). Players position items with
            // ROUNDS' own character-editor drag; artists compose placement
            // into the 512px canvas itself. Scale is the only reviewed number.
            GUI.Label(new Rect(rx, y + 282, rw, 38),
                "Drag to preview positions (visual aid only - the position is\nnever saved; items spawn centered and players drag them).",
                new GUIStyle(adminLabelStyle) { fontSize = 12, wordWrap = true });
            // Re-placements: show the ORIGINAL (currently approved) scale beside
            // the proposed one so the change being reviewed is explicit.
            string approved = s.approved_placement_revision > 0
                ? $"Scale: {s.approved_render_scale:F2}x (current, rev {s.approved_placement_revision})"
                  + $"   ->   {s.render_scale:F2}x (proposed)"
                  + (Mathf.Abs(s.render_scale - s.approved_render_scale) < 0.005f
                      ? "   [unchanged]" : "")
                : $"First placement for this art — proposed scale {s.render_scale:F2}x.";
            GUI.Label(new Rect(rx, y + 324, rw, 34), approved,
                new GUIStyle(adminLabelStyle) { fontSize = 12, wordWrap = true, fontStyle = FontStyle.Bold });
            float reasonY = y + h - 108f;
            GUI.Label(new Rect(rx, y + 360, rw, Mathf.Max(24f, reasonY - (y + 366))),
                "Approve saves the values shown here. New art and approved revisions take effect only after those exact values ship in a mod update.",
                new GUIStyle(adminLabelStyle) { fontSize = 11, wordWrap = true });
            GUI.Label(new Rect(x + 12, reasonY + 4, 130, 22), "Denial reason:", adminLabelStyle);
            float by = y + h - 46;
            cosReviewDenialReason = GUI.TextArea(
                new Rect(x + 142, reasonY, w - 154, Mathf.Max(42f, by - reasonY - 8f)),
                cosReviewDenialReason ?? "", 200,
                cosReviewReasonStyle);

            if (!cosReviewBusy && GUI.Button(new Rect(x + 12, by, 120, 32), "Approve"))
            {
                int crG = cosReviewFlight.Set();
                int sid = s.id; string nm = s.name;
                ApiClient.AdminReviewCosmetic(
                    MatchTracker.LocalSteamId, sid, true, s.placement_revision,
                    s.render_scale, s.render_offset_x, s.render_offset_y, "", (ok, resp) =>  // stored proposal offset — the drag is never saved (item 5)
                {
                    cosReviewFlight.Release(crG);
                    if (!cosReviewOpen) return;
                    if (ok) { ShowAdminNotification($"Approved '{nm}'.", new Color(0.4f, 0.9f, 0.5f), 5f); RemoveCosReview(sid); }
                    else ShowAdminNotification("Approve failed: " + CosTrunc(resp, 90), new Color(1f, 0.45f, 0.4f), 6f);
                });
            }
            if (!cosReviewBusy && GUI.Button(new Rect(x + 142, by, 120, 32), "Deny"))
            {
                int sid = s.id; string nm = s.name;
                string note = (cosReviewDenialReason ?? "").Trim();
                if (string.IsNullOrEmpty(note))
                {
                    ShowAdminNotification("Enter a denial reason first.", new Color(1f, 0.7f, 0.4f), 4f);
                }
                else
                {
                    int crG = cosReviewFlight.Set();
                    ApiClient.AdminReviewCosmetic(
                        MatchTracker.LocalSteamId, sid, false, s.placement_revision,
                        s.render_scale, s.render_offset_x, s.render_offset_y, note, (ok, resp) =>  // stored proposal offset — the drag is never saved (item 5)
                    {
                        cosReviewFlight.Release(crG);
                        if (!cosReviewOpen) return;
                        if (ok) { ShowAdminNotification($"Denied '{nm}'.", new Color(1f, 0.7f, 0.4f), 4f); RemoveCosReview(sid); }
                        else ShowAdminNotification("Deny failed: " + CosTrunc(resp, 90), new Color(1f, 0.45f, 0.4f), 6f);
                    });
                }
            }
            if (subs.Count > 1 && GUI.Button(new Rect(x + w - 132, by, 120, 32), "Next >"))
            {
                cosReviewIdx = (cosReviewIdx + 1) % subs.Count;
                cosReviewDenialReason = "";
                cosReviewDragging = false;
            }
        }

        private static bool cosReleaseOpen = false;
        private static readonly FlightFlag cosReleaseFlight = FlightHost.AdminFlag();   // M3 (FIX2): host, bound and generation
        private static bool cosReleaseBusy => cosReleaseFlight.On;
        private static string cosReleaseStatus = "";
        private static Vector2 cosReleaseScroll = Vector2.zero;
        private static List<ApiClient.CosmeticReleaseCandidate> cosReleaseCandidates =
            new List<ApiClient.CosmeticReleaseCandidate>();

        public static void OpenCosmeticReleaseQueue()
        {
            if (cosReviewOpen) CloseCosmeticReview();
            cosReleaseOpen = true;
            int relG = cosReleaseFlight.Set();
            cosReleaseStatus = "Loading approved cosmetics...";
            cosReleaseScroll = Vector2.zero;
            cosReleaseCandidates.Clear();
            ApiClient.FetchCosmeticReleaseCandidatesAdmin(
                MatchTracker.LocalSteamId, (ok, list, resp) =>
                {
                    cosReleaseFlight.Release(relG);
                    if (!cosReleaseOpen) return;
                    if (!ok)
                    {
                        cosReleaseStatus = "Fetch failed: " + CosTrunc(resp, 120);
                        return;
                    }
                    cosReleaseCandidates = list
                        ?? new List<ApiClient.CosmeticReleaseCandidate>();
                    cosReleaseStatus = cosReleaseCandidates.Count == 0
                        ? "Nothing is waiting for a client update."
                        : "";
                });
        }

        private static string CosReleaseSafe(string value)
        {
            return string.IsNullOrEmpty(value)
                ? ""
                : value.Replace("<", "[").Replace(">", "]");
        }

        private static void DrawCosmeticReleaseQueue()
        {
            if (!cosReleaseOpen) return;
            if (!NativeUI.IsOpen) { cosReleaseOpen = false; return; }
            var ev = Event.current;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            {
                ev.Use();
                cosReleaseOpen = false;
                return;
            }
            if (adminLabelStyle == null)
                adminLabelStyle = new GUIStyle(GUI.skin.label) { fontSize = 14 };

            float w = Mathf.Min(780f, Mathf.Max(520f, Screen.width - 24f));
            float h = Mathf.Min(600f, Mathf.Max(480f, Screen.height - 24f));
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(
                new Rect(x - 8, y - 8, w + 16, h + 16),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0,
                new Color(0, 0, 0, PageBackdropRules.Opaque), 0, 0);
            GUI.Label(
                new Rect(x + 12, y + 10, w - 118, 28),
                "Approved cosmetics awaiting a client update",
                new GUIStyle(adminLabelStyle)
                { fontSize = 17, fontStyle = FontStyle.Bold });
            if (GUI.Button(new Rect(x + w - 92, y + 10, 80, 28), "Close"))
            {
                cosReleaseOpen = false;
                return;
            }
            GUI.Label(
                new Rect(x + 12, y + 45, w - 24, 58),
                "This is the implementation queue. Approval saves an exact PNG, scale, and offset, "
                + "but installed clients do not change until those values are copied into the "
                + "append-only catalog and released. Rows disappear only after that revision is marked published.",
                new GUIStyle(adminLabelStyle) { fontSize = 12, wordWrap = true });

            if (cosReleaseBusy || cosReleaseCandidates.Count == 0)
            {
                GUI.Label(
                    new Rect(x + 12, y + 112, w - 150, 30),
                    string.IsNullOrEmpty(cosReleaseStatus) ? "..." : cosReleaseStatus,
                    adminLabelStyle);
                if (!cosReleaseBusy
                    && GUI.Button(new Rect(x + w - 132, y + 108, 120, 28), "Refresh"))
                    OpenCosmeticReleaseQueue();
                return;
            }

            float listY = y + 108f;
            float listH = h - 158f;
            float rowH = 104f;
            float innerW = w - 45f;
            cosReleaseScroll = GUI.BeginScrollView(
                new Rect(x + 12, listY, w - 24, listH),
                cosReleaseScroll,
                new Rect(0, 0, innerW,
                    Mathf.Max(listH - 2f, cosReleaseCandidates.Count * rowH)));
            for (int i = 0; i < cosReleaseCandidates.Count; i++)
            {
                var c = cosReleaseCandidates[i];
                float ry = i * rowH;
                GUI.DrawTexture(
                    new Rect(0, ry, innerW, rowH - 6f),
                    Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0,
                    new Color(0.11f, 0.13f, 0.17f, 0.98f), 0, 4);
                string kind = c.catalog_ready
                    ? "PLACEMENT UPDATE"
                    : "NEW COSMETIC";
                string status = c.catalog_ready
                    ? $"Published rev {c.published_placement_revision} remains live"
                    : "Not yet available in any released client";
                GUI.Label(
                    new Rect(10, ry + 7, innerW - 20, 23),
                    $"<b>{kind}</b>  #{c.id}  {CosReleaseSafe(c.name)} "
                    + $"<color=#888>by {CosReleaseSafe(c.artist_name)}</color>",
                    new GUIStyle(adminLabelStyle)
                    { fontSize = 14, richText = true });
                GUI.Label(
                    new Rect(10, ry + 31, innerW - 20, 21),
                    $"{CosReleaseSafe(c.shop_sku)}  <color=#888>({c.slot}, "
                    + $"{Mathf.Max(0, c.png_bytes) / 1024} KB)</color>",
                    new GUIStyle(adminLabelStyle)
                    { fontSize = 12, richText = true });
                GUI.Label(
                    new Rect(10, ry + 53, innerW - 20, 21),
                    // Scale is what the integrator must transcribe into
                    // CustomCosmetics.cs; offset is only a default start position
                    // the player can drag, so it stays out of this tracker line.
                    $"Approved rev {c.placement_revision}: {c.render_scale:F2}x",
                    new GUIStyle(adminLabelStyle)
                    { fontSize = 13, fontStyle = FontStyle.Bold });
                GUI.Label(
                    new Rect(10, ry + 75, innerW - 20, 20),
                    $"<color=#FFD94D>{status}</color>",
                    new GUIStyle(adminLabelStyle)
                    { fontSize = 12, richText = true });
            }
            GUI.EndScrollView();

            GUI.Label(
                new Rect(x + 12, y + h - 38, w - 160, 25),
                $"{cosReleaseCandidates.Count} approved revision(s) waiting",
                adminLabelStyle);
            if (GUI.Button(new Rect(x + w - 132, y + h - 42, 120, 30), "Refresh"))
                OpenCosmeticReleaseQueue();
        }

        private static bool flagEvidenceOpen = false;
        private static readonly FlightFlag flagEvidenceFlight = FlightHost.AdminFlag();   // M3 (FIX2): host, bound and generation
        private static bool flagEvidenceBusy => flagEvidenceFlight.On;
        private static bool flagRepairConfirm = false;
        private static ApiClient.FlaggedMatchEntry flagEvidenceEntry;
        private static Vector2 flagEvidenceScroll = Vector2.zero;

        public static void OpenFlagEvidence(ApiClient.FlaggedMatchEntry entry)
        {
            if (entry == null) return;
            flagEvidenceEntry = entry;
            flagEvidenceScroll = Vector2.zero;
            flagEvidenceFlight.Clear();
            flagRepairConfirm = false;
            flagEvidenceOpen = true;
        }

        private static void CloseFlagEvidence()
        {
            flagEvidenceOpen = false;
            flagEvidenceFlight.Clear();
            flagRepairConfirm = false;
            flagEvidenceEntry = null;
        }

        /// <summary>F1 (CLIENT-FOLD-4-FIX1): the admin windows of this file (the bug
        /// report viewer, the cosmetic review and release queue, the flag evidence)
        /// close and hold nothing at a change of identity or the loss of a flag.
        /// Called by ApiClient.DropAuthorityData and by ClosePageSurfaces (H1, FIX2: every
        /// departure from a page). One statement per field: the
        /// census test holds each one here.</summary>
        internal static void DropAdminData()
        {
            bugAdminOpen = false;
            bugAdminSelectedId = null;
            bugAdminFlight.Clear();
            bugAdminActionStatus = "";
            bugAdminCommentDraft = "";
            bugAdminLookup = "";
            bugAdminLogChunks = null;
            bugAdminLayoutKey = null;
            cosReviewOpen = false;
            cosReviewSubs = null;
            cosReviewIdx = 0;
            cosReviewFlight.Clear();
            cosReviewStatus = "";
            cosReviewDenialReason = "";
            cosReleaseOpen = false;
            cosReleaseFlight.Clear();
            cosReleaseStatus = "";
            cosReleaseCandidates.Clear();
            flagEvidenceOpen = false;
            flagEvidenceFlight.Clear();
            flagRepairConfirm = false;
            flagEvidenceEntry = null;
            DropAdminNotifications();   // FIX 1 M1: the toasts these pages made go with them
        }

        /// <summary>H1 (CLIENT-FOLD-4-FIX2): one closer of NativeUI.PageSurfaces. The
        /// prompts over a page (the admin prompt, the confirm, the text input, the list
        /// picker of this class, the player search) close, emptied with what each was
        /// opened with, and the admin windows close with their data (DropAdminData).</summary>
        internal static void ClosePageSurfaces()
        {
            Keybinds.CancelCapture("page closed");
            adminPromptOpen = false; adminPromptMode = ""; adminInputA = ""; adminInputB = "";
            confirmOpen = false; confirmMessage = ""; confirmOnYes = null;
            artistPromptOpen = false; artistPromptTitle = ""; artistPromptLabel = ""; artistPromptValue = ""; artistPromptOnSubmit = null;
            artistPickerOpen = false; artistPickerTitle = ""; artistPickerNames = null; artistPickerIds = null; artistPickerIdx = 0; artistPickerOnPick = null;
            artistPickerAction = "Assign"; artistPickerNoun = "artist";
            if (cosTestOpen) CloseCosmeticTestPreview(false);
            cosTestSubmitLabel = "Submit";
            playerSearchOpen = false; playerSearchTitle = ""; playerSearchQuery = ""; playerSearchPrevQuery = ""; playerSearchLastFetched = null;
            playerSearchStatus = ""; playerSearchResults.Clear(); playerSearchOnPick = null;
            DropAdminData();
        }

        private static void SubmitFlagEvidenceVerdict(string action)
        {
            var entry = flagEvidenceEntry;
            string adminId = MatchTracker.LocalSteamId;
            if (entry == null || string.IsNullOrEmpty(entry.id) || string.IsNullOrEmpty(adminId)) return;
            int feG = flagEvidenceFlight.Set();
            ApiClient.AdminReviewFlag(
                adminId, entry.id, action, entry.discord_evidence_revision,
                (ok, resp) =>
            {
                flagEvidenceFlight.Release(feG);
                if (!flagEvidenceOpen || flagEvidenceEntry != entry) return;
                if (!ok)
                {
                    ShowAdminNotification("Flag review failed: " + CosTrunc(resp, 100),
                        new Color(1f, 0.45f, 0.4f), 6f);
                    return;
                }
                bool restorationRequired = resp != null
                    && (resp.Contains("\"restoration_required\":true")
                        || resp.Contains("\"restoration_required\": true"));
                ShowAdminNotification(
                    restorationRequired
                        ? "Marked false positive. You still need to repair the rewards and series by hand."
                        : action == "confirmed_cheat"
                            ? "Flag marked as confirmed."
                            : "Flag marked false positive.",
                    restorationRequired
                        ? new Color(1f, 0.72f, 0.32f)
                        : new Color(0.45f, 0.9f, 0.55f),
                    restorationRequired ? 9f : 5f);
                CloseFlagEvidence();
                ApiClient.FollowUp(AuthorityNeed.Admin, nowId => ApiClient.FetchFlaggedMatches(nowId));
            });
        }

        private static void SubmitFlagRestorationComplete()
        {
            var entry = flagEvidenceEntry;
            string adminId = MatchTracker.LocalSteamId;
            if (entry == null || !entry.restoration_required
                || string.IsNullOrEmpty(entry.id) || string.IsNullOrEmpty(adminId)) return;
            int feG = flagEvidenceFlight.Set();
            ApiClient.AdminResolveFlagRestoration(adminId, entry.id, (ok, resp) =>
            {
                flagEvidenceFlight.Release(feG);
                if (!flagEvidenceOpen || flagEvidenceEntry != entry) return;
                if (!ok)
                {
                    ShowAdminNotification("Could not close repair reminder: " + CosTrunc(resp, 100),
                        new Color(1f, 0.45f, 0.4f), 6f);
                    return;
                }
                ShowAdminNotification("Manual restoration marked complete.",
                    new Color(0.45f, 0.9f, 0.55f), 5f);
                CloseFlagEvidence();
                ApiClient.FollowUp(AuthorityNeed.Admin, nowId => ApiClient.FetchFlaggedMatches(nowId));
            });
        }

        private static void DrawFlagEvidence()
        {
            if (!flagEvidenceOpen) return;
            if (!NativeUI.IsOpen || flagEvidenceEntry == null) { CloseFlagEvidence(); return; }
            var ev = Event.current;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            { ev.Use(); CloseFlagEvidence(); return; }
            if (adminLabelStyle == null) adminLabelStyle = new GUIStyle(GUI.skin.label) { fontSize = 14 };
            var e = flagEvidenceEntry;
            float w = Mathf.Min(920f, Mathf.Max(540f, Screen.width - 24f));
            float h = Mathf.Min(700f, Mathf.Max(500f, Screen.height - 24f));
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(x - 8, y - 8, w + 16, h + 16),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0,
                new Color(0, 0, 0, PageBackdropRules.Opaque), 0, 0);
            var titleStyle = new GUIStyle(adminLabelStyle)
                { fontSize = 17, fontStyle = FontStyle.Bold, richText = false };
            GUI.Label(new Rect(x + 12, y + 10, w - 112, 28),
                $"Flag evidence: {e.flag_reason}", titleStyle);
            if (GUI.Button(new Rect(x + w - 90, y + 10, 78, 26), "Close"))
            { CloseFlagEvidence(); return; }

            string participants =
                $"{e.p1_name} [{e.p1_steam_id}]\n{e.p2_name} [{e.p2_steam_id}]\n"
                + $"Suspect(s): {e.suspect_steam_text}";
            string match =
                $"{(e.is_ranked ? "Ranked" : "Casual")} | game code {e.game_code} | match {e.match_id}"
                + (string.IsNullOrEmpty(e.series_id) ? "" : $" | series {e.series_id}")
                + $"\n{e.score_summary}\n"
                + $"Detector action: {(e.auto_invalidated ? "auto-invalidated" : "advisory only")}; "
                + $"match is currently {(e.match_invalidated ? "invalidated" : "valid")}"
                + (e.match_invalidated && !string.IsNullOrEmpty(e.match_invalidation_reason)
                    ? $" ({e.match_invalidation_reason})" : "")
                + "."
                + (e.restoration_required
                    ? "\nFALSE POSITIVE RECORDED — manual reward/series repair remains required."
                        + (flagRepairConfirm
                            ? "\nCONFIRM ONLY after rewards, rating, and series state have been repaired."
                            : "")
                    : "");
            string[] headings = {
                "Participants / Steam IDs", "Match and point state", "Detector evidence",
                "Point progression", "Cards picked", "Combat and input telemetry",
                "FPS / connection telemetry", "Reporter context"
            };
            string[] bodies = {
                participants, match, e.evidence_summary, e.point_progress,
                e.cards_summary, e.telemetry_summary, e.connection_summary, e.match_context
            };
            var headingStyle = new GUIStyle(adminLabelStyle)
                { fontSize = 13, fontStyle = FontStyle.Bold, richText = false };
            var bodyStyle = new GUIStyle(adminLabelStyle)
                { fontSize = 12, wordWrap = true, richText = false };
            float contentW = w - 54f;
            float contentH = 10f;
            for (int i = 0; i < headings.Length; i++)
            {
                contentH += 20f;
                contentH += Mathf.Max(22f, bodyStyle.CalcHeight(
                    new GUIContent(bodies[i] ?? "not recorded"), contentW));
                contentH += 10f;
            }
            Rect view = new Rect(x + 12, y + 46, w - 24, h - 104);
            flagEvidenceScroll = GUI.BeginScrollView(
                view, flagEvidenceScroll, new Rect(0, 0, view.width - 18, contentH));
            float cy = 4f;
            for (int i = 0; i < headings.Length; i++)
            {
                GUI.Label(new Rect(4, cy, contentW, 20), headings[i], headingStyle);
                cy += 20f;
                string body = string.IsNullOrEmpty(bodies[i]) ? "not recorded" : bodies[i];
                float bh = Mathf.Max(22f, bodyStyle.CalcHeight(new GUIContent(body), contentW));
                GUI.Label(new Rect(4, cy, contentW, bh), body, bodyStyle);
                cy += bh + 10f;
            }
            GUI.EndScrollView();

            float by = y + h - 46f;
            if (GUI.Button(new Rect(x + 12, by, 92, 30), "Copy P1 ID"))
                GUIUtility.systemCopyBuffer = e.p1_steam_id ?? "";
            if (GUI.Button(new Rect(x + 112, by, 92, 30), "Copy P2 ID"))
                GUIUtility.systemCopyBuffer = e.p2_steam_id ?? "";
            if (GUI.Button(new Rect(x + 212, by, 104, 30), "Copy game ID"))
                GUIUtility.systemCopyBuffer = e.game_code ?? e.match_id ?? "";
            if (e.restoration_required)
            {
                if (!flagEvidenceBusy && !flagRepairConfirm && GUI.Button(
                        new Rect(x + w - 182, by, 170, 30), "Mark repair complete..."))
                    flagRepairConfirm = true;
                else if (!flagEvidenceBusy && flagRepairConfirm)
                {
                    if (GUI.Button(new Rect(x + w - 292, by, 140, 30), "Not repaired yet"))
                        flagRepairConfirm = false;
                    if (GUI.Button(new Rect(x + w - 142, by, 130, 30), "Repair is done"))
                        SubmitFlagRestorationComplete();
                }
            }
            else
            {
                if (!flagEvidenceBusy && GUI.Button(
                        new Rect(x + w - 292, by, 140, 30),
                        e.auto_invalidated ? "False+ (manual fix)" : "False positive"))
                    SubmitFlagEvidenceVerdict("false_positive");
                if (!flagEvidenceBusy && GUI.Button(
                        new Rect(x + w - 142, by, 130, 30), "Confirm cheat"))
                    SubmitFlagEvidenceVerdict("confirmed_cheat");
            }
        }

        private static void DrawArtistInput()
        {
            if (!artistPromptOpen) return;
            if (!NativeUI.IsOpen) { artistPromptOpen = false; artistPromptOnSubmit = null; return; }
            var ev = Event.current;
            bool submit = false, cancel = false;
            if (ev != null && ev.type == EventType.KeyDown)
            {
                if (ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame) { cancel = true; ev.Use(); }
                else if (ev.keyCode == KeyCode.Return || ev.keyCode == KeyCode.KeypadEnter) { submit = true; ev.Use(); }
            }
            if (adminFieldStyle == null) adminFieldStyle = new GUIStyle(GUI.skin.textField) { fontSize = 15 };
            if (adminLabelStyle == null) adminLabelStyle = new GUIStyle(GUI.skin.label) { fontSize = 14 };

            float w = 520, h = 168;
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(x - 8, y - 8, w + 16, h + 16),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, PageBackdropRules.Opaque), 0, 0);
            GUI.Label(new Rect(x + 12, y + 10, w - 24, 26), artistPromptTitle,
                new GUIStyle(adminLabelStyle) { fontSize = 17, fontStyle = FontStyle.Bold });
            GUI.Label(new Rect(x + 12, y + 44, w - 24, 20), artistPromptLabel, adminLabelStyle);
            artistPromptValue = GUI.TextField(new Rect(x + 12, y + 68, w - 24, 28), artistPromptValue ?? "", adminFieldStyle);
            if (GUI.Button(new Rect(x + 12, y + h - 40, 110, 30), I18n.Tr("Cancel"))) cancel = true;
            if (GUI.Button(new Rect(x + w - 122, y + h - 40, 110, 30), I18n.Tr("Submit"))) submit = true;

            if (cancel) { artistPromptOpen = false; artistPromptOnSubmit = null; return; }
            if (submit)
            {
                var cb = artistPromptOnSubmit;
                string v = artistPromptValue;
                artistPromptOpen = false; artistPromptOnSubmit = null;
                try { cb?.Invoke(v?.Trim() ?? ""); }
                catch (Exception ex) { Plugin.Log.LogWarning($"[ARTIST] prompt action: {ex.Message}"); }
            }
        }

        private static void DrawAdminPrompt()
        {
            if (!adminPromptOpen) return;
            if (!NativeUI.IsOpen) { adminPromptOpen = false; return; }

            var ev = Event.current;
            bool submit = false, cancel = false;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            { cancel = true; ev.Use(); }

            if (adminFieldStyle == null) adminFieldStyle = new GUIStyle(GUI.skin.textField) { fontSize = 15 };
            if (adminLabelStyle == null) adminLabelStyle = new GUIStyle(GUI.skin.label)     { fontSize = 14 };

            float w = 560, h = 220;
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(x - 8, y - 8, w + 16, h + 16),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, PageBackdropRules.Opaque), 0, 0);

            string title = adminPromptMode switch
            {
                "ban"     => "Ban a player",
                "grant"   => "Grant an achievement",
                "reverse" => "Reverse a ranked series",
                _         => "Admin action",
            };
            GUI.Label(new Rect(x + 10, y + 8, w - 20, 24), title, new GUIStyle(adminLabelStyle) { fontSize = 17, fontStyle = FontStyle.Bold });

            string aLabel, bLabel;
            switch (adminPromptMode)
            {
                case "ban":     aLabel = "Target Steam ID"; bLabel = "Reason"; break;
                case "grant":   aLabel = "Target Steam ID"; bLabel = "Achievement key"; break;
                case "reverse": aLabel = "Series ID (UUID)"; bLabel = "Reason"; break;
                default:        aLabel = "ID"; bLabel = "Detail"; break;
            }

            GUI.Label(new Rect(x + 10, y + 38, 200, 20), aLabel, adminLabelStyle);
            adminInputA = GUI.TextField(new Rect(x + 10, y + 60, w - 20, 26), adminInputA ?? "", adminFieldStyle);

            GUI.Label(new Rect(x + 10, y + 96, 200, 20), bLabel, adminLabelStyle);
            if (adminPromptMode == "grant")
            {
                // Grant: cycle through allowed achievement keys via prev/next buttons.
                if (GUI.Button(new Rect(x + 10, y + 118, 30, 26), "<"))
                {
                    int i = Math.Max(0, Array.IndexOf(ADMIN_ACHIEVEMENT_KEYS, adminInputB));
                    i = (i - 1 + ADMIN_ACHIEVEMENT_KEYS.Length) % ADMIN_ACHIEVEMENT_KEYS.Length;
                    adminInputB = ADMIN_ACHIEVEMENT_KEYS[i];
                }
                GUI.Label(new Rect(x + 50, y + 122, w - 100, 22), adminInputB, adminLabelStyle);
                if (GUI.Button(new Rect(x + w - 40, y + 118, 30, 26), ">"))
                {
                    int i = Math.Max(0, Array.IndexOf(ADMIN_ACHIEVEMENT_KEYS, adminInputB));
                    i = (i + 1) % ADMIN_ACHIEVEMENT_KEYS.Length;
                    adminInputB = ADMIN_ACHIEVEMENT_KEYS[i];
                }
            }
            else
            {
                adminInputB = GUI.TextField(new Rect(x + 10, y + 118, w - 20, 26), adminInputB ?? "", adminFieldStyle);
            }

            if (GUI.Button(new Rect(x + 10, y + h - 36, 100, 28), I18n.Tr("Cancel"))) cancel = true;
            if (GUI.Button(new Rect(x + w - 110, y + h - 36, 100, 28), I18n.Tr("Submit"))) submit = true;

            if (cancel) { adminPromptOpen = false; return; }

            if (submit)
            {
                var sid = MatchTracker.LocalSteamId;
                if (string.IsNullOrEmpty(sid))
                {
                    Plugin.Log.LogWarning("[ADMIN] No local Steam ID");
                    adminPromptOpen = false; return;
                }
                string a = (adminInputA ?? "").Trim();
                string b = (adminInputB ?? "").Trim();
                if (string.IsNullOrEmpty(a)) return;  // require primary id
                Action<bool, string> done = (ok, resp) =>
                {
                    Plugin.Log.LogInfo("[ADMIN] the admin prompt's request: " + ApiClient.AnswerNote(ok, resp));
                    if (ok) { ApiClient.FollowUp(AuthorityNeed.Admin, nowId => ApiClient.FetchFlaggedMatches(nowId)); ApiClient.FollowUp(AuthorityNeed.Admin, nowId => ApiClient.FetchBannedUsers(nowId)); }
                };
                switch (adminPromptMode)
                {
                    case "ban":     ApiClient.AdminBan(sid, a, string.IsNullOrEmpty(b) ? "violation" : b, done); break;
                    case "grant":   ApiClient.AdminGrantAchievement(sid, a, b, done); break;
                    case "reverse": ApiClient.AdminReverseSeries(sid, a, string.IsNullOrEmpty(b) ? "admin_reverse" : b, done); break;
                }
                adminPromptOpen = false;
            }
        }

        // ── Bug report modal (v1.26.7) ─────────────────────────────────────
        // F5 → Help/About → "Report a Bug" opens this. Submits to the server's
        // /api/v1/bug-reports endpoint. Includes the active BepInEx/Unity log
        // tail when the "send logs" box stays checked. The log viewer button
        // pops the secondary modal below so users can preview what they're
        // sending.
        private static readonly string[] BUG_SEVERITIES = new[] { "low", "medium", "high", "crash" };
        private static readonly string[] BUG_CATEGORIES = new[] { "ui", "gameplay", "network", "other" };

        // DISPLAY labels for the severity/category buttons. The arrays above
        // are the API wire contract and must stay English (SubmitBugReportNow
        // sends them verbatim); only the button face is translated, keyed by
        // wire value. "UI" is under the extractor's 3-letter floor (#295c) so
        // it can never become a catalogue key — Tr passes it through, which is
        // acceptable for a universal abbreviation.
        private static string BugChoiceLabel(string wire)
        {
            switch (wire)
            {
                case "low":      return I18n.Tr("LOW");
                case "medium":   return I18n.Tr("MEDIUM");
                case "high":     return I18n.Tr("HIGH");
                case "crash":    return I18n.Tr("CRASH");
                case "ui":       return I18n.Tr("UI");
                case "gameplay": return I18n.Tr("GAMEPLAY");
                case "network":  return I18n.Tr("NETWORK");
                case "other":    return I18n.Tr("OTHER");
                default:         return (wire ?? "").ToUpper();
            }
        }
        private static bool bugModalOpen = false;
        private static string bugDescription = "";
        private static string bugRepro = "";
        private static int bugSeverityIdx = 1;   // default = medium
        private static int bugCategoryIdx = 3;   // default = other
        private static bool bugSendLogs = true;  // pre-checked per requirement
        private static readonly LogBundleCore.PendingSubmission _bugSubmission =
            new LogBundleCore.PendingSubmission();
        private static Vector2 bugDescScroll, bugReproScroll;
        private static GUIStyle bugTitleStyle, bugLabelStyle, bugFieldStyle, bugAreaStyle, bugButtonStyle, bugBtnPickedStyle;

        public static void OpenBugReportModal()
        {
            bugModalOpen = true;
            _bugSubmission.Reopen();
        }

        private static void EnsureBugStyles()
        {
            if (bugTitleStyle != null) return;
            bugTitleStyle = new GUIStyle(GUI.skin.label)
            {
                fontSize = 19, fontStyle = FontStyle.Bold, richText = true,
                alignment = TextAnchor.MiddleLeft,
            };
            bugLabelStyle = new GUIStyle(GUI.skin.label) { fontSize = 13, richText = true };
            bugFieldStyle = new GUIStyle(GUI.skin.textField) { fontSize = 14 };
            bugAreaStyle = new GUIStyle(GUI.skin.textArea) { fontSize = 13, wordWrap = true };
            bugButtonStyle = new GUIStyle(GUI.skin.button) { fontSize = 13 };
            bugBtnPickedStyle = new GUIStyle(GUI.skin.button)
            {
                fontSize = 13, fontStyle = FontStyle.Bold,
                normal = { background = Texture2D.whiteTexture, textColor = Color.black },
                hover  = { background = Texture2D.whiteTexture, textColor = Color.black },
                active = { background = Texture2D.whiteTexture, textColor = Color.black },
            };
        }

        private static void DrawBugReportModal()
        {
            if (!bugModalOpen) return;
            if (!NativeUI.IsOpen) { bugModalOpen = false; return; }
            EnsureBugStyles();

            var ev = Event.current;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            { bugModalOpen = false; ev.Use(); return; }

            float w = 680, h = 580;
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            // Backdrop blocks click-through.
            GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, 0.45f), 0, 0);
            GUI.DrawTexture(new Rect(x - 10, y - 10, w + 20, h + 20), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0.07f, 0.08f, 0.11f, PageBackdropRules.Opaque), 0, 0);
            GUI.DrawTexture(new Rect(x - 10, y - 10, w + 20, 1), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(1f, 1f, 1f, 0.4f), 0, 0);

            GUI.Label(new Rect(x, y, w, 28), I18n.Tr("<color=#FFE580>Report a Bug</color>"), bugTitleStyle);
            GUI.Label(new Rect(x, y + 30, w, 18),
                I18n.Tr("<color=#AAAAAA>Reports go to the mod team. Be specific — what happened, when, what you were doing.</color>"),
                bugLabelStyle);

            // Severity row
            GUI.Label(new Rect(x, y + 56, 120, 22), "<b>" + I18n.Tr("Severity:") + "</b>", bugLabelStyle);
            for (int i = 0; i < BUG_SEVERITIES.Length; i++)
            {
                bool picked = i == bugSeverityIdx;
                if (GUI.Button(new Rect(x + 100 + i * 88, y + 54, 84, 26),
                               BugChoiceLabel(BUG_SEVERITIES[i]),
                               picked ? bugBtnPickedStyle : bugButtonStyle))
                    bugSeverityIdx = i;
            }

            // Category row
            GUI.Label(new Rect(x, y + 92, 120, 22), "<b>" + I18n.Tr("Category:") + "</b>", bugLabelStyle);
            for (int i = 0; i < BUG_CATEGORIES.Length; i++)
            {
                bool picked = i == bugCategoryIdx;
                if (GUI.Button(new Rect(x + 100 + i * 88, y + 90, 84, 26),
                               BugChoiceLabel(BUG_CATEGORIES[i]),
                               picked ? bugBtnPickedStyle : bugButtonStyle))
                    bugCategoryIdx = i;
            }

            // Description (required)
            GUI.Label(new Rect(x, y + 126, w, 18), I18n.Tr("<b>What happened?</b> <color=#FF9966>(required)</color>"), bugLabelStyle);
            bugDescScroll = GUI.BeginScrollView(new Rect(x, y + 146, w, 140),
                                                bugDescScroll,
                                                new Rect(0, 0, w - 20, Mathf.Max(140, (bugDescription?.Length ?? 0) / 4)));
            bugDescription = GUI.TextArea(new Rect(0, 0, w - 20, Mathf.Max(140, (bugDescription?.Length ?? 0) / 4)),
                                          bugDescription ?? "", 4000, bugAreaStyle);
            GUI.EndScrollView();

            // Repro
            GUI.Label(new Rect(x, y + 296, w, 18), I18n.Tr("<b>How to reproduce?</b> <color=#888>(optional)</color>"), bugLabelStyle);
            bugReproScroll = GUI.BeginScrollView(new Rect(x, y + 316, w, 100),
                                                 bugReproScroll,
                                                 new Rect(0, 0, w - 20, Mathf.Max(100, (bugRepro?.Length ?? 0) / 4)));
            bugRepro = GUI.TextArea(new Rect(0, 0, w - 20, Mathf.Max(100, (bugRepro?.Length ?? 0) / 4)),
                                    bugRepro ?? "", 4000, bugAreaStyle);
            GUI.EndScrollView();

            // Send logs row: checkbox + label on the LEFT, "Preview logs" button
            // on the RIGHT. Clickable areas are split so clicking Preview doesn't
            // also toggle the checkbox.
            float togX = x;
            float togW = 280;            // hit area for the checkbox+label (NOT the whole row)
            var toggleRect = new Rect(togX, y + 428, togW, 26);
            if (GUI.Button(toggleRect, GUIContent.none, GUIStyle.none))
                bugSendLogs = !bugSendLogs;
            var boxRect = new Rect(togX + 2, y + 430, 20, 20);
            Color boxFill = bugSendLogs ? new Color(0.25f, 0.7f, 0.3f, 0.95f) : new Color(0.18f, 0.18f, 0.22f, 0.95f);
            GUI.DrawTexture(boxRect, Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, boxFill, 0, 0);
            GUI.DrawTexture(new Rect(boxRect.x, boxRect.y, boxRect.width, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, Color.white, 0, 0);
            GUI.DrawTexture(new Rect(boxRect.x, boxRect.y + boxRect.height - 1, boxRect.width, 1), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, Color.white, 0, 0);
            GUI.DrawTexture(new Rect(boxRect.x, boxRect.y, 1, boxRect.height), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, Color.white, 0, 0);
            GUI.DrawTexture(new Rect(boxRect.x + boxRect.width - 1, boxRect.y, 1, boxRect.height), Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, Color.white, 0, 0);
            if (bugSendLogs)
            {
                var checkStyle = new GUIStyle(bugLabelStyle) { fontSize = 16, fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleCenter };
                GUI.Label(boxRect, "<color=#FFFFFF>X</color>", checkStyle);
            }
            // Label sits inside the toggle hit area.
            GUI.Label(new Rect(togX + 28, y + 428, togW - 32, 26),
                      I18n.Tr("Attach game logs (recommended)"),
                      bugLabelStyle);
            // Preview button far to the right of the toggle hit area + a gap.
            float prevX = togX + togW + 16;
            if (GUI.Button(new Rect(prevX, y + 428, 140, 24), I18n.Tr("Preview logs"), bugButtonStyle))
            {
                OpenLogViewer();
            }

            // Status line
            if (!string.IsNullOrEmpty(_bugSubmission.Status))
                GUI.Label(new Rect(x, y + 460, w, 20), _bugSubmission.Status, bugLabelStyle);

            // Buttons
            bool disabled = !_bugSubmission.CanSubmit || string.IsNullOrEmpty(bugDescription) || bugDescription.Trim().Length < 4;
            GUI.enabled = _bugSubmission.CanSubmit;
            if (GUI.Button(new Rect(x, y + h - 44, 120, 30), I18n.Tr("Cancel"), bugButtonStyle))
            {
                bugModalOpen = false; GUI.enabled = true; return;
            }
            GUI.enabled = !disabled;
            if (GUI.Button(new Rect(x + w - 160, y + h - 44, 160, 30),
                           !_bugSubmission.CanSubmit ? I18n.Tr("Submitting...") : I18n.Tr("Submit Report"),
                           bugButtonStyle))
            {
                SubmitBugReportNow();
            }
            GUI.enabled = true;
        }

        /// <summary>
        /// NOTHING PROPORTIONAL TO THE LOGS RUNS ON THE GAME THREAD here either
        /// (night of 2026-10-19: the form built a 3.3 M-char bundle inline and
        /// held one frame for 907 ms in a live 1v2 game; the other seats saw a
        /// 1.7 s gap in this seat's stream). The split is the automatic
        /// upload's:
        ///
        ///   MAIN THREAD, on Submit: the form fields, CaptureLogBundleInputs
        ///   (three paths and the audio snapshot) and starting the worker.
        ///   WORKER: the capped reads, the assembly, the scrub, the JSON body,
        ///   its UTF-8 bytes and the transport's body-key check.
        ///   MAIN THREAD, from the always-on tick (PumpBugFormBundle): the
        ///   [LOG-SCRUB] line and handing the finished bytes to the same
        ///   POST /api/v1/bug-reports request the form always sent.
        ///
        /// The pump runs from Plugin's persistent tick, not from the modal's
        /// OnGUI, so a report whose page is closed while it builds is still
        /// sent, as the old synchronous send always was.
        /// </summary>
        private static void SubmitBugReportNow()
        {
            string pendingStatus = "<color=#88CCFF>" + I18n.Tr("Submitting...") + "</color>";
            if (!_bugSubmission.Begin(pendingStatus) || _bugFormJob.Busy) return;
            var sw = System.Diagnostics.Stopwatch.StartNew();
            string sid = MatchTracker.LocalSteamId;
            string name = MatchTracker.LocalDisplayName ?? "";
            string desc = (bugDescription ?? "").Trim();
            string repro = (bugRepro ?? "").Trim();
            string sev = BUG_SEVERITIES[Mathf.Clamp(bugSeverityIdx, 0, BUG_SEVERITIES.Length - 1)];
            string cat = BUG_CATEGORIES[Mathf.Clamp(bugCategoryIdx, 0, BUG_CATEGORIES.Length - 1)];
            if (string.IsNullOrEmpty(sid))
            {
                // ApiClient.SubmitBugReport's own first refusal, kept.
                OnBugReportAnswer(false, "steam_id missing");
                return;
            }
            LogBundleInputs inputs = bugSendLogs ? CaptureLogBundleInputs() : null;
            string modVersion = Plugin.ModVersion;
            string gameVersion = ApiClient.SafeApplicationVersion();
            double captureMs = sw.Elapsed.TotalMilliseconds;

            bool started = _bugFormJob.Start("SCR-BugFormBundle", () =>
            {
                var r = new BugFormBundle { CaptureMs = captureMs };
                var bsw = System.Diagnostics.Stopwatch.StartNew();
                string logBundle = null;
                if (inputs != null)
                {
                    var info = new LogBundleCore.ComposeInfo();
                    logBundle = ComposeLogBundle(inputs, info);
                    r.Scrubbed = info.Scrubbed;
                    r.Diagnostic = info.Diagnostic;
                    r.ComposeThreadId = info.ThreadId;
                }
                string body = ApiClient.BuildBugReportBody(sid, name, modVersion, gameVersion,
                                                           desc, repro, sev, cat, logBundle);
                r.Body = System.Text.Encoding.UTF8.GetBytes(body);
                r.Probe = ApiClient.SensitiveBodyProbe(body);
                r.BuildMs = bsw.Elapsed.TotalMilliseconds;
                return r;
            },
            // The type name only: an exception message from a file read can
            // carry the path that produced it, and it has not been scrubbed.
            ex => new BugFormBundle { Failure = ex.GetType().Name, CaptureMs = captureMs });
            if (!started)
                FailBugReportBuild("could not start the report builder");
        }

        /// <summary>What the bug form's worker hands back. Immutable once published.</summary>
        private sealed class BugFormBundle
        {
            internal byte[] Body;
            internal string Probe;
            internal int Scrubbed;
            internal string Diagnostic;
            internal string Failure;
            internal int ComposeThreadId;
            internal double CaptureMs, BuildMs;
        }

        private static readonly LogBundleCore.OffMainJob<BugFormBundle> _bugFormJob =
            new LogBundleCore.OffMainJob<BugFormBundle>();

        /// <summary>MAIN THREAD, once a frame from Plugin's persistent tick.
        /// Hands a finished bug-form bundle to the request; O(1) apart from
        /// the transport copying the finished bytes.</summary>
        internal static void PumpBugFormBundle()
        {
            int workerId;
            var r = _bugFormJob.TakeFinished(out workerId);
            if (r == null)
            {
                if (workerId != 0)
                    FailBugReportBuild("the report could not be built");
                return;
            }
            var sw = System.Diagnostics.Stopwatch.StartNew();
            if (r.Failure != null)
            {
                Plugin.Log.LogWarning("[BUG-REPORT] the report could not be built (" + r.Failure + ")");
                FailBugReportBuild("the report could not be built");
                return;
            }
            if (!string.IsNullOrEmpty(r.Diagnostic))
            {
                LastScrubReplacements = r.Scrubbed;
                if (r.Scrubbed < 0) Plugin.Log.LogError(r.Diagnostic);
                else Plugin.Log.LogInfo(r.Diagnostic);
            }
            ApiClient.SubmitBugReportBody(r.Body, r.Probe, OnBugReportAnswer);
            LogBundleThreadLine("bug form", r.ComposeThreadId, workerId, r.CaptureMs, r.BuildMs,
                                sw.Elapsed.TotalMilliseconds, r.Body?.Length ?? 0);
        }

        /// <summary>The positive signal of the off-main build: which thread
        /// composed the bundle against the registered main thread, and what
        /// the main thread spent. A compose on the main thread is a WARNING
        /// (the freeze is back), never silent.</summary>
        internal static void LogBundleThreadLine(string producer, int composeThreadId, int workerThreadId,
                                                 double captureMs, double buildMs, double handoffMs, int bodyBytes)
        {
            int main = LogBundleCore.MainThreadId;
            bool onMain = composeThreadId != 0 && composeThreadId == main;
            string line = string.Format(System.Globalization.CultureInfo.InvariantCulture,
                "[LOG-BUNDLE] {0}: composed on thread {1} (worker {2}, main {3}){4}; main thread: capture {5:F2} ms, hand-off {6:F2} ms; worker build {7:F0} ms; body {8} bytes",
                producer, composeThreadId, workerThreadId, main, onMain ? " ON THE MAIN THREAD" : " off the main thread",
                captureMs, handoffMs, buildMs, bodyBytes);
            if (onMain) Plugin.Log.LogWarning(line); else Plugin.Log.LogInfo(line);
        }

        private static void OnBugReportAnswer(bool ok, string resp)
        {
            if (ok)
            {
                // Pull bug_number out of the response so the user sees a
                // human-friendly ID they can quote in chat.
                int bn = ApiClient.ExtractJsonIntPublic(resp ?? "", "bug_number");
                _bugSubmission.Answer(bn > 0
                    ? I18n.TrF("<color=#88FF88>Sent! Thank you. Filed as <b>#{0}</b>.</color>", bn)
                    : I18n.Tr("<color=#88FF88>Sent! Thank you.</color>"));
                bugDescription = "";
                bugRepro = "";
                string notif = bn > 0 ? I18n.TrF("Bug report sent. Thanks! (#{0})", bn)
                                      : I18n.Tr("Bug report sent. Thanks!");
                ShowNotification(notif, new Color(0.5f, 1f, 0.5f), 5f);
                bugModalOpen = false;
            }
            else
            {
                _bugSubmission.Answer(BugReportFailureStatus(resp));
            }
        }

        private static void FailBugReportBuild(string reason)
        {
            _bugSubmission.BuildFailure(BugReportFailureStatus(reason));
        }

        private static string BugReportFailureStatus(string resp)
        {
            // Keep the existing translated failure template and raw server detail.
            return "<color=#FF6666>"
                 + I18n.TrF("Failed: {0}", (resp ?? "").Replace("\n", " "))
                 + "</color>";
        }

        // Builds the bug-report log bundle: previous-session BepInEx snapshot
        // + current BepInEx + Unity, each capped INDIVIDUALLY so all three
        // are represented. Without per-section budgets the post-concat
        // ApiClient cap would tail-trim, losing the BepInEx logs (usually the
        // triage signal) when Unity's log happened to be large.
        //
        // Budget split (upper bounds per file, unchanged):
        //   BepInEx current     1.5M  — most important for live diagnosis
        //   BepInEx prev        1.0M  — crash-on-prior-launch context
        //   Unity Player.log    1.0M  — engine-side hint when needed
        //
        // HEAD AND TAIL (night of 2026-10-19, bug 447): a capped file keeps
        // its first LogBundleCore.HEAD_KEEP_CHARS (the boot banner, the
        // cr_build line, the Harmony patch summary) and its last part up to
        // its cap, with one [LOG-CAP] line naming the omitted byte range and
        // the file's size. The tail-only read cut the build identity out of
        // every capped LogOutput.log.
        //
        // FITTING THE SENDER CAP: the section caps total 3.5M characters,
        // exactly ApiClient.BUG_REPORT_LOG_CAP_CHARS, including cap markers.
        // Section headers and the audio self-check add to that total, and
        // scrubbing can expand it. LogBundleCore.Compose reserves every
        // required section head and reduces the current, previous and Unity
        // TAIL windows against the actual scrubbed lengths. A successful
        // bundle is within the cap before either builder receives it; a
        // required-head payload that cannot fit is withheld.
        // The audio self-check still rides at the END.
        private const int BUNDLE_CAP_BEP_CURRENT = 1_500_000;
        private const int BUNDLE_CAP_BEP_PREV    = 1_000_000;
        private const int BUNDLE_CAP_UNITY       = 1_000_000;

        /// <summary>Replacement count from the most recent bug-form bundle
        /// scrub, written on the main thread by PumpBugFormBundle. The
        /// automatic upload does NOT read it: it takes the count its own
        /// compose hands back, so two bundles in flight cannot report each
        /// other's figure.</summary>
        internal static int LastScrubReplacements { get; private set; }

        /// <summary>Everything a log bundle needs that can only be read on the
        /// GAME THREAD, captured as plain values. The three log paths walk the
        /// assembly location and Application.persistentDataPath; the audio
        /// self-check reads AudioListener, PlayerPrefs and the vanilla mixer.
        /// None of that is legal off the main thread, and all of it is O(1) —
        /// which is what lets the expensive half run somewhere else.</summary>
        internal sealed class LogBundleInputs
        {
            internal string BepPath;
            internal string BepPrevPath;
            internal string UniPath;
            internal string AudioSnapshot;
        }

        /// <summary>MAIN THREAD. A fixed, small amount of work: three path
        /// computations and one audio snapshot. Nothing here scales with the
        /// size of a log.</summary>
        internal static LogBundleInputs CaptureLogBundleInputs()
        {
            var i = new LogBundleInputs();
            try { i.BepPath = BepInExLogPath(); } catch { }
            try { i.BepPrevPath = BepInExLogPreviousPath(); } catch { }
            try { i.UniPath = UnityLogPath(); } catch { }
            // Bug 337: the audio self-check rides at the END of the bundle.
            // SubmitBugReport keeps the tail-most window of the text, so a
            // block at the head could be trimmed away with the oldest log.
            try { i.AudioSnapshot = AudioSelfCheck.Snapshot(); }
            catch (Exception ex) { i.AudioSnapshot = "(audio self-check unavailable: " + ex.GetType().Name + ")"; }
            return i;
        }

        /// <summary>THREAD-SAFE by contract, and WORKER THREAD ONLY by use:
        /// both producers (the bug form, SubmitBugReportNow, and the automatic
        /// upload, AutoLogUpload.OnRoomLeft) run it through
        /// LogBundleCore.OffMainJob, and <paramref name="info"/> records the
        /// thread it ran on so the [LOG-BUNDLE] line can say so. It touches NO
        /// Unity API, NO Photon state, NO logger and NO mutable static: every
        /// input arrives in <paramref name="inputs"/> and every output leaves
        /// through <paramref name="info"/> or the return value.
        ///
        /// THE scrub site is inside: both senders ship this exact text, and
        /// the section headers embed the log FILE PATHS, so the scrub runs
        /// after they are appended. info.Scrubbed is -1 when the scrub could
        /// not complete; the returned text is then the withheld-content
        /// sentence, never the unscrubbed bundle. info.Diagnostic is the line
        /// the CALLER logs once it is back on the main thread.</summary>
        internal static string ComposeLogBundle(LogBundleInputs inputs, LogBundleCore.ComposeInfo info)
        {
            if (inputs == null) inputs = new LogBundleInputs();
            return LogBundleCore.Compose(inputs.BepPath, inputs.BepPrevPath, inputs.UniPath, inputs.AudioSnapshot,
                                         BUNDLE_CAP_BEP_CURRENT, BUNDLE_CAP_BEP_PREV, BUNDLE_CAP_UNITY,
                                         ApiClient.BUG_REPORT_LOG_CAP_CHARS,
                                         (string text, out int n) => LogScrub.Scrub(text, out n),
                                         info);
        }

        // Walks from the plugin assembly's location back to <ROUNDS>/BepInEx/.
        // Assembly is at <ROUNDS>/BepInEx/plugins/CompetitiveRounds/CompetitiveRounds.dll
        // so two GetDirectoryName calls land at <ROUNDS>/BepInEx/plugins, and one more
        // step up gets us to <ROUNDS>/BepInEx (where LogOutput.log lives by default).
        private static string BepInExDir()
        {
            try
            {
                string asm = typeof(Plugin).Assembly.Location;
                if (string.IsNullOrEmpty(asm)) return null;
                string pluginsDir = Path.GetDirectoryName(Path.GetDirectoryName(asm));
                if (string.IsNullOrEmpty(pluginsDir)) return null;
                return Path.GetDirectoryName(pluginsDir);
            }
            catch { return null; }
        }

        private static string GameRoot()
        {
            try
            {
                string bep = BepInExDir();
                return string.IsNullOrEmpty(bep) ? null : Path.GetDirectoryName(bep);
            }
            catch { return null; }
        }

        private static string BepInExLogPath()
        {
            string bep = BepInExDir();
            if (string.IsNullOrEmpty(bep)) return null;
            return Path.Combine(bep, "LogOutput.log");
        }

        // Public accessor for Plugin.Awake — needs to snapshot the current log
        // to LogOutput-prev.log at Application.quitting so the previous-session
        // crash data is recoverable after a relaunch (BepInEx 5 truncates the
        // active log on every startup by default, so without this snapshot the
        // crash trace is lost the moment the player reopens to file a report).
        public static string BepInExLogPathPublic() => BepInExLogPath();

        // Path to the previous-session snapshot. Always returned (caller checks
        // existence) so Plugin.Awake can write there at quit time.
        public static string BepInExLogPreviousPath()
        {
            string bep = BepInExDir();
            return string.IsNullOrEmpty(bep) ? null : Path.Combine(bep, "LogOutput-prev.log");
        }

        private static string UnityLogPath()
        {
            // Unity writes Player.log to LocalLow\Landfall Games\ROUNDS\Player.log
            // on a fresh ROUNDS install. Also try the legacy <ROUNDS>/output_log.txt
            // for backwards compatibility.
            try
            {
                string root = GameRoot();
                if (!string.IsNullOrEmpty(root))
                {
                    string legacy = Path.Combine(root, "output_log.txt");
                    if (System.IO.File.Exists(legacy)) return legacy;
                }
                string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                if (!string.IsNullOrEmpty(localApp))
                {
                    foreach (var publisher in new[] { "Landfall Games", "Landfall" })
                    {
                        string p = Path.GetFullPath(Path.Combine(localApp, "..", "LocalLow", publisher, "ROUNDS", "Player.log"));
                        if (System.IO.File.Exists(p)) return p;
                    }
                }
            }
            catch { }
            return null;
        }

        // ── Log viewer modal ────────────────────────────────────────────
        // Night of 2026-10-19 sweep: the viewer used to read three 400k
        // tails on the game thread at Open and at Refresh, asked the file
        // system for the Unity log path on every OnGUI event (UnityLogPath
        // probes File.Exists), and laid out one label of up to 400,000
        // characters on every OnGUI event. Now the paths are captured once
        // at Open or Refresh, the reads and the line split run on a worker
        // (LogBundleCore.OffMainJob), and only the lines inside the scroll
        // viewport are drawn, so a frame's cost no longer scales with the log.
        private static bool logViewerOpen = false;
        /// <summary>Ask 14: the player report form opens this preview and leaves
        /// Escape and the mouse to it while it is up.</summary>
        internal static bool LogViewerOpen { get { return logViewerOpen; } }
        private static int logViewerTab = 0;     // 0=BepInEx, 1=BepInEx-prev, 2=Unity
        private static Vector2 logViewerScroll;
        private static string[][] logViewerLines = new string[3][];
        private static string[] logViewerPaths = new string[3];
        private static GUIStyle logViewerStyle, logViewerTabStyle, logViewerTabActiveStyle;
        private const int LOG_VIEWER_TAIL_CHARS = 400_000;
        private const float LOG_VIEWER_LINE_H = 14f;
        private const int LOG_VIEWER_LINE_DRAW_CHARS = 1000;

        private sealed class LogViewerRead
        {
            internal string[] Paths;
            internal string[][] Lines;
            internal int[] Chars;
        }

        private static readonly LogBundleCore.OffMainJob<LogViewerRead> _logViewerJob =
            new LogBundleCore.OffMainJob<LogViewerRead>();
        private static readonly LogBundleCore.ReadRequestLatch _logViewerRequests =
            new LogBundleCore.ReadRequestLatch();

        internal static void OpenLogViewer()
        {
            logViewerOpen = true;
            StartLogViewerRead();
        }

        /// <summary>MAIN THREAD: coalesce open and refresh requests.</summary>
        private static void StartLogViewerRead()
        {
            _logViewerRequests.Request();
        }

        /// <summary>MAIN THREAD: the three paths (cheap), then the worker.</summary>
        private static bool DispatchLogViewerRead()
        {
            var paths = new string[3];
            try { paths[0] = BepInExLogPath(); } catch { }
            try { paths[1] = BepInExLogPreviousPath(); } catch { }
            try { paths[2] = UnityLogPath(); } catch { }
            logViewerPaths = paths;
            return _logViewerJob.Start("SCR-LogViewerRead", () =>
            {
                var r = new LogViewerRead { Paths = paths, Lines = new string[3][], Chars = new int[3] };
                for (int i = 0; i < 3; i++)
                {
                    string text = ApiClient.ReadLogTail(paths[i], maxChars: LOG_VIEWER_TAIL_CHARS);
                    r.Chars[i] = text?.Length ?? 0;
                    r.Lines[i] = SplitViewerLines(text);
                }
                return r;
            }, ex => null);
        }

        /// <summary>WORKER THREAD. Lines without their CR, each cut to what a
        /// row can show; null for an empty text.</summary>
        private static string[] SplitViewerLines(string text)
        {
            if (string.IsNullOrEmpty(text)) return null;
            string[] lines = text.Split('\n');
            for (int i = 0; i < lines.Length; i++)
            {
                string l = lines[i];
                if (l.Length > 0 && l[l.Length - 1] == '\r') l = l.Substring(0, l.Length - 1);
                if (l.Length > LOG_VIEWER_LINE_DRAW_CHARS) l = l.Substring(0, LOG_VIEWER_LINE_DRAW_CHARS) + " ...";
                lines[i] = l;
            }
            return lines;
        }

        /// <summary>MAIN THREAD: consume a finished read before dispatching a pending refresh.</summary>
        private static void PumpLogViewerRead()
        {
            int wid;
            var r = _logViewerRequests.Pump(_logViewerJob, DispatchLogViewerRead, out wid);
            if (r == null) return;
            logViewerLines = r.Lines;
            logViewerPaths = r.Paths;
            Plugin.Log.LogInfo($"[BUG-REPORT-VIEWER] bep_path={r.Paths[0]} bep_chars={r.Chars[0]}; " +
                               $"prev_path={r.Paths[1]} prev_chars={r.Chars[1]}; " +
                               $"uni_path={r.Paths[2]} uni_chars={r.Chars[2]}");
        }

        private static void DrawLogViewerModal()
        {
            if (!logViewerOpen) return;
            if (!NativeUI.IsOpen) { logViewerOpen = false; return; }
            PumpLogViewerRead();
            if (logViewerStyle == null)
            {
                logViewerStyle = new GUIStyle(GUI.skin.label)
                { fontSize = 12, richText = false, alignment = TextAnchor.UpperLeft, wordWrap = false };
                logViewerTabStyle = new GUIStyle(GUI.skin.button) { fontSize = 13 };
                logViewerTabActiveStyle = new GUIStyle(GUI.skin.button)
                {
                    fontSize = 13, fontStyle = FontStyle.Bold,
                    normal = { background = Texture2D.whiteTexture, textColor = Color.black },
                    hover  = { background = Texture2D.whiteTexture, textColor = Color.black },
                };
            }

            var ev = Event.current;
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            { logViewerOpen = false; ev.Use(); return; }

            float w = Mathf.Min(Screen.width - 60, 1100);
            float h = Mathf.Min(Screen.height - 80, 720);
            float x = (Screen.width - w) / 2f, y = (Screen.height - h) / 2f;
            GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, 0.55f), 0, 0);
            GUI.DrawTexture(new Rect(x - 10, y - 10, w + 20, h + 20), Texture2D.whiteTexture,
                            ScaleMode.StretchToFill, true, 0, new Color(0.05f, 0.06f, 0.08f, PageBackdropRules.Opaque), 0, 0);

            GUI.Label(new Rect(x, y, w, PlayerReportUI.LabelH(24f, bugLabelStyle ?? GUI.skin.label)), I18n.Tr("<b>Game logs (tail)</b> — included with your report when the box is checked."),
                      bugLabelStyle ?? GUI.skin.label);

            // Tab labels kept short so they fit inside the buttons without clipping
            // — earlier "BepInEx (previous session)" cut off the trailing "n)".
            if (GUI.Button(new Rect(x, y + 28, 160, 26), I18n.Tr("BepInEx (current)"),
                           logViewerTab == 0 ? logViewerTabActiveStyle : logViewerTabStyle))
                logViewerTab = 0;
            if (GUI.Button(new Rect(x + 168, y + 28, 180, 26), I18n.Tr("BepInEx (prev session)"),
                           logViewerTab == 1 ? logViewerTabActiveStyle : logViewerTabStyle))
                logViewerTab = 1;
            if (GUI.Button(new Rect(x + 356, y + 28, 140, 26), I18n.Tr("Unity / Game"),
                           logViewerTab == 2 ? logViewerTabActiveStyle : logViewerTabStyle))
                logViewerTab = 2;
            if (GUI.Button(new Rect(x + w - 200, y + 28, 90, 26), I18n.Tr("Refresh"), logViewerTabStyle))
            {
                StartLogViewerRead();
            }
            if (GUI.Button(new Rect(x + w - 100, y + 28, 100, 26), I18n.Tr("Close"), logViewerTabStyle))
            { logViewerOpen = false; return; }

            int tab = Mathf.Clamp(logViewerTab, 0, 2);
            string[] lines = logViewerLines != null ? logViewerLines[tab] : null;
            string path = logViewerPaths != null ? logViewerPaths[tab] : null;
            string message = null;
            if (lines == null || lines.Length == 0)
            {
                if (_logViewerJob.Busy)
                    message = "...";
                else if (tab == 1)
                    message = I18n.TrF("(no previous-session log yet — gets written by the mod when ROUNDS is closed cleanly, so on first ever launch this is empty)\n\nExpected path: {0}",
                                       path ?? I18n.Tr("unknown"));
                else
                    message = I18n.TrF("(no log content read from: {0})", path ?? I18n.Tr("unknown path"));
            }

            float bodyY = y + 64;
            float bodyH = h - 70;
            // Wide content rect so horizontal scrolling works for very long lines.
            float contentW = w - 30;
            if (message != null)
            {
                logViewerScroll = GUI.BeginScrollView(new Rect(x, bodyY, w, bodyH),
                                                      logViewerScroll,
                                                      new Rect(0, 0, contentW, bodyH - 12));
                GUI.Label(new Rect(4, 4, contentW - 8, bodyH - 16), message, logViewerStyle);
                GUI.EndScrollView();
                return;
            }
            // A line's box holds the line and the style's padding (fold fix 1, F3); the lines stay a
            // LOG_VIEWER_LINE_H apart, so a box reaches under the next line, where it draws nothing.
            float lineBoxH = PlayerReportUI.LabelH(LOG_VIEWER_LINE_H + 6f, logViewerStyle);
            float contentH = Mathf.Max(bodyH - 12, lines.Length * LOG_VIEWER_LINE_H + 4f + (lineBoxH - LOG_VIEWER_LINE_H));
            logViewerScroll = GUI.BeginScrollView(new Rect(x, bodyY, w, bodyH),
                                                  logViewerScroll,
                                                  new Rect(0, 0, contentW, contentH));
            // Only the rows inside the viewport: the frame's cost is bounded by
            // the window height, not by the length of the log.
            int first = Mathf.Max(0, Mathf.FloorToInt((logViewerScroll.y - 4f) / LOG_VIEWER_LINE_H));
            int count = Mathf.CeilToInt(bodyH / LOG_VIEWER_LINE_H) + 2;
            int last = Mathf.Min(lines.Length, first + count);
            for (int i = first; i < last; i++)
                GUI.Label(new Rect(4, 4 + i * LOG_VIEWER_LINE_H, contentW - 8, lineBoxH), lines[i], logViewerStyle);
            GUI.EndScrollView();
        }

        // True when some OTHER uGUI/TMP text input field has focus — used to avoid stealing
        // T while the user is already typing into a different chat (Photon / another mod /
        // ROUNDS' own future chat). Detected via the EventSystem singleton's selected object;
        // we look for any component whose type name ends in "InputField" so we don't depend
        // on uGUI being a compile-time reference.
        private static Type s_eventSystemType;
        private static System.Reflection.PropertyInfo s_eventSystemCurrentProp;
        private static System.Reflection.PropertyInfo s_eventSystemSelectedProp;
        private static bool IsAnotherTextInputActive()
        {
            try
            {
                if (s_eventSystemType == null)
                {
                    foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
                    {
                        s_eventSystemType = asm.GetType("UnityEngine.EventSystems.EventSystem");
                        if (s_eventSystemType != null) break;
                    }
                    if (s_eventSystemType == null) return false;
                    var bf = System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Static;
                    s_eventSystemCurrentProp = s_eventSystemType.GetProperty("current", bf);
                    s_eventSystemSelectedProp = s_eventSystemType.GetProperty("currentSelectedGameObject",
                        System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance);
                }
                var current = s_eventSystemCurrentProp?.GetValue(null);
                if (current == null) return false;
                var selected = s_eventSystemSelectedProp?.GetValue(current) as GameObject;
                if (selected == null) return false;
                if (!selected.activeInHierarchy) return false;
                foreach (var co in selected.GetComponents<Component>())
                {
                    if (co == null) continue;
                    string n = co.GetType().Name;
                    if (n != "InputField" && n != "TMP_InputField" && !n.EndsWith("InputField"))
                        continue;
                    // v1.33 root fix (Sid's item 5, "chat sometimes disables itself"):
                    // the old check used isActiveAndEnabled, but a field stays SELECTED
                    // + enabled long after the user stops typing (ROUNDS never clears
                    // EventSystem.currentSelectedGameObject) — so T went permanently
                    // dead after touching any input field. isFocused is the signal
                    // that actually means "this field is consuming keystrokes": true
                    // only while the caret is live. Both InputField and TMP_InputField
                    // expose it; unknown InputField-ish types fall back to the old
                    // conservative isActiveAndEnabled check.
                    var focProp = co.GetType().GetProperty("isFocused",
                        System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance);
                    if (focProp != null)
                    {
                        if ((bool)focProp.GetValue(co)) return true;
                        continue;
                    }
                    var isAEProp = co.GetType().GetProperty("isActiveAndEnabled",
                        System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance);
                    if (isAEProp != null && (bool)isAEProp.GetValue(co)) return true;
                }
                return false;
            }
            catch { return false; }
        }

        // ── Vanilla "Enter" chat detection (bug #128) ────────────
        // ROUNDS' own chat is `DevConsole`. Its Update() is literally
        //     if (Input.GetKeyDown(KeyCode.Return)) ToggleConsole();
        // and ToggleConsole() does
        //     inputField.gameObject.SetActive(!active);
        //     isTyping = inputField.gameObject.activeSelf;
        //     GameManager.lockInput = isTyping;
        // so `DevConsole.isTyping` is a game-authored, exact "the Enter chat is
        // consuming keystrokes" signal. That — and ONLY that — may suppress our
        // T chat: the old active-combat gate was a bandaid that made T dead for
        // the whole match (Sid's report).
        //
        // Read by reflection rather than as a direct `DevConsole.isTyping`: the
        // type carries a `public TMP_InputField inputField` field and this csproj
        // deliberately references no TMPro assembly (learning #15). Reflection
        // also degrades the right way — a failed lookup returns false, i.e.
        // "vanilla chat is not typing", i.e. our chat stays available.
        private static System.Reflection.FieldInfo s_devConsoleIsTyping;
        private static bool s_devConsoleLookedUp;
        private static System.Reflection.FieldInfo DevConsoleIsTypingField()
        {
            if (s_devConsoleLookedUp) return s_devConsoleIsTyping;
            s_devConsoleLookedUp = true;
            try
            {
                Type dc = null;
                foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
                {
                    try { dc = asm.GetType("DevConsole"); } catch { }
                    if (dc != null) break;
                }
                if (dc != null)
                    s_devConsoleIsTyping = dc.GetField("isTyping",
                        System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Static);
            }
            catch { }
            // Learning #83: a reflection lookup that silently fails is a
            // forever-no-op. Say which way it went, once, at first use.
            Plugin.Log.LogInfo(s_devConsoleIsTyping != null
                ? "[CHAT] Vanilla chat detection armed (DevConsole.isTyping)"
                : "[CHAT] DevConsole.isTyping NOT found — T chat will not defer to the Enter chat");
            return s_devConsoleIsTyping;
        }

        /// <summary>True while ROUNDS' OWN Enter chat is consuming keystrokes.
        /// Masked while we hold the flag ourselves (see SetGameplayInputLock) so
        /// this always answers the question it's named after.</summary>
        private static bool IsVanillaChatTyping()
        {
            try
            {
                var f = DevConsoleIsTypingField();
                if (f == null) return false;
                return (bool)f.GetValue(null) && !weHoldTypingFlag;
            }
            catch { return false; }
        }

        /// <summary>True while EITHER chat box is taking keystrokes. The telemetry
        /// and achievement input gates need this rather than just our own box:
        /// a left-click to place the caret in ROUNDS' Enter chat still counted as
        /// a shot fired, which is the accuracy DENOMINATOR (#137).</summary>
        public static bool AnyChatTyping => chatInputOpen || quickChatOpen || IsVanillaChatTypingRaw();

        // The vanilla box's own truth, unmasked — used both by AnyChatTyping and
        // as the authoritative value to restore isTyping to when we let go.
        private static bool IsVanillaChatTypingRaw()
        {
            try
            {
                var f = DevConsoleIsTypingField();
                return f != null && (bool)f.GetValue(null);
            }
            catch { return false; }
        }

        // Is vanilla's chat input field ACTUALLY on screen? `isTyping` is a
        // mirror we may be holding, but `inputField.gameObject.activeSelf` is
        // what ToggleConsole itself derives isTyping from, so it is the only
        // honest answer to "does vanilla currently own a text box?" — and
        // therefore the only safe value to restore isTyping to (a blind `false`
        // can leave a live, focused vanilla field with gameplay input ON).
        // Reached as a plain Component so no TMPro reference is needed.
        private static object s_devConsoleInstance;
        private static System.Reflection.FieldInfo s_devConsoleField;
        private static bool VanillaChatBoxActive()
        {
            try
            {
                Type dc = DevConsoleIsTypingField()?.DeclaringType;
                if (dc == null) return false;
                var inst = s_devConsoleInstance as UnityEngine.Object;
                if (inst == null)
                {
                    s_devConsoleInstance = UnityEngine.Object.FindObjectOfType(dc);
                    inst = s_devConsoleInstance as UnityEngine.Object;
                    if (inst == null) return false;
                }
                if (s_devConsoleField == null)
                    s_devConsoleField = dc.GetField("inputField",
                        System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Instance);
                var field = s_devConsoleField?.GetValue(s_devConsoleInstance) as Component;
                return field != null && field.gameObject.activeSelf;
            }
            catch { return false; }
        }

        /// <summary>True while vanilla's chat box is on screen — used by the
        /// ToggleConsole guard so Enter can ALWAYS close a genuinely-open vanilla
        /// box even if our own box somehow stayed open at the same time.</summary>
        internal static bool VanillaChatBoxOnScreen => VanillaChatBoxActive();

        // While our chat box has focus we hold ROUNDS' own two "a text field owns
        // the keyboard" flags — exactly the pair DevConsole.ToggleConsole sets:
        //
        //   GameManager.lockInput  — GeneralInput.Update() early-returns on it
        //                            before reading Move/Aim/shoot/block, so
        //                            typing "wasd" can't drive the player.
        //   DevConsole.isTyping    — PlayerAssigner.LateUpdate() early-returns on
        //                            it before its raw Space/B reads, so a SPACE
        //                            inside a message can't ready-up or spawn a
        //                            local player. lockInput does NOT cover that
        //                            path; only isTyping does.
        //
        // Deliberately NOT PlayerManager.SetInputActive — that path NREs on
        // half-wired players (learning #75). Asserted every IMGUI frame from our
        // own state so no early-return path can strand the flags on; ROUNDS also
        // zeroes both on scene load / quit-to-menu, which is a free self-heal.
        private static bool gameplayInputLockHeld;
        private static bool weHoldTypingFlag;
        private static void SetGameplayInputLock(bool on)
        {
            try
            {
                if (on)
                {
                    gameplayInputLockHeld = true;
                    GameManager.lockInput = true;
                    var f = DevConsoleIsTypingField();
                    if (f != null) { f.SetValue(null, true); weHoldTypingFlag = true; }
                }
                else if (gameplayInputLockHeld)
                {
                    gameplayInputLockHeld = false;
                    // Restore to what VANILLA wants, never to a blind false.
                    // If DevConsoleToggleGuardPatch failed to attach (learning
                    // #83 — per-class patch failures are non-fatal and only
                    // logged), an Enter could have opened the real box under us;
                    // clearing both flags then would leave a live, focused
                    // vanilla text field with gameplay input fully ENABLED —
                    // WASD would type AND move. inputField.activeSelf is the
                    // same source ToggleConsole itself derives isTyping from.
                    bool vanillaWants = VanillaChatBoxActive();
                    if (weHoldTypingFlag)
                    {
                        weHoldTypingFlag = false;
                        var f = DevConsoleIsTypingField();
                        if (f != null) f.SetValue(null, vanillaWants);
                    }
                    GameManager.lockInput = vanillaWants;
                }
            }
            catch { gameplayInputLockHeld = false; weHoldTypingFlag = false; }
        }

        // Bug #128 / spec FINDING 6: every assert and release of the two input
        // flags lives inside DrawChatInput, which is the EIGHTH call in DrawUI —
        // and Plugin.OnGUI has no try/catch. A throw in any earlier overlay while
        // the box is open would mean DrawChatInput never runs again, stranding
        // lockInput + isTyping true and the ToggleConsole guard armed: no
        // movement, no shooting, no ready-up, and no way to open the vanilla chat
        // to break out (learnings #75/#82's exact symptom, self-inflicted).
        // So: stamp every draw, and force-close from two paths that cannot be
        // starved by a mid-DrawUI throw — the very top of DrawUI, and Tick().
        private static float chatDrawStampedAt = -999f;
        internal static void TickChatLockWatchdog()
        {
            try
            {
                if (!chatInputOpen && !gameplayInputLockHeld) return;
                if (Time.unscaledTime - chatDrawStampedAt < 0.5f) return;
                Plugin.Log.LogWarning("[CHAT] chat box went unrendered for >0.5s — "
                                      + "force-closing and releasing the input lock");
                quickChatOpen = false;   // the popup shares the lock (§2.6)
                DwClose();               // so does the E wheel (round-3 PLAUSIBLE-low)
                // Forced close: an upstream throw starved the renderer. The
                // player never ended their message, so keep it (F4).
                CloseChatInput(discardDraft: false);
            }
            catch { }
        }

        // Aug-3 review F4: a half-typed message survives an INCIDENTAL close.
        // Every path that stops rendering the box funnels through
        // CloseChatInput (see its summary) and CloseChatInput used to clear the
        // text unconditionally — so opening the "Change view" / "Typing
        // channel" pickers, which register as ArtistPromptOpen modals and trip
        // the modal guard below, silently ate whatever the player had typed.
        // The distinction is INTENT, not call site: a successful send ends the
        // message, so it discards; a close FORCED on us (a modal taking the
        // keyboard, vanilla's Enter box, the liveness watchdog) stashes it and
        // the next open resumes. #382 moved ESCAPE from the first group to the
        // second: a player pressing Esc to look something up had not finished
        // their message either, and it is the consent-revoked path — not Esc —
        // that still has to hard-discard.
        private static string chatDraftStash;
        private static float chatDraftStashAt = -999f;
        /// <summary>Which typing channel the stashed draft was written for.
        /// A draft belongs to an audience, so the resume is keyed on this and
        /// not just on the TTL. Null means "stashed before a channel was
        /// resolvable", which only matches another null.</summary>
        private static string chatDraftStashChannel;
        /// <summary>Which ACCOUNT wrote the stashed draft, captured when it is
        /// stashed. Null means "stashed before an identity was resolvable", and
        /// only matches another null.
        ///
        /// <para>DropChatOnAccountChange is still the primary guarantee and this
        /// does not replace it. It is the arm for the case that hook cannot cover:
        /// the hook fires on a RESOLVED transition, and a transition that is never
        /// observed — a resolution failure, a restart inside the TTL, an ordering
        /// the transition detector does not see — leaves a stash whose channel
        /// still matches, which is the whole test the reader used to apply. Storing
        /// what the reader needs where the reader is means one missed hook is not
        /// also a missed guarantee (r2 LOW).</para></summary>
        private static string chatDraftStashIdentity;
        // NO IDENTITY FENCE LIVES HERE ANY MORE (r5 method change). Two generation
        // counters used to guard this — one stamped on the stash, one on the open
        // editor — each compared against ApiClient.IdentityEpoch at the moment the
        // text was about to be used. Three findings landed inside that scheme in a
        // single round: the close path stamped the NEW epoch onto A's text; the
        // `/report` and `/mute` commands dispatch BEFORE the submit comparison, so
        // a line composed as A filed a report under B; and an ordinary FIRST
        // resolution of the local id (unknown -> A, nobody's account changed)
        // advanced the epoch and discarded a legitimate draft.
        //
        // A comparison made where the text is USED has to be repeated at every such
        // place and is only ever as good as the worst one — and one of them was
        // three statements too late. The guarantee is now enforced where the text
        // STOPS BELONGING TO ITS AUTHOR: an account change destroys the stash and
        // the live box together (DropChatOnAccountChange below), so no later reader
        // has to ask, and no future caller can forget to. A first resolution is not
        // an account change and deliberately does not fire it —
        // GameStateWatcher.NoteIdentityTransition already separates the two
        // structurally, which is what makes this both cheaper and correct where the
        // counter was not.
        /// <summary>Window during which the box says a draft came back (#382).</summary>
        private static float chatResumeNoticeUntil = -999f;
        private static GUIStyle chatResumeStyle;
        // Ceiling on a resumed draft. The stash only ever bridges an
        // involuntary interruption — a picker round-trip, a yield to vanilla
        // chat — which is a seconds-scale detour, so 3 minutes is generous for
        // "went to look at the channel list and came back" while being far too
        // short to resurrect a forgotten line in what is effectively a later
        // sitting. Time.unscaledTime is the right clock here: monotonic from
        // game start, unaffected by scene loads AND by the pick-phase slow-mo
        // that makes Time.time crawl (#221).
        private const float CHAT_DRAFT_STASH_TTL = 180f;

        /// <summary>Destroy everything the player composed under the consent
        /// they just withdrew: the held stash AND whatever is sitting in the open
        /// box, the same pair DropChatOnAccountChange below destroys. Called from
        /// the consent-revoke path itself so the hard-discard does not depend on
        /// the chat loop running a frame later -- a revoke arriving while the draw
        /// path is throwing would otherwise never reach the guard that drops it.
        /// That guard is also what empties the open line, so a revoke it never
        /// reached used to leave the typed line in the box (v1.41.0 beta round 3
        /// finding 9, and an r2 MEDIUM on the 886bed8 client half: the guarantee
        /// is "nothing composed under the old consent survives it", and half of
        /// "composed" lives in the live field). RunChatRevokeSentinel below checks
        /// all three.
        ///
        /// <para>The shared teardown is reached through CloseChatInput rather than
        /// repeated here, so a future field added to one is not missing from the
        /// other. By the time it is called the stash is gone and the live text is
        /// empty, so none of its branches can re-stash anything. The resume-caret
        /// window needs no line of its own: it is armed only while the box is open,
        /// and CloseChatInput disarms it. So this method's own assignments are
        /// exactly DropChatOnAccountChange's, which is what keeps the two pinned
        /// equal; closing a box that is open is CloseChatInput's job.</para></summary>
        internal static void DropChatDraftOnRevoke()
        {
            bool hadText = !string.IsNullOrEmpty(chatDraftStash)
                        || !string.IsNullOrEmpty(chatInputText);
            DropStash();
            chatInputText = "";
            chatResumeNoticeUntil = -999f;
            if (chatInputOpen) CloseChatInput(discardDraft: true);
            if (hadText)
                Plugin.Log.LogInfo("[CHAT] data consent revoked — the held draft and the open line were discarded");
        }

        /// <summary>The resolved account CHANGED — not merely resolved for the
        /// first time. Everything the previous account composed is destroyed
        /// outright: the stash AND whatever is sitting in the open box. That is
        /// what makes "a line written as A can never leave as B" true without a
        /// single reader checking for it.
        ///
        /// <para>Called from GameStateWatcher.NoteIdentityTransition's
        /// account-change branch, which is the only place that can tell a switch
        /// apart from a first resolution. Fencing this on the identity epoch
        /// instead could not: the same counter advances for both.</para></summary>
        internal static void DropChatOnAccountChange()
        {
            bool hadText = !string.IsNullOrEmpty(chatDraftStash)
                        || !string.IsNullOrEmpty(chatInputText);
            DropStash();
            chatInputText = "";
            chatResumeNoticeUntil = -999f;
            if (hadText)
            {
                Plugin.Log.LogInfo("[CHAT] account changed — the held draft and the open line were discarded");
                try { ShowNotification(I18n.Tr("Account changed — message not sent."),
                                       Color.yellow, 4f); } catch { }
            }
        }

        /// <summary>Forget the stash and everything that described it, in one place
        /// so a future field cannot be added and then left behind by one of the
        /// several paths that drop it. The TIMESTAMP is part of "everything that
        /// described it" — leaving it set meant a dropped stash still carried the
        /// age of the text that no longer existed (r5 finding).</summary>
        private static void DropStash()
        {
            chatDraftStash = null;
            chatDraftStashChannel = null;
            chatDraftStashIdentity = null;
            chatDraftStashAt = -999f;
        }

        /// <summary>Round 3 finding 9's self-test. Seeds the open line, the held
        /// stash and the resume notice with synthetic values, calls
        /// DropChatDraftOnRevoke -- the method the consent-revoke path calls --
        /// and checks that each of them reads empty afterwards, for an open line
        /// alone, a stash alone, and both. The five fields are put back as they
        /// were whatever happens, so a real draft outlives the test; the [CHAT]
        /// discard lines it causes are its own. Nothing is sent.</summary>
        internal static string RunChatRevokeSentinel(out bool pass)
        {
            const string tag = "[CHAT-REVOKE-SENTINEL]";
            string keepText = chatInputText, keepStash = chatDraftStash, keepChannel = chatDraftStashChannel;
            float keepAt = chatDraftStashAt, keepNotice = chatResumeNoticeUntil;
            var failures = new List<string>();
            int checks = 0;
            try
            {
                foreach (string state in new[] { "open line only", "stash only", "open line and stash" })
                {
                    bool line = state != "stash only", stash = state != "open line only";
                    chatInputText = line ? "sentinel: a line typed before the revoke" : "";
                    chatDraftStash = stash ? "sentinel: a draft held before the revoke" : null;
                    chatDraftStashChannel = stash ? "sentinel" : null;
                    chatDraftStashAt = stash ? Time.unscaledTime : -999f;
                    chatResumeNoticeUntil = Time.unscaledTime + 60f;
                    DropChatDraftOnRevoke();
                    checks++;
                    if (!string.IsNullOrEmpty(chatInputText)) failures.Add(state + ": the open line survived");
                    checks++;
                    if (chatDraftStash != null || chatDraftStashChannel != null || chatDraftStashAt >= 0f)
                        failures.Add(state + ": the stash survived");
                    checks++;
                    if (chatResumeNoticeUntil > Time.unscaledTime) failures.Add(state + ": the resume notice survived");
                }
            }
            finally
            {
                chatInputText = keepText; chatDraftStash = keepStash; chatDraftStashChannel = keepChannel;
                chatDraftStashAt = keepAt; chatResumeNoticeUntil = keepNotice;
            }
            pass = failures.Count == 0;
            return pass
                ? tag + " PASS: " + checks + " checks (the open line, the stash and the resume notice all empty after a revoke, in each of 3 states)"
                : tag + " FAIL: " + string.Join("; ", failures.ToArray());
        }

        /// <summary>[Broadcast] TestChatRevokeSentinel's entry: runs the
        /// sentinel once and logs its line.</summary>
        internal static void DevChatRevokeSentinelTest()
        {
            try
            {
                bool pass;
                string line = RunChatRevokeSentinel(out pass);
                if (pass) Plugin.Log.LogInfo(line); else Plugin.Log.LogWarning(line);
            }
            catch (Exception ex)
            {
                Plugin.Log.LogWarning("[CHAT-REVOKE-SENTINEL] FAIL: threw " + ex.Message);
            }
        }

        /// <summary>Returns a stashed draft to resume, or "" when there is none, it
        /// has expired, or it belongs to a different channel.
        ///
        /// <para>Consumed on resume and on expiry — but NOT when the typing channel
        /// has moved since it was stashed. A draft is written for an audience, and
        /// resuming it into whatever channel happens to be selected now puts the
        /// player one Enter away from sending it to the wrong room (r2 finding).
        /// Holding it instead means switching back inside the TTL still gets it
        /// back, and switching away simply lets it age out.</para></summary>
        private static string TakeStashedDraft()
        {
            string d = chatDraftStash;
            if (string.IsNullOrEmpty(d)) { DropStash(); return ""; }
            if (Time.unscaledTime - chatDraftStashAt > CHAT_DRAFT_STASH_TTL) { DropStash(); return ""; }
            // DIFFERENT ACCOUNT -> destroy it. Unlike the channel case below this is
            // never "hold it, they might come back": the identity edge means the
            // person who wrote the line is gone, and handing their text to whoever
            // signed in next is the one outcome this whole mechanism must not have.
            //
            // This paragraph described a rule that WAS NOT HERE (r2 LOW): the check
            // below it was the channel comparison, and nothing in this function read
            // an identity at all, because the guarantee had been moved wholesale to
            // DropChatOnAccountChange. That hook is still the primary mechanism; this
            // is the arm for a transition it never observes. A resolvable identity
            // that differs from the one the text was written under destroys the
            // stash, and so does a resolvable identity over a stash that names NO
            // writer — null matches only null, which is what the field's own doc
            // has always claimed. An UNRESOLVED identity NOW is the case that is
            // not evidence of a change and is deliberately not treated as one —
            // that is the first-resolution shape the hook already refuses to fire
            // on. The two are not symmetric on purpose: an unknown reader leaves
            // the question open, an unknown WRITER answers it against resuming.
            string writer = chatDraftStashIdentity;
            string reader = null;
            try { reader = MatchTracker.LocalSteamId; } catch { }
            bool readerResolved = !string.IsNullOrEmpty(reader) && reader != "unknown";
            if (readerResolved
                && !string.IsNullOrEmpty(writer)
                && !string.Equals(writer, reader, StringComparison.Ordinal))
            {
                Plugin.Log.LogInfo("[CHAT] a held draft belonged to a different account — discarded unread");
                DropStash();
                return "";
            }
            // A NULL writer only matches a null reader — the rule the field's own
            // doc states, and which the reader did not apply: a stash written
            // before identity resolution was handed to whatever account resolved
            // afterwards, as long as the channel and the TTL still matched.
            // "Stashed before an identity was resolvable" is not evidence that the
            // line was THIS account's; it is the absence of evidence either way,
            // and a draft is not worth resuming into an account that cannot be
            // shown to have written it. The reverse case is deliberately NOT
            // symmetric: an unresolved READER over a known writer keeps the stash,
            // because that is the first-resolution shape DropChatOnAccountChange
            // also refuses to treat as a change.
            //
            // What the refusal costs (#430): a draft typed in the seconds before
            // the local id resolves is dropped instead of resumed. That window is
            // bounded by sign-in, and the alternative is the one outcome this
            // mechanism exists to prevent.
            if (readerResolved && string.IsNullOrEmpty(writer))
            {
                Plugin.Log.LogInfo("[CHAT] a held draft was written before any account was resolved — "
                    + "discarded unread rather than resumed under the account that has resolved since");
                DropStash();
                return "";
            }
            string now = null;
            try { now = ChatClient.SendChannel; } catch { }
            if (!string.Equals(chatDraftStashChannel ?? "", now ?? "", StringComparison.Ordinal))
                return "";                      // different audience: keep it, do not resume it here
            DropStash();
            return d;
        }

        /// <summary>Closes the chat box and releases the gameplay-input lock.
        /// Every path that stops rendering the box must come through here.
        /// <paramref name="discardDraft"/> is deliberately REQUIRED, not
        /// defaulted: a future close path that quietly inherits the wrong
        /// intent is exactly how F4 happened, so every caller has to say which
        /// it is.</summary>
        private static void CloseChatInput(bool discardDraft)
        {
            if (discardDraft)
            {
                // Discard the draft for THIS channel — not a stash being held back
                // because the typing channel moved. That one is a different message
                // for a different room; the player abandoning an empty box here has
                // not abandoned it, and deleting it was undoing the hold-back the
                // line above exists for (r3 finding). Only a POSITIVELY different
                // channel earns the reprieve: if the current channel cannot be read
                // we cannot tell them apart, and losing a draft beats resuming one
                // into a room it was not written for.
                string now = null;
                try { now = ChatClient.SendChannel; } catch { }
                bool belongsElsewhere = chatDraftStashChannel != null && now != null
                    && !string.Equals(chatDraftStashChannel, now, StringComparison.Ordinal);
                if (!belongsElsewhere) DropStash();
            }
            // Only overwrite the stash when there is something to stash. The
            // modal and consent guards call this EVERY frame the modal is up,
            // and by the second call chatInputText is already "" — an
            // unconditional write there would erase the draft one frame after
            // saving it, which is the original bug with extra steps.
            // Never stash without consent. The revoke path drops the stash, but it
            // is not the only order events can arrive in: the epoch bump and the
            // DataConsentGranted flip are separated by a dozen statements, and a
            // watchdog close landing in that window wrote a NEW stash carrying the
            // post-revoke epoch — one the fence would then happily accept (r4
            // finding). A close during a revoke keeps nothing.
            else if (!Plugin.DataConsentGranted) DropStash();
            else if (!string.IsNullOrEmpty(chatInputText) && chatInputText.Trim().Length > 0)
            {
                chatDraftStash = chatInputText;
                chatDraftStashAt = Time.unscaledTime;
                chatDraftStashChannel = null;
                chatDraftStashIdentity = null;
                try { chatDraftStashChannel = ChatClient.SendChannel; } catch { }
                try
                {
                    string who = MatchTracker.LocalSteamId;
                    if (!string.IsNullOrEmpty(who) && who != "unknown") chatDraftStashIdentity = who;
                }
                catch { }
            }
            chatInputOpen = false;
            chatJustOpened = false;
            chatInputText = "";
            // Item 13: never carry a half-observed hold into the next time the
            // box opens (item 17: the physical detector's state).
            Keybinds.ResetChatTap();
            // Disarm the resume-caret window with the box — it is re-armed by
            // the next open that actually resumes something. Same for the
            // "draft restored" notice: its deadline outlives the box by up to
            // four seconds, so a submit-then-reopen inside that window would
            // otherwise announce a restore over an empty field (r2 finding).
            chatCaretToEndUntil = -999f;
            chatResumeNoticeUntil = -999f;
            SetGameplayInputLock(false);
        }

        // ── Chat input (IMGUI overlay) ───────────────────────────
        // Lives over the native F5 menu so we don't need TMP_InputField reflection
        // just for a one-line send box. Press T with the menu open to focus; Enter
        // sends. Escape CLOSES WITHOUT SENDING AND KEEPS THE DRAFT (bug #382) --
        // it used to discard, and this line went on saying "cancels" after the
        // behaviour changed, one screen above the comment that calls that wording
        // false (r4 finding).
        private static bool chatInputOpen = false;
        /// <summary>True while the in-game chat IMGUI text field has focus. Used to
        /// suppress raw-key input tracking (Immovable Object achievement) so typing
        /// "wasd" in chat doesn't falsely flag movement.</summary>
        public static bool IsChatInputOpen => chatInputOpen;
        private static bool chatJustOpened = false;  // eats the 't' KeyDown-with-character event
        private static string chatInputText = "";
        private static GUIStyle chatStyle;

        // §2.6: display label for a send channel's WIRE value ("global" plus
        // one per language channel — the wire strings stay English everywhere;
        // this maps them for the chat header's {0} hole only).
        //
        // Item 13: this used to render "Global/ES/RU" while
        // NativeUI.ChatChannelDisplayName rendered "Global/Español/Русский" for
        // the SAME wire values, so the F5 Home picker and this header named the
        // channels differently. Both now use the endonyms. They are deliberately
        // NOT passed through Tr — a language names itself the same way in every
        // locale — and "ES"/"RU" were never translatable anyway (under the
        // extractor's 3-letter floor, #295c). "global" reads "English" rather
        // than "Global" because this label names the channel you are TYPING
        // into, and beside two endonyms the language is the useful word.
        private static string ChannelDisplayLabel(string channel)
        {
            switch (channel)
            {
                case "global": return I18n.Tr("English");
                case "es":     return "Español";
                case "ru":     return "Русский";
                case "uk":     return "Українська";
                case "sv":     return "Svenska";
                default:       return (channel ?? "").ToUpperInvariant();
            }
        }

        // Item 13: the send channel rotates through the FULL allowed set
        // (ChatClient.IsAllowedChannel), not just this locale's channel — an
        // English client can type into es/ru too, which is the whole point of
        // the change. Hoisted so the rotation allocates nothing per keystroke.
        // Must stay in sync with ChatClient.IsAllowedChannel: a channel the
        // client accepts but that is missing here is unreachable by the Alt
        // tap, and a persisted pick sitting outside this array makes the first
        // tap jump to "global" rather than to the next channel.
        private static readonly string[] ChatSendCycle = { "global", "es", "ru", "uk", "sv" };
        private static void CycleChatSendChannel()
        {
            string cur = ChatClient.SendChannel;
            int idx = -1;
            for (int i = 0; i < ChatSendCycle.Length; i++)
                if (ChatSendCycle[i] == cur) { idx = i; break; }
            // idx == -1 (a stale/unknown value) lands on "global".
            ChatClient.SendChannel = ChatSendCycle[(idx + 1) % ChatSendCycle.Length];
            chatHeaderCache = null;
            // The stash is resumed on OPEN, and the channel it is waiting for can
            // be selected without ever closing the box — so a draft held back for
            // "es" was unreachable by the only action that would recover it, and
            // the next Enter then deleted it as this channel's own abandoned
            // draft (r4 finding). Retry here, and only into an EMPTY field: the
            // player cycling channels mid-message is composing, and their text is
            // not something to overwrite.
            if (chatInputOpen && chatInputText.Length == 0)
            {
                string resumed = TakeStashedDraft();
                if (resumed.Length > 0)
                {
                    chatInputText = resumed;
                    chatCaretToEndUntil = Time.unscaledTime + 1f;
                    chatResumeNoticeUntil = Time.unscaledTime + 4f;
                }
            }
        }

        // F4 companion, armed only when a stashed draft is resumed. Runtime
        // IMGUI's TextEditor.DetectFocusChange calls OnFocus() -> SelectAll()
        // on a single-line field the frame after keyboard focus lands, which is
        // invisible for the normal empty open but would leave a RESUMED draft
        // fully selected — the player's first keystroke would then replace it,
        // i.e. the draft would look preserved and vanish anyway. Deadline (not
        // a bool) so it can never stick: if the editor never shows up we simply
        // stop trying after a second. See the block below the TextField.
        private static float chatCaretToEndUntil = -999f;
        // Header memo: TrF + string.Format on every IMGUI event (OnGUI runs
        // 2+ times a frame, #162) for a line that changes only when the send
        // channel, the locale, or the translation DATA changes.
        //
        // Aug-3 review F10: (channel, locale) was not a complete key. A server
        // pack arriving mid-session changes the effective translation without
        // touching either, so the header kept the bundled English/stale line
        // for as long as the box stayed open — the "cleared when the box opens"
        // escape hatch only bounded it to one chat session, and NativeUI's
        // repaint doesn't reach an IMGUI memo. I18n.CatalogueGeneration is
        // bumped by every path that changes the effective data (SetLocale,
        // ApplyPack, RegisterCatalogue, LoadCachedPack), so keying on it makes
        // the memo correct by construction rather than by enumeration.
        private static string chatHeaderCache, chatHeaderChan, chatHeaderLocale;
        private static int chatHeaderGen = -1;
        private static int chatHeaderKb = -1;
        private static GUIStyle chatHeaderStyle;

        private static void DrawChatInput()
        {
            // Liveness stamp for TickChatLockWatchdog — first statement, so it is
            // set even on the frames this method early-returns.
            chatDrawStampedAt = Time.unscaledTime;
            // Bug #128: T chat is available whenever the game is running —
            // menus, lobby, pick phase AND active combat. The previous
            // active-combat gate was a bandaid for "don't fight the Enter
            // chat"; the real gate is DevConsole.isTyping (below), and the
            // reason combat used to be excluded (typing would drive the
            // player) is handled properly now by holding ROUNDS' own
            // GameManager.lockInput while the box has focus.
            // Discard: consent has been revoked, so chat is gone entirely —
            // there is no "next open" to resume into, and holding the player's
            // typed text after they opted out is the wrong default (F4).
            // DropStash FIRST and unconditionally: consent revocation is the one
            // discard that must not be negotiable. CloseChatInput's discard now
            // spares a stash belonging to another typing channel (r3), and that
            // reprieve has no business surviving an opt-out — the epoch fence in
            // TakeStashedDraft would also catch it, but a rule this categorical
            // should not rest on a second mechanism being correct.
            if (!Plugin.DataConsentGranted) { DropStash(); CloseChatInput(discardDraft: true); return; }
            // Don't hijack T or M while a modal owns the screen. Two distinct
            // reasons, one guard: a modal with a text field needs 't'/'m' as
            // typed characters (lopi: typing "t" in Compare search opened chat),
            // and a modal WITHOUT one still must not have hotkeys acting behind
            // it. Position is why this guard is load-bearing rather than
            // cosmetic: DrawChatInput is the EIGHTH call in DrawUI and
            // DrawConfirm/DrawAdminPrompt (and every uGUI-backed modal) come
            // after it, so we see the key first and would consume it — the
            // modal never gets a say (#141/#200: a raw input path has to
            // consult modal state itself; nothing absorbs a keystroke for it).
            //
            // AnyModalOwnsInput is the shared set (see the property): this used
            // to be a hand-copied subset of it, and the generic yes/no confirm
            // was one of the flags it was missing — pressing M behind it cycled
            // and persisted the chat overlay mode and toasted about it.
            // The three *Focused flags are not modals (they are focus states on
            // an ordinary F5 field), so they stay stated here.
            //
            // CloseChatInput (not a bare return): a modal opening while the box
            // is up must not leave it "open" and holding the input lock with
            // nothing rendering it.
            // F4: this is THE incidental close — the two Aug-3 chat pickers
            // (Change view / Typing channel) are ArtistPromptOpen modals, so
            // clicking either used to eat the draft. Stashing here covers every
            // modal in the set at once, not just those two.
            if (AnyModalOwnsInput
                || compareSearchFocused
                // July 22 item 8: leaderboard search takes typed text too.
                || lbSearchFocused
                // Aug 6 item 2: the metric/card dropdown's search field.
                || pickerSearchFocused
                // Bug 263: the My Stats history search field (MANDATORY — a
                // 't' typed into any search box must never open T-chat).
                || histSearchFocused
                // Aug 23 r2: the Info library search field, same contract.
                || infoSearchFocused
                // Aug 31: the Card Stats search field, same contract.
                || cardStatsSearchFocused
                // ADMIN-UI-1: the admin pages' search field, same contract.
                || adminSearchFocused
                // BINDER-UI-1: the binder's search fields, same contract.
                || binderSearchFocused || binderPlayerSearchFocused
                // SHOP-REDESIGN-1: the shop's search field, same contract.
                || shopSearchFocused
                // Sept 6: the mail composer's subject/body fields, same contract (design B-4).
                || MailUI.AnyFieldFocused) { quickChatOpen = false; DwClose(); CloseChatInput(discardDraft: false); return; }

            var ev = Event.current;
            if (!chatInputOpen)
            {
                // Quick-chat guardian (#255 pattern): DrawQuickChat runs LATER
                // in the DrawUI chain, so a throw between here and there could
                // leave quickChatOpen set with nothing rendering it — and this
                // method's lock assert below would hold gameplay input hostage.
                // DrawChatInput is the reliable early runner, so it polices the
                // popup's liveness stamp.
                if (quickChatOpen && Time.unscaledTime - quickChatDrawStampedAt > 2f)
                {
                    Plugin.Log.LogWarning("[QUICKCHAT] popup went unrendered for >2s — force-closing");
                    quickChatOpen = false;
                }
                if (danceWheelOpen && Time.unscaledTime - danceWheelDrawStampedAt > 2f)
                {
                    Plugin.Log.LogWarning("[DANCE] wheel went unrendered for >2s — force-closing");
                    DwClose();
                }
                // Assert-from-state, SINGLE WRITER (#200): the desired lock
                // state is the union of every IMGUI surface that owns typing/
                // clicking — the T-chat box, the Q quick-chat wheel, and the
                // E dance wheel.
                SetGameplayInputLock(quickChatOpen || danceWheelOpen);
                // Vanilla's Enter chat owns the keyboard while it's open — T there
                // is a literal 't' in their message, not our hotkey (bug #128).
                if (IsVanillaChatTyping()) return;
                // Don't open the T chat if some OTHER text input already has focus — covers
                // any other uGUI/TMP InputField (another mod, a future ROUNDS field).
                // EventSystem.currentSelectedGameObject is non-null whenever a uGUI Selectable
                // owns focus; we additionally inspect it for any InputField-typed component so
                // we don't false-positive on plain buttons.
                if (IsAnotherTextInputActive()) return;
                if (Keybinds.Matches(KeybindRules.ChatOpen, ev))   // item 17: the bound key
                {
                    // Lockdown (design v3 S7): don't open a box whose submit
                    // would be refused — the system line IS the feedback, and
                    // it shows on the overlay whether or not F5 is open.
                    if (ChatClient.ChatLocked)
                    {
                        NativeUI.NotifyChatLockedAttempt();
                        ev.Use();
                        return;
                    }
                    chatInputOpen = true;
                    chatJustOpened = true;
                    // F4: resume a draft an incidental close stashed (one-shot,
                    // TTL-bounded, and only into the channel it was written
                    // for). "" when there is nothing to resume, which is the
                    // old behaviour.
                    chatInputText = TakeStashedDraft();
                    if (chatInputText.Length > 0)
                    {
                        chatCaretToEndUntil = Time.unscaledTime + 1f;
                        // Longer than the caret window on purpose: that one is
                        // disarmed the moment the editor is found, and this one
                        // has to stay up long enough to be read (bug #382).
                        chatResumeNoticeUntil = Time.unscaledTime + 4f;
                    }
                    Keybinds.ResetChatTap();
                    // Belt-and-suspenders re-derive. Since F10 the memo's key
                    // covers every input that can change the line (channel,
                    // locale, catalogue generation), so this is no longer the
                    // thing that picks up a mid-session translation pack — it
                    // just costs one TrF per opening and keeps the box honest
                    // if a future header input escapes the key.
                    chatHeaderCache = null;
                    ev.Use();
                    // Take the lock on the same frame the box opens, so the 't'
                    // that opened it can't also be read as gameplay input.
                    SetGameplayInputLock(true);
                }
                // Bugs 211 + 213: M cycles the overlay Normal -> Pinned ->
                // Muted. Deliberately placed INSIDE the !chatInputOpen branch
                // and AFTER the same guard sequence T passes (consent,
                // AnyModalOwnsInput, IsVanillaChatTyping, IsAnotherTextInput
                // Active) rather than inventing its own — which also means it
                // cannot fire while OUR box is open, where 'm' is a literal
                // character in the player's message. That claim only became
                // true with the shared modal set above: the guard it inherited
                // was a hand-copied SUBSET, so M did fire behind a confirm
                // dialog (Aug 12 UI review). No gameplay-input lock is taken:
                // this is a one-shot toggle, not a typing surface.
                else if (Keybinds.Matches(KeybindRules.ChatOverlayMode, ev))   // item 17
                {
                    CycleChatOverlayMode();
                    ev.Use();
                }
                return;
            }

            // Vanilla chat opening on top of ours (Enter is our submit key, so this
            // is only reachable if something else toggles DevConsole) — yield to it.
            // Yielding to vanilla is not the player ending their message (F4).
            if (IsVanillaChatTyping()) { CloseChatInput(discardDraft: false); return; }
            // Re-assert every frame: GameManager.lockInput is a shared global that
            // vanilla also writes, and GameManager.Start() zeroes it on every scene
            // load (which is also our free self-heal if we ever miss a release).
            SetGameplayInputLock(true);

            // Unity IMGUI fires TWO KeyDown events per physical key: one with
            // keyCode set, and a second with ev.character set to the typed Unicode.
            // ev.Use() on the first doesn't stop the second. Skip the TextField
            // render for one frame so the 't' character event has no receiver.
            if (chatJustOpened)
            {
                chatJustOpened = false;
                if (ev != null && ev.type == EventType.KeyDown) ev.Use();
                return;
            }

            if (chatStyle == null)
            {
                chatStyle = new GUIStyle(GUI.skin.textField) { fontSize = 16 };
            }

            // Intercept Enter/Escape BEFORE TextField sees them — otherwise TextField
            // swallows the keystroke and our handlers never fire.
            bool submit = false, cancel = false;
            if (ev != null && ev.type == EventType.KeyDown)
            {
                // Item 17: the channel tap is no longer read here. IMGUI's
                // events are per OnGUI pass and lose key identity on the
                // character half of each pair; CompetitiveUI.Tick reads the
                // bound ChatChannel key physically, once a frame.
                if (ev.keyCode == KeyCode.Return || ev.keyCode == KeyCode.KeypadEnter)
                {
                    submit = true; ev.Use();
                }
                else if (ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
                {
                    cancel = true; ev.Use();
                }
                else if (ev.keyCode == KeyCode.Tab)
                {
                    // Tab no longer cycles (a tap of Alt does), but keep swallowing it:
                    // unconsumed, IMGUI treats Tab as focus navigation and would
                    // yank the caret out of the box mid-message.
                    ev.Use();
                }
            }

            // ── Position (item 13) ────────────────────────────────────────
            // Sid: "the T-chat popup lays overtop of some of the text box
            // text ... probably move the typing box since I like the spot for
            // the messages themselves." So the MESSAGE LIST does not move; the
            // input assembly moves BELOW it.
            //
            // The assembly has a 60px band to live in, and TWO invariants:
            //   TOP    >= the message panel's bottom edge. DrawInGameChat
            //             anchors that panel at Screen.height - 90 and grows
            //             it UPWARD, so the top may not go above H-90.
            //   BOTTOM <= the F5 menu's bottom bar, a 26px row that sits at
            //             roughly Screen.height - 30 (the box renders over the
            //             open menu, so it must not bury Discord / Update /
            //             Refresh).
            //
            // The old box was a 56px field with a 24px backdrop overhang on
            // top, so the assembly spanned H-154 .. H-44 and its top 64px sat
            // straight through the message panel — the reported overlap.
            // Shrinking the field to 34 is what buys the room to move down:
            //
            //   pad 3 + header 18 + gap 2 + field 34 + pad 3 = 60 total
            //   backdrop  H-90 .. H-30   (exactly the free band)
            //   header    H-87 .. H-69   (INSIDE the backdrop)
            //   field     H-67 .. H-33
            //
            // Other neighbours below: the spectator roster line occupies
            // H-28..H-6 (right-aligned from Screen.width-420) and the debug
            // input overlay sits at H-14. Both are clear of H-30.
            const float ChatInPadTop = 3f, ChatInHeaderH = 18f, ChatInGap = 2f;
            const float ChatInFieldH = 34f, ChatInPadBot = 3f;
            const float ChatInBackdropH = ChatInPadTop + ChatInHeaderH + ChatInGap
                                        + ChatInFieldH + ChatInPadBot;   // 60
            // Clamp so the assembly cannot run off a narrow window; a no-op at
            // every resolution at or above 1040 wide.
            float w = Mathf.Min(1000f, Screen.width - 40f);
            float h = ChatInFieldH;
            float x = 20;
            float bdTop = Screen.height - 90f;                 // == message panel bottom
            float headerY = bdTop + ChatInPadTop;
            float y = headerY + ChatInHeaderH + ChatInGap;     // field top

            GUI.DrawTexture(new Rect(x - 6, bdTop, w + 12, ChatInBackdropH),
                Texture2D.whiteTexture, ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, 0.82f), 0, 0);
            // Item 13: ONE header for every locale — the cycle is ungated now,
            // so the old "English clients get a shorter line with no channel
            // name" branch would hide the very feature it needs to announce.
            string hdrChan = ChatClient.SendChannel;
            string hdrLoc = I18n.Locale;
            int hdrGen = I18n.CatalogueGeneration;   // F10 — see the memo's note
            int hdrKb = Keybinds.Revision;   // item 17: the line names the bound channel key
            if (chatHeaderCache == null || hdrChan != chatHeaderChan
                || hdrLoc != chatHeaderLocale || hdrGen != chatHeaderGen || hdrKb != chatHeaderKb)
            {
                chatHeaderChan = hdrChan; chatHeaderLocale = hdrLoc; chatHeaderGen = hdrGen; chatHeaderKb = hdrKb;
                // "Esc to cancel" became a false statement when Esc started
                // keeping the draft (bug #382) — the line has to say what the
                // key now does, so this key changes with the behaviour.
                chatHeaderCache = I18n.TrF(
                    "Chat [{0}]  —  Enter to send, Esc keeps your draft, {1} switches channel",
                    ChannelDisplayLabel(hdrChan), NativeUI.KeybindRowFace(KeybindRules.ChatChannel));
            }
            // Overflow clipping + no wrap on the header: it is a TRANSLATED
            // line in an 18px box (2px tighter than before), and OS-fallback
            // glyphs (Cyrillic/CJK) have taller metrics than Gravity at the
            // same point size — under the global Truncate default that renders
            // the whole line BLANK (#292/#297). Same font and size as before;
            // only clipping and wrapping change, and the bleed lands in the
            // backdrop's own 3px pad.
            if (chatHeaderStyle == null)
                chatHeaderStyle = new GUIStyle(GUI.skin.label)
                { wordWrap = false, clipping = TextClipping.Overflow };
            GUI.Label(new Rect(x, headerY, w, ChatInHeaderH), chatHeaderCache, chatHeaderStyle);

            // Bug #382, second half: a resumed draft used to come back in
            // SILENCE. Entering a game already stashed correctly, but the box
            // vanished and the text only reappeared if the player happened to
            // press T again inside the TTL — which from their seat is
            // indistinguishable from having been deleted. Say it out loud.
            // Drawn separately rather than folded into chatHeaderCache on
            // purpose: it is transient, and the header memo's key is supposed
            // to cover everything that can change that line.
            // Time AND a field that still holds the restored text. The deadline alone
            // described a moment, not a state: select-all-delete inside the window
            // left "draft restored" sitting over an empty box, saying the opposite of
            // what the player had just done (r3 finding).
            if (Time.unscaledTime < chatResumeNoticeUntil && chatInputText.Length > 0)
            {
                if (chatResumeStyle == null)
                    chatResumeStyle = new GUIStyle(GUI.skin.label)
                    {
                        wordWrap = false,
                        clipping = TextClipping.Overflow,
                        alignment = TextAnchor.MiddleRight,
                    };
                GUI.Label(new Rect(x, headerY, w, ChatInHeaderH),
                          I18n.Tr("draft restored"), chatResumeStyle);
            }

            GUI.SetNextControlName("CRChat");
            chatInputText = GUI.TextField(new Rect(x, y, w, h), chatInputText ?? "", 480, chatStyle);
            GUI.FocusControl("CRChat");

            // F4: collapse the focus-gain SelectAll to an append caret for a
            // RESUMED draft (see chatCaretToEndUntil). Focus lands a frame or
            // two after the box opens, so poll until the editor holding OUR
            // exact text turns up, then disarm. The text equality is the guard
            // against touching some other control's editor if keyboardControl
            // is stale — and this only ever runs inside the 1s window opened by
            // a non-empty restore, never on a normal open.
            if (Time.unscaledTime < chatCaretToEndUntil)
            {
                try
                {
                    // Fully qualified: an unqualified TextEditor could bind to a
                    // type in Assembly-CSharp or a future using.
                    int kc = GUIUtility.keyboardControl;
                    var te = kc != 0
                        ? GUIUtility.GetStateObject(typeof(UnityEngine.TextEditor), kc)
                            as UnityEngine.TextEditor
                        : null;
                    if (te != null && te.text == chatInputText)
                    {
                        te.cursorIndex = te.selectIndex = (chatInputText ?? "").Length;
                        chatCaretToEndUntil = -999f;
                    }
                }
                catch { chatCaretToEndUntil = -999f; }
            }

            if (submit)
            {
                string text = (chatInputText ?? "").Trim();
                if (!string.IsNullOrEmpty(text))
                {
                    // Local mute commands. Stays on this client only — never sent to the server.
                    // /mute <name>     hides that display name's messages from THIS client's chat log
                    // /unmute <name>   removes the mute
                    // /muted           prints the current mute list as a system line
                    if (text.StartsWith("/mute ", StringComparison.OrdinalIgnoreCase) ||
                        text.StartsWith("/unmute ", StringComparison.OrdinalIgnoreCase) ||
                        text.Equals("/muted", StringComparison.OrdinalIgnoreCase))
                    {
                        NativeUI.HandleMuteCommand(text);
                    }
                    else if (text.StartsWith("/report ", StringComparison.OrdinalIgnoreCase))
                    {
                        // §2.6 v1 moderation groundwork: files a bug-report row
                        // with the local chat lines mentioning that name.
                        NativeUI.HandleReportCommand(text);
                    }
                    else if (ChatClient.ChatLocked)
                    {
                        // Lockdown (design v3 S7): the lock can land WHILE the
                        // box is open (the T-key gate below only covers opening).
                        // Local /mute//report commands above stay usable — they
                        // never reach the server. The draft is deliberately
                        // discarded with the close below, same as a normal send.
                        NativeUI.NotifyChatLockedAttempt();
                    }
                    // No identity comparison here, deliberately. An account change
                    // has already destroyed this text before it could reach any of
                    // these branches — see DropChatOnAccountChange. A check placed
                    // at this point sat BELOW the /mute and /report dispatches
                    // above it and never covered them (r5 finding).
                    else
                    {
                        ChatClient.Send(GameStateWatcher.LocalSteamId,
                                        GameStateWatcher.LocalDisplayName,
                                        text);
                        Plugin.Log.LogInfo($"[CHAT] -> sent: {text}");
                    }
                }
                // Sent (or consumed as a slash command) — the message is over.
                CloseChatInput(discardDraft: true);
            }
            else if (cancel)
            {
                // Bug #382 — Esc KEEPS the draft. It used to be treated as the
                // discard gesture, on the reasoning that Esc ends the message.
                // The field refuted the premise: in ROUNDS Esc is the MENU
                // gesture, so a player leaving a match presses it while the box
                // is open and our overlay swallows it — and this was the one
                // close path that destroyed the draft AND the stash, i.e. the
                // exact path "leaving a game deletes what you were typing"
                // travels. It is no different in kind from the modal and
                // watchdog closes that already stash; the only thing that ever
                // made it different was that assumption about intent (LEARNING
                // #351 — the guarantee a comment asserts is written from the one
                // state its author had in mind; NOT bug report #351, which is a
                // separate, unclaimed report about chat rendering breaking after a
                // menu-thickness change. The two share a number and nothing else,
                // and this hunk addresses bug report #382 alone).
                //
                // A deliberate discard is still one keystroke away: Esc, then
                // do not press T again — the stash ages out on its own TTL and
                // nothing was sent. What is no longer possible is losing a long
                // message to a keypress aimed at the game menu.
                CloseChatInput(discardDraft: false);
            }
        }

        // ── Quick chat (§2.6, Aug 31 rework: HOLD-Q radial wheel) ─────────
        // HOLD Q in an online room to open a Fortnite-style wheel; the mouse
        // DIRECTION from screen center picks a sector (no button precision
        // needed — Sid: "direction matters more than clicking"); RELEASING Q
        // (or clicking) sends the highlighted phrase. The bottom sector opens
        // a second "More" wheel in click-to-send mode for the rarely-used
        // phrases (social/recruiting lines + emoticons). The phrase KEY is
        // sent over Photon (QuickChat.Send); every recipient renders it in
        // their OWN locale. While open, the same gameplay-input lock as the
        // T-chat box is held (asserted by DrawChatInput, the single writer),
        // so a click or release can never also fire the gun / raise a block
        // — the "absorbs shooting/blocking through the clicks" requirement.
        // The 1-9 digit selection and the old list panel are RETIRED.
        private static bool quickChatOpen = false;
        private static float quickChatDrawStampedAt = -999f;
        public static bool IsQuickChatOpen => quickChatOpen;

        // Wheel state. Stage 0 = main (hold-release), stage 1 = More (click).
        private static int qcStage;
        private static bool qcClickMode;
        // Broadcast-only PAINT pin for headless layout verification (#420 —
        // synthetic clicks cannot reach the overlay). Bypasses ONLY the
        // in-room gate; sends still refuse offline, so nothing can leak.
        internal static bool DevWheelPin;
        internal static void DevReleaseQuickChatWheel() { DevWheelPin = false; QcClose(); }
        internal static void DevForceQuickChatWheel(int stage)
        {
            quickChatOpen = true; qcStage = stage; qcClickMode = true;
            qcHighlight = -1; qcOpenedAt = Time.unscaledTime; DevWheelPin = true;
        }
        private static int qcHighlight = -1;      // sector index, -1 = dead zone
        private static float qcOpenedAt;
        private static Texture2D qcDiscTex;
        private static GUIStyle qcLabelStyle, qcLabelHiStyle, qcHintStyle;

        // Main wheel: 8 sectors, index 0 at 12 o'clock, clockwise. Entries are
        // wire ids into QuickChat.Phrases; -1 = the "More" category sector.
        // GG and Hi! reuse REWORDED ids 1/12 so old clients still render them
        // (see the Phrases table's comment).
        private static readonly int[] QC_MAIN =
            { 1, 3, 2, 14, -1, 15, 0, 12 };
        // More wheel (click mode): social/recruiting + courtesy + emoticons.
        private static readonly int[] QC_MORE =
            { 16, 17, 18, 19, 5, 6, 4, 10, 9, 20, 21, 22 };

        private static bool qcFontProbed;
        private static void QcEnsureStyles()
        {
            if (qcDiscTex == null) qcDiscTex = BuildFfaDotTexture(false, "CR_QcDisc");
            // One-shot glyph-coverage evidence (round-2 review G3): the wheels
            // render through IMGUI, which never sees the TMP OS fallback
            // (#110), so ru/uk labels depend on THIS font's own coverage.
            if (!qcFontProbed)
            {
                qcFontProbed = true;
                try
                {
                    // style.font null = inherit GUI.skin.font; both null =
                    // Unity's builtin default (the font the T-chat overlay
                    // already renders live Russian player chat with).
                    var f = GUI.skin.label.font != null ? GUI.skin.label.font : GUI.skin.font;
                    Plugin.Log.LogInfo($"[QC] IMGUI font '{(f != null ? f.name : "builtin-default")}' cyrillic={(f != null ? f.HasCharacter('я').ToString() : "n/a-builtin")}");
                }
                catch { }
            }
            if (qcLabelStyle == null)
                qcLabelStyle = new GUIStyle(GUI.skin.label)
                { fontSize = 14, alignment = TextAnchor.MiddleCenter, richText = true, clipping = TextClipping.Overflow, wordWrap = false };
            if (qcLabelHiStyle == null)
                qcLabelHiStyle = new GUIStyle(GUI.skin.label)
                { fontSize = 16, fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleCenter, richText = true, clipping = TextClipping.Overflow, wordWrap = false };
            if (qcHintStyle == null)
                qcHintStyle = new GUIStyle(GUI.skin.label)
                { fontSize = 12, alignment = TextAnchor.MiddleCenter, richText = true, clipping = TextClipping.Overflow };
        }

        /// <summary>Sector label for a wheel entry: the phrase (Tr'd). What
        /// you read is what sends — the label IS the message text now (Sid,
        /// Sept 1: the mod line must spell out the full name on the ring, not
        /// an "SCR mod" shorthand; the pills size themselves to the text).
        /// Only the discord-community line keeps a short ring label, since
        /// its full sentence and the discord link occupy adjacent sectors.</summary>
        private static string QcLabel(int id)
        {
            if (id == -1) return I18n.Tr("More...");
            if (id < 0 || id >= QuickChat.Phrases.Length) return "?";
            string p = QuickChat.Phrases[id];
            if (id == 17) return I18n.Tr("Join Competitive Rounds!");
            return I18n.Tr(p);
        }

        private static void QcClose()
        {
            quickChatOpen = false; qcStage = 0; qcHighlight = -1; qcClickMode = false;
        }

        private static void QcSend(int id)
        {
            if (id >= 0 && id < QuickChat.Phrases.Length)
            {
                // Toast only the refusals the player can act on; a fence or
                // spectator refusal stays silent (LastRefusal contract).
                if (!QuickChat.Send(id))
                {
                    if (QuickChat.LastRefusal == "cooldown")
                        ShowNotification(I18n.Tr("Quick chat is on cooldown - one message every couple of seconds."),
                                         new Color(1f, 0.8f, 0.4f), 2f);
                    else if (QuickChat.LastRefusal == "no_body")
                        ShowNotification(I18n.Tr("Quick chat works once you are in a game with your character spawned."),
                                         new Color(1f, 0.8f, 0.4f), 2f);
                }
            }
            QcClose();
        }

        // ── Hold-E dance wheel (Aug 31 item 5) ───────────────────────────
        // Same radial machinery as the Q wheel, over the OWNED dances only.
        // Opens only when a dance could actually play (participant seat,
        // DanceEmotes.WindowOpen — since Sept 1 that includes mid-battle; the
        // dancer's own inputs lock for the duration, see DanceEmotes.cs)
        // and a local body exists to dance with (offline sandbox included:
        // Send() has a local install path there). Mutually exclusive with the
        // Q wheel via both wheels' exclusion lists.
        private static bool danceWheelOpen = false;
        private static float danceWheelDrawStampedAt = -999f;
        internal static bool IsDanceWheelOpen => danceWheelOpen;
        private static int dwHighlight = -1;
        private static float dwOpenedAt;
        private static bool dwClickMode;
        private static int[] dwIds;   // owned dance indexes, captured at open

        private static void DwClose()
        {
            danceWheelOpen = false; dwHighlight = -1; dwClickMode = false; dwIds = null;
        }

        // Broadcast-only PAINT pin (#420) — all defined dances regardless of
        // ownership (Send still refuses unowned, so nothing can leak).
        internal static bool DevDanceWheelPin;
        internal static void DevForceDanceWheel()
        {
            var all = new int[DanceEmotes.Defs.Length];
            for (int i = 0; i < all.Length; i++) all[i] = i;
            danceWheelOpen = true; dwIds = all;
            dwHighlight = -1; dwClickMode = true; dwOpenedAt = Time.unscaledTime;
            DevDanceWheelPin = true;
        }
        internal static void DevReleaseDanceWheel() { DevDanceWheelPin = false; DwClose(); }

        private static void DwSend(int danceIdx)
        {
            if (!DanceEmotes.Send(danceIdx))
                ShowNotification(I18n.Tr("Dance is on cooldown - try again in a moment."),
                                 new Color(1f, 0.8f, 0.4f), 2f);
            DwClose();
        }

        private static void DrawDanceWheel()
        {
            danceWheelDrawStampedAt = Time.unscaledTime;
            if (!Plugin.DataConsentGranted) { DwClose(); return; }
            // Same modal exclusions as the Q wheel, PLUS the Q wheel itself.
            if (chatInputOpen || AnyModalOwnsInput || quickChatOpen
                || compareSearchFocused || lbSearchFocused
                || histSearchFocused || infoSearchFocused || adminSearchFocused
                || pickerSearchFocused || cardStatsSearchFocused
                || binderSearchFocused || binderPlayerSearchFocused
                // SHOP-REDESIGN-1: the shop's search field, same contract.
                || shopSearchFocused
                || MailUI.AnyFieldFocused) { DwClose(); return; }
            if (IsVanillaChatTyping()) { DwClose(); return; }

            var ev = Event.current;
            if (!danceWheelOpen)
            {
                if (!Keybinds.Matches(KeybindRules.DanceWheel, ev)) return;   // item 17: the bound key
                if (IsAnotherTextInputActive()) return;
                bool spec = false;
                try { spec = RoomActors.LocalIsSpectator; } catch { }
                if (spec) return;
                // A body to dance with: any online room, or offline/sandbox
                // with players spawned (#122 — OfflineMode lingers InRoom at
                // the menu, where the empty players list keeps E inert).
                bool hasStage = false;
                try
                {
                    hasStage = Photon.Pun.PhotonNetwork.InRoom
                        && (!Photon.Pun.PhotonNetwork.OfflineMode
                            || (PlayerManager.instance != null
                                && PlayerManager.instance.players != null
                                && PlayerManager.instance.players.Count > 0));
                }
                catch { }
                if (!hasStage) return;
                if (!DanceEmotes.WindowOpen()) return;   // never mid-pick / as spectator (mid-battle allowed since Sept 1)
                var owned = DanceEmotes.OwnedDanceIndexes();
                if (owned == null)
                {
                    // Shop cache never fetched this session — kick a fetch so
                    // the NEXT press works, and say so (silent inert keys are
                    // the #98 class).
                    // AUTHENTICATED fetch only (round-2 review C2): an
                    // anonymous fetch would overwrite the cache with
                    // owned=false rows and erase the player's dances. No id
                    // yet = nothing useful to fetch; the toast still shows.
                    try
                    {
                        var sid = MatchTracker.LocalSteamId;
                        if (!string.IsNullOrEmpty(sid) && sid != "unknown") ApiClient.FetchShopItems(sid);
                    }
                    catch { }
                    ShowNotification(I18n.TrF("Loading your dances - try {0} again in a second.", NativeUI.KeybindRowFace(KeybindRules.DanceWheel)),
                                     new Color(0.75f, 0.85f, 1f), 2.5f);
                    ev.Use();
                    return;
                }
                if (owned.Count == 0)
                {
                    ShowNotification(I18n.Tr("You don't own any dances yet - check the Shop's DANCES section!"),
                                     new Color(1f, 0.85f, 0.5f), 3f);
                    ev.Use();
                    return;
                }
                danceWheelOpen = true;
                dwIds = owned.ToArray();
                dwHighlight = -1; dwClickMode = false;
                dwOpenedAt = Time.unscaledTime;
                ev.Use();
                return;
            }

            // Open wheel upkeep. The window can slam shut under us (battle
            // starts, card pick opens) — close rather than dangle a wheel
            // whose Send would refuse. Room loss closes too (round-2 review
            // C1: WindowOpen does not test InRoom, so a disconnect with the
            // wheel in click mode stranded the input lock over the menu).
            bool stillInRoom = false;
            try { stillInRoom = Photon.Pun.PhotonNetwork.InRoom; } catch { }
            if (!stillInRoom && !DevDanceWheelPin) { DwClose(); return; }
            if (dwIds == null || dwIds.Length == 0 || !DanceEmotes.WindowOpen()) { DwClose(); return; }
            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            { DwClose(); ev.Use(); return; }
            if (dwClickMode && Keybinds.Matches(KeybindRules.DanceWheel, ev))
            { DwClose(); ev.Use(); return; }

            QcEnsureStyles();
            int n = dwIds.Length;
            float cx = Screen.width * 0.5f, cy = Screen.height * 0.5f;
            float R = Mathf.Min(Screen.width, Screen.height) * 0.24f;
            float dead = R * 0.30f;

            Vector2 mouse = ev != null ? ev.mousePosition
                                       : new Vector2(Input.mousePosition.x, Screen.height - Input.mousePosition.y);
            Vector2 d = new Vector2(mouse.x - cx, cy - mouse.y);
            if (d.magnitude < dead) dwHighlight = -1;
            else
            {
                float ang = Mathf.Atan2(d.x, d.y) * Mathf.Rad2Deg;
                if (ang < 0f) ang += 360f;
                float step = 360f / n;
                dwHighlight = Mathf.FloorToInt(((ang + step * 0.5f) % 360f) / step);
                if (dwHighlight >= n) dwHighlight = 0;
            }

            bool held = Keybinds.Held(KeybindRules.DanceWheel);
            bool clicked = ev != null && ev.type == EventType.MouseDown && ev.button == 0;
            if (clicked) ev.Use();
            if (clicked)
            {
                if (dwHighlight < 0) DwClose();
                else DwSend(dwIds[dwHighlight]);
                return;
            }
            if (!dwClickMode && !held && Time.unscaledTime - dwOpenedAt > 0.25f)
            {
                if (dwHighlight >= 0) { DwSend(dwIds[dwHighlight]); return; }
                dwClickMode = true;   // released over the dead zone: stay open, clicks confirm
            }

            if (ev == null || ev.type != EventType.Repaint) return;
            GUI.DrawTexture(new Rect(cx - R * 1.45f, cy - R * 1.45f, R * 2.9f, R * 2.9f),
                qcDiscTex, ScaleMode.StretchToFill, true, 0, new Color(0f, 0f, 0f, 0.55f), 0, 0);
            GUI.Label(new Rect(cx - 120f, cy - 22f, 240f, 20f),
                $"<color=#FFC8F0><b>{I18n.Tr("Dances")}</b></color>", qcHintStyle);
            GUI.Label(new Rect(cx - 120f, cy + 2f, 240f, 20f),
                $"<color=#8899AA>{I18n.TrF("point + release {0} to dance", NativeUI.KeybindRowFace(KeybindRules.DanceWheel))}</color>", qcHintStyle);
            if (dwHighlight >= 0)
            {
                Vector2 dirN = d.normalized;
                GuiLine(new Vector2(cx + dirN.x * dead * 0.8f, cy - dirN.y * dead * 0.8f),
                        new Vector2(cx + dirN.x * R * 0.72f, cy - dirN.y * R * 0.72f),
                        new Color(1f, 0.78f, 0.94f, 0.7f), 2f);
            }
            for (int i = 0; i < n; i++)
            {
                float ang = (360f / n) * i;
                float rad = ang * Mathf.Deg2Rad;
                float lx = cx + Mathf.Sin(rad) * R;
                float ly = cy - Mathf.Cos(rad) * R;
                bool hi = i == dwHighlight;
                if (hi)
                    GUI.DrawTexture(new Rect(lx - 92f, ly - 20f, 184f, 40f), qcDiscTex,
                        ScaleMode.StretchToFill, true, 0, new Color(0.55f, 0.30f, 0.48f, 0.88f), 0, 0);
                else
                    GUI.DrawTexture(new Rect(lx - 80f, ly - 16f, 160f, 32f), qcDiscTex,
                        ScaleMode.StretchToFill, true, 0, new Color(0.10f, 0.08f, 0.14f, 0.72f), 0, 0);
                int di = dwIds[i];
                string label = di >= 0 && di < DanceEmotes.Defs.Length ? I18n.Tr(DanceEmotes.Defs[di].Name) : "?";
                // Bug 341: the highlighted slice also says how long it locks you.
                if (hi && di >= 0 && di < DanceEmotes.Defs.Length)
                    label += " <size=11><color=#C8B0C0>" + DanceEmotes.Defs[di].Duration.ToString("0.#", System.Globalization.CultureInfo.InvariantCulture) + " s</color></size>";
                GUI.Label(new Rect(lx - 100f, ly - 16f, 200f, 32f),
                          hi ? $"<color=#FFFFFF>{label}</color>" : $"<color=#E0C8D8>{label}</color>",
                          hi ? qcLabelHiStyle : qcLabelStyle);
            }
        }

        // ── Bug 341: countdown ring over the LOCAL dancer ───────────────────
        // Only the dancing seat sees it (Sid's constraint): the predicate is
        // DanceEmotes' local install key, never a remote actor. IMGUI, Repaint
        // only, projected with the spawn spotlight's world->screen recipe so
        // it follows the body and shrinks with the camera zoom. The ring
        // empties clockwise from 12 o'clock as the dance runs out. No cooldown
        // bar: SEND_THROTTLE_S (2.5 s) is shorter than every dance (4-6 s), so
        // the only moment a send can be throttled is while this ring shows.
        private const int RING_SEGMENTS = 40;

        private static void DrawDanceCountdown()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            try
            {
                float remaining, duration; Transform body;
                if (!DanceEmotes.TryGetLocalDanceProgress(out remaining, out duration, out body) || duration <= 0f) return;
                Camera cam = null;
                try { cam = MainCam.instance != null ? MainCam.instance.cam : Camera.main; } catch { }
                if (cam == null) return;
                Vector3 sp = cam.WorldToScreenPoint(body.position);
                if (sp.z < 0f) return;
                // Body radius in pixels, the spotlight's way: half the ~1.06-unit body.
                Vector3 up = cam.WorldToScreenPoint(body.position + cam.transform.up * 0.53f);
                float playerR = Vector2.Distance(new Vector2(sp.x, sp.y), new Vector2(up.x, up.y));
                if (playerR < 6f) playerR = 6f;
                float cx = sp.x;
                float cy = Screen.height - sp.y - playerR * 2.6f;   // IMGUI y is top-down; sit above the head
                float r = Mathf.Clamp(playerR * 0.55f, 7f, 22f);
                float frac = Mathf.Clamp01(remaining / duration);
                DrawRing(cx, cy, r, 1f, new Color(0.10f, 0.08f, 0.14f, 0.55f), 3.5f);      // track
                DrawRing(cx, cy, r, frac, new Color(1f, 0.78f, 0.94f, 0.92f), 2f);         // remaining, wheel pink
            }
            catch (Exception ex) { VanillaFixSupport.DiagLimited("DanceCountdown", "draw failed: " + ex.Message, 3); }
        }

        /// <summary>An arc covering <paramref name="frac"/> of a turn, clockwise
        /// from 12 o'clock, as GuiLine segments (IMGUI has no arc primitive).</summary>
        private static void DrawRing(float cx, float cy, float r, float frac, Color color, float width)
        {
            frac = Mathf.Clamp01(frac);
            int segs = Mathf.CeilToInt(RING_SEGMENTS * frac);
            if (segs <= 0) return;
            float step = 2f * Mathf.PI / RING_SEGMENTS;
            var prev = new Vector2(cx, cy - r);
            for (int i = 1; i <= segs; i++)
            {
                float a = i == segs ? 2f * Mathf.PI * frac : step * i;   // exact end point
                var next = new Vector2(cx + Mathf.Sin(a) * r, cy - Mathf.Cos(a) * r);
                GuiLine(prev, next, color, width);
                prev = next;
            }
        }

        // ── Dance shop preview puppet (Aug 31 item 5) ────────────────────
        // Driven by DanceEmotes.TryGetPreviewPose — the SAME Evaluate() that
        // moves real bodies, so what the buyer sees is what they get.
        // N15: the full FIVE-output pose, body tilt included — a Floss buyer
        // must see the same ±12° lean the purchased live dance applies.
        // Repaint-only, display-only, no input (#162).
        private static void DrawDancePreview()
        {
            try
            {
                var ev = Event.current;
                if (ev == null || ev.type != EventType.Repaint) return;
                string name; Vector2 body, al, ar; float rot;
                if (!DanceEmotes.TryGetPreviewPose(out name, out body, out rot, out al, out ar)) return;
                QcEnsureStyles();
                var tex = Texture2D.whiteTexture;
                const float S = 55f;   // px per world unit
                float w = 250f, h = 300f;
                float x = Screen.width - w - 40f;
                float y = (Screen.height - h) * 0.5f;
                GUI.DrawTexture(new Rect(x, y, w, h), tex, ScaleMode.StretchToFill, true, 0,
                    new Color(0.07f, 0.08f, 0.12f, PageBackdropRules.Opaque), 0, 0);
                GUI.Label(new Rect(x, y + 8f, w, 20f),
                    $"<color=#FFC8F0><b>{I18n.TrF("Preview: {0}", I18n.Tr(name))}</b></color>", qcHintStyle);
                GUI.Label(new Rect(x, y + h - 26f, w, 20f),
                    $"<color=#8899AA>{I18n.Tr("click Preview again to stop")}</color>", qcHintStyle);
                // Puppet. Rest body center sits low in the panel; +y offsets
                // move UP on screen. Proportions mirror a ROUNDS body (~1 unit
                // across) at 55 px/unit with shoulder-hung arm targets.
                float px = x + w * 0.5f, py0 = y + h - 90f;
                GuiLine(new Vector2(x + 30f, py0 + 30f), new Vector2(x + w - 30f, py0 + 30f),
                        new Color(0.35f, 0.38f, 0.45f, 0.8f), 2f);   // ground
                float bx = px + body.x * S, by = py0 - body.y * S;
                // N15: body tilt, mirroring the live channel split exactly —
                // Wobble_DancePatch rotates only the BODY transform, while the
                // arm channel adds world-anchored position deltas, so the
                // shoulders/hands deliberately do NOT ride the tilt here
                // either. Clamp is upstream (TryGetPreviewPose). World +Z is
                // CCW in ROUNDS' y-up frame; IMGUI y points down, hence the
                // sign flip. try/finally so a throw can never leak a rotated
                // GUI.matrix into later draws this OnGUI pass (#255).
                Matrix4x4 guiM = GUI.matrix;
                try
                {
                    if (rot != 0f) GUIUtility.RotateAroundPivot(-rot, new Vector2(bx, by));
                    GUI.DrawTexture(new Rect(bx - 22f, by - 22f, 44f, 44f), tex,
                        ScaleMode.StretchToFill, true, 0, new Color(0.95f, 0.55f, 0.20f, 1f), 0, 0);   // orange-team body
                    GUI.DrawTexture(new Rect(bx - 10f, by - 8f, 6f, 6f), tex,
                        ScaleMode.StretchToFill, true, 0, new Color(0.1f, 0.1f, 0.1f, 1f), 0, 0);      // eyes
                    GUI.DrawTexture(new Rect(bx + 4f, by - 8f, 6f, 6f), tex,
                        ScaleMode.StretchToFill, true, 0, new Color(0.1f, 0.1f, 0.1f, 1f), 0, 0);
                }
                finally { GUI.matrix = guiM; }
                // Arms: shoulder -> hand (rest hand hangs low+out; offsets are
                // the arm-target deltas the live channel applies).
                Vector2 shL = new Vector2(bx - 22f, by);
                Vector2 shR = new Vector2(bx + 22f, by);
                Vector2 hnL = new Vector2(shL.x - 14f + al.x * S, shL.y + 18f - al.y * S);
                Vector2 hnR = new Vector2(shR.x + 14f + ar.x * S, shR.y + 18f - ar.y * S);
                var armCol = new Color(0.95f, 0.55f, 0.20f, 1f);
                GuiLine(shL, hnL, armCol, 5f);
                GuiLine(shR, hnR, armCol, 5f);
                GUI.DrawTexture(new Rect(hnL.x - 5f, hnL.y - 5f, 10f, 10f), tex,
                    ScaleMode.StretchToFill, true, 0, armCol, 0, 0);
                GUI.DrawTexture(new Rect(hnR.x - 5f, hnR.y - 5f, 10f, 10f), tex,
                    ScaleMode.StretchToFill, true, 0, armCol, 0, 0);
            }
            catch { }
        }

        private static void DrawQuickChat()
        {
            // Liveness stamp read by DrawChatInput's guardian.
            quickChatDrawStampedAt = Time.unscaledTime;
            if (!Plugin.DataConsentGranted) { QcClose(); return; }
            // Same modal exclusions as the chat box, from the same shared set:
            // Q must type into a modal's text field rather than open the wheel,
            // and no hotkey may fire behind a modal that has no text field at
            // all. An already-open wheel yields to any of them.
            if (chatInputOpen || AnyModalOwnsInput || danceWheelOpen
                || compareSearchFocused || lbSearchFocused
                || histSearchFocused
                || infoSearchFocused
                || adminSearchFocused
                || pickerSearchFocused
                || cardStatsSearchFocused
                || binderSearchFocused || binderPlayerSearchFocused
                // SHOP-REDESIGN-1: the shop's search field, same contract.
                || shopSearchFocused
                || MailUI.AnyFieldFocused) { QcClose(); return; }
            if (IsVanillaChatTyping()) { QcClose(); return; }

            bool inRoom = false;
            try { inRoom = Photon.Pun.PhotonNetwork.InRoom && !Photon.Pun.PhotonNetwork.OfflineMode; } catch { }
            var ev = Event.current;

            if (!quickChatOpen)
            {
                // Spectators cannot send (QuickChat.Send refuses) — don't
                // tease them with a wheel either.
                bool spec = false;
                try { spec = RoomActors.LocalIsSpectator; } catch { }
                if (inRoom && !spec && Keybinds.Matches(KeybindRules.QuickChat, ev)   // item 17: the bound key
                    && !IsAnotherTextInputActive())
                {
                    quickChatOpen = true;
                    qcStage = 0; qcHighlight = -1; qcClickMode = false;
                    qcOpenedAt = Time.unscaledTime;
                    ev.Use();
                }
                return;
            }
            if (!inRoom && !DevWheelPin) { QcClose(); return; }

            if (ev != null && ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape && !OverlayInputGate.EscapeConsumedThisFrame)
            { QcClose(); ev.Use(); return; }
            // Q pressed again while in a click-mode wheel = dismiss (the main
            // hold gesture closes on RELEASE below; a fresh KeyDown can only
            // mean the More wheel or a tap-opened wheel).
            if ((qcStage == 1 || qcClickMode) && Keybinds.Matches(KeybindRules.QuickChat, ev))
            { QcClose(); ev.Use(); return; }

            QcEnsureStyles();
            var ids = qcStage == 0 ? QC_MAIN : QC_MORE;
            int n = ids.Length;
            float cx = Screen.width * 0.5f, cy = Screen.height * 0.5f;
            float R = Mathf.Min(Screen.width, Screen.height) * 0.26f;
            // The 12-sector More wheel spreads on an ELLIPSE — at 30-degree
            // steps the near-horizontal neighbours would otherwise sit one
            // label-width apart and overlap.
            float Rx = qcStage == 1 ? R * 1.5f : R;
            float Ry = qcStage == 1 ? R * 0.95f : R;
            float dead = R * 0.30f;

            // Direction -> sector. IMGUI mouse Y grows downward; sector 0 sits
            // at 12 o'clock and indices run clockwise.
            Vector2 mouse = ev != null ? ev.mousePosition
                                       : new Vector2(Input.mousePosition.x, Screen.height - Input.mousePosition.y);
            Vector2 d = new Vector2(mouse.x - cx, cy - mouse.y);   // +y = up
            if (d.magnitude < dead) qcHighlight = -1;
            else
            {
                float ang = Mathf.Atan2(d.x, d.y) * Mathf.Rad2Deg;  // 0 = up, clockwise positive
                if (ang < 0f) ang += 360f;
                float step = 360f / n;
                qcHighlight = Mathf.FloorToInt(((ang + step * 0.5f) % 360f) / step);
                if (qcHighlight >= n) qcHighlight = 0;
            }

            // CONFIRM gestures. Main wheel: releasing Q (polled via GetKey —
            // key STATE is exactly what a hold-gesture wants, and IMGUI's
            // KeyUp can be swallowed by focus churn) or a click. Releasing
            // over the DEAD ZONE flips the wheel into click-mode instead of
            // closing — so a quick tap of Q shows the wheel and clicks then
            // confirm (tap Q again / Esc dismisses). The 0.25s grace ignores
            // the release that belongs to the opening tap itself. More wheel:
            // click only (the hold ended when it opened).
            bool held = Keybinds.Held(KeybindRules.QuickChat);
            bool clicked = ev != null && ev.type == EventType.MouseDown && ev.button == 0;
            if (clicked) ev.Use();
            if (clicked)
            {
                if (qcHighlight < 0) QcClose();                    // click the center = dismiss
                else if (qcStage == 0 && ids[qcHighlight] == -1)
                { qcStage = 1; qcHighlight = -1; qcOpenedAt = Time.unscaledTime; qcClickMode = true; }
                else QcSend(ids[qcHighlight]);
                return;
            }
            if (qcStage == 0 && !qcClickMode && !held
                && Time.unscaledTime - qcOpenedAt > 0.25f)
            {
                if (qcHighlight >= 0)
                {
                    if (ids[qcHighlight] == -1)
                    { qcStage = 1; qcHighlight = -1; qcOpenedAt = Time.unscaledTime; qcClickMode = true; }
                    else QcSend(ids[qcHighlight]);
                    return;
                }
                qcClickMode = true;   // released over the dead zone: stay open, clicks confirm
            }

            // ── Paint (Repaint only — input above runs on every event) ──
            if (ev == null || ev.type != EventType.Repaint) return;
            // Dim backdrop disc + center hint.
            GUI.DrawTexture(new Rect(cx - Rx * 1.45f, cy - Ry * 1.45f, Rx * 2.9f, Ry * 2.9f),
                qcDiscTex, ScaleMode.StretchToFill, true, 0, new Color(0f, 0f, 0f, 0.55f), 0, 0);
            string hint = qcStage == 0
                ? I18n.TrF("point + release {0} to send", NativeUI.KeybindRowFace(KeybindRules.QuickChat))
                : I18n.Tr("click a phrase - Esc closes");
            GUI.Label(new Rect(cx - 120f, cy - 22f, 240f, 20f),
                $"<color=#AECBFF><b>{I18n.Tr("Quick chat")}</b></color>", qcHintStyle);
            GUI.Label(new Rect(cx - 120f, cy + 2f, 240f, 20f),
                $"<color=#8899AA>{hint}</color>", qcHintStyle);
            // Pointer line toward the cursor while a sector is live.
            if (qcHighlight >= 0)
            {
                Vector2 dirN = d.normalized;
                GuiLine(new Vector2(cx + dirN.x * dead * 0.8f, cy - dirN.y * dead * 0.8f),
                        new Vector2(cx + dirN.x * R * 0.72f, cy - dirN.y * R * 0.72f),
                        new Color(0.68f, 0.8f, 1f, 0.7f), 2f);
            }
            for (int i = 0; i < n; i++)
            {
                float ang = (360f / n) * i;
                float rad = ang * Mathf.Deg2Rad;
                float lx = cx + Mathf.Sin(rad) * Rx;
                float ly = cy - Mathf.Cos(rad) * Ry;
                bool hi = i == qcHighlight;
                string label = QcLabel(ids[i]);
                var style = hi ? qcLabelHiStyle : qcLabelStyle;
                // Pills size themselves to the RENDERED text (Sid, Sept 1: the
                // old fixed 160/184px ovals let long phrases spill outside the
                // shape). CalcSize is measured on the uncolored label —
                // rich-text color tags are added after — and cached per
                // (style, label) so Repaint stays allocation-light (#162).
                string display; Vector2 sz;
                QcMeasureLabel(label, style, hi, out display, out sz);
                float pw = sz.x + (hi ? 34f : 26f);
                float ph = sz.y + (hi ? 14f : 8f);
                GUI.DrawTexture(new Rect(lx - pw / 2f, ly - ph / 2f, pw, ph), qcDiscTex,
                    ScaleMode.StretchToFill, true, 0,
                    hi ? new Color(0.25f, 0.42f, 0.72f, 0.85f) : new Color(0.08f, 0.10f, 0.16f, 0.72f), 0, 0);
                string colored = ids[i] == -1
                    ? $"<color=#FFD94D>{display}</color>"
                    : (hi ? $"<color=#FFFFFF>{display}</color>" : $"<color=#C8D2E0>{display}</color>");
                GUI.Label(new Rect(lx - sz.x / 2f - 8f, ly - sz.y / 2f, sz.x + 16f, sz.y),
                          colored, style);
            }
        }

        // (display string possibly two-line, measured size) per (style, label).
        // Bounded: a few dozen phrases x 2 styles per locale; a locale switch
        // just adds the new labels beside the old entries.
        private static readonly Dictionary<string, KeyValuePair<string, Vector2>> qcMeasureCache
            = new Dictionary<string, KeyValuePair<string, Vector2>>();

        /// <summary>Measure a wheel label with its style; labels wider than
        /// ~440px (the full mod-name phrase) wrap to two lines at the space
        /// nearest the middle so the pill stays on screen at 720p.</summary>
        private static void QcMeasureLabel(string label, GUIStyle style, bool hi,
                                           out string display, out Vector2 size)
        {
            string key = (hi ? "H|" : "N|") + label;
            KeyValuePair<string, Vector2> hit;
            if (qcMeasureCache.TryGetValue(key, out hit)) { display = hit.Key; size = hit.Value; return; }
            display = label;
            Vector2 sz = style.CalcSize(new GUIContent(label));
            if (sz.x > 440f)
            {
                int mid = label.Length / 2, best = -1;
                for (int j = 1; j < label.Length - 1; j++)
                    if (label[j] == ' ' && (best < 0 || Mathf.Abs(j - mid) < Mathf.Abs(best - mid)))
                        best = j;
                if (best > 0)
                {
                    display = label.Substring(0, best) + "\n" + label.Substring(best + 1);
                    sz = style.CalcSize(new GUIContent(display));
                }
            }
            qcMeasureCache[key] = new KeyValuePair<string, Vector2>(display, sz);
            size = sz;
        }

        // ── Consent modal ────────────────────────────────────────
        // Blocking IMGUI overlay that appears at first launch (or any launch where
        // DataConsent is "" / unset). Until the user makes a choice, every
        // ApiClient call short-circuits at the helper level, so nothing leaves
        // the box. Decline → all reporting stays disabled. Allow → normal mode.
        //
        // Ask item 12 (7 Nov): Decline is two steps. The first click on
        // "Decline (offline mode)" only swaps the modal to a confirmation; the
        // cfg row is written by "Decline anyway" (or by Allow on the first
        // page) and by nothing else, so DataConsentAsked still turns true only
        // after a write. "Back" returns to the first page and writes nothing.

        private static GUIStyle consentTitleStyle;
        private static GUIStyle consentBodyStyle;
        private static GUIStyle consentWarnStyle;

        // True between the first Decline click and "Decline anyway" / "Back".
        // Never sticky: it is cleared whenever the modal starts fresh (the
        // blocker is built, i.e. the first draw or a draw after a scene change
        // destroyed it), when the modal closes (DestroyConsentBlocker), and
        // when the active scene is no longer the one it was opened in.
        private static bool consentDeclineConfirmOpen;
        private static int consentDeclineConfirmScene;
        // One ClickGuard key for the Decline route's three buttons, so a
        // double-click on "Decline (offline mode)" cannot land its second half
        // on the confirmation's buttons inside the 0.2 s window.
        private static readonly object consentDeclineClickKey = new object();

        // Full-screen uGUI raycast blocker that exists only while the consent modal is open.
        // IMGUI Event.Use() doesn't stop uGUI/main-menu clicks behind the modal — this Image
        // does (it sits on a high-sortingOrder Canvas with raycastTarget=true).
        private static GameObject consentBlockerGO;

        private static void EnsureConsentBlocker()
        {
            if (consentBlockerGO != null) return;
            consentDeclineConfirmOpen = false;   // ask item 12: a fresh modal opens on its first page
            try
            {
                consentBlockerGO = new GameObject("CR_ConsentBlocker");
                consentBlockerGO.hideFlags = HideFlags.HideAndDontSave;
                UnityEngine.Object.DontDestroyOnLoad(consentBlockerGO);
                if (UIFactory.tCanvas != null)
                {
                    var cv = consentBlockerGO.AddComponent(UIFactory.tCanvas);
                    var bf = BindingFlags.Public | BindingFlags.Instance;
                    var rmProp = UIFactory.tCanvas.GetProperty("renderMode", bf);
                    rmProp?.SetValue(cv, Enum.ToObject(rmProp.PropertyType, 0));
                    UIFactory.tCanvas.GetProperty("sortingOrder", bf)?.SetValue(cv, 29998);  // just under F5's 30000
                }
                if (UIFactory.tGR != null) consentBlockerGO.AddComponent(UIFactory.tGR);
                var rt = consentBlockerGO.AddComponent<RectTransform>();
                rt.anchorMin = Vector2.zero; rt.anchorMax = Vector2.one;
                rt.offsetMin = Vector2.zero; rt.offsetMax = Vector2.zero;
                if (UIFactory.tImage != null)
                {
                    var img = consentBlockerGO.AddComponent(UIFactory.tImage);
                    var bf = BindingFlags.Public | BindingFlags.Instance;
                    UIFactory.tImage.GetProperty("color", bf)?.SetValue(img, new Color(0f, 0f, 0f, 0.001f));
                    UIFactory.tImage.GetProperty("raycastTarget", bf)?.SetValue(img, true);
                }
                Plugin.Log.LogInfo("[CONSENT] Blocker canvas created");
            }
            catch (Exception ex) { Plugin.Log.LogWarning($"[CONSENT] blocker create failed: {ex.Message}"); }
        }

        private static void DestroyConsentBlocker()
        {
            consentDeclineConfirmOpen = false;   // ask item 12: no confirmation outlives the modal
            if (consentBlockerGO == null) return;
            try { UnityEngine.Object.Destroy(consentBlockerGO); } catch { }
            consentBlockerGO = null;
        }

        private static void DrawConsentModal()
        {
            if (Plugin.DataConsentAsked) { DestroyConsentBlocker(); return; }
            EnsureConsentBlocker();

            var bg = Texture2D.whiteTexture;

            // Dim everything behind
            GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), bg,
                ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, 0.78f), 0, 0);

            if (consentTitleStyle == null)
                consentTitleStyle = new GUIStyle(GUI.skin.label) { fontSize = 22, fontStyle = FontStyle.Bold, alignment = TextAnchor.MiddleCenter };
            if (consentBodyStyle == null)
                consentBodyStyle = new GUIStyle(GUI.skin.label) { fontSize = 14, wordWrap = true, alignment = TextAnchor.UpperLeft };
            if (consentWarnStyle == null)
            {
                // The mod's error red (ShowNotification's failure colour), bold per
                // the UI text rule.
                consentWarnStyle = new GUIStyle(GUI.skin.label) { fontSize = 14, fontStyle = FontStyle.Bold, wordWrap = true, alignment = TextAnchor.MiddleCenter };
                consentWarnStyle.normal.textColor = new Color(1f, 0.45f, 0.4f);
            }

            // Ask item 12: the confirmation replaces the first page in the same
            // place, under the same blocker, inside this one draw (still DrawUI's
            // last). A scene change since it opened sends the modal back to its
            // first page.
            if (consentDeclineConfirmOpen && consentDeclineConfirmScene != ConsentSceneHandle())
                consentDeclineConfirmOpen = false;
            if (consentDeclineConfirmOpen)
            {
                DrawConsentDeclineConfirm(bg);
                EatConsentInput();
                return;
            }

            // i18n: IMGUI has no Tr chokepoint (GUI.Label/GUI.Button draw the raw
            // string), so every consent string is translated here explicitly.
            // The +-folded body is ONE compile-time literal and therefore ONE
            // whole-string catalogue key (the extractor joins folded literals).
            // (Tr is throw-free by construction — dictionary TryGetValue chains
            // with an English passthrough — so no try/catch is needed on an
            // IMGUI path; a literal argument is REQUIRED for the extractor.)
            string body = I18n.Tr(
                "This mod sends data to a private server run by the mod author to power the leaderboard " +
                "and ranked matchmaking.\n\n" +
                "What gets recorded if you allow:\n" +
                "  • Your Steam ID and in-game display name\n" +
                "  • Your Discord ID and username, ONLY if you link your Discord via the in-game link code\n" +
                "  • Each match you play: rounds won, points, duration, cards picked, cards offered, opponent\n" +
                "  • Your Glicko-2 rating history\n\n" +
                "What you can do later:\n" +
                "  • Revoke consent anytime with the Data & Privacy switch (F5 → Settings → Privacy & account). Reporting stops.\n" +
                "  • Delete your data with the Delete My Data button (F5 → Settings → Privacy & account). Steam ID, display name, and Discord link " +
                "are scrubbed. Matches stay so other players' ratings and histories aren't disturbed. " +
                "Deletion is IRREVERSIBLE — you cannot re-register this Steam ID later.\n\n" +
                "Choose Allow to use the leaderboard. Choose Decline to run the mod fully offline.");
            // Ask 2026-11-24 (C5): the list above says the data can be deleted;
            // its own key, as below.
            body += "\n\n" + I18n.Tr("While an account is banned its data cannot be deleted; deletion opens again when the ban has ended.");
            // Sept 10 WP-B (01-room-rules §9): the region sentence is its OWN
            // catalogue key, appended after the body, so the body's existing
            // translations stay valid.
            body += "\n\n" + I18n.Tr("To pick the best server region for a match, the mod measures your ping to each Photon region and sends the result to the server, where it is kept for at most one hour.");
            // 2026-09-13 (Player Cards): allowing covers the public Steam
            // profile picture on a card of you; its own key, as above.
            body += "\n" + I18n.Tr("Other players can collect a Player Card of you showing your name, rank, rating, ranked record and your public Steam profile picture (your in-game character replaces the picture once this PC has sent it). Deleting your data removes every card of you.");

            // Ask item 12: one red line under the body, above the buttons.
            string warning = I18n.Tr("Without data consent the mod will not work properly: the leaderboard, ranked matchmaking, chat, player cards and bug reports with logs all stop working.");

            // The panel is sized to its text (translations run longer than the
            // English): the body rect starts 50 px down and ends 8 px above the
            // warning, the warning ends 8 px above the buttons, and the buttons
            // sit 56 px above the bottom edge. The height is clamped to the
            // screen (Screen.height - 40), so when the texts need more than that
            // it is the BODY's allocation that shrinks (its tail is cut); the
            // warning and the buttons keep their rows (CONSENT-R1 L2).
            float w = 680;
            float bodyH = consentBodyStyle.CalcHeight(new GUIContent(body), w - 48);
            float warnH = consentWarnStyle.CalcHeight(new GUIContent(warning), w - 48);
            float h = Mathf.Clamp(bodyH + warnH + 144f, 420f, Screen.height - 40f);
            float x = (Screen.width - w) / 2f;
            float y = (Screen.height - h) / 2f;

            GUI.DrawTexture(new Rect(x, y, w, h), bg, ScaleMode.StretchToFill, true, 0,
                new Color(0.10f, 0.11f, 0.16f, PageBackdropRules.Opaque), 0, 0);
            GUI.Label(new Rect(x, y + 14, w, 30),
                I18n.Tr("Competitive ROUNDS — Data Consent"), consentTitleStyle);
            GUI.Label(new Rect(x + 24, y + 50, w - 48, h - 122f - warnH), body, consentBodyStyle);
            GUI.Label(new Rect(x + 24, y + h - 64f - warnH, w - 48, warnH), warning, consentWarnStyle);

            string allowLabel = I18n.Tr("Allow data reporting");
            string declineLabel = I18n.Tr("Decline (offline mode)");
            if (GUI.Button(new Rect(x + 50, y + h - 56, 260, 38), allowLabel))
            {
                ConsentSetting.Set(true);   // round-2 L1: the consent row's one writer
                Plugin.Log.LogInfo("[CONSENT] User granted data reporting");
            }
            // Ask item 12: Decline writes nothing; it opens the confirmation.
            if (GUI.Button(new Rect(x + w - 310, y + h - 56, 260, 38), declineLabel)
                && ClickGuard.Claim(consentDeclineClickKey))
            {
                consentDeclineConfirmOpen = true;
                consentDeclineConfirmScene = ConsentSceneHandle();
                Plugin.Log.LogInfo("[CONSENT] Decline clicked: asking for confirmation");
            }

            EatConsentInput();
        }

        /// <summary>Ask item 12: the Decline confirmation, drawn by
        /// DrawConsentModal in the first page's place. "Decline anyway" is the
        /// only route to ConsentSetting.Set(false) in this file; "Back" returns
        /// to the first page and writes nothing.</summary>
        private static void DrawConsentDeclineConfirm(Texture2D bg)
        {
            if (Plugin.DataConsentAsked) { consentDeclineConfirmOpen = false; return; }

            string question = I18n.Tr("Decline data consent? The mod will run offline: no leaderboard, no ranked matchmaking, no chat, no player cards. You can allow it later in F5 → Settings → Privacy & account.");

            float w = 560;
            float qH = consentBodyStyle.CalcHeight(new GUIContent(question), w - 48);
            float h = Mathf.Clamp(qH + 136f, 220f, Screen.height - 40f);
            float x = (Screen.width - w) / 2f;
            float y = (Screen.height - h) / 2f;

            GUI.DrawTexture(new Rect(x, y, w, h), bg, ScaleMode.StretchToFill, true, 0,
                new Color(0.10f, 0.11f, 0.16f, PageBackdropRules.Opaque), 0, 0);
            GUI.Label(new Rect(x, y + 14, w, 30),
                I18n.Tr("Competitive ROUNDS — Data Consent"), consentTitleStyle);
            // Clamped to the screen like the first page: a question longer than the
            // panel is cut at its tail; the buttons keep their row (CONSENT-R1 L2).
            GUI.Label(new Rect(x + 24, y + 50, w - 48, h - 120), question, consentBodyStyle);

            string declineAnywayLabel = I18n.Tr("Decline anyway");
            string backLabel = I18n.Tr("Back");
            // "Back" takes Decline's side (right), "Decline anyway" takes Allow's.
            // Both buttons are drawn every pass (stable IMGUI control order);
            // the shared ClickGuard key refuses either inside 0.2 s of the
            // Decline click that opened this page.
            bool anyway = GUI.Button(new Rect(x + 40, y + h - 56, 220, 38), declineAnywayLabel);
            bool back = GUI.Button(new Rect(x + w - 260, y + h - 56, 220, 38), backLabel);
            if (anyway && ClickGuard.Claim(consentDeclineClickKey))
            {
                consentDeclineConfirmOpen = false;
                ConsentSetting.Set(false);   // round-2 L1: the consent row's one writer
                Plugin.Log.LogInfo("[CONSENT] User declined data reporting");
            }
            else if (back && ClickGuard.Claim(consentDeclineClickKey))
            {
                consentDeclineConfirmOpen = false;
                Plugin.Log.LogInfo("[CONSENT] Decline not confirmed: back to the consent choice");
            }
        }

        // The active scene's handle, read once per use; the confirmation is
        // tied to the scene it opened in.
        private static int ConsentSceneHandle()
        {
            try { return UnityEngine.SceneManagement.SceneManager.GetActiveScene().handle; }
            catch { return 0; }
        }

        // Eat mouse / keyboard so the click doesn't pass through to the menu underneath
        private static void EatConsentInput()
        {
            if (Event.current != null)
            {
                var t = Event.current.type;
                if (t == EventType.MouseDown || t == EventType.MouseUp || t == EventType.KeyDown || t == EventType.KeyUp)
                    Event.current.Use();
            }
        }

        private static void DrawFPS()
        {
            // OnGUI runs Layout + Repaint (and once per input event). Count and
            // render only Repaint so the overlay reports real rendered frames.
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            // FPS counter — independently toggleable.
            bool showFps = Plugin.ShowFps == null || Plugin.ShowFps.Value;
            bool showRegion = Plugin.ShowRegionPing == null || Plugin.ShowRegionPing.Value;
            if (!showFps && !showRegion) return;

            fpsCnt++;
            fpsTimer += Time.deltaTime;
            if (fpsStyle == null) { fpsStyle = new GUIStyle(GUI.skin.label); fpsStyle.fontSize = 11; fpsStyle.normal.textColor = new Color(0.5f, 0.5f, 0.5f, 0.7f); }

            // FPS/ping/region change slowly. Rebuilding four formatted strings
            // every rendered frame created steady managed garbage in every match.
            bool refreshLabel = fpsTimer >= 0.5f
                             || fpsLabelShowFps != showFps
                             || fpsLabelShowRegion != showRegion;
            if (refreshLabel)
            {
                if (fpsTimer >= 0.5f)
                {
                    fpsVal = fpsCnt / fpsTimer;
                    fpsCnt = 0;
                    fpsTimer = 0f;
                }
                fpsLabelShowFps = showFps;
                fpsLabelShowRegion = showRegion;
                fpsLabel = showFps ? $"{fpsVal:F0} FPS" : "";
                fpsLabelWidth = 60f;

                if (showRegion)
                {
                    try
                    {
                        // !OfflineMode is load-bearing, not belt-and-braces: both
                        // IsConnected and InRoom report true for the Sandbox's
                        // synthetic room (#122), so without it this renders a
                        // ping and a region for a session that does not exist.
                        if (PhotonNetwork.IsConnected && PhotonNetwork.InRoom && !PhotonNetwork.OfflineMode)
                        {
                            int ping = PhotonNetwork.GetPing();
                            string region = PhotonNetwork.CloudRegion ?? "";
                            if (!string.IsNullOrEmpty(region))
                            {
                                int slash = region.IndexOf('/');
                                if (slash > 0) region = region.Substring(0, slash);
                                region = region.ToUpperInvariant();
                            }
                            string pingPart = $"{ping}ms  {region}";
                            fpsLabel = showFps ? $"{fpsLabel}  |  {pingPart}" : pingPart;
                            fpsLabelWidth = 200f;
                            // lag-332 W3-a/W2-a (design v6 §3): passive, self-attributed
                            // HUD facts only — the one-way replica-age ESTIMATE from the
                            // two RTTs (peer-reported input, fresh + bounded or n/a),
                            // this seat's RECENT worst frame and reliable resends.
                            // Never a leg attribution (learning #446).
                            if (GameStateWatcher.IsInCompetitiveMatchForHud)
                            {
                                // r1 MEDIUM 15/16 / r5 LOW 14: the estimate exists only in a
                                // plain 1v1 (n/a otherwise) and carries the exact attribution
                                // label; the seat facts are the windows CLOSED within the last
                                // 10 s plus the live partial one (a long stall's window carries
                                // older activity), labelled `recent:` — never game-lifetime
                                // totals presented as current health.
                                int est = GameStateWatcher.ReplicaAgeEstimateMs();
                                int peerRtt;
                                bool peerFresh = GameStateWatcher.TryGetPeerRttFresh(out peerRtt);
                                string estPart = est >= 0
                                    ? I18n.TrF("replica age est. {0} ms one-way (peer-reported input)", est)
                                    : I18n.Tr("replica age est. n/a");
                                string oppPart = peerFresh
                                    ? I18n.TrF("{0}ms opp (peer-reported)", peerRtt)
                                    : I18n.Tr("opp n/a");
                                int worst10, resends10, discards10;
                                NetworkSeatTelemetry.RecentWindowStats(out worst10, out resends10, out discards10);
                                string seatPart = I18n.TrF("recent: worst frame {0} ms  resends {1}  discards {2}",
                                    worst10, resends10, discards10);
                                fpsLabel = $"{fpsLabel}  |  {oppPart}  |  {estPart}  |  {seatPart}";
                                fpsLabelWidth = 860f;
                            }
                        }
                    }
                    catch { }
                }
            }

            if (!string.IsNullOrEmpty(fpsLabel))
                GUI.Label(new Rect(6, 4, fpsLabelWidth, 18), fpsLabel, fpsStyle);
        }

        // ── Head-to-head banner (Release B §1) ──────────────────────────────
        // One line directly under the corner label for the first 10 s after
        // H2HSummary is Ready — "vs NAME · Last played 3 days ago · H2H 12-8 ·
        // Ranked series 4" or "First time playing NAME". The text is cached in
        // H2HSummary (rebuilt only on a catalogue change); richText is OFF so
        // the server-returned name can carry no markup into the label.
        private static GUIStyle h2hBannerStyle;

        private static void DrawH2HBanner()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            // Whole body guarded: DrawUI has no outer try/catch (#255).
            try
            {
                string text = H2HSummary.BannerLine;
                if (string.IsNullOrEmpty(text)) return;
                if (h2hBannerStyle == null)
                {
                    h2hBannerStyle = new GUIStyle(GUI.skin.label);
                    h2hBannerStyle.fontSize = 12;
                    h2hBannerStyle.fontStyle = FontStyle.Bold;
                    h2hBannerStyle.richText = false;
                    h2hBannerStyle.normal.textColor = new Color(0.85f, 0.85f, 0.85f, 0.9f);
                }
                GUI.Label(new Rect(6, 22, 900, 20), text, h2hBannerStyle);
            }
            catch { }
        }

        // ── Lag notices (Release B §4, bug 332) ───────────────────────────────
        // A "network notices" stack directly under the corner FPS/ping label:
        // one grey line per active state (LagNotices.ActiveLines, at most
        // four), same style as the label, never the toast slot. The lines are
        // rebuilt at window close only, so Repaint reads one array reference.
        // Gates: the [Network] LagNotices setting, never the broadcast identity
        // (hidden there regardless of the setting, §9 Q3), never a spectator;
        // the plain-1v1 fighter gate is applied where the lines are produced.
        // Rect registered in the avoided-rects comment above NOTIF_SET_BASE_Y.
        //
        // Bug 392 item B: the stack now has a FIRST row that is not one of the
        // four states — the transport-silence warning. It is drawn on the same
        // surface, in amber rather than grey, and it is NOT behind the
        // [Network] LagNotices opt-in: a pre-disconnect warning that only
        // appears for seats that switched a diagnostic on would never reach
        // the player it is for (#438/#443). The identity gates are unchanged
        // and still apply to both — never the broadcast identity (§9 Q3),
        // never a spectator.
        private static GUIStyle lagNoticeStyle;
        private static GUIStyle transportNoticeStyle;

        private static void DrawLagNotices()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            try
            {
                // Once per process (a bool check after that): binds the
                // setting-off edge and the [Network] LagNoticesSelfTest run —
                // BEFORE the setting gate, so the self-test's log lines are the
                // positive signal on seats where the HUD itself never draws.
                LagNotices.EnsureStartup();
                if (BroadcastMode.IsBroadcastIdentity) return;
                if (RoomActors.LocalIsSpectator) return;
                string transport = LagNotices.TransportSilenceLine();
                bool optIn = Plugin.LagNoticesEnabled != null && Plugin.LagNoticesEnabled.Value;
                var lines = optIn ? LagNotices.ActiveLines : null;
                int n = lines == null ? 0 : Math.Min(lines.Length, LagNotices.MAX_LINES);
                if (transport == null && n == 0) return;
                if (lagNoticeStyle == null)
                {
                    lagNoticeStyle = new GUIStyle(GUI.skin.label);
                    lagNoticeStyle.fontSize = 11;
                    lagNoticeStyle.normal.textColor = new Color(0.5f, 0.5f, 0.5f, 0.7f);
                }
                if (transportNoticeStyle == null)
                {
                    transportNoticeStyle = new GUIStyle(GUI.skin.label);
                    transportNoticeStyle.fontSize = 11;
                    transportNoticeStyle.fontStyle = FontStyle.Bold;
                    transportNoticeStyle.normal.textColor = new Color(1f, 0.7f, 0.3f, 0.95f);
                }
                // Sits under the H2H banner (y=22, 10 s) while that is visible, else directly under the corner label.
                int lagBaseY = 24 + (string.IsNullOrEmpty(H2HSummary.BannerLine) ? 0 : 20);
                int row = 0;
                if (transport != null)
                {
                    GUI.Label(new Rect(6, lagBaseY, 640, 16), transport, transportNoticeStyle);
                    row = 1;
                }
                for (int i = 0; i < n; i++)
                    GUI.Label(new Rect(6, lagBaseY + 16 * (row + i), 640, 16), lines[i], lagNoticeStyle);
            }
            catch { }
        }

        // ── Music credit line (music feature §7) ────────────────────────────
        // One small grey line, bottom-left, same visual weight as DrawFPS.
        // Two gates share it: the broadcast seat's permanent attribution
        // (identity + the engine actually playing broadcast music) and the
        // player opt-in now-playing toast (config + engine in Custom mode).
        // The label is MusicEngine.NowPlayingLine() — cached, rebuilt at most
        // 1/s, width measured only at rebuild, never per Repaint (#162).
        // Rect registered in the avoided-rects comment above NOTIF_SET_BASE_Y.
        private static GUIStyle musicCreditStyle;
        private static string musicCreditLabel = "";
        private static float musicCreditWidth = 260f;
        private static float musicCreditNextRefresh;

        private static void DrawMusicCredit()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            // Whole body guarded: DrawUI has no outer try/catch, so a throw
            // here would starve every later overlay in the chain (#255).
            try
            {
                bool broadcastHalf = BroadcastMode.IsBroadcastIdentity && MusicEngine.BroadcastMusicLive;
                bool toastHalf = Plugin.MusicCreditToast != null && Plugin.MusicCreditToast.Value
                                 && MusicEngine.Mode == MusicEngine.MusicMode.Custom;
                if (!broadcastHalf && !toastHalf) { musicCreditLabel = ""; return; }

                if (Time.unscaledTime >= musicCreditNextRefresh)
                {
                    musicCreditNextRefresh = Time.unscaledTime + 1f;
                    if (musicCreditStyle == null)
                    {
                        musicCreditStyle = new GUIStyle(GUI.skin.label);
                        musicCreditStyle.fontSize = 11;
                        musicCreditStyle.normal.textColor = new Color(0.5f, 0.5f, 0.5f, 0.7f);
                    }
                    musicCreditLabel = MusicEngine.NowPlayingLine() ?? "";
                    if (musicCreditLabel.Length > 0)
                    {
                        var size = musicCreditStyle.CalcSize(new GUIContent(musicCreditLabel));
                        musicCreditWidth = Mathf.Max(60f, size.x + 8f);
                    }
                }

                if (musicCreditLabel.Length > 0 && musicCreditStyle != null)
                    GUI.Label(new Rect(12, Screen.height - 26, musicCreditWidth, 18),
                        musicCreditLabel, musicCreditStyle);
            }
            catch { }
        }

        // ── FFA spawn spotlight (Sid, Aug 3) ────────────────────────────────
        // "In game for FFAs, it's a bit confusing when you spawn in where you
        // are." With up to 10 near-identical bodies, finding yourself costs
        // the first second of the round.
        //
        // Drawn as an OVERLAY on purpose. The obvious implementation —
        // recolouring bodies — was reviewed and rejected: the ROUNDS body is
        // largely particle-rendered (so the brightest layer would not dim),
        // the cosmetics system rewrites those colours at 30 Hz for animated
        // skins, and any interrupted restore would leave a player permanently
        // mis-coloured. This touches no game state at all: it darkens the
        // screen AROUND the local player and fades out.
        private static Transform spotlightTarget;
        private static float spotlightUntil;
        private const float SPOT_HOLD = 0.75f, SPOT_FADE = 0.45f;
        private static Texture2D spotlightTex;
        private static Texture2D spotlightHoleTex;
        // Radial-tile geometry: alpha 0 inside SPOT_HOLE_INNER of the tile's
        // half-width, full at SPOT_HOLE_OUTER and beyond, soft between so the
        // circle doesn't alias. The draw scales the tile by 1/SPOT_HOLE_INNER
        // so the fully-clear core lands exactly on the requested radius.
        private const float SPOT_HOLE_INNER = 0.72f, SPOT_HOLE_OUTER = 0.98f;

        // One cached radial-alpha tile (same recipe as BuildFfaDotTexture, but
        // with the alpha INVERTED — clear in the middle, opaque at the edge) so
        // the cutout can be a circle without generating anything per Repaint.
        private static Texture2D BuildSpotlightHoleTexture()
        {
            const int size = 128;
            var texture = new Texture2D(size, size, TextureFormat.RGBA32, false);
            texture.name = "CR_FFA_SpotlightHole";
            texture.hideFlags = HideFlags.HideAndDontSave;
            texture.filterMode = FilterMode.Bilinear;
            texture.wrapMode = TextureWrapMode.Clamp;
            var pixels = new Color32[size * size];
            float center = size * 0.5f;
            float rIn = SPOT_HOLE_INNER * center, rOut = SPOT_HOLE_OUTER * center;
            for (int y = 0; y < size; y++)
            {
                float py = y + 0.5f - center;
                for (int x = 0; x < size; x++)
                {
                    float px = x + 0.5f - center;
                    float d = Mathf.Sqrt(px * px + py * py);
                    float alpha = Mathf.Clamp01((d - rIn) / (rOut - rIn));
                    pixels[y * size + x] = new Color32(255, 255, 255,
                        (byte)Mathf.RoundToInt(alpha * 255f));
                }
            }
            texture.SetPixels32(pixels);
            texture.Apply(false, true);
            return texture;
        }

        public static void BeginSpawnSpotlight(Transform target)
        {
            spotlightTarget = target;
            spotlightUntil = Time.unscaledTime + SPOT_HOLD + SPOT_FADE;
        }

        private static void DrawSpawnSpotlight()
        {
            if (spotlightTarget == null || Time.unscaledTime >= spotlightUntil) return;
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            Camera cam = null;
            try { cam = MainCam.instance != null ? MainCam.instance.cam : Camera.main; } catch { }
            if (cam == null) return;

            float left = spotlightUntil - Time.unscaledTime;
            // Full strength through the hold, then ease out over the fade.
            float k = left > SPOT_FADE ? 1f : Mathf.Clamp01(left / SPOT_FADE);
            float alpha = 0.55f * k;
            if (alpha <= 0.01f) return;

            Vector3 sp;
            try { sp = cam.WorldToScreenPoint(spotlightTarget.position); } catch { return; }
            if (sp.z < 0f) return;
            float cx = sp.x, cy = Screen.height - sp.y;   // IMGUI y is top-down

            // Radius comes from the PLAYER, not from the screen (Sid, item 9).
            // The old `Mathf.Max(70f, Screen.height * 0.13f)` was 140px at
            // 1080p — about 7.4x the ~38px ROUNDS body — and, being a pure
            // screen fraction, it did not shrink on scaled FFA maps either
            // (CameraZoomHandler lerps orthographicSize toward Map.size, so the
            // bodies get smaller while a fixed fraction does not). Project a
            // point 0.53 world units "up" from the target — half the ~1.06-unit
            // body (learning #160) — and measure the screen distance.
            float playerR = 0f;
            try
            {
                Vector3 up = cam.WorldToScreenPoint(spotlightTarget.position + cam.transform.up * 0.53f);
                playerR = Vector2.Distance(new Vector2(sp.x, sp.y), new Vector2(up.x, up.y));
            }
            catch { }
            float r;
            if (playerR >= 6f)
                r = 3f * playerR;                 // "3x player size" = 3x the body diameter
            else if (cam.orthographic && cam.orthographicSize > 0.01f)
                // Closed form for a degenerate measurement: 3 * 0.53 world
                // units * (pixels per world unit).
                r = 1.59f * (Screen.height / (2f * cam.orthographicSize));
            else
                r = 18f;                          // 3x the 6px floor
            if (r < 18f) r = 18f;

            if (spotlightTex == null)
            {
                spotlightTex = new Texture2D(1, 1);
                spotlightTex.SetPixel(0, 0, Color.white);
                spotlightTex.Apply();
                spotlightTex.hideFlags = HideFlags.HideAndDontSave;
            }
            if (spotlightHoleTex == null) spotlightHoleTex = BuildSpotlightHoleTexture();
            var prev = GUI.color;
            GUI.color = new Color(0f, 0f, 0f, alpha);
            // IMGUI has no cutout, so the dim is the cached radial tile over the
            // player (clear core, opaque rim) plus four full-alpha bands
            // covering everything outside the tile — the far screen therefore
            // stays perfectly flat with zero texture stretch. 5 DrawTexture
            // calls, 5 stack Rects, no per-frame allocation.
            /* Bug #162 ("2-3 horizontal lines at the start of a round"): every
             * one of these rects must land on INTEGER pixel boundaries, and the
             * bands must be derived from the SAME integers as the tile.
             *
             * The edges used to be raw floats (cx - R etc). GUI.DrawTexture
             * rasterizes to whole pixels, so a fractional boundary rounds each
             * rect independently and the band and the tile disagree by a pixel:
             * where they fall short you get an UNDIMMED hairline (the bright
             * lines reported), and the naive fix — overlapping them — is just as
             * visible in the other direction, because two 0.55-alpha blacks
             * composite to 0.80 and draw a DARK hairline instead.
             *
             * Snapping first and slicing from the snapped values makes the edges
             * exactly coincident: no gap to shine through, no overlap to double.
             * The tile may still hang off-screen; that is free. */
            float R = r / SPOT_HOLE_INNER;
            int tx0 = Mathf.FloorToInt(cx - R), ty0 = Mathf.FloorToInt(cy - R);
            int tSz = Mathf.CeilToInt(2f * R);
            int x0 = Mathf.Clamp(tx0, 0, Screen.width);
            int x1 = Mathf.Clamp(tx0 + tSz, 0, Screen.width);
            int y0 = Mathf.Clamp(ty0, 0, Screen.height);
            int y1 = Mathf.Clamp(ty0 + tSz, 0, Screen.height);
            if (y0 > 0) GUI.DrawTexture(new Rect(0, 0, Screen.width, y0), spotlightTex);
            if (y1 < Screen.height) GUI.DrawTexture(new Rect(0, y1, Screen.width, Screen.height - y1), spotlightTex);
            if (x0 > 0) GUI.DrawTexture(new Rect(0, y0, x0, y1 - y0), spotlightTex);
            if (x1 < Screen.width) GUI.DrawTexture(new Rect(x1, y0, Screen.width - x1, y1 - y0), spotlightTex);
            GUI.DrawTexture(new Rect(tx0, ty0, tSz, tSz), spotlightHoleTex);
            GUI.color = prev;
        }

        private static void DrawNotification()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            if (notifTimer <= 0f && notifAdmin) DropAdminNotificationSlot();   // FIX 1 M1: an admin toast's text goes at its end
            if (notifTimer <= 0f && notifQueue.Count > 0)
            {
                var n = notifQueue[0]; notifQueue.RemoveAt(0);
                notifText = n.text; notifColor = n.color; notifTimer = n.dur; notifAdmin = false;
            }
            if (notifTimer <= 0f) return;
            // OnGUI runs 2+ times per frame (Layout + Repaint + one per input event);
            // only tick the timer on Repaint or toasts live at half nominal duration or less.
            notifTimer -= Time.unscaledDeltaTime;
            float alpha = Mathf.Clamp01(notifTimer / 0.75f);

            if (notifStyle == null)
            {
                notifStyle = new GUIStyle(GUI.skin.label);
                notifStyle.fontSize = 16;
                notifStyle.fontStyle = FontStyle.Bold;
                notifStyle.alignment = TextAnchor.MiddleCenter;
                notifStyle.wordWrap = true;
                // ROUNDS' IMGUI skin has taller font metrics than nominal point size;
                // Clip halves the top/bottom lines of any wrapped message.
                notifStyle.clipping = TextClipping.Overflow;
            }

            var color = new Color(notifColor.r, notifColor.g, notifColor.b, alpha);
            var origColor = GUI.contentColor;
            GUI.contentColor = color;

            float width = 500;
            float x = (Screen.width - width) / 2f;
            // Size to rendered content (multi-line grows upward from the same baseline).
            float h = Mathf.Clamp(notifStyle.CalcHeight(new GUIContent(notifText), width), 24f, 120f);
            // The set band (item 10) occupies this exact baseline when it is
            // live, so the single toast steps above it. Zero — i.e. the
            // original rect, byte for byte — whenever no set is on screen,
            // which is every case that existed before the band did.
            float y = Screen.height - 80 - (h - 24f) - NotificationSetLift();

            var bgTex = Texture2D.whiteTexture;
            GUI.DrawTexture(new Rect(x, y - 6, width, h + 12), bgTex, ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, alpha * 0.5f), 0, 0);
            GUI.Label(new Rect(x, y, width, h), notifText, notifStyle);
            GUI.contentColor = origColor;
        }

        /// <summary>Vertical room the live set band is occupying at the single
        /// toast's baseline, or 0 when the band is empty.</summary>
        private static float NotificationSetLift()
        {
            return notifSetEntries.Count > 0 ? notifSetRowH + 14f : 0f;
        }

        // Baseline of the set band's TOP edge. Same anchor as the single
        // toast, and the band is short by design, so it lives in the strip
        // BETWEEN the neighbours it must not cover. RECTS BEING AVOIDED —
        // do not move this without re-checking them:
        //   chat message panel : x 8..452, BOTTOM edge Screen.height - 90,
        //                        grows UPWARD  -> band top must stay below it
        //   chat input assembly: x 14..w+26, Screen.height-90 .. -30 (only
        //                        while the player is typing; it is drawn
        //                        LATER in DrawUI so it paints on top, which
        //                        is the correct precedence for a focused
        //                        text field — a ~4s toast band losing to the
        //                        box the player is actively typing in)
        //   spectator roster   : x Screen.width-420.., Screen.height-28 .. -6
        //   F5 menu bottom bar : a 26px row at roughly Screen.height - 30
        //   debug input overlay: Screen.height - 14
        //   lag notices        : x 6..646, y 24..88 — or y 44..108 while the
        //                        H2H banner (y 22..42, 10 s) is up, which the
        //                        stack sits under via lagBaseY (r3 L8); up to
        //                        four 16px grey lines under the FPS/ping label; opt-in
        //                        [Network] LagNotices, plain-1v1 fighter seats
        //                        only, never the broadcast identity; drawn right
        //                        after DrawFPS, so every later overlay paints
        //                        over it — Release B §4.)
        //   music credit line  : x 12.., Screen.height-26 .. -8 (one ~18px
        //                        grey line, width follows the label; broadcast
        //                        attribution / opt-in now-playing toast; drawn
        //                        EARLY in DrawUI, so the chat input, the input
        //                        overlay and the spectator roster all paint
        //                        over it — deliberate: attribution loses to
        //                        interactive surfaces. Very narrow windows can
        //                        run it under the right-anchored roster; the
        //                        roster wins by draw order, accepted trade.)
        // At rowH ~26 the band spans H-83 .. H-51, clear of the roster, the
        // menu's bottom bar, the input overlay and the music credit at every
        // width, which is why it needs no horizontal constraint and can use
        // the full screen for its width budget.
        private const float NOTIF_SET_BASE_Y = 80f;
        private const float NOTIF_SET_MARGIN = 24f;   // free space at each edge
        private const float NOTIF_SET_GAP = 10f;      // between cells
        private const float NOTIF_SET_PAD_X = 9f;     // inside each cell
        private static readonly int[] NOTIF_SET_FONT_LADDER = { 15, 13, 11 };

        /// <summary>Measure + place every cell. Runs only when the set or the
        /// screen width changes — NEVER per Repaint: CalcSize on N cells for
        /// every IMGUI pass is exactly the #162 trap.
        ///
        /// WIDTH BUDGET (the overflow rule, and its worst case):
        /// entries are capped at NOTIF_SET_MAX_CHARS = 34 characters, so a
        /// cell is at most ~34 glyphs plus 18px of padding. The font shrinks
        /// down the ladder 15 -> 13 -> 11 until the row fits the usable width;
        /// if it still does not fit at 11, leading cells are kept and the tail
        /// collapses into a "+N" cell. Worst case is a 10-player FFA cycle
        /// announcing 9 picks AND 9 rolling removals = 18 cells: at 11pt that
        /// is roughly 18 x 160px = 2880px against 1872px usable at 1920 wide,
        /// so about 11 cells render and the rest read "+7". It is ONE row at
        /// every size — the request was "horizontal ... so it doesn't get in
        /// the way of gameplay", and a band that wraps upward would fail that
        /// however horizontal each row was.
        ///
        /// The "+N" cull is the load-bearing half, not the ladder: if ROUNDS'
        /// IMGUI skin font ignores fontSize (a non-dynamic font would make all
        /// three ladder steps measure identically), the ladder simply becomes
        /// a no-op and the cull still bounds the row to the usable width. The
        /// band can therefore never run off screen, whichever way the font
        /// behaves.</summary>
        private static void LayoutNotificationSet()
        {
            notifSetLayoutWidth = Screen.width;
            notifSetLayoutCount = notifSetEntries.Count;
            notifSetOverflowText = "";
            float usable = Mathf.Max(120f, Screen.width - NOTIF_SET_MARGIN * 2f);

            var content = new GUIContent();
            float[] widths = new float[notifSetEntries.Count];
            int chosenFont = NOTIF_SET_FONT_LADDER[NOTIF_SET_FONT_LADDER.Length - 1];
            float total = 0f;
            bool fits = false;
            for (int f = 0; f < NOTIF_SET_FONT_LADDER.Length; f++)
            {
                notifSetStyle.fontSize = NOTIF_SET_FONT_LADDER[f];
                total = 0f;
                for (int i = 0; i < notifSetEntries.Count; i++)
                {
                    content.text = notifSetEntries[i].text;
                    widths[i] = notifSetStyle.CalcSize(content).x + NOTIF_SET_PAD_X * 2f;
                    total += widths[i];
                }
                total += NOTIF_SET_GAP * Mathf.Max(0, notifSetEntries.Count - 1);
                chosenFont = NOTIF_SET_FONT_LADDER[f];
                if (total <= usable) { fits = true; break; }
            }
            notifSetStyle.fontSize = chosenFont;
            notifSetRowH = Mathf.Max(22f, notifSetStyle.lineHeight + 8f);

            int shownCount = notifSetEntries.Count;
            if (!fits)
            {
                // Keep leading cells, reserving room for the "+N" marker.
                float markerW = notifSetStyle.CalcSize(new GUIContent("+99")).x + NOTIF_SET_PAD_X * 2f;
                float run = 0f;
                shownCount = 0;
                for (int i = 0; i < notifSetEntries.Count; i++)
                {
                    float add = widths[i] + (shownCount > 0 ? NOTIF_SET_GAP : 0f);
                    if (run + add + NOTIF_SET_GAP + markerW > usable) break;
                    run += add;
                    shownCount++;
                }
                // A single cell wider than the whole band: clamp it to the
                // band and show it alone (the Overflow clipping lets the text
                // bleed) rather than rendering an empty band.
                if (shownCount == 0)
                {
                    shownCount = 1;
                    widths[0] = Mathf.Min(widths[0], usable);
                    run = widths[0];
                }
                int hidden = notifSetEntries.Count - shownCount;
                notifSetOverflowText = "+" + hidden.ToString(System.Globalization.CultureInfo.InvariantCulture);
                total = run + NOTIF_SET_GAP + markerW;
                notifSetOverflowRect = new Rect(0f, 0f, markerW, notifSetRowH);
            }

            float x = (Screen.width - total) * 0.5f;
            float y = Screen.height - NOTIF_SET_BASE_Y;
            for (int i = 0; i < notifSetEntries.Count; i++)
            {
                var e = notifSetEntries[i];
                e.shown = i < shownCount;
                if (!e.shown) { e.rect = new Rect(0, 0, 0, 0); continue; }
                e.rect = new Rect(x, y, widths[i], notifSetRowH);
                x += widths[i] + NOTIF_SET_GAP;
            }
            if (notifSetOverflowText.Length > 0)
                notifSetOverflowRect = new Rect(x, y, notifSetOverflowRect.width, notifSetRowH);
        }

        private static bool notifSetErrorLogged = false;

        /// <summary>Fenced because this method is inserted BEFORE
        /// DrawNotification in the draw chain and DrawUI has no try/catch: an
        /// unhandled throw here would starve the single-slot toast and every
        /// overlay after it for as long as the band had entries (#255). The
        /// band clears itself on the way out so a throwing set cannot repeat.</summary>
        private static void DrawNotificationSet()
        {
            try { DrawNotificationSetInner(); }
            catch (Exception ex)
            {
                notifSetEntries.Clear();
                if (!notifSetErrorLogged)
                {
                    notifSetErrorLogged = true;
                    Plugin.Log.LogWarning($"[NOTIF] set band draw failed (band disabled for this set): {ex.Message}");
                }
            }
        }

        private static void DrawNotificationSetInner()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            if (notifSetEntries.Count == 0) return;

            // Per-entry expiry, ticked ONCE per Repaint (#162 — with N entries
            // the multi-pass OnGUI cost the single slot already documents gets
            // N times worse, and an expiry deadline in unscaled time is also
            // immune to the pick-phase slow-mo that makes Time.time crawl,
            // #221).
            float now = Time.unscaledTime;
            bool dropped = false;
            for (int i = notifSetEntries.Count - 1; i >= 0; i--)
                if (notifSetEntries[i].until <= now) { notifSetEntries.RemoveAt(i); dropped = true; }
            if (notifSetEntries.Count == 0) return;

            if (notifSetStyle == null)
            {
                notifSetStyle = new GUIStyle(GUI.skin.label);
                notifSetStyle.fontStyle = FontStyle.Bold;
                notifSetStyle.alignment = TextAnchor.MiddleCenter;
                notifSetStyle.wordWrap = false;     // width is the variable here
                // ROUNDS' IMGUI skin has taller font metrics than the nominal
                // point size, and OS-fallback glyphs (Cyrillic/CJK) are taller
                // still — Clip would render a translated cell BLANK
                // (#292/#297). Overflow bleeds inside the row's own padding.
                notifSetStyle.clipping = TextClipping.Overflow;
                // Hostile-input rule (#237): these cells carry player display
                // names. richText OFF means a tag that survived the caller's
                // sanitiser renders literally instead of recolouring the band.
                notifSetStyle.richText = false;
            }

            if (dropped || notifSetLayoutWidth != Screen.width
                || notifSetLayoutCount != notifSetEntries.Count)
                LayoutNotificationSet();

            var bgTex = Texture2D.whiteTexture;
            var origColor = GUI.contentColor;
            for (int i = 0; i < notifSetEntries.Count; i++)
            {
                var e = notifSetEntries[i];
                if (!e.shown) continue;
                float alpha = Mathf.Clamp01((e.until - now) / 0.75f);
                GUI.DrawTexture(new Rect(e.rect.x, e.rect.y - 3f, e.rect.width, e.rect.height + 6f),
                    bgTex, ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, alpha * 0.55f), 0, 0);
                GUI.contentColor = new Color(e.color.r, e.color.g, e.color.b, alpha);
                GUI.Label(e.rect, e.text, notifSetStyle);
            }
            if (notifSetOverflowText.Length > 0)
            {
                float alpha = Mathf.Clamp01((notifSetEntries[0].until - now) / 0.75f);
                GUI.DrawTexture(new Rect(notifSetOverflowRect.x, notifSetOverflowRect.y - 3f,
                        notifSetOverflowRect.width, notifSetOverflowRect.height + 6f),
                    bgTex, ScaleMode.StretchToFill, true, 0, new Color(0, 0, 0, alpha * 0.55f), 0, 0);
                GUI.contentColor = new Color(0.8f, 0.8f, 0.85f, alpha);
                GUI.Label(notifSetOverflowRect, notifSetOverflowText, notifSetStyle);
            }
            GUI.contentColor = origColor;
        }

        private static float matchStatusCacheUntil = 0f;
        private static bool matchStatusCachedRanked = false;
        // Set by RefreshMatchStatusCache: this match is 1v2 (unranked beta), so
        // the banner/series/participant lines use the 1v2 shape.
        private static bool matchStatusIsOvt = false;
        private static string matchStatusSeries = "", matchStatusH2H = "";
        private static Color matchStatusH2HTint = new Color(0.7f, 0.7f, 0.7f);

        private static void RefreshMatchStatusCache(bool isRanked)
        {
            matchStatusCacheUntil = Time.unscaledTime + 0.25f;
            matchStatusCachedRanked = isRanked;
            matchStatusSeries = "";

            matchStatusH2H = "";

            // ── 1v2 (bug #91 comments 2/3) ────────────────────────────────
            // The whole line below is 1v1-shaped: it reads matchIsRanked (which
            // is forced true for ANY mod-issued room, 1v2 included, so the HUD
            // claimed "RANKED - Recording" in an unranked beta mode), the 1v1
            // BO3 counters (deliberately frozen at 0-0 in ovt rooms), and a
            // single opponentDisplayName (so a 3-player game read "vs <one
            // player>"). Give 1v2 its own honest line. This changes only what
            // is DISPLAYED — matchIsRanked itself is load-bearing for report
            // routing and stays exactly as it is.
            matchStatusIsOvt = false;
            string ovtRoom = "";
            try { ovtRoom = Photon.Pun.PhotonNetwork.CurrentRoom?.Name ?? ""; } catch { }
            if (ovtRoom.StartsWith("ovt_", StringComparison.Ordinal))
            {
                matchStatusIsOvt = true;
                int solo = GameStateWatcher.OvtSoloWins, duo = GameStateWatcher.OvtDuoWins;
                bool localIsSolo = GameStateWatcher.LocalTeamId == 0;
                matchStatusSeries = localIsSolo
                    ? I18n.TrF("1v2 Series: You {0} - {1} Duo", solo, duo)
                    : I18n.TrF("1v2 Series: Duo {0} - {1} Solo", duo, solo);

                var mates = new List<string>();
                var foes = new List<string>();
                try
                {
                    int myTeam = -1;
                    var mp = Photon.Pun.PhotonNetwork.LocalPlayer?.CustomProperties;
                    if (mp != null && mp.ContainsKey(Player.VAR_TEAMID))
                        int.TryParse(mp[Player.VAR_TEAMID]?.ToString(), out myTeam);
                    foreach (var pp in RoomActors.ActiveFighters())   // census: a spectator is neither mate nor foe
                    {
                        if (pp == null || pp.IsLocal) continue;
                        string nm = GameStateWatcher.CleanPlayerName(pp.NickName ?? "?");
                        if (string.IsNullOrEmpty(nm)) nm = "?";
                        if (nm.Length > 14) nm = nm.Substring(0, 14);
                        int t = -1;
                        if (pp.CustomProperties != null && pp.CustomProperties.ContainsKey(Player.VAR_TEAMID))
                            int.TryParse(pp.CustomProperties[Player.VAR_TEAMID]?.ToString(), out t);
                        // Missing t_id => treat as opponent (same convention the
                        // leaver banner uses); self-corrects on the next refresh.
                        if (t >= 0 && myTeam >= 0 && t == myTeam) mates.Add(nm); else foes.Add(nm);
                    }
                }
                catch { }
                matchStatusH2HTint = new Color(0.82f, 0.82f, 0.82f);
                /* ONE whole template per shape, never composed from Tr'd pieces
                 * (learning #298c). The old form was TrF("w/ {0}   ") + TrF("vs {0}"),
                 * and neither half could ever become a key: "w/ {0}   " has one
                 * letter plus trailing spaces, and "vs {0}" is a two-letter
                 * connector the extractor deliberately refuses. So this line
                 * rendered English in every locale. Three templates because the
                 * teammate-only and enemy-only cases are real (a 1v2 solo has no
                 * mates; a spectator-shaped read can have no foes), and a
                 * translator needs the whole sentence to order it correctly. */
                string _mates = string.Join(" + ", mates.ToArray());
                string _foes  = string.Join(" + ", foes.ToArray());
                matchStatusH2H = mates.Count > 0 && foes.Count > 0
                        ? I18n.TrF("w/ {0}   vs {1}", _mates, _foes)
                        : mates.Count > 0 ? I18n.TrF("w/ {0}", _mates)
                        : foes.Count > 0  ? I18n.TrF("vs {0}", _foes)
                        : "";
                return;
            }

            if (isRanked)
            {
                // July 26 (Sid item 4): "(session X-X)" was a rolling 3h-window
                // tally across ALL opponents — confusing and reading as wrong.
                // Replaced with the lifetime head-to-head SERIES record vs the
                // CURRENT opponent, served by GET /players/{opp}?viewer_steam_id=
                // (h2h_series_wins/losses, already computed server-side) and
                // kept live locally by OnSeriesCompletedVsOpponent. Until the
                // fetch lands (or when the opponent has no real Steam ID) the
                // line shows just the series score — never a wrong number.
                matchStatusSeries = I18n.TrF("Series Score: {0} - {1}",
                    GameStateWatcher.CurrentSeriesGamesWon, GameStateWatcher.CurrentSeriesGamesLost);
                try
                {
                    string sid = GameStateWatcher.OpponentSteamId;
                    if (!string.IsNullOrEmpty(sid) && !sid.StartsWith("photon_"))
                    {
                        ApiClient.FetchOpponentLifetime(sid);  // no-op after first call per opponent
                        int[] h2h;
                        if (ApiClient.CachedOppLifetime.TryGetValue(sid, out h2h)
                            && h2h != null && h2h.Length >= 4)
                            matchStatusSeries += I18n.TrF("   (Total Series {0} - {1})", h2h[2], h2h[3]);
                    }
                }
                catch { }
            }

            try
            {
                string oppSid = GameStateWatcher.OpponentSteamId;
                string oppName = GameStateWatcher.OpponentDisplayName;
                var rp = Photon.Pun.PhotonNetwork.CurrentRoom?.CustomProperties;
                bool isCrFf = rp != null && rp.ContainsKey("cr_ff");
                if (isCrFf || string.IsNullOrEmpty(oppName) || oppName == "Opponent"
                    || (oppSid != null && oppSid.StartsWith("photon_")))
                    return;

                int w = 0, l = 0;
                int[] counts;
                var dict = GameStateWatcher.SessionWLByOpponent;
                if (dict != null && dict.TryGetValue(oppName, out counts)
                    && counts != null && counts.Length >= 4)
                {
                    w = counts[0] + counts[2];
                    l = counts[1] + counts[3];
                }
                string shortName = oppName.Length > 18 ? oppName.Substring(0, 18) : oppName;
                if (w + l > 0)
                {
                    matchStatusH2HTint = w > l ? new Color(0.6f, 1f, 0.6f)
                                           : w < l ? new Color(1f, 0.6f, 0.6f)
                                                   : new Color(0.85f, 0.85f, 0.85f);
                    matchStatusH2H = I18n.TrF("vs {0}: {1}-{2} this session", shortName, w, l);
                }
                else
                {
                    matchStatusH2HTint = new Color(0.7f, 0.7f, 0.7f);
                    matchStatusH2H = I18n.TrF("vs {0}: first game this session", shortName);
                }
            }
            catch { }
        }

        private static void DrawMatchStatus()
        {
            if (Event.current == null || Event.current.type != EventType.Repaint) return;
            if (!MatchTracker.IsInMatch) return;
            // FFA draws its own per-player score strip at the very top
            // (DrawFfaScoreStrip). This 1v1-shaped block would paint a "RANKED -
            // Recording" banner straight over it — ffa_ rooms force
            // matchIsRanked true like every mod-issued room.
            try { if (FfaMode.EngineActive()) return; } catch { }
            bool isRanked = GameStateWatcher.MatchIsRanked;
            if (statusStyle == null)
            {
                statusStyle = new GUIStyle(GUI.skin.label);
                statusStyle.fontSize = 11;
                statusStyle.fontStyle = FontStyle.Bold;
                statusStyle.alignment = TextAnchor.MiddleCenter;
            }
            if (scoreStyle == null)
            {
                scoreStyle = new GUIStyle(GUI.skin.label);
                scoreStyle.fontSize = 14;
                scoreStyle.fontStyle = FontStyle.Bold;
                scoreStyle.alignment = TextAnchor.MiddleCenter;
            }
            if (Time.unscaledTime >= matchStatusCacheUntil || matchStatusCachedRanked != isRanked)
                RefreshMatchStatusCache(isRanked);
            var oc = GUI.contentColor;
            // This block lays ITSELF out downward over a variable number of
            // lines, so it opens a band rather than claiming a fixed height:
            // bandTop is the y its first line starts from, and CloseTopStrip
            // below states the lowest edge it actually reached. Opened after
            // every early return above, so a frame on which nothing paints
            // leaves no hole in the column.
            float bandTop = OpenTopStrip();
            // Bottom edge of everything this block paints, accumulated as a
            // RUNNING MAX over the lines and declared at the end so whatever
            // claims next (today: the leaver bar, the tournament bar and the
            // room-rules strip, all later in DrawUI) starts under it instead of
            // over it. Tracked PER LINE rather than re-derived from the
            // conditions, so a later edit to these lines carries it along.
            //
            // Max, not plain assignment (Sept 15 review item 2): every path
            // below is monotone TODAY, so last-write-wins returns the same
            // number - but the first HUD row inserted above the H2H row would
            // then report a bottom edge SMALLER than the rows above it, and the
            // surfaces below would climb back onto the series line with a
            // screenshot as the first signal. The guarantee belongs here, in
            // this function, not in what the next editor happens to know.
            // 0 = this block painted nothing.
            float stackBottom = 0f;

            // Top banner: "RANKED - Recording" only on ranked; 1v2 gets its own
            // honest label (unranked beta). Casual gets no banner — the score
            // line below floats up so it sits where the banner would have.
            bool ovt = matchStatusIsOvt;
            bool showBanner = ovt || isRanked;
            float scoreY;
            if (showBanner)
            {
                float bannerY = bandTop + 8f;
                // Bug 231 (Sid: "make it gold and have it above the RANKED -
                // Recording message"): tournament matches get a GOLD line
                // ABOVE the ranked banner. The label comes from the
                // /series/preflight response (contract 1) via GameStateWatcher,
                // which sanitized + length-capped it at store time so this
                // per-Repaint path does zero string work (#162). Empty label
                // (sct- room-identity seed) falls back to the generic line.
                if (!ovt && GameStateWatcher.IsTournamentMatch)
                {
                    string tLabel = GameStateWatcher.TournamentLabel;
                    GUI.contentColor = new Color(1f, 0.843f, 0f);   // #FFD700 gold
                    GUI.Label(new Rect((Screen.width - 420) / 2f, bannerY, 420, 18),
                        string.IsNullOrEmpty(tLabel) ? I18n.Tr("TOURNAMENT MATCH") : tLabel,
                        statusStyle);
                    bannerY += 18f;
                    stackBottom = Mathf.Max(stackBottom, bannerY);
                }
                GUI.contentColor = ovt ? new Color(0.55f, 0.8f, 1f) : Color.green;
                GUI.Label(new Rect((Screen.width - 220) / 2f, bannerY, 220, 18),
                    ovt ? I18n.Tr("1v2 - UNRATED") : I18n.Tr("RANKED - Recording"), statusStyle);
                stackBottom = Mathf.Max(stackBottom, bannerY + 18f);
                scoreY = bannerY + 20f;   // 28 when no tournament line — unchanged layout
            }
            else
            {
                scoreY = bandTop + 8f;
            }

            // Two HUD lines under the RANKED banner — both pulled from
            // local counters in GameStateWatcher rather than the
            // /series/active cache, because that cache only refreshes
            // when the F5 leaderboard tab is open and is therefore stale
            // mid-match. Casual matches still get the per-opponent H2H
            // line (the only useful stat for a casual queue).
            float nextLineY = scoreY;
            if (showBanner && !string.IsNullOrEmpty(matchStatusSeries))
            {
                // Wider rect: the Series line now carries the session series
                // record too. The old blue "Session:" row is gone, so the H2H
                // line below moves up one row instead of leaving a gap.
                GUI.contentColor = new Color(1f, 0.85f, 0.3f);
                GUI.Label(new Rect((Screen.width - 380) / 2f, scoreY, 380, 22),
                    matchStatusSeries, scoreStyle);
                stackBottom = Mathf.Max(stackBottom, scoreY + 22f);
                nextLineY = scoreY + 18;
            }

            if (!string.IsNullOrEmpty(matchStatusH2H))
            {
                // 1v2 names up to three players on this line — needs the room.
                float hw = ovt ? 560f : 360f;
                GUI.contentColor = matchStatusH2HTint;
                GUI.Label(new Rect((Screen.width - hw) / 2f, nextLineY, hw, 20),
                    matchStatusH2H, scoreStyle);
                stackBottom = Mathf.Max(stackBottom, nextLineY + 20f);
            }
            // Closes the band opened above. A stackBottom still at 0, or at or
            // above bandTop, means no line painted and the band consumes
            // nothing — the casual-match path (no banner, no series line, no
            // H2H) reaches here exactly that way.
            CloseTopStrip(stackBottom);
            GUI.contentColor = oc;
        }

        private static GUIStyle scoreStyle;
    }
}
