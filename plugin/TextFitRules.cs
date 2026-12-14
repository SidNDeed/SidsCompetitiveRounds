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
            return CutAtEnd(text, max, width, int.MaxValue, out cut);
        }

        /// <summary>Shop fix 8 (MEDIUM 2): as above, but a measure that is not
        /// available (0) falls back to the character budget: a text longer than
        /// budget keeps its first budget - 3 characters (never half a surrogate
        /// pair) and ends in the dots.</summary>
        internal static string CutAtEnd(string text, float max, Func<string, float> width, int budget, out bool cut)
        {
            cut = false;
            if (string.IsNullOrEmpty(text) || !(max > 0f)) return text ?? "";
            float whole = width(text);
            if (!(whole > 0f))
            {
                if (budget <= 0 || text.Length <= budget) return text;
                cut = true;
                return Beginning(text, Math.Max(0, budget - Dots.Length)) + Dots;
            }
            if (!(whole > max)) return text;
            cut = true;
            int lo = 0, hi = text.Length - 1;
            while (lo < hi)
            {
                int mid = (lo + hi + 1) / 2;
                if (width(Beginning(text, mid) + Dots) <= max) lo = mid; else hi = mid - 1;
            }
            return Beginning(text, lo) + Dots;
        }

        /// <summary>Shop fix 9 (rule 17): how many lines a text takes at a width when
        /// nothing can be measured: its visible characters (no tag counts) at 0.62 of
        /// the font size each, and its own line breaks. A word that does not fit its
        /// line starts the next one, as it does on the screen. No text takes no line;
        /// a width that is not known breaks nothing.</summary>
        internal static int LinesAt(string text, float width, float fontSize)
        {
            if (string.IsNullOrEmpty(text)) return 0;
            int room = width > 0f && fontSize > 0f ? Math.Max(1, (int)(width / (fontSize * 0.62f))) : int.MaxValue;
            int lines = 1, line = 0, word = 0;
            for (int i = 0; i < text.Length; i++)
            {
                char c = text[i];
                int end = c == '<' ? TagEnd(text, i) : -1;
                bool breaks = c == '\n' || (end > 0 && string.Compare(text, i, "<br>", 0, 4, StringComparison.OrdinalIgnoreCase) == 0);
                if (breaks)
                {
                    EndWord(room, ref lines, ref line, ref word);
                    lines++;
                    line = 0;
                }
                else if (end < 0 && c == ' ')
                {
                    EndWord(room, ref lines, ref line, ref word);
                    line++;
                }
                else if (end < 0 && c != '\r' && !char.IsLowSurrogate(c)) word++;
                if (end > 0) i = end;
            }
            EndWord(room, ref lines, ref line, ref word);
            return lines;
        }

        /// <summary>Puts a word on the line, or on the next one when it does not fit;
        /// a word longer than a line is broken.</summary>
        private static void EndWord(int room, ref int lines, ref int line, ref int word)
        {
            if (word == 0) return;
            if (line > 0 && word > room - line) { lines++; line = 0; }
            line += word;
            word = 0;
            while (line > room) { lines++; line -= room; }
        }

        /// <summary>Where the tag that starts at this bracket ends, or -1 when the
        /// bracket is a character of the text.</summary>
        private static int TagEnd(string text, int at)
        {
            if (at + 1 >= text.Length) return -1;
            char first = text[at + 1];
            if (first != '/' && first != '#' && !char.IsLetter(first)) return -1;
            int end = text.IndexOf('>', at);
            int next = text.IndexOf('<', at + 1);
            return end > 0 && (next < 0 || next > end) ? end : -1;
        }

        private static string Beginning(string text, int n)
        {
            if (n > 0 && char.IsHighSurrogate(text[n - 1])) n--;
            return text.Substring(0, n).TrimEnd();
        }
    }
}
