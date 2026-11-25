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
            return r;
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
