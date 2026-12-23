using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Suite "rankedroom": the opponent's ranked setting is not asked in a
    /// room the server issued; a room by code or of the base game keeps that rule.</summary>
    internal static class RankedRoomRulesCases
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
            // room name, 2v2 property, FFA engine, ranked by its kind
            var rooms = new[]
            {
                new object[] { "ranked_abc", false, false, true },
                new object[] { "sct-abc", false, false, true },
                new object[] { "team_abc", false, false, true },
                new object[] { "ovt_abc", false, false, true },
                new object[] { "ffa_abc", false, true, true },
                new object[] { "ABCDE", true, false, true },
                new object[] { "ABCDE", false, false, false },        // a room made by code
                new object[] { "xranked_abc", false, false, false },
                new object[] { "RANKED_abc", false, false, false },
                new object[] { "", false, false, false },
                new object[] { null, false, false, false },
            };
            foreach (var row in rooms)
            {
                bool want = (bool)row[3], got = RankedRoomRules.ByKind((string)row[0], (bool)row[1], (bool)row[2]);
                bool ok = want == got;
                if (ok) r.Passed++; else r.Failed++;
                r.Report.Append(ok ? "PASS | " : "FAIL | ").Append("room=").Append(row[0] ?? "null").Append(" property=").Append(row[1])
                        .Append(" ffa=").Append(row[2]).Append(": want ").Append(want).Append(", got ").Append(got).Append('\n');
            }
            return r;
        }
    }
}
