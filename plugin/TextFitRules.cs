using System;

namespace CompetitiveRounds
{
    /// <summary>Fold fix 1 (F7): a one-line text that is too wide for its cell ends
    /// in three dots and keeps its beginning. Unity-free, executed by the client
    /// rules harness as suite "textfit"; the caller hands in the measure.</summary>
    internal static class TextFitRules
    {
        internal const string Dots = "...";

        /// <summary>The text itself when it measures at or under max, or when the
        /// measure is not available (0). Else the longest beginning of it that fits
        /// with the dots, never half a surrogate pair; cut says which.</summary>
        internal static string CutAtEnd(string text, float max, Func<string, float> width, out bool cut)
        {
            cut = false;
            if (string.IsNullOrEmpty(text) || !(max > 0f) || !(width(text) > max)) return text ?? "";
            cut = true;
            int lo = 0, hi = text.Length - 1;
            while (lo < hi)
            {
                int mid = (lo + hi + 1) / 2;
                if (width(Beginning(text, mid) + Dots) <= max) lo = mid; else hi = mid - 1;
            }
            return Beginning(text, lo) + Dots;
        }

        private static string Beginning(string text, int n)
        {
            if (n > 0 && char.IsHighSurrogate(text[n - 1])) n--;
            return text.Substring(0, n).TrimEnd();
        }
    }
}
