using System;
using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>UI pass 1 (U3): the one rule for a colour that comes from the
    /// server (a rank, a title, a name, a shop preview, a body colour stamped on a
    /// game) and is drawn as TEXT. A colour whose contrast against the dark
    /// background it stands on is under 4.5 to 1 (WCAG 2) is lifted (Lift): its
    /// channels multiplied by one factor in linear light until it reads, which
    /// keeps its hue and its saturation up to the rounding to bytes, and mixed
    /// with white only where the factor that takes its largest channel to 1 still
    /// does not read; a colour that already reads is never changed. Unity-free,
    /// executed by the client rules harness (suite "uipass").</summary>
    internal static class ReadableColorRules
    {
        internal const double Minimum = 4.5;

        /// <summary>What a reader's text stands on where no lighter surface is named: a
        /// dark background between black and this one, the lightest at rest (the box
        /// of a popup, 0.10, 0.12, 0.16, over the page; the page's panels and the
        /// IMGUI windows are darker). What reads on it reads on every darker one. A
        /// text on a lighter surface (a board row's tint, a surface of
        /// ReadableSurfaces.Surfaces) is judged by Hex against that surface's
        /// model.</summary>
        internal const string Background = "#1A1F29";

        /// <summary>The colour to write into a colour tag: "#RRGGBB", or the fallback
        /// for a missing or unreadable one (the fallback goes through the rule too).</summary>
        internal static string Hex(string server, string fallback)
        {
            string key = (server ?? "") + "|" + (fallback ?? "");
            string known;
            if (seen.TryGetValue(key, out known)) return known;
            if (seen.Count >= 512) seen.Clear();   // a board's refresh asks the same few colours again and again
            return seen[key] = Judge(server, fallback);
        }

        private static readonly System.Collections.Generic.Dictionary<string, string> seen =
            new System.Collections.Generic.Dictionary<string, string>();

        /// <summary>UI pass 1 (1B, the look's FAINT silver row): Hex against the background the text is shown on
        /// ("#RRGGBB", a tinted row from TintedBackground) where that is lighter than the page's own dark: the colour
        /// Hex gives is kept where it reads there, and lifted on by the same rule (Lift) until it does. A background
        /// that cannot be read is the page's (Hex as it was).</summary>
        internal static string Hex(string server, string fallback, string background)
        {
            string hex = Hex(server, fallback);
            string key = hex + "|" + (background ?? "");
            string known;
            if (seenOn.TryGetValue(key, out known)) return known;
            double r, g, b, br, bg, bb;
            if (!Parse(background, out br, out bg, out bb) || !Parse(hex, out r, out g, out b)) return hex;
            double back = Luminance(br, bg, bb);
            if (seenOn.Count >= 512) seenOn.Clear();
            return seenOn[key] = Ratio(Luminance(r, g, b), back) >= Minimum ? hex : Lift(r, g, b, back);
        }

        private static readonly System.Collections.Generic.Dictionary<string, string> seenOn =
            new System.Collections.Generic.Dictionary<string, string>();

        /// <summary>Bug report 470 (the top three rows): a row's tint (0 to 1, with its alpha, held between 0 and 1)
        /// laid over Background, as "#RRGGBB": what a text on that row stands on at the lightest; TintedOn of
        /// Background. A colour that reads on it reads on the same row over every darker page.</summary>
        internal static string TintedBackground(double r, double g, double b, double a)
        {
            return TintedOn(Background, r, g, b, a);
        }

        /// <summary>Bug report 470 (the top three rows): a tint (its channels 0 to 1 and its alpha, each held between
        /// 0 and 1) laid over <paramref name="basis"/> ("#RRGGBB"; one that cannot be read is Background) as the
        /// game's canvas lays a translucent image, in LINEAR light, per channel
        /// Gamma(Linear(basis) + (Linear(tint) - Linear(basis)) * alpha), written as bytes. Over the 1v1 board's
        /// ground #0E1616 this gives the podium bands the screen showed (build 6ec98b7e) within one unit per channel;
        /// the bytes' own blend gave bands far darker than the screen's.</summary>
        internal static string TintedOn(string basis, double r, double g, double b, double a)
        {
            double br, bg, bb;
            if (!Parse(basis, out br, out bg, out bb)) Parse(Background, out br, out bg, out bb);
            a = Math.Max(0.0, Math.Min(1.0, a));
            return Write(Over(br, r, a), Over(bg, g, a), Over(bb, b, a));
        }

        /// <summary>One channel of TintedOn: the tint's channel (held between 0 and 1) over the basis's, by the
        /// alpha, in linear light.</summary>
        private static double Over(double basis, double tint, double a)
        {
            double lb = Linear(basis);
            return Gamma(lb + (Linear(Math.Max(0.0, Math.Min(1.0, tint))) - lb) * a);
        }

        /// <summary>UI pass 1 (1B, the look's FAINT shop previews): every colour tag of a rich text ("&lt;color=#..&gt;",
        /// "&lt;color=\"#..\"&gt;" or "&lt;#..&gt;") through Hex against <paramref name="background"/>: a colour that
        /// reads stays as written, one that does not is lifted. The text, every other tag and a named colour stay as
        /// they are.</summary>
        internal static string Spans(string rich, string background)
        {
            if (string.IsNullOrEmpty(rich) || rich.IndexOf('<') < 0) return rich;
            var sb = new System.Text.StringBuilder(rich.Length + 16);
            int at = 0;
            while (at < rich.Length)
            {
                int open = rich.IndexOf('<', at), close = open < 0 ? -1 : rich.IndexOf('>', open);
                if (close < 0) { sb.Append(rich, at, rich.Length - at); break; }
                sb.Append(rich, at, open - at);
                string tag = rich.Substring(open + 1, close - open - 1), head = null, value = null, shown = null;
                if (tag.StartsWith("color=", StringComparison.OrdinalIgnoreCase)) { head = tag.Substring(0, 6); value = tag.Substring(6).Trim('"'); }
                else if (tag.StartsWith("#", StringComparison.Ordinal)) { head = ""; value = tag; }
                double r, g, b;
                if (value != null && value.StartsWith("#", StringComparison.Ordinal) && Parse(value, out r, out g, out b))
                {
                    string lifted = Hex(value, null, background);
                    if (lifted != Write(r, g, b)) shown = lifted;
                }
                if (shown != null) sb.Append('<').Append(head).Append(shown).Append('>');
                else sb.Append(rich, open, close - open + 1);
                at = close + 1;
            }
            return sb.ToString();
        }

        private static string Judge(string server, string fallback)
        {
            double r, g, b;
            if (!Parse(server, out r, out g, out b) && !Parse(fallback, out r, out g, out b)) r = g = b = 1.0;
            return Reads(r, g, b) ? Write(r, g, b) : Lift(r, g, b);
        }

        internal static bool Reads(double r, double g, double b)
        {
            return Ratio(Luminance(r, g, b), BackgroundLuminance()) >= Minimum;
        }

        /// <summary>The WCAG contrast of two colours written as hex (0 when one of
        /// them cannot be read).</summary>
        internal static double Contrast(string one, string two)
        {
            double r, g, b, r2, g2, b2;
            if (!Parse(one, out r, out g, out b) || !Parse(two, out r2, out g2, out b2)) return 0.0;
            return Ratio(Luminance(r, g, b), Luminance(r2, g2, b2));
        }

        internal static double Ratio(double l1, double l2)
        {
            double hi = Math.Max(l1, l2), lo = Math.Min(l1, l2);
            return (hi + 0.05) / (lo + 0.05);
        }

        internal static double Luminance(double r, double g, double b)
        {
            return 0.2126 * Linear(r) + 0.7152 * Linear(g) + 0.0722 * Linear(b);
        }

        private static double BackgroundLuminance()
        {
            double r, g, b;
            Parse(Background, out r, out g, out b);
            return Luminance(r, g, b);
        }

        /// <summary>Lift against the page's background (Hex without a background).</summary>
        private static string Lift(double r, double g, double b)
        {
            return Lift(r, g, b, BackgroundLuminance());
        }

        /// <summary>Bug report 470: the colour brightened, not paled. Its three channels are multiplied by ONE factor
        /// in linear light, which keeps its hue and its saturation up to the rounding to bytes; the factor is the
        /// smallest at which the colour, rounded to bytes, reads against a background of luminance
        /// <paramref name="back"/>, found by bisection between 1 and the last factor, the one that takes the largest
        /// channel to 1 (each byte rises with the factor). Only where the colour at the last factor still does not
        /// read is white added, in linear light, to that colour before its rounding: the first share of 1/200 to
        /// 200/200 whose bytes read. A colour with no channel above zero has no factor and takes the white shares
        /// alone, a grey; where the largest channel is already 1 the last factor is 1 and the white is added to the
        /// colour as given.</summary>
        private static string Lift(double r, double g, double b, double back)
        {
            double lr = Linear(r), lg = Linear(g), lb = Linear(b);
            double top = Math.Max(lr, Math.Max(lg, lb));
            if (top > 0.0)
            {
                double last = 1.0 / top;
                if (ReadsOn(Scaled(lr, lg, lb, last), back))
                {
                    double lo = 1.0, hi = last;   // at lo the colour does not read, at hi it does
                    for (int i = 0; i < 64 && hi - lo > 1e-12; i++)
                    {
                        double mid = (lo + hi) / 2.0;
                        if (ReadsOn(Scaled(lr, lg, lb, mid), back)) hi = mid; else lo = mid;
                    }
                    return Scaled(lr, lg, lb, hi);
                }
                lr *= last; lg *= last; lb *= last;
            }
            for (int step = 1; step <= 200; step++)
            {
                double t = step / 200.0;
                string hex = Write(Gamma(lr + (1.0 - lr) * t), Gamma(lg + (1.0 - lg) * t), Gamma(lb + (1.0 - lb) * t));
                if (ReadsOn(hex, back)) return hex;
            }
            return "#FFFFFF";
        }

        /// <summary>Linear channels times one factor, written as bytes.</summary>
        private static string Scaled(double lr, double lg, double lb, double factor)
        {
            return Write(Gamma(lr * factor), Gamma(lg * factor), Gamma(lb * factor));
        }

        /// <summary>Whether a colour written as bytes reads against a background of luminance <paramref name="back"/>.</summary>
        private static bool ReadsOn(string hex, double back)
        {
            double hr, hg, hb;
            Parse(hex, out hr, out hg, out hb);
            return Ratio(Luminance(hr, hg, hb), back) >= Minimum;
        }

        internal static double Linear(double c)
        {
            return c <= 0.04045 ? c / 12.92 : Math.Pow((c + 0.055) / 1.055, 2.4);
        }

        private static double Gamma(double c)
        {
            return c <= 0.0031308 ? c * 12.92 : 1.055 * Math.Pow(c, 1.0 / 2.4) - 0.055;
        }

        /// <summary>"#RGB", "#RRGGBB" or "#RRGGBBAA", with or without the hash. An
        /// alpha is dropped: text half seen through is not what the rule promises.</summary>
        internal static bool Parse(string s, out double r, out double g, out double b)
        {
            r = g = b = 0.0;
            if (string.IsNullOrEmpty(s)) return false;
            string h = s.Trim();
            if (h.StartsWith("#", StringComparison.Ordinal)) h = h.Substring(1);
            if (h.Length == 3) h = "" + h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
            if (h.Length != 6 && h.Length != 8) return false;
            for (int i = 0; i < h.Length; i++)
                if (!Uri.IsHexDigit(h[i])) return false;
            int v = int.Parse(h.Substring(0, 6), NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture);
            r = ((v >> 16) & 255) / 255.0;
            g = ((v >> 8) & 255) / 255.0;
            b = (v & 255) / 255.0;
            return true;
        }

        private static string Write(double r, double g, double b)
        {
            return "#" + Byte(r) + Byte(g) + Byte(b);
        }

        private static string Byte(double c)
        {
            int v = (int)Math.Floor(Math.Max(0.0, Math.Min(1.0, c)) * 255.0 + 0.5);
            return v.ToString("X2", CultureInfo.InvariantCulture);
        }
    }

    /// <summary>Bug report 470, FIX 1D: the font asset the mod's UI is drawn in. The game
    /// holds several weights of its Gravity face, and the UI used to take the font of the
    /// first text object FindObjectsOfType returned: Gravity-UltraLight on ten kept
    /// launches, Gravity-Light on one. In the thinner weight a text reads dimmer than the
    /// colour rule above computes for it. The base is picked by NAME: the first name of
    /// Preference that is among the assets found; when none is, the first found, as
    /// before. Unity-free, executed by the client rules harness (suite "uipass").</summary>
    internal static class BaseFontRules
    {
        /// <summary>The weights the UI may be drawn in, best first. Light first: the heavy
        /// material was made for a heavier look (lesson 303), and Light with the present
        /// boost has been drawn on real launches. Regular, Book and Bold with that boost
        /// have never been drawn and are not candidates.</summary>
        internal static readonly string[] Preference = { "Gravity-Light SDF", "Gravity-UltraLight SDF" };

        internal const string Preferred = "preferred", Second = "second", FirstFound = "first found";

        /// <summary>The base font's name and the arm that chose it: Preferred when the
        /// first name of Preference is among found, Second for a later name of it,
        /// FirstFound (and firstFound itself, which may be null) when none is. Names are
        /// compared exactly.</summary>
        internal static string Pick(System.Collections.Generic.IList<string> found, string firstFound, out string arm)
        {
            if (found != null)
                for (int p = 0; p < Preference.Length; p++)
                    for (int i = 0; i < found.Count; i++)
                        if (string.Equals(found[i], Preference[p], StringComparison.Ordinal))
                        {
                            arm = p == 0 ? Preferred : Second;
                            return Preference[p];
                        }
            arm = FirstFound;
            return firstFound;
        }

        /// <summary>The one log line at the pick, a probe that exists for nothing else.</summary>
        internal static string ProbeLine(string picked, string arm, string firstFound)
        {
            return "[FONT] base font picked: '" + (picked ?? "?") + "' by " + arm + "; first found was '" + (firstFound ?? "?") + "'";
        }

        internal const string Replace = "replace", Keep = "keep", KeepProvisional = "keep provisional";

        /// <summary>The second look at a provisional pick (one not by the preferred name).
        /// now and arm are what Pick finds now. Keep when the look finds neither name of
        /// Preference, or the same name again; otherwise Replace, unless a label or the
        /// heavy material was already built from the provisional pick (built): then
        /// KeepProvisional, since replacing it would draw the UI in two weights at once.</summary>
        internal static string Again(string provisional, bool built, System.Collections.Generic.IList<string> found, string firstFound,
            out string now, out string arm)
        {
            now = Pick(found, firstFound, out arm);
            if (arm == FirstFound || now == provisional) return Keep;
            return built ? KeepProvisional : Replace;
        }

        /// <summary>Each outcome of the second look has its own log line.</summary>
        internal static string AgainLine(string outcome, string provisional, string now, string arm)
        {
            string p = provisional ?? "?", n = now ?? "?";
            if (outcome == Replace)
                return "[FONT] base font replaced: '" + n + "' by " + arm + "; the provisional pick was '" + p + "'";
            if (outcome == KeepProvisional)
                return "[FONT] base font kept provisional: '" + p + "'; the second look found '" + n + "' by " + arm
                       + ", but labels or the heavy material were already built from the provisional pick, so this session draws in '" + p + "'";
            return "[FONT] base font settled: '" + p + "'; the second look found '" + n + "' by " + arm;
        }
    }
}
