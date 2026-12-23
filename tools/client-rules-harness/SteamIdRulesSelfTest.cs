using System.Text;

namespace CompetitiveRounds
{
    /// <summary>The harness's cases over plugin/SteamIdRules.cs, suite `steamid`.
    /// The ids are made up.</summary>
    internal static class SteamIdRulesCases
    {
        internal sealed class Result
        {
            internal int Run, Fail;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private static void Eq(Result res, string name, SteamIdRules.Source got, SteamIdRules.Source want)
        {
            bool ok = got == want;
            res.Run++;
            if (!ok) res.Fail++;
            res.Report.Append(ok ? "PASS " : "FAIL ").Append(name)
               .Append(ok ? "" : ": got " + got + ", want " + want).Append('\n');
        }

        internal static Result SelfTest()
        {
            var res = new Result();
            const string known = "10000000000000001";
            Eq(res, "a known id, and Steam throws or answers 0: it stays", SteamIdRules.Pick(known, 0), SteamIdRules.Source.Known);
            Eq(res, "a known id, and Steam answers a number that is no Steam id: it stays", SteamIdRules.Pick(known, 7), SteamIdRules.Source.Known);
            Eq(res, "a known id, and Steam answers another Steam id: that one is taken", SteamIdRules.Pick(known, 10000000000000002UL), SteamIdRules.Source.Steam);
            Eq(res, "a known id, and Steam answers the same one (control)", SteamIdRules.Pick(known, 10000000000000001UL), SteamIdRules.Source.Steam);
            Eq(res, "\"unknown\", and no answer: Photon, as before", SteamIdRules.Pick("unknown", 0), SteamIdRules.Source.Photon);
            Eq(res, "nothing yet, and no answer: Photon, as before", SteamIdRules.Pick("", 0), SteamIdRules.Source.Photon);
            Eq(res, "a Photon name of other letters is no known id", SteamIdRules.Pick("0d3b1c2e-aaaa-bbb", 0), SteamIdRules.Source.Photon);
            Eq(res, "nothing yet, and Steam answers: Steam", SteamIdRules.Pick("unknown", 10000000000000002UL), SteamIdRules.Source.Steam);
            return res;
        }
    }
}
