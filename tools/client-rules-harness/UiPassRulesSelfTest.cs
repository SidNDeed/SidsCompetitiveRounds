using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace CompetitiveRounds
{
    /// <summary>UI pass 1: the page's alpha (U1), the portrait in a tile (U2), the
    /// readable colours (U3), the room of a name (U4), the audit's judgement (U5) and
    /// the record lines (U6) executed by the client harness as suite "uipass". Every
    /// case prints its measurement.</summary>
    internal static class UiPassRulesCases
    {
        internal sealed class SelfTestResult
        {
            internal int Passed;
            internal int Failed;
            internal readonly StringBuilder Report = new StringBuilder();
        }

        internal static SelfTestResult SelfTest()
        {
            var r = new SelfTestResult();
            PageCases(r);
            ColourCases(r);
            LiftCases(r, "lift (470)", Backs(), BackNames(), true);
            TintCases(r);
            CellCases(r);
            SurfaceCases(r);
            RoomCases(r);
            AuditCases(r);
            RecordCases(r);
            FontCases(r);
            return r;
        }

        // -- U1 ------------------------------------------------------------------------

        private static void PageCases(SelfTestResult r)
        {
            float menu = PageBackdropRules.PageAlpha(false, true), none = PageBackdropRules.PageAlpha(false, false);
            float room = PageBackdropRules.PageAlpha(true, false), both = PageBackdropRules.PageAlpha(true, true);
            Check(r, "page: opaque with the main menu behind it and no online room, as before everywhere else",
                menu == 1f && room == 0.96f && both == 0.96f && none == 0.96f,
                "menu=" + F(menu) + " game=" + F(none) + " room=" + F(room) + " room and menu=" + F(both));
        }

        // -- U3 ------------------------------------------------------------------------

        private static void ColourCases(SelfTestResult r)
        {
            // The rank colours of the repository: RANK_FALLBACK_COLORS (backend/api/main.py) and
            // family_colors (backend/discord_bot.py), the same five; the guild's own come by the
            // same reader, so the grid below stands for them.
            var got = new StringBuilder();
            bool ok = true;
            foreach (string hex in new[] { "#F1C40F", "#2ECC71", "#3498DB", "#E67E22", "#95A5A6" })
            {
                string shown = ReadableColorRules.Hex(hex, "#FFFFFF");
                ok &= shown == hex && Con(shown) >= 4.5;
                got.Append(hex).Append('>').Append(shown).Append(' ').Append(Two(Con(shown))).Append("  ");
            }
            Check(r, "colour: each of the repository's rank colours reads at 4.5 to 1 and is left as it is", ok, got.ToString().Trim());

            string blue = ReadableColorRules.Hex("#0000FF", "#FFFFFF"), dark = ReadableColorRules.Hex("#206694", "#FFFFFF");
            Check(r, "colour: pure blue and Discord's dark blue are lifted to 4.5 to 1, no further than they must",
                Con(blue) >= 4.5 && Con(blue) < 4.7 && Con(dark) >= 4.5 && Con(dark) < 4.7 && Hue(blue) == "b" && Hue(dark) == "b",
                "blue=" + blue + " " + Two(Con(blue)) + " dark=" + dark + " " + Two(Con(dark)));
            string black = ReadableColorRules.Hex("#000000", "#FFFFFF"), white = ReadableColorRules.Hex("#ffffff", "#CCCCCC");
            Check(r, "colour: black becomes a grey that reads, white stays white",
                Con(black) >= 4.5 && black.Substring(1, 2) == black.Substring(3, 2) && black.Substring(3, 2) == black.Substring(5, 2) && white == "#FFFFFF",
                "black=" + black + " " + Two(Con(black)) + " white=" + white);
            string m1 = ReadableColorRules.Hex(null, "#CCCCCC"), m2 = ReadableColorRules.Hex("", "#FFD94D"), m3 = ReadableColorRules.Hex("><b>", "#FFD94D"),
                   m4 = ReadableColorRules.Hex("#12345", null), m5 = ReadableColorRules.Hex(null, "#000080"), m6 = ReadableColorRules.Hex("-1-1-1", "#FFD94D");
            Check(r, "colour: a missing or unreadable one gives the fallback, the fallback goes through the rule too, and without one it is white",
                m1 == "#CCCCCC" && m2 == "#FFD94D" && m3 == "#FFD94D" && m4 == "#FFFFFF" && Con(m5) >= 4.5 && m6 == "#FFD94D",
                m1 + " " + m2 + " " + m3 + " " + m4 + " " + m5 + " " + m6);
            string s1 = ReadableColorRules.Hex("F1C40F", null), s2 = ReadableColorRules.Hex("#fc0", null), s3 = ReadableColorRules.Hex("#F1C40F00", null);
            Check(r, "colour: three digits, no hash and an alpha are read; the alpha is dropped",
                s1 == "#F1C40F" && s2 == "#FFCC00" && s3 == "#F1C40F", s1 + " " + s2 + " " + s3);

            int lifted = 0, kept = 0, wrong = 0, dim = 0;
            for (int a = 0; a < 256; a += 17)
                for (int b = 0; b < 256; b += 17)
                    for (int c = 0; c < 256; c += 17)
                    {
                        string hex = "#" + a.ToString("X2") + b.ToString("X2") + c.ToString("X2");
                        string shown = ReadableColorRules.Hex(hex, null);
                        bool read = Con(hex) >= 4.5;
                        if (read) { kept++; if (shown != hex) wrong++; }
                        else { lifted++; if (shown == hex) wrong++; }
                        if (Con(shown) < 4.5) dim++;
                        if (!Order(hex, shown)) wrong++;
                    }
            Check(r, "colour: over 4096 colours a readable one is never changed, every other is lifted, all read, and no channel overtakes another",
                kept + lifted == 4096 && wrong == 0 && dim == 0 && kept > 1000 && lifted > 1000,
                "kept=" + kept + " lifted=" + lifted + " wrong=" + wrong + " dim=" + dim);
            double reference = ReadableColorRules.Contrast("#FFFFFF", "#000000"), mid = ReadableColorRules.Contrast("#767676", "#FFFFFF");
            Check(r, "colour: the contrast is WCAG's (white on black 21, #767676 on white 4.54)",
                Math.Abs(reference - 21.0) < 0.001 && Math.Abs(mid - 4.54) < 0.005, Two(reference) + " " + Two(mid));
            // UI pass 1 (1B, the look's FAINT silver row and shop previews): the rule on a background of its own, a tint over the page, every colour tag of a rich text;
            // bug report 470 (the top three rows): the tint is laid in linear light, so silver at 0.10 is #46484E (the bytes' blend gave #2B2F39)
            string row = ReadableColorRules.TintedBackground(0.75, 0.75, 0.78, 0.10);
            string t0 = ReadableColorRules.TintedBackground(1.0, 1.0, 1.0, 0.0), t1 = ReadableColorRules.TintedBackground(1.0, 1.0, 1.0, 1.0),
                   t2 = ReadableColorRules.TintedBackground(0.0, 0.0, 0.0, 2.0), t3 = ReadableColorRules.TintedBackground(0.0, 0.0, 0.0, -1.0);
            Check(r, "colour (470): a row's tint lies over the page's lightest dark by its alpha in linear light, the alpha held between 0 and 1",
                row == "#46484E" && t0 == ReadableColorRules.Background && t1 == "#FFFFFF" && t2 == "#000000" && t3 == ReadableColorRules.Background,
                row + " " + t0 + " " + t1 + " " + t2 + " " + t3);
            string page = ReadableColorRules.Hex("#3355AA", "#FFFFFF"), onRow = ReadableColorRules.Hex("#3355AA", "#FFFFFF", row),
                   viaFallback = ReadableColorRules.Hex(null, "#3355AA", row), stays = ReadableColorRules.Hex("#FFD94D", null, row),
                   noRow = ReadableColorRules.Hex("#3355AA", "#FFFFFF", "nope");
            Check(r, "colour (1B): against a lighter background a colour is lifted until it reads there, no further than it must; one that reads there is kept; an unreadable background is the page's",
                ReadableColorRules.Contrast(page, row) < 4.5 && ReadableColorRules.Contrast(onRow, row) >= 4.5 && ReadableColorRules.Contrast(onRow, row) < 4.7
                && Hue(onRow) == "b" && Order("#3355AA", onRow) && viaFallback == onRow && stays == "#FFD94D" && noRow == page,
                "page=" + page + " " + Two(ReadableColorRules.Contrast(page, row)) + " row=" + onRow + " " + Two(ReadableColorRules.Contrast(onRow, row))
                + " " + viaFallback + " " + stays + " " + noRow);
            string rich = "<b>Ab</b> <color=#3355AA>cd</color> <color=\"#3355aa\">e</color> <#3355AA>f</color> <color=#FFD94D80>g</color> <color=red>h</color> <size=80%>i</size> 2 < 3";
            string spans = ReadableColorRules.Spans(rich, row);
            Check(r, "colour (1B): every colour tag of a rich text goes through the rule; a readable one stays as written, the text, the other tags and a named colour are untouched",
                spans == "<b>Ab</b> <color=" + onRow + ">cd</color> <color=" + onRow + ">e</color> <" + onRow + ">f</color> <color=#FFD94D80>g</color> <color=red>h</color> <size=80%>i</size> 2 < 3"
                && ReadableColorRules.Spans(null, row) == null && ReadableColorRules.Spans("", row) == "" && ReadableColorRules.Spans("plain", row) == "plain",
                spans);
        }

        // -- U3, bug report 470: the lift brightens by one factor, white only after --------------------------
        //
        // The inputs: the rank steps' colours and the Beta title's (public colours of the game's ranks), the grid
        // of ColourCases and eight edge colours. The backgrounds: the page's, and each the 1v1 board's rows stand on
        // (NativeUI's PodiumRowTint and LbRowTint over the page in linear light, by TintedBackground; Tints() below
        // carries the five tints, and test_client_rules_harness.py refuses Tints() and NativeUI's when one number
        // differs).

        private static readonly string[] LadderNames = {
            "Beginner I", "Beginner II", "Beginner III", "Beginner IV", "Beginner V",
            "Intermediate I", "Intermediate II", "Intermediate III", "Intermediate IV", "Intermediate V",
            "Advanced I", "Advanced II", "Advanced III", "Advanced IV", "Advanced V",
            "Master I", "Master II", "Master III", "Master IV", "Master V",
            "Grand Master I", "Grand Master II", "Grand Master III", "Grand Master IV", "Grand Master V",
            "Beta title" };

        private static readonly string[] LadderSent = {
            "#BB79EE", "#A958EA", "#8F3BCC", "#6B24A3", "#4D1376",
            "#FDC777", "#ECA946", "#D88E28", "#C97E15", "#B07007",
            "#77A3FC", "#4F7FE1", "#2B54A6", "#123478", "#04225E",
            "#55D846", "#49B03E", "#3E8536", "#235E1C", "#13450D",
            "#F487A9", "#EA5A8A", "#E83F66", "#E52745", "#C50D0F",
            "#2A66B5" };

        /// <summary>The 26 results on the page's background, pinned: a change of the rule shows as a changed row.</summary>
        private static readonly string[] LadderPinned = {
            "#BB79EE", "#B15DF5", "#B655FF", "#B15BFF", "#B358FF",
            "#FDC777", "#ECA946", "#D88E28", "#C97E15", "#BA7708",
            "#77A3FC", "#5183E7", "#4581F8", "#497FFF", "#527EFF",
            "#55D846", "#49B03E", "#47973E", "#3D9832", "#349928",
            "#F487A9", "#EA5A8A", "#F1426A", "#FF2D4E", "#FF3233",
            "#3986EA" };

        private static readonly string[] EdgeInputs = { "#0000FF", "#206694", "#FF0000", "#800000", "#000080", "#010203", "#000000", "#FFFFFF" };

        private static string[] BackNames() { return new[] { "page", "row", "gold", "silver", "bronze", "selected" }; }

        /// <summary>The five row tints of the 1v1 board, as NativeUI paints them (r, g, b, alpha), in the order of
        /// BackNames() after the page: PodiumRowTint below the podium, PodiumRowTint 1, 2 and 3 (bug report 470: the
        /// alphas at half of 0.11, 0.10 and 0.10), LbRowTint's selected row.</summary>
        private static float[][] Tints()
        {
            return new[] {
                new[] { 0.15f, 0.15f, 0.2f, 0.01f },
                new[] { 1f, 0.84f, 0f, 0.055f },
                new[] { 0.75f, 0.75f, 0.78f, 0.05f },
                new[] { 0.8f, 0.5f, 0.2f, 0.05f },
                new[] { 0.2f, 0.25f, 0.4f, 0.4f } };
        }

        /// <summary>The podium's alphas before bug report 470's halving (gold, silver, bronze): the screen case's
        /// alphas, and the other choice, printed as bands-full.</summary>
        private static readonly float[] FullAlphas = { 0.11f, 0.10f, 0.10f };

        /// <summary>Tints() with the podium's three alphas at FullAlphas.</summary>
        private static float[][] FullTints()
        {
            float[][] t = Tints();
            for (int i = 0; i < 3; i++) t[i + 1][3] = FullAlphas[i];
            return t;
        }

        private static string[] Backs() { return BacksOf(Tints()); }

        private static string[] BacksOf(float[][] tints)
        {
            var b = new string[tints.Length + 1];
            b[0] = ReadableColorRules.Background;
            for (int i = 0; i < tints.Length; i++) b[i + 1] = ReadableColorRules.TintedBackground(tints[i][0], tints[i][1], tints[i][2], tints[i][3]);
            return b;
        }

        private static List<string> LiftInputs()
        {
            var all = new List<string>(LadderSent);
            for (int a = 0; a < 256; a += 17)
                for (int b = 0; b < 256; b += 17)
                    for (int c = 0; c < 256; c += 17)
                        all.Add("#" + a.ToString("X2") + b.ToString("X2") + c.ToString("X2"));
            all.AddRange(EdgeInputs);
            return all;
        }

        /// <summary>What the rule gives for <paramref name="hex"/> on background <paramref name="k"/> of Backs():
        /// Hex alone on the page, Hex with the row's background on a row.</summary>
        private static string Shown(string hex, int k, string[] backs)
        {
            return k == 0 ? ReadableColorRules.Hex(hex, "#FFFFFF") : ReadableColorRules.Hex(hex, "#FFFFFF", backs[k]);
        }

        /// <summary>The colour Lift is GIVEN for <paramref name="hex"/> on background <paramref name="k"/>: the
        /// source on the page, the page's result on a row (Hex with a background, two calls).</summary>
        private static string Given(string hex, int k) { return k == 0 ? hex : ReadableColorRules.Hex(hex, "#FFFFFF"); }

        private static double ConOn(string hex, string back) { return ReadableColorRules.Contrast(hex, back); }

        private static double Lin(string hex, int i) { return ReadableColorRules.Linear(Part(hex, i) / 255.0); }

        private static double Top(string hex) { return Math.Max(Lin(hex, 0), Math.Max(Lin(hex, 1), Lin(hex, 2))); }

        /// <summary>SATURATION in linear light: one minus the smallest channel over the largest (0 for black).</summary>
        private static double Sat(string hex)
        {
            double hi = Top(hex), lo = Math.Min(Lin(hex, 0), Math.Min(Lin(hex, 1), Lin(hex, 2)));
            return hi <= 0.0 ? 0.0 : 1.0 - lo / hi;
        }

        private static int MaxByte(string hex) { return Math.Max(Part(hex, 0), Math.Max(Part(hex, 1), Part(hex, 2))); }

        private static string Bytes(double r, double g, double b) { return "#" + ByteOf(r) + ByteOf(g) + ByteOf(b); }

        private static string ByteOf(double c)
        {
            int v = (int)Math.Floor(Math.Max(0.0, Math.Min(1.0, c)) * 255.0 + 0.5);
            return v.ToString("X2", CultureInfo.InvariantCulture);
        }

        private static double GammaOf(double c) { return c <= 0.0031308 ? c * 12.92 : 1.055 * Math.Pow(c, 1.0 / 2.4) - 0.055; }

        /// <summary>The given colour at the LAST factor, the one that takes its largest linear channel to 1.</summary>
        private static string AtLast(string hex)
        {
            double top = Top(hex);
            return Bytes(GammaOf(Lin(hex, 0) / top), GammaOf(Lin(hex, 1) / top), GammaOf(Lin(hex, 2) / top));
        }

        /// <summary>The linear range [lo, hi) that rounds to byte <paramref name="v"/>.</summary>
        private static void ByteRange(int v, out double lo, out double hi)
        {
            lo = v == 0 ? double.NegativeInfinity : ReadableColorRules.Linear((v - 0.5) / 255.0);
            hi = v == 255 ? double.PositiveInfinity : ReadableColorRules.Linear((v + 0.5) / 255.0);
        }

        /// <summary>P4: whether ONE factor f between 1 and the last factor exists such that each of the given colour's
        /// linear channels times f rounds to the result's byte.</summary>
        private static bool OneFactor(string given, string shown)
        {
            double top = Top(given), lo = 1.0 - 1e-9, hi = 1.0 / top + 1e-9;
            for (int i = 0; i < 3; i++)
            {
                double l = Lin(given, i), a, b;
                ByteRange(Part(shown, i), out a, out b);
                if (l <= 0.0) { if (Part(shown, i) != 0) return false; continue; }
                lo = Math.Max(lo, a / l - 1e-12);
                hi = Math.Min(hi, b / l + 1e-12);
            }
            return lo <= hi;
        }

        /// <summary>P5: whether one share k/200 (k from 1 to 200) of white added in linear light to the given colour at
        /// the last factor rounds to the result's bytes.</summary>
        private static bool OneWhiteShare(string given, string shown)
        {
            double top = Top(given);
            for (int k = 1; k <= 200; k++)
            {
                double t = k / 200.0;
                bool all = true;
                for (int i = 0; i < 3 && all; i++)
                {
                    double c = Lin(given, i) / top, a, b;
                    ByteRange(Part(shown, i), out a, out b);
                    double v = c + (1.0 - c) * t;
                    all = v >= a - 1e-12 && v < b + 1e-12;
                }
                if (all) return true;
            }
            return false;
        }

        /// <summary>Today's lift before bug report 470, kept as the reference of P6 and P9: white alone, in linear
        /// light, the first share of 1/200 to 200/200 whose bytes read.</summary>
        private static string WhiteOnlyLift(string hex, string back)
        {
            double lr = Lin(hex, 0), lg = Lin(hex, 1), lb = Lin(hex, 2);
            for (int step = 1; step <= 200; step++)
            {
                double t = step / 200.0;
                string h = Bytes(GammaOf(lr + (1.0 - lr) * t), GammaOf(lg + (1.0 - lg) * t), GammaOf(lb + (1.0 - lb) * t));
                if (ConOn(h, back) >= 4.5) return h;
            }
            return "#FFFFFF";
        }

        /// <summary>Today's rule before bug report 470 on background <paramref name="k"/>: the page's result first,
        /// lifted on the row where it does not read there.</summary>
        private static string WhiteOnlyShown(string hex, int k, string[] backs)
        {
            string page = ConOn(hex, backs[0]) >= 4.5 ? hex : WhiteOnlyLift(hex, backs[0]);
            return k == 0 || ConOn(page, backs[k]) >= 4.5 ? page : WhiteOnlyLift(page, backs[k]);
        }

        private static string Three(double v) { return v.ToString("0.000", CultureInfo.InvariantCulture); }

        /// <summary>P1 to P9 over <paramref name="backs"/> (the page first, then each background a text stands on), each
        /// case named <paramref name="tag"/> and its words; <paramref name="rows"/>: the board rows' run, which also prints
        /// the ladder's lines and the near black's case.</summary>
        private static void LiftCases(SelfTestResult r, string tag, string[] backs, string[] names, bool rows)
        {
            List<string> inputs = LiftInputs();
            int n = inputs.Count;
            var shown = new string[backs.Length, n];
            for (int k = 0; k < backs.Length; k++)
                for (int i = 0; i < n; i++)
                    shown[k, i] = Shown(inputs[i], k, backs);
            var bg = new StringBuilder();
            for (int k = 0; k < backs.Length; k++) bg.Append(names[k]).Append('=').Append(backs[k]).Append(' ');
            r.Report.Append(rows ? "BACKGROUNDS | " : "SURFACES | ").Append(bg.ToString().Trim()).Append('\n');

            // P1
            int p1 = 0, p1bad = 0; double p1min = 99; string p1worst = "";
            for (int k = 0; k < backs.Length; k++)
                for (int i = 0; i < n; i++)
                {
                    p1++;
                    double c = ConOn(shown[k, i], backs[k]);
                    if (c < 4.5) p1bad++;
                    if (c < p1min) { p1min = c; p1worst = names[k] + " " + inputs[i] + ">" + shown[k, i]; }
                }
            Check(r, tag + " P1: every result reads, at least 4.5 to 1 against the background it stands on",
                p1bad == 0 && p1 == backs.Length * n && n == 26 + 4096 + 8,
                "results=" + p1 + " under=" + p1bad + " lowest=" + Two(p1min) + " (" + p1worst + ")");

            // P2
            int p2 = 0, p2bad = 0;
            for (int k = 0; k < backs.Length; k++)
                for (int i = 0; i < n; i++)
                    if (ConOn(inputs[i], backs[k]) >= 4.5) { p2++; if (shown[k, i] != inputs[i]) p2bad++; }
            Check(r, tag + " P2: a colour that reads on its background comes back as written",
                p2bad == 0 && p2 > 1000, "reading=" + p2 + " changed=" + p2bad);

            // P3 to P6, over every lifted colour: the colour Lift is given does not read on that background
            int lifted = 0, p3bad = 0, p4 = 0, p4bad = 0, p5 = 0, p5bad = 0, p6 = 0, p6bad = 0, grey = 0;
            double p3max = 0; string p3worst = "", p4ex = "", p5ex = "", p6ex = "", p4first = "", p5first = "", p6first = "";
            for (int k = 0; k < backs.Length; k++)
                for (int i = 0; i < n; i++)
                {
                    string given = Given(inputs[i], k), got = shown[k, i];
                    if (ConOn(given, backs[k]) >= 4.5) continue;
                    lifted++;
                    double c = ConOn(got, backs[k]);
                    if (c >= 4.7) p3bad++;
                    if (c > p3max) { p3max = c; p3worst = names[k] + " " + given + ">" + got; }
                    if (MaxByte(given) == 255)
                    {
                        p6++;
                        string old = WhiteOnlyLift(given, backs[k]);
                        if (got != old) { p6bad++; if (p6first == "") p6first = names[k] + " " + given + ">" + got + " white-only " + old; }
                        else if (p6ex == "") p6ex = names[k] + " " + given + ">" + got;
                    }
                    if (Top(given) <= 0.0) { grey++; continue; }   // no hue: P7
                    bool lastReads = ConOn(AtLast(given), backs[k]) >= 4.5, factor = OneFactor(given, got);
                    if (lastReads)
                    {
                        p4++;
                        if (!factor) { p4bad++; if (p4first == "") p4first = names[k] + " " + given + ">" + got; }
                        else if (p4ex == "" && given != inputs[i]) p4ex = names[k] + " " + inputs[i] + ">" + given + ">" + got;
                    }
                    if (!lastReads || !factor)
                    {
                        p5++;
                        bool ok = !lastReads && MaxByte(got) == 255 && OneWhiteShare(given, got);
                        if (!ok) { p5bad++; if (p5first == "") p5first = names[k] + " " + given + ">" + got + " at last " + AtLast(given); }
                        else if (p5ex == "") p5ex = names[k] + " " + given + ">" + got + " at last " + AtLast(given);
                    }
                }
            Check(r, tag + " P3: a lifted colour goes no further than it must, under 4.7 to 1 on its background",
                p3bad == 0 && lifted > 1000, "lifted=" + lifted + " at or over 4.7=" + p3bad + " highest=" + Three(p3max) + " (" + p3worst + ")");
            Check(r, tag + " P4: while the factor alone is used, the result is the given colour's linear channels times ONE factor between 1 and the last, each rounded to a byte",
                p4bad == 0 && p4 > 500, "by factor=" + p4 + " no one factor=" + p4bad + (p4first != "" ? " first " + p4first : "") + " on a row " + p4ex);
            Check(r, tag + " P5: white is added only where the colour at the last factor does not read, to that colour, and its largest channel is FF",
                p5bad == 0 && p5 > 100, "with white=" + p5 + " wrong=" + p5bad + (p5first != "" ? " first " + p5first : "") + " e.g. " + p5ex);
            Check(r, tag + " P6: a colour whose largest channel is FF takes the white-only lift's result, byte for byte",
                p6bad == 0 && p6 > 100, "FF given=" + p6 + " differing=" + p6bad + (p6first != "" ? " first " + p6first : "") + " e.g. " + p6ex);

            // P7 and 2c
            var p7 = new StringBuilder(); bool p7ok = grey > 0;
            for (int k = 0; k < backs.Length; k++)
            {
                string black = Shown("#000000", k, backs), white = Shown("#FFFFFF", k, backs);
                string viaFallback = k == 0 ? ReadableColorRules.Hex(null, "#000080") : ReadableColorRules.Hex(null, "#000080", backs[k]);
                string unreadable = k == 0 ? ReadableColorRules.Hex("><b>", "#13450D") : ReadableColorRules.Hex("><b>", "#13450D", backs[k]);
                string none = k == 0 ? ReadableColorRules.Hex("#12345", null) : ReadableColorRules.Hex("#12345", null, backs[k]);
                p7ok &= ConOn(black, backs[k]) >= 4.5 && Part(black, 0) == Part(black, 1) && Part(black, 1) == Part(black, 2)
                        && white == "#FFFFFF" && viaFallback == Shown("#000080", k, backs) && ConOn(viaFallback, backs[k]) >= 4.5
                        && unreadable == Shown("#13450D", k, backs) && none == "#FFFFFF";
                p7.Append(names[k]).Append(": black ").Append(black).Append(" white ").Append(white).Append(" fallback ").Append(viaFallback)
                  .Append(' ').Append(unreadable).Append(' ').Append(none).Append("; ");
            }
            Check(r, tag + " P7: black gives a grey that reads, white stays white, a missing or unreadable colour takes the fallback through the rule, on every background",
                p7ok, p7.ToString().Trim());
            string near = ReadableColorRules.Hex("#010203", "#FFFFFF");
            if (rows) Check(r, tag + " 2c: a near black with unequal channels is brightened along its own proportions, a grey blue",
                near == "#648AA6" && OneFactor("#010203", near) && Part(near, 2) > Part(near, 1) && Part(near, 1) > Part(near, 0) && Con(near) >= 4.5,
                "#010203>" + near + " " + Two(Con(near)) + " sat " + Two(Sat(near)));

            // P8
            int p8bad = 0, cleared = -1;
            for (int k = 0; k < backs.Length; k++)
                for (int i = 0; i < n; i++)
                    if (Shown(inputs[i], k, backs) != shown[k, i]) p8bad++;
            int again = p8bad;
            var flags = System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static;
            var seen = typeof(ReadableColorRules).GetField("seen", flags)?.GetValue(null) as Dictionary<string, string>;
            var seenOn = typeof(ReadableColorRules).GetField("seenOn", flags)?.GetValue(null) as Dictionary<string, string>;
            if (seen != null && seenOn != null)
            {
                seen.Clear(); seenOn.Clear();
                cleared = seen.Count + seenOn.Count;
                for (int k = 0; k < backs.Length; k++)
                    for (int i = 0; i < n; i++)
                        if (Shown(inputs[i], k, backs) != shown[k, i]) p8bad++;
            }
            Check(r, tag + " P8: the same input gives the same result on a second call and again after both caches are emptied",
                p8bad == 0 && cleared == 0, "calls=" + (2 * backs.Length * n) + " differing on the second=" + again + " after emptying=" + (p8bad - again)
                + " caches found and emptied=" + (cleared == 0));

            // P9: the ladder
            int p9bad = 0, p9up = 0, p9page = 0, pinBad = 0;
            string p9first = "", pinFirst = "";
            for (int k = 0; k < backs.Length; k++)
                for (int i = 0; i < LadderSent.Length; i++)
                {
                    string s = LadderSent[i], today = WhiteOnlyShown(s, k, backs), now = shown[k, i];
                    double ct = ConOn(today, backs[k]), cn = ConOn(now, backs[k]);
                    double ss = Sat(s), st = Sat(today), sn = Sat(now);
                    bool bad = cn < 4.5 || sn < st;
                    if (k == 0 && ConOn(s, backs[0]) < 4.5) { p9page++; if (!(sn > st)) bad = true; else p9up++; }
                    if (bad) { p9bad++; if (p9first == "") p9first = names[k] + " " + LadderNames[i]; }
                    if (k == 0 && now != LadderPinned[i]) { pinBad++; if (pinFirst == "") pinFirst = LadderNames[i] + " " + now + " pinned " + LadderPinned[i]; }
                    if (rows) r.Report.Append("LADDER|").Append(names[k]).Append('|').Append(LadderNames[i]).Append('|').Append(s).Append('|')
                     .Append(today).Append('|').Append(Two(ct)).Append('|').Append(now).Append('|').Append(Two(cn)).Append('|')
                     .Append(Two(ss)).Append('|').Append(Two(st)).Append('|').Append(Two(sn)).Append('\n');
                }
            for (int k = 0; k < backs.Length; k++)
                foreach (string e in EdgeInputs)
                {
                    string now = Shown(e, k, backs);
                    if (rows) r.Report.Append("EDGE|").Append(names[k]).Append('|').Append(e).Append('|').Append(WhiteOnlyShown(e, k, backs)).Append('|')
                     .Append(now).Append('|').Append(Two(ConOn(now, backs[k]))).Append('\n');
                }
            Check(r, tag + " P9: the ladder's 26 colours read on every background, never less saturated than the white-only lift, more saturated on the page for each lifted one",
                p9bad == 0 && p9page == 16 && p9up == 16,
                "rows=" + (backs.Length * LadderSent.Length) + " wrong=" + p9bad + (p9first != "" ? " first " + p9first : "") + " lifted on the page=" + p9page + " more saturated=" + p9up);
            Check(r, tag + " P9: the ladder's 26 results on the page are the pinned table",
                pinBad == 0, "differing=" + pinBad + (pinFirst != "" ? " first " + pinFirst : "") + " e.g. " + LadderNames[19] + " " + shown[0, 19]
                + " " + LadderNames[14] + " " + shown[0, 14] + " " + LadderNames[25] + " " + shown[0, 25]);
        }

        // -- U3, bug report 470 (the top three rows): a row's tint is laid in linear light --------------------------
        //
        // The look of build 6ec98b7e (27 Nov, 1920 by 1080) measured, on the 1v1 board, the ground under a plain row and
        // the three podium bands at the alphas before the halving. Those four colours of this client's own screen stand
        // here as that measurement: the model is held against the screen, not against itself.

        private const string LookGround = "#0E1616";
        private static readonly string[] LookBands = { "#5E5114", "#434548", "#48301A" };

        /// <summary>The five row backgrounds at Tints() (row, gold, silver, bronze, selected), pinned.</summary>
        private static readonly string[] BacksPinned = { "#1A1F29", "#483F28", "#35383F", "#382B2A", "#262F49" };

        /// <summary>The three podium bands over LookGround at Tints()'s alphas, pinned: what the next look measures.</summary>
        private static readonly string[] BandsPinned = { "#453C15", "#313435", "#342518" };

        /// <summary>The ladder's 26 results on gold, on silver and on bronze at Tints()'s alphas, pinned.</summary>
        private static readonly string[][] BandLadderPinned = {
            new[] { "#CD91FF", "#C993FF", "#C993FF", "#C695FF", "#C794FF", "#FDC777", "#ECA946", "#E99A2C", "#EF971B", "#EC990D",
                    "#82AAFF", "#87A9FF", "#8AA8FF", "#8EA7FF", "#92A6FF", "#55D846", "#51C245", "#5CC051", "#50C242", "#44C335",
                    "#F789AB", "#FF84A8", "#FF869A", "#FF8790", "#FF8888", "#7DABFF" },
            new[] { "#C882FE", "#C384FF", "#C484FF", "#BF86FF", "#C185FF", "#FDC777", "#ECA946", "#DC9029", "#E18E19", "#DF8F0C",
                    "#77A3FC", "#749EFF", "#799DFF", "#7D9CFF", "#829BFF", "#55D846", "#4CB640", "#56B54C", "#4AB63D", "#40B832",
                    "#F487A9", "#FF719E", "#FF748C", "#FF7581", "#FF7575", "#69A1FF" },
            new[] { "#BB79EE", "#BD71FF", "#BE72FF", "#B974FF", "#BB72FF", "#FDC777", "#ECA946", "#D88E28", "#D18316", "#CE850A",
                    "#77A3FC", "#5C92FF", "#6391FF", "#698FFF", "#6F8EFF", "#55D846", "#49B03E", "#50A846", "#44A938", "#3BAA2D",
                    "#F487A9", "#F65F91", "#FF597B", "#FF5B6C", "#FF5D5D", "#4895FF" } };

        /// <summary>The model at 6ec98b7e, kept as the reference: the tint blended on the BYTES over <paramref name="basis"/>.</summary>
        private static string BytesOn(string basis, float[] t)
        {
            double br, bg, bb;
            ReadableColorRules.Parse(basis, out br, out bg, out bb);
            double a = Math.Max(0.0, Math.Min(1.0, (double)t[3]));
            return Bytes(br + (t[0] - br) * a, bg + (t[1] - bg) * a, bb + (t[2] - bb) * a);
        }

        private static string On(string basis, float[] t) { return ReadableColorRules.TintedOn(basis, t[0], t[1], t[2], t[3]); }

        private static double LumOf(string hex)
        {
            double r, g, b;
            ReadableColorRules.Parse(hex, out r, out g, out b);
            return ReadableColorRules.Luminance(r, g, b);
        }

        private static int MaxDiff(string one, string two)
        {
            int m = 0;
            for (int i = 0; i < 3; i++) m = Math.Max(m, Math.Abs(Part(one, i) - Part(two, i)));
            return m;
        }

        /// <summary>FIX3's result (the rule at 6ec98b7e) for <paramref name="hex"/> on row <paramref name="k"/> of
        /// BackNames(): the page's on the page, else Hex against the bytes' blend at the podium's full alphas.</summary>
        private static string Fix3Shown(string hex, int k)
        {
            return k == 0 ? ReadableColorRules.Hex(hex, "#FFFFFF") : ReadableColorRules.Hex(hex, "#FFFFFF", BytesOn(ReadableColorRules.Background, FullTints()[k - 1]));
        }

        /// <summary>The band tables of one choice of alphas, into the report: each row background (the model over the
        /// page, the bytes' blend at 6ec98b7e, the band over LookGround, both luminances), then the ladder's 26 on each
        /// row: FIX3's result and its contrast against the model, the result now and its contrasts against the model and
        /// against the band over LookGround.</summary>
        private static void BandTables(SelfTestResult r, string set, float[][] tints)
        {
            string[] names = BackNames(), backs = BacksOf(tints);
            int under = 0, all = 0; double low = 99; string lowAt = "";
            for (int k = 1; k < backs.Length; k++)
            {
                string band = On(LookGround, tints[k - 1]);
                r.Report.Append("BANDBG|").Append(set).Append('|').Append(names[k]).Append('|').Append(tints[k - 1][3].ToString("0.000", CultureInfo.InvariantCulture))
                 .Append('|').Append(backs[k]).Append('|').Append(BytesOn(ReadableColorRules.Background, tints[k - 1])).Append('|').Append(band)
                 .Append('|').Append(LumOf(backs[k]).ToString("0.0000", CultureInfo.InvariantCulture)).Append('|')
                 .Append(LumOf(band).ToString("0.0000", CultureInfo.InvariantCulture)).Append('\n');
                for (int i = 0; i < LadderSent.Length; i++)
                {
                    string s = LadderSent[i], old = Fix3Shown(s, k), now = ReadableColorRules.Hex(s, "#FFFFFF", backs[k]);
                    double co = ConOn(old, backs[k]);
                    all++;
                    if (co < 4.5) under++;
                    if (co < low) { low = co; lowAt = names[k] + " " + LadderNames[i] + " " + old; }
                    r.Report.Append("BAND|").Append(set).Append('|').Append(names[k]).Append('|').Append(LadderNames[i]).Append('|').Append(s).Append('|')
                     .Append(old).Append('|').Append(Two(co)).Append('|').Append(now).Append('|').Append(Two(ConOn(now, backs[k]))).Append('|')
                     .Append(Two(ConOn(now, band))).Append('\n');
                }
            }
            r.Report.Append("BANDSUM|").Append(set).Append("|FIX3's results under 4.5 against the model=").Append(under).Append(" of ").Append(all)
             .Append(" lowest=").Append(Two(low)).Append(" (").Append(lowAt).Append(")\n");
        }

        private static void TintCases(SelfTestResult r)
        {
            float[][] half = Tints(), full = FullTints();
            string[] names = BackNames(), backs = BacksOf(half);

            // Q1
            var q1 = new StringBuilder(); int q1max = 0;
            for (int i = 0; i < 3; i++)
            {
                string got = On(LookGround, full[i + 1]);
                q1max = Math.Max(q1max, MaxDiff(got, LookBands[i]));
                q1.Append(names[i + 2]).Append(' ').Append(got).Append(" measured ").Append(LookBands[i]).Append(" bytes ").Append(BytesOn(LookGround, full[i + 1])).Append("; ");
            }
            Check(r, "tint (470) Q1: over the 1v1 board's ground measured on screen the three podium tints at their full alphas give the bands measured there, within one unit a channel (the look of build 6ec98b7e, 27 Nov)",
                q1max <= 1, q1.ToString().Trim() + " largest difference " + q1max);

            // Q2
            string[] bases = { "#000000", LookGround, ReadableColorRules.Background, "#808080", "#FFFFFF", "#123456", "#F0A030" };
            double[][] grid = { new[] { 0.0, 0.0, 0.0 }, new[] { 1.0, 1.0, 1.0 }, new[] { 1.0, 0.84, 0.0 }, new[] { 0.75, 0.75, 0.78 },
                                new[] { 0.8, 0.5, 0.2 }, new[] { 0.2, 0.25, 0.4 }, new[] { 0.15, 0.15, 0.2 }, new[] { 0.6, 0.1, 0.9 } };
            int q2 = 0, zero = 0, one = 0, held = 0, past = 0, same = 0, viaPage = 0, unread = 0; string q2first = "";
            foreach (string basis in bases)
            {
                double pr, pg, pb;
                ReadableColorRules.Parse(basis, out pr, out pg, out pb);
                string norm = Bytes(pr, pg, pb);
                foreach (double[] t in grid)
                {
                    string atZero = ReadableColorRules.TintedOn(basis, t[0], t[1], t[2], 0.0), atOne = ReadableColorRules.TintedOn(basis, t[0], t[1], t[2], 1.0);
                    if (atZero != norm) { zero++; if (q2first == "") q2first = "alpha 0 on " + basis + " " + atZero; }
                    for (int c = 0; c < 3; c++)
                        if (Math.Abs(Part(atOne, c) - t[c] * 255.0) > 0.5 + 1e-9) { one++; if (q2first == "") q2first = "alpha 1 on " + basis + " " + atOne; break; }
                    if (ReadableColorRules.TintedOn(basis, t[0], t[1], t[2], -0.5) != atZero || ReadableColorRules.TintedOn(basis, t[0], t[1], t[2], 1.5) != atOne) held++;
                    string prev = norm;
                    for (int k = 1; k <= 20; k++)
                    {
                        double a = k / 20.0;
                        string now = ReadableColorRules.TintedOn(basis, t[0], t[1], t[2], a);
                        for (int c = 0; c < 3; c++)
                        {
                            int s = Part(norm, c), e = Part(atOne, c), p = Part(prev, c), v = Part(now, c);
                            if (!(e >= s ? v >= p && v <= e : v <= p && v >= e)) { past++; if (q2first == "") q2first = "step on " + basis + " to " + atOne + " at " + F((float)a) + " " + prev + ">" + now; }
                        }
                        prev = now;
                        q2++;
                        if (ReadableColorRules.TintedBackground(t[0], t[1], t[2], a) != ReadableColorRules.TintedOn(ReadableColorRules.Background, t[0], t[1], t[2], a)) viaPage++;
                    }
                }
                for (int k = 0; k <= 20; k++)
                    if (ReadableColorRules.TintedOn(basis, pr, pg, pb, k / 20.0) != norm) same++;
            }
            for (int k = 0; k <= 20; k++)
                foreach (string bad in new[] { null, "", "nope", "#12345" })
                    if (ReadableColorRules.TintedOn(bad, 1.0, 0.84, 0.0, k / 20.0) != ReadableColorRules.TintedOn(ReadableColorRules.Background, 1.0, 0.84, 0.0, k / 20.0)) unread++;
            Check(r, "tint (470) Q2: alpha 0 gives the basis and alpha 1 the tint, an alpha outside 0 to 1 is held, each channel moves from the basis toward the tint and never past it as alpha rises, a tint equal to its basis gives the basis, an unreadable basis is the page's, and TintedBackground is TintedOn of the page",
                zero == 0 && one == 0 && held == 0 && past == 0 && same == 0 && viaPage == 0 && unread == 0 && q2 == bases.Length * grid.Length * 20,
                "steps=" + q2 + " alpha 0 not the basis=" + zero + " alpha 1 not the tint=" + one + " not held=" + held + " past or back=" + past
                + " tint as basis moved=" + same + " TintedBackground differing=" + viaPage + " unreadable basis differing=" + unread + (q2first != "" ? " first " + q2first : ""));

            // Q4
            var q4 = new StringBuilder(); int q4bg = 0;
            for (int k = 1; k < backs.Length; k++)
            {
                if (backs[k] != BacksPinned[k - 1]) q4bg++;
                q4.Append(names[k]).Append('=').Append(backs[k]).Append(' ');
            }
            Check(r, "tint (470) Q4: the five row backgrounds at the shipped alphas are the pinned table",
                q4bg == 0 && backs[0] == ReadableColorRules.Background, q4.ToString() + "differing=" + q4bg);
            int q4bad = 0, q4n = 0; string q4first = "";
            for (int p = 0; p < 3; p++)
                for (int i = 0; i < LadderSent.Length; i++)
                {
                    q4n++;
                    string now = ReadableColorRules.Hex(LadderSent[i], "#FFFFFF", backs[p + 2]);
                    if (now != BandLadderPinned[p][i]) { q4bad++; if (q4first == "") q4first = names[p + 2] + " " + LadderNames[i] + " " + now + " pinned " + BandLadderPinned[p][i]; }
                }
            Check(r, "tint (470) Q4: the ladder's 26 results on gold, on silver and on bronze at the shipped alphas are the pinned tables",
                q4bad == 0 && q4n == 78, "results=" + q4n + " differing=" + q4bad + (q4first != "" ? " first " + q4first : "")
                + " e.g. gold " + LadderNames[14] + " " + ReadableColorRules.Hex(LadderSent[14], "#FFFFFF", backs[2]) + " was " + Fix3Shown(LadderSent[14], 2));
            BandTables(r, "half", half);
            BandTables(r, "full", full);

            // Q5
            var q5 = new StringBuilder(); int q5bad = 0;
            for (int k = 0; k < half.Length; k++)
            {
                string model = On(ReadableColorRules.Background, half[k]), band = On(LookGround, half[k]);
                if (LumOf(model) < LumOf(band)) q5bad++;
                q5.Append(names[k + 1]).Append(' ').Append(model).Append(' ').Append(LumOf(model).ToString("0.0000", CultureInfo.InvariantCulture))
                  .Append(" >= ").Append(band).Append(' ').Append(LumOf(band).ToString("0.0000", CultureInfo.InvariantCulture)).Append("; ");
            }
            Check(r, "tint (470) Q5: for each of the five tints at its alpha the model over the page is not darker than the band over the 1v1 board's ground",
                q5bad == 0, q5.ToString().Trim() + " darker=" + q5bad);

            // Q6
            var q6 = new StringBuilder(); int q6bad = 0;
            for (int i = 0; i < 3; i++)
            {
                string band = On(LookGround, half[i + 1]);
                if (band != BandsPinned[i]) q6bad++;
                q6.Append(names[i + 2]).Append(' ').Append(F(half[i + 1][3])).Append(' ').Append(band).Append("; ");
            }
            Check(r, "tint (470) Q6: the three podium bands over the 1v1 board's ground at the shipped alphas are the pinned colours the next look measures against",
                q6bad == 0, q6.ToString().Trim() + " differing=" + q6bad);
        }

        // -- U3, bug report 470 (the top three rows): every text of a tinted row reads --------------------------
        //
        // The three boards' rows carry no outline: each cell colour of ReadableSurfaces' table is judged on the five
        // row backgrounds of Tints() (the model, BacksOf) and on each tint over LookGround (the band the screen shows).

        private static void CellCases(SelfTestResult r)
        {
            float[][] tints = Tints();
            string[] names = BackNames(), backs = BacksOf(tints);
            int checks = 0, under = 0, plain = 0; double low = 99;
            string lowAt = "", first = "", plainFirst = "";
            foreach (ReadableSurfaces.Cell cell in ReadableSurfaces.Cells)
            {
                var line = new StringBuilder();
                for (int k = 1; k < backs.Length; k++)
                {
                    string band = On(LookGround, tints[k - 1]), shown = ReadableSurfaces.CellOn(cell, backs[k]);
                    double cm = ConOn(shown, backs[k]), cb = ConOn(shown, band);
                    line.Append(names[k]).Append(' ').Append(shown).Append(' ').Append(Two(cm)).Append('/').Append(Two(cb)).Append(' ');
                    if (k == 1 && shown != cell.Hex) { plain++; if (plainFirst == "") plainFirst = cell.Name + " " + cell.Hex + ">" + shown; }
                    checks += 2;
                    if (cm < Minimum() || cb < Minimum()) { under++; if (first == "") first = cell.Name + " on " + names[k] + " " + shown; }
                    if (Math.Min(cm, cb) < low) { low = Math.Min(cm, cb); lowAt = cell.Name + " on " + names[k] + " " + shown; }
                }
                r.Report.Append("CELL|").Append(cell.Name).Append('|').Append(cell.Boards).Append('|').Append(cell.Use).Append('|').Append(cell.Hex)
                 .Append('|').Append(line.ToString().Trim()).Append('\n');
            }
            Check(r, "cell (470) R2: every cell colour of the three boards reads at 4.5 to 1 or more on each of the five row backgrounds, against the model and against the band over the 1v1 board's ground, and is as written on the plain row; no cell is left under 4.5 as written",
                under == 0 && plain == 0 && ReadableSurfaces.Cells.Length == 17 && checks == 2 * (backs.Length - 1) * ReadableSurfaces.Cells.Length,
                "cells=" + ReadableSurfaces.Cells.Length + " checks=" + checks + " under=" + under + (first != "" ? " first " + first : "")
                + " lowest=" + Two(low) + " (" + lowAt + ") changed on the plain row=" + plain + (plainFirst != "" ? " first " + plainFirst : ""));
        }

        private static double Minimum() { return ReadableColorRules.Minimum; }

        // -- U3, bug report 470: the surfaces lighter than the page (ReadableSurfaces.Surfaces) ----------------------
        //
        // A text the rule lifts is judged against the surface it stands on. The table's models are pinned here by name
        // and in order; P1 to P9 run over the page and every surface's model.

        /// <summary>The models of ReadableSurfaces.Surfaces, in its order, pinned by name.</summary>
        private static readonly string[][] SurfacesPinned = {
            new[] { "mail row", "#232630" },
            new[] { "mail unread row", "#2B354B" },
            new[] { "FFA recent row", "#20232D" },
            new[] { "shop row", "#1A1F29" },   // its tint over the page is #1A1C24, darker: the page's, the lighter side
            new[] { "shop selected row", "#325075" },
            new[] { "achievement earners", "#1A1F2B" },
            new[] { "title ladder entry, open", "#575758" },
            new[] { "title ladder dropdown", "#1A1F29" },   // FIX 1 M5: darker than the page, the page's
            new[] { "title ladder dropdown row", "#1A1F29" },   // darker than the dropdown, the dropdown's
            new[] { "title ladder dropdown, held tier", "#707070" } };   // a white rung times 0.45 on the dropdown

        /// <summary>The page's own dark (NativeUI's C_BG, 0.06, 0.07, 0.09), beneath the page's panels.</summary>
        private const string PageDark = "#0F1217";

        private static string[] SurfaceNames()
        {
            var n = new List<string> { "page" };
            foreach (ReadableSurfaces.Surface s in ReadableSurfaces.Surfaces) n.Add(s.Name);
            return n.ToArray();
        }

        private static string[] SurfaceBacks()
        {
            var b = new List<string> { ReadableColorRules.Background };
            foreach (ReadableSurfaces.Surface s in ReadableSurfaces.Surfaces) b.Add(ReadableSurfaces.Model(s.Name));
            return b.ToArray();
        }

        private static void SurfaceCases(SelfTestResult r)
        {
            ReadableSurfaces.Surface[] all = ReadableSurfaces.Surfaces;
            int bad = 0; string first = "";
            var got = new StringBuilder();
            for (int i = 0; i < Math.Max(all.Length, SurfacesPinned.Length); i++)
            {
                string name = i < all.Length ? all[i].Name : "(none)", model = i < all.Length ? ReadableSurfaces.Model(all[i].Name) : "";
                string pn = i < SurfacesPinned.Length ? SurfacesPinned[i][0] : "(none)", pm = i < SurfacesPinned.Length ? SurfacesPinned[i][1] : "";
                if (name != pn || model != pm) { bad++; if (first == "") first = name + " " + model + " pinned " + pn + " " + pm; }
                got.Append(name).Append('=').Append(model).Append("; ");
            }
            Check(r, "surface (470) R3: the table's surfaces, in their order, have the pinned models, each tint over the page in linear light, on the lighter side",
                bad == 0 && all.Length == SurfacesPinned.Length && all.Length == 10, got.ToString() + "differing=" + bad + (first != "" ? " first " + first : ""));

            int darker = 0;
            var q = new StringBuilder();
            foreach (ReadableSurfaces.Surface s in all)
            {
                string model = ReadableSurfaces.Model(s.Name);
                string onDark = ReadableColorRules.TintedOn(PageDark, s.R, s.G, s.B, s.A), onGround = ReadableColorRules.TintedOn(LookGround, s.R, s.G, s.B, s.A);
                if (LumOf(model) < LumOf(onDark) || LumOf(model) < LumOf(onGround)) darker++;
                q.Append(s.Name).Append(' ').Append(model).Append(" >= ").Append(onDark).Append(' ').Append(onGround).Append("; ");
            }
            Check(r, "surface (470) Q5: each surface's model is not darker than the same tint over the page's own dark or over the 1v1 board's ground",
                darker == 0 && all.Length > 0, q.ToString().Trim() + " darker=" + darker);

            string[] passed = { ReadableSurfaces.MailRow, ReadableSurfaces.MailUnreadRow, ReadableSurfaces.FfaRecentRow, ReadableSurfaces.ShopRow,
                                ReadableSurfaces.ShopSelectedRow, ReadableSurfaces.AchievementEarners, ReadableSurfaces.LadderOpen,
                                ReadableSurfaces.LadderDrop, ReadableSurfaces.LadderDropRow, ReadableSurfaces.LadderDropHeld };
            int notOnce = 0, beneath = 0;
            foreach (string n in passed)
            {
                int c = 0;
                foreach (ReadableSurfaces.Surface s in all) if (s.Name == n) c++;
                if (c != 1) notOnce++;
            }
            // FIX 1 M5: the dropdown's two rows lie on the dropdown, every other surface on the page
            foreach (ReadableSurfaces.Surface s in all)
                if (s.Beneath != ((s.Name == ReadableSurfaces.LadderDropRow || s.Name == ReadableSurfaces.LadderDropHeld) ? ReadableSurfaces.LadderDrop : ReadableSurfaces.Page)) beneath++;
            string open = ReadableSurfaces.Model(ReadableSurfaces.LadderOpen), white = ReadableSurfaces.ModelOf(ReadableSurfaces.LadderOpen, 1.0, 1.0, 1.0),
                   rung = ReadableSurfaces.ModelOf(ReadableSurfaces.LadderOpen, 0.45, 0.47, 0.55),
                   rungWant = ReadableColorRules.TintedOn(ReadableColorRules.Background, 0.35f * 0.45, 0.35f * 0.47, 0.35f * 0.55, 0.95f);
            bool page = ReadableSurfaces.Model(ReadableSurfaces.Page) == ReadableColorRules.Background
                        && ReadableSurfaces.Model("no such surface") == ReadableColorRules.Background;
            Check(r, "surface (470): every surface name the code passes stands in the table once and lies on the page, the ladder dropdown's two rows on the dropdown; the page is Background, an unknown name the page's",
                notOnce == 0 && beneath == 0 && page,
                "names=" + passed.Length + " not once=" + notOnce + " not on the page=" + beneath + " page=" + page);
            DropdownTexts(r);
            // Q1 (ruled): the open entry's surface is a rule, not one row: its model comes from the rung's own colour.
            Check(r, "surface (470) Q1: the open ladder entry's model is its rung's colour times its row's tint; the lightest (white) rung and the default rung give two models",
                open == white && open == "#575758" && rung == rungWant && rung == "#282931" && rung != open,
                "white rung " + open + " default rung " + rung + " want " + rungWant);

            // Q4 (ruled): (a) a composed line whose grey reads on the page comes back byte for byte there and on the
            // shop's plain row (its model is the page's), so no plain surface changes; a grey that does not read even
            // on the page stands in the changed calls only on surfaces lighter than the page. (b) each fixed colour that
            // changes on a surface, before and after (TAG lines).
            string[] greys = { "#777", "#888888", "#888", "#FF6666", "#667" };
            string[] lighterOnly = { ReadableSurfaces.MailRow, ReadableSurfaces.MailUnreadRow, ReadableSurfaces.FfaRecentRow, ReadableSurfaces.AchievementEarners };
            int same = 0, moved = 0, notPage = 0, plainBelow = 0; var qa = new StringBuilder();
            foreach (string g in greys)
            {
                string line = "a <color=" + g + ">(b)</color> c", onPage = ReadableColorRules.Spans(line, ReadableColorRules.Background),
                       onShop = ReadableColorRules.Spans(line, ReadableSurfaces.Model(ReadableSurfaces.ShopRow));
                double c = Con(g);
                qa.Append(g).Append(' ').Append(Two(c)).Append(' ');
                if (c >= Minimum()) { if (onPage == line && onShop == line) same++; else moved++; }
                else notPage++;
            }
            foreach (string s in lighterOnly) if (LumOf(ReadableSurfaces.Model(s)) <= LumOf(ReadableColorRules.Background)) plainBelow++;
            Check(r, "surface (470) Q4a: a composed line whose grey reads on the page comes back byte for byte on the page and on the shop's plain row; the two greys under 4.5 there stand only on surfaces lighter than the page",
                same == 3 && moved == 0 && notPage == 2 && plainBelow == 0,
                qa.ToString().Trim() + " same=" + same + " moved=" + moved + " under on the page=" + notPage + " lighter-only surfaces not lighter=" + plainBelow);
            int tags = 0;
            foreach (string[] t in TagRows())
            {
                string back = t[0] == "ladder default rung" ? ReadableSurfaces.ModelOf(ReadableSurfaces.LadderOpen, 0.45, 0.47, 0.55) : ReadableSurfaces.Model(t[0]);
                for (int i = 1; i < t.Length; i++)
                {
                    string before = t[i], after = ReadableColorRules.Hex(before, null, back);
                    double cb = ConOn(Full(before), back);
                    if (after == Full(before)) continue;
                    tags++;
                    r.Report.Append("TAG|").Append(t[0]).Append('|').Append(back).Append('|').Append(before).Append(' ').Append(Two(cb))
                     .Append(" > ").Append(after).Append(' ').Append(Two(ConOn(after, back))).Append('\n');
                }
            }
            r.Report.Append("TAGS changed=").Append(tags).Append('\n');

            LiftCases(r, "surface (470)", SurfaceBacks(), SurfaceNames(), false);
        }

        /// <summary>FIX 1 M5, FIX 1B R5a: every fixed text colour of the title ladder (its dropdown, its tier rows and
        /// their buttons, the entry and its Buy) as the product paints it (NativeUI.OnSurface's own expression:
        /// ReadableColorRules.Hex of the colour against the model the product names: ReadableSurfaces.Model, ModelOf or
        /// On), measured against the surface as THIS case lays it by its own arithmetic (M5Over: the table's tint over
        /// what it lies on, channel by channel in linear light, on the lighter side; M5Ratio), and each product model
        /// held to this case's value, one byte at most a channel. The rows: the dropdown, a tier row, the held tier's
        /// row and the open entry for six rungs (white, the default, gold, red, blue, black) and the shop's row; each
        /// button laid on each row it stands on.</summary>
        private static void DropdownTexts(SelfTestResult r)
        {
            string white = "#FFFFFF", label = ReadableSurfaces.HexOf(0.7, 0.7, 0.75), dim = ReadableSurfaces.HexOf(0.45, 0.45, 0.5),
                   gold = ReadableSurfaces.HexOf(1, 0.85, 0.3), ok = ReadableSurfaces.HexOf(0.55, 1, 0.55), warn = ReadableSurfaces.HexOf(1, 0.55, 0.45),
                   offTxt = ReadableSurfaces.HexOf(0.55, 0.55, 0.6);
            double[][] rungs = { new[] { 1.0, 1.0, 1.0 }, new[] { 0.45, 0.47, 0.55 }, new[] { 1.0, 0.85, 0.3 }, new[] { 1.0, 0.0, 0.0 }, new[] { 0.0, 0.0, 1.0 }, new[] { 0.0, 0.0, 0.0 } };
            // TitleLaddersUI's C_WEAR, C_WORN and C_BUY_OFF (a tier row's Set Active), and the entry's C_BUY
            double[][] buttons = { new[] { 0.3, 0.3, 0.5, 0.9 }, new[] { 0.18, 0.5, 0.18, 0.95 }, new[] { 0.25, 0.25, 0.28, 0.8 } };
            double[] buy = { 0.25, 0.45, 0.18, 0.9 }, buyOff = { 0.25, 0.25, 0.28, 0.8 };
            // this case's own surfaces, from the numbers of ReadableSurfaces' table and the page
            string ownPage = "#1A1F29";
            string ownDrop = M5Over(ownPage, 0.08, 0.09, 0.12, 0.97), ownRow = M5Over(ownDrop, 0.07, 0.08, 0.10, 0.97),
                   ownShop = M5Over(ownPage, 0.10, 0.11, 0.14, 0.92);
            int pairs = 0, bad = 0, models = 0, off = 0; string first = "";
            System.Action<string, string> model = (product, own) =>
            {
                models++;
                if (M5Diff(product, own) > 1) { off++; if (first == "") first = "model " + product + " is not " + own; }
            };
            System.Action<string, string, string> judge = (text, productBack, ownBack) =>
            {
                pairs++;
                string shown = ReadableColorRules.Hex(text, text, productBack);
                double c = M5Ratio(shown, ownBack);
                if (c < 4.5) { bad++; if (first == "") first = text + " lifted on " + productBack + " shown " + shown + " reads " + c.ToString("0.00", CultureInfo.InvariantCulture) + " on " + ownBack; }
            };
            string pDrop = ReadableSurfaces.Model(ReadableSurfaces.LadderDrop), pRow = ReadableSurfaces.Model(ReadableSurfaces.LadderDropRow),
                   pShop = ReadableSurfaces.Model(ReadableSurfaces.ShopRow);
            model(ReadableColorRules.Background, ownPage); model(pDrop, ownDrop); model(pRow, ownRow); model(pShop, ownShop);
            foreach (string t in new[] { white, label, dim, gold, ok, warn, "#888888", "#FF8888", "#88FF88" }) judge(t, pDrop, ownDrop);
            var rows = new List<string[]> { new[] { pRow, ownRow } };
            foreach (double[] k in rungs)
                rows.Add(new[] { ReadableSurfaces.ModelOf(ReadableSurfaces.LadderDropHeld, k[0], k[1], k[2]), M5Over(ownDrop, 0.45 * k[0], 0.45 * k[1], 0.45 * k[2], 0.95) });
            foreach (string[] row in rows)
            {
                model(row[0], row[1]);
                foreach (string t in new[] { label, dim, gold, ok, white }) judge(t, row[0], row[1]);
                foreach (double[] bt in buttons)
                {
                    string pBtn = ReadableSurfaces.On(row[0], bt[0], bt[1], bt[2], bt[3]), oBtn = M5Over(row[1], bt[0], bt[1], bt[2], bt[3]);
                    model(pBtn, oBtn);
                    judge(white, pBtn, oBtn); judge(offTxt, pBtn, oBtn);
                }
            }
            var entries = new List<string[]> { new[] { pShop, ownShop } };
            foreach (double[] k in rungs)
                entries.Add(new[] { ReadableSurfaces.ModelOf(ReadableSurfaces.LadderOpen, k[0], k[1], k[2]), M5Over(ownPage, 0.35 * k[0], 0.35 * k[1], 0.35 * k[2], 0.95) });
            foreach (string[] e in entries)
            {
                model(e[0], e[1]);
                foreach (string t in new[] { white, gold, label, dim }) judge(t, e[0], e[1]);
                string pBuy = ReadableSurfaces.On(e[0], buy[0], buy[1], buy[2], buy[3]), oBuy = M5Over(e[1], buy[0], buy[1], buy[2], buy[3]);
                string pOff = ReadableSurfaces.On(e[0], buyOff[0], buyOff[1], buyOff[2], buyOff[3]), oOff = M5Over(e[1], buyOff[0], buyOff[1], buyOff[2], buyOff[3]);
                model(pBuy, oBuy); model(pOff, oOff);
                judge(white, pBuy, oBuy); judge(offTxt, pOff, oOff);
            }
            // the ladder's head on the page (TitleLaddersUI.BuildShopEntries)
            judge(gold, ReadableColorRules.Background, ownPage);
            Check(r, "surface (M5): every fixed text of the title ladder's dropdown, its tier rows, its buttons and the entry's Buy reads at 4.5 to 1 or more on what it stands on after the rule",
                bad == 0 && off == 0 && pairs == 9 + 7 * 11 + 7 * 6 + 1 && models == 4 + 7 * 4 + 7 * 3,
                "pairs=" + pairs + " under=" + bad + " models=" + models + " off=" + off + (first != "" ? " first " + first : ""));
            BinderTexts(r);
        }

        /// <summary>FIX 1B R4 and R5a: the binder. PlayerCardsUI lifts every text against BinderModel (#173238; a
        /// source pin holds the two literals equal) or against its button laid on it. This case lays, itself, each
        /// surface such a text stands on (18): the page; C_PANEL on the page (the trades list, the tray, the open view's
        /// info panel); C_CARD on the page; a tile and a small tile, the inner C_CARD at 0.97 over its frame at alpha 1,
        /// for each rarity with and without foil, picked, gone and Shard-selected; C_CARD on C_PANEL (a trade row); and
        /// the confirm view (C_PANEL on its 0.80 backdrop over the page). It holds that none is lighter than BinderModel
        /// and that the lightest is BinderModel within one byte; then each text colour and each button's text as the
        /// product paints it, measured on this case's own surface, and the offer button on the card view's and the info
        /// popup's backdrops. A card's face (FaceDimModel), the badge strip and the Settings page are not under this
        /// model; SettingsAndBadgeTexts lays the last two (FIX 1C C4b).</summary>
        private static void BinderTexts(SelfTestResult r)
        {
            string binder = "#173238", ownPage = "#1A1F29";
            double[][] frames = { new[] { 0.50, 0.52, 0.58 }, new[] { 0.30, 0.72, 0.38 }, new[] { 0.25, 0.55, 0.98 }, new[] { 0.62, 0.32, 0.92 }, new[] { 1.0, 0.72, 0.18 } };
            var surfaces = new List<string> { ownPage, M5Over(ownPage, 0.10, 0.11, 0.14, 0.92), M5Over(ownPage, 0.07, 0.08, 0.10, 0.97) };
            foreach (double[] f in frames)
            {
                surfaces.Add(M5Blend(M5Blend(ownPage, f[0], f[1], f[2], 1.0), 0.07, 0.08, 0.10, 0.97));
                surfaces.Add(M5Blend(M5Blend(ownPage, f[0] + (1 - f[0]) * 0.35, f[1] + (1 - f[1]) * 0.35, f[2] + (1 - f[2]) * 0.35, 1.0), 0.07, 0.08, 0.10, 0.97));
            }
            foreach (double[] f in new[] { new[] { 0.30, 0.90, 1.00 }, new[] { 0.5, 0.5, 0.55 }, new[] { 0.35, 0.92, 1.0 } })
                surfaces.Add(M5Blend(M5Blend(ownPage, f[0], f[1], f[2], 1.0), 0.07, 0.08, 0.10, 0.97));
            // FIX 1C C4b: the rest of what a BinderModel text stands on. A small tile's text block is C_CARD over its
            // frame at alpha 1, the values above whatever the tile lies on; the trades list and the tray are C_PANEL on
            // the page (surfaces[1]); a trade row is C_CARD on C_PANEL; the confirm view is C_PANEL on its backdrop
            // (black at 0.80) over the page.
            string panelOnPage = surfaces[1];
            surfaces.Add(M5Over(panelOnPage, 0.07, 0.08, 0.10, 0.97));
            surfaces.Add(M5Over(M5Blend(ownPage, 0, 0, 0, 0.80), 0.10, 0.11, 0.14, 0.92));
            string lightest = surfaces[0];
            foreach (string s in surfaces) if (M5Lum(s) > M5Lum(lightest)) lightest = s;
            int pairs = 0, bad = 0; string first = "";
            System.Action<string, string, string> judge = (text, productBack, ownBack) =>
            {
                pairs++;
                string shown = ReadableColorRules.Hex(text, text, productBack);
                double c = M5Ratio(shown, ownBack);
                if (c < 4.5) { bad++; if (first == "") first = text + " lifted on " + productBack + " shown " + shown + " reads " + c.ToString("0.00", CultureInfo.InvariantCulture) + " on " + ownBack; }
            };
            // C_WHITE, C_LABEL, C_DIM, C_GOLD, C_SUB, C_SIGN, C_WARN, C_OK
            string[] texts = { "#FFFFFF", ReadableSurfaces.HexOf(0.7, 0.7, 0.75), ReadableSurfaces.HexOf(0.612, 0.612, 0.659), ReadableSurfaces.HexOf(1, 0.85, 0.3),
                               ReadableSurfaces.HexOf(0.8, 0.85, 1), ReadableSurfaces.HexOf(1, 0.95, 0.75), ReadableSurfaces.HexOf(1, 0.85, 0.3), ReadableSurfaces.HexOf(0.55, 1, 0.55) };
            foreach (string t in texts) judge(t, binder, lightest);
            // C_BTN, C_BTNACT, C_BUY, C_DANGER and C_PANEL (a history button's off state): white on each, C_LABEL on C_BTN
            double[][] buttons = { new[] { 0.18, 0.20, 0.26, 0.92 }, new[] { 0.22, 0.38, 0.65, 0.95 }, new[] { 0.15, 0.45, 0.25, 0.95 }, new[] { 0.50, 0.15, 0.15, 0.95 }, new[] { 0.10, 0.11, 0.14, 0.92 } };
            int offModels = 0;
            foreach (double[] bt in buttons)
            {
                string pBtn = ReadableSurfaces.On(binder, bt[0], bt[1], bt[2], bt[3]), oBtn = M5Over(lightest, bt[0], bt[1], bt[2], bt[3]);
                if (M5Diff(pBtn, oBtn) > 1) { offModels++; if (first == "") first = "button " + pBtn + " is not " + oBtn; }
                judge(texts[0], pBtn, oBtn);
                if (bt == buttons[0]) judge(texts[1], pBtn, oBtn);
            }
            // FIX 1C C4b: the offer button (C_BUY) on the card view's backdrop (black at 0.72) and on the info popup's
            // (black at 0.55), each over the lightest binder surface: its text, lifted against C_BUY laid on the model
            double[] buy = buttons[2];
            foreach (double bd in new[] { 0.72, 0.55 })
                judge(texts[0], ReadableSurfaces.On(binder, buy[0], buy[1], buy[2], buy[3]), M5Over(M5Blend(lightest, 0, 0, 0, bd), buy[0], buy[1], buy[2], buy[3]));
            bool lightestIsModel = M5Diff(lightest, binder) <= 1 && M5Lum(lightest) <= M5Lum(binder) + 0.0001;
            Check(r, "surface (FIX 1B R4): BinderModel is the lightest binder surface, and every binder text lifted against it or against its button laid on it reads at 4.5 to 1 or more on this case's own surface",
                bad == 0 && offModels == 0 && lightestIsModel && pairs == 8 + 5 + 1 + 2 && surfaces.Count == 18,
                "pairs=" + pairs + " under=" + bad + " buttons off=" + offModels + " surfaces=" + surfaces.Count + " lightest=" + lightest + " model=" + binder
                + (first != "" ? " first " + first : ""));
            SettingsAndBadgeTexts(r, ownPage, texts);
        }

        /// <summary>FIX 1C C4 (a and the coordinator's point 3): two surfaces the binder's model does not cover, each
        /// held by its own measured value. The Settings page: the list and the detail panel (C_PANEL on the page), an
        /// odd zebra row (white at 0.04 on the list), an even row (none), the focused row (C_ROWFOCUS, which replaces
        /// the zebra) and a dropdown's C_BTN face on each row; NativeUI.SettingsRowModel must be the lightest within one
        /// byte, and each Settings text colour and each tag colour of a row word, lifted against it, reads 4.5 to 1 on
        /// every one of them. The badge strip (black at 0.90) on a tile's C_CARD and on a white face pixel:
        /// PlayerCardsUI.BadgeModel must be the lighter within one byte, and C_WARN lifted against it reads on both.</summary>
        private static void SettingsAndBadgeTexts(SelfTestResult r, string ownPage, string[] texts)
        {
            string rowModel = "#3F4146", badgeModel = "#595959";
            string panel = M5Over(ownPage, 0.10, 0.11, 0.14, 0.92);
            var rows = new List<string> { panel, M5Over(panel, 1, 1, 1, 0.04), M5Over(panel, 0.22, 0.38, 0.65, 0.35) };
            var settings = new List<string>(rows);
            foreach (string row in rows) settings.Add(M5Over(row, 0.18, 0.20, 0.26, 0.92));
            string lightest = settings[0];
            foreach (string s in settings) if (M5Lum(s) > M5Lum(lightest)) lightest = s;
            int pairs = 0, bad = 0; string first = "";
            System.Action<string, string, string> judge = (text, productBack, ownBack) =>
            {
                pairs++;
                string shown = ReadableColorRules.Hex(text, text, productBack);
                double c = M5Ratio(shown, ownBack);
                if (c < 4.5) { bad++; if (first == "") first = text + " lifted on " + productBack + " shown " + shown + " reads " + c.ToString("0.00", CultureInfo.InvariantCulture) + " on " + ownBack; }
            };
            // the Player Cards section's texts (C_GOLD, C_DIM, C_LABEL) and the row words' tags (the five painters' and
            // the house grey), each on every Settings surface
            string[] onSettings = { texts[3], texts[2], texts[1], "#888888", "#88FF88", "#FF9966", "#CCCCCC" };
            foreach (string s in settings)
                foreach (string t in onSettings) judge(t, rowModel, s);
            var badge = new List<string> { M5Blend(M5Over(ownPage, 0.07, 0.08, 0.10, 0.97), 0, 0, 0, 0.90), M5Blend("#FFFFFF", 0, 0, 0, 0.90) };
            string badgeLightest = M5Lum(badge[1]) > M5Lum(badge[0]) ? badge[1] : badge[0];
            foreach (string s in badge) judge(texts[6], badgeModel, s);
            bool rowIsModel = M5Diff(lightest, rowModel) <= 1 && M5Lum(lightest) <= M5Lum(rowModel) + 0.0001;
            bool badgeIsModel = M5Diff(badgeLightest, badgeModel) <= 1 && M5Lum(badgeLightest) <= M5Lum(badgeModel) + 0.0001;
            Check(r, "surface (FIX 1C C4): the Settings page's lightest surface is its row model and the badge strip's is its model; every text lifted against each reads at 4.5 to 1 or more on every surface laid",
                bad == 0 && rowIsModel && badgeIsModel && pairs == 6 * 7 + 2 && settings.Count == 6,
                "pairs=" + pairs + " under=" + bad + " settings lightest=" + lightest + " model=" + rowModel + " badge lightest=" + badgeLightest + " model=" + badgeModel
                + (first != "" ? " first " + first : ""));
        }

        /// <summary>FIX 1B R5a: this case's own arithmetic, kept apart from the product's (ReadableColorRules): a tint
        /// over a colour, channel by channel in linear light, rounded to bytes, on the lighter side (a surface laid on
        /// the page or on a row, as ReadableSurfaces models one).</summary>
        private static string M5Over(string beneath, double r, double g, double b, double a)
        {
            string tinted = M5Blend(beneath, r, g, b, a);
            return M5Lum(tinted) >= M5Lum(beneath) ? tinted : beneath;
        }

        /// <summary>FIX 1B R5a: the plain blend of M5Over (a binder tile's inner card over its frame: the inner card is
        /// what the text stands on, darker than the frame).</summary>
        private static string M5Blend(string beneath, double r, double g, double b, double a)
        {
            a = Math.Max(0.0, Math.Min(1.0, a));
            double[] t = { r, g, b };
            var ch = new double[3];
            for (int i = 0; i < 3; i++)
            {
                double lb = M5Lin(Part(beneath, i) / 255.0);
                ch[i] = GammaOf(lb + (M5Lin(Math.Max(0.0, Math.Min(1.0, t[i]))) - lb) * a);
            }
            return Bytes(ch[0], ch[1], ch[2]);
        }

        private static double M5Lin(double c) { return c <= 0.04045 ? c / 12.92 : Math.Pow((c + 0.055) / 1.055, 2.4); }

        private static double M5Lum(string hex)
        {
            return 0.2126 * M5Lin(Part(hex, 0) / 255.0) + 0.7152 * M5Lin(Part(hex, 1) / 255.0) + 0.0722 * M5Lin(Part(hex, 2) / 255.0);
        }

        private static double M5Ratio(string a, string b)
        {
            double la = M5Lum(a), lb = M5Lum(b);
            return (Math.Max(la, lb) + 0.05) / (Math.Min(la, lb) + 0.05);
        }

        private static int M5Diff(string one, string two)
        {
            int m = 0;
            for (int i = 0; i < 3; i++) m = Math.Max(m, Math.Abs(Part(one, i) - Part(two, i)));
            return m;
        }

        /// <summary>"#RGB" written out as "#RRGGBB".</summary>
        private static string Full(string hex)
        {
            double r, g, b;
            return ReadableColorRules.Parse(hex, out r, out g, out b) ? ReadableSurfaces.HexOf(r, g, b) : hex;
        }

        /// <summary>The fixed text colours of each surface (a surface name, then its colours): calc6's list.</summary>
        private static string[][] TagRows()
        {
            string dim = ReadableSurfaces.HexOf(0.5, 0.5, 0.55), cards = ReadableSurfaces.HexOf(0.4, 0.47, 0.55),
                   label = ReadableSurfaces.HexOf(0.7, 0.7, 0.75), tdim = ReadableSurfaces.HexOf(0.45, 0.45, 0.5), gold = ReadableSurfaces.HexOf(1, 0.85, 0.3);
            return new[] {
                new[] { ReadableSurfaces.MailRow, "#FFD94D", "#DDDDDD", "#AAAAAA", "#777777" },
                new[] { ReadableSurfaces.MailUnreadRow, "#FFD94D", "#DDDDDD", "#AAAAAA", "#777777" },
                new[] { ReadableSurfaces.FfaRecentRow, "#DDDDDD", "#777", "#8FA3B8", "#888888", dim, cards, "#7A8DA0", "#7E93A8" },
                new[] { ReadableSurfaces.ShopRow, "#888", "#7FE8C3", "#FF6666", "#FFD94D", "#E0C8D8", "#FFFFFF", dim, tdim, label, gold },
                new[] { ReadableSurfaces.ShopSelectedRow, "#888", "#7FE8C3", "#FF6666", "#FFD94D", "#E0C8D8", "#FFFFFF", dim },
                new[] { ReadableSurfaces.AchievementEarners, "#889", "#66CCFF", "#667" },
                new[] { ReadableSurfaces.LadderOpen, "#888", label, tdim, gold },
                new[] { "ladder default rung", "#888", label, tdim, gold } };
        }

        private static double Con(string hex) { return ReadableColorRules.Contrast(hex, ReadableColorRules.Background); }

        /// <summary>The channel that leads.</summary>
        private static string Hue(string hex)
        {
            int a = Part(hex, 0), b = Part(hex, 1), c = Part(hex, 2);
            return c > a && c > b ? "b" : a > b && a > c ? "r" : b > a && b > c ? "g" : "-";
        }

        private static int Part(string hex, int i) { return int.Parse(hex.Substring(1 + 2 * i, 2), NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture); }

        private static bool Order(string hex, string shown)
        {
            for (int i = 0; i < 3; i++)
                for (int j = 0; j < 3; j++)
                    if (Part(hex, i) >= Part(hex, j) && Part(shown, i) < Part(shown, j)) return false;
            return true;
        }

        // -- U4 ------------------------------------------------------------------------

        private static void RoomCases(SelfTestResult r)
        {
            float[] built = { 42f, 220f, 92f, 80f, 74f, 74f, 82f, 70f };
            var w = BoardTextRules.Columns(built, new[] { 0f, 999f, 70.4f, 50f, 46f, 47f, 58f, 200f }, 1);
            Check(r, "board: the player column takes what its neighbours do not need, the row stays as wide, none grows and an unknown one stays as built",
                Join(w) == "42 350 71 50 46 47 58 70" && Near(Sum(w), Sum(built)), Join(w) + " sum=" + F(Sum(w)) + " built=" + F(Sum(built)));
            var none = BoardTextRules.Columns(built, new float[8], 1);
            Check(r, "board: with nothing measured every column is as built", Join(none) == Join(built), Join(none));
            float n1 = BoardTextRules.NameRoom(300f, 0f), n2 = BoardTextRules.NameRoom(300f, 100f), n3 = BoardTextRules.NameRoom(300f, 200f);
            Check(r, "name: without a title the whole column, with one all the title leaves, never under 60 percent",
                Near(n1, 300f) && Near(n2, 200f) && Near(n3, 180f), F(n1) + " " + F(n2) + " " + F(n3));
            float top = BoardTextRules.RoomBefore(-600f, 0f, 420f, 20f, 280f), tight = BoardTextRules.RoomBefore(-600f, 0f, 1200f, 20f, 280f);
            Check(r, "name: at the top left it runs up to the title's text less the gap, and never has less than its own box",
                Near(top, 370f) && Near(tight, 280f), "room=" + F(top) + " tight=" + F(tight));
            float l1 = BoardTextRules.WholeLines(240f, new[] { 272f, 255f, 238f, 17f }), l2 = BoardTextRules.WholeLines(240f, new[] { 240f, 223f }),
                  l3 = BoardTextRules.WholeLines(240f, new float[0]), l4 = BoardTextRules.WholeLines(240f, new[] { 600f });
            Check(r, "chat: the box is as high as the whole lines that fit it, and as built where no line is known or none fits",
                l1 == 238f && l2 == 240f && l3 == 240f && l4 == 240f, F(l1) + " " + F(l2) + " " + F(l3) + " " + F(l4));
            bool whole = BoardTextRules.Lost("o Mr_Totally_Abc [Intermediate I] (inactive)", "Mr_Totally_Abc", "Intermediate I");
            bool name = BoardTextRules.Lost("Mr_Totally... [Intermediate I]", "Mr_Totally_Abc", "Intermediate I");
            bool title = BoardTextRules.Lost("Mr_Totally_Abc [Intermedi..]", "Mr_Totally_Abc", "Intermediate I");
            bool gone = BoardTextRules.Lost("Mr_Totally_Abc", "Mr_Totally_Abc", "Intermediate I");
            bool bare = BoardTextRules.Lost("Mr_Totally_Abc", "Mr_Totally_Abc", "");
            Check(r, "cut: a cell that shows its name and title whole has lost nothing; a cut name, a cut title and a dropped title are lost",
                !whole && name && title && gone && !bare, "whole=" + whole + " name=" + name + " title=" + title + " dropped=" + gone + " no title=" + bare);
            // UI pass 1 (1B, the look's ROW WITH A BUTTON AT ITS END): the names of a line share what the rest of it leaves
            float[] fair1 = BoardTextRules.NameShares(new[] { 50f, 60f }, 200f), fair2 = BoardTextRules.NameShares(new[] { 40f, 300f }, 200f),
                    fair3 = BoardTextRules.NameShares(new[] { 80f, 120f, 200f, 50f }, 300f), fair4 = BoardTextRules.NameShares(new[] { 10f, 20f }, -5f);
            Check(r, "names (1B): every name keeps what it wants when all fit; else one under an even share keeps its own and the others share the rest evenly, never below nothing",
                Join(fair1) == "50 60" && Join(fair2) == "40 160" && Join(fair3) == "80 85 85 50" && Join(fair4) == "0 0"
                    && BoardTextRules.NameShares(new float[0], 100f).Length == 0,
                Join(fair1) + " | " + Join(fair2) + " | " + Join(fair3) + " | " + Join(fair4));
        }

        // -- U5 ------------------------------------------------------------------------

        private static UiAuditRules.Box B(float x0, float y0, float x1, float y1) { return new UiAuditRules.Box(x0, y0, x1, y1); }

        private static void AuditCases(SelfTestResult r)
        {
            var got = new StringBuilder();
            foreach (string want in new[] { "audit:a1", "audit:", "audit", "audit-all", "audit-all:x2", "audit-all:langs", "audit-all:langs:3", "audit-allx", "Back:1", "menu:audit:1", null })
            {
                string word; bool all, langs;
                bool is_ = UiAuditRules.Lever(want, out word, out all, out langs);
                got.Append(is_ ? (all ? langs ? " langs[" : " all[" : " one[") + word + "]" : " -");
            }
            Check(r, "lever: audit:<word> and audit-all[:langs][:nonce] are audits, every other press is not",
                got.ToString() == " one[a1] - - all[all] all[x2] langs[langs] langs[langs:3] - - - -", got.ToString().Trim());

            string cut = "";
            cut += UiAuditRules.Cut(true, false, 101.5f, 0f, 100f, 20f, false) ? "W" : "-";
            cut += UiAuditRules.Cut(true, false, 101f, 90f, 100f, 20f, false) ? "W" : "-";
            cut += UiAuditRules.Cut(true, true, 500f, 41.5f, 100f, 40f, false) ? "H" : "-";
            cut += UiAuditRules.Cut(true, true, 500f, 41f, 100f, 40f, false) ? "H" : "-";
            cut += UiAuditRules.Cut(false, false, 500f, 500f, 100f, 20f, true) ? "O" : "-";
            cut += UiAuditRules.Cut(true, false, 0f, 0f, 100f, 20f, true) ? "S" : "-";
            cut += UiAuditRules.Cut(true, false, 0f, 0f, 100f, 20f, false) ? "U" : "-";
            Check(r, "CUT: one pixel over its box in a mode that hides, by width or wrapped by height, or by the engine's own word; a mode that runs on is not cut, an unknown want neither",
                cut == "W-H--S-", cut);

            float x, y;
            bool c1 = UiAuditRules.Cross(B(0, 0, 100, 20), B(97, 17, 200, 40), out x, out y);
            string by = F(x) + "x" + F(y);
            bool c2 = UiAuditRules.Cross(B(0, 0, 100, 20), B(98, 0, 200, 20), out x, out y);
            bool c3 = UiAuditRules.Cross(B(0, 0, 100, 20), B(0, 18, 100, 40), out x, out y);
            bool c4 = UiAuditRules.Cross(B(0, 0, 100, 20), B(300, 0, 400, 20), out x, out y);
            Check(r, "OVERLAP: more than two pixels each way, two in one way are none",
                c1 && by == "3x3" && !c2 && !c3 && !c4, c1 + " by " + by + " " + c2 + " " + c3 + " " + c4);
            // UI pass 1 (1B, the look's OVERLAP class 1): a popup's opaque box over the page's texts
            var lid = B(200, 100, 800, 600);
            UiAuditRules.Box cov1 = UiAuditRules.Uncovered(B(300, 200, 400, 220), lid), cov2 = UiAuditRules.Uncovered(B(20, 300, 500, 320), lid),
                cov3 = UiAuditRules.Uncovered(B(300, 580, 400, 640), lid), cov4 = UiAuditRules.Uncovered(B(700, 590, 900, 610), lid),
                cov5 = UiAuditRules.Uncovered(B(100, 300, 900, 320), lid), cov6 = UiAuditRules.Uncovered(B(300, 200, 400, 220), B(0, 0, 0, 0)),
                cov7 = UiAuditRules.Uncovered(B(700, 300, 900, 320), lid), cov8 = UiAuditRules.Uncovered(B(300, 50, 400, 150), lid);
            Check(r, "OVERLAP (1B): an opaque box over a text hides what it holds whole and cuts away a side it covers across; a corner, a band through the middle or no box leaves the text as it was",
                cov1.Empty && cov2.Text == "20,300 180x20" && cov3.Text == "300,600 100x40" && cov4.Text == "700,590 200x20"
                    && cov5.Text == "100,300 800x20" && cov6.Text == "300,200 100x20" && cov7.Text == "800,300 100x20" && cov8.Text == "300,50 100x50",
                (cov1.Empty ? "hidden" : cov1.Text) + " | " + cov2.Text + " | " + cov3.Text + " | " + cov4.Text + " | " + cov5.Text + " | " + cov6.Text
                    + " | " + cov7.Text + " | " + cov8.Text);

            var win = B(0, 0, 1000, 500);
            float o1 = UiAuditRules.Leaves(B(990, 10, 1012, 30), win, false, false), o2 = UiAuditRules.Leaves(B(10, -40, 60, -10), win, false, true),
                  o3 = UiAuditRules.Leaves(B(10, -40, 60, -10), win, false, false), o4 = UiAuditRules.Leaves(B(-1, 0, 1001, 500), win, false, false),
                  o5 = UiAuditRules.Leaves(B(990, 10, 1012, 30), win, true, false);
            Check(r, "OUTSIDE: by how much a rectangle leaves its window in a way that does not scroll; one pixel is free",
                o1 == 12f && o2 == 0f && o3 == 40f && o4 == 0f && o5 == 0f, F(o1) + " " + F(o2) + " " + F(o3) + " " + F(o4) + " " + F(o5));

            string d1 = UiAuditRules.SameText("  Ranked \n  series "), d2 = UiAuditRules.SameText("Refresh"), d3 = UiAuditRules.SameText("12 34"), d4 = UiAuditRules.SameText(null);
            Check(r, "DOUBLE: two words or more make a key, spaces and lines alike; one word and bare numbers do not",
                d1 == "Ranked series" && d2 == null && d3 == null && d4 == null, "[" + d1 + "] [" + d2 + "] [" + d3 + "] [" + d4 + "]");

            string k1 = Join(UiAuditRules.Colours("<b>a <color=#111>b</color> <color=#222><size=8>c</size></color></b>"));
            string k2 = Join(UiAuditRules.Colours("<color=#111><color=#222>x</color> </color>")), k3 = Join(UiAuditRules.Colours("2 < 3")),
                   k4 = Join(UiAuditRules.Colours("<color=#111>a</color> b"));
            Check(r, "FAINT: the colours a text is drawn in, the inner one where two stand, and none that colours nothing",
                k1 == "own #111 #222" && k2 == "#222" && k3 == "own" && k4 == "#111 own", k1 + " | " + k2 + " | " + k3 + " | " + k4);
            string w1 = Join(UiAuditRules.Colours("<color=#555>[ ]</color> Name <color=#888>1500</color>", true)),
                   w2 = Join(UiAuditRules.Colours("<color=#555>[ ]</color> Name <color=#888>1500</color>")),
                   w3 = Join(UiAuditRules.Colours("<color=#444>-- ..</color>", true));
            Check(r, "MARK (1B): the colours that colour a letter or a digit; a colour of marks alone is not among them",
                w1 == "own #888" && w2 == "#555 own #888" && w3 == "", w1 + " | " + w2 + " | " + w3);
            float br = 0f, bg = 0f, bb = 0f;
            UiAuditRules.Over(1f, 1f, 1f, 0.5f, ref br, ref bg, ref bb);
            double con = UiAuditRules.Contrast(1f, 1f, 1f, 0f, 0f, 0f), low = UiAuditRules.Contrast(0.3f, 0.3f, 0.3f, 0.1f, 0.1f, 0.1f);
            Check(r, "FAINT: a colour over another by its alpha, the contrast by WCAG, the line at 3 to 1",
                Near(br, 0.5f) && Near(bg, 0.5f) && Near(bb, 0.5f) && Math.Abs(con - 21.0) < 0.001 && low < UiAuditRules.Faint && UiAuditRules.Faint == 3.0,
                F(br) + " " + Two(con) + " " + Two(low));

            string line = UiAuditRules.Line("a1", "F5 tab 12", "CUT", "Page/Row/n", "one\ntwo " + new string('x', 80), "wants 9x2");
            Check(r, "line: the word, the surface, the kind, the path, the first 60 characters on one line, the numbers",
                line == "[AUDIT] a1 | F5 tab 12 | CUT | Page/Row/n | \"one two " + new string('x', 52) + "\" | wants 9x2", line);
        }

        // -- U6 ------------------------------------------------------------------------

        private static void RecordCases(SelfTestResult r)
        {
            string s = RecordLineRules.Share(35, 17) + " " + RecordLineRules.Share(1, 0) + " " + RecordLineRules.Share(0, 4) + " "
                     + RecordLineRules.Share(1, 7) + " [" + RecordLineRules.Share(0, 0) + "] [" + RecordLineRules.Share(-1, 3) + "]";
            Check(r, "record: a ratio is the share of wins in percent, and nothing where nothing was played",
                s == "67% 100% 0% 13% [] []", s);
            string n = RecordLineRules.Num(27920) + " " + RecordLineRules.Num(999) + " " + RecordLineRules.Num(-1234567) + " " + RecordLineRules.Num(1649.5);
            Check(r, "record: a number has its thousands separators", n == "27,920 999 -1,234,567 1,650", n);
        }

        // -- FIX 1D: the base font of the mod's UI, by name (bug report 470) --------------

        private static void FontCases(SelfTestResult r)
        {
            // The game's own list as the [TYPEFACE] lines log it, with the mod's fallbacks before it.
            var all = new List<string> { "CR_Fallback_segoeui", "LiberationSans SDF", "Gravity-Bold SDF", "Gravity-Light SDF",
                                         "Gravity-Regular SDF", "Gravity-UltraLight SDF", "Gravity-Book SDF" };
            var got = new StringBuilder();
            bool ok = true;
            foreach (string firstFound in new[] { "Gravity-UltraLight SDF", "Gravity-Light SDF", "Gravity-Bold SDF", "Gravity-Book SDF" })
            {
                string arm, pick = BaseFontRules.Pick(all, firstFound, out arm);
                ok &= pick == "Gravity-Light SDF" && arm == BaseFontRules.Preferred;
                got.Append(firstFound).Append('>').Append(pick).Append(" by ").Append(arm).Append("; ");
            }
            Check(r, "font (FIX 1D): with Gravity-Light among the five Gravity assets the base is Gravity-Light by preferred, whichever was found first",
                ok, got.ToString().TrimEnd());

            var noLight = new List<string>(all);
            noLight.Remove("Gravity-Light SDF");
            string arm2, pick2 = BaseFontRules.Pick(noLight, "Gravity-Bold SDF", out arm2);
            Check(r, "font (FIX 1D): without Gravity-Light the base is Gravity-UltraLight by second, not the first found",
                pick2 == "Gravity-UltraLight SDF" && arm2 == BaseFontRules.Second, pick2 + " by " + arm2);

            var neither = new List<string> { "LiberationSans SDF", "Gravity-Bold SDF", "Gravity-Regular SDF", "Gravity-Book SDF" };
            string arm3, pick3 = BaseFontRules.Pick(neither, "Gravity-Book SDF", out arm3);
            Check(r, "font (FIX 1D): with neither Gravity-Light nor Gravity-UltraLight the base is the first found, by first found",
                pick3 == "Gravity-Book SDF" && arm3 == BaseFontRules.FirstFound, pick3 + " by " + arm3);

            string arm4, pick4 = BaseFontRules.Pick(new List<string>(), "Gravity-UltraLight SDF", out arm4);
            string arm5, pick5 = BaseFontRules.Pick(null, "Gravity-Book SDF", out arm5);
            string arm6, pick6 = BaseFontRules.Pick(new List<string>(), null, out arm6);
            Check(r, "font (FIX 1D): an empty or missing list gives the first found, by first found, and no first found gives none",
                pick4 == "Gravity-UltraLight SDF" && arm4 == BaseFontRules.FirstFound && pick5 == "Gravity-Book SDF" && arm5 == BaseFontRules.FirstFound
                && pick6 == null && arm6 == BaseFontRules.FirstFound,
                (pick4 ?? "null") + " by " + arm4 + "; " + (pick5 ?? "null") + " by " + arm5 + "; " + (pick6 ?? "null") + " by " + arm6);

            string line = BaseFontRules.ProbeLine("Gravity-Light SDF", BaseFontRules.Preferred, "Gravity-UltraLight SDF");
            Check(r, "font (FIX 1D): the probe line names the pick, its arm and the first found",
                line == "[FONT] base font picked: 'Gravity-Light SDF' by preferred; first found was 'Gravity-UltraLight SDF'", line);

            // The second look at a provisional pick (at the first Open).
            string now, armA, oA = BaseFontRules.Again("Gravity-UltraLight SDF", false, all, "Gravity-Bold SDF", out now, out armA);
            string nowA2, armA2, oA2 = BaseFontRules.Again("Gravity-Book SDF", false, noLight, "Gravity-Book SDF", out nowA2, out armA2);
            Check(r, "again (FIX 1D): a provisional pick nothing was built from is replaced by the preferred or the second name found now",
                oA == BaseFontRules.Replace && now == "Gravity-Light SDF" && armA == BaseFontRules.Preferred
                && oA2 == BaseFontRules.Replace && nowA2 == "Gravity-UltraLight SDF" && armA2 == BaseFontRules.Second,
                oA + " " + now + " by " + armA + "; " + oA2 + " " + nowA2 + " by " + armA2);

            string nowB, armB, oB = BaseFontRules.Again("Gravity-UltraLight SDF", true, all, "Gravity-Bold SDF", out nowB, out armB);
            Check(r, "again (FIX 1D): a provisional pick something was built from is kept provisional though a better name is found now",
                oB == BaseFontRules.KeepProvisional && nowB == "Gravity-Light SDF" && armB == BaseFontRules.Preferred,
                oB + " " + nowB + " by " + armB);

            string nowC, armC, oC = BaseFontRules.Again("Gravity-UltraLight SDF", false, noLight, "Gravity-Bold SDF", out nowC, out armC);
            string nowC2, armC2, oC2 = BaseFontRules.Again("Gravity-UltraLight SDF", true, noLight, "Gravity-Bold SDF", out nowC2, out armC2);
            Check(r, "again (FIX 1D): the same name found again is kept, built from or not",
                oC == BaseFontRules.Keep && nowC == "Gravity-UltraLight SDF" && armC == BaseFontRules.Second && oC2 == BaseFontRules.Keep,
                oC + " " + nowC + " by " + armC + "; " + oC2);

            string nowD, armD, oD = BaseFontRules.Again("Gravity-Book SDF", false, neither, "Gravity-Bold SDF", out nowD, out armD);
            string nowD2, armD2, oD2 = BaseFontRules.Again("Gravity-Book SDF", false, new List<string>(), null, out nowD2, out armD2);
            Check(r, "again (FIX 1D): a second look that finds neither name keeps the provisional pick, whatever it found first",
                oD == BaseFontRules.Keep && nowD == "Gravity-Bold SDF" && armD == BaseFontRules.FirstFound
                && oD2 == BaseFontRules.Keep && nowD2 == null && armD2 == BaseFontRules.FirstFound,
                oD + " " + nowD + " by " + armD + "; " + oD2 + " " + (nowD2 ?? "null") + " by " + armD2);

            string lr = BaseFontRules.AgainLine(BaseFontRules.Replace, "Gravity-UltraLight SDF", "Gravity-Light SDF", BaseFontRules.Preferred);
            string lk = BaseFontRules.AgainLine(BaseFontRules.KeepProvisional, "Gravity-UltraLight SDF", "Gravity-Light SDF", BaseFontRules.Preferred);
            string ls = BaseFontRules.AgainLine(BaseFontRules.Keep, "Gravity-UltraLight SDF", "Gravity-UltraLight SDF", BaseFontRules.Second);
            Check(r, "again (FIX 1D): each outcome of the second look has its own probe line",
                lr == "[FONT] base font replaced: 'Gravity-Light SDF' by preferred; the provisional pick was 'Gravity-UltraLight SDF'"
                && lk == "[FONT] base font kept provisional: 'Gravity-UltraLight SDF'; the second look found 'Gravity-Light SDF' by preferred, but labels or the heavy material were already built from the provisional pick, so this session draws in 'Gravity-UltraLight SDF'"
                && ls == "[FONT] base font settled: 'Gravity-UltraLight SDF'; the second look found 'Gravity-UltraLight SDF' by second",
                lr + " || " + lk + " || " + ls);
        }

        private static bool Near(float a, float b) { return Math.Abs(a - b) < 0.01f; }
        private static string F(float v) { return v.ToString("0.###", CultureInfo.InvariantCulture); }
        private static string Two(double v) { return v.ToString("0.00", CultureInfo.InvariantCulture); }
        private static float Sum(float[] v) { float s = 0f; foreach (float f in v) s += f; return s; }
        private static string Join(float[] v) { var sb = new StringBuilder(); foreach (float f in v) sb.Append(' ').Append(F(f)); return sb.ToString().Trim(); }
        private static string Join(List<string> v) { var sb = new StringBuilder(); foreach (string t in v) sb.Append(' ').Append(t ?? "own"); return sb.ToString().Trim(); }

        private static void Check(SelfTestResult r, string name, bool ok, string got)
        {
            if (ok) r.Passed++; else r.Failed++;
            r.Report.Append(ok ? "PASS" : "FAIL").Append(" | case=").Append(name)
                    .Append(" | got=").Append(got ?? "(null)").Append('\n');
        }
    }
}
