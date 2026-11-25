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
            PortraitCases(r);
            ColourCases(r);
            RoomCases(r);
            AuditCases(r);
            RecordCases(r);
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

        // -- U2 ------------------------------------------------------------------------

        private static void PortraitCases(SelfTestResult r)
        {
            // The menu's own portrait: PutItemsUnderHere (0.2) under PlayerScaler_Small (50).
            float s, x, y;
            AvatarPortraitRules.Chain(new[] { 0.2f, 50f }, new[] { 0f, 3f }, new[] { 0.5f, -2f }, out s, out x, out y);
            Check(r, "portrait: the scales of the chain multiply, a child's place is scaled by its parents",
                Near(s, 10f) && Near(x, 3f) && Near(y, 23f), "scale=" + F(s) + " at=" + F(x) + "," + F(y));
            float units = AvatarPortraitRules.PartUnits(1f, s);
            float body = AvatarPortraitRules.BodyShare(6.4f, 0.205f * 50f, 80f);
            float k = AvatarPickerRules.Calibration(units, 80f, 196f, AvatarPickerRules.FallbackK(196f));
            Check(r, "portrait: the game's own numbers give ten units a world unit, a body of 82 percent and 24.5 px a unit in a 196 px tile",
                Near(units, 10f) && Near(body, 0.82f) && Near(k, 24.5f),
                "units=" + F(units) + " body=" + F(body) + " k=" + F(k));
            float b0 = AvatarPortraitRules.BodyShare(0f, 10f, 80f), b1 = AvatarPortraitRules.BodyShare(6.4f, 0f, 80f), b2 = AvatarPortraitRules.BodyShare(6.4f, 10f, 0f);
            float u0 = AvatarPortraitRules.PartUnits(0f, 10f), u1 = AvatarPortraitRules.PartUnits(1f, float.NaN);
            Check(r, "portrait: a body, a background or a scale that was not read gives no share and no calibration (the caller then takes the fallback's 80 percent)",
                b0 == 0f && b1 == 0f && b2 == 0f && AvatarPortraitRules.FallbackShare == 0.8f && !(u0 > 0f) && !(u1 > 0f),
                "shares=" + F(b0) + "," + F(b1) + "," + F(b2) + " units=" + F(u0) + "," + F(u1));

            float fit, dx, dy;
            AvatarPortraitRules.Fit(-80f, 80f, -80f, 80f, 160f, out fit, out dx, out dy);
            string whole = F(fit) + " " + F(dx + 0f) + " " + F(dy + 0f);
            AvatarPortraitRules.Fit(-80f, 80f, -80f, 240f, 160f, out fit, out dx, out dy);
            string hat = F(fit) + " " + F(dx + 0f) + " " + F(dy + 0f);
            Check(r, "portrait: the body alone stands as it is; with a hat twice its height the whole is halved and moved to the tile's middle",
                whole == "1 0 0" && hat == "0.5 0 -40", "body=" + whole + " hat=" + hat);
            AvatarPortraitRules.Fit(float.MaxValue, float.MinValue, float.MaxValue, float.MinValue, 160f, out fit, out dx, out dy);
            Check(r, "portrait: nothing to show is drawn at its own scale, unmoved", fit == 1f && dx == 0f && dy == 0f, F(fit) + " " + F(dx) + " " + F(dy));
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
            // UI pass 1 (1B, the look's FAINT silver row and shop previews): the rule on a background of its own, a tint over the page, every colour tag of a rich text
            string row = ReadableColorRules.TintedBackground(0.75, 0.75, 0.78, 0.10);
            string t0 = ReadableColorRules.TintedBackground(1.0, 1.0, 1.0, 0.0), t1 = ReadableColorRules.TintedBackground(1.0, 1.0, 1.0, 1.0),
                   t2 = ReadableColorRules.TintedBackground(0.0, 0.0, 0.0, 2.0), t3 = ReadableColorRules.TintedBackground(0.0, 0.0, 0.0, -1.0);
            Check(r, "colour (1B): a row's tint lies over the page's lightest dark by its alpha, the alpha held between 0 and 1",
                row == "#2B2F39" && t0 == ReadableColorRules.Background && t1 == "#FFFFFF" && t2 == "#000000" && t3 == ReadableColorRules.Background,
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

            // UI pass 1 (1B, the look's broadcast-identity lever): the sample lever's word, the sample faces, the dead tile.
            var smGot = new StringBuilder();
            foreach (string smWant in new[] { "avatar:samples:1", "avatar:samples:1:n7", "avatar:samples:0", "avatar:samples:0:n8", "avatar:samples:", "avatar:samples", "avatar:sample:1", "audit:a1", null })
            {
                bool smOn;
                bool smAsked = AvatarPickerRules.SamplesAsked(smWant, out smOn);
                smGot.Append(smAsked ? (smOn ? " on" : " off") : " -");
            }
            Check(r, "lever (1B): avatar:samples:1 and avatar:samples:0, each with a nonce or none, are the sample lever; every other press is not",
                smGot.ToString() == " on on off off off - - - -", smGot.ToString().Trim());

            Func<int, int, int, string> smFaces = (smEyes, smMouths, smDetails) =>
            {
                var smSb = new StringBuilder();
                var smSeen = new HashSet<string>();
                for (int smK = 0; smK < AvatarPickerRules.Tiles; smK++)
                {
                    int smE1, smM1, smD1;
                    if (!AvatarPickerRules.SampleSlot(smK, smEyes, smMouths, smDetails, out smE1, out smM1, out smD1)) { smSb.Append(" -"); continue; }
                    string smKey = smE1 + "/" + smM1 + "/" + smD1;
                    smSb.Append(" " + smKey + (smKey != "0/0/0" && smSeen.Add(smKey) ? "" : "!"));
                }
                return smSb.ToString().Trim();
            };
            int smE, smM, smD, smSpan = AvatarPickerRules.SampleSpan;
            string smFull = smFaces(smSpan, smSpan, smSpan), smFew = smFaces(2, 2, 2), smOne = smFaces(1, 1, 1);
            bool smNone = !AvatarPickerRules.SampleSlot(-1, smSpan, smSpan, smSpan, out smE, out smM, out smD)
                && !AvatarPickerRules.SampleSlot(0, 0, smSpan, smSpan, out smE, out smM, out smD);
            Check(r, "samples (1B): eight faces from the lists' first ids, each different and none all zero; none past the lists' room",
                smFull == "1/1/1 2/2/2 3/3/3 4/4/4 5/5/5 6/6/6 7/7/7 8/8/8" && smFew == "1/1/1 0/1/0 1/0/1 0/0/1 1/1/0 0/1/1 1/0/0 -"
                && smOne == "- - - - - - - -" && smNone, smFull + " | " + smFew + " | " + smOne + " | " + smNone);

            var smTile = AvatarPickerRules.Tile(2, true, true, true, 2, 5);
            var smSample = AvatarPickerRules.SampleTile(smTile);
            Check(r, "samples (1B): a tile that shows a sample keeps its ring and label, and both of its buttons are dead",
                smTile.ModdedEnabled && smTile.VanillaEnabled && !smSample.ModdedEnabled && !smSample.VanillaEnabled
                && smSample.Ring == smTile.Ring && smSample.Label == smTile.Label && !smSample.Empty,
                "built " + smTile.ModdedEnabled + "/" + smTile.VanillaEnabled + ", sample " + smSample.ModdedEnabled + "/" + smSample.VanillaEnabled
                + " ring " + smSample.Ring + " label " + smSample.Label);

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
