using System;
using System.Collections.Generic;

namespace CompetitiveRounds
{
    /// <summary>H1 (CLIENT-FOLD-4-FIX2): the one list of the surfaces that stand over a
    /// page, each by its closer. NativeUI.ClosePageWindows closes the list at every
    /// departure from a page and at the drop of the admin data (a change of identity or
    /// the loss of a flag). Every closer runs: one that throws stops none of the others,
    /// and the failure callback is handed its name and the exception.</summary>
    internal sealed class SurfaceSet
    {
        private readonly List<KeyValuePair<string, Action>> _closers = new List<KeyValuePair<string, Action>>();

        internal SurfaceSet Add(string name, Action close)
        {
            _closers.Add(new KeyValuePair<string, Action>(name, close));
            return this;
        }

        internal int Count { get { return _closers.Count; } }

        /// <summary>Runs every closer in the order of the list; the count of closers that threw.</summary>
        internal int CloseAll(Action<string, Exception> failed)
        {
            int bad = 0;
            for (int i = 0; i < _closers.Count; i++)
            {
                try { _closers[i].Value(); }
                catch (Exception ex)
                {
                    bad++;
                    try { if (failed != null) failed(_closers[i].Key, ex); } catch { }
                }
            }
            return bad;
        }
    }

    /// <summary>H2 (CLIENT-FOLD-4-FIX2): the authority a request to an admin or moderator
    /// route was sent under. Its completion acts only while that authority is the current
    /// one; otherwise it does nothing but hand its outcome to the dropped note. A follow-up
    /// request a completion starts asks for the identity current at its own sending.</summary>
    internal enum AuthorityNeed { Identity, Moderator, Admin }

    internal static class AuthorityRules
    {
        internal static Action<bool, string> Under(Func<int> current, int sent, Action<bool, string> answer,
                                                   Action<bool, string> dropped)
        {
            return (ok, body) =>
            {
                if (sent == current()) answer(ok, body);
                else if (dropped != null) dropped(ok, body);
            };
        }

        /// <summary>The identity a follow-up request is sent as: the local identity when it
        /// is resolved and holds what the route needs (an admin route: the admin flag; a
        /// moderator route: either flag; any other route: a resolved identity alone), else
        /// null and no request is sent.</summary>
        internal static string FollowUpId(string localId, AuthorityNeed need, bool isAdmin, bool isChatModerator)
        {
            if (string.IsNullOrEmpty(localId) || localId == "unknown") return null;
            if (need == AuthorityNeed.Admin && !isAdmin) return null;
            if (need == AuthorityNeed.Moderator && !(isAdmin || isChatModerator)) return null;
            return localId;
        }
    }

    /// <summary>The surfaces that can stand over the open page, one bit each: a set of
    /// them is what OverlayRules.EscapeCloses reads, and a single one is its answer
    /// (None: no surface takes the press and the page closes).</summary>
    [Flags]
    internal enum EscapeTarget : long
    {
        None = 0,
        Capture = 1 << 0, ArtistPicker = 1 << 1, Confirm = 1 << 2, PlayerSearch = 1 << 3,
        ArtistInput = 1 << 4, BanWindow = 1 << 5,
        // M5 (CLIENT-FOLD-4-FIX2)
        SessionReport = 1 << 6, MailReport = 1 << 7, AdminPrompt = 1 << 8, CustomBetPrompt = 1 << 9,
        LfpPrompt = 1 << 10, LogViewer = 1 << 11, CosmeticTest = 1 << 12, CosmeticReview = 1 << 13,
        ReleaseQueue = 1 << 14, FlagEvidence = 1 << 15, BugAdminViewer = 1 << 16, ReportViewer = 1 << 17,
        ReportForm = 1 << 18, BugReport = 1 << 19, ChatInput = 1 << 20, QuickChat = 1 << 21,
        DanceWheel = 1 << 22, UtilityPopup = 1 << 23, ProfileCard = 1 << 24,
        InfoPopup = 1 << 25, ListPicker = 1 << 26,   // M5: the overlay canvas's popups over the page
        LangPrompt = 1 << 27, CardPreview = 1 << 28, TournBetsPopup = 1 << 29, RecentTournPopup = 1 << 30,
        // CLIENT-FOLD-6 FIX 1 M4: the binder's surfaces over the Collection page (uGUI children of
        // the overlay root): the large card view, the trade's confirm view, the player match list
        BinderCard = 1L << 31, BinderConfirm = 1L << 32, BinderPlayerList = 1L << 33,
    }

