using System;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Suite "oneanswer": one answer, one call, also when the asker's code throws.</summary>
    internal static class OneAnswerCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        /// <summary>The shape of ApiClient.CheckOpponentRanked: the answer is read and
        /// handed on inside one try, and what the try catches says "no". Returns the
        /// calls the asker saw and what was logged.</summary>
        private static string Check(string answer, bool askerThrows)
        {
            var seen = new StringBuilder();
            Action<bool> callback = OneAnswer.Of(ranked =>
            {
                seen.Append(ranked ? "yes " : "no ");
                if (askerThrows) throw new InvalidOperationException("the asker's own");
            }, ex => seen.Append("[threw ").Append(ex.GetType().Name).Append("]"));
            try
            {
                if (answer == "banned") { callback(false); return seen.ToString(); }
                if (answer == "torn") throw new FormatException();
                callback(answer == "ranked");
            }
            catch
            {
                callback(false);
            }
            return seen.ToString();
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
            Is(r, "a ranked opponent", Check("ranked", false), "yes ");
            Is(r, "a casual opponent", Check("casual", false), "no ");
            Is(r, "a ranked opponent, and the asker throws: one call, and it said yes",
               Check("ranked", true), "yes [threw InvalidOperationException]");
            Is(r, "a banned opponent, and the asker throws: one call",
               Check("banned", true), "no [threw InvalidOperationException]");
            Is(r, "an answer that cannot be read", Check("torn", false), "no ");
            Is(r, "the same, and the asker throws", Check("torn", true), "no [threw InvalidOperationException]");
            string all = "";
            Action<bool> once = OneAnswer.Of(ranked => all += ranked ? "yes " : "no ", ex => all += "threw ");
            once(true);
            once(false);
            Is(r, "a second answer to the same question goes nowhere", all, "yes ");
            return r;
        }
    }
}
