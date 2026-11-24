using System.Collections.Generic;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>Fold fix 1 (F5): the input surfaces' rule executed by the client
    /// harness as suite "inputsurface". Every case prints its measurement.</summary>
    internal static class InputSurfaceRulesCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        private static readonly bool[] None = new bool[0];

        private static bool[] U(params bool[] under) { return under; }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();

            // 1. No block: nothing changes, whatever stands open.
            int free = 0, freeAll = 0;
            foreach (bool suspended in new[] { false, true })
                foreach (bool marked in new[] { false, true })
                    foreach (var under in new[] { None, U(true), U(false), U(true, false), U(false, true) })
                    {
                        freeAll++;
                        if (InputSurfaceRules.Acts(false, suspended, under, marked)) free++;
                    }
            Check(r, "free: without the block every handler acts, whatever stands open, marked or not",
                free == 20 && freeAll == 20, free + " of " + freeAll);

            // 2. The block with no surface open (a wheel, a capture): the mark decides.
            bool m0 = InputSurfaceRules.Acts(true, false, None, true), p0 = InputSurfaceRules.Acts(true, false, None, false);
            Check(r, "blocked: with no surface open a marked handler acts and an unmarked one does not",
                m0 && !p0, "marked=" + m0 + " unmarked=" + p0);

            // 3. One surface.
            bool row = InputSurfaceRules.Acts(true, false, U(true), false), rowMarked = InputSurfaceRules.Acts(true, false, U(true), true);
            bool page = InputSurfaceRules.Acts(true, false, U(false), false), icon = InputSurfaceRules.Acts(true, false, U(false), true);
            Check(r, "blocked: under the open surface a handler acts without any mark, on the page only a marked one",
                row && rowMarked && !page && icon, "row=" + row + " markedrow=" + rowMarked + " page=" + page + " icon=" + icon);

            // 4. Two surfaces: the list over the tournament bets.
            bool top = InputSurfaceRules.Acts(true, false, U(false, true), false);
            bool low = InputSurfaceRules.Acts(true, false, U(true, false), false);
            bool lowMarked = InputSurfaceRules.Acts(true, false, U(true, false), true);
            bool icon2 = InputSurfaceRules.Acts(true, false, U(false, false), true);
            bool page2 = InputSurfaceRules.Acts(true, false, U(false, false), false);
            Check(r, "blocked: with two surfaces open only the top one's handlers act, a marked one under the lower does not",
                top && !low && !lowMarked && icon2 && !page2,
                "top=" + top + " lower=" + low + " markedlower=" + lowMarked + " icon=" + icon2 + " page=" + page2);

            // 5. A modal without a backdrop is over everything.
            int acts = 0, all = 0;
            foreach (bool marked in new[] { false, true })
                foreach (var under in new[] { None, U(true), U(false), U(true, false), U(false, true), U(false, false) })
                {
                    all++;
                    if (InputSurfaceRules.Acts(true, true, under, marked)) acts++;
                }
            Check(r, "suspended: under a modal without a backdrop nobody acts, under the top surface or not, marked or not",
                acts == 0 && all == 12, acts + " of " + all);

            // 6. A nested root: the inner surface is the top one or it is not.
            bool inner = InputSurfaceRules.Acts(true, false, U(true, true), false);
            bool outerOnly = InputSurfaceRules.Acts(true, false, U(true, false), false);
            Check(r, "blocked: a handler under two roots acts when the top one is one of them",
                inner && !outerOnly, "both=" + inner + " lower=" + outerOnly);

            // 7. The order of the open surfaces.
            var open = new List<string>();
            var seen = new StringBuilder();
            InputSurfaceRules.Shown(open, "bets"); seen.Append(InputSurfaceRules.Top(open)).Append(' ');
            InputSurfaceRules.Shown(open, "list"); seen.Append(InputSurfaceRules.Top(open)).Append(' ');
            InputSurfaceRules.Gone(open, "list"); seen.Append(InputSurfaceRules.Top(open)).Append(' ');
            InputSurfaceRules.Gone(open, "bets"); seen.Append(InputSurfaceRules.Top(open) ?? "none");
            Check(r, "order: the one shown last is the top, and when it is gone the one before it is the top again",
                seen.ToString() == "bets list bets none", seen.ToString());

            // 8. Shown again, and gone from the middle.
            seen.Length = 0;
            InputSurfaceRules.Shown(open, "a"); InputSurfaceRules.Shown(open, "b"); InputSurfaceRules.Shown(open, "c");
            InputSurfaceRules.Gone(open, "b"); seen.Append(InputSurfaceRules.Top(open)).Append(open.Count).Append(' ');
            InputSurfaceRules.Shown(open, "a"); seen.Append(InputSurfaceRules.Top(open)).Append(open.Count).Append(' ');
            InputSurfaceRules.Gone(open, "x"); seen.Append(InputSurfaceRules.Top(open)).Append(open.Count).Append(' ');
            InputSurfaceRules.Gone(open, "a"); seen.Append(InputSurfaceRules.Top(open)).Append(open.Count);
            Check(r, "order: one gone from the middle leaves the top, one shown again moves to the top and stands once, an unknown one changes nothing",
                seen.ToString() == "c2 a2 a2 c1", seen.ToString());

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
