using System.Text;

namespace CompetitiveRounds
{
    /// <summary>CLIENT-FOLD-4-FIX1: the overlay's pure decisions (OverlayRules.cs),
    /// executed by the client harness as suite "overlay". Every case prints what it
    /// measured in got=.</summary>
    internal static class OverlayRulesCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            EscapeCases(r);
            AuditCases(r);
            FlightCases(r);
            TipCases(r);
            SurfaceCases(r);
            AuthorityCases(r);
            return r;
        }

        // ---- H1 (FIX2): the one list of the surfaces over a page -------------------------

        private static void SurfaceCases(SelfTestResult r)
        {
            // a picker opened over a page captures a title and rows; an identity change closes the list
            bool pickerOpen = true; string pickerTitle = "Ban which player?"; string[] rows = { "row a", "row b" };
            bool bansOpen = true, infoOpen = true;
            var failedNames = new StringBuilder();
            var set = new SurfaceSet()
                .Add("bans windows", () => { bansOpen = false; })
                .Add("broken", () => { throw new System.InvalidOperationException("x"); })
                .Add("list picker", () => { pickerOpen = false; pickerTitle = ""; rows = null; })
                .Add("info popup", () => { infoOpen = false; });
            int bad = set.CloseAll((name, ex) => failedNames.Append(name).Append(':').Append(ex.GetType().Name));
            Check(r, "surfaces: after an identity change no picker stands and nothing it captured is left",
                  !pickerOpen && pickerTitle == "" && rows == null,
                  "open=" + pickerOpen + " title=" + pickerTitle + " rows=" + (rows == null ? "null" : rows.Length.ToString()));
            Check(r, "surfaces: a closer that throws stops none of the others, and its name alone is noted",
                  bad == 1 && !bansOpen && !infoOpen && failedNames.ToString() == "broken:InvalidOperationException",
                  "bad=" + bad + " bans=" + bansOpen + " info=" + infoOpen + " noted=" + failedNames);
            int again = set.CloseAll(null);
            Check(r, "surfaces: closing the list again with nothing open changes nothing and needs no failure note",
                  again == 1 && !pickerOpen && set.Count == 4, "bad=" + again + " count=" + set.Count);
        }

        // ---- H2 (FIX2): a completion acts only under the authority it was sent under -------

        private static void AuthorityCases(SelfTestResult r)
        {
            int epoch = 3; int acted = 0, dropped = 0; string note = "";
            var cb = AuthorityRules.Under(() => epoch, 3, (ok, b) => acted++, (ok, b) => { dropped++; note = ok + ":" + b; });
            cb(true, "first");
            Check(r, "authority: an answer under the epoch it was sent under acts", acted == 1 && dropped == 0, "acted=" + acted + " dropped=" + dropped);
            epoch = 4;
            cb(true, "late");
            Check(r, "authority: an answer after the epoch moved acts on nothing and writes only its outcome note",
                  acted == 1 && dropped == 1 && note == "True:late", "acted=" + acted + " dropped=" + dropped + " note=" + note);
            var quiet = AuthorityRules.Under(() => epoch, 3, (ok, b) => acted++, null);
            quiet(false, "x");
            Check(r, "authority: a dropped answer with no note to write still acts on nothing", acted == 1, "acted=" + acted);
            string a = AuthorityRules.FollowUpId("7001", AuthorityNeed.Admin, true, false);
            string b2 = AuthorityRules.FollowUpId("7001", AuthorityNeed.Admin, false, true);
            string c = AuthorityRules.FollowUpId("7001", AuthorityNeed.Moderator, false, true);
            string d = AuthorityRules.FollowUpId("unknown", AuthorityNeed.Identity, true, true);
            string e = AuthorityRules.FollowUpId("7001", AuthorityNeed.Identity, false, false);
            string f = AuthorityRules.FollowUpId("7001", AuthorityNeed.Moderator, false, false);
            // M4: a completion opens its surface over the page it was asked from, newest first
            string due = OverlayRules.SurfaceDue(3, 3, 9, 9, true) + "," + OverlayRules.SurfaceDue(3, 3, 9, 10, true) + ","
                       + OverlayRules.SurfaceDue(2, 3, 9, 9, true) + "," + OverlayRules.SurfaceDue(3, 3, 9, 9, false);
            Check(r, "surfaces: a completion opens over its page alone, never after a departure, a newer request or the overlay's close",
                  due == "True,False,False,False", due);
            Check(r, "authority: a follow-up goes as the identity current now and only with the flag its route needs",
                  a == "7001" && b2 == null && c == "7001" && d == null && e == "7001" && f == null,
                  "admin=" + a + " modOnAdmin=" + b2 + " mod=" + c + " unresolved=" + d + " plain=" + e + " none=" + f);
            // CLIENT-FOLD-6 FIX 1C: M3's two arms as a ban's, a length change's and an unban's answers reach them;
            // "due" is SurfaceDue's own answer for the ticket (true: the page still open and the request the newest)
            string lenBan = "Ban recorded: 30 days", lenChange = "Time left: 6 days";
            string banDue = OverlayRules.ModerationShown(true, true, "Ban", lenBan, "{0} - done", "{0} - refused");
            string banLeft = OverlayRules.ModerationShown(OverlayRules.SurfaceDue(3, 3, 9, 10, true), true, "Ban", lenBan, "{0} - done", "{0} - refused");
            string chLeft = OverlayRules.ModerationShown(OverlayRules.SurfaceDue(3, 4, 9, 9, true), true, "Time left", lenChange, "{0} - done", "{0} - refused");
            Check(r, "moderation (FIX 1C): a ban's success shows the recorded length on its page and, after the page was left or a newer request went out, the title and done alone",
                  banDue == lenBan && banLeft == "Ban - done" && chLeft == "Time left - done",
                  "due=" + banDue + " left=" + banLeft + " newer=" + chLeft);
            string unDue = OverlayRules.ModerationShown(true, false, "Unban", null, "{0} - done", "{0} - refused");
            string unLeft = OverlayRules.ModerationShown(OverlayRules.SurfaceDue(3, 3, 9, 10, true), false, "Unban", null, "{0} - done", "{0} - refused");
            string unClosed = OverlayRules.ModerationShown(OverlayRules.SurfaceDue(3, 3, 9, 9, false), false, "Unban", null, "{0} - done", "{0} - refused");
            Check(r, "moderation (FIX 1C): an unban's refusal opens the popup on its page and, after the page was left or the overlay closed, the title and refused alone, no popup",
                  unDue == null && unLeft == "Unban - refused" && unClosed == "Unban - refused",
                  "due=" + (unDue ?? "popup") + " left=" + unLeft + " closed=" + unClosed);
        }

        // ---- F8: the cut-text line follows the text of the cell it shows -----------------

        private static void TipCases(SelfTestResult r)
        {
            bool same = OverlayRules.TipRewrite(true, true, "Name A", "Name A");
            bool changed = OverlayRules.TipRewrite(true, true, "Name A", "Name B");
            bool other = OverlayRules.TipRewrite(false, true, "Name A", "Name A");
            bool hidden = OverlayRules.TipRewrite(true, false, "Name A", "Name A");
            Check(r, "tip: the line keeps its text for the same cell and text, and writes it again for a new text, another cell or after a hide",
                !same && changed && other && hidden, "same=" + same + " new text=" + changed + " other cell=" + other + " hidden=" + hidden);
        }

        // ---- F4: one in-flight mark, a host and a generation, expiry by a bound ----------

        private static void FlightCases(SelfTestResult r)
        {
            bool gone = false;
            var m = new InFlightMark(100);
            m.Begin(() => gone, 0);
            bool busy = m.Busy(50), gaveUpEarly = m.GaveUp(50);
            gone = true;
            bool afterHost = m.Busy(50), gaveUpHost = m.GaveUp(50);
            Check(r, "flight: a mark refuses a second read while its host stands; a host that reads gone refuses nothing and counts as given up",
                busy && !gaveUpEarly && !afterHost && gaveUpHost, "busy=" + busy + " host gone busy=" + afterHost + " given up=" + gaveUpHost);
            var b = new InFlightMark(100);
            b.Begin(() => false, 0);
            bool inside = b.Busy(100), past = b.Busy(100.5), pastGaveUp = b.GaveUp(100.5);
            Check(r, "flight: a mark older than its bound refuses nothing and counts as given up",
                inside && !past && pastGaveUp, "at the bound=" + inside + " past it=" + past + " given up=" + pastGaveUp);
            var c = new InFlightMark(100);
            int g1 = c.Begin(() => false, 0);
            int g2 = c.Begin(() => false, 1);
            bool oldTaken = c.End(g1), stillBusy = c.Busy(2), newTaken = c.End(g2), freed = !c.Busy(2);
            Check(r, "flight: an older generation's answer changes nothing and releases nothing of its successor",
                !oldTaken && stillBusy && newTaken && freed, "old taken=" + oldTaken + " still busy=" + stillBusy + " new taken=" + newTaken + " freed=" + freed);
            var d = new InFlightMark(100);
            int g3 = d.Begin(() => false, 0);
            d.Clear();
            bool clearedBusy = d.Busy(1), lateTaken = d.End(g3), clearedGaveUp = d.GaveUp(1);
            Check(r, "flight: after a clear no read is under way, none counts as given up, and the answer still on the wire is not taken",
                !clearedBusy && !lateTaken && !clearedGaveUp, "busy=" + clearedBusy + " late taken=" + lateTaken + " given up=" + clearedGaveUp);
            double limit = ReadGateRules.HoldLimitSeconds + 7 * 20.0 + 20.0;
            Check(r, "flight: an admin read's bound is past its request's own time limit, by a margin",
                InFlightMark.AdminReadSeconds > limit && InFlightMark.AdminReadSeconds <= limit + 120, "bound=" + InFlightMark.AdminReadSeconds + " limit=" + limit);
        }

        // ---- F3: the audit writes no shown text under a surface that holds admin data ----

        private static void AuditCases(SelfTestResult r)
        {
            var marked = new System.Collections.Generic.List<string> { "AdminPanel/APagesRoot/APage2" };
            string inside = UiAuditRules.Line("w", "page", "CUT", "AdminPanel/APagesRoot/APage2/AB0/ABC/ABR", "Reason text", "wants 1x1", UiAuditRules.UnderAny("AdminPanel/APagesRoot/APage2/AB0/ABC/ABR", marked));
            string outside = UiAuditRules.Line("w", "page", "CUT", "Home/Title", "Welcome", "wants 1x1", UiAuditRules.UnderAny("Home/Title", marked));
            Check(r, "audit: a text under a surface that holds admin data is written as its length alone; one outside keeps its text",
                inside.Contains("\"<11 chars>\"") && !inside.Contains("Reason") && outside.Contains("\"Welcome\""), inside + " / " + outside);
            // M2 (FIX2): each category's line, the overlapped text and a DOUBLE pair with one marked place
            var leaks = new System.Collections.Generic.List<string>();
            foreach (string kind in new[] { "CUT", "OUTSIDE", "FAINT", "MARK", "OVERLAP", "DOUBLE", "DEAD" })
            {
                string at = kind == "DOUBLE" ? "Home/Title and CR_Picker/Row3" : kind == "OVERLAP" ? "CR_Picker/Row1 with CR_Picker/Row2" : "CR_Picker/Row1";
                string over = kind == "OVERLAP" ? "1x1 over \"" + UiAuditRules.Said("Banned user name", true) + "\"" : "1x1";
                string line = UiAuditRules.Line("w", "picker", kind, at, "Banned user name", over, UiAuditRules.UnderAny(at, new[] { "CR_Picker" }));
                if (line.Contains("Banned") || !line.Contains("<16 chars>")) leaks.Add(kind + ": " + line);
            }
            Check(r, "audit: every category writes a text of a marked surface as its length alone, the overlapped text and a pair with one marked place too",
                leaks.Count == 0, "kinds=7 leaks=" + leaks.Count + (leaks.Count > 0 ? " " + string.Join(" / ", leaks.ToArray()) : ""));
            bool pair = UiAuditRules.UnderAny("Home/Title with AdminPanel/APagesRoot/APage2/X", marked);
            bool near = UiAuditRules.UnderAny("AdminPanel/APagesRoot/APage20/X", marked);
            bool same = UiAuditRules.UnderAny("AdminPanel/APagesRoot/APage2", marked);
            Check(r, "audit: either path of a pair counts; a sibling whose name only begins the same does not",
                pair && !near && same, "pair=" + pair + " sibling=" + near + " the mark itself=" + same);
        }

        // ---- F5: what one Escape closes --------------------------------------------------

        // M5 (FIX2): the rule reads the set of open surfaces; the six F5 surfaces keep
        // their bits (Capture 1, ArtistPicker 2, Confirm 4, PlayerSearch 8,
        // ArtistInput 16, BanWindow 32), so the F5 cases below read as before.
        private static string Esc(long bits)   // FIX 1 M4: the set is a long (34 surfaces)
        {
            return OverlayRules.EscapeCloses((EscapeTarget)bits).ToString();
        }

        // The order the rule must keep, topmost first, spelled here by name.
        private static readonly string[] EscOrder =
        {
            "SessionReport", "MailReport", "Capture", "ArtistPicker", "Confirm", "PlayerSearch", "ArtistInput",
            "BanWindow", "AdminPrompt", "CustomBetPrompt", "LfpPrompt", "LogViewer", "CosmeticTest",
            "CosmeticReview", "ReleaseQueue", "FlagEvidence", "BugAdminViewer", "ReportViewer", "ReportForm",
            "BugReport", "ChatInput", "QuickChat", "DanceWheel", "LangPrompt", "CardPreview", "InfoPopup", "ListPicker", "TournBetsPopup", "RecentTournPopup",
            "UtilityPopup", "BinderCard", "BinderConfirm", "BinderPlayerList", "ProfileCard",
        };

        private static long Bit(string name)
        {
            return (long)(EscapeTarget)System.Enum.Parse(typeof(EscapeTarget), name);
        }

        private static void EscapeOrderCases(SelfTestResult r)
        {
            int n = EscOrder.Length, alone = 0, members = 0;
            foreach (EscapeTarget t in System.Enum.GetValues(typeof(EscapeTarget))) if (t != EscapeTarget.None) members++;
            foreach (string s in EscOrder) if (Esc(Bit(s)) == s) alone++;
            Check(r, "escape: each surface over the page, open alone, closes alone",
                alone == n && members == n, "closed alone=" + alone + " of " + n + " surfaces=" + members);

            int pairs = 0, right = 0;
            string firstWrong = "none";
            for (int i = 0; i < n; i++)
                for (int j = i + 1; j < n; j++)
                {
                    pairs++;
                    string got = Esc(Bit(EscOrder[i]) | Bit(EscOrder[j]));
                    if (got == EscOrder[i]) right++;
                    else if (firstWrong == "none") firstWrong = EscOrder[i] + "+" + EscOrder[j] + "->" + got;
                }
            Check(r, "escape: of any two open surfaces the higher one closes first, the session report first and a pinned profile card last",
                right == pairs, "pairs right=" + right + " of " + pairs + " first wrong=" + firstWrong);

            // a fixed pseudo-random walk over sets of open surfaces
            ulong x = 88172645463325252UL;   // FIX 1 M4: 64-bit, so every one of the n bits is drawn
            int sets = 0, topmost = 0, page = 0;
            for (int k = 0; k < 4000; k++)
            {
                x ^= x << 13; x ^= x >> 7; x ^= x << 17;
                long set = (long)(x & ((1UL << n) - 1UL));
                if (set == 0) continue;
                sets++;
                string want = null;
                foreach (string s in EscOrder) if ((set & Bit(s)) != 0) { want = s; break; }
                string got = Esc(set);
                if (got == want) topmost++;
                if (got == "None") page++;
            }
            Check(r, "escape: with any set of surfaces open the press closes the topmost of them and never the page",
                sets > 3000 && topmost == sets && page == 0, "sets=" + sets + " topmost=" + topmost + " to the page=" + page);

            long form = Bit("ReportForm");
            string pick = Esc(form | Bit("ArtistPicker")), log = Esc(form | Bit("LogViewer")), alone1 = Esc(form), then = Esc(0);
            Check(r, "escape: the report form's list picker and its log preview close before the form, then the form, then the page",
                pick == "ArtistPicker" && log == "LogViewer" && alone1 == "ReportForm" && then == "None",
                "picker=" + pick + " log=" + log + " form=" + alone1 + " then=" + then);

            ViewerStep s1 = OverlayRules.ViewerEscapeStep(true, true), s2 = OverlayRules.ViewerEscapeStep(false, true),
                       s3 = OverlayRules.ViewerEscapeStep(false, false), s4 = OverlayRules.ViewerEscapeStep(true, false);
            string over = Esc(Bit("ReportViewer") | Bit("ReportForm"));
            Check(r, "escape: the admin report viewer steps back one per press: the log, then the question, then the viewer",
                s1 == ViewerStep.Log && s2 == ViewerStep.Question && s3 == ViewerStep.Viewer && s4 == ViewerStep.Log
                    && over == "ReportViewer",
                "steps=" + s1 + "," + s2 + "," + s3 + " log alone=" + s4 + " viewer over form=" + over);

            // FIX 1 M4: the binder's surfaces each take a press before the page closes: the card a
            // confirm view opened first, then the confirm; the player match list alone
            string c1 = Esc(Bit("BinderCard") | Bit("BinderConfirm")), c2 = Esc(Bit("BinderConfirm")),
                   c3 = Esc(Bit("BinderPlayerList")), c4 = Esc(Bit("BinderPlayerList") | Bit("InfoPopup")), c5 = Esc(0);
            Check(r, "escape: the binder's card view, then its confirm view, then the page; the player match list closes alone",
                c1 == "BinderCard" && c2 == "BinderConfirm" && c3 == "BinderPlayerList" && c4 == "InfoPopup" && c5 == "None",
                "card+confirm=" + c1 + " confirm=" + c2 + " list=" + c3 + " list+info=" + c4 + " then=" + c5);
        }

        private static void EscapeCases(SelfTestResult r)
        {
            string ban = Esc(32), none = Esc(0);
            Check(r, "escape: with a Bans window open the window closes alone; with nothing open the page's own branch takes it",
                ban == "BanWindow" && none == "None", "window=" + ban + " nothing=" + none);
            // the Bans window open, then each prompt over it: the prompt goes first
            var got = new StringBuilder();
            foreach (int b in new[] { 32 | 16, 32 | 8, 32 | 4, 32 | 2, 32 | 1 }) got.Append(' ').Append(Esc(b));
            Check(r, "escape: a prompt over a Bans window closes before the window, the key capture first of all",
                got.ToString() == " ArtistInput PlayerSearch Confirm ArtistPicker Capture", got.ToString().Trim());
            // one press after another: the window, then nothing (the page closes on the next press)
            string first = Esc(32 | 4), second = Esc(32), third = Esc(0);
            Check(r, "escape: one surface per press: a confirm over a window, then the window, then the page",
                first == "Confirm" && second == "BanWindow" && third == "None",
                "first=" + first + " second=" + second + " third=" + third);
            int seen = 0;
            for (int b = 1; b < 64; b++) if (Esc(b) == "None") seen++;
            Check(r, "escape: whatever stands open, the press closes one of the open surfaces and never the page",
                seen == 0, "presses that went to the page with a surface open=" + seen);
            EscapeOrderCases(r);
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
