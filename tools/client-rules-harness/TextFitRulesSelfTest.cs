using System;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Fold fix 1 (F7): the end cut executed by the client harness as suite
    /// "textfit". The measure here is ten a character, a wide one twenty.</summary>
    internal static class TextFitRulesCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private static float Wide(string s)
        {
            float w = 0f;
            foreach (char c in s) w += c == 'W' ? 20f : 10f;
            return w;
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            bool cut;

            string same = TextFitRules.CutAtEnd("0123456789", 100f, Wide, out cut);
            Check(r, "cut: a text that measures exactly the width is whole", same == "0123456789" && !cut, same + " cut=" + cut);

            string ban = TextFitRules.CutAtEnd("Player   5d left   reason", 200f, Wide, out cut);
            Check(r, "cut: a wider text keeps its beginning and ends in three ASCII dots, at or under the width",
                ban == "Player   5d left..." && cut && Wide(ban) <= 200f, ban + " cut=" + cut + " width=" + Wide(ban));

            string longest = TextFitRules.CutAtEnd("abcdefghijklmnopqrstuvwxyz", 100f, Wide, out cut);
            Check(r, "cut: the beginning is the longest that fits with the dots", longest == "abcdefg..." && cut, longest);

            string wide = TextFitRules.CutAtEnd("WWWWWWWWWW", 100f, Wide, out cut);
            Check(r, "cut: what is measured decides, not the number of characters", wide == "WWW..." && cut, wide + " width=" + Wide(wide));

            string pair = TextFitRules.CutAtEnd("abcdef\uD83D\uDE00ghijkl", 100f, Wide, out cut);
            Check(r, "cut: never half a surrogate pair", pair == "abcdef..." && cut, "length=" + pair.Length + " cut=" + cut);

            string blind = TextFitRules.CutAtEnd("abcdefghijklmnop", 100f, s => 0f, out cut);
            Check(r, "cut: a measure that is not available cuts nothing", blind == "abcdefghijklmnop" && !cut, blind + " cut=" + cut);

            string nothing = TextFitRules.CutAtEnd("abcdef", 20f, Wide, out cut);
            bool nullCut;
            string none = TextFitRules.CutAtEnd(null, 100f, Wide, out nullCut);
            Check(r, "cut: no room leaves the dots alone, no text stays empty", nothing == "..." && cut && none == "" && !nullCut,
                nothing + " cut=" + cut + " none=[" + none + "] cut=" + nullCut);

            return r;
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
