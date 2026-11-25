using System;
using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>UI pass 1 (U6): the numbers of My Stats' lines. A ratio has one form
    /// on every record line, the share of wins in percent; a number has its
    /// thousands separators. Unity-free, executed by the client rules harness
    /// (suite "uipass").</summary>
    internal static class RecordLineRules
    {
        /// <summary>"67%": the share of wins, rounded half away from zero; "" where
        /// nothing was played.</summary>
        internal static string Share(int wins, int losses)
        {
            long games = (long)wins + losses;
            if (wins < 0 || losses < 0 || games <= 0) return "";
            return Math.Floor(100.0 * wins / games + 0.5).ToString("0", CultureInfo.InvariantCulture) + "%";
        }

        internal static string Num(double n)
        {
            return Math.Round(n, MidpointRounding.AwayFromZero).ToString("N0", CultureInfo.InvariantCulture);
        }
    }
}
