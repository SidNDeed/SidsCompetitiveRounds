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

            return r;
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

        }
        // ---- F3: the audit writes no shown text under a surface that holds admin data ----

        private static void AuditCases(SelfTestResult r)
        {
            var marked = new System.Collections.Generic.List<string> { "AdminPanel/APagesRoot/APage2" };
            string inside = UiAuditRules.Line("w", "page", "CUT", "AdminPanel/APagesRoot/APage2/AB0/ABC/ABR", "Reason text", "wants 1x1", UiAuditRules.UnderAny("AdminPanel/APagesRoot/APage2/AB0/ABC/ABR", marked));
            string outside = UiAuditRules.Line("w", "page", "CUT", "Home/Title", "Welcome", "wants 1x1", UiAuditRules.UnderAny("Home/Title", marked));
            Check(r, "audit: a text under a surface that holds admin data is written as its length alone; one outside keeps its text",
                inside.Contains("\"<11 chars>\"") && !inside.Contains("Reason") && outside.Contains("\"Welcome\""), inside + " / " + outside);
            bool pair = UiAuditRules.UnderAny("Home/Title with AdminPanel/APagesRoot/APage2/X", marked);
            bool near = UiAuditRules.UnderAny("AdminPanel/APagesRoot/APage20/X", marked);
            bool same = UiAuditRules.UnderAny("AdminPanel/APagesRoot/APage2", marked);
            Check(r, "audit: either path of a pair counts; a sibling whose name only begins the same does not",
                pair && !near && same, "pair=" + pair + " sibling=" + near + " the mark itself=" + same);
        }


        // ---- F5: what one Escape closes --------------------------------------------------

        private static string Esc(int bits)
        {
            return OverlayRules.EscapeCloses((bits & 1) != 0, (bits & 2) != 0, (bits & 4) != 0, (bits & 8) != 0,
                                             (bits & 16) != 0, (bits & 32) != 0).ToString();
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
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
