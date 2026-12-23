using System;
using System.Collections;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Suite "rankedrepeat": what happens in the wait counts, not what stood before it.</summary>
    internal static class RankedRepeatCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private sealed class Client
        {
            internal int Newest = 1;
            internal string Account = "first";
            internal bool Consent = true;
            internal bool Setting = true;
        }

        /// <summary>One repeat of press `press`, stepped as the engine steps it; `inWait`
        /// happens while it waits. Returns the order of what it did.</summary>
        private static string Run(int press, Action<Client> inWait)
        {
            var now = new Client();
            var did = new StringBuilder();
            object wait = new object();
            IEnumerator repeat = RankedRepeat.After(wait,
                () =>
                {
                    did.Append("asks ");
                    return RankedRepeat.Fits(press, now.Newest, "first", now.Account, now.Consent);
                },
                () => now.Setting,
                enabled => did.Append(enabled ? "sends-on " : "sends-off "));
            if (repeat.MoveNext()) did.Append(ReferenceEquals(repeat.Current, wait) ? "waits " : "waits-for-something-else ");
            inWait(now);
            while (repeat.MoveNext()) did.Append("waits-again ");
            return did.ToString();
        }

        private static void Is(SelfTestResult r, string name, string got, string want)
        {
            bool ok = got == want;
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS | " : "FAIL | ").Append(name).Append(": want '").Append(want)
                    .Append("', got '").Append(got).Append("'\n");
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            Is(r, "nothing happens in the wait: sent once", Run(1, c => { }), "waits asks sends-on ");
            Is(r, "the setting goes off in the wait: that one is sent",
               Run(1, c => c.Setting = false), "waits asks sends-off ");
            Is(r, "a press in the wait: the old repeat sends nothing",
               Run(1, c => { c.Newest = 2; c.Setting = false; }), "waits asks ");
            Is(r, "the newer press repeats for itself",
               Run(2, c => { c.Newest = 2; c.Setting = false; }), "waits asks sends-off ");
            Is(r, "another account in the wait", Run(1, c => c.Account = "second"), "waits asks ");
            Is(r, "consent withdrawn in the wait", Run(1, c => c.Consent = false), "waits asks ");
            return r;
        }
    }
}