    /// <summary>One Escape's step in the admin report viewer.</summary>
    internal enum ViewerStep { Log, Question, Viewer }

    /// <summary>Pure decisions of the F5 overlay, Unity-free (client rules harness,
    /// suite "overlay").</summary>
    internal static class OverlayRules
    {
        /// <summary>The one rule for an Escape while the page is open: of the surfaces
        /// in <paramref name="open"/>, the topmost closes alone, one per press, in this
        /// order: the session report, the mail report modal, an armed key capture, the
        /// list picker, a confirm, the player search, a text input, a window of the
        /// Bans page, the admin text prompt, the bet and ping prompts, the log
        /// preview, the cosmetic test preview, the cosmetic review, the release
        /// queue, the flag evidence, the bug report viewer, the admin report viewer
        /// (one step per press, ViewerEscapeStep), the player report form, the bug
        /// report form, the chat box, the quick chat and dance wheels, the language
        /// prompt, the card preview, the info popup,
        /// the list picker, the tournament bets and recent tournaments popups (all on
        /// the overlay canvas, over the page and the utility
        /// popup), the utility
        /// popup, the binder's large card view, its trade confirm view and its player
        /// match list (FIX 1 M4: the card a confirm view shows opens above it), then a
        /// pinned profile card. None when no surface stands: the page
        /// closes. A child stands above the surface that opens it (the form's list
        /// picker and log preview above the form). CompetitiveUI.ConsumePromptEscape
        /// asks it, once per press, from NativeUI.Tick.</summary>
        internal static EscapeTarget EscapeCloses(EscapeTarget open)
        {
            if (On(open, EscapeTarget.SessionReport)) return EscapeTarget.SessionReport;
            if (On(open, EscapeTarget.MailReport)) return EscapeTarget.MailReport;
            if (On(open, EscapeTarget.Capture)) return EscapeTarget.Capture;
            if (On(open, EscapeTarget.ArtistPicker)) return EscapeTarget.ArtistPicker;
            if (On(open, EscapeTarget.Confirm)) return EscapeTarget.Confirm;
            if (On(open, EscapeTarget.PlayerSearch)) return EscapeTarget.PlayerSearch;
            if (On(open, EscapeTarget.ArtistInput)) return EscapeTarget.ArtistInput;
            if (On(open, EscapeTarget.BanWindow)) return EscapeTarget.BanWindow;
            if (On(open, EscapeTarget.AdminPrompt)) return EscapeTarget.AdminPrompt;
            if (On(open, EscapeTarget.CustomBetPrompt)) return EscapeTarget.CustomBetPrompt;
            if (On(open, EscapeTarget.LfpPrompt)) return EscapeTarget.LfpPrompt;
            if (On(open, EscapeTarget.LogViewer)) return EscapeTarget.LogViewer;
            if (On(open, EscapeTarget.CosmeticTest)) return EscapeTarget.CosmeticTest;
            if (On(open, EscapeTarget.CosmeticReview)) return EscapeTarget.CosmeticReview;
            if (On(open, EscapeTarget.ReleaseQueue)) return EscapeTarget.ReleaseQueue;
            if (On(open, EscapeTarget.FlagEvidence)) return EscapeTarget.FlagEvidence;
            if (On(open, EscapeTarget.BugAdminViewer)) return EscapeTarget.BugAdminViewer;
            if (On(open, EscapeTarget.ReportViewer)) return EscapeTarget.ReportViewer;
            if (On(open, EscapeTarget.ReportForm)) return EscapeTarget.ReportForm;
            if (On(open, EscapeTarget.BugReport)) return EscapeTarget.BugReport;
            if (On(open, EscapeTarget.ChatInput)) return EscapeTarget.ChatInput;
            if (On(open, EscapeTarget.QuickChat)) return EscapeTarget.QuickChat;
            if (On(open, EscapeTarget.DanceWheel)) return EscapeTarget.DanceWheel;
            if (On(open, EscapeTarget.LangPrompt)) return EscapeTarget.LangPrompt;
            if (On(open, EscapeTarget.CardPreview)) return EscapeTarget.CardPreview;
            if (On(open, EscapeTarget.InfoPopup)) return EscapeTarget.InfoPopup;
            if (On(open, EscapeTarget.ListPicker)) return EscapeTarget.ListPicker;
            if (On(open, EscapeTarget.TournBetsPopup)) return EscapeTarget.TournBetsPopup;
            if (On(open, EscapeTarget.RecentTournPopup)) return EscapeTarget.RecentTournPopup;
            if (On(open, EscapeTarget.UtilityPopup)) return EscapeTarget.UtilityPopup;
            if (On(open, EscapeTarget.BinderCard)) return EscapeTarget.BinderCard;
            if (On(open, EscapeTarget.BinderConfirm)) return EscapeTarget.BinderConfirm;
            if (On(open, EscapeTarget.BinderPlayerList)) return EscapeTarget.BinderPlayerList;
            if (On(open, EscapeTarget.ProfileCard)) return EscapeTarget.ProfileCard;
            return EscapeTarget.None;
        }

