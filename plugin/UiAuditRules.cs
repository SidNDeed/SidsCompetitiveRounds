using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>UI pass 1 (U5): what the audit lever judges, over plain numbers and
    /// texts (UiAudit reads them from the open surfaces). Unity-free, executed by the
    /// client rules harness (suite "uipass").</summary>
    internal static class UiAuditRules
    {
        internal const float Crossing = 2f;          // px, each way
        internal const double Faint = 3.0;           // contrast
        internal const int Shown = 60;               // characters of a text in a line

        /// <summary>A rectangle on the screen, bottom left origin.</summary>
        internal struct Box
        {
            internal float X0, Y0, X1, Y1;
            internal Box(float x0, float y0, float x1, float y1) { X0 = x0; Y0 = y0; X1 = x1; Y1 = y1; }
            internal bool Empty => !(X1 > X0) || !(Y1 > Y0);
            internal Box Within(Box w)
            {
                return new Box(Math.Max(X0, w.X0), Math.Max(Y0, w.Y0), Math.Min(X1, w.X1), Math.Min(Y1, w.Y1));
            }
            internal string Text => N(X0) + "," + N(Y0) + " " + N(X1 - X0) + "x" + N(Y1 - Y0);
        }

        /// <summary>"audit:&lt;word&gt;" and "audit-all[:langs][:&lt;nonce&gt;]" of the
        /// TestPress lever.</summary>
        internal static bool Lever(string want, out string word, out bool all, out bool langs)
        {
            word = ""; all = false; langs = false;
            string w = (want ?? "").Trim();
            if (w == "audit-all" || w.StartsWith("audit-all:", StringComparison.Ordinal))
            {
                all = true;
                word = w.Length > 10 ? w.Substring(10) : "all";
                langs = word == "langs" || word.StartsWith("langs:", StringComparison.Ordinal);
                return true;
            }
            if (!w.StartsWith("audit:", StringComparison.Ordinal) || w.Length == 6) return false;
            word = w.Substring(6);
            return true;
        }

        /// <summary>A text its box cuts: its overflow mode hides what does not fit,
        /// and it wants more than the box has (by measure, one pixel over), or the
        /// text engine itself says that it left something out. A want of 0 is not
        /// known. A text that wraps is judged by its height.</summary>
        internal static bool Cut(bool hides, bool wraps, float wantW, float wantH, float boxW, float boxH, bool saysSo)
        {
            if (!hides) return false;
            if (saysSo) return true;
            return wraps ? wantH > boxH + 1f : wantW > boxW + 1f;
        }

        /// <summary>Two drawn texts cross by more than 2 px each way; a negative way
        /// is the distance.</summary>
        internal static bool Cross(Box a, Box b, out float byX, out float byY)
        {
            byX = Math.Min(a.X1, b.X1) - Math.Max(a.X0, b.X0);
            byY = Math.Min(a.Y1, b.Y1) - Math.Max(a.Y0, b.Y0);
            return byX > Crossing && byY > Crossing;
        }

        /// <summary>UI pass 1 (1B, the look's OVERLAP class 1): a popup over the page. What of a text's seen rectangle
        /// an opaque box drawn over it leaves. A text the box holds whole is not seen (empty); one the box covers across
        /// a whole side keeps the rest, a rectangle; a box at a corner or across the middle leaves the text as it was
        /// (what stays is no rectangle, and the text is kept whole).</summary>
        internal static Box Uncovered(Box seen, Box lid)
        {
            if (seen.Empty || lid.Empty) return seen;
            bool wide = lid.X0 <= seen.X0 && lid.X1 >= seen.X1, tall = lid.Y0 <= seen.Y0 && lid.Y1 >= seen.Y1;
            if (wide && tall) return new Box(seen.X0, seen.Y0, seen.X0, seen.Y0);
            if (tall && lid.X0 <= seen.X0 && lid.X1 > seen.X0) return new Box(lid.X1, seen.Y0, seen.X1, seen.Y1);
            if (tall && lid.X1 >= seen.X1 && lid.X0 < seen.X1) return new Box(seen.X0, seen.Y0, lid.X0, seen.Y1);
            if (wide && lid.Y0 <= seen.Y0 && lid.Y1 > seen.Y0) return new Box(seen.X0, lid.Y1, seen.X1, seen.Y1);
            if (wide && lid.Y1 >= seen.Y1 && lid.Y0 < seen.Y1) return new Box(seen.X0, seen.Y0, seen.X1, lid.Y0);
            return seen;
        }

        /// <summary>How far a rectangle leaves its window (the screen, or the window of
        /// the list it is in), by the ways that list does not scroll. 0: it stays in
        /// it. One pixel is free.</summary>
        internal static float Leaves(Box r, Box window, bool scrollsX, bool scrollsY)
        {
            float x = scrollsX ? 0f : Math.Max(window.X0 - r.X0, r.X1 - window.X1);
            float y = scrollsY ? 0f : Math.Max(window.Y0 - r.Y0, r.Y1 - window.Y1);
            float by = Math.Max(x, y);
            return by > 1f ? by : 0f;
        }

        /// <summary>The key two places of the same text share; null for a text of less
        /// than two words, which repeats without saying the same thing twice.</summary>
        internal static string SameText(string plain)
        {
            var sb = new StringBuilder();
            int words = 0;
            bool inWord = false, letters = false;
            foreach (char ch in plain ?? "")
            {
                if (char.IsWhiteSpace(ch)) { inWord = false; continue; }
                if (!inWord) { if (sb.Length > 0) sb.Append(' '); words++; inWord = true; }
                letters |= char.IsLetter(ch);
                sb.Append(ch);
            }
            return words >= 2 && letters ? sb.ToString() : null;
        }

        /// <summary>The colours a rich text is drawn in: one entry per colour that
        /// colours something to see, null for the text's own. UI pass 1 (1B): with
        /// <paramref name="wordsOnly"/>, only the colours that colour a letter or a
        /// digit; a colour of marks alone (brackets, dots, dashes) is not among them.</summary>
        internal static List<string> Colours(string rich, bool wordsOnly = false)
        {
            var found = new List<string>();
            var stack = new List<string>();
            string s = rich ?? "";
            for (int i = 0; i < s.Length; i++)
            {
                if (s[i] == '<')
                {
                    int end = s.IndexOf('>', i);
                    if (end > i)
                    {
                        string tag = s.Substring(i + 1, end - i - 1);
                        if (tag.StartsWith("color=", StringComparison.OrdinalIgnoreCase)) stack.Add(tag.Substring(6).Trim('"'));
                        else if (tag.StartsWith("#", StringComparison.Ordinal)) stack.Add(tag);
                        else if (tag.Equals("/color", StringComparison.OrdinalIgnoreCase) && stack.Count > 0) stack.RemoveAt(stack.Count - 1);
                        i = end;
                        continue;
                    }
                }
                if (char.IsWhiteSpace(s[i])) continue;
                if (wordsOnly && !char.IsLetterOrDigit(s[i])) continue;
                string now = stack.Count > 0 ? stack[stack.Count - 1] : null;
                if (!found.Contains(now)) found.Add(now);
            }
            return found;
        }

        /// <summary>A colour with an alpha over an opaque one.</summary>
        internal static void Over(float r, float g, float b, float a, ref float br, ref float bg, ref float bb)
        {
            a = Math.Max(0f, Math.Min(1f, a));
            br += (r - br) * a;
            bg += (g - bg) * a;
            bb += (b - bb) * a;
        }

        internal static double Contrast(float r, float g, float b, float br, float bg, float bb)
        {
            return ReadableColorRules.Ratio(ReadableColorRules.Luminance(r, g, b), ReadableColorRules.Luminance(br, bg, bb));
        }

        internal static string Line(string word, string surface, string kind, string path, string plain, string numbers)
        {
            string t = (plain ?? "").Replace('\r', ' ').Replace('\n', ' ');
            if (t.Length > Shown) t = t.Substring(0, char.IsHighSurrogate(t[Shown - 1]) ? Shown - 1 : Shown);
            return "[AUDIT] " + word + " | " + surface + " | " + kind + " | " + path + " | \"" + t + "\" | " + numbers;
        }

        /// <summary>F3 (CLIENT-FOLD-4-FIX1): the text a line may write. The log leaves the
        /// machine with a bug report, so a text of a surface that holds admin data is
        /// written as its length alone; the control's name and its measures stay.</summary>
        internal static string Said(string plain, bool adminData)
        {
            return adminData ? "<" + (plain ?? "").Length + " chars>" : plain;
        }

        /// <summary>The line of a text, with Said's rule for admin data.</summary>
        internal static string Line(string word, string surface, string kind, string path, string plain, string numbers, bool adminData)
        {
            return Line(word, surface, kind, path, Said(plain, adminData), numbers);
        }

        /// <summary>True when a path (or either path of a pair written "a with b" or
        /// "a and b") stands at or under one of the marked paths.</summary>
        internal static bool UnderAny(string path, System.Collections.Generic.IList<string> marked)
        {
            if (string.IsNullOrEmpty(path) || marked == null || marked.Count == 0) return false;
            foreach (string part in path.Split(new[] { " with ", " and " }, StringSplitOptions.None))
                foreach (string m in marked)
                    if (part == m || part.StartsWith(m + "/", StringComparison.Ordinal)) return true;
            return false;
        }

        internal static string N(float v) { return v.ToString("0.#", CultureInfo.InvariantCulture); }
        internal static string N(double v) { return v.ToString("0.00", CultureInfo.InvariantCulture); }
    }
}
