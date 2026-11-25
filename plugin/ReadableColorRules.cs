using System;
using System.Globalization;

namespace CompetitiveRounds
{
    /// <summary>UI pass 1 (U3): the one rule for a colour that comes from the
    /// server (a rank, a title, a name, a shop preview, a body colour stamped on a
    /// game) and is drawn as TEXT. A colour whose contrast against the dark
    /// background it stands on is under 4.5 to 1 (WCAG 2) is lifted: mixed with
    /// white in linear light until it reads, which keeps its hue; a colour that
    /// already reads is never changed. Unity-free, executed by the client rules
    /// harness (suite "uipass").</summary>
    internal static class ReadableColorRules
    {
        internal const double Minimum = 4.5;

        /// <summary>What the readers' text stands on: every one of them draws on a
        /// dark background between black and this one, the lightest at rest (the box
        /// of a popup, 0.10, 0.12, 0.16, over the page; the page's panels and the
        /// IMGUI windows are darker). What reads on it reads on every darker one.</summary>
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
        /// Hex gives is kept where it reads there, and lifted on with white, as before, until it does. A background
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

        /// <summary>UI pass 1 (1B, the look's FAINT silver row): a row's tint (0 to 1, with its alpha, held between
        /// 0 and 1) laid over Background, as "#RRGGBB": what a text on that row stands on at the lightest. A colour
        /// that reads on it reads on the same row over every darker page.</summary>
        internal static string TintedBackground(double r, double g, double b, double a)
        {
            double br, bg, bb;
            Parse(Background, out br, out bg, out bb);
            a = Math.Max(0.0, Math.Min(1.0, a));
            return Write(br + (r - br) * a, bg + (g - bg) * a, bb + (b - bb) * a);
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

        /// <summary>The smallest share of white (in linear light) that reads, so the
        /// colour moves no further than it must. Rounded to a byte it must still
        /// read: the next share up is taken until it does.</summary>
        private static string Lift(double r, double g, double b)
        {
            return Lift(r, g, b, BackgroundLuminance());
        }

        /// <summary>UI pass 1 (1B, the look's FAINT silver row): the same against a background of luminance
        /// <paramref name="back"/> (Hex with a background).</summary>
        private static string Lift(double r, double g, double b, double back)
        {
            double lr = Linear(r), lg = Linear(g), lb = Linear(b);
            for (int step = 1; step <= 200; step++)
            {
                double t = step / 200.0;
                string hex = Write(Gamma(lr + (1.0 - lr) * t), Gamma(lg + (1.0 - lg) * t), Gamma(lb + (1.0 - lb) * t));
                double hr, hg, hb;
                Parse(hex, out hr, out hg, out hb);
                if (Ratio(Luminance(hr, hg, hb), back) >= Minimum) return hex;
            }
            return "#FFFFFF";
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
}