        private static bool On(EscapeTarget open, EscapeTarget one)
        {
            return (open & one) != 0;
        }

        /// <summary>M5 (CLIENT-FOLD-4-FIX2): the admin report viewer steps back one
        /// per Escape: the shown log first, then the verdict question, then the
        /// viewer itself. PlayerReportUI.EscapeStep applies it.</summary>
        internal static ViewerStep ViewerEscapeStep(bool logShown, bool asking)
        {
            if (logShown) return ViewerStep.Log;
            if (asking) return ViewerStep.Question;
            return ViewerStep.Viewer;
        }

        /// <summary>M4 (CLIENT-FOLD-4-FIX2): a completion may open its surface only while
        /// the overlay is open, the page its ticket was taken over is still the open page
        /// (pageAt is pageNow: no departure since), and its ticket is the newest.</summary>
        internal static bool SurfaceDue(int ticket, int latest, int pageAt, int pageNow, bool open)
        {
            return open && ticket == latest && pageAt == pageNow;
        }

        /// <summary>CLIENT-FOLD-6 FIX 1C (M3's two arms): what a moderation answer shows. While its page
        /// ticket is due (SurfaceDue): a success its own message (a ban's recorded length, a target's name),
        /// a refusal null, which the caller shows as the popup with the server's words. Otherwise the
        /// action's title and its outcome alone, from the two formats the caller passes translated:
        /// nothing of the answer, no length, no name, no server words.</summary>
        internal static string ModerationShown(bool due, bool ok, string surface, string message, string doneFormat, string refusedFormat)
        {
            if (due) return ok ? message : null;
            return string.Format(ok ? doneFormat : refusedFormat, surface);
        }

        /// <summary>F8: the cut-text line writes its text again when it shows another
        /// cell, when it was hidden, or when the cell it shows now stands for another
        /// text (the cell was filled again under the pointer). CutTip asks it at every
        /// show and at every fill of the cell it shows.</summary>
        internal static bool TipRewrite(bool sameCell, bool visible, string shown, string whole)
        {
            if (!sameCell || !visible) return true;
            return !string.Equals(shown, whole, System.StringComparison.Ordinal);
        }
    }
}
