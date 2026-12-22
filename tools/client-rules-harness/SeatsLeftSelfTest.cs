using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Suite "seatsleft": the word a 2v2 leave report carries for the
    /// number of fighters still in the room.</summary>
    internal static class SeatsLeftCases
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
            Check(r, 3, "&seats_left=3");   // the first leave
            Check(r, 2, "&seats_left=2");
            Check(r, 1, "&seats_left=1");   // only the sender is left
            Check(r, 0, "");                // the list could not be read
            Check(r, -1, "");
            Check(r, 4, "");                // nobody has left
            Check(r, 10, "");
            Check(r, SeatsLeft.Sure(3, 3), "&seats_left=3");
            Check(r, SeatsLeft.Sure(3, 2), "");   // two fighters and a seat nobody can name
            Check(r, SeatsLeft.Sure(2, 2), "&seats_left=2");
            Check(r, SeatsLeft.Sure(0, 0), "");
            return r;
        }

        private static void Check(SelfTestResult r, int left, string want)
        {
            string got = SeatsLeft.Word(left);
            bool ok = want == got;
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS | " : "FAIL | ").Append("left=").Append(left).Append(": want '").Append(want)
                    .Append("', got '").Append(got).Append("'\n");
        }
    }
}
