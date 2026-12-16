using System;
using System.Collections.Generic;
using System.Text;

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

        // ── Shop fix 9 (rules 5 and 16): a text in a box of several lines ───

        /// <summary>A box of the page: its size, the text's font size and the height of
        /// one line. Budget and After serve only a text that cannot be measured: the
        /// most visible characters it may have, and what stands behind it in the same
        /// box, whose lines count too.</summary>
        internal struct TextBox
        {
            internal float Width, Height, FontSize, LineHeight;
            internal int Budget;
            internal string After;
        }

        /// <summary>How many characters of a text are seen: no tag counts, a surrogate
        /// pair counts once, a line break (a break tag too) counts as itself.</summary>
        internal static int Visible(string text)
        {
            int count = 0;
            for (int at = 0; at < (text ?? "").Length; )
            {
                bool seen;
                at = Piece(text, at, out seen);
                if (seen) count++;
            }
            return count;
        }

        /// <summary>The first n visible characters with the tags between them; the tags
        /// that are still open there are closed again. Never half a tag and never half
        /// a pair; no blank stands at its end.</summary>
        internal static string Keep(string text, int n)
        {
            int end = 0, count = 0;
            for (int at = 0; at < (text ?? "").Length && count < n; )
            {
                bool seen;
                int next = Piece(text, at, out seen);
                if (seen)
                {
                    count++;
                    if (!char.IsWhiteSpace(text[at]) && !IsBreakTag(text, at)) end = next;
                }
                at = next;
            }
            if (end == 0) return "";
            var open = new List<string>();
            for (int at = 0; at < end; at++)
            {
                int close = text[at] == '<' ? TagEnd(text, at) : -1;
                if (close < 0) continue;
                NoteTag(text, at, close, open);
                at = close;
            }
            var kept = new StringBuilder(text.Substring(0, end));
            for (int i = open.Count - 1; i >= 0; i--) kept.Append("</").Append(open[i]).Append('>');
            return kept.ToString();
        }

        /// <summary>The text itself when it fits its box, else its longest beginning
        /// that fits together with the three dots; cut says which. height measures a
        /// beginning as the label draws it, with all that stands around it. It answers
        /// 0 when nothing can be measured: then a text fits when its visible characters
        /// are within the budget and its lines (LinesAt) are within the box, and
        /// estimated tells the caller to ask again when a label can be measured.</summary>
        internal static string FitBox(string text, TextBox box, Func<string, float> height, out bool cut, out bool estimated)
        {
            cut = estimated = false;
            if (string.IsNullOrEmpty(text)) return "";
            if (Fits(text, box, height, ref estimated)) return text;
            cut = true;
            int lo = 0, hi = Math.Max(0, Visible(text) - 1);
            while (lo < hi)
            {
                int mid = (lo + hi + 1) / 2;
                if (Fits(Keep(text, mid) + Dots, box, height, ref estimated)) lo = mid; else hi = mid - 1;
            }
            return Keep(text, lo) + Dots;
        }

        private static bool Fits(string text, TextBox box, Func<string, float> height, ref bool estimated)
        {
            float high = estimated ? 0f : height(text);   // a label that could not be measured is not asked again in this fit
            if (high > 0f) return high <= box.Height;
            estimated = true;
            float scale = LargestSize(text);
            return Visible(text) <= box.Budget
                   && LinesAt(text + box.After, box.Width, box.FontSize * scale) * box.LineHeight * scale <= box.Height;
        }

        /// <summary>The largest size that a tag of the text sets, as a part of the label's
        /// own (1.6 for 160 %), and at least 1. An estimate counts every character at it:
        /// a name style of 160 % makes its line that much higher.</summary>
        private static float LargestSize(string text)
        {
            float most = 1f;
            for (int at = 0; (at = text.IndexOf("<size=", at, StringComparison.OrdinalIgnoreCase)) >= 0; at += 6)
            {
                int end = text.IndexOf("%>", at, StringComparison.Ordinal), percent;
                if (end > 0 && int.TryParse(text.Substring(at + 6, end - at - 6), out percent)) most = Math.Max(most, percent / 100f);
            }
            return most;
        }

        /// <summary>The size of a price: the largest of 15, 14 and 13 at which the whole
        /// amount fits its column; fits says whether it does at 13 at all. A width that
        /// cannot be measured (0) is estimated at 0.62 of the size a character. The
        /// amount is never cut, because the player must see all of it before Buy.</summary>
        internal static float PriceSize(string amount, float column, Func<float, float> widthAt, out bool fits)
        {
            fits = true;
            for (float size = 15f; size >= 13f; size -= 1f)
            {
                float wide = widthAt(size);
                if (!(wide > 0f)) wide = Visible(amount) * 0.62f * size;
                if (wide <= column) return size;
            }
            fits = false;
            return 13f;
        }

        /// <summary>Every character of a name in a colour run of its own. A character is
        /// whole: the two halves of a surrogate pair stand in one run. A blank takes no
        /// colour and is not counted. colour gets a character's number and how many
        /// there are.</summary>
        internal static string ColorRuns(string name, Func<int, int, string> colour)
        {
            int of = 0, n = 0;
            for (int at = 0; at < name.Length; at += char.IsSurrogatePair(name, at) ? 2 : 1)
                if (!char.IsWhiteSpace(name, at)) of++;
            var runs = new StringBuilder(name.Length * 24);
            for (int at = 0, wide; at < name.Length; at += wide)
            {
                wide = char.IsSurrogatePair(name, at) ? 2 : 1;
                if (char.IsWhiteSpace(name, at)) { runs.Append(name, at, wide); continue; }
                runs.Append("<color=").Append(colour(n++, of)).Append('>').Append(name, at, wide).Append("</color>");
            }
            return runs.ToString();
        }

        /// <summary>Where the piece of the text that starts here ends: a whole tag, a
        /// surrogate pair or one character; seen says whether it counts.</summary>
        private static int Piece(string text, int at, out bool seen)
        {
            int close = text[at] == '<' ? TagEnd(text, at) : -1;
            if (close > 0) { seen = IsBreakTag(text, at); return close + 1; }
            seen = text[at] != '\r';   // the first half of a line break is no character of its own
            return at + (char.IsSurrogatePair(text, at) ? 2 : 1);
        }

        private static bool IsBreakTag(string text, int at)
        {
            return string.Compare(text, at, "<br>", 0, 4, StringComparison.OrdinalIgnoreCase) == 0;
        }

        /// <summary>The label's tags that hold until they are closed. A name that it
        /// does not know is drawn as text, so no closing tag is made up for one.</summary>
        private static readonly string[] Paired =
        {
            "b", "i", "u", "s", "color", "size", "mark", "sub", "sup", "font", "font-weight", "gradient", "style", "link",
            "smallcaps", "allcaps", "uppercase", "lowercase", "voffset", "cspace", "mspace", "nobr", "noparse", "align",
            "indent", "line-height", "line-indent", "margin", "width", "rotate",
        };

        /// <summary>A tag opens or closes: the list holds the open ones in order. A
        /// colour written as its code alone is closed as a colour.</summary>
        private static void NoteTag(string text, int at, int close, List<string> open)
        {
            bool closes = text[at + 1] == '/';
            int from = closes ? at + 2 : at + 1, to = from;
            while (to < close && (char.IsLetterOrDigit(text[to]) || text[to] == '-')) to++;
            string name = text[from] == '#' ? "color" : text.Substring(from, to - from).ToLowerInvariant();
            if (closes)
            {
                int last = open.LastIndexOf(name);
                if (last >= 0) open.RemoveAt(last);
            }
            else if (Array.IndexOf(Paired, name) >= 0) open.Add(name);
        }
    }
}
