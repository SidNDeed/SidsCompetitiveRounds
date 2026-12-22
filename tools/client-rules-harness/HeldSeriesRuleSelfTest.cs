using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Suite "heldseries": the kind of the room x whether a 2v2 series
    /// id is held x whether the room carries the 2v2 property.</summary>
    internal static class HeldSeriesRuleCases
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
            const string id = "7d1f0c52-0000-4000-8000-000000000001";
            // room name, 2v2 property, does a held id speak here
            var rooms = new[]
            {
                new object[] { "ranked_13acb279b859", false, false },   // the lost game: a ranked 1v1 after a 2v2
                new object[] { "sct-0a1b2c", false, false },
                new object[] { "ABCDE", false, false },                 // a room made by code
                new object[] { "9f2c55d1-1111-4000-8000-00000000000a", false, false },   // the base game's own
                new object[] { "Team_1", false, false },                // a code that only looks like the prefix
                new object[] { "xteam_1", false, false },
                new object[] { "ovt_abc", false, false },
                new object[] { "ovt_abc", true, false },
                new object[] { "ffa_abc", false, false },
                new object[] { "ffa_abc", true, false },
                new object[] { "team_abc", false, true },               // the property is not readable any more
                new object[] { "team_abc", true, true },
                new object[] { "ABCDE", true, true },
                new object[] { "", false, true },                       // unknown: the caution of before
                new object[] { null, false, true },
                new object[] { "", true, true },
            };
            foreach (var row in rooms)
            {
                string name = (string)row[0];
                bool property = (bool)row[1], want = (bool)row[2];
                string where = "room=" + (name == null ? "null" : "'" + name + "'") + " property=" + property;
                Check(r, where + " with an id", want, HeldSeriesRule.TeamSeriesSpeaks(name, property, id));
                Check(r, where + " without an id", false, HeldSeriesRule.TeamSeriesSpeaks(name, property, null));
                Check(r, where + " with an empty id", false, HeldSeriesRule.TeamSeriesSpeaks(name, property, ""));
            }
            // room name, is it another mode's (its game is never a 1v1 result)
            var names = new[]
            {
                new object[] { "team_abc", true },
                new object[] { "ovt_abc", true },
                new object[] { "ffa_abc", true },
                new object[] { "ranked_13acb279b859", false },
                new object[] { "sct-0a1b2c", false },
                new object[] { "ABCDE", false },
                new object[] { "Team_1", false },
                new object[] { "xovt_1", false },
                new object[] { "", false },
                new object[] { null, false },
            };
            foreach (var row in names)
            {
                string name = (string)row[0];
                Check(r, "another mode's room=" + (name == null ? "null" : "'" + name + "'"), (bool)row[1], HeldSeriesRule.NamesAnotherMode(name));
            }
            return r;
        }

        private static void Check(SelfTestResult r, string what, bool want, bool got)
        {
            bool ok = want == got;
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS | " : "FAIL | ").Append(what).Append(": want ").Append(want).Append(", got ").Append(got).Append('\n');
        }
    }
}
