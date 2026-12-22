using System;
using System.Collections.Generic;
using System.Text;
using System.Text.RegularExpressions;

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

            FitCases(r);
            return r;
        }

        // ── Shop fix 9 (rules 5 and 16): a text in a box of several lines ───

        private delegate string BoxFit(string text, TextFitRules.TextBox box, Func<string, float> height, out bool cut, out bool estimated);
        private delegate string Keeps(string text, int n);

        /// <summary>A shop card's name block and its description's box.</summary>
        private static TextFitRules.TextBox NameBox()
        {
            return new TextFitRules.TextBox { Width = 282f, Height = 45f, FontSize = 15f, LineHeight = 22f, Budget = 52 };
        }
        private static TextFitRules.TextBox DescBox()
        {
            return new TextFitRules.TextBox { Width = 284f, Height = 90f, FontSize = 13f, LineHeight = 16.25f, Budget = 140 };
        }

        private static readonly Func<string, float> Blind = t => 0f;

        /// <summary>A label that breaks each line after perLine characters.</summary>
        private static Func<string, float> Label(int perLine, float lineHeight)
        {
            return t =>
            {
                int lines = 0;
                foreach (string part in Shown(t).Split('\n')) lines += Math.Max(1, (Seen(part) + perLine - 1) / perLine);
                return lines * lineHeight;
            };
        }

        /// <summary>The text as a label shows it, read without the rule.</summary>
        private static string Shown(string text) { return Regex.Replace(text.Replace("<br>", "\n"), "<[^>]+>", ""); }

        private static int Seen(string shown)
        {
            int n = 0;
            foreach (char c in shown) if (!char.IsLowSurrogate(c)) n++;
            return n;
        }

        private static string Letters(int n) { return new string('a', n); }

        /// <summary>A name style that puts each of 40 letters in its own colour stands
        /// whole, measured or not.</summary>
        private static bool ClaimGradient(BoxFit fit, out string why)
        {
            var sb = new StringBuilder();
            for (int i = 0; i < 40; i++) sb.Append("<color=#FF").Append((10 + i).ToString()).Append("40>").Append((char)('a' + i % 26)).Append("</color>");
            string text = sb.ToString();
            bool blindCut, cut, estimated, measured;
            string blind = fit(text, NameBox(), Blind, out blindCut, out estimated);
            string seen = fit(text, NameBox(), Label(26, 22f), out cut, out measured);
            why = "blind " + Seen(Shown(blind)) + " of 40, cut=" + blindCut + "; measured " + Seen(Shown(seen)) + " of 40, cut=" + cut;
            return blind == text && !blindCut && estimated && seen == text && !cut && !measured;
        }

        /// <summary>Ten short lines are within the budget and not within the box; nor is
        /// a name whose rarity would start a third line.</summary>
        private static bool ClaimShortLines(BoxFit fit, out string why)
        {
            string ten = "line 0";
            for (int i = 1; i < 10; i++) ten += "\nline " + i;
            bool cut, nameCut, estimated;
            string got = fit(ten, DescBox(), Blind, out cut, out estimated);
            var box = NameBox();
            box.After = "  (rare)";
            box.Budget = 52 - box.After.Length;
            string name = fit(Letters(16) + " " + Letters(26), box, Blind, out nameCut, out estimated);
            int lines = got.Split('\n').Length, nameLines = TextFitRules.LinesAt(name + box.After, box.Width, box.FontSize);
            why = lines + " lines, cut=" + cut + "; the name " + name + " with its rarity " + nameLines + " lines, cut=" + nameCut;
            return cut && got.EndsWith(TextFitRules.Dots) && lines == 5
                   && nameCut && name.EndsWith(TextFitRules.Dots) && nameLines == 2;
        }

        /// <summary>However many characters are kept: they are the text's first ones,
        /// no tag is broken, and each tag that opens is closed.</summary>
        private static bool ClaimWholeMarkup(Keeps keep, out string why)
        {
            bool ok = true;
            why = "";
            foreach (string text in new[] { "<color=#FF0000>abcdef</color> <b><i>ghi</i>jkl</b> <#00FF00>mno", "one<br>two", "1 < 2 <b>and 3</b>" })
            {
                int all = text.StartsWith("1") ? 11 : Seen(Shown(text));
                for (int n = 0; n <= all; n++)
                {
                    string kept = keep(text, n);
                    string plain = text.StartsWith("1") ? "1 < 2 and 3" : Shown(text);
                    string want = plain.Substring(0, n).TrimEnd();
                    string got = Balanced(kept);
                    if (got == want) continue;
                    if (ok) why = n + " of [" + text + "] gives [" + kept + "]";
                    ok = false;
                }
            }
            if (ok) why = "every length of three texts";
            return ok;
        }

        /// <summary>The text without its tags, or null when a tag is broken, or is not
        /// closed in its turn.</summary>
        private static string Balanced(string kept)
        {
            var open = new Stack<string>();
            var tag = new Regex("<(/?)(b|i|br|color|#)(=?[^<>]*)>");
            foreach (Match m in tag.Matches(kept))
            {
                string name = m.Groups[2].Value == "#" ? "color" : m.Groups[2].Value;
                if (m.Value == "<br>") continue;
                if (m.Groups[1].Value == "") open.Push(name);
                else if (open.Count == 0 || open.Pop() != name) return null;
            }
            string rest = tag.Replace(kept.Replace("<br>", "\n"), "");
            return open.Count > 0 || Regex.IsMatch(rest, "<[a-z/#]") ? null : rest;
        }

        /// <summary>A pair is one character, kept whole or not at all.</summary>
        private static bool ClaimPairs(Keeps keep, out string why)
        {
            const string text = "abc😀def😀ghi";
            bool ok = TextFitRules.Visible(text) == 11 && keep(text, 4) == "abc😀";
            why = "visible " + TextFitRules.Visible(text) + ", four kept " + keep(text, 4).Length + " units";
            for (int n = 0; n <= 11; n++)
            {
                string kept = keep(text, n);
                for (int i = 0; i < kept.Length; i++)
                {
                    if (char.IsSurrogatePair(kept, i)) { i++; continue; }
                    if (!char.IsSurrogate(kept[i])) continue;
                    ok = false;
                    why += ", half a pair at " + n;
                }
            }
            return ok;
        }

        /// <summary>What is cut fills the box with its dots and does not pass it.</summary>
        private static bool ClaimWithin(BoxFit fit, out string why)
        {
            bool ok = true;
            why = "";
            foreach (int n in new[] { 53, 54, 55, 90 })
                foreach (var height in new[] { Label(26, 22f), Blind })
                {
                    bool cut, estimated;
                    string got = fit(Letters(n), NameBox(), height, out cut, out estimated);
                    ok &= cut && got.EndsWith(TextFitRules.Dots) && got.Length == 52 && height(got) <= 45f && estimated == (height == Blind);
                    why += n + (estimated ? " blind " : " measured ") + got.Length + "; ";
                }
            return ok;
        }

        /// <summary>A label that shows 60 characters shows 57 of a long name and one cut
        /// mark: the budget is not the measure's business.</summary>
        private static bool ClaimOneFit(BoxFit fit, out string why)
        {
            bool cut, estimated;
            string got = fit(Letters(80), NameBox(), Label(30, 22f), out cut, out estimated);
            why = got.Length + " characters, cut=" + cut;
            return cut && got == Letters(57) + TextFitRules.Dots;
        }

        /// <summary>The boundaries of the two boxes, measured and not, and a line that is
        /// larger than the label's own.</summary>
        private static bool ClaimBoundaries(out string why)
        {
            bool ok = true, cut, estimated;
            why = "";
            foreach (int most in new[] { 52, 140 })
            {
                var box = most == 52 ? NameBox() : DescBox();
                foreach (var height in new[] { most == 52 ? Label(26, 22f) : Label(28, 16.25f), Blind })
                {
                    string whole = TextFitRules.FitBox(Letters(most), box, height, out cut, out estimated);
                    ok &= whole == Letters(most) && !cut;
                    string over = TextFitRules.FitBox(Letters(most + 1), box, height, out cut, out estimated);
                    ok &= over == Letters(most - 3) + TextFitRules.Dots && cut;
                    why += most + " gives " + whole.Length + ", " + (most + 1) + " gives " + over.Length + "; ";
                }
            }
            string large = TextFitRules.FitBox(Letters(140), DescBox(), Label(28, 22.75f), out cut, out estimated);
            ok &= cut && large.Length == 84;
            var tall = DescBox();
            tall.LineHeight = 26f;
            string blind = TextFitRules.FitBox(Letters(140), tall, Blind, out cut, out estimated);
            ok &= cut && blind.Length == 105;
            why += "a larger line gives " + large.Length + " measured, " + blind.Length + " blind";
            return ok;
        }

        /// <summary>A name style of 160 % has lines that much higher, and wraps that much
        /// earlier: without a measure, five of its lines are cut to the three that the
        /// description's box holds, and a line of 30 letters counts as two.</summary>
        private static bool ClaimLargeStyle(BoxFit fit, out string why)
        {
            const string large = "<size=160%>", end = "</size>";
            bool cut, longCut, plainCut, estimated;
            string five = Shown(fit(large + "line 1\nline 2\nline 3\nline 4\nline 5" + end, DescBox(), Blind, out cut, out estimated));
            string two = Shown(fit(large + Letters(30) + "\n" + Letters(30) + end, DescBox(), Blind, out longCut, out estimated));
            string plain = fit(Letters(30) + "\n" + Letters(30), DescBox(), Blind, out plainCut, out estimated);
            why = five.Split('\n').Length + " of five lines, cut=" + cut + "; two lines of 30 letters, cut=" + longCut + ", in the label's own size cut=" + plainCut;
            return cut && five.Split('\n').Length == 3 && five.EndsWith(TextFitRules.Dots) && longCut && two.EndsWith(TextFitRules.Dots)
                   && !plainCut && plain.Length == 61;
        }

        private static string MutantFitOneSize(string text, TextFitRules.TextBox box, Func<string, float> height, out bool cut, out bool estimated)
        {
            return TextFitRules.FitBox(Regex.Replace(text, "</?size[^>]*>", ""), box, height, out cut, out estimated);
        }

        private delegate string Runs(string name, Func<int, int, string> colour);

        /// <summary>A name style colours each character of a name by its number. A pair at
        /// the start, in the middle or at the end is one character, whole in its run; a
        /// blank takes no colour.</summary>
        private static bool ClaimWholeRuns(Runs runs, out string why)
        {
            bool ok = true;
            why = "";
            foreach (var name in new[] { new[] { "😀", "a", " ", "b", "c" }, new[] { "a", "b", " ", "😀", "c" }, new[] { "a", "b", " ", "c", "😀" } })
            {
                int n = 0;
                string want = "";
                foreach (string one in name) want += one == " " ? one : "<color=" + n++ + "/4>" + one + "</color>";
                string got = runs(string.Concat(name), (at, of) => at + "/" + of);
                ok &= got == want;
                why += Regex.Matches(got, "<color=").Count + " runs for 4 characters; ";
            }
            return ok;
        }

        private static string MutantRunsOfUnits(string name, Func<int, int, string> colour)
        {
            int of = 0, n = 0;
            foreach (char c in name) if (c != ' ') of++;
            var runs = new StringBuilder();
            foreach (char c in name) runs.Append(c == ' ' ? " " : "<color=" + colour(n++, of) + ">" + c + "</color>");
            return runs.ToString();
        }

        private static string MutantFitCountsTags(string text, TextFitRules.TextBox box, Func<string, float> height, out bool cut, out bool estimated)
        {
            return TextFitRules.FitBox(text.Replace('<', '['), box, height, out cut, out estimated);
        }

        private static string MutantFitNoLines(string text, TextFitRules.TextBox box, Func<string, float> height, out bool cut, out bool estimated)
        {
            box.Height = float.MaxValue;
            return TextFitRules.FitBox(text, box, height, out cut, out estimated);
        }

        private static string MutantKeepRaw(string text, int n) { return text.Substring(0, Math.Min(n, text.Length)); }

        /// <summary>The closing tags that Keep adds at the end are taken off again.</summary>
        private static string MutantKeepOpen(string text, int n)
        {
            return Regex.Replace(TextFitRules.Keep(text, n), "(</[a-z]+>)+$", "");
        }

        private static string MutantFitDotsOver(string text, TextFitRules.TextBox box, Func<string, float> height, out bool cut, out bool estimated)
        {
            string fit = TextFitRules.FitBox(text, box, height, out cut, out estimated);
            if (!cut) return fit;
            int n = TextFitRules.Visible(text);
            while (n > 0 && (estimated ? n > box.Budget : height(TextFitRules.Keep(text, n)) > box.Height)) n--;
            return TextFitRules.Keep(text, n) + TextFitRules.Dots;
        }

        private static string MutantFitTwice(string text, TextFitRules.TextBox box, Func<string, float> height, out bool cut, out bool estimated)
        {
            string first = TextFitRules.Visible(text) > box.Budget ? TextFitRules.Keep(text, box.Budget - 2) + ".." : text;
            return TextFitRules.FitBox(first, box, height, out cut, out estimated);
        }

        private static void FitCases(SelfTestResult r)
        {
            string a, b, c;
            Mutant(r, "mutant fit-counts-tags: markup counted as characters reds the gradient claim",
                   ClaimGradient(TextFitRules.FitBox, out a), a, ClaimGradient(MutantFitCountsTags, out b), b);
            Mutant(r, "mutant fit-no-lines: a blind fit that counts no lines reds the short-lines claim",
                   ClaimShortLines(TextFitRules.FitBox, out a), a, ClaimShortLines(MutantFitNoLines, out b), b);
            bool raw = ClaimWholeMarkup(MutantKeepRaw, out b), left = ClaimWholeMarkup(MutantKeepOpen, out c);
            Mutant(r, "mutant fit-half-tag: a cut through a tag, or a tag left open, reds the whole-markup claim",
                   ClaimWholeMarkup(TextFitRules.Keep, out a), a, raw || left, b + "; left open: " + c);
            Mutant(r, "mutant fit-half-pair: a cut through a surrogate pair reds the pair claim",
                   ClaimPairs(TextFitRules.Keep, out a), a, ClaimPairs(MutantKeepRaw, out b), b);
            Mutant(r, "mutant fit-dots-over: dots added after the fit red the within-the-box claim",
                   ClaimWithin(TextFitRules.FitBox, out a), a, ClaimWithin(MutantFitDotsOver, out b), b);
            Mutant(r, "mutant fit-twice: a name cut to its budget before it is measured reds the one-fit claim",
                   ClaimOneFit(TextFitRules.FitBox, out a), a, ClaimOneFit(MutantFitTwice, out b), b);
            Mutant(r, "mutant fit-one-size: an estimate at the label's own size reds the large-style claim",
                   ClaimLargeStyle(TextFitRules.FitBox, out a), a, ClaimLargeStyle(MutantFitOneSize, out b), b);
            Mutant(r, "mutant runs-of-units: a colour run for each half of a pair reds the whole-runs claim",
                   ClaimWholeRuns(TextFitRules.ColorRuns, out a), a, ClaimWholeRuns(MutantRunsOfUnits, out b), b);
            int asked = 0;
            bool gone, guess;
            string once = TextFitRules.FitBox(Letters(90), NameBox(), t => { asked++; return 0f; }, out gone, out guess);
            Check(r, "fit: a label that cannot be measured is asked once for a text", asked == 1 && gone && guess && once.Length == 52,
                "asked " + asked + " times for " + once.Length + " characters, cut=" + gone);
            bool bounds = ClaimBoundaries(out a);
            Check(r, "fit: 52 and 140 visible characters are whole, 53 and 141 are cut, measured or not, and a larger line cuts earlier", bounds, a);
        }

        private static void Mutant(SelfTestResult r, string name, bool real, string realWhy, bool mutant, string mutWhy)
        {
            Check(r, name, real && !mutant, "real " + (real ? "green " : "RED ") + realWhy + " | mutant " + (mutant ? "STAYED GREEN " : "red as required ") + mutWhy);
        }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
